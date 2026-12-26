"""音频解码、VAD 分段合并与能量/停顿精修（纯 numpy，零 torch/transformers）。

从 core/transcribe.py 纯搬运拆出（Package 4），所有阈值与算法逐字节未改。
"""

from __future__ import annotations

import logging
import tempfile
from pathlib import Path

import numpy as np
import soundfile as sf

from . import audio_cache
from .paths import ffmpeg_bin
from .procutil import CommandCancelled, CommandTimeout, run_command, tail

log = logging.getLogger(__name__)

SAMPLE_RATE = 16000
FFMPEG_DECODE_TIMEOUT_S = 1800.0

MAX_SEGMENT_S = 9.0
MERGE_GAP_S = 0.30
MIN_SPEECH_S = 0.08

# 强制切分点能量谷吸附：搜索窗宽度；0 = 关闭（恢复旧行为）
CUT_SNAP_S = 0.40
# 能量分析帧长（毫秒）
CUT_SNAP_FRAME_MS = 20
# 相邻切点最小间隔，防止切点倒退/交叉
CUT_MIN_CHUNK_S = 0.50

# 空结果段增益重试：目标峰值与增益上下限（≈ -14dB ~ +18dB）
RETRY_TARGET_PEAK = 0.85
RETRY_GAIN_RANGE = (0.2, 8.0)
# 可信度安全阀：日语正常语速 5–7 字/秒，15 已是极限
RETRY_MAX_CHARS_PER_S = 15.0
# 与上一段完全相同且长度超过该值即视为复读
RETRY_REPEAT_MIN_CHARS = 4


# Silero VAD 的退出阈值默认取 threshold - 0.15。阈值低于 0.15 时该值为负，
# 而语音概率恒 >= 0，于是语音段一旦开始就永不结束——整片塌成一段。
# 给退出阈值设下限，让低阈值真正表现为"更灵敏"而不是"退化成整片一段"。
VAD_NEG_THRESHOLD_FLOOR = 0.02

# 阈值历史（2026-10-26，整段一次 VAD，46 分钟素材）：0.45 → 25.08% CER / 插入 69；
# 0.35 → 23.35%；0.30 → 22.46%；0.25 → 21.30%（插入 94）；0.20 → 20.51%（插入 103）。
# 当时的结论是「0.30 是插入量还能接受的最低档」——但那份结论建立在**整段一次**跑
# Silero 之上，插入量随阈值下降而涨，主要是低阈值把呼吸/杂音也判成语音。
# 2026-11-13 改成**分窗检测 + 句首尾非台词发声剔除**之后，这个权衡被拆掉了：
# 830s 耳语素材上阈值 0.25 的 CER 反而最低（0.20 = 8.06%、0.25 = 8.22%、0.30 = 9.3%），
# 且插入量已由发声剔除压住。默认因此下调到 0.25。
#
# 2026-11-22 再调整：上面那条 0.25 的结论是**Silero** 时代的（WhisperSeg 2026-11-20 才
# 成为默认切分器，阈值默认值没跟着改）。WhisperSeg 的帧级概率刻度更高，同一个阈值在
# 它上面切得比 Silero 松，两份素材的实测（Whisper × WhisperSeg，其余参数取默认）：
#   - 日语 ASMR 耳语 320s（36 条 / 355 字参考）：0.25 = 12.11%、0.35 = 18.59%、
#     0.45 = 12.11%。0.25 与 0.45 的 CER 打平，但 0.45 块准确率 75.7%（0.25 是 65.4%）、
#     漏块 5（9）、条数 96（100）；0.35 是这条素材上的拐点（相邻语句被并成一段）。
#   - Jap_test 对话动画 918s（79 条 / 872 字参考）：0.25 = 10.78%（插入 74）→
#     0.45 = 7.68%（插入 42），块均 77.6% → 79.2%。工件在 `outputs/eval/asmr-gate/`。
# 因此默认取 0.45：两份素材都不劣于旧默认 0.25。
# 注意这条只对默认切分器（WhisperSeg）成立；Silero 仍推荐 0.25，面板按
# `backend_recommended` 显示「用 0.25」并可一键回填。
VAD_THRESHOLD = 0.45
VAD_MIN_SPEECH_MS = 80
VAD_MIN_SILENCE_MS = 200
# 留白给到 250ms：耳语的开头很容易被判成静音（吞头音），句尾多带的气声由
# strip_edge_nonverbal() 在解码后剔掉，所以「调大留白」不再有插入的副作用。
# （300ms 在耳语素材上再好一点点，但 47 分钟正常对话的长片回归里会把相邻两句
# 并进同一块，块准确率掉 3pt，取 250ms 折中。）
VAD_SPEECH_PAD_MS = 250
MAX_SEGMENT_S_LIMIT = 29.0

# 分窗 VAD：Silero 是带隐状态的流式模型，整段十几分钟一次跑完时隐状态会漂移。
# 2026-11-13 实测（Jap_test.mp4，830s 耳语素材）：整段一次跑，461.8–463.8s 这段
# 概率 0.4–0.9 的清晰台词被判成静音；同一段音频从 30s 窗内重新检测则稳定命中。
# 因此按固定窗长分块检测（每窗 reset_states），再用区间并集消掉重叠窗的重复段。
# 窗长实测（阈值 0.25 / 留白 300ms，830s 素材，7 个「整段跑必漏」的时间点）：
# 30s 窗仍漏 2 个（461.8s 的清晰台词就在窗内第 12 秒，隐状态已经漂掉）；
# 20s / 15s / 10s 窗 7 个全中。窗越短越灵敏，同时误检也会变多（30s→173 段，
# 20s→179，10s→200），20s 是「不漏」与「不吵」的平衡点。
VAD_WINDOW_S = 20.0
VAD_WINDOW_OVERLAP_S = 1.0

# 句首补回（路线文档 P0-1）：Silero 的段起点系统性晚于真实发声。830s 素材实测，
# 即使已经带 250ms 的 `speech_pad_ms`，段起点仍比人工版晚中位 +0.5s、最多 +1.1s；
# 人工时间窗左右各扩 0.25s 直送模型，9 个「句首缺字」样本的句首全部回来了。
# 做法是把**合并后**的块起点整体向左扩 `pad`，而不是调阈值（0.20 会换来 7 处强制
# 切分与更多音乐误检）。`0` = 关闭，与旧行为一致。
ONSET_PAD_MAX_MS = 600
# 左扩不得吃进上一块：`start = max(0, prev_end + gap, start - pad)`。
ONSET_PREV_GAP_MS = 80
# 闸门只在 A/B 里用，不进参数面板：被吞的句首多是「す / そ / え」这类清辅音，
# 按段内峰值百分比设闸恰好把想救的音拦在门外（见路线文档 P0-1「不要默认死绑能量闸门」）。
ONSET_GATE_NONE = "none"
ONSET_GATE_SNR = "snr"  # 回看窗内有 ≥ 底噪 + 6dB 的帧
ONSET_GATE_SNR_CAP = "snr_cap"  # clamp(段峰值×0.08, 底噪+6dB, 底噪+18dB)
ONSET_FRAME = 512  # 32ms @16k，与 Silero 的窗口一致
ONSET_HOP = 160  # 10ms
ONSET_NOISE_QUANTILE = 0.10
ONSET_SNR_DB = 6.0
ONSET_CAP_DB = 18.0
ONSET_RELATIVE_PEAK = 0.08


def decode_wav_16k(
    input_path: str | Path,
    output_wav: str | Path,
    enable_loudnorm: bool = True,
    start_time_s: float | None = None,
    end_time_s: float | None = None,
    cancel_event=None,
) -> None:
    """真正调用 ffmpeg 解码出 16k mono wav（缓存层与降级路径共用）。

    ``cancel_event`` 可以是 ``threading.Event`` 或 ``jobs.CancelToken``；
    ``run_command`` 会轮询它并在取消/超时时终止 ffmpeg 子进程。
    """
    cmd = [ffmpeg_bin(), "-y", "-nostdin"]

    if start_time_s is not None and start_time_s > 0:
        cmd.extend(["-ss", f"{start_time_s:.3f}"])

    cmd.extend(["-i", str(input_path)])

    if end_time_s is not None:
        start_val = start_time_s or 0.0
        duration_s = max(0.1, end_time_s - start_val)
        cmd.extend(["-t", f"{duration_s:.3f}"])

    cmd.append("-vn")

    if enable_loudnorm:
        audio_filter = "dynaudnorm=f=150:g=15:m=10.0:r=0.9:b=1,aresample=16000"
        cmd.extend(["-af", audio_filter])
    else:
        cmd.extend(["-ar", str(SAMPLE_RATE)])

    cmd.extend([
        "-ac",
        "1",
        "-c:a",
        "pcm_s16le",
        str(output_wav),
    ])

    try:
        proc = run_command(
            cmd,
            timeout=FFMPEG_DECODE_TIMEOUT_S,
            cancel_event=cancel_event,
        )
    except CommandCancelled:
        raise
    except CommandTimeout as exc:
        raise RuntimeError(
            f"ffmpeg 解码超时（>{FFMPEG_DECODE_TIMEOUT_S:.0f}s）：{tail(exc.stderr)}"
        ) from exc
    except Exception as exc:
        log.warning("主解码命令启动失败，尝试回退：%s", exc)
        proc = None

    if proc is not None and proc.returncode == 0:
        return

    if proc is not None:
        log.warning(
            "主解码命令返回 %s，尝试回退：%s",
            proc.returncode,
            tail(proc.stderr, 800),
        )

    fallback_cmd = [ffmpeg_bin(), "-y", "-nostdin"]
    if start_time_s is not None and start_time_s > 0:
        fallback_cmd.extend(["-ss", f"{start_time_s:.3f}"])
    fallback_cmd.extend(["-i", str(input_path)])
    if end_time_s is not None:
        start_val = start_time_s or 0.0
        fallback_cmd.extend(["-t", f"{max(0.1, end_time_s - start_val):.3f}"])
    fallback_cmd.extend([
        "-vn",
        "-ac",
        "1",
        "-ar",
        str(SAMPLE_RATE),
        "-c:a",
        "pcm_s16le",
        str(output_wav),
    ])
    try:
        fallback_proc = run_command(
            fallback_cmd,
            timeout=FFMPEG_DECODE_TIMEOUT_S,
            cancel_event=cancel_event,
        )
    except CommandCancelled:
        raise
    except CommandTimeout as exc:
        raise RuntimeError(
            f"ffmpeg 解码超时（>{FFMPEG_DECODE_TIMEOUT_S:.0f}s）：{tail(exc.stderr)}"
        ) from exc
    if fallback_proc.returncode != 0:
        raise RuntimeError(f"ffmpeg 提取音频失败:\n{tail(fallback_proc.stderr)}")


def extract_audio_16k(
    input_path: str | Path,
    output_wav: str | Path | None = None,
    enable_loudnorm: bool = True,
    start_time_s: float | None = None,
    end_time_s: float | None = None,
    cancel_event=None,
) -> Path:
    """取得 16k mono wav 路径：优先复用缓存，关闭缓存或缓存不可用时现场解码。"""
    if audio_cache.enabled():
        try:
            return audio_cache.ensure_wav(
                input_path,
                loudnorm=enable_loudnorm,
                start=start_time_s,
                end=end_time_s,
                extractor=decode_wav_16k,
                cancel_event=cancel_event,
            )
        except CommandCancelled:
            # 取消不应触发“回退为现场解码”——那等于无视用户的取消。
            raise
        except Exception as exc:
            if output_wav is None:
                raise
            logging.warning("音频缓存不可用，回退为现场解码：%s", exc)

    if output_wav is None:
        raise ValueError("未启用音频缓存时必须提供 output_wav 路径")
    decode_wav_16k(
        input_path,
        output_wav,
        enable_loudnorm,
        start_time_s,
        end_time_s,
        cancel_event=cancel_event,
    )
    return Path(output_wav)


def load_audio_for_transcription(
    media_path: str | Path,
    *,
    enable_loudnorm: bool = True,
    start_time_s: float | None = None,
    end_time_s: float | None = None,
    tmp_prefix: str = "kikusub-",
    cancel_event=None,
    peak_gain_out: list[float] | None = None,
) -> np.ndarray:
    """取送模用的 16k 单声道数组：缓存开启时直接读缓存，关闭时走临时目录。

    ``peak_gain_out``：可选，把 `load_wav_mono` 的峰值归一化增益追加进去。
    VAD 参考用它把「归一化后的 dBFS」还原成真实电平，供人声能量门控使用。
    """
    if audio_cache.enabled():
        wav_path = extract_audio_16k(
            media_path,
            None,
            enable_loudnorm=enable_loudnorm,
            start_time_s=start_time_s,
            end_time_s=end_time_s,
            cancel_event=cancel_event,
        )
        return load_wav_mono(wav_path, peak_gain_out=peak_gain_out)

    with tempfile.TemporaryDirectory(prefix=tmp_prefix) as tmp:
        wav_path = extract_audio_16k(
            media_path,
            Path(tmp) / "audio_16k.wav",
            enable_loudnorm=enable_loudnorm,
            start_time_s=start_time_s,
            end_time_s=end_time_s,
            cancel_event=cancel_event,
        )
        return load_wav_mono(wav_path, peak_gain_out=peak_gain_out)


def clamp_stamps_to_audio(stamps: list[dict], total_samples: int) -> list[dict]:
    """把 VAD 参考音频上的 stamps 夹到实际送模音频长度。

    ``vad_only`` 人声分离时，VAD 跑在分离人声上、识别跑在原声上：两者是同一段
    时间窗，长度应相同；但 44.1k → 16k 重采样、容器帧对齐可能差几个样本。
    stamps 是样本下标，同一时间点在两份音频里是**同一个下标**（都是 16k），
    所以不缩放、只夹紧，避免最后一段越界把尾句丢掉。
    """
    limit = max(0, int(total_samples))
    out: list[dict] = []
    for stamp in stamps or []:
        start = max(0, min(limit, int(stamp.get("start", 0) or 0)))
        end = max(0, min(limit, int(stamp.get("end", 0) or 0)))
        if end > start:
            out.append({"start": start, "end": end})
    return out


def load_wav_mono(
    path: str | Path,
    *,
    normalize_peak: bool = True,
    peak_gain_out: list[float] | None = None,
) -> np.ndarray:
    audio, sr = sf.read(str(path), always_2d=False)
    if audio.ndim > 1:
        audio = audio.mean(axis=1)
    if sr != SAMPLE_RATE:
        raise RuntimeError(f"音频采样率应为 {SAMPLE_RATE} Hz，实际为 {sr}")
    audio = audio.astype(np.float32, copy=False)

    if audio.size == 0:
        return np.zeros(0, dtype=np.float32)

    gain = 1.0
    max_amp = float(np.max(np.abs(audio)))
    if normalize_peak and 1e-4 < max_amp < 0.4:
        gain = 0.85 / max_amp
        audio = audio * gain
    if peak_gain_out is not None:
        peak_gain_out.append(gain)

    return audio


def _energy_valley_cut(audio: np.ndarray, lo: int, hi: int, frame: int) -> int:
    """在 [lo, hi) 内寻找能量谷，返回吸附后的切点样本索引。

    只向前找、不向后推：窗口过窄、或窗口内能量起伏不足 6dB（连续说话无显著谷）时
    直接返回 hi，即完全退化为原来的机械切点。
    """
    orig_hi = hi
    lo = max(0, int(lo))
    hi = min(int(hi), int(audio.size))
    if frame <= 0 or hi - lo < 3 * frame:
        return orig_hi

    n_frames = (hi - lo) // frame
    if n_frames < 3:
        return orig_hi

    window = np.asarray(audio[lo : lo + n_frames * frame], dtype=np.float32)
    if window.size < 3 * frame:
        return orig_hi

    rms = np.sqrt(np.mean(window.reshape(n_frames, frame) ** 2, axis=1))
    peak = float(rms.max())
    if peak <= 1e-9:
        return orig_hi
    if peak / max(float(rms.min()), 1e-6) < 2.0:
        return orig_hi

    valley = int(np.argmin(rms))
    offset = valley * frame
    local = np.abs(window[offset : offset + frame])
    if local.size == 0:
        return orig_hi
    return lo + offset + int(np.argmin(local))


def _cut_keeps_segment_count(end: int, planned: int, snapped: int, max_samples: int) -> bool:
    """吸附把切点提前后，剩余音频所需的分段数是否保持不变。

    吸附只会让切点更早，若剩余长度刚好卡在 max_samples 的整数倍边界上，
    提前哪怕 10ms 都会凭空多切出一段（末尾剩一小截）。这里用整数上取整精确判定。
    """
    remain = end - planned
    if remain <= 0:
        return False
    shift = planned - snapped
    if shift <= 0:
        return True
    before = (remain + max_samples - 1) // max_samples
    after = (remain + shift + max_samples - 1) // max_samples
    return before == after


def merge_vad_segments(
    stamps: list[dict],
    sample_rate: int = SAMPLE_RATE,
    max_segment_s: float = MAX_SEGMENT_S,
    merge_gap_s: float = MERGE_GAP_S,
    min_speech_s: float = MIN_SPEECH_S,
    audio: np.ndarray | None = None,
    cut_snap_s: float = CUT_SNAP_S,
    snap_stats: dict | None = None,
) -> list[tuple[int, int]]:
    """VAD 段合并 + 超长段强制切分。

    注意：首尾留白不在这里处理。Silero 的 `speech_pad_ms` 已经在 VAD 阶段把留白
    并进了每个 stamp 的边界，此处再收一个 `speech_pad_s` 只会让人误以为"留白参与
    了合并判断"——该参数此前收而未用，已删除。
    """
    if not stamps:
        return []

    merged: list[list[int]] = []
    for stamp in stamps:
        start, end = int(stamp["start"]), int(stamp["end"])
        if end <= start:
            continue
        if not merged:
            merged.append([start, end])
            continue

        prev_start, prev_end = merged[-1]
        padded_gap = max(0.0, (start - prev_end) / sample_rate)
        duration_if_merged = (end - prev_start) / sample_rate

        if padded_gap <= merge_gap_s and duration_if_merged <= max_segment_s:
            merged[-1][1] = max(prev_end, end)
        else:
            merged.append([start, end])

    split: list[tuple[int, int]] = []
    max_samples = int(max_segment_s * sample_rate)
    min_samples = int(min_speech_s * sample_rate)
    snap_frame = max(1, int(sample_rate * CUT_SNAP_FRAME_MS / 1000))
    snap_active = audio is not None and cut_snap_s > 0
    min_chunk = int(CUT_MIN_CHUNK_S * sample_rate)
    forced_cuts = 0
    snapped_cuts = 0
    snap_shift_samples = 0

    for start, end in merged:
        if end - start < min_samples:
            continue
        cursor = start
        while cursor < end:
            nxt = min(end, cursor + max_samples)
            if nxt < end:
                forced_cuts += 1
            if snap_active and nxt < end:
                lo = max(cursor + min_chunk, nxt - int(cut_snap_s * sample_rate))
                if nxt - lo >= 3 * snap_frame:
                    snapped = _energy_valley_cut(audio, lo, nxt, snap_frame)
                    if _cut_keeps_segment_count(end, nxt, snapped, max_samples):
                        if snapped != nxt:
                            snapped_cuts += 1
                            snap_shift_samples += nxt - snapped
                        nxt = snapped
            if nxt - cursor >= min_samples:
                split.append((cursor, nxt))
            cursor = nxt

    if snap_stats is not None:
        snap_stats.update({
            "blocks": len(merged),
            "forced_cuts": forced_cuts,
            "snapped_cuts": snapped_cuts,
            "shift_s": snap_shift_samples / sample_rate,
            "max_block_s": max(((e - s) / sample_rate for s, e in merged), default=0.0),
        })
    return split

def chunk_level_stats(chunk: np.ndarray | None) -> dict:
    """该段音频的峰值与有效值，供漏句告警降噪使用（E5）。

    模型对「VAD 判成语音、实际是静音/底噪」的段同样会返回空或占位符，这类段进
    漏句清单是纯噪声（实测 2 条记录的 RMS 处于全片 VAD 段的第 5/6 百分位）。
    把 peak / rms 记进记录，报告层就能只展示「真有声音却没出字」的那些。
    """
    if chunk is None or getattr(chunk, "size", 0) == 0:
        return {"peak": 0.0, "rms": 0.0}
    data = np.asarray(chunk, dtype=np.float64)
    return {
        "peak": round(float(np.max(np.abs(data))), 4),
        "rms": round(float(np.sqrt(np.mean(data ** 2))), 5),
    }


def _frame_rms(audio: np.ndarray) -> np.ndarray:
    """逐帧 RMS（帧长 32ms / 步长 10ms，与 Silero 的窗口一致）。

    分块计算：830s 素材展开成 8 万个帧，一次性 `mean` 会临时吃掉 ~170MB，
    而这里只需要一维结果。帧视图本身是 stride 视图，不复制音频。
    """
    if audio.size < ONSET_FRAME:
        return np.zeros(0, dtype=np.float32)
    frames = np.lib.stride_tricks.sliding_window_view(
        np.asarray(audio, dtype=np.float32), ONSET_FRAME
    )[::ONSET_HOP]
    out = np.empty(len(frames), dtype=np.float32)
    block = 4096
    for start in range(0, len(frames), block):
        chunk = frames[start : start + block]
        out[start : start + block] = np.sqrt(np.mean(np.square(chunk), axis=1))
    return out


def _db_to_gain(db: float) -> float:
    return float(10.0 ** (db / 20.0))


def _gate_threshold(
    gate: str,
    *,
    noise: float,
    peak: float,
) -> float:
    """回看窗的准入阈值（RMS）。三种闸门的定义见路线文档 P0-1 的 A/B 矩阵。"""
    if gate == ONSET_GATE_SNR:
        return noise * _db_to_gain(ONSET_SNR_DB)
    if gate == ONSET_GATE_SNR_CAP:
        low = noise * _db_to_gain(ONSET_SNR_DB)
        high = noise * _db_to_gain(ONSET_CAP_DB)
        # 注意是 clamp 不是 max：段内一声大声喘息会把 peak×0.08 抬起来，
        # 用 max 就防不住「峰值带偏」，这一点在路线文档里专门写了。
        return min(max(peak * ONSET_RELATIVE_PEAK, low), high)
    return 0.0


def extend_segment_onsets(
    segments: list[tuple[int, int]],
    audio: np.ndarray,
    *,
    pad_ms: int,
    gate: str = ONSET_GATE_NONE,
    sample_rate: int = SAMPLE_RATE,
    prev_gap_ms: int = ONSET_PREV_GAP_MS,
    stats: dict | None = None,
) -> list[tuple[int, int]]:
    """把每个语音块的起点向左扩，救回被 VAD 吞掉的句首。

    `segments` 是 `merge_vad_segments()` 的输出（样本下标，已按 max_segment_s 切过）。
    左扩在合并**之后**做：先扩再合并会让 0.3–0.5s 的句间空隙消失，两句话被并成
    一个送模块，那是另一种错误。左扩后块长最多 +pad，仍在 ASR 的单段上限（9s/12s）内。

    返回新的块列表；`stats` 里补 `onset_*` 计数，报告与核对台状态行直接读它。
    """
    pad_ms = int(max(0, min(pad_ms, ONSET_PAD_MAX_MS)))
    if stats is not None:
        stats.update(
            {
                "onset_pad_ms": pad_ms,
                "onset_gate": gate if pad_ms > 0 else ONSET_GATE_NONE,
                "onset_extended": 0,
                "onset_gated": 0,
                "onset_shift_s": 0.0,
            }
        )
    if pad_ms <= 0 or not segments:
        return list(segments)

    pad_samples = int(sample_rate * pad_ms / 1000)
    gap_samples = int(sample_rate * prev_gap_ms / 1000)
    rms = _frame_rms(audio)
    if rms.size:
        noise = float(np.quantile(rms, ONSET_NOISE_QUANTILE))
    else:
        noise = 0.0

    out: list[tuple[int, int]] = []
    extended = 0
    gated = 0
    shift_total = 0
    prev_end = 0
    for index, (start, end) in enumerate(segments):
        floor_start = prev_end + gap_samples if index else 0
        target = max(0, floor_start, start - pad_samples)
        prev_end = end
        if target >= start:
            out.append((start, end))
            continue
        if gate in (ONSET_GATE_SNR, ONSET_GATE_SNR_CAP) and rms.size:
            # 帧 i 覆盖样本 [i*hop, i*hop+frame)：下标直接除 hop，不用浮点换算。
            # 回看窗只取**完整落在 start 之前**的帧：跨在边界上的那一帧会被
            # 段内语音的能量污染，拿它判闸等于永远放行。
            lo = max(0, target // ONSET_HOP)
            hi = max(lo, (start - ONSET_FRAME) // ONSET_HOP + 1)
            window = rms[lo:hi]
            peak = float(
                rms[max(0, start // ONSET_HOP) : max(0, end // ONSET_HOP) + 1].max(initial=0.0)
            )
            threshold = _gate_threshold(gate, noise=noise, peak=peak)
            if window.size and float(window.max()) < threshold:
                gated += 1
                out.append((start, end))
                continue
        extended += 1
        shift_total += start - target
        out.append((target, end))

    if stats is not None:
        stats.update(
            {
                "onset_extended": extended,
                "onset_gated": gated,
                "onset_shift_s": round(shift_total / sample_rate / max(extended, 1), 3),
            }
        )
    return out


def _low_prob_runs(
    probs: list[float],
    frame_s: float,
    low: float,
) -> list[tuple[float, float]]:
    """把 VAD 概率里的「低概率连续段」抽出来，单位秒（相对切片起点）。"""
    runs: list[tuple[float, float]] = []
    start: int | None = None
    for i, prob in enumerate(probs):
        if prob < low:
            if start is None:
                start = i
        elif start is not None:
            runs.append((start * frame_s, i * frame_s))
            start = None
    if start is not None:
        runs.append((start * frame_s, len(probs) * frame_s))
    return runs


def refine_bounds_enabled(used_backend: str) -> bool:
    """`_refine_bounds_by_pauses` 仅在 Silero 后端启用。

    WhisperSeg 已具备帧级边界贴合，再用 Silero RNN 逐帧二次推边界反而会在长句中
    把句中停顿误当笑声间隔（实测把 40 字台词起点硬推 +4.6s 留下漏句空白）。
    """
    return str(used_backend or "") == "silero"


def _refine_bounds_by_pauses(
    chunk: np.ndarray,
    vad,
    *,
    head_removed: bool,
    tail_removed: bool,
    sample_rate: int = SAMPLE_RATE,
    low: float = 0.15,
    min_pause_s: float = 0.15,
    max_shift_s: float = 1.2,
) -> tuple[float, float]:
    """句首/句尾发声被删掉后，把字幕边界挪到段内的停顿处。

    只看「删掉了哪一侧」：删了句首的「んふふ」，起点要挪到笑声之后的那次停顿
    （否则观众先看到一条空字幕）；删了句尾的喘气，终点同理往回收。

    判据用 Silero 自己给的概率曲线，而不是能量：耳语素材里笑声往往比台词还响，
    按能量裁会把笑声留下、把轻声台词裁掉（2026-11-13 实测：段首笑声 RMS 0.24、
    台词峰值 0.35，相对能量法整段裁错）。

    安全上限 `max_shift_s`（默认 1.2s）：绝不允许把起点硬推数秒压扁后续台词。
    返回 (head_s, tail_s)，表示相对切片起点保留的起止秒数；找不到可信停顿就返回
    整段（即不改边界）——宁可字幕长一点，也不要靠猜把台词切掉。
    """
    dur = chunk.size / sample_rate if chunk.size else 0.0
    head, tail = 0.0, dur
    if dur <= 0:
        return head, tail
    window = 512
    # Silero 是**带隐藏状态**的 RNN：这里逐帧直接调 `vad(...)`，库里的
    # `get_speech_timestamps` 不会介入，所以状态会从上一次调用（上一段/上一支片）
    # 留下来，让同一段音频的首帧概率跟着历史变——实测字幕边界抖动 0.1s 量级，
    # 同一套参数在不同进程里能差两条字幕。进来先复位，结果只由本段音频决定。
    reset = getattr(vad, "reset_states", None)
    if callable(reset):
        reset()
    import torch
    with torch.no_grad():
        probs: list[float] = []
        for i in range(0, chunk.size - window + 1, window):
            val = vad(torch.from_numpy(chunk[i : i + window]), sample_rate)
            probs.append(float(val.item()) if hasattr(val, "item") else float(val))
    if not probs:
        return head, tail
    frame_s = window / sample_rate
    runs = [r for r in _low_prob_runs(probs, frame_s, low) if r[1] - r[0] >= min_pause_s]
    limit = float(max_shift_s) if max_shift_s is not None and max_shift_s > 0 else None

    if head_removed:
        # 只认「前半段里最后一次停顿」且偏移不超过安全上限 max_shift_s：
        # 避免把句中换气当成句首笑声间隔而硬推 4.6 秒压扁台词。
        candidates = [r for r in runs if dur * 0.08 < r[1] < dur * 0.6]
        if limit is not None:
            candidates = [r for r in candidates if r[1] <= limit]
        if candidates:
            head = max(r[1] for r in candidates)

    if tail_removed:
        # 对称：只认「后半段里第一次停顿」，且离起点足够远且偏移不超过安全上限
        candidates = [r for r in runs if r[0] > max(dur * 0.55, head + 0.5)]
        if limit is not None:
            candidates = [r for r in candidates if (dur - r[0]) <= limit]
        if candidates:
            tail = min(r[0] for r in candidates)

    if tail - head < 0.6:
        return 0.0, dur
    return head, tail

def _retry_gain(chunk: np.ndarray) -> np.ndarray:
    """把空结果段拉到目标峰值再送模一次，返回新数组（不修改原音频）。"""
    if chunk.size == 0:
        return chunk
    peak = float(np.max(np.abs(chunk)))
    if peak < 1e-6:
        return chunk
    gain = min(max(RETRY_TARGET_PEAK / peak, RETRY_GAIN_RANGE[0]), RETRY_GAIN_RANGE[1])
    return np.clip(chunk * gain, -1.0, 1.0)
