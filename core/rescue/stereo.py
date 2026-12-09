"""急救路径的**立体声取窗**：从原始媒体按原声道抽出一小段 PCM WAV。

## 为什么必须从原始媒体取音

实测（`docs/劣质音频急救-技术规划-2026-12.md` §10.3 F14）：近处的人和远处的人
本来就被录在左右两个不同的声道里（S329 的 L/R 相关性只有 0.17），而现有管线在
`decode_wav_16k` 里用 `-ac 1` 把立体声压成单声道写进缓存——**空间线索在进缓存之前
就销毁了，且不可逆**。在 16k 单声道上再做任何局部归一化都救不回来（S329 反而更差）。

所以急救路径**完全不经过 `load_wav_mono` / 16k 缓存**：自己用 ffmpeg 从原片取
立体声窗，采样率跟随源（44.1k / 48k 都原样保留），再由 :mod:`core.rescue.variants`
决定取哪一路、要不要做局部电平归一化。

## 边界

- 不扩窗（实测证伪了扩窗的必要性，见方案 §3.1）；
- 走 `core.paths.ffmpeg_bin()` + `core.procutil.run_command()`（红线 3：禁止裸命令名、
  禁止阻塞 UI 的 subprocess）；
- 写 `*.part.wav` 再 `os.replace`，任何失败路径都删掉半成品（与 `core/audio_clip.py`
  同一套原子写语义）。
"""

from __future__ import annotations

import json
import os
from pathlib import Path

from ..paths import ffmpeg_bin, ffprobe_bin
from ..procutil import CommandCancelled, CommandTimeout, tail, run_command

# 取窗超时：只解几秒音频，正常 1–3 秒；慢盘 + 4K 源给到 120 秒。
WINDOW_TIMEOUT_S = 120.0
# 比这更短的窗口没有救的价值，也解不出可用的 WAV。
MIN_WINDOW_S = 0.05
# 源采样率的兜底值：ffprobe 拿不到时按 44.1k 解（44.1k 是最常见的 CD 采样率）。
DEFAULT_SAMPLE_RATE = 44100


class RescueAudioError(Exception):
    """可读的取音失败（服务层直接把它变成 4xx/5xx 的 detail 文案）。"""


def probe_audio_channels(media_path: str | Path, *, timeout: float = 30.0) -> int:
    """这部片的音轨有几路（ffprobe 侧，纯读）。探不到返回 0。

    急救只有「这条音轨是立体声」时才有意义：单声道源不存在「选边」，
    `variants` 会退化成只出 `M` / `M_lvl` 两条（方案 §8「单声道源」）。
    """
    path = Path(str(media_path))
    if not path.is_file():
        return 0
    try:
        proc = run_command(
            [
                ffprobe_bin(),
                "-v",
                "error",
                "-select_streams",
                "a:0",
                "-show_entries",
                "stream=channels,sample_rate",
                "-of",
                "json",
                str(path),
            ],
            timeout=timeout,
        )
    except (FileNotFoundError, OSError, CommandTimeout, CommandCancelled):
        return 0
    if proc.returncode != 0:
        return 0
    try:
        data = json.loads(proc.stdout or "{}")
    except ValueError:
        return 0
    streams = data.get("streams") or []
    if not streams:
        return 0
    try:
        return max(0, int(streams[0].get("channels") or 0))
    except (TypeError, ValueError):
        return 0


def probe_sample_rate(media_path: str | Path, *, timeout: float = 30.0) -> int:
    """音轨的源采样率；探不到时用 :data:`DEFAULT_SAMPLE_RATE`。

    保留源采样率而不是先降到 16k，是因为降采样是不可逆的：急救的整条前提就是
    「在原始信号上选对那一路」。
    """
    path = Path(str(media_path))
    if not path.is_file():
        return DEFAULT_SAMPLE_RATE
    try:
        proc = run_command(
            [
                ffprobe_bin(),
                "-v",
                "error",
                "-select_streams",
                "a:0",
                "-show_entries",
                "stream=sample_rate",
                "-of",
                "json",
                str(path),
            ],
            timeout=timeout,
        )
    except (FileNotFoundError, OSError, CommandTimeout, CommandCancelled):
        return DEFAULT_SAMPLE_RATE
    if proc.returncode != 0:
        return DEFAULT_SAMPLE_RATE
    try:
        data = json.loads(proc.stdout or "{}")
        streams = data.get("streams") or []
        rate = int(streams[0].get("sample_rate") or 0)
    except (ValueError, TypeError, IndexError, KeyError):
        return DEFAULT_SAMPLE_RATE
    # 只接受常见范围；离谱的值（0 / 1 Hz）按兜底处理，免得后面算块长除零。
    return rate if 8000 <= rate <= 384000 else DEFAULT_SAMPLE_RATE


def extract_window(
    media_path: str | Path,
    start_s: float,
    end_s: float,
    out_wav: str | Path,
    *,
    cancel_event=None,
    timeout: float = WINDOW_TIMEOUT_S,
) -> Path:
    """把 `[start_s, end_s)` 解成**立体声** PCM WAV（采样率跟随源）。

    单声道源也照常输出（ffmpeg 会补成两路相同内容），由
    :func:`core.rescue.variants.channels` 判重后只出 `M` 系候选。

    失败抛 :class:`RescueAudioError`；任何失败路径都会删掉 `*.part.wav` 半成品。
    """
    source = Path(str(media_path))
    if not source.is_file():
        raise RescueAudioError(f"找不到媒体文件：{source}")
    try:
        lo = max(0.0, float(start_s))
        hi = float(end_s)
    except (TypeError, ValueError) as exc:
        raise RescueAudioError("起止时间不是数字") from exc
    if hi != hi or lo != lo:  # NaN
        raise RescueAudioError("起止时间不是有效数字")
    if hi <= lo:
        raise RescueAudioError("选区终点必须大于起点")
    if hi - lo < MIN_WINDOW_S:
        raise RescueAudioError(f"选区太短（不足 {MIN_WINDOW_S:g} 秒），急救没有意义")

    dest = Path(str(out_wav))
    try:
        dest.parent.mkdir(parents=True, exist_ok=True)
    except OSError as exc:
        raise RescueAudioError(f"无法创建候选音频目录：{exc}") from exc

    partial = dest.with_name(f"{dest.stem}.{os.getpid()}.part{dest.suffix}")
    cmd = [
        ffmpeg_bin(),
        "-hide_banner",
        "-nostdin",
        "-loglevel",
        "error",
        "-y",
        # 放在 -i 之前 = 快速定位；这段只抽几秒，不需要精确 seek 的额外开销。
        "-ss",
        f"{lo:.3f}",
        "-to",
        f"{hi:.3f}",
        "-i",
        str(source),
        "-vn",
        "-map",
        "0:a:0",
        # 强制两路：单声道源会复制成 L=R，由 variants 判重后不出 L/R 候选。
        "-ac",
        "2",
        "-c:a",
        "pcm_s16le",
        "-f",
        "wav",
        str(partial),
    ]
    try:
        proc = run_command(cmd, timeout=timeout, cancel_event=cancel_event)
    except CommandCancelled as exc:
        _cleanup(partial)
        raise RescueAudioError("急救取音被取消") from exc
    except CommandTimeout as exc:
        _cleanup(partial)
        raise RescueAudioError(f"急救取音超时（>{timeout:.0f}s）：{tail(exc.stderr)}") from exc
    except FileNotFoundError as exc:
        _cleanup(partial)
        raise RescueAudioError(
            "找不到 ffmpeg。请安装 ffmpeg（brew install ffmpeg），"
            "或用环境变量 KIKUSUB_FFMPEG_DIR 指向它所在目录。"
        ) from exc
    except OSError as exc:
        _cleanup(partial)
        raise RescueAudioError(f"无法执行 ffmpeg：{exc}") from exc

    if proc.returncode != 0:
        _cleanup(partial)
        detail = " / ".join(
            line.strip() for line in (proc.stderr or "").strip().splitlines()[-3:] if line.strip()
        )
        raise RescueAudioError(f"急救取音失败：{detail or '未知错误'}")

    if not partial.is_file() or partial.stat().st_size <= 44:
        # 44 字节 = 空 WAV 头；比它还小说明根本没解出音频。
        _cleanup(partial)
        raise RescueAudioError("取出来的窗口是空的：这段区间可能没有声音")

    try:
        os.replace(partial, dest)
    except OSError as exc:
        _cleanup(partial)
        raise RescueAudioError(f"保存候选音频失败：{exc}") from exc
    return dest


def _cleanup(path: Path) -> None:
    try:
        if path.exists():
            path.unlink()
    except OSError:
        pass
