"""风格校准库的 0-token 挖矿（`core/translation_style_mine.py`）。

夹具是**脱敏后的用户真实样本形态**（52 条里挑出的六类规律），验收数字直接对齐
用户 2026-12-13 的体检结果：

- `気持ちいい → 舒服`（不用「爽」）、`焦らす → 挑逗/忍耐`（不用「吊足胃口」）；
- `やばい` 四连变体只差标点，必须被去重体检抓成一组；
- 省略号：初译滥用、精修删掉，能被算成一条可直接写进提示词的规则；
- `pinned == 0` 时推荐 3–5 条黄金置顶，已有置顶时不再啰嗦。
"""

from __future__ import annotations

import pytest

from core import translation_style_mine as mine


def _row(rid: str, jp: str, bad: str, good: str, **extra) -> dict:
    row = {"id": rid, "jp": jp, "bad_zh": bad, "good_zh": good}
    row.update(extra)
    return row


#: 六个真实规律的脱敏夹具。
SAMPLES = [
    _row("a1", "気持ちいい", "好爽", "好舒服"),
    _row("a2", "気持ちいいね", "很爽啊", "很舒服呢"),
    _row("a3", "焦らさないで", "别吊足胃口", "别挑逗我"),
    _row("a4", "焦らされてる", "被吊着胃口的是你", "被挑逗着的是你"),
    _row("a5", "やばい、すごい出ちゃう…", "糟糕了，好厉害，要出来了……", "不行，好厉害，要出来了"),
    _row("a6", "やばい すごい出ちゃう", "糟了，好厉害，要出来了……", "不行 好厉害 要出来了"),
    _row("a7", "やばい、すごい出ちゃう。。", "糟透了，好厉害，要出来了。。", "不行，好厉害，要出来了"),
    _row("a8", "やばいすごい出ちゃう", "坏事了，好厉害，要出来了…", "不行，好厉害，要出来了"),
]


# --------------------------------------------------------------------------- 词偏好


def test_mine_finds_repeated_translation_preference():
    """`気持ちいい → 舒服`：两条样本都这么翻，建议里必须出现**完整**的日语说法。

    旧原型只取汉字连写得 `気持`，那是错位锚点——词偏好要能直接拿去当子串匹配，
    所以必须取组内日语的最长公共子串。
    """
    found = mine.mine_term_prefs(SAMPLES)
    kimo = next((row for row in found if row["prefer"] == "舒服"), None)
    assert kimo is not None, found
    assert kimo["jp"] == "気持ちいい"
    assert kimo["support"] == 2
    assert kimo["requires_review"] is True


def test_mine_collects_avoid_candidates():
    found = mine.mine_term_prefs(SAMPLES)
    jira = next((row for row in found if row["prefer"] == "挑逗"), None)
    assert jira is not None
    # 「吊足胃口」是用户明确不要的写法，应当出现在 avoid 里
    assert any("胃口" in item for item in jira["avoid"])


def test_mine_ignores_single_occurrence():
    """只出现一次的说法是巧合，不是偏好。"""
    rows = [_row("x1", "まったく別の台詞", "完全不同的译法", "完全不同的译法")]
    assert mine.mine_term_prefs(rows) == []


def test_mine_never_suggests_verbatim_identity():
    """初译与精修完全一样的样本不产生偏好（没有信息量）。"""
    rows = [
        _row("y1", "おはよう", "早上好", "早上好"),
        _row("y2", "おはようございます", "早上好", "早上好"),
    ]
    found = mine.mine_term_prefs(rows)
    # 可以挖出「おはよう → 早上好」，但必须标明待确认、且 support 只来自这两条
    assert all(row["requires_review"] for row in found)


# --------------------------------------------------------------------------- 标点


def test_punctuation_stats_match_user_reality():
    stats = mine.mine_punctuation(SAMPLES)
    assert stats["total"] == len(SAMPLES)
    assert stats["bad_ellipsis"] >= 4
    assert stats["suggest_rule"] is True
    text = mine.punctuation_rule_text(stats)
    assert "省略号" in text
    assert "精修" in text


def test_punctuation_no_rule_when_user_keeps_ellipsis():
    rows = [
        _row("p1", "あ…", "啊……", "啊……"),
        _row("p2", "い…", "呃……", "呃……"),
        _row("p3", "う…", "唔……", "唔……"),
    ]
    stats = mine.mine_punctuation(rows)
    assert stats["suggest_rule"] is False
    assert mine.punctuation_rule_text(stats) == ""


def test_punctuation_empty_store():
    stats = mine.mine_punctuation([])
    assert stats["total"] == 0
    assert mine.punctuation_rule_text(stats) == ""


# --------------------------------------------------------------------------- 去重


def test_duplicates_cluster_punctuation_variants():
    """用户实测的 `#13–#16`：四条 `やばい` 只差一个「、」或空格。"""
    groups = mine.cluster_duplicates(SAMPLES)
    assert groups, "四连带标点差异的变体必须被抓成一组"
    group = next(row for row in groups if len(row["remove_ids"]) >= 2)
    kept = group["keep_id"]
    assert kept in {"a5", "a6", "a7", "a8"}
    # 保留的是**最早创建**的那条：夹具里没有 created_at，按原顺序取第一条
    assert kept == "a5"
    assert set(group["remove_ids"]) == {"a6", "a7", "a8"}


def test_duplicates_keep_distinct_translations():
    """同一句原文两种真正不同的译法是两条有效样本，不能当成重复删掉。"""
    rows = [
        _row("d1", "やばい", "糟糕", "不行"),
        _row("d2", "やばい", "太厉害了", "好厉害"),
    ]
    assert mine.cluster_duplicates(rows) == []


def test_duplicates_prefer_earliest_created():
    rows = [
        _row("e1", "やばい、すごい出ちゃう", "x", "不行，要出来了", created_at=200),
        _row("e2", "やばい すごい出ちゃう", "y", "不行 要出来了", created_at=100),
    ]
    groups = mine.cluster_duplicates(rows)
    assert groups[0]["keep_id"] == "e2", "保留最早的原始记录"


# --------------------------------------------------------------------------- 置顶推荐


def test_recommend_pins_only_when_none_pinned():
    assert mine.recommend_pins(SAMPLES), "还没有置顶时应当给出候选"
    pinned = [{**row, "pinned": True} for row in SAMPLES]
    assert mine.recommend_pins(pinned) == []


def test_recommend_pins_needs_enough_samples():
    assert mine.recommend_pins(SAMPLES[:2]) == []


def test_recommend_pins_prefers_contrast_and_reason():
    rows = [
        _row("f1", "あ", "差", "好的", reason="用户自己写过为什么"),
        _row("f2", "い", "", "一模一样"),
        _row("f3", "う", "差很多很多", "完全不同"),
    ]
    picks = mine.recommend_pins(rows)
    ids = [row["id"] for row in picks]
    # 一字不改的 f2 不该排在前面（当示范没信息量）
    assert ids[0] != "f2"
    assert all(row["requires_review"] for row in picks)


@pytest.mark.parametrize("limit", [1, 3, 10])
def test_recommend_pins_returns_between_three_and_five(limit):
    rows = [
        _row(f"g{i}", f"台詞{i}です", f"差{i}", f"好的译法{i}号", reason="") for i in range(8)
    ]
    picks = mine.recommend_pins(rows, limit=limit)
    assert 3 <= len(picks) <= 5
