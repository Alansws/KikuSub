"""并行分章模式核心引擎：章节唯一归属、章内 ``1..N`` 映射与子窗口指纹校验。

设计原则：
- **唯一归属规则**：``start <= cue.start < (end if end is not None else inf)``。
  跨章节边界的字幕只归属前一章，保证所有章集合两两互斥且并集覆盖全片。
- 本模块独立承载并行分章的纯逻辑与编排逻辑，避免触碰 ``sessions.py`` /
  ``routes_ai.py`` / ``routes_cues.py`` 的大文件行数预算。
"""

from __future__ import annotations

import math
from collections.abc import Sequence
from typing import TYPE_CHECKING

from fastapi import HTTPException, Request

from core import ai_proposal as proposals
from core import chapters as chapter_store
from core.dual_scope import format_clock
from core.subtitles import SubtitleCue

from .deps import _ensure_chapters_synced, media_duration

if TYPE_CHECKING:
    from .sessions import Session


def cues_owned_by_chapter(
    cues: Sequence[SubtitleCue],
    start: float,
    end: float | None,
) -> list[int]:
    """返回归属本章节时间窗的 1-based 全局条号列表。

    唯一归属判定：``start <= float(cue.start) < (end if end is not None else math.inf)``。
    """
    lo = float(start)
    hi = float(end) if end is not None else math.inf
    return [
        pos
        for pos, cue in enumerate(cues, start=1)
        if lo <= float(cue.start) < hi
    ]


def chapter_source_digest(
    cues: Sequence[SubtitleCue],
    global_indices: Sequence[int],
) -> str:
    """计算指定全局条号列表对应的原文指纹；空列表返回空串。"""
    if not global_indices:
        return ""
    return proposals.source_digest([cues[g - 1].text for g in global_indices])


def map_local_index(global_indices: Sequence[int], local_index: int) -> int:
    """将章内 1-based 序号映射为全局 1-based 条号，越界抛 ``ValueError``。"""
    total = len(global_indices)
    if total == 0:
        raise ValueError("当前章节暂无字幕，无法定位章内序号")
    if local_index < 1 or local_index > total:
        raise ValueError(f"章内条号 {local_index} 超出范围 1..{total}")
    return global_indices[local_index - 1]


def _chapter_range_tc(start: float, end: float) -> str:
    return f"{format_clock(start)}–{format_clock(end)}"


def resolve_chapter_window(
    session: "Session",
    request: Request | None,
    chapter: str,
) -> dict:
    """解析区间章节并返回锁区窗口元数据与实时归属列表。

    仅接受区间章节（``end is not None``）；时刻点或未匹配均抛出 HTTP 422。
    """
    query = str(chapter or "").strip()
    if not query:
        raise HTTPException(status_code=422, detail="chapter 参数不能为空")

    duration = media_duration(request, session)
    _ensure_chapters_synced(request, session, duration)

    with session.lock:
        marks = list(session.chapters or [])
        try:
            mark = chapter_store.find_chapter(marks, query, duration)
        except ValueError as exc:
            raise HTTPException(status_code=422, detail=str(exc)) from exc
        if mark.get("end") is None:
            raise HTTPException(
                status_code=422,
                detail=f"「{mark.get('title') or mark.get('id')}」是时刻点而非区间章节，不能用于并行分章锁区",
            )
        start = float(mark["start"])
        end = float(mark["end"])
        global_indices = cues_owned_by_chapter(session.review_cues, start, end)
        digest = chapter_source_digest(session.review_cues, global_indices)
        label = str(mark.get("title") or "").strip() or _chapter_range_tc(start, end)
        return {
            "chapter_id": str(mark["id"]),
            "label": label,
            "start": start,
            "end": end,
            "start_tc": format_clock(start),
            "end_tc": format_clock(end),
            "range_tc": _chapter_range_tc(start, end),
            "global_indices": global_indices,
            "chapter_digest": digest,
        }


def build_chapter_cues_response(
    session: "Session",
    request: Request,
    chapter: str,
    snapshot_fn,
) -> dict:
    """构造 ``GET /api/cues?chapter=...`` 的章内切片响应体。"""
    win = resolve_chapter_window(session, request, chapter)
    with session.lock:
        total_count = len(session.review_cues)
        global_indices = cues_owned_by_chapter(
            session.review_cues, win["start"], win["end"]
        )
        ch_digest = chapter_source_digest(session.review_cues, global_indices)
        sliced_cues = [
            {
                "start": cue.start,
                "end": cue.end,
                "text": cue.text,
                "id": cue.id,
                "index": g_i,
                "local_index": local_i,
            }
            for local_i, g_i in enumerate(global_indices, start=1)
            for cue in (session.review_cues[g_i - 1],)
        ]
        data = snapshot_fn(session)
        data["cues"] = sliced_cues
        data["count"] = len(sliced_cues)
        data["digest"] = ch_digest or None
        data["chapter"] = win["label"]
        data["chapter_id"] = win["chapter_id"]
        data["chapter_start"] = win["start"]
        data["chapter_end"] = win["end"]
        data["chapter_digest"] = ch_digest
        data["chapter_count"] = len(sliced_cues)
        data["total_count"] = total_count
        data["translations"] = {
            lang: {
                "count": len(track.texts),
                "stale": session.stale_translation(lang),
                "created_at": track.created_at,
                "entry": track.entry,
            }
            for lang, track in session.translations.items()
        }
        return data


__all__ = [
    "build_chapter_cues_response",
    "chapter_source_digest",
    "cues_owned_by_chapter",
    "map_local_index",
    "resolve_chapter_window",
]
