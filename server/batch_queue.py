"""多文件串行批量处理队列引擎（Phase 8）。

设计原则：
- 严格串行（concurrency = 1），避免多路本地 ASR/Demucs 并发占满 Apple Silicon 统一内存；
- 状态持久化到 `output_dir/batch_queue.json`（原子写入），启动时将遗留 `running` 项恢复为 `queued`；
- 单文件异常隔离：某一项失败时记录 `error` 并标记 `failed`，自动继续处理队列下一项；
- 属于 `STATE_LAYER`（见 `tests/test_import_graph.py`），严禁反向 import `routes_*.py`。
"""

from __future__ import annotations

import json
import logging
import os
import threading
import time
import uuid
import weakref
from dataclasses import asdict, dataclass, field, replace as dc_replace
from pathlib import Path
from typing import Callable

log = logging.getLogger("kikusub.server.batch")

_ACTIVE_QUEUES: weakref.WeakSet[BatchQueueManager] = weakref.WeakSet()
_ACTIVE_QUEUE_LOCK = threading.Lock()


def stop_all_batch_queues() -> int:
    """停掉进程内所有仍在运行的 `BatchQueueManager` 后台线程（测试 teardown 兜底）。"""
    with _ACTIVE_QUEUE_LOCK:
        queues = list(_ACTIVE_QUEUES)
    stopped = 0
    for q in queues:
        try:
            q.stop(timeout=1.0)
            stopped += 1
        except Exception:  # noqa: BLE001
            log.warning("停止 BatchQueueManager 失败", exc_info=True)
    return stopped

VALID_STEPS = ("transcribe", "polish", "translate", "export")
VALID_EXPORT_TRACKS = ("auto", "source", "both")
VALID_OUTPUT_MODES = ("export_dir", "source_dir")
TERMINAL_STATUSES = frozenset({"done", "failed", "cancelled"})


def normalize_export_track(value: str | None) -> str:
    s = str(value or "auto").strip().lower()
    return s if s in VALID_EXPORT_TRACKS else "auto"


def normalize_output_mode(value: str | None) -> str:
    s = str(value or "export_dir").strip().lower()
    return s if s in VALID_OUTPUT_MODES else "export_dir"


class BatchItemNotFound(KeyError):
    pass


class BatchItemBusy(RuntimeError):
    pass


class _BatchPausedAbort(Exception):
    pass


@dataclass
class BatchItem:
    id: str
    media_path: str
    title: str
    steps: list[str] = field(default_factory=lambda: ["transcribe"])
    engine_key: str = ""
    target_lang: str = "zh-CN"
    export_format: str = "srt"
    export_track: str = "auto"
    output_mode: str = "export_dir"
    duration: float = 0.0
    size: int = 0
    status: str = "queued"  # queued | running | done | failed | cancelled
    current_step: str = ""
    step_index: int = 0
    percent: int = 0
    error: str = ""
    session_id: str = ""
    project_id: str = ""
    output_path: str = ""
    created_at: float = field(default_factory=time.time)
    started_at: float = 0.0
    finished_at: float = 0.0

    def to_dict(self) -> dict:
        return asdict(self)

    @classmethod
    def from_dict(cls, raw: dict) -> BatchItem:
        steps = [str(s) for s in (raw.get("steps") or []) if str(s) in VALID_STEPS]
        if not steps:
            steps = ["transcribe"]
        status = str(raw.get("status") or "queued")
        if status == "running":
            # 启动恢复：上次进程中断时正在跑的项重新排队，支持断点续跑
            status = "queued"
        step_idx = max(0, min(int(raw.get("step_index") or 0), len(steps)))
        return cls(
            id=str(raw.get("id") or uuid.uuid4().hex[:10]),
            media_path=str(raw.get("media_path") or ""),
            title=str(raw.get("title") or Path(str(raw.get("media_path") or "file")).name),
            steps=steps,
            engine_key=str(raw.get("engine_key") or ""),
            target_lang=str(raw.get("target_lang") or "zh-CN"),
            export_format=str(raw.get("export_format") or "srt").lower(),
            export_track=normalize_export_track(raw.get("export_track")),
            output_mode=normalize_output_mode(raw.get("output_mode")),
            duration=float(raw.get("duration") or 0.0),
            size=int(raw.get("size") or 0),
            status=status,
            current_step="" if status == "queued" else str(raw.get("current_step") or ""),
            step_index=step_idx if status == "queued" else int(raw.get("step_index") or 0),
            percent=(
                int(step_idx / max(1, len(steps)) * 100)
                if status == "queued"
                else int(raw.get("percent") or 0)
            ),
            error="" if status == "queued" else str(raw.get("error") or ""),
            session_id=str(raw.get("session_id") or ""),
            project_id=str(raw.get("project_id") or ""),
            output_path=str(raw.get("output_path") or ""),
            created_at=float(raw.get("created_at") or time.time()),
            started_at=float(raw.get("started_at") or 0.0),
            finished_at=float(raw.get("finished_at") or 0.0),
        )


def normalize_steps(steps: list[str] | None) -> list[str]:
    if not steps:
        return ["transcribe"]
    out: list[str] = []
    for raw in steps:
        s = str(raw or "").strip().lower()
        if s in VALID_STEPS and s not in out:
            out.append(s)
    return out or ["transcribe"]


class BatchQueueManager:
    """串行批量处理队列管理器（concurrency = 1）。"""

    def __init__(
        self,
        *,
        state_path: Path | None = None,
        sessions=None,
        jobs=None,
        media=None,
        settings_path: Path | None = None,
        output_dir: Path | None = None,
        on_workspace_event: Callable[[dict], None] | None = None,
        step_runner: Callable[[BatchItem, str], dict | None] | None = None,
        auto_start: bool = True,
    ) -> None:
        self._state_path = Path(state_path) if state_path else None
        self._sessions = sessions
        self._jobs = jobs
        self._media = media
        self._settings_path = Path(settings_path) if settings_path else None
        self._output_dir = Path(output_dir) if output_dir else (
            self._state_path.parent if self._state_path else Path(".")
        )
        self._on_workspace_event = on_workspace_event
        self._step_runner = step_runner or self._default_step_runner

        self._lock = threading.RLock()
        self._cond = threading.Condition(self._lock)
        self._items: list[BatchItem] = []
        self._paused = False
        self._stopped = False
        self._worker: threading.Thread | None = None
        self._active_job_id: str = ""
        self._pause_cancelled_job_id: str = ""
        self._current_progress_ctx: tuple[BatchItem, int, int] | None = None

        self._load()
        if auto_start:
            self._ensure_worker()

    # ------------------------------------------------------------------ 持久化 & 事件
    def _load(self) -> None:
        if self._state_path is None or not self._state_path.exists():
            return
        try:
            data = json.loads(self._state_path.read_text(encoding="utf-8"))
        except Exception:  # noqa: BLE001
            log.warning("读取批量队列状态失败，忽略旧文件: %s", self._state_path, exc_info=True)
            return
        with self._lock:
            self._paused = bool(data.get("paused", False))
            raw_items = data.get("items") or []
            self._items = [
                BatchItem.from_dict(entry)
                for entry in raw_items
                if isinstance(entry, dict) and str(entry.get("media_path") or "").strip()
            ]
            if any(it.status == "queued" for it in self._items):
                self._paused = True

    def _save_locked(self) -> None:
        if self._state_path is None:
            return
        payload = {
            "version": 1,
            "paused": self._paused,
            "items": [item.to_dict() for item in self._items],
        }
        try:
            self._state_path.parent.mkdir(parents=True, exist_ok=True)
            tmp = self._state_path.with_suffix(".json.tmp")
            tmp.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
            os.replace(tmp, self._state_path)
        except Exception:  # noqa: BLE001
            log.warning("保存批量队列状态失败: %s", self._state_path, exc_info=True)

    def _emit_changed(self) -> None:
        cb = self._on_workspace_event
        if cb is None:
            return
        try:
            cb({"type": "batch_changed", "ts": time.time()})
        except Exception:  # noqa: BLE001
            pass

    def _ensure_worker(self) -> None:
        with self._lock:
            if self._stopped:
                return
            if self._worker is not None and self._worker.is_alive():
                return
            self._worker = threading.Thread(
                target=self._worker_loop,
                name="kikusub-batch-worker",
                daemon=True,
            )
            self._worker.start()
        with _ACTIVE_QUEUE_LOCK:
            _ACTIVE_QUEUES.add(self)

    # ------------------------------------------------------------------ 公共查询与控制
    def snapshot(self) -> dict:
        with self._lock:
            running_id = ""
            counts = {"total": len(self._items), "queued": 0, "running": 0, "done": 0, "failed": 0}
            for item in self._items:
                if item.status == "running":
                    running_id = item.id
                    counts["running"] += 1
                elif item.status == "queued":
                    counts["queued"] += 1
                elif item.status == "done":
                    counts["done"] += 1
                elif item.status == "failed":
                    counts["failed"] += 1
            return {
                "paused": self._paused,
                "running_id": running_id,
                "counts": counts,
                "items": [item.to_dict() for item in self._items],
            }

    def enqueue(
        self,
        media_paths: list[str],
        *,
        steps: list[str] | None = None,
        engine_key: str = "",
        target_lang: str = "zh-CN",
        export_format: str = "srt",
        export_track: str = "auto",
        output_mode: str = "export_dir",
        start_paused: bool = False,
    ) -> list[dict]:
        norm_steps = normalize_steps(steps)
        fmt = str(export_format or "srt").strip().lower() or "srt"
        lang = str(target_lang or "zh-CN").strip() or "zh-CN"
        eng = str(engine_key or "").strip()
        track = normalize_export_track(export_track)
        out_mode = normalize_output_mode(output_mode)

        probed: list[tuple[Path, str, int, float]] = []
        for raw_path in media_paths:
            cleaned = str(raw_path or "").strip()
            if not cleaned:
                continue
            p = Path(cleaned)
            size = 0
            duration = 0.0
            try:
                if p.exists() and p.is_file():
                    size = int(p.stat().st_size)
                    if self._media is not None:
                        info = self._media.register(p)
                        duration = float(getattr(info, "duration", 0.0) or 0.0)
                        size = int(getattr(info, "size", size) or size)
            except Exception:  # noqa: BLE001 - 探测失败不阻断入队
                duration = 0.0
            probed.append((p, cleaned, size, duration))

        created: list[BatchItem] = []
        with self._lock:
            if start_paused and not any(it.status == "running" for it in self._items):
                self._paused = True
            for p, cleaned, size, duration in probed:
                item = BatchItem(
                    id=uuid.uuid4().hex[:10],
                    media_path=str(p),
                    title=p.name or cleaned,
                    steps=list(norm_steps),
                    engine_key=eng,
                    target_lang=lang,
                    export_format=fmt,
                    export_track=track,
                    output_mode=out_mode,
                    duration=duration,
                    size=size,
                )
                self._items.append(item)
                created.append(item)
            if created:
                self._save_locked()
                self._cond.notify_all()
        if created:
            self._ensure_worker()
            self._emit_changed()
        return [item.to_dict() for item in created]

    def probe_paths(self, media_paths: list[str]) -> list[dict]:
        results: list[dict] = []
        for raw_path in media_paths:
            cleaned = str(raw_path or "").strip()
            if not cleaned:
                continue
            p = Path(cleaned)
            entry = {
                "path": str(p),
                "title": p.name or cleaned,
                "size": 0,
                "duration": 0.0,
                "exists": False,
                "error": "",
            }
            try:
                if self._media is not None:
                    info = self._media.register(p)
                    entry["path"] = str(info.path)
                    entry["title"] = str(getattr(info, "name", "") or p.name or cleaned)
                    entry["size"] = int(getattr(info, "size", 0) or 0)
                    entry["duration"] = float(getattr(info, "duration", 0.0) or 0.0)
                    entry["exists"] = True
                else:
                    st = p.stat()
                    if not p.is_file():
                        entry["error"] = f"不是普通文件：{p}"
                    else:
                        entry["size"] = int(st.st_size)
                        entry["exists"] = True
            except Exception as exc:  # noqa: BLE001 - 只读探测容错，不抛 500
                entry["exists"] = False
                entry["error"] = str(exc) or type(exc).__name__
            results.append(entry)
        return results

    def reorder(self, ordered_ids: list[str]) -> dict:
        with self._lock:
            by_id = {it.id: it for it in self._items}
            running_items = [it for it in self._items if it.status == "running"]
            seen = {it.id for it in running_items}
            reordered: list[BatchItem] = list(running_items)
            for item_id in ordered_ids:
                it = by_id.get(item_id)
                if it is not None and it.id not in seen:
                    reordered.append(it)
                    seen.add(it.id)
            for it in self._items:
                if it.id not in seen:
                    reordered.append(it)
                    seen.add(it.id)
            self._items = reordered
            self._save_locked()
            snap = self.snapshot()
        self._emit_changed()
        return snap

    def clear_finished(self) -> dict:
        with self._lock:
            self._items = [it for it in self._items if it.status not in {"done", "cancelled"}]
            self._save_locked()
            snap = self.snapshot()
        self._emit_changed()
        return snap

    def clear_failed(self) -> dict:
        with self._lock:
            self._items = [it for it in self._items if it.status != "failed"]
            self._save_locked()
            snap = self.snapshot()
        self._emit_changed()
        return snap

    def apply_config_to_pending(
        self,
        *,
        steps: list[str] | None = None,
        engine_key: str | None = None,
        target_lang: str | None = None,
        export_format: str | None = None,
        export_track: str | None = None,
        output_mode: str | None = None,
    ) -> dict:
        changed = False
        with self._lock:
            for item in self._items:
                if item.status not in {"queued", "failed"}:
                    continue
                if steps is not None:
                    item.steps = normalize_steps(steps)
                    item.step_index = 0
                    item.percent = 0
                if engine_key is not None:
                    item.engine_key = str(engine_key).strip()
                if target_lang is not None:
                    item.target_lang = str(target_lang).strip() or "zh-CN"
                if export_format is not None:
                    item.export_format = str(export_format).strip().lower() or "srt"
                if export_track is not None:
                    item.export_track = normalize_export_track(export_track)
                if output_mode is not None:
                    item.output_mode = normalize_output_mode(output_mode)
                changed = True
            if changed:
                self._save_locked()
            snap = self.snapshot()
        if changed:
            self._emit_changed()
        return snap

    def retry_failed(self, *, start_paused: bool = False) -> dict:
        changed = False
        paused_changed = False
        with self._lock:
            if start_paused and not any(it.status == "running" for it in self._items):
                if not self._paused:
                    self._paused = True
                    paused_changed = True
            for item in self._items:
                if item.status == "failed":
                    item.status = "queued"
                    item.current_step = ""
                    item.step_index = 0
                    item.percent = 0
                    item.error = ""
                    item.started_at = 0.0
                    item.finished_at = 0.0
                    changed = True
            if changed or paused_changed:
                self._save_locked()
                self._cond.notify_all()
            snap = self.snapshot()
        if changed or paused_changed:
            self._ensure_worker()
            self._emit_changed()
        return snap

    def update_item(
        self,
        item_id: str,
        *,
        steps: list[str] | None = None,
        engine_key: str | None = None,
        target_lang: str | None = None,
        export_format: str | None = None,
        export_track: str | None = None,
        output_mode: str | None = None,
    ) -> dict:
        with self._lock:
            item = self._find_locked(item_id)
            if item.status == "running":
                raise BatchItemBusy("任务正在运行中，无法修改参数")
            if steps is not None:
                item.steps = normalize_steps(steps)
                item.step_index = 0
                item.percent = 0
            if engine_key is not None:
                item.engine_key = str(engine_key).strip()
            if target_lang is not None:
                item.target_lang = str(target_lang).strip() or "zh-CN"
            if export_format is not None:
                item.export_format = str(export_format).strip().lower() or "srt"
            if export_track is not None:
                item.export_track = normalize_export_track(export_track)
            if output_mode is not None:
                item.output_mode = normalize_output_mode(output_mode)
            self._save_locked()
            snap = item.to_dict()
        self._emit_changed()
        return snap

    def retry(self, item_id: str, *, start_paused: bool = False) -> dict:
        with self._lock:
            item = self._find_locked(item_id)
            if item.status == "running":
                raise BatchItemBusy("任务正在运行中，无法重试")
            if start_paused and not any(it.status == "running" for it in self._items):
                self._paused = True
            item.status = "queued"
            item.current_step = ""
            item.step_index = 0
            item.percent = 0
            item.error = ""
            item.started_at = 0.0
            item.finished_at = 0.0
            self._save_locked()
            self._cond.notify_all()
            snap = item.to_dict()
        self._ensure_worker()
        self._emit_changed()
        return snap

    def remove(self, item_id: str) -> bool:
        with self._lock:
            item = self._find_locked(item_id)
            if item.status == "running":
                raise BatchItemBusy("任务正在运行中，请先等待当前步骤结束或暂停后再删除")
            self._items = [it for it in self._items if it.id != item_id]
            self._save_locked()
            self._cond.notify_all()
        self._emit_changed()
        return True

    def pause(self) -> dict:
        active_job_id = ""
        with self._lock:
            self._paused = True
            active_job_id = self._active_job_id
            if active_job_id:
                self._pause_cancelled_job_id = active_job_id
            self._save_locked()
            self._cond.notify_all()
            snap = self.snapshot()
        if active_job_id and self._jobs is not None and hasattr(self._jobs, "cancel"):
            try:
                self._jobs.cancel(active_job_id)
            except Exception:  # noqa: BLE001
                log.warning("暂停时取消当前子任务失败: %s", active_job_id, exc_info=True)
        self._emit_changed()
        return snap

    def resume(self) -> dict:
        with self._lock:
            self._paused = False
            self._save_locked()
            self._cond.notify_all()
            snap = self.snapshot()
        self._ensure_worker()
        self._emit_changed()
        return snap

    def stop(self, timeout: float = 2.0) -> None:
        active_job_id = ""
        with self._lock:
            self._stopped = True
            active_job_id = self._active_job_id
            self._cond.notify_all()
            worker = self._worker
            self._worker = None
        if active_job_id and self._jobs is not None and hasattr(self._jobs, "cancel"):
            try:
                self._jobs.cancel(active_job_id)
            except Exception:  # noqa: BLE001
                log.warning("停止队列时取消当前子任务失败: %s", active_job_id, exc_info=True)
        if worker is not None and worker.is_alive() and worker is not threading.current_thread():
            worker.join(timeout=timeout)
        with _ACTIVE_QUEUE_LOCK:
            _ACTIVE_QUEUES.discard(self)

    def _find_locked(self, item_id: str) -> BatchItem:
        for item in self._items:
            if item.id == item_id:
                return item
        raise BatchItemNotFound(f"未找到批量任务: {item_id}")

    def _next_queued_locked(self) -> BatchItem | None:
        for item in self._items:
            if item.status == "queued":
                return item
        return None

    # ------------------------------------------------------------------ 串行调度循环
    def _worker_loop(self) -> None:
        while True:
            with self._lock:
                while not self._stopped and (self._paused or self._next_queued_locked() is None):
                    self._cond.wait(timeout=0.5)
                if self._stopped:
                    return
                item = self._next_queued_locked()
                if item is None:
                    continue
                item.status = "running"
                item.started_at = item.started_at or time.time()
                item.finished_at = 0.0
                item.error = ""
                total = max(1, len(item.steps))
                start_idx = max(0, min(item.step_index, len(item.steps)))
                item.percent = 0 if start_idx == 0 else int(start_idx / total * 100)
                item.current_step = item.steps[start_idx] if start_idx < len(item.steps) else ""
                self._save_locked()
            self._emit_changed()

            current_idx = start_idx
            try:
                for idx in range(start_idx, len(item.steps)):
                    step = item.steps[idx]
                    current_idx = idx
                    with self._lock:
                        if self._stopped:
                            item.status = "queued"
                            item.current_step = ""
                            self._save_locked()
                            return
                        if self._paused:
                            raise _BatchPausedAbort()
                        item.current_step = step
                        item.step_index = idx
                        item.percent = int(idx / total * 100)
                        self._current_progress_ctx = (item, idx, total)
                        self._save_locked()
                    self._emit_changed()

                    try:
                        res = self._step_runner(item, step) or {}
                    finally:
                        with self._lock:
                            self._current_progress_ctx = None
                    with self._lock:
                        if isinstance(res, dict):
                            if res.get("session_id"):
                                item.session_id = str(res["session_id"])
                            if res.get("output_path"):
                                item.output_path = str(res["output_path"])
                        item.step_index = idx + 1
                        item.percent = int((idx + 1) / total * 100)
                        current_idx = idx + 1
                        self._save_locked()
                    self._emit_changed()

                with self._lock:
                    item.status = "done"
                    item.current_step = ""
                    item.percent = 100
                    item.finished_at = time.time()
                    self._save_locked()
                self._emit_changed()
            except _BatchPausedAbort:
                with self._lock:
                    item.status = "queued"
                    item.current_step = ""
                    item.step_index = current_idx
                    item.percent = int(current_idx / total * 100)
                    item.error = ""
                    self._save_locked()
                self._emit_changed()
            except Exception as exc:  # noqa: BLE001 - 单文件异常隔离，绝不拖垮后续队列
                if self._stopped:
                    with self._lock:
                        item.status = "queued"
                        item.current_step = ""
                        item.step_index = current_idx
                        item.percent = int(current_idx / total * 100)
                        self._save_locked()
                    self._emit_changed()
                    return
                log.warning("批量队列项执行失败 (%s): %s", item.title, exc, exc_info=True)
                with self._lock:
                    item.status = "failed"
                    item.current_step = ""
                    item.error = str(exc) or type(exc).__name__
                    item.finished_at = time.time()
                    self._save_locked()
                self._emit_changed()

    # ------------------------------------------------------------------ 生产环境默认步骤执行器
    def _wait_job(self, start_fn) -> dict:
        """等待单槽 JobManager 空闲后启动并阻塞至终态。"""
        from .job_registry import JobConflict

        job = None
        while not self._stopped:
            if self._paused:
                raise _BatchPausedAbort()
            try:
                job = start_fn()
                break
            except JobConflict:
                if self._paused:
                    raise _BatchPausedAbort()
                time.sleep(0.3)
        if job is None:
            raise RuntimeError("队列已停止")

        job_id = str(getattr(job, "id", "") or "")
        need_cancel_immediately = False
        with self._lock:
            self._active_job_id = job_id
            if self._paused and job_id:
                self._pause_cancelled_job_id = job_id
                need_cancel_immediately = True
        if need_cancel_immediately and self._jobs is not None and hasattr(self._jobs, "cancel"):
            try:
                self._jobs.cancel(job_id)
            except Exception:  # noqa: BLE001
                log.warning("竞态暂停时取消子任务失败: %s", job_id, exc_info=True)

        last_emit_ts = 0.0
        last_emitted_pct = -1
        try:
            while not self._stopped:
                snap = job.snapshot()
                status = snap.get("status")
                if status == "running":
                    sub_pct = max(0, min(100, int(snap.get("percent") or 0)))
                    emit_now = False
                    with self._lock:
                        ctx = self._current_progress_ctx
                        if ctx is not None:
                            item, idx, total = ctx
                            overall = int(((idx + sub_pct / 100.0) / max(1, total)) * 100)
                            now = time.monotonic()
                            if overall > item.percent and (
                                (now - last_emit_ts) >= 0.4 or (overall - last_emitted_pct) >= 2
                            ):
                                item.percent = overall
                                last_emit_ts = now
                                last_emitted_pct = overall
                                emit_now = True
                    if emit_now:
                        self._emit_changed()
                elif status == "done":
                    result = snap.get("result") or {}
                    if bool(result.get("interrupted")):
                        with self._lock:
                            paused_hit = self._paused or (
                                bool(job_id) and job_id == self._pause_cancelled_job_id
                            )
                        if paused_hit:
                            raise _BatchPausedAbort()
                        raise RuntimeError("转写被中断，未完成全片")
                    return result
                elif status == "cancelled":
                    with self._lock:
                        paused_hit = self._paused or (
                            bool(job_id) and job_id == self._pause_cancelled_job_id
                        )
                    if paused_hit:
                        raise _BatchPausedAbort()
                    raise RuntimeError(str(snap.get("error") or f"任务状态: {status}"))
                elif status == "error":
                    raise RuntimeError(str(snap.get("error") or f"任务状态: {status}"))
                time.sleep(0.25)
            raise RuntimeError("队列已停止")
        finally:
            with self._lock:
                self._active_job_id = ""
                self._pause_cancelled_job_id = ""

    def _build_ai_config(self, saved: dict):
        from core import ai_client

        base_url = str(saved.get("ai_base_url") or "").strip()
        model = str(saved.get("ai_model") or "").strip()
        api_key = str(
            saved.get("ai_api_key")
            or os.environ.get("KIKUSUB_AI_KEY")
            or os.environ.get("OPENAI_API_KEY")
            or ""
        ).strip()
        allow_no_key = ai_client.is_local_url(base_url)
        if not api_key and not allow_no_key:
            raise RuntimeError("未配置有效的 AI API Key（请先配置本地模型地址或提供 API Key）")
        cfg = ai_client.AiConfig(
            base_url=base_url,
            api_key=api_key,
            model=model,
            timeout_s=180.0,
            allow_no_key=allow_no_key,
        )
        try:
            cfg.ensure_ready()
        except ai_client.AiError as exc:
            raise RuntimeError(exc.message) from exc
        return cfg

    def _bind_batch_session(self, media_path: Path, session_id: str = ""):
        if hasattr(self._sessions, "open_project"):
            busy_pids: set[str] = set()
            active_jobs_fn = getattr(self._jobs, "active_jobs", None)
            if callable(active_jobs_fn):
                for j in active_jobs_fn():
                    jpid = str(getattr(j, "project_id", "") or "")
                    if jpid:
                        busy_pids.add(jpid)
            active_pid = str(getattr(self._sessions, "active_project_id", "") or "")
            session, _ = self._sessions.open_project(
                media_path,
                media_store=self._media,
                active_project_id=active_pid,
                busy_project_ids=busy_pids,
            )
            return session
        from .sessions import media_cache_key
        from .workspace import WorkspacePersister, load_for_session

        info = self._media.register(media_path)
        session = self._sessions.peek(session_id) if session_id else None
        if session is None:
            session = self._sessions.get(None)

        session.media_id = info.id
        session.media_path = str(info.path)
        session.media_key = media_cache_key(session.media_path)
        if getattr(session, "persister", None) is None:
            session.persister = WorkspacePersister(session, self._output_dir)
        if not getattr(session, "review_cues", None):
            load_for_session(session, self._output_dir)
        return session

    def _default_step_runner(self, item: BatchItem, step: str) -> dict | None:
        if self._media is None or self._sessions is None or self._jobs is None:
            raise RuntimeError("BatchQueueManager 缺少 media/sessions/jobs 依赖")

        from .workspace import save_now

        media_path = Path(item.media_path)
        if step == "transcribe":
            if not media_path.exists():
                raise FileNotFoundError(f"媒体文件不存在: {media_path}")
            from core import engines as engine_registry
            from core import settings as settings_store
            from core.pipeline import TranscribeRequest

            session = self._bind_batch_session(media_path, item.session_id)
            item.project_id = str(getattr(session, "project_id", "") or item.project_id)
            saved = settings_store.load_settings(self._settings_path)
            engine_key = item.engine_key or (
                (saved.get("enabled_engines") or [engine_registry.DEFAULT_KEY])[0]
            )
            req = TranscribeRequest(
                media_path=media_path,
                media_id=session.media_id,
                engine_key=engine_key,
                export_dir=self._output_dir,
                project_dir=str(getattr(session, "project_dir", "") or ""),
                persist_files=False,
            )
            self._wait_job(
                lambda: self._jobs.start_transcribe(
                    req,
                    session=session,
                    apply="replace",
                    session_id=session.id,
                    actor="batch",
                )
            )
            save_now(session, self._output_dir)
            return {"session_id": session.id}

        session = self._sessions.peek(item.session_id) if item.session_id else None
        if session is None:
            if not media_path.exists():
                raise FileNotFoundError(f"未找到关联会话且媒体文件不存在: {media_path}")
            session = self._bind_batch_session(media_path, item.session_id)
            item.project_id = str(getattr(session, "project_id", "") or item.project_id)
        elif not getattr(session, "media_path", "") and media_path.exists():
            session = self._bind_batch_session(media_path, session.id)

        if step == "polish":
            from core import ai_proposal as proposals
            from core import settings as settings_store

            saved = settings_store.load_settings(self._settings_path)
            cfg = self._build_ai_config(saved)
            self._output_dir.mkdir(parents=True, exist_ok=True)
            out_path = self._output_dir / f"{session.id}_batch_polish.json"
            chunk_cues = int(saved.get("ai_max_chunk_cues") or saved.get("ai_chunk_cues") or 40)
            out_path.unlink(missing_ok=True)
            try:
                self._wait_job(
                    lambda: self._jobs.start_ai_polish(
                        session=session,
                        config=cfg,
                        chunk_cues=chunk_cues,
                        context_cues=int(saved.get("ai_context_cues") or 5),
                        lang="ja",
                        source_path=str(media_path),
                        out_path=out_path,
                        session_id=session.id,
                    )
                )
                if out_path.exists():
                    proposal = proposals.load_proposal(out_path)
                    cues = list(getattr(session, "review_cues", None) or [])
                    new_cues, changed = proposals.apply_polish_range(
                        cues,
                        list(proposal.get("items") or []),
                        None,
                    )
                    if changed > 0:
                        session.replace_review(new_cues, label=f"批量队列润色（{changed} 处）")
            finally:
                out_path.unlink(missing_ok=True)
            save_now(session, self._output_dir)
            return {"session_id": session.id}

        if step == "translate":
            from core import ai_proposal as proposals
            from core import settings as settings_store
            from core.i18n import merge_translation_texts
            from .sessions import TranslationTrack

            saved = settings_store.load_settings(self._settings_path)
            cfg = self._build_ai_config(saved)
            self._output_dir.mkdir(parents=True, exist_ok=True)
            out_path = self._output_dir / f"{session.id}_batch_translate.json"
            out_path.unlink(missing_ok=True)
            try:
                self._wait_job(
                    lambda: self._jobs.start_ai_translate(
                        session=session,
                        config=cfg,
                        dst_lang=item.target_lang,
                        chunk_cues=int(saved.get("ai_translate_chunk_cues") or 40),
                        context_cues=int(saved.get("ai_context_cues") or 5),
                        source_path=str(media_path),
                        out_path=out_path,
                        session_id=session.id,
                    )
                )
                if out_path.exists():
                    proposal = proposals.load_proposal(out_path)
                    cues = list(getattr(session, "review_cues", None) or [])
                    updates = {
                        int(it["i"]) - 1: str(it.get("after") or "")
                        for it in proposal.get("items") or []
                        if isinstance(it, dict) and isinstance(it.get("i"), int)
                    }
                    if updates and cues:
                        track = session.translations.get(item.target_lang)
                        merged_texts, merged_base, _changed, _kept = merge_translation_texts(
                            [c.text for c in cues],
                            track.texts if track is not None else None,
                            track.base if track is not None else None,
                            updates,
                            skip_empty=True,
                            sync_unchanged_base=True,
                        )
                        session.set_translation(
                            TranslationTrack(
                                lang=item.target_lang,
                                texts=merged_texts,
                                base=merged_base,
                                created_at=track.created_at if track is not None else time.time(),
                                entry="ai",
                            ),
                            label=f"批量队列翻译 {item.target_lang}（{len(updates)} 条）",
                            ai_indices=set(updates.keys()),
                        )
            finally:
                out_path.unlink(missing_ok=True)
            save_now(session, self._output_dir)
            return {"session_id": session.id}

        if step == "export":
            from core import ass as ass_mod
            from core import settings as settings_store
            from core import subtitles as sub_mod
            from core.i18n import pack_bilingual_text

            saved = settings_store.load_settings(self._settings_path)
            if item.output_mode == "source_dir":
                export_dir = media_path.parent
            else:
                export_dir = settings_store.resolve_export_dir(saved, self._output_dir)
            export_dir.mkdir(parents=True, exist_ok=True)
            cues = list(getattr(session, "review_cues", None) or [])
            if not cues:
                raise RuntimeError("没有可导出的字幕内容")
            fmt = item.export_format if item.export_format in {"srt", "vtt", "ass", "txt"} else "srt"
            stem = media_path.stem or session.id

            track = session.translations.get(item.target_lang)
            has_trans = bool(track is not None and any(str(t).strip() for t in (track.texts or [])))
            use_bilingual = (
                (item.export_track == "both" and has_trans)
                or (item.export_track == "auto" and has_trans)
            )
            suffix_tag = ".bilingual" if use_bilingual else ""
            out_file = export_dir / f"{stem}{suffix_tag}.{fmt}"

            if fmt == "ass":
                text = ass_mod.cues_to_ass(
                    cues,
                    translations=list(track.texts) if use_bilingual and track is not None else None,
                    track="both" if use_bilingual else "source",
                )
            else:
                if use_bilingual and track is not None:
                    texts = list(track.texts or [])
                    export_cues = [
                        dc_replace(c, text=pack_bilingual_text(c.text, str(texts[idx]).strip()))
                        if idx < len(texts) and str(texts[idx] or "").strip()
                        else c
                        for idx, c in enumerate(cues)
                    ]
                else:
                    export_cues = cues
                if fmt == "vtt":
                    text = sub_mod.cues_to_vtt(export_cues)
                elif fmt == "txt":
                    text = "\n".join(
                        str(getattr(c, "text", "") or "").strip()
                        for c in export_cues
                        if str(getattr(c, "text", "") or "").strip()
                    )
                else:
                    text = sub_mod.cues_to_srt(export_cues)
            out_file.write_text(text, encoding="utf-8")
            return {"session_id": session.id, "output_path": str(out_file)}

        raise ValueError(f"未知批量步骤: {step}")
