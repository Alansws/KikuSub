"""按需预热推理内核（内存生命周期专项 Phase 1）。

**为什么要改**：原先 `server/app.py::_lifespan` 一启动就起后台线程
`import core.pipeline`，而那一行会拉起 torch / transformers / demucs —— 实测
**350–600 MB 常驻内存、约 7 秒**。可大多数会话只做「核对 / 改字 / 导出已有字幕」，
整场都不会用到一个模型：这 500 MB 是纯白吃，而且直接抬高冷启动后的第一眼内存。

**为什么不能简单删掉**：那 7 秒原本被藏在「用户挑文件、看界面」里，删掉预热之后
它会在用户点「开始转写」时暴露。所以保留**同一个后台预热**，只是把触发时机从
「应用启动」改成「真的要用内核时」：

- 渲染层进入转写相关界面 / 用户点选引擎时 → `POST /api/system/warmup`（幂等）；
- 任何真正跑模型的任务在开跑前自己会 import，走的是同一条懒加载路径；
- `KIKUSUB_EAGER_WARMUP=1` 恢复旧行为（测试与排障用，保证 `app.state.device`
  在启动后不久就是精确值）。

本模块只做「什么时候预热」，不碰模型本身。
"""

from __future__ import annotations

import logging
import os
import platform
import sys
import threading

log = logging.getLogger("kikusub.server")

ENV_EAGER = "KIKUSUB_EAGER_WARMUP"

_lock = threading.Lock()
_thread: threading.Thread | None = None
_state: dict = {"started": False, "done": False, "device": "", "error": ""}


def eager_enabled() -> bool:
    """是否沿用「启动即预热」的旧行为（测试与排障用）。"""
    return str(os.environ.get(ENV_EAGER) or "").strip() not in {"", "0", "false", "False"}


def estimated_device() -> str:
    """零开销的设备预估（**不 import torch**）。

    Apple Silicon 上就是 `mps`，其余按 `cpu`。真正加载之后
    `core.transcribe.detect_device()` 会给精确值，这里只用于「还没加载时界面别
    显示成 unknown」。
    """
    if sys.platform == "darwin" and platform.machine() == "arm64":
        return "mps"
    return "cpu"


def torch_loaded() -> bool:
    return "torch" in sys.modules


def ensure_device(app) -> str:
    """拿到「当前该显示的 device」：能现算就现算，否则给零开销预估。

    为什么需要它（2026-12-12 现场缺陷）：预热改成按需之后，`app.state.device`
    只有 `_run()` 会写。但 torch 完全可能被**别的路径**先加载（跑过一次转写、
    点过引擎下载、TTS 试听……），此时 `torch_loaded()` 为 True、预热却没跑过，
    `device` 就永远停在 `unknown`——界面于是显示「unknown 无加速」，看起来像
    MPS 坏了。所以：**torch 已在进程里就当场 `detect_device()`**（零额外开销，
    torch 早就付过代价了），否则给 Apple Silicon 上的预估。

    结果会写回 `app.state.device`，后续请求不再重复判断。
    """
    device = str(getattr(app.state, "device", "") or "")
    if device not in {"", "unknown", "lazy"}:
        return device
    if torch_loaded():
        try:
            from core.transcribe import detect_device

            device = detect_device()
        except Exception:  # noqa: BLE001 - 检测失败不该让诊断接口 500
            log.debug("detect_device 失败，退回预估", exc_info=True)
            device = estimated_device()
        app.state.device = device
        _state["device"] = device
        log.info("加速状态已补检测 | device=%s", device)
        return device
    return estimated_device()


def status(app=None) -> dict:
    """当前预热状态（诊断接口与 `/api/config` 用，只读）。"""
    raw = str(getattr(app.state, "device", "") or "") if app is not None else ""
    device = ensure_device(app) if app is not None else (_state["device"] or estimated_device())
    pending = bool(not torch_loaded() and raw in {"", "unknown", "lazy"})
    return {
        "started": _state["started"],
        "done": _state["done"],
        "error": _state["error"],
        "device": device,
        "pending": pending,
        "torch_loaded": torch_loaded(),
        "eager": eager_enabled(),
    }


def _run(app) -> None:
    try:
        # 预热线程没有请求上下文，得自己确认一次 cwd：`import core.pipeline` 会懒加载
        # torch / transformers，而它们在 import 期就会调 os.getcwd()。
        from core.paths import ensure_usable_cwd

        ensure_usable_cwd()
        from core.transcribe import detect_device

        import core.pipeline  # noqa: F401  —— 真正把 torch 拉起来的就是这一行

        app.state.device = detect_device()
        _state["device"] = app.state.device
        _state["done"] = True
        log.info("内核预热完成 | device=%s", app.state.device)
    except Exception:  # noqa: BLE001 - 预热失败不该影响启动，首次转写会慢一些
        app.state.device = "unavailable"
        _state["error"] = "warmup_failed"
        _state["done"] = True
        log.exception("内核预热失败（不影响启动，首次转写会慢一些）")


def warmup_async(app) -> bool:
    """启动一次后台预热；已启动过就返回 False（幂等，多次调用不会叠加线程）。"""
    global _thread
    with _lock:
        if _state["started"] and _thread is not None and _thread.is_alive():
            return False
        if _state["done"] and _state["device"]:
            return False
        _state["started"] = True
        _thread = threading.Thread(target=_run, args=(app,), daemon=True, name="kikusub-warmup")
        _thread.start()
        return True


def reset_for_tests() -> None:
    """清空状态（单测用；生产路径不需要）。"""
    global _thread
    with _lock:
        _thread = None
        _state.update({"started": False, "done": False, "device": "", "error": ""})
