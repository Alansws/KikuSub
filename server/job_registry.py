"""任务注册表与生命周期底座（从 `server/jobs.py` 拆出）。

负责单槽并发占位、JobRecord 状态存储、进度节流、取消/暂停控制，
以及面向 `/ws/jobs/{job_id}` 与 `/ws/workspace` 的线程安全事件分发。
"""

from __future__ import annotations

import asyncio
import logging
import threading
import time
import uuid
from collections import deque
from dataclasses import dataclass, field
from pathlib import Path
from typing import Callable

from core.jobs import (
    SLOT_COMPUTE,
    SLOT_LABELS,
    VALID_SLOTS,
    CancelToken,
    JobBusy,
    JobRegistry,
    resolve_slot,
)
from core.paths import OUTPUT_DIR

from . import payloads
from .job_retention import prune_jobs

log = logging.getLogger("kikusub.server.jobs")

EVENT_HISTORY = 200
JOB_RETENTION = 64

# 终态事件：订阅者收到这些就可以关掉连接了。
TERMINAL_EVENTS = {"done", "error", "cancelled"}


class JobNotFound(KeyError):
    pass


class JobConflict(RuntimeError):
    """已有重任务在跑（单槽约束）。"""


@dataclass
class JobRecord:
    id: str
    kind: str
    slot: str = SLOT_COMPUTE
    status: str = "queued"
    ratio: float = 0.0
    percent: int = 0
    stage: str = ""
    error: str = ""
    result: dict | None = None
    created_at: float = field(default_factory=time.time)
    started_at: float = 0.0
    finished_at: float = 0.0
    scope_label: str = ""
    model: str = ""
    cancelable: bool = True
    eta_s: float | None = None
    rate_label: str = ""
    silent_finish: bool = False
    session_id: str = ""
    project_id: str = ""
    media_name: str = ""
    media_path: str = ""
    _seg_key: str = field(default="", repr=False)
    _seg_samples: deque = field(default_factory=lambda: deque(maxlen=10), repr=False)
    token: CancelToken | None = None
    events: deque = field(default_factory=lambda: deque(maxlen=EVENT_HISTORY))
    # 订阅者 = (队列, 该订阅者所在的事件循环)。必须逐订阅者记录循环：
    # 建任务的请求循环和等 WS 帧的循环不一定是同一个（测试客户端甚至是每请求一个）。
    subscribers: list[tuple[asyncio.Queue, asyncio.AbstractEventLoop]] = field(default_factory=list)
    loop: asyncio.AbstractEventLoop | None = None

    def update_telemetry(self, ratio: float, stage: str, *, now: float | None = None) -> None:
        """按阶段内段/条数滑动窗口推算吞吐与 ETA（实现搬在 `payloads.py`，纯计算）。"""
        payloads.update_job_telemetry(self, ratio, stage, now)

    def effective_status(self) -> str:
        if (
            self.token is not None
            and self.token.is_set()
            and not self.finished_at
            and self.status in {"queued", "running"}
        ):
            return "cancelling"
        return self.status

    def snapshot(self) -> dict:
        status = self.effective_status()
        elapsed_s = (
            round(max(0.0, (self.finished_at or time.time()) - self.started_at), 2)
            if self.started_at
            else 0.0
        )
        return {
            "id": self.id,
            "kind": self.kind,
            "slot": self.slot,
            "status": status,
            "ratio": self.ratio,
            "percent": self.percent,
            "stage": self.stage,
            "error": self.error,
            "created_at": self.created_at,
            "started_at": self.started_at,
            "finished_at": self.finished_at,
            "elapsed": elapsed_s,
            "elapsed_s": elapsed_s,
            "eta_s": 0.0 if self.finished_at else self.eta_s,
            "rate_label": self.rate_label,
            "scope_label": self.scope_label,
            "model": self.model,
            "cancelable": bool(
                self.cancelable
                and not self.finished_at
                and status in {"queued", "running"}
            ),
            "silent_finish": bool(self.silent_finish),
            "session_id": self.session_id,
            "project_id": self.project_id,
            "media_name": self.media_name,
            "media_path": self.media_path,
            "result": self.result,
        }


class JobManagerBase:
    """任务注册表、并发控制、进度广播与订阅查询底座。"""

    def __init__(
        self,
        output_dir: Path | None = None,
        runner=None,
        on_heavy_job=None,
        idle_releaser=None,
        engine_resolver=None,
        settings_path: Path | None = None,
        on_workspace_event: Callable[[dict], None] | None = None,
    ) -> None:
        self._lock = threading.RLock()
        self._jobs: dict[str, JobRecord] = {}
        self._registry = JobRegistry()
        self._output_dir = Path(output_dir or OUTPUT_DIR)
        self._settings_path = Path(settings_path) if settings_path else None
        self._runner = runner
        self._on_heavy_job = on_heavy_job
        from core.engine_idle import EngineIdleReleaser

        self._idle = idle_releaser or EngineIdleReleaser()
        self._engine_resolver = engine_resolver
        self._on_workspace_event = on_workspace_event
        self._ws_progress_at: dict[str, float] = {}

    @property
    def idle(self):
        return self._idle

    def set_workspace_event_callback(self, callback: Callable[[dict], None] | None) -> None:
        self._on_workspace_event = callback

    def _launch(
        self,
        kind: str,
        label: str,
        session_id: str,
        loop: asyncio.AbstractEventLoop | None,
        *,
        scope_label: str = "",
        model: str = "",
        silent_finish: bool = False,
        project_id: str = "",
        media_name: str = "",
        media_path: str = "",
    ) -> JobRecord:
        resolved_slot = resolve_slot(kind)
        # 先释放 TTS 再占 compute 槽：即使后面 JobBusy 失败，提前卸载也不会有副作用；
        # io 槽任务绝不卸载本地 TTS 模型。
        if self._on_heavy_job is not None and resolved_slot == SLOT_COMPUTE and kind in {
            "transcribe",
            "proxy",
            "export",
            "compare",
            "dual",
            "script-align",
        }:
            try:
                self._on_heavy_job(f"{kind} 启动")
            except Exception:  # noqa: BLE001 —— 释放失败不能挡住真正的任务
                log.warning("释放 TTS 模型失败", exc_info=True)
        try:
            token = self._registry.start(
                session_id or project_id or "api",
                label=label,
                slot=resolved_slot,
            )
        except JobBusy as exc:
            cur = self.active(slot=resolved_slot)
            if cur is not None:
                proj_name = cur.media_name or cur.project_id or "另一工程"
                kind_map = {
                    "transcribe": "语音转写",
                    "dual": "双引擎转写",
                    "export": "成片导出",
                    "proxy": "代理生成",
                    "compare": "多引擎比对",
                    "script-align": "台本对齐",
                    "ai-polish": "AI 润色",
                    "ai-translate": "AI 翻译",
                    "download": "模型/资源下载",
                }
                klabel = kind_map.get(cur.kind, cur.kind)
                slot_label = SLOT_LABELS.get(resolved_slot, resolved_slot)
                raise JobConflict(
                    f"{slot_label}繁忙：「{proj_name}」正在运行{klabel}（{cur.percent}%），请等待完成或取消后再试"
                ) from exc
            raise JobConflict(str(exc)) from exc
        job = JobRecord(
            id=uuid.uuid4().hex[:12],
            kind=kind,
            slot=resolved_slot,
            token=token,
            loop=loop,
            scope_label=scope_label,
            model=model,
            silent_finish=bool(silent_finish),
            session_id=session_id,
            project_id=project_id,
            media_name=media_name,
            media_path=media_path,
        )
        with self._lock:
            self._jobs[job.id] = job
            self._prune_locked()
        return job

    def _spawn(self, target, job: JobRecord, *args) -> None:
        threading.Thread(
            target=target,
            args=(job, *args),
            daemon=True,
            name=f"kikusub-job-{job.id}",
        ).start()

    def _progress(self, job: JobRecord, ratio: float, stage: str) -> None:
        with self._lock:
            if job.finished_at:
                return
            # 引擎可能先报 2%（抽音频）再报 1%（载模型）；保持单调，避免进度倒退。
            ratio = max(job.ratio, max(0.0, min(1.0, float(ratio))))
            job.ratio = ratio
            job.percent = int(ratio * 100)
            job.stage = stage
            job.update_telemetry(ratio, stage)
            elapsed_s = (
                round(max(0.0, time.time() - job.started_at), 2) if job.started_at else 0.0
            )
            self._emit(
                job,
                {
                    "type": "progress",
                    "ratio": round(ratio, 4),
                    "percent": job.percent,
                    "stage": stage,
                    "elapsed_s": elapsed_s,
                    "eta_s": job.eta_s,
                    "rate_label": job.rate_label,
                },
            )

    def cancel(self, job_id: str) -> bool:
        job = self.get(job_id)
        with self._lock:
            if job.token is None or job.finished_at:
                return False
            if job.token.is_set():
                return True
            job.token.cancel()
            job.status = "cancelling"
            self._emit(job, {"type": "cancelling", "message": "已发送取消指令"})
        return True

    def cancel_all(self, reason: str = "应用正在退出") -> int:
        """退出/父进程消失时向所有在跑的任务发取消信号。"""
        count = 0
        with self._lock:
            for job in self._jobs.values():
                if job.token is None or job.finished_at or job.token.is_set():
                    continue
                job.token.cancel()
                job.status = "cancelling"
                count += 1
                self._emit(job, {"type": "cancelling", "message": reason})
        return count

    # -- 查询 / 订阅 --------------------------------------------------------

    def get(self, job_id: str) -> JobRecord:
        with self._lock:
            job = self._jobs.get(job_id)
        if job is None:
            raise JobNotFound(job_id)
        return job

    def get_snapshot(self, job_id: str) -> dict:
        with self._lock:
            job = self._jobs.get(job_id)
            if job is None:
                raise JobNotFound(job_id)
            return job.snapshot()

    def latest_completed(self, kind: str | tuple[str, ...] | None = None) -> JobRecord | None:
        """最近一次成功完成的任务，供 /api/report 与前端恢复上次结果。"""
        kinds = None if kind is None else ({kind} if isinstance(kind, str) else set(kind))
        with self._lock:
            done = [
                job
                for job in self._jobs.values()
                if job.status == "done" and (kinds is None or job.kind in kinds)
            ]
        if not done:
            return None
        return max(done, key=lambda job: job.finished_at)

    def running_kinds(self) -> set[str]:
        """正在跑（含排队 / 收尾）的任务类型：存储清理据此对相关分类返回 409。"""
        with self._lock:
            return {job.kind for job in self._jobs.values() if not job.finished_at}

    def active(self, slot: str | None = None) -> JobRecord | None:
        with self._lock:
            if slot is not None:
                return next(
                    (job for job in self._jobs.values() if not job.finished_at and job.slot == slot),
                    None,
                )
            for s in VALID_SLOTS:
                rec = next(
                    (job for job in self._jobs.values() if not job.finished_at and job.slot == s),
                    None,
                )
                if rec is not None:
                    return rec
            return next((job for job in self._jobs.values() if not job.finished_at), None)

    def active_jobs(self) -> list[JobRecord]:
        with self._lock:
            result: list[JobRecord] = []
            seen: set[str] = set()
            for s in VALID_SLOTS:
                for job in self._jobs.values():
                    if not job.finished_at and job.slot == s and job.id not in seen:
                        result.append(job)
                        seen.add(job.id)
            for job in self._jobs.values():
                if not job.finished_at and job.id not in seen:
                    result.append(job)
            return result

    def active_snapshots(self) -> list[dict]:
        with self._lock:
            return [job.snapshot() for job in self._jobs.values() if not job.finished_at]

    def active_slots(self) -> dict[str, dict | None]:
        with self._lock:
            out: dict[str, dict | None] = {}
            for s in VALID_SLOTS:
                rec = next(
                    (job for job in self._jobs.values() if not job.finished_at and job.slot == s),
                    None,
                )
                out[s] = rec.snapshot() if rec is not None else None
            return out

    def subscribe(self, job_id: str, loop: asyncio.AbstractEventLoop | None = None) -> asyncio.Queue:
        """返回一个事件队列，并立刻塞入快照（必要时补一条终态）。"""
        job = self.get(job_id)
        queue: asyncio.Queue = asyncio.Queue(maxsize=EVENT_HISTORY)
        with self._lock:
            terminal = None
            if job.finished_at:
                for event in reversed(job.events):
                    if event.get("type") in TERMINAL_EVENTS:
                        terminal = event
                        break
            if terminal is None:
                job.subscribers.append((queue, loop or job.loop))
            queue.put_nowait({"type": "snapshot", "job": job.snapshot()})
            if terminal is not None:
                queue.put_nowait(terminal)
        return queue

    def unsubscribe(self, job_id: str, queue: asyncio.Queue) -> None:
        try:
            job = self.get(job_id)
        except JobNotFound:
            return
        with self._lock:
            job.subscribers = [item for item in job.subscribers if item[0] is not queue]

    # -- 内部 ---------------------------------------------------------------

    def _emit_workspace_job_event(self, job: JobRecord, event: dict) -> None:
        cb = self._on_workspace_event
        if cb is None:
            return
        etype = str(event.get("type") or "")
        now = time.time()
        if etype == "progress":
            last = self._ws_progress_at.get(job.id, 0.0)
            if now - last < 0.35:
                return
            self._ws_progress_at[job.id] = now
        elif etype in TERMINAL_EVENTS:
            self._ws_progress_at.pop(job.id, None)
        try:
            cb(
                {
                    "type": "job_progress",
                    "session_id": job.session_id,
                    "project_id": job.project_id,
                    "media_name": job.media_name,
                    "media_path": job.media_path,
                    "job_id": job.id,
                    "kind": job.kind,
                    "slot": job.slot,
                    "status": job.effective_status(),
                    "percent": job.percent,
                    "stage": job.stage,
                    "event": etype,
                    "ts": now,
                }
            )
        except Exception:  # noqa: BLE001 - 广播失败不能影响任务主链路
            log.debug("发射 job_progress 工作区事件失败", exc_info=True)

    def _finish(
        self,
        job: JobRecord,
        status: str,
        *,
        error: str = "",
        event_type: str | None = None,
        message: str | None = None,
    ) -> None:
        """原子释放单槽并发布终态：同锁完成 finish token、写终态、快照与事件广播。"""
        with self._lock:
            self._registry.finish(job.token)
            job.status = status
            if error:
                job.error = error
            job.finished_at = time.time()
            snap = job.snapshot()
            etype = event_type or status
            payload: dict = {"type": etype, "job": snap}
            msg = message if message is not None else (error or ("" if etype in ("error", "cancelled") else None))
            if msg is not None:
                payload["message"] = msg
            self._emit(job, payload)

    def _emit(self, job: JobRecord, event: dict) -> None:
        with self._lock:
            job.events.append(event)
            subscribers = list(job.subscribers)
            for queue, loop in subscribers:
                if loop is not None and loop.is_running():
                    try:
                        loop.call_soon_threadsafe(payloads.offer_queue, queue, event)
                    except RuntimeError:
                        # 事件循环已关闭（进程收尾），静默丢弃即可
                        pass
                else:
                    payloads.offer_queue(queue, event)
            self._emit_workspace_job_event(job, event)

    def _prune_locked(self) -> None:
        prune_jobs(self._jobs, JOB_RETENTION)
