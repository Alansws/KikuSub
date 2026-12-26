"""Tests for `kikusub propose polish/translate --auto-digest` lightweight patch mode."""

from __future__ import annotations

import argparse
import json
from pathlib import Path

import pytest

from tools.kikusub.cli_common import CliError
from tools.kikusub.cmd_ai import _compute_source_digest, _hydrate_auto_digest_proposal, cmd_propose
from tools.kikusub.kikusub import build_parser


class _FakeClient:
    def __init__(self, cues: list[str], *, sensitive: bool = False) -> None:
        self.cues = [{"text": t} for t in cues]
        self._sensitive = sensitive
        self.port = 12345
        self.project_id = "prj_test"
        self.posted: list[tuple[str, dict]] = []

    def is_sensitive(self) -> bool:
        return self._sensitive

    def get(self, path: str) -> dict:
        if path == "/api/cues":
            return {"cues": self.cues}
        if path == "/api/glossary":
            return {"count": 1, "entities": [{"canonical": "A", "target": "甲"}], "missing_target_count": 0}
        if path.startswith("/api/qa/garble"):
            return {"errors": [], "warnings": []}
        return {}

    def post(self, path: str, body: dict, timeout: int = 30) -> dict:
        self.posted.append((path, body))
        if path == "/api/ai/proposal":
            prop = body["proposal"]
            return {
                "path": "/tmp/proposal.json",
                "count": len(prop["items"]),
                "range": prop["source"]["range"],
                "warnings": [],
            }
        if path == "/api/style-memory/lint":
            return {"warnings": [], "warning_count": 0}
        return {"ok": True}


def test_digest_matches_reference_vector() -> None:
    assert (
        _compute_source_digest(["おはよう", "またね"])
        == "f8d325855653a38f0700e3e83825e1263bc913edbc3c4874328595aec08d7982"
    )


def test_polish_auto_digest_sparse_items_and_range() -> None:
    client = _FakeClient(["おはよう", "またね", "ありがとう"])
    hydrated = _hydrate_auto_digest_proposal(
        client,  # type: ignore[arg-type]
        "polish",
        {"items": [{"i": 2, "after": "またね!", "note": "补感叹号"}]},
        start=1,
        end=3,
    )
    assert hydrated["version"] == 1
    assert hydrated["kind"] == "polish"
    assert hydrated["source"]["count"] == 3
    assert hydrated["source"]["range"] == {"from": 1, "to": 3}
    assert hydrated["source"]["digest"] == _compute_source_digest(["おはよう", "またね", "ありがとう"])
    assert hydrated["items"] == [
        {"i": 1, "before": "おはよう", "after": "おはよう"},
        {"i": 2, "before": "またね", "after": "またね!", "note": "补感叹号"},
        {"i": 3, "before": "ありがとう", "after": "ありがとう"},
    ]


def test_translate_auto_digest_flat_map_and_end_to_end(tmp_path: Path) -> None:
    client = _FakeClient(["おはよう", "またね", "ありがとう"])
    patch_file = tmp_path / "zh.json"
    patch_file.write_text(json.dumps({"1": "早安", "2": "回头见"}, ensure_ascii=False), encoding="utf-8")

    parser = build_parser()
    parsed = parser.parse_args(
        ["propose", "translate", "--lang", "zh-Hans", "--file", str(patch_file), "--from", "1", "--to", "2", "--auto-digest"]
    )
    assert parsed.auto_digest is True
    assert parsed.start == 1
    assert parsed.end == 2

    res = cmd_propose(client, parsed)  # type: ignore[arg-type]
    assert res["count"] == 2
    assert res["range"] == {"from": 1, "to": 2}
    posted_proposal = client.posted[0][1]["proposal"]
    assert posted_proposal["dst_lang"] == "zh-Hans"
    assert posted_proposal["source"]["digest"] == _compute_source_digest(["おはよう", "またね"])
    assert posted_proposal["items"][0] == {"i": 1, "before": "おはよう", "after": "早安"}
    assert posted_proposal["items"][1] == {"i": 2, "before": "またね", "after": "回头见"}


def test_auto_digest_rejects_before_drift() -> None:
    client = _FakeClient(["おはよう", "またね"])
    with pytest.raises(CliError) as exc_info:
        _hydrate_auto_digest_proposal(
            client,  # type: ignore[arg-type]
            "polish",
            {"items": [{"i": 1, "before": "違う原文", "after": "おはよう!"}]},
        )
    assert exc_info.value.error_code == "SOURCE_DRIFT"


def test_translate_auto_digest_rejects_missing_index() -> None:
    client = _FakeClient(["a", "b", "c"])
    with pytest.raises(CliError, match="缺少 1 条译文"):
        _hydrate_auto_digest_proposal(
            client,  # type: ignore[arg-type]
            "translate",
            {"1": "甲", "3": "丙"},
            start=1,
            end=3,
            lang="zh-Hans",
        )


def test_translate_auto_digest_missing_index_chapter_hint_and_translate_gap_pairing(
    tmp_path: Path,
) -> None:
    from tools.kikusub.cmd_ai import cmd_translate_gap

    class _ChapterFakeClient(_FakeClient):
        def __init__(self, cues: list[str], *, lease: str = "") -> None:
            super().__init__(cues)
            self.lease = lease

        def get(self, path: str) -> dict:
            if path.startswith("/api/cues?chapter="):
                return {"cues": self.cues}
            return super().get(path)

        def post(self, path: str, body: dict, timeout: int = 30) -> dict:
            self.posted.append((path, body))
            if path == "/api/translations/gap":
                return {
                    "applied": len(body.get("items") or []),
                    "changed": len(body.get("items") or []),
                    "kept": 2,
                    "kept_empty": 0,
                    "pending": 0,
                    "count": 3,
                }
            return super().post(path, body, timeout=timeout)

    client_ch = _ChapterFakeClient(["a", "b", "c"])
    with pytest.raises(CliError, match=r"translate-gap --chapter P3 --lease"):
        _hydrate_auto_digest_proposal(
            client_ch,  # type: ignore[arg-type]
            "translate",
            {"1": "甲", "3": "丙"},
            start=1,
            end=3,
            lang="zh-Hans",
            chapter="P3",
        )

    gap_file = tmp_path / "gap.json"
    gap_file.write_text(
        json.dumps({"items": [{"i": 2, "before": "b", "after": "乙"}]}, ensure_ascii=False),
        encoding="utf-8",
    )
    parser = build_parser()

    # 单传 --chapter 缺 --lease（dry-run 也必须报错）
    args_ch_only = parser.parse_args(
        ["translate-gap", "--lang", "zh-Hans", "--chapter", "P3", "--file", str(gap_file)]
    )
    with pytest.raises(CliError, match="--lease"):
        cmd_translate_gap(_ChapterFakeClient(["a", "b", "c"], lease=""), args_ch_only)  # type: ignore[arg-type]

    # 单传 --lease 缺 --chapter（dry-run 也必须报错）
    args_lease_only = parser.parse_args(
        ["translate-gap", "--lang", "zh-Hans", "--file", str(gap_file)]
    )
    with pytest.raises(CliError, match="--chapter"):
        cmd_translate_gap(_ChapterFakeClient(["a", "b", "c"], lease="L-xyz"), args_lease_only)  # type: ignore[arg-type]

    # 同时传入 --chapter 与 --lease：透传至 /api/translations/gap
    args_both = parser.parse_args(
        ["translate-gap", "--lang", "zh-Hans", "--chapter", "P3", "--file", str(gap_file), "--apply"]
    )
    c_both = _ChapterFakeClient(["a", "b", "c"], lease="L-xyz")
    cmd_translate_gap(c_both, args_both)  # type: ignore[arg-type]
    gap_calls = [b for p, b in c_both.posted if p == "/api/translations/gap"]
    assert len(gap_calls) == 1
    assert gap_calls[0]["chapter"] == "P3"
    assert gap_calls[0]["lease"] == "L-xyz"
    assert gap_calls[0]["items"] == [{"i": 2, "before": "b", "after": "乙"}]


def test_auto_digest_blocked_in_sensitive_mode() -> None:
    client = _FakeClient(["a"], sensitive=True)
    with pytest.raises(CliError, match="Sensitive"):
        _hydrate_auto_digest_proposal(
            client,  # type: ignore[arg-type]
            "polish",
            {"1": "b"},
        )


def test_propose_translate_forwards_style_profile_to_lint(tmp_path: Path) -> None:
    client = _FakeClient(["おはよう", "またね"])
    patch_file = tmp_path / "zh.json"
    patch_file.write_text(json.dumps({"1": "早安", "2": "回头见"}, ensure_ascii=False), encoding="utf-8")

    parser = build_parser()
    parsed = parser.parse_args(
        [
            "propose",
            "translate",
            "--lang",
            "zh-Hans",
            "--file",
            str(patch_file),
            "--from",
            "1",
            "--to",
            "2",
            "--auto-digest",
            "--style-profile",
            "default",
        ]
    )
    assert parsed.style_profile == "default"
    cmd_propose(client, parsed)  # type: ignore[arg-type]

    lint_calls = [body for path, body in client.posted if path == "/api/style-memory/lint"]
    assert len(lint_calls) == 1
    assert lint_calls[0]["profile"] == "default"


def test_propose_translate_style_profile_off_alias(tmp_path: Path) -> None:
    client = _FakeClient(["おはよう"])
    patch_file = tmp_path / "zh.json"
    patch_file.write_text(json.dumps({"1": "早安"}, ensure_ascii=False), encoding="utf-8")

    parser = build_parser()
    parsed = parser.parse_args(
        [
            "propose",
            "translate",
            "--lang",
            "zh-Hans",
            "--file",
            str(patch_file),
            "--auto-digest",
            "--style-profile",
            "关闭",
        ]
    )
    cmd_propose(client, parsed)  # type: ignore[arg-type]

    lint_calls = [body for path, body in client.posted if path == "/api/style-memory/lint"]
    assert lint_calls[0]["profile"] == "off"
