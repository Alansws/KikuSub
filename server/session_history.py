"""会话历史栈引擎与里程碑协作（从 `server/sessions.py` 抽离以控制文件体积）。

包含：
- `REQUEST_ACTOR` ContextVar（并发安全的请求来源上下文）
- `HistoryState`（带单调 `seq` / `actor` / `category` / `milestone_id`）
- 历史栈记录、合并窗口、非破坏性 `branch_backup` 自动存档
- 按 `index` 或 `seq` 跳转、`history_items` 序列化、Agent 时间线实时状态计算
- 跨重启 `.history.json` 尾段落盘与 `.workspace.json` 内容摘要对账
"""

from __future__ import annotations

import copy
import hashlib
import json
import logging
import time
from collections import deque
from contextvars import ContextVar
from dataclasses import dataclass, field
from pathlib import Path
from typing import TYPE_CHECKING, Any

from core.chapters import ChapterMark
from core.review_flags import normalize_flags
from core.subtitles import SubtitleCue
from core.workspace_history import (
    AGENT_TIMELINE_PERSIST_LIMIT,
    HISTORY_PERSIST_TAIL,
    create_milestone,
    latest_branch_backup,
    load_agent_timeline,
    load_history_tail,
    save_agent_timeline,
    save_history_tail,
)
from core.workspace_snapshot import build_snapshot

from .translation_track import TranslationTrack

if TYPE_CHECKING:
    from .sessions import Session

log = logging.getLogger("kikusub.workspace")

REQUEST_ACTOR: ContextVar[str] = ContextVar("kikusub_request_actor", default="user")

COALESCE_SECONDS = 1.2
EDIT_COALESCE_SECONDS = 3.0
BOOKMARK_COALESCE_SECONDS = 2.5


class HistorySeqExpiredError(Exception):
    """请求跳转的 `seq` 已滚出历史窗口或位于已被截断的旧分支。"""


def _copy_cues(cues: list[SubtitleCue]) -> list[SubtitleCue]:
    return [
        SubtitleCue(
            start=c.start,
            end=c.end,
            text=c.text,
            id=c.id,
            confidence=copy.deepcopy(c.confidence) if c.confidence is not None else None,
        )
        for c in cues
    ]


def _copy_chapters(marks: list[ChapterMark]) -> list[ChapterMark]:
    return [
        ChapterMark(start=m.start, end=m.end, title=m.title, id=m.id)
        for m in marks
    ]


@dataclass
class HistoryState:
    """时间线上的一个完整工作区状态。"""

    cues: list[SubtitleCue]
    label: str
    at: float = field(default_factory=time.time)
    source: dict = field(default_factory=dict)
    translations: dict[str, TranslationTrack] = field(default_factory=dict)
    qa_payload: str = ""
    export_ui: dict = field(default_factory=dict)
    ai_draft: dict = field(default_factory=dict)
    chapters: list[ChapterMark] = field(default_factory=list)
    bookmark: dict = field(default_factory=dict)
    uncertain: list[dict] = field(default_factory=list)
    coalesce: str = ""
    seq: int = 0
    actor: str = "user"
    category: str = ""
    milestone_id: str = ""
    focus_index: int | None = None
    focus_time: float | None = None
    pinned: bool = False


def coalesce_window(coalesce: str) -> float:
    if not coalesce:
        return COALESCE_SECONDS
    if coalesce == "bookmark":
        return BOOKMARK_COALESCE_SECONDS
    if coalesce.startswith(("cue:", "edit:", "uncertain:", "tr:", "patch_cue:", "cue_")):
        return EDIT_COALESCE_SECONDS
    return COALESCE_SECONDS


def _state_digest(
    *,
    cues: list[SubtitleCue],
    translations: dict[str, TranslationTrack],
    uncertain: list[dict],
    chapters: list[ChapterMark],
) -> str:
    payload = {
        "cues": [
            {
                "id": c.id,
                "start": round(float(c.start), 3),
                "end": round(float(c.end), 3),
                "text": c.text,
            }
            for c in cues
        ],
        "translations": {
            lang: list(track.texts)
            for lang, track in sorted((translations or {}).items())
        },
        "uncertain": [
            {
                "id": u.get("id", ""),
                "status": u.get("status", ""),
                "note": u.get("note", ""),
                "agent_note": u.get("agent_note", ""),
            }
            for u in (uncertain or [])
        ],
        "chapters": [
            {
                "id": m.id,
                "start": round(float(m.start), 3),
                "end": round(float(m.end), 3) if m.end is not None else None,
                "title": m.title,
            }
            for m in (chapters or [])
        ],
    }
    raw = json.dumps(payload, ensure_ascii=False, separators=(",", ":"), sort_keys=True)
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()[:16]


def serialize_history_state(state: HistoryState) -> dict[str, Any]:
    return {
        "seq": int(state.seq),
        "label": state.label,
        "at": float(state.at),
        "actor": state.actor or "user",
        "category": state.category or "",
        "milestone_id": state.milestone_id or "",
        "pinned": bool(state.pinned),
        "focus_index": int(state.focus_index) if state.focus_index is not None else None,
        "focus_time": round(float(state.focus_time), 3) if state.focus_time is not None else None,
        "coalesce": state.coalesce or "",
        "source": dict(state.source or {}),
        "qa_payload": state.qa_payload or "",
        "export_ui": copy.deepcopy(state.export_ui or {}),
        "ai_draft": copy.deepcopy(state.ai_draft or {}),
        "bookmark": copy.deepcopy(state.bookmark or {}),
        "uncertain": copy.deepcopy(state.uncertain or []),
        "cues": [
            {
                "id": c.id,
                "start": float(c.start),
                "end": float(c.end),
                "text": c.text,
                "confidence": copy.deepcopy(c.confidence) if c.confidence is not None else None,
            }
            for c in state.cues
        ],
        "translations": {
            lang: track.to_dict() for lang, track in (state.translations or {}).items()
        },
        "chapters": [
            {"id": m.id, "start": float(m.start), "end": m.end, "title": m.title}
            for m in (state.chapters or [])
        ],
    }


def deserialize_history_state(data: dict[str, Any]) -> HistoryState:
    cues: list[SubtitleCue] = []
    for raw in data.get("cues") or []:
        if not isinstance(raw, dict):
            continue
        cues.append(
            SubtitleCue(
                start=float(raw.get("start") or 0.0),
                end=float(raw.get("end") or 0.0),
                text=str(raw.get("text") or ""),
                id=str(raw.get("id") or ""),
                confidence=raw.get("confidence") if isinstance(raw.get("confidence"), dict) else None,
            )
        )
    translations: dict[str, TranslationTrack] = {}
    for lang, raw_track in (data.get("translations") or {}).items():
        if isinstance(raw_track, dict):
            translations[str(lang)] = TranslationTrack.from_dict(
                {**raw_track, "lang": raw_track.get("lang") or str(lang)}
            )
    chapters: list[ChapterMark] = []
    for raw_m in data.get("chapters") or []:
        if not isinstance(raw_m, dict):
            continue
        chapters.append(
            ChapterMark(
                start=float(raw_m.get("start") or 0.0),
                end=float(raw_m["end"]) if raw_m.get("end") is not None else None,
                title=str(raw_m.get("title") or ""),
                id=str(raw_m.get("id") or ""),
            )
        )
    return HistoryState(
        cues=cues,
        label=str(data.get("label") or "编辑"),
        at=float(data.get("at") or time.time()),
        source=dict(data.get("source") or {}),
        translations=translations,
        qa_payload=str(data.get("qa_payload") or ""),
        export_ui=dict(data.get("export_ui") or {}),
        ai_draft=dict(data.get("ai_draft") or {}),
        chapters=chapters,
        bookmark=dict(data.get("bookmark") or {}),
        uncertain=normalize_flags(data.get("uncertain") or []),
        coalesce=str(data.get("coalesce") or ""),
        seq=int(data.get("seq") or 0),
        actor=str(data.get("actor") or "user"),
        category=str(data.get("category") or ""),
        milestone_id=str(data.get("milestone_id") or ""),
        pinned=bool(data.get("pinned") or False),
        focus_index=int(data["focus_index"]) if data.get("focus_index") is not None else None,
        focus_time=float(data["focus_time"]) if data.get("focus_time") is not None else None,
    )


def build_milestone_snapshot_from_session(session: Session) -> dict[str, Any]:
    snap = build_snapshot(
        cues=session.review_cues,
        translations={lang: tr.to_dict() for lang, tr in (session.translations or {}).items()},
        media_path=session.media_path,
        media_key=session.media_key,
        review_source=session.review_source,
        track_pref=session.track_pref,
        playhead=session.playhead,
        mode=session.mode,
        chapters=session.chapters,
        bookmark=session.bookmark,
        uncertain=session.uncertain,
        export_ui=session.export_ui,
        ai_draft=session.ai_draft,
    )
    snap["qa_payload"] = session.qa_payload or ""
    return snap


def build_milestone_snapshot_from_state(session: Session, state: HistoryState) -> dict[str, Any]:
    snap = build_snapshot(
        cues=state.cues,
        translations={lang: tr.to_dict() for lang, tr in (state.translations or {}).items()},
        media_path=session.media_path,
        media_key=session.media_key,
        review_source=state.source,
        track_pref=session.track_pref,
        playhead=session.playhead,
        mode=session.mode,
        chapters=state.chapters,
        bookmark=state.bookmark,
        uncertain=state.uncertain,
        export_ui=state.export_ui,
        ai_draft=state.ai_draft,
    )
    snap["qa_payload"] = state.qa_payload or ""
    return snap


def milestone_summary(
    *,
    cue_count: int,
    translations: dict[str, Any],
    mode: str = "standard",
) -> str:
    langs = sorted(k for k in (translations or {}) if k)
    if langs:
        return f"{cue_count} 条 · 含 {', '.join(langs[:2])}"
    return f"{cue_count} 条字幕"


def _resolve_output_dir(session: Session) -> str:
    persister = getattr(session, "persister", None)
    if persister is not None:
        out = getattr(persister, "_output_dir", "") or getattr(persister, "output_dir", "")
        if out:
            return str(out)
    for attr in ("chapters_dir", "bookmark_dir", "uncertain_dir", "mode_dir"):
        val = getattr(session, attr, "")
        if val:
            return str(val)
    return ""


def _save_branch_backup_if_needed(session: Session, tip: HistoryState) -> None:
    output_dir = _resolve_output_dir(session)
    if not (output_dir and session.media_path and session.media_key):
        return
    digest = _state_digest(
        cues=tip.cues,
        translations=tip.translations,
        uncertain=tip.uncertain,
        chapters=tip.chapters,
    )
    pdir = getattr(session, "project_dir", "") or None
    try:
        latest = latest_branch_backup(output_dir, session.media_path, session.media_key, project_dir=pdir)
        if latest is not None:
            if tip.seq > 0 and int(latest.get("source_seq") or 0) == tip.seq:
                return
            if latest.get("summary") and latest.get("summary") == f"{len(tip.cues)} 条 · #{digest[:8]}":
                return
        title = f"回退前自动存档 · {tip.label}"[:80]
        create_milestone(
            output_dir,
            session.media_path,
            session.media_key,
            title=title,
            kind="auto",
            actor="system",
            category="branch_backup",
            summary=f"{len(tip.cues)} 条 · #{digest[:8]}",
            source_seq=tip.seq,
            snapshot=build_milestone_snapshot_from_state(session, tip),
            project_dir=pdir,
        )
    except Exception as exc:  # noqa: BLE001 - 分支备份失败不能阻断正常编辑
        log.debug("自动分支存档失败 | %s", exc)


def record_history_state(
    session: Session,
    label: str,
    *,
    coalesce: str = "",
    category: str = "",
    milestone_id: str = "",
    pinned: bool = False,
    actor: str | None = None,
    focus_index: int | None = None,
    focus_time: float | None = None,
    history_limit: int = 500,
) -> HistoryState:
    session._ensure_baseline()
    now = time.time()
    text = (label or "编辑").strip()[:120] or "编辑"
    eff_actor = actor or REQUEST_ACTOR.get() or "user"
    window = coalesce_window(coalesce)

    if (
        coalesce
        and session.history_cursor > 0
        and session.history_cursor == len(session.history) - 1
    ):
        top = session.history[-1]
        if top.coalesce == coalesce and now - top.at <= window and (top.actor or "user") == eff_actor:
            eff_focus_index = focus_index if focus_index is not None else top.focus_index
            eff_focus_time = focus_time if focus_time is not None else top.focus_time
            merged = session._state(
                text,
                coalesce,
                seq=top.seq or session._next_history_seq(),
                actor=eff_actor,
                category=category or top.category,
                milestone_id=milestone_id or top.milestone_id,
                pinned=pinned or top.pinned,
                focus_index=eff_focus_index,
                focus_time=eff_focus_time,
            )
            merged.at = now
            session.history[-1] = merged
            session.updated_at = now
            return merged

    if session.history_cursor < len(session.history) - 1:
        tip = session.history[-1]
        _save_branch_backup_if_needed(session, tip)
        del session.history[session.history_cursor + 1 :]

    new_state = session._state(
        text,
        coalesce,
        seq=session._next_history_seq(),
        actor=eff_actor,
        category=category,
        milestone_id=milestone_id,
        pinned=pinned,
        focus_index=focus_index,
        focus_time=focus_time,
    )
    session.history.append(new_state)
    session.history_cursor = len(session.history) - 1
    overflow = len(session.history) - (history_limit + 1)
    if overflow > 0:
        hist = session.history
        remove: set[int] = set()
        # 1) 优先从最旧的非固定点开始淘汰；永远不淘汰刚追加的末条
        for i in range(len(hist) - 1):
            if len(remove) >= overflow:
                break
            st = hist[i]
            if not (st.pinned or st.milestone_id):
                remove.add(i)
        # 2) 极端兜底：栈内几乎全是固定点时，从最旧固定点继续淘汰，保证内存有界
        for i in range(len(hist) - 1):
            if len(remove) >= overflow:
                break
            if i not in remove:
                remove.add(i)
        removed_before_cursor = sum(1 for i in remove if i < session.history_cursor)
        session.history = [st for i, st in enumerate(hist) if i not in remove]
        session.history_cursor = max(0, session.history_cursor - removed_before_cursor)
    session.updated_at = now
    return new_state


def jump_history_state(
    session: Session,
    *,
    index: int | None = None,
    seq: int | None = None,
) -> str | None:
    from .chapter_leases import assert_session_writable

    assert_session_writable(session, "history")
    session._ensure_baseline()
    target_idx: int | None = None
    if seq is not None:
        for i, state in enumerate(session.history):
            if state.seq == seq:
                target_idx = i
                break
        if target_idx is None:
            raise HistorySeqExpiredError(f"历史步骤 seq={seq} 已过期或不在当前分支")
    elif index is not None:
        if not 0 <= index < len(session.history):
            return None
        target_idx = index
    else:
        return None

    state = session.history[target_idx]
    session._apply_state(state)
    session.history_cursor = target_idx
    return state.label


def history_items_payload(session: Session) -> list[dict[str, Any]]:
    session._ensure_baseline()
    items: list[dict[str, Any]] = []
    for i, state in enumerate(session.history):
        if i == session.history_cursor:
            status = "current"
        elif i < session.history_cursor:
            status = "past"
        else:
            status = "undone"
        items.append(
            {
                "id": i,
                "seq": int(state.seq),
                "label": state.label,
                "at": state.at,
                "state": status,
                "cue_count": len(state.cues),
                "actor": state.actor or "user",
                "category": state.category or "",
                "milestone_id": state.milestone_id or "",
                "is_milestone": bool(state.milestone_id),
                "focus_index": state.focus_index,
                "focus_time": state.focus_time,
            }
        )
    return items


def apply_milestone_snapshot(
    session: Session,
    milestone: dict[str, Any],
) -> None:
    from .chapter_leases import assert_session_writable

    assert_session_writable(session, "history")
    snap = milestone.get("snapshot") or {}
    cues: list[SubtitleCue] = []
    for raw in snap.get("cues") or []:
        if not isinstance(raw, dict):
            continue
        cues.append(
            SubtitleCue(
                start=float(raw.get("start") or 0.0),
                end=float(raw.get("end") or 0.0),
                text=str(raw.get("text") or ""),
                id=str(raw.get("id") or ""),
                confidence=raw.get("confidence") if isinstance(raw.get("confidence"), dict) else None,
            )
        )
    translations: dict[str, TranslationTrack] = {}
    for lang, raw_tr in (snap.get("translations") or {}).items():
        if isinstance(raw_tr, dict):
            translations[str(lang)] = TranslationTrack.from_dict(raw_tr, str(lang))
    chapters: list[ChapterMark] = []
    for raw_m in snap.get("chapters") or []:
        if not isinstance(raw_m, dict):
            continue
        chapters.append(
            ChapterMark(
                start=float(raw_m.get("start") or 0.0),
                end=float(raw_m["end"]) if raw_m.get("end") is not None else None,
                title=str(raw_m.get("title") or ""),
                id=str(raw_m.get("id") or ""),
            )
        )
    state = HistoryState(
        cues=cues,
        label=f"恢复存档：{milestone.get('title') or '里程碑'}"[:120],
        source=dict(snap.get("review_source") or snap.get("source") or {}),
        translations=translations,
        qa_payload=str(snap.get("qa_payload") or ""),
        export_ui=copy.deepcopy(snap.get("export_ui") or {}),
        ai_draft=copy.deepcopy(snap.get("ai_draft") or {}),
        chapters=chapters,
        bookmark=copy.deepcopy(snap.get("bookmark") or {}),
        uncertain=normalize_flags(snap.get("uncertain") or []),
    )
    session._ensure_baseline()
    session._apply_state(state)
    record_history_state(
        session,
        state.label,
        category="milestone_restore",
        milestone_id=str(milestone.get("id") or ""),
        actor=REQUEST_ACTOR.get() or "user",
    )


def compute_timeline_snapshot(
    session: Session,
    *,
    limit: int = 30,
    since_id: int | None = None,
    timeline_limit: int = 500,
) -> list[dict[str, Any]]:
    cap = max(1, min(timeline_limit, int(limit or 30)))
    with session.lock:
        rows = list(session.agent_timeline)
        active_seqs = {
            int(s.seq)
            for s in session.history[: session.history_cursor + 1]
            if int(s.seq) > 0
        }
    if since_id is not None:
        rows = [r for r in rows if int(r.get("id") or 0) > int(since_id)]
    rows = rows[-cap:]
    out: list[dict[str, Any]] = []
    for r in rows:
        cleaned = {k: v for k, v in r.items() if not k.startswith("_")}
        h_seq = cleaned.get("history_seq")
        pre_seq = cleaned.get("pre_history_seq")
        ms_id = str(cleaned.get("milestone_id") or "")
        mutated = h_seq is not None
        undone = mutated and int(h_seq) not in active_seqs
        can_rollback = (not undone) and (
            (mutated and pre_seq is not None and int(pre_seq) in active_seqs) or bool(ms_id)
        )
        cleaned["undone"] = undone
        cleaned["can_rollback"] = can_rollback
        out.append(cleaned)
    return out


def record_agent_activity(
    session: Session,
    *,
    source: str,
    label: str,
    category: str = "",
    stage: str = "",
    scope_label: str = "",
    delta: str = "",
    path: str = "",
    replace_key: str = "",
    focus_index: int | None = None,
    focus_time: float | None = None,
    history_seq: int | None = None,
    pre_history_seq: int | None = None,
    milestone_id: str = "",
    infer_category_fn: Any = None,
) -> dict[str, Any]:
    """记录外部 CLI / Agent 的有效操作，追加环形时间线并触发落盘与 WS 广播。"""
    clean_label = " ".join(str(label or "").split()).strip()[:120] or "外部操作"
    clean_delta = " ".join(str(delta or "").split()).strip()[:48]
    if infer_category_fn is not None:
        cat, stg = infer_category_fn(
            clean_label,
            path=path,
            explicit_category=category,
            explicit_stage=stage,
        )
    else:
        cat = str(category or "other").strip()[:32] or "other"
        stg = str(stage or "").strip()[:32]

    with session.lock:
        eff_scope = str(scope_label or "").strip()[:80]
        if not eff_scope and isinstance(session.active_scope, dict):
            eff_scope = str(session.active_scope.get("label") or "").strip()[:80]
        session._timeline_seq += 1
        public_item: dict[str, Any] = {
            "id": session._timeline_seq,
            "at": round(time.time(), 3),
            "source": str(source or "cli").strip()[:32] or "cli",
            "category": cat,
            "label": clean_label,
            "stage": stg,
            "scope_label": eff_scope,
            "delta": clean_delta,
            "focus_index": int(focus_index) if focus_index is not None else None,
            "focus_time": round(float(focus_time), 3) if focus_time is not None else None,
            "history_seq": int(history_seq) if history_seq is not None else None,
            "pre_history_seq": int(pre_history_seq) if pre_history_seq is not None else None,
            "milestone_id": str(milestone_id or ""),
        }
        stored = dict(public_item)
        if replace_key:
            stored["_replace_key"] = str(replace_key)
            prev = session.agent_timeline[-1] if session.agent_timeline else None
            same_key = prev is not None and prev.get("_replace_key") == stored["_replace_key"]
            distinct_step = prev is not None and (
                (
                    prev.get("history_seq") is not None
                    and stored.get("history_seq") is not None
                    and prev.get("history_seq") != stored.get("history_seq")
                )
                or (
                    bool(prev.get("milestone_id"))
                    and bool(stored.get("milestone_id"))
                    and prev.get("milestone_id") != stored.get("milestone_id")
                )
            )
            if same_key and not distinct_step:
                session.agent_timeline[-1] = stored
            else:
                session.agent_timeline.append(stored)
        else:
            session.agent_timeline.append(stored)
        session.agent_activity = dict(public_item)
        session.updated_at = time.time()
        persister = getattr(session, "persister", None)
        on_ws = getattr(session, "on_workspace_event", None)
        session_id = session.id
        project_id = session.project_id
        ts = session.updated_at

    if persister is not None:
        try:
            persister.schedule()
        except Exception:  # noqa: BLE001
            pass
    if on_ws is not None:
        try:
            on_ws(
                {
                    "type": "agent_activity",
                    "session_id": session_id,
                    "project_id": project_id,
                    "entry": dict(public_item),
                    "ts": ts,
                }
            )
        except Exception:  # noqa: BLE001
            pass
    return dict(public_item)


def save_persisted_agent_timeline(session: Session, output_dir: str | Path) -> bool:
    pdir = getattr(session, "project_dir", "") or None
    if not pdir and not (output_dir and session.media_path and session.media_key):
        return False
    with session.lock:
        cur_seq = int(session._timeline_seq)
        last_seq = int(getattr(session, "_last_persisted_timeline_seq", -1))
        if not session.agent_timeline or cur_seq == last_seq:
            return False
        rows = [dict(r) for r in session.agent_timeline]
        media_path = session.media_path
        media_key = session.media_key
    save_agent_timeline(
        output_dir,
        media_path,
        media_key,
        next_seq=cur_seq,
        items=rows,
        project_dir=pdir,
    )
    with session.lock:
        session._last_persisted_timeline_seq = cur_seq
    return True


def load_persisted_agent_timeline(session: Session, output_dir: str | Path) -> bool:
    pdir = getattr(session, "project_dir", "") or None
    if not pdir and not (output_dir and session.media_path and session.media_key):
        return False
    doc = load_agent_timeline(
        output_dir, session.media_path, session.media_key, project_dir=pdir
    )
    if doc is None or not doc.get("items"):
        return False
    items = [dict(raw) for raw in doc["items"] if isinstance(raw, dict)]
    if not items:
        return False
    with session.lock:
        session.agent_timeline = deque(
            items[-AGENT_TIMELINE_PERSIST_LIMIT:],
            maxlen=AGENT_TIMELINE_PERSIST_LIMIT,
        )
        max_item_id = max((int(it.get("id") or 0) for it in session.agent_timeline), default=0)
        session._timeline_seq = max(
            int(session._timeline_seq),
            int(doc.get("next_seq") or 0),
            max_item_id,
        )
        session.agent_activity = (
            dict(session.agent_timeline[-1]) if session.agent_timeline else None
        )
        session._last_persisted_timeline_seq = session._timeline_seq
    return True


def save_persisted_history(session: Session, output_dir: str | Path) -> bool:
    pdir = getattr(session, "project_dir", "") or None
    if not pdir and not (output_dir and session.media_path and session.media_key):
        return False
    history_saved = False
    need_history_save = False
    serialized: list[dict[str, Any]] = []
    next_seq = 0
    raw_cursor = -1
    tail_cursor = -1
    cur_seq = 0
    media_path = ""
    media_key = ""
    with session.lock:
        if session.history:
            cur_seq = session.current_history_seq()
            if (
                cur_seq != session._last_persisted_history_seq
                or session.history_cursor != session._last_persisted_history_cursor
            ):
                total = len(session.history)
                start = max(0, total - HISTORY_PERSIST_TAIL)
                serialized = [serialize_history_state(s) for s in session.history[start:]]
                next_seq = int(session._history_seq)
                raw_cursor = int(session.history_cursor)
                tail_cursor = max(0, raw_cursor - start)
                media_path = session.media_path
                media_key = session.media_key
                need_history_save = True
    if need_history_save:
        save_history_tail(
            output_dir,
            media_path,
            media_key,
            next_seq=next_seq,
            cursor=tail_cursor,
            items=serialized,
            project_dir=pdir,
        )
        with session.lock:
            session._last_persisted_history_seq = cur_seq
            session._last_persisted_history_cursor = raw_cursor
        history_saved = True
    timeline_saved = save_persisted_agent_timeline(session, output_dir)
    return history_saved or timeline_saved


def load_persisted_history(session: Session, output_dir: str | Path) -> bool:
    pdir = getattr(session, "project_dir", "") or None
    if not pdir and not (output_dir and session.media_path and session.media_key):
        return False
    history_loaded = False
    doc = load_history_tail(
        output_dir, session.media_path, session.media_key, project_dir=pdir
    )
    if doc is not None and doc.get("items"):
        items = [deserialize_history_state(raw) for raw in doc["items"]]
        if items:
            cursor = max(0, min(int(doc.get("cursor", len(items) - 1)), len(items) - 1))
            with session.lock:
                session._history_seq = max(session._history_seq, int(doc.get("next_seq") or 0))
                for st in items:
                    if st.seq <= 0:
                        st.seq = session._next_history_seq()
                    else:
                        session._history_seq = max(session._history_seq, st.seq)

                live_digest = _state_digest(
                    cues=session.review_cues,
                    translations=session.translations,
                    uncertain=session.uncertain,
                    chapters=session.chapters,
                )
                cur_state = items[cursor]
                cursor_digest = _state_digest(
                    cues=cur_state.cues,
                    translations=cur_state.translations,
                    uncertain=cur_state.uncertain,
                    chapters=cur_state.chapters,
                )
                if live_digest != cursor_digest:
                    # 工作区比 .history.json 更新（如异常退出）：保留恢复的历史链，并追加当前实时状态
                    items = items[: cursor + 1]
                    live_state = session._state(
                        "恢复上次自动保存",
                        seq=session._next_history_seq(),
                        actor="system",
                        category="autosave_reconcile",
                    )
                    items.append(live_state)
                    cursor = len(items) - 1

                session.history = items
                session.history_cursor = cursor
                session._last_persisted_history_seq = session.current_history_seq()
                session._last_persisted_history_cursor = cursor
            history_loaded = True
    timeline_loaded = load_persisted_agent_timeline(session, output_dir)
    return history_loaded or timeline_loaded
