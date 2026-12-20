"""立体声声道分析、按需读窗与 VAD 确认人声耳路由（纯内核模块，零 UI/FastAPI 依赖）。

供 ``core.coverage``（立体声覆盖审计）与转写引擎（``qwen_ctc`` / ``transcribe``）共用。
所有外部解码统一经 ``core.paths.ffmpeg_bin()`` 与 ``core.procutil.run_command()`` 执行。
"""

from __future__ import annotations

import logging
import os
import tempfile
from pathlib import Path
from typing import Any

import numpy as np

from .paths import ffmpeg_bin
from .procutil import CommandCancelled, CommandTimeout, run_command
from .rescue.stereo import probe_audio_channels
from .rescue.variants import is_effectively_mono, peak_normalize

log = logging.getLogger(__name__)

SAMPLE_RATE = 16000
_LOUDNORM_FILTER_UNCOUPLED = "dynaudnorm=f=150:g=15:m=10.0:r=0.9:b=1:c=0,aresample=16000"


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
