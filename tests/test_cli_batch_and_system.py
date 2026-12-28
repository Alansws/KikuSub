"""Phase 2 CLI 测试：系统控制 (`system` / `report`)。"""

from __future__ import annotations

import json

from tools.kikusub import kikusub
from tests.cli_test_helpers import _Handler, _runtime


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
