"""疑难句标记与协同工作流路由（v2，2026-12-20）。

注意路由顺序：静态路径（``export-clips`` / ``apply`` / ``accept-reviewed``）
必须定义在 ``PATCH /api/cues/uncertain/{cue_id}`` 之前；且本 router 必须在
``server/app.py`` 中早于 ``cues_router`` 挂载，防止 ``/api/cues/{index}`` 抢占。
"""

from __future__ import annotations

from pathlib import Path
from typing import Literal

from fastapi import APIRouter, Depends, HTTPException, Query, Request
from pydantic import BaseModel, ConfigDict, Field

from core import qa_v2
from core.audit import load_audit_payload
from core.review_flags import _UNSET
from core.sensitive import MODE_SENSITIVE

from . import qa_helpers, uncertain_ops
from .deps import get_session, note_actor_activity
from .payloads import _info_or_400, _parse, _snapshot, mark_garble_edited
from .security import require_token
from .sessions import Session

router = APIRouter(tags=["uncertain"], dependencies=[Depends(require_token)])


class UncertainRequest(BaseModel):
    """切换某一句的疑难标记。``on`` 省略 = 切换；``cue_id`` 优先于 ``index``。"""

    index: int = -1
    cue_id: str = ""
    on: bool | None = None
    note: str | None = None
    status: str | None = None
    label: str = ""


class UncertainSetRequest(BaseModel):
    """整组替换（例如「清除筛选里的全部标记」）。"""

    cue_ids: list[str] = Field(default_factory=list)
    label: str = ""


class UncertainPatchRequest(BaseModel):
    """局部更新疑难句备注或状态。"""

    note: str | None = None
    status: Literal["open", "reviewed", "needs_human"] | None = None
    agent_note: str | None = None
    label: str = ""


class UncertainBatchRequest(BaseModel):
    """批量标记 / 取消标记 / 统一备注疑难句（整批占 1 步撤销历史）。"""

    cue_ids: list[str] = Field(min_length=1, max_length=500)
    on: bool = True
    note: str | None = None
    status: Literal["open", "reviewed", "needs_human"] | None = None
    label: str = ""


class UncertainExportClipsRequest(BaseModel):
    """批量聚窗切出疑难句归一化单/双声道音频（默认 MP3，支持 WAV 与按需纯人声）。"""

    out_dir: str = ""
    status: str = "open"
    channels: Literal["auto", "lr", "mono", "side"] = "auto"
    format: Literal["mp3", "wav"] = "mp3"
    pad: float = Field(default=0.5, ge=0.0, le=5.0)
    merge_gap: float = Field(default=2.0, ge=0.0, le=10.0)
    max_window: float = Field(default=15.0, ge=1.0, le=60.0)
    vocals: bool = False


class ExportWindowsRequest(BaseModel):
    """按连续时间窗分批导出归一化单/双声道音频（默认 MP3，支持 WAV 与按需纯人声）与当窗字幕。"""

    out_dir: str = ""
    from_time: float = Field(default=0.0, ge=0.0, allow_inf_nan=False)
    to_time: float | None = Field(default=None, ge=0.0, allow_inf_nan=False)
    window: float = Field(default=25.0, ge=5.0, le=60.0)
    overlap: float = Field(default=0.5, ge=0.0, le=5.0)
    count: int = Field(default=3, ge=1, le=10)
    channels: Literal["auto", "lr", "mono", "side"] = "auto"
    format: Literal["mp3", "wav"] = "mp3"
    with_b: bool = True
    lang: str = ""
    vocals: bool = False


class UncertainSplitSegment(BaseModel):
    """原地拆句后的单段（禁止未知字段）。"""

    model_config = ConfigDict(extra="forbid")

    start: float = Field(ge=0.0, allow_inf_nan=False)
    end: float = Field(ge=0.0, allow_inf_nan=False)
    ja_after: str
    zh_after: str | None = None
    status: Literal["open", "reviewed", "needs_human"] | None = None
    agent_note: str | None = None


class UncertainApplyItem(BaseModel):
    """原子批改中的单条修订（禁止未知字段，防止 text/translation 被静默丢弃）。"""

    model_config = ConfigDict(extra="forbid")

    cue_id: str | None = None
    i: int | None = Field(default=None, ge=1)
    ja_after: str | None = None
    zh_after: str | None = None
    start: float | None = Field(default=None, ge=0.0, allow_inf_nan=False)
    end: float | None = Field(default=None, ge=0.0, allow_inf_nan=False)
    status: Literal["open", "reviewed", "needs_human"] = "reviewed"
    agent_note: str = ""
    splits: list[UncertainSplitSegment] | None = None


class UncertainApplyRequest(BaseModel):
    """全校验原子批改疑难句请求体。"""

    model_config = ConfigDict(extra="forbid")

    items: list[UncertainApplyItem] = Field(default_factory=list)
    lang: str = "zh-Hans"
    label: str = ""
    project_id: str | None = None


def _index_for_cue_id(session: Session, cue_id: str) -> int:
    if not cue_id:
        return -1
    for index, cue in enumerate(session.review_cues):
        if cue.id == cue_id:
            return index
    return -1


@router.get("/api/cues/uncertain")
def list_uncertain(
    request: Request,
    status: str = Query(default="all"),
    with_context: int = Query(default=0, ge=0, le=10),
    include_rules: bool = Query(default=False),
    chapter: str = Query(default=""),
    from_i: int | None = Query(default=None, alias="from", ge=1),
    to_i: int | None = Query(default=None, alias="to", ge=1),
    session: Session = Depends(get_session),
) -> dict:
    """疑难句富列表（向后兼容 ``uncertain`` + ``count``，敏感模式自动硬脱敏）。"""
    media_path = ""
    bound = str(getattr(session, "media_id", "") or "")
    if bound:
        try:
            media_path = str(_info_or_400(request, bound).path)
        except HTTPException:
            media_path = ""
    from .collection_context import resolve_effective_style_profile, resolve_project_collection_id
    return uncertain_ops.enrich_uncertain_list(
        session,
        status=status,
        with_context=with_context,
        include_rules=include_rules,
        chapter=chapter,
        from_i=from_i,
        to_i=to_i,
        output_dir=request.app.state.config.output_dir,
        media_path=media_path,
        collection_id=resolve_project_collection_id(request, session),
        style_profile=resolve_effective_style_profile(request, session, "auto", empty_means_off=False),
    )


@router.post("/api/cues/uncertain")
def toggle_uncertain(
    payload: UncertainRequest,
    request: Request,
    session: Session = Depends(get_session),
) -> dict:
    """标记 / 取消标记一条字幕的「待回听」状态。"""
    index = payload.index
    if payload.cue_id:
        index = _index_for_cue_id(session, payload.cue_id)
    if not 0 <= index < len(session.review_cues):
        raise HTTPException(status_code=404, detail="这句字幕不在当前表里")
    flags = uncertain_ops.toggle_uncertain(
        session,
        index,
        on=payload.on,
        label=payload.label,
        note=payload.note,
        status=payload.status,
    )
    if flags is None:
        raise HTTPException(status_code=404, detail="这句字幕不在当前表里")
    cue = session.review_cues[index]
    flagged = any(item.get("id") == cue.id for item in flags)
    note_actor_activity(
        request,
        session,
        ("标记疑难句" if flagged else "取消疑难标记") + f"：第 {index + 1} 句",
        focus_index=index,
        focus_time=cue.start,
    )
    return {**_snapshot(session), "flagged": flagged, "index": index}


@router.put("/api/cues/uncertain")
def set_uncertain(
    payload: UncertainSetRequest,
    request: Request,
    session: Session = Depends(get_session),
) -> dict:
    """按 id 列表整组替换疑难标记（一次历史）。"""
    label = (payload.label or "").strip()[:120] or "更新疑难句标记"
    flags = uncertain_ops.set_uncertain(session, payload.cue_ids, label=label)
    note_actor_activity(request, session, label)
    return {**_snapshot(session), "count": len(flags)}


@router.post("/api/cues/uncertain/export-clips")
def export_uncertain_clips(
    payload: UncertainExportClipsRequest,
    request: Request,
    session: Session = Depends(get_session),
) -> dict:
    """聚窗批量切出疑难句的归一化 L/R WAV（敏感模式 403）。"""
    bound = str(getattr(session, "media_id", "") or "")
    if not bound:
        raise HTTPException(status_code=409, detail="还没有导入媒体，无法导出音频片段")
    info = _info_or_400(request, bound)
    if not Path(str(info.path)).is_file():
        raise HTTPException(status_code=404, detail=f"媒体文件已经不在了：{info.path}")
    out_dir = str(payload.out_dir or "").strip() or str(
        Path(request.app.state.config.output_dir) / "clips"
    )
    return uncertain_ops.export_uncertain_clips(
        session,
        info.path,
        info.duration,
        out_dir=out_dir,
        status=payload.status,
        channels=payload.channels,
        pad=payload.pad,
        merge_gap=payload.merge_gap,
        max_window=payload.max_window,
        audio_format=payload.format,
        vocals=payload.vocals,
    )


@router.post("/api/cues/export-windows")
def export_audio_windows(
    payload: ExportWindowsRequest,
    request: Request,
    session: Session = Depends(get_session),
) -> dict:
    """按连续时间窗分批导出归一化单/双声道 WAV 与当窗字幕（敏感模式 403）。"""
    bound = str(getattr(session, "media_id", "") or "")
    if not bound:
        raise HTTPException(status_code=409, detail="还没有导入媒体，无法导出音频片段")
    info = _info_or_400(request, bound)
    if not Path(str(info.path)).is_file():
        raise HTTPException(status_code=404, detail=f"媒体文件已经不在了：{info.path}")
    out_dir = str(payload.out_dir or "").strip() or str(
        Path(request.app.state.config.output_dir) / "clips"
    )
    actionable_qa: list[dict] = []
    if getattr(session, "mode", "standard") != MODE_SENSITIVE:
        try:
            mpath_str = str(info.path)
            if not qa_helpers.is_detached(session, mpath_str):
                with session.lock:
                    raw_qa = (
                        load_audit_payload(
                            mpath_str, project_dir=session.project_dir or None
                        )
                        or session.qa_payload
                    )
                    review_cues = list(session.review_cues)
                parsed_qa = _parse(raw_qa)
                actionable_qa = qa_v2.filter_actionable_qa_items(
                    parsed_qa.get("items") or [],
                    parsed_qa.get("statuses") or {},
                    review_cues,
                    rescued_ranges=qa_helpers.rescued_ranges(request, session),
                    handoff_ranges=qa_helpers.handoff_ranges(request, session),
                    include_done=False,
                )
        except Exception:  # noqa: BLE001 - QA 附带查询绝不阻断切窗
            actionable_qa = []
    return uncertain_ops.export_audio_windows(
        session,
        info.path,
        info.duration,
        out_dir=out_dir,
        from_time=payload.from_time,
        to_time=payload.to_time,
        window=payload.window,
        overlap=payload.overlap,
        count=payload.count,
        channels=payload.channels,
        with_b=payload.with_b,
        lang=payload.lang,
        audio_format=payload.format,
        vocals=payload.vocals,
        pending_qa_items=actionable_qa,
    )


@router.post("/api/cues/uncertain/apply")
def apply_uncertain(
    payload: UncertainApplyRequest,
    request: Request,
    compact: bool = Query(default=False),
    session: Session = Depends(get_session),
) -> dict:
    """全校验原子批改疑难句（原文 + 译文 + 时间轴 + diff + 状态翻绿/红）。"""
    req_pid = str(payload.project_id or "").strip()
    sess_pid = str(getattr(session, "project_id", "") or getattr(session, "id", "") or "").strip()
    if req_pid and sess_pid and req_pid != sess_pid:
        raise HTTPException(
            status_code=409,
            detail=f"工程不匹配：请求针对 {req_pid}，当前路由到 {sess_pid}，已拦截防串写（请传 --project {req_pid}）",
        )
    raw_items = [item.model_dump(exclude_unset=True) for item in payload.items]
    res = uncertain_ops.apply_uncertain_batch(
        session,
        raw_items,
        lang=payload.lang,
        label=payload.label,
    )
    if res["edited_cue_ids"]:
        mark_garble_edited(request, session, res["edited_cue_ids"])
    note_actor_activity(
        request,
        session,
        (payload.label or "").strip()[:120] or f"Agent 复核疑难句：{res['applied']} 条",
    )
    if compact:
        return {
            "applied": res["applied"],
            "edited_cue_ids": res["edited_cue_ids"],
            "by_status": res["by_status"],
            "items": res["applied_summary"],
            "can_undo": session.can_undo,
            "undo_label": session.undo_label(),
        }
    return {**_snapshot(session), **res}


@router.post("/api/cues/uncertain/accept-reviewed")
def accept_reviewed(
    request: Request,
    session: Session = Depends(get_session),
) -> dict:
    """一键验收所有已复核（绿旗）疑难句。"""
    res = uncertain_ops.accept_reviewed_flags(session)
    if res["removed"] > 0:
        note_actor_activity(request, session, f"验收已复核疑难句：{res['removed']} 条")
    return {**_snapshot(session), **res}


@router.post("/api/cues/uncertain/batch")
def batch_uncertain(
    payload: UncertainBatchRequest,
    request: Request,
    session: Session = Depends(get_session),
) -> dict:
    """批量标记、取消标记或更新疑难句备注（整批占 1 步撤销历史）。"""
    fields = payload.model_fields_set
    res = uncertain_ops.batch_update_uncertain(
        session,
        payload.cue_ids,
        on=payload.on,
        note=payload.note if "note" in fields else _UNSET,
        status=payload.status if "status" in fields else _UNSET,
        label=payload.label,
    )
    default_msg = (
        f"批量标记 {res['updated']} 句为疑难句"
        if payload.on
        else f"批量取消 {res['updated']} 句疑难标记"
    )
    note_actor_activity(
        request,
        session,
        (payload.label or "").strip()[:120] or default_msg,
    )
    return {**_snapshot(session), **res}


@router.patch("/api/cues/uncertain/{cue_id}")
def patch_uncertain(
    cue_id: str,
    payload: UncertainPatchRequest,
    request: Request,
    session: Session = Depends(get_session),
) -> dict:
    """局部更新疑难句备注或状态。"""
    fields = payload.model_fields_set
    flags = uncertain_ops.patch_uncertain_flag(
        session,
        cue_id,
        note=payload.note if "note" in fields else _UNSET,
        status=payload.status if "status" in fields else _UNSET,
        agent_note=payload.agent_note if "agent_note" in fields else _UNSET,
        label=payload.label,
    )
    note_actor_activity(request, session, (payload.label or "").strip()[:120] or "更新疑难句备注")
    return {**_snapshot(session), "uncertain": flags}
