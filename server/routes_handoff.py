"""人耳物理边界交接队列路由（`/api/handoff`）。

Agent 在某个区间多轮试探仍无法收敛时，将精确时间段与已试参数登记到此队列；
按媒体指纹落盘（`core/handoff.py`），人类最后只需聚焦这几个极少数时间点。
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

from fastapi import APIRouter, Depends, HTTPException, Query, Request
from pydantic import BaseModel, Field

from core import handoff as handoff_store
from core import qa as qa_core
from core.audit import load_audit_payload

from .chapter_parallel import enforce_chapter_write_guard
from .deps import chapter_for_time, get_session, media_path, note_actor_activity, resolve_scope
from .payloads import _output_dir
from .security import require_token
from .sessions import Session

router = APIRouter(tags=["handoff"], dependencies=[Depends(require_token)])


class HandoffItemInput(BaseModel):
    start: float
    end: float
    reason: str = Field(default="", max_length=handoff_store.MAX_REASON)
    tried_attempts: list[Any] = Field(default_factory=list)
    raw_dbfs: float | None = None
    vocals_dbfs: float | None = None


class HandoffAddRequest(HandoffItemInput):
    chapter: str = ""
    lease: str = ""


class HandoffBatchAddRequest(BaseModel):
    items: list[HandoffItemInput] = Field(default_factory=list)
    chapter: str = ""
    lease: str = ""


def _validate_handoff_in_chapter(
    win: dict,
    start: float,
    end: float,
    *,
    item_idx: int | None = None,
) -> None:
    prefix = f"第 {item_idx} 项 " if item_idx is not None else ""
    win_s = float(win["start"])
    win_e = float(win["end"])
    s0 = float(start)
    s1 = float(end)
    if s1 <= s0:
        raise HTTPException(
            status_code=422,
            detail=f"{prefix}时间区间不合法：{s0} → {s1}",
        )
    if s0 < win_s - 1e-3 or s0 >= win_e or s1 > win_e + 1e-3:
        raise HTTPException(
            status_code=422,
            detail=(
                f"{prefix}时间区间 {s0:.3f}–{s1:.3f}s 超出章节「{win['label']}」"
                f"范围 [{win_s:.3f}, {win_e:.3f})s"
            ),
        )


def _reconcile_qa_for_handoff(
    session: Session,
    mpath: str,
    start: float,
    end: float,
    *,
    chapter_window: dict | None = None,
) -> int:
    """登记人耳交接后，联动将时间重叠的 pending 质检项标为 skipped (handoff)。"""
    try:
        from .payloads import is_qa_detached

        if is_qa_detached(session, mpath):
            return 0
        s0 = float(start)
        s1 = float(end)
        owner_window: tuple[float, float] | None = None
        if chapter_window is not None:
            win_s = float(chapter_window["start"])
            win_e = float(chapter_window["end"])
            owner_window = (win_s, win_e)
            s0 = max(s0, win_s)
            s1 = min(s1, win_e)
        with session.lock:
            cur_qa = load_audit_payload(
                mpath, project_dir=session.project_dir or None
            ) or session.qa_payload
            new_qa, updated = qa_core.reconcile_qa_range(
                cur_qa,
                mpath,
                s0,
                s1,
                status="skipped",
                resolution="handoff",
                cue_count=len(session.review_cues),
                project_dir=session.project_dir or None,
                owner_window=owner_window,
            )
            if updated > 0:
                session.set_qa_payload(new_qa, bump=False)
            return updated
    except Exception:  # noqa: BLE001 - QA 联动绝不阻断 handoff 落盘
        return 0


class HandoffPatchRequest(BaseModel):
    status: str | None = None
    resolution: str | None = Field(default=None, max_length=handoff_store.MAX_RESOLUTION)
    reason: str | None = Field(default=None, max_length=handoff_store.MAX_REASON)




def _neighbor_cues(cues, start: float, end: float) -> dict[str, Any]:
    """计算交接区间紧邻的前后字幕条号（1 基）及区间内已有字幕，便于在软件列表定位。"""
    if not cues:
        return {"prev": None, "next": None, "inside": [], "label": ""}
    prev_hit = None
    next_hit = None
    inside_indices: list[int] = []
    for idx, cue in enumerate(cues, start=1):
        cs = float(cue.start)
        ce = float(cue.end)
        if ce <= start + 0.05:
            prev_hit = {
                "i": idx,
                "end": round(ce, 3),
                "end_tc": handoff_store.format_clock_precise(ce),
            }
        elif cs >= end - 0.05:
            if next_hit is None:
                next_hit = {
                    "i": idx,
                    "start": round(cs, 3),
                    "start_tc": handoff_store.format_clock_precise(cs),
                }
        else:
            inside_indices.append(idx)

    if prev_hit and next_hit:
        anchor = f"位于 #{prev_hit['i']} 与 #{next_hit['i']} 之间"
    elif prev_hit:
        anchor = f"位于 #{prev_hit['i']} 之后"
    elif next_hit:
        anchor = f"位于 #{next_hit['i']} 之前"
    else:
        anchor = ""

    if inside_indices:
        if len(inside_indices) == 1:
            inside_tag = f"#{inside_indices[0]}"
        elif inside_indices[-1] - inside_indices[0] + 1 == len(inside_indices):
            inside_tag = f"#{inside_indices[0]}–#{inside_indices[-1]}"
        else:
            inside_tag = ", ".join(f"#{i}" for i in inside_indices)
        label = f"包含 {inside_tag}（{anchor}）" if anchor else f"包含 {inside_tag}"
    else:
        label = anchor
    return {"prev": prev_hit, "next": next_hit, "inside": inside_indices, "label": label}


def _enrich_item(
    item: handoff_store.HandoffItem,
    cues=None,
    session: Session | None = None,
    request: Request | None = None,
) -> dict[str, Any]:
    data = item.to_dict()
    data["between_cues"] = _neighbor_cues(cues or [], item.start, item.end)
    if session is not None:
        ch_id, ch_title = chapter_for_time(request, session, item.start, item.end)
        data["chapter_id"] = ch_id
        data["chapter_title"] = ch_title
    return data


def _verify_attempts(
    session: Session, start: float, end: float, tried_attempts: list[Any]
) -> tuple[list[Any], list[dict], list[str]]:
    """对比当前会话近期真实试探记录：空时自动回填，虚假声称给出 unverified_claims。"""
    verified = session.attempts_for_range(start, end)
    effective = list(tried_attempts or [])
    if not effective and verified:
        effective = [v["summary"] for v in verified if v.get("summary")]

    has_to_asr = any(
        (v.get("details") or {}).get("separate_mode") == "to_asr"
        and bool((v.get("details") or {}).get("separate_vocals"))
        for v in verified
    )
    has_vision = any(v.get("kind") == "vision" for v in verified)

    unverified: list[str] = []
    for entry in effective:
        txt = str(entry).lower()
        if "to_asr" in txt and not has_to_asr:
            unverified.append("声称已执行 separate=to_asr，但本会话近期无该区间 to_asr 重识记录")
        if ("vision" in txt or "local_vision" in txt or "视觉" in txt) and not has_vision:
            unverified.append("声称已执行本地视觉判断，但本会话近期无该区间 local_vision 调用记录")
    return effective, verified, list(dict.fromkeys(unverified))


def _summary(
    items: list[handoff_store.HandoffItem],
    *,
    output_dir: Path,
    mpath: str,
    status_filter: str = "all",
    cues=None,
    all_items: list[handoff_store.HandoffItem] | None = None,
    scope: dict | None = None,
    session: Session | None = None,
    request: Request | None = None,
) -> dict:
    full_list = all_items if all_items is not None else items
    pending_all = sum(1 for it in full_list if it.status == handoff_store.STATUS_PENDING)
    resolved_all = sum(1 for it in full_list if it.status == handoff_store.STATUS_RESOLVED)
    pending = sum(1 for it in items if it.status == handoff_store.STATUS_PENDING)
    resolved = sum(1 for it in items if it.status == handoff_store.STATUS_RESOLVED)
    if status_filter in handoff_store.VALID_STATUSES:
        shown = [it for it in items if it.status == status_filter]
    else:
        shown = items
    pdir = (getattr(session, "project_dir", "") or None) if session is not None else None
    return {
        "items": [_enrich_item(it, cues, session, request) for it in shown],
        "total": len(items),
        "total_all": len(full_list),
        "shown": len(shown),
        "pending": pending,
        "pending_all": pending_all,
        "resolved": resolved,
        "resolved_all": resolved_all,
        "scope": scope,
        "media_path": mpath,
        "path": str(handoff_store.store_path(output_dir, mpath, project_dir=pdir)),
    }


@router.get("/api/handoff")
def list_handoffs(
    request: Request,
    status: str = Query(default="all"),
    start: float | None = Query(default=None, ge=0.0),
    end: float | None = Query(default=None, gt=0.0),
    chapter: str = Query(default=""),
    all_scopes: bool = Query(default=False),
    session: Session = Depends(get_session),
) -> dict:
    status_key = (status or "all").strip().lower()
    if status_key not in {"all", *handoff_store.VALID_STATUSES}:
        raise HTTPException(status_code=422, detail=f"不支持的状态筛选：{status}")
    out_dir = _output_dir(request)
    mpath = media_path(request, session)
    all_items = handoff_store.load_handoffs(
        out_dir, mpath, project_dir=session.project_dir or None
    )
    resolved_scope = resolve_scope(
        session,
        request=request,
        chapter=chapter or None,
        from_time=start,
        to_time=end,
        all_scopes=all_scopes,
        use_active_scope=True,
    )
    if resolved_scope is not None:
        s0 = float(resolved_scope["start"])
        s1 = float(resolved_scope["end"])
        scoped_items = [it for it in all_items if float(it.end) > s0 and float(it.start) < s1]
    else:
        scoped_items = all_items
    return _summary(
        scoped_items,
        output_dir=out_dir,
        mpath=mpath,
        status_filter=status_key,
        cues=session.review_cues,
        all_items=all_items,
        scope=resolved_scope,
        session=session,
        request=request,
    )


@router.post("/api/handoff", status_code=201)
def create_handoff(
    payload: HandoffAddRequest,
    request: Request,
    session: Session = Depends(get_session),
) -> dict:
    win, _lease_id = enforce_chapter_write_guard(
        session, request, chapter=payload.chapter, lease=payload.lease
    )
    if win is not None:
        _validate_handoff_in_chapter(win, payload.start, payload.end)
    out_dir = _output_dir(request)
    mpath = media_path(request, session)
    with session.lock:
        effective_attempts, verified_attempts, unverified_claims = _verify_attempts(
            session, payload.start, payload.end, payload.tried_attempts
        )
        try:
            item, items = handoff_store.add_handoff(
                out_dir,
                mpath,
                start=payload.start,
                end=payload.end,
                reason=payload.reason,
                tried_attempts=effective_attempts,
                raw_dbfs=payload.raw_dbfs,
                vocals_dbfs=payload.vocals_dbfs,
                project_dir=session.project_dir or None,
            )
        except ValueError as exc:
            raise HTTPException(status_code=422, detail=str(exc)) from exc
        qa_synced = _reconcile_qa_for_handoff(
            session, mpath, item.start, item.end, chapter_window=win
        )
        session.bump("qa")
    prefix = f"[{win['label']}] " if win is not None else ""
    note_actor_activity(
        request,
        session,
        f"{prefix}登记人耳交接 {handoff_store.format_clock(item.start)}–{handoff_store.format_clock(item.end)}",
        focus_time=item.start,
    )
    return {
        "item": _enrich_item(item, session.review_cues, session, request),
        "qa_synced": qa_synced,
        "verified_attempts": verified_attempts,
        "unverified_claims": unverified_claims,
        **_summary(items, output_dir=out_dir, mpath=mpath, cues=session.review_cues, session=session, request=request),
    }


@router.post("/api/handoff/batch", status_code=201)
def create_handoffs_batch(
    payload: HandoffBatchAddRequest,
    request: Request,
    session: Session = Depends(get_session),
) -> dict:
    """批量登记人耳交接记录（避免在 shell 循环里反复发起 HTTP 与编码踩坑）。"""
    win, _lease_id = enforce_chapter_write_guard(
        session, request, chapter=payload.chapter, lease=payload.lease
    )
    out_dir = _output_dir(request)
    mpath = media_path(request, session)
    if not payload.items:
        with session.lock:
            items = handoff_store.load_handoffs(
                out_dir, mpath, project_dir=session.project_dir or None
            )
        return {
            "added": 0,
            "qa_synced": 0,
            "unverified_claims": [],
            **_summary(items, output_dir=out_dir, mpath=mpath, cues=session.review_cues, session=session, request=request),
        }
    # 先全量校验时间合法性与章节边界，防止半写落盘
    for idx, entry in enumerate(payload.items, start=1):
        if win is not None:
            _validate_handoff_in_chapter(win, entry.start, entry.end, item_idx=idx)
        elif float(entry.start) < 0 or float(entry.end) <= float(entry.start):
            raise HTTPException(
                status_code=422,
                detail=f"第 {idx} 项时间区间不合法：{entry.start} → {entry.end}",
            )
    added_items: list[handoff_store.HandoffItem] = []
    qa_synced_total = 0
    all_items: list[handoff_store.HandoffItem] = []
    all_unverified: list[str] = []
    with session.lock:
        for entry in payload.items:
            effective_attempts, _verified, unverified = _verify_attempts(
                session, entry.start, entry.end, entry.tried_attempts
            )
            all_unverified.extend(unverified)
            try:
                item, all_items = handoff_store.add_handoff(
                    out_dir,
                    mpath,
                    start=entry.start,
                    end=entry.end,
                    reason=entry.reason,
                    tried_attempts=effective_attempts,
                    raw_dbfs=entry.raw_dbfs,
                    vocals_dbfs=entry.vocals_dbfs,
                    project_dir=session.project_dir or None,
                )
            except ValueError as exc:
                raise HTTPException(status_code=422, detail=str(exc)) from exc
            added_items.append(item)
            qa_synced_total += _reconcile_qa_for_handoff(
                session, mpath, item.start, item.end, chapter_window=win
            )
        session.bump("qa")
    prefix = f"[{win['label']}] " if win is not None else ""
    note_actor_activity(
        request,
        session,
        f"{prefix}批量登记人耳交接（{len(added_items)} 处）",
        focus_time=added_items[0].start if added_items else None,
    )
    return {
        "added": len(added_items),
        "qa_synced": qa_synced_total,
        "unverified_claims": list(dict.fromkeys(all_unverified)),
        **_summary(all_items, output_dir=out_dir, mpath=mpath, cues=session.review_cues, session=session, request=request),
    }


@router.patch("/api/handoff/{item_id}")
def patch_handoff(
    item_id: str,
    payload: HandoffPatchRequest,
    request: Request,
    session: Session = Depends(get_session),
) -> dict:
    out_dir = _output_dir(request)
    mpath = media_path(request, session)
    try:
        updated, items = handoff_store.update_handoff(
            out_dir,
            mpath,
            item_id,
            status=payload.status,
            resolution=payload.resolution,
            reason=payload.reason,
            project_dir=session.project_dir or None,
        )
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    if updated is None:
        raise HTTPException(status_code=404, detail=f"找不到人工交接条目：{item_id}")
    session.bump("qa")
    note_actor_activity(
        request,
        session,
        f"更新人耳交接 #{updated.id} → {updated.status}",
        focus_time=updated.start,
    )
    return {
        "item": _enrich_item(updated, session.review_cues),
        **_summary(items, output_dir=out_dir, mpath=mpath, cues=session.review_cues, session=session),
    }


@router.delete("/api/handoff/{item_id}")
def remove_handoff(
    item_id: str,
    request: Request,
    session: Session = Depends(get_session),
) -> dict:
    out_dir = _output_dir(request)
    mpath = media_path(request, session)
    removed, items = handoff_store.delete_handoff(
        out_dir, mpath, item_id, project_dir=session.project_dir or None
    )
    if not removed:
        raise HTTPException(status_code=404, detail=f"找不到人工交接条目：{item_id}")
    session.bump("qa")
    note_actor_activity(request, session, f"移除人耳交接 #{item_id}")
    return {
        "removed": True,
        "id": item_id,
        **_summary(items, output_dir=out_dir, mpath=mpath, cues=session.review_cues, session=session),
    }


@router.delete("/api/handoff")
def clear_handoff_queue(
    request: Request,
    only_resolved: bool = Query(default=False),
    session: Session = Depends(get_session),
) -> dict:
    out_dir = _output_dir(request)
    mpath = media_path(request, session)
    removed, items = handoff_store.clear_handoffs(
        out_dir, mpath, only_resolved=bool(only_resolved), project_dir=session.project_dir or None
    )
    if removed:
        session.bump("qa")
        note_actor_activity(
            request,
            session,
            f"清理人耳交接队列（{removed} 条）",
        )
    return {
        "removed": removed,
        "only_resolved": bool(only_resolved),
        **_summary(items, output_dir=out_dir, mpath=mpath, cues=session.review_cues, session=session),
    }
