"""从原片音轨抽出一小段 PCM WAV（核对台「导出音频片段」，2026-12-08）。

## 为什么单独成模块

用户标了一条疑难句（人工「待回听 / 低把握」）之后，需要把**这一句**的音频交给
音频编辑器、语音模型或人耳复核。整个片子太长，网页里的 Range 播放也变不成本地
文件。所以这里只做一件事：给定媒体路径与 ``[start, end]``，用 ffmpeg 抽一段
**无损 PCM WAV**（保留源采样率与声道数），文件落在调用方指定的位置。

它不负责命名冲突、不负责弹保存框、也不负责提示——那些在服务层与渲染层。
这样纯参数计算（夹边界、校验、默认留白）可以被单测直接覆盖。

## 边界约束（都来自方案文档 §3.C / §4）

- ``0 ≤ start < end ≤ media.duration``，前后留白之后**再夹一次**；
- 片段短于最小输出时长（默认 0.05s）直接报可读错误，不生成半秒的空文件；
- 没有音轨时报可读错误，不是让 ffmpeg 输出一个 0 字节文件；
- 临时文件 ``*.part.wav`` 写完再原子 rename，失败时删掉半成品；
- 目标文件同名时**自动编号**，绝不覆盖用户已有的文件（与成片导出一套约定）。

ffmpeg / ffprobe 一律走 :func:`core.paths.ffmpeg_bin` 与
:func:`core.procutil.run_command`（红线：禁止裸命令名与阻塞 UI 的 subprocess）。
"""

from __future__ import annotations

import json
import math
import os
import re
import tempfile
import wave
from dataclasses import dataclass
from pathlib import Path
from typing import Sequence

import numpy as np

from .paths import ffmpeg_bin, ffprobe_bin
from .procutil import CommandCancelled, CommandTimeout, run_command
from .rescue.stereo import probe_audio_channels

# 默认前后各留 0.5 秒：字幕的起止通常贴着人声，直接切会削掉起音与尾音。
DEFAULT_PAD_S = 0.5
# 用户可以调到 0（只要干净的一句）到 5 秒（留足上下文）。
MAX_PAD_S = 5.0
# 比这更短的片段没有复核价值，反而会生成一堆 0 字节噪声文件。
MIN_CLIP_S = 0.05
# 单次抽取的上限：一条字幕不该是十分钟。防止误传整片时间码把磁盘写满。
MAX_CLIP_S = 1800.0
# 抽取超时：只解一段音频，正常在 1–3 秒内完成；慢盘 + 4K 源给到 120 秒。
CLIP_TIMEOUT_S = 120.0
# 支持的切片导出格式（wav = 无损 PCM；mp3 = 面向 Agent 听音的高压缩单声道 MP3）。
AUDIO_FORMATS = ("wav", "mp3")
# 支持的声道导出模式（auto=智能判偏耳，mono=混单声道，lr=拆左右，side=L-R 消中央声道）。
CHANNEL_MODES = ("auto", "lr", "mono", "side")
_UNIQUE_SUFFIX_RE = re.compile(r" \(\d+\)$")
# Agent 听音默认 MP3 参数：24kHz 单声道 48kbps（50s 约 300KB，比 48kHz WAV 小 16×，
# 同时保留高频齿音与 BGM 遮盖下低语的清晰辨识度，高于 Gemini 服务端 16kbps 内部降采样）。
AGENT_MP3_SAMPLE_RATE = 24000
AGENT_MP3_BITRATE = "48k"
# Agent 显式请求 --format wav 时的降采样率（16kHz 单声道，比 48kHz 小 3×）。
AGENT_WAV_SAMPLE_RATE = 16000
# 弱人声动态归一化滤镜（与主链一致，单遍毫秒级完成）。
DYNAUDNORM_FILTER = "dynaudnorm=f=150:g=15:m=10.0:r=0.9:b=1"
# 智能单/双声道判定阈值（基于真实双耳音声校准）。
STEREO_DB_DIFF_THRESHOLD = 6.0
STEREO_CORR_THRESHOLD = 0.45
STEREO_PANNED_RATIO_THRESHOLD = 0.20
STEREO_BLOCK_S = 0.5
STEREO_ACTIVE_RMS_FLOOR = 1e-3
STEREO_SILENCE_FLOOR = 1e-5


@dataclass(frozen=True)
class StereoAnalysis:
    """立体声分歧度检测结果（用于决定是否拆成 L/R 双轨）。"""

    needs_split: bool
    corr: float
    db_diff: float
    panned_ratio: float
    reason: str


def analyze_stereo_divergence(
    stereo: np.ndarray,
    sr: int,
    *,
    db_diff_threshold: float = STEREO_DB_DIFF_THRESHOLD,
    corr_threshold: float = STEREO_CORR_THRESHOLD,
    panned_ratio_threshold: float = STEREO_PANNED_RATIO_THRESHOLD,
    block_s: float = STEREO_BLOCK_S,
    active_rms_floor: float = STEREO_ACTIVE_RMS_FLOOR,
    silence_floor: float = STEREO_SILENCE_FLOOR,
) -> StereoAnalysis:
    """纯函数判定立体声窗口是否需要拆成 L/R（防除零与 NaN）。"""
    if stereo.ndim != 2 or stereo.shape[1] < 2 or stereo.shape[0] == 0:
        return StereoAnalysis(
            needs_split=False,
            corr=1.0,
            db_diff=0.0,
            panned_ratio=0.0,
            reason="mono_input",
        )

    left = stereo[:, 0].astype(np.float64, copy=False)
    right = stereo[:, 1].astype(np.float64, copy=False)
    rms_l = float(np.sqrt(np.mean(left * left)))
    rms_r = float(np.sqrt(np.mean(right * right)))
    if max(rms_l, rms_r) < silence_floor:
        return StereoAnalysis(
            needs_split=False,
            corr=1.0,
            db_diff=0.0,
            panned_ratio=0.0,
            reason="silence",
        )

    db_diff = (
        120.0
        if min(rms_l, rms_r) < silence_floor
        else abs(20.0 * math.log10(rms_l / rms_r))
    )

    dl = left - float(np.mean(left))
    dr = right - float(np.mean(right))
    var_l = float(np.sum(dl * dl))
    var_r = float(np.sum(dr * dr))
    denom = math.sqrt(var_l * var_r)
    if denom < 1e-12:
        corr = 1.0 if (var_l < 1e-12 and var_r < 1e-12) else 0.0
    else:
        corr = max(-1.0, min(1.0, float(np.sum(dl * dr)) / denom))

    block_len = max(1, int(round(block_s * max(1, int(sr)))))
    min_tail = block_len // 4
    active = 0
    panned = 0
    n_frames = stereo.shape[0]
    for start in range(0, n_frames, block_len):
        end = min(n_frames, start + block_len)
        if end - start < min_tail:
            continue
        bl = left[start:end]
        br = right[start:end]
        rl = float(np.sqrt(np.mean(bl * bl)))
        rr = float(np.sqrt(np.mean(br * br)))
        if max(rl, rr) < active_rms_floor:
            continue
        active += 1
        block_db = (
            120.0
            if min(rl, rr) < silence_floor
            else abs(20.0 * math.log10(rl / rr))
        )
        if block_db >= db_diff_threshold:
            panned += 1
    panned_ratio = (panned / active) if active > 0 else 0.0

    if db_diff >= db_diff_threshold:
        return StereoAnalysis(
            needs_split=True,
            corr=corr,
            db_diff=db_diff,
            panned_ratio=panned_ratio,
            reason="level_imbalance",
        )
    if panned_ratio >= panned_ratio_threshold:
        return StereoAnalysis(
            needs_split=True,
            corr=corr,
            db_diff=db_diff,
            panned_ratio=panned_ratio,
            reason="block_panning",
        )
    if corr < corr_threshold:
        return StereoAnalysis(
            needs_split=True,
            corr=corr,
            db_diff=db_diff,
            panned_ratio=panned_ratio,
            reason="low_correlation",
        )
    return StereoAnalysis(
        needs_split=False,
        corr=corr,
        db_diff=db_diff,
        panned_ratio=panned_ratio,
        reason="centered",
    )


def probe_clip_stereo_divergence(
    media_path: str | Path,
    clip: ClipRange,
    *,
    timeout: float = 30.0,
    cancel_event=None,
) -> StereoAnalysis:
    """用临时 16kHz 立体声 WAV 探测窗口声道分歧度（异常时 fail-safe 返回 needs_split=True）。"""
    fallback = StereoAnalysis(
        needs_split=True,
        corr=0.0,
        db_diff=0.0,
        panned_ratio=0.0,
        reason="probe_fallback",
    )
    source = Path(str(media_path))
    probe_timeout = min(float(timeout), 30.0) if timeout and timeout > 0 else 30.0
    try:
        with tempfile.TemporaryDirectory(prefix="kikusub_stereo_") as tmp_dir:
            tmp_wav = Path(tmp_dir) / "probe.wav"
            proc = run_command(
                [
                    ffmpeg_bin(),
                    "-hide_banner",
                    "-nostdin",
                    "-loglevel",
                    "error",
                    "-y",
                    "-ss",
                    f"{clip.start:.3f}",
                    "-to",
                    f"{clip.end:.3f}",
                    "-i",
                    str(source),
                    "-vn",
                    "-map",
                    "0:a:0",
                    "-ac",
                    "2",
                    "-ar",
                    "16000",
                    "-acodec",
                    "pcm_s16le",
                    "-f",
                    "wav",
                    str(tmp_wav),
                ],
                timeout=probe_timeout,
                cancel_event=cancel_event,
            )
            if proc.returncode != 0 or not tmp_wav.is_file() or tmp_wav.stat().st_size <= 44:
                return fallback
            with wave.open(str(tmp_wav), "rb") as wf:
                if wf.getnchannels() != 2 or wf.getsampwidth() != 2:
                    return fallback
                nframes = wf.getnframes()
                if nframes <= 0:
                    return fallback
                sr = wf.getframerate()
                raw = wf.readframes(nframes)
            pcm = np.frombuffer(raw, dtype="<i2")
            actual_frames = pcm.size // 2
            if actual_frames <= 0:
                return fallback
            stereo = pcm[: actual_frames * 2].reshape(actual_frames, 2).astype(np.float32) / 32768.0
            return analyze_stereo_divergence(stereo, sr)
    except CommandCancelled:
        raise
    except (CommandTimeout, OSError, wave.Error, ValueError):
        return fallback


def probe_audio_stream(media_path: str | Path, *, timeout: float = 30.0) -> bool:
    """这部片有没有可以抽的音轨（ffprobe 侧，纯读）。

    只看 ``codec_type == "audio"`` 是否存在；抽不出来的时候上层要给用户一句
    「这部片没有音轨」，而不是把 ffmpeg 的 0 字节输出当成成功。
    """
    path = Path(str(media_path))
    if not path.is_file():
        return False
    try:
        proc = run_command(
            [
                ffprobe_bin(),
                "-v",
                "error",
                "-select_streams",
                "a",
                "-show_entries",
                "stream=index,codec_name",
                "-of",
                "json",
                str(path),
            ],
            timeout=timeout,
        )
    except (FileNotFoundError, OSError, CommandTimeout, CommandCancelled):
        return False
    if proc.returncode != 0:
        return False
    try:
        data = json.loads(proc.stdout or "{}")
    except ValueError:
        return False
    return bool(data.get("streams"))


class AudioClipError(Exception):
    """可读的抽取失败（服务层直接把它变成 4xx/5xx 的 detail 文案）。"""


@dataclass
class ClipRange:
    """一次抽取最终生效的范围（已夹在媒体内）。"""

    start: float
    end: float
    pad: float

    @property
    def duration(self) -> float:
        return max(0.0, self.end - self.start)


def clamp_pad(pad: float | None) -> float:
    """留白秒数收敛到 ``[0, MAX_PAD_S]``；非法值用默认值。"""
    if pad is None:
        return DEFAULT_PAD_S
    try:
        value = float(pad)
    except (TypeError, ValueError):
        return DEFAULT_PAD_S
    if value != value:  # NaN
        return DEFAULT_PAD_S
    return round(max(0.0, min(MAX_PAD_S, value)), 3)


def plan_clip_range(
    start: float,
    end: float,
    duration: float,
    *,
    pad: float | None = DEFAULT_PAD_S,
) -> ClipRange:
    """字幕起止 + 留白 → 真正要抽的范围。

    先校验原始范围（``0 ≤ start < end ≤ duration``），再加留白，最后**再夹一次**
    到 ``[0, duration]``——片头那一条的 0.5 秒留白不能变成负数起点。
    """
    try:
        s = float(start)
        e = float(end)
    except (TypeError, ValueError) as exc:
        raise AudioClipError("起止时间不是数字") from exc
    if s != s or e != e:
        raise AudioClipError("起止时间不是有效数字")
    total = max(0.0, float(duration or 0.0))
    if total <= 0:
        raise AudioClipError("这部片没有可用的时长信息，无法计算片段范围")
    if s < -1e-6:
        raise AudioClipError("片段起点不能为负")
    if e <= s:
        raise AudioClipError("片段终点必须大于起点")
    if e > total + 1e-3:
        raise AudioClipError(
            f"片段终点 {e:.2f}s 超出媒体时长 {total:.2f}s"
        )
    pad_value = clamp_pad(pad)
    lo = max(0.0, s - pad_value)
    hi = min(total, e + pad_value)
    if hi - lo < MIN_CLIP_S:
        raise AudioClipError("片段太短（不足 0.05 秒），换一条或调大留白再试")
    if hi - lo > MAX_CLIP_S:
        raise AudioClipError("片段太长（超过 30 分钟），请确认起止时间")
    return ClipRange(start=round(lo, 3), end=round(hi, 3), pad=pad_value)


def _safe_stem(text: str, limit: int = 60) -> str:
    """把媒体名收敛成安全的文件名主干：去掉分隔符与控制字符。"""
    cleaned = []
    for ch in str(text or ""):
        if ch in '/\\:*?"<>|\0\n\r\t':
            cleaned.append("_")
        elif ch.isspace():
            cleaned.append(" ")
        elif ord(ch) < 32:
            continue
        else:
            cleaned.append(ch)
    name = "".join(cleaned).strip(" .")
    return (name or "clip")[:limit].rstrip(" .") or "clip"


def time_tag(seconds: float) -> str:
    """文件名里的时间码：``00m03.480s`` 这种一眼能读、又不带冒号的写法。

    Windows / macOS 都合法（冒号在 macOS 上虽然能存，但拷贝到别的机器会炸），
    所以不用 ``00:03.480``。
    """
    value = max(0.0, float(seconds or 0.0))
    minutes = int(value // 60)
    rest = value - minutes * 60
    return f"{minutes:02d}m{rest:06.3f}s"


def clip_filename(
    media_name: str,
    index: int,
    start: float,
    end: float,
    *,
    suffix: str = ".wav",
) -> str:
    """``{片名} - #0120 00m03.480s-00m05.120s.wav``。

    句号用 1 基（与界面上的「第 N 句」一致）；片名太长时截断，避免整条路径超过
    文件系统的 255 字节限制。
    """
    number = max(1, int(index) + 1)
    stem = _safe_stem(media_name)
    return f"{stem} - #{number:04d} {time_tag(start)}-{time_tag(end)}{suffix}"


def rescue_filename(
    media_name: str,
    start: float,
    end: float,
    label: str = "",
    *,
    suffix: str = ".wav",
) -> str:
    """急救候选的默认文件名：``{片名} - 候选A 00m03.480s-00m05.120s.wav``。

    为什么与 :func:`clip_filename` 分开：那一份的编号是「第几句」，而候选音频
    **不一定**对应现有稿里的某一句（急救恰恰是「现有稿听不清」的时候），硬塞一个
    句号反而是假信息。所以这里用一个短标签（`候选A` / `原始`）替代句号。

    标签不能省略：用户导出的往往是 A / B 两条对照听，文件名里没有标签就分不清
    哪份是哪条。
    """
    stem = _safe_stem(media_name)
    tag = _safe_stem(label, limit=16) if str(label or '').strip() else '候选'
    return f"{stem} - {tag} {time_tag(start)}-{time_tag(end)}{suffix}"


def unique_target(path: Path) -> Path:
    """同名已存在就编号（``name (2).wav``），**绝不覆盖**已有文件。"""
    target = Path(path)
    if not target.exists():
        return target
    for seq in range(2, 1000):
        candidate = target.with_name(f"{target.stem} ({seq}){target.suffix}")
        if not candidate.exists():
            return candidate
    raise AudioClipError("这个目录里同名片段太多了，换一个保存位置或先整理一下")


def _is_missing_mp3_encoder(stderr: str) -> bool:
    low = str(stderr or "").lower()
    return "libmp3lame" in low and ("unknown encoder" in low or "not found" in low)


def _run_ffmpeg_wav(
    source: Path,
    dest: Path,
    clip: ClipRange,
    *,
    audio_filter: str | None = None,
    audio_format: str = "wav",
    sample_rate: int | None = None,
    timeout: float = CLIP_TIMEOUT_S,
    cancel_event=None,
) -> Path:
    fmt = str(audio_format or "wav").strip().lower()
    if fmt not in AUDIO_FORMATS:
        raise AudioClipError(f"不支持的音频导出格式：{audio_format}")

    partial = dest.with_name(f"{dest.stem}.part{dest.suffix}")
    cmd = [
        ffmpeg_bin(),
        "-hide_banner",
        "-nostdin",
        "-loglevel",
        "error",
        "-y",
        # 放在 -i 之前 = 快速定位；整段重编码，不需要精确 seek 的额外开销。
        "-ss",
        f"{clip.start:.3f}",
        "-to",
        f"{clip.end:.3f}",
        "-i",
        str(source),
        "-vn",
        "-map",
        "0:a:0",
    ]
    if audio_filter:
        cmd.extend(["-af", audio_filter])
    if fmt == "mp3":
        sr = int(sample_rate) if sample_rate else AGENT_MP3_SAMPLE_RATE
        cmd.extend([
            "-ar",
            str(sr),
            "-c:a",
            "libmp3lame",
            "-b:a",
            AGENT_MP3_BITRATE,
            "-f",
            "mp3",
            str(partial),
        ])
    else:
        if sample_rate:
            cmd.extend(["-ar", str(int(sample_rate))])
        cmd.extend([
            "-acodec",
            "pcm_s16le",
            "-f",
            "wav",
            str(partial),
        ])
    try:
        proc = run_command(cmd, timeout=timeout, cancel_event=cancel_event)
    except FileNotFoundError as exc:
        _cleanup(partial)
        raise AudioClipError(
            "找不到 ffmpeg。请安装 ffmpeg（brew install ffmpeg），"
            "或用环境变量 KIKUSUB_FFMPEG_DIR 指向它所在目录。"
        ) from exc
    except CommandTimeout as exc:
        _cleanup(partial)
        raise AudioClipError("抽取音频超时，换一条更短的片段再试") from exc
    except CommandCancelled as exc:
        _cleanup(partial)
        raise AudioClipError("抽取音频被取消") from exc
    except OSError as exc:
        _cleanup(partial)
        raise AudioClipError(f"无法执行 ffmpeg：{exc}") from exc

    if proc.returncode != 0:
        _cleanup(partial)
        if fmt == "mp3" and _is_missing_mp3_encoder(proc.stderr or ""):
            fallback_dest = dest.with_suffix(".wav")
            return _run_ffmpeg_wav(
                source,
                fallback_dest,
                clip,
                audio_filter=audio_filter,
                audio_format="wav",
                sample_rate=AGENT_WAV_SAMPLE_RATE,
                timeout=timeout,
                cancel_event=cancel_event,
            )
        tail = (proc.stderr or "").strip().splitlines()[-3:]
        detail = " / ".join(line.strip() for line in tail if line.strip())
        raise AudioClipError(f"ffmpeg 抽取失败：{detail or '未知错误'}")

    if not partial.is_file() or partial.stat().st_size <= 44:
        # 44 字节 = 空 WAV 头；比它还小说明根本没解出音频。
        _cleanup(partial)
        raise AudioClipError("抽出来的片段是空的：这段区间可能没有声音")

    try:
        os.replace(partial, dest)
    except OSError as exc:
        _cleanup(partial)
        raise AudioClipError(f"保存片段失败：{exc}") from exc
    return dest


def transcode_wav_to_mp3(
    source: str | Path,
    target: str | Path,
    *,
    sample_rate: int = AGENT_MP3_SAMPLE_RATE,
    bitrate: str = AGENT_MP3_BITRATE,
    timeout: float = CLIP_TIMEOUT_S,
    cancel_event=None,
) -> Path:
    """将已落盘的候选 WAV 原子转码为单声道高压缩 MP3（面向 Agent 试听）。"""
    src = Path(str(source))
    if not src.is_file():
        raise AudioClipError(f"找不到源音频文件：{src}")
    dest = Path(str(target))
    try:
        dest.parent.mkdir(parents=True, exist_ok=True)
    except OSError as exc:
        raise AudioClipError(f"无法创建保存目录：{exc}") from exc

    partial = dest.with_name(f"{dest.stem}.part{dest.suffix}")
    cmd = [
        ffmpeg_bin(),
        "-hide_banner",
        "-nostdin",
        "-loglevel",
        "error",
        "-y",
        "-i",
        str(src),
        "-vn",
        "-ac",
        "1",
        "-ar",
        str(int(sample_rate)),
        "-c:a",
        "libmp3lame",
        "-b:a",
        str(bitrate),
        "-f",
        "mp3",
        str(partial),
    ]
    try:
        proc = run_command(cmd, timeout=timeout, cancel_event=cancel_event)
    except FileNotFoundError as exc:
        _cleanup(partial)
        raise AudioClipError("找不到 ffmpeg，无法转码 MP3") from exc
    except CommandTimeout as exc:
        _cleanup(partial)
        raise AudioClipError("转码 MP3 超时") from exc
    except CommandCancelled as exc:
        _cleanup(partial)
        raise AudioClipError("转码 MP3 被取消") from exc
    except OSError as exc:
        _cleanup(partial)
        raise AudioClipError(f"无法执行 ffmpeg：{exc}") from exc

    if proc.returncode != 0:
        _cleanup(partial)
        tail = (proc.stderr or "").strip().splitlines()[-3:]
        detail = " / ".join(line.strip() for line in tail if line.strip())
        raise AudioClipError(f"ffmpeg 转码 MP3 失败：{detail or '未知错误'}")

    if not partial.is_file() or partial.stat().st_size <= 44:
        _cleanup(partial)
        raise AudioClipError("转码后的 MP3 片段是空的")

    try:
        os.replace(partial, dest)
    except OSError as exc:
        _cleanup(partial)
        raise AudioClipError(f"保存 MP3 片段失败：{exc}") from exc
    return dest


def extract_wav(
    media_path: str | Path,
    target: str | Path,
    clip: ClipRange,
    *,
    timeout: float = CLIP_TIMEOUT_S,
    cancel_event=None,
) -> Path:
    """用 ffmpeg 抽出 ``clip`` 范围的无损 PCM WAV 到 ``target``（原子落盘）。

    采样率 / 声道数保持源文件（``-vn -acodec pcm_s16le``，不加 ``-ar/-ac``），
    这样片段能直接丢回音频编辑器或模型，不需要用户再转一次格式。

    失败抛 :class:`AudioClipError`；任何失败路径都会删掉 ``*.part.wav`` 半成品。
    """
    source = Path(str(media_path))
    if not source.is_file():
        raise AudioClipError(f"找不到媒体文件：{source}")
    dest = Path(target)
    try:
        dest.parent.mkdir(parents=True, exist_ok=True)
    except OSError as exc:
        raise AudioClipError(f"无法创建保存目录：{exc}") from exc

    if not probe_audio_stream(source):
        raise AudioClipError("这部片没有音轨，抽不出音频片段")

    return _run_ffmpeg_wav(
        source,
        dest,
        clip,
        timeout=timeout,
        cancel_event=cancel_event,
    )


def infer_output_channel_mode(files: Sequence[Path]) -> str:
    """根据导出的切片文件名推断实际生效的声道模式（lr / side / mono）。"""
    if len(files) >= 2:
        return "lr"
    if len(files) == 1:
        stem = _UNIQUE_SUFFIX_RE.sub("", Path(files[0]).stem)
        if stem.endswith("_S"):
            return "side"
    return "mono"


def extract_wav_variants(
    media_path: str | Path,
    clip: ClipRange,
    out_dir: str | Path,
    stem: str,
    *,
    split_lr: bool = False,
    channel_mode: str | None = None,
    normalize: bool = False,
    overwrite: bool = False,
    audio_format: str = "wav",
    sample_rate: int | None = None,
    source_channels: int | None = None,
    timeout: float = CLIP_TIMEOUT_S,
    cancel_event=None,
) -> list[Path]:
    """按需拆声道（L/R、M 或 Side=L-R）及弱人声归一化导出音频列表（支持 wav / mp3）。"""
    if channel_mode not in (None, *CHANNEL_MODES):
        raise AudioClipError(f"不支持的声道导出模式：{channel_mode}")
    fmt = str(audio_format or "wav").strip().lower()
    if fmt not in AUDIO_FORMATS:
        raise AudioClipError(f"不支持的音频导出格式：{audio_format}")

    source = Path(str(media_path))
    if not source.is_file():
        raise AudioClipError(f"找不到媒体文件：{source}")
    dest_dir = Path(out_dir)
    try:
        dest_dir.mkdir(parents=True, exist_ok=True)
    except OSError as exc:
        raise AudioClipError(f"无法创建保存目录：{exc}") from exc

    if not probe_audio_stream(source):
        raise AudioClipError("这部片没有音轨，抽不出音频片段")

    ext = ".mp3" if fmt == "mp3" else ".wav"
    safe_stem = _safe_stem(stem, limit=80) or "clip"
    jobs: list[tuple[str, str | None]] = []
    resolved_channels = (
        int(source_channels)
        if source_channels is not None and int(source_channels) > 0
        else None
    )
    if channel_mode is None:
        if not split_lr:
            af = DYNAUDNORM_FILTER if normalize else None
            jobs.append((f"{safe_stem}{ext}", af))
        else:
            channels = (
                resolved_channels
                if resolved_channels is not None
                else probe_audio_channels(source)
            )
            if channels >= 2:
                for tag, pan in (("L", "pan=mono|c0=c0"), ("R", "pan=mono|c0=c1")):
                    af = f"{pan},{DYNAUDNORM_FILTER}" if normalize else pan
                    jobs.append((f"{safe_stem}_{tag}{ext}", af))
            else:
                pan = "pan=mono|c0=c0"
                af = f"{pan},{DYNAUDNORM_FILTER}" if normalize else pan
                jobs.append((f"{safe_stem}_M{ext}", af))
    else:
        channels = (
            resolved_channels
            if resolved_channels is not None
            else probe_audio_channels(source)
        )
        if channels <= 1:
            pan = "pan=mono|c0=c0"
            af = f"{pan},{DYNAUDNORM_FILTER}" if normalize else pan
            jobs.append((f"{safe_stem}_M{ext}", af))
        elif channel_mode == "side":
            # 侧声道 (L - R)/2：抑制正中央声道人声/旁白，保留立体声偏移与空间混响；
            # 乘 0.5 防削波，5.1/7.1 同样只取前置左右 c0/c1 并跳过中央声道 c2。
            side_pan = "pan=mono|c0=0.5*c0-0.5*c1"
            af = f"{side_pan},{DYNAUDNORM_FILTER}" if normalize else side_pan
            jobs.append((f"{safe_stem}_S{ext}", af))
        else:
            if channel_mode == "mono":
                do_split = False
            elif channel_mode == "lr":
                do_split = True
            else:
                try:
                    analysis = probe_clip_stereo_divergence(
                        source,
                        clip,
                        timeout=timeout,
                        cancel_event=cancel_event,
                    )
                except CommandCancelled as exc:
                    raise AudioClipError("抽取音频被取消") from exc
                do_split = analysis.needs_split
            if do_split:
                for tag, pan in (("L", "pan=mono|c0=c0"), ("R", "pan=mono|c0=c1")):
                    af = f"{pan},{DYNAUDNORM_FILTER}" if normalize else pan
                    jobs.append((f"{safe_stem}_{tag}{ext}", af))
            else:
                mix = (
                    "aformat=channel_layouts=mono"
                    if channels > 2
                    else "pan=mono|c0=0.5*c0+0.5*c1"
                )
                af = f"{mix},{DYNAUDNORM_FILTER}" if normalize else mix
                jobs.append((f"{safe_stem}_M{ext}", af))

    outputs: list[Path] = []
    for filename, af in jobs:
        target = dest_dir / filename
        if not overwrite:
            target = unique_target(target)
        outputs.append(
            _run_ffmpeg_wav(
                source,
                target,
                clip,
                audio_filter=af,
                audio_format=fmt,
                sample_rate=sample_rate,
                timeout=timeout,
                cancel_event=cancel_event,
            )
        )
    return outputs


def _cleanup(path: Path) -> None:
    try:
        if path.exists():
            path.unlink()
    except OSError:
        pass
