"""作品集上下文解析唯一真源助手。

严禁 import `server.routes_*`（遵守 `tests/test_import_graph.py` P3/P4）。
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

from fastapi import Request

from core import glossary as glossary_store
from core import translation_style as style_store


def resolve_project_collection_id(
    request: Request | None,
    session: Any = None,
) -> str:
    """解析当前会话/工程所属的 `collection_id`（无归属返回空串）。"""
    if session is None:
        return ""
    direct = str(getattr(session, "collection_id", "") or "").strip()
    if direct:
        return direct
    pid = str(getattr(session, "project_id", "") or "").strip()
    if not pid or request is None:
        return ""
    reg = getattr(request.app.state, "project_registry", None)
    if reg is not None:
        entry = reg.get(pid)
        if entry is not None and entry.collection_id:
            return str(entry.collection_id).strip()
    creg = getattr(request.app.state, "collection_registry", None)
    if creg is not None:
        col = creg.find_by_project(pid)
        if col is not None:
            return col.collection_id
    return ""


def resolve_effective_style_profile(
    request: Request | None,
    session: Any = None,
    requested: str = "auto",
    *,
    empty_means_off: bool = False,
) -> str:
    """解析生效风格分组 ID。

    优先级：显式指定非 `auto` 分组 > 所属 Collection 绑定风格 > 全局 `active_profile` > `"default"`。
    当 `empty_means_off=True` 时，显式传入 `""` 返回 `""`（关闭风格注入）。
    """
    raw = str(requested if requested is not None else "auto").strip()
    low = raw.lower()
    if empty_means_off:
        if raw == "" or low == "off" or raw == "关闭":
            return ""
        if low != "auto":
            return raw
    else:
        if low == "off" or raw == "关闭":
            return ""
        if raw != "" and low != "auto":
            return raw

    store = style_store.load_store()
    valid_ids = {
        str(row.get("id") or "")
        for row in store.get("profiles", [])
        if isinstance(row, dict) and row.get("id")
    }
    cid = resolve_project_collection_id(request, session)
    if cid and request is not None:
        creg = getattr(request.app.state, "collection_registry", None)
        col = creg.get(cid) if creg is not None else None
        if col is not None and col.style_profile_id and col.style_profile_id in valid_ids:
            return col.style_profile_id

    return str(store.get("active_profile") or "default").strip() or "default"


def load_session_glossary_entities(
    output_dir: str | Path,
    session: Any,
    *,
    scope: str = "series",
    request: Request | None = None,
) -> list[glossary_store.GlossaryEntity]:
    """按工程所属作品集优先加载专名词表（未归属时回退 series/media）。"""
    media_path = getattr(session, "media_path", "") or ""
    project_dir = getattr(session, "project_dir", "") or None
    cid = resolve_project_collection_id(request, session)
    return glossary_store.load_entities(
        output_dir,
        media_path,
        scope=scope,
        project_dir=project_dir,
        collection_id=cid,
    )
