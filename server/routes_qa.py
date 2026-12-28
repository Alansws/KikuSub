"""质检待核队列路由。

数据层在 `core/audit.py`（生成 / 读写 payload），动作语义在 `core.qa.apply_action`
（标记 / 删除 / 恢复 / 定位）。这里只做三件事：

1. 把会话绑定的媒体解析成路径（payload 是按媒体落盘的）；
2. 调 `core.qa`，把字幕变更写回会话（会话自己的撤销栈因此自动生效）；
3. 把结果转成 JSON——`gr.Warning` 变成 `warning` 字段，`gr.update()` 的编辑框变成
   `focus` 对象。

**旧实现的隐藏坑**：`phase` / `engine` / `scanned` / `transcribed_at` 必须原样透传，
否则前端会把「空闲」或「引擎能力」误判成未知。这条已由 `core.qa` 保证。
"""

from __future__ import annotations

from contextlib import nullcontext
import dataclasses
from pathlib import Path
from typing import Literal

from fastapi import APIRouter, Depends, HTTPException, Query, Request
from pydantic import BaseModel, Field

from core import garble_qa
from core import qa
from core import qa_v2
from core import timeline_qa
from core.audit import _audit_counts, empty_audit_payload, load_audit_payload

from . import qa_helpers
from .chapter_leases import allow_chapter_lease_write
from .chapter_parallel import enforce_chapter_write_guard
from .errors import ApiError
from .deps import get_session, note_actor_activity, resolve_scope
from .payloads import (
    _parse,
    _review_source,
    garble_state,
)
from .security import require_token
from .sessions import Session

router = APIRouter(tags=["qa"], dependencies=[Depends(require_token)])



class QaActionRequest(BaseModel):
    id: str = Field(min_length=1)
    action: str = Field(pattern="^(mark|skip|delete_cue|restore|focus)$")
    status: str | None = None
    resolution: str | None = None


class QaBatchRequest(BaseModel):
    action: str = Field(pattern="^(adopt|sync|mark|skip)$")
    ids: list[str] | None = None
    status: str = "done"
    resolution: str = ""
    clean_only: bool = True
    skip_noisy: bool = False
    label: str = ""
    chapter: str = ""
    start: float | None = None
    end: float | None = None
    all_scopes: bool = False
    lease: str = ""


def _detached_reason(session: Session) -> str:
    source = _review_source(session)
    kind = str(source.get("kind") or "")
    name = str(source.get("name") or "外部字幕")
    if kind == "import":
        return f"当前核对表来自导入的「{name}」，这次转写的质检队列只对应转写结果。"
    if kind == "draft":
        return f"当前核对表来自暂存草稿「{name}」，不与这次转写的质检队列对应。"
    return ""


def _is_detached(session: Session, media_path: str | None = None) -> bool:
    return qa_helpers.is_detached(session, media_path)


def _filter_qa_items(
    items: list[dict],
    start_s: float,
    end_s: float,
    *,
    owner_start_only: bool = False,
) -> list[dict]:
    return qa_helpers.filter_qa_items(
        items, start_s, end_s, owner_start_only=owner_start_only
    )


def _detached_payload(session: Session, media_path: str) -> dict:
    data = _parse(empty_audit_payload(Path(media_path).name))
    data["detached"] = True
    data["detached_reason"] = _detached_reason(session)
    data["review_source"] = _review_source(session)
    return data


def _media_path(request: Request, session: Session) -> str:
    if not session.media_id:
        raise ApiError("SESSION_NO_MEDIA", message="当前会话还没有绑定媒体，请先导入")
    try:
        return str(request.app.state.media.get(session.media_id).path)
    except Exception as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc


def _qa_label(payload: QaActionRequest) -> str:
    """历史列表里的可读说明：用户要能一眼看出这一步在质检面板做了什么。"""
    if payload.action == "delete_cue":
        return "质检：删除字幕"
    if payload.action == "restore":
        return "质检：恢复原句"
    if payload.action == "skip":
        return "质检：跳过这一条"
    if payload.action == "mark":
        if payload.status == "pending":
            return "质检：放回待核"
        resolution = {
            "kept": "保留",
            "confirmed": "确认删除",
            "not-speech": "不是台词",
            "filled": "补录",
            "restored": "恢复",
            "deleted": "删除",
            "skipped": "跳过",
            "handoff": "转入人耳交接",
        }.get(payload.resolution or "", "标记已核对")
        return f"质检：{resolution}"
    return "质检：更新"


@router.get("/api/qa")
def get_qa(
    request: Request,
    start: float | None = Query(default=None, ge=0.0),
    end: float | None = Query(default=None, gt=0.0),
    from_index: int | None = Query(default=None, ge=1),
    to_index: int | None = Query(default=None, ge=1),
    chapter: str = Query(default=""),
    all_scopes: bool = Query(default=False),
    mode: Literal["raw", "v2"] = Query(default="raw"),
    session: Session = Depends(get_session),
) -> dict:
    """读当前媒体的质检队列（从磁盘 payload 恢复，跨请求一致）。

    支持按 ``chapter`` / ``start`` / ``end`` / ``from_index`` / ``to_index``
    或会话 ``active_scope`` 过滤；传入 ``all_scopes=true`` 时返回整片全部质检项；
    传入 ``mode=v2`` 时在 ``scope`` 切片前应用 QA v2 同源过滤与去重。
    """
    if not session.media_id:
        return _parse(empty_audit_payload())
    path = _media_path(request, session)
    if _is_detached(session, path):
        return _detached_payload(session, path)
    with session.lock:
        payload_text = load_audit_payload(path, project_dir=session.project_dir or None) or session.qa_payload
        # 缓存到会话：之后任何一步字幕 / 译文 / 导出操作的工作区快照都要带上
        # 当时的质检状态，⌘Z 才能把「删除此句」和它的待核状态一起退回。
        session.set_qa_payload(payload_text)
        review_cues = list(session.review_cues)
    parsed = _parse(payload_text)
    if mode == "v2":
        before = list(parsed.get("items") or [])
        filtered = qa_v2.filter_actionable_qa_items(
            before,
            parsed.get("statuses") or {},
            review_cues,
            rescued_ranges=qa_helpers.rescued_ranges(request, session),
            handoff_ranges=qa_helpers.handoff_ranges(request, session),
            include_done=True,
        )
        parsed["items"] = filtered
        parsed["counts"] = _audit_counts(filtered)
        parsed["filter_mode"] = "v2"
        parsed["filtered_out_count"] = len(before) - len(filtered)
    scope = resolve_scope(
        session,
        request=request,
        chapter=chapter or None,
        from_time=start,
        to_time=end,
        from_index=from_index,
        to_index=to_index,
        all_scopes=all_scopes,
    )
    if scope is not None:
        all_items = list(parsed.get("items") or [])
        all_counts = dict(parsed.get("counts") or _audit_counts(all_items))
        scoped_items = _filter_qa_items(
            all_items,
            scope["start"],
            scope["end"],
            owner_start_only=(scope.get("kind") == "chapter"),
        )
        parsed["items"] = scoped_items
        parsed["counts"] = _audit_counts(scoped_items)
        parsed["total_all"] = len(all_items)
        parsed["counts_all"] = all_counts
        parsed["scope"] = scope
    return parsed


@router.post("/api/qa/action")
def post_qa_action(
    payload: QaActionRequest,
    request: Request,
    session: Session = Depends(get_session),
) -> dict:
    path = _media_path(request, session)
    if _is_detached(session, path):
        raise HTTPException(
            status_code=409,
            detail=_detached_reason(session) or "当前字幕不是转写结果，质检队列不可用",
        )
    with session.lock:
        payload_text = load_audit_payload(path, project_dir=session.project_dir or None) or session.qa_payload
        # 基线必须包含动作之前的队列；否则第一次质检动作会把「空队列」当成
        # 起始状态，撤销时把 .qa.json 写空。
        session.set_qa_payload(payload_text)

        # 质检动作会先改状态再 record；先固定「起始状态」，第一次质检动作才能撤销。
        if payload.action != "focus":
            session.ensure_baseline()
        cmd = payload.model_dump(exclude_none=True)
        res = qa.apply_action(
            cmd,
            session.review_cues,
            path,
            payload_text,
            project_dir=session.project_dir or None,
        )
        session.set_qa_payload(res.qa_payload or payload_text)

        # 质检动作只有 mark / skip / delete_cue / restore 会改变工作区；focus 只定位。
        if res.ok and payload.action != "focus":
            label = _qa_label(payload)
            if res.cues_changed:
                # 先只换字幕，不压历史；下面统一记一步，把字幕与质检状态放在同一条快照。
                session.replace_review(res.cues, label=label, record=False)
            session.record(label)
            session.bump("qa")
            focus_time = None
            if isinstance(res.focus, dict) and res.focus.get("start") is not None:
                try:
                    focus_time = float(res.focus["start"])
                except (TypeError, ValueError):
                    focus_time = None
            note_actor_activity(request, session, label, focus_time=focus_time)

        return {
            "ok": res.ok,
            "message": res.message,
            "warning": res.warning,
            "cues_changed": res.cues_changed,
            "force_table_sync": res.force_table_sync,
            "focus": res.focus,
            "cues": [{"start": c.start, "end": c.end, "text": c.text} for c in session.review_cues],
            "can_undo": session.can_undo,
            "can_redo": session.can_redo,
            "undo_label": session.undo_label(),
            "redo_label": session.redo_label(),
            "review_source": dict(session.review_source),
            "qa": _parse(res.qa_payload or payload_text),
        }


@router.post("/api/qa/batch")
def post_qa_batch(
    payload: QaBatchRequest,
    request: Request,
    session: Session = Depends(get_session),
) -> dict:
    """批量质检动作（单步历史、敏感模式零正文友好）：支持 adopt / sync / mark / skip 及章节作用域隔离。"""
    chapter_window, lease_id = enforce_chapter_write_guard(
        session, request, chapter=payload.chapter, lease=payload.lease
    )
    if lease_id:
        if payload.action == "adopt":
            raise ApiError(
                "PARALLEL_MODE_LOCKED",
                message="并行分章模式禁止调用 qa adopt（会改变全片条数）；请用 cues-patch --chapter <章名> --lease <lease> 插入补漏字幕",
            )
        if payload.action in {"mark", "skip"} and not payload.ids:
            raise HTTPException(
                status_code=422,
                detail="并行分章模式执行 mark/skip 必须显式指定非空 --ids，防止误标整章待核 QA",
            )
        if payload.all_scopes:
            raise HTTPException(
                status_code=422,
                detail="并行分章模式禁止传入 all_scopes=true 跨章操作全片 QA",
            )
        assert chapter_window is not None
        win_s = float(chapter_window["start"])
        win_e = float(chapter_window["end"])
        if payload.start is not None and float(payload.start) < win_s - 1e-3:
            raise HTTPException(
                status_code=422,
                detail=f"start={payload.start} 超出租约章节「{chapter_window['label']}」范围 [{win_s:.3f}, {win_e:.3f})s",
            )
        if payload.end is not None and float(payload.end) > win_e + 1e-3:
            raise HTTPException(
                status_code=422,
                detail=f"end={payload.end} 超出租约章节「{chapter_window['label']}」范围 [{win_s:.3f}, {win_e:.3f})s",
            )
        scope_s = max(float(payload.start), win_s) if payload.start is not None else win_s
        scope_e = min(float(payload.end), win_e) if payload.end is not None else win_e
        if scope_e <= scope_s:
            raise HTTPException(status_code=422, detail=f"无效的时间区间：{scope_s:.3f} → {scope_e:.3f}")
        scope: dict | None = {
            **chapter_window,
            "start": scope_s,
            "end": scope_e,
        }
    else:
        scope = resolve_scope(
            session,
            request=request,
            chapter=payload.chapter or None,
            from_time=payload.start,
            to_time=payload.end,
            all_scopes=payload.all_scopes,
        )

    path = _media_path(request, session)
    if _is_detached(session, path):
        raise HTTPException(
            status_code=409,
            detail=_detached_reason(session) or "当前字幕不是转写结果，质检队列不可用",
        )

    write_ctx = allow_chapter_lease_write(session, lease_id) if lease_id else nullcontext()
    with write_ctx, session.lock:
        payload_text = load_audit_payload(path, project_dir=session.project_dir or None) or session.qa_payload
        if lease_id and payload.ids:
            parsed_before = _parse(payload_text)
            by_id = {
                str(it.get("id") or ""): it
                for it in (parsed_before.get("items") or [])
                if isinstance(it, dict) and it.get("id")
            }
            win_s = float(chapter_window["start"])  # type: ignore[index]
            win_e = float(chapter_window["end"])  # type: ignore[index]
            foreign_ids: list[str] = []
            for raw_id in payload.ids:
                item = by_id.get(str(raw_id))
                if item is None:
                    continue
                it_s = float(item.get("start", 0.0) or 0.0)
                if not (win_s <= it_s < win_e):
                    foreign_ids.append(str(raw_id))
            if foreign_ids:
                raise HTTPException(
                    status_code=422,
                    detail=(
                        f"以下 QA 条目不属于当前租约章节「{chapter_window['label']}」"  # type: ignore[index]
                        f"[{win_s:.3f}, {win_e:.3f})s：{', '.join(foreign_ids)}"
                    ),
                )

        session.set_qa_payload(payload_text)
        session.ensure_baseline()

        is_chapter_owner = bool(
            lease_id or (scope is not None and scope.get("kind") == "chapter")
        )
        res, stats = qa.batch_adopt_or_mark(
            action=payload.action,
            review_cues=session.review_cues,
            media_file=path,
            qa_payload=payload_text,
            ids=payload.ids,
            status=payload.status,
            resolution=payload.resolution,
            clean_only=bool(payload.clean_only),
            skip_noisy=bool(payload.skip_noisy),
            start_s=(scope["start"] if scope is not None else None),
            end_s=(scope["end"] if scope is not None else None),
            project_dir=session.project_dir or None,
            owner_start_only=is_chapter_owner,
        )
        session.set_qa_payload(res.qa_payload or payload_text)

        if res.ok and stats.get("updated", 0) > 0:
            default_label = {
                "adopt": f"质检批量采纳补漏（+{stats.get('adopted', 0)} 条）",
                "sync": f"质检状态同步（{stats.get('updated', 0)} 项）",
                "skip": f"质检批量跳过（{stats.get('updated', 0)} 项）",
                "mark": f"质检批量标记（{stats.get('updated', 0)} 项）",
            }.get(payload.action, "质检批量更新")
            raw_label = (payload.label or default_label).strip()
            if lease_id and chapter_window is not None:
                prefix = f"[{chapter_window['label']}] "
                label = (raw_label if raw_label.startswith(prefix) else prefix + raw_label)[:120]
            else:
                label = raw_label[:120]
            if res.cues_changed:
                session.replace_review(
                    res.cues,
                    label=label,
                    record=False,
                    keep_translations=True,
                )
            session.record(label)
            session.bump("qa")
            note_actor_activity(request, session, label)

        qa_parsed = _parse(res.qa_payload or payload_text)
        all_counts = qa_parsed.get("counts") or {}
        if scope is not None:
            scoped_items = _filter_qa_items(
                list(qa_parsed.get("items") or []),
                scope["start"],
                scope["end"],
                owner_start_only=is_chapter_owner,
            )
            counts_out = _audit_counts(scoped_items)
        else:
            counts_out = all_counts
        is_sensitive = getattr(session, "mode", "standard") == "sensitive"
        out = {
            "ok": res.ok,
            "action": payload.action,
            "message": res.message,
            "cues_changed": res.cues_changed,
            "cue_count": len(session.review_cues),
            "updated": stats.get("updated", 0),
            "adopted": stats.get("adopted", 0),
            "skipped_noisy": stats.get("skipped_noisy", 0),
            "skipped_overlap": stats.get("skipped_overlap", 0),
            "ids": stats.get("ids", []),
            "counts": counts_out,
            "scope": scope,
            "redacted": is_sensitive,
            "can_undo": session.can_undo,
            "can_redo": session.can_redo,
            "undo_label": session.undo_label(),
            "redo_label": session.redo_label(),
        }
        if scope is not None:
            out["counts_all"] = all_counts
        return out


class TimelineAlignRequest(BaseModel):
    preset: Literal["standard", "dlsite"] = "dlsite"
    chapter: str = ""
    start: float | None = None
    end: float | None = None
    all_scopes: bool = False
    lease: str = ""
    label: str = ""


def _session_fps(request: Request, session: Session) -> float:
    return qa_helpers.session_fps(request, session)


def _active_translation_track(session: Session):
    return qa_helpers.active_translation_track(session)


def _load_session_glossary(request: Request, session: Session):
    return qa_helpers.load_session_glossary(request, session)


def _evaluate_session_timeline(
    request: Request,
    session: Session,
    *,
    preset: str,
    scope: dict | None,
) -> tuple[list[dict], float]:
    return qa_helpers.evaluate_session_timeline(
        request, session, preset=preset, scope=scope
    )


_TIMELINE_SAFE_KEYS = (
    "id",
    "kind",
    "severity",
    "start",
    "end",
    "cue_index",
    "indices",
    "track",
    "fix",
    "dismissible",
)


def _redact_timeline_issue(issue: dict) -> dict:
    return {k: issue[k] for k in _TIMELINE_SAFE_KEYS if k in issue}


@router.get("/api/qa/timeline")
def get_qa_timeline(
    request: Request,
    preset: Literal["standard", "dlsite"] = Query(default="dlsite"),
    kind: str = Query(default=""),
    limit: int = Query(default=0, ge=0),
    start: float | None = Query(default=None, ge=0.0),
    end: float | None = Query(default=None, gt=0.0),
    chapter: str = Query(default=""),
    all_scopes: bool = Query(default=False),
    session: Session = Depends(get_session),
) -> dict:
    """时间轴物理可读性与专名/漏翻/单行过长自检（与前端 timelineQa.ts 100% 同口径）。"""
    _ = preset
    effective_preset = "dlsite"
    scope = resolve_scope(
        session,
        request=request,
        chapter=chapter or None,
        from_time=start,
        to_time=end,
        all_scopes=all_scopes,
    )
    scoped_issues, fps = _evaluate_session_timeline(
        request,
        session,
        preset=effective_preset,
        scope=scope,
    )
    summary = timeline_qa.summarize_timeline_qa(scoped_issues)

    wanted_kinds = {tok.strip().lower() for tok in str(kind or "").split(",") if tok.strip()}
    filtered = (
        [it for it in scoped_issues if str(it.get("kind") or "").lower() in wanted_kinds]
        if wanted_kinds
        else list(scoped_issues)
    )
    if limit > 0:
        filtered = filtered[:limit]

    is_sensitive = getattr(session, "mode", "standard") == "sensitive"
    items_out = [_redact_timeline_issue(it) for it in filtered] if is_sensitive else filtered
    return {
        "preset": effective_preset,
        "fps": fps,
        "total": summary["total"],
        "shown": len(items_out),
        "counts": summary["counts"],
        "summary": {
            "total": summary["total"],
            "errors": summary["errors"],
            "warnings": summary["warnings"],
        },
        "issues": items_out,
        "scope": scope,
        "mode": getattr(session, "mode", "standard"),
        "redacted": is_sensitive,
    }


@router.post("/api/qa/timeline/align")
def post_qa_timeline_align(
    payload: TimelineAlignRequest,
    request: Request,
    session: Session = Depends(get_session),
) -> dict:
    """一键 0ms 贴齐作用域内可自动收拢的时间轴重叠与极短间隙（一步 ⌘Z 撤销）。"""
    fps = _session_fps(request, session)
    label = ""
    with session.lock:
        scope = resolve_scope(
            session,
            request=request,
            chapter=payload.chapter or None,
            from_time=payload.start,
            to_time=payload.end,
            all_scopes=payload.all_scopes,
        )
        cues = list(session.review_cues)
        plan = timeline_qa.plan_align_fixes(
            cues,
            fps=fps,
            scope_start=(scope["start"] if scope is not None else None),
            scope_end=(scope["end"] if scope is not None else None),
            owner_start_only=(scope is not None and str(scope.get("kind") or "") == "chapter"),
        )
        changes = plan["changes"]
        if changes:
            by_idx = {ch["index"]: ch for ch in changes}
            fresh = [
                dataclasses.replace(cue, start=by_idx[i]["start"], end=by_idx[i]["end"])
                if i in by_idx
                else cue
                for i, cue in enumerate(cues)
            ]
            fixed_total = plan["fixed_overlaps"] + plan["fixed_gaps"]
            label = (payload.label or f"时间轴一键对齐（{fixed_total} 处）").strip()[:120]
            session.replace_review(fresh, label=label)
    if label:
        note_actor_activity(request, session, label)

    effective_preset = "dlsite"
    remaining_issues, _ = _evaluate_session_timeline(
        request,
        session,
        preset=effective_preset,
        scope=scope,
    )
    remaining_summary = timeline_qa.summarize_timeline_qa(remaining_issues)
    is_sensitive = getattr(session, "mode", "standard") == "sensitive"
    return {
        "ok": True,
        "changed": len(changes),
        "fixed_overlaps": plan["fixed_overlaps"],
        "fixed_gaps": plan["fixed_gaps"],
        "skipped": plan["skipped"],
        "cue_count": len(session.review_cues),
        "counts": remaining_summary["counts"],
        "summary": {
            "total": remaining_summary["total"],
            "errors": remaining_summary["errors"],
            "warnings": remaining_summary["warnings"],
        },
        "preset": effective_preset,
        "fps": fps,
        "scope": scope,
        "can_undo": session.can_undo,
        "undo_label": session.undo_label(),
        "mode": getattr(session, "mode", "standard"),
        "redacted": is_sensitive,
    }


# ---------------------------------------------------------------------------
# 双层乱码哨兵（GET /api/qa/garble + POST /api/qa/garble/dismiss）
# ---------------------------------------------------------------------------

_GARBLE_SAFE_KEYS = (
    "id",
    "cue_id",
    "cue_index",
    "next_cue_index",
    "start",
    "end",
    "severity",
    "kind",
)


class GarbleDismissRequest(BaseModel):
    cue_ids: list[str] = Field(default_factory=list)
    cue_indices: list[int] = Field(default_factory=list)
    reset: bool = False


def _rescued_ranges(request: Request, session: Session) -> list[tuple[float, float]]:
    return qa_helpers.rescued_ranges(request, session)


def _handoff_ranges(request: Request, session: Session) -> list[tuple[float, float]]:
    return qa_helpers.handoff_ranges(request, session)


def _redact_garble_item(item: dict) -> dict:
    return {k: item[k] for k in _GARBLE_SAFE_KEYS if k in item}


@router.get("/api/qa/garble")
def get_qa_garble(
    request: Request,
    start: float | None = Query(default=None, ge=0.0),
    end: float | None = Query(default=None, gt=0.0),
    from_index: int | None = Query(default=None, ge=1),
    to_index: int | None = Query(default=None, ge=1),
    chapter: str = Query(default=""),
    all_scopes: bool = Query(default=False),
    session: Session = Depends(get_session),
) -> dict:
    """双层乱码哨兵扫描：支持作用域锁、稳定 cue.id 豁免与敏感模式零正文脱敏。"""
    scope = resolve_scope(
        session,
        request=request,
        chapter=chapter or None,
        from_time=start,
        to_time=end,
        from_index=from_index,
        to_index=to_index,
        all_scopes=all_scopes,
        use_active_scope=True,
    )
    scoped_cues, index_map, scoped_alt_cues = qa_helpers.slice_cues_for_scope(session, scope)

    g_state = garble_state(request, session)
    result = garble_qa.scan_garble_cues(
        scoped_cues,
        scoped_alt_cues,
        edited_ids=g_state["edited_ids"],
        rescued_ranges=_rescued_ranges(request, session),
        handoff_ranges=_handoff_ranges(request, session),
        dismissed_ids=g_state["dismissed_ids"],
        index_map=index_map,
    )
    is_sensitive = getattr(session, "mode", "standard") == "sensitive"
    if is_sensitive:
        result["errors"] = [_redact_garble_item(it) for it in result["errors"]]
        result["warnings"] = [_redact_garble_item(it) for it in result["warnings"]]
    result["scope"] = scope
    result["mode"] = getattr(session, "mode", "standard")
    result["sensitive"] = is_sensitive
    result["redacted"] = is_sensitive
    return result


@router.post("/api/qa/garble/dismiss")
def post_qa_garble_dismiss(
    payload: GarbleDismissRequest,
    request: Request,
    session: Session = Depends(get_session),
) -> dict:
    """按稳定 cue.id 或 1-based 全局条号放行乱码告警（支持 reset 清空）。"""
    with session.lock:
        g_state = garble_state(request, session)
        dismissed: set[str] = g_state["dismissed_ids"]
        before = set(dismissed)
        if payload.reset:
            dismissed.clear()
        for cid in payload.cue_ids or []:
            if cid:
                dismissed.add(str(cid))
        cues = list(session.review_cues)
        for raw_idx in payload.cue_indices or []:
            idx = int(raw_idx) - 1
            if 0 <= idx < len(cues) and cues[idx].id:
                dismissed.add(str(cues[idx].id))
        if dismissed != before:
            session.bump("qa")
        dismissed_count = len(dismissed)
    return {
        "ok": True,
        "dismissed_count": dismissed_count,
        "reset": bool(payload.reset),
    }
