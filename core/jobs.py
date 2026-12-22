"""重任务互斥与取消令牌。

背景：Gradio 的队列默认允许 4 个事件并发，而模型引擎是进程内单例。
如果沿用「模块级 threading.Event」，两个浏览器会话会互相打断，统计字段也会
互相覆盖。这里把「谁能取消谁」收敛到一个显式注册表：

* 同一时刻只允许一个重任务（转写/局部转写）持有令牌；
* 令牌归属于发起它的 Gradio session；
* 只有令牌所属 session 才能取消它，别的会话点「打断」什么也不会发生；
* 任务结束（包括异常/客户端断开）必须调用 ``finish`` 释放槽位。

本模块只依赖标准库，便于在轻量 CI 中直接测试。
"""

from __future__ import annotations

import os
import threading
import time
import uuid
from dataclasses import dataclass, field

SLOT_COMPUTE = "compute"
SLOT_IO = "io"
VALID_SLOTS: tuple[str, ...] = (SLOT_COMPUTE, SLOT_IO)
SLOT_LABELS: dict[str, str] = {
    SLOT_COMPUTE: "本地计算槽",
    SLOT_IO: "网络 I/O 槽",
}
KIND_SLOT: dict[str, str] = {
    "transcribe": SLOT_COMPUTE,
    "dual": SLOT_COMPUTE,
    "compare": SLOT_COMPUTE,
    "proxy": SLOT_COMPUTE,
    "export": SLOT_COMPUTE,
    "script-align": SLOT_COMPUTE,
    "ai-polish": SLOT_IO,
    "ai-translate": SLOT_IO,
    "download": SLOT_IO,
}


def slots_enabled() -> bool:
    """Return whether dual job slots (compute + io) are enabled."""
    raw = os.environ.get("KIKUSUB_JOB_SLOTS", "1").strip().lower()
    return raw not in {"0", "false", "off", "no"}


def resolve_slot(kind: str) -> str:
    """Map a job kind to its execution slot, falling back to compute."""
    if not slots_enabled():
        return SLOT_COMPUTE
    return KIND_SLOT.get(kind, SLOT_COMPUTE)


class JobBusy(RuntimeError):
    """已有任务在运行；``active`` 是占用槽位的令牌。"""

    def __init__(self, active: "CancelToken", slot: str = SLOT_COMPUTE) -> None:
        self.active = active
        self.slot = slot
        slot_label = SLOT_LABELS.get(slot, slot)
        super().__init__(f"{slot_label}已有任务在运行：{active.label or active.job_id}")


@dataclass
class CancelToken:
    """一次任务的取消令牌。

    引擎只依赖 ``is_set()``，因此可以直接把令牌传给现有的 ``cancel_event`` 参数；
    它比裸 ``threading.Event`` 多带了任务名、会话和创建时间，方便日志定位。
    """

    job_id: str
    session_hash: str
    label: str = ""
    slot: str = SLOT_COMPUTE
    created_at: float = field(default_factory=time.time)
    finished_at: float | None = None
    _event: threading.Event = field(default_factory=threading.Event, repr=False)
    # 暂停闸门（2026-12-13 E7）：导出读线程看到它置位就对 ffmpeg 发 SIGSTOP。
    # 挂在令牌上而不是新增一串函数参数：所有外部命令本来就已经拿到这个令牌，
    # 参数表不必为了一个布尔状态再加一维。
    _pause: threading.Event = field(default_factory=threading.Event, repr=False)

    def cancel(self) -> None:
        self._event.set()

    def pause(self) -> None:
        self._pause.set()

    def resume(self) -> None:
        self._pause.clear()

    @property
    def paused(self) -> bool:
        return self._pause.is_set()

    def is_set(self) -> bool:
        return self._event.is_set()

    def wait(self, timeout: float | None = None) -> bool:
        return self._event.wait(timeout)

    @property
    def finished(self) -> bool:
        return self.finished_at is not None

    def short_id(self) -> str:
        return self.job_id[:8]


class JobRegistry:
    """进程内双槽任务注册表（compute / io，线程安全）。"""

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._slots: dict[str, CancelToken | None] = {s: None for s in VALID_SLOTS}

    @staticmethod
    def _session(session_hash: str | None) -> str:
        # Gradio 正常会给 session_hash；直接调用时退化为固定匿名会话，
        # 仍然保持「只有同一会话可取消」的语义。
        return session_hash or "anonymous"

    def start(
        self,
        session_hash: str | None,
        label: str = "",
        *,
        slot: str = SLOT_COMPUTE,
    ) -> CancelToken:
        """占用指定槽位并返回新令牌；已被占用时抛出 :class:`JobBusy`。"""
        if slot not in self._slots:
            raise ValueError(f"unknown job slot: {slot!r}")
        with self._lock:
            cur = self._slots[slot]
            if cur is not None and not cur.finished:
                raise JobBusy(cur, slot=slot)
            token = CancelToken(
                job_id=uuid.uuid4().hex,
                session_hash=self._session(session_hash),
                label=label,
                slot=slot,
            )
            self._slots[slot] = token
            return token

    def finish(self, token: CancelToken | None) -> bool:
        """释放槽位；只有当前持有者能释放，重复调用是安全的。"""
        if token is None:
            return False
        with self._lock:
            owned = self._slots.get(token.slot) is token
            if owned:
                self._slots[token.slot] = None
            token.finished_at = token.finished_at or time.time()
        return owned

    def cancel_for_session(
        self,
        session_hash: str | None,
        *,
        slot: str | None = None,
    ) -> tuple[bool, str]:
        """取消该会话自己的任务。

        返回 ``(是否真的发出了取消, 给用户的说明)``。别的会话的任务永远不会被取消。
        """
        slots_to_check = (slot,) if slot is not None else VALID_SLOTS
        with self._lock:
            active_tokens = [
                tok
                for s in slots_to_check
                if (tok := self._slots.get(s)) is not None and not tok.finished
            ]
        if not active_tokens:
            return False, "当前会话没有正在运行的任务。"
        owner = self._session(session_hash)
        owned_tokens = [tok for tok in active_tokens if tok.session_hash == owner]
        if not owned_tokens:
            return False, (
                "另一个会话正在运行任务，本会话没有可打断的任务；"
                "为避免误伤，已忽略本次打断请求。"
            )
        for tok in owned_tokens:
            tok.cancel()
        ids = ", ".join(tok.short_id() for tok in owned_tokens)
        return True, f"已向任务 {ids} 发送打断指令。"

    def active(self, slot: str | None = None) -> CancelToken | None:
        with self._lock:
            if slot is not None:
                tok = self._slots.get(slot)
                return tok if tok is not None and not tok.finished else None
            for s in VALID_SLOTS:
                tok = self._slots.get(s)
                if tok is not None and not tok.finished:
                    return tok
            return None

    def active_all(self) -> dict[str, CancelToken | None]:
        with self._lock:
            return {
                s: (tok if tok is not None and not tok.finished else None)
                for s, tok in self._slots.items()
            }

    def busy_reason(self, slot: str = SLOT_COMPUTE) -> str:
        token = self.active(slot)
        if token is None or token.finished:
            return ""
        slot_label = SLOT_LABELS.get(slot, slot)
        return (
            f"{slot_label}已有任务在运行（{token.label or token.short_id()}）。"
            "同一槽位只允许一个任务；请等它结束，或由发起它的窗口点「中断打断」。"
        )

    def reset(self) -> None:
        """主要给测试用：强制清空所有槽位。"""
        with self._lock:
            now = time.time()
            for s, tok in self._slots.items():
                if tok is not None:
                    tok.finished_at = tok.finished_at or now
                self._slots[s] = None
