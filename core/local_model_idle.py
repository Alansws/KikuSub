"""本机 LM Studio 模型的托管登记与空闲卸载（内存生命周期专项 Phase 0）。

为什么需要它：`core/ai_local_model.py` 原先只有 `load()`。KikuSub 会主动把 27B
模型加载到 LM Studio（`--ctx-size 2048`），而 LM Studio 默认带
`--load-mode mmap+mlock`——这份 16.16 GB 会被内核 `mlock` 钉死在物理内存里，
**既不能压缩也不能换出**。没有卸载路径时，用户彻底退出 KikuSub 也拿不回这 16 GB
（本机 2026-12-12 实测：`llama-server` 常驻 34 小时、`vm_stat` 的
`Pages wired down` 高达 20.24 GB）。

设计要点（与 `core/engine_idle.py` 的 `EngineIdleReleaser` 同构，方便互相读懂）：

- **只登记 KikuSub 自己加载过的模型**（`(base_url, model)` 二元组）。用户在
  KikuSub 之外用 LM Studio 跑的别的模型不在表里，`unload_managed()` 不会误杀。
- **租约（`hold()`）**：单句判定 / 看图 / 短批推理期间 `hold()`，期间任何
  `sweep()` / `release_now()` / `release_before_heavy()` 都跳过该模型——否则
  用户会在一次判定跑到一半时被卸载，下一次请求直接 404。
- **空闲超时**默认 300s（`KIKUSUB_LOCAL_LLM_IDLE_SECONDS` 可覆盖，
  `KIKUSUB_LOCAL_LLM_AUTO_UNLOAD=0` 可整机关闭），与设置页开关同源。
- **重任务让路**：启动重型 ASR / 人声分离前调 `release_before_heavy()`，
  让出统一内存（5 GB ASR + 16 GB LLM 同时驻留会把整机压到换页）。
- **退出卸载**：`unload_managed(timeout)` 无视租约、硬超时、失败静默——
  退出路径上任何异常都会变成「⌘Q 卡住」。

不 import torch / onnxruntime，也不 import `server.*`。
"""

from __future__ import annotations

import logging
import os
import threading
import time
import weakref
from dataclasses import dataclass, field

from . import ai_local_model

log = logging.getLogger(__name__)

_ACTIVE_TRACKERS: weakref.WeakSet[LocalModelIdleTracker] = weakref.WeakSet()
_ACTIVE_LOCK = threading.Lock()


def stop_all_local_model_trackers() -> int:
    """停掉进程内所有仍在运行的 `LocalModelIdleTracker` 后台线程（测试 teardown 兜底）。"""
    with _ACTIVE_LOCK:
        trackers = list(_ACTIVE_TRACKERS)
    stopped = 0
    for tracker in trackers:
        try:
            tracker.stop()
            stopped += 1
        except Exception:  # noqa: BLE001
            log.warning("停止 LocalModelIdleTracker 失败", exc_info=True)
    return stopped

DEFAULT_IDLE_SECONDS = 300.0
DEFAULT_POLL_SECONDS = 5.0
ENV_IDLE = "KIKUSUB_LOCAL_LLM_IDLE_SECONDS"
ENV_AUTO_UNLOAD = "KIKUSUB_LOCAL_LLM_AUTO_UNLOAD"


def _root(base_url: str) -> str:
    """把 base_url 收敛成 `scheme://host:port`，让 `/v1` 与否算同一个模型。"""
    try:
        return ai_local_model._root(base_url)  # noqa: SLF001 - 同域内部工具
    except Exception:  # noqa: BLE001 - 非法地址按原样登记，卸载时会优雅失败
        return str(base_url or "").strip()


def _default_unload(base_url: str, model: str) -> dict:
    return ai_local_model.unload(base_url, model)


@dataclass
class _Entry:
    base_url: str
    model: str
    last_used: float
    in_use: int = 0
    unloads: int = 0
    extra: dict = field(default_factory=dict)


class LocalModelIdleTracker:
    """登记 + 空闲卸载本机 LM Studio 托管模型。线程安全。"""

    def __init__(
        self,
        *,
        idle_seconds: float | None = None,
        poll_seconds: float = DEFAULT_POLL_SECONDS,
        clock=time.monotonic,
        unload=None,
        autostart: bool = True,
        enabled: bool | None = None,
    ) -> None:
        raw = idle_seconds
        if raw is None:
            try:
                raw = float(os.environ.get(ENV_IDLE) or DEFAULT_IDLE_SECONDS)
            except ValueError:
                raw = DEFAULT_IDLE_SECONDS
        # 下限 30s：再短就不是「空闲卸载」，而是给每次单句判定加一次 27B 冷加载。
        self.idle_seconds = max(30.0, float(raw))
        self.poll_seconds = max(0.5, float(poll_seconds))
        self._clock = clock
        self._unload = unload or _default_unload
        self._entries: dict[tuple[str, str], _Entry] = {}
        self._lock = threading.Lock()
        self._stop = threading.Event()
        self._thread: threading.Thread | None = None
        self._autostart = autostart
        if enabled is None:
            enabled = (os.environ.get(ENV_AUTO_UNLOAD) or "1").strip() not in {"0", "false", "off"}
        self.enabled = bool(enabled)
        self.unload_on_quit: bool = True

    # -- 登记 --------------------------------------------------------------

    def note_loaded(self, base_url: str, model: str) -> None:
        """记一笔「这个模型是 KikuSub 自己加载/正在用的」。"""
        key = (_root(base_url), str(model or "").strip())
        if not key[0] or not key[1]:
            return
        with self._lock:
            entry = self._entries.get(key)
            if entry is None:
                entry = _Entry(base_url=key[0], model=key[1], last_used=self._clock())
                self._entries[key] = entry
            else:
                entry.last_used = self._clock()
        if self._autostart and self.enabled:
            self._ensure_thread()

    def touch(self, base_url: str, model: str) -> None:
        """刷新空闲计时（每次真正发请求给该模型前调）。"""
        key = (_root(base_url), str(model or "").strip())
        with self._lock:
            entry = self._entries.get(key)
            if entry is not None:
                entry.last_used = self._clock()

    def forget(self, base_url: str, model: str) -> None:
        key = (_root(base_url), str(model or "").strip())
        with self._lock:
            self._entries.pop(key, None)

    # -- 租约 --------------------------------------------------------------

    def busy(self, base_url: str, model: str) -> bool:
        key = (_root(base_url), str(model or "").strip())
        with self._lock:
            entry = self._entries.get(key)
            return bool(entry and entry.in_use)

    def acquire(self, base_url: str, model: str) -> None:
        key = (_root(base_url), str(model or "").strip())
        if not key[0] or not key[1]:
            return
        with self._lock:
            entry = self._entries.get(key)
            if entry is None:
                entry = _Entry(base_url=key[0], model=key[1], last_used=self._clock())
                self._entries[key] = entry
            entry.in_use += 1
            entry.last_used = self._clock()
        if self._autostart and self.enabled:
            self._ensure_thread()

    def relinquish(self, base_url: str, model: str) -> None:
        key = (_root(base_url), str(model or "").strip())
        with self._lock:
            entry = self._entries.get(key)
            if entry is None:
                return
            entry.in_use = max(0, entry.in_use - 1)
            entry.last_used = self._clock()

    def hold(self, base_url: str, model: str):
        """`with tracker.hold(url, model):` —— 租约期内绝不自动卸载。"""
        import contextlib

        @contextlib.contextmanager
        def _lease():
            if not (base_url and str(model or "").strip()):
                yield self
                return
            self.acquire(base_url, model)
            try:
                yield self
            finally:
                self.relinquish(base_url, model)

        return _lease()

    # -- 状态 --------------------------------------------------------------

    def entries(self) -> list[dict]:
        now = self._clock()
        with self._lock:
            rows = []
            for entry in self._entries.values():
                idle = max(0.0, now - entry.last_used)
                rows.append(
                    {
                        "base_url": entry.base_url,
                        "model": entry.model,
                        "in_use": entry.in_use,
                        "idle_s": round(idle, 1),
                        "idle_remaining_s": (
                            None if entry.in_use else round(max(0.0, self.idle_seconds - idle), 1)
                        ),
                        "unloads": entry.unloads,
                    }
                )
            rows.sort(key=lambda row: row["model"])
            return rows

    def models(self) -> list[str]:
        with self._lock:
            return sorted({entry.model for entry in self._entries.values()})

    # -- 卸载 --------------------------------------------------------------

    def _unload_keys(self, keys: list[tuple[str, str]], reason: str) -> list[dict]:
        done: list[dict] = []
        for key in keys:
            with self._lock:
                entry = self._entries.pop(key, None)
            if entry is None:
                continue
            try:
                result = self._unload(entry.base_url, entry.model)
            except Exception as exc:  # noqa: BLE001 - 卸载失败不能拖垮调用方
                log.warning("本地模型卸载失败 | %s | %s", entry.model, exc)
                continue
            done.append({"model": entry.model, "base_url": entry.base_url, "result": result})
            log.info("本地模型已卸载 | %s | %s", entry.model, reason or "无原因")
        return done

    def sweep(self) -> list[dict]:
        """卸载所有空闲超时且无租约的托管模型。"""
        if not self.enabled:
            return []
        now = self._clock()
        with self._lock:
            expired = [
                key
                for key, entry in self._entries.items()
                if not entry.in_use and now - entry.last_used >= self.idle_seconds
            ]
        return self._unload_keys(expired, f"空闲超过 {int(self.idle_seconds)}s")

    def release_now(self, reason: str = "") -> list[dict]:
        """立刻卸载全部**无租约**的托管模型（设置页「释放模型内存」/ 退出前）。"""
        with self._lock:
            keys = [key for key, entry in self._entries.items() if not entry.in_use]
        return self._unload_keys(keys, reason or "主动释放")

    def release_before_heavy(self, reason: str = "") -> list[dict]:
        """重型任务（ASR / 人声分离 / 本地批处理）开跑前让出统一内存。"""
        return self.release_now(reason or "重型任务前让路")

    def unload_managed(self, timeout: float = 2.0, *, respect_policy: bool = False) -> dict:
        """退出路径：无视租约卸载全部托管模型，**硬超时**且绝不抛错。

        LM Studio 的 unload 走 HTTP，卡住就是「⌘Q 卡住」。所以放到后台线程里做，
        主进程只等 `timeout` 秒；超时就放弃（模型留给用户下次启动时再卸）。
        """
        if respect_policy and not getattr(self, "unload_on_quit", True):
            return {
                "ok": True,
                "unloaded": [],
                "already_unloaded": True,
                "skipped": True,
                "reason": "disabled_by_setting",
            }
        with self._lock:
            keys = list(self._entries)
        if not keys:
            return {"ok": True, "unloaded": [], "already_unloaded": True}

        box: dict = {"done": [], "finished": False}

        def run() -> None:
            try:
                box["done"] = self._unload_keys(keys, "应用退出")
            finally:
                box["finished"] = True

        worker = threading.Thread(target=run, name="kikusub-local-llm-quit", daemon=True)
        worker.start()
        worker.join(timeout=max(0.1, float(timeout)))
        if not box["finished"]:
            log.warning("退出卸载本地模型超时（%.1fs），放弃本次卸载", timeout)
            return {"ok": False, "unloaded": [], "reason": "timeout", "timeout_s": timeout}
        done = box["done"]
        return {"ok": True, "unloaded": [item["model"] for item in done], "already_unloaded": not done}

    # -- 后台线程 ----------------------------------------------------------

    def _ensure_thread(self) -> None:
        with self._lock:
            if self._thread is not None and self._thread.is_alive():
                return
            self._stop.clear()
            self._thread = threading.Thread(
                target=self._loop, name="kikusub-local-llm-idle", daemon=True
            )
            self._thread.start()
        with _ACTIVE_LOCK:
            _ACTIVE_TRACKERS.add(self)

    def _loop(self) -> None:
        while not self._stop.wait(self.poll_seconds):
            try:
                self.sweep()
            except Exception:  # noqa: BLE001
                log.warning("本地模型空闲巡检失败", exc_info=True)

    def stop(self) -> None:
        self._stop.set()
        with self._lock:
            thread = self._thread
            self._thread = None
        if thread is not None and thread is not threading.current_thread():
            thread.join(timeout=1.0)
        with _ACTIVE_LOCK:
            _ACTIVE_TRACKERS.discard(self)


#: 进程内单例：`core/ai_local_model.load()` 成功后自动登记到这里，
#: `server/routes_memory.py` 与 `server/app.py` 的退出收尾都读它。
TRACKER = LocalModelIdleTracker()


def configure_from_settings(settings: dict, tracker: LocalModelIdleTracker | None = None) -> dict:
    """把设置页的两项偏好落到进程内托管表上（启动时调一次，改动后调一次）。

    - `local_llm_idle_seconds`：0 / 负数 = 关闭空闲自动卸载（`enabled=False`）；
    - `auto_unload_local_llm_on_quit`：False 时退出也不卸（用户显式要求「别动我的
      LM Studio」，比如他同时在别的工具里用着同一个模型）。

    缺字段（老 settings.json）时保持构造时的默认值，不做任何改动。
    """
    target = tracker or TRACKER
    out = {
        "idle_seconds": target.idle_seconds,
        "enabled": target.enabled,
        "unload_on_quit": target.unload_on_quit,
    }
    if not isinstance(settings, dict):
        return out
    seconds = settings.get("local_llm_idle_seconds")
    if isinstance(seconds, int) and not isinstance(seconds, bool):
        if seconds <= 0:
            target.enabled = False
        else:
            target.enabled = True
            target.idle_seconds = max(30.0, float(seconds))
    unload_on_quit = settings.get("auto_unload_local_llm_on_quit")
    if isinstance(unload_on_quit, bool):
        target.unload_on_quit = unload_on_quit
        out["unload_on_quit"] = unload_on_quit
    out["idle_seconds"] = target.idle_seconds
    out["enabled"] = target.enabled
    if not target.enabled:
        target.stop()
    elif target._autostart:
        with target._lock:
            has_entries = bool(target._entries)
        if has_entries:
            target._ensure_thread()
    return out
