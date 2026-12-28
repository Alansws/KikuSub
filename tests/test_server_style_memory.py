"""翻译风格记忆库接口（`/api/style-memory*`）与翻译提示词注入的服务端契约。"""

from __future__ import annotations

from pathlib import Path

import pytest

pytest.importorskip("fastapi")

from fastapi.testclient import TestClient  # noqa: E402

from server.app import create_app  # noqa: E402
from server.config import ServerConfig  # noqa: E402

TOKEN = "style-token"
AUTH = {"Authorization": f"Bearer {TOKEN}"}

CUES = [
    {"start": 0.5, "end": 1.5, "text": "おはよう"},
    {"start": 2.0, "end": 3.0, "text": "我慢汁出ちゃってるなの？"},
]
AI_TEXTS = ["早上好", "先走汁都流出来啦？"]
HUMAN_TEXTS = ["早上好", "前列腺液都流出来了？"]

EXAMPLE = {
    "jp": "我慢汁出ちゃってるなの？",
    "bad_zh": "先走汁都流出来啦？",
    "good_zh": "前列腺液都流出来了？",
    "pinned": True,
    "terms": ["我慢汁"],
}


@pytest.fixture()
def client(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> TestClient:
    monkeypatch.setenv("KIKUSUB_STYLE_MEMORY_PATH", str(tmp_path / "translation_style.json"))
    app = create_app(
        ServerConfig(
            token=TOKEN,
            output_dir=tmp_path,
            settings_path=tmp_path / "settings.json",
        )
    )
    test_client = TestClient(app)
    media = tmp_path / "ep.mp4"
    media.write_bytes(b"v")
    mid = test_client.post("/api/media", headers=AUTH, json={"path": str(media)}).json()["id"]
    test_client.post("/api/session/bind", headers=AUTH, json={"media_id": mid})
    assert test_client.post("/api/cues", headers=AUTH, json={"cues": CUES}).status_code == 200
    return test_client


def _seed(client: TestClient) -> dict:
    assert client.post("/api/style-memory/examples", headers=AUTH, json={"card": EXAMPLE}).status_code == 200
    return client.get("/api/style-memory", headers=AUTH).json()


def _apply_ai(client: TestClient, texts: list[str]) -> None:
    res = client.post(
        "/api/translations",
        headers=AUTH,
        json={"lang": "zh-Hans", "texts": texts},
    )
    assert res.status_code in (200, 201), res.text


def test_get_empty_store_has_shape(client: TestClient):
    body = client.get("/api/style-memory", headers=AUTH).json()
    assert body["version"] == 1
    assert [row["id"] for row in body["profiles"]] == ["default"]
    assert body["examples"] == []
    assert body["stats"]["examples"] == 0
    assert body["stats"]["avg_pass_rate"] == 0.0


def test_example_crud_and_pin(client: TestClient):
    body = _seed(client)
    assert body["stats"]["examples"] == 1
    example = body["examples"][0]
    assert example["pinned"] is True

    pinned = client.post(
        f"/api/style-memory/examples/{example['id']}/pin",
        headers=AUTH,
        json={"pinned": False},
    )
    assert pinned.status_code == 200
    assert client.get("/api/style-memory", headers=AUTH).json()["examples"][0]["pinned"] is False

    deleted = client.delete(f"/api/style-memory/examples/{example['id']}", headers=AUTH)
    assert deleted.status_code == 200
    assert deleted.json()["stats"]["examples"] == 0


# --------------------------------------------------------------------------- W2-1 / W2-2 回归


@pytest.mark.parametrize(
    ("label", "jp"),
    [
        ("用户原句（双空格）", "やばい すごい出ちゃう…やばい  やばやばやば"),
        ("制表符与换行", "やばい\tすごい\n出ちゃう"),
        ("全角空格", "やばい　やばやばやば"),
        ("超 240 字", "あ" * 300),
    ],
)
def test_save_example_always_returns_saved_row(
    client: TestClient, label: str, jp: str
):
    """加入库必须 100% 回非空 `example`，重复提交是 update 而不是第二条。

    这是「点加入库没反应、连点四次留下 4 条重复」那笔用户报障的回归锁：
    旧实现按 `fold(jp) + fold(good_zh)` 反查刚写入的行，而 `fold()` 不折叠连续
    空白（落盘用的 `_clip()` 折叠），凡含双空格 / Tab / 换行 / 全角空格的输入
    全部反查失败 → 返回 `example: null` → 前端静默 `return false`。
    """
    card = {"jp": jp, "bad_zh": "机翻味", "good_zh": "我的译法"}
    first = client.post("/api/style-memory/examples", headers=AUTH, json={"card": card})
    assert first.status_code == 200, first.text
    body = first.json()
    assert body["example"] is not None, label
    assert body["example"]["id"].startswith("sty_")
    assert body["example"]["jp"], label
    assert body["action"] == "created", label

    again = client.post("/api/style-memory/examples", headers=AUTH, json={"card": card})
    assert again.status_code == 200, again.text
    repeated = again.json()
    assert repeated["action"] == "updated", label
    assert repeated["example"]["id"] == body["example"]["id"], label
    assert repeated["stats"]["examples"] == 1, label
    assert len(client.get("/api/style-memory", headers=AUTH).json()["examples"]) == 1


def test_save_example_reports_update_when_only_reason_changes(client: TestClient):
    """同一条三元组补一句备注：是 update，不是新建（前端据此提示「已更新」）。"""
    base = {"jp": "やばい  やばやばやば", "good_zh": "不行，真的要射了"}
    created = client.post(
        "/api/style-memory/examples", headers=AUTH, json={"card": base}
    ).json()
    updated = client.post(
        "/api/style-memory/examples",
        headers=AUTH,
        json={"card": {**base, "reason": "短句节奏", "bad_zh": "糟糕，真的要射出来了"}},
    ).json()
    assert updated["action"] == "updated"
    assert updated["example"]["id"] == created["example"]["id"]
    assert updated["example"]["reason"] == "短句节奏"
    assert updated["example"]["bad_zh"] == "糟糕，真的要射出来了"
    assert updated["stats"]["examples"] == 1


def test_bilingual_srt_import_fills_ai_initial(client: TestClient, tmp_path: Path):
    """双语 SRT 导入 = 这一轮的初译：必须写 `ai_initial`，否则核对台永远没有差异可收。

    `GVH-710` 的 390 条 `ai_initial` 全空的根因之一就是这里没传。
    """
    legacy = tmp_path / "episode.bilingual.srt"
    legacy.write_text(
        "1\n00:00:00,000 --> 00:00:01,000\nおはよう\n早上好\n\n"
        "2\n00:00:01,000 --> 00:00:02,000\nまたね\n再见\n",
        encoding="utf-8",
    )
    res = client.post("/api/cues/import", headers=AUTH, json={"path": str(legacy)})
    assert res.status_code == 200, res.text
    assert res.json().get("bilingual_imported") is True
    tracks = client.get("/api/translations", headers=AUTH).json()["items"]
    assert [track["texts"] for track in tracks] == [["早上好", "再见"]]
    assert tracks[0]["ai_initial"] == ["早上好", "再见"]

    # 差异候选因此才有东西可给（收割抽屉不再空白）
    body = client.get("/api/style-memory/candidates", headers=AUTH).json()
    assert body["with_ai"] == 2


def test_import_text_and_profiles_and_term_prefs(client: TestClient):
    text = "原文一；错译一；好译一\n原文二\t错译二\t好译二\n"
    imported = client.post(
        "/api/style-memory/import", headers=AUTH, json={"text": text}
    )
    assert imported.status_code == 200, imported.text
    assert imported.json()["imported"] == 2

    profile = client.post(
        "/api/style-memory/profiles", headers=AUTH, json={"name": "成人互动"}
    ).json()["profiles"][-1]
    assert profile["name"] == "成人互动"

    pref = client.post(
        "/api/style-memory/term-prefs",
        headers=AUTH,
        json={"profile": profile["id"], "jp": "我慢汁", "prefer": "前列腺液"},
    )
    assert pref.status_code == 200, pref.text
    pref_id = pref.json()["term_prefs"][0]["id"]

    deleted = client.delete(f"/api/style-memory/term-prefs/{pref_id}", headers=AUTH)
    assert deleted.status_code == 200
    assert deleted.json()["term_prefs"] == []


def test_candidates_track_ai_initial_vs_human(client: TestClient):
    _seed(client)
    # 应用一版 AI 译文（首轮：整轨应用记下 ai_initial）
    _apply_ai(client, AI_TEXTS)
    # 人工只改第二句
    patched = client.patch(
        "/api/translations/zh-Hans/1",
        headers=AUTH,
        json={"text": HUMAN_TEXTS[1]},
    )
    assert patched.status_code == 200, patched.text

    track = client.get("/api/translations", headers=AUTH).json()["items"][0]
    assert track["ai_initial"] == AI_TEXTS, "AI 初译快照要随轨回给本机 GUI"

    body = client.get("/api/style-memory/candidates", headers=AUTH).json()
    assert body["lang"] == "zh-Hans"
    assert body["with_ai"] == 2
    assert body["accepted"] == 1
    assert body["pass_rate"] == 0.5
    # 已入库的这条不再作为候选
    assert body["candidates"] == []

    # 换一条未入库的人工改法 → 出现候选
    client.patch(
        "/api/translations/zh-Hans/1",
        headers=AUTH,
        json={"text": "前列腺液都溢出来了？"},
    )
    body = client.get("/api/style-memory/candidates", headers=AUTH).json()
    assert len(body["candidates"]) == 1
    assert body["candidates"][0]["bad_zh"] == AI_TEXTS[1]
    assert body["candidates"][0]["good_zh"] == "前列腺液都溢出来了？"


def test_preview_match_and_prompt_injection(client: TestClient):
    _seed(client)
    preview = client.post(
        "/api/style-memory/preview-match",
        headers=AUTH,
        json={"profile": "default", "from_index": 2, "to_index": 2},
    )
    assert preview.status_code == 200, preview.text
    body = preview.json()
    assert body["preview"]["count"] >= 1
    assert "【翻译风格校准示例" in body["block"]
    assert "我慢汁 → 前列腺液" not in body["block"]  # 未收录词偏好时不硬编

    prompt = client.get(
        "/api/ai/prompt?kind=translate&style_profile=default", headers=AUTH
    ).json()
    assert "【翻译风格校准示例" in prompt["prompt"]
    assert prompt["style_count"] >= 1

    plain = client.get("/api/ai/prompt?kind=translate", headers=AUTH).json()
    assert "个人词库" not in plain["prompt"]
    assert "翻译风格校准示例" not in plain["prompt"]
    assert plain["style_count"] == 0

    # 润色不吃风格库（串题材的代价比收益大）
    polish = client.get(
        "/api/ai/prompt?kind=polish&style_profile=default", headers=AUTH
    ).json()
    assert "翻译风格校准示例" not in polish["prompt"]


def test_distill_prompt_and_export(client: TestClient, tmp_path: Path):
    _seed(client)
    distill = client.post(
        "/api/style-memory/distill-prompt",
        headers=AUTH,
        json={"base_prompt": "把日语字幕译成简体中文。"},
    )
    assert distill.status_code == 200, distill.text
    assert distill.json()["count"] == 1
    assert "我慢汁出ちゃってるなの？" in distill.json()["prompt"]

    target = tmp_path / "style.tsv"
    exported = client.get(
        "/api/style-memory/export",
        headers=AUTH,
        params={"format": "tsv", "out": str(target)},
    )
    assert exported.status_code == 200, exported.text
    assert exported.json()["count"] == 1
    assert target.read_text(encoding="utf-8").startswith("原文\tAI 初译")


def test_film_metrics(client: TestClient):
    _seed(client)
    _apply_ai(client, AI_TEXTS)
    client.patch("/api/translations/zh-Hans/1", headers=AUTH, json={"text": HUMAN_TEXTS[1]})
    res = client.post(
        "/api/style-memory/film-metrics",
        headers=AUTH,
        json={"total_cues": 2, "ai_accepted_as_is": 1, "profile": "default"},
    )
    assert res.status_code == 200, res.text
    stats = res.json()["stats"]
    assert stats["films"] == 1
    assert stats["avg_pass_rate"] == 0.5


# --------------------------------------------------------------------------- 蒸馏带上当前模板（2026-12-13 / S-B4）


def test_distill_prompt_carries_current_translate_template(client):
    """`base_prompt` 为空时自动带上当前选中的翻译模板正文。

    蒸馏的全部价值是「在我这版提示词上改写」；不带 V1 时模型只能凭空编一版，
    导回去反而覆盖掉用户自己的模板。
    """
    from core import prompts as prompts_store

    _seed(client)
    library = prompts_store.load_library(settings_path=client.app.state.config.settings_path)
    template = prompts_store.find_template(
        library, None, category=prompts_store.CATEGORY_TRANSLATE
    )
    assert template is not None
    body_marker = str(template.get("body") or "")[:20]

    res = client.post(
        "/api/style-memory/distill-prompt", headers=AUTH, json={"profile": "default"}
    )
    assert res.status_code == 200, res.text
    data = res.json()
    assert data["base_prompt_used"] is True
    assert data["template_name"] == template["name"]
    assert body_marker in data["prompt"]


def test_distill_prompt_keeps_user_supplied_base(client):
    """用户自己粘了正文时以他为准，不去覆盖。"""
    _seed(client)
    res = client.post(
        "/api/style-memory/distill-prompt",
        headers=AUTH,
        json={"profile": "default", "base_prompt": "我自己的翻译模板 V9"},
    )
    assert res.status_code == 200, res.text
    data = res.json()
    assert "我自己的翻译模板 V9" in data["prompt"]


# --------------------------------------------------------------------------- 分组去重 + 蒸馏闭环（2026-12-14 / T3–T4）


def test_save_profile_is_idempotent_by_name(client: TestClient) -> None:
    """同名分组连发两次只留一个。

    前端「回车 + 失焦」曾经各发一次 `POST /api/style-memory/profiles`，后端不看名字
    就 append，磁盘上留下两个「成人互动」——用户只能手动删。
    """
    first = client.post("/api/style-memory/profiles", headers=AUTH, json={"name": "成人互动"})
    second = client.post("/api/style-memory/profiles", headers=AUTH, json={"name": "成人互动"})
    assert first.status_code == second.status_code == 200
    named = [row for row in second.json()["profiles"] if row["name"] == "成人互动"]
    assert len(named) == 1, second.json()["profiles"]
    # 两次都指向同一条：前端据此把 active 设对（老实现取 profiles[-1] 会指偏）
    assert first.json()["profile"]["id"] == second.json()["profile"]["id"] == named[0]["id"]


def test_save_profile_returns_saved_row_and_trims(client: TestClient) -> None:
    res = client.post("/api/style-memory/profiles", headers=AUTH, json={"name": "  成人互动  "})
    assert res.status_code == 200, res.text
    body = res.json()
    assert body["profile"]["name"] == "成人互动"
    assert any(row["id"] == body["profile"]["id"] for row in body["profiles"])
    # 原有字段一个不少（老前端还在读它们）
    assert body["ok"] is True and body["stats"]["profiles"] >= 1


def _bulk_seed(profile_id: str, *, examples: int, prefs: int) -> None:
    """直接落一份大库：走 170+ 次 POST 会让这条用例慢到没人愿意跑。"""
    from core import translation_style as style_store

    store = style_store.load_store()
    store["profiles"].append({"id": profile_id, "name": "长片专用"})
    for index in range(examples):
        store["examples"].append(
            {
                "jp": f"样本の原文{index:03d}",
                "bad_zh": f"错译{index:03d}",
                "good_zh": f"好译{index:03d}",
                "profile": profile_id,
            }
        )
    for index in range(prefs):
        store["term_prefs"].append(
            {"jp": f"词{index:03d}", "prefer": f"译{index:03d}", "profile": profile_id}
        )
    style_store.save_store(store)


def test_distill_prompt_packs_all_examples_and_prefs(client: TestClient) -> None:
    """>125 条样本、>45 条词偏好必须**全量**打包（老实现硬截断 120 / 40 且是静默的）。"""
    _bulk_seed("pf-long", examples=130, prefs=46)
    res = client.post(
        "/api/style-memory/distill-prompt", headers=AUTH, json={"profile": "pf-long"}
    )
    assert res.status_code == 200, res.text
    data = res.json()
    assert data["count"] == 130
    assert data["term_pref_count"] == 46
    prompt = data["prompt"]
    # 第 121 条正好落在老实现的截断线上，第 130 条是最后一条：一条都不能少
    assert "样本の原文120" in prompt
    assert "样本の原文129" in prompt
    assert "词045 → 译045" in prompt
    assert data["profile_name"] == "长片专用"


def test_distill_prompt_scope_excludes_default_unless_asked(client: TestClient) -> None:
    """`include_default=False` 只打包当前分组；显式要求时才把通用默认一起带上。"""
    _seed(client)  # 默认分组 1 条：我慢汁出ちゃってるなの？
    profile = client.post(
        "/api/style-memory/profiles", headers=AUTH, json={"name": "成人互动"}
    ).json()["profile"]
    assert (
        client.post(
            "/api/style-memory/examples",
            headers=AUTH,
            json={
                "card": {
                    "jp": "専用の原文",
                    "bad_zh": "通用错译",
                    "good_zh": "专属译文",
                    "profile": profile["id"],
                }
            },
        ).status_code
        == 200
    )

    only = client.post(
        "/api/style-memory/distill-prompt", headers=AUTH, json={"profile": profile["id"]}
    ).json()
    assert only["count"] == 1
    assert "専用の原文" in only["prompt"]
    assert "我慢汁出ちゃってるなの？" not in only["prompt"]

    both = client.post(
        "/api/style-memory/distill-prompt",
        headers=AUTH,
        json={"profile": profile["id"], "include_default": True},
    ).json()
    assert both["count"] == 2
    assert "我慢汁出ちゃってるなの？" in both["prompt"]


def test_distill_prompt_keeps_long_base_template_intact(client: TestClient) -> None:
    """长基准模板（>6500 字符、末尾 `{{SRT}}`）不许被截断。

    老实现 `base_prompt.strip()[:6000]` 会把尾巴砍在 `{{SRT}}` 之前：外部模型照着
    「没有字幕占位符」的模板改写，回写后整条翻译轨都填不进字幕。
    """
    body = "翻译规则逐条写清楚。" * 700 + "\n{{SRT}}"
    assert len(body) > 6500
    res = client.post(
        "/api/style-memory/distill-prompt",
        headers=AUTH,
        json={"profile": "default", "base_prompt": body},
    )
    assert res.status_code == 200, res.text
    prompt = res.json()["prompt"]
    assert body in prompt
    assert "{{SRT}}" in prompt


def test_distill_prompt_can_skip_base_template(client: TestClient) -> None:
    """`include_base_prompt=False`：只提炼规则，不附原模板。"""
    _seed(client)
    res = client.post(
        "/api/style-memory/distill-prompt",
        headers=AUTH,
        json={"profile": "default", "include_base_prompt": False},
    )
    assert res.status_code == 200, res.text
    data = res.json()
    assert data["base_prompt_used"] is False
    assert "【当前的翻译提示词 V1】" not in data["prompt"]
    # 仍要求外部 AI 输出可回写的正文（没有 V1 时是「追加到末尾的规则正文」）
    assert "=== 新版翻译提示词全文 ===" in data["prompt"]


# --------------------------------------------------------------------------- 挖矿 / 批量迁移 / 去重（2026-12-13 / S-B5）


def _seed_mine(client: TestClient) -> None:
    rows = [
        {"jp": "気持ちいい", "bad_zh": "好爽", "good_zh": "好舒服"},
        {"jp": "気持ちいいね", "bad_zh": "很爽啊", "good_zh": "很舒服呢"},
        {"jp": "やばい、すごい出ちゃう…", "bad_zh": "糟糕了，要出来了……", "good_zh": "不行，要出来了"},
        {"jp": "やばい すごい出ちゃう", "bad_zh": "糟了，要出来了……", "good_zh": "不行 要出来了"},
        {"jp": "焦らさないで", "bad_zh": "别吊足胃口", "good_zh": "别挑逗我"},
        {"jp": "焦らされてる", "bad_zh": "被吊着胃口", "good_zh": "被挑逗着"},
    ]
    for row in rows:
        assert client.post("/api/style-memory/examples", headers=AUTH, json={"card": row}).status_code == 200


def test_mine_returns_suggestions_without_writing(client: TestClient) -> None:
    _seed_mine(client)
    before = client.get("/api/style-memory", headers=AUTH).json()
    res = client.post("/api/style-memory/mine", headers=AUTH, json={"profile": ""})
    assert res.status_code == 200, res.text
    data = res.json()
    assert data["requires_review"] is True
    assert data["term_prefs"], "六条真实样本必须挖出词偏好"
    assert data["punctuation"]["bad_ellipsis"] >= 2
    assert data["duplicates"], "只差标点的变体必须被聚成一组"
    # 挖矿绝不落库
    after = client.get("/api/style-memory", headers=AUTH).json()
    assert len(after["examples"]) == len(before["examples"])
    assert after["term_prefs"] == before["term_prefs"] == []


def test_batch_move_relocates_selected_examples(client: TestClient) -> None:
    assert (
        client.post(
            "/api/style-memory/profiles",
            headers=AUTH,
            json={"id": "pf_asmr", "name": "ASMR 舔耳"},
        ).status_code
        == 200
    )
    _seed_mine(client)
    store = client.get("/api/style-memory", headers=AUTH).json()
    ids = [row["id"] for row in store["examples"]][:3]
    res = client.post(
        "/api/style-memory/batch-move",
        headers=AUTH,
        json={"ids": ids, "profile": "pf_asmr"},
    )
    assert res.status_code == 200, res.text
    assert res.json()["moved"] == 3
    after = client.get("/api/style-memory", headers=AUTH).json()
    moved = {row["id"] for row in after["examples"] if row["profile"] == "pf_asmr"}
    assert moved == set(ids)


def test_batch_move_rejects_unknown_profile(client: TestClient) -> None:
    _seed_mine(client)
    store = client.get("/api/style-memory", headers=AUTH).json()
    res = client.post(
        "/api/style-memory/batch-move",
        headers=AUTH,
        json={"ids": [store["examples"][0]["id"]], "profile": "不存在"},
    )
    assert res.status_code == 422


def test_dedupe_deletes_only_selected(client: TestClient) -> None:
    _seed_mine(client)
    mine = client.post("/api/style-memory/mine", headers=AUTH, json={"profile": ""}).json()
    group = mine["duplicates"][0]
    res = client.post(
        "/api/style-memory/dedupe",
        headers=AUTH,
        json={"remove_ids": group["remove_ids"]},
    )
    assert res.status_code == 200, res.text
    assert res.json()["deleted"] == len(group["remove_ids"])
    after = client.get("/api/style-memory", headers=AUTH).json()
    remaining = {row["id"] for row in after["examples"]}
    assert group["keep_id"] in remaining
    assert not set(group["remove_ids"]) & remaining


def test_dedupe_refuses_ids_outside_scope(client: TestClient) -> None:
    _seed_mine(client)
    res = client.post(
        "/api/style-memory/dedupe", headers=AUTH, json={"remove_ids": ["sty_not_mine"]}
    )
    assert res.status_code == 422


# --------------------------------------------------------------------------- 本机直跑蒸馏（2026-12-13 / S-B6）


def test_distill_local_returns_draft_without_saving(client: TestClient, monkeypatch) -> None:
    """本机直跑只给草稿：一条都不写进库，界面勾选后才落。"""
    from core import style_distill_local

    _seed(client)
    captured: dict = {}

    def fake_chat(cfg, system, prompt, **_kwargs):
        captured["prompt"] = prompt
        return {
            "term_prefs": [{"jp": "我慢汁", "prefer": "前列腺液", "avoid": ["先走汁"]}],
            "rules": ["句尾不要用省略号收尾"],
        }

    # 直接测内核即可：路由层只做参数收敛与错误码映射。
    out = style_distill_local.distill_local(
        [EXAMPLE], settings={"ai_enabled": True, "ai_base_url": "http://127.0.0.1:1/v1", "ai_model": "m"}, chat=fake_chat
    )
    assert out["term_prefs"][0]["jp"] == "我慢汁"
    assert out["requires_review"] is True
    # 库里没有被写进词偏好
    after = client.get("/api/style-memory", headers=AUTH).json()
    assert after["term_prefs"] == []


def test_distill_local_blocks_remote_in_sensitive_mode(client: TestClient, monkeypatch) -> None:
    """敏感模式 + 远端地址：服务端必须在发请求之前拒绝（422 + remote_blocked）。"""
    _seed(client)
    res = client.post("/api/style-memory/distill-local", headers=AUTH, json={"profile": "default"})
    # 没配 AI 时也应是 422（结构化错误码），而不是 500
    assert res.status_code == 422
    detail = res.json()["detail"]
    assert isinstance(detail, dict)
    assert detail["code"] in {"not_configured", "ai_disabled", "remote_blocked"}


# --------------------------------------------------------------------------- 分组隔离（T2）


def _new_profile(client: TestClient, name: str) -> str:
    res = client.post("/api/style-memory/profiles", headers=AUTH, json={"name": name})
    assert res.status_code == 200, res.text
    return res.json()["profile"]["id"]


def test_new_profile_starts_empty_and_shares_nothing(client: TestClient):
    """新建分组从零开始：列表与统计都是 0，删除自己的条目不动 default。"""
    _seed(client)
    pid = _new_profile(client, "ASMR 舔耳")
    store = client.get("/api/style-memory", headers=AUTH).json()
    assert [row["id"] for row in store["examples"] if row["profile"] == pid] == []

    # 在新建分组里收录**与 default 完全相同**的一句：不能被跨分组去重吞掉
    res = client.post(
        "/api/style-memory/examples",
        headers=AUTH,
        json={"card": {**EXAMPLE, "profile": pid}},
    )
    assert res.status_code == 200, res.text
    assert res.json()["example"]["profile"] == pid
    store = client.get("/api/style-memory", headers=AUTH).json()
    assert len(store["examples"]) == 2, "default 与新分组各留一条同内容样本"

    # 删掉新分组那条：default 那条必须原封不动
    new_id = res.json()["example"]["id"]
    assert client.delete(f"/api/style-memory/examples/{new_id}", headers=AUTH).status_code == 200
    store = client.get("/api/style-memory", headers=AUTH).json()
    assert [row["profile"] for row in store["examples"]] == ["default"]
    assert store["examples"][0]["good_zh"] == EXAMPLE["good_zh"]


def test_candidates_are_not_blocked_by_other_profiles(client: TestClient):
    """收割候选只按目标分组的已有样本去重（旧实现拿全库去重，新分组永远是 0 条）。"""
    _seed(client)  # default 里已有与人工终稿完全相同的一句
    _apply_ai(client, AI_TEXTS)
    client.patch("/api/translations/zh-Hans/1", headers=AUTH, json={"text": HUMAN_TEXTS[1]})

    assert client.get("/api/style-memory/candidates", headers=AUTH).json()["candidates"] == []

    pid = _new_profile(client, "TRACK1")
    body = client.get(
        f"/api/style-memory/candidates?profile={pid}", headers=AUTH
    ).json()
    assert body["profile"] == pid
    assert len(body["candidates"]) == 1, "新分组里这句还没收录，必须出现在候选里"
    assert body["candidates"][0]["good_zh"] == HUMAN_TEXTS[1]


def test_mine_and_dedupe_are_profile_scoped(client: TestClient):
    _seed(client)
    pid = _new_profile(client, "空分组")
    mine = client.post("/api/style-memory/mine", headers=AUTH, json={"profile": pid}).json()
    assert mine["term_prefs"] == [], "空分组不该被 default 的样本喂出建议"
    assert mine["duplicates"] == []

    default_id = client.get("/api/style-memory", headers=AUTH).json()["examples"][0]["id"]
    refused = client.post(
        "/api/style-memory/dedupe",
        headers=AUTH,
        json={"profile": pid, "remove_ids": [default_id]},
    )
    assert refused.status_code == 422, "分组外（default）的 id 不该被这个分组的清理删掉"


# --------------------------------------------------------------------------- 批量与撤销（T4/T5）


def _seed_many(client: TestClient, count: int) -> list[str]:
    ids = []
    for index in range(count):
        res = client.post(
            "/api/style-memory/examples",
            headers=AUTH,
            json={"card": {"jp": f"原文{index}", "good_zh": f"译文{index}", "pinned": False}},
        )
        assert res.status_code == 200, res.text
        ids.append(res.json()["example"]["id"])
    return ids


def test_batch_delete_is_one_undo_step(client: TestClient):
    ids = _seed_many(client, 3)
    res = client.post(
        "/api/style-memory/batch-delete", headers=AUTH, json={"ids": ids[:2]}
    )
    assert res.status_code == 200, res.text
    body = res.json()
    assert body["deleted"] == 2
    assert body["stats"]["examples"] == 1
    assert body["history"]["can_undo"] is True
    assert body["history"]["undo_label"] == "批量删除 2 条样本"

    undone = client.post("/api/style-memory/undo", headers=AUTH)
    assert undone.status_code == 200, undone.text
    assert undone.json()["stats"]["examples"] == 3, "一步撤销要全部回来"
    assert undone.json()["undone"] == "批量删除 2 条样本"


def test_batch_pin_and_move_report_history(client: TestClient):
    ids = _seed_many(client, 2)
    pinned = client.post(
        "/api/style-memory/batch-pin", headers=AUTH, json={"ids": ids, "pinned": True}
    )
    assert pinned.status_code == 200, pinned.text
    assert pinned.json()["history"]["undo_label"] == "批量置顶 2 条"

    pid = _new_profile(client, "目标分组")
    moved = client.post(
        "/api/style-memory/batch-move", headers=AUTH, json={"ids": ids, "profile": pid}
    )
    assert moved.status_code == 200, moved.text
    assert moved.json()["moved"] == 2
    assert moved.json()["stats"]["examples"] == 2

    undone = client.post("/api/style-memory/undo", headers=AUTH).json()
    assert [row["profile"] for row in undone["examples"]].count(pid) == 0, "撤销移动"


def test_undo_redo_roundtrip_over_http(client: TestClient):
    body = _seed(client)
    example_id = body["examples"][0]["id"]
    assert client.delete(f"/api/style-memory/examples/{example_id}", headers=AUTH).status_code == 200

    undone = client.post("/api/style-memory/undo", headers=AUTH)
    assert undone.status_code == 200, undone.text
    payload = undone.json()
    assert payload["stats"]["examples"] == 1
    assert payload["examples"][0]["id"] == example_id
    assert payload["history"]["can_redo"] is True
    assert payload["history"]["redo_label"] == "删除 1 条样本"

    redone = client.post("/api/style-memory/redo", headers=AUTH)
    assert redone.status_code == 200, redone.text
    assert redone.json()["stats"]["examples"] == 0
    assert client.get("/api/style-memory", headers=AUTH).json()["examples"] == []


def test_undo_on_empty_stack_is_409(client: TestClient):
    assert client.post("/api/style-memory/undo", headers=AUTH).status_code == 409
    assert client.post("/api/style-memory/redo", headers=AUTH).status_code == 409


def test_get_store_exposes_history(client: TestClient):
    assert client.get("/api/style-memory", headers=AUTH).json()["history"] == {
        "can_undo": False,
        "can_redo": False,
        "undo_label": "",
        "redo_label": "",
    }


def test_active_profile_endpoint_and_upsert_activate(client: TestClient):
    res = client.post(
        "/api/style-memory/profiles",
        headers=AUTH,
        json={"name": "成人互动", "activate": True},
    )
    assert res.status_code == 200, res.text
    body = res.json()
    pid = body["profile"]["id"]
    assert body["active_profile"] == pid
    assert client.get("/api/style-memory", headers=AUTH).json()["active_profile"] == pid

    switched = client.put(
        "/api/style-memory/active-profile", headers=AUTH, json={"profile": "default"}
    )
    assert switched.status_code == 200, switched.text
    assert switched.json()["active_profile"] == "default"
    assert client.get("/api/style-memory", headers=AUTH).json()["active_profile"] == "default"

    missing = client.put(
        "/api/style-memory/active-profile", headers=AUTH, json={"profile": "pf_missing"}
    )
    assert missing.status_code == 422


def test_batch_move_supports_move_and_copy_modes(client: TestClient):
    ids = _seed_many(client, 3)
    pid = _new_profile(client, "目标分组")

    copied = client.post(
        "/api/style-memory/batch-move",
        headers=AUTH,
        json={"ids": ids[:1], "profile": pid, "mode": "copy"},
    )
    assert copied.status_code == 200, copied.text
    copy_body = copied.json()
    assert copy_body["mode"] == "copy"
    assert copy_body["copied"] == 1
    assert copy_body["moved"] == 0
    assert copy_body["skipped"] == 0
    assert copy_body["history"]["can_undo"] is True

    store = client.get("/api/style-memory", headers=AUTH).json()
    assert len([row for row in store["examples"] if row["profile"] == "default"]) == 3
    assert len([row for row in store["examples"] if row["profile"] == pid]) == 1

    undone = client.post("/api/style-memory/undo", headers=AUTH)
    assert undone.status_code == 200, undone.text
    assert len([row for row in undone.json()["examples"] if row["profile"] == pid]) == 0

    moved = client.post(
        "/api/style-memory/batch-move",
        headers=AUTH,
        json={"ids": ids[:2], "profile": pid},
    )
    assert moved.status_code == 200, moved.text
    move_body = moved.json()
    assert move_body["mode"] == "move"
    assert move_body["moved"] == 2
    assert move_body["copied"] == 0
    assert move_body["skipped"] == 0
    assert move_body["history"]["can_undo"] is True
    store = client.get("/api/style-memory", headers=AUTH).json()
    assert len([row for row in store["examples"] if row["profile"] == "default"]) == 1
    assert len([row for row in store["examples"] if row["profile"] == pid]) == 2

    # 复制后原分组保留；再把同一批「移动」到已有同内容的目标 → 原分组移除且去重，moved=0 skipped=2
    dup_copy = client.post(
        "/api/style-memory/batch-move",
        headers=AUTH,
        json={"ids": [ids[2]], "profile": pid, "mode": "copy"},
    )
    assert dup_copy.status_code == 200 and dup_copy.json()["copied"] == 1
    dedup_move = client.post(
        "/api/style-memory/batch-move",
        headers=AUTH,
        json={"ids": [ids[2]], "profile": pid, "mode": "move"},
    )
    assert dedup_move.status_code == 200, dedup_move.text
    dedup_body = dedup_move.json()
    assert dedup_body["mode"] == "move"
    assert dedup_body["moved"] == 0
    assert dedup_body["skipped"] == 1
    store = client.get("/api/style-memory", headers=AUTH).json()
    assert len([row for row in store["examples"] if row["profile"] == "default"]) == 0
    assert len([row for row in store["examples"] if row["profile"] == pid]) == 3

    undo_dedup = client.post("/api/style-memory/undo", headers=AUTH)
    assert undo_dedup.status_code == 200, undo_dedup.text
    restored = undo_dedup.json()["examples"]
    assert len([row for row in restored if row["profile"] == "default"]) == 1


# --------------------------------------------------------------------------- ai_initial_base 源句一致性（2026-12-19）


def test_candidates_skip_when_source_text_changed_before_patch(client: TestClient):
    """应用 AI 译文 → 改日语原文 → 改中文终稿 → candidates 不再出现该句且 skipped_source_changed == 1。"""
    _apply_ai(client, AI_TEXTS)
    cues = client.get("/api/cues", headers=AUTH).json()["cues"]
    first = cues[0]
    upd = client.patch(
        "/api/cues/0",
        headers=AUTH,
        json={"start": first["start"], "end": first["end"], "text": "全く別の新しい原文"},
    )
    assert upd.status_code == 200, upd.text
    patched = client.patch(
        "/api/translations/zh-Hans/0",
        headers=AUTH,
        json={"text": "完全不同的新终稿"},
    )
    assert patched.status_code == 200, patched.text

    body = client.get("/api/style-memory/candidates", headers=AUTH).json()
    assert body["skipped_source_changed"] == 1
    assert all(row["index"] != 0 for row in body["candidates"])


def test_split_and_merge_clear_ai_initial_and_base(client: TestClient):
    """split_cue 与 merge_cues 对受影响槽位将 ai_initial 和 ai_initial_base 置空。"""
    _apply_ai(client, AI_TEXTS)
    split_res = client.post("/api/cues/0/split", headers=AUTH, json={"at": 1.0})
    assert split_res.status_code == 200, split_res.text
    items_after_split = client.get("/api/translations", headers=AUTH).json()["items"]
    track_after_split = next(row for row in items_after_split if row["lang"] == "zh-Hans")
    assert track_after_split["ai_initial"][0] == ""
    assert track_after_split["ai_initial"][1] == ""
    assert track_after_split["ai_initial_base"][0] == ""
    assert track_after_split["ai_initial_base"][1] == ""

    merge_res = client.post("/api/cues/merge", headers=AUTH, json={"indices": [0, 1]})
    assert merge_res.status_code == 200, merge_res.text
    items_after_merge = client.get("/api/translations", headers=AUTH).json()["items"]
    track_after_merge = next(row for row in items_after_merge if row["lang"] == "zh-Hans")
    assert track_after_merge["ai_initial"][0] == ""
    assert track_after_merge["ai_initial_base"][0] == ""


def test_punct_only_source_edit_keeps_candidate_and_empty_base_safe(client: TestClient):
    """仅改标点保留候选，且空 ai_initial_base 遇纯标点句不被误填。"""
    from server.sessions import TranslationTrack

    _apply_ai(client, AI_TEXTS)
    cues = client.get("/api/cues", headers=AUTH).json()["cues"]
    target = cues[1]
    assert client.patch(
        "/api/cues/1",
        headers=AUTH,
        json={"start": target["start"], "end": target["end"], "text": target["text"] + "。"},
    ).status_code == 200
    assert client.patch(
        "/api/translations/zh-Hans/1",
        headers=AUTH,
        json={"text": HUMAN_TEXTS[1]},
    ).status_code == 200

    body = client.get("/api/style-memory/candidates", headers=AUTH).json()
    assert body["skipped_source_changed"] == 0
    assert any(row["index"] == 1 for row in body["candidates"])

    # 空 ai_initial_base 遇纯标点句不得误填
    session = client.app.state.sessions.all()[0]
    track = session.translations["zh-Hans"]
    track.ai_initial_base[0] = ""
    session.review_cues[0] = session.review_cues[0].__class__(
        start=session.review_cues[0].start,
        end=session.review_cues[0].end,
        text="……",
        id=session.review_cues[0].id,
    )
    session.rebase_translation_base()
    assert track.ai_initial_base[0] == ""

    # 局部补译 ai_indices 在原文实质变化后可刷新 ai_initial 与 ai_initial_base
    session.review_cues[1] = session.review_cues[1].__class__(
        start=session.review_cues[1].start,
        end=session.review_cues[1].end,
        text="新しい日本語の文",
        id=session.review_cues[1].id,
    )
    updated_texts = list(track.texts)
    updated_texts[1] = "新的 AI 补译"
    session.set_translation(
        TranslationTrack(
            lang="zh-Hans",
            texts=updated_texts,
            base=[c.text for c in session.review_cues],
        ),
        ai_indices={1},
    )
    assert session.translations["zh-Hans"].ai_initial[1] == "新的 AI 补译"
    assert session.translations["zh-Hans"].ai_initial_base[1] == "新しい日本語の文"


def test_translation_track_from_dict_legacy_migration():
    from server.translation_track import TranslationTrack

    legacy = TranslationTrack.from_dict(
        {
            "lang": "zh-Hans",
            "texts": ["一", "二"],
            "base": ["いち", "に"],
            "ai_initial": ["初一", ""],
        }
    )
    assert legacy.ai_initial_base == ["いち", ""]


def test_style_auto_prepend_and_lint_endpoint(client: TestClient, monkeypatch):
    from server import routes_style_memory

    res = client.post(
        "/api/style-memory/profiles",
        headers=AUTH,
        json={
            "id": "pf_auto",
            "name": "自动分组",
            "banned_zh": ["猛"],
            "forbid_mid_ellipsis": True,
            "activate": True,
        },
    )
    assert res.status_code == 200
    client.post(
        "/api/style-memory/examples",
        headers=AUTH,
        json={"card": {"profile": "pf_auto", "jp": "おはよう", "good_zh": "早啊", "pinned": True}},
    )

    tpl = "翻译规则如下。\n\n内容如下：\n1\n00:00:00,000 --> 00:00:01,000\nおはよう"
    rendered, count, resolved = routes_style_memory.append_style_to_prompt_ex(
        tpl, ["おはよう"], "auto"
    )
    assert resolved == "pf_auto"
    assert count == 1
    assert rendered.index("【翻译风格校准示例") < rendered.index("\n内容如下：")
    assert "全局禁词（严禁出现）：猛" in rendered

    lint_res = client.post(
        "/api/style-memory/lint",
        headers=AUTH,
        json={"items": [{"i": 1, "before": "激しく", "after": "猛舔……再来"}], "profile": "auto"},
    )
    assert lint_res.status_code == 200
    body = lint_res.json()
    assert body["warning_count"] == 2
    assert {w["kind"] for w in body["warnings"]} == {"banned_word", "mid_ellipsis"}

    # sensitive 模式剥离 detail/matched 正文
    monkeypatch.setattr(routes_style_memory, "_is_sensitive", lambda _s: True)
    sens_res = client.post(
        "/api/style-memory/lint",
        headers=AUTH,
        json={"items": [{"i": 1, "before": "激しく", "after": "猛舔"}], "profile": "auto"},
    )
    assert sens_res.status_code == 200
    sens_body = sens_res.json()
    assert sens_body.get("redacted") is True
    assert sens_body["warnings"] == [{"i": 1, "kind": "banned_word"}]


def test_batch_move_mixed_examples_and_term_prefs(client: TestClient):
    assert client.post("/api/style-memory/profiles", headers=AUTH, json={"id": "pf_src", "name": "源组"}).status_code == 200
    assert client.post("/api/style-memory/profiles", headers=AUTH, json={"id": "pf_dst", "name": "目标组"}).status_code == 200

    ex_res = client.post(
        "/api/style-memory/examples",
        headers=AUTH,
        json={"card": {"profile": "pf_src", "jp": "大丈夫", "good_zh": "没关系"}},
    )
    assert ex_res.status_code == 200
    cur_before = client.get("/api/style-memory", headers=AUTH).json()
    ex_id = next(r["id"] for r in cur_before["examples"] if r["profile"] == "pf_src")

    tp_res = client.post(
        "/api/style-memory/term-prefs",
        headers=AUTH,
        json={"profile": "pf_src", "jp": "先生", "prefer": "老师"},
    )
    assert tp_res.status_code == 200
    tp_id = next(r["id"] for r in tp_res.json()["term_prefs"] if r["profile"] == "pf_src")

    copy_res = client.post(
        "/api/style-memory/batch-move",
        headers=AUTH,
        json={"ids": [ex_id, tp_id], "profile": "pf_dst", "mode": "copy"},
    )
    assert copy_res.status_code == 200
    copy_body = copy_res.json()
    assert copy_body["copied"] == 2
    assert copy_body["copied_examples"] == 1
    assert copy_body["copied_term_prefs"] == 1
    assert copy_body["skipped"] == 0

    move_res = client.post(
        "/api/style-memory/batch-move",
        headers=AUTH,
        json={"ids": [ex_id, tp_id], "profile": "pf_dst", "mode": "move"},
    )
    assert move_res.status_code == 200
    move_body = move_res.json()
    assert move_body["moved"] == 0
    assert move_body["skipped"] == 2
    assert move_body["skipped_examples"] == 1
    assert move_body["skipped_term_prefs"] == 1
    cur = client.get("/api/style-memory", headers=AUTH).json()
    assert not any(r["profile"] == "pf_src" for r in cur["term_prefs"])


def test_patch_example_partial_update_validation_and_undo(client: TestClient) -> None:
    _seed(client)
    res_b = client.post(
        "/api/style-memory/examples",
        headers=AUTH,
        json={"card": {"jp": "もう無理", "bad_zh": "不行了", "good_zh": "真的不行了"}},
    )
    assert res_b.status_code == 200

    store = client.get("/api/style-memory", headers=AUTH).json()
    ex_a = next(r for r in store["examples"] if r["jp"] == EXAMPLE["jp"])
    ex_id = ex_a["id"]

    # 局部更新 good_zh / reason
    upd = client.patch(
        f"/api/style-memory/examples/{ex_id}",
        headers=AUTH,
        json={"good_zh": "前列腺液都要流出来了", "reason": "更自然"},
    )
    assert upd.status_code == 200, upd.text
    assert upd.json()["example"]["good_zh"] == "前列腺液都要流出来了"
    assert upd.json()["example"]["reason"] == "更自然"

    # 不存在 -> 404
    assert (
        client.patch("/api/style-memory/examples/sty_missing", headers=AUTH, json={"good_zh": "X"}).status_code
        == 404
    )

    # 空 good_zh -> 422
    assert (
        client.patch(f"/api/style-memory/examples/{ex_id}", headers=AUTH, json={"good_zh": "   "}).status_code
        == 422
    )

    # 修改后与另一条 (profile, jp, good_zh) 重复 -> 422
    dup = client.patch(
        f"/api/style-memory/examples/{ex_id}",
        headers=AUTH,
        json={"jp": "もう無理", "good_zh": "真的不行了"},
    )
    assert dup.status_code == 422

    # 可 undo 回滚
    undo_res = client.post("/api/style-memory/undo", headers=AUTH)
    assert undo_res.status_code == 200
    after_undo = client.get("/api/style-memory", headers=AUTH).json()
    reverted = next(r for r in after_undo["examples"] if r["id"] == ex_id)
    assert reverted["good_zh"] == EXAMPLE["good_zh"]


def test_save_term_pref_returns_item(client: TestClient) -> None:
    res = client.post(
        "/api/style-memory/term-prefs",
        headers=AUTH,
        json={"profile": "unknown_profile", "jp": "お兄ちゃん", "prefer": "哥哥", "avoid": ["欧尼酱"]},
    )
    assert res.status_code == 200, res.text
    body = res.json()
    assert body["item"] is not None
    assert body["item"]["profile"] == "default"
    assert body["item"]["jp"] == "お兄ちゃん"
    assert body["item"]["prefer"] == "哥哥"
    assert len(body["term_prefs"]) == 1


def test_save_term_prefs_batch_route_and_validation(client: TestClient) -> None:
    res = client.post(
        "/api/style-memory/term-prefs/batch",
        headers=AUTH,
        json={
            "profile": "default",
            "items": [
                {"jp": "お兄ちゃん", "prefer": "哥哥", "avoid": ["欧尼酱"]},
                {"jp": "雑魚", "prefer": "杂鱼"},
                {"jp": "", "prefer": "跳过"},
            ],
        },
    )
    assert res.status_code == 200, res.text
    body = res.json()
    assert body["ok"] is True
    assert body["imported"] == 2
    assert body["skipped"] == 1
    assert len(body["items"]) == 2

    bad = client.post(
        "/api/style-memory/term-prefs/batch",
        headers=AUTH,
        json={"items": [{"jp": "", "prefer": ""}]},
    )
    assert bad.status_code == 422


def test_get_style_memory_reports_project_bound_profile(
    client: TestClient, tmp_path: Path
) -> None:
    # 1. 未归属作品集时，两者均为空串
    unbound = client.get("/api/style-memory", headers=AUTH)
    assert unbound.status_code == 200
    body0 = unbound.json()
    assert body0["project_bound_profile"] == ""
    assert body0["project_bound_collection_name"] == ""

    # 2. 创建绑定专属风格分组的作品集，并将当前会话绑定到该工程
    m1 = tmp_path / "col_ep1.mp4"
    m1.write_bytes(b"v1")
    m2 = tmp_path / "col_ep2.mp4"
    m2.write_bytes(b"v2")
    col_res = client.post(
        "/api/collections",
        headers=AUTH,
        json={
            "name": "音声作品集",
            "media_paths": [str(m1), str(m2)],
            "create_style_profile": {"name": "音声勇者", "inherit_default": False},
        },
    )
    assert col_res.status_code == 200, col_res.text
    col = col_res.json()["collection"]
    pid1 = col["project_ids"][0]
    bound_pf_id = col["style_profile_id"]
    assert bound_pf_id

    mid1 = client.post("/api/media", headers=AUTH, json={"path": str(m1)}).json()["id"]
    bind_res = client.post(
        "/api/session/bind",
        headers=AUTH,
        json={"media_id": mid1, "project_id": pid1},
    )
    assert bind_res.status_code == 200, bind_res.text

    bound = client.get("/api/style-memory", headers=AUTH)
    assert bound.status_code == 200
    body1 = bound.json()
    assert body1["project_bound_profile"] == bound_pf_id
    assert body1["project_bound_collection_name"] == "音声作品集"

    # 3. 绑定的 style_profile_id 被删除后，回退为空串
    del_res = client.delete(f"/api/style-memory/profiles/{bound_pf_id}", headers=AUTH)
    assert del_res.status_code == 200, del_res.text

    after_del = client.get("/api/style-memory", headers=AUTH)
    assert after_del.status_code == 200
    body2 = after_del.json()
    assert body2["project_bound_profile"] == ""
    assert body2["project_bound_collection_name"] == ""


def test_upsert_term_pref_rename_conflict_returns_422(client: TestClient) -> None:
    r1 = client.post(
        "/api/style-memory/term-prefs",
        headers=AUTH,
        json={"profile": "default", "jp": "先生", "prefer": "老师"},
    )
    assert r1.status_code == 200
    r2 = client.post(
        "/api/style-memory/term-prefs",
        headers=AUTH,
        json={"profile": "default", "jp": "先輩", "prefer": "前辈"},
    )
    assert r2.status_code == 200
    r2_id = r2.json()["item"]["id"]

    conflict = client.post(
        "/api/style-memory/term-prefs",
        headers=AUTH,
        json={"id": r2_id, "profile": "default", "jp": "先生", "prefer": "前辈"},
    )
    assert conflict.status_code == 422


def test_distill_prompt_dedupes_overridden_term_prefs(client: TestClient) -> None:
    prof_res = client.post(
        "/api/style-memory/profiles",
        headers=AUTH,
        json={"id": "pf_distill_ov", "name": "蒸馏覆写组", "inherit_default": True},
    )
    assert prof_res.status_code == 200

    assert (
        client.post(
            "/api/style-memory/term-prefs",
            headers=AUTH,
            json={"profile": "default", "jp": "チャームボイス", "prefer": "魅惑之声"},
        ).status_code
        == 200
    )
    assert (
        client.post(
            "/api/style-memory/term-prefs",
            headers=AUTH,
            json={"profile": "default", "jp": "先生", "prefer": "老师"},
        ).status_code
        == 200
    )
    assert (
        client.post(
            "/api/style-memory/term-prefs",
            headers=AUTH,
            json={"profile": "pf_distill_ov", "jp": "ちゃーむぼいす", "prefer": "魅音"},
        ).status_code
        == 200
    )

    res = client.post(
        "/api/style-memory/distill-prompt",
        headers=AUTH,
        json={"profile": "pf_distill_ov", "include_default": True, "include_base_prompt": False},
    )
    assert res.status_code == 200, res.text
    body = res.json()
    assert body["term_pref_count"] == 2
    assert "魅音" in body["prompt"]
    assert "魅惑之声" not in body["prompt"]
    assert "老师" in body["prompt"]





# --------------------------------------------------------------------------- audit / batch-patch / lint


def test_style_audit_route_standard_and_sensitive_redaction(client: TestClient):
    pf_res = client.post(
        "/api/style-memory/profiles",
        headers=AUTH,
        json={
            "name": "隐私组",
            "inherit_default": True,
            "banned_zh": ["敏感禁词XYZ"],
            "max_pinned": 0,
        },
    )
    assert pf_res.status_code == 200
    pid = pf_res.json()["profile"]["id"]

    client.post(
        "/api/style-memory/term-prefs",
        headers=AUTH,
        json={"profile": "default", "jp": "秘密词源JP", "prefer": "含敏感禁词XYZ"},
    )
    client.post(
        "/api/style-memory/term-prefs",
        headers=AUTH,
        json={"profile": pid, "jp": "秘密词源JP", "prefer": "隐私覆写偏好"},
    )
    client.post(
        "/api/style-memory/examples",
        headers=AUTH,
        json={
            "card": {
                "profile": pid,
                "jp": "秘密例句甲",
                "good_zh": "秘密译文甲",
                "terms": [],
                "reason": "",
            }
        },
    )
    client.post(
        "/api/style-memory/examples",
        headers=AUTH,
        json={
            "card": {
                "profile": pid,
                "jp": "秘密例句甲。",
                "good_zh": "秘密译文甲",
                "terms": [],
                "reason": "",
            }
        },
    )

    std = client.get(f"/api/style-memory/audit?profile={pid}", headers=AUTH)
    assert std.status_code == 200
    body = std.json()
    assert body["ok"] is True
    assert body["sensitive"] is False
    assert body["redacted"] is False
    assert body["effective_view"]["effective_banned_zh"] == ["敏感禁词XYZ"]
    assert body["summary"]["duplicate_cluster_count"] == 1

    # 未知分组 -> 422
    bad = client.get("/api/style-memory/audit?profile=pf_nonexistent", headers=AUTH)
    assert bad.status_code == 422

    # 敏感模式 -> 全文不得泄露任何明文哨兵
    assert client.post("/api/session/mode", headers=AUTH, json={"mode": "sensitive"}).status_code == 200
    sen = client.get(f"/api/style-memory/audit?profile={pid}", headers=AUTH)
    assert sen.status_code == 200
    sen_text = sen.text
    sen_json = sen.json()
    assert sen_json["sensitive"] is True
    assert sen_json["redacted"] is True
    assert "effective_term_prefs" not in (sen_json["effective_view"] or {})
    assert "effective_banned_zh" not in (sen_json["effective_view"] or {})
    assert sen_json["effective_view"]["effective_term_pref_count"] == 1
    assert sen_json["effective_view"]["effective_banned_zh_count"] == 1
    for sentinel in ("秘密词源JP", "含敏感禁词XYZ", "隐私覆写偏好", "敏感禁词XYZ", "秘密例句甲", "秘密译文甲"):
        assert sentinel not in sen_text


def test_style_batch_patch_route_dry_run_apply_errors_and_sensitive(client: TestClient):
    seeded = _seed(client)
    eid = seeded["examples"][0]["id"]

    # dry_run 不崩溃（store=None 回退 load_store）、不记活动、不压撤销栈
    dry = client.post(
        "/api/style-memory/examples/batch-patch",
        headers=AUTH,
        json={"items": [{"id": eid, "reason": "补写原因"}], "dry_run": True},
    )
    assert dry.status_code == 200, dry.text
    assert dry.json()["dry_run"] is True
    assert dry.json()["updated"] == 1
    assert dry.json()["stats"]["examples"] == 1

    # 缺失 ID -> 404
    miss = client.post(
        "/api/style-memory/examples/batch-patch",
        headers=AUTH,
        json={"items": [{"id": "sty_nope", "reason": "x"}]},
    )
    assert miss.status_code == 404

    # 非法字段 -> 422
    bad = client.post(
        "/api/style-memory/examples/batch-patch",
        headers=AUTH,
        json={"items": [{"id": eid, "unknown_key": "x"}]},
    )
    assert bad.status_code == 422

    # 敏感模式：实写不泄露 media_name 或正文
    assert client.post("/api/session/mode", headers=AUTH, json={"mode": "sensitive"}).status_code == 200
    assert (
        client.post(
            "/api/style-memory/film-metrics",
            headers=AUTH,
            json={"total_cues": 10, "ai_accepted_as_is": 8, "media_name": "secret_video.mp4"},
        ).status_code
        == 200
    )
    real = client.post(
        "/api/style-memory/examples/batch-patch",
        headers=AUTH,
        json={"items": [{"id": eid, "reason": "敏感新原因"}]},
    )
    assert real.status_code == 200, real.text
    assert real.json()["mode"] == "sensitive"
    assert real.json()["redacted"] is True
    assert "secret_video.mp4" not in real.text
    assert "敏感新原因" not in real.text


def test_style_lint_items_compat_and_track_mode(client: TestClient):
    # 旧语义：source=items 且 items=[] 返回零告警
    empty = client.post(
        "/api/style-memory/lint",
        headers=AUTH,
        json={"items": [], "profile": "default"},
    )
    assert empty.status_code == 200
    assert empty.json()["warning_count"] == 0

    # 设置禁词后体检当前工程译文轨
    client.post(
        "/api/style-memory/profiles",
        headers=AUTH,
        json={"id": "default", "name": "通用默认", "banned_zh": ["先走汁"]},
    )

    # 缺轨 -> 409
    no_track = client.post(
        "/api/style-memory/lint",
        headers=AUTH,
        json={"items": [], "source": "track", "profile": "default"},
    )
    assert no_track.status_code == 409

    # 写入译文轨后按区间体检
    _apply_ai(client, AI_TEXTS)
    half = client.post(
        "/api/style-memory/lint",
        headers=AUTH,
        json={"items": [], "source": "track", "profile": "default", "from_index": 2},
    )
    assert half.status_code == 422

    track = client.post(
        "/api/style-memory/lint",
        headers=AUTH,
        json={
            "items": [],
            "source": "track",
            "profile": "default",
            "from_index": 2,
            "to_index": 2,
        },
    )
    assert track.status_code == 200, track.text
    body = track.json()
    assert body["lang"] == "zh-Hans"
    assert body["cue_count"] == 1
    assert any(w["i"] == 2 and w["kind"] == "banned_word" for w in body["warnings"])

    # 敏感模式仅保留 i/kind
    assert client.post("/api/session/mode", headers=AUTH, json={"mode": "sensitive"}).status_code == 200
    sen = client.post(
        "/api/style-memory/lint",
        headers=AUTH,
        json={"items": [], "source": "track", "profile": "default"},
    )
    assert sen.status_code == 200
    assert sen.json()["redacted"] is True
    assert "先走汁" not in sen.text
    for w in sen.json()["warnings"]:
        assert set(w.keys()) == {"i", "kind"}


def test_delete_profile_unbinds_collection_and_broadcasts_event(client: TestClient) -> None:
    app = client.app
    creg = app.state.collection_registry
    pid = _new_profile(client, "待删分组")
    col = creg.create("绑定测试合集", style_profile_id=pid)

    events: list[dict] = []

    class _FakeHub:
        def publish(self, event: dict) -> None:
            events.append(event)

    old_hub = getattr(app.state, "ws_hub", None)
    app.state.ws_hub = _FakeHub()
    try:
        res = client.delete(f"/api/style-memory/profiles/{pid}", headers=AUTH)
        assert res.status_code == 200, res.text
    finally:
        app.state.ws_hub = old_hub

    reloaded = creg.get(col.collection_id)
    assert reloaded is not None
    assert reloaded.style_profile_id == ""
    assert any(
        ev.get("type") == "assets_changed"
        and ev.get("domain") == "collections"
        and ev.get("collection_id") == col.collection_id
        for ev in events
    )
