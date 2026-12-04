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

from .deps import get_session, media_path, note_actor_activity
from .security import require_token
from .sessions import Session

router = APIRouter(tags=["handoff"], dependencies=[Depends(require_token)])


class HandoffAddRequest(BaseModel):
    start: float
    end: float
    reason: str = Field(default="", max_length=handoff_store.MAX_REASON)
    tried_attempts: list[Any] = Field(default_factory=list)
    raw_dbfs: float | None = None
    vocals_dbfs: float | None = None


class HandoffPatchRequest(BaseModel):
    status: str | None = None
    resolution: str | None = Field(default=None, max_length=handoff_store.MAX_RESOLUTION)
    reason: str | None = Field(default=None, max_length=handoff_store.MAX_REASON)


def _output_dir(request: Request) -> Path:
    return Path(getattr(request.app.state.config, "output_dir", "."))


def _summary(
    items: list[handoff_store.HandoffItem],
    *,
    output_dir: Path,
    mpath: str,
    status_filter: str = "all",
) -> dict:
    pending = sum(1 for it in items if it.status == handoff_store.STATUS_PENDING)
    resolved = sum(1 for it in items if it.status == handoff_store.STATUS_RESOLVED)
    if status_filter in handoff_store.VALID_STATUSES:
        shown = [it for it in items if it.status == status_filter]
    else:
        shown = items
    return {
        "items": [it.to_dict() for it in shown],
        "total": len(items),
        "shown": len(shown),
        "pending": pending,
        "resolved": resolved,
        "media_path": mpath,
        "path": str(handoff_store.store_path(output_dir, mpath)),
    }


@router.get("/api/handoff")
def list_handoffs(
    request: Request,
    status: str = Query(default="all"),
    session: Session = Depends(get_session),
) -> dict:
    status_key = (status or "all").strip().lower()
    if status_key not in {"all", *handoff_store.VALID_STATUSES}:
        raise HTTPException(status_code=422, detail=f"不支持的状态筛选：{status}")
    out_dir = _output_dir(request)
    mpath = media_path(request, session)
    items = handoff_store.load_handoffs(out_dir, mpath)
    return _summary(items, output_dir=out_dir, mpath=mpath, status_filter=status_key)


@router.post("/api/handoff", status_code=201)
def create_handoff(
    payload: HandoffAddRequest,
    request: Request,
    session: Session = Depends(get_session),
) -> dict:
    out_dir = _output_dir(request)
    mpath = media_path(request, session)
    try:
        item, items = handoff_store.add_handoff(
            out_dir,
            mpath,
            start=payload.start,
            end=payload.end,
            reason=payload.reason,
            tried_attempts=payload.tried_attempts,
            raw_dbfs=payload.raw_dbfs,
            vocals_dbfs=payload.vocals_dbfs,
        )
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    session.bump("qa")
    note_actor_activity(
        request,
        session,
        f"登记人耳交接 {item.start:.1f}s–{item.end:.1f}s",
        focus_time=item.start,
    )
    return {
        "item": item.to_dict(),
        **_summary(items, output_dir=out_dir, mpath=mpath),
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
        "item": updated.to_dict(),
        **_summary(items, output_dir=out_dir, mpath=mpath),
    }


@router.delete("/api/handoff/{item_id}")
def remove_handoff(
    item_id: str,
    request: Request,
    session: Session = Depends(get_session),
) -> dict:
    out_dir = _output_dir(request)
    mpath = media_path(request, session)
    removed, items = handoff_store.delete_handoff(out_dir, mpath, item_id)
    if not removed:
        raise HTTPException(status_code=404, detail=f"找不到人工交接条目：{item_id}")
    session.bump("qa")
    note_actor_activity(request, session, f"移除人耳交接 #{item_id}")
    return {
        "removed": True,
        "id": item_id,
        **_summary(items, output_dir=out_dir, mpath=mpath),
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
        out_dir, mpath, only_resolved=bool(only_resolved)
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
        **_summary(items, output_dir=out_dir, mpath=mpath),
    }
