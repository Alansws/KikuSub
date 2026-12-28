"""核对台「多句选区按播放头重断为两句」路由。"""

from __future__ import annotations

from collections import Counter

from fastapi import APIRouter, Depends, HTTPException, Request
from pydantic import BaseModel

from .cue_resplit import resplit_session_cues
from .deps import get_session, note_actor_activity
from .payloads import _snapshot
from .sessions import Session
from .security import require_token

router = APIRouter(dependencies=[Depends(require_token)])

MIN_RESPLIT_GAP = 0.05


class ResplitCuesBody(BaseModel):
    indices: list[int]
    at: float
    left_text: str
    right_text: str
    translations: dict[str, list[str]] | None = None


@router.post("/api/cues/resplit")
def resplit_cues(
    payload: ResplitCuesBody,
    request: Request,
    session: Session = Depends(get_session),
) -> dict:
    """把连续选中的 N 条字幕（N ≥ 1；单句时即 1 → 2）在播放头处原子重断为 2 条（一次历史、全语种同步）。"""
    ordered = sorted({int(i) for i in payload.indices})
    if len(ordered) < 1:
        raise HTTPException(status_code=422, detail="至少选中 1 条连续字幕")
    if ordered != list(range(ordered[0], ordered[-1] + 1)):
        raise HTTPException(status_code=422, detail="选中的字幕不连续")
    first, last = ordered[0], ordered[-1]
    with session.lock:
        if first < 0 or last >= len(session.review_cues):
            raise HTTPException(status_code=422, detail="选区字幕下标越界")
        if not payload.left_text.strip() and not payload.right_text.strip():
            raise HTTPException(status_code=422, detail="两侧字幕不能同时为空")

        span = session.review_cues[first : last + 1]
        range_counts = Counter((c.start, c.end) for c in session.review_cues)
        if any(range_counts[(c.start, c.end)] > 1 for c in span):
            raise HTTPException(status_code=422, detail="同一时间区间有多条字幕，无法重断为两句")
        span_start = min(c.start for c in span)
        span_end = max(c.end for c in span)
        point = round(float(payload.at), 3)
        if point - span_start < MIN_RESPLIT_GAP or span_end - point < MIN_RESPLIT_GAP:
            raise HTTPException(
                status_code=422,
                detail=f"播放头必须落在选区内部（距两端至少 {MIN_RESPLIT_GAP} 秒）",
            )

        parsed_tr: dict[str, tuple[str, str]] | None = None
        if payload.translations is not None:
            parsed_tr = {}
            for lang, pair in payload.translations.items():
                if not isinstance(pair, list) or len(pair) != 2:
                    raise HTTPException(status_code=422, detail="译文重断参数必须为两条文本")
                parsed_tr[lang] = (str(pair[0]), str(pair[1]))

        index = resplit_session_cues(
            session,
            indices=ordered,
            at=payload.at,
            left_text=payload.left_text,
            right_text=payload.right_text,
            translations=parsed_tr,
            min_duration=MIN_RESPLIT_GAP,
        )
        if index < 0:
            raise HTTPException(status_code=422, detail="重断字幕失败")

        focus_time = (
            session.review_cues[index].start
            if 0 <= index < len(session.review_cues)
            else None
        )
        undo_lbl = session.undo_label() or f"重断第 {index + 1} 条附近字幕"

    note_actor_activity(
        request,
        session,
        undo_lbl,
        focus_index=index,
        focus_time=focus_time,
    )
    return {**_snapshot(session), "index": index}
