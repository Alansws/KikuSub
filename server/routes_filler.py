"""句首语气词清理接口（L2 校对期）：预览与提交共用一个内核函数。

为什么要单独一条路由，而不是让前端调 `/api/cues/replace-all`：

1. **规则只有一份**。`core/filler_clean.py` 的 `plan_clean()` 既供 `dry_run` 预览，
   也供真正提交。前端因此一行清洗规则都不用写（也写不了），「预览看到的」与
   「真跑出来的」在结构上不可能漂开；`core/punctuation_clean.plan_clean()` 是同一个先例。
2. **`cue.id` 的搬运必须发生在服务端**。`id` 由（起止时间 + 文本）算出，改文本必然换号，
   而疑难句标记、第二版对齐、校对断点都按 id / 时间锚点跟随。这里构造 `SubtitleCue`
   时把 `id=旧id` 原样带回去（执行方案 §5 BUG-1），一步 `replace_review` = 一步历史。
3. **sensitive 模式零回显正文**。命中列表里装的就是字幕正文，敏感片源下一个字都不能
   出现在响应里；`dry_run` 与提交走同一道闸。

词表读写（`GET/POST /api/fillers`）也在这里：用户「以后别删这个词」写进
`lexicon.json` 的 `fillers.muted`，与 CLI 的 `kikusub fillers mute` 是同一份数据。
"""

from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException, Request
from pydantic import BaseModel, Field

from core import filler_clean
from core import lexicon as lexicon_store
from core import sensitive as sensitive_mode
from core.subtitles import SubtitleCue

from .deps import get_session, note_actor_activity, resolve_scope
from .payloads import _snapshot
from .security import require_token
from .sessions import Session

router = APIRouter(tags=["filler"], dependencies=[Depends(require_token)])

#: 单次请求最多带多少条 `indices`（够覆盖任意真实片长，又挡住畸形载荷）。
MAX_INDICES = 20000

#: 单条词条上限：直接复用词库的常量，不另立一套（两处都写死迟早漂开）。
MAX_TERM = lexicon_store.MAX_TERM


class CleanFillerRequest(BaseModel):
    """清理请求：**不传 `indices` = 全量**（CLI `--apply` 用），面板必须带子集。

    `dry_run=True` 只回预演（命中列表 + 统计），一个字段都不落盘。
    """

    # 作用域锁：章节 / 时间窗 / 条号区间 / 忽略会话作用域（与 clean-punct 同一套语义）
    chapter: str = ""
    start: float | None = None
    end: float | None = None
    from_index: int | None = None
    to_index: int | None = None
    all_scopes: bool = False

    #: 两级词表：安全档默认开、敏感档默认关（敏感档可能是应答 / 实义）。
    tier: str = "safe"  # "safe" | "all"
    #: 只提交这些下标（0 基，作用于**整表**；并行章内模式时作用于本章 0 基）。None = 作用域内全量。
    indices: list[int] | None = Field(default=None, max_length=MAX_INDICES)
    dry_run: bool = False
    label: str = ""
    lease: str = ""
    chapter_local: bool = False


class FillersRequest(BaseModel):
    """整段替换句首词表（`extra` 一律归安全档，两个数组都没有 tier 字段）。"""

    extra: list[str] | None = Field(default=None, max_length=500)
    muted: list[str] | None = Field(default=None, max_length=500)


def _clean_terms(items: object) -> list[str]:
    out: list[str] = []
    for item in items or ():  # type: ignore[union-attr]
        value = str(item or "").strip()[:MAX_TERM]
        if value:
            out.append(value)
    return out


def _fillers_payload(
    fillers: dict[str, list[str]], *, redacted: bool
) -> dict:
    """词表响应。sensitive 模式**只回条数**，一个词条都不出去。"""
    extra = list(fillers.get("extra") or [])
    muted = list(fillers.get("muted") or [])
    if redacted:
        return {
            "extra": [],
            "muted": [],
            "extra_count": len(extra),
            "muted_count": len(muted),
            "sensitive": True,
            "redacted": True,
        }
    return {
        "extra": extra,
        "muted": muted,
        "extra_count": len(extra),
        "muted_count": len(muted),
        "sensitive": False,
        "redacted": False,
    }


@router.get("/api/fillers")
def get_fillers(session: Session = Depends(get_session)) -> dict:
    """读取用户句首词表（`extra` 归安全档 / `muted` 优先级最高）。"""
    fillers = lexicon_store.load_fillers()
    is_sensitive = session.mode == sensitive_mode.MODE_SENSITIVE
    return {
        **_fillers_payload(fillers, redacted=is_sensitive),
        # 内置两档词表只回条数：它们是常量，前端要展示可以静态渲染，
        # 不把 44 个词条塞进每次打开的响应里。
        "builtin": {
            "safe_count": len(filler_clean.SAFE_TERMS),
            "sensitive_count": len(filler_clean.SENSITIVE_TERMS),
        },
    }


@router.post("/api/fillers")
def save_fillers(
    payload: FillersRequest,
    request: Request,
    session: Session = Depends(get_session),
) -> dict:
    """整段替换词表；``None`` 的那一段保持不动（前端只改一边时不会清掉另一边）。"""
    is_sensitive = session.mode == sensitive_mode.MODE_SENSITIVE
    extra = None if payload.extra is None else _clean_terms(payload.extra)
    muted = None if payload.muted is None else _clean_terms(payload.muted)
    if extra is None and muted is None:
        raise HTTPException(status_code=422, detail="extra 与 muted 至少要给一段")
    fillers = lexicon_store.set_fillers(extra=extra, muted=muted)
    # sensitive 模式下日志里也只写条数，不写词条本身。
    note_actor_activity(
        request,
        session,
        f"更新句首词表（别删 {len(fillers.get('muted') or [])} 条）",
        category="edit",
        stage="polish",
    )
    return _fillers_payload(fillers, redacted=is_sensitive)


@router.post("/api/cues/clean-fillers")
def clean_fillers(
    payload: CleanFillerRequest,
    request: Request,
    session: Session = Depends(get_session),
) -> dict:
    """句首语气词清理：``dry_run`` 预览与 ``indices`` 提交走**同一个**内核函数。

    提交路径原样回传 `cue.id`，只压一步统一历史（⌘Z 一次退干净）；时间码一条不动
    （V1 是产品取舍：按字数比例推起点一定会切字，见执行方案 §3.5）。
    """
    tier = str(payload.tier or "safe").strip().lower()
    if tier not in {"safe", "all"}:
        raise HTTPException(status_code=422, detail=f"无效的 tier 参数：{payload.tier}")

    from contextlib import nullcontext

    from .chapter_leases import allow_chapter_lease_write
    from .chapter_parallel import cues_owned_by_chapter, enforce_chapter_write_guard

    win, lease_id = enforce_chapter_write_guard(
        session, request, chapter=payload.chapter, lease=payload.lease
    )
    use_chapter_local = bool(lease_id or payload.chapter_local)
    chapter_q = str(payload.chapter or "").strip()
    is_sensitive = session.mode == sensitive_mode.MODE_SENSITIVE

    fillers = lexicon_store.load_fillers()
    extra_terms = list(fillers.get("extra") or [])
    muted_terms = list(fillers.get("muted") or [])

    if use_chapter_local and win is not None:
        write_ctx = (
            allow_chapter_lease_write(session, lease_id)
            if (lease_id and not payload.dry_run)
            else nullcontext()
        )
        with write_ctx, session.lock:
            full_total = len(session.review_cues)
            if full_total == 0:
                raise HTTPException(status_code=409, detail="当前没有可清理的字幕")
            global_indices = cues_owned_by_chapter(
                session.review_cues, win["start"], win["end"]
            )
            if not global_indices:
                raise HTTPException(
                    status_code=409,
                    detail=f"作用域「{win['label']}」内暂无字幕",
                )
            chapter_texts = [
                str(session.review_cues[g - 1].text or "") for g in global_indices
            ]
            plan = filler_clean.plan_clean(
                chapter_texts,
                include_safe=True,
                include_sensitive=tier == "all",
                extra=extra_terms,
                muted=muted_terms,
            )
            in_scope = list(plan.hits)
            ch_total = len(global_indices)
            wanted: list[int] | None = None
            if payload.indices is not None:
                wanted_set = set()
                for index in payload.indices:
                    if isinstance(index, (int, float)) and not isinstance(index, bool):
                        idx = int(index)
                        if idx < 0 or idx >= ch_total:
                            raise HTTPException(
                                status_code=422,
                                detail=f"章内下标 {idx} 超出范围 0..{ch_total - 1}",
                            )
                        wanted_set.add(idx)
                wanted = sorted(wanted_set)

            selected = (
                in_scope
                if wanted is None
                else [hit for hit in in_scope if hit.index in set(wanted)]
            )
            changed = bool(selected) and not payload.dry_run
            label = ""
            applied_indices: list[int] = []
            resolved_scope = {
                "kind": "chapter",
                "chapter_id": win["chapter_id"],
                "label": win["label"],
                "range_tc": win["range_tc"],
                "start": win["start"],
                "end": win["end"],
                "cue_count": ch_total,
            }
            if changed:
                base_label = (payload.label or "").strip()[:120] or _default_label(
                    selected, resolved_scope
                )
                label = (
                    base_label
                    if base_label.startswith(f"[{win['label']}]")
                    else f"[{win['label']}] {base_label}"[:120]
                )
                local_to_text = {hit.index: plan.texts[hit.index] for hit in selected}
                global_replace: dict[int, str] = {}
                for local_idx, new_text in local_to_text.items():
                    global_replace[global_indices[local_idx] - 1] = new_text
                    applied_indices.append(local_idx)
                applied_indices.sort()
                new_cues = [
                    SubtitleCue(
                        start=cue.start,
                        end=cue.end,
                        text=global_replace[g0] if g0 in global_replace else cue.text,
                        id=cue.id,
                    )
                    for g0, cue in enumerate(session.review_cues)
                ]
                session.replace_review(new_cues, label=label, record=True)
                note_actor_activity(
                    request,
                    session,
                    label,
                    category="edit",
                    stage="polish",
                    scope_label=win["label"],
                    delta=f"清理 {len(applied_indices)} 条",
                )
            snapshot = {} if is_sensitive else _snapshot(session)

        resp: dict = {
            **snapshot,
            "cues_omitted": is_sensitive,
            "count": full_total,
            "applied": changed,
            "dry_run": bool(payload.dry_run),
            "tier": tier,
            "scope": resolved_scope,
            "chapter": win["label"],
            "chapter_id": win["chapter_id"],
            "chapter_local": True,
            "range": {"from": 1, "to": ch_total},
            "total": ch_total,
            "total_in_scope": ch_total,
            "changed": [hit.index for hit in in_scope],
            "applied_indices": applied_indices,
            "removed": sum(len(hit.removed) for hit in in_scope),
            "label": label,
            "can_undo": session.can_undo,
            "undo_label": session.undo_label(),
            "words": {
                "extra": len(extra_terms),
                "muted": len(muted_terms),
            },
            "sensitive": is_sensitive,
            "redacted": is_sensitive,
        }
        if not is_sensitive:
            resp["hits"] = [hit.to_dict() for hit in in_scope]
            resp["samples"] = [
                {
                    "index": hit.index + 1,
                    "before": hit.before,
                    "after": hit.after,
                    "removed": list(hit.removed),
                }
                for hit in in_scope[:5]
            ]
        else:
            resp["hits"] = [
                {"index": hit.index, "removed_count": len(hit.removed)} for hit in in_scope
            ]
        return resp

    with session.lock:
        total = len(session.review_cues)
        if total == 0:
            raise HTTPException(status_code=409, detail="当前没有可清理的字幕")

        resolved_scope = resolve_scope(
            session,
            request=request,
            chapter=payload.chapter or None,
            from_time=payload.start,
            to_time=payload.end,
            from_index=payload.from_index,
            to_index=payload.to_index,
            all_scopes=payload.all_scopes,
            use_active_scope=True,
        )
        if resolved_scope is not None:
            if resolved_scope.get("cue_count", 0) == 0 or resolved_scope.get("cue_from") is None:
                raise HTTPException(
                    status_code=409,
                    detail=(
                        "作用域「"
                        f"{resolved_scope.get('label') or resolved_scope.get('range_tc')}"
                        "」内暂无字幕"
                    ),
                )
            lo = int(resolved_scope["cue_from"]) - 1
            hi = int(resolved_scope["cue_to"]) - 1
        else:
            lo = 0
            hi = total - 1

        texts = [str(cue.text or "") for cue in session.review_cues]
        plan = filler_clean.plan_clean(
            texts,
            include_safe=True,
            include_sensitive=tier == "all",
            extra=extra_terms,
            muted=muted_terms,
        )

        # 命中按作用域夹一遍：预览与提交共用这一份，不会出现「预览说 11 条、实际清 3 条」。
        in_scope = [hit for hit in plan.hits if lo <= hit.index <= hi]

        wanted = None
        if payload.indices is not None:
            wanted_set = {
                int(index)
                for index in payload.indices
                if isinstance(index, (int, float)) and not isinstance(index, bool)
            }
            wanted = sorted(
                index for index in wanted_set if 0 <= index < total and lo <= index <= hi
            )

        selected = (
            in_scope
            if wanted is None
            else [hit for hit in in_scope if hit.index in set(wanted)]
        )

        changed = bool(selected) and not payload.dry_run
        label = ""
        applied_indices = []

        if changed:
            label = (payload.label or "").strip()[:120] or _default_label(selected, resolved_scope)
            selected_set = {hit.index for hit in selected}
            new_cues = []
            for index, cue in enumerate(session.review_cues):
                if index in selected_set:
                    # BUG-1：`id` 必须原样回传，否则这一步会静默丢掉疑难句标记。
                    new_cues.append(
                        SubtitleCue(
                            start=cue.start,
                            end=cue.end,
                            text=plan.texts[index],
                            id=cue.id,
                        )
                    )
                    applied_indices.append(index)
                else:
                    new_cues.append(
                        SubtitleCue(start=cue.start, end=cue.end, text=cue.text, id=cue.id)
                    )
            session.replace_review(new_cues, label=label, record=True)
            note_actor_activity(
                request,
                session,
                label,
                category="edit",
                stage="polish",
                scope_label=str((resolved_scope or {}).get("label") or ""),
                delta=f"清理 {len(applied_indices)} 条",
            )

        # 快照里装着整表字幕正文：sensitive 模式下只回「结构 + 统计」，
        # 一条 `cues` 都不给（前端此时也不需要，它会重新拉一次零正文的计数）。
        snapshot = {} if is_sensitive else _snapshot(session)
    resp: dict = {
        **snapshot,
        "cues_omitted": is_sensitive,
        "count": total,
        "applied": changed,
        "dry_run": bool(payload.dry_run),
        "tier": tier,
        "scope": resolved_scope,
        "range": {"from": lo + 1, "to": hi + 1},
        "total": total,
        "total_in_scope": hi - lo + 1,
        # `changed` 是**作用域内全部命中**（供「命中 N 条」与「已选 M 条」两个数字，
        # 与 clean-punct 的同名字段口径一致）；`applied_indices` 才是本次真正写回的。
        "changed": [hit.index for hit in in_scope],
        "applied_indices": applied_indices,
        "removed": sum(len(hit.removed) for hit in in_scope),
        "label": label,
        "can_undo": session.can_undo,
        "undo_label": session.undo_label(),
        "words": {
            "extra": len(extra_terms),
            "muted": len(muted_terms),
        },
        "sensitive": is_sensitive,
        "redacted": is_sensitive,
    }
    if not is_sensitive:
        resp["hits"] = [hit.to_dict() for hit in in_scope]
        resp["samples"] = [
            {
                "index": hit.index + 1,
                "before": hit.before,
                "after": hit.after,
                "removed": list(hit.removed),
            }
            for hit in in_scope[:5]
        ]
    else:
        # 敏感模式：连 before / after / removed（都是正文片段）一起消失，
        # 只留「哪几条会改」这个纯结构信息。
        resp["hits"] = [
            {"index": hit.index, "removed_count": len(hit.removed)} for hit in in_scope
        ]
    return resp


def _default_label(selected: list[filler_clean.CleanHit], scope: dict | None) -> str:
    scope_label = str((scope or {}).get("label") or "").strip()
    prefix = f"{scope_label}：" if scope_label else ""
    words: list[str] = []
    seen: set[str] = set()
    for hit in selected:
        for word in hit.removed:
            if word not in seen:
                seen.add(word)
                words.append(word)
    preview = " / ".join(words[:3])
    if len(words) > 3:
        preview += " 等"
    tail = f"（{preview}）" if preview else ""
    return f"清理句首语气词（{prefix}{len(selected)} 条{tail}）"


__all__ = ["router", "MAX_INDICES", "MAX_TERM"]
