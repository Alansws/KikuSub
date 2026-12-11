"""阶段打点（`core/obs.py`）的格式与错误码映射测试。

这些断言是契约：日志字段名一旦被人改掉，`grep stage=... | awk` 与诊断包里的
时间线就会失效，而且不会有任何显式报错——只能靠这里拦住。
"""

from __future__ import annotations

import logging

import pytest

from core import obs
from core.ai_client import AiError


def _lines(caplog) -> list[str]:
    return [record.getMessage() for record in caplog.records if record.name == "kikusub.stage"]


def test_success_line_has_fixed_prefix(caplog):
    caplog.set_level(logging.INFO, logger="kikusub.stage")
    with obs.stage("transcribe.asr", engine="qwen", cues=12):
        pass

    (line,) = _lines(caplog)
    assert line.startswith("stage=transcribe.asr ok=true duration_ms=")
    assert "error_code=-" in line
    assert "engine=qwen" in line
    assert "cues=12" in line


def test_failure_line_records_code_and_reraises(caplog):
    caplog.set_level(logging.INFO, logger="kikusub.stage")

    class ExportError(RuntimeError):
        pass

    with pytest.raises(ExportError):
        with obs.stage("export.encode", codec="hevc"):
            raise ExportError("boom")

    (line,) = _lines(caplog)
    assert "ok=false" in line
    assert "error_code=EXPORT_FAILED" in line
    assert "codec=hevc" in line


def test_unknown_exception_maps_to_internal(caplog):
    caplog.set_level(logging.INFO, logger="kikusub.stage")
    with pytest.raises(KeyError):
        with obs.stage("workspace.flush"):
            raise KeyError("nope")
    assert "error_code=INTERNAL" in _lines(caplog)[0]


def test_disk_full_is_recognised():
    exc = OSError(28, "No space left on device")
    assert obs.error_code_for(exc) == "DISK_FULL"


def test_ai_status_maps_to_stable_codes():
    assert obs.error_code_for(AiError("no key", status=401)) == "AI_NOT_CONFIGURED"
    assert obs.error_code_for(AiError("forbidden", status=403)) == "AI_AUTH_FAILED"
    assert obs.error_code_for(AiError("slow down", status=429)) == "AI_RATE_LIMITED"
    assert obs.error_code_for(AiError("upstream", status=503)) == "AI_UPSTREAM_ERROR"


def test_values_are_sanitised():
    """字段值不能带换行或竖线：一行一条日志才能被 grep/awk 可靠切分。"""
    assert obs._fmt("a\nb|c") == "a b/c"
    assert obs._fmt(True) == "true"
    assert obs._fmt(None) == "-"
    assert obs._fmt(1.234) == "1.2"
    assert len(obs._fmt("x" * 500)) == obs._MAX_VALUE_CHARS
