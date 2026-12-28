"""疑难句协同工作流（v2）核心业务逻辑（2026-12-20）。

承载加锁 + 50 步统一基线建档的读写、富列表组装（含敏感模式硬脱敏）、
全校验原子批改（all-or-nothing）、以及聚窗切音（L/R 拆声道 + 归一化）。
"""

from __future__ import annotations

import copy
import secrets
import time
from pathlib import Path
from typing import Any, Sequence

from fastapi import HTTPException

from core.audio_clip import (
    AGENT_WAV_SAMPLE_RATE,
    AudioClipError,
    ClipRange,
    extract_wav_variants,
    infer_output_channel_mode,
    plan_clip_range,
    probe_audio_channels,
)
from core.vocals_clip import (
    MAX_VOCALS_SPAN_S,
    VocalsClipError,
    VocalsSource,
    VocalsUnavailableError,
    find_full_track_vocals_cache,
    resolve_vocals_source,
    shift_clip_for_source,
)
from core.glossary import load_entities
from core.review_flags import (
    _UNSET,
    FLAG_STATUSES,
    UncertainFlag,
    build_context_windows,
    cluster_flag_windows,
    fresh_id_for,
    normalize_flags,
    toggle_flag,
    update_flag_meta,
)
from core.sensitive import MODE_SENSITIVE
from core.subtitles import SubtitleCue, format_srt_timestamp
from core.translation_style import (
    load_store as load_style_store,
    profiles_in_scope,
    resolve_scoped_term_prefs,
    select_for_batch,
)

from .translation_track import TranslationTrack


def _by_status_counts(flags: Sequence[dict]) -> dict[str, int]:
    counts = {"open": 0, "reviewed": 0, "needs_human": 0}
    for item in flags:
        st = str(item.get("status") or "open")
        counts[st if st in counts else "open"] += 1
    return counts


def _primary_track(session) -> TranslationTrack | None:
    if not getattr(session, "translations", None):
        return None
    if "zh-Hans" in session.translations:
        return session.translations["zh-Hans"]
    return next(iter(session.translations.values()), None)


def _b_text_for_range(session, start: float, end: float) -> str:
    alt = getattr(session, "alt_review", None)
    cues = getattr(alt, "cues", None) if alt is not None else None
    if not cues:
        return ""
    hits = [
        str(c.text or "").strip()
        for c in cues
        if float(c.end) > float(start) and float(c.start) < float(end) and str(c.text or "").strip()
    ]
    return " ".join(hits).strip()


def _redact_flag(item: dict) -> dict:
    return {
        "id": item.get("id", ""),
        "start": item.get("start", 0.0),
        "end": item.get("end", 0.0),
        "status": item.get("status", "open"),
        "at": item.get("at", 0.0),
    }


def _align_track(track: TranslationTrack, n: int) -> None:
    while len(track.texts) < n:
        track.texts.append("")
    while len(track.base) < n:
        track.base.append("")
    while len(track.ai_initial) < n:
        track.ai_initial.append("")
    while len(track.ai_initial_base) < n:
        track.ai_initial_base.append("")


def set_uncertain(
    session,
    cue_ids: list[str],
    *,
    label: str = "",
    record: bool = True,
) -> list[dict]:
    """按 id 列表整组替换疑难标记，保留已有条目的 v2 元数据。"""
    with session.lock:
        from .chapter_leases import assert_session_writable

        assert_session_writable(session, "uncertain")
        wanted = {str(cue_id or "") for cue_id in cue_ids}
        wanted.discard("")
        by_id = {cue.id: cue for cue in session.review_cues}
        existing_by_id = {str(item.get("id") or ""): item for item in session.uncertain}
        kept: list[dict] = []
        now = time.time()
        for cue_id in wanted:
            cue = by_id.get(cue_id)
            if cue is None:
                continue
            prev = existing_by_id.get(cue_id)
            if prev is not None:
                kept.append(
                    UncertainFlag(
                        id=cue.id,
                        start=cue.start,
                        end=cue.end,
                        text=cue.text,
                        at=float(prev.get("at") or now),
                        note=str(prev.get("note") or ""),
                        status=str(prev.get("status") or "open"),
                        agent_note=str(prev.get("agent_note") or ""),
                        diff=prev.get("diff"),
                    ).to_dict()
                )
            else:
                kept.append(
                    UncertainFlag(
                        id=cue.id,
                        start=cue.start,
                        end=cue.end,
                        text=cue.text,
                        at=now,
                    ).to_dict()
                )
        if record:
            session._ensure_baseline()
        session.uncertain = normalize_flags(kept)
        session._persist_uncertain()
        if record:
            session._record((label or "更新疑难句标记").strip()[:120])
            session.bump("cues")
        else:
            session.updated_at = time.time()
        return copy.deepcopy(session.uncertain)


def toggle_uncertain(
    session,
    index: int,
    *,
    on: bool | None = None,
    label: str = "",
    note: str | None = None,
    status: str | None = None,
) -> list[dict] | None:
    """切换某一句的疑难标记；越界返回 ``None``。"""
    with session.lock:
        from .chapter_leases import assert_session_writable

        assert_session_writable(session, "uncertain")
        if not 0 <= index < len(session.review_cues):
            return None
        cue = session.review_cues[index]
        session._ensure_baseline()
        was = cue.id in {item.get("id") for item in session.uncertain}
        session.uncertain = toggle_flag(
            session.uncertain,
            cue,
            on=on,
            at=time.time(),
            note=_UNSET if note is None else note,
            status=_UNSET if status is None else status,
        )
        now = cue.id in {item.get("id") for item in session.uncertain}
        verb = "标记为疑难句" if now else "取消疑难标记"
        default_label = f"{verb}：第 {index + 1} 句" if was != now else "刷新疑难标记"
        session._record(
            (label or default_label).strip()[:120],
            coalesce=f"uncertain:{cue.id}" if was == now else "",
        )
        session._persist_uncertain()
        session.bump("cues")
        return copy.deepcopy(session.uncertain)


def patch_uncertain_flag(
    session,
    cue_id: str,
    *,
    note: Any = _UNSET,
    status: Any = _UNSET,
    agent_note: Any = _UNSET,
    label: str = "",
) -> list[dict]:
    """局部更新已打旗标的备注或状态；无实际变更时不压空历史。"""
    target_id = str(cue_id or "").strip()
    with session.lock:
        from .chapter_leases import assert_session_writable

        assert_session_writable(session, "uncertain")
        if not any(c.id == target_id for c in session.review_cues):
            raise HTTPException(status_code=404, detail="这句字幕不在当前表里")
        if not any(item.get("id") == target_id for item in session.uncertain):
            raise HTTPException(status_code=422, detail="这句字幕尚未标记为疑难句")
        if status is not _UNSET and str(status or "").strip() not in FLAG_STATUSES:
            raise HTTPException(status_code=422, detail=f"无效的疑难句状态：{status}")

        updated = update_flag_meta(
            session.uncertain,
            target_id,
            note=note,
            status=status,
            agent_note=agent_note,
        )
        if updated == session.uncertain:
            return copy.deepcopy(session.uncertain)

        session._ensure_baseline()
        session.uncertain = updated
        session._record(
            (label or "更新疑难句备注").strip()[:120],
            coalesce=f"uncertain:{target_id}",
        )
        session._persist_uncertain()
        session.bump("cues")
        return copy.deepcopy(session.uncertain)


def batch_update_uncertain(
    session,
    cue_ids: Sequence[str],
    *,
    on: bool = True,
    note: Any = _UNSET,
    status: Any = _UNSET,
    label: str = "",
) -> dict:
    """原子批量标记、取消标记或更新疑难句备注（整批仅占 1 步历史）。"""
    with session.lock:
        from .chapter_leases import assert_session_writable

        assert_session_writable(session, "uncertain")
        by_id = {cue.id: cue for cue in session.review_cues}
        valid_ids: list[str] = []
        seen: set[str] = set()
        for raw_id in cue_ids or ():
            cid = str(raw_id or "").strip()
            if cid and cid in by_id and cid not in seen:
                seen.add(cid)
                valid_ids.append(cid)
        if not valid_ids:
            raise HTTPException(status_code=422, detail="没有有效的字幕条目")

        valid_set = set(valid_ids)
        if on:
            if status is not _UNSET and str(status or "").strip() not in FLAG_STATUSES:
                raise HTTPException(status_code=422, detail=f"无效的疑难句状态：{status}")
            now = time.time()
            existing_by_id = {str(item.get("id") or ""): item for item in session.uncertain}
            next_flags = [
                copy.deepcopy(item)
                for item in session.uncertain
                if str(item.get("id") or "") not in valid_set
            ]
            for cid in valid_ids:
                cue = by_id[cid]
                prev = existing_by_id.get(cid)
                if prev is None:
                    next_flags.append(
                        UncertainFlag(
                            id=cue.id,
                            start=cue.start,
                            end=cue.end,
                            text=cue.text,
                            at=now,
                            note="" if note is _UNSET else str(note or ""),
                            status="open" if status is _UNSET else str(status or "open").strip(),
                        ).to_dict()
                    )
                else:
                    updated_item = copy.deepcopy(prev)
                    if note is not _UNSET:
                        updated_item["note"] = str(note or "")
                    if status is not _UNSET:
                        updated_item["status"] = str(status or "open").strip()
                    next_flags.append(updated_item)
        else:
            next_flags = [
                copy.deepcopy(item)
                for item in session.uncertain
                if str(item.get("id") or "") not in valid_set
            ]

        normalized = normalize_flags(next_flags)
        if normalized != session.uncertain:
            session._ensure_baseline()
            session.uncertain = normalized
            default_label = (
                f"批量标记 {len(valid_ids)} 句为疑难句"
                if on
                else f"批量取消 {len(valid_ids)} 句疑难标记"
            )
            coalesce = f"uncertain:batch:{','.join(sorted(valid_ids))}" if on else ""
            session._record((label or default_label).strip()[:120], coalesce=coalesce)
            session._persist_uncertain()
            session.bump("cues")

        return {
            "updated": len(valid_ids),
            "flagged": bool(on),
            "cue_ids": valid_ids,
            "count": len(session.uncertain),
            "uncertain": copy.deepcopy(session.uncertain),
        }


def accept_reviewed_flags(session, *, label: str = "验收已复核疑难句") -> dict:
    """一键清除所有 ``status == 'reviewed'`` 的绿旗，保留黄旗与红旗。"""
    with session.lock:
        from .chapter_leases import assert_session_writable

        assert_session_writable(session, "uncertain")
        kept = [item for item in session.uncertain if item.get("status") != "reviewed"]
        removed = len(session.uncertain) - len(kept)
        if removed == 0:
            return {
                "removed": 0,
                "remaining": len(session.uncertain),
                "by_status": _by_status_counts(session.uncertain),
                "uncertain": copy.deepcopy(session.uncertain),
            }
        session._ensure_baseline()
        session.uncertain = normalize_flags(kept)
        session._record((label or f"验收 {removed} 条已复核疑难句").strip()[:120])
        session._persist_uncertain()
        session.bump("cues")
        return {
            "removed": removed,
            "remaining": len(session.uncertain),
            "by_status": _by_status_counts(session.uncertain),
            "uncertain": copy.deepcopy(session.uncertain),
        }


def _active_style_summary(cue_texts: Sequence[str] = (), *, profile_id: str | None = None) -> dict:
    store = load_style_store()
    active_id = str(profile_id or store.get("active_profile") or "default")
    profiles = store.get("profiles") or []
    profile = next((p for p in profiles if p.get("id") == active_id), None)
    if profile is None and profiles:
        profile = profiles[0]
    if not isinstance(profile, dict):
        return {
            "profile_id": active_id,
            "profile_name": "",
            "inherit_default": False,
            "banned_zh": [],
            "forbid_mid_ellipsis": False,
            "rules": "",
            "term_prefs": [],
            "examples": [],
        }
    resolved_id = str(profile.get("id") or active_id)
    scope = profiles_in_scope(store, resolved_id)
    term_prefs = [
        {
            "jp": str(row.get("jp") or ""),
            "prefer": str(row.get("prefer") or ""),
            "avoid": list(row.get("avoid") or []),
        }
        for row in resolve_scoped_term_prefs(store, resolved_id)
    ]
    selection = select_for_batch(
        list(cue_texts),
        profile=resolved_id,
        max_total=8,
        max_chars=1200,
    )
    examples = [
        {
            "jp": str(ex.get("jp") or ""),
            "bad_zh": str(ex.get("bad_zh") or ""),
            "good_zh": str(ex.get("good_zh") or ""),
            "reason": str(ex.get("reason") or ""),
            "pinned": bool(ex.get("pinned", False)),
        }
        for ex in (selection.get("examples") or [])
    ]
    forbid_mid_ellipsis = any(
        bool(p.get("forbid_mid_ellipsis"))
        for p in profiles
        if p.get("id") in scope
    )
    return {
        "profile_id": resolved_id,
        "profile_name": str(profile.get("name") or ""),
        "inherit_default": bool(profile.get("inherit_default", False)),
        "banned_zh": list(selection.get("banned_zh") or []),
        "forbid_mid_ellipsis": forbid_mid_ellipsis,
        "rules": str(profile.get("rules") or profile.get("notes") or profile.get("description") or "")[:800],
        "term_prefs": term_prefs,
        "examples": examples,
    }


def enrich_uncertain_list(
    session,
    *,
    status: str = "all",
    with_context: int = 0,
    include_rules: bool = False,
    chapter: str = "",
    from_i: int | None = None,
    to_i: int | None = None,
    sensitive: bool | None = None,
    output_dir: str | Path | None = None,
    media_path: str | Path | None = None,
    collection_id: str = "",
    style_profile: str | None = None,
) -> dict:
    """组装疑难句富列表；敏感模式下严格脱敏正文、备注、上下文与规则正文。"""
    with session.lock:
        is_sensitive = (
            bool(sensitive)
            if sensitive is not None
            else getattr(session, "mode", "standard") == MODE_SENSITIVE
        )
        flags = copy.deepcopy(session.uncertain)
        cues = list(session.review_cues)
        track = _primary_track(session)
        chapters = list(getattr(session, "chapters", []) or [])
        sess_media = str(getattr(session, "media_path", "") or "")
        alt_media = str(media_path or getattr(session, "uncertain_media", "") or "")
        sess_out_dir = output_dir or getattr(session, "uncertain_dir", None)
        sess_pdir = getattr(session, "project_dir", "") or None
        sess_cid = str(collection_id or getattr(session, "collection_id", "") or "")
        glossary_scope = str(getattr(session, "glossary_scope", "") or "series")

    by_status = _by_status_counts(flags)
    idx_by_id = {c.id: idx for idx, c in enumerate(cues)}

    ch_range: tuple[float, float] | None = None
    ch_key = str(chapter or "").strip()
    if ch_key:
        matched_ch = next(
            (ch for ch in chapters if ch.id == ch_key or ch.title == ch_key),
            None,
        )
        if matched_ch is None:
            ch_range = (-1.0, -1.0)
        else:
            ch_range = (
                float(matched_ch.start),
                float(matched_ch.end) if matched_ch.end is not None else float("inf"),
            )

    status_key = str(status or "all").strip()
    is_filtered = bool(
        (status_key and status_key != "all")
        or ch_key
        or from_i is not None
        or to_i is not None
    )

    ctx_n = max(0, min(10, int(with_context or 0)))
    items: list[dict] = []
    matched_flags: list[dict] = []
    for flag in flags:
        st = str(flag.get("status") or "open")
        if status_key and status_key != "all" and st != status_key:
            continue
        cid = str(flag.get("id") or "")
        idx = idx_by_id.get(cid, -1)
        if idx < 0:
            continue
        i_1 = idx + 1
        if from_i is not None and i_1 < from_i:
            continue
        if to_i is not None and i_1 > to_i:
            continue
        cue = cues[idx]
        if ch_range is not None:
            if not (ch_range[0] <= float(cue.start) <= ch_range[1]):
                continue

        matched_flags.append(flag)
        if is_sensitive:
            items.append({
                "i": i_1,
                "id": cid,
                "start": round(float(cue.start), 3),
                "end": round(float(cue.end), 3),
                "status": st,
            })
            continue

        tr_text = track.texts[idx] if track is not None and idx < len(track.texts) else ""
        row: dict[str, Any] = {
            "i": i_1,
            "id": cid,
            "start": round(float(cue.start), 3),
            "end": round(float(cue.end), 3),
            "start_tc": format_srt_timestamp(cue.start),
            "end_tc": format_srt_timestamp(cue.end),
            "text": cue.text,
            "b_text": _b_text_for_range(session, cue.start, cue.end),
            "translation": tr_text,
            "note": flag.get("note", ""),
            "status": st,
            "agent_note": flag.get("agent_note", ""),
            "diff": flag.get("diff"),
            "at": flag.get("at", 0.0),
        }
        items.append(row)

    out_flags = matched_flags if is_filtered else flags
    out: dict[str, Any] = {
        "project_id": str(getattr(session, "project_id", "") or getattr(session, "id", "") or "").strip(),
        "uncertain": [_redact_flag(f) for f in out_flags] if is_sensitive else out_flags,
        "count": len(items) if is_filtered else len(flags),
        "by_status": by_status,
        "items": items,
    }
    if ctx_n > 0 and not is_sensitive:
        windows_meta = build_context_windows(
            [row["i"] for row in items],
            len(cues),
            radius=ctx_n,
        )
        win_by_i = {
            i_1: w["window_index"]
            for w in windows_meta
            for i_1 in w["flagged_indices"]
        }
        for row in items:
            row["window_index"] = win_by_i[row["i"]]
        flagged_set = {row["i"] for row in items}
        out["context_windows"] = [
            {
                "window_index": w["window_index"],
                "from": w["from"],
                "to": w["to"],
                "flagged_indices": w["flagged_indices"],
                "cues": [
                    {
                        "i": i_1,
                        "text": cues[i_1 - 1].text,
                        "translation": (
                            track.texts[i_1 - 1]
                            if track is not None and (i_1 - 1) < len(track.texts)
                            else ""
                        ),
                        "flagged": i_1 in flagged_set,
                    }
                    for i_1 in range(w["from"], w["to"] + 1)
                ],
            }
            for w in windows_meta
        ]
    if is_sensitive:
        out["redacted"] = True

    if include_rules:
        entities = (
            load_entities(
                sess_out_dir,
                sess_media,
                scope=glossary_scope,
                project_dir=sess_pdir,
                collection_id=sess_cid,
            )
            if sess_out_dir
            else []
        )
        if not entities and sess_out_dir and alt_media and alt_media != sess_media:
            entities = load_entities(
                sess_out_dir,
                alt_media,
                scope=glossary_scope,
                project_dir=sess_pdir,
                collection_id=sess_cid,
            )
        if is_sensitive:
            out["glossary_count"] = len(entities)
        else:
            out["glossary"] = [
                {
                    "src": e.canonical,
                    "dst": e.target,
                    "note": e.note,
                    "aliases": list(e.aliases),
                }
                for e in entities
                if e.canonical
            ]
            cue_texts = [str(row.get("text") or "") for row in items]
            out["style_rules"] = _active_style_summary(cue_texts, profile_id=style_profile)
    return out


def apply_uncertain_batch(
    session,
    items: Sequence[dict],
    *,
    lang: str = "zh-Hans",
    label: str = "",
) -> dict:
    """全校验原子批改疑难句（all-or-nothing），单次压入 50 步统一历史。"""
    if not items:
        with session.lock:
            return {
                "applied": 0,
                "edited_cue_ids": [],
                "by_status": _by_status_counts(session.uncertain),
                "uncertain": copy.deepcopy(session.uncertain),
                "applied_summary": [],
            }

    with session.lock:
        from .chapter_leases import assert_session_writable

        assert_session_writable(session, "uncertain")
        cues = session.review_cues
        idx_by_id = {c.id: idx for idx, c in enumerate(cues)}
        flagged_ids = {str(f.get("id") or "") for f in session.uncertain}

        # 阶段 1：纯校验（不修改任何状态）
        resolved: list[tuple[int, str, dict]] = []
        seen_targets: set[str] = set()
        for pos, raw in enumerate(items):
            cid = str(raw.get("cue_id") or "").strip()
            if cid:
                if cid not in idx_by_id:
                    raise HTTPException(status_code=422, detail=f"第 {pos + 1} 条找不到 cue_id={cid}")
                idx = idx_by_id[cid]
            else:
                i_1 = raw.get("i")
                if i_1 is None or not isinstance(i_1, int) or not (1 <= i_1 <= len(cues)):
                    raise HTTPException(status_code=422, detail=f"第 {pos + 1} 条序号 i={i_1} 越界")
                idx = i_1 - 1
                cid = cues[idx].id

            if cid not in flagged_ids:
                raise HTTPException(status_code=422, detail=f"第 {idx + 1} 句（{cid}）尚未标记为疑难句")
            if cid in seen_targets:
                raise HTTPException(status_code=422, detail=f"批量请求中存在重复目标：{cid}")
            seen_targets.add(cid)

            st = str(raw.get("status") or "reviewed").strip()
            if st not in FLAG_STATUSES:
                raise HTTPException(status_code=422, detail=f"第 {idx + 1} 句状态无效：{st}")

            cue = cues[idx]
            splits = raw.get("splits")
            if splits is not None:
                if any(raw.get(k) is not None for k in ("ja_after", "zh_after", "start", "end")):
                    raise HTTPException(
                        status_code=422,
                        detail="splits 不可与单条 ja_after/zh_after/start/end 混用",
                    )
                if not (2 <= len(splits) <= 10):
                    raise HTTPException(
                        status_code=422,
                        detail="splits 至少包含 2 段且不超过 10 段",
                    )
                prev_end: float | None = None
                for seg_idx, seg in enumerate(splits):
                    seg_start = round(float(seg["start"]), 3)
                    seg_end = round(float(seg["end"]), 3)
                    if seg_start < 0 or seg_end - seg_start < 0.05:
                        raise HTTPException(
                            status_code=422,
                            detail=f"第 {idx + 1} 句第 {seg_idx + 1} 段时间轴无效（要求 start >= 0 且时长 >= 0.05s）",
                        )
                    if not str(seg.get("ja_after") or "").strip():
                        raise HTTPException(
                            status_code=422,
                            detail=f"第 {idx + 1} 句第 {seg_idx + 1} 段 ja_after 不能为空",
                        )
                    if prev_end is not None and seg_start < prev_end:
                        raise HTTPException(
                            status_code=422,
                            detail=f"第 {idx + 1} 句拆分段存在倒序或重叠（第 {seg_idx} 段 end={prev_end} > 第 {seg_idx + 1} 段 start={seg_start}）",
                        )
                    prev_end = seg_end
                    seg_st = seg.get("status")
                    if seg_st is not None and str(seg_st).strip() not in FLAG_STATUSES:
                        raise HTTPException(
                            status_code=422,
                            detail=f"第 {idx + 1} 句第 {seg_idx + 1} 段状态无效：{seg_st}",
                        )
                resolved.append(
                    (
                        idx,
                        cid,
                        dict(
                            raw,
                            _status=st,
                            _time_requested=False,
                            _new_start=round(float(cue.start), 3),
                            _new_end=round(float(cue.end), 3),
                        ),
                    )
                )
            else:
                old_start = round(float(cue.start), 3)
                old_end = round(float(cue.end), 3)
                time_requested = raw.get("start") is not None or raw.get("end") is not None
                new_start = round(float(raw["start"]), 3) if raw.get("start") is not None else old_start
                new_end = round(float(raw["end"]), 3) if raw.get("end") is not None else old_end
                if time_requested and (new_start < 0 or new_end <= new_start):
                    raise HTTPException(
                        status_code=422,
                        detail=f"第 {idx + 1} 句时间轴无效（start={new_start}, end={new_end}，要求 0 <= start < end）",
                    )

                resolved.append(
                    (
                        idx,
                        cid,
                        dict(
                            raw,
                            _status=st,
                            _time_requested=time_requested,
                            _new_start=new_start,
                            _new_end=new_end,
                        ),
                    )
                )

        # 阶段 2：先建基线，再原子写回（按 orig_idx 降序执行防止多条混批时索引漂移）
        session._ensure_baseline()
        track = session.translations.get(lang)
        zh_touched = False
        did_split = False
        edited_cue_ids: list[str] = []
        applied_records: list[tuple[str, str, list[str]]] = []
        flags = copy.deepcopy(session.uncertain)

        for idx, cid, raw in sorted(resolved, key=lambda t: t[0], reverse=True):
            segs = raw.get("splits")
            if segs is not None:
                cue = cues[idx]
                orig_ja = str(cue.text or "")
                orig_start = round(float(cue.start), 3)
                orig_end = round(float(cue.end), 3)
                orig_flag = next((f for f in flags if f.get("id") == cid), None)
                orig_note = str((orig_flag or {}).get("note") or "")
                orig_zh = (
                    str(track.texts[idx])
                    if track is not None and idx < len(track.texts)
                    else ""
                )
                parent_agent_note = "" if raw.get("agent_note") is None else str(raw.get("agent_note"))

                if track is None and any(str(seg.get("zh_after") or "") for seg in segs):
                    n = len(cues)
                    track = TranslationTrack(
                        lang=lang,
                        texts=[""] * n,
                        base=[c.text for c in cues],
                    )
                    session.translations[lang] = track
                for tr in session.translations.values():
                    _align_track(tr, len(cues))

                s0 = round(float(segs[0]["start"]), 3)
                e0 = round(float(segs[0]["end"]), 3)
                ja0 = str(segs[0]["ja_after"])
                cues[idx] = SubtitleCue(start=s0, end=e0, text=ja0, id=cid)
                seg_cids = [cid]
                for k in range(1, len(segs)):
                    sk = round(float(segs[k]["start"]), 3)
                    ek = round(float(segs[k]["end"]), 3)
                    jak = str(segs[k]["ja_after"])
                    new_cid = fresh_id_for(sk, ek, jak, cues)
                    cues.insert(idx + k, SubtitleCue(start=sk, end=ek, text=jak, id=new_cid))
                    seg_cids.append(new_cid)
                did_split = True

                for tr_lang, tr in session.translations.items():
                    if tr_lang == lang:
                        seg0_zh = None if segs[0].get("zh_after") is None else str(segs[0]["zh_after"])
                        if seg0_zh is not None:
                            tr.texts[idx] = seg0_zh
                            tr.base[idx] = ja0
                            zh_touched = True
                        tr.ai_initial[idx] = ""
                        tr.ai_initial_base[idx] = ""
                        for k in range(1, len(segs)):
                            segk_zh = segs[k].get("zh_after")
                            if segk_zh is not None:
                                tr.texts.insert(idx + k, str(segk_zh))
                                tr.base.insert(idx + k, str(segs[k]["ja_after"]))
                                zh_touched = True
                            else:
                                tr.texts.insert(idx + k, "")
                                tr.base.insert(idx + k, "")
                            tr.ai_initial.insert(idx + k, "")
                            tr.ai_initial_base.insert(idx + k, "")
                    else:
                        tr.ai_initial[idx] = ""
                        tr.ai_initial_base[idx] = ""
                        for k in range(1, len(segs)):
                            tr.texts.insert(idx + k, "")
                            tr.base.insert(idx + k, "")
                            tr.ai_initial.insert(idx + k, "")
                            tr.ai_initial_base.insert(idx + k, "")

                for k, seg in enumerate(segs):
                    seg_cid = seg_cids[k]
                    sk = round(float(seg["start"]), 3)
                    ek = round(float(seg["end"]), 3)
                    jak = str(seg["ja_after"])
                    segk_zh = None if seg.get("zh_after") is None else str(seg["zh_after"])
                    segk_status = str(seg.get("status") or raw["_status"]).strip()
                    segk_note = parent_agent_note if seg.get("agent_note") is None else str(seg.get("agent_note"))
                    segk_diff: dict[str, str] = {
                        "ja_before": orig_ja,
                        "ja_after": jak,
                        "time_before": f"{format_srt_timestamp(orig_start)} --> {format_srt_timestamp(orig_end)}",
                        "time_after": f"{format_srt_timestamp(sk)} --> {format_srt_timestamp(ek)}",
                    }
                    if segk_zh is not None:
                        segk_diff["zh_before"] = orig_zh
                        segk_diff["zh_after"] = segk_zh

                    if k == 0:
                        flags = update_flag_meta(
                            flags,
                            cid,
                            status=segk_status,
                            agent_note=segk_note,
                            diff=segk_diff,
                        )
                        for f in flags:
                            if f.get("id") == cid:
                                f["start"] = sk
                                f["end"] = ek
                                f["text"] = jak[:200]
                                break
                    else:
                        flags.append(
                            UncertainFlag(
                                id=seg_cid,
                                start=sk,
                                end=ek,
                                text=jak,
                                at=time.time(),
                                note=orig_note,
                                status=segk_status,
                                agent_note=segk_note,
                                diff=segk_diff,
                            ).to_dict()
                        )
                    edited_cue_ids.append(seg_cid)
                    applied_records.append(
                        (seg_cid, segk_status, ["split", "ja", "time"] + (["zh"] if segk_zh is not None else []))
                    )
                continue

            cue = cues[idx]
            ja_before = str(cue.text or "")
            ja_after = raw.get("ja_after")
            zh_has = "zh_after" in raw and raw.get("zh_after") is not None
            zh_after = str(raw["zh_after"]) if zh_has else None
            zh_before = (
                str(track.texts[idx])
                if track is not None and idx < len(track.texts)
                else ""
            )

            diff_obj: dict[str, str] = {}
            changed_fields: list[str] = []
            if ja_after is not None:
                ja_new = str(ja_after)
                if ja_new != ja_before:
                    cue.text = ja_new
                    edited_cue_ids.append(cid)
                    diff_obj["ja_before"] = ja_before
                    diff_obj["ja_after"] = ja_new
                    changed_fields.append("ja")
            cur_src = str(cue.text or "")

            if zh_after is not None:
                if track is None:
                    if zh_after:
                        n = len(cues)
                        track = TranslationTrack(
                            lang=lang,
                            texts=[""] * n,
                            base=[c.text for c in cues],
                        )
                        session.translations[lang] = track
                if track is not None:
                    _align_track(track, len(cues))
                    track.texts[idx] = zh_after
                    track.base[idx] = cur_src
                    zh_touched = True
                if zh_after != zh_before:
                    diff_obj["zh_before"] = zh_before
                    diff_obj["zh_after"] = zh_after
                    changed_fields.append("zh")

            old_start = round(float(cue.start), 3)
            old_end = round(float(cue.end), 3)
            if raw["_time_requested"] and (raw["_new_start"] != old_start or raw["_new_end"] != old_end):
                cue.start = raw["_new_start"]
                cue.end = raw["_new_end"]
                diff_obj["time_before"] = f"{format_srt_timestamp(old_start)} --> {format_srt_timestamp(old_end)}"
                diff_obj["time_after"] = f"{format_srt_timestamp(raw['_new_start'])} --> {format_srt_timestamp(raw['_new_end'])}"
                changed_fields.append("time")

            agent_note = raw.get("agent_note")
            flags = update_flag_meta(
                flags,
                cid,
                status=raw["_status"],
                agent_note="" if agent_note is None else str(agent_note),
                diff=diff_obj or None,
            )
            # 同步更新旗标上的时间与文本锚点
            for f in flags:
                if f.get("id") == cid:
                    f["start"] = round(float(cue.start), 3)
                    f["end"] = round(float(cue.end), 3)
                    f["text"] = cur_src[:200]
                    break

            applied_records.append((cid, raw["_status"], changed_fields))

        final_idx = {c.id: i + 1 for i, c in enumerate(cues)}
        applied_summary = sorted(
            [
                {
                    "i": final_idx[rec_cid],
                    "cue_id": rec_cid,
                    "status": rec_status,
                    "changed_fields": rec_fields,
                }
                for rec_cid, rec_status, rec_fields in applied_records
                if rec_cid in final_idx
            ],
            key=lambda item: item["i"],
        )

        session.uncertain = normalize_flags(flags)
        tracks_mutated = zh_touched or (did_split and bool(session.translations))
        if tracks_mutated:
            session._drop_translation_undo()
        session._record((label or f"Agent 复核疑难句：{len(resolved)} 条").strip()[:120])
        session._persist_uncertain()
        if tracks_mutated:
            session.bump("cues", "translations")
        else:
            session.bump("cues")

        return {
            "applied": len(resolved),
            "edited_cue_ids": edited_cue_ids,
            "by_status": _by_status_counts(session.uncertain),
            "uncertain": copy.deepcopy(session.uncertain),
            "applied_summary": applied_summary,
        }


def export_uncertain_clips(
    session,
    media_path: str | Path,
    duration: float,
    *,
    out_dir: str | Path,
    status: str = "open",
    channels: str = "auto",
    pad: float = 0.5,
    merge_gap: float = 2.0,
    max_window: float = 15.0,
    audio_format: str = "mp3",
    vocals: bool = False,
) -> dict:
    """聚窗批量切出疑难句的归一化单/双声道音频（默认 MP3，支持 WAV 与按需纯人声；敏感模式 403 硬拒）。"""
    if getattr(session, "mode", "standard") == MODE_SENSITIVE:
        raise HTTPException(status_code=403, detail="敏感模式下禁止导出疑难句音频片段")

    with session.lock:
        flags = copy.deepcopy(session.uncertain)
        cues = list(session.review_cues)

    idx_by_id = {c.id: idx for idx, c in enumerate(cues)}
    matching: list[dict] = []
    for flag in flags:
        st = str(flag.get("status") or "open")
        if status and status != "all" and st != status:
            continue
        cid = str(flag.get("id") or "")
        idx = idx_by_id.get(cid, -1)
        if idx < 0:
            continue
        cue = cues[idx]
        matching.append({
            "id": cid,
            "i": idx + 1,
            "start": float(cue.start),
            "end": float(cue.end),
        })

    if not matching:
        if vocals:
            return {
                "clips": [],
                "count": 0,
                "window_count": 0,
                "vocals": True,
                "vocals_cache_hit": False,
            }
        return {"clips": [], "count": 0, "window_count": 0}

    windows = cluster_flag_windows(
        matching,
        pad=pad,
        merge_gap=merge_gap,
        max_window=max_window,
        duration=duration,
    )
    planned: list[tuple[int, dict, ClipRange]] = []
    for w_idx, win in enumerate(windows):
        try:
            clip = plan_clip_range(win["start"], win["end"], duration, pad=0.0)
        except AudioClipError:
            clip = ClipRange(start=win["start"], end=max(win["start"] + 0.05, win["end"]), pad=0.0)
        planned.append((w_idx, win, clip))

    vocals_sources: list[VocalsSource | None] = [None] * len(planned)
    vocals_cache_hit = False
    if vocals and planned:
        full_hit = find_full_track_vocals_cache(media_path, duration)
        if full_hit is not None:
            vocals_sources = [full_hit] * len(planned)
            vocals_cache_hit = True
        else:
            total_span = sum(c.duration for _, _, c in planned)
            if total_span > MAX_VOCALS_SPAN_S + 1e-6:
                raise HTTPException(
                    status_code=422,
                    detail=(
                        f"单次同步纯人声分离总时长过长（{total_span:.1f}s > {MAX_VOCALS_SPAN_S:.0f}s），"
                        f"请拆小窗口或分批导出（单次 ≤ {MAX_VOCALS_SPAN_S:.0f}s）。"
                    ),
                )
            env_start = min(c.start for _, _, c in planned)
            env_end = max(c.end for _, _, c in planned)
            try:
                if env_end - env_start <= 60.0:
                    merged_src = resolve_vocals_source(media_path, duration, env_start, env_end)
                    vocals_sources = [merged_src] * len(planned)
                    vocals_cache_hit = bool(merged_src.cache_hit)
                else:
                    resolved: list[VocalsSource] = []
                    for _, _, clip in planned:
                        resolved.append(resolve_vocals_source(media_path, duration, clip.start, clip.end))
                    vocals_sources = list(resolved)
                    vocals_cache_hit = all(src.cache_hit for src in resolved)
            except VocalsUnavailableError as exc:
                raise HTTPException(status_code=503, detail=str(exc)) from exc
            except VocalsClipError as exc:
                raise HTTPException(status_code=422, detail=str(exc)) from exc

    clips_out: list[dict] = []
    dest_dir = Path(out_dir).expanduser()
    fmt = str(audio_format or "mp3").strip().lower()
    orig_channels = probe_audio_channels(media_path) if (vocals and planned) else 0
    for (w_idx, win, clip), v_src in zip(planned, vocals_sources):
        suffix = "_vocals" if vocals else ""
        stem = f"uncertain_w{w_idx + 1:02d}_{secrets.token_hex(3)}{suffix}"
        try:
            if v_src is not None:
                src_media: str | Path = v_src.path
                extract_clip = shift_clip_for_source(clip, v_src)
            else:
                src_media = media_path
                extract_clip = clip
            extra_kw: dict[str, Any] = (
                {"source_channels": orig_channels}
                if (v_src is not None and orig_channels > 0)
                else {}
            )
            files = extract_wav_variants(
                src_media,
                extract_clip,
                dest_dir,
                stem,
                split_lr=True,
                channel_mode=channels,
                normalize=True,
                audio_format=fmt,
                sample_rate=AGENT_WAV_SAMPLE_RATE if fmt == "wav" else None,
                **extra_kw,
            )
        except AudioClipError as exc:
            raise HTTPException(status_code=422, detail=str(exc)) from exc
        actual_mode = infer_output_channel_mode(files)
        clip_entry: dict[str, Any] = {
            "window_index": w_idx + 1,
            "start": clip.start,
            "end": clip.end,
            "range_tc": f"{format_srt_timestamp(clip.start)} --> {format_srt_timestamp(clip.end)}",
            "indices": win["indices"],
            "cue_ids": win["cue_ids"],
            "channel_mode": actual_mode,
            "files": [str(p) for p in files],
        }
        if channels == "side" and actual_mode != "side":
            clip_entry["channel_fallback"] = "mono_source"
        clips_out.append(clip_entry)

    return {
        "clips": clips_out,
        "count": len(matching),
        "window_count": len(clips_out),
        "vocals": bool(vocals),
        "vocals_cache_hit": bool(vocals_cache_hit),
    }


def _fmt_mmss(sec: float) -> str:
    total = max(0, int(round(float(sec))))
    h, rem = divmod(total, 3600)
    m, s = divmod(rem, 60)
    return f"{h:02d}:{m:02d}:{s:02d}" if h > 0 else f"{m:02d}:{s:02d}"


def export_audio_windows(
    session,
    media_path: str | Path,
    duration: float,
    *,
    out_dir: str | Path,
    from_time: float = 0.0,
    to_time: float | None = None,
    window: float = 25.0,
    overlap: float = 0.5,
    count: int = 3,
    channels: str = "auto",
    with_b: bool = True,
    lang: str = "",
    audio_format: str = "mp3",
    vocals: bool = False,
    pending_qa_items: Sequence[dict] | None = None,
) -> dict:
    """按连续时间窗分批导出归一化单/双声道音频（默认 MP3，支持 WAV 与按需纯人声）与当窗字幕（敏感模式 403 硬拒）。"""
    if getattr(session, "mode", "standard") == MODE_SENSITIVE:
        raise HTTPException(status_code=403, detail="敏感模式下禁止导出连续听音音频窗口")

    dur = max(0.0, float(duration or 0.0))
    start_bound = max(0.0, min(float(from_time or 0.0), dur))
    end_bound = dur if to_time is None else max(start_bound, min(float(to_time), dur))
    win_len = max(5.0, min(float(window or 25.0), 60.0))
    ov = max(0.0, min(float(overlap or 0.0), 5.0))
    max_cnt = max(1, min(int(count or 3), 10))

    with session.lock:
        cues = list(session.review_cues)
        if lang and getattr(session, "translations", None) and lang in session.translations:
            tr_track = session.translations[lang]
            tr_lang = lang
        else:
            tr_track = _primary_track(session)
            tr_lang = tr_track.lang if tr_track is not None else (lang or "")
        tr_texts = list(tr_track.texts) if tr_track is not None else []

    if end_bound <= start_bound + 0.05:
        return {
            "duration": round(dur, 3),
            "from_time": round(start_bound, 3),
            "to_time": round(end_bound, 3),
            "window_count": 0,
            "has_more": False,
            "next_from_time": None,
            "next_from_tc": None,
            "translation_lang": tr_lang,
            "vocals": bool(vocals),
            "vocals_cache_hit": False,
            "pending_qa_count": 0,
            "windows": [],
        }

    planned: list[tuple[int, float, float, ClipRange]] = []
    cursor = start_bound
    w_idx = 0
    while cursor < end_bound - 0.05 and w_idx < max_cnt:
        step_end = min(end_bound, cursor + win_len)
        clip_end = min(end_bound, step_end + ov)
        try:
            clip = plan_clip_range(cursor, clip_end, dur, pad=0.0)
        except AudioClipError:
            clip = ClipRange(start=cursor, end=max(cursor + 0.05, clip_end), pad=0.0)
        planned.append((w_idx, cursor, step_end, clip))
        cursor = step_end
        w_idx += 1

    v_src: VocalsSource | None = None
    if vocals and planned:
        try:
            v_src = resolve_vocals_source(
                media_path,
                dur,
                planned[0][3].start,
                planned[-1][3].end,
            )
        except VocalsUnavailableError as exc:
            raise HTTPException(status_code=503, detail=str(exc)) from exc
        except VocalsClipError as exc:
            raise HTTPException(status_code=422, detail=str(exc)) from exc

    dest_dir = Path(out_dir).expanduser()
    fmt = str(audio_format or "mp3").strip().lower()
    orig_channels = probe_audio_channels(media_path) if (vocals and planned) else 0
    windows_out: list[dict] = []
    for w_idx, win_cursor, step_end, clip in planned:
        suffix = "_vocals" if vocals else ""
        stem = f"win_{int(round(win_cursor)):05d}_{secrets.token_hex(3)}{suffix}"
        try:
            if v_src is not None:
                src_media: str | Path = v_src.path
                extract_clip = shift_clip_for_source(clip, v_src)
            else:
                src_media = media_path
                extract_clip = clip
            extra_kw_w: dict[str, Any] = (
                {"source_channels": orig_channels}
                if (v_src is not None and orig_channels > 0)
                else {}
            )
            files = extract_wav_variants(
                src_media,
                extract_clip,
                dest_dir,
                stem,
                split_lr=True,
                channel_mode=channels,
                normalize=True,
                audio_format=fmt,
                sample_rate=AGENT_WAV_SAMPLE_RATE if fmt == "wav" else None,
                **extra_kw_w,
            )
        except AudioClipError as exc:
            raise HTTPException(status_code=422, detail=str(exc)) from exc

        win_cues: list[dict] = []
        for idx0, cue in enumerate(cues):
            if float(cue.start) < step_end and float(cue.end) > win_cursor:
                item: dict[str, Any] = {
                    "i": idx0 + 1,
                    "id": cue.id,
                    "start": round(float(cue.start), 3),
                    "end": round(float(cue.end), 3),
                    "text": cue.text,
                }
                if with_b:
                    bt = _b_text_for_range(session, float(cue.start), float(cue.end))
                    if bt:
                        item["b_text"] = bt
                if tr_texts and idx0 < len(tr_texts):
                    item["translation"] = tr_texts[idx0]
                win_cues.append(item)

        qa_list = list(pending_qa_items or [])
        win_qa_lo = round(win_cursor, 3)
        win_qa_hi = round(step_end, 3)
        win_qa: list[dict[str, Any]] = []
        for qa_it in qa_list:
            if not isinstance(qa_it, dict):
                continue
            it_s = float(qa_it.get("start", 0.0) or 0.0)
            it_e = float(qa_it.get("end", it_s) or it_s)
            if win_qa_lo <= it_s < win_qa_hi:
                qa_entry: dict[str, Any] = {
                    "id": str(qa_it.get("id") or ""),
                    "kind": str(qa_it.get("kind") or ""),
                    "start": round(it_s, 3),
                    "end": round(it_e, 3),
                    "dur": round(max(0.0, it_e - it_s), 2),
                    "range_tc": f"{_fmt_mmss(it_s)}–{_fmt_mmss(it_e)}",
                    "text": str(qa_it.get("text") or ""),
                }
                if round(it_e, 3) > round(end_bound, 3):
                    qa_entry["crosses_window_end"] = True
                win_qa.append(qa_entry)

        cue_range = [win_cues[0]["i"], win_cues[-1]["i"]] if win_cues else []
        actual_mode = infer_output_channel_mode(files)
        win_entry: dict[str, Any] = {
            "window_index": w_idx + 1,
            "start": round(clip.start, 3),
            "end": round(clip.end, 3),
            "step_end": round(step_end, 3),
            "range_tc": f"{format_srt_timestamp(clip.start)} --> {format_srt_timestamp(clip.end)}",
            "channel_mode": actual_mode,
            "files": [str(p) for p in files],
            "cue_range": cue_range,
            "cues": win_cues,
            "pending_qa": win_qa,
        }
        if channels == "side" and actual_mode != "side":
            win_entry["channel_fallback"] = "mono_source"
        windows_out.append(win_entry)

    has_more = cursor < end_bound - 0.05
    next_from = round(cursor, 3) if has_more else None
    return {
        "duration": round(dur, 3),
        "from_time": round(start_bound, 3),
        "to_time": round(end_bound, 3),
        "window_count": len(windows_out),
        "has_more": has_more,
        "next_from_time": next_from,
        "next_from_tc": _fmt_mmss(next_from) if next_from is not None else None,
        "translation_lang": tr_lang,
        "vocals": bool(vocals),
        "vocals_cache_hit": bool(v_src.cache_hit) if v_src else False,
        "pending_qa_count": sum(len(w.get("pending_qa") or []) for w in windows_out),
        "windows": windows_out,
    }
