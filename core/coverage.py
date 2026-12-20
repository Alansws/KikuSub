"""音频覆盖审计：找出「字幕空白里还有像语音的声音」的区间。

这不是第二个转写引擎，也不回写字幕。它只回答一个主 VAD 回答不了的问题：

    “这条时间轴上，有没有一段明显不是静音、但完全没有字幕的音频？”

主 VAD 的漏检（VAD 没切到、模型根本没收到）不会产生任何 ``missed`` 记录，
所以质检队列必须有一条独立的、**不经过主 VAD 判决**的旁路。这里的做法是：

1. 先按字幕切出「空白间隙」（相邻字幕之间、片头片尾），只审计 >= 8s 的间隙；
2. 在间隙里算 20ms/40ms 的 RMS 包络，取全片 65 分位的能量阈值找连续发声段；
3. 对每个候选段做**局部峰值归一化**后再跑一次 Silero，只取概率均值/最大值；
4. 每个间隙只保留得分最高的一段，`vad_mean >= 0.20` 才进质检。

第 3 步是刻意的：全片 VAD 对这两句的最大概率只有 0.105 / 0.013，但把同一段
单独拉到 0.85 峰值后，概率会变成 1.000 / 0.965。主转写不应因此改变电平，
但审计可以——它只负责把这段翻出来给人听。

注意：这是启发式质检，不是“真值”。它的目标是**少漏**，不是零误报；所以
结果单独归为 ``coverage`` 组，和切片内的 ``missed/suspect/dropped`` 分开。
"""

from __future__ import annotations

import logging
import math
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import numpy as np

log = logging.getLogger(__name__)

SAMPLE_RATE = 16000

# 只审计足够长的空白。短于这个值的间隙更可能是正常停顿/换气，不值得刷屏。
DEFAULT_MIN_GAP_S = 8.0
# 候选发声段最短时长。低于 1.5s 的爆音/气口太多，先不报。
DEFAULT_MIN_RUN_S = 1.5
# 全片 RMS 分位阈值：65 分位在这类“轻声台词 + 大声喘息”的片子里刚好能把
# 轻声段和底噪分开；太高会漏，太低会把喘息/音乐全部放进来。
DEFAULT_ENERGY_PERCENTILE = 65.0
# 相邻能量块间隔小于这个值就合并，避免一句话被切成十几个碎片。
DEFAULT_MERGE_GAP_S = 0.5
# 每个间隙最多评估几个能量候选，按持续时间取前 N 个，控制审计耗时。
DEFAULT_MAX_CANDIDATES_PER_GAP = 4
# 局部归一化后 Silero 的平均概率门槛。7:41 实测 0.648，8:01 实测 0.282；
# 0.20 能同时留下两者，同时把大部分纯喘息/音乐挡在外面。
DEFAULT_MIN_LOCAL_VAD_MEAN = 0.20
DEFAULT_MIN_LOCAL_VAD_MAX = 0.60
# 一次质检最多展示多少条，避免长片刷出上百条。
DEFAULT_MAX_ITEMS = 20


@dataclass(slots=True)
class CoverageSpan:
    start: float
    end: float
    gap_start: float
    gap_end: float
    peak: float
    rms: float
    vad_mean: float
    vad_max: float
    score: float
    reason: str = "uncovered-energy"
    sub_spans: list[dict] | None = None

    def to_dict(self) -> dict:
        data = {
            "start": round(self.start, 3),
            "end": round(self.end, 3),
            "dur": round(self.end - self.start, 2),
            "gap_start": round(self.gap_start, 3),
            "gap_end": round(self.gap_end, 3),
            "gap_dur": round(self.gap_end - self.gap_start, 2),
            "peak": round(self.peak, 4),
            "rms": round(self.rms, 5),
            "vad_mean": round(self.vad_mean, 3),
            "vad_max": round(self.vad_max, 3),
            "score": round(self.score, 3),
            "reason": self.reason,
            "rule": "audio-gap",
        }
        if self.sub_spans:
            data["sub_spans"] = list(self.sub_spans)
        return data


def _cue_start(cue: Any) -> float:
    value = getattr(cue, "start", None)
    if value is None and isinstance(cue, dict):
        value = cue.get("start")
    return float(value or 0.0)


def _cue_end(cue: Any) -> float:
    value = getattr(cue, "end", None)
    if value is None and isinstance(cue, dict):
        value = cue.get("end")
    return float(value or 0.0)


def _rms_envelope(audio: np.ndarray, sample_rate: int) -> tuple[np.ndarray, np.ndarray, int]:
    """返回 (rms, frame_start_s, window_samples)。

    用累积平方和而不是 sliding_window_view：长片（2h）也不会铺开一个
    (frames × window) 的临时矩阵。
    """
    win = max(1, int(round(0.04 * sample_rate)))
    hop = max(1, int(round(0.02 * sample_rate)))
    if audio.size < win:
        return np.zeros(0, dtype=np.float64), np.zeros(0, dtype=np.float64), win
    energy = np.concatenate(([0.0], np.cumsum(np.asarray(audio, dtype=np.float64) ** 2)))
    n = (audio.size - win) // hop + 1
    starts = np.arange(n, dtype=np.int64) * hop
    sums = energy[starts + win] - energy[starts]
    rms = np.sqrt(np.maximum(sums, 0.0) / win)
    times = starts.astype(np.float64) / float(sample_rate)
    return rms, times, win


def _runs(mask: np.ndarray, times: np.ndarray, frame_s: float, merge_gap_s: float, min_run_s: float):
    """把布尔帧序列变成 [start, end) 秒区间，合并近距离碎片。"""
    if mask.size == 0:
        return []
    edges = np.flatnonzero(np.diff(np.concatenate(([0], mask.astype(np.int8), [0]))))
    raw: list[list[float]] = []
    for i in range(0, len(edges), 2):
        start = float(times[edges[i]])
        end = float(times[edges[i + 1] - 1] + frame_s)
        raw.append([start, end])

    merged: list[list[float]] = []
    for start, end in raw:
        if merged and start - merged[-1][1] <= merge_gap_s:
            merged[-1][1] = max(merged[-1][1], end)
        else:
            merged.append([start, end])
    return [(s, e) for s, e in merged if e - s >= min_run_s]


def _score_with_vad(audio: np.ndarray, model, sample_rate: int) -> tuple[float, float]:
    """对一段候选音频做局部峰值归一化，再跑 Silero，返回 (mean, max)。

    主 VAD 是整条音轨原样跑的；这里只看候选段，所以必须先归一化——这正
    是“全片峰值 0.832 导致轻声台词不归一化”的补偿。只用于审计，不回写。
    """
    if audio.size == 0:
        return 0.0, 0.0
    peak = float(np.max(np.abs(audio)))
    if peak < 1e-7:
        return 0.0, 0.0
    chunk_audio = np.asarray(audio, dtype=np.float32) * (0.85 / peak)
    chunk_audio = np.clip(chunk_audio, -1.0, 1.0)

    try:
        import torch
    except Exception:  # pragma: no cover - torch 是运行期依赖，测试可注入假模型
        return 0.0, 0.0

    try:
        if hasattr(model, "reset_states"):
            model.reset_states()
        probs: list[float] = []
        for i in range(0, chunk_audio.size, 512):
            chunk = chunk_audio[i : i + 512]
            if chunk.size < 512:
                chunk = np.pad(chunk, (0, 512 - chunk.size))
            with torch.no_grad():
                out = model(torch.from_numpy(chunk), sample_rate)
            probs.append(float(out.item() if hasattr(out, "item") else out))
    except Exception:
        log.debug("覆盖审计局部 VAD 打分失败", exc_info=True)
        return 0.0, 0.0
    if not probs:
        return 0.0, 0.0
    arr = np.asarray(probs, dtype=np.float64)
    return float(arr.mean()), float(arr.max())


def read_mono_16k_window(
    wav_path: str | Path,
    start: float = 0.0,
    end: float | None = None,
    *,
    target_rate: int = SAMPLE_RATE,
) -> tuple[np.ndarray, float]:
    """只读取 wav 的 `[start, end]` 区间并转为 16kHz float32 单声道数组。

    用于空洞巡检按区间直读原始 16k wav 或 44.1k 立体声分离人声 wav，
    避免把整部 2 小时影片一次全部解码进内存。
    """
    import soundfile as sf

    path = Path(wav_path)
    with sf.SoundFile(str(path)) as handle:
        rate = int(handle.samplerate or 0)
        total = int(handle.frames)
        if rate <= 0 or total <= 0:
            return np.zeros(0, dtype=np.float32), max(0.0, float(start))
        duration = float(total) / float(rate)
        win_start = max(0.0, min(float(start), duration))
        win_end = duration if end is None else max(win_start, min(float(end), duration))
        lo = max(0, int(round(win_start * rate)))
        hi = min(total, int(round(win_end * rate)))
        if hi <= lo:
            return np.zeros(0, dtype=np.float32), win_start
        handle.seek(lo)
        data = handle.read(hi - lo, dtype="float32", always_2d=True)

    if data.size == 0:
        return np.zeros(0, dtype=np.float32), win_start
    mono = data.mean(axis=1) if data.shape[1] > 1 else data[:, 0]
    mono = np.asarray(mono, dtype=np.float32)

    if rate != target_rate and mono.size >= 2:
        out_len = max(1, int(round(mono.size * float(target_rate) / float(rate))))
        src_x = np.linspace(0.0, 1.0, mono.size, endpoint=False)
        dst_x = np.linspace(0.0, 1.0, out_len, endpoint=False)
        mono = np.interp(dst_x, src_x, mono).astype(np.float32)

    return mono, win_start


# 短促人声簇（burst-cluster）检测阈值：挡住单发气口/两口喘息，捕获连续短数字/呼唤
DEFAULT_BURST_MIN_RUN_S = 0.25
DEFAULT_BURST_MIN_COUNT = 3
DEFAULT_BURST_MAX_GAP_S = 9.0
DEFAULT_BURST_MIN_TOTAL_S = 1.2
DEFAULT_BURST_MIN_VAD_MEAN = 0.10
DEFAULT_BURST_MIN_VAD_MAX = 0.65
DEFAULT_BURST_MAX_EVAL_RUNS = 24
DEFAULT_LONG_GAP_SPLIT_S = 20.0
DEFAULT_LONG_GAP_WIN_S = 12.0
DEFAULT_LONG_GAP_HOP_S = 6.0


def _channel_energy_mask(
    rms_ch: np.ndarray,
    energy_percentile: float,
    *,
    frame_hop_s: float = 0.02,
    win_s: float = DEFAULT_LONG_GAP_WIN_S,
    step_s: float = DEFAULT_LONG_GAP_HOP_S,
    long_gap_s: float = DEFAULT_LONG_GAP_SPLIT_S,
) -> np.ndarray:
    """单声道能量包络二值掩码；长空白窗按局部滑窗算阈值，避免后半段高能拉爆前半段。"""
    n = int(rms_ch.size)
    if n == 0:
        return np.zeros(0, dtype=bool)
    if n * frame_hop_s < long_gap_s:
        thresh = max(
            float(np.percentile(rms_ch, energy_percentile)),
            float(np.percentile(rms_ch, 20)) * 2.5,
            1e-4,
        )
        return rms_ch >= thresh
    win_frames = max(1, int(round(win_s / frame_hop_s)))
    step_frames = max(1, int(round(step_s / frame_hop_s)))
    out = np.zeros(n, dtype=bool)
    start = 0
    while start < n:
        end = min(n, start + win_frames)
        seg = rms_ch[start:end]
        thresh = max(
            float(np.percentile(seg, energy_percentile)),
            float(np.percentile(seg, 20)) * 2.5,
            1e-4,
        )
        out[start:end] |= seg >= thresh
        if end >= n:
            break
        start += step_frames
    return out


def _elastic_per_gap_limit(gap_dur: float, per_gap_limit: int | None) -> int:
    if per_gap_limit is None:
        return 3 if gap_dur >= 15.0 else 2
    return int(per_gap_limit)


def _score_candidate(
    mono_seg: np.ndarray,
    st_seg: np.ndarray | None,
    vad_model,
    sample_rate: int,
) -> tuple[float, float, float, float]:
    """返回候选段的 ``(vad_mean, vad_max, peak, rms)``。

    立体声非单声道窗对 ``M / L / R`` 三路分别局部归一化并跑 Silero，
    取 ``(vad_mean, vad_max)`` 最高的一路，避免大声水声耳覆盖轻声人声耳。
    """
    candidates_audio: list[np.ndarray] = [mono_seg]
    if st_seg is not None and st_seg.ndim == 2 and st_seg.shape[0] > 0 and st_seg.shape[1] >= 2:
        left = np.ascontiguousarray(st_seg[:, 0], dtype=np.float32)
        right = np.ascontiguousarray(st_seg[:, 1], dtype=np.float32)
        mid = np.ascontiguousarray((left + right) * 0.5, dtype=np.float32)
        candidates_audio = [mid, left, right]

    best_mean, best_max, best_peak, best_rms = -1.0, -1.0, 0.0, 0.0
    for sig in candidates_audio:
        if sig.size == 0:
            continue
        v_mean, v_max = _score_with_vad(sig, vad_model, sample_rate)
        if (v_mean, v_max) > (best_mean, best_max):
            best_mean = v_mean
            best_max = v_max
            best_peak = float(np.max(np.abs(sig)))
            best_rms = float(np.sqrt(np.mean(sig.astype(np.float64) ** 2)))
    if best_mean < 0.0:
        return 0.0, 0.0, 0.0, 0.0
    return best_mean, best_max, best_peak, best_rms


def _overlaps_any(start: float, end: float, hits: list[CoverageSpan], time_offset: float) -> bool:
    abs_s = start + time_offset
    abs_e = end + time_offset
    return any(abs_s < h.end and abs_e > h.start for h in hits)


def _detect_burst_cluster(
    *,
    audio: np.ndarray,
    st_win: np.ndarray | None,
    gap_start: float,
    gap_end: float,
    duration: float,
    gap_mask: np.ndarray,
    times: np.ndarray,
    frame_s: float,
    min_run_s: float,
    existing_hits: list[CoverageSpan],
    vad_model,
    sample_rate: int,
    time_offset: float,
    channel_masks: list[tuple[str, np.ndarray]] | None = None,
) -> CoverageSpan | None:
    eval_channels: list[tuple[str, np.ndarray]] = [*(channel_masks or []), ("M", gap_mask)]
    best_cluster: CoverageSpan | None = None
    gap_dur = max(0.1, gap_end - gap_start)

    for ch_tag, ch_mask in eval_channels:
        short_runs = [
            (s, e)
            for s, e in _runs(ch_mask, times, frame_s, 0.15, DEFAULT_BURST_MIN_RUN_S)
            if (e - s) < min_run_s and not _overlaps_any(s, e, existing_hits, time_offset)
        ]
        if len(short_runs) < DEFAULT_BURST_MIN_COUNT:
            continue
        if len(short_runs) > DEFAULT_BURST_MAX_EVAL_RUNS:
            short_runs = sorted(short_runs, key=lambda r: r[1] - r[0], reverse=True)[
                :DEFAULT_BURST_MAX_EVAL_RUNS
            ]
            short_runs.sort(key=lambda r: r[0])

        # 先逐段跑 VAD 筛出人声块，避免中间夹杂的水声/喘息块打断连续计数。
        voiced: list[tuple[float, float, float, float, float, float]] = []
        for s, e in short_runs:
            a0 = int(max(0.0, s) * sample_rate)
            a1 = int(min(duration, e) * sample_rate)
            if a1 <= a0:
                continue
            mono_seg = audio[a0:a1]
            if ch_tag in ("L", "R") and st_win is not None:
                s0 = max(0, int(round((s - gap_start) * sample_rate)))
                s1 = min(st_win.shape[0], int(round((e - gap_start) * sample_rate)))
                if s1 <= s0:
                    continue
                ch_idx = 0 if ch_tag == "L" else 1
                ch_seg = np.ascontiguousarray(st_win[s0:s1, ch_idx], dtype=np.float32)
                v_mean, v_max, peak, rms_val = _score_candidate(
                    ch_seg, None, vad_model, sample_rate
                )
            else:
                st_seg = None
                if not channel_masks and st_win is not None:
                    s0 = max(0, int(round((s - gap_start) * sample_rate)))
                    s1 = min(st_win.shape[0], int(round((e - gap_start) * sample_rate)))
                    if s1 > s0:
                        st_seg = st_win[s0:s1]
                v_mean, v_max, peak, rms_val = _score_candidate(
                    mono_seg, st_seg, vad_model, sample_rate
                )
            if v_max >= DEFAULT_BURST_MIN_VAD_MAX and v_mean >= DEFAULT_BURST_MIN_VAD_MEAN:
                voiced.append((s, e, v_mean, v_max, peak, rms_val))
        if len(voiced) < DEFAULT_BURST_MIN_COUNT:
            continue

        # 再按相邻人声块间隔 <= DEFAULT_BURST_MAX_GAP_S 聚簇。
        clusters: list[list[tuple[float, float, float, float, float, float]]] = []
        for item in voiced:
            if clusters and item[0] - clusters[-1][-1][1] <= DEFAULT_BURST_MAX_GAP_S:
                clusters[-1].append(item)
            else:
                clusters.append([item])

        for cl in clusters:
            if len(cl) < DEFAULT_BURST_MIN_COUNT:
                continue
            total_voiced = sum(item[1] - item[0] for item in cl)
            if total_voiced < DEFAULT_BURST_MIN_TOTAL_S:
                continue
            avg_mean = sum(item[2] for item in cl) / len(cl)
            max_vad = max(item[3] for item in cl)
            max_peak = max(item[4] for item in cl)
            avg_rms = sum(item[5] for item in cl) / len(cl)
            sub_spans = [
                {
                    "start": round(item[0] + time_offset, 3),
                    "end": round(item[1] + time_offset, 3),
                    "dur": round(item[1] - item[0], 2),
                    "channel": ch_tag,
                }
                for item in cl
            ]
            span = CoverageSpan(
                start=cl[0][0] + time_offset,
                end=cl[-1][1] + time_offset,
                gap_start=gap_start + time_offset,
                gap_end=gap_end + time_offset,
                peak=max_peak,
                rms=avg_rms,
                vad_mean=avg_mean,
                vad_max=max_vad,
                score=avg_mean * math.sqrt(gap_dur),
                reason="burst-cluster",
                sub_spans=sub_spans,
            )
            if best_cluster is None or span.score > best_cluster.score:
                best_cluster = span
    return best_cluster


def find_coverage_spans(
    audio: np.ndarray,
    cues,
    vad_model=None,
    *,
    sample_rate: int = SAMPLE_RATE,
    time_offset: float = 0.0,
    min_gap_s: float = DEFAULT_MIN_GAP_S,
    min_run_s: float = DEFAULT_MIN_RUN_S,
    energy_percentile: float = DEFAULT_ENERGY_PERCENTILE,
    merge_gap_s: float = DEFAULT_MERGE_GAP_S,
    max_candidates_per_gap: int = DEFAULT_MAX_CANDIDATES_PER_GAP,
    min_local_vad_mean: float = DEFAULT_MIN_LOCAL_VAD_MEAN,
    min_local_vad_max: float = DEFAULT_MIN_LOCAL_VAD_MAX,
    max_items: int | None = DEFAULT_MAX_ITEMS,
    per_gap_limit: int | None = None,
    gap_local_threshold: bool = False,
    media_path: str | Path | None = None,
    stereo_audio: np.ndarray | None = None,
) -> list[dict]:
    """返回按优先级排序的未覆盖语音段；失败/无候选时返回 []。

    ``per_gap_limit=None``（默认）按空白时长弹性决定上限（`<15s` 最多 2 条，
    `>=15s` 最多 3 条）；显式传 ``1`` 严格保留单候选旧行为；``0`` 表示不限。
    若提供 ``stereo_audio`` 或 ``media_path``（立体声源），对偏移/低相关空白窗
    启用尺度无关 L/R 能量并集与 M/L/R 三路 Silero 取优打分。
    """
    if audio is None or getattr(audio, "size", 0) == 0 or vad_model is None:
        return []
    try:
        from .rescue.stereo import probe_audio_channels
        from .rescue.variants import is_effectively_mono
        from .stereo_routing import channel_pan_and_corr, read_stereo_16k_window

        audio = np.asarray(audio, dtype=np.float32)
        duration = float(audio.size) / float(sample_rate)
        if duration <= 0:
            return []

        intervals: list[tuple[float, float]] = []
        for cue in cues or []:
            start = max(0.0, _cue_start(cue) - float(time_offset))
            end = min(duration, _cue_end(cue) - float(time_offset))
            if end > start:
                intervals.append((start, end))
        intervals.sort(key=lambda item: item[0])

        # 把重叠/包含的字幕并成一条覆盖率，避免把同一块声音算多次。
        merged_cues: list[list[float]] = []
        for start, end in intervals:
            if merged_cues and start <= merged_cues[-1][1] + 0.05:
                merged_cues[-1][1] = max(merged_cues[-1][1], end)
            else:
                merged_cues.append([start, end])

        gaps: list[tuple[float, float]] = []
        cursor = 0.0
        for start, end in merged_cues:
            if start - cursor >= min_gap_s:
                gaps.append((cursor, start))
            cursor = max(cursor, end)
        if duration - cursor >= min_gap_s:
            gaps.append((cursor, duration))
        if not gaps:
            return []

        rms, times, win_samples = _rms_envelope(audio, sample_rate)
        if rms.size == 0:
            return []
        frame_s = win_samples / float(sample_rate)
        hop_s = float(times[1] - times[0]) if times.size >= 2 else frame_s * 0.5
        global_threshold = max(
            float(np.percentile(rms, energy_percentile)),
            float(np.percentile(rms, 20)) * 2.5,
        )
        threshold = global_threshold
        if gap_local_threshold:
            all_gap_mask = np.zeros(times.shape, dtype=bool)
            for gap_start, gap_end in gaps:
                all_gap_mask |= (times >= gap_start) & (times < gap_end)
            gap_rms = rms[all_gap_mask]
            if gap_rms.size > 0:
                gap_floor = float(np.percentile(gap_rms, 20)) * 2.5
                gap_p = float(np.percentile(gap_rms, energy_percentile))
                local_threshold = max(gap_p, gap_floor, 1e-4)
                if np.isfinite(local_threshold) and local_threshold > 0:
                    threshold = min(global_threshold, local_threshold)
        if not np.isfinite(threshold) or threshold <= 0:
            return []

        has_stereo_arr = (
            stereo_audio is not None
            and np.asarray(stereo_audio).ndim == 2
            and np.asarray(stereo_audio).shape[1] >= 2
        )
        st_arr = np.asarray(stereo_audio, dtype=np.float32) if has_stereo_arr else None
        media_is_stereo = False
        if not has_stereo_arr and media_path is not None:
            media_is_stereo = probe_audio_channels(media_path) >= 2

        best: list[CoverageSpan] = []
        offset_f = float(time_offset)
        for gap_start, gap_end in gaps:
            lo = int(max(0.0, gap_start) * sample_rate)
            hi = int(min(duration, gap_end) * sample_rate)
            if hi - lo < int(min_run_s * sample_rate):
                continue
            gap_dur = max(0.1, gap_end - gap_start)
            limit_per_gap = _elastic_per_gap_limit(gap_dur, per_gap_limit)

            mask = rms >= threshold
            gap_mask = mask & (times >= gap_start) & (times < gap_end)

            # 按需获取本空白窗立体声并判断是否启用三路取优与分声道独立阈值掩码。
            active_st_win: np.ndarray | None = None
            raw_st_win: np.ndarray | None = None
            burst_channel_masks: list[tuple[str, np.ndarray]] | None = None
            if st_arr is not None:
                raw_st_win = st_arr[lo : min(hi, st_arr.shape[0])]
            elif media_is_stereo and media_path is not None:
                raw_st_win = read_stereo_16k_window(
                    media_path, gap_start + offset_f, gap_end + offset_f, target_rate=sample_rate
                )
            if raw_st_win is not None and raw_st_win.shape[0] > win_samples and raw_st_win.shape[1] >= 2:
                if not is_effectively_mono(raw_st_win):
                    pan_db, corr = channel_pan_and_corr(raw_st_win[:, 0], raw_st_win[:, 1])
                    if abs(pan_db) >= 3.0 or corr < 0.50:
                        active_st_win = raw_st_win
                        rms_l, _, _ = _rms_envelope(raw_st_win[:, 0], sample_rate)
                        rms_r, _, _ = _rms_envelope(raw_st_win[:, 1], sample_rate)
                        n_st = min(rms_l.size, rms_r.size)
                        if n_st > 0:
                            gap_idx = np.flatnonzero((times >= gap_start) & (times < gap_end))
                            n_copy = min(gap_idx.size, n_st)
                            if n_copy > 0:
                                l_hits = _channel_energy_mask(
                                    rms_l[:n_st], energy_percentile, frame_hop_s=hop_s
                                )[:n_copy]
                                r_hits = _channel_energy_mask(
                                    rms_r[:n_st], energy_percentile, frame_hop_s=hop_s
                                )[:n_copy]
                                gap_mask[gap_idx[:n_copy]] |= l_hits | r_hits
                                mask_l = np.zeros_like(gap_mask)
                                mask_r = np.zeros_like(gap_mask)
                                mask_l[gap_idx[:n_copy]] = l_hits
                                mask_r[gap_idx[:n_copy]] = r_hits
                                burst_channel_masks = [("L", mask_l), ("R", mask_r)]

            runs = _runs(gap_mask, times, frame_s, merge_gap_s, min_run_s)
            gap_hits: list[CoverageSpan] = []
            if runs:
                candidates: list[tuple[float, float, float]] = [
                    (start, end, end - start) for start, end in runs if end > start
                ]
                candidates.sort(key=lambda item: item[2], reverse=True)
                if per_gap_limit == 1:
                    pool_size = max(1, int(max_candidates_per_gap))
                else:
                    pool_size = max(
                        int(max_candidates_per_gap),
                        max(6, limit_per_gap * 2) if limit_per_gap > 0 else 16,
                    )
                candidates = candidates[:pool_size]

                for start, end, _ in candidates:
                    a0 = int(max(0.0, start) * sample_rate)
                    a1 = int(min(duration, end) * sample_rate)
                    if a1 <= a0:
                        continue
                    mono_seg = audio[a0:a1]
                    st_seg = None
                    if active_st_win is not None:
                        s0 = max(0, int(round((start - gap_start) * sample_rate)))
                        s1 = min(active_st_win.shape[0], int(round((end - gap_start) * sample_rate)))
                        if s1 > s0:
                            st_seg = active_st_win[s0:s1]
                    vad_mean, vad_max, peak, rms_val = _score_candidate(
                        mono_seg, st_seg, vad_model, sample_rate
                    )
                    if vad_mean < min_local_vad_mean or vad_max < min_local_vad_max:
                        continue
                    gap_hits.append(
                        CoverageSpan(
                            start=start + offset_f,
                            end=end + offset_f,
                            gap_start=gap_start + offset_f,
                            gap_end=gap_end + offset_f,
                            peak=peak,
                            rms=rms_val,
                            vad_mean=vad_mean,
                            vad_max=vad_max,
                            score=vad_mean * math.sqrt(gap_dur),
                        )
                    )

            if gap_hits:
                gap_hits.sort(key=lambda span: (-span.score, -span.vad_mean, -span.vad_max))
                if limit_per_gap > 0:
                    gap_hits = gap_hits[:limit_per_gap]

            # 短促人声簇（burst-cluster）：仅在单空白还有名额时追加最多 1 条。
            if limit_per_gap == 0 or len(gap_hits) < limit_per_gap:
                cluster = _detect_burst_cluster(
                    audio=audio,
                    st_win=active_st_win,
                    gap_start=gap_start,
                    gap_end=gap_end,
                    duration=duration,
                    gap_mask=gap_mask,
                    times=times,
                    frame_s=frame_s,
                    min_run_s=min_run_s,
                    existing_hits=gap_hits,
                    vad_model=vad_model,
                    sample_rate=sample_rate,
                    time_offset=offset_f,
                    channel_masks=burst_channel_masks,
                )
                if cluster is not None:
                    gap_hits.append(cluster)

            best.extend(gap_hits)

        best.sort(key=lambda span: (-span.score, -span.vad_mean, -span.vad_max))
        if max_items is None or int(max_items) <= 0:
            return [span.to_dict() for span in best]
        return [span.to_dict() for span in best[: int(max_items)]]
    except Exception:
        log.debug("覆盖审计失败（不影响转写）", exc_info=True)
        return []
