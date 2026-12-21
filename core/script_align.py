"""已有台本强制对齐内核（两阶段对齐；顶层禁止 import torch / transformers）。

流程与设计（见 `docs/plans/dlsite-alignment-execution-plan.md` Phase 2）：

1. **粗锚定**（纯函数 :func:`anchor_script_to_segments`）：把清洗后的台本行与
   语音骨架段（已有字幕或轻量 ASR 结果）分别归一化（片假名折平假名 + 去标点空白）
   后拼成字符流，用 `difflib.SequenceMatcher` 找高置信匹配块，把每条台本行单调
   映射回语音段时间窗 `[win_start, win_end]`（两端 ±0.5s 缓冲并夹紧媒体总长）。
   未落入任何匹配块 / 相似度 < 0.25 的行记为 `unmatched_lines`；有明显语音但
   没对应台本行的长段（>1.5s）记为 `extra_audio_spans`。
2. **逐字精对齐**（:func:`run_script_alignment`）：相邻匹配行按 ≤25s 聚成对齐块，
   逐块调用 `core.forced_aligner.LAYER.align_segment(..., language="Japanese")`，
   按 `TimedChar` 停顿切分成 `SubtitleCue`（支持 `standard` 默认规范与 `dlsite`
   1–12s 规范）。
3. **异常闭环**：:func:`build_script_qa_items` / :func:`merge_script_qa_payload`
   把未匹配台本行与音频多出的即兴段转成标准 QA 条目并合并进 `session.qa_payload`。

硬约束：
- 模块顶层**禁止 import torch / transformers**（延迟到真正执行推理的函数内部）；
- 外部命令一律走 `core.procutil.run_command`，ffmpeg 用 `core.paths.ffmpeg_bin()`；
- 字幕类型一律从 `core.subtitles` 导入 `SubtitleCue`（不从 `core.transcribe` 导入）。
"""

from __future__ import annotations

import difflib
import logging
import math
import re
import time
from collections import deque
from dataclasses import dataclass, field
from pathlib import Path
from typing import Callable

from .dual_review import fold_kana
from .subtitles import SubtitleCue, join_cue_texts
from .text_cues_zh import TimedChar, _jp_boundary_tier, split_cues, spread_text
from .timeline_qa import plan_align_fixes

log = logging.getLogger(__name__)

ProgressCb = Callable[[float, str], None]


class ScriptAlignCancelled(RuntimeError):
    """台本对齐任务被取消。"""


@dataclass(slots=True)
class AsrSegment:
    """语音骨架段（来自已有字幕或轻量 ASR）。"""

    start: float
    end: float
    text: str = ""

    def to_dict(self) -> dict:
        return {"start": self.start, "end": self.end, "text": self.text}


@dataclass(slots=True)
class AlignedLine:
    """一条台本行的粗锚定结果：窗口已含安全缓冲并夹紧媒体总长。"""

    line_no: int
    text: str
    start: float
    end: float
    similarity: float


@dataclass
class AnchorResult:
    aligned: list[AlignedLine] = field(default_factory=list)
    unmatched_lines: list[dict] = field(default_factory=list)
    extra_audio_spans: list[dict] = field(default_factory=list)


@dataclass
class ScriptAlignConfig:
    """台本对齐参数（服务端从请求构造，测试可直接替换依赖）。"""

    preset: str = "standard"  # standard | dlsite
    language: str = "Japanese"
    engine: str = "whisper"  # 骨架 ASR 引擎
    reuse_existing_cues: bool = False
    anchor_segments: list[dict] | None = None
    vad_backend: str | None = None
    separate_vocals: bool = False
    media_duration_s: float = 0.0
    max_chunk_s: float = 25.0
    anchor_buffer_s: float = 0.5
    min_similarity: float = 0.25
    extra_speech_min_s: float = 1.5
    max_cue_chars: int = 18
    max_cue_dur: float = 4.3


@dataclass
class ScriptAlignResult:
    cues: list[SubtitleCue] = field(default_factory=list)
    unmatched_lines: list[dict] = field(default_factory=list)
    extra_audio_spans: list[dict] = field(default_factory=list)
    matched_lines: int = 0
    windows: int = 0
    elapsed_s: float = 0.0
    preset: str = "standard"

    def to_dict(self) -> dict:
        return {
            "cues": [
                {"start": round(c.start, 3), "end": round(c.end, 3), "text": c.text}
                for c in self.cues
            ],
            "cue_count": len(self.cues),
            "unmatched_lines": list(self.unmatched_lines),
            "extra_audio_spans": list(self.extra_audio_spans),
            "matched_lines": self.matched_lines,
            "windows": self.windows,
            "elapsed": round(self.elapsed_s, 2),
            "preset": self.preset,
        }


# --------------------------------------------------------------------------- 归一化 / 锚定

_NON_WORD_RE = re.compile(r"[^\w]|_", re.UNICODE)
_DIGIT_TRANS = str.maketrans("０１２３４５６７８９〇零一二三四五六七八九", "012345678900123456789")


def normalize_align_text(text: str) -> str:
    """对齐用归一化：片假名折平假名、全角/汉字数字折半角、转小写、去标点空白。"""
    folded = fold_kana(str(text or "")).lower().translate(_DIGIT_TRANS)
    return _NON_WORD_RE.sub("", folded)


def _coerce_lines(lines) -> list[AlignedLine]:
    out: list[AlignedLine] = []
    for index, raw in enumerate(lines or []):
        if isinstance(raw, AlignedLine):
            out.append(raw)
            continue
        if isinstance(raw, dict):
            line_no = int(raw.get("line_no", index + 1) or index + 1)
            text = str(raw.get("text") or "")
        else:
            line_no = int(getattr(raw, "line_no", index + 1) or index + 1)
            text = str(getattr(raw, "text", raw) or "")
        if text.strip():
            out.append(AlignedLine(line_no=line_no, text=text.strip(), start=0.0, end=0.0, similarity=0.0))
    return out


def _coerce_segments(segments) -> list[AsrSegment]:
    out: list[AsrSegment] = []
    for raw in segments or []:
        if isinstance(raw, AsrSegment):
            out.append(raw)
            continue
        if isinstance(raw, dict):
            start = float(raw.get("start", 0.0) or 0.0)
            end = float(raw.get("end", start) or start)
            text = str(raw.get("text") or "")
        else:
            start = float(getattr(raw, "start", 0.0) or 0.0)
            end = float(getattr(raw, "end", start) or start)
            text = str(getattr(raw, "text", "") or "")
        if end < start:
            start, end = end, start
        out.append(AsrSegment(start=start, end=end, text=text))
    out.sort(key=lambda s: (s.start, s.end))
    return out


def _merge_unused_segments(
    segments: list[AsrSegment],
    used: list[bool],
    *,
    min_s: float,
    join_gap_s: float = 0.6,
) -> list[dict]:
    """把未匹配的语音段按时间合并成长段；超过 `min_s` 的记为 extra_speech。"""
    spans: list[dict] = []
    current: dict | None = None
    for seg, is_used in zip(segments, used):
        if is_used:
            if current is not None:
                spans.append(current)
                current = None
            continue
        if seg.end <= seg.start:
            continue
        if current is not None and seg.start - current["end"] <= join_gap_s:
            current["end"] = max(current["end"], seg.end)
            if seg.text:
                current["text"] = (current["text"] + " " + seg.text).strip()
        else:
            if current is not None:
                spans.append(current)
            current = {"start": seg.start, "end": seg.end, "text": seg.text.strip()}
    if current is not None:
        spans.append(current)
    out: list[dict] = []
    for span in spans:
        dur = span["end"] - span["start"]
        if dur >= min_s:
            out.append(
                {
                    "start": round(span["start"], 3),
                    "end": round(span["end"], 3),
                    "dur": round(dur, 2),
                    "text": str(span.get("text") or "")[:160],
                }
            )
    return out


def anchor_script_to_segments(
    lines,
    asr_segments,
    *,
    total_duration: float | None = None,
    buffer_s: float = 0.5,
    min_similarity: float = 0.25,
    extra_min_s: float = 1.5,
) -> AnchorResult:
    """纯函数粗锚定：台本行 → 语音段时间窗（单调映射）。

    长静音、声优漏读、声优即兴多说三类情况都靠同一条字符流匹配自然处理：
    - 长静音：ASR 段之间的静音不进字符流，窗口按实际语音段时间戳取；
    - 漏读：该行相似度 0 / 过低 → `unmatched_lines`；
    - 即兴多说：未被任何台本行用到的 ASR 段合并后 > `extra_min_s` → `extra_audio_spans`。
    """
    line_items = _coerce_lines(lines)
    segments = _coerce_segments(asr_segments)
    result = AnchorResult()

    if not line_items:
        used = [False] * len(segments)
        result.extra_audio_spans = _merge_unused_segments(
            segments, used, min_s=extra_min_s
        )
        return result

    # 台本字符流 + 每个字符属于哪一行
    script_parts: list[str] = []
    script_line_of: list[int] = []
    norm_lines: list[str] = []
    for idx, line in enumerate(line_items):
        norm = normalize_align_text(line.text)
        norm_lines.append(norm)
        script_parts.append(norm)
        script_line_of.extend([idx] * len(norm))
    script_stream = "".join(script_parts)

    # 语音字符流 + 每个字符属于哪一段
    asr_parts: list[str] = []
    asr_seg_of: list[int] = []
    for seg_idx, seg in enumerate(segments):
        norm = normalize_align_text(seg.text)
        asr_parts.append(norm)
        asr_seg_of.extend([seg_idx] * len(norm))
    asr_stream = "".join(asr_parts)

    used = [False] * len(segments)

    if not script_stream or not asr_stream:
        result.unmatched_lines = [
            {"line_no": line.line_no, "text": line.text} for line in line_items
        ]
        result.extra_audio_spans = _merge_unused_segments(
            segments, used, min_s=extra_min_s
        )
        return result

    matcher = difflib.SequenceMatcher(None, asr_stream, script_stream, autojunk=False)
    blocks = [b for b in matcher.get_matching_blocks() if b.size > 0]

    max_duration = float(total_duration) if total_duration and total_duration > 0 else None
    last_seg_first = -1
    prev_win_start: float | None = None
    cursor = 0
    for idx, line in enumerate(line_items):
        norm = norm_lines[idx]
        line_start = cursor
        line_end = cursor + len(norm)
        cursor = line_end
        if not norm:
            result.unmatched_lines.append(
                {"line_no": line.line_no, "text": line.text}
            )
            continue

        matched = 0
        seg_counts: dict[int, int] = {}
        for block in blocks:
            j0 = block.b
            j1 = block.b + block.size
            ov_start = max(j0, line_start)
            ov_end = min(j1, line_end)
            if ov_end <= ov_start:
                continue
            a0 = block.a + (ov_start - j0)
            a1 = block.a + (ov_end - j0)
            for a_idx in range(a0, a1):
                seg_idx = asr_seg_of[a_idx]
                seg_counts[seg_idx] = seg_counts.get(seg_idx, 0) + 1

        seg_hits = sorted(seg_counts.items())
        if seg_hits:
            max_line_span_s = max(15.0, len(norm) * 0.65 + 8.0)
            total_span = segments[seg_hits[-1][0]].end - segments[seg_hits[0][0]].start
            if total_span > max_line_span_s and len(seg_hits) >= 2:
                best_i = 0
                best_j = 0
                best_hits = -1
                best_span = float("inf")
                for i in range(len(seg_hits)):
                    start_t = segments[seg_hits[i][0]].start
                    cluster_hits = 0
                    cur_j = i
                    for j in range(i, len(seg_hits)):
                        if j == i or segments[seg_hits[j][0]].end - start_t <= max_line_span_s:
                            cluster_hits += seg_hits[j][1]
                            cur_j = j
                        else:
                            break
                    span = segments[seg_hits[cur_j][0]].end - start_t
                    if cluster_hits > best_hits or (cluster_hits == best_hits and span < best_span):
                        best_hits = cluster_hits
                        best_span = span
                        best_i = i
                        best_j = cur_j
                seg_hits = seg_hits[best_i : best_j + 1]

        matched = sum(hits for _, hits in seg_hits)
        similarity = matched / max(1, len(norm))
        if not seg_hits or matched <= 0 or similarity < min_similarity:
            result.unmatched_lines.append(
                {"line_no": line.line_no, "text": line.text}
            )
            continue

        seg_first = seg_hits[0][0]
        seg_last = seg_hits[-1][0]
        max_line_span_s = max(15.0, len(norm) * 0.65 + 8.0)
        actual_span = segments[seg_last].end - segments[seg_first].start
        if actual_span > max(45.0, max_line_span_s * 1.5):
            result.unmatched_lines.append(
                {"line_no": line.line_no, "text": line.text}
            )
            continue

        win_start = max(0.0, segments[seg_first].start - buffer_s)
        win_end = segments[seg_last].end + buffer_s
        if max_duration is not None:
            win_start = min(win_start, max_duration)
            win_end = min(win_end, max_duration)
        if win_end <= win_start:
            win_end = win_start + 0.05

        if (
            result.aligned
            and seg_first < last_seg_first
            and prev_win_start is not None
            and win_start < prev_win_start - 2.0 * buffer_s
        ):
            result.unmatched_lines.append(
                {"line_no": line.line_no, "text": line.text}
            )
            continue

        last_seg_first = seg_first
        prev_win_start = win_start

        for hit_pos, (seg_idx, _) in enumerate(seg_hits):
            used[seg_idx] = True
            if hit_pos + 1 < len(seg_hits):
                next_seg_idx = seg_hits[hit_pos + 1][0]
                if next_seg_idx - seg_idx == 2:
                    mid_idx = seg_idx + 1
                    if segments[mid_idx].end - segments[mid_idx].start < extra_min_s:
                        used[mid_idx] = True

        result.aligned.append(
            AlignedLine(
                line_no=line.line_no,
                text=line.text,
                start=round(win_start, 3),
                end=round(win_end, 3),
                similarity=round(similarity, 4),
            )
        )

    result.extra_audio_spans = _merge_unused_segments(segments, used, min_s=extra_min_s)
    return result


def _rescue_sandwiched_unmatched(
    line_items: list[AlignedLine],
    anchor: AnchorResult,
    anchor_segments: list[AsrSegment] | None,
    islands: list[AsrSegment] | None,
    *,
    buffer_s: float = 0.5,
    extra_min_s: float = 1.5,
    total_duration: float | None = None,
) -> AnchorResult:
    """对夹在两个已匹配行之间、且有语音证据的 1–2 行漏行做局部窗口抢救。"""
    if not line_items or not anchor.aligned or not anchor.unmatched_lines:
        return anchor

    matched_at: list[AlignedLine | None] = [None] * len(line_items)
    a_idx = 0
    for i, item in enumerate(line_items):
        if (
            a_idx < len(anchor.aligned)
            and anchor.aligned[a_idx].line_no == item.line_no
            and anchor.aligned[a_idx].text == item.text
        ):
            matched_at[i] = anchor.aligned[a_idx]
            a_idx += 1

    rescued_keys: set[tuple[int, str]] = set()
    rescued_windows: list[tuple[float, float]] = []

    i = 0
    n = len(line_items)
    while i < n:
        if matched_at[i] is not None:
            i += 1
            continue
        j = i
        while j < n and matched_at[j] is None:
            j += 1
        run_len = j - i
        if 1 <= run_len <= 2 and i > 0 and j < n:
            prev_line = matched_at[i - 1]
            next_line = matched_at[j]
            assert prev_line is not None and next_line is not None
            gap_start = max(prev_line.start, prev_line.end - buffer_s)
            gap_end = min(next_line.end, next_line.start + buffer_s)
            if 0.5 <= gap_end - gap_start <= 20.0:
                ev_segs: list[AsrSegment] = []
                for seg in anchor_segments or []:
                    if min(seg.end, gap_end) - max(seg.start, gap_start) < 0.25:
                        continue
                    seg_dur = seg.end - seg.start
                    if seg_dur <= 0:
                        continue
                    covered = any(
                        max(
                            0.0,
                            min(seg.end, a.end - buffer_s) - max(seg.start, a.start + buffer_s),
                        )
                        >= 0.5 * seg_dur
                        for a in anchor.aligned
                        if (a.end - a.start) > 2.0 * buffer_s
                    )
                    if not covered:
                        ev_segs.append(seg)

                ev_islands: list[AsrSegment] = []
                if not ev_segs and islands:
                    for isl in islands:
                        if min(isl.end, gap_end) - max(isl.start, gap_start) >= 0.4:
                            ev_islands.append(isl)

                chosen = ev_segs or ev_islands
                if chosen:
                    ev_start = max(gap_start, min(s.start for s in chosen))
                    ev_end = min(gap_end, max(s.end for s in chosen))
                    if ev_end - ev_start >= 0.3:
                        run_items = line_items[i:j]
                        if run_len == 1:
                            sub_windows = [(ev_start, ev_end)]
                        else:
                            w0 = max(1, len(run_items[0].text))
                            w1 = max(1, len(run_items[1].text))
                            mid = ev_start + (ev_end - ev_start) * (w0 / (w0 + w1))
                            sub_windows = [(ev_start, mid), (mid, ev_end)]
                        for k, (sub_s, sub_e) in enumerate(sub_windows):
                            w_s = max(gap_start, sub_s - buffer_s)
                            w_e = min(gap_end, sub_e + buffer_s)
                            if total_duration and total_duration > 0:
                                w_s = min(w_s, total_duration)
                                w_e = min(w_e, total_duration)
                            if w_e <= w_s:
                                w_e = w_s + 0.05
                            rescued_line = AlignedLine(
                                line_no=run_items[k].line_no,
                                text=run_items[k].text,
                                start=round(w_s, 3),
                                end=round(w_e, 3),
                                similarity=0.0,
                            )
                            matched_at[i + k] = rescued_line
                            rescued_windows.append((rescued_line.start, rescued_line.end))
                            rescued_keys.add((rescued_line.line_no, rescued_line.text))
        i = j

    if not rescued_keys:
        return anchor

    anchor.aligned = [m for m in matched_at if m is not None]
    anchor.unmatched_lines = [
        u
        for u in anchor.unmatched_lines
        if (int(u.get("line_no", 0)), str(u.get("text", ""))) not in rescued_keys
    ]

    if rescued_windows and anchor.extra_audio_spans:
        sorted_wins = sorted(rescued_windows)
        trimmed_extras: list[dict] = []
        for span in anchor.extra_audio_spans:
            s = float(span["start"])
            e = float(span["end"])
            cursor = s
            for ws, we in sorted_wins:
                if we <= cursor:
                    continue
                if ws >= e:
                    break
                if ws > cursor:
                    if ws - cursor >= extra_min_s:
                        trimmed_extras.append(
                            {
                                "start": round(cursor, 3),
                                "end": round(ws, 3),
                                "dur": round(ws - cursor, 2),
                                "text": str(span.get("text") or "")[:160],
                            }
                        )
                cursor = max(cursor, we)
                if cursor >= e:
                    break
            if cursor < e and (e - cursor) >= extra_min_s:
                trimmed_extras.append(
                    {
                        "start": round(cursor, 3),
                        "end": round(e, 3),
                        "dur": round(e - cursor, 2),
                        "text": str(span.get("text") or "")[:160],
                    }
                )
        anchor.extra_audio_spans = trimmed_extras

    return anchor


# --------------------------------------------------------------------------- 音频 / VAD / 骨架 ASR


def _decode_wav_16k_light(
    input_path,
    output_wav,
    *,
    enable_loudnorm: bool = False,
    start_time_s: float | None = None,
    end_time_s: float | None = None,
    cancel_event=None,
) -> None:
    """用 ffmpeg 解 16k 单声道 wav（不 import torch / transcribe）。"""
    from .paths import ffmpeg_bin
    from .procutil import run_command

    cmd = [ffmpeg_bin(), "-y", "-nostdin"]
    if start_time_s is not None and start_time_s > 0:
        cmd.extend(["-ss", f"{float(start_time_s):.3f}"])
    cmd.extend(["-i", str(input_path)])
    if end_time_s is not None:
        start_val = float(start_time_s or 0.0)
        cmd.extend(["-t", f"{max(0.1, float(end_time_s) - start_val):.3f}"])
    cmd.extend(
        [
            "-vn",
            "-ar",
            "16000",
            "-ac",
            "1",
            "-c:a",
            "pcm_s16le",
            str(output_wav),
        ]
    )
    proc = run_command(cmd, timeout=1800.0, cancel_event=cancel_event)
    if proc.returncode != 0:
        raise RuntimeError(f"ffmpeg 解码失败（{proc.returncode}）：{(proc.stderr or '')[-400:]}")


def _load_audio(media_path: str | Path, cancel_event=None):
    """解码媒体为 16k 单声道 float32 数组（走 audio_cache 缓存，可被测试替身替换）。"""
    from .audio_cache import SAMPLE_RATE, ensure_wav

    wav_path = ensure_wav(
        media_path,
        loudnorm=False,
        cancel_event=cancel_event,
        extractor=_decode_wav_16k_light,
    )
    import soundfile as sf

    data, sr = sf.read(str(wav_path), dtype="float32", always_2d=True)
    mono = data.mean(axis=1) if data.ndim == 2 and data.shape[1] > 1 else data[:, 0]
    return mono.astype("float32"), int(sr or SAMPLE_RATE)


def _vad_islands(audio, cfg: ScriptAlignConfig, on_progress: ProgressCb | None, cancel_event=None) -> list[AsrSegment]:
    """用 core.vad 切出有效语音岛（返回秒级时间窗）。"""
    from . import vad

    def cb(ratio: float, message: str) -> None:
        if on_progress is not None:
            on_progress(0.08 + 0.05 * max(0.0, min(1.0, float(ratio))), message)

    stamps = vad.detect_speech_stamps(
        audio,
        threshold=0.5,
        min_speech_ms=250,
        min_silence_ms=300,
        speech_pad_ms=100,
        backend=cfg.vad_backend,
        fallback_backend="silero",
        progress_cb=cb,
    )
    islands: list[AsrSegment] = []
    for stamp in stamps or []:
        start = float(stamp.get("start", 0.0)) / vad.SAMPLE_RATE
        end = float(stamp.get("end", 0.0)) / vad.SAMPLE_RATE
        if end > start:
            islands.append(AsrSegment(start=round(start, 3), end=round(end, 3), text=""))
    return islands


def _skeleton_segments(
    media_path: Path,
    cfg: ScriptAlignConfig,
    *,
    media_duration_s: float,
    on_progress: ProgressCb | None,
    cancel_event=None,
) -> list[AsrSegment]:
    """轻量 ASR 骨架：复用现有转写管线，但不落盘、不写审计队列。"""
    from .pipeline import TranscribeRequest, run_transcription

    req = TranscribeRequest(
        media_path=Path(media_path),
        engine_key=cfg.engine,
        keep_absolute_timeline=True,
        write_audit=False,
        persist_files=False,
        dry_run=True,
        separate_vocals=bool(cfg.separate_vocals),
        separate_mode="vad_only",
        media_duration_s=float(media_duration_s or 0.0),
    )

    def cb(ratio: float, message: str) -> None:
        if on_progress is not None:
            on_progress(0.15 + 0.30 * max(0.0, min(1.0, float(ratio))), message)

    result = run_transcription(req, on_progress=cb, cancel_event=cancel_event)
    return [
        AsrSegment(start=float(c.start), end=float(c.end), text=str(c.text))
        for c in result.cues
        if str(c.text or "").strip()
    ]


# --------------------------------------------------------------------------- 精对齐 / 切分


def _aligner():
    """延迟取强制对齐单例（测试可替换 `core.forced_aligner.LAYER`）。"""
    from . import forced_aligner

    return forced_aligner.LAYER


def _chunk_aligned(
    aligned: list[AlignedLine],
    max_chunk_s: float,
    max_gap_s: float = 1.5,
) -> list[list[AlignedLine]]:
    """相邻匹配行按时间窗聚合成 ≤ `max_chunk_s` 且净静音间隔 ≤ `max_gap_s` 的对齐块。"""
    chunks: list[list[AlignedLine]] = []
    current: list[AlignedLine] = []
    cur_start = 0.0
    cur_end = 0.0
    for line in aligned:
        if not current:
            current = [line]
            cur_start = line.start
            cur_end = line.end
            continue
        next_start = min(cur_start, line.start)
        next_end = max(cur_end, line.end)
        if next_end - next_start > max_chunk_s or line.start - cur_end > max_gap_s:
            chunks.append(current)
            current = [line]
            cur_start = line.start
            cur_end = line.end
        else:
            current.append(line)
            cur_start = next_start
            cur_end = next_end
    if current:
        chunks.append(current)
    return chunks


def _line_chars_from_alignment(
    chars: list[TimedChar],
    lines: list[AlignedLine],
) -> list[list[TimedChar]] | None:
    """把整块对齐结果按原行文本长度切回每行（保持逐字对应）。"""
    joined = "\n".join(line.text for line in lines)
    if not chars:
        return None
    text = "".join(ch.ch for ch in chars)
    if text != joined:
        return None
    out: list[list[TimedChar]] = []
    offset = 0
    for index, line in enumerate(lines):
        size = len(line.text)
        out.append(chars[offset : offset + size])
        offset += size
        if index < len(lines) - 1:
            offset += 1  # 跳过行间 "\n"
    return out


def _dlsite_max_cue_chars(language: str) -> int:
    """按 `core/timeline_qa.py::CPL_LIMITS` 映射 DLsite 单条字符上限。"""
    lang = str(language or "").strip().lower()
    if lang in ("zh", "chinese"):
        return 26
    if lang in ("en", "english"):
        return 52
    return 28


def _split_line_cues(
    line: AlignedLine,
    chars: list[TimedChar],
    *,
    chunk_start: float,
    chunk_end: float,
    cfg: ScriptAlignConfig,
) -> list[SubtitleCue]:
    dlsite = cfg.preset == "dlsite"
    seg_chars = chars
    if not seg_chars or seg_chars[-1].end - seg_chars[0].start <= 0.01:
        seg_chars = spread_text(line.text, line.start, line.end)
    drafts = split_cues(
        seg_chars,
        seg_start=min(chunk_start, line.start),
        seg_end=max(chunk_end, line.end),
        max_cue_chars=_dlsite_max_cue_chars(cfg.language) if dlsite else int(cfg.max_cue_chars),
        max_cue_dur=10.0 if dlsite else float(cfg.max_cue_dur),
        min_pause_s=0.25 if dlsite else 0.20,
        cue_pad_s=0.08 if dlsite else 0.10,
        min_cue_dur=0.30,
        allow_extend=not dlsite,
    )
    return [
        SubtitleCue(start=round(float(d.start), 3), end=round(float(d.end), 3), text=str(d.text))
        for d in drafts
        if str(d.text or "").strip()
    ]


def _spread_line_cues(line: AlignedLine, cfg: ScriptAlignConfig) -> list[SubtitleCue]:
    """对齐器无结果时的兜底：按窗口内字数比例铺开切分。"""
    dlsite = cfg.preset == "dlsite"
    chars = spread_text(line.text, line.start, line.end)
    drafts = split_cues(
        chars,
        seg_start=line.start,
        seg_end=line.end,
        max_cue_chars=_dlsite_max_cue_chars(cfg.language) if dlsite else int(cfg.max_cue_chars),
        max_cue_dur=10.0 if dlsite else float(cfg.max_cue_dur),
        min_pause_s=0.25 if dlsite else 0.20,
        cue_pad_s=0.08 if dlsite else 0.10,
        min_cue_dur=0.30,
        allow_extend=not dlsite,
    )
    return [
        SubtitleCue(start=round(float(d.start), 3), end=round(float(d.end), 3), text=str(d.text))
        for d in drafts
        if str(d.text or "").strip()
    ]


def _resolve_overlaps(cues: list[SubtitleCue]) -> list[SubtitleCue]:
    """粗锚定窗口带 ±0.5s 缓冲，相邻行的切分结果可能轻微重叠：按时间顺序收拢。"""
    cues.sort(key=lambda c: (c.start, c.end))
    for index in range(1, len(cues)):
        prev = cues[index - 1]
        cur = cues[index]
        if cur.start >= prev.end:
            continue
        mid = round((prev.end + cur.start) / 2.0, 3)
        if mid - prev.start >= 0.2 and cur.end - mid >= 0.2:
            prev.end = mid
            cur.start = mid
        elif cur.start - prev.start >= 0.05 and cur.end > cur.start:
            prev.end = round(cur.start, 3)
        else:
            cut = round(prev.start + 0.05, 3)
            prev.end = cut
            cur.start = cut
    return [c for c in cues if c.end > c.start]


def _split_text_at_target(text: str, target: int) -> tuple[str, str] | None:
    """在 `target` 附近 ±25% 窗口按日语字种边界/标点/空格优先级切分台词。"""
    stripped = text.strip()
    if len(stripped) < 2:
        return None
    target = max(1, min(len(stripped) - 1, target))
    radius = max(1, len(stripped) // 4)
    best = -1
    best_tier = 0
    for offset in range(0, radius + 1):
        for pos in (target + offset, target - offset):
            if 0 < pos < len(stripped):
                tier = _jp_boundary_tier(stripped, pos)
                if tier > best_tier:
                    best_tier = tier
                    best = pos
    cut = best if (best > 0 and best_tier > 0) else target
    left, right = stripped[:cut].strip(), stripped[cut:].strip()
    if (not left or not right) and cut != target:
        left, right = stripped[:target].strip(), stripped[target:].strip()
    if not left or not right:
        return None
    return left, right


def _enforce_dlsite_bounds(
    cues: list[SubtitleCue],
    *,
    min_dur: float = 1.0,
    max_dur: float = 12.0,
    max_merge_gap_s: float = 1.5,
    max_cue_chars: int = 28,
    total_duration: float | None = None,
) -> list[SubtitleCue]:
    """DLsite 1–12s + CPL 规范：超长/超字数均匀切分，短条链式合并，孤立短条温和延展。"""
    # 1) 超长（> max_dur）或超 CPL（> max_cue_chars）均匀迭代切分
    split_out: list[SubtitleCue] = []
    queue: deque[tuple[SubtitleCue, int]] = deque((cue, 0) for cue in cues)
    while queue:
        cue, splits = queue.popleft()
        dur = cue.end - cue.start
        text = cue.text.strip()
        if (
            splits >= 16
            or dur < 0.4
            or "\n" in text
            or len(text) < 2
            or (dur <= max_dur and len(text) <= max_cue_chars)
        ):
            split_out.append(cue)
            continue
        parts = max(2, math.ceil(dur / max_dur), math.ceil(len(text) / max_cue_chars))
        target = max(1, round(len(text) / parts))
        pair = _split_text_at_target(text, target)
        if pair is None:
            split_out.append(cue)
            continue
        left, right = pair
        mid_t = round(cue.start + dur * (len(left) / (len(left) + len(right))), 3)
        mid_t = max(round(cue.start + 0.2, 3), min(round(cue.end - 0.2, 3), mid_t))
        if mid_t <= cue.start or mid_t >= cue.end:
            split_out.append(cue)
            continue
        right_cue = SubtitleCue(start=mid_t, end=cue.end, text=right)
        left_cue = SubtitleCue(start=cue.start, end=mid_t, text=left)
        queue.appendleft((right_cue, splits + 1))
        queue.appendleft((left_cue, splits + 1))

    # 2a) 链式短条合并（校验静音间隔、合并总长与合并后 CPL）
    def _can_merge(a: SubtitleCue, b: SubtitleCue) -> bool:
        if b.start - a.end > max_merge_gap_s:
            return False
        if b.end - a.start > max_dur:
            return False
        return len(join_cue_texts([a.text, b.text])) <= max_cue_chars

    merged: list[SubtitleCue] = []
    index = 0
    while index < len(split_out):
        cur = split_out[index]
        index += 1
        while (
            cur.end - cur.start < min_dur
            and index < len(split_out)
            and _can_merge(cur, split_out[index])
        ):
            nxt = split_out[index]
            cur = SubtitleCue(
                start=cur.start,
                end=nxt.end,
                text=join_cue_texts([cur.text, nxt.text]),
            )
            index += 1
        if cur.end - cur.start < min_dur and merged and _can_merge(merged[-1], cur):
            prev = merged[-1]
            merged[-1] = SubtitleCue(
                start=prev.start,
                end=cur.end,
                text=join_cue_texts([prev.text, cur.text]),
            )
            continue
        merged.append(cur)

    # 2b) 孤立短条温和延展（避免落入 24fps < 83ms 微间隙 gap 告警区）
    for i, cue in enumerate(merged):
        if cue.end - cue.start >= min_dur:
            continue
        target_end = round(cue.start + min_dur, 3)
        if i + 1 < len(merged):
            nxt = merged[i + 1]
            if target_end >= nxt.start:
                cue.end = nxt.start
            elif nxt.start - target_end < 0.10 and nxt.start - cue.start <= max_dur:
                cue.end = nxt.start
            else:
                cue.end = target_end
        elif total_duration is not None and total_duration > 0:
            cue.end = round(min(target_end, max(cue.end, total_duration)), 3)
        else:
            cue.end = target_end

        if cue.end - cue.start < min_dur:
            target_start = round(cue.end - min_dur, 3)
            if i > 0:
                prev = merged[i - 1]
                if target_start <= prev.end:
                    cue.start = prev.end
                elif target_start - prev.end < 0.10 and cue.end - prev.end <= max_dur:
                    cue.start = prev.end
                else:
                    cue.start = target_start
            else:
                cue.start = max(0.0, target_start)
    return merged


def _extra_speech_from_islands(
    islands: list[AsrSegment],
    aligned: list[AlignedLine],
    *,
    min_s: float,
) -> list[dict]:
    """VAD 语音岛里没有被任何对齐窗口覆盖、且剩余时长 ≥ `min_s` 的片段。"""
    out: list[dict] = []
    windows = sorted((a.start, a.end) for a in aligned)
    for island in islands:
        s, e = island.start, island.end
        if e <= s:
            continue
        cursor = s
        uncovered: list[tuple[float, float]] = []
        for ws, we in windows:
            if we <= cursor:
                continue
            if ws >= e:
                break
            if ws > cursor:
                uncovered.append((cursor, min(ws, e)))
            cursor = max(cursor, we)
            if cursor >= e:
                break
        if cursor < e:
            uncovered.append((cursor, e))
        for a, b in uncovered:
            if b - a >= min_s:
                out.append(
                    {
                        "start": round(a, 3),
                        "end": round(b, 3),
                        "dur": round(b - a, 2),
                        "text": "",
                    }
                )
    return out


def _merge_extra_audio_spans(
    asr_extras: list[dict],
    island_extras: list[dict],
    *,
    min_s: float,
) -> list[dict]:
    """合并 ASR 残差与 VAD 语音岛残差：保留 ASR 文本、消除重叠重复、过滤短纯 VAD 噪声。"""
    merged = [dict(s) for s in (asr_extras or [])]
    vad_only_min_s = max(float(min_s), 2.5)
    for isl in island_extras or []:
        isl_s = float(isl["start"])
        isl_e = float(isl["end"])
        if isl_e <= isl_s:
            continue
        hit_indices = [
            idx
            for idx, m in enumerate(merged)
            if min(float(m["end"]), isl_e) > max(float(m["start"]), isl_s)
        ]
        if hit_indices:
            s = min(isl_s, *(float(merged[idx]["start"]) for idx in hit_indices))
            e = max(isl_e, *(float(merged[idx]["end"]) for idx in hit_indices))
            texts = [str(merged[idx].get("text") or "").strip() for idx in hit_indices]
            isl_text = str(isl.get("text") or "").strip()
            if isl_text:
                texts.append(isl_text)
            combined_text = " ".join(t for t in texts if t)[:160]
            hit_set = set(hit_indices)
            merged = [m for idx, m in enumerate(merged) if idx not in hit_set]
            merged.append(
                {
                    "start": round(s, 3),
                    "end": round(e, 3),
                    "dur": round(e - s, 2),
                    "text": combined_text,
                }
            )
        else:
            dur = float(isl.get("dur") if isl.get("dur") is not None else (isl_e - isl_s))
            if dur >= vad_only_min_s:
                merged.append(dict(isl))
    merged.sort(key=lambda item: (float(item["start"]), float(item["end"])))
    return merged


def run_script_alignment(
    media_path: str | Path,
    lines,
    cfg: ScriptAlignConfig | None = None,
    *,
    on_progress: ProgressCb | None = None,
    cancel_event=None,
) -> ScriptAlignResult:
    """执行完整两阶段对齐：VAD → 骨架锚定 → 分窗逐字精对齐 → 切分字幕。"""
    started = time.perf_counter()
    config = cfg or ScriptAlignConfig()
    if config.preset not in {"standard", "dlsite"}:
        config.preset = "standard"
    line_items = _coerce_lines(lines)

    def progress(ratio: float, message: str) -> None:
        if on_progress is not None:
            on_progress(max(0.0, min(1.0, float(ratio))), message)

    def check_cancel() -> None:
        if cancel_event is not None and cancel_event.is_set():
            raise ScriptAlignCancelled("台本对齐已取消")

    if not line_items:
        return ScriptAlignResult(preset=config.preset, elapsed_s=time.perf_counter() - started)

    check_cancel()
    progress(0.01, "正在准备台本对齐…")

    audio = None
    sr = 16000
    duration_s = float(config.media_duration_s or 0.0)
    islands: list[AsrSegment] | None = None
    anchor_segments: list[AsrSegment] | None = None

    if config.anchor_segments:
        anchor_segments = _coerce_segments(config.anchor_segments)
    else:
        progress(0.02, "正在解码音频…")
        audio, sr = _load_audio(media_path, cancel_event=cancel_event)
        if duration_s <= 0:
            duration_s = len(audio) / float(sr or 16000)
        check_cancel()
        progress(0.06, "正在用 VAD 切出有效语音岛…")
        try:
            islands = _vad_islands(audio, config, on_progress, cancel_event=cancel_event)
        except ScriptAlignCancelled:
            raise
        except Exception:  # noqa: BLE001 - VAD 失败时退化为「只用骨架 ASR 段」
            log.warning("台本对齐：VAD 失败，跳过语音岛检测", exc_info=True)
            islands = None
        check_cancel()
        progress(0.14, "正在用轻量 ASR 生成锚定骨架…")
        anchor_segments = _skeleton_segments(
            Path(media_path),
            config,
            media_duration_s=duration_s,
            on_progress=on_progress,
            cancel_event=cancel_event,
        )

    check_cancel()
    progress(0.46, "正在把台本行锚定到语音时间窗…")
    anchor = anchor_script_to_segments(
        line_items,
        anchor_segments,
        total_duration=duration_s or None,
        buffer_s=config.anchor_buffer_s,
        min_similarity=config.min_similarity,
        extra_min_s=config.extra_speech_min_s,
    )
    anchor = _rescue_sandwiched_unmatched(
        line_items,
        anchor,
        anchor_segments,
        islands,
        buffer_s=config.anchor_buffer_s,
        extra_min_s=config.extra_speech_min_s,
        total_duration=duration_s or None,
    )

    aligned = anchor.aligned
    if aligned and audio is None:
        # 复用已有字幕作骨架时也要音频做精对齐；VAD 语音岛只在解码后才有。
        progress(0.48, "正在解码音频…")
        audio, sr = _load_audio(media_path, cancel_event=cancel_event)
        if duration_s <= 0:
            duration_s = len(audio) / float(sr or 16000)

    extra_spans = anchor.extra_audio_spans
    if islands is not None and aligned:
        island_extras = _extra_speech_from_islands(
            islands, aligned, min_s=config.extra_speech_min_s
        )
        extra_spans = _merge_extra_audio_spans(
            extra_spans, island_extras, min_s=config.extra_speech_min_s
        )

    cues: list[SubtitleCue] = []
    chunks = _chunk_aligned(aligned, float(config.max_chunk_s or 25.0))
    aligner = _aligner() if (aligned and audio is not None) else None
    total_chunks = max(1, len(chunks))
    for chunk_index, chunk in enumerate(chunks):
        check_cancel()
        chunk_start = min(item.start for item in chunk)
        chunk_end = max(item.end for item in chunk)
        if chunk_end <= chunk_start:
            chunk_end = chunk_start + 0.05
        progress(
            0.50 + 0.44 * (chunk_index / total_chunks),
            f"正在逐字精对齐第 {chunk_index + 1}/{total_chunks} 块…",
        )
        chars: list[TimedChar] = []
        max_aligner_span = max(30.0, float(config.max_chunk_s or 25.0) * 1.5)
        if chunk_end - chunk_start > max_aligner_span:
            log.warning(
                "台本对齐：第 %s 块时间窗过长（%.1fs > %.1fs），跳过逐字对齐退化为按时间窗铺开",
                chunk_index + 1,
                chunk_end - chunk_start,
                max_aligner_span,
            )
        elif aligner is not None and audio is not None:
            a = max(0, int(round(chunk_start * sr)))
            b = min(len(audio), int(round(chunk_end * sr)))
            slice_audio = audio[a:b]
            text = "\n".join(item.text for item in chunk)
            if slice_audio.size > 0:
                try:
                    chars = aligner.align_segment(
                        slice_audio,
                        text,
                        chunk_start,
                        chunk_end,
                        language=config.language,
                    )
                except ScriptAlignCancelled:
                    raise
                except Exception:  # noqa: BLE001 - 单块对齐失败退化为按窗口铺开
                    log.warning(
                        "台本对齐：第 %s 块精对齐失败，退化为按时间窗铺开",
                        chunk_index + 1,
                        exc_info=True,
                    )
                    chars = []
        per_line = _line_chars_from_alignment(chars, chunk) if chars else None
        realigned_lines: set[int] = set()
        if len(chunk) >= 2 and per_line is not None:
            realign_indices: set[int] = set()
            for i, line in enumerate(chunk):
                lc = per_line[i]
                if not lc:
                    continue
                lc_start = lc[0].start
                lc_end = lc[-1].end
                if len(line.text) >= 4 and (lc_end - lc_start) < 0.15:
                    realign_indices.add(i)
                if lc_start < line.start - 1.0 or lc_end > line.end + 1.0:
                    realign_indices.add(i)
                if (
                    i + 1 < len(chunk)
                    and per_line[i + 1]
                    and chunk[i + 1].start + config.anchor_buffer_s
                    >= line.end - config.anchor_buffer_s - 0.2
                ):
                    if (
                        per_line[i + 1][0].start < line.end - config.anchor_buffer_s - 0.8
                        and lc_end < line.end - config.anchor_buffer_s - 0.8
                    ):
                        realign_indices.add(i)
                        realign_indices.add(i + 1)

            if realign_indices and aligner is not None and audio is not None:
                for i in sorted(realign_indices):
                    line = chunk[i]
                    if line.end - line.start > max_aligner_span:
                        continue
                    la = max(0, int(round(line.start * sr)))
                    lb = min(len(audio), int(round(line.end * sr)))
                    sub_audio = audio[la:lb]
                    if sub_audio.size <= 0:
                        continue
                    try:
                        single_chars = aligner.align_segment(
                            sub_audio,
                            line.text,
                            line.start,
                            line.end,
                            language=config.language,
                        )
                    except ScriptAlignCancelled:
                        raise
                    except Exception:  # noqa: BLE001
                        log.warning(
                            "台本对齐：第 %s 行单行二次精对齐失败，保留块内结果",
                            line.line_no,
                            exc_info=True,
                        )
                        single_chars = []
                    if single_chars and "".join(c.ch for c in single_chars) == line.text:
                        per_line[i] = single_chars
                        realigned_lines.add(i)

        for line_index, line in enumerate(chunk):
            if per_line is not None:
                use_start = line.start if line_index in realigned_lines else chunk_start
                use_end = line.end if line_index in realigned_lines else chunk_end
                line_cues = _split_line_cues(
                    line,
                    per_line[line_index],
                    chunk_start=use_start,
                    chunk_end=use_end,
                    cfg=config,
                )
                if not line_cues:
                    line_cues = _spread_line_cues(line, config)
            else:
                line_cues = _spread_line_cues(line, config)
            cues.extend(line_cues)

    cues = _resolve_overlaps(cues)
    if config.preset == "dlsite":
        cues = _enforce_dlsite_bounds(
            cues,
            min_dur=1.0,
            max_dur=12.0,
            max_cue_chars=_dlsite_max_cue_chars(config.language),
            total_duration=duration_s or None,
        )
        cues = _resolve_overlaps(cues)
        fix_plan = plan_align_fixes(cues, fps=24.0)
        for change in fix_plan.get("changes", []):
            idx = int(change["index"])
            new_s = float(change["start"])
            new_e = float(change["end"])
            if 0 <= idx < len(cues) and new_e > new_s and (new_e - new_s) <= 12.0:
                cues[idx].start = round(new_s, 3)
                cues[idx].end = round(new_e, 3)

    progress(0.99, f"已对齐 {len(cues)} 条字幕")
    return ScriptAlignResult(
        cues=cues,
        unmatched_lines=list(anchor.unmatched_lines),
        extra_audio_spans=list(extra_spans),
        matched_lines=len(aligned),
        windows=len(chunks),
        elapsed_s=time.perf_counter() - started,
        preset=config.preset,
    )


# --------------------------------------------------------------------------- 异常项 → QA payload


def _match_cues_for_span(cues: list[SubtitleCue], start: float, end: float) -> list[dict]:
    matched: list[dict] = []
    for cue in cues or []:
        c_start, c_end = float(cue.start), float(cue.end)
        overlap = min(c_end, end) - max(c_start, start)
        if overlap <= 0:
            continue
        cue_dur = max(0.001, c_end - c_start)
        midpoint = (c_start + c_end) / 2.0
        if overlap / cue_dur >= 0.5 or (start <= midpoint <= end):
            matched.append({"start": round(c_start, 3), "end": round(c_end, 3), "text": str(cue.text or "")})
    return matched


def build_script_qa_items(
    unmatched_lines,
    extra_audio_spans,
    cues: list[SubtitleCue] | None = None,
) -> list[dict]:
    """把未匹配台本行与音频多出的即兴段转成标准 QA 条目（kind: unmatched / extra_speech）。"""
    cue_list = list(cues or [])
    items: list[dict] = []
    for raw in unmatched_lines or []:
        if isinstance(raw, dict):
            line_no = int(raw.get("line_no", 0) or 0)
            text = str(raw.get("text") or "").strip()
        else:
            line_no = int(getattr(raw, "line_no", 0) or 0)
            text = str(getattr(raw, "text", raw) or "").strip()
        if not text:
            continue
        items.append(
            {
                "id": f"unmatched:line:{line_no}",
                "kind": "unmatched",
                "group": "low",
                "start": 0.0,
                "end": 0.0,
                "dur": 0.0,
                "peak": None,
                "rule": "script-line-unmatched",
                "rule_label": "台本行未对上音频",
                "text": text[:160],
                "cues": [],
                "label": "台本未匹配",
                "plain": "台本里有这一行，但音频里没找到对应语音（可能声优漏读，或骨架识别没听清）",
                "hint": "回听整段确认：若声优漏读可直接忽略；若确实读了，检查台本是否写错或换引擎重试。",
                "status": "pending",
                "resolution": "",
                "line_no": line_no,
            }
        )
    for span in extra_audio_spans or []:
        if not isinstance(span, dict):
            continue
        start = round(max(0.0, float(span.get("start", 0.0) or 0.0)), 3)
        end = round(max(start + 0.001, float(span.get("end", start) or start)), 3)
        dur = round(end - start, 2)
        text = str(span.get("text") or "").strip()
        if not text:
            text = f"音频多出 {dur:.1f}s 语音（台本无对应行）"
        items.append(
            {
                "id": f"extra_speech:{int(round(start * 1000))}:{int(round(end * 1000))}",
                "kind": "extra_speech",
                "group": "miss",
                "start": start,
                "end": end,
                "dur": dur,
                "peak": None,
                "rule": "script-adlib",
                "rule_label": "台本无对应行",
                "text": text[:160],
                "cues": _match_cues_for_span(cue_list, start, end),
                "label": "音频多出语音",
                "plain": "这段音频里有语音，但台本里没有对应台词（可能是即兴发挥、环境音或台本漏写）",
                "hint": "试听确认：如果是有效台词请手动补一条字幕；如果是音效/喘息可直接忽略。",
                "status": "pending",
                "resolution": "",
            }
        )
    return items


def merge_script_qa_payload(
    existing_payload: str | None,
    media_name: str,
    items: list[dict],
    *,
    cue_count: int = 0,
) -> str:
    """把台本对齐异常项合并进现有质检 payload（保留其他来源的条目与核对进度）。"""
    from .audit import _parse_audit_payload, make_audit_payload

    existing = _parse_audit_payload(existing_payload or "")
    script_kinds = {"unmatched", "extra_speech"}
    kept = [
        dict(item)
        for item in (existing.get("items") or [])
        if isinstance(item, dict) and str(item.get("kind") or "") not in script_kinds
    ]
    kept_ids = {str(item.get("id") or "") for item in kept}
    statuses = {
        str(key): value
        for key, value in (existing.get("statuses") or {}).items()
        if str(key) in kept_ids
    }
    merged = kept + [dict(item) for item in items]
    return make_audit_payload(
        str(media_name or ""),
        merged,
        statuses,
        latest_cue_count=int(cue_count or 0),
        hidden_missed=int(existing.get("hidden_missed") or 0),
        revision=int(existing.get("revision") or 0),
        engine=str(existing.get("engine") or "script_align"),
        phase="done",
        scanned=dict(existing.get("scanned") or {}),
        transcribed_at=float(existing.get("transcribed_at") or 0.0) or None,
    )
