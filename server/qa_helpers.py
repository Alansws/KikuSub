"""质检路由（`routes_qa.py` 与 `routes_qa_v2.py`）共享的公开辅助函数。

遵守架构红线 P3/P4：本模块严禁导入任何 `routes_*`，仅依赖 `core/*` 与
`server/{payloads,deps,errors,sessions}`。
"""

from __future__ import annotations

from fastapi import HTTPException, Request

from core import glossary as glossary_store
from core import handoff as handoff_store
from core import timeline_qa
from core.subtitles import SubtitleCue

from .deps import media_path as resolve_media_path
from .payloads import _output_dir, garble_state, is_qa_detached
from .sessions import Session


def media_path_or_empty(request: Request, session: Session) -> str:
    """安全解析会话绑定媒体路径；未绑定媒体时返回空字符串而不抛异常。"""
    if not session.media_id:
        return ""
    try:
        return str(request.app.state.media.get(session.media_id).path)
    except Exception:
        return ""


def is_detached(session: Session, media_path: str | None = None) -> bool:
    return is_qa_detached(session, media_path)


def filter_qa_items(items: list[dict], start_s: float, end_s: float) -> list[dict]:
    lo = float(start_s)
    hi = float(end_s)
    out: list[dict] = []
    for item in items:
        it_s = float(item.get("start", 0.0) or 0.0)
        it_e = float(item.get("end", it_s) or it_s)
        if it_e > lo and it_s < hi:
            out.append(item)
    return out


def session_fps(request: Request, session: Session) -> float:
    """读取会话绑定媒体的视频帧率；纯导入 SRT、纯音频或未知帧率回退 24.0。"""
    if session.media_id:
        try:
            info = request.app.state.media.get(session.media_id)
            fps = float(getattr(info, "video_fps", 0.0) or 0.0)
            if fps > 0.0:
                return fps
        except Exception:
            pass
    return 24.0


def active_translation_track(session: Session):
    """当前译文轨：与 routes_glossary.py 同口径（zh-Hans 优先，其次字母序首个）。"""
    if "zh-Hans" in session.translations:
        return session.translations["zh-Hans"]
    if session.translations:
        return session.translations[sorted(session.translations.keys())[0]]
    return None


def translation_track_for_lang(session: Session, lang: str):
    target = str(lang or "zh-Hans").strip() or "zh-Hans"
    return session.translations.get(target)


def load_session_glossary(request: Request, session: Session) -> list[glossary_store.GlossaryEntity]:
    scope_name = str(getattr(session, "glossary_scope", "") or "").strip().lower()
    if scope_name not in glossary_store.SCOPES:
        scope_name = "series"
    mpath = resolve_media_path(request, session)
    return glossary_store.load_entities(_output_dir(request), mpath, scope=scope_name)


def load_session_glossary_summary(request: Request, session: Session) -> dict:
    """读取当前作用域词表并统一通过 `core.glossary.missing_target_canonicals` 计算缺译名。"""
    entities = load_session_glossary(request, session)
    missing = glossary_store.missing_target_canonicals(entities)
    is_sensitive = getattr(session, "mode", "standard") == "sensitive"
    summary: dict = {
        "entities": entities,
        "missing_target_count": len(missing),
    }
    if not is_sensitive:
        summary["missing_target_canonicals"] = missing
    return summary


def slice_cues_for_scope(
    session: Session,
    scope: dict | None,
) -> tuple[list[SubtitleCue], list[int], list[SubtitleCue] | None]:
    """按作用域切片主稿、1-based 全局条号映射及副稿字幕。"""
    cues = list(session.review_cues)
    if scope is not None:
        if scope.get("cue_from") is not None and scope.get("cue_to") is not None:
            lo = max(0, int(scope["cue_from"]) - 1)
            hi = min(len(cues) - 1, int(scope["cue_to"]) - 1)
            if hi >= lo and cues:
                index_map = list(range(lo + 1, hi + 2))
                scoped_cues = cues[lo : hi + 1]
            else:
                index_map = []
                scoped_cues = []
        else:
            index_map = []
            scoped_cues = []
    else:
        index_map = list(range(1, len(cues) + 1))
        scoped_cues = cues

    alt = session.alt_review
    scoped_alt_cues: list[SubtitleCue] | None = None
    if alt is not None and alt.cues:
        if scope is not None:
            s_lo = float(scope["start"])
            s_hi = float(scope["end"])
            scoped_alt_cues = [
                c for c in alt.cues if float(c.end) > s_lo and float(c.start) < s_hi
            ]
        else:
            scoped_alt_cues = list(alt.cues)

    return scoped_cues, index_map, scoped_alt_cues


def rescued_ranges(request: Request, session: Session) -> list[tuple[float, float]]:
    """合并已写回的急救/重识区间（严格排除 dry_run 与被拒重识）。"""
    out: list[tuple[float, float]] = list(garble_state(request, session)["rescued_ranges"])
    for att in getattr(session, "recent_attempts", None) or []:
        if not isinstance(att, dict):
            continue
        if str(att.get("kind") or "") != "retry":
            continue
        details = att.get("details") if isinstance(att.get("details"), dict) else {}
        if str(details.get("apply") or "") != "replace_range":
            continue
        if details.get("rejected_reason"):
            continue
        raw_cnt = details.get("cues") if details.get("cues") is not None else details.get("cue_count")
        try:
            cue_cnt = int(raw_cnt or 0)
        except (TypeError, ValueError):
            cue_cnt = 0
        if cue_cnt <= 0:
            continue
        try:
            s0 = float(att.get("start", 0.0))
            s1 = float(att.get("end", s0))
        except (TypeError, ValueError):
            continue
        out.append((s0, s1))
    return out


def handoff_ranges(request: Request, session: Session) -> list[tuple[float, float]]:
    mpath = resolve_media_path(request, session)
    if not mpath:
        return []
    try:
        items = handoff_store.load_handoffs(_output_dir(request), mpath)
    except Exception:  # noqa: BLE001
        return []
    ranges: list[tuple[float, float]] = []
    for it in items or []:
        if not isinstance(it, dict):
            continue
        try:
            s0 = float(it.get("start", 0.0))
            s1 = float(it.get("end", s0))
        except (TypeError, ValueError):
            continue
        ranges.append((s0, s1))
    return ranges


def evaluate_session_timeline(
    request: Request,
    session: Session,
    *,
    preset: str = "dlsite",
    scope: dict | None = None,
) -> tuple[list[dict], float]:
    cues = list(session.review_cues)
    fps = session_fps(request, session)
    track = active_translation_track(session)
    translations = (
        list(track.texts)
        if (track is not None and len(track.texts) == len(cues))
        else None
    )
    target_lang = str(track.lang) if track is not None else "zh-Hans"
    glossary_entities = load_session_glossary(request, session)
    issues = timeline_qa.evaluate_timeline_qa(
        cues,
        translations=translations,
        target_lang=target_lang,
        fps=fps,
        preset=preset,
        glossary_entities=glossary_entities,
    )
    if scope is not None:
        issues = filter_qa_items(issues, scope["start"], scope["end"])
    return issues, fps


def translation_summary_for_lang(
    session: Session,
    lang: str,
    scope: dict | None = None,
) -> tuple[dict, list[dict]]:
    """按作用域切片统计译文完整度与过期数，并返回供 `lint_translation_items` 使用的行列表。"""
    target_lang = str(lang or "zh-Hans").strip() or "zh-Hans"
    cues = list(session.review_cues)
    total_cues = len(cues)
    if (
        isinstance(scope, dict)
        and scope.get("cue_from") is not None
        and scope.get("cue_to") is not None
    ):
        lo = max(0, int(scope["cue_from"]) - 1)
        hi = min(total_cues - 1, int(scope["cue_to"]) - 1)
    else:
        lo = 0
        hi = total_cues - 1
    in_scope_total = max(0, hi - lo + 1) if total_cues > 0 else 0

    track = translation_track_for_lang(session, target_lang)
    if track is None:
        summary = {
            "lang": target_lang,
            "track_exists": False,
            "total_cues": in_scope_total,
            "translated_count": 0,
            "missing_count": in_scope_total,
            "stale_count": 0,
            "skipped": False,
        }
        return summary, []

    texts = list(track.texts)
    stale_indices = session.stale_translation(target_lang)
    translated_count = 0
    missing_count = 0
    lint_items: list[dict] = []
    for idx in range(lo, hi + 1):
        val = str(texts[idx] or "").strip() if idx < len(texts) else ""
        if val:
            translated_count += 1
            lint_items.append(
                {
                    "i": idx + 1,
                    "before": str(cues[idx].text or "") if idx < len(cues) else "",
                    "after": val,
                }
            )
        else:
            missing_count += 1
    stale_count = sum(1 for s_idx in stale_indices if isinstance(s_idx, int) and lo <= s_idx <= hi)
    summary = {
        "lang": target_lang,
        "track_exists": True,
        "total_cues": in_scope_total,
        "translated_count": translated_count,
        "missing_count": missing_count,
        "stale_count": stale_count,
        "skipped": False,
    }
    return summary, lint_items
