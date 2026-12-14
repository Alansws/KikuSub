"""个人词库的独立 50 步快照撤销栈（2026-12-15）。

与 ``core/translation_style_history.py`` 同构：词库是跨影片的全局资产，不并入
``Session.history``（红线 5 管的是单片工作区的那一条时间线）。栈按
``lexicon.json`` 的绝对路径隔离，快照是写入前整份 payload 的深拷贝（cards /
fillers / ignored_pairs），所以撤销不需要为每种动作写逆运算。只存内存。
"""

from __future__ import annotations

import threading
from pathlib import Path

MAX_STEPS = 50

_LOCK = threading.RLock()
_UNDO: dict[str, list[tuple[dict, str]]] = {}
_REDO: dict[str, list[tuple[dict, str]]] = {}


def _key(path: str | Path) -> str:
    try:
        return str(Path(path).expanduser().resolve())
    except OSError:  # pragma: no cover
        return str(path)


def push(path: str | Path, snapshot: dict, label: str = "") -> None:
    key = _key(path)
    with _LOCK:
        stack = _UNDO.setdefault(key, [])
        stack.append((snapshot, label))
        if len(stack) > MAX_STEPS:
            del stack[: len(stack) - MAX_STEPS]
        _REDO[key] = []


def undo(path: str | Path, current: dict) -> tuple[dict, str] | None:
    key = _key(path)
    with _LOCK:
        stack = _UNDO.get(key) or []
        if not stack:
            return None
        snapshot, label = stack.pop()
        redo = _REDO.setdefault(key, [])
        redo.append((current, label))
        if len(redo) > MAX_STEPS:
            del redo[: len(redo) - MAX_STEPS]
        return snapshot, label


def redo(path: str | Path, current: dict) -> tuple[dict, str] | None:
    key = _key(path)
    with _LOCK:
        stack = _REDO.get(key) or []
        if not stack:
            return None
        snapshot, label = stack.pop()
        undo_stack = _UNDO.setdefault(key, [])
        undo_stack.append((current, label))
        if len(undo_stack) > MAX_STEPS:
            del undo_stack[: len(undo_stack) - MAX_STEPS]
        return snapshot, label


def state(path: str | Path) -> dict:
    key = _key(path)
    with _LOCK:
        undo_stack = _UNDO.get(key) or []
        redo_stack = _REDO.get(key) or []
        return {
            "can_undo": bool(undo_stack),
            "can_redo": bool(redo_stack),
            "undo_label": undo_stack[-1][1] if undo_stack else "",
            "redo_label": redo_stack[-1][1] if redo_stack else "",
        }


def clear(path: str | Path | None = None) -> None:
    with _LOCK:
        if path is None:
            _UNDO.clear()
            _REDO.clear()
            return
        key = _key(path)
        _UNDO.pop(key, None)
        _REDO.pop(key, None)


__all__ = ["MAX_STEPS", "push", "undo", "redo", "state", "clear"]
