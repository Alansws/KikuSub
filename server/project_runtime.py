"""单表工程运行时管理（`ProjectStore[project_id]`）。

进程内唯一的工程/会话存储（`app.state.projects === app.state.sessions`）：
- 每个 `project_id` 最多存在 1 个内存 `Session` 实例、1 把 `RLock`、1 个 `WorkspacePersister`；
- 切工程 = 切视口指针，绝不销毁前工程内存态；
- LRU 淘汰前强制刷盘（`persister.flush()` + `save_persisted_history()`），且 `get(project_id)`
  内存未命中时若 `index.json` 存在则透明按需热加载。
"""

from __future__ import annotations

import logging
import threading
import time
import uuid
from pathlib import Path
from typing import Any

from core.audit import load_audit_payload
from core.project_migration import migrate_legacy_project_if_needed
from core.project_registry import ProjectEntry, ProjectRegistry
from core.workspace_history import agent_timeline_path, load_agent_timeline

from .sessions import Session, media_cache_key
from .workspace import WorkspacePersister, load_for_session

log = logging.getLogger("kikusub.project_runtime")

MAX_LOADED_PROJECTS = 8
IDLE_EVICT_SECONDS = 1800.0


def _extract_media_id_duration(item: Any) -> tuple[str | None, float]:
    """兼容 MediaInfo dataclass 与 dict 两种返回形态。"""
    if item is None:
        return None, 0.0
    media_id = getattr(item, "id", None)
    if media_id is None and isinstance(item, dict):
        media_id = item.get("id")
    raw_dur = getattr(item, "duration", None)
    if raw_dur is None and isinstance(item, dict):
        raw_dur = item.get("duration")
    try:
        duration = float(raw_dur or 0.0)
    except (TypeError, ValueError):
        duration = 0.0
    return (str(media_id) if media_id else None), duration


class ProjectStore:
    """线程安全的工程级运行时存储（同时兼容 `SessionStore` facade）。"""

    def __init__(
        self,
        registry: ProjectRegistry,
        *,
        output_dir: str | Path,
        media_store: Any = None,
        on_workspace_event: Any = None,
        max_loaded: int = MAX_LOADED_PROJECTS,
        idle_evict_s: float = IDLE_EVICT_SECONDS,
    ) -> None:
        self._lock = threading.RLock()
        self._registry = registry
        self._output_dir = Path(output_dir)
        self._media_store = media_store
        self._on_workspace_event = on_workspace_event
        self._max_loaded = max(1, int(max_loaded))
        self._idle_evict_s = float(idle_evict_s)
        self._projects: dict[str, Session] = {}
        self._ephemeral: dict[str, Session] = {}
        self._timeline_disk_cache: dict[str, tuple[int, int, list[dict[str, Any]]]] = {}
        self.legacy_session_to_project: dict[str, str] = {}
        self.active_project_id: str = ""

    @property
    def _sessions(self) -> dict[str, Session]:
        with self._lock:
            return {**self._ephemeral, **self._projects}

    def bind_media_store(self, media_store: Any) -> None:
        self._media_store = media_store

    def _hydrate_session(
        self,
        entry: ProjectEntry,
        media_store: Any = None,
    ) -> tuple[Session, dict[str, Any]]:
        migrate_legacy_project_if_needed(
            self._output_dir,
            entry.media_path,
            entry.project_id,
            self._registry,
        )
        pdir = self._registry.project_dir(entry.project_id)
        pdir.mkdir(parents=True, exist_ok=True)

        session = Session(
            id=entry.project_id,
            project_id=entry.project_id,
            project_dir=str(pdir),
            collection_id=entry.collection_id,
            on_workspace_event=self._on_workspace_event,
        )
        session.media_path = entry.media_path
        session.media_key = media_cache_key(entry.media_path)
        out_str = str(self._output_dir)
        session.chapters_dir = out_str
        session.bookmark_dir = out_str
        session.uncertain_dir = out_str
        session.mode_dir = out_str

        duration = 0.0
        ms = media_store or self._media_store
        if ms is not None and entry.media_path:
            try:
                if Path(entry.media_path).is_file():
                    item = ms.register(entry.media_path)
                    session.media_id, duration = _extract_media_id_duration(item)
            except Exception as exc:  # noqa: BLE001
                log.warning("热加载注册媒体失败 | %s | %s", entry.media_path, exc, exc_info=True)

        report = {}
        session.sync_mode(media_path=entry.media_path, output_dir=self._output_dir, restore=True)
        session.sync_chapters(
            media_path=entry.media_path,
            output_dir=self._output_dir,
            restore=True,
            duration=duration,
        )
        session.sync_bookmark(media_path=entry.media_path, output_dir=self._output_dir, restore=True)
        session.sync_uncertain(media_path=entry.media_path, output_dir=self._output_dir, restore=True)
        session.sync_alt_review(media_path=entry.media_path, output_dir=self._output_dir, restore=True)

        report = load_for_session(session, self._output_dir)
        try:
            session.load_persisted_history(self._output_dir)
        except Exception as exc:  # noqa: BLE001
            log.debug("恢复历史尾段失败 | %s", exc)

        qa_payload = load_audit_payload(entry.media_path, project_dir=pdir)
        if qa_payload and not session.qa_payload:
            session.set_qa_payload(qa_payload, bump=False)

        session.persister = WorkspacePersister(
            session,
            self._output_dir,
            registry=self._registry,
        )
        return session, report

    def open_project(
        self,
        media_path: str | Path,
        *,
        media_store: Any = None,
        active_project_id: str = "",
        busy_project_ids: set[str] | None = None,
    ) -> tuple[Session, dict[str, Any]]:
        entry = self._registry.resolve_or_create(media_path)
        if active_project_id and active_project_id != entry.project_id:
            prev = self.peek(active_project_id)
            prev_persister = getattr(prev, "persister", None) if prev is not None else None
            if prev_persister is not None:
                try:
                    prev_persister.flush()
                except Exception:  # noqa: BLE001
                    pass
        with self._lock:
            existing = self._projects.get(entry.project_id)
            if existing is not None:
                existing.updated_at = time.time()
                if media_store is not None and not existing.media_id:
                    try:
                        if Path(entry.media_path).is_file():
                            item = media_store.register(entry.media_path)
                            existing.media_id, _ = _extract_media_id_duration(item)
                    except Exception as exc:  # noqa: BLE001
                        log.warning("复用工程注册媒体失败 | %s | %s", entry.media_path, exc, exc_info=True)
                return existing, {
                    "reused": True,
                    "project_id": entry.project_id,
                    "restored": bool(existing.review_cues or existing.translations),
                    "cues": len(existing.review_cues),
                    "source": "memory",
                    "export_ui": dict(existing.export_ui) if existing.export_ui else {},
                }

        session, report = self._hydrate_session(entry, media_store=media_store)
        with self._lock:
            # 并发防重：若另一线程刚创建好同一 project_id，直接复用它
            again = self._projects.get(entry.project_id)
            if again is not None:
                if session.persister is not None:
                    session.persister.stop(flush=False)
                again.updated_at = time.time()
                return again, {"reused": True, "project_id": entry.project_id, "source": "memory"}
            self._projects[entry.project_id] = session
        protected = set(busy_project_ids or ())
        protected.add(entry.project_id)
        self.evict_idle_if_needed(
            active_project_id=active_project_id or entry.project_id,
            busy_project_ids=protected,
        )
        report["reused"] = False
        report["project_id"] = entry.project_id
        return session, report

    def get(self, key: str | None) -> Session | None:
        if not key:
            return self.get_or_create_ephemeral(None)
        with self._lock:
            if key in self._projects:
                sess = self._projects[key]
                sess.updated_at = time.time()
                return sess
            mapped = self.legacy_session_to_project.get(key)
            if mapped and mapped in self._projects:
                sess = self._projects[mapped]
                sess.updated_at = time.time()
                return sess
            if key in self._ephemeral and not mapped:
                sess = self._ephemeral[key]
                sess.updated_at = time.time()
                return sess

        target_pid = mapped if mapped else key
        entry = self._registry.get(target_pid)
        if entry is None:
            if not str(key).startswith("prj_"):
                return self.get_or_create_ephemeral(key)
            return None
        pdir = self._registry.project_dir(entry.project_id)
        if not Path(entry.media_path).is_file() and not pdir.is_dir():
            return None
        session, _ = self._hydrate_session(entry)
        with self._lock:
            again = self._projects.get(entry.project_id)
            if again is not None:
                if session.persister is not None:
                    session.persister.stop(flush=False)
                again.updated_at = time.time()
                return again
            self._projects[entry.project_id] = session
        return session

    def get_or_create_ephemeral(self, session_id: str | None = None) -> Session:
        if session_id:
            found = self.peek(session_id)
            if found is not None:
                found.updated_at = time.time()
                return found
        with self._lock:
            sid = session_id or uuid.uuid4().hex
            if sid in self._ephemeral:
                sess = self._ephemeral[sid]
                sess.updated_at = time.time()
                return sess
            session = Session(id=sid, on_workspace_event=self._on_workspace_event)
            self._ephemeral[sid] = session
            return session

    def peek(self, key: str | None) -> Session | None:
        if not key:
            return None
        with self._lock:
            if key in self._projects:
                return self._projects[key]
            mapped = self.legacy_session_to_project.get(key)
            if mapped and mapped in self._projects:
                return self._projects[mapped]
            if key in self._ephemeral and not mapped:
                return self._ephemeral[key]
            return None

    def all(self) -> list[Session]:
        with self._lock:
            return [*self._projects.values(), *self._ephemeral.values()]

    def flush_all(self, *, stop: bool = False) -> int:
        written = 0
        for session in self.all():
            persister = getattr(session, "persister", None)
            if persister is None:
                continue
            try:
                if persister.flush():
                    written += 1
                out_dir = getattr(persister, "_output_dir", "") or self._output_dir
                if out_dir:
                    session.save_persisted_history(out_dir)
            except Exception as exc:  # noqa: BLE001
                log.warning("工程刷盘失败 | project=%s | %s", getattr(session, "id", "?"), exc)
            finally:
                if stop:
                    persister.stop(flush=False)
        return written

    def drop(self, key: str) -> None:
        with self._lock:
            session = self._projects.pop(key, None) or self._ephemeral.pop(key, None)
            if self.active_project_id == key:
                self.active_project_id = ""
            stale_maps = [sid for sid, pid in self.legacy_session_to_project.items() if pid == key or sid == key]
            for sid in stale_maps:
                self.legacy_session_to_project.pop(sid, None)
        if session is not None and getattr(session, "persister", None) is not None:
            session.persister.stop(flush=False)

    def evict_idle_if_needed(
        self,
        *,
        active_project_id: str = "",
        busy_project_ids: set[str] | None = None,
    ) -> list[str]:
        busy = set(busy_project_ids or ())
        if active_project_id:
            busy.add(active_project_id)

        with self._lock:
            if self.active_project_id:
                busy.add(self.active_project_id)
            for pid, sess in self._projects.items():
                leases = getattr(sess, "chapter_leases", None)
                if leases is not None and leases.has_active_leases():
                    busy.add(pid)
            if len(self._projects) <= self._max_loaded:
                return []
            candidates = [
                (sess.updated_at, pid)
                for pid, sess in self._projects.items()
                if pid not in busy
            ]
            candidates.sort(key=lambda pair: pair[0])
            need_evict = len(self._projects) - self._max_loaded
            to_evict = [pid for _, pid in candidates[:need_evict]]

        evicted: list[str] = []
        for pid in to_evict:
            with self._lock:
                sess = self._projects.get(pid)
                if sess is None or pid in busy or pid == self.active_project_id:
                    continue
                before_rev = sess.workspace_revision
                before_updated = sess.updated_at
            persister = getattr(sess, "persister", None)
            if persister is not None:
                try:
                    persister.flush()
                    sess.save_persisted_history(self._output_dir)
                except Exception as exc:  # noqa: BLE001
                    log.warning("LRU 淘汰前刷盘失败 | project=%s | %s", pid, exc)
            should_stop = False
            with self._lock:
                leases = getattr(sess, "chapter_leases", None)
                has_leases = leases is not None and leases.has_active_leases()
                if (
                    self._projects.get(pid) is sess
                    and pid not in busy
                    and pid != self.active_project_id
                    and not has_leases
                    and sess.workspace_revision == before_rev
                    and sess.updated_at == before_updated
                ):
                    self._projects.pop(pid, None)
                    should_stop = True
            if should_stop:
                if persister is not None:
                    persister.stop(flush=False)
                evicted.append(pid)
        return evicted

    def global_agent_feed(
        self,
        *,
        limit: int = 80,
        active_project_id: str = "",
        job_manager: Any = None,
        local_batch: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        """聚合所有已加载工程与近期磁盘边车的 Agent 动态及活跃任务（零台词正文）。"""
        cap = max(1, min(120, int(limit or 80)))
        with self._lock:
            loaded_items = list(self._projects.items())

        loaded_pids: set[str] = set()
        project_ids_seen: set[str] = set()
        all_entries: list[dict[str, Any]] = []

        for pid, sess in loaded_items:
            loaded_pids.add(pid)
            rows = sess.timeline_snapshot(limit=cap)
            if not rows:
                continue
            project_ids_seen.add(pid)
            mpath = str(sess.media_path or "")
            mname = Path(mpath).name if mpath else pid
            for row in rows:
                item = dict(row)
                item["project_id"] = pid
                item["media_name"] = mname
                item["media_path"] = mpath
                all_entries.append(item)

        unloaded_entries = [
            e for e in self._registry.list_entries() if e.project_id not in loaded_pids
        ][:8]
        for entry in unloaded_entries:
            pdir = self._registry.project_dir(entry.project_id)
            tl_path = agent_timeline_path(
                self._output_dir, entry.media_path, "", project_dir=pdir
            )
            if not tl_path.is_file():
                self._timeline_disk_cache.pop(entry.project_id, None)
                continue
            try:
                st = tl_path.stat()
                sig = (int(st.st_mtime_ns), int(st.st_size))
            except OSError:
                continue
            cached = self._timeline_disk_cache.get(entry.project_id)
            if cached is not None and cached[0] == sig[0] and cached[1] == sig[1]:
                raw_items = cached[2]
            else:
                doc = load_agent_timeline(
                    self._output_dir, entry.media_path, "", project_dir=pdir
                )
                raw_items = list(doc.get("items") or []) if doc else []
                self._timeline_disk_cache[entry.project_id] = (sig[0], sig[1], raw_items)
            if not raw_items:
                continue
            project_ids_seen.add(entry.project_id)
            mpath = str(entry.media_path or "")
            mname = Path(mpath).name if mpath else entry.project_id
            for raw in raw_items[-cap:]:
                item = {k: v for k, v in raw.items() if not str(k).startswith("_")}
                item["can_rollback"] = False
                item["undone"] = False
                item["project_id"] = entry.project_id
                item["media_name"] = mname
                item["media_path"] = mpath
                all_entries.append(item)

        all_entries.sort(
            key=lambda e: (
                float(e.get("at") or 0.0),
                str(e.get("project_id") or ""),
                int(e.get("id") or 0),
            )
        )
        merged = all_entries[-cap:]

        active_jobs: list[dict[str, Any]] = []
        seen_job_ids: set[str] = set()
        if job_manager is not None:
            for job in job_manager.active_jobs():
                snap = job.snapshot()
                jid = str(snap.get("id") or "")
                if jid and jid in seen_job_ids:
                    continue
                if jid:
                    seen_job_ids.add(jid)
                active_jobs.append(
                    {
                        "id": jid,
                        "project_id": snap.get("project_id", ""),
                        "media_name": snap.get("media_name", ""),
                        "media_path": snap.get("media_path", ""),
                        "kind": snap.get("kind", ""),
                        "status": snap.get("status", "running"),
                        "percent": snap.get("percent", 0),
                        "stage": snap.get("stage", ""),
                        "eta_s": snap.get("eta_s"),
                        "slot": snap.get("slot", "compute"),
                        "elapsed_s": snap.get("elapsed_s", snap.get("elapsed", 0.0)),
                    }
                )
                if snap.get("project_id"):
                    project_ids_seen.add(str(snap["project_id"]))

        if isinstance(local_batch, dict) and str(local_batch.get("status") or "") in {
            "running",
            "cancelling",
        }:
            lb_id = str(local_batch.get("id") or "")
            if not (lb_id and lb_id in seen_job_ids):
                if lb_id:
                    seen_job_ids.add(lb_id)
                active_jobs.append(dict(local_batch))
                if local_batch.get("project_id"):
                    project_ids_seen.add(str(local_batch["project_id"]))

        return {
            "active_project_id": active_project_id or self.active_project_id,
            "entries": merged,
            "active_jobs": active_jobs,
            "project_count": len(project_ids_seen),
        }
