"""个人词库的独立 50 步快照撤销栈（2026-12-15）。

实现已收敛到共享底座 ``core/asset_history.py``；本模块持有独立栈实例并薄转发
公开 API，与 ``core/translation_style_history.py`` 互不串台。
"""

from __future__ import annotations

from pathlib import Path

from .asset_history import AssetHistoryStack

MAX_STEPS = 50
_STACK = AssetHistoryStack(MAX_STEPS)


def push(path: str | Path, snapshot: dict, label: str = "") -> None:
    _STACK.push(path, snapshot, label)


def undo(path: str | Path, current: dict) -> tuple[dict, str] | None:
    return _STACK.undo(path, current)


def redo(path: str | Path, current: dict) -> tuple[dict, str] | None:
    return _STACK.redo(path, current)


def state(path: str | Path) -> dict:
    return _STACK.state(path)


def clear(path: str | Path | None = None) -> None:
    _STACK.clear(path)


__all__ = ["MAX_STEPS", "push", "undo", "redo", "state", "clear"]
