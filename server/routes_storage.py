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

from fastapi import APIRouter, Depends, Request
from pydantic import BaseModel, Field

from core import media_library, settings as settings_store, storage

from .deps import settings_path
from .errors import ApiError
from .payloads import _output_dir
from .security import require_token

log = logging.getLogger("kikusub.server")

router = APIRouter(dependencies=[Depends(require_token)])

#: 会读 `outputs/.cache/audio` 的任务类型：这些在跑时不许清音频缓存。
AUDIO_KINDS = {"transcribe", "dual", "compare", "rescue"}
#: 会写 `outputs/web_proxies` 的任务类型。
PROXY_KINDS = {"proxy"}
#: 会写 `outputs/rescue` / `local_llm_traces` / `agent_runs` 的任务类型。
TRACE_KINDS = {"rescue", "arbitrate", "reshape", "vision", "vision_ocr"}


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
