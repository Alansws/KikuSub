"""音频急救候选的**只读**试听路由：`GET /media/rescue/{token}`。

## 为什么单独一条路由

候选音频要能被 `<audio>` 直接播放，而浏览器内核发不了 `Authorization` 头——
和 `/media/{media_id}` 一样只能走 `?token=` 鉴权（`server/security.py` 的双通道）。

但它**不是**媒体库里的文件：它是几秒钟的一次性产物，不该进 `MediaStore`，
也不该让渲染层拿到绝对路径。所以路径在这里被换成一个内容派生的令牌，
路由侧只认 `^[0-9a-f]{16}$`——`../../etc/passwd` 连正则都过不去（方案 §2.6）。

## 复用现成的 Range 实现

`server/routes_media._media_response()` 已经处理了单段 Range（Chromium 拖进度条
必需）与 MIME 推断，这里直接调它，不另写一份。

## 生命周期

文件随会话走：换媒体时 `core.rescue.store.clear_all()` 清空整个目录，另有
24h / 1GB 兜底清理（`store.prune()`）兜住「进程被强杀」留下的孤儿文件。
试听路由只读，不负责清理。

## 导出候选（2026-12-10）

候选条上多了一个「导出这条候选」的入口：用户常要拿 A / B 两条去音频编辑器或
外部模型里再听一遍，而试听只在应用里响一次、关掉候选条就没了。

导出**不重新跑 ffmpeg**：候选音频已经以 44.1k（源采样率）PCM_16 WAV 落在
`OUTPUT_DIR/rescue/<token>.wav`，直接复制到用户选的位置即可——一次复制比一次
重编码快，而且导出听到的与刚才试听的**逐字节相同**（重编码会引入新的量化误差，
用户对 A/B 对比本来就敏感）。

保存位置由桌面端原生对话框给定（渲染层先弹框再传绝对路径），与
`/api/audio-clip` 完全同一套约定：这里**不写任何隐藏缓存目录**，用户在对话框里
看到的就是最终文件；同名存在时自动编号，绝不覆盖。
"""

from __future__ import annotations

import asyncio
import logging
from pathlib import Path

from typing import Any, Literal

from fastapi import APIRouter, Depends, HTTPException, Request, status
from pydantic import BaseModel, Field, ValidationError

from core import rescue as rescue_mod
from core.audio_clip import (
    AudioClipError,
    _is_missing_mp3_encoder,
    rescue_filename,
    transcode_wav_to_mp3,
    unique_target,
)
from core.rescue import store
from core.sensitive import MODE_SENSITIVE

from . import routes_jobs
from .deps import get_session, request_actor
from .errors import ApiError
from .jobs import JobConflict
from .payloads import _media_response
from .security import require_token, token_ok
from .sessions import Session

log = logging.getLogger(__name__)

router = APIRouter(tags=["rescue"])


@router.get("/media/rescue/{token}")
def stream_rescue(token: str, request: Request):
    """播放一条急救候选音频（支持 Range）。

    `token` 可以是 `abcdef0123456789` 或带扩展名的 `abcdef0123456789.wav`：
    `<audio>` 的 `src` 带扩展名更容易被浏览器正确推断容器，但令牌本身
    （`store.TOKEN_RE`）不含扩展名。
    """
    # 与 /media/* 同一道门：浏览器发不了自定义头，只能 `?token=`。
    if not token_ok(request):
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="invalid or missing token",
        )
    path = store.path_for_token(token)
    if path is None:
        # 不区分「令牌非法」与「文件已过期」：两者对用户是同一件事——
        # 重新点一次「急救」就会重新生成。给探测者也不多一个比特。
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="候选音频不存在或已过期，重新点一次「急救」即可",
        )
    return _media_response(path, request)


@router.get("/api/rescue/status", dependencies=[Depends(require_token)])
def rescue_status(request: Request):
    """诊断用：候选目录的当前体积与文件数（不列文件名，不泄露任何内容）。"""
    directory = store.rescue_dir()
    count = 0
    total = 0
    try:
        for item in directory.iterdir():
            if not item.is_file():
                continue
            try:
                total += item.stat().st_size
                count += 1
            except OSError:
                continue
    except OSError:
        pass
    return {
        "dir": str(directory),
        "files": count,
        "bytes": total,
        "max_age_s": rescue_mod.store.MAX_AGE_S,
        "max_bytes": rescue_mod.store.MAX_BYTES,
    }


class RescueExportRequest(BaseModel):
    """把一条**已经生成好**的候选音频复制到用户选定的位置。

    `token` 是候选条上那一条的令牌（`/media/rescue/{token}.wav` 里那段）。
    服务端**不接受路径**，只接受令牌：令牌 → 文件的映射由 `store.path_for_token()`
    单点负责，路由侧不拼任何路径（`../` 在正则那一步就过不去）。

    `path` 来自原生保存对话框（完整路径，含文件名）；`target_dir` + `filename`
    是不带对话框的备用形态（CLI / 外部 agent）。两者都省略时落在运行数据目录的
    `clips/` 下——与 `/api/audio-clip` 同一条兜底，不写隐藏缓存。
    """

    token: str
    # 原生保存对话框选定的**完整路径**（含文件名）。优先级最高。
    path: str = ""
    # 或者只给目录 + 文件名（渲染层自己拼文件名时用）。
    target_dir: str = ""
    filename: str = ""
    # 文件名里用的片名与候选标签（`候选A` / `原始`，可选，只影响默认文件名）。
    media_name: str = ""
    label: str = ""
    # 同名文件已存在时自动编号（默认 true）。用户明确要覆盖才传 false。
    overwrite: bool = False
    # 导出格式：桌面端默认 wav（逐字节无损复制）；CLI/Agent 听音可传 mp3（24kHz 48kbps 单声道）。
    format: Literal["wav", "mp3"] = "wav"


@router.post("/api/rescue/export", dependencies=[Depends(require_token)])
def export_rescue(
    payload: RescueExportRequest,
    request: Request,
    session: Session = Depends(get_session),
):
    """导出一条候选音频（复制，不重编码）。

    为什么是「复制」而不是「重新抽一遍」：候选文件已经按源采样率写成 PCM_16，
    重新抽会再经过一次 ffmpeg 解码 + 重采样，导出听到的就不再是试听时那一条；
    而急救的全部意义就是「逐条 A/B 听」，差一点点量化噪声都会干扰判断。

    只在**保存位置**这一件事上与 `/api/audio-clip` 共用约定：同目录同名自动编号、
    不覆盖、不写隐藏目录。
    """
    actor = request_actor(request)
    if getattr(session, "mode", "standard") == MODE_SENSITIVE and actor not in ("", "user"):
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="敏感隔离模式（sensitive）禁止 CLI / Agent 导出候选音频片段",
        )
    explicit = str(payload.path or "").strip()
    if explicit:
        if not Path(explicit).expanduser().is_absolute():
            raise HTTPException(status_code=422, detail="保存路径必须是绝对路径")
    else:
        directory = str(payload.target_dir or "").strip()
        if directory and not Path(directory).expanduser().is_absolute():
            raise HTTPException(status_code=422, detail="保存目录必须是绝对路径")
    source = store.path_for_token(payload.token)
    if source is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="候选音频不存在或已过期，重新点一次「急救」即可",
        )

    fmt = str(payload.format or "wav").strip().lower()
    suffix = ".mp3" if fmt == "mp3" else ".wav"

    explicit = str(payload.path or "").strip()
    if explicit:
        requested = Path(explicit).expanduser()
        if requested.suffix.lower() != suffix:
            requested = requested.with_suffix(suffix)
    else:
        directory = str(payload.target_dir or "").strip()
        if not directory:
            directory = str(Path(request.app.state.config.output_dir) / "clips")
        name = str(payload.filename or "").strip()
        if not name:
            # 时间码从令牌里读不出来（令牌是哈希），所以解析 WAV 头。
            start, end = _wav_span(source)
            name = rescue_filename(
                payload.media_name or "rescue",
                start,
                end,
                payload.label or "候选",
                suffix=suffix,
            )
        if not name.lower().endswith(suffix):
            name = f"{Path(name).stem}{suffix}" if Path(name).suffix.lower() in (".wav", ".mp3") else f"{name}{suffix}"
        requested = Path(directory).expanduser() / Path(name).name

    target = requested if payload.overwrite else unique_target(requested)
    actual_fmt = fmt
    try:
        target.parent.mkdir(parents=True, exist_ok=True)
        if fmt == "mp3":
            try:
                transcode_wav_to_mp3(source, target)
            except AudioClipError as exc:
                if _is_missing_mp3_encoder(str(exc)):
                    fallback_req = target.with_suffix(".wav")
                    target = fallback_req if payload.overwrite else unique_target(fallback_req)
                    _copy_atomic(source, target)
                    actual_fmt = "wav"
                else:
                    raise
        else:
            _copy_atomic(source, target)
        size = target.stat().st_size
    except AudioClipError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    except OSError as exc:  # pragma: no cover - 磁盘满 / 权限
        log.warning("候选音频导出失败 | %s", target, exc_info=True)
        raise HTTPException(status_code=500, detail=f"保存候选音频失败：{exc}") from exc

    return {
        "path": str(target),
        "filename": target.name,
        "size": size,
        "format": actual_fmt,
        "token": str(payload.token).strip().lower().removesuffix(".wav"),
    }


def _copy_atomic(source: Path, target: Path) -> None:
    """先写 `*.part.wav` 再 `os.replace`：半成品永远不会被当成导出的文件。"""
    import os
    import shutil

    partial = target.with_name(f"{target.stem}.part{target.suffix}")
    try:
        shutil.copyfile(source, partial)
        if not partial.is_file() or partial.stat().st_size <= 44:
            raise AudioClipError("导出的候选音频是空的，重新点一次「急救」再试")
        os.replace(partial, target)
    finally:
        try:
            if partial.exists():
                partial.unlink()
        except OSError:
            pass


def _wav_span(path: Path) -> tuple[float, float]:
    """读 WAV 头拿到时长，返回 `(0.0, 时长)`。

    候选文件的令牌是哈希、文件名里没有时间码；默认文件名要给「起止」就得知道
    时长。读不出来时返回 `(0, 0)`——文件名退化成 `00m00.000s-00m00.000s`，
    用户还能靠句号前缀与候选代号分清哪份是哪份。
    """
    try:
        import wave

        with wave.open(str(path), "rb") as handle:
            rate = handle.getframerate() or 1
            frames = handle.getnframes()
        return 0.0, round(frames / rate, 3)
    except (OSError, EOFError, ValueError):
        return 0.0, 0.0


class RescueProbeRequest(BaseModel):
    """并行分章期只读音频急救探测（不修改会话、不落盘审阅文件）。"""

    media_id: str
    engine: str = ""
    start: float
    end: float
    params: dict[str, Any] = Field(default_factory=dict)


class RetryProbeRequest(BaseModel):
    """并行分章期只读局部重识探测（支持 Demucs 人声分离 / 低阈值 / ≤12s 整段直识）。"""

    media_id: str
    engine: str = ""
    start: float
    end: float
    short_clip_fallback: bool = False
    separate_vocals: bool = False
    separate_mode: Literal["vad_only", "to_asr"] = "vad_only"
    drop_noisy_cues: bool = False
    params: dict[str, Any] = Field(default_factory=dict)


def _validate_probe_range(start: float, end: float) -> None:
    if start < 0:
        raise HTTPException(status_code=422, detail="起始时间不能为负")
    if end <= start:
        raise HTTPException(status_code=422, detail="结束时间必须大于起始时间")


async def _launch_readonly_probe(
    request: Request,
    session: Session,
    job_req: Any,
    *,
    drop_noisy_cues: bool = False,
) -> dict:
    req = routes_jobs._build_request(request, job_req, session=session)
    try:
        job = request.app.state.jobs.start_transcribe(
            req,
            session=session,
            apply="dry_run",
            session_id=session.id,
            loop=asyncio.get_running_loop(),
            actor=request_actor(request),
            drop_noisy_cues=drop_noisy_cues,
            silent_finish=True,
        )
        setattr(job, "read_only", True)
    except JobConflict as exc:
        raise ApiError("JOB_BUSY", message=str(exc)) from exc
    return job.snapshot()


@router.post("/api/rescue/probe", status_code=202, dependencies=[Depends(require_token)])
async def probe_rescue(
    payload: RescueProbeRequest,
    request: Request,
    session: Session = Depends(get_session),
) -> dict:
    """只读音频急救探测：并行分章模式下可免租约并发排队（遇单槽忙碌返回 JOB_BUSY）。"""
    _validate_probe_range(payload.start, payload.end)
    try:
        job_req = routes_jobs.TranscribeJobRequest(
            media_id=payload.media_id,
            kind="transcribe",
            engine=(payload.engine or "").strip() or "whisper",
            start=payload.start,
            end=payload.end,
            keep_absolute_timeline=True,
            apply="dry_run",
            audio_rescue=True,
            write_audit=False,
            persist_files=False,
            params=payload.params,
        )
    except ValidationError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    return await _launch_readonly_probe(request, session, job_req)


@router.post("/api/retry/probe", status_code=202, dependencies=[Depends(require_token)])
async def probe_retry(
    payload: RetryProbeRequest,
    request: Request,
    session: Session = Depends(get_session),
) -> dict:
    """只读局部重识探测：支持人声分离 / 低阈值 VAD / ≤12s 整段直识，绝不写会话。"""
    _validate_probe_range(payload.start, payload.end)
    try:
        job_req = routes_jobs.TranscribeJobRequest(
            media_id=payload.media_id,
            kind="transcribe",
            engine=(payload.engine or "").strip() or "whisper",
            start=payload.start,
            end=payload.end,
            keep_absolute_timeline=True,
            apply="dry_run",
            audio_rescue=False,
            short_clip_fallback=bool(payload.short_clip_fallback),
            separate_vocals=bool(payload.separate_vocals),
            separate_mode=payload.separate_mode,
            write_audit=False,
            persist_files=False,
            params=payload.params,
        )
    except ValidationError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    return await _launch_readonly_probe(
        request,
        session,
        job_req,
        drop_noisy_cues=bool(payload.drop_noisy_cues),
    )
