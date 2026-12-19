"""QA v2 统一分诊与原子总检路由。

- `GET  /api/qa/triage`       —— 严格只读，单次复用 dual_review + .qa.json + 乱码/词表硬门禁；
- `POST /api/qa/triage/adopt` —— 原子采纳干净补漏（keep_translations=True + 撤销栈）并返回最新分诊；
- `GET  /api/qa/final`        —— 严格只读，服务端单次原子聚合 5 类硬门禁 + advisory 汇总。
"""

from __future__ import annotations

from fastapi import APIRouter, Depends, Query, Request
from pydantic import BaseModel

from core import qa, qa_v2, timeline_qa, translation_style
from core.audit import load_audit_payload

from . import qa_helpers
from .deps import get_session, note_actor_activity, resolve_scope
from .payloads import _parse, garble_state
from .security import require_token
from .sessions import Session

router = APIRouter(tags=["qa-v2"], dependencies=[Depends(require_token)])


class QaTriageAdoptRequest(BaseModel):
    chapter: str = ""
    start: float | None = None
    end: float | None = None
    from_index: int | None = None
    to_index: int | None = None
    all_scopes: bool = False
    top_gaps: int = 15
    max_diffs: int = 40
    low_sim: float = 0.55
    label: str = ""


def _compute_triage(
    request: Request,
    session: Session,
    *,
    scope: dict | None,
    top_gaps: int = 15,
    max_diffs: int = 40,
    low_sim: float = 0.55,
    auto_adopt_stats: dict | None = None,
    qa_payload_text: str | None = None,
) -> dict:
    mpath = qa_helpers.media_path_or_empty(request, session)
    detached = (not mpath) or qa_helpers.is_detached(session, mpath)
    qa_dict: dict | None = None
    if not detached:
        text = qa_payload_text if qa_payload_text is not None else load_audit_payload(mpath)
        parsed = _parse(text)
        if scope is not None:
            parsed = {
                **parsed,
                "items": qa_helpers.filter_qa_items(
                    list(parsed.get("items") or []), scope["start"], scope["end"]
                ),
            }
        qa_dict = parsed

    scoped_cues, index_map, scoped_alt_cues = qa_helpers.slice_cues_for_scope(session, scope)
    g_state = garble_state(request, session)
    gl_summary = qa_helpers.load_session_glossary_summary(request, session)
    is_sensitive = getattr(session, "mode", "standard") == "sensitive"

    return qa_v2.build_triage_report(
        scoped_cues,
        scoped_alt_cues,
        qa_dict,
        edited_ids=g_state["edited_ids"],
        rescued_ranges=qa_helpers.rescued_ranges(request, session),
        handoff_ranges=qa_helpers.handoff_ranges(request, session),
        dismissed_ids=g_state["dismissed_ids"],
        index_map=index_map,
        glossary_missing_target_count=int(gl_summary.get("missing_target_count") or 0),
        glossary_missing_target_canonicals=gl_summary.get("missing_target_canonicals"),
        low_sim_threshold=float(low_sim),
        top_gaps=int(top_gaps),
        max_diffs=int(max_diffs),
        sensitive=is_sensitive,
        detached=detached,
        auto_adopt_stats=auto_adopt_stats,
        scope=scope,
    )


@router.get("/api/qa/triage")
def get_qa_triage(
    request: Request,
    chapter: str = Query(default=""),
    start: float | None = Query(default=None, ge=0.0),
    end: float | None = Query(default=None, gt=0.0),
    from_index: int | None = Query(default=None, ge=1),
    to_index: int | None = Query(default=None, ge=1),
    all_scopes: bool = Query(default=False),
    top_gaps: int = Query(default=15, ge=0, le=200),
    max_diffs: int = Query(default=40, ge=0, le=500),
    low_sim: float = Query(default=0.55, ge=0.0, le=1.0),
    session: Session = Depends(get_session),
) -> dict:
    """QA v2 统一分诊（严格只读，不修改 review_cues、qa_payload 或撤销栈）。"""
    scope = resolve_scope(
        session,
        request=request,
        chapter=chapter or None,
        from_time=start,
        to_time=end,
        from_index=from_index,
        to_index=to_index,
        all_scopes=all_scopes,
        use_active_scope=True,
    )
    return _compute_triage(
        request,
        session,
        scope=scope,
        top_gaps=top_gaps,
        max_diffs=max_diffs,
        low_sim=low_sim,
    )


@router.post("/api/qa/triage/adopt")
def post_qa_triage_adopt(
    payload: QaTriageAdoptRequest,
    request: Request,
    session: Session = Depends(get_session),
) -> dict:
    """原子采纳干净补漏（clean ensemble）并返回最新 QA v2 分诊报告。"""
    scope = resolve_scope(
        session,
        request=request,
        chapter=payload.chapter or None,
        from_time=payload.start,
        to_time=payload.end,
        from_index=payload.from_index,
        to_index=payload.to_index,
        all_scopes=payload.all_scopes,
        use_active_scope=True,
    )
    mpath = qa_helpers.media_path_or_empty(request, session)
    detached = (not mpath) or qa_helpers.is_detached(session, mpath)
    auto_stats: dict = {
        "adopted": 0,
        "skipped_noisy": 0,
        "skipped_overlap": 0,
        "skipped_reason": "",
    }
    latest_qa_text: str | None = None

    if detached:
        auto_stats["skipped_reason"] = "detached" if mpath else "no_media"
    else:
        payload_text = load_audit_payload(mpath)
        parsed = _parse(payload_text)
        items = list(parsed.get("items") or [])
        if scope is not None:
            items = qa_helpers.filter_qa_items(items, scope["start"], scope["end"])
        statuses = parsed.get("statuses") if isinstance(parsed.get("statuses"), dict) else {}

        def _is_pending(item: dict) -> bool:
            if not isinstance(item, dict):
                return False
            rec = statuses.get(str(item.get("id") or ""))
            if isinstance(rec, dict):
                st = str(rec.get("status") or item.get("status") or "pending")
            elif isinstance(rec, str) and rec:
                st = rec
            else:
                st = str(item.get("status") or "pending")
            return st == "pending"

        has_pending_ensemble = any(
            str(it.get("kind") or "") == "ensemble" and _is_pending(it)
            for it in items
        )
        if not has_pending_ensemble:
            auto_stats["skipped_reason"] = "no_pending_ensemble"
            latest_qa_text = payload_text
        else:
            session.set_qa_payload(payload_text)
            session.ensure_baseline()
            res, stats = qa.batch_adopt_or_mark(
                action="adopt",
                review_cues=session.review_cues,
                media_file=mpath,
                qa_payload=payload_text,
                clean_only=True,
                skip_noisy=True,
                start_s=(scope["start"] if scope is not None else None),
                end_s=(scope["end"] if scope is not None else None),
            )
            latest_qa_text = res.qa_payload or payload_text
            session.set_qa_payload(latest_qa_text)
            auto_stats["adopted"] = int(stats.get("adopted") or 0)
            auto_stats["skipped_noisy"] = int(stats.get("skipped_noisy") or 0)
            auto_stats["skipped_overlap"] = int(stats.get("skipped_overlap") or 0)
            if res.ok and int(stats.get("updated") or 0) > 0:
                label = (
                    payload.label
                    or f"QA v2 采纳补漏（+{auto_stats['adopted']} 条）"
                ).strip()[:120]
                if res.cues_changed:
                    session.replace_review(
                        res.cues,
                        label=label,
                        record=False,
                        keep_translations=True,
                    )
                session.record(label)
                session.bump("qa")
                note_actor_activity(request, session, label)

    return _compute_triage(
        request,
        session,
        scope=scope,
        top_gaps=payload.top_gaps,
        max_diffs=payload.max_diffs,
        low_sim=payload.low_sim,
        auto_adopt_stats=auto_stats,
        qa_payload_text=latest_qa_text,
    )


@router.get("/api/qa/final")
def get_qa_final(
    request: Request,
    chapter: str = Query(default=""),
    start: float | None = Query(default=None, ge=0.0),
    end: float | None = Query(default=None, gt=0.0),
    all_scopes: bool = Query(default=False),
    lang: str = Query(default="zh-Hans"),
    source_only: bool = Query(default=False),
    session: Session = Depends(get_session),
) -> dict:
    """QA v2 原子总检：服务端单次聚合 5 类硬门禁与 advisory 汇总。"""
    scope = resolve_scope(
        session,
        request=request,
        chapter=chapter or None,
        from_time=start,
        to_time=end,
        all_scopes=all_scopes,
        use_active_scope=True,
    )
    is_sensitive = getattr(session, "mode", "standard") == "sensitive"
    triage = _compute_triage(request, session, scope=scope)
    tl_issues, _fps = qa_helpers.evaluate_session_timeline(
        request, session, preset="dlsite", scope=scope
    )
    tl_summary = timeline_qa.summarize_timeline_qa(tl_issues)
    gl_summary = qa_helpers.load_session_glossary_summary(request, session)

    tr_summary, lint_items = qa_helpers.translation_summary_for_lang(
        session, lang, scope=scope
    )
    if source_only or not lint_items:
        style_summary: dict = {"warning_count": 0, "warnings": [], "skipped": bool(source_only)}
    else:
        lint_res = translation_style.lint_translation_items(
            lint_items, profile="auto", max_cpl=14
        )
        style_summary = {
            "warning_count": int(lint_res.get("warning_count") or 0),
            "warnings": list(lint_res.get("warnings") or []),
            "skipped": False,
        }

    h_ranges = qa_helpers.handoff_ranges(request, session)
    if scope is not None:
        s_lo = float(scope["start"])
        s_hi = float(scope["end"])
        handoff_count = sum(1 for r0, r1 in h_ranges if r1 > s_lo and r0 < s_hi)
    else:
        handoff_count = len(h_ranges)

    return qa_v2.build_final_report(
        triage,
        tl_summary,
        gl_summary,
        tr_summary,
        style_summary,
        handoff_count=handoff_count,
        source_only=source_only,
        scope=scope,
        sensitive=is_sensitive,
    )
