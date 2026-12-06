"""会话路由：把当前会话绑定到某个媒体。

`gr.State` 时代，一个浏览器标签页天然只对应一个媒体（上传即绑定）。服务化之后
「导入媒体」和「开一个会话」是两件独立的事，需要显式绑定，否则质检队列 / 字幕表
不知道自己在为哪个文件服务。
"""

from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException, Request
from pydantic import BaseModel

from core.audit import load_audit_payload
from core.sensitive import MODE_SENSITIVE, normalize_mode

from .deps import get_session, note_actor_activity, resolve_scope
from .routes_ai import active_local_batch
from .security import require_token
from .sessions import Session

router = APIRouter(tags=["session"], dependencies=[Depends(require_token)])


class BindRequest(BaseModel):
    media_id: str


class ModeRequest(BaseModel):
    mode: str
    remember: bool = True


class ScopeSetRequest(BaseModel):
    chapter: str = ""
    start: float | None = None
    end: float | None = None
    label: str = ""


def _active_scope_payload(request: Request, session: Session) -> dict | None:
    if session.get_active_scope() is None:
        return None
    return resolve_scope(session, request=request, use_active_scope=True)


@router.get("/api/session")
def read_session(request: Request, session: Session = Depends(get_session)) -> dict:
    media = None
    if session.media_id:
        try:
            media = request.app.state.media.get(session.media_id).to_dict()
        except Exception:
            media = None
    revs = session.revisions()
    return {
        "id": session.id,
        "media": media,
        "cue_count": len(session.review_cues),
        "latest_cue_count": len(session.latest_cues),
        "review_source": dict(session.review_source),
        "can_undo": session.can_undo,
        "can_redo": session.can_redo,
        "export_ui": dict(session.export_ui),
        "ai_draft": dict(session.ai_draft),
        "bookmark": session.bookmark_state(),
        "mode": session.mode,
        "sensitive": session.mode == MODE_SENSITIVE,
        "workspace_revision": revs["workspace"],
        "revisions": revs,
        "active_scope": _active_scope_payload(request, session),
        "agent_activity": dict(session.agent_activity) if session.agent_activity else None,
    }


@router.get("/api/workspace/status")
def workspace_status(request: Request, session: Session = Depends(get_session)) -> dict:
    """极轻量工作区同步状态：返回版本号、活跃任务、安全模式与最近一次 Agent 动态。"""
    active = request.app.state.jobs.active()
    active_job = None
    if active is not None:
        active_job = {
            "id": active.id,
            "kind": active.kind,
            "status": active.status,
            "percent": active.percent,
            "stage": active.stage,
        }
    local_batch = active_local_batch(request.app)
    if active_job is None and local_batch is not None:
        active_job = {
            "id": local_batch.get("id", ""),
            "kind": local_batch.get("kind", "local_batch"),
            "status": local_batch.get("status", "running"),
            "percent": local_batch.get("percent", 0),
            "stage": local_batch.get("stage", ""),
        }
    revs = session.revisions()
    cues = session.review_cues
    total_cues = len(cues)
    translations_summary: dict[str, dict] = {}
    for lang, track in (session.translations or {}).items():
        aligned = len(track.texts) == total_cues
        missing_idx: list[int] = []
        stale_idx: list[int] = []
        translated_cnt = 0
        if aligned:
            for pos, cue in enumerate(cues):
                tr = (track.texts[pos] or "").strip()
                if not tr:
                    missing_idx.append(pos + 1)
                else:
                    translated_cnt += 1
                    base_t = track.base[pos] if pos < len(track.base) else ""
                    if base_t != cue.text:
                        stale_idx.append(pos + 1)
        translations_summary[lang] = {
            "total": total_cues,
            "aligned": aligned,
            "translated": translated_cnt,
            "missing": len(missing_idx) if aligned else total_cues,
            "stale": len(stale_idx),
            "missing_indices": missing_idx[:100],
            "stale_indices": stale_idx[:100],
        }
    last_anom = getattr(session, "_last_anomaly_scan", None)
    last_anom_summary = (
        {
            "revision": last_anom.get("revision"),
            "current": last_anom.get("revision") == revs["workspace"],
            "range": last_anom.get("range"),
            "count": last_anom.get("count", 0),
            "indices": list(last_anom.get("indices") or [])[:100],
            "updated_at": last_anom.get("updated_at"),
        }
        if isinstance(last_anom, dict)
        else None
    )
    return {
        "session_id": session.id,
        "media_id": session.media_id,
        "workspace_revision": revs["workspace"],
        "revisions": revs,
        "cue_count": total_cues,
        "alt_cue_count": len(session.alt_review.cues) if session.alt_review else 0,
        "can_undo": session.can_undo,
        "can_redo": session.can_redo,
        "undo_label": session.undo_label(),
        "redo_label": session.redo_label(),
        "mode": session.mode,
        "sensitive": session.mode == MODE_SENSITIVE,
        "translations": translations_summary,
        "last_anomaly_scan": last_anom_summary,
        "active_job": active_job,
        "active_local_batch": local_batch,
        "active_scope": _active_scope_payload(request, session),
        "agent_activity": dict(session.agent_activity) if session.agent_activity else None,
    }


@router.get("/api/workspace/scope")
def get_workspace_scope(request: Request, session: Session = Depends(get_session)) -> dict:
    """查询当前会话活跃作用域锁。"""
    return {
        "active_scope": _active_scope_payload(request, session),
        "workspace_revision": session.workspace_revision,
    }


@router.put("/api/workspace/scope")
def set_workspace_scope(
    payload: ScopeSetRequest,
    request: Request,
    session: Session = Depends(get_session),
) -> dict:
    """设置会话活跃作用域锁（按章节名/ID 或时间区间）。"""
    chapter_q = str(payload.chapter or "").strip()
    if not chapter_q and (payload.start is None and payload.end is None):
        raise HTTPException(
            status_code=422,
            detail="设置作用域必须提供 chapter 或 start/end 时间区间",
        )
    if not chapter_q and payload.start is None:
        raise HTTPException(status_code=422, detail="按时间设置作用域必须同时提供 start 与 end")
    resolved = resolve_scope(
        session,
        request=request,
        chapter=chapter_q or None,
        from_time=payload.start,
        to_time=payload.end,
        use_active_scope=False,
    )
    if resolved is None:
        raise HTTPException(status_code=422, detail="无法解析作用域")
    if str(payload.label or "").strip():
        resolved["label"] = str(payload.label).strip()[:80]
    saved = session.set_active_scope(resolved)
    live = _active_scope_payload(request, session) or saved
    note_actor_activity(
        request,
        session,
        f"锁定工作作用域：{live.get('label') or live.get('range_tc') or ''}",
        focus_time=live.get("start"),
    )
    return {
        "active_scope": live,
        "workspace_revision": session.workspace_revision,
    }


@router.delete("/api/workspace/scope")
def clear_workspace_scope(
    request: Request,
    session: Session = Depends(get_session),
) -> dict:
    """清除会话活跃作用域锁。"""
    session.set_active_scope(None)
    note_actor_activity(request, session, "解除工作作用域锁定")
    return {
        "active_scope": None,
        "cleared": True,
        "workspace_revision": session.workspace_revision,
    }


@router.get("/api/session/mode")
def read_session_mode(session: Session = Depends(get_session)) -> dict:
    """查询当前会话的安全模式（standard / sensitive）。"""
    return {
        **session.mode_state(),
        "workspace_revision": session.workspace_revision,
    }


@router.post("/api/session/mode")
def update_session_mode(
    payload: ModeRequest,
    request: Request,
    session: Session = Depends(get_session),
) -> dict:
    """切换当前会话的安全模式；remember=True 时按媒体指纹落盘记忆。"""
    try:
        normalized = normalize_mode(payload.mode, strict=True)
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    state = session.set_mode(
        normalized,
        remember=bool(payload.remember),
        output_dir=request.app.state.config.output_dir,
    )
    label = "切换安全模式：敏感隔离" if normalized == MODE_SENSITIVE else "切换安全模式：常规模式"
    note_actor_activity(request, session, label)
    return {
        **state,
        "workspace_revision": session.workspace_revision,
    }


@router.post("/api/session/bind")
def bind_media(payload: BindRequest, request: Request, session: Session = Depends(get_session)) -> dict:
    try:
        info = request.app.state.media.get(payload.media_id)
    except Exception as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    changed = session.media_id != info.id
    session.media_id = info.id
    session.media_path = str(info.path)
    if changed:
        # 换片必须清空上一部片的字幕 / 译文 / 历史：否则新片核对台会继续
        # 显示上一部的原文字幕，而译文轨还会永远占着，软件看起来彻底不可用。
        session.reset_for_media()
    # 质检队列按媒体落盘；会话缓存一份，之后的工作区快照才能回滚待核状态。
    session.set_qa_payload(load_audit_payload(session.media_path))
    # 第二版稿按媒体身份落盘：切走时清内存，切回来自动从边车恢复（Q11）。
    session.sync_alt_review(
        media_path=session.media_path,
        output_dir=request.app.state.config.output_dir,
    )
    # 章节标记同样按媒体身份落盘：换片时上面的 reset 已清空内存，这里从边车恢复。
    session.sync_chapters(
        media_path=session.media_path,
        output_dir=request.app.state.config.output_dir,
        duration=float(getattr(info, "duration", 0.0) or 0.0),
    )
    # 校对断点也是「跟着影片走」的状态：换片清内存，切回来自动从边车恢复。
    session.sync_bookmark(
        media_path=session.media_path,
        output_dir=request.app.state.config.output_dir,
    )
    # 安全模式按媒体指纹记忆：敏感片再次打开自动保持 sensitive，防止误退回 standard。
    session.sync_mode(
        media_path=session.media_path,
        output_dir=request.app.state.config.output_dir,
    )
    note_actor_activity(request, session, f"打开媒体：{info.name}")
    return {
        "id": session.id,
        "media": info.to_dict(),
        "review_cleared": changed,
        "alt_review": session.alt_review_summary(),
        "bookmark": session.bookmark_state(),
        "mode": session.mode,
        "sensitive": session.mode == MODE_SENSITIVE,
    }
