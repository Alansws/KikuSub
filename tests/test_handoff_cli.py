"""`kikusub handoff add` Standard 模式多模态原声试听前置门禁单测。"""

from __future__ import annotations

import argparse
import json
from pathlib import Path

import pytest

from tools.kikusub import cmd_ai
from tools.kikusub.cli_common import CliError


class _StubClient:
    def __init__(self, *, sensitive: bool = False):
        self.sensitive = sensitive
        self.posts: list[tuple[str, dict]] = []

    def is_sensitive(self) -> bool:
        return self.sensitive

    def get(self, path: str):
        if path == "/api/session":
            return {"media": {"channels": 1}}
        raise AssertionError(f"unexpected GET {path}")

    def post(self, path: str, body: dict, **_kw):
        self.posts.append((path, dict(body)))
        if path == "/api/handoff/batch":
            return {"added": len(body.get("items") or []), "pending": len(body.get("items") or []), "qa_synced": 0}
        return {"item": {"id": "h1", "reason": body.get("reason") or ""}, "pending": 1}


def _ns(**overrides) -> argparse.Namespace:
    base = {
        "handoff_action": "add",
        "start": 10.0,
        "end": 14.0,
        "file": "",
        "reason": "极轻耳语听不清",
        "tried": [],
        "raw_dbfs": None,
        "vocals_dbfs": None,
        "skip_ear": False,
        "json": True,
    }
    base.update(overrides)
    return argparse.Namespace(**base)


def test_standard_handoff_add_requires_ear_or_skip_ear():
    c = _StubClient(sensitive=False)
    with pytest.raises(CliError) as exc_info:
        cmd_ai.cmd_handoff(c, _ns(tried=["rescue(whisper L/R)"]))
    assert exc_info.value.error_code == "HANDOFF_EAR_REQUIRED"
    assert c.posts == []

    # 带 multimodal-ear 标记放行
    out_ear = cmd_ai.cmd_handoff(c, _ns(tried=["rescue(whisper L/R)", "multimodal-ear(L)"]))
    assert out_ear["pending"] == 1
    assert len(c.posts) == 1

    # 显式 --skip-ear 放行
    out_skip = cmd_ai.cmd_handoff(c, _ns(tried=["whisper"], skip_ear=True))
    assert out_skip["pending"] == 1
    assert len(c.posts) == 2


def test_standard_handoff_batch_requires_ear_on_every_row(tmp_path: Path):
    batch_path = tmp_path / "batch.json"
    batch_path.write_text(
        json.dumps(
            {
                "items": [
                    {"start": 1.0, "end": 3.0, "reason": "r1", "tried": ["multimodal-ear(L)"]},
                    {"start": 5.0, "end": 7.0, "reason": "r2", "tried": ["rescue(whisper R)"]},
                ]
            },
            ensure_ascii=False,
        ),
        encoding="utf-8",
    )
    c = _StubClient(sensitive=False)
    with pytest.raises(CliError) as exc_info:
        cmd_ai.cmd_handoff(c, _ns(file=str(batch_path), start=None, end=None))
    assert exc_info.value.error_code == "HANDOFF_EAR_REQUIRED"
    assert "2" in str(exc_info.value)
    assert c.posts == []

    # 显式 --skip-ear 放行批量
    out = cmd_ai.cmd_handoff(c, _ns(file=str(batch_path), start=None, end=None, skip_ear=True))
    assert out["added"] == 2
    assert len(c.posts) == 1


def test_sensitive_handoff_add_bypasses_ear_gate(tmp_path: Path):
    c = _StubClient(sensitive=True)
    # 单条
    out_single = cmd_ai.cmd_handoff(c, _ns(tried=["rescue(whisper L/R)"]))
    assert out_single["pending"] == 1
    assert len(c.posts) == 1

    # 批量
    batch_path = tmp_path / "sens_batch.json"
    batch_path.write_text(
        json.dumps([{"start": 1.0, "end": 3.0, "reason": "r1", "tried": ["whisper"]}], ensure_ascii=False),
        encoding="utf-8",
    )
    out_batch = cmd_ai.cmd_handoff(c, _ns(file=str(batch_path), start=None, end=None))
    assert out_batch["added"] == 1
    assert len(c.posts) == 2
