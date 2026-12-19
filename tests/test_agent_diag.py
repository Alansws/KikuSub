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


def test_standard_mode_anomalies_detect_antipatterns():
    """验证 WHOLE_CLIP_OVER_LIMIT / STEREO_HANDOFF_WITHOUT_RESCUE / FILLERS_AFTER_TRANSLATE / TRANSLATE_WITHOUT_PROMPT_RENDER。"""
    events = [
        {
            "op": "retry",
            "method": "POST",
            "path": "/api/jobs",
            "state_before": {"audio_channels": 2, "mode": "standard"},
            "params": {"job_id": "j1", "start": 241.0, "end": 259.0, "whole_clip": True},
        },
        {
            "op": "retry",
            "method": "POST",
            "path": "/api/jobs",
            "state_before": {"audio_channels": 2, "mode": "standard"},
            "params": {"job_id": "j2", "start": 706.0, "end": 768.0, "short_clip_fallback": True},
        },
        {
            "op": "propose",
            "method": "POST",
            "path": "/api/proposals/translate",
            "state_before": {"audio_channels": 2, "mode": "standard"},
            "params": {"kind": "translate", "range_from": 1, "range_to": 140},
        },
        {
            "op": "clean-fillers",
            "method": "POST",
            "path": "/api/cues/clean-fillers",
            "state_before": {"audio_channels": 2, "mode": "standard"},
            "params": {"apply": True},
            "metrics": {"applied": True, "changed": 7},
        },
        {
            "op": "handoff",
            "method": "POST",
            "path": "/api/handoff",
            "state_before": {"audio_channels": 2, "mode": "standard"},
            "params": {"start": 350.0, "end": 371.0, "tried_count": 1, "has_rescue": False},
        },
    ]
    alerts = agent_diag.detect_anomalies(events, {})
    codes = {a["code"] for a in alerts}
    assert "WHOLE_CLIP_OVER_LIMIT" in codes
    assert "STEREO_HANDOFF_WITHOUT_RESCUE" in codes
    assert "FILLERS_AFTER_TRANSLATE" in codes
    assert "TRANSLATE_WITHOUT_PROMPT_RENDER" in codes

    # 合规链路不应触发上述 4 条告警
    clean_events = [
        {
            "op": "rescue",
            "method": "POST",
            "path": "/api/evidence/rescue",
            "state_before": {"audio_channels": 2, "mode": "standard"},
            "params": {"start": 350.0, "end": 360.0},
        },
        {
            "op": "clean-fillers",
            "method": "POST",
            "path": "/api/cues/clean-fillers",
            "state_before": {"audio_channels": 2, "mode": "standard"},
            "params": {"apply": True},
        },
        {
            "op": "prompts",
            "method": "POST",
            "path": "/api/ai/prompts/render",
            "state_before": {"audio_channels": 2, "mode": "standard"},
            "params": {"kind": "translate"},
        },
        {
            "op": "propose",
            "method": "POST",
            "path": "/api/proposals/translate",
            "state_before": {"audio_channels": 2, "mode": "standard"},
            "params": {"kind": "translate"},
        },
        {
            "op": "handoff",
            "method": "POST",
            "path": "/api/handoff",
            "state_before": {"audio_channels": 2, "mode": "standard"},
            "params": {"start": 350.0, "end": 360.0, "has_rescue": True},
        },
    ]
    clean_codes = {a["code"] for a in agent_diag.detect_anomalies(clean_events, {})}
    assert not (
        clean_codes
        & {
            "WHOLE_CLIP_OVER_LIMIT",
            "STEREO_HANDOFF_WITHOUT_RESCUE",
            "FILLERS_AFTER_TRANSLATE",
            "TRANSLATE_WITHOUT_PROMPT_RENDER",
        }
    )


def test_diag_hooks_zero_plaintext_and_error_capture():
    """验证 diag_hooks 零明文提取 propose/handoff 参数与 4xx/5xx 脱敏错误。"""
    from server import diag_hooks

    secret_jp = "秘密の台詞テキスト"
    secret_zh = "绝密译文内容"
    params = diag_hooks.extract_diag_params(
        "POST",
        "/api/proposals/translate",
        {},
        {
            "kind": "translate",
            "dst_lang": "zh-Hans",
            "source": {"count": 2, "range": {"from": 1, "to": 2}},
            "items": [
                {"i": 1, "before": secret_jp, "after": secret_zh},
                {"i": 2, "before": "同じ", "after": "同じ"},
            ],
        },
    )
    assert params is not None
    assert params["kind"] == "translate"
    assert params["range_from"] == 1
    assert params["range_to"] == 2
    assert params["item_count"] == 2
    assert params["changed_count"] == 1
    assert secret_jp not in str(params)
    assert secret_zh not in str(params)

    # 敏感模式下 422 只保留错误码，绝不泄 detail
    _, err_std = diag_hooks.extract_diag_metrics_and_error(
        "/api/proposals/translate",
        422,
        {"code": "DIGEST_MISMATCH", "detail": f"mismatch on {secret_jp}"},
        sensitive=False,
    )
    assert "DIGEST_MISMATCH" in err_std
    _, err_sens = diag_hooks.extract_diag_metrics_and_error(
        "/api/proposals/translate",
        422,
        {"code": "DIGEST_MISMATCH", "detail": f"mismatch on {secret_jp}"},
        sensitive=True,
    )
    assert err_sens == "DIGEST_MISMATCH"
    assert secret_jp not in err_sens

