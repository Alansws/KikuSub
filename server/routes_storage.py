"""存储盘点与分类清理路由（2026-12-12 · 问题四 C5）。

两条接口服务设置页「存储」卡：

- `GET  /api/storage/usage` —— 9 类可清理目录与受保护 `library` 的占用（字节 / 文件数 / 能否重建）；
- `POST /api/storage/prune` —— 清空某一类，或 `key='regenerable'` 清全部可重建项。

**退出前清理策略不在服务端**：它存在主进程的 `preferences.json`（`quitCleanup`），
由 `quit:get-policy` / `quit:set-policy` 两条 IPC 读写——退出时服务端可能已经不在了。

**红线**（与 `core/storage.py` 的注释同一条）：

- 不 import 任何 `server.routes_*` 的私有函数（L0 的 `test_import_graph.py` 会拦，
  而且 `routes_export._prune_preview_cache` 硬编码保留 24 份，点「清理」删不掉东西）；
- 不裸调 `audio_cache.prune(0)`（它指向模块全局 `CACHE_DIR`，会清掉开发者真实缓存）；
- 有相关任务在跑时返回 **409**，绝不在转写 / 压制写盘的中途删文件。
"""

from __future__ import annotations

import logging
import time
import unicodedata
from pathlib import Path
from typing import Literal

from fastapi import APIRouter, Depends, Query, Request
from pydantic import BaseModel, Field

from core import (
    glossary as glossary_store,
    media_library,
    project_purge,
    sensitive as sensitive_store,
    settings as settings_store,
    storage,
    workspace_snapshot,
)

from .deps import settings_path
from .media import MEDIA_SUFFIXES, VIDEO_SUFFIXES
from .routes_ai_local import active_local_batch
from .errors import ApiError
from .payloads import _output_dir
from .security import require_token
from .workspace import WorkspacePersister
from .ws_workspace import emit_workspace_event

log = logging.getLogger("kikusub.server")

router = APIRouter(dependencies=[Depends(require_token)])
_AUDIO_SUFFIXES = MEDIA_SUFFIXES - VIDEO_SUFFIXES

#: 会读 `outputs/.cache/audio` 的任务类型：这些在跑时不许清音频缓存。
AUDIO_KINDS = {"transcribe", "dual", "compare", "rescue", "script-align"}
#: 会写 `outputs/web_proxies` 的任务类型。
PROXY_KINDS = {"proxy"}
#: 会写 `outputs/rescue` / `local_llm_traces` / `agent_runs` 的任务类型。
TRACE_KINDS = {"rescue", "arbitrate", "reshape", "vision", "vision_ocr"}
#: 工程重置/删除前必须避让的活跃任务类型。
PROJECT_BUSY_KINDS = AUDIO_KINDS | PROXY_KINDS | TRACE_KINDS | {"export", "ai-polish", "ai-translate"}


def _resolve_lib_dir(request: Request, output_dir: Path) -> Path:
    custom = str(
        settings_store.load_settings(settings_path(request)).get("library_dir") or ""
    ).strip()
    return media_library.library_dir(output_dir, custom)


def _running_kinds(request: Request) -> set[str]:
    jobs = getattr(request.app.state, "jobs", None)
    if jobs is None:
        return set()
    try:
        return set(jobs.running_kinds())
    except Exception:  # pragma: no cover - 只读诊断，绝不因它 500
        log.debug("读取运行中任务失败", exc_info=True)
        return set()


class PruneRequest(BaseModel):
    #: 分类 key；`regenerable` = 清全部可重建项（跳过诊断包与日志）。
    key: str = Field(
        min_length=1,
        description="audio_cache / proxies / fragments / preview_cache / thumbnails / tts_cache / traces / diagnostics / logs / regenerable",
    )


@router.get("/api/storage/usage")
def storage_usage(request: Request) -> dict:
    """9 类可清理目录与受保护资源库的占用。**只读**：不删任何东西，也不扫描用户原片目录。"""
    output_dir = _output_dir(request)
    lib_dir = _resolve_lib_dir(request, output_dir)
    payload = storage.storage_usage(output_dir, library_dir=lib_dir)
    payload["output_dir"] = str(output_dir)
    payload["disk_free"] = storage.disk_free(output_dir)
    payload["running"] = sorted(_running_kinds(request))
    return payload


@router.post("/api/storage/prune")
def storage_prune(payload: PruneRequest, request: Request) -> dict:
    """清空一类（或全部可重建项）。任务在跑时返回 409，不静默删。"""
    key = payload.key.strip()
    if key != "regenerable" and key not in storage.CATEGORY_KEYS:
        raise ApiError(
            "INTERNAL",
            message=f"未知的清理分类：{key}",
            hint="刷新页面后重试；仍失败请反馈。",
            status=422,
        )

    running = _running_kinds(request)
    if key in ("audio_cache", "regenerable") and (running & AUDIO_KINDS):
        raise ApiError(
            "JOB_BUSY",
            message="正在转写 / 复核，音频缓存正在被读取",
            hint="等任务结束或先取消，再清理音频缓存。",
        )
    if key in ("proxies", "regenerable") and (running & PROXY_KINDS):
        raise ApiError(
            "JOB_BUSY",
            message="正在压制代理，代理目录正在被写入",
            hint="等压制结束或先取消，再清理视频代理。",
        )
    if key in ("traces", "regenerable") and (running & TRACE_KINDS):
        raise ApiError(
            "JOB_BUSY",
            message="正在运行急救或 AI 诊断任务，调试缓存正在被写入",
            hint="等任务结束或先取消，再清理急救与调试缓存。",
        )

    output_dir = _output_dir(request)
    lib_dir = _resolve_lib_dir(request, output_dir)
    try:
        if key == "regenerable":
            result = storage.prune_regenerable(output_dir, library_dir=lib_dir)
        else:
            result = storage.prune_category(output_dir, key)
    except ValueError as exc:
        raise ApiError("INTERNAL", message=str(exc), status=422) from exc

    log.info(
        "存储清理 | key=%s removed=%s freed=%s",
        key,
        result.get("removed"),
        result.get("freed"),
    )
    usage = storage.storage_usage(output_dir, library_dir=lib_dir)
    return {"ok": True, "key": key, **result, "usage": usage}


class ProjectPurgeRequest(BaseModel):
    #: 目标媒体绝对路径；省略时作用于当前打开的会话工程。
    media_path: str = Field(
        default="",
        description="目标媒体绝对路径（省略时自动读取当前会话已打开的工程）",
    )
    #: `reset` = 清空字幕进度与边车但保留原片与音频封面；`delete` = 彻底清除该工程的生成文件与代理。
    mode: Literal["reset", "delete"] = Field(
        default="reset",
        description="reset=重置工程进度；delete=彻底删除工程数据",
    )
    #: 仅在 `mode='delete'` 时生效：是否同时删除输出目录中该工程已导出的 `.srt/.vtt`（默认不删）。
    delete_exports: bool = Field(
        default=False,
        description="是否同时删除该工程在输出目录中已导出的字幕文件（默认 false）",
    )
    session_id: str | None = Field(
        default=None,
        description="可选会话 ID（省略时自动使用当前会话）",
    )
    project_id: str | None = Field(
        default=None,
        description="可选工程 ID（优先按 project_id 寻址）",
    )


def _norm_path(raw: str) -> str:
    text = str(raw or "").strip()
    if not text:
        return ""
    try:
        return str(Path(text).expanduser().resolve())
    except OSError:
        return text


def _resolve_purge_target(payload: ProjectPurgeRequest, request: Request) -> tuple[str, str]:
    reg = getattr(request.app.state, "project_registry", None)
    pid = (payload.project_id or request.headers.get("x-kikusub-project") or "").strip()
    if pid and reg is not None:
        entry = reg.get(pid)
        if entry is not None:
            return (entry.media_path, pid)
    direct = payload.media_path.strip()
    if direct:
        entry = reg.find_by_media_path(direct) if reg is not None else None
        return (direct, entry.project_id if entry is not None else "")
    sessions = getattr(request.app.state, "sessions", None)
    if sessions is not None:
        sid = (payload.session_id or request.headers.get("x-kikusub-session") or "").strip()
        if sid:
            sess = sessions.peek(sid)
            if sess is not None and str(getattr(sess, "media_path", "") or "").strip():
                return (str(sess.media_path), str(getattr(sess, "project_id", "") or ""))
        actor = (request.headers.get("x-kikusub-actor") or "").strip()
        runtime = getattr(request.app.state, "runtime", None)
        runtime_pid = str(getattr(runtime, "active_project_id", "") or "").strip() if runtime is not None else ""
        runtime_sid = str(getattr(runtime, "_session_id", "") or "").strip() if runtime is not None else ""
        # 外部 CLI 或携带独立 session_id 的空会话严禁兜底遍历 sessions.all()，防止误删 GUI 当前工程。
        if actor or (sid and runtime_sid and sid != runtime_sid) or (sid and not runtime_sid):
            return ("", "")
        if runtime_pid:
            sess = sessions.peek(runtime_pid)
            if sess is not None and str(getattr(sess, "media_path", "") or "").strip():
                return (str(sess.media_path), runtime_pid)
        for sess in sessions.all():
            mp = str(getattr(sess, "media_path", "") or "").strip()
            if mp:
                return (mp, str(getattr(sess, "project_id", "") or ""))
    return ("", "")


def _is_target_project_busy(request: Request, target_pid: str, target_norm: str) -> bool:
    jobs = getattr(request.app.state, "jobs", None)
    for active in (jobs.active_jobs() if jobs is not None else []):
        if getattr(active, "kind", "") not in PROJECT_BUSY_KINDS:
            continue
        job_pid = str(getattr(active, "project_id", "") or "")
        job_mp = str(getattr(active, "media_path", "") or "")
        if target_pid and job_pid:
            if job_pid == target_pid:
                return True
        elif target_norm and job_mp:
            if _norm_path(job_mp) == target_norm:
                return True
        elif not job_pid and not job_mp:
            return True
    lb = active_local_batch(request.app)
    if isinstance(lb, dict):
        lb_pid = str(lb.get("project_id") or "")
        lb_mp = str(lb.get("media_path") or "")
        if target_pid and lb_pid:
            if lb_pid == target_pid:
                return True
        elif target_norm and lb_mp:
            if _norm_path(lb_mp) == target_norm:
                return True
        elif not lb_pid and not lb_mp:
            return True
    return False


@router.post("/api/projects/purge")
def purge_project_route(payload: ProjectPurgeRequest, request: Request) -> dict:
    """重置单个工程的字幕进度，或彻底删除该工程在输出目录里的所有派生文件（绝不删原媒体）。"""
    target_path, target_pid = _resolve_purge_target(payload, request)
    if not target_path:
        raise ApiError(
            "SESSION_NO_MEDIA",
            message="未指定要清理的工程路径，且当前会话未打开媒体",
            hint="请传入 media_path / project_id 或先打开一个工程。",
            status=400,
        )

    output_dir = _output_dir(request)
    target_norm = _norm_path(target_path)
    if _is_target_project_busy(request, target_pid, target_norm):
        raise ApiError(
            "JOB_BUSY",
            message="目标工程有转写 / 导出 / 代理 / AI 润色翻译 / 本机 AI 批处理任务正在运行，暂不能重置或删除",
            hint="请先等待任务结束或取消任务，再重试。",
        )

    reg = getattr(request.app.state, "project_registry", None)
    pdir = reg.project_dir(target_pid) if (reg is not None and target_pid) else None

    # 先找出所有正打开这部片的会话，停掉它们的自动落盘计时器，避免删盘后防抖定时器把旧字幕写回来。
    sessions_store = getattr(request.app.state, "sessions", None)
    matched_sessions = []
    if sessions_store is not None:
        for sess in sessions_store.all():
            sess_pid = str(getattr(sess, "project_id", "") or "").strip()
            sess_path = str(getattr(sess, "media_path", "") or "").strip()
            if (target_pid and sess_pid == target_pid) or (
                sess_path and (sess_path == target_path or _norm_path(sess_path) == target_norm)
            ):
                matched_sessions.append(sess)
                persister = getattr(sess, "persister", None)
                if persister is not None:
                    sess.persister = None
                    persister.stop(flush=False)

    result = project_purge.purge_project(
        output_dir,
        target_path,
        mode=payload.mode,
        delete_exports=payload.delete_exports,
        project_dir=pdir,
    )

    for sess in matched_sessions:
        sess.reset_for_media()
        if payload.mode == "reset":
            sess.persister = WorkspacePersister(sess, output_dir, registry=reg)
        else:
            with sess.lock:
                sess.media_id = None
                sess.media_path = ""
                sess.media_key = ""
                sess.chapters_dir = ""
                sess.bookmark_dir = ""
                sess.uncertain_dir = ""
                sess.mode_dir = ""
                sess.bump("cues", "translations", "qa", "chapters", "glossary", "alt")

    pruned_collections: list[str] = []
    if payload.mode == "delete" and target_pid:
        creg = getattr(request.app.state, "collection_registry", None)
        if creg is not None:
            before_col = creg.find_by_project(target_pid)
            pruned_collections = creg.remove_project_prune_empty(target_pid)
            for pruned_cid in pruned_collections:
                try:
                    glossary_store.delete_collection_glossary(output_dir, pruned_cid)
                except Exception as exc:  # noqa: BLE001 - 清理失败不阻断工程删除
                    log.warning("自动裁剪空作品集时清理专名词表失败 | collection=%s | %s", pruned_cid, exc)
            notify_cids = list(pruned_collections)
            if before_col is not None and before_col.collection_id not in notify_cids:
                notify_cids.append(before_col.collection_id)
            for cid in notify_cids:
                emit_workspace_event(
                    request.app,
                    {
                        "type": "assets_changed",
                        "domain": "collections",
                        "collection_id": cid,
                        "ts": time.time(),
                    },
                )
        if reg is not None:
            reg.remove(target_pid)
        if sessions_store is not None and hasattr(sessions_store, "drop"):
            sessions_store.drop(target_pid)
        if sessions_store is not None and getattr(sessions_store, "active_project_id", "") == target_pid:
            sessions_store.active_project_id = ""
        runtime = getattr(request.app.state, "runtime", None)
        if runtime is not None and getattr(runtime, "active_project_id", "") == target_pid:
            runtime.note_active_project("")

    log.info(
        "工程清理 | mode=%s delete_exports=%s removed=%s freed=%s sessions=%s path=%s",
        payload.mode,
        result.get("delete_exports"),
        result.get("removed"),
        result.get("freed"),
        len(matched_sessions),
        target_path,
    )
    return {
        "ok": True,
        **result,
        "affected_sessions": len(matched_sessions),
        "pruned_collections": pruned_collections,
    }


def _nfc_lower(text: str) -> str:
    return unicodedata.normalize("NFC", str(text or "")).lower()


def _caller_session(request: Request):
    sessions = getattr(request.app.state, "sessions", None)
    if sessions is None:
        return None
    pid = (request.headers.get("x-kikusub-project") or "").strip()
    if pid:
        return sessions.peek(pid)
    sid = (request.headers.get("x-kikusub-session") or "").strip()
    if sid:
        return sessions.peek(sid)
    runtime = getattr(request.app.state, "runtime", None)
    runtime_pid = str(getattr(runtime, "active_project_id", "") or "").strip() if runtime is not None else ""
    if runtime_pid:
        sess = sessions.peek(runtime_pid)
        if sess is not None:
            return sess
    runtime_sid = str(getattr(runtime, "_session_id", "") or "").strip() if runtime is not None else ""
    if runtime_sid:
        sess = sessions.peek(runtime_sid)
        if sess is not None:
            return sess
    for sess in sessions.all():
        if str(getattr(sess, "media_path", "") or "").strip():
            return sess
    return None


@router.get("/api/projects")
def list_projects_route(
    request: Request,
    query: str = Query(default="", description="按文件名或路径模糊筛选（兼容 macOS NFD/NFC）"),
    collection_id: str = Query(default="", description="按作品集 ID 筛选"),
    limit: int = Query(default=50, ge=1, le=500, description="最多返回条数"),
    only_existing: bool = Query(default=False, description="仅返回磁盘上原媒体文件仍存在的工程"),
) -> dict:
    """列出输出目录中有工作区记录及当前活跃会话中的工程清单（物理零正文，全模式可用）。"""
    output_dir = _output_dir(request)
    caller_sess = _caller_session(request)
    current_path = str(getattr(caller_sess, "media_path", "") or "").strip() if caller_sess is not None else ""
    current_norm = _norm_path(current_path) if current_path else ""
    runtime = getattr(request.app.state, "runtime", None)
    active_pid = str(getattr(runtime, "active_project_id", "") or "") if runtime is not None else ""
    jobs_mgr = getattr(request.app.state, "jobs", None)
    running_by_pid: dict[str, list[dict]] = {}
    for active_job in (jobs_mgr.active_jobs() if jobs_mgr is not None else []):
        pid = str(getattr(active_job, "project_id", "") or "")
        if not pid:
            continue
        running_by_pid.setdefault(pid, []).append(
            {
                "id": str(getattr(active_job, "id", "") or ""),
                "kind": str(getattr(active_job, "kind", "") or ""),
                "slot": str(getattr(active_job, "slot", "compute") or "compute"),
                "percent": int(getattr(active_job, "percent", 0) or 0),
            }
        )

    by_norm: dict[str, dict] = {}
    reg = getattr(request.app.state, "project_registry", None)
    if reg is not None:
        for entry in reg.list_entries():
            norm = entry.media_path_norm or _norm_path(entry.media_path)
            source = Path(entry.media_path).expanduser()
            entry_running = running_by_pid.get(entry.project_id, [])
            by_norm[norm] = {
                "project_id": entry.project_id,
                "collection_id": entry.collection_id,
                "legacy": False,
                "media_path": entry.media_path,
                "name": entry.media_name or source.name,
                "dir": str(source.parent),
                "exists": source.is_file(),
                "is_audio": entry.is_audio,
                "is_current": bool((active_pid and entry.project_id == active_pid) or (current_norm and norm == current_norm)),
                "mode": entry.mode or "standard",
                "cue_count": entry.cue_count,
                "translations": {lang: 0 for lang in entry.translation_langs},
                "translation_langs": list(entry.translation_langs),
                "chapter_count": entry.chapter_count,
                "saved_at": entry.updated_at,
                "running_job_kind": entry_running[0]["kind"] if entry_running else "",
                "running_jobs": entry_running,
            }

    if output_dir.is_dir():
        for ws_file in output_dir.glob("*.workspace.json"):
            if not ws_file.is_file():
                continue
            snap = workspace_snapshot.load_workspace(ws_file)
            if not isinstance(snap, dict):
                continue
            media_path = str(snap.get("media_path") or "").strip()
            if not media_path:
                continue
            norm = _norm_path(media_path)
            if norm in by_norm and not by_norm[norm].get("legacy", True):
                continue
            try:
                mtime = ws_file.stat().st_mtime
            except OSError:
                mtime = 0.0
            saved_at = float(snap.get("saved_at") or 0.0) or mtime
            prev = by_norm.get(norm)
            if prev is not None and float(prev.get("saved_at") or 0.0) >= saved_at:
                continue

            source = Path(media_path).expanduser()
            exists = source.is_file()
            cues = snap.get("cues") or []
            translations_raw = snap.get("translations") or {}
            translations: dict[str, int] = {}
            if isinstance(translations_raw, dict):
                for lang, tr in translations_raw.items():
                    if not isinstance(tr, dict):
                        continue
                    texts = tr.get("texts") or []
                    translations[str(lang)] = sum(1 for t in texts if str(t or "").strip())

            mode = str(snap.get("mode") or "standard").strip() or "standard"
            try:
                saved_mode = sensitive_store.load_mode(output_dir, source)
                if isinstance(saved_mode, dict) and saved_mode.get("exists") and saved_mode.get("mode"):
                    mode = str(saved_mode["mode"])
            except Exception:
                pass

            chapters = snap.get("chapters") or []
            by_norm[norm] = {
                "project_id": "",
                "collection_id": "",
                "legacy": True,
                "media_path": media_path,
                "name": source.name,
                "dir": str(source.parent),
                "exists": exists,
                "is_audio": source.suffix.lower() in _AUDIO_SUFFIXES,
                "is_current": bool(current_norm and norm == current_norm),
                "mode": mode,
                "cue_count": len(cues),
                "translations": translations,
                "translation_langs": sorted(translations.keys()),
                "chapter_count": len(chapters) if isinstance(chapters, list) else 0,
                "saved_at": saved_at,
                "running_job_kind": "",
                "running_jobs": [],
            }

    # 用活跃会话的内存状态覆盖/补充，确保刚打开尚未首次落盘或刚编辑的工程立即可见且条数最新。
    sessions_store = getattr(request.app.state, "sessions", None)
    if sessions_store is not None:
        for sess in sessions_store.all():
            mp = str(getattr(sess, "media_path", "") or "").strip()
            if not mp:
                continue
            norm = _norm_path(mp)
            source = Path(mp).expanduser()
            with sess.lock:
                cue_count = len(getattr(sess, "review_cues", ()) or ())
                tr_map: dict[str, int] = {}
                for lang, tr in (getattr(sess, "translations", None) or {}).items():
                    texts = getattr(tr, "texts", None) or ()
                    tr_map[str(lang)] = sum(1 for t in texts if str(t or "").strip())
                sess_mode = str(getattr(sess, "mode", "standard") or "standard")
                chapters = getattr(sess, "chapters", None) or ()
                chapter_count = len(chapters)
            existing = by_norm.get(norm)
            saved_at = max(float(existing.get("saved_at") or 0.0), time.time()) if existing else time.time()
            sess_pid = str(getattr(sess, "project_id", "") or "")
            sess_cid = str(getattr(sess, "collection_id", "") or "") or (existing.get("collection_id", "") if existing else "")
            sess_running = running_by_pid.get(sess_pid, []) if sess_pid else []
            by_norm[norm] = {
                "project_id": sess_pid or (existing.get("project_id", "") if existing else ""),
                "collection_id": sess_cid,
                "legacy": False if sess_pid else (existing.get("legacy", False) if existing else False),
                "media_path": mp,
                "name": source.name,
                "dir": str(source.parent),
                "exists": source.is_file(),
                "is_audio": source.suffix.lower() in _AUDIO_SUFFIXES,
                "is_current": bool((active_pid and sess_pid == active_pid) or (current_norm and norm == current_norm)),
                "mode": sess_mode,
                "cue_count": cue_count,
                "translations": tr_map,
                "translation_langs": sorted(tr_map.keys()),
                "chapter_count": chapter_count,
                "saved_at": saved_at,
                "running_job_kind": sess_running[0]["kind"] if sess_running else "",
                "running_jobs": sess_running,
            }

    q_norm = _nfc_lower(query.strip())
    cid_filter = collection_id.strip()
    items = list(by_norm.values())
    if cid_filter:
        items = [it for it in items if str(it.get("collection_id") or "") == cid_filter]
    if only_existing:
        items = [it for it in items if it.get("exists")]
    if q_norm:
        items = [
            it
            for it in items
            if q_norm in _nfc_lower(it.get("name", "")) or q_norm in _nfc_lower(it.get("media_path", ""))
        ]

    items.sort(key=lambda it: (float(it.get("saved_at") or 0.0), 1 if it.get("is_current") else 0), reverse=True)
    total = len(items)
    sliced = items[:limit]
    return {
        "total": total,
        "count": len(sliced),
        "active_project_id": active_pid,
        "current_media_path": current_path,
        "items": sliced,
    }
