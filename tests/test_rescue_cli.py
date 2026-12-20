"""`kikusub rescue` `--from-job` / `--export-track` / `--token` 与互斥校验单测。"""

from __future__ import annotations

import argparse
from pathlib import Path

import pytest

from tools.kikusub import cmd_rescue


class _FakeError(RuntimeError):
    pass


class _StubClient:
    def __init__(self, *, sensitive: bool = False, job_state: dict | None = None):
        self.sensitive = sensitive
        self.job_state = job_state or {}
        self.gets: list[str] = []
        self.posts: list[tuple[str, dict]] = []

    def is_sensitive(self) -> bool:
        return self.sensitive

    def get(self, path: str):
        self.gets.append(path)
        if path.startswith("/api/jobs/"):
            return dict(self.job_state)
        raise AssertionError(f"unexpected GET {path}")

    def post(self, path: str, body: dict, **_kw):
        self.posts.append((path, dict(body)))
        if path == "/api/cues/apply-range":
            return {
                "inserted": len(body.get("cues") or []),
                "removed": 0,
                "target_index": 1,
                "cue_count": 10,
                "label": body.get("label") or "",
                "qa_synced": True,
            }
        if path == "/api/rescue/export":
            return {
                "path": body.get("path") or "/tmp/default_clip.wav",
                "filename": Path(body.get("path") or "default_clip.wav").name,
                "size": 4096,
                "token": body.get("token"),
            }
        raise AssertionError(f"unexpected POST {path}")


def _ns(**overrides) -> argparse.Namespace:
    base = {
        "start": None,
        "end": None,
        "from_job": "",
        "engine": "",
        "adopt": "",
        "export_track": "",
        "token": "",
        "out": "",
        "label": "",
        "timeout": 60.0,
        "json": True,
    }
    base.update(overrides)
    return argparse.Namespace(**base)


def _run(client: _StubClient, args: argparse.Namespace) -> dict:
    captured: list[dict] = []
    return cmd_rescue.run_rescue(
        client,
        args,
        cli_error=_FakeError,
        current_engine_key=lambda _s: "whisper",
        poll_job=lambda *_a, **_kw: (_ for _ in ()).throw(AssertionError("should not poll")),
        redact_text_meta=lambda s: len(str(s or "")),
        tc=lambda sec: f"{sec:.2f}s",
        range_with_tc=lambda s0, s1: {
            "start": s0,
            "end": s1,
            "start_tc": f"{s0:.2f}s",
            "end_tc": f"{s1:.2f}s",
            "range_tc": f"{s0:.2f}s–{s1:.2f}s",
        },
        json_out=lambda obj: captured.append(obj),
    )


def _done_job(*, start: float = 0.0, end: float = 4.5, trimmed: list[str] | None = None) -> dict:
    return {
        "id": "job-123",
        "status": "done",
        "result": {
            "engine": "whisper",
            "trimmed": trimmed or [],
            "rescue": {
                "range": {"start": start, "end": end},
                "channels": 2,
                "channel_stats": {"dominant": "L", "effective_dominant": "L"},
                "elapsed": 1.2,
                "baseline": {"text": "原稿"},
                "b_track": {"exists": False},
                "candidates": [
                    {
                        "id": "L",
                        "label": "左声道",
                        "recipe": "left",
                        "text": "左耳台词",
                        "cues": [{"start": start, "end": end, "text": "左耳台词"}],
                        "quality": {"flag": "clean"},
                        "audio_url": "/media/rescue/0123456789abcdef.wav?token=secret",
                    }
                ],
            },
        },
    }


def test_rescue_from_job_adopt_zero_rerun_and_sensitive_redaction():
    # Standard: 零 POST /api/jobs，正确恢复 start=0.0 并采纳
    c_std = _StubClient(sensitive=False, job_state=_done_job(start=0.0, end=3.2))
    out_std = _run(c_std, _ns(from_job="job-123", adopt="L"))
    assert c_std.gets == ["/api/jobs/job-123"]
    assert [p[0] for p in c_std.posts] == ["/api/cues/apply-range"]
    assert out_std["job_id"] == "job-123"
    assert out_std["reused_job"] is True
    assert out_std["applied"] is True
    assert out_std["range"]["start"] == 0.0
    assert out_std["candidates"][0]["audio_token"] == "0123456789abcdef"

    # Sensitive: 零正文/零 audio_token 脱敏，且仍可回环 --adopt
    c_sens = _StubClient(sensitive=True, job_state=_done_job(start=1.5, end=4.0))
    out_sens = _run(c_sens, _ns(from_job="job-123", adopt="L"))
    assert out_sens["redacted"] is True
    assert "audio_url" not in out_sens["candidates"][0]
    assert "audio_token" not in out_sens["candidates"][0]
    assert "text" not in out_sens["candidates"][0]
    assert out_sens["applied"] is True


def test_rescue_from_job_errors_on_non_done_or_trimmed():
    c_running = _StubClient(job_state={"status": "running"})
    with pytest.raises(_FakeError, match="running"):
        _run(c_running, _ns(from_job="job-run"))

    c_trimmed = _StubClient(job_state=_done_job(trimmed=["rescue"]))
    with pytest.raises(_FakeError, match="--token"):
        _run(c_trimmed, _ns(from_job="job-trim"))


def test_rescue_export_track_and_token_standard_vs_sensitive(tmp_path: Path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    # Standard: --from-job --export-track 并将相对路径转为绝对路径
    c_std = _StubClient(sensitive=False, job_state=_done_job())
    out = _run(c_std, _ns(from_job="job-123", export_track="L", out="rel/clip.wav"))
    post_path, post_body = c_std.posts[0]
    assert post_path == "/api/rescue/export"
    assert post_body["token"] == "0123456789abcdef"
    assert post_body["path"] == str((tmp_path / "rel/clip.wav").resolve())
    assert out["export"]["exported_size"] == 4096

    # Standard: 纯 --token 导出
    c_tok = _StubClient(sensitive=False)
    out_tok = _run(c_tok, _ns(token="0123456789abcdef.wav", out="tok.wav"))
    assert out_tok["ok"] is True
    assert out_tok["token"] == "0123456789abcdef"
    assert c_tok.posts[0][1]["path"] == str((tmp_path / "tok.wav").resolve())

    # Sensitive: --export-track 与 --token 均硬拒
    c_sens = _StubClient(sensitive=True, job_state=_done_job())
    with pytest.raises(_FakeError, match="sensitive"):
        _run(c_sens, _ns(from_job="job-123", export_track="L"))
    with pytest.raises(_FakeError, match="sensitive"):
        _run(c_sens, _ns(token="0123456789abcdef"))


def test_rescue_parameter_mutual_exclusion():
    c = _StubClient()
    for bad in (
        _ns(token="0123456789abcdef", from_job="job-1"),
        _ns(token="0123456789abcdef", start=1.0, end=2.0),
        _ns(token="0123456789abcdef", adopt="L"),
        _ns(token="0123456789abcdef", export_track="L"),
        _ns(from_job="job-1", start=1.0, end=2.0),
        _ns(from_job="job-1", engine="whisper"),
        _ns(start=1.0, end=2.0, out="clip.wav"),
        _ns(start=1.0),
    ):
        with pytest.raises(_FakeError):
            _run(c, bad)
