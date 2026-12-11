"""S8 双端契约：`core/clip_range.py` 与 `lib/clipRange.ts` 必须读出同一组答案。

片段范围（clip）的常量与规则在两侧各写一份：`MIN_EDGE_OVERLAP_S = 0.1`、
`MIN_CLIP_S = 0.2`、文件名标签的清洗规则、"整条在内就算命中"的特例。
两侧漂移不会报错，只会让**界面预览的文件名 / 选中条数**和**真正导出的结果**不一致。

夹具 `tests/fixtures/clip_cases.json` 是同一份标准答案，Python 侧在这里读，
TS 侧在 `desktop/test/clip-parity.test.mjs` 读。改夹具 = 改契约，要单独说明理由。
"""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from core import clip_range as cr
from core.subtitles import SubtitleCue

FIXTURES = Path(__file__).resolve().parent / "fixtures" / "clip_cases.json"
CASES = json.loads(FIXTURES.read_text(encoding="utf-8"))


def _cues(name: str) -> list[SubtitleCue]:
    return [SubtitleCue(start=c["start"], end=c["end"], text=c["text"]) for c in CASES["cue_sets"][name]]


@pytest.mark.parametrize("item", CASES["clock"], ids=lambda i: f"{i['seconds']}s")
def test_clock_label_matches_fixture(item: dict) -> None:
    assert cr.clock_label(item["seconds"]) == item["label"]


@pytest.mark.parametrize("item", CASES["labels"], ids=lambda i: repr(i["title"])[:24])
def test_safe_label_matches_fixture(item: dict) -> None:
    assert cr.safe_label(item["title"]) == item["safe"]


@pytest.mark.parametrize("item", CASES["tags"], ids=lambda i: i["tag"])
def test_clip_tag_matches_fixture(item: dict) -> None:
    assert cr.clip_tag(item["start"], item["end"], item["title"]) == item["tag"]


@pytest.mark.parametrize("case", CASES["ranges"], ids=lambda c: f"{c['cues']}@{c['start']}-{c['end']}")
def test_cue_selection_matches_fixture(case: dict) -> None:
    selection = cr.select_cues_in_range(_cues(case["cues"]), case["start"], case["end"])
    assert selection.indices == case["indices"]
    assert [c.text for c in selection.cues] == case["texts"]


@pytest.mark.parametrize("case", CASES["shifts"], ids=lambda c: f"{c['cues']}@{c['start']}-{c['end']}")
def test_cue_shift_matches_fixture(case: dict) -> None:
    cues = _cues(case["cues"])
    translations = [f"t{i}" for i in range(len(cues))]
    shifted, texts = cr.shift_cues_to_clip(cues, translations, case["start"], case["end"])
    assert [{"start": c.start, "end": c.end, "text": c.text} for c in shifted] == case["shifted"]
    assert texts == case["translations"]


def test_constants_are_the_documented_values() -> None:
    """两侧都硬编码这两个数：改了要同时改 TS，并重跑这条。"""
    assert cr.MIN_EDGE_OVERLAP_S == 0.1
    assert cr.MIN_CLIP_S == 0.2


def test_every_fixture_case_is_exercised() -> None:
    """夹具里的样本数不能悄悄变少（防止有人为了让测试变绿删样本）。"""
    assert len(CASES["clock"]) >= 12
    assert len(CASES["labels"]) >= 10
    assert len(CASES["tags"]) >= 4
    assert len(CASES["ranges"]) >= 5
    assert len(CASES["shifts"]) >= 5
