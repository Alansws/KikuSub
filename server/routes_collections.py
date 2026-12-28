"""作品集 / 文件夹（Collection）REST API。

严禁从其它 `routes_*` 导入 `_` 私有符号。
"""

from __future__ import annotations

import logging
import time
from pathlib import Path
from typing import Any

from fastapi import APIRouter, Depends, HTTPException, Request
from pydantic import BaseModel, Field

from core import glossary as glossary_store
from core import proxy as proxy_mod
from core import translation_style as style_store
from core.project_collections import CollectionEntry, CollectionRegistry
from core.project_registry import ProjectRegistry, normalize_media_path

from .payloads import _output_dir
from .security import require_token
from .ws_workspace import emit_workspace_event

log = logging.getLogger("kikusub.server")
router = APIRouter(tags=["collections"], dependencies=[Depends(require_token)])


class CreateStyleProfileSpec(BaseModel):
    name: str = Field(min_length=1, max_length=40)
    inherit_default: bool = False
    description: str = Field(default="", max_length=200)


class CreateCollectionRequest(BaseModel):
    name: str = Field(min_length=1, max_length=120)
    root_dir: str = ""
    media_paths: list[str] = Field(default_factory=list)
    project_ids: list[str] = Field(default_factory=list)
    style_profile_id: str = ""
    create_style_profile: CreateStyleProfileSpec | None = None
    notes: str = Field(default="", max_length=2000)


class UpdateCollectionRequest(BaseModel):
    name: str | None = Field(default=None, min_length=1, max_length=120)
    root_dir: str | None = None
    style_profile_id: str | None = None
    notes: str | None = Field(default=None, max_length=2000)
    project_ids: list[str] | None = None


class AddCollectionMembersRequest(BaseModel):
    media_paths: list[str] = Field(default_factory=list)
    project_ids: list[str] = Field(default_factory=list)


def _collection_registry(request: Request) -> CollectionRegistry:
    creg = getattr(request.app.state, "collection_registry", None)
    if creg is None:
        creg = CollectionRegistry(_output_dir(request))
        request.app.state.collection_registry = creg
    return creg


def _project_registry(request: Request) -> ProjectRegistry:
    reg = getattr(request.app.state, "project_registry", None)
    if reg is None:
        reg = ProjectRegistry(_output_dir(request))
        request.app.state.project_registry = reg
    return reg


def _sync_member_collection_id(
    request: Request,
    project_ids: list[str],
    collection_id: str,
) -> None:
    reg = _project_registry(request)
    sessions_store = getattr(request.app.state, "sessions", None)
    for pid in project_ids:
        if reg.get(pid) is not None:
            reg.update_meta(pid, collection_id=collection_id)
        if sessions_store is not None and hasattr(sessions_store, "peek"):
            sess = sessions_store.peek(pid)
            if sess is not None:
                sess.collection_id = collection_id


def _validate_media_paths(media_paths: list[str]) -> list[Path]:
    resolved_list: list[Path] = []
    for raw in media_paths:
        p = Path(str(raw or "").strip()).expanduser()
        try:
            resolved = p.resolve(strict=True)
        except OSError as exc:
            raise HTTPException(
                status_code=404,
                detail=f"媒体文件不存在：{raw}",
            ) from exc
        if not resolved.is_file():
            raise HTTPException(
                status_code=422,
                detail=f"路径不是文件：{raw}",
            )
        resolved_list.append(resolved)
    return resolved_list


def _resolve_style_profile_arg(spec: str) -> str:
    raw = str(spec or "").strip()
    if not raw:
        return ""
    store = style_store.load_store()
    profiles = store.get("profiles", [])
    for prof in profiles:
        if str(prof.get("id") or "") == raw:
            return raw
    folded = style_store.fold(raw)
    for prof in profiles:
        if style_store.fold(prof.get("name")) == folded:
            return str(prof.get("id") or "")
    raise HTTPException(status_code=404, detail=f"风格分组不存在：{raw}")


def _running_jobs_by_project(request: Request) -> dict[str, list[dict[str, Any]]]:
    jobs_mgr = getattr(request.app.state, "jobs", None)
    out: dict[str, list[dict[str, Any]]] = {}
    if jobs_mgr is None:
        return out
    for job in jobs_mgr.active_jobs():
        pid = str(getattr(job, "project_id", "") or "")
        if not pid:
            continue
        out.setdefault(pid, []).append(
            {
                "id": str(getattr(job, "id", "") or ""),
                "kind": str(getattr(job, "kind", "") or ""),
                "slot": str(getattr(job, "slot", "compute") or "compute"),
                "percent": int(getattr(job, "percent", 0) or 0),
            }
        )
    return out


def _build_collection_detail(
    request: Request,
    col: CollectionEntry,
    *,
    running_by_pid: dict[str, list[dict[str, Any]]] | None = None,
    style_names: dict[str, str] | None = None,
) -> dict[str, Any]:
    output_dir = _output_dir(request)
    reg = _project_registry(request)
    sessions_store = getattr(request.app.state, "sessions", None)
    runtime = getattr(request.app.state, "runtime", None)
    active_pid = str(getattr(runtime, "active_project_id", "") or "") if runtime is not None else ""
    if running_by_pid is None:
        running_by_pid = _running_jobs_by_project(request)
    if style_names is None:
        store = style_store.load_store()
        style_names = {
            str(p.get("id") or ""): str(p.get("name") or "")
            for p in store.get("profiles", [])
            if isinstance(p, dict)
        }

    members: list[dict[str, Any]] = []
    transcribed_count = 0
    translated_count = 0
    total_cues = 0
    cover_media_path = ""
    first_existing_media = ""

    for pid in col.project_ids:
        entry = reg.get(pid)
        if entry is None:
            continue
        media_path = entry.media_path
        source = Path(media_path).expanduser()
        exists = source.is_file()
        cue_count = entry.cue_count
        translation_langs = list(entry.translation_langs)
        translations_map = {lang: 0 for lang in translation_langs}
        mode = entry.mode or "standard"
        chapter_count = entry.chapter_count
        saved_at = entry.updated_at

        sess = sessions_store.peek(pid) if (sessions_store is not None and hasattr(sessions_store, "peek")) else None
        if sess is not None:
            with sess.lock:
                cue_count = len(getattr(sess, "review_cues", ()) or ())
                tr_map: dict[str, int] = {}
                for lang, tr in (getattr(sess, "translations", None) or {}).items():
                    texts = getattr(tr, "texts", None) or ()
                    tr_map[str(lang)] = sum(1 for t in texts if str(t or "").strip())
                if tr_map:
                    translations_map = tr_map
                    translation_langs = sorted(tr_map.keys())
                mode = str(getattr(sess, "mode", mode) or mode)
                chapter_count = len(getattr(sess, "chapters", ()) or ())

        if cue_count > 0:
            transcribed_count += 1
            total_cues += cue_count
        if translation_langs:
            translated_count += 1

        if exists and not first_existing_media:
            first_existing_media = media_path
        if not cover_media_path and exists:
            pdir = reg.project_dir(pid)
            if proxy_mod.read_monitor_source(output_dir, media_path, project_dir=pdir) is not None:
                cover_media_path = media_path

        running = running_by_pid.get(pid, [])
        members.append(
            {
                "project_id": pid,
                "media_path": media_path,
                "name": entry.media_name or source.name,
                "exists": exists,
                "is_audio": entry.is_audio,
                "mode": mode,
                "cue_count": cue_count,
                "translation_langs": translation_langs,
                "translations": translations_map,
                "chapter_count": chapter_count,
                "saved_at": saved_at,
                "is_current": bool(active_pid and pid == active_pid),
                "running_job_kind": running[0]["kind"] if running else "",
                "running_jobs": running,
            }
        )

    glossary_entities = glossary_store.load_entities(
        output_dir,
        first_existing_media,
        scope="series",
        collection_id=col.collection_id,
    )

    return {
        "collection_id": col.collection_id,
        "name": col.name,
        "root_dir": col.root_dir,
        "project_ids": [m["project_id"] for m in members],
        "style_profile_id": col.style_profile_id,
        "style_profile_name": style_names.get(col.style_profile_id, ""),
        "notes": col.notes,
        "created_at": col.created_at,
        "updated_at": col.updated_at,
        "track_count": len(members),
        "transcribed_count": transcribed_count,
        "translated_count": translated_count,
        "total_cues": total_cues,
        "glossary_count": len(glossary_entities),
        "cover_media_path": cover_media_path,
        "members": members,
    }


@router.get("/api/collections")
def list_collections_route(request: Request) -> dict[str, Any]:
    creg = _collection_registry(request)
    entries = creg.list_entries()
    running_by_pid = _running_jobs_by_project(request)
    store = style_store.load_store()
    style_names = {
        str(p.get("id") or ""): str(p.get("name") or "")
        for p in store.get("profiles", [])
        if isinstance(p, dict)
    }
    items = [
        _build_collection_detail(
            request,
            col,
            running_by_pid=running_by_pid,
            style_names=style_names,
        )
        for col in entries
    ]
    return {"total": len(items), "items": items}


@router.post("/api/collections")
def create_collection_route(
    payload: CreateCollectionRequest,
    request: Request,
) -> dict[str, Any]:
    creg = _collection_registry(request)
    preg = _project_registry(request)

    resolved_files = _validate_media_paths(payload.media_paths)
    for pid in payload.project_ids:
        if preg.get(pid) is None:
            raise HTTPException(status_code=404, detail=f"工程不存在：{pid}")

    style_profile_id = ""
    style_profile_obj: dict[str, Any] | None = None
    style_profile_created = False

    if payload.style_profile_id.strip():
        style_profile_id = _resolve_style_profile_arg(payload.style_profile_id)
        store = style_store.load_store()
        style_profile_obj = next(
            (p for p in store.get("profiles", []) if p.get("id") == style_profile_id),
            None,
        )
    elif payload.create_style_profile is not None:
        spec = payload.create_style_profile
        store = style_store.load_store()
        folded = style_store.fold(spec.name)
        existing = next(
            (p for p in store.get("profiles", []) if style_store.fold(p.get("name")) == folded),
            None,
        )
        if existing is not None:
            style_profile_id = str(existing["id"])
            style_profile_obj = existing
            style_profile_created = False
        else:
            updated_store = style_store.upsert_profile(
                {
                    "name": spec.name,
                    "inherit_default": spec.inherit_default,
                    "description": spec.description,
                },
                activate=False,
            )
            created = next(
                (p for p in updated_store.get("profiles", []) if style_store.fold(p.get("name")) == folded),
                None,
            )
            if created is not None:
                style_profile_id = str(created["id"])
                style_profile_obj = created
                style_profile_created = True

    ordered_pids: list[str] = list(payload.project_ids)
    for fpath in resolved_files:
        entry = preg.resolve_or_create(fpath)
        if entry.project_id not in ordered_pids:
            ordered_pids.append(entry.project_id)

    root_dir = payload.root_dir.strip()
    if not root_dir and resolved_files:
        root_dir = normalize_media_path(resolved_files[0].parent)

    col = creg.create(
        payload.name,
        root_dir=root_dir,
        project_ids=ordered_pids,
        style_profile_id=style_profile_id,
        notes=payload.notes,
    )
    _sync_member_collection_id(request, col.project_ids, col.collection_id)
    emit_workspace_event(
        request.app,
        {
            "type": "assets_changed",
            "domain": "collections",
            "collection_id": col.collection_id,
            "ts": time.time(),
        },
    )
    detail = _build_collection_detail(request, col)
    return {
        "collection": detail,
        "style_profile": style_profile_obj,
        "style_profile_created": style_profile_created,
        "created_count": len(detail["members"]),
        "members": detail["members"],
    }


@router.get("/api/collections/{collection_id}")
def get_collection_route(collection_id: str, request: Request) -> dict[str, Any]:
    creg = _collection_registry(request)
    col = creg.get(collection_id)
    if col is None:
        raise HTTPException(status_code=404, detail=f"作品集不存在：{collection_id}")
    return {"collection": _build_collection_detail(request, col)}


@router.patch("/api/collections/{collection_id}")
def update_collection_route(
    collection_id: str,
    payload: UpdateCollectionRequest,
    request: Request,
) -> dict[str, Any]:
    creg = _collection_registry(request)
    preg = _project_registry(request)
    existing = creg.get(collection_id)
    if existing is None:
        raise HTTPException(status_code=404, detail=f"作品集不存在：{collection_id}")
    old_pids = set(existing.project_ids)

    style_profile_id: str | None = None
    if payload.style_profile_id is not None:
        raw_sp = payload.style_profile_id.strip()
        style_profile_id = _resolve_style_profile_arg(raw_sp) if raw_sp else ""

    if payload.project_ids is not None:
        for pid in payload.project_ids:
            if preg.get(pid) is None:
                raise HTTPException(status_code=404, detail=f"工程不存在：{pid}")

    updated = creg.update(
        collection_id,
        name=payload.name,
        root_dir=payload.root_dir,
        style_profile_id=style_profile_id,
        notes=payload.notes,
        project_ids=payload.project_ids,
    )
    assert updated is not None

    if payload.project_ids is not None:
        new_pids = set(updated.project_ids)
        removed_pids = list(old_pids - new_pids)
        _sync_member_collection_id(request, removed_pids, "")
        _sync_member_collection_id(request, updated.project_ids, collection_id)

    emit_workspace_event(
        request.app,
        {
            "type": "assets_changed",
            "domain": "collections",
            "collection_id": collection_id,
            "ts": time.time(),
        },
    )
    return {"collection": _build_collection_detail(request, updated)}


@router.post("/api/collections/{collection_id}/members")
def add_collection_members_route(
    collection_id: str,
    payload: AddCollectionMembersRequest,
    request: Request,
) -> dict[str, Any]:
    creg = _collection_registry(request)
    preg = _project_registry(request)
    existing = creg.get(collection_id)
    if existing is None:
        raise HTTPException(status_code=404, detail=f"作品集不存在：{collection_id}")

    resolved_files = _validate_media_paths(payload.media_paths)
    for pid in payload.project_ids:
        if preg.get(pid) is None:
            raise HTTPException(status_code=404, detail=f"工程不存在：{pid}")

    to_add: list[str] = list(payload.project_ids)
    for fpath in resolved_files:
        entry = preg.resolve_or_create(fpath)
        if entry.project_id not in to_add:
            to_add.append(entry.project_id)

    before = set(existing.project_ids)
    updated = creg.add_projects(collection_id, to_add)
    assert updated is not None
    _sync_member_collection_id(request, to_add, collection_id)
    added_count = len([pid for pid in updated.project_ids if pid not in before])

    emit_workspace_event(
        request.app,
        {
            "type": "assets_changed",
            "domain": "collections",
            "collection_id": collection_id,
            "ts": time.time(),
        },
    )
    return {
        "collection": _build_collection_detail(request, updated),
        "added_count": added_count,
    }


@router.delete(
    "/api/collections/{collection_id}/members/{project_id}",
)
def remove_collection_member_route(
    collection_id: str,
    project_id: str,
    request: Request,
) -> dict[str, Any]:
    creg = _collection_registry(request)
    existing = creg.get(collection_id)
    if existing is None:
        raise HTTPException(status_code=404, detail=f"作品集不存在：{collection_id}")
    creg.remove_project(project_id, collection_id=collection_id)
    _sync_member_collection_id(request, [project_id], "")
    emit_workspace_event(
        request.app,
        {
            "type": "assets_changed",
            "domain": "collections",
            "collection_id": collection_id,
            "ts": time.time(),
        },
    )
    refreshed = creg.get(collection_id)
    return {
        "ok": True,
        "collection": _build_collection_detail(request, refreshed) if refreshed else None,
    }


@router.delete("/api/collections/{collection_id}")
def delete_collection_route(collection_id: str, request: Request) -> dict[str, Any]:
    creg = _collection_registry(request)
    removed = creg.remove(collection_id)
    if removed is None:
        raise HTTPException(status_code=404, detail=f"作品集不存在：{collection_id}")
    _sync_member_collection_id(request, removed.project_ids, "")
    try:
        glossary_store.delete_collection_glossary(_output_dir(request), collection_id)
    except Exception as exc:  # noqa: BLE001 - 清理失败不阻断解散响应
        log.warning("解散作品集时清理专名词表失败 | collection=%s | %s", collection_id, exc)
    emit_workspace_event(
        request.app,
        {
            "type": "assets_changed",
            "domain": "collections",
            "collection_id": collection_id,
            "ts": time.time(),
        },
    )
    return {
        "ok": True,
        "collection_id": collection_id,
        "removed_members": len(removed.project_ids),
    }
