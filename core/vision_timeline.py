"""动态实拍画面文字的时序切分纯算法（Apple Vision 块 → 文字卡时间轴）。

纯内核模块：零 FastAPI / torch / 平台依赖，Linux / CI 全量单测覆盖。

为什么需要它：`core/visual_ocr.py` 的静态平台帧差法只认「背景不动」的文字卡。
连续运动镜头里叠 5 张解说卡时，全帧帧差恒大于阈值，算法退化成「6 帧网格 + 一整段
包络」，30 秒只吐 1 条且时间全错（实测 `HJMO-501-U.mp4` 04:59–05:29）。

这里的算法不依赖背景是否静止，只看**文字块自身**是否在相邻帧里是同一句：
1. :func:`filter_watermark_blocks` —— 剔掉角标 / 台标 / 编码水印，保住正文与硬字幕；
2. :func:`cluster_vision_text_runs` —— 按相邻帧文本相似度切出每张卡的出现 / 隐藏；
3. :func:`refine_run_boundaries` —— 可选把边界从 ±0.25s 收窄到 ±0.125s；
4. :func:`pick_representative_timestamp` —— 段内选最优代表帧（不再盲抽中点）。

坐标约定与 Apple Vision 一致：``x`` / ``y`` 为归一化左下原点，``y`` 向上。
所以「顶部」是 ``y`` 接近 1，「底部」是 ``y`` 接近 0。
"""

from __future__ import annotations

import re
import statistics
import unicodedata
from dataclasses import dataclass, replace
from difflib import SequenceMatcher
from typing import Callable, Iterable, Sequence

DEFAULT_SIM_THRESHOLD = 0.55
BRIDGE_SIM_THRESHOLD = 0.62
GRID_BUCKETS = 12
WATERMARK_FRAME_RATIO = 0.40
WATERMARK_MIN_FRAMES = 6
CORNER_TOP_Y = 0.82
CORNER_BOTTOM_Y = 0.14
SMALL_BLOCK_H = 0.05
TINY_BLOCK_H = 0.032
PROTECT_BLOCK_H = 0.055
PROTECT_BAR_W = 0.25
LINE_TOL = 0.03

_CJK_CHAR_RE = re.compile(
    r"[\u3000-\u303f\u3040-\u30ff\u3400-\u4dbf\u4e00-\u9fff\uf900-\ufaff\uff00-\uffef]"
)
_PUNCT_SPACE_RE = re.compile(r"[\s\u3000・･\-—–_「」『』【】（）()\[\]<>《》\"'‘’“”.,!?;:。、！？；：]+")
_WATERMARK_TEXT_RE = re.compile(
    r"(?:^|[^a-z])(ippa|javplayer|jav\s*player|fc2|fanza|dmm)(?:[^a-z]|$)"
    r"|^\d{4,}$"
    r"|^\d{1,2}:\d{2}(?::\d{2})?$",
    re.IGNORECASE,
)


@dataclass(frozen=True)
class VisionBlock:
    """单帧内的一个文字块（Apple Vision ``VNRecognizedTextObservation`` 归一化框）。"""

    text: str
    confidence: float
    x: float
    y: float
    w: float
    h: float

    @property
    def cx(self) -> float:
        return self.x + self.w * 0.5

    @property
    def cy(self) -> float:
        return self.y + self.h * 0.5


@dataclass(frozen=True)
class VisionFrame:
    """某一时刻的整帧文字块集合。"""

    timestamp: float
    blocks: tuple[VisionBlock, ...] = ()
    contrast: float | None = None

    def is_empty(self) -> bool:
        return not any(b.text.strip() for b in self.blocks)


@dataclass(frozen=True)
class TextRun:
    """一张文字卡在时间轴上的完整存在区间。"""

    start: float
    end: float
    sample_at: float
    consensus_text: str
    frame_count: int
    avg_confidence: float
    source: str = "apple_vision"
    consensus_lines: tuple[str, ...] = ()


# --------------------------------------------------------------------------- 文本归一化与相似度


def normalize_text(text: str) -> str:
    """NFKC + 小写 + 去标点空白，用于跨帧比较。"""
    s = unicodedata.normalize("NFKC", text or "").lower()
    return _PUNCT_SPACE_RE.sub("", s)


def _bigrams(s: str) -> set[str]:
    if len(s) < 2:
        return {s} if s else set()
    return {s[i : i + 2] for i in range(len(s) - 1)}


def bigram_jaccard(a: str, b: str) -> float:
    """字符二元组 Jaccard：对个别汉字识别抖动比 SequenceMatcher 更宽容。"""
    ba, bb = _bigrams(a), _bigrams(b)
    if not ba or not bb:
        return 0.0
    inter = len(ba & bb)
    return inter / float(len(ba | bb))


def text_similarity(a: str, b: str) -> float:
    """混合相似度 ``max(SequenceMatcher, bigram_jaccard)``。"""
    na, nb = normalize_text(a), normalize_text(b)
    if not na or not nb:
        return 0.0
    if na == nb:
        return 1.0
    return max(SequenceMatcher(None, na, nb).ratio(), bigram_jaccard(na, nb))


def blocks_to_lines(blocks: Sequence[VisionBlock]) -> tuple[str, ...]:
    """按阅读顺序（``y`` 降序分行、行内 ``x`` 升序）拆成视觉行元组。"""
    usable = [b for b in blocks if b.text.strip()]
    if not usable:
        return ()
    ordered = sorted(usable, key=lambda b: (-b.cy, b.cx))
    lines: list[list[VisionBlock]] = []
    for block in ordered:
        if lines and abs(lines[-1][0].cy - block.cy) <= LINE_TOL:
            lines[-1].append(block)
        else:
            lines.append([block])
    out = ["".join(b.text.strip() for b in sorted(line, key=lambda b: b.cx)) for line in lines]
    return tuple(line for line in out if line)


def _join_block_lines(lines: Sequence[str]) -> str:
    """按相邻行边界字符拼接多行：任一侧为 CJK 不补空格，否则补单个空格。"""
    if not lines:
        return ""
    parts = [lines[0]]
    for nxt in lines[1:]:
        prev = parts[-1]
        if not nxt:
            continue
        if prev and not (_CJK_CHAR_RE.match(prev[-1]) or _CJK_CHAR_RE.match(nxt[0])):
            parts.append(" ")
        parts.append(nxt)
    return "".join(parts)


def blocks_to_text(blocks: Sequence[VisionBlock]) -> str:
    """按阅读顺序（``y`` 降序分行、行内 ``x`` 升序）拼成一整句。"""
    return _join_block_lines(blocks_to_lines(blocks))


def frame_text(frame: VisionFrame) -> str:
    return blocks_to_text(frame.blocks)


def avg_confidence(blocks: Sequence[VisionBlock]) -> float:
    usable = [b.confidence for b in blocks if b.text.strip()]
    return sum(usable) / len(usable) if usable else 0.0


# --------------------------------------------------------------------------- 水印 / 角标过滤


def _is_corner_block(block: VisionBlock) -> bool:
    return block.y >= CORNER_TOP_Y or (block.y + block.h) <= CORNER_BOTTOM_Y


def _is_top_corner(block: VisionBlock) -> bool:
    """仅命中顶部左右两角（台标 / 角标），不含顶部居中短标题。"""
    return block.y >= CORNER_TOP_Y and (block.x < 0.25 or block.x + block.w > 0.75)


def _is_protected(block: VisionBlock) -> bool:
    """正文硬字幕保护：居中宽条永远保护；非顶部左右两角维持字高保护。"""
    if block.w >= PROTECT_BAR_W and 0.10 <= block.cx <= 0.90:
        return True
    if _is_top_corner(block):
        return False
    return block.h >= PROTECT_BLOCK_H


def _bucket_key(block: VisionBlock) -> tuple[int, int]:
    return (
        min(GRID_BUCKETS - 1, max(0, int(block.cx * GRID_BUCKETS))),
        min(GRID_BUCKETS - 1, max(0, int(block.cy * GRID_BUCKETS))),
    )


def filter_watermark_blocks(
    frames: Sequence[VisionFrame],
    *,
    frame_ratio: float = WATERMARK_FRAME_RATIO,
    min_frames: int = WATERMARK_MIN_FRAMES,
) -> list[VisionFrame]:
    """剔除持久角标 / 台标 / 编码水印，返回过滤后的帧序列（帧数不变，只减块）。

    两条判据（都在「边缘角落带」这个大前提下才生效，避免误伤居中解说卡）：

    1. **空间网格桶**：``(cx, cy)`` 落进 12×12 网格的同一桶、且该桶整桶位于顶部
       ``y >= 0.82`` 或底部 ``y + h <= 0.14``、中位字高 ``< 0.05``，并在
       ``frame_ratio`` 比例的帧里反复出现（或至少 ``min_frames`` 帧）→ 整桶剔除；
    2. **单块兜底**：字高 ``< 0.032``、位于左右角（``x < 0.25`` 或 ``x + w > 0.75``）
       且上下角（``y > 0.80`` 或 ``y < 0.15``）、文本命中水印正则（``IPPA`` /
       ``JavPlayer`` / 纯编号 / 时间码）→ 剔除。

    正文硬字幕（中位字高 ``>= 0.055``，或宽 ``>= 0.25`` 且居中）永不因位置被剔除。
    """
    total = len(frames)
    if total == 0:
        return []

    buckets: dict[tuple[int, int], list[tuple[int, VisionBlock]]] = {}
    for idx, frame in enumerate(frames):
        for block in frame.blocks:
            if not block.text.strip() or _is_protected(block):
                continue
            buckets.setdefault(_bucket_key(block), []).append((idx, block))

    dropped: set[tuple[int, int]] = set()
    for key, items in buckets.items():
        block_list = [b for _i, b in items]
        frame_ids = {i for i, _b in items}
        if not all(_is_corner_block(b) for b in block_list):
            continue
        if not all(_is_top_corner(b) for b in block_list):
            if statistics.median(b.h for b in block_list) >= SMALL_BLOCK_H:
                continue
        # 至少 2 帧才算「反复出现」：单帧的角落小字可能是真实的一闪而过标识，
        # 而且极短选区（2–3 帧）下 ratio 会天然接近 1，只靠比例会误杀。
        if len(frame_ids) < 2:
            continue
        if len(frame_ids) / float(total) >= frame_ratio or len(frame_ids) >= min_frames:
            dropped.add(key)

    out: list[VisionFrame] = []
    for frame in frames:
        kept: list[VisionBlock] = []
        for block in frame.blocks:
            if not block.text.strip():
                continue
            if _is_protected(block):
                kept.append(block)
                continue
            if _bucket_key(block) in dropped:
                continue
            if (
                block.h < TINY_BLOCK_H
                and (block.x < 0.25 or block.x + block.w > 0.75)
                and (block.y > 0.80 or block.y < 0.15)
                and _WATERMARK_TEXT_RE.search(normalize_text(block.text))
            ):
                continue
            kept.append(block)
        out.append(VisionFrame(timestamp=frame.timestamp, blocks=tuple(kept), contrast=frame.contrast))
    return out


# --------------------------------------------------------------------------- 时序聚类


def pick_representative_timestamp(
    samples: Sequence[tuple[float, str, float]],
) -> float:
    """在段内样本 ``(timestamp, text, avg_conf)`` 中挑最优代表帧时间。

    ``frame_count >= 3`` 时剔除首尾各 1 帧（避开淡入 / 淡出与转场），
    其余按 ``0.6 * 与其它帧的共识相似度 + 0.4 * 平均置信度`` 取最高分。
    样本太少（1–2 帧）时直接取中点。
    """
    if not samples:
        return 0.0
    if len(samples) <= 2:
        return round(0.5 * (samples[0][0] + samples[-1][0]), 3)
    pool = list(samples[1:-1]) or list(samples)
    texts = [t for _ts, t, _c in pool]
    best_ts = pool[0][0]
    best_score = -1.0
    for i, (ts, _text, conf) in enumerate(pool):
        others = [texts[j] for j in range(len(texts)) if j != i]
        sim = sum(text_similarity(texts[i], other) for other in others) / max(1, len(others))
        score = 0.6 * sim + 0.4 * max(0.0, min(1.0, conf))
        if score > best_score:
            best_score = score
            best_ts = ts
    return round(float(best_ts), 3)


def _consensus_with_lines(
    samples: Sequence[tuple[float, str, float, tuple[str, ...]]],
) -> tuple[str, tuple[str, ...]]:
    """取段内「最像其它所有帧」的那一版文本及其视觉行（medoid），剔除淡入/淡出首尾帧。"""
    if not samples:
        return "", ()
    if len(samples) == 1:
        return samples[0][1], samples[0][3]
    pool = list(samples[1:-1]) if len(samples) >= 4 else list(samples)
    if not pool:
        pool = list(samples)
    texts = [t for _ts, t, _c, _lines in pool]
    best_idx = 0
    best_score = -1.0
    for i, text in enumerate(texts):
        others = [texts[j] for j in range(len(texts)) if j != i]
        sim = sum(text_similarity(text, other) for other in others) / max(1, len(others))
        # 相似度打平时偏向更完整（更长）的那一版
        score = sim + 1e-4 * len(text)
        if score > best_score:
            best_score = score
            best_idx = i
    return pool[best_idx][1], pool[best_idx][3]


def _consensus(samples: Sequence[tuple[float, str, float]]) -> str:
    """取段内「最像其它所有帧」的那一版文本（medoid），避免个别抖动字被选中。"""
    return _consensus_with_lines([(ts, t, c, ()) for ts, t, c in samples])[0]


def adjust_fade_in_start(
    ordered: Sequence[VisionFrame],
    group: Sequence[int],
    raw_start: float,
    end: float,
    *,
    fade_in_ratio: float = 0.78,
    fade_detect_ratio: float = 0.70,
    max_shift_s: float = 2.0,
    min_duration_s: float = 0.5,
) -> float:
    """将渐显卡入点校准到前期窗口稳态对比度的 ``fade_in_ratio``（线性插值）。

    硬切（首帧已达 ``fade_detect_ratio * plateau``）、短段或缺乏对比度数据时保持
    ``raw_start`` 不变。
    """
    if len(group) < 3:
        return raw_start
    all_valid = [
        ordered[i].contrast
        for i in group
        if ordered[i].contrast is not None and ordered[i].contrast > 0
    ]
    if len(all_valid) < 3:
        return raw_start
    window_end = ordered[group[0]].timestamp + max_shift_s
    early_valid = [
        ordered[i].contrast
        for i in group
        if ordered[i].timestamp <= window_end
        and ordered[i].contrast is not None
        and ordered[i].contrast > 0
    ]
    plateau = max(early_valid) if len(early_valid) >= 3 else max(all_valid)
    if plateau <= 0:
        return raw_start
    first_c = ordered[group[0]].contrast
    if first_c is None or first_c >= fade_detect_ratio * plateau:
        return raw_start
    target = fade_in_ratio * plateau
    k = next(
        (
            j
            for j in range(1, len(group))
            if ordered[group[j]].contrast is not None and ordered[group[j]].contrast >= target
        ),
        None,
    )
    if k is None:
        return raw_start
    c1 = ordered[group[k]].contrast
    assert c1 is not None
    j_prev = next(
        (j for j in range(k - 1, -1, -1) if ordered[group[j]].contrast is not None),
        None,
    )
    if j_prev is None:
        return raw_start
    c0 = ordered[group[j_prev]].contrast
    assert c0 is not None
    t1 = ordered[group[k]].timestamp
    t0 = ordered[group[j_prev]].timestamp
    if c1 <= c0:
        t_fade = t1
    else:
        t_fade = t0 + (target - c0) / (c1 - c0) * (t1 - t0)
    new_start = max(raw_start, min(t_fade, raw_start + max_shift_s, end - min_duration_s))
    return round(new_start, 3)


def cluster_vision_text_runs(
    frames: Sequence[VisionFrame],
    *,
    window_start: float,
    window_end: float,
    step_s: float = 0.5,
    min_duration_s: float = 0.5,
    sim_threshold: float = DEFAULT_SIM_THRESHOLD,
) -> list[TextRun]:
    """把逐帧文字块聚成「每张文字卡一段」，并算出精确起止时间。

    - 相邻帧文本相似度 ``>= sim_threshold`` 视为同一张卡；换卡瞬间相似度会跌到
      ``< 0.25``，阈值 0.55 两侧都有余量；
    - **单帧瞬断桥接**：``[A, 空(1 帧), A']`` 且 ``sim(A, A') >= 0.62`` 时仍算同一段；
      空帧超过 1 帧则必定断段（真实隐藏 / 硬切）；
    - 起止边界取「本段首帧」与「前一帧」的中点、「本段末帧」与「后一帧」的中点，
      相邻两张卡因此无缝衔接：既不留假空洞也不互相重叠；
    - 段内代表帧由 :func:`pick_representative_timestamp` 选出，不再盲抽中点。
    """
    ordered = sorted(frames, key=lambda f: f.timestamp)
    n = len(ordered)
    if n == 0:
        return []
    lines_by_idx = [blocks_to_lines(f.blocks) for f in ordered]
    texts = [_join_block_lines(lines) for lines in lines_by_idx]

    groups: list[list[int]] = []
    current: list[int] = []
    gap = 0
    for idx, text in enumerate(texts):
        if not text:
            if current:
                gap += 1
            continue
        if current:
            prev_text = texts[current[-1]]
            need = BRIDGE_SIM_THRESHOLD if gap == 1 else sim_threshold
            same = gap <= 1 and text_similarity(prev_text, text) >= need
            if not same:
                groups.append(current)
                current = [idx]
            else:
                current.append(idx)
        else:
            current = [idx]
        gap = 0
    if current:
        groups.append(current)

    runs: list[TextRun] = []
    for group in groups:
        first, last = group[0], group[-1]
        if first > 0:
            start = 0.5 * (ordered[first - 1].timestamp + ordered[first].timestamp)
        else:
            start = max(window_start, ordered[first].timestamp - 0.5 * step_s)
        if last + 1 < n:
            end = 0.5 * (ordered[last].timestamp + ordered[last + 1].timestamp)
        else:
            end = min(window_end, ordered[last].timestamp + 0.5 * step_s)
        start = round(max(window_start, start), 3)
        end = round(min(window_end, end), 3)
        if end - start < min_duration_s:
            continue
        samples = [
            (ordered[i].timestamp, texts[i], avg_confidence(ordered[i].blocks), lines_by_idx[i])
            for i in group
        ]
        confs = [c for _ts, _t, c, _lines in samples if c > 0]
        consensus_text, consensus_lines = _consensus_with_lines(samples)
        start = adjust_fade_in_start(ordered, group, start, end, min_duration_s=min_duration_s)
        rep_samples = [
            (ts, t, c) for ts, t, c, _lines in samples if ts >= start
        ] or [(ts, t, c) for ts, t, c, _lines in samples]
        sample_at = round(max(start, min(end, pick_representative_timestamp(rep_samples))), 3)
        runs.append(
            TextRun(
                start=start,
                end=end,
                sample_at=sample_at,
                consensus_text=consensus_text,
                frame_count=len(group),
                avg_confidence=round(sum(confs) / len(confs), 3) if confs else 0.0,
                consensus_lines=consensus_lines,
            )
        )
    return runs


# --------------------------------------------------------------------------- 边界精修（可选）


def refine_run_boundaries(
    runs: Sequence[TextRun],
    probe: Callable[[Sequence[float]], Sequence[VisionFrame]],
    *,
    window_start: float,
    window_end: float,
    tol_s: float = 0.125,
    min_sim: float = DEFAULT_SIM_THRESHOLD,
) -> list[TextRun]:
    """把每段的入点 / 出点在 ``±tol_s`` 内按「最早/最晚观测到该文本」收紧。

    ``probe`` 接收一批时间点、返回这些时间点的 :class:`VisionFrame`（由调用方
    用一次 ffmpeg + 一次 ``kikusub-vision-ocr`` 完成，因此这里是纯函数、可单测）。
    """
    if not runs:
        return []
    points: list[float] = []
    for run in runs:
        for t in (run.start - tol_s, run.start, run.start + tol_s):
            points.append(round(max(window_start, t), 3))
        for t in (run.end - tol_s, run.end, run.end + tol_s):
            points.append(round(min(window_end, t), 3))
    probed = sorted(probe(sorted(set(points))), key=lambda f: f.timestamp)
    if not probed:
        return list(runs)

    def _match_at(ts: float, text: str) -> bool:
        nearest = min(probed, key=lambda f: abs(f.timestamp - ts))
        if abs(nearest.timestamp - ts) > tol_s + 1e-6:
            return False
        return text_similarity(frame_text(nearest), text) >= min_sim

    out: list[TextRun] = []
    for run in runs:
        in_pts = sorted(
            {
                round(max(window_start, t), 3)
                for t in (run.start - tol_s, run.start, run.start + tol_s)
            }
        )
        out_pts = sorted(
            {
                round(min(window_end, t), 3)
                for t in (run.end - tol_s, run.end, run.end + tol_s)
            },
            reverse=True,
        )
        new_start = next((t for t in in_pts if _match_at(t, run.consensus_text)), run.start)
        new_end = next((t for t in out_pts if _match_at(t, run.consensus_text)), run.end)
        if new_end - new_start < 0.2:
            new_start, new_end = run.start, run.end
        out.append(
            replace(
                run,
                start=round(max(window_start, min(new_start, run.start + tol_s)), 3),
                end=round(min(window_end, max(new_end, run.end - tol_s)), 3),
            )
        )
    return out


# --------------------------------------------------------------------------- 扫描结果装配


def frames_from_scan(
    timestamps: Sequence[float],
    blocks_by_file: dict[str, list[VisionBlock]],
    filenames: Sequence[str],
    *,
    min_confidence: float = 0.25,
) -> list[VisionFrame]:
    """把 ``kikusub-vision-ocr`` 的按文件名结果按时间戳顺序装成帧序列。"""
    out: list[VisionFrame] = []
    for ts, name in zip(timestamps, filenames):
        blocks = tuple(
            b for b in (blocks_by_file.get(name) or []) if b.confidence >= min_confidence
        )
        out.append(VisionFrame(timestamp=float(ts), blocks=blocks))
    return out


def dedupe_overlapping_runs(runs: Iterable[TextRun]) -> list[TextRun]:
    """按时间排序后夹紧，保证相邻段严格不重叠（后一段起点不早于前一段终点）。"""
    ordered = sorted(runs, key=lambda r: (r.start, r.end))
    out: list[TextRun] = []
    for run in ordered:
        if out and run.start < out[-1].end:
            if run.end <= out[-1].end:
                continue
            run = replace(run, start=out[-1].end)
        out.append(run)
    return out
