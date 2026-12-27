"""工作区持久化历史与里程碑边车（纯标准库，零 FastAPI / server 依赖）。

管理按媒体指纹隔离的两个轻量 JSON 边车文件（与 `.workspace.json` 同目录）：
1. ``{stem}.{media_key}.milestones.json``：命名里程碑存档（手动最多 50 条，自动最多 30 条）。
2. ``{stem}.{media_key}.history.json``：跨重启近期历史尾段（最多 100 步 + ``next_seq`` / ``cursor``）。

全部使用紧凑 JSON 原子写 + ``.bak`` 备份；读取损坏时静默回退 ``.bak`` 或空结构并记 warning。
"""

from __future__ import annotations

import json
import logging
import shutil
import threading
import time
import uuid
from pathlib import Path
from typing import Any

from .textio import write_text_atomic

log = logging.getLogger(__name__)
_LOCK = threading.RLock()

SCHEMA_VERSION = 1
AUTO_MILESTONE_LIMIT = 30
MANUAL_MILESTONE_LIMIT = 50
HISTORY_PERSIST_TAIL = 100
AGENT_TIMELINE_PERSIST_LIMIT = 500


def _media_stem(media_path: str | Path) -> str:
    return Path(str(media_path or "")).stem or "subtitles"


def milestones_path(
    output_dir: str | Path,
    media_path: str | Path,
    media_key: str,
    *,
    project_dir: str | Path | None = None,
) -> Path:
    """``{project_dir}/milestones.json`` 或 ``{output_dir}/{stem}.{media_key}.milestones.json``。"""
    if project_dir:
        return Path(project_dir) / "milestones.json"
    return Path(output_dir) / f"{_media_stem(media_path)}.{media_key}.milestones.json"


def history_path(
    output_dir: str | Path,
    media_path: str | Path,
    media_key: str,
    *,
    project_dir: str | Path | None = None,
) -> Path:
    """``{project_dir}/history.json`` 或 ``{output_dir}/{stem}.{media_key}.history.json``。"""
    if project_dir:
        return Path(project_dir) / "history.json"
    return Path(output_dir) / f"{_media_stem(media_path)}.{media_key}.history.json"


def agent_timeline_path(
    output_dir: str | Path,
    media_path: str | Path,
    media_key: str,
    *,
    project_dir: str | Path | None = None,
) -> Path:
    """``{project_dir}/agent_timeline.json`` 或 ``{output_dir}/{stem}.{media_key}.agent_timeline.json``。"""
    if project_dir:
        return Path(project_dir) / "agent_timeline.json"
    return Path(output_dir) / f"{_media_stem(media_path)}.{media_key}.agent_timeline.json"


def _write_json_with_bak(target: Path, payload: dict[str, Any]) -> Path:
    target.parent.mkdir(parents=True, exist_ok=True)
    if target.is_file():
        try:
            shutil.copyfile(target, target.with_name(f"{target.name}.bak"))
        except OSError as exc:
            log.debug("历史边车备份失败 | %s | %s", target.name, exc)
    text = json.dumps(payload, ensure_ascii=False, separators=(",", ":"))
    write_text_atomic(target, text + "\n")
    return target


def _read_json_with_bak(target: Path, list_key: str) -> dict[str, Any] | None:
    bak = target.with_name(f"{target.name}.bak")
    for idx, candidate in enumerate((target, bak)):
        if not candidate.is_file():
            continue
        try:
            payload = json.loads(candidate.read_text(encoding="utf-8-sig"))
        except (OSError, ValueError) as exc:
            log.warning("读取历史边车失败（尝试回退）| %s | %s", candidate.name, exc)
            continue
        if isinstance(payload, dict) and isinstance(payload.get(list_key), list):
            if idx == 1:
                log.warning("主历史边车损坏，已从备份恢复 | %s", target.name)
            return payload
        log.warning("历史边车结构无效（尝试回退）| %s", candidate.name)
    return None


def _strip_snapshot(item: dict[str, Any]) -> dict[str, Any]:
    return {k: v for k, v in item.items() if k != "snapshot"}


def load_milestones_doc(
    output_dir: str | Path,
    media_path: str | Path,
    media_key: str,
    *,
    project_dir: str | Path | None = None,
) -> dict[str, Any]:
    path = milestones_path(output_dir, media_path, media_key, project_dir=project_dir)
    payload = _read_json_with_bak(path, "items")
    if payload is None:
        return {
            "schema_version": SCHEMA_VERSION,
            "media_path": str(media_path or ""),
            "items": [],
        }
    items = [item for item in payload.get("items", []) if isinstance(item, dict) and item.get("id")]
    return {
        "schema_version": int(payload.get("schema_version") or SCHEMA_VERSION),
        "media_path": str(payload.get("media_path") or media_path or ""),
        "items": items,
    }


def list_milestones(
    output_dir: str | Path,
    media_path: str | Path,
    media_key: str,
    *,
    project_dir: str | Path | None = None,
) -> list[dict[str, Any]]:
    """返回剥离 snapshot 正文后的里程碑元信息列表（按 at 倒序）。"""
    doc = load_milestones_doc(output_dir, media_path, media_key, project_dir=project_dir)
    items = [_strip_snapshot(item) for item in doc["items"]]
    items.sort(key=lambda item: float(item.get("at") or 0.0), reverse=True)
    return items


def count_milestones(
    output_dir: str | Path,
    media_path: str | Path,
    media_key: str,
    *,
    project_dir: str | Path | None = None,
) -> int:
    doc = load_milestones_doc(output_dir, media_path, media_key, project_dir=project_dir)
    return len(doc["items"])


def get_milestone(
    output_dir: str | Path,
    media_path: str | Path,
    media_key: str,
    milestone_id: str,
    *,
    project_dir: str | Path | None = None,
) -> dict[str, Any] | None:
    doc = load_milestones_doc(output_dir, media_path, media_key, project_dir=project_dir)
    for item in doc["items"]:
        if item.get("id") == milestone_id:
            return item
    return None


def latest_branch_backup(
    output_dir: str | Path,
    media_path: str | Path,
    media_key: str,
    *,
    project_dir: str | Path | None = None,
) -> dict[str, Any] | None:
    doc = load_milestones_doc(output_dir, media_path, media_key, project_dir=project_dir)
    backups = [item for item in doc["items"] if item.get("category") == "branch_backup"]
    if not backups:
        return None
    backups.sort(key=lambda item: float(item.get("at") or 0.0), reverse=True)
    return _strip_snapshot(backups[0])


def create_milestone(
    output_dir: str | Path,
    media_path: str | Path,
    media_key: str,
    *,
    title: str = "",
    kind: str = "manual",
    actor: str = "user",
    category: str = "",
    summary: str = "",
    source_seq: int = 0,
    snapshot: dict[str, Any] | None = None,
    at: float | None = None,
    project_dir: str | Path | None = None,
) -> dict[str, Any]:
    """创建并持久化一条里程碑记录，返回不含 snapshot 的元信息。"""
    norm_kind = "auto" if kind == "auto" else "manual"
    norm_actor = actor if actor in ("user", "agent", "system") else "user"
    clean_title = " ".join(str(title or "").split()).strip()[:80]
    if not clean_title:
        clean_title = "自动存档" if norm_kind == "auto" else "手动存档"
    clean_category = str(category or ("manual" if norm_kind == "manual" else "auto")).strip()[:40]
    clean_summary = " ".join(str(summary or "").split()).strip()[:120]
    snap = dict(snapshot or {})
    cue_count = len(snap.get("cues") or [])

    with _LOCK:
        doc = load_milestones_doc(output_dir, media_path, media_key, project_dir=project_dir)
        items: list[dict[str, Any]] = doc["items"]

        if norm_kind == "manual":
            manual_count = sum(1 for item in items if item.get("kind") != "auto")
            if manual_count >= MANUAL_MILESTONE_LIMIT:
                raise ValueError(f"手动里程碑已达上限（{MANUAL_MILESTONE_LIMIT} 条），请先清理旧存档")

        record: dict[str, Any] = {
            "id": f"ms_{uuid.uuid4().hex[:12]}",
            "title": clean_title,
            "kind": norm_kind,
            "actor": norm_actor,
            "category": clean_category,
            "at": round(float(at if at is not None else time.time()), 3),
            "cue_count": cue_count,
            "summary": clean_summary,
            "source_seq": int(source_seq or 0),
            "snapshot": snap,
        }
        items.append(record)

        if norm_kind == "auto":
            auto_items = [item for item in items if item.get("kind") == "auto"]
            if len(auto_items) > AUTO_MILESTONE_LIMIT:
                auto_items.sort(key=lambda item: float(item.get("at") or 0.0))
                evict_ids = {item["id"] for item in auto_items[: len(auto_items) - AUTO_MILESTONE_LIMIT]}
                items = [item for item in items if item.get("id") not in evict_ids]

        doc["media_path"] = str(media_path or doc.get("media_path") or "")
        doc["items"] = items
        _write_json_with_bak(
            milestones_path(output_dir, media_path, media_key, project_dir=project_dir), doc
        )
        return _strip_snapshot(record)


def delete_milestone(
    output_dir: str | Path,
    media_path: str | Path,
    media_key: str,
    milestone_id: str,
    *,
    project_dir: str | Path | None = None,
) -> bool:
    with _LOCK:
        doc = load_milestones_doc(output_dir, media_path, media_key, project_dir=project_dir)
        before = len(doc["items"])
        doc["items"] = [item for item in doc["items"] if item.get("id") != milestone_id]
        if len(doc["items"]) == before:
            return False
        _write_json_with_bak(
            milestones_path(output_dir, media_path, media_key, project_dir=project_dir), doc
        )
        return True


def save_history_tail(
    output_dir: str | Path,
    media_path: str | Path,
    media_key: str,
    *,
    next_seq: int,
    cursor: int,
    items: list[dict[str, Any]],
    project_dir: str | Path | None = None,
) -> Path:
    tail = list(items[-HISTORY_PERSIST_TAIL:])
    payload = {
        "schema_version": SCHEMA_VERSION,
        "media_path": str(media_path or ""),
        "next_seq": int(next_seq),
        "cursor": max(-1, min(int(cursor), len(tail) - 1)) if tail else -1,
        "items": tail,
    }
    return _write_json_with_bak(
        history_path(output_dir, media_path, media_key, project_dir=project_dir),
        payload,
    )


def load_history_tail(
    output_dir: str | Path,
    media_path: str | Path,
    media_key: str,
    *,
    project_dir: str | Path | None = None,
) -> dict[str, Any] | None:
    payload = _read_json_with_bak(
        history_path(output_dir, media_path, media_key, project_dir=project_dir), "items"
    )
    if payload is None:
        return None
    items = [item for item in payload.get("items", []) if isinstance(item, dict)]
    return {
        "schema_version": int(payload.get("schema_version") or SCHEMA_VERSION),
        "media_path": str(payload.get("media_path") or media_path or ""),
        "next_seq": int(payload.get("next_seq") or 0),
        "cursor": int(payload.get("cursor") if payload.get("cursor") is not None else -1),
        "items": items,
    }


def save_agent_timeline(
    output_dir: str | Path,
    media_path: str | Path,
    media_key: str,
    *,
    next_seq: int,
    items: list[dict[str, Any]],
    project_dir: str | Path | None = None,
) -> Path:
    """持久化 Agent 动态时间线尾段（过滤内部键与瞬态计算键），原子写 + .bak。"""
    tail: list[dict[str, Any]] = []
    for raw in items[-AGENT_TIMELINE_PERSIST_LIMIT:]:
        if not isinstance(raw, dict):
            continue
        cleaned = {
            k: v
            for k, v in raw.items()
            if not k.startswith("_") and k not in ("can_rollback", "undone")
        }
        tail.append(cleaned)
    payload = {
        "schema_version": SCHEMA_VERSION,
        "media_path": str(media_path or ""),
        "next_seq": int(next_seq),
        "items": tail,
    }
    return _write_json_with_bak(
        agent_timeline_path(output_dir, media_path, media_key, project_dir=project_dir),
        payload,
    )


def load_agent_timeline(
    output_dir: str | Path,
    media_path: str | Path,
    media_key: str,
    *,
    project_dir: str | Path | None = None,
) -> dict[str, Any] | None:
    """读取 Agent 动态时间线边车，主文件损坏时自动回退 .bak。"""
    payload = _read_json_with_bak(
        agent_timeline_path(output_dir, media_path, media_key, project_dir=project_dir),
        "items",
    )
    if payload is None:
        return None
    items = [item for item in payload.get("items", []) if isinstance(item, dict)]
    return {
        "schema_version": int(payload.get("schema_version") or SCHEMA_VERSION),
        "media_path": str(payload.get("media_path") or media_path or ""),
        "next_seq": int(payload.get("next_seq") or 0),
        "items": items,
    }
