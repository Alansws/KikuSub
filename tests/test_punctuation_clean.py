"""纯内核标点清理单测 + 跨前后端黄金测试集校验（Phase 4 Step 4.1）。"""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from core.punctuation_clean import (
    WIDE_PAUSE,
    clean_cue_text,
    clean_line,
    flatten_newlines,
    plan_clean,
)

GOLDEN_PATH = Path(__file__).resolve().parent / "fixtures" / "punctuation_golden.json"


def _load_golden() -> list[dict]:
    data = json.loads(GOLDEN_PATH.read_text(encoding="utf-8"))
    return list(data["cases"])


@pytest.mark.parametrize("case", _load_golden(), ids=lambda c: c["name"])
def test_golden_cases_match_exactly(case: dict) -> None:
    opts = dict(case.get("opts") or {})
    res = clean_line(case["input"], **opts)
    assert res.text == case["expected"], f"{case['name']}: {res}"
    assert res.end == case["end"], f"{case['name']} end: {res}"
    assert res.mid == case["mid"], f"{case['name']} mid: {res}"
    assert res.reverted is case["reverted"], f"{case['name']} reverted: {res}"


@pytest.mark.parametrize("case", _load_golden(), ids=lambda c: f"idempotent:{c['name']}")
def test_golden_cases_are_idempotent(case: dict) -> None:
    opts = dict(case.get("opts") or {})
    once = clean_line(case["input"], **opts)
    twice = clean_line(once.text, **opts)
    assert twice.text == once.text


def test_ja_trailing_exclaim_and_question_ellipsis() -> None:
    assert clean_line("燃えちゃうぅぅ…!").text == "燃えちゃうぅぅ!"
    assert clean_line("本当に……？").text == "本当に？"
    assert clean_line("え…!?").text == "え!?"
    assert clean_line("「本当…？」").text == "「本当？」"
    # 句中省略号不动
    assert clean_line("えっ…！そうだね").text == "えっ…！そうだね"


def test_target_zh_pause_three_styles() -> None:
    src = "来，乖乖把手指含进嘴里。"
    assert clean_line(src, flavor="target", lang="zh-Hans").text == "来 乖乖把手指含进嘴里"
    assert (
        clean_line(src, flavor="target", lang="zh-Hans", target_pause="half").text
        == "来 乖乖把手指含进嘴里"
    )
    assert (
        clean_line(src, flavor="target", lang="zh-Hans", target_pause="wide").text
        == f"来{WIDE_PAUSE}乖乖把手指含进嘴里"
    )
    assert (
        clean_line(src, flavor="target", lang="zh-Hans", target_pause="keep").text
        == "来，乖乖把手指含进嘴里"
    )


def test_target_zh_half_exclaim_question_and_mid_ellipsis() -> None:
    assert clean_line("太爽了…!", flavor="target", lang="zh-Hans").text == "太爽了！"
    assert clean_line("真的吗……？", flavor="target", lang="zh-Hans").text == "真的吗？"
    assert clean_line("太爽了…!?", flavor="target", lang="zh-Hans").text == "太爽了！？"
    assert clean_line("呼…刚刚好舒服。", flavor="target", lang="zh-Hans").text == "呼……刚刚好舒服"
    assert (
        clean_line("呼…刚刚好舒服。", flavor="target", lang="zh-Hans", target_ellipsis="all").text
        == "呼刚刚好舒服"
    )
    assert (
        clean_line("呼…刚刚好舒服。", flavor="target", lang="zh-Hans", target_ellipsis="pause").text
        == "呼 刚刚好舒服"
    )
    assert (
        clean_line(
            "不要……停下来", flavor="target", lang="zh-Hans", target_ellipsis="pause", target_pause="wide"
        ).text
        == f"不要{WIDE_PAUSE}停下来"
    )
    assert (
        clean_line("Well... ok.", flavor="target", lang="en", target_ellipsis="pause").text
        == "Well ok"
    )
    # 纯英文不受中文全角规则影响
    assert clean_line("Are you ok?", flavor="target", lang="en").text == "Are you ok?"


def test_multiline_and_plan_clean() -> None:
    res = clean_cue_text("あ、\nい。")
    assert res.text == "あ\nい"
    assert res.end == 2
    assert res.mid == 0

    plan = plan_clean(["吸って…", "あの…そう", "「…」", "燃えちゃうぅぅ…!"])
    assert plan.texts == ["吸って", "あの…そう", "「…」", "燃えちゃうぅぅ!"]
    assert plan.changed == [0, 3]
    assert plan.skipped == [2]
    assert plan.end_marks == 2
    assert plan.mid_marks == 0


def test_empty_and_symbol_only_guard() -> None:
    assert clean_line("") == clean_line("")
    assert clean_line("   ").reverted is False
    assert clean_line("「…」").reverted is True
    assert clean_line("…？").reverted is True
    assert clean_line("（……）", flavor="target", lang="zh-Hans").reverted is True
    assert clean_line("…？", flavor="target", lang="zh-Hans").reverted is True
    # 本身未被改动过的纯问号不算 reverted
    unchanged = clean_line("？", flavor="target", lang="zh-Hans")
    assert unchanged.text == "？"
    assert unchanged.reverted is False


def _load_flatten_golden() -> list[dict]:
    data = json.loads(GOLDEN_PATH.read_text(encoding="utf-8"))
    return list(data["flatten_cases"])


@pytest.mark.parametrize("case", _load_flatten_golden(), ids=lambda c: c["name"])
def test_flatten_golden_cases_match_exactly(case: dict) -> None:
    text, breaks = flatten_newlines(case["input"])
    assert text == case["expected"]
    assert breaks == case["newlines"]
    # 幂等
    twice, breaks2 = flatten_newlines(text)
    assert twice == text
    assert breaks2 == 0


def test_clean_cue_text_flatten_newlines_combines_with_punct_rules() -> None:
    # 日文：先合行再清标点，保留句中省略号、删掉句中顿号与行尾句号
    res_ja = clean_cue_text("あの…\n吐いて、\nもう一回。", flatten_newlines_opt=True)
    assert res_ja.text == "あの…吐いてもう一回"
    assert res_ja.newlines == 2
    assert res_ja.end == 1
    assert res_ja.mid == 1

    # 中文译文：先合行再清标点，首行末尾逗号变成句中逗号 → 替换为单半角空格
    res_zh = clean_cue_text(
        "来，\n乖乖听话。",
        flavor="target",
        lang="zh-Hans",
        flatten_newlines_opt=True,
    )
    assert res_zh.text == "来 乖乖听话"
    assert res_zh.newlines == 1
    assert res_zh.end == 1
    assert res_zh.mid == 1

    plan = plan_clean(["一行\n二行", "正常单行"], flatten_newlines_opt=True)
    assert plan.texts == ["一行二行", "正常单行"]
    assert plan.changed == [0]
    assert plan.newlines == 1

