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

import json
from pathlib import Path

from fastapi import APIRouter, Depends, HTTPException, Query, Request
from pydantic import BaseModel, Field

from core import qa
from core.audit import _audit_counts, empty_audit_payload, load_audit_payload

from .errors import ApiError
from .deps import get_session, note_actor_activity, resolve_scope
from .security import require_token
from .sessions import Session

router = APIRouter(tags=["qa"], dependencies=[Depends(require_token)])

# 外部导入字幕（import）与本媒体的转写质检队列彻底无关，一律脱离。
# 自动保存草稿（draft）若源自同一影片且当前进程已有同媒体的有效 .qa.json，则允许附着。
_DETACHED_KINDS = {"import"}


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


def _review_source(session: Session) -> dict:
    return dict(session.review_source or {})


def _detached_reason(session: Session) -> str:
    source = _review_source(session)
    kind = str(source.get("kind") or "")
    name = str(source.get("name") or "外部字幕")
    if kind == "import":
        return f"当前核对表来自导入的「{name}」，这次转写的质检队列只对应转写结果。"
    if kind == "draft":
        return f"当前核对表来自暂存草稿「{name}」，不与这次转写的质检队列对应。"
    return ""


def is_qa_detached(session: Session, media_path: str | None = None) -> bool:
    """判断当前会话的核对表是否与媒体质检队列脱离。

    - ``import``（外部导入字幕）：始终脱离；
    - ``draft``（暂存草稿）：若存在当前进程同媒体的有效 ``.qa.json``（且草稿属于该媒体或
      转写晚于草稿恢复），允许附着，不再因为「先恢复草稿再分章转写」误判脱离。
    """
    source = _review_source(session)
    kind = str(source.get("kind") or "")
    if kind in _DETACHED_KINDS:
        return True
    if kind != "draft":
        return False
    if not media_path:
        return True
    parsed = _parse(load_audit_payload(media_path))
    if str(parsed.get("phase") or "idle") != "done" and session.qa_payload:
        parsed = _parse(session.qa_payload)
    if str(parsed.get("phase") or "idle") != "done":
        return True
    media_name = Path(media_path).name
    media_stem = Path(media_path).stem
    qa_media = str(parsed.get("media") or "")
    if qa_media and qa_media != media_name:
        return True
    draft_name = str(source.get("name") or "")
    draft_at = float(source.get("at") or 0.0)
    transcribed_at = float(parsed.get("transcribed_at") or 0.0)
    same_media_draft = bool(media_stem and draft_name.startswith(media_stem))
    if transcribed_at > 0 and transcribed_at >= draft_at - 1.0:
        return False
    if same_media_draft:
        return False
    return True


def _is_detached(session: Session, media_path: str | None = None) -> bool:
    return is_qa_detached(session, media_path)


def _filter_qa_items(items: list[dict], start_s: float, end_s: float) -> list[dict]:
    lo = float(start_s)
    hi = float(end_s)
    out: list[dict] = []
    for item in items:
        it_s = float(item.get("start", 0.0) or 0.0)
        it_e = float(item.get("end", it_s) or it_s)
        if it_e > lo and it_s < hi:
            out.append(item)
    return out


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


def _parse(text: str) -> dict:
    try:
        return json.loads(text)
    except (TypeError, ValueError):
        return json.loads(empty_audit_payload())


@router.get("/api/qa")
def get_qa(
    request: Request,
    start: float | None = Query(default=None, ge=0.0),
    end: float | None = Query(default=None, gt=0.0),
    chapter: str = Query(default=""),
    all_scopes: bool = Query(default=False),
    session: Session = Depends(get_session),
) -> dict:
    """读当前媒体的质检队列（从磁盘 payload 恢复，跨请求一致）。

    支持按 ``chapter`` / ``start`` / ``end`` 或会话 ``active_scope`` 过滤；
    传入 ``all_scopes=true`` 时返回整片全部质检项。
    """
    if not session.media_id:
        return _parse(empty_audit_payload())
    path = _media_path(request, session)
    if _is_detached(session, path):
        return _detached_payload(session, path)
    payload_text = load_audit_payload(path)
    # 缓存到会话：之后任何一步字幕 / 译文 / 导出操作的工作区快照都要带上
    # 当时的质检状态，⌘Z 才能把「删除此句」和它的待核状态一起退回。
    session.set_qa_payload(payload_text)
    parsed = _parse(payload_text)
    scope = resolve_scope(
        session,
        request=request,
        chapter=chapter or None,
        from_time=start,
        to_time=end,
        all_scopes=all_scopes,
    )
    if scope is not None:
        all_items = list(parsed.get("items") or [])
        all_counts = dict(parsed.get("counts") or _audit_counts(all_items))
        scoped_items = _filter_qa_items(all_items, scope["start"], scope["end"])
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
    payload_text = load_audit_payload(path)
    # 基线必须包含动作之前的队列；否则第一次质检动作会把「空队列」当成
    # 起始状态，撤销时把 .qa.json 写空。
    session.set_qa_payload(payload_text)

    # 质检动作会先改状态再 record；先固定「起始状态」，第一次质检动作才能撤销。
    if payload.action != "focus":
        session.ensure_baseline()
    cmd = payload.model_dump(exclude_none=True)
    res = qa.apply_action(cmd, session.review_cues, path, payload_text)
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
    path = _media_path(request, session)
    if _is_detached(session, path):
        raise HTTPException(
            status_code=409,
            detail=_detached_reason(session) or "当前字幕不是转写结果，质检队列不可用",
        )
    scope = resolve_scope(
        session,
        request=request,
        chapter=payload.chapter or None,
        from_time=payload.start,
        to_time=payload.end,
        all_scopes=payload.all_scopes,
    )
    payload_text = load_audit_payload(path)
    session.set_qa_payload(payload_text)
    session.ensure_baseline()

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
    )
    session.set_qa_payload(res.qa_payload or payload_text)

    if res.ok and stats.get("updated", 0) > 0:
        default_label = {
            "adopt": f"质检批量采纳补漏（+{stats.get('adopted', 0)} 条）",
            "sync": f"质检状态同步（{stats.get('updated', 0)} 项）",
            "skip": f"质检批量跳过（{stats.get('updated', 0)} 项）",
            "mark": f"质检批量标记（{stats.get('updated', 0)} 项）",
        }.get(payload.action, "质检批量更新")
        label = (payload.label or default_label).strip()[:120]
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
            list(qa_parsed.get("items") or []), scope["start"], scope["end"]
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
