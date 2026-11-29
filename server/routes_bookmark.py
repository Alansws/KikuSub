"""校对断点（进度书签）路由。

一部片只有**一条**水位线：表示「上次真正精校到这里」。它和字幕、译文、质检、
导出设置共用 `Session.history` 那一条时间线，所以标记 / 推进 / 清除都能被 ⌘Z
一步撤回；换片按媒体身份从边车恢复（`core/review_bookmark.py`）。

为什么不放在 `routes_session.py`：那边只负责「会话 ↔ 媒体」的绑定；断点是一类
可编辑的工作区状态，与章节 / 字幕同级，单独一页更好定位。
"""

from __future__ import annotations

from fastapi import APIRouter, Depends
from pydantic import BaseModel

from .deps import get_session
from .routes_cues import _snapshot
from .security import require_token
from .sessions import Session

router = APIRouter(tags=["bookmark"], dependencies=[Depends(require_token)])


class BookmarkRequest(BaseModel):
    """全片唯一的水位线。字段全部可选，空对象 = 清除断点。"""

    time: float = 0.0
    cue_index: int = -1
    cue_start: float = 0.0
    cue_end: float = 0.0
    text: str = ""
    # 历史列表里显示的操作说明（「标记校对断点到 00:47:11.640」等）。
    label: str = ""


@router.get("/api/bookmark")
def read_bookmark(session: Session = Depends(get_session)) -> dict:
    """当前会话的断点（没设置时为 `{}`）。"""
    return {"bookmark": session.bookmark_state()}


@router.post("/api/bookmark")
def set_bookmark(
    payload: BookmarkRequest,
    session: Session = Depends(get_session),
) -> dict:
    """标记 / 推进断点：一步统一历史，⌘Z 能退回上一处。"""
    session.set_bookmark(payload.model_dump(), label=payload.label)
    return {**_snapshot(session)}


@router.delete("/api/bookmark")
def clear_bookmark(session: Session = Depends(get_session)) -> dict:
    """清除断点（同样进历史，可 ⌘Z 撤回）。"""
    session.set_bookmark({}, label="清除校对断点")
    return {**_snapshot(session)}
