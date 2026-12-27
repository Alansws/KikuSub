"""并行分章模式核心引擎：章节唯一归属、章内 ``1..N`` 映射与子窗口指纹校验。

设计原则：
- **唯一归属规则**：``start <= cue.start < (end if end is not None else inf)``。
  跨章节边界的字幕只归属前一章，保证所有章集合两两互斥且并集覆盖全片。
- 本模块独立承载并行分章的纯逻辑与编排逻辑，避免触碰 ``sessions.py`` /
  ``routes_ai.py`` / ``routes_cues.py`` 的大文件行数预算。
"""

from __future__ import annotations

import math
from collections.abc import Sequence
from typing import TYPE_CHECKING

from fastapi import HTTPException, Request
from starlette.requests import HTTPConnection

from core import ai_proposal as proposals
from core import chapters as chapter_store
from core.dual_scope import format_clock
from core.subtitles import SubtitleCue

from .chapter_leases import extract_lease_token
from .deps import _ensure_chapters_synced, media_duration, note_actor_activity, peek_request_project, settings_path
from .errors import ApiError
from .payloads import _draft_stem, _media_stem, _output_dir, _snapshot, mark_garble_edited

if TYPE_CHECKING:
    from .sessions import Session


def cues_owned_by_chapter(
    cues: Sequence[SubtitleCue],
    start: float,
    end: float | None,
) -> list[int]:
    """返回归属本章节时间窗的 1-based 全局条号列表。

    唯一归属判定：``start <= float(cue.start) < (end if end is not None else math.inf)``。
    """
    lo = float(start)
    hi = float(end) if end is not None else math.inf
    return [
        pos
        for pos, cue in enumerate(cues, start=1)
        if lo <= float(cue.start) < hi
    ]


def chapter_source_digest(
    cues: Sequence[SubtitleCue],
    global_indices: Sequence[int],
) -> str:
    """计算指定全局条号列表对应的原文指纹；空列表返回空串。"""
    if not global_indices:
        return ""
    return proposals.source_digest([cues[g - 1].text for g in global_indices])


def map_local_index(global_indices: Sequence[int], local_index: int) -> int:
    """将章内 1-based 序号映射为全局 1-based 条号，越界抛 ``ValueError``。"""
    total = len(global_indices)
    if total == 0:
        raise ValueError("当前章节暂无字幕，无法定位章内序号")
    if local_index < 1 or local_index > total:
        raise ValueError(f"章内条号 {local_index} 超出范围 1..{total}")
    return global_indices[local_index - 1]


def _chapter_range_tc(start: float, end: float) -> str:
    return f"{format_clock(start)}–{format_clock(end)}"


def resolve_chapter_window(
    session: "Session",
    request: Request | None,
    chapter: str,
) -> dict:
    """解析区间章节并返回锁区窗口元数据与实时归属列表。

    仅接受区间章节（``end is not None``）；时刻点或未匹配均抛出 HTTP 422。
    """
    query = str(chapter or "").strip()
    if not query:
        raise HTTPException(status_code=422, detail="chapter 参数不能为空")

    duration = media_duration(request, session)
    _ensure_chapters_synced(request, session, duration)

    with session.lock:
        marks = list(session.chapters or [])
        try:
            mark = chapter_store.find_chapter(marks, query, duration)
        except ValueError as exc:
            raise HTTPException(status_code=422, detail=str(exc)) from exc
        if mark.get("end") is None:
            raise HTTPException(
                status_code=422,
                detail=f"「{mark.get('title') or mark.get('id')}」是时刻点而非区间章节，不能用于并行分章锁区",
            )
        start = float(mark["start"])
        end = float(mark["end"])
        global_indices = cues_owned_by_chapter(session.review_cues, start, end)
        digest = chapter_source_digest(session.review_cues, global_indices)
        label = str(mark.get("title") or "").strip() or _chapter_range_tc(start, end)
        return {
            "chapter_id": str(mark["id"]),
            "label": label,
            "start": start,
            "end": end,
            "start_tc": format_clock(start),
            "end_tc": format_clock(end),
            "range_tc": _chapter_range_tc(start, end),
            "global_indices": global_indices,
            "chapter_digest": digest,
        }


def build_chapter_cues_response(
    session: "Session",
    request: Request,
    chapter: str,
    snapshot_fn,
) -> dict:
    """构造 ``GET /api/cues?chapter=...`` 的章内切片响应体。"""
    win = resolve_chapter_window(session, request, chapter)
    with session.lock:
        total_count = len(session.review_cues)
        global_indices = cues_owned_by_chapter(
            session.review_cues, win["start"], win["end"]
        )
        ch_digest = chapter_source_digest(session.review_cues, global_indices)
        sliced_cues = [
            {
                "start": cue.start,
                "end": cue.end,
                "text": cue.text,
                "id": cue.id,
                "index": g_i,
                "local_index": local_i,
            }
            for local_i, g_i in enumerate(global_indices, start=1)
            for cue in (session.review_cues[g_i - 1],)
        ]
        data = snapshot_fn(session)
        data["cues"] = sliced_cues
        data["count"] = len(sliced_cues)
        data["digest"] = ch_digest or None
        data["chapter"] = win["label"]
        data["chapter_id"] = win["chapter_id"]
        data["chapter_start"] = win["start"]
        data["chapter_end"] = win["end"]
        data["chapter_digest"] = ch_digest
        data["chapter_count"] = len(sliced_cues)
        data["total_count"] = total_count
        data["translations"] = {
            lang: {
                "count": len(track.texts),
                "stale": session.stale_translation(lang),
                "created_at": track.created_at,
                "entry": track.entry,
            }
            for lang, track in session.translations.items()
        }
        return data


def _chapter_proposal_path(request: Request, session: "Session", kind: str, lang: str, chapter_id: str):
    stem = _draft_stem(_media_stem(request, session))
    return proposals.proposal_path(
        _output_dir(request),
        stem,
        kind,
        lang,
        project_dir=session.project_dir or None,
        chapter_id=chapter_id,
    )


def _rejected_proposal(check) -> dict:
    from fastapi.responses import JSONResponse

    return JSONResponse(
        status_code=check.status,
        content={
            "detail": "；".join(check.errors) or "提案无效",
            "errors": check.errors,
            "warnings": check.warnings,
        },
    )


def _validate_chapter_scoped(data: dict, chapter_texts: list[str], alt_texts: list[str] | None = None):
    total = len(chapter_texts)
    try:
        span = proposals.source_span(data, total)
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    first, last = span
    scoped = span != (1, total)
    check = proposals.validate_proposal(
        data,
        chapter_texts[first - 1 : last],
        alt_texts,
        span=span if scoped else None,
    )
    return check, span


def build_chapter_prompt_slice(
    session: "Session",
    request: Request,
    *,
    chapter: str,
    kind: str,
    lang: str = "",
    template_id: str = "",
    mode: str = "single",
    from_index: int = 1,
    to_index: int | None = None,
    indices: str = "",
    style_profile: str = "",
    background: str = "",
) -> dict:
    """在章内 ``1..N`` 坐标系内渲染 ``GET /api/ai/prompt?chapter=...``（支持 50 条子窗口）。"""
    from core import ai_gap, ai_polish, ai_translate
    from core import glossary as glossary_store
    from core import prompts as prompt_store
    from core.translation_style import DEFAULT_MAX_CPL

    win = resolve_chapter_window(session, request, chapter)
    with session.lock:
        global_indices = cues_owned_by_chapter(session.review_cues, win["start"], win["end"])
        if not global_indices:
            raise ApiError("SESSION_NO_CUES", message=f"章节「{win['label']}」内暂无字幕")
        chapter_cues = [session.review_cues[g - 1] for g in global_indices]
        ch_digest = chapter_source_digest(session.review_cues, global_indices)
        total = len(chapter_cues)
        alt = session.alt_review

        if kind == "polish" and mode == "dual" and (alt is None or not alt.cues):
            raise HTTPException(
                status_code=409,
                detail="当前没有第二版字幕：先在转写页把另一引擎的稿放进双引擎复核，或导入已有字幕",
            )

        start = max(1, int(from_index or 1))
        end = total if to_index is None else min(total, int(to_index))
        if start > total or start > end:
            raise HTTPException(status_code=422, detail=f"章内片段范围不合法：第 {start}–{end} 条（本章共 {total} 条）")

        cid = str(getattr(session, "collection_id", "") or "")
        glossary_entries = glossary_store.load_entities(
            _output_dir(request),
            session.media_path,
            project_dir=session.project_dir or None,
            collection_id=cid,
        )
        glossary_block = glossary_store.format_prompt_block(glossary_entries, kind=kind)
        sub_indices = list(range(start - 1, end))
        sub_digest = proposals.source_digest([c.text for c in chapter_cues[start - 1 : end]])

        sparse: list[int] = []
        if (indices or "").strip():
            try:
                sparse = ai_gap.normalize_indices(indices, total)
            except ai_gap.GapError as exc:
                raise HTTPException(status_code=exc.status, detail=str(exc)) from exc
            if sparse and kind != "translate":
                raise HTTPException(status_code=422, detail="补译批次只支持翻译；润色请走整段")

        range_text = f"本章「{win['label']}」共 {total} 条（当前第 {start}–{end} 条，序号按章内 1..{total}）"
        if sparse:
            srt_gap = ai_gap.gap_srt(chapter_cues, sparse)
            hint = ai_gap.gap_instructions(total, sparse, f"章节「{win['label']}」共 {total} 条")
            prompt, template = prompt_store.render_prompt(
                srt_gap,
                ai_translate.lang_name(lang),
                template_id=template_id or None,
                category=prompt_store.CATEGORY_TRANSLATE,
                range_text=hint,
                background=background,
                settings_path=settings_path(request),
            )
            if template is None:
                raise HTTPException(status_code=500, detail="提示词库为空")
            if glossary_block:
                prompt = prompt.rstrip() + "\n\n" + glossary_block
            from . import routes_style_memory as style_memory_routes
            from .collection_context import resolve_effective_style_profile
            style_texts = [str(chapter_cues[i - 1].text or "") for i in sparse]
            eff_style = resolve_effective_style_profile(
                request, session, style_profile, empty_means_off=True
            )
            prompt, style_count, resolved_style = style_memory_routes.append_style_to_prompt_ex(
                prompt, style_texts, eff_style
            )
            return {
                "prompt": prompt,
                "count": len(sparse),
                "total": total,
                "lang": lang,
                "chars": len(prompt),
                "glossary_count": len(glossary_entries),
                "style_count": style_count,
                "style_profile": resolved_style,
                "max_cpl": DEFAULT_MAX_CPL,
                "mode": "single",
                "from": sparse[0],
                "to": sparse[-1],
                "range": {"from": sparse[0], "to": sparse[-1]},
                "indices": sparse,
                "sparse": True,
                "digest": ai_gap.digest_of(chapter_cues, sparse),
                "source_digest": ai_gap.digest_of(chapter_cues, sparse),
                "chapter_digest": ch_digest,
                "chapter": win["label"],
                "chapter_id": win["chapter_id"],
                "template_id": template["id"],
                "template_name": template["name"],
                "category": prompt_store.CATEGORY_TRANSLATE,
            }

        srt_a = ai_polish.srt_block(chapter_cues, sub_indices)
        if kind == "polish":
            srt_b = ""
            if mode == "dual" and alt is not None:
                t0 = chapter_cues[start - 1].start
                t1 = chapter_cues[end - 1].end
                b_indices = ai_polish.dual_context_cues(alt.cues, t0, t1)
                srt_b = ai_polish.srt_block(alt.cues, b_indices)
            category = (
                prompt_store.CATEGORY_POLISH_DUAL
                if mode == "dual"
                else prompt_store.CATEGORY_POLISH_SINGLE
            )
            prompt, template = prompt_store.render_prompt(
                srt_a,
                "",
                template_id=template_id or None,
                category=category,
                srt_a=srt_a,
                srt_b=srt_b,
                range_text=range_text,
                background=background,
                settings_path=settings_path(request),
            )
            if template is None:
                prompt = ai_polish.build_manual_prompt(
                    srt_a, srt_b=srt_b, range_hint=range_text, dual=(mode == "dual")
                )
                template = {"id": "builtin-polish", "name": "内置润色提示词", "category": category}
            if glossary_block:
                prompt = prompt.rstrip() + "\n\n" + glossary_block
            return {
                "prompt": prompt,
                "count": end - start + 1,
                "total": total,
                "lang": "",
                "chars": len(prompt),
                "glossary_count": len(glossary_entries),
                "mode": mode,
                "from": start,
                "to": end,
                "range": {"from": start, "to": end},
                "source_digest": sub_digest,
                "chapter_digest": ch_digest,
                "chapter": win["label"],
                "chapter_id": win["chapter_id"],
                "template_id": template["id"],
                "template_name": template["name"],
                "category": category,
            }

        prompt, template = prompt_store.render_prompt(
            srt_a,
            ai_translate.lang_name(lang),
            template_id=template_id or None,
            category=prompt_store.CATEGORY_TRANSLATE,
            range_text=range_text,
            background=background,
            settings_path=settings_path(request),
        )
        if template is None:
            raise HTTPException(status_code=500, detail="提示词库为空")
        if glossary_block:
            prompt = prompt.rstrip() + "\n\n" + glossary_block
        from . import routes_style_memory as style_memory_routes
        from .collection_context import resolve_effective_style_profile
        style_texts = [str(c.text or "") for c in chapter_cues[start - 1 : end]]
        eff_style = resolve_effective_style_profile(
            request, session, style_profile, empty_means_off=True
        )
        prompt, style_count, resolved_style = style_memory_routes.append_style_to_prompt_ex(
            prompt, style_texts, eff_style
        )
        return {
            "prompt": prompt,
            "count": end - start + 1,
            "total": total,
            "lang": lang,
            "chars": len(prompt),
            "glossary_count": len(glossary_entries),
            "style_count": style_count,
            "style_profile": resolved_style,
            "max_cpl": DEFAULT_MAX_CPL,
            "mode": mode,
            "from": start,
            "to": end,
            "range": {"from": start, "to": end},
            "source_digest": sub_digest,
            "chapter_digest": ch_digest,
            "chapter": win["label"],
            "chapter_id": win["chapter_id"],
            "template_id": template["id"],
            "template_name": template["name"],
            "category": prompt_store.CATEGORY_TRANSLATE,
        }


def save_chapter_proposal(
    session: "Session",
    request: Request,
    *,
    chapter: str,
    kind: str,
    lang: str,
    proposal: dict,
    silent_activity: bool = False,
):
    """按章节隔离校验并落盘提案文件（保留 ``silent_activity`` 兼容）。"""
    from core.textio import write_text_atomic

    from .ws_workspace import emit_workspace_event

    win = resolve_chapter_window(session, request, chapter)
    with session.lock:
        global_indices = cues_owned_by_chapter(session.review_cues, win["start"], win["end"])
        if not global_indices:
            raise HTTPException(status_code=409, detail=f"章节「{win['label']}」内暂无字幕，无法保存提案")
        chapter_texts = [session.review_cues[g - 1].text for g in global_indices]
        data = dict(proposal or {})
        data["version"] = proposals.PROPOSAL_VERSION
        data["kind"] = kind
        if kind == "translate":
            data["dst_lang"] = data.get("dst_lang") or lang
        alt_texts = [cue.text for cue in session.alt_review.cues] if session.alt_review else None
        check, span = _validate_chapter_scoped(data, chapter_texts, alt_texts)
        if not check.ok:
            return _rejected_proposal(check)
        path = _chapter_proposal_path(request, session, kind, lang, win["chapter_id"])
        path.parent.mkdir(parents=True, exist_ok=True)
        write_text_atomic(path, proposals.dump_proposal(data))

    session.bump()
    emit_workspace_event(
        request.app,
        {
            "type": "proposals_changed",
            "session_id": session.id,
            "project_id": session.project_id,
            "kind": kind,
        },
    )
    if silent_activity:
        request.state.skip_activity = True
    else:
        note_actor_activity(
            request,
            session,
            f"[{win['label']}] 提交 AI {kind} 提案（{len(data.get('items') or [])} 条）",
        )
    return {
        "path": str(path),
        "count": len(data.get("items") or []),
        "range": {"from": span[0], "to": span[1]} if span != (1, len(chapter_texts)) else None,
        "chapter": win["label"],
        "chapter_id": win["chapter_id"],
        "warnings": check.warnings,
    }


def apply_chapter_polish_locked(
    session: "Session",
    request: Request,
    *,
    chapter: str,
    kind: str,
    lang: str,
    accept: list[int] | None = None,
    edits: dict[int, str] | None = None,
    proposal: dict | None = None,
):
    """全程持 ``session.lock`` 将章内润色提案精确写回对应全局槽位。"""
    win = resolve_chapter_window(session, request, chapter)
    with session.lock:
        global_indices = cues_owned_by_chapter(session.review_cues, win["start"], win["end"])
        if not global_indices:
            raise HTTPException(status_code=409, detail=f"章节「{win['label']}」内暂无字幕")
        chapter_cues = [session.review_cues[g - 1] for g in global_indices]
        chapter_texts = [c.text for c in chapter_cues]

        data = proposal
        if data is None:
            data = proposals.load_proposal(
                _chapter_proposal_path(request, session, kind, lang, win["chapter_id"])
            )
            if data is None:
                raise HTTPException(status_code=409, detail=f"找不到章节「{win['label']}」的提案文件")

        alt_texts = [cue.text for cue in session.alt_review.cues] if session.alt_review else None
        check, span = _validate_chapter_scoped(data, chapter_texts, alt_texts)
        if not check.ok:
            return _rejected_proposal(check)

        accept_set = None if accept is None else {int(i) for i in accept}
        scoped = span != (1, len(chapter_cues))
        updated_chapter, changed = proposals.apply_polish_range(
            chapter_cues,
            list(data.get("items") or []),
            span if scoped else None,
            accept=accept_set,
            edits={int(k): v for k, v in (edits or {}).items()},
        )
        edited_ids: list[str] = []
        if changed:
            new_cues = list(session.review_cues)
            for local_0, g_i in enumerate(global_indices):
                old_cue = session.review_cues[g_i - 1]
                new_cue = updated_chapter[local_0]
                if old_cue.text != new_cue.text:
                    edited_ids.append(old_cue.id)
                new_cues[g_i - 1] = new_cue
            label = (
                f"[{win['label']}] 应用 AI 提案（片段 {span[0]}–{span[1]}，{changed} 处）"
                if scoped
                else f"[{win['label']}] 应用 AI 提案（{changed} 处）"
            )
            session.replace_review(new_cues, label=label)
            mark_garble_edited(request, session, edited_ids)
            focus_global_0 = global_indices[span[0] - 1] - 1
            note_actor_activity(request, session, label, focus_index=focus_global_0)
        snap = _snapshot(session)

    return {
        **snap,
        "changed": changed,
        "range": {"from": span[0], "to": span[1]} if scoped else None,
        "chapter": win["label"],
        "chapter_id": win["chapter_id"],
        "warnings": check.warnings,
    }


def apply_chapter_translation_locked(
    session: "Session",
    request: Request,
    *,
    chapter: str,
    lang: str,
    proposal: dict | None,
    texts: list[str] | None,
    accept: list[int] | None,
    commit_fn,
) -> dict:
    """全程持 ``session.lock`` 将章内翻译提案精确合并至全局译文轨对应槽位。"""
    win = resolve_chapter_window(session, request, chapter)
    with session.lock:
        cues = session.review_cues
        global_indices = cues_owned_by_chapter(cues, win["start"], win["end"])
        if not global_indices:
            raise ApiError("SESSION_NO_CUES", message=f"章节「{win['label']}」内暂无字幕，无法应用译文")
        chapter_texts = [cues[g - 1].text for g in global_indices]
        ch_total = len(chapter_texts)
        accept_set = {int(i) for i in accept} if accept is not None else None
        entry = "in-app"
        partial = False
        first = last = 1
        if proposal is not None:
            data = dict(proposal)
            if data.get("kind") != "translate":
                raise HTTPException(status_code=422, detail="这不是一份翻译提案")
            try:
                first, last = proposals.source_span(data, ch_total)
            except ValueError as exc:
                raise HTTPException(status_code=422, detail=str(exc)) from exc
            scoped = (first, last) != (1, ch_total)
            check = proposals.validate_proposal(
                data,
                chapter_texts[first - 1 : last],
                span=(first, last) if scoped else None,
            )
            if not check.ok:
                raise HTTPException(
                    status_code=check.status,
                    detail="；".join(check.errors) or "提案无效",
                )
            scope_texts = [
                str(item.get("after") or "")
                for item in sorted(data["items"], key=lambda it: it["i"])
            ]
            entry = str(data.get("entry") or "in-app")
            partial = scoped
            updates = {
                global_indices[first - 1 + offset] - 1: text
                for offset, text in enumerate(scope_texts)
                if accept_set is None or (first + offset) in accept_set
            }
            label = (
                f"[{win['label']}] 局部应用 {lang} 译文（第 {first}–{last} 条，{len(updates)} 条）"
                if scoped
                else f"[{win['label']}] 应用 {lang} 译文（{len(updates)} 条）"
            )
        else:
            raw_texts = [str(t or "") for t in (texts or [])]
            if len(raw_texts) != ch_total:
                raise HTTPException(
                    status_code=422,
                    detail=f"章内译文条数不符：{len(raw_texts)} 条译文 / 本章 {ch_total} 条字幕",
                )
            updates = {
                global_indices[idx] - 1: text
                for idx, text in enumerate(raw_texts)
                if accept_set is None or (idx + 1) in accept_set
            }
            label = f"[{win['label']}] 应用 {lang} 译文（{len(updates)} 条）"

        result, changed, kept = commit_fn(
            session,
            lang,
            cues,
            updates,
            skip_empty=proposal is not None,
            sync_unchanged_base=True,
            label=label,
            entry=entry,
        )
        result.update(
            {
                "applied": len(updates),
                "changed": len(changed),
                "kept_empty": kept,
                "chapter": win["label"],
                "chapter_id": win["chapter_id"],
            }
        )
        if partial:
            result.update({"partial": True, "range": {"from": first, "to": last}})
        focus_global_0 = global_indices[first - 1] - 1
        note_actor_activity(request, session, label, focus_index=focus_global_0)
        return result


def project_has_active_jobs(request: Request | None, project_id: str) -> bool:
    """检查指定工程当前是否有活跃后台任务或本地短批任务。"""
    if request is None:
        return False
    pid = str(project_id or "")
    jobs = getattr(request.app.state, "jobs", None)
    if jobs is not None and hasattr(jobs, "active_jobs"):
        for job in jobs.active_jobs():
            if getattr(job, "read_only", False):
                continue
            if not pid or str(getattr(job, "project_id", "") or "") == pid:
                return True
    try:
        from .routes_ai_local import active_local_batch

        batch = active_local_batch(request.app)
        if batch is not None:
            b_pid = str(batch.get("project_id") if isinstance(batch, dict) else getattr(batch, "project_id", "") or "")
            if not pid or not b_pid or b_pid == pid:
                return True
    except Exception:  # noqa: BLE001
        pass
    return False


def enforce_chapter_write_guard(
    session: "Session",
    request: Request | None,
    *,
    chapter: str = "",
    lease: str = "",
) -> tuple[dict | None, str]:
    """校验并行分章写入请求的租约与章节一致性，返回 ``(chapter_window, lease_id)``。"""
    token = extract_lease_token(request, lease)
    has_active = session.chapter_leases.has_active_leases()
    chapter_q = str(chapter or "").strip()

    if token:
        lease_info = session.chapter_leases.touch_and_validate(token)
        if chapter_q:
            win = resolve_chapter_window(session, request, chapter_q)
            if win["chapter_id"] != lease_info["chapter_id"]:
                raise ApiError(
                    "CHAPTER_LEASE_CONFLICT",
                    message=(
                        f"租约 {token} 绑定章节「{lease_info['chapter_title']}」，"
                        f"不能用于写入章节「{win['label']}」"
                    ),
                )
            return win, token
        return resolve_chapter_window(session, request, lease_info["chapter_id"]), token

    if has_active:
        raise ApiError(
            "PARALLEL_MODE_LOCKED",
            message="并行分章模式进行中，请携带有效 --lease 后再提交章内修改",
        )

    if chapter_q:
        return resolve_chapter_window(session, request, chapter_q), ""
    return None, ""


LEASE_MANAGEMENT_ROUTES: frozenset[tuple[str, str]] = frozenset(
    {
        ("POST", "/api/chapters/claim"),
        ("POST", "/api/chapters/release"),
        ("GET", "/api/chapters/leases"),
    }
)

# 1. 并行期免租约放行的只读 POST / 通道 A 切窗 / 并发安全写 / 租约管理 / 里程碑创建
ALLOW_WITHOUT_LEASE: frozenset[tuple[str, str]] = frozenset(
    {
        # 租约管理
        ("POST", "/api/chapters/claim"),
        ("POST", "/api/chapters/release"),
        # 并发安全词表 upsert（Phase 4 路由）与只读词表分析
        ("POST", "/api/glossary/upsert"),
        ("POST", "/api/glossary/discover"),
        ("POST", "/api/glossary/scan"),
        ("POST", "/api/glossary/global/match"),
        ("POST", "/api/glossary/extract-prompt"),
        ("POST", "/api/glossary/extract-parse"),
        # 通道 A 听音切片与只读导出
        ("POST", "/api/cues/export-windows"),
        ("POST", "/api/cues/uncertain/export-clips"),
        ("POST", "/api/audio-clip/plan"),
        ("POST", "/api/audio-clip"),
        ("POST", "/api/rescue/export"),
        ("POST", "/api/rescue/probe"),
        ("POST", "/api/retry/probe"),
        ("POST", "/api/cues/export"),
        ("POST", "/api/export/plan"),
        ("POST", "/api/export/estimate"),
        ("POST", "/api/export/style-preview"),
        # 风格 / 词库只读计算 POST
        ("POST", "/api/style-memory/lint"),
        ("POST", "/api/style-memory/preview-match"),
        ("POST", "/api/style-memory/distill-prompt"),
        ("POST", "/api/lexicon/search"),
        ("POST", "/api/lexicon/match"),
        ("POST", "/api/lexicon/review/queue"),
        ("POST", "/api/lexicon/near-forms"),
        ("POST", "/api/lexicon/romaji"),
        ("POST", "/api/lexicon/family-suggestions"),
        ("POST", "/api/lexicon/export"),
        ("POST", "/api/lexicon/capture-clip"),
        # 里程碑创建（不含删除与恢复）
        ("POST", "/api/cues/milestones"),
        # 非破坏性切工程、刷盘、播放头、日志与只读探测 / UI 桥接
        ("POST", "/api/projects/open"),
        ("POST", "/api/session/bind"),
        ("POST", "/api/session/flush"),
        ("POST", "/api/projects/flush"),
        ("POST", "/api/session/track-pref"),
        ("POST", "/api/log"),
        ("POST", "/api/media/recent-status"),
        ("POST", "/api/ui/command"),
        ("POST", "/api/ui/reply"),
        ("POST", "/api/diagnostics/bundle"),
        ("POST", "/api/ai/models"),
        ("POST", "/api/ai/test"),
        ("POST", "/api/ai/from-srt"),
        ("POST", "/api/ai/gap-from-srt"),
        ("POST", "/api/ai/reshape/from-text"),
        ("POST", "/api/script/parse"),
        ("POST", "/api/system/warmup"),
        ("POST", "/api/batch/probe"),
    }
)

# 2. 并行期凭有效租约放行的章内端点（handler 首行再调 enforce_chapter_write_guard）
LEASE_REQUIRED: frozenset[tuple[str, str]] = frozenset(
    {
        ("POST", "/api/cues/batch-ops"),
        ("POST", "/api/cues/clean-fillers"),
        ("POST", "/api/ai/proposal"),
        ("POST", "/api/ai/apply"),
        ("POST", "/api/translations"),
        ("POST", "/api/translations/gap"),
        ("POST", "/api/handoff"),
        ("POST", "/api/handoff/batch"),
        ("POST", "/api/qa/batch"),
    }
)

# 3. 并行期硬拦截的全局写路由（未知路由亦默认按此拒绝）
BLOCK_IN_PARALLEL: frozenset[tuple[str, str]] = frozenset(
    {
        ("DELETE", "/api/ai/proposal"),
        ("DELETE", "/api/ai/reshape/proposal"),
        ("DELETE", "/api/ai/structure"),
        ("DELETE", "/api/alt-review"),
        ("DELETE", "/api/assets/snapshots/{domain}/{snapshot_id}"),
        ("DELETE", "/api/batch/{item_id}"),
        ("DELETE", "/api/bookmark"),
        ("DELETE", "/api/collections/{collection_id}"),
        ("DELETE", "/api/collections/{collection_id}/members/{project_id}"),
        ("DELETE", "/api/cues/milestones/{milestone_id}"),
        ("DELETE", "/api/cues/{index}"),
        ("DELETE", "/api/diagnostics/bundle/{name}"),
        ("DELETE", "/api/export/presets/{preset_id}"),
        ("DELETE", "/api/handoff"),
        ("DELETE", "/api/handoff/{item_id}"),
        ("DELETE", "/api/jobs/{job_id}"),
        ("DELETE", "/api/lexicon/cards/{card_id}"),
        ("DELETE", "/api/media/{media_id}"),
        ("DELETE", "/api/media/{media_id}/proxy"),
        ("DELETE", "/api/presets/{name}"),
        ("DELETE", "/api/prompts/{template_id}"),
        ("DELETE", "/api/style-memory/examples/{example_id}"),
        ("DELETE", "/api/style-memory/profiles/{profile_id}"),
        ("DELETE", "/api/style-memory/term-prefs/{pref_id}"),
        ("DELETE", "/api/translations/{lang}"),
        ("DELETE", "/api/tts/model"),
        ("DELETE", "/api/tts/voices/{voice_id}"),
        ("DELETE", "/api/workspace/scope"),
        ("PATCH", "/api/ai/config"),
        ("PATCH", "/api/batch/{item_id}"),
        ("PATCH", "/api/collections/{collection_id}"),
        ("PATCH", "/api/cues/uncertain/{cue_id}"),
        ("PATCH", "/api/cues/{index}"),
        ("PATCH", "/api/handoff/{item_id}"),
        ("PATCH", "/api/prompts/{template_id}"),
        ("PATCH", "/api/settings"),
        ("PATCH", "/api/style-memory/examples/{example_id}"),
        ("PATCH", "/api/translations/{lang}/{index}"),
        ("PATCH", "/api/tts/voices/{voice_id}"),
        ("POST", "/api/ai/arbitrate"),
        ("POST", "/api/ai/jobs"),
        ("POST", "/api/ai/local-batch"),
        ("POST", "/api/ai/local-batch/cancel"),
        ("POST", "/api/ai/local-model/load"),
        ("POST", "/api/ai/local-model/unload"),
        ("POST", "/api/ai/local-vision"),
        ("POST", "/api/ai/local-vision/ocr"),
        ("POST", "/api/ai/proposal/import"),
        ("POST", "/api/ai/relay/export"),
        ("POST", "/api/ai/relay/import"),
        ("POST", "/api/ai/reshape/apply"),
        ("POST", "/api/ai/reshape/proposal"),
        ("POST", "/api/ai/structure/apply"),
        ("POST", "/api/ai/structure/from-json"),
        ("POST", "/api/ai/translate-cue"),
        ("POST", "/api/alt-review/import"),
        ("POST", "/api/alt-review/replace-primary"),
        ("POST", "/api/anki/push"),
        ("POST", "/api/assets/snapshots"),
        ("POST", "/api/assets/snapshots/{domain}/{snapshot_id}/restore"),
        ("POST", "/api/batch/apply-config"),
        ("POST", "/api/batch/clear-failed"),
        ("POST", "/api/batch/clear-finished"),
        ("POST", "/api/batch/enqueue"),
        ("POST", "/api/batch/pause"),
        ("POST", "/api/batch/reorder"),
        ("POST", "/api/batch/resume"),
        ("POST", "/api/batch/retry-failed"),
        ("POST", "/api/batch/{item_id}/retry"),
        ("POST", "/api/bookmark"),
        ("POST", "/api/chapters"),
        ("POST", "/api/chapters/add"),
        ("POST", "/api/chapters/auto-split"),
        ("POST", "/api/chapters/renumber"),
        ("POST", "/api/chapters/split"),
        ("POST", "/api/collections"),
        ("POST", "/api/collections/{collection_id}/members"),
        ("POST", "/api/cues"),
        ("POST", "/api/cues/apply-range"),
        ("POST", "/api/cues/clean-punct"),
        ("POST", "/api/cues/clear"),
        ("POST", "/api/cues/delete"),
        ("POST", "/api/cues/draft"),
        ("POST", "/api/cues/draft/restore"),
        ("POST", "/api/cues/history/jump"),
        ("POST", "/api/cues/import"),
        ("POST", "/api/cues/merge"),
        ("POST", "/api/cues/milestones/{milestone_id}/restore"),
        ("POST", "/api/cues/redo"),
        ("POST", "/api/cues/replace-all"),
        ("POST", "/api/cues/resplit"),
        ("POST", "/api/cues/uncertain"),
        ("POST", "/api/cues/uncertain/accept-reviewed"),
        ("POST", "/api/cues/uncertain/apply"),
        ("POST", "/api/cues/uncertain/batch"),
        ("POST", "/api/cues/undo"),
        ("POST", "/api/cues/{index}/insert"),
        ("POST", "/api/cues/{index}/split"),
        ("POST", "/api/diagnostics/log/clean"),
        ("POST", "/api/diagnostics/log/clear"),
        ("POST", "/api/engines/{engine_key}/download"),
        ("POST", "/api/export"),
        ("POST", "/api/export/presets"),
        ("POST", "/api/fillers"),
        ("POST", "/api/glossary"),
        ("POST", "/api/glossary/apply"),
        ("POST", "/api/glossary/extract"),
        ("POST", "/api/glossary/global"),
        ("POST", "/api/glossary/global/promote"),
        ("POST", "/api/history/checkpoint"),
        ("POST", "/api/jobs"),
        ("POST", "/api/jobs/{job_id}/pause"),
        ("POST", "/api/jobs/{job_id}/resume"),
        ("POST", "/api/lexicon/audio-sweep"),
        ("POST", "/api/lexicon/autofill"),
        ("POST", "/api/lexicon/backfill-romaji"),
        ("POST", "/api/lexicon/batch-delete"),
        ("POST", "/api/lexicon/batch-tag"),
        ("POST", "/api/lexicon/cards"),
        ("POST", "/api/lexicon/family-ignore"),
        ("POST", "/api/lexicon/family-ignore-all"),
        ("POST", "/api/lexicon/family-link"),
        ("POST", "/api/lexicon/family-link/batch"),
        ("POST", "/api/lexicon/import"),
        ("POST", "/api/lexicon/merge"),
        ("POST", "/api/lexicon/migrate-bracket-tags"),
        ("POST", "/api/lexicon/redo"),
        ("POST", "/api/lexicon/review/grade"),
        ("POST", "/api/lexicon/review/import-progress"),
        ("POST", "/api/lexicon/review/restore"),
        ("POST", "/api/lexicon/tags/delete"),
        ("POST", "/api/lexicon/tags/rename"),
        ("POST", "/api/lexicon/undo"),
        ("POST", "/api/media"),
        ("POST", "/api/media/consolidate"),
        ("POST", "/api/media/cover"),
        ("POST", "/api/media/relink"),
        ("POST", "/api/media/{media_id}/proxy"),
        ("POST", "/api/presets"),
        ("POST", "/api/projects/purge"),
        ("POST", "/api/prompts"),
        ("POST", "/api/prompts/{template_id}/reset"),
        ("POST", "/api/prompts/{template_id}/select"),
        ("POST", "/api/qa/action"),
        ("POST", "/api/qa/garble/dismiss"),
        ("POST", "/api/qa/timeline/align"),
        ("POST", "/api/qa/triage/adopt"),
        ("POST", "/api/script/align"),
        ("POST", "/api/session/mode"),
        ("POST", "/api/storage/prune"),
        ("POST", "/api/style-memory/batch-delete"),
        ("POST", "/api/style-memory/batch-move"),
        ("POST", "/api/style-memory/batch-pin"),
        ("POST", "/api/style-memory/dedupe"),
        ("POST", "/api/style-memory/distill-local"),
        ("POST", "/api/style-memory/examples"),
        ("POST", "/api/style-memory/examples/batch-patch"),
        ("POST", "/api/style-memory/examples/{example_id}/pin"),
        ("POST", "/api/style-memory/film-metrics"),
        ("POST", "/api/style-memory/import"),
        ("POST", "/api/style-memory/mine"),
        ("POST", "/api/style-memory/profiles"),
        ("POST", "/api/style-memory/redo"),
        ("POST", "/api/style-memory/term-prefs"),
        ("POST", "/api/style-memory/term-prefs/batch"),
        ("POST", "/api/style-memory/undo"),
        ("POST", "/api/system/release-memory"),
        ("POST", "/api/translations/import"),
        ("POST", "/api/translations/undo"),
        ("POST", "/api/translations/{lang}/replace"),
        ("POST", "/api/tts"),
        ("POST", "/api/tts/model/download"),
        ("POST", "/api/tts/synthesize"),
        ("POST", "/api/tts/voices/extract-from-media"),
        ("POST", "/api/tts/voices/upload"),
        ("POST", "/api/vad/assets/{asset_key}/download"),
        ("PUT", "/api/cues/uncertain"),
        ("PUT", "/api/presets/{name}"),
        ("PUT", "/api/style-memory/active-profile"),
        ("PUT", "/api/tts/voices/{voice_id}/ref-text"),
        ("PUT", "/api/workspace/scope"),
    }
)


def parallel_route_guard(request: HTTPConnection) -> None:
    """FastAPI 全局前置守卫：在任意 HTTP handler 执行前校验租约 TTL 与并行锁（跳过 WebSocket）。"""
    if request.scope.get("type") != "http":
        return
    session = peek_request_project(request)  # type: ignore[arg-type]
    if session is None:
        return
    route = request.scope.get("route")
    method = str(request.scope.get("method") or "GET").upper()
    route_key = (method, getattr(route, "path", request.url.path))

    if route_key not in LEASE_MANAGEMENT_ROUTES:
        hdr_lease = extract_lease_token(request)
        if hdr_lease:
            session.chapter_leases.touch_and_validate(hdr_lease)

    if method in ("GET", "HEAD", "OPTIONS"):
        return
    if not session.chapter_leases.has_active_leases():
        return
    if route_key in ALLOW_WITHOUT_LEASE or route_key in LEASE_REQUIRED:
        return
    raise ApiError(
        "PARALLEL_MODE_LOCKED",
        message=f"并行分章模式进行中，已拒绝全局写操作：{method} {route_key[1]}",
    )


__all__ = [
    "ALLOW_WITHOUT_LEASE",
    "BLOCK_IN_PARALLEL",
    "LEASE_MANAGEMENT_ROUTES",
    "LEASE_REQUIRED",
    "apply_chapter_polish_locked",
    "apply_chapter_translation_locked",
    "build_chapter_cues_response",
    "build_chapter_prompt_slice",
    "chapter_source_digest",
    "cues_owned_by_chapter",
    "enforce_chapter_write_guard",
    "map_local_index",
    "parallel_route_guard",
    "project_has_active_jobs",
    "resolve_chapter_window",
    "save_chapter_proposal",
]
