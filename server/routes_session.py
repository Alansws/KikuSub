"""会话路由：把当前会话绑定到某个媒体。

`gr.State` 时代，一个浏览器标签页天然只对应一个媒体（上传即绑定）。服务化之后
「导入媒体」和「开一个会话」是两件独立的事，需要显式绑定，否则质检队列 / 字幕表
不知道自己在为哪个文件服务。
"""

from __future__ import annotations

import logging
from pathlib import Path

from fastapi import APIRouter, Depends, HTTPException, Query, Request
from pydantic import BaseModel

from core import ai_trace
from core.sensitive import MODE_SENSITIVE, normalize_mode
from core.workspace_history import count_milestones

from .deps import (
    PROJECT_HEADER,
    SESSION_COOKIE,
    SESSION_HEADER,
    get_session,
    note_actor_activity,
    request_actor,
    resolve_scope,
)
from .routes_ai_local import active_local_batch
from .payloads import _media_stem
from .security import require_token
from . import workspace as workspace_store
from .sessions import HISTORY_LIMIT, Session

log = logging.getLogger(__name__)

router = APIRouter(tags=["session"], dependencies=[Depends(require_token)])


class BindRequest(BaseModel):
    media_id: str


class OpenProjectRequest(BaseModel):
    path: str
    focus_gui: bool = False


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
        "uncertain": session.uncertain_state(),
        "mode": session.mode,
        "sensitive": session.mode == MODE_SENSITIVE,
        "workspace_revision": revs["workspace"],
        "revisions": revs,
        "active_scope": _active_scope_payload(request, session),
        "agent_activity": dict(session.agent_activity) if session.agent_activity else None,
    }


def _latest_trace_html(request: Request, session: Session) -> str:
    """返回最新本地模型留痕回放页路径（存在时），供驾驶舱一键打开。

    「最新」一律按**磁盘场次**算，不信任何会话内缓存：会话里那份路径只在
    「启动本地短批」时写过，视觉探测 / OCR / Job 内的 AI hook 都不会更新它，
    只要旧 index.html 还在，缓存就会永久压住更新的场次（现场「点了还是打开
    上一部片」就是这么来的）。

    顺序：
    1. 当前媒体最新场次（`index.html` 仍存在）；
    2. 当前媒体还没有留痕时，退回全局总览页（总览页列出所有场次，不会指错片）；
    3. 未绑定媒体时取磁盘上最新的场次，再否则总览页。
    """
    out_dir = getattr(getattr(request.app.state, "config", None), "output_dir", None)
    if not out_dir:
        return ""
    stem = _media_stem(request, session)
    try:
        listing = ai_trace.list_trace_sessions(out_dir, limit=8, media_stem=stem)
        for row in listing.get("sessions") or []:
            html_path = str(row.get("html_path") or "")
            if html_path and Path(html_path).exists():
                return html_path
        if not stem:
            # 没绑定媒体：任意媒体的最新场次都能看，取一条即可。
            newest = ai_trace.list_trace_sessions(out_dir, limit=1).get("sessions") or []
            if newest:
                html_path = str(newest[0].get("html_path") or "")
                if html_path and Path(html_path).exists():
                    return html_path
        idx_path = str(listing.get("index_html") or "")
        if idx_path and Path(idx_path).exists():
            return idx_path
    except Exception:  # noqa: BLE001 - 回放页路径取不到不能拖垮 status
        log.debug("解析最新留痕回放页失败", exc_info=True)
    return ""


@router.get("/api/workspace/status")
def workspace_status(
    request: Request,
    session: Session = Depends(get_session),
    timeline_limit: int = Query(default=30, ge=1, le=500),
    timeline_since: int | None = Query(default=None, ge=0),
) -> dict:
    """极轻量工作区同步状态：返回版本号、活跃任务、时间线、安全模式与最近一次 Agent 动态。"""
    current_pid = str(getattr(session, "project_id", "") or session.id)
    runtime = getattr(request.app.state, "runtime", None)
    projects = getattr(request.app.state, "projects", None)
    active_pid = str(
        (getattr(runtime, "active_project_id", "") if runtime is not None else "")
        or (getattr(projects, "active_project_id", "") if projects is not None else "")
        or ""
    )
    active_jobs: list[dict] = []
    background_jobs: list[dict] = []
    for snap in request.app.state.jobs.active_snapshots():
        job_payload = {
            "id": snap["id"],
            "job_id": snap["id"],
            "kind": snap["kind"],
            "slot": snap.get("slot", "compute"),
            "status": snap["status"],
            "percent": snap["percent"],
            "stage": snap["stage"],
            "elapsed_s": snap.get("elapsed_s", snap.get("elapsed", 0.0)),
            "eta_s": snap.get("eta_s"),
            "rate_label": snap.get("rate_label", ""),
            "scope_label": snap.get("scope_label", ""),
            "model": snap.get("model", ""),
            "context_length": snap.get("context_length"),
            "cancelable": bool(snap.get("cancelable", True)),
            "silent_finish": bool(snap.get("silent_finish", False)),
            "project_id": snap.get("project_id", ""),
            "media_name": snap.get("media_name", ""),
            "media_path": snap.get("media_path", ""),
        }
        job_pid = str(snap.get("project_id") or "")
        job_sid = str(snap.get("session_id") or "")
        same_target = (job_pid == current_pid) if job_pid else (not job_sid or job_sid == session.id)
        if same_target:
            active_jobs.append(job_payload)
        else:
            background_jobs.append({**job_payload, "session_id": job_sid})
    raw_local_batch = active_local_batch(request.app)
    local_batch = None
    if raw_local_batch is not None:
        lb_pid = str(raw_local_batch.get("project_id") or "")
        lb_sid = str(raw_local_batch.get("session_id") or "")
        same_lb = (lb_pid == current_pid) if lb_pid else (not lb_sid or lb_sid == session.id)
        if same_lb:
            local_batch = raw_local_batch
            lb_id = local_batch.get("id", "")
            lb_payload = {
                **raw_local_batch,
                "id": lb_id,
                "job_id": lb_id,
                "kind": raw_local_batch.get("kind", "local_batch"),
                "status": raw_local_batch.get("status", "running"),
                "percent": raw_local_batch.get("percent", 0),
                "stage": raw_local_batch.get("stage", ""),
                "elapsed_s": raw_local_batch.get("elapsed_s", 0.0),
                "eta_s": raw_local_batch.get("eta_s"),
                "rate_label": raw_local_batch.get("rate_label", ""),
                "scope_label": raw_local_batch.get("scope_label", ""),
                "model": raw_local_batch.get("model", ""),
                "context_length": raw_local_batch.get("context_length"),
                "cancelable": bool(raw_local_batch.get("cancelable", True)),
                "project_id": lb_pid,
                "media_name": raw_local_batch.get("media_name", ""),
                "media_path": raw_local_batch.get("media_path", ""),
            }
            if not any(item.get("id") == lb_id for item in active_jobs):
                active_jobs.append(lb_payload)
        else:
            background_jobs.append(
                {
                    "id": raw_local_batch.get("id", ""),
                    "job_id": raw_local_batch.get("id", ""),
                    "kind": raw_local_batch.get("kind", "local_batch"),
                    "status": raw_local_batch.get("status", "running"),
                    "percent": raw_local_batch.get("percent", 0),
                    "stage": raw_local_batch.get("stage", ""),
                    "session_id": lb_sid,
                    "project_id": lb_pid,
                    "media_name": raw_local_batch.get("media_name", ""),
                    "media_path": raw_local_batch.get("media_path", ""),
                }
            )
    active_job = active_jobs[0] if active_jobs else None
    background_job = background_jobs[0] if background_jobs else None
    concurrent_session_warning = False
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
    ms_count = (
        count_milestones(
            request.app.state.config.output_dir,
            session.media_path,
            session.media_key,
            project_dir=session.project_dir or None,
        )
        if (session.project_dir or (session.media_path and session.media_key))
        else 0
    )
    return {
        "session_id": session.id,
        "project_id": current_pid,
        "active_project_id": active_pid,
        "media_id": session.media_id,
        "workspace_revision": revs["workspace"],
        "workspace_saved_at": _workspace_saved_at(session),
        "revisions": revs,
        "cue_count": total_cues,
        "alt_cue_count": len(session.alt_review.cues) if session.alt_review else 0,
        "can_undo": session.can_undo,
        "can_redo": session.can_redo,
        "undo_label": session.undo_label(),
        "redo_label": session.redo_label(),
        "history_cursor": session.history_cursor,
        "history_seq": session.current_history_seq(),
        "history_limit": HISTORY_LIMIT,
        "milestone_count": ms_count,
        "mode": session.mode,
        "sensitive": session.mode == MODE_SENSITIVE,
        "translations": translations_summary,
        "last_anomaly_scan": last_anom_summary,
        "active_job": active_job,
        "active_jobs": active_jobs,
        "active_local_batch": local_batch,
        "background_jobs": background_jobs,
        "background_job": background_job,
        "concurrent_session_warning": concurrent_session_warning,
        "active_scope": _active_scope_payload(request, session),
        "agent_activity": dict(session.agent_activity) if session.agent_activity else None,
        "agent_timeline": session.timeline_snapshot(
            limit=timeline_limit,
            since_id=timeline_since,
        ),
        "trace_html": _latest_trace_html(request, session),
    }


@router.get("/api/workspace/agent-feed")
def workspace_agent_feed(
    request: Request,
    session: Session = Depends(get_session),
    limit: int = Query(default=80, ge=1, le=120),
) -> dict:
    """全局 Agent 动态流：聚合所有已加载/近期工程的轻量动态与运行中任务。"""
    projects = getattr(request.app.state, "projects", None)
    runtime = getattr(request.app.state, "runtime", None)
    active_pid = str(
        (getattr(runtime, "active_project_id", "") if runtime is not None else "")
        or (getattr(projects, "active_project_id", "") if projects is not None else "")
        or getattr(session, "project_id", "")
        or ""
    )
    if projects is not None and hasattr(projects, "global_agent_feed"):
        return projects.global_agent_feed(
            limit=limit,
            active_project_id=active_pid,
            job_manager=getattr(request.app.state, "jobs", None),
            local_batch=active_local_batch(request.app),
        )
    entries = [
        {
            **row,
            "project_id": str(getattr(session, "project_id", "") or session.id),
            "media_name": Path(session.media_path).name if session.media_path else session.id,
            "media_path": session.media_path,
        }
        for row in session.timeline_snapshot(limit=limit)
    ]
    return {
        "active_project_id": active_pid,
        "entries": entries,
        "active_jobs": [],
        "project_count": 1 if entries else 0,
    }


def _workspace_saved_at(session: Session) -> float:
    persister = getattr(session, "persister", None)
    ws_path = persister.path() if persister is not None else None
    if ws_path is not None and ws_path.is_file():
        try:
            return float(ws_path.stat().st_mtime)
        except OSError:
            return 0.0
    return 0.0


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


def _busy_project_ids(request: Request) -> set[str]:
    busy: set[str] = set()
    jobs = getattr(request.app.state, "jobs", None)
    for active in (jobs.active_jobs() if jobs is not None else []):
        if getattr(active, "project_id", ""):
            busy.add(str(active.project_id))
    lb = active_local_batch(request.app)
    if isinstance(lb, dict) and lb.get("project_id"):
        busy.add(str(lb["project_id"]))
    projects = getattr(request.app.state, "projects", None)
    if projects is not None and hasattr(projects, "all"):
        for sess in projects.all():
            if sess.project_id and sess.chapter_leases.has_active_leases():
                busy.add(str(sess.project_id))
    return busy


def _open_project_impl(
    request: Request,
    media_path: str,
    *,
    focus_gui: bool,
    actor_note_session: Session | None = None,
    media_id: str | None = None,
) -> dict:
    projects = request.app.state.projects
    runtime = getattr(request.app.state, "runtime", None)
    active_pid = str(
        (getattr(runtime, "active_project_id", "") if runtime is not None else "")
        or getattr(projects, "active_project_id", "")
        or ""
    )
    opened, workspace = projects.open_project(
        media_path,
        media_store=request.app.state.media,
        active_project_id=active_pid,
        busy_project_ids=_busy_project_ids(request),
    )
    if media_id:
        opened.media_id = media_id
    if focus_gui:
        projects.active_project_id = opened.project_id
        if runtime is not None:
            runtime.note_active_project(opened.project_id)
    media_dict = None
    if opened.media_id:
        try:
            media_dict = request.app.state.media.describe(opened.media_id)
        except Exception:
            log.warning("读取工程媒体详情失败 | media_id=%s", opened.media_id, exc_info=True)
            media_dict = None
    if media_dict is None:
        media_dict = {
            "id": opened.media_id or "",
            "name": Path(opened.media_path).name,
            "path": opened.media_path,
        }
    note_actor_activity(request, opened, f"打开工程：{media_dict.get('name') or opened.project_id}")
    if workspace.get("restored"):
        log.info(
            "工作区已恢复 | source=%s | cues=%d | tracks=%s",
            workspace.get("source"),
            workspace.get("cues", 0),
            sorted((workspace.get("translations") or {}).keys()),
        )
    return {
        "id": opened.id,
        "project_id": opened.project_id,
        "media": media_dict,
        "review_cleared": not bool(workspace.get("reused")),
        "alt_review": opened.alt_review_summary(),
        "bookmark": opened.bookmark_state(),
        "uncertain": opened.uncertain_state(),
        "mode": opened.mode,
        "sensitive": opened.mode == MODE_SENSITIVE,
        "workspace": workspace,
        "export_ui": dict(opened.export_ui) if opened.export_ui else {},
        "ai_draft": dict(opened.ai_draft) if opened.ai_draft else {},
        "playhead": float(getattr(opened, "playhead", 0.0) or 0.0),
        "restored_export_ui": dict(opened.export_ui) if opened.export_ui else {},
        "restored_ai_draft": dict(opened.ai_draft) if opened.ai_draft else {},
        "restored_mode": opened.mode,
    }


@router.post("/api/projects/open")
def open_project_route(payload: OpenProjectRequest, request: Request) -> dict:
    """非破坏性打开/切换工程：返回工程水合状态，绝不销毁其他工程内存态。"""
    raw_path = str(payload.path or "").strip()
    if not raw_path:
        raise HTTPException(status_code=422, detail="path 不能为空")
    target = Path(raw_path).expanduser()
    if not target.is_file():
        raise HTTPException(status_code=404, detail=f"媒体文件不存在：{raw_path}")
    return _open_project_impl(request, str(target.resolve()), focus_gui=bool(payload.focus_gui))


@router.post("/api/session/bind")
def bind_media(payload: BindRequest, request: Request, session: Session = Depends(get_session)) -> dict:
    """兼容桥接：委托 `ProjectStore.open_project(...)`，绝不销毁前工程或误清全局 rescue/。"""
    try:
        info = request.app.state.media.get(payload.media_id)
    except Exception as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    is_cli = bool(request_actor(request))
    res = _open_project_impl(
        request,
        str(info.path),
        focus_gui=not is_cli,
        actor_note_session=session,
        media_id=info.id,
    )
    sid = (request.headers.get(SESSION_HEADER) or "").strip() or request.cookies.get(SESSION_COOKIE) or ""
    target_sid = sid or str(getattr(session, "id", "") or "")
    if target_sid and res.get("project_id"):
        request.app.state.projects.legacy_session_to_project[target_sid] = str(res["project_id"])
    return res


class FlushRequest(BaseModel):
    """退出 Flush 的请求体：`reason` 只用于日志，别的字段都是可选开关。"""

    reason: str = "quit"
    stop: bool = False


@router.post("/api/session/flush")
@router.post("/api/projects/flush")
def flush_workspace(
    payload: FlushRequest | None = None,
    request: Request = None,
) -> dict:
    """**同步**把工作区落盘，供主进程在 `before-quit` 里阻塞等待。"""
    output_dir = request.app.state.config.output_dir if request is not None else ""
    projects_mgr = (
        getattr(request.app.state, "projects", None) or getattr(request.app.state, "sessions", None)
        if request is not None
        else None
    )
    stop = bool(payload is not None and payload.stop)
    pid = (request.headers.get(PROJECT_HEADER) or "").strip() if request is not None else ""
    sid = (request.headers.get(SESSION_HEADER) or "").strip() if request is not None else ""
    target_key = pid or sid
    session = projects_mgr.peek(target_key) if (projects_mgr is not None and target_key) else None

    if session is None:
        flushed = projects_mgr.flush_all(stop=stop) if projects_mgr is not None else 0
        all_sessions = projects_mgr.all() if projects_mgr is not None else []
        total_cues = sum(len(getattr(s, "review_cues", []) or []) for s in all_sessions)
        return {
            "ok": True,
            "flushed_projects": flushed,
            "flushed_sessions": flushed,
            "total_cues": total_cues,
            "cues": total_cues,
            "translations": [],
            "path": "",
            "reason": payload.reason if payload is not None else "manual",
        }

    saved = workspace_store.save_now(session, output_dir or ".") if output_dir else {"ok": False}
    if output_dir:
        try:
            session.save_persisted_history(output_dir)
        except Exception:  # noqa: BLE001
            log.debug("退出刷盘历史尾段失败", exc_info=True)
    flushed = 1 if saved.get("ok") else 0
    if stop and projects_mgr is not None:
        flushed = max(flushed, projects_mgr.flush_all(stop=True))
    persister = getattr(session, "persister", None)
    if persister is not None and stop:
        persister.stop(flush=False)
    total_cues = (
        sum(len(getattr(s, "review_cues", []) or []) for s in projects_mgr.all())
        if (stop and projects_mgr is not None)
        else len(session.review_cues)
    )
    return {
        "ok": bool(saved.get("ok")) or not session.review_cues,
        "flushed_projects": flushed,
        "flushed_sessions": flushed,
        "total_cues": total_cues,
        "cues": len(session.review_cues),
        "translations": sorted(session.translations),
        "path": saved.get("path", ""),
        "reason": payload.reason if payload is not None else "manual",
    }


@router.post("/api/session/track-pref")
def set_track_pref(
    payload: dict,
    request: Request,
    session: Session = Depends(get_session),
) -> dict:
    """记录核对台的显示轨道 / 播放头（属于工作区状态，退出重开要回来）。

    这两个值不压历史：来回切个「仅看译文」不该占一格 ⌘Z。
    但下一次工作区落盘会带上它们，所以重开能原样恢复。
    """
    pref = payload.get("track_pref")
    try:
        playhead = float(payload.get("playhead"))
    except (TypeError, ValueError):
        playhead = None
    with session.lock:
        if isinstance(pref, dict):
            session.track_pref = {
                "track": str(pref.get("track") or ""),
                "lang": str(pref.get("lang") or ""),
            }
        if playhead is not None:
            session.playhead = max(0.0, playhead)
        result = {"track_pref": dict(session.track_pref), "playhead": session.playhead}
    persister = getattr(session, "persister", None)
    if persister is not None:
        persister.schedule()
    return result


