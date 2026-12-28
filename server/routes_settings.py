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
from pydantic import BaseModel, Field

from core import agent_diag
from core import diag_bundle
from core import engines
from core import forced_aligner
from core import local_model_idle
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
from .media import MediaError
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
    # 媒体入库策略（leave / copy / ask）与自定义资源库目录。
    media_import_mode: str | None = None
    library_dir: str | None = None
    # 本地 LM Studio 托管模型内存策略（0 = 关闭空闲自动卸载；上限一天，与 core.settings 一致）
    local_llm_idle_seconds: int | None = Field(default=None, ge=0, le=86400)
    auto_unload_local_llm_on_quit: bool | None = None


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
    # 内核改成按需预热（内存生命周期 P1）之后，`app.state.device` 可能还没被赋值；
    # 而 torch 也可能被别的路径（转写 / 引擎下载 / TTS）先加载。`ensure_device()`
    # 两者都覆盖：已加载就当场检测，未加载给零开销预估。界面绝不能显示 unknown。
    from . import warmup as warmup_mod

    return {
        "version": API_VERSION,
        "python": sys.version.split()[0],
        "frozen": bool(getattr(sys, "frozen", False)),
        "platform": platform.platform(),
        "machine": platform.machine(),
        "device": warmup_mod.ensure_device(request.app),
        "device_pending": not warmup_mod.torch_loaded(),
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
    if payload.media_import_mode is not None:
        if payload.media_import_mode not in settings_store.MEDIA_IMPORT_MODES:
            raise HTTPException(
                status_code=422,
                detail="media_import_mode 只支持 leave / copy / ask",
            )
        patch["media_import_mode"] = payload.media_import_mode
    if payload.library_dir is not None:
        patch["library_dir"] = _validate_dir(payload.library_dir, "媒体资源库目录")
    if payload.local_llm_idle_seconds is not None:
        patch["local_llm_idle_seconds"] = payload.local_llm_idle_seconds
    if payload.auto_unload_local_llm_on_quit is not None:
        patch["auto_unload_local_llm_on_quit"] = payload.auto_unload_local_llm_on_quit
    if not patch:
        raise HTTPException(status_code=422, detail="没有需要更新的字段")

    try:
        settings = settings_store.save_settings(patch, settings_path(request))
    except OSError as exc:
        raise HTTPException(status_code=500, detail=f"设置写入失败：{exc}") from exc
    try:
        local_model_idle.configure_from_settings(
            settings, getattr(request.app.state, "local_models", None)
        )
    except Exception:  # noqa: BLE001 - 热更新失败不能让已落盘的设置请求 500
        log.warning("内存设置热更新失败", exc_info=True)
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


# ---- 一键诊断包 -------------------------------------------------------------
#
# 三条硬约束（改这段前必须读 `core/diag_bundle.py` 的模块 docstring）：
# 1. 零字幕正文：`_diag_session_summary` 是**白名单构造**，只读计数与版本号，
#    从不碰 `review_cues` / `translations[].texts` / `qa_payload` 的正文。
# 2. 零密钥：settings 走白名单；`ai_base_url` 只留"是否自定义"这个布尔。
# 3. `sensitive` 模式下媒体名整体替换为 `<media:sha1前8位>.<ext>`，并且把原始
#    stem 作为 mask 传进 `build_bundle`，让它从**日志**里也一起抹掉。

#: `settings.redacted.json` 的键白名单。`ai_base_url` / 密钥 / token 一律不进来。
DIAG_SETTINGS_KEYS = (
    "enabled_engines",
    "export_dir",
    "video_export_dir",
    "chapter_name_template",
    "chapter_auto_renumber",
    "lexicon_inject",
    "ai_enabled",
    "ai_model",
    "ai_arbitrate_model",
    "ai_max_chunk_cues",
    "ai_translate_chunk_cues",
    "ai_context_cues",
    "ai_local_context",
    "ai_auto_arbitrate",
)


class DiagBundleOptions(BaseModel):
    #: 打码媒体名（含日志里的出现）。用户把包发给外部时该开。
    sensitive: bool = False
    #: 只导环境 + 工程结构，不导日志（日志里必然有片名与历史路径）。
    include_logs: bool = True


def _mask_stem(stem: str, key: str, ext: str) -> str:
    import hashlib

    digest = hashlib.sha1(key.encode("utf-8", "replace")).hexdigest()[:8]
    return f"<media:{digest}>" + (f".{ext}" if ext else "")


def _diag_settings(settings: dict) -> dict:
    out = {key: settings.get(key) for key in DIAG_SETTINGS_KEYS if key in settings}
    base_url = str(settings.get("ai_base_url") or "")
    out["ai_custom_base_url"] = bool(base_url and base_url != settings_store.DEFAULT_AI_BASE_URL)
    out["ai_arbitrate_custom"] = bool(str(settings.get("ai_arbitrate_base_url") or "").strip())
    return out


def _diag_media(request: Request, session: Session, *, sensitive: bool) -> tuple[dict, list[str]]:
    """媒体元信息（白名单）+ 需要从日志里抹掉的值。"""
    raw_path = str(getattr(session, "media_path", "") or "")
    info: dict = {}
    media_id = getattr(session, "media_id", None)
    if media_id:
        try:
            info = request.app.state.media.describe(media_id)
        except MediaError as exc:
            log.debug("诊断包读取媒体描述失败 | %s", exc)
            info = {}
    path_text = str(info.get("path") or raw_path)
    if not path_text and not info:
        return {}, []
    path = Path(path_text)
    stem = path.stem if path_text else ""
    ext = path.suffix.lstrip(".").lower() if path_text else ""
    out = {
        "ext": ext,
        "size_bytes": int(info.get("size") or 0),
        "duration_s": round(float(info.get("duration") or 0.0), 2),
        "has_video": bool(info.get("has_video")),
        "video_codec": str(info.get("video_codec") or ""),
        "audio_codec": str(info.get("audio_codec") or ""),
        "width": int(info.get("video_width") or 0),
        "height": int(info.get("video_height") or 0),
        "fps": float(info.get("video_fps") or 0.0),
        "is_hdr": bool(info.get("is_hdr")),
    }
    mask: list[str] = []
    if stem:
        if sensitive:
            out["name"] = _mask_stem(stem, path_text, ext)
            mask.append(stem)
        else:
            out["name"] = path.name
    return out, mask


def _diag_session_summary(
    request: Request, session: Session, *, sensitive: bool
) -> tuple[dict, dict, list[str]]:
    """会话 + 工程结构摘要。返回 (session, workspace, mask)。

    这里每一个字段都是**显式列出**的：新增字段必须先想清楚它会不会带正文。
    """
    qa_total = 0
    qa_pending = 0
    if session.qa_payload:
        try:
            payload = json.loads(session.qa_payload)
        except (TypeError, ValueError):
            payload = {}
        items = payload.get("items") if isinstance(payload, dict) else None
        if isinstance(items, list):
            qa_total = len(items)
            qa_pending = sum(
                1
                for item in items
                if isinstance(item, dict) and str(item.get("status") or "pending") == "pending"
            )

    tracks = session.translations or {}
    translations_filled = sum(
        1
        for track in tracks.values()
        for text in (getattr(track, "texts", None) or [])
        if str(text or "").strip()
    )

    alt = session.alt_review
    media_summary, mask = _diag_media(request, session, sensitive=sensitive)
    source_kind = str((session.review_source or {}).get("kind") or "")

    session_summary = {
        "cue_count": len(session.review_cues or []),
        "alt_cue_count": len(getattr(alt, "cues", None) or []),
        "alt_engine": str(getattr(alt, "engine", "") or ""),
        "latest_cue_count": len(session.latest_cues or []),
        "review_source_kind": source_kind,
        "mode": str(session.mode or ""),
        "sensitive": str(session.mode or "") == "sensitive",
        "history_steps": max(0, len(session.history or []) - 1),
        "history_cursor": int(session.history_cursor),
        "qa_total": qa_total,
        "qa_pending": qa_pending,
        "translation_langs": sorted(str(lang) for lang in tracks),
        "translations_filled": translations_filled,
        "uncertain_count": len(session.uncertain or []),
        "recent_attempts": len(session.recent_attempts or []),
        "media": media_summary,
    }
    scope = session.active_scope or {}
    workspace_summary = {
        "workspace_revision": int(session.workspace_revision),
        "cues_rev": int(session.cues_rev),
        "translations_rev": int(session.translations_rev),
        "qa_rev": int(session.qa_rev),
        "chapters_rev": int(session.chapters_rev),
        "alt_rev": int(session.alt_rev),
        "glossary_rev": int(session.glossary_rev),
        "chapters_count": len(session.chapters or []),
        "bookmarks_count": 1 if session.bookmark else 0,
        "uncertain_count": len(session.uncertain or []),
        "active_scope_kind": str(scope.get("kind") or "") if isinstance(scope, dict) else "",
        "active_scope_start": float(scope.get("start") or 0.0) if isinstance(scope, dict) else 0.0,
        "active_scope_end": float(scope.get("end") or 0.0) if isinstance(scope, dict) else 0.0,
        "track_pref": {
            key: session.track_pref.get(key)
            for key in ("main", "second", "translation")
            if isinstance(session.track_pref, dict) and key in session.track_pref
        },
    }
    return session_summary, workspace_summary, mask


def _diag_problem_lines(log_path: Path, limit: int = 200) -> list[str]:
    tail = _tail(log_path, 2000)
    if not tail:
        return []
    return [
        line
        for line in tail.splitlines()
        if " ERROR " in line or " CRITICAL " in line or " WARNING " in line
    ][-limit:]


@router.post("/api/diagnostics/bundle", status_code=201)
def create_diag_bundle(
    request: Request,
    options: DiagBundleOptions | None = None,
    session: Session = Depends(get_session),
) -> dict:
    """把「复现问题要用的东西」打成一个 zip，返回落盘路径。

    **不流式下载**：CLI 与 UI 都在同一台机器上，返回路径比传 8MB 二进制简单，
    UI 拿到路径后调已有的 `revealInFinder` 即可。
    """
    opts = options or DiagBundleOptions()
    out_dir = Path(getattr(request.app.state.config, "output_dir", OUTPUT_DIR))
    settings = settings_store.load_settings(settings_path(request))
    session_summary, workspace_summary, mask = _diag_session_summary(
        request, session, sensitive=opts.sensitive
    )

    diag_digest: dict | None = None
    diag_summary = ""
    diag_runs: list[dict] = []
    try:
        latest = agent_diag.read_diagnostic_run(out_dir, "latest")
    except Exception as exc:  # noqa: BLE001 - 诊断包不该被诊断自己打挂
        log.debug("诊断包读取 latest 场次失败 | %s", exc)
        latest = None
    if latest:
        diag_digest = latest.get("digest") or None
        diag_summary = str(latest.get("summary_md") or "")
    try:
        diag_runs = list(agent_diag.list_diagnostic_runs(out_dir, limit=10).get("runs") or [])
    except Exception as exc:  # noqa: BLE001
        log.debug("诊断包列举场次失败 | %s", exc)

    try:
        result = diag_bundle.build_bundle(
            out_dir,
            settings=_diag_settings(settings),
            engines=engines.describe(
                enabled_keys=settings.get("enabled_engines") or [],
                include_size=True,
            ),
            runtime=_runtime(request),
            ffmpeg=_ffmpeg_info(),
            paths=_paths(request, settings),
            session_summary=session_summary,
            workspace_summary=workspace_summary,
            diag_digest=diag_digest,
            diag_summary=diag_summary,
            diag_runs=diag_runs,
            problems=_diag_problem_lines(_log_path(request)),
            sensitive=opts.sensitive,
            mask=mask,
            include_logs=opts.include_logs,
        )
    except OSError as exc:
        raise ApiError(
            "EXPORT_FAILED",
            message=f"诊断包写入失败：{exc}",
            hint="检查输出目录是否可写，或换一个输出目录后重试。",
        ) from exc
    log.info(
        "诊断包导出 | %s | %.1fMB | entries=%s | sensitive=%s | logs=%s",
        result.get("name"),
        float(result.get("bytes") or 0) / 1_048_576,
        result.get("entries"),
        opts.sensitive,
        opts.include_logs,
    )
    return {"ok": True, **result}


@router.get("/api/diagnostics/bundle")
def list_diag_bundles(request: Request) -> dict:
    out_dir = Path(getattr(request.app.state.config, "output_dir", OUTPUT_DIR))
    return {
        "dir": str(out_dir / "diagnostics"),
        "bundles": diag_bundle.list_bundles(out_dir / "diagnostics"),
        "keep": diag_bundle.KEEP_BUNDLES,
    }


@router.delete("/api/diagnostics/bundle/{name}")
def delete_diag_bundle(name: str, request: Request) -> dict:
    if not diag_bundle.is_bundle_name(name):
        raise HTTPException(status_code=422, detail="非法的诊断包文件名")
    out_dir = Path(getattr(request.app.state.config, "output_dir", OUTPUT_DIR))
    target = out_dir / "diagnostics" / name
    if not target.is_file():
        raise HTTPException(status_code=404, detail=f"诊断包不存在：{name}")
    try:
        target.unlink()
    except OSError as exc:
        raise ApiError("EXPORT_FAILED", message=f"删除失败：{exc}") from exc
    log.info("诊断包删除 | %s", name)
    return {"ok": True, "removed": name}

