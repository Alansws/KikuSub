"""共享依赖：会话标识。

**为什么是请求头而不是 cookie**：渲染进程用 `file://` 加载（打包后），
对 `http://127.0.0.1` 的请求属于跨源，浏览器默认不发送 cookie
（`credentials: 'same-origin'`），会话就会每次新建一个——表现为「刚写入的字幕
下一次请求就没了」。所以改由客户端生成 id 并通过 `X-Kikusub-Session` 头带上。

cookie 仍然保留作为兜底：万一将来从 http:// 同源页面访问，两种方式都能用。
"""

from __future__ import annotations

from pathlib import Path
from urllib.parse import unquote

from fastapi import HTTPException, Request, Response

from core import chapters as chapter_store
from core import settings as settings_store
from core.dual_scope import format_clock

from .errors import ApiError
from .payloads import _output_dir
from .sessions import Session, SessionStore

SESSION_COOKIE = "kikusub_sid"
SESSION_HEADER = "x-kikusub-session"
PROJECT_HEADER = "x-kikusub-project"
ACTOR_HEADER = "x-kikusub-actor"
ACTOR_LABEL_HEADER = "x-kikusub-actor-label"


def session_store(request: Request) -> SessionStore:
    return request.app.state.sessions


def peek_request_project(request: Request) -> Session | None:
    """只读探测请求对应的工程/会话（严禁隐式创建会话，供日志中间件使用）。"""
    store = getattr(request.app.state, "projects", None) or getattr(
        request.app.state, "sessions", None
    )
    if store is None or not hasattr(store, "peek"):
        return None
    pid = (request.headers.get(PROJECT_HEADER) or "").strip()
    if pid:
        return store.peek(pid)
    sid = (
        request.headers.get(SESSION_HEADER) or ""
    ).strip() or request.cookies.get(SESSION_COOKIE)
    if sid:
        return store.peek(sid)
    runtime = getattr(request.app.state, "runtime", None)
    active_pid = (
        getattr(runtime, "active_project_id", "") if runtime is not None else ""
    ) or getattr(store, "active_project_id", "")
    if active_pid:
        return store.peek(active_pid)
    return None


def get_session(request: Request, response: Response) -> Session:
    store = session_store(request)
    pid = (request.headers.get(PROJECT_HEADER) or "").strip()
    if pid:
        found = store.get(pid)
        if found is None:
            raise ApiError("PROJECT_NOT_FOUND", message=f"工程不存在或未登记：{pid}")
        request.state.session = found
        return found

    sid = (request.headers.get(SESSION_HEADER) or "").strip() or request.cookies.get(SESSION_COOKIE)
    if sid:
        if hasattr(store, "get_or_create_ephemeral"):
            session = store.get_or_create_ephemeral(sid)
        else:
            session = store.get(sid)
    else:
        runtime = getattr(request.app.state, "runtime", None)
        active_pid = (
            getattr(runtime, "active_project_id", "") if runtime is not None else ""
        ) or getattr(store, "active_project_id", "")
        active = store.get(active_pid) if active_pid else None
        if active is not None:
            session = active
        elif hasattr(store, "get_or_create_ephemeral"):
            session = store.get_or_create_ephemeral(None)
        else:
            session = store.get(None)

    # 只有「非外部 Actor（桌面端 GUI 自身）带着已有 id 回来」才算 App 的活跃会话；
    if sid and sid == session.id and not request_actor(request):
        runtime = getattr(request.app.state, "runtime", None)
        if runtime is not None:
            runtime.note_session(session.id)
    if not sid:
        response.set_cookie(
            SESSION_COOKIE,
            session.id,
            httponly=True,
            samesite="lax",
            path="/",
        )
    # 供中间件在写操作完成后兜底记录外部 Actor 活动态
    request.state.session = session
    return session


def request_actor(request: Request) -> str:
    """读取请求来源标识（例如 CLI 附带的 ``X-Kikusub-Actor: cli``）。"""
    return (request.headers.get(ACTOR_HEADER) or "").strip().lower()


def actor_label(request: Request) -> str:
    """读取 ``X-Kikusub-Actor-Label``（百分号编码的 UTF-8 短标签）。

    HTTP 头只能装 latin-1，所以中文标签必须先 ``quote()`` 再放进去（CLI 侧
    ``Client.request(actor_label=…)`` 就是这么做的）。这里统一解码：纯 ASCII
    标签解码后原样不变，历史调用方不受影响。
    """
    raw = (request.headers.get(ACTOR_LABEL_HEADER) or "").strip()
    if not raw:
        return ""
    try:
        return unquote(raw).strip()[:120]
    except Exception:  # noqa: BLE001 - 解不开就按原样用，不能挡住记活动
        return raw[:120]


def note_actor_activity(
    request: Request,
    session: Session,
    label: str,
    *,
    category: str = "",
    stage: str = "",
    scope_label: str = "",
    delta: str = "",
    replace_key: str = "",
    focus_index: int | None = None,
    focus_time: float | None = None,
    milestone_id: str = "",
) -> dict | None:
    """仅当请求携带外部 Actor 请求头时记录活动态，不干扰前端自身操作。"""
    actor = request_actor(request)
    if not actor:
        return None
    header_label = actor_label(request)
    effective_label = (label or header_label or "外部操作").strip()[:120]
    request.state.activity_noted = True
    pre_seq = getattr(request.state, "pre_history_seq", None)
    pre_rev = getattr(request.state, "pre_workspace_rev", None)
    cur_seq = session.current_history_seq()
    history_seq = cur_seq if (cur_seq and (pre_seq is None or cur_seq != pre_seq)) else None
    from .chapter_leases import extract_lease_token

    effective_ms = milestone_id or session.consume_pending_auto_milestone(pre_rev, key=extract_lease_token(request))
    return session.note_activity(
        source=actor,
        label=effective_label,
        category=category,
        stage=stage,
        scope_label=scope_label,
        delta=delta,
        path=request.url.path,
        replace_key=replace_key,
        focus_index=focus_index,
        focus_time=focus_time,
        history_seq=history_seq,
        pre_history_seq=pre_seq,
        milestone_id=effective_ms,
    )


def media_path(request: Request, session: Session) -> str:
    """当前会话绑定的媒体绝对路径；没绑定/已被移走时返回空串。

    证据接口、第二版同步、导出提示都要同一个口径，避免各路由各写一份。
    """
    if session.media_id:
        try:
            return str(request.app.state.media.get(session.media_id).path)
        except Exception:  # noqa: BLE001 - 媒体被移走时退回 session.media_path
            pass
    return str(session.media_path or "")


def settings_path(request: Request) -> Path:
    """settings.json 的实际路径：优先取测试/嵌入方注入的 `app.state.settings_path`。

    原先 `routes_ai` / `routes_settings` / `routes_export` 各自复制了一份同名函数，
    三份实现必须永远一致（见 docs/contracts/engineering-practice.md「重复实现」）。
    """
    return Path(getattr(request.app.state, "settings_path", settings_store.SETTINGS_PATH))


def media_duration(request: Request | None, session: Session) -> float:
    """当前绑定媒体的时长（秒）；取不到时按字幕末句或章节末点兜底。"""
    if request is not None and session.media_id:
        try:
            info = request.app.state.media.get(session.media_id)
            dur = float(getattr(info, "duration", 0.0) or 0.0)
            if dur > 0:
                return dur
        except Exception:  # noqa: BLE001
            pass
    cue_max = max((float(c.end) for c in (session.review_cues or [])), default=0.0)
    ch_max = max(
        (float(m.end if m.end is not None else m.start) for m in (session.chapters or [])),
        default=0.0,
    )
    return max(cue_max, ch_max)


def _ensure_chapters_synced(request: Request | None, session: Session, duration: float) -> None:
    if request is None or not session.media_path or session.chapters_dir:
        return
    out_dir = _output_dir(request)
    session.sync_chapters(
        media_path=session.media_path,
        output_dir=out_dir,
        duration=duration,
    )


def _cues_in_time_window(
    session: Session,
    start: float,
    end: float | None,
    *,
    owner_start_only: bool = False,
) -> tuple[int | None, int | None, int]:
    cues = session.review_cues
    if not cues:
        return None, None, 0
    s0 = float(start)
    s1 = float(end) if end is not None else float("inf")
    if owner_start_only:
        hits = [
            pos
            for pos, cue in enumerate(cues, start=1)
            if s0 <= float(cue.start) < s1
        ]
    else:
        hits = [
            pos
            for pos, cue in enumerate(cues, start=1)
            if float(cue.end) > s0 and float(cue.start) < s1
        ]
    if not hits:
        return None, None, 0
    return hits[0], hits[-1], len(hits)


def resolve_scope(
    session: Session,
    *,
    request: Request | None = None,
    chapter: str | None = None,
    from_time: float | None = None,
    to_time: float | None = None,
    from_index: int | None = None,
    to_index: int | None = None,
    all_scopes: bool = False,
    use_active_scope: bool = True,
) -> dict | None:
    """统一作用域解析器：按章节名/ID、时间区间、条号区间或会话 active_scope 解析范围。"""
    if all_scopes:
        return None

    duration = media_duration(request, session)
    _ensure_chapters_synced(request, session, duration)

    chapter_q = str(chapter or "").strip()
    if chapter_q:
        try:
            ch = chapter_store.find_chapter(session.chapters, chapter_q, duration)
        except ValueError as exc:
            raise HTTPException(status_code=422, detail=str(exc)) from exc
        cue_from, cue_to, cue_count = _cues_in_time_window(
            session, ch["start"], ch["end"], owner_start_only=True
        )
        return {
            "kind": "chapter",
            "source": "explicit",
            "chapter_id": ch["id"],
            "label": ch["title"],
            "start": ch["start"],
            "end": ch["end"],
            "start_tc": ch["start_tc"],
            "end_tc": ch["end_tc"],
            "range_tc": ch["range_tc"],
            "cue_from": cue_from,
            "cue_to": cue_to,
            "cue_count": cue_count,
        }

    if from_time is not None or to_time is not None:
        s0 = max(0.0, float(from_time or 0.0))
        if to_time is not None:
            s1 = float(to_time)
        elif duration > s0:
            s1 = duration
        else:
            s1 = max(
                s0 + 1.0,
                max((float(c.end) for c in session.review_cues), default=s0 + 1.0),
            )
        if s1 <= s0:
            raise HTTPException(status_code=422, detail=f"时间范围不合法：{s0:.2f}s – {s1:.2f}s")
        s0_r = round(s0, 3)
        s1_r = round(s1, 3)
        cue_from, cue_to, cue_count = _cues_in_time_window(session, s0_r, s1_r)
        start_tc = format_clock(s0_r)
        end_tc = format_clock(s1_r)
        return {
            "kind": "range",
            "source": "explicit",
            "chapter_id": "",
            "label": f"{start_tc}–{end_tc}",
            "start": s0_r,
            "end": s1_r,
            "start_tc": start_tc,
            "end_tc": end_tc,
            "range_tc": f"{start_tc}–{end_tc}",
            "cue_from": cue_from,
            "cue_to": cue_to,
            "cue_count": cue_count,
        }

    if from_index is not None or to_index is not None:
        total = len(session.review_cues)
        if total == 0:
            raise ApiError("SESSION_NO_CUES")
        first = max(1, int(from_index or 1))
        last = min(total, int(to_index)) if to_index is not None else total
        if first > last:
            raise HTTPException(
                status_code=422, detail=f"条号范围不合法：第 {first}–{last} 条（共 {total} 条）"
            )
        s0_r = round(float(session.review_cues[first - 1].start), 3)
        s1_r = round(float(session.review_cues[last - 1].end), 3)
        start_tc = format_clock(s0_r)
        end_tc = format_clock(s1_r)
        return {
            "kind": "indices",
            "source": "explicit",
            "chapter_id": "",
            "label": f"#{first}–#{last}",
            "start": s0_r,
            "end": s1_r,
            "start_tc": start_tc,
            "end_tc": end_tc,
            "range_tc": f"{start_tc}–{end_tc}",
            "cue_from": first,
            "cue_to": last,
            "cue_count": last - first + 1,
        }

    if use_active_scope:
        get_scope = getattr(session, "get_active_scope", None)
        active = get_scope() if callable(get_scope) else getattr(session, "active_scope", None)
        if isinstance(active, dict):
            s0_r = round(float(active.get("start") or 0.0), 3)
            s1_r = round(float(active.get("end") or 0.0), 3)
            kind = str(active.get("kind") or "")
            cue_from, cue_to, cue_count = _cues_in_time_window(
                session, s0_r, s1_r, owner_start_only=(kind == "chapter")
            )
            start_tc = str(active.get("start_tc") or format_clock(s0_r))
            end_tc = str(active.get("end_tc") or format_clock(s1_r))
            return {
                **active,
                "source": "active_scope",
                "start": s0_r,
                "end": s1_r,
                "start_tc": start_tc,
                "end_tc": end_tc,
                "range_tc": f"{start_tc}–{end_tc}",
                "cue_from": cue_from,
                "cue_to": cue_to,
                "cue_count": cue_count,
            }

    return None


def chapter_for_time(
    request: Request | None, session: Session, start: float, end: float
) -> tuple[str, str]:
    """返回区间最匹配的 (chapter_id, chapter_title)，未匹配时返回 ('', '')。"""
    duration = media_duration(request, session)
    _ensure_chapters_synced(request, session, duration)
    hit = chapter_store.chapter_for_interval(session.chapters, start, end, duration)
    if not hit:
        return "", ""
    return str(hit.get("id") or ""), str(hit.get("title") or "")
