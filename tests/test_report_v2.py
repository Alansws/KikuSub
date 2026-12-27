from __future__ import annotations

import json
from pathlib import Path

from fastapi.testclient import TestClient

from core import handoff as handoff_store
from core import project_purge, qa_v2, report_v2
from core.pipeline import TranscribeResult
from core.subtitles import SubtitleCue
from server.app import ServerConfig, create_app

TOKEN = "report-v2-test-token"
AUTH = {"Authorization": f"Bearer {TOKEN}"}


def _make_media(path: Path, content: bytes = b"audio-bytes") -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(content)
    return path


def _sample_cues() -> list[SubtitleCue]:
    return [
        SubtitleCue(start=0.0, end=2.0, text="おはようございます"),
        SubtitleCue(start=2.5, end=5.0, text="今日はいい天気ですね"),
    ]


def test_receipt_persistence_empty_path_and_identity_isolation(tmp_path: Path):
    out_dir = tmp_path / "out"
    assert report_v2.save_run_receipt(out_dir, "", {"version": 2}) is None
    assert report_v2.load_run_receipt(out_dir, "") is None

    m1 = _make_media(tmp_path / "ep01" / "track.wav", b"1111")
    m2 = _make_media(tmp_path / "ep02" / "track.wav", b"222222")

    r1 = report_v2.build_run_receipt(
        media_path=m1,
        media_duration_s=120.0,
        job_id="job-1",
        mode="single",
        primary_engine="whisper",
        primary_engine_label="Anime Whisper",
        elapsed_s=10.0,
        cue_count_initial=2,
        out_filename="track.srt",
        out_path=str(out_dir / "track.srt"),
    )
    saved = report_v2.save_run_receipt(out_dir, m1, r1)
    assert saved is not None and saved.is_file()
    raw_json = saved.read_text(encoding="utf-8")
    assert "おはようございます" not in raw_json

    loaded1 = report_v2.load_run_receipt(out_dir, m1)
    assert loaded1 is not None
    assert loaded1["job_id"] == "job-1"
    assert loaded1["speed_x"] == 12.0
    assert loaded1["rtf"] == round(10.0 / 120.0, 4)

    # 同名异片（不同目录同文件名）绝不串报告
    assert report_v2.load_run_receipt(out_dir, m2) is None


def test_project_purge_and_relink_lifecycle(tmp_path: Path):
    out_dir = tmp_path / "out"
    old_m = _make_media(tmp_path / "src" / "drama.wav", b"old-data")
    new_m = _make_media(tmp_path / "lib" / "drama_renamed.wav", b"old-data")

    receipt = report_v2.build_run_receipt(
        media_path=old_m,
        media_duration_s=60.0,
        job_id="job-old",
        primary_engine="qwen",
        elapsed_s=5.0,
    )
    old_path = report_v2.save_run_receipt(out_dir, old_m, receipt)
    assert old_path is not None and old_path.is_file()

    # relink_media 迁移并更新 media_identity / media_name
    from server.routes_media import _relink_media_files

    migrated = _relink_media_files(old_m, new_m, out_dir)
    new_path = report_v2.receipt_path(out_dir, new_m)
    assert new_path.name in migrated
    assert new_path.is_file()
    loaded_new = report_v2.load_run_receipt(out_dir, new_m)
    assert loaded_new is not None
    assert loaded_new["media_name"] == "drama_renamed.wav"
    assert loaded_new["media_path"] == str(new_m)

    # project_purge reset 清掉 .report.json
    plan = project_purge.plan_project_purge(out_dir, new_m, mode="reset")
    assert new_path in plan["sidecars"]


def test_compute_subtitle_metrics_and_div_zero_safety():
    empty = report_v2.compute_subtitle_metrics([], media_duration_s=0.0)
    assert empty["cue_count"] == 0
    assert empty["coverage_ratio"] is None
    assert empty["avg_cps"] == 0.0
    assert empty["translation"]["completion_ratio"] == 0.0

    cues = _sample_cues()
    tr_sum = {
        "lang": "zh-Hans",
        "track_exists": True,
        "total_cues": 2,
        "translated_count": 1,
        "missing_count": 1,
        "stale_count": 0,
    }
    m = report_v2.compute_subtitle_metrics(
        cues,
        translation_summary=tr_sum,
        alt_cues=cues[:1],
        chapters=[{"title": "OP", "start": 0.0}],
        media_duration_s=10.0,
    )
    assert m["cue_count"] == 2
    assert m["coverage_ratio"] == 0.45
    assert m["avg_cps"] > 0.0
    assert m["has_alt_track"] is True
    assert m["alt_cue_count"] == 1
    assert m["chapter_count"] == 1
    assert m["translation"]["completion_ratio"] == 0.5


def test_build_project_report_readiness_and_1based_indices():
    cues = _sample_cues()
    metrics_src = report_v2.compute_subtitle_metrics(cues, media_duration_s=10.0)
    triage_clean = qa_v2.build_triage_report(cues, None, None)
    final_clean = qa_v2.build_final_report(
        triage_clean, None, None, None, None, source_only=True
    )

    # 1. 纯日文无译文轨 -> ready，不误报阻断
    rep_ready = report_v2.build_project_report(
        media_name="a.wav",
        review_source="transcription",
        metrics=metrics_src,
        final_qa=final_clean,
        triage_qa=triage_clean,
        cues=cues,
    )
    assert rep_ready["readiness"]["status"] == "ready"
    assert rep_ready["readiness"]["source_only"] is True
    assert rep_ready["blockers"] == []

    # 2. 译文缺失 1 条 + timeline 0 基转 1 基 + style_warning_count > 50
    metrics_bi = report_v2.compute_subtitle_metrics(
        cues,
        translation_summary={
            "lang": "zh-Hans",
            "track_exists": True,
            "total_cues": 2,
            "translated_count": 1,
            "missing_count": 1,
            "stale_count": 0,
        },
        media_duration_s=10.0,
    )
    final_fix = qa_v2.build_final_report(
        triage_clean,
        {"errors": 1, "warnings": 0},
        None,
        {
            "lang": "zh-Hans",
            "track_exists": True,
            "total_cues": 2,
            "translated_count": 1,
            "missing_count": 1,
            "stale_count": 0,
        },
        {"warning_count": 65, "warnings": [{"i": 1, "kind": "banned_word", "detail": "禁用词"}]},
        source_only=False,
    )
    rep_fix = report_v2.build_project_report(
        media_name="a.wav",
        review_source="transcription",
        metrics=metrics_bi,
        final_qa=final_fix,
        triage_qa=triage_clean,
        cues=cues,
        timeline_issues=[
            {"id": "ov:0", "kind": "overlap", "severity": "error", "cue_index": 0, "start": 0.0, "end": 2.0, "detail": "重叠"}
        ],
        translation_gap_indices=[1],
        style_warnings=[{"i": 1, "kind": "banned_word", "detail": "命中禁词"}],
        style_warning_count=65,
    )
    assert rep_fix["readiness"]["status"] == "needs_fix"
    by_id = {g["id"]: g for g in rep_fix["blockers"]}
    assert by_id["timeline_errors"]["items"][0]["cue_index"] == 1
    assert by_id["translation_gaps"]["items"][0]["cue_index"] == 2
    assert by_id["style_warnings"]["count"] == 65
    assert by_id["style_warnings"]["truncated"] == 64

    # 3. 只有 pending handoff -> ready_with_notes；resolved handoff 不计入
    rep_adv = report_v2.build_project_report(
        media_name="a.wav",
        review_source="transcription",
        metrics=metrics_src,
        final_qa=final_clean,
        triage_qa=triage_clean,
        cues=cues,
        handoff_items=[
            {"id": "h1", "start": 0.0, "end": 1.0, "status": "pending", "reason": "听不清"},
            {"id": "h2", "start": 2.0, "end": 3.0, "status": "resolved", "reason": "已解决"},
        ],
    )
    assert rep_adv["readiness"]["status"] == "ready_with_notes"
    assert rep_adv["readiness"]["advisory_count"] == 1
    assert len(rep_adv["advisories"][0]["items"]) == 1


def test_build_project_report_pending_qa_blocker_and_sensitive_redaction():
    cues = _sample_cues()
    metrics_src = report_v2.compute_subtitle_metrics(cues, media_duration_s=30.0)
    qa_payload = {
        "items": [
            {"id": "gap-high", "kind": "missed", "start": 10.0, "end": 12.8, "dur": 2.8, "rms": 0.09},
            {"id": "gap-low", "kind": "missed", "start": 15.0, "end": 16.1, "dur": 1.1, "rms": 0.06},
            {"id": "ens-pend", "kind": "ensemble", "start": 20.0, "end": 21.5, "text": "どう", "cues": [{"start": 20.0, "end": 21.5, "text": "どう"}]},
        ],
        "statuses": {},
    }
    triage = qa_v2.build_triage_report(cues, None, qa_payload, sensitive=True)
    final = qa_v2.build_final_report(triage, None, None, None, None, source_only=True, sensitive=True)
    rep = report_v2.build_project_report(
        media_name="secret.wav",
        review_source="transcription",
        metrics=metrics_src,
        final_qa=final,
        triage_qa=triage,
        cues=cues,
        sensitive=True,
    )
    assert rep["readiness"]["status"] == "needs_fix"
    assert rep["readiness"]["blocker_count"] == 2
    blk_by_id = {g["id"]: g for g in rep["blockers"]}
    assert "pending_qa" in blk_by_id
    assert blk_by_id["pending_qa"]["count"] == 2
    # 敏感模式零明文泄露
    assert "どう" not in json.dumps(rep, ensure_ascii=False)
    # 低优空档已在上游 build_triage_report 剔除，不再作为 advisory 重复出现
    adv_by_id = {g["id"]: g for g in rep["advisories"]}
    assert "ensemble_clean" not in adv_by_id
    assert "acoustic_gaps" not in adv_by_id


def test_sensitive_mode_redacts_all_texts():
    cues = [SubtitleCue(start=0.0, end=2.0, text="秘密台词テキスト")]
    metrics = report_v2.compute_subtitle_metrics(
        cues,
        translation_summary={
            "lang": "zh-Hans",
            "track_exists": True,
            "total_cues": 1,
            "translated_count": 0,
            "missing_count": 1,
            "stale_count": 0,
        },
        media_duration_s=5.0,
    )
    triage = {
        "blockers": {
            "garble_errors": [{"id": "g1", "cue_index": 1, "start": 0.0, "end": 2.0, "reason": "garble", "text": "秘密台词テキスト"}],
            "glossary_missing_target_count": 1,
            "glossary_missing_target_canonicals": ["秘密角色"],
        },
        "advisories": {
            "ensemble_clean": [{"id": "e1", "start": 0.0, "end": 1.0, "duration": 1.0, "text": "副轨秘密"}],
            "acoustic_gaps": [],
            "acoustic_gaps_total": 0,
            "garble_warnings": [],
        },
    }
    final_qa = {"passed": False, "source_only": False}
    rep = report_v2.build_project_report(
        media_name="secret.wav",
        review_source="transcription",
        metrics=metrics,
        final_qa=final_qa,
        triage_qa=triage,
        cues=cues,
        handoff_items=[{"id": "h1", "start": 0.0, "end": 1.0, "status": "pending", "reason": "手写敏感备注"}],
        translation_gap_indices=[0],
        style_warnings=[{"i": 1, "kind": "banned_word", "detail": "命中敏感词：禁词X"}],
        style_warning_count=1,
        sensitive=True,
    )
    dumped = json.dumps(rep, ensure_ascii=False)
    for secret in ("秘密台词テキスト", "秘密角色", "副轨秘密", "秘密A", "秘密B", "手写敏感备注", "禁词X"):
        assert secret not in dumped


def test_api_report_import_restart_and_legacy_job_id(tmp_path: Path):
    out_dir = tmp_path / "out"
    media = _make_media(tmp_path / "ep01.wav", b"wav-bytes")
    srt = tmp_path / "ep01.srt"
    srt.write_text("1\n00:00:00,000 --> 00:00:02,000\nおはようございます\n", encoding="utf-8")

    # 1. 无内存 job、导入 SRT 时返回 200 实时体检
    app1 = create_app(ServerConfig(token=TOKEN, output_dir=out_dir))
    c1 = TestClient(app1)
    m_res = c1.post("/api/media", headers=AUTH, json={"path": str(media)})
    assert m_res.status_code == 200
    c1.post("/api/session/bind", headers=AUTH, json={"media_id": m_res.json()["id"]})
    imp = c1.post("/api/cues/import", headers=AUTH, json={"path": str(srt)})
    assert imp.status_code == 200

    rep_imp = c1.get("/api/report", headers=AUTH)
    assert rep_imp.status_code == 200
    d_imp = rep_imp.json()
    assert d_imp["version"] == 2
    assert d_imp["metrics"]["cue_count"] == 1
    assert d_imp["readiness"]["status"] == "ready"
    assert d_imp["last_run"] is None

    # 2. 写入整片回执，重启新 app（内存 JobManager 为空）仍能恢复 last_run
    receipt = report_v2.build_run_receipt(
        media_path=media,
        media_duration_s=20.0,
        job_id="disk-job-1",
        primary_engine="whisper",
        primary_engine_label="Anime Whisper",
        elapsed_s=2.0,
        cue_count_initial=1,
        out_filename="ep01.srt",
        out_path=str(out_dir / "ep01.srt"),
    )
    pdir = out_dir / "projects" / c1.app.state.projects.active_project_id
    report_v2.save_run_receipt(out_dir, media, receipt, project_dir=pdir)

    # 添加一条 pending handoff，确认重启报告能正确读出 HandoffItem dataclass
    handoff_store.add_handoff(out_dir, media, start=0.5, end=1.5, reason="人耳复核", project_dir=pdir)

    app2 = create_app(ServerConfig(token=TOKEN, output_dir=out_dir))
    c2 = TestClient(app2)
    m2_id = c2.post("/api/media", headers=AUTH, json={"path": str(media)}).json()["id"]
    c2.post("/api/session/bind", headers=AUTH, json={"media_id": m2_id})
    c2.post("/api/cues/import", headers=AUTH, json={"path": str(srt)})
    rep_restart = c2.get("/api/report", headers=AUTH).json()
    assert rep_restart["last_run"]["job_id"] == "disk-job-1"
    assert rep_restart["readiness"]["status"] == "ready_with_notes"
    assert any(g["id"] == "handoff" for g in rep_restart["advisories"])

    # 3. 局部重转 replace_range 不覆写整片回执，也不被 ?job_id 破坏旧字段
    def fake_runner(req, on_progress=None, cancel_event=None, output_dir=None):
        return TranscribeResult(
            cues=[SubtitleCue(start=0.0, end=1.5, text="こんにちは")],
            out_path=out_dir / "ep01.srt",
            out_filename="ep01.srt",
            elapsed=1.0,
            char_count=5,
            interrupted=False,
            report_text="legacy",
            report_data={
                "overview": [{"label": "引擎", "value": "Anime Whisper"}],
                "params": [{"label": "模型", "value": "whisper"}],
                "quality": {"headline": "ok", "missed": 0, "hidden_missed": 0, "dropped": 0, "suspect": 0, "degraded": 0, "has_findings": False, "qwen_limited": False},
                "sections": [],
                "raw_text": "legacy",
            },
            audit_payload="",
            pending_qa=0,
            status_summary="ok",
            final_progress="done",
            preview="",
            table=[],
        )

    app2.state.jobs._runner = fake_runner
    j_res = c2.post(
        "/api/jobs",
        headers=AUTH,
        json={
            "kind": "transcribe",
            "media_id": m2_id,
            "engine": "whisper",
            "apply": "replace_range",
            "start": 0.0,
            "end": 2.0,
        },
    )
    assert j_res.status_code == 201
    job_id = j_res.json()["id"]
    import time as _time
    for _ in range(40):
        st = c2.get(f"/api/jobs/{job_id}", headers=AUTH).json()
        if st["status"] in {"done", "error", "cancelled"}:
            break
        _time.sleep(0.05)

    # 磁盘回执未被 replace_range 覆写
    disk_after = report_v2.load_run_receipt(out_dir, media, project_dir=pdir)
    assert disk_after is not None
    assert disk_after["job_id"] == "disk-job-1"

    # 显式传 ?job_id=... 保留旧字段且附加 v2 字段
    legacy_resp = c2.get(f"/api/report?job_id={job_id}", headers=AUTH)
    assert legacy_resp.status_code == 200
    legacy_data = legacy_resp.json()
    assert legacy_data["sections"] == []
    assert legacy_data["quality"]["missed"] == 0
    assert legacy_data["version"] == 2
    assert "readiness" in legacy_data
