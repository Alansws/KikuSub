"""翻译风格库的撤销 / 重做快照栈（2026-12-14 / T5）。

为什么**不**并进 `Session.history`（红线 5「历史只有一条线」）：

风格校准库是**跨影片的全局资产**——不加载影片也能改分组、词偏好、样本。
把它塞进单片工作区的 `WorkspaceState` 时间线，意味着「没开影片时按 ⌘Z 什么
也不发生」，而「开了影片时按 ⌘Z 可能撤掉字幕」——两条语义互相污染。所以这里
为它维护**独立的**快照栈：红线 5 禁止的是「按域拆分同一份历史」，不是禁止一个
本来就不属于任何影片的资产拥有自己的历史。

三条硬口径：

1. **按落盘路径隔离**（`KIKUSUB_STYLE_MEMORY_PATH` 让测试 / 截图脚本各用一份，
   栈也必须各存一份，否则 pytest 的临时路径会互相串台）；
2. **上限 50 步**（与核对台同口径），超出从最旧的一端淘汰；
3. **快照是深拷贝**：撤销恢复的是「那次操作之前」的整份 store，不做字段级反向
   操作——反向操作要为每种动作各写一份逆运算，加一个动作就漏一个。

只存内存：进程重启后历史清空。风格库不是文档编辑器，跨会话撤销没有语义
（重启后用户已经不记得上一步是什么了），而落盘一份历史会让「库文件」变成
两套真相。
"""

from __future__ import annotations

import threading
from pathlib import Path

#: 栈上限（步）。
MAX_STEPS = 50

_LOCK = threading.RLock()
#: 路径 → [(操作前的整份 store, 这次动作的中文 label)]
_UNDO: dict[str, list[tuple[dict, str]]] = {}
_REDO: dict[str, list[tuple[dict, str]]] = {}


def _key(path: str | Path) -> str:
    """栈的隔离键：绝对路径（相对路径 / `~` 都归一，`resolve` 顺带解符号链接）。"""
    try:
        return str(Path(path).expanduser().resolve())
    except OSError:  # pragma: no cover - 极端路径（权限 / 长度）下退回原串
        return str(path)


def push(path: str | Path, snapshot: dict, label: str = "") -> None:
    """压入一步「可撤销」，并清空重做栈（新操作让 redo 失效，与所有编辑器一致）。"""
    key = _key(path)
    with _LOCK:
        stack = _UNDO.setdefault(key, [])
        stack.append((snapshot, label))
        if len(stack) > MAX_STEPS:
            del stack[: len(stack) - MAX_STEPS]
        _REDO[key] = []


def undo(path: str | Path, current: dict) -> tuple[dict, str] | None:
    """弹一步撤销：返回 `(要恢复的快照, 被撤销动作的 label)`；空栈返回 None。

    `current` 是**撤销前**的整份 store，压进重做栈——重做要回到的正是它。
    """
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
    """弹一步重做：返回 `(要恢复的快照, 被重做动作的 label)`；空栈返回 None。"""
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
    """给前端的状态：能不能撤销 / 重做，以及那一步叫什么。"""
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
    """清空（测试用；`path=None` 清全部）。"""
    with _LOCK:
        if path is None:
            _UNDO.clear()
            _REDO.clear()
            return
        key = _key(path)
        _UNDO.pop(key, None)
        _REDO.pop(key, None)


__all__ = ["MAX_STEPS", "push", "undo", "redo", "state", "clear"]
