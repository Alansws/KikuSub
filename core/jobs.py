"""重任务互斥与取消令牌。

进程内双槽（``compute`` / ``io``）并发与 ``JobRegistry`` 注册表：

* 同一槽位同一时刻只允许一个重任务持有令牌；
* ``compute`` 与 ``io`` 槽位相互独立，可并行运行；
* 任务结束（包括异常/客户端断开）必须调用 ``finish`` 释放槽位；
* 取消状态、事件广播与订阅管理由服务层 ``server.job_registry`` 负责。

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

    def cancel(self) -> None:
        self._event.set()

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

    def reset(self) -> None:
        """主要给测试用：强制清空所有槽位。"""
        with self._lock:
            now = time.time()
            for s, tok in self._slots.items():
                if tok is not None:
                    tok.finished_at = tok.finished_at or now
                self._slots[s] = None
