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
import os
from dataclasses import dataclass
from pathlib import Path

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
# 弱人声动态归一化滤镜（与主链一致，单遍毫秒级完成）。
DYNAUDNORM_FILTER = "dynaudnorm=f=150:g=15:m=10.0:r=0.9:b=1"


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


def _run_ffmpeg_wav(
    source: Path,
    dest: Path,
    clip: ClipRange,
    *,
    audio_filter: str | None = None,
    timeout: float = CLIP_TIMEOUT_S,
    cancel_event=None,
) -> Path:
    partial = dest.with_name(f"{dest.stem}.part{dest.suffix}")
    cmd = [
        ffmpeg_bin(),
        "-hide_banner",
        "-nostdin",
        "-loglevel",
        "error",
        "-y",
        # 放在 -i 之前 = 快速定位；WAV 是整段重编码，不需要精确 seek 的额外开销。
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


def extract_wav_variants(
    media_path: str | Path,
    clip: ClipRange,
    out_dir: str | Path,
    stem: str,
    *,
    split_lr: bool = False,
    normalize: bool = False,
    overwrite: bool = False,
    timeout: float = CLIP_TIMEOUT_S,
    cancel_event=None,
) -> list[Path]:
    """按需拆声道（L/R 或 M）及弱人声归一化导出 WAV 列表。"""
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

    safe_stem = _safe_stem(stem, limit=80) or "clip"
    jobs: list[tuple[str, str | None]] = []
    if not split_lr:
        af = DYNAUDNORM_FILTER if normalize else None
        jobs.append((f"{safe_stem}.wav", af))
    else:
        channels = probe_audio_channels(source)
        if channels >= 2:
            for tag, pan in (("L", "pan=mono|c0=c0"), ("R", "pan=mono|c0=c1")):
                af = f"{pan},{DYNAUDNORM_FILTER}" if normalize else pan
                jobs.append((f"{safe_stem}_{tag}.wav", af))
        else:
            pan = "pan=mono|c0=c0"
            af = f"{pan},{DYNAUDNORM_FILTER}" if normalize else pan
            jobs.append((f"{safe_stem}_M.wav", af))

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
