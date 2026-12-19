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
from pathlib import Path
from typing import Literal

from fastapi import APIRouter, Depends, Request
from pydantic import BaseModel, Field

from core import media_library, project_purge, settings as settings_store, storage

from .deps import settings_path
from .routes_ai_local import active_local_batch
from .errors import ApiError
from .payloads import _output_dir
from .security import require_token
from .workspace import WorkspacePersister

log = logging.getLogger("kikusub.server")

router = APIRouter(dependencies=[Depends(require_token)])

#: 会读 `outputs/.cache/audio` 的任务类型：这些在跑时不许清音频缓存。
AUDIO_KINDS = {"transcribe", "dual", "compare", "rescue"}
#: 会写 `outputs/web_proxies` 的任务类型。
PROXY_KINDS = {"proxy"}
#: 会写 `outputs/rescue` / `local_llm_traces` / `agent_runs` 的任务类型。
TRACE_KINDS = {"rescue", "arbitrate", "reshape", "vision", "vision_ocr"}
#: 工程重置/删除前必须避让的活跃任务类型。
PROJECT_BUSY_KINDS = AUDIO_KINDS | PROXY_KINDS | TRACE_KINDS | {"export", "script_align"}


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


def _norm_path(raw: str) -> str:
    text = str(raw or "").strip()
    if not text:
        return ""
    try:
        return str(Path(text).expanduser().resolve())
    except OSError:
        return text


def _resolve_purge_target(payload: ProjectPurgeRequest, request: Request) -> str:
    direct = payload.media_path.strip()
    if direct:
        return direct
    sessions = getattr(request.app.state, "sessions", None)
    if sessions is not None:
        sid = (payload.session_id or request.headers.get("x-kikusub-session") or "").strip()
        if sid:
            sess = sessions.peek(sid)
            if sess is not None and str(getattr(sess, "media_path", "") or "").strip():
                return str(sess.media_path)
        actor = (request.headers.get("x-kikusub-actor") or "").strip()
        runtime = getattr(request.app.state, "runtime", None)
        runtime_sid = str(getattr(runtime, "_session_id", "") or "").strip() if runtime is not None else ""
        # 外部 CLI 或携带独立 session_id 的空会话严禁兜底遍历 sessions.all()，防止误删 GUI 当前工程。
        if actor or (sid and runtime_sid and sid != runtime_sid) or (sid and not runtime_sid):
            return ""
        for sess in sessions.all():
            mp = str(getattr(sess, "media_path", "") or "").strip()
            if mp:
                return mp
    return ""


@router.post("/api/projects/purge")
def purge_project_route(payload: ProjectPurgeRequest, request: Request) -> dict:
    """重置单个工程的字幕进度，或彻底删除该工程在输出目录里的所有派生文件（绝不删原媒体）。"""
    running = _running_kinds(request)
    if (running & PROJECT_BUSY_KINDS) or active_local_batch(request.app) is not None:
        raise ApiError(
            "JOB_BUSY",
            message="当前有转写 / 导出 / 代理 / 本机 AI 批处理任务正在运行，暂不能重置或删除工程",
            hint="请先等待任务结束或取消任务，再重试。",
        )

    target_path = _resolve_purge_target(payload, request)
    if not target_path:
        raise ApiError(
            "SESSION_NO_MEDIA",
            message="未指定要清理的工程路径，且当前会话未打开媒体",
            hint="请传入 media_path 或先打开一个工程。",
            status=400,
        )

    output_dir = _output_dir(request)
    target_norm = _norm_path(target_path)

    # 先找出所有正打开这部片的会话，停掉它们的自动落盘计时器，避免删盘后防抖定时器把旧字幕写回来。
    sessions_store = getattr(request.app.state, "sessions", None)
    matched_sessions = []
    if sessions_store is not None:
        for sess in sessions_store.all():
            sess_path = str(getattr(sess, "media_path", "") or "").strip()
            if not sess_path:
                continue
            if sess_path == target_path or _norm_path(sess_path) == target_norm:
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
    )

    for sess in matched_sessions:
        sess.reset_for_media()
        if payload.mode == "reset":
            sess.persister = WorkspacePersister(sess, output_dir)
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

    log.info(
        "工程清理 | mode=%s delete_exports=%s removed=%s freed=%s sessions=%s path=%s",
        payload.mode,
        result.get("delete_exports"),
        result.get("removed"),
        result.get("freed"),
        len(matched_sessions),
        target_path,
    )
    return {"ok": True, **result, "affected_sessions": len(matched_sessions)}
