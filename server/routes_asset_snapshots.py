"""全局用户资产持久化快照与一键回滚接口。

只暴露快照元数据与轻量 ``summary`` 计数（不通过 HTTP GET 返回原始快照正文），
遵守敏感模式零泄露口径。
"""

from __future__ import annotations

import logging
from pathlib import Path
from typing import Any, Callable

from fastapi import APIRouter, Depends, HTTPException, Query, Request
from pydantic import BaseModel, Field

from core import asset_snapshots
from core import glossary as glossary_store
from core import lexicon as lexicon_store
from core import lexicon_history
from core import lexicon_ops
from core import paths as core_paths
from core import prompts as prompt_store
from core import translation_style as style_store
from core import translation_style_history as style_history

from .security import require_token

log = logging.getLogger("kikusub.server")

router = APIRouter(
    prefix="/api/assets/snapshots",
    tags=["asset-snapshots"],
    dependencies=[Depends(require_token)],
)


class AssetSnapshotCreateRequest(BaseModel):
    domain: str = "all"
    label: str = Field(default="", max_length=120)


def _settings_path(request: Request) -> Path:
    return Path(getattr(request.app.state, "settings_path", core_paths.SETTINGS_PATH))


def _output_dir(request: Request) -> Path:
    cfg = getattr(request.app.state, "config", None)
    if cfg is not None and getattr(cfg, "output_dir", None):
        return Path(cfg.output_dir)
    return core_paths.OUTPUT_DIR


def _root_for(request: Request) -> Path:
    return asset_snapshots.snapshots_root(_settings_path(request).parent)


def _target_path(domain: str, request: Request) -> Path:
    settings_path = _settings_path(request)
    output_dir = _output_dir(request)
    if domain == "lexicon":
        return lexicon_store.default_path()
    if domain == "style":
        return style_store.default_path()
    if domain == "prompts":
        return prompt_store.default_prompts_path(settings_path)
    if domain == "glossary_global":
        return glossary_store.global_store_path(output_dir)
    raise HTTPException(
        status_code=422,
        detail=f"不支持的资产域：{domain!r}（可选：{', '.join(asset_snapshots.DOMAINS)}）",
    )


def _validate_domain_or_422(domain: str, *, allow_all: bool = False) -> str:
    key = str(domain or "").strip()
    if allow_all and key == "all":
        return "all"
    if key not in asset_snapshots.DOMAINS:
        allowed = ("all", *asset_snapshots.DOMAINS) if allow_all else asset_snapshots.DOMAINS
        raise HTTPException(
            status_code=422,
            detail=f"不支持的资产域：{key!r}（可选：{', '.join(allowed)}）",
        )
    return key


def _make_apply_fn(domain: str, target: Path, snapshot_id: str, output_dir: Path) -> Callable[[Any], None]:
    def _apply(parsed: Any) -> None:
        if domain == "lexicon":
            if not isinstance(parsed, dict):
                raise ValueError("lexicon 快照结构无效")
            with lexicon_store._LOCK:
                lexicon_ops._apply_snapshot(target, parsed, label=f"恢复快照 {snapshot_id}")
            lexicon_history.clear(target)
            return
        if domain == "style":
            if not isinstance(parsed, dict):
                raise ValueError("style 快照结构无效")
            with style_store._LOCK:
                style_store._restore(target, parsed)
            style_history.clear(target)
            return
        if domain == "prompts":
            if not isinstance(parsed, dict):
                raise ValueError("prompts 快照结构无效")
            prompt_store.save_library(parsed, path=target, record_snapshot=False)
            return
        if domain == "glossary_global":
            if not isinstance(parsed, dict):
                raise ValueError("glossary_global 快照结构无效")
            glossary_store.save_global_glossary(
                output_dir,
                parsed.get("entities") or [],
                record_snapshot=False,
            )
            return
        raise ValueError(f"不支持的资产域：{domain!r}")

    return _apply


@router.get("")
def list_asset_snapshots(
    request: Request,
    domain: str = Query(default="all"),
    limit: int = Query(default=50, ge=1, le=200),
) -> dict:
    selected = _validate_domain_or_422(domain, allow_all=True)
    root = _root_for(request)
    items = asset_snapshots.list_snapshots(selected, limit=limit, root=root)
    return {"items": items, "domains": list(asset_snapshots.DOMAINS)}


@router.post("")
def create_asset_snapshot(payload: AssetSnapshotCreateRequest, request: Request) -> dict:
    selected = _validate_domain_or_422(payload.domain, allow_all=True)
    root = _root_for(request)
    domains = asset_snapshots.DOMAINS if selected == "all" else (selected,)
    created: list[dict] = []
    for key in domains:
        target = _target_path(key, request)
        if not target.exists():
            continue
        try:
            entry = asset_snapshots.create_snapshot(
                key,
                target,
                source="manual",
                label=payload.label,
                root=root,
            )
        except ValueError as exc:
            raise HTTPException(status_code=422, detail=str(exc)) from exc
        if entry is not None:
            created.append(entry)
    log.info("资产手动快照完成 | domain=%s | created=%d", selected, len(created))
    return {"created": created}


@router.post("/{domain}/{snapshot_id}/restore")
def restore_asset_snapshot(domain: str, snapshot_id: str, request: Request) -> dict:
    key = _validate_domain_or_422(domain, allow_all=False)
    root = _root_for(request)
    target = _target_path(key, request)
    output_dir = _output_dir(request)
    apply_fn = _make_apply_fn(key, target, snapshot_id, output_dir)
    try:
        result = asset_snapshots.restore_snapshot(
            key,
            snapshot_id,
            target,
            root=root,
            apply_fn=apply_fn,
        )
    except KeyError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    log.info(
        "资产快照已恢复 | domain=%s | restored=%s | pre_restore=%s",
        key,
        result.get("restored_id"),
        result.get("pre_restore_id"),
    )
    return result


@router.delete("/{domain}/{snapshot_id}")
def delete_asset_snapshot(domain: str, snapshot_id: str, request: Request) -> dict:
    key = _validate_domain_or_422(domain, allow_all=False)
    root = _root_for(request)
    deleted = asset_snapshots.delete_snapshot(key, snapshot_id, root=root)
    if not deleted:
        raise HTTPException(status_code=404, detail=f"未找到快照：{key}/{snapshot_id}")
    log.info("资产快照已删除 | domain=%s | id=%s", key, snapshot_id)
    return {"ok": True, "deleted": snapshot_id}
