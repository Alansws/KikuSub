"""翻译风格记忆库内核（`core/translation_style.py`）。

覆盖执行方案 §4.1–4.3 的四块纯逻辑：

1. 落盘（0600 / `.bak` / 单条 upsert 不重复）；
2. 批量文本解析（全角分号 / 半角 / Tab / 竖线、两列）；
3. 差异候选（AI 初译 vs 人工终稿）——只改标点不算、已入库不重复、通过率算法；
4. 动态召回与预算（黄金置顶 > 词偏好 > 相关分；硬截断条数与字符数）与示范块格式。
"""

from __future__ import annotations

import json
import stat
from pathlib import Path

import pytest

from core import translation_style as style
from core import translation_style_history as style_history


@pytest.fixture()
def store(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    path = tmp_path / "translation_style.json"
    monkeypatch.setenv("KIKUSUB_STYLE_MEMORY_PATH", str(path))
    return path


def _example(**overrides) -> dict:
    row = {
        "jp": "我慢汁出ちゃってるなの？",
        "bad_zh": "先走汁都流出来啦？",
        "good_zh": "前列腺液都流出来了？",
        "terms": ["我慢汁"],
        "pinned": True,
    }
    row.update(overrides)
    return row


# --------------------------------------------------------------------------- 落盘


def test_upsert_example_roundtrip_and_idempotent(store: Path):
    first = style.upsert_example(_example())
    assert len(first["examples"]) == 1
    example = first["examples"][0]
    assert example["id"].startswith("sty_")
    assert stat.S_IMODE(store.stat().st_mode) == 0o600

    again = style.upsert_example(_example(meaning="x"))
    assert len(again["examples"]) == 1, "同内容重复收录不该变成两条"
    assert again["examples"][0]["id"] == example["id"]


def test_backup_keeps_previous_non_empty_store(store: Path):
    style.upsert_example(_example())
    backup = store.with_name("translation_style.json.bak")
    assert not backup.exists()
    first = store.read_text(encoding="utf-8")
    style.upsert_example({"jp": "ちんぽ汁溜まってる?", "good_zh": "精液攒了好多吧？"})
    assert backup.read_text(encoding="utf-8") == first


def test_default_profile_cannot_be_deleted(store: Path):
    style.upsert_example(_example())
    with pytest.raises(ValueError):
        style.delete_profile("default")
    keep = style.delete_profile("nope")
    assert [row["id"] for row in keep["profiles"]] == ["default"]


def test_terms_and_profiles(store: Path):
    saved = style.upsert_profile({"name": "成人互动"})
    custom = saved["profiles"][-1]
    assert custom["id"].startswith("pf_")
    row = style.upsert_term_pref(
        {"profile": custom["id"], "jp": "我慢汁", "prefer": "前列腺液", "avoid": ["先走汁"]}
    )
    assert row["term_prefs"][0]["prefer"] == "前列腺液"
    # 同词同分组再写一次 = 更新，不新增
    row = style.upsert_term_pref(
        {"profile": custom["id"], "jp": "我慢汁", "prefer": "前列腺液"}
    )
    assert len(row["term_prefs"]) == 1


# --------------------------------------------------------------------------- 解析


def test_parse_triplet_text_supports_all_separators():
    text = "\n".join(
        [
            "# 注释",
            "原文一；错译一；好译一",
            "原文二;bad;good",
            "原文三\t\t只有两列",
            "原文四|错|对",
            "",
        ]
    )
    rows = style.parse_triplet_text(text)
    assert [(row["jp"], row["bad_zh"], row["good_zh"]) for row in rows] == [
        ("原文一", "错译一", "好译一"),
        ("原文二", "bad", "good"),
        ("原文三", "", "只有两列"),
        ("原文四", "错", "对"),
    ]


def test_import_triplets_reports_imported_and_skipped(store: Path):
    text = "一；错；好\n二；错；好\n一；错；好\n缺一行\n"
    first = style.import_triplets(text)
    assert first["imported"] == 2
    assert first["count"] == 2
    again = style.import_triplets(text)
    assert again["imported"] == 0
    # 解析出的三行全部是「已存在」；没有分隔符的那一行根本不算候选。
    assert again["skipped"] == len(style.parse_triplet_text(text)) == 3


# --------------------------------------------------------------------------- 候选


class _Cue:
    def __init__(self, text: str) -> None:
        self.text = text


def test_extract_diff_candidates_filters_punctuation_only_and_known():
    cues = [_Cue("おはよう"), _Cue("我慢汁出ちゃってるなの？"), _Cue("またね")]
    ai = ["早上好。", "先走汁都流出来啦？", ""]
    current = ["早上好", "前列腺液都流出来了？", "再见"]
    result = style.extract_diff_candidates(
        cues,
        ai,
        current,
        existing_examples=[{"jp": "我慢汁出ちゃってるなの？", "good_zh": "前列腺液都流出来了？"}],
    )
    assert result["total"] == 3
    assert result["with_ai"] == 2
    assert result["accepted"] == 1, "只改标点的那句算通过"
    assert result["candidates"] == [], "已入库的样本不再作为候选"
    assert result["pass_rate"] == 0.5

    fresh = style.extract_diff_candidates(cues, ai, current)
    assert len(fresh["candidates"]) == 1
    candidate = fresh["candidates"][0]
    assert candidate["bad_zh"] == "先走汁都流出来啦？"
    assert candidate["good_zh"] == "前列腺液都流出来了？"


def test_extract_diff_candidates_skips_untranslated_positions():
    cues = [_Cue("一"), _Cue("二")]
    result = style.extract_diff_candidates(cues, ["ai one", "ai two"], ["", "终稿"])
    assert result["with_ai"] == 2
    assert result["accepted"] == 0
    assert [row["index"] for row in result["candidates"]] == [1]


# --------------------------------------------------------------------------- 召回


def test_select_for_batch_pins_term_prefs_and_budget(store: Path):
    style.upsert_example(_example())  # pinned
    style.upsert_example(
        {
            "jp": "すっごい立ってるわ",
            "bad_zh": "翘得好厉害呀",
            "good_zh": "勃起得好厉害",
            "terms": ["立ってる"],
        }
    )
    style.upsert_example({"jp": "全然関係ない", "good_zh": "完全无关"})
    style.upsert_term_pref({"jp": "立ってる", "prefer": "勃起"})

    selection = style.select_for_batch(["すっごい立ってるわ、見て"], max_total=3)
    ids = [row["id"] for row in selection["examples"]]
    assert selection["pinned"] == 1
    assert len(ids) <= 3
    assert selection["term_prefs"][0]["prefer"] == "勃起"
    assert selection["examples"][0]["pinned"] is True
    assert any("立ってる" in row["jp"] for row in selection["examples"])
    assert selection["chars"] > 0
    # 预算硬截断：哪怕库很大也只输出 max_total 条
    assert len(selection["examples"]) <= 3


def test_select_for_batch_respects_char_budget(store: Path):
    for index in range(6):
        style.upsert_example(
            {
                "jp": f"ぴったりな長いセリフ{index}",
                "good_zh": "很长的中文译文" * 6,
                "pinned": True,
            }
        )
    selection = style.select_for_batch([], max_total=6, max_chars=200)
    assert selection["truncated"] is True
    assert selection["chars"] <= 200


def test_format_style_block_shape(store: Path):
    style.upsert_example(_example())
    style.upsert_term_pref({"jp": "我慢汁", "prefer": "前列腺液", "avoid": ["先走汁"]})
    selection = style.select_for_batch(["我慢汁出ちゃってるなの？"])
    block = style.format_style_block(selection)
    assert block.startswith(style.STYLE_BLOCK_TITLE)
    assert "词汇偏好：我慢汁 → 前列腺液" in block
    assert "✕ 避免：" in block and "✓ 理想：" in block
    assert style.format_style_block({"examples": [], "term_prefs": []}) == ""


def test_preview_and_distill(store: Path):
    style.upsert_example(_example())
    preview = style.format_preview(style.select_for_batch(["我慢汁"]))
    assert preview["count"] >= 1 and preview["pinned"] >= 1
    prompt = style.build_distill_prompt(
        style.load_store()["examples"],
        base_prompt="把日语字幕译成简体中文",
        profile_name="通用默认",
    )
    assert "翻译 V1" in prompt or "翻译提示词 V1" in prompt
    assert "我慢汁出ちゃってるなの？" in prompt
    assert "硬性用词对照表" in prompt


def test_export_payload_formats(store: Path):
    style.upsert_example(_example())
    store_data = style.load_store()
    assert json.loads(style.export_payload(store_data, "json"))["examples"]
    tsv = style.export_payload(store_data, "tsv")
    assert tsv.startswith("原文\tAI 初译\t我的理想译文")
    md = style.export_payload(store_data, "md")
    assert "| 原文 | AI 初译 | 我的理想译文 | 备注 |" in md
    with pytest.raises(ValueError):
        style.export_payload(store_data, "xml")


def test_record_film_metrics_upserts_by_media(store: Path):
    first = style.record_film_metrics(
        {"media_key": "k1", "media_name": "a.mp4", "total_cues": 100, "ai_accepted_as_is": 80}
    )
    assert first["film_metrics"][0]["pass_rate"] == 0.8
    second = style.record_film_metrics(
        {"media_key": "k1", "media_name": "a.mp4", "total_cues": 100, "ai_accepted_as_is": 90}
    )
    assert len(second["film_metrics"]) == 1
    assert second["film_metrics"][0]["pass_rate"] == 0.9


def test_run_translate_injects_style_block_per_chunk(store: Path, monkeypatch):
    """自动 API 翻译：给了 style_profile 才注入，且注入在 JSON 载荷之后。"""
    import json as _json

    from core import ai_client as client
    from core import ai_translate as tr

    style.upsert_example(_example())
    seen: list[str] = []

    def chat(cfg, system, user, **kw):
        if "术语整理员" in system:
            return {"glossary": []}
        seen.append(user)
        payload = _json.loads(user.split("\n\n" + style.STYLE_BLOCK_TITLE)[0])
        return {
            "items": [
                {"i": item["i"], "text": f"译[{item['text']}]", "note": ""}
                for item in payload["items"]
            ]
        }

    monkeypatch.setattr(tr.client, "chat_json", chat)
    cfg = client.AiConfig(base_url="https://api.example.com", model="m", api_key="k")

    tr.run_translate(["我慢汁出ちゃってるなの？"], cfg, dst_lang="zh-Hans", style_profile="default")
    assert seen and style.STYLE_BLOCK_TITLE in seen[-1]
    assert "✓ 理想：前列腺液都流出来了？" in seen[-1]

    seen.clear()
    tr.run_translate(["我慢汁出ちゃってるなの？"], cfg, dst_lang="zh-Hans")
    assert seen and style.STYLE_BLOCK_TITLE not in seen[-1]


# --------------------------------------------------------------------------- W2-1/W2-2 回归
#
# 这三条锁的是「加入库失败」那笔真 bug 的两个侧面：口径不一致（fold vs _clip）与
# 靠反查猜「刚写进去的是哪条」。都必须是纯内核可复现的，不依赖 HTTP。


def test_fold_collapses_whitespace_like_clip(store: Path):
    """`fold()` 必须与 `_clip()` 同源：双空格 / Tab / 换行 / 全角空格全部等价。

    用户原句 `やばい すごい出ちゃう…やばい  やばやばやば` 里有两个连续半角空格；
    旧 `fold()` 只做 NFKC + strip，于是「刚输入的双空格」与「磁盘上已折叠成单空格
    的同一条」算不出相等，upsert 反查不到 → 接口回 `example: null` → 前端静默失败。
    """
    canonical = style.fold("やばい やばやばやば")
    for variant in (
        "やばい  やばやばやば",
        "やばい\tやばやばやば",
        "やばい\nやばやばやば",
        "やばい　やばやばやば",
        "  やばい   やばやばやば  ",
    ):
        assert style.fold(variant) == canonical, variant


def test_upsert_example_with_item_returns_row_and_action(store: Path):
    """写进去的是哪条，直接由返回值给出（不再靠 fold 反查）。"""
    _store, saved, action = style.upsert_example_with_item(_example())
    assert action == "created"
    assert saved["id"].startswith("sty_")
    assert saved["jp"] == "我慢汁出ちゃってるなの？"

    # 同内容再提交：不新增，action 变成 updated，id 不变
    _store2, again, action2 = style.upsert_example_with_item(
        _example(reason="直白度对齐")
    )
    assert action2 == "updated"
    assert again["id"] == saved["id"]
    assert again["reason"] == "直白度对齐"
    assert len(style.load_store()["examples"]) == 1


def test_upsert_example_with_item_handles_double_space_input(store: Path):
    """双空格原句：落盘折叠成单空格，但返回值必须非空且 id 稳定。"""
    _store, saved, _action = style.upsert_example_with_item(
        {"jp": "やばい すごい出ちゃう…やばい  やばやばやば", "good_zh": "不行，真的要射了"}
    )
    assert saved["jp"] == "やばい すごい出ちゃう…やばい やばやばやば"
    _store2, again, action = style.upsert_example_with_item(
        {"jp": "やばい すごい出ちゃう…やばい やばやばやば", "good_zh": "不行，真的要射了"}
    )
    assert action == "updated"
    assert again["id"] == saved["id"]
    assert len(style.load_store()["examples"]) == 1


def test_bump_used_only_touches_given_ids(store: Path):
    """`used_count` 只推进真正被注入的样本（W2-2 闭环）。"""
    _s1, first, _a1 = style.upsert_example_with_item(_example())
    _s2, second, _a2 = style.upsert_example_with_item(
        _example(jp="すっごい立ってるわ", good_zh="勃起得好厉害")
    )
    assert style.bump_used([first["id"]]) == 1
    rows = {row["id"]: row for row in style.load_store()["examples"]}
    assert rows[first["id"]]["used_count"] == 1
    assert rows[second["id"]]["used_count"] == 0
    # 空列表不该产生任何写盘副作用
    assert style.bump_used([]) == 0
    assert style.bump_used(["sty_不存在"]) == 0


def test_run_translate_bumps_used_count_of_injected_examples(store: Path, monkeypatch):
    """真正发出翻译请求并校验通过 → 命中样本 used_count +1（预览不推进）。"""
    import json as _json

    from core import ai_client as client
    from core import ai_translate as tr

    _store, saved, _action = style.upsert_example_with_item(_example())

    def chat(cfg, system, user, **kw):
        if "术语整理员" in system:
            return {"glossary": []}
        payload = _json.loads(user.split("\n\n" + style.STYLE_BLOCK_TITLE)[0])
        return {
            "items": [
                {"i": item["i"], "text": f"译[{item['text']}]", "note": ""}
                for item in payload["items"]
            ]
        }

    monkeypatch.setattr(tr.client, "chat_json", chat)
    cfg = client.AiConfig(base_url="https://api.example.com", model="m", api_key="k")

    tr.run_translate(["我慢汁出ちゃってるなの？"], cfg, dst_lang="zh-Hans", style_profile="default")
    rows = {row["id"]: row for row in style.load_store()["examples"]}
    assert rows[saved["id"]]["used_count"] == 1

    # 不给 style_profile：没有任何样本被注入，used_count 不动
    tr.run_translate(["我慢汁出ちゃってるなの？"], cfg, dst_lang="zh-Hans")
    rows = {row["id"]: row for row in style.load_store()["examples"]}
    assert rows[saved["id"]]["used_count"] == 1


# --------------------------------------------------------------------------- 本地短批打包（2026-12-13 / S-B1）

#: 本地短批专用的种子：一条词偏好 + 一条黄金置顶 + 两条普通样本。
LOCAL_SEED = {
    "version": 1,
    "active_profile": "default",
    "profiles": [
        {"id": "default", "name": "通用默认", "description": "", "max_inject": 12, "max_pinned": 5}
    ],
    "examples": [
        {
            "id": "sty_pin",
            "jp": "すっごい立ってるわ",
            "bad_zh": "翘得好厉害呀",
            "good_zh": "勃起得好厉害",
            "pinned": True,
            "used_count": 0,
        },
        {
            "id": "sty_plain1",
            "jp": "気持ちいい",
            "bad_zh": "爽",
            "good_zh": "舒服",
            "used_count": 0,
        },
        {
            "id": "sty_plain2",
            "jp": "焦らす",
            "bad_zh": "吊足胃口",
            "good_zh": "挑逗",
            "used_count": 0,
        },
    ],
    "term_prefs": [
        {"id": "tp_1", "profile": "default", "jp": "我慢", "prefer": "忍耐", "avoid": ["憋"]}
    ],
    "film_metrics": [],
}


@pytest.fixture()
def local_store(store: Path):
    store.write_text(json.dumps(LOCAL_SEED, ensure_ascii=False), encoding="utf-8")
    return store


@pytest.mark.parametrize(
    "context,expected",
    [
        (2048, (3, 400)),
        (4096, (6, 800)),
        (8192, (10, 1400)),
        (16384, (10, 1400)),
        (0, (3, 400)),
    ],
)
def test_local_batch_budget_follows_context_tier(context, expected):
    assert style.local_batch_budget(context) == expected


def test_fixed_style_prefix_is_byte_identical_across_calls(local_store: Path):
    """Prefix Cache 的全部前提：同一份固定前缀必须字节级不变。"""
    first = style.build_fixed_style_prefix("default")
    second = style.build_fixed_style_prefix("default")
    assert first == second
    assert first.strip(), "有词偏好与置顶示例时不该是空块"
    assert "我慢 → 忍耐" in first
    assert "すっごい立ってるわ" in first


def test_fixed_style_prefix_excludes_dynamic_examples(local_store: Path):
    """非置顶示例是**每批动态**的，绝不能进固定前缀（否则缓存必然失效）。"""
    fixed = style.build_fixed_style_prefix("default")
    assert "気持ちいい" not in fixed
    assert "焦らす" not in fixed


def test_fixed_style_prefix_empty_without_content(store: Path):
    assert style.build_fixed_style_prefix("default") == ""


def test_local_dynamic_block_only_has_unpinned(local_store: Path):
    selection = style.select_for_batch(
        ["気持ちいい"], profile="default", max_total=6, max_chars=800
    )
    block = style.format_local_dynamic_block(selection)
    assert "気持ちいい" in block
    # 置顶示例已经在固定前缀里，动态块不能再复述一遍（同一份内容出现两次浪费上下文）
    assert "すっごい立ってるわ" not in block


def test_local_selection_respects_tier_budget(local_store: Path):
    """2048 档位只给 3 条 / 400 字符：本地小上下文里示范不能挤掉正文。"""
    texts = [f"テスト台詞{i}番目" for i in range(30)]
    tight = style.local_selection(texts, profile="default", context=2048)
    loose = style.local_selection(texts, profile="default", context=8192)
    assert tight["chars"] <= 400
    assert loose["chars"] >= tight["chars"]


def test_local_selection_never_pulls_pinned(local_store: Path):
    """置顶示例走固定前缀，动态召回里 `max_pinned=0`。"""
    selection = style.local_selection(["すっごい立ってるわ"], profile="default", context=4096)
    assert all(not row["pinned"] for row in selection["examples"])


# --------------------------------------------------------------------------- 分组强隔离（2026-12-13 / S-B5）


def _two_profile_store(store: Path) -> None:
    store.write_text(
        json.dumps(
            {
                "version": 1,
                "active_profile": "default",
                "profiles": [
                    {"id": "default", "name": "通用默认", "description": ""},
                    {"id": "pf_asmr", "name": "ASMR 舔耳", "description": ""},
                ],
                "examples": [
                    {
                        "id": "sty_adult",
                        "profile": "default",
                        "jp": "自分でおちんぽつ出る汁",
                        "bad_zh": "x",
                        "good_zh": "不能让肉棒射出来",
                    },
                    {
                        "id": "sty_asmr",
                        "profile": "pf_asmr",
                        "jp": "くっぽりと耳奥舐めて",
                        "bad_zh": "y",
                        "good_zh": "含住耳道最里面舔",
                    },
                ],
                "term_prefs": [],
                "film_metrics": [],
            },
            ensure_ascii=False,
        ),
        encoding="utf-8",
    )


def test_custom_profile_does_not_inherit_default_by_default(store: Path):
    """用户实测的串味：`GVH-710` 的露骨台词混进 `TRACK1` 舔耳。

    旧实现写死 `profile in {pid, "default"}`，新建分组也甩不掉 default 的内容。
    """
    _two_profile_store(store)
    selection = style.select_for_batch(["くっぽりと耳奥"], profile="pf_asmr")
    ids = {row["id"] for row in selection["examples"]}
    assert "sty_asmr" in ids
    assert "sty_adult" not in ids, "自定义分组默认不继承 default"


def test_custom_profile_can_opt_in_to_inherit(store: Path):
    _two_profile_store(store)
    payload = json.loads(store.read_text(encoding="utf-8"))
    payload["profiles"][1]["inherit_default"] = True
    store.write_text(json.dumps(payload, ensure_ascii=False), encoding="utf-8")
    selection = style.select_for_batch(["くっぽりと耳奥"], profile="pf_asmr")
    ids = {row["id"] for row in selection["examples"]}
    assert {"sty_asmr", "sty_adult"} <= ids


def test_default_profile_never_pulls_custom_groups(store: Path):
    _two_profile_store(store)
    selection = style.select_for_batch(["おちんぽ"], profile="default")
    ids = {row["id"] for row in selection["examples"]}
    assert ids == {"sty_adult"}


def test_old_store_without_inherit_default_key_still_reads(store: Path):
    """老 JSON 没有 `inherit_default`：自定义分组一律按强隔离处理（不能默认打开）。"""
    _two_profile_store(store)
    payload = style.load_store()
    asmr = next(row for row in payload["profiles"] if row["id"] == "pf_asmr")
    assert asmr["inherit_default"] is False
    default = next(row for row in payload["profiles"] if row["id"] == "default")
    assert default["inherit_default"] is True


# --------------------------------------------------------------------------- 分组隔离（T2）

def _write_raw(store: Path, payload: dict) -> None:
    store.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")


def test_same_pair_survives_in_two_profiles(store: Path):
    """2026-12-14（T2）：去重键必须含 `profile`。

    旧实现按 `(jp, good_zh)` 去重，于是「新建分组里收录与 default 相同的一句」
    写盘时被静默吞掉——用户看到「已收录 1 条」但列表是空的。
    """
    _write_raw(
        store,
        {
            "version": 1,
            "active_profile": "default",
            "profiles": [
                {"id": "default", "name": "通用默认"},
                {"id": "pf_asmr", "name": "ASMR"},
            ],
            "examples": [
                {
                    "id": "sty_default",
                    "profile": "default",
                    "jp": "我慢汁出ちゃってるなの？",
                    "good_zh": "前列腺液都流出来了？",
                },
                {
                    "id": "sty_asmr",
                    "profile": "pf_asmr",
                    "jp": "我慢汁出ちゃってるなの？",
                    "good_zh": "前列腺液都流出来了？",
                },
            ],
        },
    )
    payload = style.load_store(store)
    ids = {row["id"] for row in payload["examples"]}
    assert ids == {"sty_default", "sty_asmr"}, "两个分组里的同一对必须各留一条"


def test_term_pref_dedupe_is_profile_scoped(store: Path):
    _write_raw(
        store,
        {
            "version": 1,
            "profiles": [{"id": "default", "name": "通用默认"}, {"id": "pf_a", "name": "A"}],
            "term_prefs": [
                {"id": "tp_1", "profile": "default", "jp": "我慢汁", "prefer": "前列腺液"},
                {"id": "tp_2", "profile": "pf_a", "jp": "我慢汁", "prefer": "前列腺液"},
            ],
        },
    )
    prefs = style.load_store(store)["term_prefs"]
    assert {row["id"] for row in prefs} == {"tp_1", "tp_2"}


def test_import_triplets_keeps_source(store: Path):
    """收割抽屉一次批量入库要带上「出处影片」，否则列表里全是没来源。"""
    result = style.import_triplets(
        rows=[{"jp": "ああ", "bad_zh": "啊", "good_zh": "嗯", "source": "TRACK1 00:01:00"}],
        profile="default",
    )
    assert result["imported"] == 1
    saved = style.load_store(store)["examples"][0]
    assert saved["source"] == "TRACK1 00:01:00"


# --------------------------------------------------------------------------- 收割全量（T3）

def test_extract_diff_candidates_max_items_zero_returns_all(store: Path):
    """`max_items=0` = 不截断（收割抽屉要本片全部差异句）。"""
    cues = [type("Cue", (), {"text": f"原文{i}"})() for i in range(120)]
    ai = [f"初译{i}" for i in range(120)]
    human = [f"终稿{i}" for i in range(120)]
    result = style.extract_diff_candidates(cues, ai, human, [], max_items=0)
    assert len(result["candidates"]) == 120
    capped = style.extract_diff_candidates(cues, ai, human, [], max_items=10)
    assert len(capped["candidates"]) == 10


def test_parse_triplet_text_accepts_markdown_table_and_fences():
    """外部 AI 交回的 Markdown 表格 / 代码围栏 / 序号前缀：不用手工洗就能导入。"""
    text = "\n".join(
        [
            "下面是整理好的样本：",
            "```markdown",
            "| 原文 | AI 初译 | 我的理想译文 |",
            "| --- | :---: | ---: |",
            "| 我慢汁出ちゃってるなの？ | 先走汁都流出来啦？ | 前列腺液都流出来了？ |",
            "| 焦らされて怒ってるでしょ | 被吊着胃口不爽了吧 | 被我们这样挑逗，受不了吧 |",
            "```",
            "",
            "1. おはよう；早上好；早安",
            "- いただきます|开动了|我开动了",
            "| 原文 | 只有两列 |",
            "| --- | --- |",
            "| もう一杯 | 再来一杯 |",
        ]
    )
    rows = style.parse_triplet_text(text)
    assert [(row["jp"], row["bad_zh"], row["good_zh"]) for row in rows] == [
        ("我慢汁出ちゃってるなの？", "先走汁都流出来啦？", "前列腺液都流出来了？"),
        ("焦らされて怒ってるでしょ", "被吊着胃口不爽了吧", "被我们这样挑逗，受不了吧"),
        ("おはよう", "早上好", "早安"),
        ("いただきます", "开动了", "我开动了"),
        ("もう一杯", "", "再来一杯"),
    ]


def test_parse_triplet_text_ignores_table_header_without_pipes():
    """表头也可能被外部 AI 写成 `原文；AI 初译；理想译文`（分号），同样要跳过。"""
    rows = style.parse_triplet_text("原文；AI 初译；我的理想译文\nおはよう；早上好；早安\n")
    assert rows == [{"jp": "おはよう", "bad_zh": "早上好", "good_zh": "早安"}]


def test_parse_triplet_text_roundtrips_copy_format():
    """与前端 `formatStyleExamplesForCopy()` 严格互逆（那边输出「；」三列 / 两列）。"""
    text = "おはよう；早上好；早安\nいただきます；；我开动了\n"
    rows = style.parse_triplet_text(text)
    assert rows == [
        {"jp": "おはよう", "bad_zh": "早上好", "good_zh": "早安"},
        {"jp": "いただきます", "bad_zh": "", "good_zh": "我开动了"},
    ]


# --------------------------------------------------------------------------- 撤销 / 重做（T5）

def test_undo_restores_deleted_example(store: Path):
    _state, saved, _action = style.upsert_example_with_item(_example())
    assert len(style.load_store(store)["examples"]) == 1
    style.delete_example(saved["id"], path=store)
    assert style.load_store(store)["examples"] == []

    undone = style.undo_store(store)
    assert undone is not None
    assert undone["label"] == "删除 1 条样本"
    assert [row["id"] for row in undone["store"]["examples"]] == [saved["id"]]
    assert undone["history"]["can_undo"] is True
    assert undone["history"]["can_redo"] is True

    redone = style.redo_store(store)
    assert redone is not None
    assert redone["store"]["examples"] == []
    assert style.load_store(store)["examples"] == [], "重做要真的落盘"


def test_undo_on_empty_history_returns_none(store: Path):
    assert style.undo_store(store) is None
    assert style.redo_store(store) is None
    assert style.history_state(store) == {
        "can_undo": False,
        "can_redo": False,
        "undo_label": "",
        "redo_label": "",
    }


def test_bump_used_and_metrics_stay_out_of_history(store: Path):
    """自动写入不进撤销栈：否则 ⌘Z 撤到的是「命中次数 +1」。"""
    _state, saved, _action = style.upsert_example_with_item(_example())
    style.history.clear(store)
    style.bump_used([saved["id"]], path=store)
    style.record_film_metrics({"media_key": "ep", "total_cues": 10}, path=store)
    assert style.history_state(store)["can_undo"] is False


def test_new_operation_clears_redo_stack(store: Path):
    _state, saved, _action = style.upsert_example_with_item(_example())
    style.delete_example(saved["id"], path=store)
    assert style.undo_store(store) is not None
    assert style.history_state(store)["can_redo"] is True
    style.upsert_example_with_item(_example(jp="別の文", good_zh="另一句"))
    assert style.history_state(store)["can_redo"] is False, "新操作必须让重做失效"


def test_history_keeps_only_fifty_steps(store: Path):
    for index in range(55):
        style.upsert_example_with_item(_example(jp=f"原文{index}", good_zh=f"译文{index}"))
    undone = 0
    while style.undo_store(store) is not None:
        undone += 1
    assert undone == style_history.MAX_STEPS, "只留最近 50 步"


def test_batch_operations_are_single_history_step(store: Path):
    ids = []
    for index in range(3):
        _state, saved, _action = style.upsert_example_with_item(
            _example(jp=f"原文{index}", good_zh=f"译文{index}")
        )
        ids.append(saved["id"])
    style.history.clear(store)

    # 夹具里的样本本来就是置顶的：取消置顶才算真的改动。
    style.set_examples_pinned(ids, False, path=store)
    assert style.history_state(store)["undo_label"] == "批量取消置顶 3 条"

    style.delete_examples(ids, path=store)
    assert len(style.load_store(store)["examples"]) == 0
    undone = style.undo_store(store)
    assert undone is not None and len(undone["store"]["examples"]) == 3
    undone = style.undo_store(store)
    assert undone is not None and len(undone["store"]["examples"]) == 3
    assert all(row["pinned"] for row in undone["store"]["examples"]), "一步撤销回到取消置顶前"


def test_move_examples_is_one_step_and_counts(store: Path):
    style.upsert_profile({"id": "pf_a", "name": "A"}, path=store)
    _state, saved, _action = style.upsert_example_with_item(_example())
    style.history.clear(store)
    payload, moved = style.move_examples([saved["id"]], "pf_a", path=store)
    assert moved == 1
    assert payload["examples"][0]["profile"] == "pf_a"
    undone = style.undo_store(store)
    assert undone is not None
    assert undone["store"]["examples"][0]["profile"] == "default"


def test_history_is_isolated_by_path(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    """两个库文件各有各的栈（pytest 临时路径不能互相串台）。"""
    first = tmp_path / "a.json"
    second = tmp_path / "b.json"
    style.upsert_example_with_item(_example(), path=first)
    assert style.history_state(first)["can_undo"] is True
    assert style.history_state(second)["can_undo"] is False


def test_profile_delete_can_be_undone(store: Path):
    style.upsert_profile({"id": "pf_a", "name": "A"}, path=store)
    _state, _saved, _action = style.upsert_example_with_item(_example(profile="pf_a"))
    style.delete_profile("pf_a", path=store)
    undone = style.undo_store(store)
    assert undone is not None
    assert [row["id"] for row in undone["store"]["profiles"]] == ["default", "pf_a"]
    assert undone["store"]["examples"][0]["profile"] == "pf_a"


def test_set_active_profile_persists_without_polluting_undo(store: Path):
    saved = style.upsert_profile({"name": "成人互动"}, path=store)
    pid = saved["profiles"][-1]["id"]
    style.history.clear(store)

    style.set_active_profile(pid, path=store)
    assert style.load_store(store)["active_profile"] == pid
    assert style.history_state(store)["can_undo"] is False, "切换分组不能进撤销栈"

    with pytest.raises(ValueError):
        style.set_active_profile("pf_missing", path=store)


def test_move_examples_removes_from_source_and_dedupes_target(store: Path):
    style.upsert_profile({"id": "pf_a", "name": "A"}, path=store)
    _state, first, _action = style.upsert_example_with_item(
        _example(jp="甲原文", good_zh="甲译文"), path=store
    )
    _state, second, _action = style.upsert_example_with_item(
        _example(jp="乙原文", good_zh="乙译文"), path=store
    )
    style.upsert_example({"profile": "pf_a", "jp": "乙原文", "good_zh": "乙译文"}, path=store)
    style.history.clear(store)

    payload, moved, skipped = style.move_examples_with_stats(
        [first["id"], second["id"]], "pf_a", path=store
    )
    assert moved == 1
    assert skipped == 1
    assert [row for row in payload["examples"] if row["profile"] == "default"] == []
    target_rows = [row for row in payload["examples"] if row["profile"] == "pf_a"]
    assert len(target_rows) == 2
    assert len({(row["jp"], row["good_zh"]) for row in target_rows}) == 2

    undone = style.undo_store(store)
    assert undone is not None
    assert len([row for row in undone["store"]["examples"] if row["profile"] == "default"]) == 2
    assert len([row for row in undone["store"]["examples"] if row["profile"] == "pf_a"]) == 1


def test_copy_examples_keeps_source_and_assigns_new_ids(store: Path):
    style.upsert_profile({"id": "pf_a", "name": "A"}, path=store)
    _state, first, _action = style.upsert_example_with_item(
        _example(jp="甲原文", good_zh="甲译文"), path=store
    )
    _state, second, _action = style.upsert_example_with_item(
        _example(jp="乙原文", good_zh="乙译文"), path=store
    )
    style.history.clear(store)

    payload, copied, skipped = style.copy_examples(
        [first["id"], second["id"]], "pf_a", path=store
    )
    assert copied == 2
    assert skipped == 0
    source = {row["id"] for row in payload["examples"] if row["profile"] == "default"}
    assert source == {first["id"], second["id"]}
    copied_rows = [row for row in payload["examples"] if row["profile"] == "pf_a"]
    assert len(copied_rows) == 2
    assert all(row["id"] not in source for row in copied_rows)
    assert all(row["used_count"] == 0 for row in copied_rows)

    again, copied_again, skipped_again = style.copy_examples(
        [first["id"], second["id"]], "pf_a", path=store
    )
    assert copied_again == 0
    assert skipped_again == 2
    assert len(again["examples"]) == 4

    undone = style.undo_store(store)
    assert undone is not None
    assert len(undone["store"]["examples"]) == 2
    assert all(row["profile"] == "default" for row in undone["store"]["examples"])


def test_upsert_example_with_item_returns_persisted_row_on_edit_collision(store: Path):
    _s1, row_a, _a1 = style.upsert_example_with_item(
        {"profile": "default", "jp": "おはよう", "good_zh": "早安"}, path=store
    )
    _s2, row_b, _a2 = style.upsert_example_with_item(
        {"profile": "default", "jp": "おやすみ", "good_zh": "晚安"}, path=store
    )
    _s3, saved, _a3 = style.upsert_example_with_item(
        {"id": row_b["id"], "profile": "default", "jp": "おはよう", "good_zh": "早安"},
        path=store,
    )
    persisted_ids = {row["id"] for row in style.load_store(store)["examples"]}
    assert saved["id"] in persisted_ids
    assert saved["id"] == row_a["id"]


def test_extract_diff_candidates_skips_source_changed_but_keeps_punct_only():
    from types import SimpleNamespace

    cues = [
        SimpleNamespace(text="これは新しい原文です"),  # 实质修改
        SimpleNamespace(text="ありがとう。"),  # 仅补句号
        SimpleNamespace(text="さようなら"),  # 未改
    ]
    out = style.extract_diff_candidates(
        cues,
        ["这是旧初译", "谢谢你啊", "再见啦"],
        ["这是新终稿", "多谢啦", "再见啦"],
        ai_initial_bases=["これは古い原文です", "ありがとう", "さようなら"],
    )
    assert out["skipped_source_changed"] == 1
    assert out["with_ai"] == 2
    assert out["accepted"] == 1
    assert out["edited"] == 1
    assert out["pass_rate"] == 0.5
    assert [row["index"] for row in out["candidates"]] == [1]
    assert out["candidates"][0]["jp"] == "ありがとう。"


def test_banned_zh_partial_update_and_lint_rules(store: Path):
    saved = style.upsert_profile(
        {
            "id": "pf_rj01",
            "name": "RJ01",
            "description": "同人音声",
            "max_inject": 10,
            "banned_zh": ["猛", "爽"],
            "forbid_mid_ellipsis": True,
        },
        activate=True,
        path=store,
    )
    prof = next(row for row in saved["profiles"] if row["id"] == "pf_rj01")
    assert prof["banned_zh"] == ["猛", "爽"]
    assert prof["forbid_mid_ellipsis"] is True

    # 局部更新不传 name/description/max_inject/forbid_mid_ellipsis 时保留原值
    updated = style.upsert_profile(
        {"id": "pf_rj01", "banned_zh": ["猛", "爽", "咱们"]},
        path=store,
    )
    prof2 = next(row for row in updated["profiles"] if row["id"] == "pf_rj01")
    assert prof2["name"] == "RJ01"
    assert prof2["description"] == "同人音声"
    assert prof2["max_inject"] == 10
    assert prof2["forbid_mid_ellipsis"] is True
    assert prof2["banned_zh"] == ["猛", "爽", "咱们"]

    # 仅配禁词无样本时，format_style_block 仍渲染禁词行
    sel = style.select_for_batch(["普通の台詞"], profile="pf_rj01", path=store)
    block = style.format_style_block(sel)
    assert "全局禁词（严禁出现）：猛 / 爽 / 咱们" in block

    # term_pref + 双行跨句示例 + lint 四类规则
    style.upsert_term_pref(
        {"profile": "pf_rj01", "jp": "雑魚耳", "prefer": "菜耳朵", "avoid": ["废物耳朵"]},
        path=store,
    )
    style.upsert_example(
        {
            "profile": "pf_rj01",
            "jp": "軽く触れた / だけで",
            "good_zh": "轻轻碰一下 / 就这样",
            "bad_zh": "就这样 / 轻轻碰一下",
        },
        path=store,
    )
    sel_pair = style.select_for_batch(["軽く触れた", "だけで"], profile="pf_rj01", path=store)
    pair_block = style.format_style_block(sel_pair)
    assert "[跨行示例：按 / 对应前后两条时间轴，严禁互换语序]" in pair_block

    lint = style.lint_translation_items(
        [
            {"i": 1, "before": "激しく", "after": "猛舔"},
            {"i": 2, "before": "雑魚耳だね", "after": "真是废物耳朵"},
            {"i": 3, "before": "なでなで", "after": "轻抚……轻抚……"},
            {"i": 4, "before": "長い", "after": "这是一句明显超过十四个字的长译文"},
        ],
        profile="auto",
        max_cpl=14,
        path=store,
    )
    kinds = {(w["i"], w["kind"]) for w in lint["warnings"]}
    assert (1, "banned_word") in kinds
    assert (2, "term_avoid") in kinds
    assert (3, "mid_ellipsis") in kinds
    assert (4, "long_line") in kinds
    assert lint["warning_count"] == 4


def test_default_max_cpl_is_20(tmp_path: Path):
    store = tmp_path / "style.json"
    style.upsert_profile({"id": "default", "name": "默认"}, path=store)
    assert style.DEFAULT_MAX_CPL == 20
    lint = style.lint_translation_items(
        [
            {"i": 1, "before": "短い", "after": "一二三四五六七八九十一二三四五六七八"},  # 18 chars
            {"i": 2, "before": "長い", "after": "一二三四五六七八九十一二三四五六七八九十一"},  # 21 chars
        ],
        profile="default",
        path=store,
    )
    kinds = {(w["i"], w["kind"]) for w in lint["warnings"]}
    assert (1, "long_line") not in kinds
    assert (2, "long_line") in kinds


def test_move_and_copy_items_with_stats_supports_term_prefs(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    store = tmp_path / "style.json"
    style.upsert_profile({"id": "p1", "name": "组1"}, path=store)
    style.upsert_profile({"id": "p2", "name": "组2"}, path=store)
    style.upsert_profile({"id": "target", "name": "目标组"}, path=store)

    s1 = style.upsert_example({"profile": "p1", "jp": "おはよう", "good_zh": "早啊"}, path=store)
    ex1 = next(r["id"] for r in s1["examples"] if r["jp"] == "おはよう")

    s2 = style.upsert_term_pref({"profile": "p1", "jp": "雑魚", "prefer": "菜鸡"}, path=store)
    tp1 = next(r["id"] for r in s2["term_prefs"] if r["profile"] == "p1")

    s3 = style.upsert_term_pref({"profile": "p2", "jp": "雑魚", "prefer": "杂鱼"}, path=store)
    tp2 = next(r["id"] for r in s3["term_prefs"] if r["profile"] == "p2")

    s4 = style.upsert_term_pref({"profile": "p2", "jp": "先輩", "prefer": "学长"}, path=store)
    tp3 = next(r["id"] for r in s4["term_prefs"] if r["profile"] == "p2" and r["jp"] == "先輩")

    style.upsert_term_pref({"profile": "target", "jp": "先輩", "prefer": "前辈"}, path=store)

    # move_items_with_stats: ex1 + tp1 移入 target；tp2 同批同 jp 去重跳过；tp3 目标已有同 jp 去重跳过
    moved_store, mstats = style.move_items_with_stats([ex1, tp1, tp2, tp3], "target", path=store)
    assert mstats == {
        "moved": 2,
        "skipped": 2,
        "moved_examples": 1,
        "moved_term_prefs": 1,
        "skipped_examples": 0,
        "skipped_term_prefs": 2,
    }
    target_tps = [r for r in moved_store["term_prefs"] if r["profile"] == "target"]
    assert len(target_tps) == 2
    assert {r["jp"] for r in target_tps} == {"雑魚", "先輩"}
    assert style.history_state(store)["undo_label"] == "批量移入分组（1 条样本 / 1 条词偏好）"

    # 单步撤销完整还原
    reverted = style.undo_store(path=store)["store"]
    assert len(reverted["term_prefs"]) == 4
    assert any(r["id"] == tp2 and r["profile"] == "p2" for r in reverted["term_prefs"])

    # copy_items_with_stats: 复制 ex1 + tp1 到 target，且验证 MAX_TERM_PREFS 上限守卫
    copied_store, cstats = style.copy_items_with_stats([ex1, tp1], "target", path=store)
    assert cstats["copied"] == 2
    assert cstats["copied_examples"] == 1
    assert cstats["copied_term_prefs"] == 1
    assert any(r["id"] == tp1 and r["profile"] == "p1" for r in copied_store["term_prefs"])
    assert any(r["jp"] == "雑魚" and r["profile"] == "target" for r in copied_store["term_prefs"])

    # MAX_TERM_PREFS 上限守卫
    s5 = style.upsert_term_pref({"profile": "p1", "jp": "上限词", "prefer": "上限译"}, path=store)
    tp_cap = next(r["id"] for r in s5["term_prefs"] if r["jp"] == "上限词")
    monkeypatch.setattr(style, "MAX_TERM_PREFS", len(s5["term_prefs"]))
    _cap_store, cap_stats = style.copy_items_with_stats([tp_cap], "target", path=store)
    assert cap_stats["copied_term_prefs"] == 0


def test_upsert_term_prefs_batch_atomic_dedupe_and_undo(tmp_path: Path):
    import pytest

    store = tmp_path / "style.json"
    style.upsert_profile({"id": "p1", "name": "组1"}, path=store)
    style.upsert_term_pref({"profile": "p1", "jp": "先輩", "prefer": "前辈"}, path=store)

    updated_store, saved_items, skipped = style.upsert_term_prefs_batch(
        [
            {"jp": "先輩", "prefer": "学长", "avoid": "先辈"},
            {"jp": "先輩", "prefer": "师兄", "avoid": ["先辈", "前辈"]},
            {"jp": "雑魚", "prefer": "杂鱼", "profile": "default"},
            {"jp": "", "prefer": "无效"},
            "bad-row",  # type: ignore[list-item]
        ],
        profile="p1",
        path=store,
    )
    assert skipped == 2
    assert len(saved_items) == 2
    by_jp = {r["jp"]: r for r in saved_items}
    assert by_jp["先輩"]["profile"] == "p1"
    assert by_jp["先輩"]["prefer"] == "师兄"
    assert by_jp["先輩"]["avoid"] == ["先辈", "前辈"]
    assert by_jp["雑魚"]["profile"] == "default"
    assert len(updated_store["term_prefs"]) == 2
    assert style.history_state(store)["undo_label"] == "批量保存词偏好（2 条）"

    # 单步撤销整体回滚到批前状态
    reverted = style.undo_store(path=store)["store"]
    assert len(reverted["term_prefs"]) == 1
    assert reverted["term_prefs"][0]["prefer"] == "前辈"

    with pytest.raises(ValueError):
        style.upsert_term_prefs_batch([{"jp": "", "prefer": ""}], path=store)


def test_resolve_scoped_term_prefs_own_overrides_default(tmp_path: Path):
    store_path = tmp_path / "style.json"
    style.upsert_profile(
        {"id": "pf_child", "name": "子分组", "inherit_default": True}, path=store_path
    )
    style.upsert_term_pref(
        {"profile": "default", "jp": "チャームボイス", "prefer": "魅惑之声", "avoid": ["魔音"]},
        path=store_path,
    )
    style.upsert_term_pref(
        {"profile": "default", "jp": "先生", "prefer": "老师"},
        path=store_path,
    )
    # 平假名等价覆写 default 的片假名条目
    style.upsert_term_pref(
        {"profile": "pf_child", "jp": "ちゃーむぼいす", "prefer": "魅音", "avoid": []},
        path=store_path,
    )

    data = style.load_store(store_path)
    # 模拟 default 中存在历史同 fold(jp) 重复条目（例如 delete_profile 合并遗留）
    data["term_prefs"].append(
        {
            "id": "tp_dup_legacy",
            "profile": "default",
            "jp": "先生",
            "prefer": "先生(旧)",
            "avoid": [],
            "updated_at": 1.0,
        }
    )

    resolved = style.resolve_scoped_term_prefs(data, "pf_child")
    assert [r["jp"] for r in resolved] == ["ちゃーむぼいす", "先生"]
    assert resolved[0]["prefer"] == "魅音"
    assert resolved[1]["prefer"] == "老师"

    # include_default=False 不包含 default
    only_own = style.resolve_scoped_term_prefs(data, "pf_child", include_default=False)
    assert [r["jp"] for r in only_own] == ["ちゃーむぼいす"]

    # default 分组自身同 fold(jp) 历史重复也去重为 1 条
    default_only = style.resolve_scoped_term_prefs(data, "default")
    assert [r["jp"] for r in default_only] == ["チャームボイス", "先生"]


def test_select_and_lint_and_fixed_prefix_respect_override(tmp_path: Path):
    store_path = tmp_path / "style.json"
    style.upsert_profile(
        {"id": "pf_ov", "name": "覆写分组", "inherit_default": True}, path=store_path
    )
    # default 填满 12 条通用规则，第 1 条为要被覆写的 先生
    style.upsert_term_pref(
        {"profile": "default", "jp": "先生", "prefer": "老师", "avoid": ["先生"]},
        path=store_path,
    )
    for idx in range(12):
        style.upsert_term_pref(
            {"profile": "default", "jp": f"汎用{idx}", "prefer": f"通用{idx}"},
            path=store_path,
        )
    # 本组覆写 先生 -> 医师（不避开“先生”，避开“老师”）
    style.upsert_term_pref(
        {"profile": "pf_ov", "jp": "先生", "prefer": "医师", "avoid": ["老师"]},
        path=store_path,
    )
    # 本组另加一条规则，验证不会因 default 满 12 条被挤出固定前缀
    style.upsert_term_pref(
        {"profile": "pf_ov", "jp": "処方箋", "prefer": "处方笺"},
        path=store_path,
    )

    sel = style.select_for_batch(["先生、処方箋をください"], profile="pf_ov", path=store_path)
    jps = [r["jp"] for r in sel["term_prefs"]]
    assert jps == ["先生", "処方箋"]
    assert sel["term_prefs"][0]["prefer"] == "医师"

    # lint：译文写“先生”不应再触发 default 的 avoid=["先生"] 告警
    lint_ok = style.lint_translation_items(
        [{"i": 1, "before": "先生", "after": "先生，请看这里"}],
        profile="pf_ov",
        path=store_path,
    )
    assert lint_ok["warnings"] == []
    # 但写“老师”会触发本组 avoid=["老师"]
    lint_hit = style.lint_translation_items(
        [{"i": 1, "before": "先生", "after": "老师，请看这里"}],
        profile="pf_ov",
        path=store_path,
    )
    assert len(lint_hit["warnings"]) == 1
    assert lint_hit["warnings"][0]["matched"] == "老师"

    # build_fixed_style_prefix：本组规则排在前面，不被 default 的 12 条挤出
    prefix = style.build_fixed_style_prefix(profile="pf_ov", path=store_path)
    assert "先生 → 医师" in prefix
    assert "処方箋 → 处方笺" in prefix
    assert "先生 → 老师" not in prefix


def test_upsert_term_pref_rejects_duplicate_jp_on_rename(tmp_path: Path):
    store_path = tmp_path / "style.json"
    _, r1 = style.upsert_term_pref_with_item(
        {"profile": "default", "jp": "先生", "prefer": "老师", "avoid": ["老湿"]},
        path=store_path,
    )
    _, r2 = style.upsert_term_pref_with_item(
        {"profile": "default", "jp": "先輩", "prefer": "前辈"},
        path=store_path,
    )

    # 带 id 将 r2 的 jp 改成同组已有的“先生” -> 抛出 ValueError
    with pytest.raises(ValueError, match="已存在"):
        style.upsert_term_pref_with_item(
            {"id": r2["id"], "profile": "default", "jp": "先生", "prefer": "前辈"},
            path=store_path,
        )

    # 批量接口带 id 改名冲突同样抛出 ValueError
    with pytest.raises(ValueError, match="已存在"):
        style.upsert_term_prefs_batch(
            [{"id": r2["id"], "profile": "default", "jp": "先生", "prefer": "前辈"}],
            path=store_path,
        )

    # 原地修改自身 prefer 与清空 avoid=[] 正常成功
    _, updated = style.upsert_term_pref_with_item(
        {"id": r1["id"], "profile": "default", "jp": "先生", "prefer": "导师", "avoid": []},
        path=store_path,
    )
    assert updated["prefer"] == "导师"
    assert updated["avoid"] == []

    # 模拟 default 中存在历史同 fold(jp) 不同 prefer 的两条记录，仅修改其中一条的 prefer 不误报
    data = style.load_store(store_path)
    data["term_prefs"].append(
        {
            "id": "tp_legacy_same_jp",
            "profile": "default",
            "jp": "先生",
            "prefer": "先生(旧)",
            "avoid": [],
            "updated_at": 1.0,
        }
    )
    style.save_store(data, path=store_path)

    _, updated_legacy = style.upsert_term_pref_with_item(
        {"id": "tp_legacy_same_jp", "profile": "default", "jp": "先生", "prefer": "先生(新)"},
        path=store_path,
    )
    assert updated_legacy["prefer"] == "先生(新)"


@pytest.mark.parametrize("sep", [" / ", "／", "|", "｜"])
def test_term_prefs_split_multi_triggers_for_select_and_lint(tmp_path: Path, sep: str):
    """term_prefs.jp 含 /、／、|、｜ 多写法时，select_for_batch 与 lint 均可命中任一写法且不误报。"""
    from core import translation_style_prompt as sp

    store_path = tmp_path / "translation_style.json"
    style.save_store(
        {
            "version": 1,
            "active_profile": "default",
            "profiles": [
                {"id": "default", "name": "默认", "description": "", "max_inject": 6, "max_pinned": 2}
            ],
            "examples": [],
            "term_prefs": [
                {
                    "id": "tp-multi",
                    "profile": "default",
                    "jp": f"オラ{sep}俺様",
                    "prefer": "本大爷",
                    "avoid": ["我"],
                },
                {
                    "id": "tp-plain",
                    "profile": "default",
                    "jp": "先輩",
                    "prefer": "学长",
                    "avoid": ["前辈"],
                },
            ],
        },
        path=store_path,
    )

    # 命中第二写法
    selected = sp.select_for_batch(["俺様が来たぞ"], profile="default", path=store_path)
    assert [r["id"] for r in selected["term_prefs"]] == ["tp-multi"]
    lint_hit = sp.lint_translation_items(
        [{"i": 1, "before": "俺様が来たぞ", "after": "我来了"}],
        profile="default",
        path=store_path,
    )
    assert any(w["kind"] == "term_avoid" and w["matched"] == "我" for w in lint_hit["warnings"])

    # 未命中任何写法 -> 不召回也不误报
    selected_miss = sp.select_for_batch(["今日は晴れだ"], profile="default", path=store_path)
    assert selected_miss["term_prefs"] == []
    lint_miss = sp.lint_translation_items(
        [{"i": 1, "before": "今日は晴れだ", "after": "我今天很开心"}],
        profile="default",
        path=store_path,
    )
    assert not any(w["kind"] == "term_avoid" for w in lint_miss["warnings"])

    # 普通无斜杠词条行为保持不变
    selected_plain = sp.select_for_batch(["先輩こんにちは"], profile="default", path=store_path)
    assert [r["id"] for r in selected_plain["term_prefs"]] == ["tp-plain"]





def test_max_pinned_zero_roundtrip_and_select_for_batch_respects_profile_cap(store: Path):
    from core import translation_style_prompt as style_prompt

    saved = style.upsert_profile({"name": "零置顶组", "max_pinned": 0})
    zero_pid = saved["profiles"][-1]["id"]
    assert saved["profiles"][-1]["max_pinned"] == 0

    reloaded = style.load_store(store)
    zero_row = next(p for p in reloaded["profiles"] if p["id"] == zero_pid)
    assert zero_row["max_pinned"] == 0

    two = style.upsert_profile({"name": "双置顶组", "max_pinned": 2})
    two_pid = two["profiles"][-1]["id"]
    for i in range(3):
        style.upsert_example(
            {
                "profile": two_pid,
                "jp": f"置顶テスト{i}",
                "good_zh": f"置顶译文{i}",
                "pinned": True,
            }
        )
    selection = style_prompt.select_for_batch(["まったく別のセリフ"], profile=two_pid, path=store)
    assert len([e for e in selection["examples"] if e.get("pinned")]) == 2


def test_read_payload_falls_back_to_bak_and_does_not_resurrect_missing(store: Path):
    style.upsert_example_with_item(_example(jp="甲", good_zh="一"), path=store)
    style.upsert_example_with_item(_example(jp="乙", good_zh="二"), path=store)
    bak = store.with_name(f"{store.name}.bak")
    assert bak.is_file()

    # 主文件损坏 → 回退 .bak
    store.write_text("{broken json", encoding="utf-8")
    loaded = style.load_store(store)
    assert [row["jp"] for row in loaded["examples"]] == ["甲"]

    # 主文件删除 → 不得从 .bak 复活
    store.unlink()
    assert style.load_store(store)["examples"] == []


def test_sanitize_and_delete_profile_clean_orphan_profiles(store: Path):
    raw = {
        "profiles": [{"id": "default", "name": "默认"}, {"id": "p1", "name": "分组1"}],
        "term_prefs": [{"profile": "ghost", "jp": "先輩", "prefer": "前辈"}],
        "film_metrics": [
            {"media_key": "m1", "profile": "ghost", "total_cues": 10, "ai_accepted_as_is": 8},
            {"media_key": "m2", "profile": "p1", "total_cues": 20, "ai_accepted_as_is": 15},
        ],
    }
    sanitized = style.sanitize_store(raw)
    assert sanitized["term_prefs"][0]["profile"] == "default"
    assert [m["profile"] for m in sanitized["film_metrics"]] == ["default", "p1"]

    style.save_store(sanitized, path=store)
    after = style.delete_profile("p1", path=store)
    assert [m["profile"] for m in after["film_metrics"]] == ["default", "default"]
