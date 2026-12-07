"""Step 5.2：agent_diag DUPLICATE_HEAVY_CALL 判重口径与辅助 GET 防误报回归测试。"""

from __future__ import annotations

import pytest

from core import agent_diag


def test_duplicate_heavy_call_ignores_transcribe_aux_get_and_same_job_id():
    """单次 transcribe --async 附带的 GET 辅助请求或同 job_id 生命周期事件不误报重复。"""
    events = [
        # 历史遗留形态：GET /api/chapters、GET /api/settings 带 cli_cmd=transcribe
        {
            "op": "transcribe",
            "method": "GET",
            "path": "/api/chapters",
            "elapsed_ms": 4,
            "state_before": {"workspace_revision": 6},
            "params": None,
        },
        {
            "op": "transcribe",
            "method": "GET",
            "path": "/api/settings",
            "elapsed_ms": 3,
            "state_before": {"workspace_revision": 6},
            "params": None,
        },
        # 同一 job_id 的提交 + 完成记录
        {
            "op": "transcribe",
            "method": "POST",
            "path": "/api/jobs",
            "elapsed_ms": 15,
            "state_before": {"workspace_revision": 6, "scope_label": "章节三"},
            "params": {
                "job_id": "job-101",
                "engine": "qwen",
                "apply": "replace_range",
                "start": 8325.0,
                "end": 9374.0,
                "chapter": "章节三",
            },
        },
        {
            "op": "transcribe",
            "method": "JOB",
            "path": "/api/jobs/job-101",
            "elapsed_ms": 42000,
            "state_before": {"workspace_revision": 6, "scope_label": "章节三"},
            "params": {
                "job_id": "job-101",
                "engine": "qwen",
                "apply": "replace_range",
                "start": 8325.0,
                "end": 9374.0,
                "chapter": "章节三",
            },
        },
    ]
    alerts = agent_diag.detect_anomalies(events, {})
    assert not any(a["code"] == "DUPLICATE_HEAVY_CALL" for a in alerts)


def test_duplicate_heavy_call_distinguishes_transcribe_ranges_and_catches_real_dups():
    """不同区间/章节不误报；同一修订+同区间+不同 job_id 真实重跑必须告警。"""
    distinct_ranges = [
        {
            "op": "transcribe",
            "method": "JOB",
            "path": "/api/jobs/job-a",
            "elapsed_ms": 10000,
            "state_before": {"workspace_revision": 6},
            "params": {"job_id": "job-a", "engine": "qwen", "start": 0.0, "end": 600.0, "chapter": "章节一"},
        },
        {
            "op": "transcribe",
            "method": "JOB",
            "path": "/api/jobs/job-b",
            "elapsed_ms": 12000,
            "state_before": {"workspace_revision": 6},
            "params": {"job_id": "job-b", "engine": "qwen", "start": 600.0, "end": 1200.0, "chapter": "章节二"},
        },
    ]
    assert not any(a["code"] == "DUPLICATE_HEAVY_CALL" for a in agent_diag.detect_anomalies(distinct_ranges, {}))

    real_dup = [
        {
            "op": "transcribe",
            "method": "JOB",
            "path": "/api/jobs/job-x1",
            "elapsed_ms": 15000,
            "state_before": {"workspace_revision": 6},
            "params": {"job_id": "job-x1", "engine": "qwen", "start": 8325.0, "end": 9374.0, "chapter": "章节三"},
        },
        {
            "op": "transcribe",
            "method": "JOB",
            "path": "/api/jobs/job-x2",
            "elapsed_ms": 18000,
            "state_before": {"workspace_revision": 6},
            "params": {"job_id": "job-x2", "engine": "qwen", "start": 8325.0, "end": 9374.0, "chapter": "章节三"},
        },
    ]
    alerts = agent_diag.detect_anomalies(real_dup, {})
    dup_alerts = [a for a in alerts if a["code"] == "DUPLICATE_HEAVY_CALL"]
    assert len(dup_alerts) == 1
    assert dup_alerts[0]["count"] == 2
    assert dup_alerts[0]["wasted_s"] == pytest.approx(18.0)


def test_middleware_does_not_mislabel_aux_metadata_gets_as_transcribe(tmp_path):
    """CLI transcribe 发出的 GET /api/chapters 与 /api/settings 不被记作 op=transcribe。"""
    pytest.importorskip("fastapi")
    from fastapi.testclient import TestClient

    from server.app import create_app
    from server.config import ServerConfig

    token = "diag-aux-token"
    headers = {
        "Authorization": f"Bearer {token}",
        "X-Kikusub-Actor": "cli",
        "X-Kikusub-Command": "transcribe",
    }
    app = create_app(ServerConfig(token=token, output_dir=tmp_path, settings_path=tmp_path / "settings.json"))
    client = TestClient(app)

    assert client.get("/api/chapters", headers=headers).status_code == 200
    assert client.get("/api/settings", headers=headers).status_code == 200

    diag = client.get("/api/diagnostics/runs/latest?events=1", headers={"Authorization": f"Bearer {token}"})
    assert diag.status_code == 200, diag.text
    data = diag.json()
    events = data.get("events") or []
    assert not any(ev.get("op") == "transcribe" for ev in events)
    assert not any(
        a.get("code") == "DUPLICATE_HEAVY_CALL"
        for a in (data.get("digest") or {}).get("anomalies") or []
    )
