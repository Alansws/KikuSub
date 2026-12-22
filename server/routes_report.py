"""工程体检与转写报告路由（Report v2）。

- 不传 `job_id`：基于当前会话实时计算交付就绪度、字幕/双语指标与 QA v2 分诊明细，
  并自动回退磁盘 `reports/{stem}.{media_identity}.report.json` 转写回执（永不因无内存 job 报 404）。
- 显式传 `job_id`：完整保留旧版 `sections` / `overview` / `params` / `quality` 契约，
  同时附加 Report v2 顶层字段。
"""

from __future__ import annotations

from pathlib import Path

from fastapi import APIRouter, Depends, HTTPException, Request

from core import report_v2

from . import qa_helpers
from .deps import get_session
from .errors import ApiError
from .jobs import JobNotFound
from .payloads import _output_dir
from .security import require_token
from .sessions import Session

router = APIRouter(tags=["report"], dependencies=[Depends(require_token)])


def _media_duration_or_zero(request: Request, session: Session) -> float:
    if not session.media_id:
        return 0.0
    try:
        info = request.app.state.media.get(session.media_id)
        return max(0.0, float(getattr(info, "duration", 0.0) or 0.0))
    except Exception:  # noqa: BLE001
        return 0.0


def _receipt_from_memory_job(job, mpath: str, media_duration_s: float) -> dict | None:
    if job is None:
        return None
    res = job.result if isinstance(job.result, dict) else {}
    existing = res.get("run_receipt")
    if isinstance(existing, dict):
        return existing
    if not isinstance(res.get("report"), dict):
        return None
    report_data = res["report"]
    is_dual = bool(res.get("dual"))
    return report_v2.build_run_receipt(
        media_path=mpath,
        media_name=Path(mpath).name if mpath else "",
        media_duration_s=media_duration_s,
        job_id=str(getattr(job, "id", "") or ""),
        mode="dual" if is_dual else "single",
        primary_engine=str(res.get("primary_engine") or ""),
        primary_engine_label=str(res.get("primary_engine") or ""),
        secondary_engine=str(res.get("secondary_engine") or ""),
        secondary_engine_label=str(res.get("secondary_engine") or ""),
        secondary_error=str(res.get("secondary_error") or ""),
        secondary_cancelled=bool(res.get("secondary_cancelled", False)),
        elapsed_s=float(res.get("elapsed") or 0.0),
        cue_count_initial=int(res.get("primary_cues") or res.get("cue_count") or 0),
        alt_cue_count=int(res.get("secondary_cues") or 0),
        ensemble_count=int(res.get("ensemble_count") or 0),
        interrupted=bool(res.get("interrupted", False)),
        time_slice_desc=str(res.get("time_slice_desc") or "全片完整转录"),
        out_filename=str(res.get("out_filename") or ""),
        out_path=str(res.get("out_path") or ""),
        report_data=report_data,
    )


def _resolve_last_run(
    request: Request,
    session: Session,
    mpath: str,
    media_duration_s: float,
) -> dict | None:
    manager = request.app.state.jobs
    latest_job = manager.latest_completed(("transcribe", "dual"))
    if (
        latest_job is not None
        and session.media_id
        and isinstance(latest_job.result, dict)
        and latest_job.result.get("media_id") == session.media_id
    ):
        mem_receipt = _receipt_from_memory_job(latest_job, mpath, media_duration_s)
        if mem_receipt is not None:
            return mem_receipt
    if mpath:
        return report_v2.load_run_receipt(
            _output_dir(request), mpath, project_dir=session.project_dir or None
        )
    return None


def _build_v2_payload(request: Request, session: Session, *, lang: str = "") -> dict:
    mpath = qa_helpers.media_path_or_empty(request, session)
    media_duration_s = _media_duration_or_zero(request, session)
    media_name = (
        Path(mpath).name
        if mpath
        else str((session.review_source or {}).get("name") or "")
    )
    last_run = _resolve_last_run(request, session, mpath, media_duration_s)

    active_track = qa_helpers.active_translation_track(session)
    req_lang = str(lang or "").strip()
    effective_lang = req_lang or (active_track.lang if active_track else "zh-Hans")
    effective_source_only = active_track is None and not req_lang

    bundle = qa_helpers.compute_final_bundle_for_session(
        request,
        session,
        scope=None,
        lang=effective_lang,
        source_only=effective_source_only,
    )
    alt_cues = session.alt_review.cues if session.alt_review is not None else None
    chapters = getattr(session, "chapters", None)
    metrics = report_v2.compute_subtitle_metrics(
        session.review_cues,
        translation_summary=bundle["translation_summary"],
        alt_cues=alt_cues,
        chapters=chapters,
        media_duration_s=media_duration_s,
    )
    is_sensitive = getattr(session, "mode", "standard") == "sensitive"
    review_kind = str(
        (session.review_source or {}).get("kind")
        or ("empty" if not session.review_cues else "manual")
    )
    tr_sum = bundle["translation_summary"]
    st_sum = bundle["style_summary"]

    return report_v2.build_project_report(
        media_name=media_name,
        review_source=review_kind,
        metrics=metrics,
        final_qa=bundle["final"],
        triage_qa=bundle["triage"],
        cues=session.review_cues,
        timeline_issues=bundle["timeline_issues"],
        handoff_items=bundle["handoff_items"],
        translation_gap_indices=tr_sum.get("missing_indices"),
        translation_stale_indices=tr_sum.get("stale_indices"),
        style_warnings=st_sum.get("warnings"),
        style_warning_count=st_sum.get("warning_count"),
        last_run=last_run,
        sensitive=is_sensitive,
    )


@router.get("/api/report")
def get_report(
    request: Request,
    job_id: str | None = None,
    lang: str = "",
    session: Session = Depends(get_session),
) -> dict:
    """取工程体检与转写报告（Report v2）。"""
    if job_id:
        manager = request.app.state.jobs
        try:
            job = manager.get(job_id)
        except JobNotFound as exc:
            raise ApiError("JOB_NOT_FOUND") from exc
        result = job.result or {}
        report = result.get("report")
        if not report:
            raise HTTPException(
                status_code=409,
                detail=f"该任务没有报告（状态：{job.status}）",
            )
        v2_payload = _build_v2_payload(request, session, lang=lang)
        payload = {
            "job_id": job.id,
            "media_id": result.get("media_id"),
            "out_filename": result.get("out_filename"),
            "out_path": result.get("out_path"),
            **report,
        }
        for key in (
            "version",
            "readiness",
            "metrics",
            "blockers",
            "advisories",
            "last_run",
            "diagnostics",
        ):
            if key in v2_payload:
                payload[key] = v2_payload[key]
        return payload

    v2_payload = _build_v2_payload(request, session, lang=lang)
    last_run = v2_payload.get("last_run") or {}
    readiness = v2_payload.get("readiness") or {}
    return {
        "job_id": str(last_run.get("job_id") or ""),
        "media_id": session.media_id or None,
        "out_filename": str(last_run.get("out_filename") or ""),
        "out_path": str(last_run.get("out_path") or ""),
        "quality": {
            "headline": str(readiness.get("headline") or ""),
            "blocker_count": int(readiness.get("blocker_count") or 0),
            "advisory_count": int(readiness.get("advisory_count") or 0),
        },
        **v2_payload,
    }
