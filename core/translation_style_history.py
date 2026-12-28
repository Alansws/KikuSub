"""翻译风格库的撤销 / 重做快照栈（2026-12-14 / T5）。

实现已收敛到共享底座 ``core/asset_history.py``；本模块持有独立栈实例并薄转发
公开 API，与 ``core/lexicon_history.py`` 互不串台。

只存内存、按落盘路径隔离、上限 50 步，不并入 ``Session.history``（风格库是
跨影片全局资产，红线 5 管的是单片工作区时间线）。
"""

from __future__ import annotations

from pathlib import Path

from .asset_history import AssetHistoryStack

#: 栈上限（步）。
MAX_STEPS = 50
_STACK = AssetHistoryStack(MAX_STEPS)


def push(path: str | Path, snapshot: dict, label: str = "") -> None:
    """压入一步「可撤销」，并清空重做栈（新操作让 redo 失效，与所有编辑器一致）。"""
    _STACK.push(path, snapshot, label)


def undo(path: str | Path, current: dict) -> tuple[dict, str] | None:
    """弹一步撤销：返回 `(要恢复的快照, 被撤销动作的 label)`；空栈返回 None。"""
    return _STACK.undo(path, current)


def redo(path: str | Path, current: dict) -> tuple[dict, str] | None:
    """弹一步重做：返回 `(要恢复的快照, 被重做动作的 label)`；空栈返回 None。"""
    return _STACK.redo(path, current)


def state(path: str | Path) -> dict:
    """给前端的状态：能不能撤销 / 重做，以及那一步叫什么。"""
    return _STACK.state(path)


def clear(path: str | Path | None = None) -> None:
    """清空（测试用；`path=None` 清全部）。"""
    _STACK.clear(path)


__all__ = ["MAX_STEPS", "push", "undo", "redo", "state", "clear"]
