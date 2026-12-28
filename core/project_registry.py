"""工程总登记表（`projects/index.json` + `projects/<project_id>/project.json`）。

以永久不变的 `project_id`（`prj_<12hex>`）作为工程主键，取代易变的
`media_identity` 边车哈希。`index.json` 仅保存轻量元数据摘要（严禁写入任何
字幕正文），以原子写 + `.bak` 备份保证断电/并发写入安全。
"""

from __future__ import annotations

import hashlib
import json
import logging
import shutil
import threading
import time
import unicodedata
import uuid
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Any

from core.textio import write_text_atomic

log = logging.getLogger(__name__)

SCHEMA_VERSION = 1
_FINGERPRINT_CHUNK = 64 * 1024
_AUDIO_SUFFIXES = frozenset(
    {".wav", ".mp3", ".m4a", ".flac", ".aac", ".ogg", ".opus", ".wma", ".aiff", ".aif"}
)
_META_ALLOWED_FIELDS = frozenset(
    {
        "mode",
        "cue_count",
        "translation_langs",
        "chapter_count",
        "updated_at",
        "migrated_from_legacy",
        "file_size",
        "quick_fingerprint",
        "media_path",
        "media_path_norm",
        "media_name",
        "is_audio",
        "collection_id",
    }
)


def normalize_media_path(path: str | Path) -> str:
    """将媒体路径归一化为 resolve + NFC 形式，消除 macOS NFD/NFC 假差异。"""
    resolved = Path(path).expanduser().resolve()
    return unicodedata.normalize("NFC", str(resolved))


def is_audio_media(path: str | Path) -> bool:
    return Path(path).suffix.lower() in _AUDIO_SUFFIXES


def compute_quick_fingerprint(path: str | Path) -> tuple[int, str]:
    """计算快速内容指纹：`sha256(size + head_64KB + tail_64KB)[:16]`。

    纯 I/O < 1ms，仅作原片失联重连辅助识别，绝不作为主键。
    """
    target = Path(path)
    try:
        st = target.stat()
    except OSError:
        return (0, "")
    size = int(st.st_size)
    if size < 0:
        return (0, "")
    try:
        with target.open("rb") as fh:
            head = fh.read(_FINGERPRINT_CHUNK)
            if size > _FINGERPRINT_CHUNK:
                fh.seek(max(0, size - _FINGERPRINT_CHUNK))
                tail = fh.read(_FINGERPRINT_CHUNK)
            else:
                tail = b""
    except OSError:
        return (size, "")
    digest = hashlib.sha256()
    digest.update(str(size).encode("ascii"))
    digest.update(b":")
    digest.update(head)
    digest.update(tail)
    return (size, digest.hexdigest()[:16])


def _new_project_id(existing: set[str] | dict[str, Any]) -> str:
    for _ in range(16):
        pid = f"prj_{uuid.uuid4().hex[:12]}"
        if pid not in existing:
            return pid
    return f"prj_{uuid.uuid4().hex[:12]}"


@dataclass
class ProjectEntry:
    project_id: str
    media_path: str
    media_path_norm: str
    media_name: str
    is_audio: bool = False
    file_size: int = 0
    quick_fingerprint: str = ""
    mode: str = "standard"
    cue_count: int = 0
    translation_langs: list[str] = field(default_factory=list)
    chapter_count: int = 0
    created_at: float = 0.0
    updated_at: float = 0.0
    migrated_from_legacy: bool = False
    collection_id: str = ""

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)

    @classmethod
    def from_dict(cls, raw: dict[str, Any]) -> ProjectEntry:
        langs = raw.get("translation_langs")
        return cls(
            project_id=str(raw["project_id"]),
            media_path=str(raw.get("media_path", "")),
            media_path_norm=str(raw.get("media_path_norm", "")),
            media_name=str(raw.get("media_name", "")),
            is_audio=bool(raw.get("is_audio", False)),
            file_size=int(raw.get("file_size") or 0),
            quick_fingerprint=str(raw.get("quick_fingerprint") or ""),
            mode=str(raw.get("mode") or "standard"),
            cue_count=int(raw.get("cue_count") or 0),
            translation_langs=[str(x) for x in langs] if isinstance(langs, list) else [],
            chapter_count=int(raw.get("chapter_count") or 0),
            created_at=float(raw.get("created_at") or 0.0),
            updated_at=float(raw.get("updated_at") or 0.0),
            migrated_from_legacy=bool(raw.get("migrated_from_legacy", False)),
            collection_id=str(raw.get("collection_id") or ""),
        )


def _write_json_with_bak(target: Path, payload: dict[str, Any]) -> Path:
    target.parent.mkdir(parents=True, exist_ok=True)
    if target.is_file():
        try:
            shutil.copyfile(target, target.with_name(f"{target.name}.bak"))
        except OSError as exc:
            log.debug("备份 JSON 失败 | %s | %s", target.name, exc)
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
            log.warning("读取工程索引失败（尝试回退）| %s | %s", candidate.name, exc)
            continue
        if isinstance(payload, dict) and isinstance(payload.get("projects"), dict):
            if idx == 1:
                log.warning("主工程索引损坏，已从备份恢复 | %s", target.name)
            return payload
        log.warning("工程索引结构无效（尝试回退）| %s", candidate.name)
    return None


class ProjectRegistry:
    """线程安全的工程总登记表（`projects/index.json`）。"""

    def __init__(self, output_dir: str | Path) -> None:
        self.output_dir = Path(output_dir)
        self.projects_root = self.output_dir / "projects"
        self.index_path = self.projects_root / "index.json"
        self._lock = threading.RLock()
        self._entries: dict[str, ProjectEntry] = {}
        self._loaded = False

    def project_dir(self, project_id: str) -> Path:
        pid = str(project_id or "").strip()
        if not pid or "/" in pid or "\\" in pid or ".." in pid or pid.startswith("."):
            raise ValueError(f"非法的工程 ID：{project_id!r}")
        base = self.projects_root.resolve()
        candidate = (base / pid).resolve()
        if not candidate.is_relative_to(base):
            raise ValueError(f"工程目录路径越界：{project_id!r}")
        return candidate

    def project_meta_path(self, project_id: str) -> Path:
        return self.project_dir(project_id) / "project.json"

    def _ensure_loaded(self) -> None:
        if self._loaded:
            return
        doc = _read_json_with_bak(self.index_path)
        entries: dict[str, ProjectEntry] = {}
        if doc is not None:
            for pid, raw in doc.get("projects", {}).items():
                if not isinstance(raw, dict):
                    continue
                try:
                    item = dict(raw)
                    item.setdefault("project_id", pid)
                    entry = ProjectEntry.from_dict(item)
                    entries[entry.project_id] = entry
                except (KeyError, TypeError, ValueError) as exc:
                    log.warning("跳过无效工程索引项 | %s | %s", pid, exc)
        self._entries = entries
        self._loaded = True

    def reload(self) -> None:
        with self._lock:
            self._loaded = False
            self._ensure_loaded()

    def _save_index(self) -> None:
        payload = {
            "schema_version": SCHEMA_VERSION,
            "updated_at": time.time(),
            "projects": {
                pid: entry.to_dict() for pid, entry in self._entries.items()
            },
        }
        _write_json_with_bak(self.index_path, payload)

    def _write_project_meta(
        self,
        entry: ProjectEntry,
        *,
        extra: dict[str, Any] | None = None,
    ) -> None:
        meta_path = self.project_meta_path(entry.project_id)
        existing: dict[str, Any] = {}
        if meta_path.is_file():
            try:
                raw = json.loads(meta_path.read_text(encoding="utf-8-sig"))
                if isinstance(raw, dict):
                    existing = raw
            except (OSError, ValueError):
                existing = {}
        merged = {
            **existing,
            "project_id": entry.project_id,
            "media_path": entry.media_path,
            "media_path_norm": entry.media_path_norm,
            "media_name": entry.media_name,
            "is_audio": entry.is_audio,
            "file_size": entry.file_size,
            "quick_fingerprint": entry.quick_fingerprint,
            "mode": entry.mode,
            "created_at": entry.created_at,
            "updated_at": entry.updated_at,
            "migrated_from_legacy": entry.migrated_from_legacy,
            "collection_id": entry.collection_id,
        }
        if extra:
            merged.update(extra)
        write_text_atomic(
            meta_path,
            json.dumps(merged, ensure_ascii=False, indent=2) + "\n",
        )

    def get(self, project_id: str) -> ProjectEntry | None:
        with self._lock:
            self._ensure_loaded()
            return self._entries.get(project_id)

    def find_by_media_path(self, media_path: str | Path) -> ProjectEntry | None:
        norm = normalize_media_path(media_path)
        with self._lock:
            self._ensure_loaded()
            for entry in self._entries.values():
                if entry.media_path_norm == norm:
                    return entry
            return None

    def find_by_fingerprint(
        self, quick_fingerprint: str, *, file_size: int | None = None
    ) -> list[ProjectEntry]:
        if not quick_fingerprint:
            return []
        with self._lock:
            self._ensure_loaded()
            matches: list[ProjectEntry] = []
            for entry in self._entries.values():
                if entry.quick_fingerprint != quick_fingerprint:
                    continue
                if file_size is not None and entry.file_size != file_size:
                    continue
                matches.append(entry)
            return matches

    def list_entries(self) -> list[ProjectEntry]:
        with self._lock:
            self._ensure_loaded()
            return sorted(
                self._entries.values(),
                key=lambda item: item.updated_at,
                reverse=True,
            )

    def list_by_collection(self, collection_id: str) -> list[ProjectEntry]:
        cid = str(collection_id or "").strip()
        if not cid:
            return []
        with self._lock:
            self._ensure_loaded()
            return sorted(
                (item for item in self._entries.values() if item.collection_id == cid),
                key=lambda item: item.updated_at,
                reverse=True,
            )

    def resolve_or_create(
        self,
        media_path: str | Path,
        *,
        mode: str | None = None,
    ) -> ProjectEntry:
        norm = normalize_media_path(media_path)
        raw_path = str(Path(media_path).expanduser().resolve())
        name = Path(norm).name
        size, fp = compute_quick_fingerprint(norm)
        now = time.time()

        with self._lock:
            self._ensure_loaded()
            for entry in self._entries.values():
                if entry.media_path_norm == norm:
                    changed = False
                    if size and entry.file_size != size:
                        entry.file_size = size
                        changed = True
                    if fp and entry.quick_fingerprint != fp:
                        entry.quick_fingerprint = fp
                        changed = True
                    if mode and entry.mode != mode:
                        entry.mode = mode
                        changed = True
                    if not self.project_meta_path(entry.project_id).is_file():
                        self._write_project_meta(entry)
                    if changed:
                        entry.updated_at = now
                        self._write_project_meta(entry)
                        self._save_index()
                    return entry

            pid = _new_project_id(self._entries)
            entry = ProjectEntry(
                project_id=pid,
                media_path=raw_path,
                media_path_norm=norm,
                media_name=name,
                is_audio=is_audio_media(norm),
                file_size=size,
                quick_fingerprint=fp,
                mode=mode or "standard",
                created_at=now,
                updated_at=now,
            )
            self._entries[pid] = entry
            self._write_project_meta(entry)
            self._save_index()
            return entry

    def update_meta(self, project_id: str, **fields: Any) -> ProjectEntry | None:
        unknown = set(fields) - _META_ALLOWED_FIELDS
        if unknown:
            raise ValueError(f"不允许写入 index.json 的字段: {sorted(unknown)}")
        with self._lock:
            self._ensure_loaded()
            entry = self._entries.get(project_id)
            if entry is None:
                return None
            changed = False
            for key, value in fields.items():
                if key == "translation_langs" and isinstance(value, list):
                    value = [str(x) for x in value]
                if getattr(entry, key) != value:
                    setattr(entry, key, value)
                    changed = True
            if "updated_at" not in fields:
                entry.updated_at = time.time()
                changed = True
            if changed:
                if "collection_id" in fields:
                    self._write_project_meta(entry)
                self._save_index()
            return entry

    def mark_migrated(
        self,
        project_id: str,
        *,
        migrated_files: list[str] | None = None,
    ) -> ProjectEntry | None:
        with self._lock:
            self._ensure_loaded()
            entry = self._entries.get(project_id)
            if entry is None:
                return None
            entry.migrated_from_legacy = True
            entry.updated_at = time.time()
            extra = (
                {"migrated_files": list(migrated_files)}
                if migrated_files is not None
                else None
            )
            self._write_project_meta(entry, extra=extra)
            self._save_index()
            return entry

    def relink(
        self,
        project_id: str,
        new_media_path: str | Path,
    ) -> ProjectEntry | None:
        norm = normalize_media_path(new_media_path)
        raw_path = str(Path(new_media_path).expanduser().resolve())
        size, fp = compute_quick_fingerprint(norm)
        now = time.time()
        with self._lock:
            self._ensure_loaded()
            entry = self._entries.get(project_id)
            if entry is None:
                return None
            entry.media_path = raw_path
            entry.media_path_norm = norm
            entry.media_name = Path(norm).name
            entry.is_audio = is_audio_media(norm)
            entry.file_size = size
            entry.quick_fingerprint = fp
            entry.updated_at = now
            self._write_project_meta(entry)
            self._save_index()
            return entry

    def remove(self, project_id: str) -> bool:
        with self._lock:
            self._ensure_loaded()
            if project_id not in self._entries:
                return False
            del self._entries[project_id]
            self._save_index()
            return True
