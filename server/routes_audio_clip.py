"""核对台「导出音频片段」路由（2026-12-08）。

只做三件事：校验请求 → 用 `core/audio_clip.py` 抽 WAV → 回传落盘路径。
保存位置由桌面端的原生保存对话框给出（渲染层先弹框，再把绝对路径传进来），
所以这里**不写任何隐藏缓存目录**：用户在对话框里看到的就是最终文件。

与视频导出（`server/routes_export.py`）完全分开：片段抽取不启动任务、
不占 `JobRegistry` 单槽、不改成片导出设置，也不进历史（导出不是编辑）。
"""

from __future__ import annotations

import logging
from pathlib import Path
from typing import Literal

from fastapi import APIRouter, Depends, HTTPException, Request
from pydantic import BaseModel, Field

from core.audio_clip import (
    DEFAULT_PAD_S,
    AudioClipError,
    clamp_pad,
    clip_filename,
    extract_wav,
    extract_wav_variants,
    infer_output_channel_mode,
    plan_clip_range,
    probe_audio_channels,
    unique_target,
)
from core.sensitive import MODE_SENSITIVE
from core.vocals_clip import (
    VocalsClipError,
    VocalsSource,
    VocalsUnavailableError,
    resolve_vocals_source,
    shift_clip_for_source,
)

from .deps import get_session, note_actor_activity, request_actor
from .payloads import _info_or_400
from .security import require_token
from .sessions import Session

log = logging.getLogger(__name__)

router = APIRouter(tags=["audio-clip"], dependencies=[Depends(require_token)])


class AudioClipRequest(BaseModel):
    """抽一条字幕的音轨片段。

    ``target_dir`` + ``filename`` 来自原生保存对话框；两者都省略时落在
    运行数据目录的 `clips/` 下（CLI / 外部 agent 的用法）。
    """

    media_id: str = ""
    start: float
    end: float
    # 前后留白（秒），默认 0.5，上限 5；边界由服务层夹到媒体范围内。
    pad: float | None = Field(default=DEFAULT_PAD_S, ge=0.0, le=5.0)
    # 原生保存对话框选定的**完整路径**（含文件名）。优先级最高。
    path: str = ""
    # 或者只给目录 + 文件名（渲染层自己拼文件名时用）。
    target_dir: str = ""
    filename: str = ""
    # 文件名里用的句号（0 基）。缺省时按起止时间在会话字幕里反查。
    cue_index: int = -1
    # 同名文件已存在时自动编号（默认 true）。用户明确要覆盖才传 false。
    overwrite: bool = False
    # 可选声道模式（auto/lr/mono/side）、兼容旧参数 split_lr 及弱人声归一化。
    channels: Literal["auto", "lr", "mono", "side"] | None = None
    split_lr: bool = False
    normalize: bool = False
    # 可选先按需 Demucs 纯人声分离再切片，以及导出格式（默认 wav 兼容桌面端原生保存框）。
    vocals: bool = False
    format: Literal["wav", "mp3"] = "wav"


def _media_for(request: Request, session: Session, media_id: str):
    """解析当前会话绑定的媒体；``media_id`` 只在调用方显式给了时才用来校验。"""
    bound = str(getattr(session, "media_id", "") or "")
    target = media_id or bound
    if not target:
        raise HTTPException(status_code=409, detail="还没有导入媒体，无法导出音频片段")
    info = _info_or_400(request, target)
    try:
        path = Path(str(info.path))
    except OSError:
        path = Path()
    if not path.is_file():
        raise HTTPException(status_code=404, detail=f"媒体文件已经不在了：{info.path}")
    return info


def _cue_index_for(session: Session, start: float, end: float) -> int:
    """按起止时间反查句号（容差 1 毫秒），找不到返回 -1。"""
    for index, cue in enumerate(session.review_cues):
        if abs(cue.start - float(start)) <= 1e-3 and abs(cue.end - float(end)) <= 1e-3:
            return index
    return -1


@router.post("/api/audio-clip/plan")
def plan_audio_clip(
    payload: AudioClipRequest,
    request: Request,
    session: Session = Depends(get_session),
) -> dict:
    """只算不抽：把夹好的范围、建议文件名、是否有音轨告诉渲染层。

    渲染层用它给原生保存对话框填默认文件名与默认目录，用户改完再调 ``POST /api/audio-clip``。
    """
    info = _media_for(request, session, payload.media_id)
    try:
        clip = plan_clip_range(payload.start, payload.end, info.duration, pad=payload.pad)
    except AudioClipError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    index = payload.cue_index
    if index < 0:
        index = _cue_index_for(session, payload.start, payload.end)
    from core.audio_clip import probe_audio_stream

    return {
        "start": clip.start,
        "end": clip.end,
        "duration": round(clip.duration, 3),
        "pad": clip.pad,
        "media_duration": round(float(info.duration or 0.0), 3),
        "has_audio": probe_audio_stream(info.path),
        "filename": clip_filename(info.name or Path(str(info.path)).stem, max(0, index), clip.start, clip.end),
        "index": index,
    }


@router.post("/api/audio-clip")
def export_audio_clip(
    payload: AudioClipRequest,
    request: Request,
    session: Session = Depends(get_session),
) -> dict:
    """抽一条字幕的无损 PCM WAV 片段并落盘。"""
    if request_actor(request) == "cli" and getattr(session, "mode", "standard") == MODE_SENSITIVE:
        raise HTTPException(status_code=403, detail="敏感模式下禁止通过 CLI 导出音频片段")
    explicit = str(payload.path or "").strip()
    if explicit:
        if not Path(explicit).expanduser().is_absolute():
            raise HTTPException(status_code=422, detail="保存路径必须是绝对路径")
    else:
        directory = str(payload.target_dir or "").strip()
        if directory and not Path(directory).expanduser().is_absolute():
            raise HTTPException(status_code=422, detail="保存目录必须是绝对路径")
    info = _media_for(request, session, payload.media_id)
    try:
        clip = plan_clip_range(payload.start, payload.end, info.duration, pad=payload.pad)
    except AudioClipError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc

    index = payload.cue_index
    if index < 0:
        index = _cue_index_for(session, payload.start, payload.end)

    fmt = str(payload.format or "wav").strip().lower()
    ext = ".mp3" if fmt == "mp3" else ".wav"

    explicit = str(payload.path or "").strip()
    if explicit:
        requested = Path(explicit).expanduser()
        if requested.suffix.lower() != ext:
            requested = requested.with_suffix(ext)
    else:
        directory = str(payload.target_dir or "").strip()
        if not directory:
            # 没给保存位置（CLI / 外部 agent）：落在运行数据目录的 clips/ 下，
            # 仍然是用户看得见、找得到的路径，不写隐藏缓存。
            directory = str(Path(request.app.state.config.output_dir) / "clips")
        name = str(payload.filename or "").strip()
        if not name:
            name = clip_filename(
                info.name or Path(str(info.path)).stem,
                max(0, index),
                clip.start,
                clip.end,
                suffix=ext,
            )
            if payload.vocals:
                name = f"{Path(name).stem}_vocals{ext}"
        elif not name.lower().endswith(ext):
            name = f"{name}{ext}"
        requested = Path(directory).expanduser() / Path(name).name

    v_src: VocalsSource | None = None
    extract_src: str | Path = info.path
    extract_clip = clip
    if payload.vocals:
        try:
            v_src = resolve_vocals_source(info.path, info.duration, clip.start, clip.end)
            extract_src = v_src.path
            extract_clip = shift_clip_for_source(clip, v_src)
        except VocalsUnavailableError as exc:
            raise HTTPException(status_code=503, detail=str(exc)) from exc
        except VocalsClipError as exc:
            raise HTTPException(status_code=422, detail=str(exc)) from exc

    use_variants = bool(payload.channels is not None or payload.split_lr or payload.normalize or fmt == "mp3")
    orig_channels = (
        probe_audio_channels(info.path)
        if (v_src is not None and (payload.channels is not None or payload.split_lr))
        else 0
    )
    extra_kw = {"source_channels": orig_channels} if orig_channels > 0 else {}
    try:
        if use_variants:
            written_list = extract_wav_variants(
                extract_src,
                extract_clip,
                requested.parent,
                requested.stem,
                split_lr=payload.split_lr,
                channel_mode=payload.channels,
                normalize=payload.normalize,
                overwrite=payload.overwrite,
                audio_format=fmt,
                sample_rate=None,
                **extra_kw,
            )
            written = written_list[0]
        else:
            target = requested if payload.overwrite else unique_target(requested)
            written = extract_wav(extract_src, target, extract_clip)
            written_list = [written]
    except AudioClipError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    except OSError as exc:  # pragma: no cover - 磁盘满 / 权限在外层兜底
        log.warning("音频片段落盘失败 | %s", requested, exc_info=True)
        raise HTTPException(status_code=500, detail=f"保存音频片段失败：{exc}") from exc

    label = f"导出音频片段：第 {index + 1} 句" if index >= 0 else "导出音频片段"
    note_actor_activity(request, session, label)
    try:
        size = written.stat().st_size
    except OSError:
        size = 0
    result = {
        "path": str(written),
        "files": [str(p) for p in written_list],
        "filename": written.name,
        "size": size,
        "start": clip.start,
        "end": clip.end,
        "duration": round(clip.duration, 3),
        "pad": clamp_pad(payload.pad),
        "index": index,
        "media_name": info.name,
        "vocals": bool(payload.vocals),
        "vocals_cache_hit": bool(v_src.cache_hit) if v_src else False,
    }
    if payload.channels is not None or payload.split_lr:
        actual_mode = infer_output_channel_mode(written_list)
        result["channel_mode"] = actual_mode
        if payload.channels == "side" and actual_mode != "side":
            result["channel_fallback"] = "mono_source"
    return result
