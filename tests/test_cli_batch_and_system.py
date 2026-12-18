"""Phase 2 CLI 测试：批量队列 (`batch`)、系统控制 (`system` / `report`) 与 `job pause/resume`。"""

from __future__ import annotations

import json

from tools.kikusub import kikusub
from tests.cli_test_helpers import _Handler, _runtime


def test_batch_enqueue_default_steps_and_list(server, tmp_path, capsys):
    seen_enq = []

    def handle_enqueue(h, b):
        seen_enq.append(b)
        return (
            200,
            {
                "added": [{"id": "b1", "title": "ep01.mkv", "steps": ["transcribe"], "status": "queued"}],
                "snapshot": {
                    "paused": False,
                    "running_id": "",
                    "counts": {"total": 1, "queued": 1, "running": 0, "done": 0, "failed": 0},
                    "items": [{"id": "b1", "title": "ep01.mkv", "steps": ["transcribe"], "status": "queued", "percent": 0}],
                },
            },
        )

    _Handler.routes = {
        ("GET", "/api/health"): lambda h, b: (200, {"ok": True, "version": "9.9.9"}),
        ("POST", "/api/batch/enqueue"): handle_enqueue,
        ("GET", "/api/batch"): lambda h, b: (
            200,
            {
                "paused": False,
                "running_id": "",
                "counts": {"total": 1, "queued": 0, "running": 0, "done": 1, "failed": 0},
                "items": [{"id": "b1", "title": "ep01.mkv", "steps": ["transcribe"], "status": "done", "percent": 100}],
            },
        ),
    }
    rt = _runtime(tmp_path, server)
    assert kikusub.main(["batch", "enqueue", str(tmp_path / "ep01.mkv"), "--json", "--runtime", str(rt)]) == 0
    out = json.loads(capsys.readouterr().out)
    assert len(out["added"]) == 1
    assert "steps" not in seen_enq[0]  # 默认不传 --steps 时不覆盖后端默认 ["transcribe"]

    assert kikusub.main(["batch", "wait", "--quiet", "--json", "--runtime", str(rt)]) == 0
    wait_out = json.loads(capsys.readouterr().out)
    assert wait_out["counts"]["done"] == 1


def test_batch_pause_resume_config_retry_clear(server, tmp_path, capsys):
    calls = []
    _Handler.routes = {
        ("GET", "/api/health"): lambda h, b: (200, {"ok": True, "version": "9.9.9"}),
        ("POST", "/api/batch/pause"): lambda h, b: (calls.append("pause"), (200, {"paused": True, "counts": {}, "items": []}))[1],
        ("POST", "/api/batch/resume"): lambda h, b: (calls.append("resume"), (200, {"paused": False, "counts": {}, "items": []}))[1],
        ("POST", "/api/batch/apply-config"): lambda h, b: (calls.append(("config", b)), (200, {"paused": False, "counts": {}, "items": []}))[1],
        ("POST", "/api/batch/retry-failed"): lambda h, b: (calls.append("retry-failed"), (200, {"paused": False, "counts": {}, "items": []}))[1],
        ("POST", "/api/batch/clear-failed"): lambda h, b: (calls.append("clear-failed"), (200, {"paused": False, "counts": {}, "items": []}))[1],
    }
    rt = _runtime(tmp_path, server)
    assert kikusub.main(["batch", "pause", "--json", "--runtime", str(rt)]) == 0
    assert kikusub.main(["batch", "resume", "--json", "--runtime", str(rt)]) == 0
    assert kikusub.main(["batch", "config", "--steps", "transcribe,translate", "--lang", "zh-Hans", "--json", "--runtime", str(rt)]) == 0
    assert kikusub.main(["batch", "retry-failed", "--json", "--runtime", str(rt)]) == 0
    assert kikusub.main(["batch", "clear", "--failed", "--json", "--runtime", str(rt)]) == 0
    capsys.readouterr()
    assert calls[0] == "pause"
    assert calls[1] == "resume"
    assert calls[2][1]["steps"] == ["transcribe", "translate"]
    assert calls[2][1]["target_lang"] == "zh-Hans"


def test_job_pause_and_resume(server, tmp_path, capsys):
    _Handler.routes = {
        ("GET", "/api/health"): lambda h, b: (200, {"ok": True, "version": "9.9.9"}),
        ("GET", "/api/jobs"): lambda h, b: (200, {"active": {"id": "j99", "kind": "export"}}),
        ("POST", "/api/jobs/j99/pause"): lambda h, b: (200, {"paused": True}),
        ("POST", "/api/jobs/j99/resume"): lambda h, b: (200, {"paused": False}),
    }
    rt = _runtime(tmp_path, server)
    assert kikusub.main(["job", "pause", "--json", "--runtime", str(rt)]) == 0
    assert json.loads(capsys.readouterr().out)["paused"] is True
    assert kikusub.main(["job", "resume", "j99", "--json", "--runtime", str(rt)]) == 0
    assert json.loads(capsys.readouterr().out)["paused"] is False


def test_system_memory_release_unload_storage_report(server, tmp_path, capsys):
    _Handler.routes = {
        ("GET", "/api/health"): lambda h, b: (200, {"ok": True, "version": "9.9.9"}),
        ("GET", "/api/system/memory"): lambda h, b: (200, {"rss_mb": 420.5, "loaded_count": 1, "loaded": []}),
        ("POST", "/api/system/release-memory"): lambda h, b: (
            200,
            {"ok": True, "rss_before_mb": 420.5, "rss_after_mb": 210.0, "freed_mb": 210.5},
        ),
        ("POST", "/api/ai/local-model/unload"): lambda h, b: (200, {"ok": True, "managed_only": bool(b.get("managed_only"))}),
        ("GET", "/api/storage/usage"): lambda h, b: (200, {"output_dir": str(tmp_path), "categories": []}),
        ("POST", "/api/storage/prune"): lambda h, b: (200, {"ok": True, "key": b["key"], "removed": 3}),
        ("GET", "/api/report"): lambda h, b: (200, {"job_id": "j1", "out_filename": "a.srt", "quality": {"missed": 0}}),
    }
    rt = _runtime(tmp_path, server)
    assert kikusub.main(["system", "memory", "--json", "--runtime", str(rt)]) == 0
    assert json.loads(capsys.readouterr().out)["rss_mb"] == 420.5

    assert kikusub.main(["system", "release", "--no-tts", "--json", "--runtime", str(rt)]) == 0
    assert json.loads(capsys.readouterr().out)["freed_mb"] == 210.5

    assert kikusub.main(["system", "unload-llm", "--managed-only", "--json", "--runtime", str(rt)]) == 0
    assert json.loads(capsys.readouterr().out)["managed_only"] is True

    assert kikusub.main(["system", "prune", "--key", "audio_cache", "--json", "--runtime", str(rt)]) == 0
    assert json.loads(capsys.readouterr().out)["key"] == "audio_cache"

    assert kikusub.main(["report", "--json", "--runtime", str(rt)]) == 0
    assert json.loads(capsys.readouterr().out)["job_id"] == "j1"
