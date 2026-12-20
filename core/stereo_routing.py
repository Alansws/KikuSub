"""立体声声道分析、按需读窗与 VAD 确认人声耳路由（纯内核模块，零 UI/FastAPI 依赖）。

供 ``core.coverage``（立体声覆盖审计）与转写引擎（``qwen_ctc`` / ``transcribe``）共用。
所有外部解码统一经 ``core.paths.ffmpeg_bin()`` 与 ``core.procutil.run_command()`` 执行。
"""

from __future__ import annotations

import json
import logging
import os
import tempfile
from pathlib import Path
from typing import Any

import numpy as np

from .paths import ffmpeg_bin, ffprobe_bin
from .procutil import CommandCancelled, CommandTimeout, run_command
from .rescue.stereo import probe_audio_channels
from .rescue.variants import is_effectively_mono, peak_normalize

log = logging.getLogger(__name__)

SAMPLE_RATE = 16000
_LOUDNORM_FILTER_UNCOUPLED = "dynaudnorm=f=150:g=15:m=10.0:r=0.9:b=1:c=0,aresample=16000"
_FAST_PAN_DB = 6.0
_FAST_CORR = 0.35
_VAD_DIFF_MARGIN = 0.12
_VAD_EAR_MAX_MIN = 0.50
_DUAL_SPEAKER_MEAN_MIN = 0.25
_VAD_REL_MAX_MIN = 0.75
_VAD_REL_MEAN_MIN = 0.04
_VAD_REL_MEAN_RATIO = 2.0
_VAD_REL_MEAN_DELTA = 0.03
_VAD_REL_MAX_DELTA = 0.15


def rms_dbfs(samples: np.ndarray) -> float:
    """计算采样数组的 RMS dBFS（静音返回 -96.0）。"""
    arr = np.asarray(samples, dtype=np.float64)
    if arr.size == 0:
        return -96.0
    rms = float(np.sqrt(np.mean(np.square(arr))))
    if rms <= 0.0:
        return -96.0
    return max(-96.0, 20.0 * float(np.log10(rms)))


def channel_pan_and_corr(left: np.ndarray, right: np.ndarray) -> tuple[float, float]:
    """返回左右声道的 ``(pan_db, corr)``。

    - ``pan_db = L_dbfs - R_dbfs``：正值表示左耳更响，负值表示右耳更响；
    - ``corr``：零均值归一化皮尔逊相关系数 ``[-1.0, 1.0]``。任意一路静音/常量时返回 0.0。
    """
    l_arr = np.asarray(left, dtype=np.float64)
    r_arr = np.asarray(right, dtype=np.float64)
    n = min(l_arr.size, r_arr.size)
    if n == 0:
        return 0.0, 1.0
    l_arr = l_arr[:n]
    r_arr = r_arr[:n]
    pan_db = rms_dbfs(l_arr) - rms_dbfs(r_arr)

    l_zero = l_arr - float(np.mean(l_arr))
    r_zero = r_arr - float(np.mean(r_arr))
    l_norm = float(np.sqrt(np.sum(l_zero * l_zero)))
    r_norm = float(np.sqrt(np.sum(r_zero * r_zero)))
    if l_norm < 1e-12 or r_norm < 1e-12:
        corr = 0.0
    else:
        corr = float(np.sum(l_zero * r_zero) / (l_norm * r_norm))
        corr = max(-1.0, min(1.0, corr))
    return pan_db, corr


def read_stereo_16k_window(
    media_path: str | Path,
    start: float,
    end: float,
    *,
    target_rate: int = SAMPLE_RATE,
    cancel_event=None,
    timeout: float = 60.0,
) -> np.ndarray | None:
    """从原始媒体按 ``[start, end]`` 秒读取 16kHz 立体声 float32 数组 ``(frames, 2)``。

    若文件不存在、非立体声、解码失败或窗长无效，返回 ``None``（调用方回退单声道）。
    """
    import soundfile as sf

    path = Path(str(media_path))
    if not path.is_file():
        return None
    lo = max(0.0, float(start))
    hi = float(end)
    if hi <= lo + 0.05:
        return None
    dur = hi - lo

    tmp_fd, tmp_name = tempfile.mkstemp(prefix="kikusub-cov-st-", suffix=".wav")
    os.close(tmp_fd)
    tmp_path = Path(tmp_name)
    try:
        cmd = [
            ffmpeg_bin(),
            "-hide_banner",
            "-nostdin",
            "-loglevel",
            "error",
            "-y",
            "-ss",
            f"{lo:.3f}",
            "-t",
            f"{dur:.3f}",
            "-i",
            str(path),
            "-vn",
            "-map",
            "0:a:0",
            "-ac",
            "2",
            "-ar",
            str(int(target_rate)),
            "-c:a",
            "pcm_s16le",
            "-f",
            "wav",
            str(tmp_path),
        ]
        proc = run_command(cmd, timeout=timeout, cancel_event=cancel_event)
        if proc.returncode != 0 or not tmp_path.is_file() or tmp_path.stat().st_size == 0:
            return None
        data, _sr = sf.read(str(tmp_path), dtype="float32", always_2d=True)
        if data.ndim != 2 or data.shape[0] == 0 or data.shape[1] < 2:
            return None
        return np.ascontiguousarray(data[:, :2], dtype=np.float32)
    except (OSError, FileNotFoundError, CommandTimeout, CommandCancelled, RuntimeError):
        log.debug("立体声取窗失败：%s [%.2f, %.2f]", path.name, lo, hi, exc_info=True)
        return None
    finally:
        try:
            tmp_path.unlink(missing_ok=True)
        except OSError:
            pass


def _probe_duration_s(media_path: Path, *, timeout: float = 20.0) -> float:
    try:
        proc = run_command(
            [
                ffprobe_bin(),
                "-v",
                "error",
                "-show_entries",
                "format=duration",
                "-of",
                "json",
                str(media_path),
            ],
            timeout=timeout,
        )
        if proc.returncode != 0:
            return 0.0
        data = json.loads(proc.stdout or "{}")
        return max(0.0, float((data.get("format") or {}).get("duration") or 0.0))
    except (OSError, ValueError, TypeError, CommandTimeout, CommandCancelled):
        return 0.0


def _is_dual_mono_source(
    media_path: Path,
    *,
    start_time_s: float | None = None,
    end_time_s: float | None = None,
    cancel_event=None,
) -> bool:
    """在目标区间 15%/50%/85% 处各抽 2.5s 短窗，若全部为 L==R 则判定为伪立体声。"""
    lo = max(0.0, float(start_time_s or 0.0))
    hi = float(end_time_s) if end_time_s is not None else _probe_duration_s(media_path)
    if hi <= lo + 0.5:
        win = read_stereo_16k_window(media_path, lo, lo + 2.5, cancel_event=cancel_event, timeout=20.0)
        return win is not None and is_effectively_mono(win)
    span = hi - lo
    sampled = 0
    for ratio in (0.15, 0.50, 0.85):
        s = lo + span * ratio
        e = min(hi, s + 2.5)
        if e - s < 0.2:
            continue
        win = read_stereo_16k_window(media_path, s, e, cancel_event=cancel_event, timeout=20.0)
        if win is None or win.shape[0] == 0:
            continue
        sampled += 1
        if not is_effectively_mono(win):
            return False
    return sampled > 0


class StereoTrackReader:
    """16kHz 立体声临时 WAV 的按需随机读取句柄（支持 no-op 与自动清理）。"""

    def __init__(self, wav_path: Path | None = None, *, handle: Any = None, enable_loudnorm: bool = True) -> None:
        self._wav_path = wav_path
        self._handle = handle
        self._enable_loudnorm = bool(enable_loudnorm)
        self._frames = 0
        if self._handle is None and self._wav_path is not None:
            try:
                import soundfile as sf

                self._handle = sf.SoundFile(str(self._wav_path))
                self._frames = int(self._handle.frames)
            except Exception:
                log.debug("打开立体声临时文件失败：%s", self._wav_path, exc_info=True)
                self.close()
        elif self._handle is not None:
            self._frames = int(getattr(self._handle, "frames", 0))

    @property
    def active(self) -> bool:
        return self._handle is not None and self._frames > 0

    def read_slice(self, start: int, end: int) -> np.ndarray | None:
        if not self.active:
            return None
        lo = max(0, min(int(start), self._frames))
        hi = max(lo, min(int(end), self._frames))
        if hi <= lo:
            return None
        try:
            self._handle.seek(lo)
            data = self._handle.read(hi - lo, dtype="float32", always_2d=True)
            if data.ndim != 2 or data.shape[0] == 0 or data.shape[1] < 2:
                return None
            return np.ascontiguousarray(data[:, :2], dtype=np.float32)
        except Exception:
            log.debug("读取立体声切片失败：[%d, %d]", lo, hi, exc_info=True)
            return None

    def close(self) -> None:
        handle = self._handle
        self._handle = None
        if handle is not None:
            try:
                handle.close()
            except Exception:
                pass
        if self._wav_path is not None:
            try:
                self._wav_path.unlink(missing_ok=True)
            except OSError:
                pass
            self._wav_path = None

    def __enter__(self) -> "StereoTrackReader":
        return self

    def __exit__(self, exc_type, exc, tb) -> None:
        self.close()


def open_stereo_reader(
    media_path: str | Path | None,
    *,
    enabled: bool = True,
    enable_loudnorm: bool = True,
    start_time_s: float | None = None,
    end_time_s: float | None = None,
    cancel_event=None,
    timeout: float = 300.0,
) -> StereoTrackReader:
    """按需打开 16kHz 立体声读取句柄；禁用/单声道/双单声道时返回轻量 no-op。"""
    if not enabled or media_path is None:
        return StereoTrackReader(None, enable_loudnorm=enable_loudnorm)
    path = Path(str(media_path))
    if not path.is_file():
        return StereoTrackReader(None, enable_loudnorm=enable_loudnorm)
    if probe_audio_channels(path) < 2:
        return StereoTrackReader(None, enable_loudnorm=enable_loudnorm)
    if _is_dual_mono_source(
        path, start_time_s=start_time_s, end_time_s=end_time_s, cancel_event=cancel_event
    ):
        return StereoTrackReader(None, enable_loudnorm=enable_loudnorm)

    tmp_fd, tmp_name = tempfile.mkstemp(prefix="kikusub-stereo-16k-", suffix=".wav")
    os.close(tmp_fd)
    tmp_path = Path(tmp_name)
    cmd = [
        ffmpeg_bin(),
        "-hide_banner",
        "-nostdin",
        "-loglevel",
        "error",
        "-y",
    ]
    if start_time_s is not None and float(start_time_s) > 0:
        cmd.extend(["-ss", f"{float(start_time_s):.3f}"])
    cmd.extend(["-i", str(path)])
    if end_time_s is not None:
        lo = max(0.0, float(start_time_s or 0.0))
        dur = float(end_time_s) - lo
        if dur > 0:
            cmd.extend(["-t", f"{dur:.3f}"])
    cmd.extend(["-vn", "-map", "0:a:0", "-ac", "2"])
    if enable_loudnorm:
        cmd.extend(["-af", _LOUDNORM_FILTER_UNCOUPLED])
    else:
        cmd.extend(["-ar", str(SAMPLE_RATE)])
    cmd.extend(["-c:a", "pcm_s16le", "-f", "wav", str(tmp_path)])
    try:
        proc = run_command(cmd, timeout=timeout, cancel_event=cancel_event)
        if proc.returncode != 0 or not tmp_path.is_file() or tmp_path.stat().st_size == 0:
            tmp_path.unlink(missing_ok=True)
            return StereoTrackReader(None, enable_loudnorm=enable_loudnorm)
        return StereoTrackReader(tmp_path, enable_loudnorm=enable_loudnorm)
    except (OSError, FileNotFoundError, CommandTimeout, CommandCancelled):
        log.debug("立体声整轨解码失败，回退单声道：%s", path.name, exc_info=True)
        try:
            tmp_path.unlink(missing_ok=True)
        except OSError:
            pass
        return StereoTrackReader(None, enable_loudnorm=enable_loudnorm)


def _record_routed(stats: dict | None, ear: str) -> None:
    if stats is None:
        return
    bucket = stats.get("stereo_routed_segments")
    if not isinstance(bucket, dict):
        bucket = {"L": 0, "R": 0, "total": 0}
        stats["stereo_routed_segments"] = bucket
    bucket[ear] = int(bucket.get(ear, 0)) + 1
    bucket["total"] = int(bucket.get("total", 0)) + 1


def route_segment_audio(
    mono_chunk: np.ndarray,
    stereo_reader: StereoTrackReader | None,
    start: int,
    end: int,
    vad_model,
    stats: dict | None = None,
    *,
    sample_rate: int = SAMPLE_RATE,
    enable_loudnorm: bool = True,
) -> np.ndarray:
    """对存在明显声道偏移或低相关的语音段，经 Silero VAD 确认人声耳后路由到单耳。

    普通居中立体声（``|pan_db| < 6.0`` 且 ``corr >= 0.35``）直接零开销返回 ``mono_chunk``。
    双耳均有明显人声时保留原混音，避免丢掉另一位说话人。
    """
    if stereo_reader is None or not stereo_reader.active or vad_model is None or mono_chunk.size == 0:
        return mono_chunk
    st_slice = stereo_reader.read_slice(start, end)
    if st_slice is None or st_slice.shape[0] == 0 or st_slice.shape[1] < 2:
        return mono_chunk
    left = st_slice[:, 0]
    right = st_slice[:, 1]
    pan_db, corr = channel_pan_and_corr(left, right)
    if abs(pan_db) < _FAST_PAN_DB and corr >= _FAST_CORR:
        return mono_chunk

    from .coverage import _score_with_vad

    vad_l_mean, vad_l_max = _score_with_vad(left, vad_model, sample_rate)
    vad_r_mean, vad_r_max = _score_with_vad(right, vad_model, sample_rate)

    if (
        vad_l_mean >= _DUAL_SPEAKER_MEAN_MIN
        and vad_r_mean >= _DUAL_SPEAKER_MEAN_MIN
        and abs(vad_l_mean - vad_r_mean) < _VAD_DIFF_MARGIN
    ):
        return mono_chunk

    chosen: str | None = None
    if vad_l_mean >= vad_r_mean + _VAD_DIFF_MARGIN and vad_l_max >= _VAD_EAR_MAX_MIN:
        chosen = "L"
    elif vad_r_mean >= vad_l_mean + _VAD_DIFF_MARGIN and vad_r_max >= _VAD_EAR_MAX_MIN:
        chosen = "R"
    elif (
        vad_l_max >= _VAD_REL_MAX_MIN
        and vad_l_mean >= _VAD_REL_MEAN_MIN
        and vad_l_mean >= max(vad_r_mean * _VAD_REL_MEAN_RATIO, vad_r_mean + _VAD_REL_MEAN_DELTA)
        and vad_l_max >= vad_r_max + _VAD_REL_MAX_DELTA
    ):
        chosen = "L"
    elif (
        vad_r_max >= _VAD_REL_MAX_MIN
        and vad_r_mean >= _VAD_REL_MEAN_MIN
        and vad_r_mean >= max(vad_l_mean * _VAD_REL_MEAN_RATIO, vad_l_mean + _VAD_REL_MEAN_DELTA)
        and vad_r_max >= vad_l_max + _VAD_REL_MAX_DELTA
    ):
        chosen = "R"

    if chosen is None:
        return mono_chunk
    out = np.ascontiguousarray(left if chosen == "L" else right, dtype=np.float32)
    if not enable_loudnorm:
        out = peak_normalize(out)
    _record_routed(stats, chosen)
    return out
