"""句首语气词剥离（`core/filler_clean.py`）的回归。

分工：`filler_golden.json` 装**反例**（错误实现会改动的 20 条），本文件里正向用例单独断言；
两条守卫（`test_never_empties_cue` / `test_does_not_reuse_nonverbal_tier_a`）对应执行方案 §7.1。
"""

from __future__ import annotations

import itertools
import json
from pathlib import Path

import pytest

from core.filler_clean import (
    SAFE_TERMS,
    SENSITIVE_TERMS,
    BOUNDARY,
    CONSUME,
    plan_clean,
    strip_leading_fillers,
    terms_for_tiers,
)

GOLDEN_PATH = Path(__file__).resolve().parent / "fixtures" / "filler_golden.json"
REPO_ROOT = Path(__file__).resolve().parent.parent
CH01 = REPO_ROOT.parent / "deliverables" / "DASS-657_ch01_ja.srt"
CH02 = REPO_ROOT.parent / "deliverables" / "DASS-657_ch02_ja.srt"

SAFE = terms_for_tiers(include_safe=True, include_sensitive=False)
ALL = terms_for_tiers(include_safe=True, include_sensitive=True)


def _terms(tier: str) -> list[str]:
    return ALL if tier == "all" else SAFE


def _load_golden() -> list[dict]:
    return json.loads(GOLDEN_PATH.read_text(encoding="utf-8"))["cases"]


# --------------------------------------------------------------------------- 黄金集


@pytest.mark.parametrize("case", _load_golden(), ids=lambda c: c["name"])
def test_golden_cases(case: dict) -> None:
    result = strip_leading_fillers(
        case["input"], _terms(case["opts"]["tier"]), muted=case["opts"]["muted"]
    )
    assert result.text == case["expected"]
    assert result.hits == case["hits"]


def test_golden_fixture_is_not_empty() -> None:
    """守卫：黄金集被删空时这条先红，免得上面那个 parametrize 静默 0 条。"""
    assert len(_load_golden()) >= 20


# --------------------------------------------------------------------------- 正向用例（§3.4 的 8~12、16、22）


@pytest.mark.parametrize(
    ("text", "terms", "expected", "hits"),
    [
        ("あっ、すごい…", SAFE, "すごい…", ["あっ"]),
        ("「あっ、すごい」", SAFE, "「すごい」", ["あっ"]),
        ("ん、出したら…", ALL, "出したら…", ["ん"]),
        ("あの、ちょっと", ALL, "ちょっと", ["あの"]),
        ("ぺろっ、気持ちいいね…", SAFE, "気持ちいいね…", ["ぺろっ"]),
        # 连续剥 4 轮：ん、ふぅ…はぁ…ん、だす → だす
        ("ん、ふぅ…はぁ…ん、だす", ALL, "だす", ["ん", "ふぅ", "はぁ", "ん"]),
    ],
)
def test_positive_cases(text: str, terms: list[str], expected: str, hits: list[str]) -> None:
    result = strip_leading_fillers(text, terms)
    assert result.text == expected
    assert result.hits == hits


def test_sensitive_tier_is_opt_in_only() -> None:
    """敏感档没勾选时一个字都不许动（默认 D-2：默认不删）。"""
    assert strip_leading_fillers("うん、いいよ", SAFE).text == "うん、いいよ"
    assert strip_leading_fillers("うん、いいよ", ALL).text == "いいよ"


def test_muted_beats_everything() -> None:
    """muted 在**任何**判定之前生效，连带不走边界检查（§3.2 的顺序要求）。"""
    assert strip_leading_fillers("はぁ、そう", SAFE, muted=["はぁ"]).text == "はぁ、そう"
    assert strip_leading_fillers("はぁ、そう", SAFE).text == "そう"


def test_extra_terms_join_the_safe_tier() -> None:
    """用户自加的词一律进安全档，没有 tier 参数（§2.3 / §3.7）。"""
    result = strip_leading_fillers("うぅ、つらい", SAFE, muted=[])
    assert result.text == "うぅ、つらい"
    result = strip_leading_fillers("うぅ、つらい", terms_for_tiers(extra=["うぅ"]))
    assert result.text == "つらい"
    assert result.hits == ["うぅ"]


def test_tiers_are_sorted_longest_first() -> None:
    """词表顺序由本模块归一，调用方乱序不该改结果（最长优先是前提）。"""
    assert terms_for_tiers() == sorted(terms_for_tiers(), key=lambda t: (-len(t), t))
    assert strip_leading_fillers("あーっ、すごい", list(reversed(SAFE))).text == "すごい"


def test_dangling_after_strip_reverts() -> None:
    """规则 6 的兜底：自定义词表引出的悬挂符组合整条回退。"""
    result = strip_leading_fillers("うぅーそう", terms_for_tiers(extra=["うぅ"]))
    assert result.text == "うぅーそう"
    assert result.hits == []


# --------------------------------------------------------------------------- 两条守卫（§7.1）


def test_never_empties_cue() -> None:
    """100 种纯叹词组合：剥完绝不为空，也绝不只剩空白。"""
    pure = ["あっ", "あー", "んっ", "ふぅ", "はぁ", "すー", "ちゅ", "れろ", "ぺろっ"]
    seps = ["", "、", "…", "、…", "　"]
    checked = 0
    for head, sep, tail in itertools.islice(
        itertools.product(pure, seps, ["", "…", "っ", "。"]), 100
    ):
        text = f"{head}{sep}{tail}"
        result = strip_leading_fillers(text, ALL)
        assert result.text.strip(), f"剥成空了：{text!r}"
        checked += 1
    assert checked == 100


def test_does_not_reuse_nonverbal_tier_a() -> None:
    """绝不复用 Tier A：它的 `is_sfx_part` 按「整条」判定，当句首词表会删掉实词（F6）。"""
    for text in ("そうそう、そうだね", "ぐちゅぐちゅ、気持ちいい", "だめだめ、もう無理"):
        result = strip_leading_fillers(text, ALL)
        assert result.text == text, f"误删了实词：{text!r}"
        assert result.hits == []


# --------------------------------------------------------------------------- 词表与边界表


def test_boundary_and_consume_are_two_tables() -> None:
    """判定集 ⊃ 消费集，且闭合符只在判定集里（规则 2 的硬要求）。"""
    assert set(CONSUME) <= set(BOUNDARY)
    for closer in "）」』】":
        assert closer in BOUNDARY
        assert closer not in CONSUME


def test_boundary_excludes_long_vowel_and_tilde() -> None:
    """ー / 〜 / ~ / っ 刻意不在判定集里（`あーそうだよね` 的实测坑）。"""
    for ch in "ー〜~っ":
        assert ch not in BOUNDARY


def test_safe_and_sensitive_terms_do_not_overlap() -> None:
    assert not (set(SAFE_TERMS) & set(SENSITIVE_TERMS))


# --------------------------------------------------------------------------- plan_clean


def test_plan_clean_reports_every_hit() -> None:
    plan = plan_clean(["あっ、すごい", "そのまま", "ん、出したら…"], include_sensitive=True)
    assert [hit.index for hit in plan.hits] == [0, 2]
    assert plan.texts == ["すごい", "そのまま", "出したら…"]
    assert plan.total == 3
    payload = plan.to_dict()
    assert payload["changed"] == [0, 2]
    assert payload["removed"] == 2


def test_plan_clean_respects_tiers_and_muted() -> None:
    assert plan_clean(["あっ、すごい"], include_safe=False).hits == []
    assert plan_clean(["うん、いいよ"]).hits == []
    assert len(plan_clean(["うん、いいよ"], include_sensitive=True).hits) == 1
    assert plan_clean(["あー、ダメ"], muted=["あー"]).hits == []


def test_repeated_sfx_string_preserved_while_real_speech_cleaned() -> None:
    """规则 7b：整条仅由同一拟声/气声词重复构成时不砍半；后面有实义台词时正常清理。"""
    assert plan_clean(["すー…すー…", "はぁ…はぁ…", "すぅ…すぅ…"]).hits == []
    res = plan_clean(["すー、気持ちいい", "はぁ、ダメ"])
    assert res.texts == ["気持ちいい", "ダメ"]
    assert res.changed == [0, 1]


# --------------------------------------------------------------------------- 真实字幕基线（§7.2）


def _srt_texts(path: Path) -> list[str]:
    if not path.exists():
        pytest.skip(f"缺少素材：{path}")
    blocks = [b for b in path.read_text(encoding="utf-8").strip().split("\n\n") if b.strip()]
    return ["\n".join(block.split("\n")[2:]).strip() for block in blocks]


def test_ch01_baseline_numbers() -> None:
    """291 条里安全档 11 条、全档 16 条；数字对不上就是规则 3 或规则 7 写歪了。"""
    texts = _srt_texts(CH01)
    assert len(texts) == 291
    safe = plan_clean(texts)
    full = plan_clean(texts, include_sensitive=True)
    assert len(safe.hits) == 11
    assert len(full.hits) == 16
    assert [
        (hit.before, hit.after)
        for hit in safe.hits
    ] == [
        ("ちゅ…ん…くる…", "ん…くる…"),
        ("はぁ、マゾせーし…", "マゾせーし…"),
        ("あー、そうそうそうそうそう", "そうそうそうそうそう"),
        ("あー…すごい出て", "すごい出て"),
        ("あー、ダメダメ", "ダメダメ"),
        ("あー、ちょっと我慢して…", "ちょっと我慢して…"),
        ("ちゅ…んんっ", "んんっ"),
        ("ぺろっ、気持ちいいね…", "気持ちいいね…"),
        ("じゅるっ、じゅるるっ…", "じゅるるっ…"),
        ("すぅ…きんたんから…", "きんたんから…"),
        ("ちゅ…どんどん", "どんどん"),
    ]


def test_ch02_baseline_numbers() -> None:
    """第二章 177 条命中 0：本来就没有句首气声，不是功能没生效。"""
    texts = _srt_texts(CH02)
    assert len(texts) == 177
    assert plan_clean(texts, include_sensitive=True).hits == []
