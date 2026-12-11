"""设置、引擎配置、诊断日志路由。

拆出来的原因：`/api/config` 只回答「这个进程怎么跑」，而设置页需要写操作
（启停引擎、下载权重）和可复制的诊断信息。两者生命周期不同，混在一起会让
`create_app` 越来越长。
"""

from __future__ import annotations

import asyncio
import json
import logging
import os
import platform
import shutil
import sys
import time
from pathlib import Path

from fastapi import APIRouter, Depends, HTTPException, Request
from pydantic import BaseModel

from core import agent_diag
from core import engines
from core import forced_aligner
from core import settings as settings_store
from core import vad as vad_backends
from core.logging_setup import clear_logs, prune_logs
from core.paths import (
    MODELS_DIR,
    OUTPUT_DIR,
    PRESETS_PATH,
    bundled_bin_dir,
    ffmpeg_bin,
)

from . import API_VERSION
from .deps import get_session, settings_path
from .errors import ApiError
from .jobs import JobConflict, JobManager
from .security import require_token
from .sessions import Session

router = APIRouter(tags=["settings"], dependencies=[Depends(require_token)])

log = logging.getLogger("kikusub.server")
renderer_log = logging.getLogger("kikusub.renderer")

MAX_LOG_LINES = 4000
MAX_MESSAGE = 4000
MAX_DETAIL = 8000
CLIENT_LEVELS = {
    "debug": logging.DEBUG,
    "info": logging.INFO,
    "warn": logging.WARNING,
    "warning": logging.WARNING,
    "error": logging.ERROR,
}


class SettingsPatch(BaseModel):
    enabled_engines: list[str] | None = None
    # 空字符串表示恢复默认（应用输出目录 / 跟随字幕导出目录）。非空必须是绝对路径。
    export_dir: str | None = None
    video_export_dir: str | None = None
    # 章节自动命名模板（{num} 中文数字 / {n} 阿拉伯数字）；空串恢复默认。
    chapter_name_template: str | None = None
    # 插删章节时是否自动按时间顺序重排模板编号。
    chapter_auto_renumber: bool | None = None
    # 个人词库注入档位（off / polish）：只注入本批次命中的那几条，默认 off。
    lexicon_inject: str | None = None


class ClientLog(BaseModel):
    level: str = "error"
    event: str = ""
    message: str = ""
    detail: str | int | float | bool | None = None



def _log_path(request: Request) -> Path:
    output_dir = Path(getattr(request.app.state.config, "output_dir", OUTPUT_DIR))
    return output_dir / "logs" / "kikusub.log"


def _tail(path: Path, lines: int) -> str:
    if lines <= 0 or not path.exists():
        return ""
    try:
        text = path.read_text(encoding="utf-8", errors="replace")
    except OSError:
        return ""
    return "\n".join(text.splitlines()[-min(lines, MAX_LOG_LINES) :])


def _ffmpeg_source(path: str) -> str:
    """这个 ffmpeg 是哪来的：包内自带 / 环境变量指定 / 系统 PATH。

    设置页只显示路径，但排查「为什么没用到我 brew 装的那份」时需要这个标签，
    所以一起写进 /api/settings —— 多一个字段不破坏旧前端。
    """
    if Path(path) == (bundled_bin_dir() / "ffmpeg"):
        return "bundled"
    if (os.environ.get("KIKUSUB_FFMPEG") or os.environ.get("KIKUSUB_FFMPEG_DIR") or "").strip():
        return "explicit"
    return "system"


def _ffmpeg_info() -> dict:
    resolved = ffmpeg_bin()
    candidate = Path(resolved)
    executable = resolved if candidate.is_absolute() and candidate.is_file() else shutil.which(resolved)
    if not executable:
        return {"path": "", "version": "", "ok": False, "source": ""}
    try:
        import subprocess

        proc = subprocess.run(
            [executable, "-version"],
            capture_output=True,
            text=True,
            timeout=3,
            check=False,
        )
        first = (proc.stdout or "").splitlines()[0] if proc.stdout else ""
    except Exception:  # noqa: BLE001 - 诊断信息不该反过来把接口打挂
        first = ""
    return {"path": executable, "version": first, "ok": True, "source": _ffmpeg_source(executable)}


def _runtime(request: Request) -> dict:
    return {
        "version": API_VERSION,
        "python": sys.version.split()[0],
        "frozen": bool(getattr(sys, "frozen", False)),
        "platform": platform.platform(),
        "machine": platform.machine(),
        "device": getattr(request.app.state, "device", "unknown"),
    }


def _export_dir(request: Request, settings: dict | None = None) -> Path:
    current = settings if settings is not None else settings_store.load_settings(settings_path(request))
    return settings_store.resolve_export_dir(
        current,
        Path(getattr(request.app.state.config, "output_dir", OUTPUT_DIR)),
    )


def _video_export_dir(request: Request, settings: dict | None = None) -> Path:
    current = settings if settings is not None else settings_store.load_settings(settings_path(request))
    return settings_store.resolve_video_export_dir(
        current,
        Path(getattr(request.app.state.config, "output_dir", OUTPUT_DIR)),
    )


def _paths(request: Request, settings: dict | None = None) -> dict:
    output_dir = Path(getattr(request.app.state.config, "output_dir", OUTPUT_DIR))
    return {
        "output_dir": str(output_dir),
        "export_dir": str(_export_dir(request, settings)),
        "video_export_dir": str(_video_export_dir(request, settings)),
        "models_dir": str(MODELS_DIR),
        "presets_path": str(PRESETS_PATH),
        "settings_path": str(settings_path(request)),
        "proxy_dir": str(output_dir / "web_proxies"),
        "tts_cache_dir": str(output_dir / "tts_cache"),
        "voices_dir": str(output_dir / "voices"),
        "tts_model_dir": str(
            getattr(request.app.state.config, "tts_model_dir", None)
            or (MODELS_DIR / "omnivoice")
        ),
        "log_path": str(_log_path(request)),
        "log_dir": str(_log_path(request).parent),
    }


def _validate_dir(raw: str, label: str) -> str:
    text = raw.strip()
    if not text:
        return ""
    target = Path(text).expanduser()
    if not target.is_absolute():
        raise HTTPException(status_code=422, detail=f"{label}必须使用绝对路径")
    if target.exists() and not target.is_dir():
        raise HTTPException(status_code=422, detail=f"不是文件夹：{target}")
    try:
        target.mkdir(parents=True, exist_ok=True)
    except OSError as exc:
        raise HTTPException(status_code=422, detail=f"无法创建{label}：{exc}") from exc
    return str(target.resolve())


def _payload(request: Request, settings: dict) -> dict:
    return {
        "settings": settings,
        "engines": engines.describe(
            enabled_keys=settings.get("enabled_engines") or [],
            include_size=True,
        ),
        "vad_assets": [vad_backends.whisperseg_asset(), forced_aligner.aligner_asset()],
        "paths": _paths(request, settings),
        "runtime": _runtime(request),
        "ffmpeg": _ffmpeg_info(),
    }


@router.get("/api/settings")
def get_settings(request: Request) -> dict:
    settings = settings_store.load_settings(settings_path(request))
    return _payload(request, settings)


@router.patch("/api/settings")
def patch_settings(payload: SettingsPatch, request: Request) -> dict:
    patch: dict = {}
    if payload.enabled_engines is not None:
        unknown = [key for key in payload.enabled_engines if key not in engines.KEYS]
        if unknown:
            raise HTTPException(status_code=422, detail=f"未知引擎：{', '.join(unknown)}")
        patch["enabled_engines"] = payload.enabled_engines
    if payload.export_dir is not None:
        patch["export_dir"] = _validate_dir(payload.export_dir, "导出文件夹")
    if payload.video_export_dir is not None:
        patch["video_export_dir"] = _validate_dir(payload.video_export_dir, "成片导出文件夹")
    if payload.chapter_name_template is not None:
        patch["chapter_name_template"] = payload.chapter_name_template
    if payload.chapter_auto_renumber is not None:
        patch["chapter_auto_renumber"] = payload.chapter_auto_renumber
    if payload.lexicon_inject is not None:
        if payload.lexicon_inject not in settings_store.LEXICON_INJECT_CHOICES:
            raise HTTPException(
                status_code=422,
                detail="lexicon_inject 只支持 off / polish（翻译注入是独立改动，本次不做）",
            )
        patch["lexicon_inject"] = payload.lexicon_inject
    if not patch:
        raise HTTPException(status_code=422, detail="没有需要更新的字段")

    try:
        settings = settings_store.save_settings(patch, settings_path(request))
    except OSError as exc:
        raise HTTPException(status_code=500, detail=f"设置写入失败：{exc}") from exc
    log.info("设置接口更新 | %s", json.dumps(patch, ensure_ascii=False))
    return _payload(request, settings)


@router.get("/api/engines")
def list_engines(request: Request) -> dict:
    settings = settings_store.load_settings(settings_path(request))
    return {
        "engines": engines.describe(
            enabled_keys=settings.get("enabled_engines") or [],
            include_size=True,
        )
    }


@router.post("/api/engines/{engine_key}/download", status_code=201)
async def download_engine(
    engine_key: str,
    request: Request,
    session: Session = Depends(get_session),
) -> dict:
    try:
        spec = engines.get(engine_key)
    except KeyError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    if not spec.downloadable:
        raise HTTPException(status_code=400, detail=f"{spec.label} 不支持自动下载")

    manager: JobManager = request.app.state.jobs

    try:
        job = manager.start_download(
            engine_key,
            session_id=session.id,
            loop=asyncio.get_running_loop(),
        )
    except JobConflict as exc:
        raise ApiError("JOB_BUSY", message=str(exc)) from exc
    log.info(
        "开始下载模型 | engine=%s | repo=%s | dir=%s | job=%s",
        engine_key,
        spec.hf_repo,
        engines.model_dir(spec),
        job.id,
    )
    return job.snapshot()


@router.get("/api/vad/assets")
def list_vad_assets() -> dict:
    """可选辅助权重（WhisperSeg 切分器 + Qwen3 强制对齐器）；只读磁盘，不联网。"""
    return {"assets": [vad_backends.whisperseg_asset(), forced_aligner.aligner_asset()]}


@router.post("/api/vad/assets/{asset_key}/download", status_code=201)
async def download_vad_asset(
    asset_key: str,
    request: Request,
    session: Session = Depends(get_session),
) -> dict:
    if asset_key not in {vad_backends.WHISPERSEG_KEY, forced_aligner.ALIGNER_KEY}:
        raise HTTPException(status_code=404, detail=f"未知可选资产：{asset_key}")
    manager: JobManager = request.app.state.jobs
    try:
        job = manager.start_asset_download(
            asset_key,
            session_id=session.id,
            loop=asyncio.get_running_loop(),
        )
    except JobConflict as exc:
        raise ApiError("JOB_BUSY", message=str(exc)) from exc
    log.info("开始下载 VAD 资产 | asset=%s | job=%s", asset_key, job.id)
    return job.snapshot()


@router.post("/api/log")
def client_log(payload: ClientLog, request: Request) -> dict:
    """渲染进程/主进程的客户端日志落盘。

    这是「用户遇到问题 → 把日志发给我」链路的关键：渲染层的异常、API 失败、
    用户关键操作都会进同一个 kikusub.log，不再只存在于 DevTools 里。
    """
    level = CLIENT_LEVELS.get(payload.level.lower(), logging.ERROR)
    message = (payload.message or "")[:MAX_MESSAGE].replace("\n", " ↵ ")
    event = (payload.event or "client")[:120]
    detail = payload.detail
    if detail is not None and not isinstance(detail, str):
        detail = json.dumps(detail, ensure_ascii=False)
    detail_text = str(detail or "")[:MAX_DETAIL]
    session_id = request.headers.get("x-kikusub-session", "")[:12] if hasattr(request, "headers") else ""
    renderer_log.log(
        level,
        "renderer | event=%s | session=%s | %s%s",
        event,
        session_id or "-",
        message,
        (f" | detail={detail_text}" if detail_text else ""),
    )
    return {"ok": True}


@router.get("/api/diagnostics")
def diagnostics(request: Request, lines: int = 200) -> dict:
    settings = settings_store.load_settings(settings_path(request))
    log_path = _log_path(request)
    tail = _tail(log_path, max(1, min(lines, MAX_LOG_LINES)))
    errors = [
        line
        for line in tail.splitlines()
        if " ERROR " in line or " CRITICAL " in line or " WARNING " in line
    ][-30:]
    return {
        "generated_at": time.time(),
        "runtime": _runtime(request),
        "paths": _paths(request, settings),
        "ffmpeg": _ffmpeg_info(),
        "settings": settings,
        "engines": engines.describe(
            enabled_keys=settings.get("enabled_engines") or [],
            include_size=True,
        ),
        "log_path": str(log_path),
        "log_exists": log_path.exists(),
        "log_bytes": log_path.stat().st_size if log_path.exists() else 0,
        "log_tail": tail,
        "recent_problems": errors,
    }


@router.post("/api/diagnostics/log/clean")
def clean_logs(request: Request) -> dict:
    """手动清理日志备份。正在写的 kikusub.log / main.log 不会被删。"""
    result = prune_logs(_log_path(request).parent)
    log.info(
        "日志清理 | removed=%s | freed=%s | total=%s | dir=%s",
        result.get("removed"),
        result.get("freed"),
        result.get("total_bytes"),
        result.get("log_dir"),
    )
    return result


@router.post("/api/diagnostics/log/clear")
def clear_log_files(request: Request) -> dict:
    """真正释放日志占用：轮转活动日志并删除全部备份。

    设置页的「清空全部日志」走这里；`/clean` 仍保留按保留策略清理的语义。
    """
    result = clear_logs(_log_path(request).parent)
    log.info(
        "日志清空 | rotated=%s | removed=%s | freed=%s | total=%s | dir=%s",
        result.get("rotated"),
        result.get("removed"),
        result.get("freed"),
        result.get("total_bytes"),
        result.get("log_dir"),
    )
    return result


@router.get("/api/diagnostics/log")
def diagnostics_log(request: Request, lines: int = 300) -> dict:
    log_path = _log_path(request)
    text = _tail(log_path, max(1, min(lines, MAX_LOG_LINES)))
    return {
        "path": str(log_path),
        "exists": log_path.exists(),
        "lines": len(text.splitlines()) if text else 0,
        "text": text,
    }


@router.get("/api/diagnostics/runs")
def diagnostics_runs(request: Request, limit: int = 20) -> dict:
    """列出面向 Agent 复盘的结构化运行诊断场次（零正文泄露）。"""
    out_dir = Path(request.app.state.config.output_dir)
    return agent_diag.list_diagnostic_runs(out_dir, limit=max(1, min(100, int(limit))))


@router.get("/api/diagnostics/runs/{run_name}")
def diagnostics_run_detail(
    run_name: str,
    request: Request,
    events: bool = False,
    max_events: int = 120,
    day: bool = False,
) -> dict:
    """读取单场 Agent 运行的紧凑诊断摘要（digest.json + summary.md，可选事件流或按天聚合，零正文）。"""
    out_dir = Path(request.app.state.config.output_dir)
    result = agent_diag.read_diagnostic_run(
        out_dir,
        run_name,
        include_events=bool(events),
        max_events=max_events,
        day_aggregate=bool(day),
    )
    if result is None:
        raise HTTPException(status_code=404, detail=f"未找到诊断场次：{run_name}")
    return result
