"""按需纯人声听音切片解析模块（2026-12-25）。

为 Agent 听音切片链路（`export-windows` / `uncertain export-clips` / `export audio-clip`）
提供纯核心层的局部 Demucs 人声分离解析与时间轴偏移换算：

- 零框架依赖（严禁 import fastapi / server / gradio）；
- 整片缓存优先复用（0ms，免时长上限）→ 局部区间缓存复用 → 加锁按需 Demucs 局部区间分离；
- 局部 `.vocals.wav` 内部时间轴从 0.0 开始，通过 :func:`shift_clip_for_source` 精确换算，
  防止二次切片坐标漂移。
"""

from __future__ import annotations

import logging
import threading
from dataclasses import dataclass
from pathlib import Path

from . import audio_cache, separate
from .audio_clip import AudioClipError, ClipRange, MIN_CLIP_S
from .engines import ENGINES

log = logging.getLogger(__name__)

# 单次同步纯人声分离总时长硬上限（秒）；命中整片缓存时豁免。
MAX_VOCALS_SPAN_S = 120.0

_DEMUCS_LOCK = threading.Lock()


class VocalsClipError(AudioClipError):
    """按需纯人声切片解析失败基类（服务层默认映射 HTTP 422）。"""


class VocalsUnavailableError(VocalsClipError):
    """Demucs 依赖未安装或不可用（服务层映射 HTTP 503）。"""


class VocalsSpanLimitError(VocalsClipError):
    """单次同步纯人声分离总时长超出上限（服务层映射 HTTP 422）。"""


@dataclass(frozen=True)
class VocalsSource:
    """解析后的纯人声音频源及其相对原片的时间轴偏移。"""

    path: Path
    offset_s: float
    cache_hit: bool
    span_start: float
    span_end: float
    full_track_cache: bool


def _is_valid_wav(path: Path) -> bool:
    try:
        return path.exists() and path.stat().st_size > 44
    except OSError:
        return False


def _release_loaded_asr_engines() -> None:
    """尽力释放已加载的 ASR 引擎权重，避免与 Demucs 争抢 MPS 显存。"""
    try:
        from . import pipeline
    except Exception:
        return
    for spec in ENGINES:
        try:
            pipeline.release_engine(spec.key)
        except Exception:
            log.debug("释放 ASR 引擎失败（可忽略）| engine=%s", spec.key, exc_info=True)


def find_full_track_vocals_cache(
    media_path: str | Path,
    duration: float,
) -> VocalsSource | None:
    """检查整片 `[0.0, duration]` 的纯人声缓存是否已存在；命中时 0ms 直接复用。"""
    dur = float(duration or 0.0)
    if dur <= 0.0:
        return None
    full_path = audio_cache.vocals_wav_path(media_path, start=0.0, end=dur)
    if _is_valid_wav(full_path):
        return VocalsSource(
            path=full_path,
            offset_s=0.0,
            cache_hit=True,
            span_start=0.0,
            span_end=dur,
            full_track_cache=True,
        )
    return None


def resolve_vocals_source(
    media_path: str | Path,
    duration: float,
    span_start: float,
    span_end: float,
    *,
    max_span_s: float = MAX_VOCALS_SPAN_S,
    release_asr: bool = True,
) -> VocalsSource:
    """解析给定原片区间 `[span_start, span_end]` 对应的纯人声 WAV 源。

    优先级：
    1. 整片缓存 `[0.0, duration]` 命中 → 0ms 复用，不触发时长上限、不调 Demucs；
    2. 局部区间缓存 `[s0, s1]` 命中 → 0ms 复用；
    3. 按需加锁运行 Demucs 局部区间分离并原子写入缓存。
    """
    full_hit = find_full_track_vocals_cache(media_path, duration)
    if full_hit is not None:
        return full_hit

    dur = float(duration or 0.0)
    s0 = max(0.0, round(float(span_start), 3))
    s1 = round(float(span_end), 3)
    if dur > 0.0:
        s1 = min(dur, s1)
    if s1 <= s0 + MIN_CLIP_S:
        raise VocalsClipError("纯人声分离区间过短（不足 0.05 秒）")
    span = s1 - s0
    limit = float(max_span_s)
    if span > limit + 1e-6:
        raise VocalsSpanLimitError(
            f"单次同步纯人声分离区间过长（{span:.1f}s > {limit:.0f}s），"
            f"请拆小窗口或分批导出（单次 ≤ {limit:.0f}s）。"
        )

    local_path = audio_cache.vocals_wav_path(media_path, start=s0, end=s1)
    if _is_valid_wav(local_path):
        return VocalsSource(
            path=local_path,
            offset_s=s0,
            cache_hit=True,
            span_start=s0,
            span_end=s1,
            full_track_cache=False,
        )

    if not separate.available():
        raise VocalsUnavailableError(
            "人声分离依赖未安装（缺少 demucs），无法导出纯人声切片。"
        )

    with _DEMUCS_LOCK:
        # 锁内二次检查，防止并发请求穿透重复跑 Demucs。
        if _is_valid_wav(local_path):
            return VocalsSource(
                path=local_path,
                offset_s=s0,
                cache_hit=True,
                span_start=s0,
                span_end=s1,
                full_track_cache=False,
            )
        if release_asr:
            _release_loaded_asr_engines()
        try:
            out_path = audio_cache.ensure_vocals_wav(
                media_path,
                start=s0,
                end=s1,
                separator=separate.separate_to_wav,
            )
        except VocalsClipError:
            raise
        except Exception as exc:
            raise VocalsClipError(f"纯人声分离失败：{exc}") from exc

    return VocalsSource(
        path=out_path,
        offset_s=s0,
        cache_hit=False,
        span_start=s0,
        span_end=s1,
        full_track_cache=False,
    )


def shift_clip_for_source(clip: ClipRange, source: VocalsSource) -> ClipRange:
    """将原片时间轴上的 `clip` 换算到 `source.path` 的局部时间轴。"""
    shifted_start = max(0.0, round(float(clip.start) - float(source.offset_s), 3))
    shifted_end = round(float(clip.end) - float(source.offset_s), 3)
    if not source.full_track_cache:
        max_local = round(float(source.span_end) - float(source.offset_s), 3)
        shifted_end = min(shifted_end, max_local)
    if shifted_end <= shifted_start + MIN_CLIP_S:
        raise VocalsClipError(
            f"换算后的纯人声切片区间过短（{shifted_start:.3f}s - {shifted_end:.3f}s）"
        )
    return ClipRange(start=shifted_start, end=shifted_end, pad=0.0)
