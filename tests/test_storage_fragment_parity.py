"""双端契约：`core/storage.py` 与 `desktop/main/files.cjs` 必须对片段字幕达成 100% 一致。

夹具 `tests/fixtures/fragment_cleanup_cases.json` 是同一份标准答案，Python 侧在此读，
Node 侧在 `desktop/test/fragment-parity.test.cjs` 读。
"""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from core import storage

pytestmark = pytest.mark.regression

FIXTURES = Path(__file__).resolve().parent / "fixtures" / "fragment_cleanup_cases.json"
CASES = json.loads(FIXTURES.read_text(encoding="utf-8"))


@pytest.mark.parametrize("item", CASES["fragment_names"], ids=lambda i: i["name"])
def test_is_fragment_subtitle_matches_fixture(item: dict) -> None:
    assert storage.is_fragment_subtitle(item["name"]) is item["expected"]


@pytest.mark.parametrize(
    "item",
    CASES["media_stems"],
    ids=lambda i: f"{i['kind']}:{i['name']}",
)
def test_media_stem_of_matches_fixture(item: dict) -> None:
    assert storage.media_stem_of(item["name"], item["kind"]) == item["expected"]


@pytest.mark.parametrize("case", CASES["superseded_scenarios"], ids=lambda c: c["id"])
def test_is_superseded_fragment_matches_fixture(tmp_path: Path, case: dict) -> None:
    frag = tmp_path / case["fragment"]
    frag.write_text("1\n00:00:00,000 --> 00:00:01,000\nfrag\n", encoding="utf-8")
    bom_set = set(case.get("bom_files", []))
    for fname, content in case["files"].items():
        target = tmp_path / fname
        raw = ("\ufeff" + content) if fname in bom_set else content
        target.write_bytes(raw.encode("utf-8"))
    assert storage._is_superseded_fragment(tmp_path, frag) is case["expected"]


def test_every_fixture_case_is_exercised() -> None:
    """夹具样本数不能悄悄变少。"""
    assert len(CASES["fragment_names"]) >= 15
    assert len(CASES["media_stems"]) >= 8
    assert len(CASES["superseded_scenarios"]) >= 6
