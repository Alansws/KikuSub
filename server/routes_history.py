"""里程碑存档路由（手动 / 自动存档、恢复与删除）。

独立于 `server/routes_cues.py` 以遵守大文件行数预算，并在 `server/app.py` 中
早于 `cues_router` 注册，避免被 `/api/cues/{index}` 抢先匹配。
"""

from __future__ import annotations

from typing import Literal

from fastapi import APIRouter, Depends, HTTPException, Request
from pydantic import BaseModel

from core.workspace_history import (
    count_milestones,
    create_milestone,
    delete_milestone,
    get_milestone,
    list_milestones,
)

from .deps import get_session, note_actor_activity, request_actor
from .payloads import _output_dir, _snapshot
from .security import require_token
from .session_history import build_milestone_snapshot_from_session, milestone_summary
from .sessions import Session

router = APIRouter(tags=["history"], dependencies=[Depends(require_token)])


class MilestoneCreateRequest(BaseModel):
    title: str = ""
    kind: Literal["manual", "auto"] = "manual"
    category: str = ""
    silent_timeline: bool = False


@router.get("/api/cues/milestones")
def get_milestones(
    request: Request,
    session: Session = Depends(get_session),
) -> dict:
    if not (session.media_path and session.media_key):
        return {"items": [], "count": 0}
    pdir = getattr(session, "project_dir", "") or None
    items = list_milestones(_output_dir(request), session.media_path, session.media_key, project_dir=pdir)
    return {"items": items, "count": len(items)}


@router.post("/api/cues/milestones")
def create_cue_milestone(
    payload: MilestoneCreateRequest,
    request: Request,
    session: Session = Depends(get_session),
) -> dict:
    if not (session.media_path and session.media_key):
        raise HTTPException(status_code=422, detail="尚未打开媒体文件，无法保存里程碑")
    out_dir = _output_dir(request)
    actor = "agent" if request_actor(request) else "user"
    with session.lock:
        snap = build_milestone_snapshot_from_session(session)
        summary = milestone_summary(
            cue_count=len(session.review_cues),
            translations=session.translations,
            mode=session.mode,
        )
        cur_seq = session.current_history_seq()
        pre_rev = int(session.workspace_revision)
    pdir = getattr(session, "project_dir", "") or None
    try:
        item = create_milestone(
            out_dir,
            session.media_path,
            session.media_key,
            title=payload.title,
            kind=payload.kind,
            actor=actor,
            category=payload.category,
            summary=summary,
            source_seq=cur_seq,
            snapshot=snap,
            project_dir=pdir,
        )
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc

    if payload.silent_timeline:
        from .chapter_leases import extract_lease_token

        request.state.skip_activity = True
        session.set_pending_auto_milestone(item["id"], pre_rev, key=extract_lease_token(request))
    else:
        note_actor_activity(
            request,
            session,
            f"创建里程碑：{item['title']}",
            category="checkpoint",
            milestone_id=item["id"],
        )
    return {
        "item": item,
        "count": count_milestones(out_dir, session.media_path, session.media_key, project_dir=pdir),
    }


@router.post("/api/cues/milestones/{milestone_id}/restore")
def restore_cue_milestone(
    milestone_id: str,
    request: Request,
    session: Session = Depends(get_session),
) -> dict:
    if not (session.media_path and session.media_key):
        raise HTTPException(status_code=422, detail="尚未打开媒体文件，无法恢复里程碑")
    out_dir = _output_dir(request)
    pdir = getattr(session, "project_dir", "") or None
    ms = get_milestone(out_dir, session.media_path, session.media_key, milestone_id, project_dir=pdir)
    if ms is None:
        raise HTTPException(status_code=404, detail=f"里程碑 {milestone_id} 不存在")
    session.restore_milestone(ms)
    note_actor_activity(
        request,
        session,
        f"恢复存档：{ms.get('title') or milestone_id}",
        category="edit",
        milestone_id=milestone_id,
    )
    meta = {k: v for k, v in ms.items() if k != "snapshot"}
    return {
        **_snapshot(session, include_client_state=True),
        "restored_milestone": meta,
    }


@router.delete("/api/cues/milestones/{milestone_id}")
def delete_cue_milestone(
    milestone_id: str,
    request: Request,
    session: Session = Depends(get_session),
) -> dict:
    if not (session.media_path and session.media_key):
        raise HTTPException(status_code=422, detail="尚未打开媒体文件，无法删除里程碑")
    out_dir = _output_dir(request)
    pdir = getattr(session, "project_dir", "") or None
    if not delete_milestone(out_dir, session.media_path, session.media_key, milestone_id, project_dir=pdir):
        raise HTTPException(status_code=404, detail=f"里程碑 {milestone_id} 不存在")
    return {
        "ok": True,
        "deleted_id": milestone_id,
        "count": count_milestones(out_dir, session.media_path, session.media_key, project_dir=pdir),
    }
