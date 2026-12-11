"""阶段日志与耗时打点（可观测基础层，纯标准库）。

为什么单独一层：`agent_diag` 记的是**请求级**（一次 API 调用一行 `events.jsonl`），
而排查「这次转写卡在哪」需要**进程内阶段级**（解码 / 分离 / 推理 / 后处理各花多久）。
两者粒度不同，不能合并：合并会让 `events.jsonl` 从「一次操作一条」膨胀成几十条，
`agent_diag` 的重复调用 / 整段返工检测就失效了。

输出固定前缀，便于 `grep 'stage=transcribe.asr' | awk`：

    stage=<name> ok=<true|false> duration_ms=<int> error_code=<CODE|-> [域字段...]

`error_code` 与 `server/errors.py` 的错误码**同一套枚举**——日志里的失败和界面上的
提示能对上，不用二次翻译。

本模块只依赖标准库，可在轻量 CI 里直接测。
"""

from __future__ import annotations

import contextlib
import logging
import time
from typing import Any, Iterator

log = logging.getLogger("kikusub.stage")

# 异常类型名 → 稳定错误码。**按类名匹配、不 import 具体模块**，避免
# `core.obs` 反过来依赖 `core.video_export` / `core.ai_client` 形成环。
_CODE_BY_TYPE: dict[str, str] = {
    "ExportError": "EXPORT_FAILED",
    "CommandTimeout": "FFMPEG_TIMEOUT",
    "CommandCancelled": "CANCELLED",
    "MediaError": "MEDIA_UNREADABLE",
    "JobBusy": "JOB_BUSY",
    "JobConflict": "JOB_BUSY",
    "PresetNotFound": "SETTINGS_INVALID",
    "PresetEngineMismatch": "SETTINGS_INVALID",
    "VadBackendError": "MODEL_LOAD_FAILED",
    "ForcedAlignerError": "MODEL_LOAD_FAILED",
    "LocalModelError": "MODEL_LOAD_FAILED",
    "PunctuationError": "MODEL_LOAD_FAILED",
    "AiCancelled": "CANCELLED",
    "AiPolishCancelled": "CANCELLED",
    "FrameExtractTimeout": "FFMPEG_TIMEOUT",
    "FrameExtractError": "FFMPEG_FAILED",
    "ThumbnailError": "FFMPEG_FAILED",
    "AudioClipError": "FFMPEG_FAILED",
}

# `AiError` 的 code 取决于 HTTP status，单独处理。
_AI_STATUS_CODES: dict[int, str] = {
    401: "AI_NOT_CONFIGURED",
    403: "AI_AUTH_FAILED",
    429: "AI_RATE_LIMITED",
}

_MAX_VALUE_CHARS = 120


def error_code_for(exc: BaseException) -> str:
    """把异常映射到稳定错误码；未知异常返回 ``INTERNAL``。

    磁盘满单独识别（``OSError.errno == ENOSPC``）：这是唯一一个「用户能自己解决、
    且必须给不同提示」的系统错误。
    """
    if isinstance(exc, OSError) and getattr(exc, "errno", None) == 28:  # ENOSPC
        return "DISK_FULL"
    status = getattr(exc, "status", None)
    if isinstance(status, int) and status in _AI_STATUS_CODES:
        return _AI_STATUS_CODES[status]
    if isinstance(status, int) and status >= 500:
        return "AI_UPSTREAM_ERROR"
    for klass in type(exc).__mro__:
        code = _CODE_BY_TYPE.get(klass.__name__)
        if code:
            return code
    return "INTERNAL"


def _fmt(value: Any) -> str:
    if isinstance(value, bool):
        return "true" if value else "false"
    if value is None:
        return "-"
    text = f"{value:.1f}" if isinstance(value, float) else str(value)
    text = text.replace("\n", " ").replace("|", "/")
    return text[:_MAX_VALUE_CHARS]


def emit(
    name: str,
    *,
    ok: bool,
    duration_ms: int,
    error_code: str = "",
    **fields: Any,
) -> None:
    """写一条阶段日志。字段顺序固定，便于按列切。"""
    parts = [
        f"stage={_fmt(name)}",
        f"ok={_fmt(bool(ok))}",
        f"duration_ms={int(duration_ms)}",
        f"error_code={_fmt(error_code or '-')}",
    ]
    parts.extend(f"{key}={_fmt(value)}" for key, value in fields.items())
    line = " ".join(parts)
    if ok:
        log.info(line)
    else:
        log.warning(line)


@contextlib.contextmanager
def stage(name: str, **fields: Any) -> Iterator[None]:
    """包住一段关键步骤，成功/失败各记一条带耗时的日志。

    用法::

        with obs.stage("export.encode", codec=options.codec):
            ...

    失败时**不吞异常**：记一条 `ok=false` 后原样抛出，堆栈仍由上层
    （路由/任务 worker）记，避免同一个异常打两遍 traceback。
    """
    started = time.perf_counter()
    try:
        yield
    except BaseException as exc:
        emit(
            name,
            ok=False,
            duration_ms=int((time.perf_counter() - started) * 1000),
            error_code=error_code_for(exc),
            **fields,
        )
        raise
    emit(
        name,
        ok=True,
        duration_ms=int((time.perf_counter() - started) * 1000),
        **fields,
    )
