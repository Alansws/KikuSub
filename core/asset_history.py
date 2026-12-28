"""跨项目永久资产共享路径键控内存撤销/重做栈（零框架依赖）。

供 ``core/lexicon_history.py`` 与 ``core/translation_style_history.py`` 各自实例化
互不串台的独立栈实例。不在栈内额外深拷贝（由调用方负责传入独立快照）。
"""

from __future__ import annotations

import threading
from pathlib import Path

DEFAULT_MAX_STEPS = 50


def _normalize_key(path: str | Path) -> str:
    try:
        return str(Path(path).expanduser().resolve())
    except OSError:  # pragma: no cover - 极端路径（权限 / 长度）下退回原串
        return str(path)


class AssetHistoryStack:
    """按资产文件路径隔离的定长内存撤销/重做栈。"""

    def __init__(self, max_steps: int = DEFAULT_MAX_STEPS) -> None:
        self.max_steps = int(max_steps)
        self._lock = threading.RLock()
        self._undo: dict[str, list[tuple[dict, str]]] = {}
        self._redo: dict[str, list[tuple[dict, str]]] = {}

    def push(self, path: str | Path, snapshot: dict, label: str = "") -> None:
        key = _normalize_key(path)
        with self._lock:
            stack = self._undo.setdefault(key, [])
            stack.append((snapshot, label))
            if len(stack) > self.max_steps:
                del stack[: len(stack) - self.max_steps]
            self._redo[key] = []

    def undo(self, path: str | Path, current: dict) -> tuple[dict, str] | None:
        key = _normalize_key(path)
        with self._lock:
            stack = self._undo.get(key) or []
            if not stack:
                return None
            snapshot, label = stack.pop()
            redo = self._redo.setdefault(key, [])
            redo.append((current, label))
            if len(redo) > self.max_steps:
                del redo[: len(redo) - self.max_steps]
            return snapshot, label

    def redo(self, path: str | Path, current: dict) -> tuple[dict, str] | None:
        key = _normalize_key(path)
        with self._lock:
            stack = self._redo.get(key) or []
            if not stack:
                return None
            snapshot, label = stack.pop()
            undo_stack = self._undo.setdefault(key, [])
            undo_stack.append((current, label))
            if len(undo_stack) > self.max_steps:
                del undo_stack[: len(undo_stack) - self.max_steps]
            return snapshot, label

    def state(self, path: str | Path) -> dict:
        key = _normalize_key(path)
        with self._lock:
            undo_stack = self._undo.get(key) or []
            redo_stack = self._redo.get(key) or []
            return {
                "can_undo": bool(undo_stack),
                "can_redo": bool(redo_stack),
                "undo_label": undo_stack[-1][1] if undo_stack else "",
                "redo_label": redo_stack[-1][1] if redo_stack else "",
            }

    def clear(self, path: str | Path | None = None) -> None:
        with self._lock:
            if path is None:
                self._undo.clear()
                self._redo.clear()
                return
            key = _normalize_key(path)
            self._undo.pop(key, None)
            self._redo.pop(key, None)


__all__ = ["DEFAULT_MAX_STEPS", "AssetHistoryStack"]
