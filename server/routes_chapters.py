"""章节 / 时刻点标记接口：读取、整表保存（一步历史 + 落盘）。

标记属于**工作区状态**：和字幕共用 `Session.history` 那条 50 步时间线，
所以新建 / 改名 / 改时间 / 删除都能被 ⌘Z 退掉；同时按媒体身份写边车文件，
切片与重启都不丢（详见 `core/chapters.py`）。

为什么是「整表保存」而不是 POST/PATCH/DELETE 三个动作：界面上的四种操作都只是
「新列表」的不同来源，整表 + 一个 label 恰好等于一次 ⌘Z；拆成三个接口会让
「改名 + 微调时间」变成两步历史。
"""

from __future__ import annotations

import json
import logging
import uuid
from typing import Any

from fastapi import APIRouter, Depends, HTTPException, Request
from pydantic import BaseModel, Field

from core import chapters as chapter_store
from core import handoff as handoff_store
from core import qa_v2
from core import settings as settings_store
from core.audit import load_audit_payload
from core.dual_scope import format_clock

from . import qa_helpers
from .deps import get_session, note_actor_activity, settings_path
from .payloads import _output_dir
from .security import require_token
from .sessions import Session

router = APIRouter(tags=["chapters"], dependencies=[Depends(require_token)])
log = logging.getLogger("kikusub.server")


class ChapterMarkPayload(BaseModel):
    id: str = Field(default="", max_length=64)
    start: float = Field(default=0.0, ge=0.0)
    # None = 时刻点（结束时间由下一个标记或片尾决定）
    end: float | None = Field(default=None, ge=0.0)
    title: str = Field(default="", max_length=chapter_store.MAX_TITLE)


class ChaptersRequest(BaseModel):
    # 上限在 core 里也有一份（MAX_MARKS），这里只是把明显超量的请求挡在解析层
    marks: list[ChapterMarkPayload] = Field(default_factory=list, max_length=chapter_store.MAX_MARKS)
    label: str = Field(default="", max_length=120)
    auto_renumber: bool = False


class AddChapterRequest(BaseModel):
    start: float = Field(..., ge=0.0)
    end: float | None = Field(default=None, ge=0.0)
    title: str = Field(default="", max_length=chapter_store.MAX_TITLE)
    auto_renumber: bool | None = None


class SplitChapterRequest(BaseModel):
    target: str = Field(..., min_length=1, max_length=160)
    at: float = Field(..., ge=0.0)
    auto_renumber: bool | None = None


class RenumberChaptersRequest(BaseModel):
    only_auto: bool = True
    template: str | None = Field(default=None, max_length=64)


# ---- 响应体（G4 轨 B：让 `/api/chapters` 的返回结构进 OpenAPI，前端类型由生成器产出）
# 字段必须与 `_payload()` 逐字对应：多一个字段会被丢掉、少一个字段会补成 null，
# 两种情况都由 `tests/test_response_models.py` 的 round-trip 断言兜住。
# `coverage` / `uncovered_gaps` / `active_scope` 目前仍是动态字典（含逐语种译文覆盖），
# 先标成 `dict[str, Any]` 原样透传，等 D6 再逐块建模——这里不做半套类型。


class ChapterMarkOut(BaseModel):
    """一条标记 + 它在当前会话里的覆盖摘要。"""

    id: str
    start: float
    end: float | None = None
    title: str
    start_tc: str
    end_tc: str | None = None
    range_tc: str
    coverage: dict[str, Any]


class ChapterOut(BaseModel):
    """导出/播放器实际会看到的一段区间（`end` 一定存在）。"""

    start: float
    end: float
    title: str
    start_tc: str
    end_tc: str
    range_tc: str
    coverage: dict[str, Any]


class ChapterLeaseItem(BaseModel):
    lease_id: str
    chapter_id: str
    chapter_title: str
    start: float
    end: float
    owner: str = ""
    claimed_at: float
    last_seen_at: float
    ttl_s: float
    expires_at: float


class ChapterClaimRequest(BaseModel):
    chapter: str = Field(..., min_length=1, max_length=160)
    owner: str = Field(default="", max_length=80)


class ChapterReleaseRequest(BaseModel):
    lease_id: str = Field(default="", max_length=64)
    chapter: str = Field(default="", max_length=160)
    all: bool = False


class ChaptersPayloadResponse(BaseModel):
    marks: list[ChapterMarkOut]
    chapters: list[ChapterOut]
    # 兼容既有字段：标记总条数（区间章节 + 时刻点）
    count: int
    # 明确区分：区间章节数 / 独立时刻点数（互不充数）
    chapter_count: int
    point_count: int
    duration: float
    media_path: str | None = None
    out_of_order_numbers: bool
    uncovered_gaps: list[dict[str, Any]]
    active_scope: dict[str, Any] | None = None
    active_leases: list[ChapterLeaseItem] = Field(default_factory=list)


class ChaptersSaveResponse(ChaptersPayloadResponse):
    """整表保存比 GET 多出「这次改动是否挪了作用域 / 现在能不能撤销」。"""

    scope_refreshed: bool
    can_undo: bool
    can_redo: bool
    undo_label: str | None = None
    redo_label: str | None = None


def _chapter_settings(request: Request) -> tuple[str, bool]:
    cfg = settings_store.load_settings(settings_path(request))
    template = settings_store.normalize_chapter_template(cfg.get("chapter_name_template"))
    auto_renumber = bool(cfg.get("chapter_auto_renumber", True))
    return template, auto_renumber


def _chapter_template(request: Request) -> str:
    return _chapter_settings(request)[0]




def _duration(request: Request, session: Session) -> float:
    """当前媒体的总时长；取不到时 0（章节衔接会退到「起点 + 1s」兜底）。"""
    if not session.media_id:
        return 0.0
    try:
        info = request.app.state.media.get(session.media_id)
    except Exception:  # noqa: BLE001 - 媒体被删 / 未导入都只是没有片长
        return 0.0
    return float(getattr(info, "duration", 0.0) or 0.0)


def _coverage_for_window(
    session: Session,
    start: float,
    end: float,
    handoffs: list,
    qa_items: list[dict],
    qa_statuses: dict,
) -> dict:
    """计算单个章节时间窗在当前会话中的字幕、译文、人耳交接与质检覆盖摘要。"""
    s0 = float(start)
    s1 = float(end)
    cues = session.review_cues
    total = len(cues)
    hit_indices: list[int] = []
    for pos, cue in enumerate(cues, start=1):
        if s0 <= float(cue.start) < s1:
            hit_indices.append(pos)

    cue_from = hit_indices[0] if hit_indices else None
    cue_to = hit_indices[-1] if hit_indices else None
    cue_count = len(hit_indices)

    translations_meta: dict[str, dict[str, int]] = {}
    for lang, track in (session.translations or {}).items():
        if len(track.texts) != total:
            translations_meta[lang] = {"translated": 0, "missing": cue_count, "stale": 0}
            continue
        tr_cnt = 0
        miss_cnt = 0
        stale_cnt = 0
        for pos in hit_indices:
            idx0 = pos - 1
            tr = (track.texts[idx0] or "").strip()
            if not tr:
                miss_cnt += 1
            else:
                tr_cnt += 1
                base_t = track.base[idx0] if idx0 < len(track.base) else ""
                if base_t != cues[idx0].text:
                    stale_cnt += 1
        translations_meta[lang] = {
            "translated": tr_cnt,
            "missing": miss_cnt,
            "stale": stale_cnt,
        }

    if translations_meta:
        primary_lang = "zh-Hans" if "zh-Hans" in translations_meta else next(iter(translations_meta))
        primary_stats = translations_meta[primary_lang]
        translated_count = primary_stats["translated"]
        missing_count = primary_stats["missing"]
        stale_count = primary_stats["stale"]
    else:
        translated_count = 0
        missing_count = cue_count
        stale_count = 0

    handoff_pending = sum(
        1
        for item in handoffs
        if item.status == handoff_store.STATUS_PENDING
        and float(item.end) > s0
        and float(item.start) < s1
    )

    qa_pending = 0
    for item in qa_items:
        item_id = str(item.get("id") or "")
        st_rec = qa_statuses.get(item_id)
        st = str(st_rec.get("status") if isinstance(st_rec, dict) else (st_rec or item.get("status") or "pending"))
        if st != "pending":
            continue
        it_s = float(item.get("start") or 0.0)
        if s0 <= it_s < s1:
            qa_pending += 1

    return {
        "cue_from": cue_from,
        "cue_to": cue_to,
        "cue_count": cue_count,
        "translated_count": translated_count,
        "missing_count": missing_count,
        "stale_count": stale_count,
        "translations": translations_meta,
        "handoff_pending": handoff_pending,
        "qa_pending": qa_pending,
    }


def _payload(session: Session, request: Request) -> dict:
    duration = _duration(request, session)
    laid_out = chapter_store.layout_chapters(session.chapters, duration)
    out_dir = _output_dir(request)
    handoffs = (
        handoff_store.load_handoffs(out_dir, session.media_path, project_dir=session.project_dir or None)
        if session.media_path
        else []
    )
    qa_items: list[dict] = []
    qa_statuses: dict = {}
    if session.media_path and not qa_helpers.is_detached(session, session.media_path):
        raw_qa = session.qa_payload or load_audit_payload(
            session.media_path, project_dir=session.project_dir or None
        )
        try:
            parsed_qa = json.loads(raw_qa or "{}")
            if isinstance(parsed_qa, dict):
                qa_items = qa_v2.filter_actionable_qa_items(
                    [it for it in (parsed_qa.get("items") or []) if isinstance(it, dict)],
                    parsed_qa.get("statuses") or {},
                    session.review_cues,
                    rescued_ranges=qa_helpers.rescued_ranges(request, session),
                    handoff_ranges=qa_helpers.handoff_ranges(request, session),
                    include_done=False,
                )
        except ValueError:
            pass

    ordered_marks = list(session.chapters)
    marks_out: list[dict] = []
    for mark in ordered_marks:
        m_dict = mark.to_dict()
        if mark.end is not None:
            # 只有区间章节才有「区间覆盖率」；时刻点是零宽书签，不充数。
            m_dict["coverage"] = _coverage_for_window(
                session, mark.start, mark.end, handoffs, qa_items, qa_statuses
            )
        else:
            m_dict["coverage"] = {}
        marks_out.append(m_dict)

    chapters_out: list[dict] = []
    for chapter in laid_out:
        c_dict = chapter.to_dict()
        c_dict["coverage"] = _coverage_for_window(
            session, chapter.start, chapter.end, handoffs, qa_items, qa_statuses
        )
        chapters_out.append(c_dict)

    template = _chapter_template(request)
    out_of_order = chapter_store.has_out_of_order_auto_numbers(ordered_marks, template)
    uncovered_gaps = (
        chapter_store.find_uncovered_gaps(ordered_marks, duration)
        if duration > 0
        else []
    )

    return {
        "marks": marks_out,
        # 导出/播放器实际会看到的区间：前端用它显示「写入后是这几段」
        "chapters": chapters_out,
        "count": len(session.chapters),
        "chapter_count": sum(1 for mark in ordered_marks if mark.end is not None),
        "point_count": sum(1 for mark in ordered_marks if mark.end is None),
        "duration": duration,
        "media_path": session.media_path,
        "out_of_order_numbers": out_of_order,
        "uncovered_gaps": uncovered_gaps,
        "active_scope": session.get_active_scope(),
        "active_leases": session.chapter_leases.list_active(),
    }


@router.get("/api/chapters", response_model=ChaptersPayloadResponse)
def get_chapters(request: Request, session: Session = Depends(get_session)) -> dict:
    """当前媒体的全部标记。没有媒体时返回空表（不报错，界面据此显示空态）。"""
    if not session.media_path:
        return {
            "marks": [],
            "chapters": [],
            "count": 0,
            "chapter_count": 0,
            "point_count": 0,
            "duration": 0.0,
            "media_path": "",
            "out_of_order_numbers": False,
            "uncovered_gaps": [],
            "active_scope": session.get_active_scope(),
            "active_leases": session.chapter_leases.list_active(),
        }
    # 同一会话里可能刚被别的路径改过边车：内存是唯一真源，这里只补一次绑定。
    if not session.chapters_dir:
        session.sync_chapters(
            media_path=session.media_path,
            output_dir=_output_dir(request),
            duration=_duration(request, session),
        )
    return _payload(session, request)


@router.post("/api/chapters", response_model=ChaptersSaveResponse)
def save_chapters(
    payload: ChaptersRequest,
    request: Request,
    session: Session = Depends(get_session),
) -> dict:
    """整表替换标记：一步历史 + 原子落盘。label 由前端给（「新建章节…」等）。"""
    if not session.media_path:
        raise HTTPException(status_code=409, detail="还没有导入媒体：章节标记需要绑定一部影片")
    duration = _duration(request, session)
    if not session.chapters_dir:
        # 会话可能是旧进程 / 刚重启：先把落盘目录绑上，否则这次改动进不了边车
        session.sync_chapters(
            media_path=session.media_path,
            output_dir=_output_dir(request),
            restore=False,
            duration=duration,
        )
    label = payload.label or "编辑章节标记"
    template = _chapter_template(request) if payload.auto_renumber else ""
    with session.lock:
        prev_scope = session.get_active_scope()
        incoming = [chapter_store.ChapterMark.from_mapping(mark.model_dump()) for mark in payload.marks]
        if payload.auto_renumber:
            incoming = chapter_store.renumber_marks_by_time(incoming, template, only_auto=True)
        session.set_chapters(
            incoming,
            label=label,
            duration=duration,
        )
        scope_refreshed = session.get_active_scope() != prev_scope
    note_actor_activity(request, session, label)
    data = _payload(session, request)
    data.update(
        {
            "scope_refreshed": scope_refreshed,
            "can_undo": bool(session.can_undo),
            "can_redo": bool(session.can_redo),
            "undo_label": session.undo_label(),
            "redo_label": session.redo_label(),
        }
    )
    return data


@router.post("/api/chapters/add")
def add_chapter(
    payload: AddChapterRequest,
    request: Request,
    session: Session = Depends(get_session),
) -> dict:
    """原子新增一条区间章节或时刻点（自动命名 + 可选自动重排，单步可撤回）。"""
    if not session.media_path:
        raise HTTPException(status_code=409, detail="还没有导入媒体：章节标记需要绑定一部影片")
    duration = _duration(request, session)
    if not session.chapters_dir:
        session.sync_chapters(
            media_path=session.media_path,
            output_dir=_output_dir(request),
            restore=False,
            duration=duration,
        )
    start = round(float(payload.start), 3)
    end = None if payload.end is None else round(float(payload.end), 3)
    if duration > 0:
        start = min(start, duration)
        if end is not None:
            end = min(end, duration)
    if end is not None and end - start < chapter_store.MIN_CHAPTER_SPAN_S:
        raise HTTPException(
            status_code=422,
            detail=f"章节时长过短（至少 {chapter_store.MIN_CHAPTER_SPAN_S:.1f} 秒）",
        )

    template, default_auto = _chapter_settings(request)
    eff_auto = default_auto if payload.auto_renumber is None else bool(payload.auto_renumber)
    with session.lock:
        existing = list(session.chapters)
        existing_ids = {m.id for m in existing}
        new_id = f"ch-{uuid.uuid4().hex[:8]}"
        while new_id in existing_ids:
            new_id = f"ch-{uuid.uuid4().hex[:8]}"

        candidate = chapter_store.ChapterMark(id=new_id, start=start, end=end, title="")
        raw_title = (payload.title or "").strip()[: chapter_store.MAX_TITLE]
        if raw_title:
            candidate.title = raw_title
        elif end is not None:
            candidate.title = chapter_store.auto_chapter_name(template, existing, candidate)
        else:
            candidate.title = f"时刻点 {format_clock(start)}"

        next_marks = chapter_store.normalize_marks(existing + [candidate], duration)
        if eff_auto and end is not None:
            next_marks = chapter_store.renumber_marks_by_time(next_marks, template, only_auto=True)

        added_mark = next((m for m in next_marks if m.id == new_id), candidate)
        kind_label = "新建章节" if end is not None else "添加时刻点"
        label = f"{kind_label} {added_mark.title}"
        prev_scope = session.get_active_scope()
        session.set_chapters(next_marks, label=label, duration=duration)
        scope_refreshed = session.get_active_scope() != prev_scope
    note_actor_activity(request, session, label)
    data = _payload(session, request)
    data.update(
        {
            "added": added_mark.to_dict(),
            "scope_refreshed": scope_refreshed,
            "can_undo": bool(session.can_undo),
            "can_redo": bool(session.can_redo),
            "undo_label": session.undo_label(),
            "redo_label": session.redo_label(),
        }
    )
    return data


@router.post("/api/chapters/split")
def split_chapter(
    payload: SplitChapterRequest,
    request: Request,
    session: Session = Depends(get_session),
) -> dict:
    """在指定时间点拆分一条区间章节（单步可撤回 + 可选自动重排）。"""
    if not session.media_path:
        raise HTTPException(status_code=409, detail="还没有导入媒体：章节标记需要绑定一部影片")
    duration = _duration(request, session)
    if not session.chapters_dir:
        session.sync_chapters(
            media_path=session.media_path,
            output_dir=_output_dir(request),
            restore=False,
            duration=duration,
        )
    template, default_auto = _chapter_settings(request)
    eff_auto = default_auto if payload.auto_renumber is None else bool(payload.auto_renumber)
    with session.lock:
        try:
            found = chapter_store.find_chapter(session.chapters, payload.target, duration)
        except ValueError as exc:
            raise HTTPException(status_code=404, detail=str(exc)) from exc

        try:
            next_marks = chapter_store.split_mark(
                session.chapters,
                found["id"],
                payload.at,
                duration=duration,
                template=template,
                auto_renumber=eff_auto,
            )
        except ValueError as exc:
            raise HTTPException(status_code=422, detail=str(exc)) from exc

        label = f"拆分章节 {found['title']}"
        prev_scope = session.get_active_scope()
        session.set_chapters(next_marks, label=label, duration=duration)
        scope_refreshed = session.get_active_scope() != prev_scope
    note_actor_activity(request, session, label)
    data = _payload(session, request)
    data.update(
        {
            "split_target": found,
            "scope_refreshed": scope_refreshed,
            "can_undo": bool(session.can_undo),
            "can_redo": bool(session.can_redo),
            "undo_label": session.undo_label(),
            "redo_label": session.redo_label(),
        }
    )
    return data


@router.post("/api/chapters/renumber")
def renumber_chapters(
    payload: RenumberChaptersRequest,
    request: Request,
    session: Session = Depends(get_session),
) -> dict:
    """按时间升序重排章节模板编号：单步统一历史 + 原子落盘 + 同步 active_scope.label。"""
    if not session.media_path:
        raise HTTPException(status_code=409, detail="还没有导入媒体：章节标记需要绑定一部影片")
    duration = _duration(request, session)
    if not session.chapters_dir:
        session.sync_chapters(
            media_path=session.media_path,
            output_dir=_output_dir(request),
            restore=False,
            duration=duration,
        )
    template = settings_store.normalize_chapter_template(
        payload.template if payload.template is not None else _chapter_template(request)
    )
    label = ""
    with session.lock:
        before = list(session.chapters)
        before_titles = {m.id: m.title for m in before}
        renumbered = chapter_store.renumber_marks_by_time(
            before, template, only_auto=bool(payload.only_auto)
        )
        changed = sum(1 for m in renumbered if before_titles.get(m.id) != m.title)
        prev_scope = session.get_active_scope()
        if changed > 0:
            range_count = sum(1 for m in renumbered if m.end is not None)
            label = f"按时间重排章节编号（共 {range_count} 章）"
            session.set_chapters(renumbered, label=label, duration=duration)
        scope_refreshed = session.get_active_scope() != prev_scope
    if label:
        note_actor_activity(request, session, label)
    data = _payload(session, request)
    data.update(
        {
            "changed": changed,
            "scope_refreshed": scope_refreshed,
            "can_undo": bool(session.can_undo),
            "can_redo": bool(session.can_redo),
            "undo_label": session.undo_label(),
            "redo_label": session.redo_label(),
        }
    )
    return data


@router.get("/api/chapters/leases")
def list_chapter_leases(session: Session = Depends(get_session)) -> dict:
    """列出当前工程所有活跃的并行分章租约。"""
    leases = session.chapter_leases.list_active()
    return {"items": leases, "count": len(leases)}


@router.post("/api/chapters/claim")
def claim_chapter_lease(
    payload: ChapterClaimRequest,
    request: Request,
    session: Session = Depends(get_session),
) -> dict:
    """认领区间章节的内存租约（TTL 2 小时），拒绝同章/重叠/活跃后台任务。"""
    from .chapter_parallel import project_has_active_jobs, resolve_chapter_window
    from .errors import ApiError

    win = resolve_chapter_window(session, request, payload.chapter)
    if project_has_active_jobs(request, session.project_id):
        raise ApiError(
            "CHAPTER_LEASE_CONFLICT",
            message="当前工程有正在运行的后台任务，暂不能进入并行分章模式",
        )
    lease = session.chapter_leases.claim(
        win["chapter_id"],
        win["label"],
        start=win["start"],
        end=win["end"],
        owner=payload.owner,
    )
    session.bump("chapters")
    note_actor_activity(
        request,
        session,
        f"[{win['label']}] 认领章节租约",
        category="edit",
        scope_label=win["label"],
    )
    return {
        **lease,
        "title": win["label"],
        "chapter_digest": win["chapter_digest"],
    }


@router.post("/api/chapters/release")
def release_chapter_lease(
    payload: ChapterReleaseRequest,
    request: Request,
    session: Session = Depends(get_session),
) -> dict:
    """释放指定租约、指定章节或全部租约（幂等）。"""
    from .chapter_leases import extract_lease_token
    from .chapter_parallel import resolve_chapter_window

    lease_id = str(payload.lease_id or "").strip()
    chapter_q = str(payload.chapter or "").strip()
    if payload.all:
        titles = session.chapter_leases.release_with_titles(all_leases=True)
    elif lease_id:
        titles = session.chapter_leases.release_with_titles(lease_id=lease_id)
    elif chapter_q:
        win = resolve_chapter_window(session, request, chapter_q)
        titles = session.chapter_leases.release_with_titles(chapter_id=win["chapter_id"])
    else:
        hdr_lease = extract_lease_token(request)
        titles = session.chapter_leases.release_with_titles(lease_id=hdr_lease) if hdr_lease else []
    released = len(titles)
    if released > 0:
        session.bump("chapters")
        if len(titles) == 1:
            note_actor_activity(
                request,
                session,
                f"[{titles[0]}] 释放章节租约",
                category="edit",
                scope_label=titles[0],
            )
        else:
            shown = "、".join(titles[:3])
            suffix = " 等" if len(titles) > 3 else ""
            note_actor_activity(
                request,
                session,
                f"释放章节租约（{shown}{suffix}，共 {len(titles)} 章）",
                category="edit",
                scope_label="",
            )
    return {"released": released, "active_leases": session.chapter_leases.list_active()}


class ChapterAutoSplitRequest(BaseModel):
    start: float = Field(default=0.0, ge=0.0)
    end: float | None = Field(default=None, ge=0.0)
    parts: int | None = Field(default=None, ge=2, le=50)
    chunk_min: float = Field(default=15.0, ge=1.0, le=120.0)
    prefix: str = Field(default="P", min_length=1, max_length=24)
    dry_run: bool = False


@router.post("/api/chapters/auto-split")
def auto_split_chapter_route(
    payload: ChapterAutoSplitRequest,
    request: Request,
    session: Session = Depends(get_session),
) -> dict:
    """按条数均衡 + 最大静音空档自动切分章节（并行期被守卫拦截）。"""
    duration = _duration(request, session)
    if not payload.dry_run and session.media_path and not session.chapters_dir:
        session.sync_chapters(
            media_path=session.media_path,
            output_dir=_output_dir(request),
            restore=False,
            duration=duration,
        )
    label = ""
    with session.lock:
        if not session.review_cues:
            raise HTTPException(status_code=409, detail="当前没有字幕，无法自动分章")
        try:
            marks, meta = chapter_store.auto_split_chapters(
                session.review_cues,
                duration,
                start_s=payload.start,
                end_s=payload.end,
                parts=payload.parts,
                chunk_min=payload.chunk_min,
                prefix=payload.prefix,
                existing_marks=list(session.chapters or []),
            )
        except ValueError as exc:
            raise HTTPException(status_code=422, detail=str(exc)) from exc
        if not payload.dry_run:
            label = f"自动分章（{payload.prefix}1–{payload.prefix}{meta['parts']}）"
            session.set_chapters(marks, label=label, duration=duration)

    if label:
        note_actor_activity(request, session, label)

    prompts = [
        (
            f"请校译「{ch['title']}」（{ch['range_tc']}，约 {ch['cue_count']} 条）。"
            f"先运行 `kikusub chapters claim \"{ch['title']}\" --json` 获取 `<lease_id>`；"
            f"后续所有命令显式携带 `--chapter \"{ch['title']}\" --lease <lease_id>`；"
            f"完成后运行 `kikusub chapters release --lease <lease_id> --json` 停步。"
        )
        for ch in meta["chapters"]
    ]

    return {
        "dry_run": bool(payload.dry_run),
        "parts": meta["parts"],
        "degraded": meta["degraded"],
        "max_duration_s": meta["max_duration_s"],
        "chapters": meta["chapters"],
        "prompts": prompts,
    }
