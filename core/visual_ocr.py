"""视觉画面文字（On-Screen Text）轻量分段定位与高清代表帧 OCR 纯内核。

纯内核模块，零 FastAPI / UI 依赖：
1. Stage 1（三级智能路由）：
   - `static_plateau`：按步长采样低清灰度帧，用帧差切出**背景静止**的文字卡平台段；
   - `vision_timeline`：背景持续运动时（帧差恒大于阈值），改由 macOS 原生 Apple
     Vision 逐帧识别文字块、按相邻帧文本相似度切出**每张卡的出现与隐藏**
     （算法在 `core/vision_timeline.py`，非 macOS / CI 自动跳过）；
   - `dynamic_grid`：以上都不可用时的纯 CPU 兜底（单趟加密网格 VLM 掩码，长区间分窗）；
2. Stage 2（本机 LM Studio 127.0.0.1 高清 OCR）：仅对候选段**优选代表帧**抽取无水印
   1280px 单帧送专职 OCR Prompt，过滤台标/水印/背景杂字，合并相邻同文子段；
   本机模型不可用且 Apple Vision 可用时，退化为「多帧 Apple Vision 共识选优」
   （`source="apple_vision_only"`，全程本机，零正文外泄）；
3. Stage 3（防音频碰撞）：与已有音频字幕做非重叠夹紧避让，严禁覆盖或删改已有
   **非空**口语字幕；空占位字幕块不参与避让，由
   :func:`merge_ocr_segments_into_cues` 原地替换。
"""

from __future__ import annotations

import io
import math
import re
import statistics
import unicodedata
from dataclasses import dataclass
from difflib import SequenceMatcher
from pathlib import Path
from typing import Any, Callable, Sequence

from . import ai_client, ai_vision, evidence_frames, vision_ocr_mac
from .vision_timeline import (
    TextRun,
    VisionBlock,
    VisionFrame,
    cluster_vision_text_runs,
    dedupe_overlapping_runs,
    filter_watermark_blocks,
    frames_from_scan,
    refine_run_boundaries,
)
# 只为了 `SubtitleCue` 这个数据结构：必须从**不依赖 torch** 的 `core.subtitles` 拿。
# 走 `core.transcribe` 会在 sidecar 启动时就把 torch / transformers 拉起来
# （实测 350–600 MB、7–8 秒），而这层只做缩略图与 OCR 调用，根本不需要模型。
from .subtitles import SubtitleCue

DEFAULT_STEP_S = 0.5
DEFAULT_THUMB_WIDTH = 160
DEFAULT_MAX_RANGE_S = 60.0
HARD_MAX_RANGE_S = 180.0
# 0 = 自动：按实际候选段数动态分配，上限 HARD_MAX_VLM_CALLS。
# 旧默认 6 是硬截断，30s 内 5–10 张卡的长选区会被直接砍掉后半段（实测踩过）。
DEFAULT_MAX_VLM_CALLS = 0
HARD_MAX_VLM_CALLS = 24
MIN_STATIC_DUR_S = 0.8
MIN_CUE_DUR_S = 0.4
COLLISION_PAD_S = 0.05
# 静态平台之间只要存在这么长的一段「没被静态段覆盖」，就认为动态段需要 Vision 补扫。
MIN_UNCOVERED_DYNAMIC_S = 2.0
# 单次 Vision 扫描的帧数上限：180s 选区按 0.5s 抽会有 360 帧（实测 54s，太慢），
# 这里按需放宽步长，把帧数压在 160 以内（180s → 1.125s 步长 ≈ 18s）。
VISION_MAX_FRAMES = 160
VISION_FRAME_WIDTH = 960
DYNAMIC_GRID_WINDOW_S = 10.0
DYNAMIC_GRID_SPLIT_OVER_S = 12.0

_PUNCT_SPACE_RE = re.compile(r"[\s\u3000・･\-—–_「」『』【】（）()\[\]<>《》\"'‘’“”.,!?;:。、！？；：]+")


@dataclass(frozen=True)
class StaticSegment:
    """帧差静态段候选区间（通常是标题卡、提示卡或静态字幕画面）。"""

    start: float
    end: float
    sample_at: float
    mean_diff: float
    contrast: float
    plateau_start: float
    plateau_end: float


@dataclass(frozen=True)
class OcrSegment:
    """经过高清单帧 OCR 识别出的单段画面文字。"""

    start: float
    end: float
    text: str
    lines: tuple[str, ...]
    text_kind: str
    language: str
    confidence: float
    sample_at: float
    source: str = "static_plateau"


# --------------------------------------------------------------------------- 帧像素分析（纯 CPU）


def _decode_luma(frame: bytes) -> tuple[int, int, bytes]:
    """将 PGM（P5）或常见图片字节解码为 ``(width, height, luma_bytes)``。"""
    if frame.startswith(b"P5"):
        return evidence_frames.parse_pgm_frame(frame)
    try:
        from PIL import Image
    except Exception as exc:  # pragma: no cover - 可选依赖
        raise ValueError("非 PGM 缩略图需要 Pillow 才能解码") from exc
    with Image.open(io.BytesIO(frame)) as img:
        gray = img.convert("L")
        return gray.width, gray.height, gray.tobytes()


def _frame_activity(luma: bytes) -> tuple[float, float, float]:
    """计算单帧亮度统计 ``(std, contrast_span, active_ratio)``，用于过滤纯黑/纯色空帧。"""
    n = len(luma)
    if n == 0:
        return 0.0, 0.0, 0.0
    try:
        import numpy as np  # type: ignore

        arr = np.frombuffer(luma, dtype=np.uint8)
        std = float(arr.std())
        p_lo = float(np.percentile(arr, 1.0))
        p_hi = float(np.percentile(arr, 99.5))
        median = float(np.median(arr))
        active_ratio = float(np.mean(np.abs(arr.astype(np.int16) - int(round(median))) >= 28))
        return std, max(0.0, p_hi - p_lo), active_ratio
    except Exception:
        # 轻量纯 Python 兜底（无 numpy 环境 / CI 也能跑）
        hist = [0] * 256
        total = 0
        for b in luma:
            hist[b] += 1
            total += b
        mean = total / n
        var = sum(count * ((val - mean) ** 2) for val, count in enumerate(hist) if count) / n
        std = math.sqrt(var)

        def _pct(q: float) -> int:
            target = max(1, int(math.ceil(n * q)))
            acc = 0
            for val, count in enumerate(hist):
                acc += count
                if acc >= target:
                    return val
            return 255

        p_lo = _pct(0.01)
        p_hi = _pct(0.995)
        median = _pct(0.5)
        active = sum(
            count for val, count in enumerate(hist) if count and abs(val - median) >= 28
        )
        return std, float(max(0, p_hi - p_lo)), active / n


def _is_non_blank(std: float, contrast_span: float, active_ratio: float) -> bool:
    """判断一帧是否包含可见内容（排除纯黑、纯白、纯灰过场帧）。"""
    if contrast_span < 26.0:
        return False
    return std >= 3.0 or active_ratio >= 0.0015


def _frame_pair_diff(a: bytes, b: bytes) -> tuple[float, float]:
    """计算相邻两帧的 ``(归一化平均 L1 差值, 显著变化像素占比)``。

    同时看均值差与显著变化像素占比（``|Δ| >= 18``）：
    - 普通 H.264 静止卡：均值差 < 0.003，变化像素占比 ≈ 0；
    - 黑底小白字切卡：全图均值差可能仅 0.008，但变化像素占比立刻跃升 > 0.005。
    """
    n = min(len(a), len(b))
    if n == 0:
        return 1.0, 1.0
    try:
        import numpy as np  # type: ignore

        va = np.frombuffer(a[:n], dtype=np.uint8).astype(np.int16)
        vb = np.frombuffer(b[:n], dtype=np.uint8).astype(np.int16)
        diff = np.abs(va - vb)
        mean_l1 = float(diff.mean()) / 255.0
        changed_ratio = float(np.mean(diff >= 18))
        return mean_l1, changed_ratio
    except Exception:
        total_diff = 0
        changed = 0
        for x, y in zip(a[:n], b[:n]):
            d = x - y if x >= y else y - x
            total_diff += d
            if d >= 18:
                changed += 1
        return (total_diff / n) / 255.0, changed / n


# --------------------------------------------------------------------------- Stage 1：静态段切分


def detect_static_segments(
    thumbnails: Sequence[bytes],
    timestamps: Sequence[float],
    *,
    min_duration_s: float = MIN_STATIC_DUR_S,
    static_l1_threshold: float = 0.012,
    static_changed_threshold: float = 0.005,
    max_segments: int = 8,
    window_start: float | None = None,
    window_end: float | None = None,
) -> list[StaticSegment]:
    """从低清灰度缩略图序列中检测静态平台子段（标题卡 / 提示卡 / 静帧文字）。

    - 自动过滤纯黑/纯白空帧；
    - 识别相邻帧差极低的稳定平台；
    - 向平台两侧平滑扩展淡入/淡出帧（仅沿亮度/对比度渐变且与平台相似的过渡帧），
      将起止时间戳逼近文字真实出现/消失时刻（误差通常 ≤ 0.5–1.0s）。
    """
    count = min(len(thumbnails), len(timestamps))
    if count < 2:
        return []

    ts = [float(timestamps[i]) for i in range(count)]
    decoded: list[bytes] = []
    stds: list[float] = []
    contrasts: list[float] = []
    actives: list[float] = []
    non_blank: list[bool] = []
    for i in range(count):
        _w, _h, luma = _decode_luma(thumbnails[i])
        decoded.append(luma)
        std, span, active = _frame_activity(luma)
        stds.append(std)
        contrasts.append(span)
        actives.append(active)
        non_blank.append(_is_non_blank(std, span, active))

    pair_l1: list[float] = []
    pair_chg: list[float] = []
    pair_static: list[bool] = []
    for i in range(count - 1):
        l1, chg = _frame_pair_diff(decoded[i], decoded[i + 1])
        pair_l1.append(l1)
        pair_chg.append(chg)
        pair_static.append(l1 <= static_l1_threshold and chg <= static_changed_threshold)

    # 找连续非空且内部相邻帧均静止的平台 [lo, hi]（至少包含 2 帧）
    plateaus: list[tuple[int, int]] = []
    i = 0
    while i < count - 1:
        if not non_blank[i]:
            i += 1
            continue
        if non_blank[i + 1] and pair_static[i]:
            lo = i
            hi = i + 1
            while hi + 1 < count and non_blank[hi + 1] and pair_static[hi]:
                hi += 1
            plateaus.append((lo, hi))
            i = hi + 1
        else:
            i += 1

    if not plateaus:
        return []

    # 标记每个帧归属的平台编号，防止向两侧扩淡入淡出时侵入相邻平台
    owner = [-1] * count
    for p_idx, (lo, hi) in enumerate(plateaus):
        for k in range(lo, hi + 1):
            owner[k] = p_idx

    win_lo = float(window_start) if window_start is not None else ts[0]
    win_hi = float(window_end) if window_end is not None else ts[-1]
    est_step = max(0.1, (ts[-1] - ts[0]) / max(1, count - 1))

    segments: list[StaticSegment] = []
    for p_idx, (lo, hi) in enumerate(plateaus):
        plateau_std = max(stds[lo : hi + 1])
        plateau_contrast = max(contrasts[lo : hi + 1])
        plateau_l1 = (
            sum(pair_l1[lo:hi]) / max(1, hi - lo)
            if hi > lo
            else 0.0
        )

        # 向左回溯淡入帧（最多 4 帧，仅接收非空、非其他平台且亮度接近稳态的渐显帧）
        left = lo
        for _ in range(4):
            prev_idx = left - 1
            if prev_idx < 0 or owner[prev_idx] != -1 or not non_blank[prev_idx]:
                break
            l1_to_plat, _ = _frame_pair_diff(decoded[prev_idx], decoded[lo])
            if l1_to_plat > 0.14 or stds[prev_idx] > plateau_std * 1.15:
                break
            if stds[prev_idx] < plateau_std * 0.75 or contrasts[prev_idx] < plateau_contrast * 0.75:
                break
            left = prev_idx

        # 向右延伸淡出帧（最多 4 帧）
        right = hi
        for _ in range(4):
            next_idx = right + 1
            if next_idx >= count or owner[next_idx] != -1 or not non_blank[next_idx]:
                break
            l1_to_plat, _ = _frame_pair_diff(decoded[next_idx], decoded[hi])
            if l1_to_plat > 0.14 or stds[next_idx] > plateau_std * 1.15:
                break
            if stds[next_idx] < plateau_std * 0.12 and contrasts[next_idx] < plateau_contrast * 0.2:
                break
            right = next_idx

        # 精确起止边界：与外侧最近一帧取中点（若贴边则适当外推半步并钳位到窗口）
        if left > 0:
            seg_start = 0.5 * (ts[left - 1] + ts[left])
        else:
            seg_start = max(win_lo, ts[0] - 0.5 * est_step)
        if right + 1 < count:
            seg_end = 0.5 * (ts[right] + ts[right + 1])
        else:
            seg_end = min(win_hi, ts[-1] + 0.5 * est_step)

        seg_start = round(max(win_lo, seg_start), 3)
        seg_end = round(min(win_hi, seg_end), 3)
        if seg_end - seg_start < min_duration_s:
            continue

        sample_at = round(0.5 * (ts[lo] + ts[hi]), 3)
        segments.append(
            StaticSegment(
                start=seg_start,
                end=seg_end,
                sample_at=sample_at,
                mean_diff=round(plateau_l1, 5),
                contrast=round(plateau_contrast, 2),
                plateau_start=round(ts[lo], 3),
                plateau_end=round(ts[hi], 3),
            )
        )

    if len(segments) > max_segments:
        # 优先保留时长最长的若干候选段，再按时间升序排列
        top = sorted(segments, key=lambda s: (s.end - s.start), reverse=True)[:max_segments]
        segments = sorted(top, key=lambda s: s.start)
    return segments


# --------------------------------------------------------------------------- Stage 1b：动态画面兜底


def _envelope_from_frame_indices(
    timestamps: Sequence[float],
    frame_indices: Sequence[int],
    *,
    window_start: float,
    window_end: float,
) -> list[tuple[float, float]]:
    """把 1-based 命中网格编号列表收敛为若干连续时间包络 ``[(start, end), ...]``。"""
    n = len(timestamps)
    if n == 0 or not frame_indices:
        return []
    valid = sorted({i for i in frame_indices if 1 <= i <= n})
    if not valid:
        return []
    step = (timestamps[-1] - timestamps[0]) / max(1, n - 1) if n > 1 else max(0.5, window_end - window_start)
    half = step * 0.5

    groups: list[list[int]] = []
    for idx in valid:
        if groups and idx == groups[-1][-1] + 1:
            groups[-1].append(idx)
        else:
            groups.append([idx])

    bounds: list[tuple[float, float]] = []
    for grp in groups:
        t0 = float(timestamps[grp[0] - 1])
        t1 = float(timestamps[grp[-1] - 1])
        s = round(max(window_start, t0 - half), 3)
        e = round(min(window_end, t1 + half), 3)
        if e > s:
            bounds.append((s, e))
    return bounds


def refine_dynamic_text_bounds(
    cfg: ai_client.AiConfig,
    media: str | Path,
    start: float,
    end: float,
    *,
    text_frames_hint: Sequence[int] | None = None,
    hint_timestamps: Sequence[float] | None = None,
    grid_frames: int = 6,
    duration: float | None = None,
    allow_remote: bool = False,
    cancel=None,
    on_exchange: Callable[[dict[str, Any]], None] | None = None,
) -> list[tuple[float, float]]:
    """动态画面无静态平台时的兜底定位：用单趟加密网格 VLM 返回 ``text_frames`` 掩码收敛边界。"""
    search_start = max(0.0, float(start))
    search_end = max(search_start, float(end))
    if search_end - search_start < MIN_CUE_DUR_S:
        return []

    # 若上游初筛已给出 text_frames，先缩窄待精扫包络
    if text_frames_hint and hint_timestamps:
        narrowed = _envelope_from_frame_indices(
            hint_timestamps,
            text_frames_hint,
            window_start=search_start,
            window_end=search_end,
        )
        if narrowed:
            search_start = narrowed[0][0]
            search_end = narrowed[-1][1]

    count = max(4, min(9, int(grid_frames)))
    timestamps, _grid, jpegs = evidence_frames.extract_range_frames(
        media,
        start=search_start,
        end=search_end,
        count=count,
        grid=True,
        max_width=ai_vision.MAX_EDGE_LIMIT,
        duration=duration,
    )
    res = ai_vision.analyze_frames(
        cfg,
        jpegs,
        question_kind="scene_text",
        start=search_start,
        end=search_end,
        frame_count=len(timestamps),
        timestamps=timestamps,
        sensitive=True,
        allow_remote=allow_remote,
        cancel=cancel,
        on_exchange=on_exchange,
        trace_meta={"stage": "dynamic_bounds", "frames": len(timestamps)},
    )
    if not res.get("has_onscreen_text"):
        return []
    hit_frames = res.get("text_frames") or []
    if hit_frames:
        return _envelope_from_frame_indices(
            timestamps,
            hit_frames,
            window_start=search_start,
            window_end=search_end,
        )
    return [(round(search_start, 3), round(search_end, 3))]


# --------------------------------------------------------------------------- Stage 2 & 3：合并与防碰撞


def _norm_ocr_text(text: str) -> str:
    s = unicodedata.normalize("NFKC", text or "").lower()
    return _PUNCT_SPACE_RE.sub("", s)


def _text_similarity(a: str, b: str) -> float:
    na = _norm_ocr_text(a)
    nb = _norm_ocr_text(b)
    if not na or not nb:
        return 0.0
    if na == nb:
        return 1.0
    return SequenceMatcher(None, na, nb).ratio()


def merge_adjacent_ocr_segments(
    segments: Sequence[OcrSegment],
    *,
    max_gap_s: float = 0.8,
    min_similarity: float = 0.90,
) -> list[OcrSegment]:
    """过滤无效水印段，并将时间紧邻且正文一致的重复识别子段合并为单段。"""
    valid = [
        seg
        for seg in segments
        if seg.text_kind != "none" and seg.text.strip() and seg.end > seg.start
    ]
    if not valid:
        return []
    valid.sort(key=lambda s: (s.start, s.end))

    merged: list[OcrSegment] = [valid[0]]
    for cur in valid[1:]:
        prev = merged[-1]
        gap = cur.start - prev.end
        if gap <= max_gap_s and _text_similarity(prev.text, cur.text) >= min_similarity:
            # 优先保留置信度更高（置信度接近时保留更完整）的文本
            keep_cur = (
                cur.confidence > prev.confidence + 0.03
                or (abs(cur.confidence - prev.confidence) <= 0.03 and len(cur.text) > len(prev.text))
            )
            chosen = cur if keep_cur else prev
            merged[-1] = OcrSegment(
                start=min(prev.start, cur.start),
                end=max(prev.end, cur.end),
                text=chosen.text,
                lines=chosen.lines,
                text_kind=chosen.text_kind,
                language=chosen.language,
                confidence=round(max(prev.confidence, cur.confidence), 3),
                sample_at=chosen.sample_at,
                source=prev.source,
            )
        else:
            merged.append(cur)
    return merged


def _subtract_busy_intervals(
    start: float,
    end: float,
    busy: Sequence[tuple[float, float]],
) -> list[tuple[float, float]]:
    """从 ``[start, end]`` 中扣除所有忙碌区间，返回按时间排序的剩余空闲子区间。"""
    pieces = [(start, end)]
    for b0, b1 in busy:
        if b1 <= start or b0 >= end:
            continue
        next_pieces: list[tuple[float, float]] = []
        for p0, p1 in pieces:
            if b1 <= p0 or b0 >= p1:
                next_pieces.append((p0, p1))
                continue
            if b0 > p0:
                next_pieces.append((p0, b0))
            if b1 < p1:
                next_pieces.append((b1, p1))
        pieces = next_pieces
        if not pieces:
            break
    return pieces


def build_non_overlapping_cues(
    segments: Sequence[OcrSegment],
    existing_cues: Sequence[SubtitleCue],
    *,
    prefix: str = "",
    min_duration_s: float = MIN_CUE_DUR_S,
    pad_s: float = COLLISION_PAD_S,
) -> tuple[list[dict[str, Any]], int]:
    """将画面文字段避让已有音频字幕后转换为可安全入轨的字幕条目。

    严禁覆盖或删改已有**非空**音频字幕：
    - 若与已有字幕存在边界微重叠，向空档内缩 ``pad_s``（默认 0.05s）；
    - 若完全被已有音频字幕覆盖或避让后不足 ``min_duration_s``，丢弃该候选并计入冲突跳过数；
    - 多个画面文字之间亦保持严格单调不重叠。

    **空占位块（``text.strip() == ""``）不算忙碌区间**：用户「先拉一条空字幕块盖住
    整段、再点画面文字」是设计内的用法（2026-12-14 实测踩过：不过滤空块时
    `_subtract_busy_intervals` 扣完为空，全部识别结果被计成 `skipped_collisions`，
    最终 `inserted == 0`，看起来像「识别不出来」）。空块由
    :func:`merge_ocr_segments_into_cues` 原地替换。

    返回 ``(ready_entries, skipped_collisions)``。
    """
    busy = sorted(
        (max(0.0, float(c.start) - pad_s), float(c.end) + pad_s)
        for c in existing_cues
        if float(c.end) > float(c.start) and str(c.text or "").strip()
    )
    prefix_str = str(prefix or "")
    entries: list[dict[str, Any]] = []
    skipped = 0

    for seg in sorted(segments, key=lambda s: (s.start, s.end)):
        if seg.text_kind == "none" or not seg.text.strip():
            continue
        free = _subtract_busy_intervals(seg.start, seg.end, busy)
        viable = [(round(a, 3), round(b, 3)) for a, b in free if (b - a) >= min_duration_s]
        if not viable:
            skipped += 1
            continue
        # 若长提示卡被中间口语切开，取最长空闲段避免同一条文字重复插入
        best_start, best_end = max(viable, key=lambda pair: pair[1] - pair[0])
        if entries and best_start < entries[-1]["end"]:
            best_start = round(entries[-1]["end"] + pad_s, 3)
            if best_end - best_start < min_duration_s:
                skipped += 1
                continue
        final_text = f"{prefix_str}{seg.text.strip()}" if prefix_str else seg.text.strip()
        entries.append(
            {
                "start": best_start,
                "end": best_end,
                "text": final_text,
                "lines": list(seg.lines),
                "text_kind": seg.text_kind,
                "language": seg.language,
                "confidence": round(seg.confidence, 3),
                "sample_at": round(seg.sample_at, 3),
                "source": seg.source,
                "char_count": len(final_text),
                "line_count": len(seg.lines) or 1,
            }
        )
        # 刚产出的条也加入忙碌集合，确保后续候选不互相撞车
        busy.append((max(0.0, best_start - pad_s), best_end + pad_s))
        busy.sort()
    return entries, skipped


def merge_ocr_segments_into_cues(
    existing_cues: Sequence[SubtitleCue],
    raw_segments: Sequence[Any],
    *,
    range_start: float,
    range_end: float,
    replace_empty_cues: bool = True,
    min_overlap_s: float = 0.05,
) -> tuple[list[SubtitleCue], dict[int, int], int]:
    """把识别出的画面文字并入现有字幕轨，并「原地替换」选区内被清空的占位块。

    ``raw_segments`` 是 ``extract_onscreen_text_segments`` 产出的条目（dict 或
    :class:`OcrSegment` 均可，只读 ``start`` / ``end`` / ``text``）。

    返回 ``(merged_cues, inserted_indices, replaced_empty_cues)``：
    - ``merged_cues``：按 ``(start, end)`` 排序后的整表，可直接交给
      ``session.replace_review(..., keep_translations=True)``；
    - ``inserted_indices``：``{raw_segments 下标: 1 基条号}``，供响应体回填 ``cue_index``；
    - ``replaced_empty_cues``：被替换掉的空占位块数量。

    **只在真的识别到内容时才删空块**：``raw_segments`` 为空时原样保留所有空占位块
    ——用户手拉的占位块是他自己的时间轴草稿，不能因为一次「没认出来」就消失。
    """
    def _field(seg: Any, name: str) -> Any:
        return seg.get(name) if isinstance(seg, dict) else getattr(seg, name, None)

    new_cues: list[tuple[int, SubtitleCue]] = []
    for idx, seg in enumerate(raw_segments):
        text = str(_field(seg, "text") or "")
        if not text.strip():
            continue
        new_cues.append(
            (
                idx,
                SubtitleCue(
                    start=float(_field(seg, "start") or 0.0),
                    end=float(_field(seg, "end") or 0.0),
                    text=text,
                ),
            )
        )

    kept: list[SubtitleCue] = []
    replaced = 0
    for cue in existing_cues:
        overlap = min(float(cue.end), float(range_end)) - max(float(cue.start), float(range_start))
        if replace_empty_cues and new_cues and not str(cue.text or "").strip() and overlap >= min_overlap_s:
            replaced += 1
            continue
        kept.append(cue)

    tagged: list[tuple[SubtitleCue, int | None]] = [(cue, None) for cue in kept]
    tagged.extend((cue, idx) for idx, cue in new_cues)
    tagged.sort(key=lambda pair: (float(pair[0].start), float(pair[0].end)))
    merged = [pair[0] for pair in tagged]
    inserted = {idx: pos for pos, (_cue, idx) in enumerate(tagged, start=1) if idx is not None}
    return merged, inserted, replaced


# --------------------------------------------------------------------------- 全链路编排


def vision_fallback_available() -> bool:
    """本机能否用「Apple Vision 多帧共识」在**没有 VLM** 时兜底出条。"""
    return vision_ocr_mac.is_available()


def _has_uncovered_dynamic_gap(
    segments: Sequence[StaticSegment],
    window_start: float,
    window_end: float,
    *,
    min_gap: float = MIN_UNCOVERED_DYNAMIC_S,
) -> bool:
    """静态段之间（或两侧）是否还有 ``>= min_gap`` 的动态画面没被覆盖。

    这是 Stage 1 三级路由的判据：只有「几乎全是静态平台」时才走 `static_plateau`；
    一旦有 2 秒以上的连续动态段，就必须交给 Apple Vision 逐帧扫（或网格兜底）。
    """
    if not segments:
        return True
    cursor = window_start
    for seg in sorted(segments, key=lambda s: s.start):
        if seg.start - cursor >= min_gap:
            return True
        cursor = max(cursor, seg.end)
    return (window_end - cursor) >= min_gap


def _static_candidates(
    segments: Sequence[StaticSegment],
    timestamps: Sequence[float],
    thumbs: Sequence[bytes],
) -> list[tuple[float, float, float, str, bytes | None, str | None, tuple[str, ...] | None]]:
    """把静态平台段转成候选，并挂上最靠近 ``sample_at`` 的缩略图做像素级去重。"""
    decoded: list[bytes] = []
    for raw in thumbs:
        try:
            decoded.append(_decode_luma(raw)[2])
        except Exception:
            decoded.append(b"")
    out: list[tuple[float, float, float, str, bytes | None, str | None, tuple[str, ...] | None]] = []
    for seg in segments:
        rep_luma: bytes | None = None
        if timestamps and decoded:
            nearest = min(range(len(timestamps)), key=lambda i: abs(timestamps[i] - seg.sample_at))
            rep_luma = decoded[nearest] or None
        out.append((seg.start, seg.end, seg.sample_at, "static_plateau", rep_luma, None, None))
    return out


def _measure_frame_text_contrast(
    jpeg_path: Path, blocks: Sequence[VisionBlock]
) -> float | None:
    """逐块测量文字区域局部亮度对比度（``p99 - p5``）并取中位数；失败静默返回 None。"""
    if not blocks:
        return None
    try:
        import numpy as np  # type: ignore
        from PIL import Image

        with Image.open(jpeg_path) as raw:
            arr = np.asarray(raw.convert("L"), dtype=np.uint8)
        H, W = arr.shape
        if H == 0 or W == 0:
            return None
        pad_x = max(2, int(0.02 * W))
        pad_y = max(2, int(0.02 * H))
        vals: list[float] = []
        for b in blocks:
            top = max(0, min(H, int((1.0 - (b.y + b.h)) * H) - pad_y))
            bottom = max(0, min(H, int((1.0 - b.y) * H) + pad_y))
            left = max(0, min(W, int(b.x * W) - pad_x))
            right = max(0, min(W, int((b.x + b.w) * W) + pad_x))
            if bottom <= top or right <= left:
                continue
            sub = arr[top:bottom, left:right]
            if sub.size == 0:
                continue
            vals.append(float(np.percentile(sub, 99) - np.percentile(sub, 5)))
        if not vals:
            return None
        return float(statistics.median(vals))
    except Exception:
        return None


def _probe_vision_frames(
    media: str | Path,
    timestamps: Sequence[float],
    *,
    duration: float | None,
    cancel=None,
) -> list[VisionFrame]:
    """边界精修用的探针：每个时间点抽 ±0.25s / 0.125s 步长的几帧做一次识别。"""
    out: list[VisionFrame] = []
    for ts in timestamps:
        with evidence_frames.extract_scan_jpegs(
            media,
            max(0.0, float(ts) - 0.25),
            float(ts) + 0.25,
            step_s=0.125,
            width=VISION_FRAME_WIDTH,
            duration=duration,
        ) as (pts, paths):
            if not pts:
                continue
            scan = vision_ocr_mac.scan_frames_dir(paths[0].parent, cancel_event=cancel)
            out.extend(frames_from_scan(pts, scan, [p.name for p in paths]))
    return out


def _vision_timeline_runs(
    media: str | Path,
    s0: float,
    s1: float,
    *,
    step_s: float,
    duration: float | None,
    cancel=None,
    refine_boundaries: bool = False,
) -> list[TextRun]:
    """Apple Vision 逐帧扫描 → 水印过滤 → 时序聚类（可选边界精修）。"""
    span = s1 - s0
    eff_step = max(float(step_s), span / float(VISION_MAX_FRAMES))
    with evidence_frames.extract_scan_jpegs(
        media,
        s0,
        s1,
        step_s=eff_step,
        width=VISION_FRAME_WIDTH,
        duration=duration,
    ) as (timestamps, paths):
        if not timestamps:
            return []
        scan = vision_ocr_mac.scan_frames_dir(paths[0].parent, cancel_event=cancel)
        frames = frames_from_scan(timestamps, scan, [p.name for p in paths])
        clean = filter_watermark_blocks(frames)
        measured: list[VisionFrame] = []
        for frame, path in zip(clean, paths):
            c = _measure_frame_text_contrast(path, frame.blocks) if frame.blocks else None
            measured.append(VisionFrame(timestamp=frame.timestamp, blocks=frame.blocks, contrast=c))
    runs = cluster_vision_text_runs(
        measured,
        window_start=s0,
        window_end=s1,
        step_s=eff_step,
    )
    if refine_boundaries and runs:
        runs = refine_run_boundaries(
            runs[:8],
            lambda pts: _probe_vision_frames(media, pts, duration=duration, cancel=cancel),
            window_start=s0,
            window_end=s1,
        )
    return dedupe_overlapping_runs(runs)


def _dynamic_grid_bounds(
    cfg: ai_client.AiConfig,
    media: str | Path,
    s0: float,
    s1: float,
    *,
    text_frames_hint: Sequence[int] | None,
    hint_timestamps: Sequence[float] | None,
    duration: float | None,
    allow_remote: bool,
    cancel,
    on_exchange: Callable[[dict[str, Any]], None] | None,
) -> tuple[int, list[tuple[float, float]]]:
    """纯 CPU 网格兜底：超过 12s 的区间按 10s 分窗扫，不再把 30s 压成 6 帧。

    返回 ``(消耗的 VLM 次数, 候选包络列表)``。
    """
    if s1 - s0 <= DYNAMIC_GRID_SPLIT_OVER_S:
        bounds = refine_dynamic_text_bounds(
            cfg,
            media,
            s0,
            s1,
            text_frames_hint=text_frames_hint,
            hint_timestamps=hint_timestamps,
            duration=duration,
            allow_remote=allow_remote,
            cancel=cancel,
            on_exchange=on_exchange,
        )
        return 1, bounds

    calls = 0
    bounds: list[tuple[float, float]] = []
    cursor = s0
    while cursor < s1 - 0.2:
        win_end = min(s1, cursor + DYNAMIC_GRID_WINDOW_S)
        bounds.extend(
            refine_dynamic_text_bounds(
                cfg,
                media,
                cursor,
                win_end,
                duration=duration,
                allow_remote=allow_remote,
                cancel=cancel,
                on_exchange=on_exchange,
            )
        )
        calls += 1
        cursor = win_end
    return calls, bounds


def extract_onscreen_text_segments(
    cfg: ai_client.AiConfig,
    media: str | Path,
    *,
    start: float,
    end: float,
    existing_cues: Sequence[SubtitleCue] = (),
    duration: float | None = None,
    step_s: float = DEFAULT_STEP_S,
    thumb_width: int = DEFAULT_THUMB_WIDTH,
    max_vlm_calls: int = DEFAULT_MAX_VLM_CALLS,
    max_edge: int = ai_vision.OCR_DEFAULT_MAX_EDGE,
    prefix: str = "",
    allow_remote: bool = False,
    text_frames_hint: Sequence[int] | None = None,
    hint_timestamps: Sequence[float] | None = None,
    allow_vision_only_fallback: bool = True,
    refine_boundaries: bool = False,
    cancel=None,
    on_exchange: Callable[[dict[str, Any]], None] | None = None,
    use_vlm: bool = True,
) -> dict[str, Any]:
    """在 ``[start, end]`` 内执行完整的「定位 → 高清单帧 OCR → 合并 → 防碰撞」纯内核流程。

    ``max_vlm_calls=0``（默认）表示**自动**：按实际候选段数分配，上限
    :data:`HARD_MAX_VLM_CALLS`；显式传 ``1..24`` 时按调用方上限执行，超出时
    ``truncated_by_budget=True``（前端提示缩小区间补提）。
    ``use_vlm=False`` 时仅走 Apple Vision 多帧共识极速直出（零 VLM 调用，需要本机 Apple Vision 可用）。

    注意：返回结果中包含完整 ``text`` / ``lines``，仅供本机 Sidecar 入轨与本机留痕使用；
    服务端在 ``sensitive=True`` 模式下外返前必须经过 :func:`ai_vision.redact_ocr_segment` 脱敏。
    """
    s0 = max(0.0, float(start))
    s1 = max(s0, float(end))
    if duration is not None and duration > 0:
        s1 = min(s1, float(duration))
    span = s1 - s0
    if span <= 0.1:
        raise ValueError(f"时间区间不合法：{s0:.2f}s – {s1:.2f}s")
    if span > HARD_MAX_RANGE_S:
        raise ValueError(
            f"单次视觉文字提取区间过长（{span:.1f}s > {HARD_MAX_RANGE_S:.0f}s），请分段执行"
        )

    if not use_vlm:
        if not vision_ocr_mac.is_available():
            raise ValueError("use_vlm=False 需要本机 Apple Vision（kikusub-vision-ocr 不可用）")
        runs = _vision_timeline_runs(
            media,
            s0,
            s1,
            step_s=step_s,
            duration=duration,
            cancel=cancel,
            refine_boundaries=refine_boundaries,
        )
        raw_ocr = [
            OcrSegment(
                start=r.start,
                end=r.end,
                text=r.consensus_text,
                lines=r.consensus_lines or (r.consensus_text,),
                text_kind="notice",
                language="unknown",
                confidence=r.avg_confidence,
                sample_at=r.sample_at,
                source="apple_vision_only",
            )
            for r in runs
            if r.consensus_text.strip()
        ]
        merged = merge_adjacent_ocr_segments(raw_ocr)
        cues, skipped_collisions = build_non_overlapping_cues(
            merged, existing_cues, prefix=prefix
        )
        return {
            "mode": "vision_timeline",
            "vision_runs": len(runs),
            "thumbnails_sampled": 0,
            "candidates_detected": len(runs),
            "candidates_checked": 0,
            "vlm_calls": 0,
            "truncated_by_budget": False,
            "vlm_verified": False,
            "merged_count": len(merged),
            "skipped_collisions": skipped_collisions,
            "segments": cues,
        }

    auto_budget = int(max_vlm_calls) <= 0
    budget = (
        HARD_MAX_VLM_CALLS
        if auto_budget
        else max(1, min(HARD_MAX_VLM_CALLS, int(max_vlm_calls)))
    )
    vlm_calls = 0

    # Stage 1：低清灰度缩略图帧差静态分段（纯 CPU，~0.3s）
    timestamps, thumbs = evidence_frames.sample_thumbnails(
        media,
        s0,
        s1,
        step_s=step_s,
        width=thumb_width,
        duration=duration,
    )
    static_segs = detect_static_segments(
        thumbs,
        timestamps,
        max_segments=budget,
        window_start=s0,
        window_end=s1,
    )

    candidates: list[tuple[float, float, float, str, bytes | None, str | None, tuple[str, ...] | None]] = []
    mode = "static_plateau"
    vision_run_count = 0
    static_candidates = _static_candidates(static_segs, timestamps, thumbs)

    if static_candidates and not _has_uncovered_dynamic_gap(static_segs, s0, s1):
        # 快路径：几乎整段都是静态平台，行为与旧版完全一致（不退化）
        candidates = static_candidates
    else:
        if vision_ocr_mac.is_available():
            runs = _vision_timeline_runs(
                media,
                s0,
                s1,
                step_s=step_s,
                duration=duration,
                cancel=cancel,
                refine_boundaries=refine_boundaries,
            )
            if runs:
                mode = "vision_timeline"
                vision_run_count = len(runs)
                candidates = [
                    (r.start, r.end, r.sample_at, "vision_timeline", None, r.consensus_text, r.consensus_lines)
                    for r in runs
                ]
        if not candidates and static_candidates:
            # Vision 不可用 / 没扫出字，但静态平台有：沿用静态候选（比网格准）
            candidates = static_candidates
        elif not candidates:
            mode = "dynamic_grid"
            grid_calls, bounds = _dynamic_grid_bounds(
                cfg,
                media,
                s0,
                s1,
                text_frames_hint=text_frames_hint,
                hint_timestamps=hint_timestamps,
                duration=duration,
                allow_remote=allow_remote,
                cancel=cancel,
                on_exchange=on_exchange,
            )
            vlm_calls += grid_calls
            for b0, b1 in bounds:
                candidates.append(
                    (b0, b1, round(0.5 * (b0 + b1), 3), "dynamic_grid", None, None, None)
                )

    # Stage 2：对每个候选段抽无水印高清单帧执行专职 OCR（同次内对像素等价候选复用结果）
    raw_ocr: list[OcrSegment] = []
    ocr_edge = ai_vision.clamp_ocr_max_edge(max_edge)
    checked = 0
    truncated = False
    vision_only_used = False
    seen_luma_cache: list[tuple[bytes, dict[str, Any]]] = []
    for c_start, c_end, sample_at, src, rep_luma, fallback_text, fallback_lines in candidates:
        res: dict[str, Any] | None = None
        if rep_luma:
            for cached_luma, cached_res in seen_luma_cache:
                if len(cached_luma) == len(rep_luma):
                    l1, chg = _frame_pair_diff(cached_luma, rep_luma)
                    if l1 <= 0.004 and chg <= 0.002:
                        res = cached_res
                        break
        if res is None:
            if vlm_calls >= budget:
                truncated = True
                break
            checked += 1
            vlm_calls += 1
            jpeg = evidence_frames.extract_single_frame_jpeg(
                media,
                sample_at,
                max_edge=ocr_edge,
                duration=duration,
            )
            try:
                res = ai_vision.extract_frame_text(
                    cfg,
                    jpeg,
                    at=sample_at,
                    allow_remote=allow_remote,
                    max_edge=ocr_edge,
                    cancel=cancel,
                    on_exchange=on_exchange,
                    trace_meta={
                        "stage": "ocr_frame",
                        "candidate_start": c_start,
                        "candidate_end": c_end,
                        "sample_at": sample_at,
                        "source": src,
                    },
                )
            except (ai_client.AiError, ai_vision.VisionParseError):
                # 离线降级：本机模型没起 / 缺 mmproj 时不再 422 阻断用户，
                # 用 Apple Vision 多帧共识直接出条（source 标注清楚，前端提示未精校）。
                if not (allow_vision_only_fallback and fallback_text):
                    raise
                res = None
            if rep_luma and res is not None:
                seen_luma_cache.append((rep_luma, res))
        if res is None:
            if fallback_text:
                vision_only_used = True
                raw_ocr.append(
                    OcrSegment(
                        start=c_start,
                        end=c_end,
                        text=fallback_text,
                        lines=fallback_lines or (fallback_text,),
                        text_kind="notice",
                        language="unknown",
                        confidence=0.0,
                        sample_at=sample_at,
                        source="apple_vision_only",
                    )
                )
            continue
        if not res.get("has_meaningful_text"):
            continue
        raw_ocr.append(
            OcrSegment(
                start=c_start,
                end=c_end,
                text=str(res.get("text") or ""),
                lines=tuple(res.get("lines") or ()),
                text_kind=str(res.get("text_kind") or "none"),
                language=str(res.get("language") or "unknown"),
                confidence=float(res.get("confidence", 0.0)),
                sample_at=sample_at,
                source=src,
            )
        )

    merged = merge_adjacent_ocr_segments(raw_ocr)
    cues, skipped_collisions = build_non_overlapping_cues(
        merged,
        existing_cues,
        prefix=prefix,
    )
    return {
        "mode": mode,
        "vision_runs": vision_run_count,
        "thumbnails_sampled": len(thumbs),
        "candidates_detected": len(candidates),
        "candidates_checked": checked,
        "vlm_calls": vlm_calls,
        "truncated_by_budget": truncated,
        "vlm_verified": not vision_only_used,
        "merged_count": len(merged),
        "skipped_collisions": skipped_collisions,
        "segments": cues,
    }
