"""ASR 引擎的空闲卸载（P1-1）。

为什么需要它：换引擎复核要先把当前引擎卸掉再装另一个（两个日语引擎同时常驻在
16GB 机器上会换页）。但核对台里连续单条复核时，如果每跑完一句就 `unload()`，
用户会每句都等 20–40s 冷加载。所以：

- **空闲超过 `idle_seconds` 才卸载**（默认 180s，`KIKUSUB_ASR_IDLE_SECONDS` 可覆盖）；
- 每次真正跑片都 `touch()`，连续复核期间不会被卸；
- 整片任务开始时 `release_others(keep=本轮引擎)` 立即把**另一个**引擎让出去，
  但不碰本轮要用的那个。

**租约（2026-11-26 真机事故）：** 只按「最后一次 `touch` 的时间」判空闲是不够的——
一次整片转写可能跑几分钟到几十分钟，期间没有任何 `touch` 落地，空闲巡检就会把
**正在解码的那个引擎**卸掉，解码线程下一次 `self._pipe(...)` 直接
`TypeError: 'NoneType' object is not callable`（真机日志 00:36:08，
`core/transcribe.py:1708`）。所以「用引擎跑片」必须以 `hold(engine_key)` 租约
包起来：租约期间 `sweep()` / `release_others()` / `release_now()` 一律跳过该引擎。
租约退出时自动 `touch`，把空闲窗口从「这轮结束」重新计时，而不是从「这轮开始」。

与 TTS 的 `TTSManager` 是同一种策略（它的默认空闲是 5 分钟），区别是这里只管
ASR 引擎、而且卸载动作委托给 `core.pipeline.release_engine`（唯一出口）。
"""

from __future__ import annotations

import contextlib
import logging
import os
import threading
import time
import weakref

log = logging.getLogger(__name__)

_ACTIVE_RELEASERS: weakref.WeakSet[EngineIdleReleaser] = weakref.WeakSet()
_ACTIVE_LOCK = threading.Lock()


def stop_all_idle_releasers() -> int:
    """停掉进程内所有仍在运行的 `EngineIdleReleaser` 后台线程（测试 teardown 兜底）。"""
    with _ACTIVE_LOCK:
        releasers = list(_ACTIVE_RELEASERS)
    stopped = 0
    for releaser in releasers:
        try:
            releaser.stop()
            stopped += 1
        except Exception:  # noqa: BLE001 - 清理兜底不该炸掉后续测试
            log.warning("停止 EngineIdleReleaser 失败", exc_info=True)
    return stopped

DEFAULT_IDLE_SECONDS = 180.0
DEFAULT_POLL_SECONDS = 5.0
ENV_IDLE = "KIKUSUB_ASR_IDLE_SECONDS"


def _default_release(engine_key: str) -> bool:
    from .pipeline import release_engine

    return release_engine(engine_key)


def _default_release_shared() -> list[str]:
    """卸载不归任何单个引擎的共享缓存（Silero / WhisperSeg / CTC 对齐 / 强制对齐）。"""
    from .shared_release import release_shared_caches

    return release_shared_caches()


class EngineIdleReleaser:
    """记录「哪个引擎最近被用过」，空闲到点就卸载。线程安全。"""

    def __init__(
        self,
        *,
        idle_seconds: float | None = None,
        poll_seconds: float = DEFAULT_POLL_SECONDS,
        clock=time.monotonic,
        release=None,
        release_shared=None,
        autostart: bool = True,
    ) -> None:
        raw = idle_seconds
        if raw is None:
            try:
                raw = float(os.environ.get(ENV_IDLE) or DEFAULT_IDLE_SECONDS)
            except ValueError:
                raw = DEFAULT_IDLE_SECONDS
        # 下限 10s：再短就不是"空闲卸载"，而是给每次点击加一次冷启动。
        self.idle_seconds = max(10.0, float(raw))
        self.poll_seconds = max(0.1, float(poll_seconds))
        self._clock = clock
        self._release = release or _default_release
        # 共享缓存（Silero / WhisperSeg / CTC 对齐 / 强制对齐）不归任何单个引擎，
        # 要等引擎全卸完才跟着卸。测试注入 `release` 时不自动带共享释放——
        # 那会让纯逻辑用例为了一个断言把 torch 拉起来。
        self._release_shared = (
            release_shared
            if release_shared is not None
            else (None if release is not None else _default_release_shared)
        )
        self._last_used: dict[str, float] = {}
        # 正在跑片的引擎（租约计数）：>0 时任何路径都不许卸它。
        self._in_use: dict[str, int] = {}
        self._lock = threading.Lock()
        self._stop = threading.Event()
        self._thread: threading.Thread | None = None
        self._autostart = autostart

    # -- 使用记录 ----------------------------------------------------------

    def touch(self, engine_key: str) -> None:
        """标记引擎刚被用过；顺带把「要不要起后台线程」解决掉。"""
        with self._lock:
            self._last_used[engine_key] = self._clock()
        if self._autostart:
            self._ensure_thread()

    def touched(self) -> list[str]:
        with self._lock:
            return sorted(self._last_used)

    def snapshot(self) -> list[dict]:
        """每个已加载引擎的空闲读数（设置页「本机总览」与 `/api/system/memory` 用）。"""
        now = self._clock()
        with self._lock:
            rows = [
                {
                    "key": key,
                    "idle_s": round(max(0.0, now - used), 1),
                    "in_use": bool(self._in_use.get(key)),
                    "idle_remaining_s": (
                        None
                        if self._in_use.get(key)
                        else round(max(0.0, self.idle_seconds - (now - used)), 1)
                    ),
                }
                for key, used in self._last_used.items()
            ]
        rows.sort(key=lambda row: row["key"])
        return rows

    # -- 租约：跑片期间钉住引擎 --------------------------------------------

    def busy(self, engine_key: str) -> bool:
        """该引擎是否有未结束的租约（正在跑片）。"""
        with self._lock:
            return bool(self._in_use.get(engine_key))

    def acquire(self, engine_key: str) -> None:
        """进入一次「正在使用」租约；同时刷新空闲计时。"""
        if not engine_key:
            return
        with self._lock:
            self._in_use[engine_key] = self._in_use.get(engine_key, 0) + 1
        self.touch(engine_key)

    def relinquish(self, engine_key: str) -> None:
        """结束一次租约；空闲窗口从这一刻重新计时。"""
        if not engine_key:
            return
        with self._lock:
            left = int(self._in_use.get(engine_key, 0)) - 1
            if left > 0:
                self._in_use[engine_key] = left
            else:
                self._in_use.pop(engine_key, None)
        self.touch(engine_key)

    @contextlib.contextmanager
    def hold(self, engine_key: str, reason: str = ""):
        """`with idle.hold(key):` —— 租约期内空闲巡检不会卸载该引擎。

        `engine_key` 为空时是空操作（例如未绑定引擎的测试替身任务），保持调用点
        不用写 `if`。
        """
        if not engine_key:
            yield self
            return
        self.acquire(engine_key)
        try:
            yield self
        finally:
            self.relinquish(engine_key)

    # -- 卸载 --------------------------------------------------------------

    def sweep(self) -> list[str]:
        """卸载所有空闲超时的引擎，返回被卸载的键（测试直接调它，不用等线程）。"""
        now = self._clock()
        with self._lock:
            expired = [
                (key, used)
                for key, used in self._last_used.items()
                if now - used >= self.idle_seconds and not self._in_use.get(key)
            ]
            for key, _used in expired:
                self._last_used.pop(key, None)
        released: list[str] = []
        for key, used in expired:
            try:
                if self._release(key):
                    released.append(key)
                    log.info("ASR 引擎空闲卸载 | %s | 空闲 %.0fs", key, now - used)
            except Exception:  # noqa: BLE001 - 卸载失败不能拖垮后台线程
                log.warning("空闲卸载失败 | %s", key, exc_info=True)
        with self._lock:
            should_release_shared = (
                bool(released) and not self._last_used and not any(self._in_use.values())
            )
        if should_release_shared:
            # 最后一个引擎也走了：VAD / 对齐器这些共享缓存跟着卸，否则「卸载成功」
            # 之后进程 RSS 仍然不降（它们各自几百 MB 到 4.3 GB）。
            self._shared()
        return released

    def release_now_report(self, reason: str = "") -> dict:
        """卸载全部无租约引擎；仅在没有活跃租约且无新引擎时释放共享缓存。"""
        with self._lock:
            keys = [key for key in self._last_used if not self._in_use.get(key)]
            for key in keys:
                self._last_used.pop(key, None)
        released = []
        for key in keys:
            try:
                if self._release(key):
                    released.append(key)
                    log.info("ASR 引擎主动卸载 | %s | %s", key, reason or "无原因")
            except Exception:  # noqa: BLE001
                log.warning("主动卸载失败 | %s", key, exc_info=True)
        with self._lock:
            # 必须同时满足：没有活跃租约，且释放循环期间没有新引擎被 touch/加载
            can_release_shared = not self._last_used and not any(self._in_use.values())
        shared = self._shared() if can_release_shared else []
        return {"released": released, "shared": shared}

    def release_now(self, reason: str = "") -> list[str]:
        return self.release_now_report(reason)["released"]

    def release_others(self, keep: str, reason: str = "") -> list[str]:
        """整片任务开始前，把「不是本轮引擎」的引擎让出去（不碰 keep）。

        正在跑片（有租约）的引擎同样不碰：单槽任务注册表下理论上不会出现，但真出现
        就是同一个 `NoneType` 事故。
        """
        with self._lock:
            keys = [
                key
                for key in self._last_used
                if key != keep and not self._in_use.get(key)
            ]
            for key in keys:
                self._last_used.pop(key, None)
        released = []
        for key in keys:
            try:
                if self._release(key):
                    released.append(key)
                    log.info("ASR 引擎让路 | %s | 保留 %s ｜ %s", key, keep, reason or "")
            except Exception:  # noqa: BLE001
                log.warning("让路卸载失败 | %s", key, exc_info=True)
        return released

    # -- 后台线程 ----------------------------------------------------------

    def _shared(self) -> list[str]:
        """卸载共享缓存；未配置（测试注入 release 的情形）时是空操作。"""
        if self._release_shared is None:
            return []
        try:
            return list(self._release_shared() or [])
        except Exception:  # noqa: BLE001 - 共享缓存释放失败不该影响引擎卸载结果
            log.warning("共享缓存释放失败", exc_info=True)
            return []

    def _ensure_thread(self) -> None:
        with self._lock:
            if self._thread is not None and self._thread.is_alive():
                return
            self._stop.clear()
            self._thread = threading.Thread(
                target=self._loop, name="kikusub-asr-idle", daemon=True
            )
            self._thread.start()
        with _ACTIVE_LOCK:
            _ACTIVE_RELEASERS.add(self)

    def _loop(self) -> None:
        while not self._stop.wait(self.poll_seconds):
            try:
                self.sweep()
            except Exception:  # noqa: BLE001
                log.warning("空闲卸载巡检失败", exc_info=True)

    def stop(self) -> None:
        self._stop.set()
        with self._lock:
            thread = self._thread
            self._thread = None
        if thread is not None and thread is not threading.current_thread():
            thread.join(timeout=1.0)
        with _ACTIVE_LOCK:
            _ACTIVE_RELEASERS.discard(self)

    def shutdown_report(self, reason: str = "") -> dict:
        """退出收尾：停掉巡检线程，无视租约卸载全部引擎与共享缓存，并返回明细。"""
        self.stop()
        with self._lock:
            keys = list(self._last_used)
            self._last_used.clear()
            self._in_use.clear()
        released: list[str] = []
        for key in keys:
            try:
                if self._release(key):
                    released.append(key)
                    log.info("ASR 引擎退出卸载 | %s | %s", key, reason or "应用退出")
            except Exception:  # noqa: BLE001 - 退出阶段不能抛
                log.warning("退出卸载失败 | %s", key, exc_info=True)
        shared = self._shared()
        return {"released": released, "shared": shared}

    def shutdown(self, reason: str = "") -> list[str]:
        """退出收尾：停掉巡检线程，并**无视租约**卸载全部引擎。

        与 `release_now()` 的区别只有一个：这里不看 `_in_use`。退出时正在跑的
        任务已经被 `cancel_all()` 取消，还留着租约的只是还没走到 `finally` 的
        工作线程——它马上会随进程消失，模型却必须当场卸载，否则 sidecar 收尾
        期间还要多占几 GB。
        """
        return self.shutdown_report(reason)["released"]
