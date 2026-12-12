"""视觉画面文字（On-Screen Text）轻量分段定位与高清代表帧 OCR 纯内核。

纯内核模块，零 FastAPI / UI 依赖：
1. Stage 1（纯 CPU + ffmpeg 缩略图）：按步长采样低清灰度帧，利用帧差与有效对比度切出静态
   文字卡/提示卡平台段，并沿淡入淡出边缘回扩锁定精确起止边界；无静态平台时回退到单趟加密
   网格 VLM 掩码定位；
2. Stage 2（本机 LM Studio 127.0.0.1 高清 OCR）：仅对候选子段中点抽取无水印 1280px 单帧
   送专职 OCR Prompt，过滤台标/水印/背景杂字，合并相邻同文子段；
3. Stage 3（防音频碰撞）：与已有音频字幕做非重叠夹紧避让，严禁覆盖或删改已有口语字幕。
"""

from __future__ import annotations

import io
import math
import re
import unicodedata
from dataclasses import dataclass
from difflib import SequenceMatcher
from pathlib import Path
from typing import Any, Callable, Sequence

from . import ai_client, ai_vision, evidence_frames
# 只为了 `SubtitleCue` 这个数据结构：必须从**不依赖 torch** 的 `core.subtitles` 拿。
# 走 `core.transcribe` 会在 sidecar 启动时就把 torch / transformers 拉起来
# （实测 350–600 MB、7–8 秒），而这层只做缩略图与 OCR 调用，根本不需要模型。
from .subtitles import SubtitleCue

DEFAULT_STEP_S = 0.5
DEFAULT_THUMB_WIDTH = 160
DEFAULT_MAX_RANGE_S = 60.0
HARD_MAX_RANGE_S = 180.0
DEFAULT_MAX_VLM_CALLS = 6
MIN_STATIC_DUR_S = 0.8
MIN_CUE_DUR_S = 0.4
COLLISION_PAD_S = 0.05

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

        # 向左回溯淡入帧（最多 4 帧，仅接收非空、非其他平台且与平台相似的渐显帧）
        left = lo
        for _ in range(4):
            prev_idx = left - 1
            if prev_idx < 0 or owner[prev_idx] != -1 or not non_blank[prev_idx]:
                break
            l1_to_plat, _ = _frame_pair_diff(decoded[prev_idx], decoded[lo])
            if l1_to_plat > 0.14 or stds[prev_idx] > plateau_std * 1.15:
                break
            if stds[prev_idx] < plateau_std * 0.12 and contrasts[prev_idx] < plateau_contrast * 0.2:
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

    严禁覆盖或删改已有音频字幕：
    - 若与已有字幕存在边界微重叠，向空档内缩 ``pad_s``（默认 0.05s）；
    - 若完全被已有音频字幕覆盖或避让后不足 ``min_duration_s``，丢弃该候选并计入冲突跳过数；
    - 多个画面文字之间亦保持严格单调不重叠。
    返回 ``(ready_entries, skipped_collisions)``。
    """
    busy = sorted(
        (max(0.0, float(c.start) - pad_s), float(c.end) + pad_s)
        for c in existing_cues
        if float(c.end) > float(c.start)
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


# --------------------------------------------------------------------------- 全链路编排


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
    cancel=None,
    on_exchange: Callable[[dict[str, Any]], None] | None = None,
) -> dict[str, Any]:
    """在 ``[start, end]`` 内执行完整的「帧差定位 → 高清单帧 OCR → 合并 → 防碰撞」纯内核流程。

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

    budget = max(1, min(12, int(max_vlm_calls)))
    vlm_calls = 0

    # Stage 1：低清灰度缩略图帧差静态分段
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

    candidates: list[tuple[float, float, float, str, bytes | None]] = []
    mode = "static_plateau"
    if static_segs:
        # 把每个静态平台最靠近 sample_at 的缩略图一并挂上，用于同次调用内像素级去重（避免重复识别相同黑场/过场）
        decoded_thumbs: list[bytes] = []
        for raw_t in thumbs:
            try:
                decoded_thumbs.append(_decode_luma(raw_t)[2])
            except Exception:
                decoded_thumbs.append(b"")
        for seg in static_segs:
            rep_luma: bytes | None = None
            if timestamps and decoded_thumbs:
                nearest_idx = min(
                    range(len(timestamps)),
                    key=lambda idx: abs(timestamps[idx] - seg.sample_at),
                )
                rep_luma = decoded_thumbs[nearest_idx] or None
            candidates.append((seg.start, seg.end, seg.sample_at, "static_plateau", rep_luma))
    else:
        mode = "dynamic_grid"
        if vlm_calls < budget:
            vlm_calls += 1
            dyn_bounds = refine_dynamic_text_bounds(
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
            for b0, b1 in dyn_bounds:
                candidates.append((b0, b1, round(0.5 * (b0 + b1), 3), "dynamic_grid", None))

    # Stage 2：对每个候选子段抽无水印高清单帧执行专职 OCR（同次内对像素等价候选复用结果）
    raw_ocr: list[OcrSegment] = []
    ocr_edge = ai_vision.clamp_ocr_max_edge(max_edge)
    checked = 0
    seen_luma_cache: list[tuple[bytes, dict[str, Any]]] = []
    for c_start, c_end, sample_at, src, rep_luma in candidates:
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
                break
            checked += 1
            vlm_calls += 1
            jpeg = evidence_frames.extract_single_frame_jpeg(
                media,
                sample_at,
                max_edge=ocr_edge,
                duration=duration,
            )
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
            if rep_luma:
                seen_luma_cache.append((rep_luma, res))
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
        "thumbnails_sampled": len(thumbs),
        "candidates_detected": len(candidates),
        "candidates_checked": checked,
        "vlm_calls": vlm_calls,
        "merged_count": len(merged),
        "skipped_collisions": skipped_collisions,
        "segments": cues,
    }
