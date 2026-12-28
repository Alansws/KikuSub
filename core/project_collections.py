"""作品集 / 文件夹归档表（`projects/collections.json`）。

以 `col_<12hex>` 作为作品集主键，有序维护成员 `project_ids`、展示名 `name`、
可选源目录 `root_dir`、绑定风格分组 `style_profile_id` 与轻量参考备注 `notes`。
采用原子写 + `.bak` 备份保证并发与断电安全；仅存轻量元数据，严禁写入字幕正文。
"""

from __future__ import annotations

import json
import logging
import shutil
import threading
import time
import uuid
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Any

from core.project_registry import normalize_media_path
from core.textio import write_text_atomic

log = logging.getLogger(__name__)

SCHEMA_VERSION = 1
MAX_NAME_LEN = 120
MAX_NOTES_LEN = 2000


def _new_collection_id(existing: set[str] | dict[str, Any]) -> str:
    for _ in range(16):
        cid = f"col_{uuid.uuid4().hex[:12]}"
        if cid not in existing:
            return cid
    return f"col_{uuid.uuid4().hex[:12]}"


def _dedup_project_ids(project_ids: list[str] | tuple[str, ...] | None) -> list[str]:
    if not project_ids:
        return []
    seen: set[str] = set()
    out: list[str] = []
    for raw in project_ids:
        pid = str(raw or "").strip()
        if pid and pid not in seen:
            seen.add(pid)
            out.append(pid)
    return out


def _norm_root_dir(root_dir: str | Path | None) -> str:
    raw = str(root_dir or "").strip()
    if not raw:
        return ""
    return normalize_media_path(raw)


def _clip_notes(notes: str | None) -> str:
    return str(notes or "").strip()[:MAX_NOTES_LEN]


def _clip_name(name: str | None) -> str:
    cleaned = str(name or "").strip()[:MAX_NAME_LEN]
    return cleaned or "未命名作品集"


@dataclass
class CollectionEntry:
    collection_id: str
    name: str
    root_dir: str = ""
    project_ids: list[str] = field(default_factory=list)
    style_profile_id: str = ""
    notes: str = ""
    created_at: float = 0.0
    updated_at: float = 0.0

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)

    @classmethod
    def from_dict(cls, raw: dict[str, Any]) -> CollectionEntry:
        pids = raw.get("project_ids")
        return cls(
            collection_id=str(raw["collection_id"]),
            name=_clip_name(raw.get("name")),
            root_dir=_norm_root_dir(raw.get("root_dir")),
            project_ids=_dedup_project_ids(pids if isinstance(pids, list) else []),
            style_profile_id=str(raw.get("style_profile_id") or "").strip(),
            notes=_clip_notes(raw.get("notes")),
            created_at=float(raw.get("created_at") or 0.0),
            updated_at=float(raw.get("updated_at") or 0.0),
        )


def _write_json_with_bak(target: Path, payload: dict[str, Any]) -> Path:
    target.parent.mkdir(parents=True, exist_ok=True)
    if target.is_file():
        try:
            shutil.copyfile(target, target.with_name(f"{target.name}.bak"))
        except OSError as exc:
            log.debug("备份作品集索引失败 | %s | %s", target.name, exc)
    text = json.dumps(payload, ensure_ascii=False, indent=2)
    write_text_atomic(target, text + "\n")
    return target


def _read_json_with_bak(target: Path) -> dict[str, Any] | None:
    bak = target.with_name(f"{target.name}.bak")
    for idx, candidate in enumerate((target, bak)):
        if not candidate.is_file():
            continue
        try:
            payload = json.loads(candidate.read_text(encoding="utf-8-sig"))
        except (OSError, ValueError) as exc:
            log.warning("读取作品集索引失败（尝试回退）| %s | %s", candidate.name, exc)
            continue
        if isinstance(payload, dict) and isinstance(payload.get("collections"), dict):
            if idx == 1:
                log.warning("主作品集索引损坏，已从备份恢复 | %s", target.name)
            return payload
        log.warning("作品集索引结构无效（尝试回退）| %s", candidate.name)
    return None


class CollectionRegistry:
    """线程安全的作品集登记表（`projects/collections.json`）。"""

    def __init__(self, output_dir: str | Path) -> None:
        self.output_dir = Path(output_dir)
        self.projects_root = self.output_dir / "projects"
        self.index_path = self.projects_root / "collections.json"
        self._lock = threading.RLock()
        self._entries: dict[str, CollectionEntry] = {}
        self._loaded = False

    def _ensure_loaded(self) -> None:
        if self._loaded:
            return
        doc = _read_json_with_bak(self.index_path)
        entries: dict[str, CollectionEntry] = {}
        if doc is not None:
            for cid, raw in doc.get("collections", {}).items():
                if not isinstance(raw, dict):
                    continue
                try:
                    item = dict(raw)
                    item.setdefault("collection_id", cid)
                    entry = CollectionEntry.from_dict(item)
                    entries[entry.collection_id] = entry
                except (KeyError, TypeError, ValueError) as exc:
                    log.warning("跳过无效作品集项 | %s | %s", cid, exc)
        self._entries = entries
        self._loaded = True

    def reload(self) -> None:
        with self._lock:
            self._loaded = False
            self._ensure_loaded()

    def _save(self) -> None:
        payload = {
            "schema_version": SCHEMA_VERSION,
            "updated_at": time.time(),
            "collections": {
                cid: entry.to_dict() for cid, entry in self._entries.items()
            },
        }
        _write_json_with_bak(self.index_path, payload)

    def _detach_projects_from_others(
        self,
        project_ids: list[str],
        *,
        keep_collection_id: str,
        now: float,
    ) -> None:
        target_set = set(project_ids)
        if not target_set:
            return
        for cid, other in self._entries.items():
            if cid == keep_collection_id:
                continue
            filtered = [pid for pid in other.project_ids if pid not in target_set]
            if len(filtered) != len(other.project_ids):
                other.project_ids = filtered
                other.updated_at = now

    def list_entries(self) -> list[CollectionEntry]:
        with self._lock:
            self._ensure_loaded()
            return sorted(
                self._entries.values(),
                key=lambda item: item.updated_at,
                reverse=True,
            )

    def get(self, collection_id: str) -> CollectionEntry | None:
        with self._lock:
            self._ensure_loaded()
            return self._entries.get(collection_id)

    def find_by_project(self, project_id: str) -> CollectionEntry | None:
        pid = str(project_id or "").strip()
        if not pid:
            return None
        with self._lock:
            self._ensure_loaded()
            for entry in self._entries.values():
                if pid in entry.project_ids:
                    return entry
            return None

    def create(
        self,
        name: str,
        *,
        root_dir: str | Path | None = None,
        project_ids: list[str] | tuple[str, ...] | None = None,
        style_profile_id: str = "",
        notes: str = "",
    ) -> CollectionEntry:
        now = time.time()
        deduped = _dedup_project_ids(project_ids)
        with self._lock:
            self._ensure_loaded()
            cid = _new_collection_id(self._entries)
            self._detach_projects_from_others(deduped, keep_collection_id=cid, now=now)
            entry = CollectionEntry(
                collection_id=cid,
                name=_clip_name(name),
                root_dir=_norm_root_dir(root_dir),
                project_ids=deduped,
                style_profile_id=str(style_profile_id or "").strip(),
                notes=_clip_notes(notes),
                created_at=now,
                updated_at=now,
            )
            self._entries[cid] = entry
            self._save()
            return entry

    def update(
        self,
        collection_id: str,
        *,
        name: str | None = None,
        root_dir: str | Path | None = None,
        style_profile_id: str | None = None,
        notes: str | None = None,
        project_ids: list[str] | tuple[str, ...] | None = None,
    ) -> CollectionEntry | None:
        now = time.time()
        with self._lock:
            self._ensure_loaded()
            entry = self._entries.get(collection_id)
            if entry is None:
                return None
            changed = False
            if name is not None:
                next_name = _clip_name(name)
                if entry.name != next_name:
                    entry.name = next_name
                    changed = True
            if root_dir is not None:
                next_root = _norm_root_dir(root_dir)
                if entry.root_dir != next_root:
                    entry.root_dir = next_root
                    changed = True
            if style_profile_id is not None:
                next_profile = str(style_profile_id).strip()
                if entry.style_profile_id != next_profile:
                    entry.style_profile_id = next_profile
                    changed = True
            if notes is not None:
                next_notes = _clip_notes(notes)
                if entry.notes != next_notes:
                    entry.notes = next_notes
                    changed = True
            if project_ids is not None:
                deduped = _dedup_project_ids(project_ids)
                self._detach_projects_from_others(
                    deduped, keep_collection_id=collection_id, now=now
                )
                if entry.project_ids != deduped:
                    entry.project_ids = deduped
                    changed = True
            if changed:
                entry.updated_at = now
                self._save()
            return entry

    def add_projects(
        self,
        collection_id: str,
        project_ids: list[str] | tuple[str, ...],
    ) -> CollectionEntry | None:
        deduped = _dedup_project_ids(project_ids)
        now = time.time()
        with self._lock:
            self._ensure_loaded()
            entry = self._entries.get(collection_id)
            if entry is None:
                return None
            if not deduped:
                return entry
            self._detach_projects_from_others(
                deduped, keep_collection_id=collection_id, now=now
            )
            existing = set(entry.project_ids)
            added = [pid for pid in deduped if pid not in existing]
            if added:
                entry.project_ids = [*entry.project_ids, *added]
            entry.updated_at = now
            self._save()
            return entry

    def remove_project(
        self,
        project_id: str,
        *,
        collection_id: str | None = None,
    ) -> bool:
        pid = str(project_id or "").strip()
        if not pid:
            return False
        now = time.time()
        with self._lock:
            self._ensure_loaded()
            removed = False
            targets = (
                [self._entries[collection_id]]
                if collection_id and collection_id in self._entries
                else list(self._entries.values())
            )
            for entry in targets:
                if pid in entry.project_ids:
                    entry.project_ids = [item for item in entry.project_ids if item != pid]
                    entry.updated_at = now
                    removed = True
            if removed:
                self._save()
            return removed

    def remove_project_prune_empty(self, project_id: str) -> list[str]:
        """从所有作品集移除指定工程；若某作品集因此变为 0 成员则一并移除其空壳。

        返回被自动清理的 ``collection_id`` 列表（未触发清理返回空列表）。
        仅在单工程彻底删除（``mode='delete'``）时调用，绝不删除原媒体或全局资产。
        """
        pid = str(project_id or "").strip()
        if not pid:
            return []
        now = time.time()
        with self._lock:
            self._ensure_loaded()
            changed = False
            pruned: list[str] = []
            for cid, entry in list(self._entries.items()):
                if pid not in entry.project_ids:
                    continue
                entry.project_ids = [item for item in entry.project_ids if item != pid]
                changed = True
                if not entry.project_ids:
                    self._entries.pop(cid, None)
                    pruned.append(cid)
                else:
                    entry.updated_at = now
            if changed:
                self._save()
            return pruned

    def clear_style_profile(self, profile_id: str) -> list[str]:
        """解绑指向已删风格分组的所有作品集，返回受影响的 ``collection_id`` 列表。"""
        pid = str(profile_id or "").strip()[:40]
        if not pid:
            return []
        with self._lock:
            self._ensure_loaded()
            changed: list[str] = []
            now = time.time()
            for entry in self._entries.values():
                if entry.style_profile_id == pid:
                    entry.style_profile_id = ""
                    entry.updated_at = now
                    changed.append(entry.collection_id)
            if changed:
                self._save()
            return changed

    def remove(self, collection_id: str) -> CollectionEntry | None:
        """解散作品集（仅删除分组元数据，绝不删除原媒体或工程工作区文件）。"""
        with self._lock:
            self._ensure_loaded()
            entry = self._entries.pop(collection_id, None)
            if entry is None:
                return None
            self._save()
            return entry
