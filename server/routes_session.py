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
from core.audit import load_audit_payload
from core.sensitive import MODE_SENSITIVE, normalize_mode
from core.workspace_history import count_milestones

from .deps import get_session, note_actor_activity, resolve_scope
from .routes_ai_local import active_local_batch
from .payloads import _media_stem
from .security import require_token
from . import workspace as workspace_store
from .sessions import HISTORY_LIMIT, Session, media_cache_key

log = logging.getLogger(__name__)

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
    timeline_limit: int = Query(default=30, ge=1, le=80),
    timeline_since: int | None = Query(default=None, ge=0),
) -> dict:
    """极轻量工作区同步状态：返回版本号、活跃任务、时间线、安全模式与最近一次 Agent 动态。"""
    active = request.app.state.jobs.active()
    active_job = None
    background_job = None
    if active is not None:
        snap = active.snapshot()
        job_payload = {
            "id": snap["id"],
            "kind": snap["kind"],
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
        }
        job_sid = str(snap.get("session_id") or getattr(active, "session_id", "") or "")
        if not job_sid or job_sid == session.id:
            active_job = job_payload
        else:
            background_job = {**job_payload, "session_id": job_sid}
    raw_local_batch = active_local_batch(request.app)
    local_batch = None
    if raw_local_batch is not None:
        lb_sid = str(raw_local_batch.get("session_id") or "")
        if not lb_sid or lb_sid == session.id:
            local_batch = raw_local_batch
            if active_job is None:
                active_job = {
                    "id": local_batch.get("id", ""),
                    "kind": local_batch.get("kind", "local_batch"),
                    "status": local_batch.get("status", "running"),
                    "percent": local_batch.get("percent", 0),
                    "stage": local_batch.get("stage", ""),
                    "elapsed_s": local_batch.get("elapsed_s", 0.0),
                    "eta_s": local_batch.get("eta_s"),
                    "rate_label": local_batch.get("rate_label", ""),
                    "scope_label": local_batch.get("scope_label", ""),
                    "model": local_batch.get("model", ""),
                    "context_length": local_batch.get("context_length"),
                    "cancelable": bool(local_batch.get("cancelable", True)),
                }
        elif background_job is None:
            background_job = {
                "id": raw_local_batch.get("id", ""),
                "kind": raw_local_batch.get("kind", "local_batch"),
                "status": raw_local_batch.get("status", "running"),
                "percent": raw_local_batch.get("percent", 0),
                "stage": raw_local_batch.get("stage", ""),
                "session_id": lb_sid,
            }
    concurrent_session_warning = False
    cur_mp = str(session.media_path or "").strip()
    if cur_mp:
        sessions_store = getattr(request.app.state, "sessions", None)
        if sessions_store is not None:
            for other in sessions_store.all():
                if other is not session and str(getattr(other, "media_path", "") or "").strip() == cur_mp:
                    concurrent_session_warning = True
                    break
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
        count_milestones(request.app.state.config.output_dir, session.media_path, session.media_key)
        if session.media_path and session.media_key
        else 0
    )
    return {
        "session_id": session.id,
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
        "active_local_batch": local_batch,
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


@router.post("/api/session/bind")
def bind_media(payload: BindRequest, request: Request, session: Session = Depends(get_session)) -> dict:
    try:
        info = request.app.state.media.get(payload.media_id)
    except Exception as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    changed = session.media_id != info.id
    previous_media_path = str(session.media_path or "")
    # 工作区自动保存：换片时**必须先**让上一部片的保存器把脏数据刷盘并停掉，
    # 再切换 media_id / reset_for_media() 并给新片挂一个新的。否则最后一秒的改动会丢失或串片。
    from .workspace import WorkspacePersister, load_for_session

    output_dir = request.app.state.config.output_dir
    if changed and previous_media_path:
        try:
            session.save_persisted_history(output_dir)
        except Exception:  # noqa: BLE001
            log.debug("换片前刷盘历史尾段失败", exc_info=True)
    previous = getattr(session, "persister", None)
    if previous is not None and getattr(previous, "_session", None) is session:
        session.persister = None
        previous.stop()
    session.media_id = info.id
    session.media_path = str(info.path)
    if changed:
        # 音频急救候选是一次性试听素材（几秒钟的 wav），换片要清掉**上一部片**的
        # 候选（方案 §2.6 生命周期）。只清属于旧媒体指纹且没有其他活跃会话正绑定的那些：
        # 候选目录是进程级共享的，另一个会话（如后台 CLI）可能正在用它。
        try:
            from core.rescue import store as rescue_store

            if previous_media_path:
                sessions_store = getattr(request.app.state, "sessions", None)
                still_in_use = False
                if sessions_store is not None:
                    for other in sessions_store.all():
                        if other is not session and str(getattr(other, "media_path", "") or "").strip() == previous_media_path:
                            still_in_use = True
                            break
                if not still_in_use:
                    rescue_store.clear_for_media(previous_media_path)
        except Exception:  # noqa: BLE001 - 清理失败不能挡住换片
            log.debug("清理急救候选目录失败", exc_info=True)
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
    # 疑难句标记同理（按字幕稳定 id 存，同一部片重开还在）。
    session.sync_uncertain(
        media_path=session.media_path,
        output_dir=request.app.state.config.output_dir,
    )
    # 安全模式按媒体指纹记忆：敏感片再次打开自动保持 sensitive，防止误退回 standard。
    session.sync_mode(
        media_path=session.media_path,
        output_dir=request.app.state.config.output_dir,
    )
    note_actor_activity(request, session, f"打开媒体：{info.name}")
    # 无损快照优先；没有就只读迁移旧版 `.autosave_draft.srt + .i18n.json`。
    # 它在边车恢复之后执行，因为快照里还带着章节 / 断点 / 疑难标记。
    session.media_key = media_cache_key(session.media_path)
    session.persister = WorkspacePersister(session, output_dir)
    workspace = load_for_session(session, output_dir)
    try:
        session.load_persisted_history(output_dir)
    except Exception:  # noqa: BLE001
        log.debug("恢复历史尾段失败", exc_info=True)
    if workspace.get("restored"):
        log.info(
            "工作区已恢复 | source=%s | cues=%d | tracks=%s",
            workspace.get("source"),
            workspace.get("cues", 0),
            sorted((workspace.get("translations") or {}).keys()),
        )
    return {
        "id": session.id,
        "media": info.to_dict(),
        "review_cleared": changed,
        "alt_review": session.alt_review_summary(),
        "bookmark": session.bookmark_state(),
        "uncertain": session.uncertain_state(),
        "mode": session.mode,
        "sensitive": session.mode == MODE_SENSITIVE,
        "workspace": workspace,
        "export_ui": dict(session.export_ui) if session.export_ui else {},
        "ai_draft": dict(session.ai_draft) if session.ai_draft else {},
        "playhead": float(getattr(session, "playhead", 0.0) or 0.0),
        "restored_export_ui": dict(session.export_ui) if session.export_ui else {},
        "restored_ai_draft": dict(session.ai_draft) if session.ai_draft else {},
        "restored_mode": session.mode,
    }


class FlushRequest(BaseModel):
    """退出 Flush 的请求体：`reason` 只用于日志，别的字段都是可选开关。"""

    reason: str = "quit"
    stop: bool = False


@router.post("/api/session/flush")
def flush_workspace(
    payload: FlushRequest | None = None,
    request: Request = None,
) -> dict:
    """**同步**把工作区落盘，供主进程在 `before-quit` 里阻塞等待。

    这是 K-1「退出两阶段 Flush」的握手点：主进程发起后要拿到 200 才继续退出，
    最多等 1.5 秒（见 `desktop/main/main.cjs`）。即使这个请求丢了，
    sidecar 的 lifespan shutdown 里还有一次 `flush_all()` 兜底。

    `stop=true` 会顺手停掉防抖计时器，供「确定要退出了」时使用。
    """
    output_dir = request.app.state.config.output_dir if request is not None else ""
    sessions_mgr = request.app.state.sessions if request is not None else None
    stop = bool(payload is not None and payload.stop)
    sid = request.headers.get("X-Kikusub-Session") if request is not None else None
    session = sessions_mgr.peek(sid) if (sessions_mgr is not None and sid) else None

    if session is None:
        flushed = sessions_mgr.flush_all(stop=stop) if sessions_mgr is not None else 0
        all_sessions = sessions_mgr.all() if sessions_mgr is not None else []
        total_cues = sum(len(getattr(s, "review_cues", []) or []) for s in all_sessions)
        return {
            "ok": True,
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
    if stop and sessions_mgr is not None:
        flushed = max(flushed, sessions_mgr.flush_all(stop=True))
    persister = getattr(session, "persister", None)
    if persister is not None and stop:
        persister.stop(flush=False)
    total_cues = (
        sum(len(getattr(s, "review_cues", []) or []) for s in sessions_mgr.all())
        if (stop and sessions_mgr is not None)
        else len(session.review_cues)
    )
    return {
        "ok": bool(saved.get("ok")) or not session.review_cues,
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
    if isinstance(pref, dict):
        session.track_pref = {
            "track": str(pref.get("track") or ""),
            "lang": str(pref.get("lang") or ""),
        }
    try:
        playhead = float(payload.get("playhead"))
    except (TypeError, ValueError):
        playhead = None
    if playhead is not None:
        session.playhead = max(0.0, playhead)
    persister = getattr(session, "persister", None)
    if persister is not None:
        persister.flush()
    return {"track_pref": dict(session.track_pref), "playhead": session.playhead}


