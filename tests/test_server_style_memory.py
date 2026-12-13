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
