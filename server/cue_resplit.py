"""多句选区按播放头原子重断为两句（N → 2）的纯业务编排。

独立成模块以遵守 ``server/sessions.py`` 与 ``server/routes_cues.py`` 的行数预算；
在 ``with session.lock:`` 内直接复用会话的基线、历史记录与疑难标记落盘能力。
"""

from __future__ import annotations

from collections import Counter
import time
from typing import TYPE_CHECKING

from core.review_flags import fresh_id_for, resplit_flags
from core.subtitles import SubtitleCue, join_cue_texts

if TYPE_CHECKING:
    from .sessions import Session


def resplit_session_cues(
    session: "Session",
    *,
    indices: list[int],
    at: float,
    left_text: str,
    right_text: str,
    translations: dict[str, tuple[str, str]] | None = None,
    min_duration: float = 0.05,
) -> int:
    """将连续选区 ``indices`` 在播放头 ``at`` 处原子重断为两条字幕。

    成功返回新前半句的下标 ``first``；参数不合法返回 ``-1``。
    """
    with session.lock:
        from .chapter_leases import assert_session_writable

        assert_session_writable(session, "resplit")
        ordered = sorted({int(i) for i in indices})
        if len(ordered) < 1:
            return -1
        first, last = ordered[0], ordered[-1]
        if ordered != list(range(first, last + 1)):
            return -1
        if first < 0 or last >= len(session.review_cues):
            return -1
        if not str(left_text or "").strip() and not str(right_text or "").strip():
            return -1

        span = session.review_cues[first : last + 1]
        range_counts = Counter((c.start, c.end) for c in session.review_cues)
        if any(range_counts[(c.start, c.end)] > 1 for c in span):
            return -1
        span_start = min(c.start for c in span)
        span_end = max(c.end for c in span)
        point = round(float(at), 3)
        if point - span_start < min_duration or span_end - point < min_duration:
            return -1

        total_before = len(session.review_cues)
        session._ensure_baseline()

        left_cue = SubtitleCue(
            start=span_start,
            end=point,
            text=left_text,
            id=span[0].id,
        )
        right_id = fresh_id_for(point, span_end, right_text, session.review_cues)
        right_cue = SubtitleCue(
            start=point,
            end=span_end,
            text=right_text,
            id=right_id,
        )
        session.review_cues[first : last + 1] = [left_cue, right_cue]

        left_members: list[SubtitleCue] = []
        right_members: list[SubtitleCue] = []
        split_members: list[SubtitleCue] = []
        left_set: set[int] = set()
        right_set: set[int] = set()
        split_set: set[int] = set()
        for offset, cue in enumerate(span):
            if cue.end <= point + 1e-6:
                left_members.append(cue)
                left_set.add(offset)
            elif cue.start >= point - 1e-6:
                right_members.append(cue)
                right_set.add(offset)
            else:
                split_members.append(cue)
                split_set.add(offset)

        session.uncertain = resplit_flags(
            session.uncertain,
            left_members,
            right_members,
            split_members,
            left_cue,
            right_cue,
            at=time.time(),
        )
        session._persist_uncertain()

        left_indices = [i for i in range(len(span)) if i in left_set or i in split_set]
        right_indices = [i for i in range(len(span)) if i in right_set]
        for lang, track in session.translations.items():
            while len(track.texts) < total_before:
                track.texts.append("")
            while len(track.base) < total_before:
                track.base.append("")
            while len(track.ai_initial) < total_before:
                track.ai_initial.append("")
            while len(track.ai_initial_base) < total_before:
                track.ai_initial_base.append("")

            if translations is not None and lang in translations:
                left_tr, right_tr = translations[lang]
                track.texts[first : last + 1] = [left_tr, right_tr]
                track.base[first : last + 1] = [left_cue.text, right_cue.text]
            else:
                old_texts = track.texts[first : last + 1]
                old_bases = track.base[first : last + 1]
                track.texts[first : last + 1] = [
                    join_cue_texts([old_texts[i] for i in left_indices]),
                    join_cue_texts([old_texts[i] for i in right_indices]),
                ]
                track.base[first : last + 1] = [
                    join_cue_texts([old_bases[i] for i in left_indices]),
                    join_cue_texts([old_bases[i] for i in right_indices]),
                ]

            track.ai_initial[first : last + 1] = ["", ""]
            track.ai_initial_base[first : last + 1] = ["", ""]

        session._drop_translation_undo()
        label = (
            f"重断第 {first + 1} 条字幕为 2 条"
            if len(span) == 1
            else f"重断 {len(span)} 条字幕为 2 条"
        )
        session._record(
            label,
            focus_index=first,
            focus_time=round(float(span_start), 3),
        )
        if session.translations:
            session.bump("cues", "translations")
        else:
            session.bump("cues")
        return first
