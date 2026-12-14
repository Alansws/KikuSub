"""16kHz 单声道 wav 解码缓存：同一文件全链路只解码一次。

转写（可选响度归一化档位）与核对台波形共用这里产出的 wav，避免同一次使用里
ffmpeg 反复全片解码。缓存键由「绝对路径 + 体积 + mtime_ns + 响度档位 + 起止时间」
共同决定，任一变化即视为不同文件重新解码。

开关：环境变量 KIKUSUB_AUDIO_CACHE=0 完全退回「每次现解码」的旧行为。
"""

from __future__ import annotations

import hashlib
import logging
import os
import shutil
import time
import uuid
from collections import OrderedDict
from pathlib import Path
from typing import Callable

import numpy as np

from . import obs
from .paths import OUTPUT_DIR

CACHE_DIR = OUTPUT_DIR / ".cache" / "audio"

SAMPLE_RATE = 16000
# 人声分离（Demucs htdemucs）的独立缓存命名空间：和 16k 送模 wav 共用目录，
# 但键里带「vocals|模型|算法版本」，避免换引擎重转时误命中旧文件。
VOCALS_MODEL = "htdemucs"
VOCALS_VERSION = 1
ENV_FLAG = "KIKUSUB_AUDIO_CACHE"
DEFAULT_MAX_BYTES = 4 << 30  # 4GB ≈ 35 小时 16k mono s16
PRUNE_GRACE_S = 600.0

Extractor = Callable[..., None]
# 分离器签名：separator(media, out_wav, *, start, end, cancel_event, progress_cb)
VocalsSeparator = Callable[..., None]

log = logging.getLogger(__name__)


def enabled() -> bool:
    raw = os.environ.get(ENV_FLAG, "1").strip().lower()
    return raw not in {"0", "false", "no", "off"}


def _fmt_bound(value: float | None) -> str:
    return "" if value is None else f"{float(value):.3f}"


def cache_key(
    media: str | Path,
    *,
    loudnorm: bool,
    start: float | None = None,
    end: float | None = None,
) -> str:
    path = Path(media).expanduser().resolve()
    try:
        stat = path.stat()
        size, mtime_ns = stat.st_size, stat.st_mtime_ns
    except OSError:
        size, mtime_ns = 0, 0
    raw = f"{path.as_posix()}|{size}|{mtime_ns}|{int(bool(loudnorm))}|{_fmt_bound(start)}|{_fmt_bound(end)}"
    return hashlib.sha1(raw.encode("utf-8")).hexdigest()[:16]


def wav_path(
    media: str | Path,
    *,
    loudnorm: bool,
    start: float | None = None,
    end: float | None = None,
) -> Path:
    key = cache_key(media, loudnorm=loudnorm, start=start, end=end)
    return CACHE_DIR / f"{key}.wav"


def _default_extractor() -> Extractor:
    from .transcribe import decode_wav_16k

    return decode_wav_16k


def ensure_wav(
    media: str | Path,
    *,
    loudnorm: bool,
    start: float | None = None,
    end: float | None = None,
    extractor: Extractor | None = None,
    cancel_event=None,
) -> Path:
    """返回可用的 16k mono wav 路径；未命中时解码并原子落盘。"""
    target = wav_path(media, loudnorm=loudnorm, start=start, end=end)
    if target.exists() and target.stat().st_size > 44:
        obs.emit("audio.decode", ok=True, duration_ms=0, cache="hit", loudnorm=loudnorm)
        return target

    media_path = Path(media).expanduser()
    if not media_path.exists():
        raise FileNotFoundError(f"媒体文件不存在: {media_path}")

    CACHE_DIR.mkdir(parents=True, exist_ok=True)
    # 必须保留 .wav 扩展名，否则 ffmpeg 无法推断输出容器格式
    # PID 不足以区分同进程内的并发请求（两个标签页/核对台与转写同时命中同一键），
    # 追加随机后缀，避免两个 ffmpeg 同时写同一个 partial。
    partial = target.with_name(
        f"{target.stem}.{os.getpid()}.{uuid.uuid4().hex[:8]}.part.wav"
    )
    decode = extractor or _default_extractor()
    with obs.stage(
        "audio.decode",
        cache="miss",
        loudnorm=loudnorm,
        window=start is not None or end is not None,
    ):
        try:
            decode(
                media_path,
                partial,
                enable_loudnorm=loudnorm,
                start_time_s=start,
                end_time_s=end,
                cancel_event=cancel_event,
            )
            if not partial.exists() or partial.stat().st_size <= 44:
                raise RuntimeError(f"解码产出为空: {partial.name}")
            try:
                os.replace(partial, target)
            except OSError:
                # 少数受限文件系统禁止 rename，退回「复制 + 清理」保证缓存可用
                shutil.copyfile(partial, target)
                try:
                    partial.unlink()
                except OSError:
                    pass
        finally:
            if partial.exists():
                try:
                    partial.unlink()
                except OSError:
                    pass

    try:
        prune()
    except Exception as exc:  # noqa: BLE001 - 缓存清理失败不能挡住解码结果
        # 这里必须记一条：prune 一直失败意味着缓存只增不减，最终会把磁盘写满，
        # 而用户只会看到「导出失败」，看不到真正的起点。
        log.warning("音频缓存清理失败 | %s", exc)
    return target


def vocals_cache_key(
    media: str | Path,
    *,
    start: float,
    end: float,
    model: str = VOCALS_MODEL,
    version: int = VOCALS_VERSION,
) -> str:
    """人声分离缓存键：源文件指纹 + 区间 + 模型/算法版本。

    同一段音频换第二个引擎重转时，只要源文件与区间没变就命中同一份 vocals，
    不会再跑一次 Demucs。
    """
    path = Path(media).expanduser().resolve()
    try:
        stat = path.stat()
        size, mtime_ns = stat.st_size, stat.st_mtime_ns
    except OSError:
        size, mtime_ns = 0, 0
    raw = (
        f"{path.as_posix()}|{size}|{mtime_ns}|{_fmt_bound(start)}|{_fmt_bound(end)}"
        f"|vocals|{model}|v{int(version)}"
    )
    return hashlib.sha1(raw.encode("utf-8")).hexdigest()[:16]


def vocals_wav_path(
    media: str | Path,
    *,
    start: float,
    end: float,
    model: str = VOCALS_MODEL,
    version: int = VOCALS_VERSION,
) -> Path:
    key = vocals_cache_key(media, start=start, end=end, model=model, version=version)
    return CACHE_DIR / f"{key}.vocals.wav"


def ensure_vocals_wav(
    media: str | Path,
    *,
    start: float,
    end: float,
    separator: VocalsSeparator,
    model: str = VOCALS_MODEL,
    version: int = VOCALS_VERSION,
    cancel_event=None,
    progress_cb=None,
) -> Path:
    """返回区间内的人声 wav；未命中时调用 ``separator`` 分离并原子落盘。

    与 :func:`ensure_wav` 同一套缓存/原子写语义，只是产物是 44.1k 立体声
    （Demucs htdemucs 的原生采样率），供送模前再降采样。人声分离是重计算，
    这份缓存**不随** ``KIKUSUB_AUDIO_CACHE=0`` 关闭（否则换引擎重转会重跑 Demucs）。
    """
    if float(end) <= float(start):
        raise ValueError("人声分离区间的结束必须大于开始")

    target = vocals_wav_path(
        media, start=start, end=end, model=model, version=version
    )
    if target.exists() and target.stat().st_size > 44:
        log.info("人声分离命中缓存 | %s", target.name)
        obs.emit("audio.vocals", ok=True, duration_ms=0, cache="hit", model=model)
        if progress_cb:
            progress_cb(1.0, "已复用缓存的人声分离结果")
        return target

    media_path = Path(media).expanduser()
    if not media_path.exists():
        raise FileNotFoundError(f"媒体文件不存在: {media_path}")

    CACHE_DIR.mkdir(parents=True, exist_ok=True)
    # 保留 .wav 扩展名：ffmpeg/soundfile 都靠它推断容器格式。
    partial = target.with_name(
        f"{target.stem}.{os.getpid()}.{uuid.uuid4().hex[:8]}.part.wav"
    )
    with obs.stage("audio.vocals", cache="miss", model=model, span_s=round(float(end) - float(start), 1)):
        try:
            separator(
                media_path,
                partial,
                start=float(start),
                end=float(end),
                cancel_event=cancel_event,
                progress_cb=progress_cb,
            )
            if not partial.exists() or partial.stat().st_size <= 44:
                raise RuntimeError(f"人声分离产出为空: {partial.name}")
            try:
                os.replace(partial, target)
            except OSError:
                shutil.copyfile(partial, target)
                try:
                    partial.unlink()
                except OSError:
                    pass
        finally:
            if partial.exists():
                try:
                    partial.unlink()
                except OSError:
                    pass

    try:
        prune()
    except Exception as exc:  # noqa: BLE001 - 缓存清理失败不能挡住分离结果
        log.warning("音频缓存清理失败 | %s", exc)
    return target


def peaks(wav_path: Path, bins: int) -> tuple[float, list[float]]:
    """从 16k wav 计算归一化波形包络：按 bins 等分，每段取 max|abs| 后除以全局峰值。

    与旧的 1kHz 直读实现同构，只是换成缓存里的 16k 原始样本，因此更锐利且结果稳定。
    """
    import soundfile as sf

    info = sf.info(str(wav_path))
    sr = int(info.samplerate) or SAMPLE_RATE
    frames = int(info.frames)
    duration = frames / sr if sr else 0.0
    if frames <= 0:
        return duration, []

    if bins is None or bins <= 0:
        bins = int(duration * 4) if duration > 0 else 3200
        bins = max(2400, min(8000, bins))
    bins = max(1, min(int(bins), frames))

    data, _ = sf.read(str(wav_path), dtype="float32", always_2d=True)
    if data.size == 0:
        return duration, []
    mono = data.mean(axis=1) if data.shape[1] > 1 else data[:, 0]

    edges = np.linspace(0, mono.size, bins + 1, dtype=int)
    values = [
        float(np.abs(mono[edges[i] : edges[i + 1]]).max()) if edges[i] < edges[i + 1] else 0.0
        for i in range(bins)
    ]
    maximum = max(values, default=0.0)
    norm = [round(min(1.0, v / maximum), 2) if maximum else 0.0 for v in values]
    return duration, norm


# 窗口峰值要按「全局峰值」归一化，否则放大到安静段时底噪会被拉到满格，
# 用户就没法靠肉眼判断哪里真的有声音。整片扫一遍的绝对值缓存一次即可。
#
# 2026-12-12（内存生命周期 Phase 1）：从无界 dict 改成容量上限 64 的 LRU。
# 单条只有 `(mtime_ns, peak)` 十几字节，但长会话里每换一次片/每重导一次代理就
# 新增一个 key，永不淘汰；用户连续处理几十部影片后这张表只增不减。
# 64 条足够覆盖「最近几部影片 + 代理重生成」的命中场景。
_PEAK_CACHE: "OrderedDict[str, tuple[int, float]]" = OrderedDict()
_PEAK_CACHE_LIMIT = 64


def _peak_cache_put(key: str, value: tuple[int, float]) -> None:
    _PEAK_CACHE[key] = value
    _PEAK_CACHE.move_to_end(key)
    while len(_PEAK_CACHE) > _PEAK_CACHE_LIMIT:
        _PEAK_CACHE.popitem(last=False)


def _peak_cache_get(key: str) -> tuple[int, float] | None:
    hit = _PEAK_CACHE.get(key)
    if hit is None:
        return None
    _PEAK_CACHE.move_to_end(key)
    return hit


def absolute_peak(wav_path: Path) -> float:
    """整片 |样本| 峰值（未归一化）。按 mtime_ns 缓存，一次使用只扫一遍。"""
    import soundfile as sf

    key = str(wav_path)
    try:
        mtime_ns = wav_path.stat().st_mtime_ns
    except OSError:
        return 0.0
    hit = _peak_cache_get(key)
    if hit is not None and hit[0] == mtime_ns:
        return hit[1]

    data, _ = sf.read(str(wav_path), dtype="float32", always_2d=True)
    if data.size == 0:
        peak = 0.0
    else:
        mono = data.mean(axis=1) if data.shape[1] > 1 else data[:, 0]
        peak = float(np.abs(mono).max())
    _peak_cache_put(key, (mtime_ns, peak))
    return peak


def peaks_window(
    wav_path: Path,
    start_s: float,
    end_s: float,
    bins: int,
) -> tuple[float, list[float]]:
    """只读取 `[start_s, end_s)` 这一段样本，产出该窗口的归一化包络。

    核对台放大到几秒区间时仍然要有足够锐利的波形：一次只 seek + read 窗口内的
    样本（几秒 ≈ 十万级），比整片重算快三个数量级。

    归一化仍用**整片峰值**，这样缩放/平移时幅度是对得上的，不会「越放大越响」。
    """
    import soundfile as sf

    info = sf.info(str(wav_path))
    sr = int(info.samplerate) or SAMPLE_RATE
    frames = int(info.frames)
    duration = frames / sr if sr else 0.0
    bins = max(8, min(int(bins), 20_000))

    a = max(0.0, min(float(start_s), duration))
    b = max(a, min(float(end_s), duration))
    first = int(round(a * sr))
    last = int(round(b * sr))
    count = max(0, min(last, frames) - first)
    if count <= 0:
        return duration, [0.0] * bins

    data, _ = sf.read(
        str(wav_path), start=first, frames=count, dtype="float32", always_2d=True
    )
    if data.size == 0:
        return duration, [0.0] * bins
    mono = data.mean(axis=1) if data.shape[1] > 1 else data[:, 0]

    edges = np.linspace(0, mono.size, bins + 1, dtype=int)
    values = [
        float(np.abs(mono[edges[i] : edges[i + 1]]).max()) if edges[i] < edges[i + 1] else 0.0
        for i in range(bins)
    ]
    peak = absolute_peak(wav_path) or (max(values, default=0.0))
    if peak <= 0:
        return duration, [0.0] * bins
    return duration, [round(min(1.0, v / peak), 3) for v in values]


def prune(
    max_bytes: int = DEFAULT_MAX_BYTES,
    *,
    cache_dir: Path | None = None,
    grace_s: float = PRUNE_GRACE_S,
) -> tuple[int, int]:
    """按 mtime 淘汰旧 wav；最近 ``grace_s`` 内被访问/修改的文件一律跳过。

    返回 ``(删除个数, 释放字节)``。

    **``cache_dir`` / ``grace_s`` 是可选的**（2026-12-12 · C5）：默认参数与旧行为完全一致，
    后台自动维护照旧；但设置页的「清理」必须显式传 ``cache_dir=output_dir/.cache/audio``
    与 ``grace_s=0``——模块全局 ``CACHE_DIR`` 指向的是**开发者本机真实目录**，
    裸调 ``prune(0)`` 会把用户/开发者的 3.4 GB 缓存连同正在用的文件一起清空，
    跑单测时更会误删真实数据。
    """
    target = Path(cache_dir) if cache_dir is not None else CACHE_DIR
    if not target.exists():
        return (0, 0)

    now = time.time()
    entries: list[tuple[float, int, Path]] = []
    total = 0
    for path in target.glob("*.wav*"):
        # `.part` 是正在写的临时文件：删了会让录制/解码直接失败。
        if ".part" in path.name:
            continue
        try:
            stat = path.stat()
        except OSError:
            continue
        total += stat.st_size
        entries.append((stat.st_mtime, stat.st_size, path))

    if total <= max_bytes:
        return (0, 0)

    removed = 0
    freed = 0
    entries.sort(key=lambda item: item[0])
    for mtime, size, path in entries:
        if total <= max_bytes:
            break
        try:
            last_seen = max(mtime, path.stat().st_atime)
        except OSError:
            continue
        if now - last_seen < grace_s:
            continue
        try:
            path.unlink()
        except OSError:
            continue
        total -= size
        removed += 1
        freed += size
    return (removed, freed)
