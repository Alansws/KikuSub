"""本地短批处理服务层编排（Package 1 Step 1.2）。

属于 ``STATE_LAYER``：不 import 任何 ``server.routes_*``，只依赖内核与
``deps`` / ``errors`` / ``payloads`` / ``sessions``。
从 ``server/routes_ai_local.py`` 剥离：
- 3 条防误覆护栏（``validate_local_batch_guards``）；
- 双源 b 轨时间轴对齐（``aligned_b_refs``）；
- 5 个任务策略函数（``execute_arbitrate`` / ``execute_anomaly_scan`` /
  ``execute_structure`` / ``execute_polish`` / ``execute_translate``）；
- 统一分发入口 ``execute_local_batch``。
"""

from __future__ import annotations

import threading
import time
import uuid
from collections import deque
from typing import Any

from fastapi import HTTPException, Request

from core import ai_client
from core import ai_local_batch
from core import ai_proposal as proposals
from core import ai_structure
from core import ai_trace
from core import chapters as chapter_store
from core import glossary as glossary_store
from core.i18n import merge_translation_texts
from core.subtitles import SubtitleCue
from core.textio import write_text_atomic

from .collection_context import resolve_effective_style_profile, resolve_project_collection_id
from .deps import media_duration, note_actor_activity
from .errors import from_ai_error
from .payloads import _media_stem, _output_dir
from .sessions import Session, TranslationTrack


def _proposal_path(request: Request, session: Session, kind: str, lang: str):
    stem = _media_stem(request, session) or "subtitles"
    return proposals.proposal_path(
        _output_dir(request), stem, kind, lang, project_dir=session.project_dir or None
    )


def format_batch_rate(avg_batch_s: float | None, *, unit: str = "批") -> str:
    if not isinstance(avg_batch_s, (int, float)) or avg_batch_s <= 0:
        return ""
    if avg_batch_s < 1.0:
        return f"{1.0 / avg_batch_s:.1f} {unit}/秒"
    return f"{60.0 / avg_batch_s:.1f} {unit}/分"


def aligned_b_refs(
    cues: list[SubtitleCue], alt_cues: list[SubtitleCue] | None
) -> dict[int, str]:
    """按时间重叠将 B 轨（第二引擎）对齐到主稿 1 基条号。"""
    if not alt_cues:
        return {}
    out: dict[int, str] = {}
    for idx, cue in enumerate(cues, start=1):
        cue_dur = max(0.001, float(cue.end) - float(cue.start))
        hits: list[str] = []
        for b in alt_cues:
            if float(b.end) <= float(cue.start):
                continue
            if float(b.start) >= float(cue.end):
                break
            text = (b.text or "").strip()
            if not text:
                continue
            overlap = min(float(cue.end), float(b.end)) - max(float(cue.start), float(b.start))
            if overlap <= 0:
                continue
            b_dur = max(0.001, float(b.end) - float(b.start))
            coverage = overlap / max(0.001, min(cue_dur, b_dur))
            b_mid = 0.5 * (float(b.start) + float(b.end))
            mid_in_a = float(cue.start) <= b_mid <= float(cue.end)
            if coverage >= 0.25 or mid_in_a:
                hits.append(text)
        if hits:
            out[idx] = " ".join(hits)
    return out


def validate_local_batch_guards(
    *,
    payload: Any,
    kind: str,
    request: Request,
    session: Session,
    cues: list[SubtitleCue],
    first: int,
    last: int,
    resolved_scope: dict | None,
) -> None:
    """运行三条防误覆护栏（arbitrate 作用域 / translate 已有译文 / polish 跨章）。"""
    total = len(cues)

    # 护栏 0：arbitrate 指定条号时，不允许越界改到 active_scope 之外的章节
    if (
        kind == "arbitrate"
        and payload.indices
        and resolved_scope is not None
        and not payload.all_scopes
        and not payload.force_overwrite
        and resolved_scope.get("cue_from") is not None
        and resolved_scope.get("cue_to") is not None
    ):
        s_lo, s_hi = int(resolved_scope["cue_from"]), int(resolved_scope["cue_to"])
        outside = [int(i) for i in payload.indices if not (s_lo <= int(i) <= s_hi)]
        if outside:
            raise HTTPException(
                status_code=409,
                detail=(
                    f"仲裁条号 {outside[:8]} 超出当前作用域「{resolved_scope.get('label')}」"
                    f"（#{s_lo}–#{s_hi}）；请改用 --all 或 --force-overwrite 放行。"
                ),
            )

    # 护栏 1：翻译防误覆硬护栏
    if (
        kind == "translate"
        and not payload.only_missing
        and not payload.only_stale
        and not payload.indices
        and not payload.force_overwrite
    ):
        dst_lang = (payload.dst_lang or "").strip()
        existing_track = session.translations.get(dst_lang) if dst_lang else None
        if existing_track is not None and len(existing_track.texts) == total:
            valid_count = 0
            missing_indices: list[int] = []
            for idx in range(first, last + 1):
                pos = idx - 1
                tr = (existing_track.texts[pos] or "").strip()
                if not tr:
                    missing_indices.append(idx)
                else:
                    base_t = existing_track.base[pos] if pos < len(existing_track.base) else ""
                    if base_t == cues[pos].text:
                        valid_count += 1
            if valid_count > 0 and missing_indices:
                ch_hint = ""
                first_miss = cues[missing_indices[0] - 1]
                hit_ch = chapter_store.chapter_for_interval(
                    session.chapters, first_miss.start, first_miss.end, media_duration(request, session)
                )
                if hit_ch and hit_ch.get("title"):
                    ch_hint = f'--chapter "{hit_ch["title"]}" / '
                raise HTTPException(
                    status_code=409,
                    detail=(
                        f"检测到范围内已有 {valid_count} 条有效译文、{len(missing_indices)} 条待译"
                        f"（#{missing_indices[0]}–#{missing_indices[-1]}）；已拦截全量覆盖。"
                        f"请使用 {ch_hint}--from {missing_indices[0]} / --only-missing --only-stale，或显式传 --force-overwrite。"
                    ),
                )

    # 护栏 2：跨章润色防误覆
    if (
        kind == "polish"
        and not payload.force_overwrite
        and not payload.indices
        and not payload.from_anomalies
        and resolved_scope is None
        and first == 1
        and last == total
        and session.translations
    ):
        duration = media_duration(request, session)
        laid = chapter_store.layout_chapters(session.chapters, duration, pad_start=False)
        if len(laid) >= 2:
            primary_lang = "zh-Hans" if "zh-Hans" in session.translations else next(iter(session.translations))
            tr_track = session.translations[primary_lang]
            if len(tr_track.texts) == total:
                done_chapters: list[tuple[str, int]] = []
                pending_chapters: list[tuple[str, int]] = []
                for ch in laid:
                    ch_indices = [
                        pos
                        for pos, cue in enumerate(cues, start=1)
                        if float(cue.end) > ch.start and float(cue.start) < ch.end
                    ]
                    if not ch_indices:
                        continue
                    valid_in_ch = sum(
                        1
                        for pos in ch_indices
                        if (tr_track.texts[pos - 1] or "").strip()
                        and (tr_track.base[pos - 1] if pos - 1 < len(tr_track.base) else "") == cues[pos - 1].text
                    )
                    if valid_in_ch >= max(1, int(len(ch_indices) * 0.8)):
                        done_chapters.append((ch.title, valid_in_ch))
                    else:
                        pending_chapters.append((ch.title, ch_indices[0]))
                if done_chapters and pending_chapters:
                    done_title, done_cnt = done_chapters[0]
                    target_title, suggest_from = pending_chapters[0]
                    raise HTTPException(
                        status_code=409,
                        detail=(
                            f"检测到未限定范围的润色跨越多个章节（其中「{done_title}」已有 {done_cnt} 条有效译文，"
                            f"全量重润色会导致前序章节译文过期 stale）。"
                            f"请使用 --chapter \"{target_title}\" / --from {suggest_from} 限定当前章节，或显式传 --force-overwrite。"
                        ),
                    )


def make_batch_callbacks(
    *,
    batch_state: dict,
    batch_id: str,
    request: Request,
    session: Session,
    batch_stage_name: str,
    raw_scope_label: str,
    scope_display: str,
    unit_label: str,
):
    """构造进度与指标回调（滚动最近 6 批耗时估算 ETA）。"""
    recent_durations: deque[float] = deque(maxlen=6)

    def _on_progress(done: int, total_batches: int, stage: str) -> None:
        pct = int(round((done / max(1, total_batches)) * 100)) if total_batches > 0 else 0
        batch_state["active"] = {
            **batch_state.get("active", {}),
            "percent": min(99, max(0, pct)),
            "stage": stage,
            "done_batches": done,
            "total_batches": total_batches,
        }
        note_actor_activity(
            request,
            session,
            stage,
            category="local_llm",
            stage=batch_stage_name,
            scope_label=raw_scope_label or scope_display,
            replace_key=f"local_batch:{batch_id}",
        )

    def _on_metrics(meta: dict) -> None:
        cur = dict(batch_state.get("active") or {})
        if not cur:
            return
        done_b = int(meta.get("done_batches", cur.get("done_batches", 0)) or 0)
        total_b = int(meta.get("total_batches", cur.get("total_batches", 0)) or 0)
        last_s = meta.get("last_batch_s")
        if isinstance(last_s, (int, float)) and last_s > 0:
            recent_durations.append(float(last_s))
            cur["last_batch_s"] = round(float(last_s), 2)
        if recent_durations:
            avg_s = sum(recent_durations) / len(recent_durations)
            cur["avg_batch_s"] = round(avg_s, 2)
            remaining = max(0, total_b - done_b)
            cur["eta_s"] = round(avg_s * remaining, 1) if remaining > 0 else 0.0
            cur["rate_label"] = format_batch_rate(avg_s, unit=unit_label)
        pct = int(round((done_b / max(1, total_b)) * 100)) if total_b > 0 else cur.get("percent", 0)
        cur.update(
            {
                "percent": min(99, max(0, pct)),
                "done_batches": done_b,
                "total_batches": total_b,
                "current_range": str(meta.get("current_range") or cur.get("current_range") or ""),
                "total_items": int(meta.get("total_items", cur.get("total_items", 0)) or 0),
                "done_items": int(meta.get("done_items", cur.get("done_items", 0)) or 0),
                "changed_so_far": int(meta.get("changed_so_far", cur.get("changed_so_far", 0)) or 0),
                "split_recoveries": int(meta.get("split_recoveries", cur.get("split_recoveries", 0)) or 0),
            }
        )
        if meta.get("context_length"):
            cur["context_length"] = int(meta["context_length"])
        if meta.get("stage"):
            cur["stage"] = str(meta["stage"])
        batch_state["active"] = cur

    return _on_progress, _on_metrics


def _elapsed_ms(started: float) -> int:
    return int((time.perf_counter() - started) * 1000)


def _execute_arbitrate(ctx: dict[str, Any]) -> dict:
    payload, request, session, config = ctx["payload"], ctx["request"], ctx["session"], ctx["config"]
    cues, all_texts, total = ctx["cues"], ctx["all_texts"], ctx["total"]
    is_sensitive, recorder, started = ctx["is_sensitive"], ctx["recorder"], ctx["started"]
    first, last, resolved_scope = ctx["first"], ctx["last"], ctx["resolved_scope"]

    if payload.indices:
        target_indices: list[int] = []
        for raw_i in payload.indices:
            idx = int(raw_i)
            if not 1 <= idx <= total:
                raise HTTPException(status_code=422, detail=f"条号 #{idx} 越界（共 {total} 条）")
            if idx not in target_indices:
                target_indices.append(idx)
    else:
        target_indices = list(range(first, last + 1))

    try:
        items, warnings, stats = ai_local_batch.run_local_arbitrate(
            all_texts, target_indices, config,
            lang=(payload.lang or "ja").strip(), b_refs=ctx["b_refs"],
            hint=(payload.hint or "").strip(), context=payload.context,
            cancel=ctx["cancel_ev"], allow_partial=ctx["allow_partial"],
            on_exchange=ctx["trace_hook"], on_progress=ctx["on_progress"], on_metrics=ctx["on_metrics"],
        )
    except ai_client.AiCancelled:
        return {
            "kind": "arbitrate", "sensitive": is_sensitive, "redacted": is_sensitive,
            "model": config.model, "applied": False, "cancelled": True,
            "completed_batches": 0, "batch_count": len(target_indices), "total_items": 0,
            "changed": 0, "changed_indices": [], "items": [],
            "warnings": ["本地仲裁在完成任何条目之前已取消"],
            "trace_html": str(recorder.html_path), "elapsed_ms": _elapsed_ms(started),
        }
    except ai_client.AiError as exc:
        raise from_ai_error(exc) from exc

    applied = False
    if payload.auto_apply and stats["changed"] > 0:
        updates = {row["i"] - 1: row["after"] for row in items if row["changed"]}
        new_cues = [
            SubtitleCue(start=c.start, end=c.end, text=updates.get(pos, c.text), id=c.id)
            for pos, c in enumerate(cues)
        ]
        cancel_tag = "，已中断保留" if stats.get("cancelled") else ""
        apply_label = (payload.checkpoint_label or "").strip()[:120] or f"本地 AI 仲裁（{len(updates)} 处{cancel_tag}）"
        session.replace_review(new_cues, label=apply_label)
        note_actor_activity(
            request, session, apply_label,
            focus_index=target_indices[0] - 1, focus_time=cues[target_indices[0] - 1].start,
        )
        applied = True

    out_items = [
        {
            "i": row["i"], "changed": row["changed"],
            "char_count_before": len(row["before"]), "char_count_after": len(row["after"]),
            **({"rejected_reason": row["rejected_reason"]} if row.get("rejected_reason") else {}),
        }
        if is_sensitive
        else row
        for row in items
    ]
    return {
        "kind": "arbitrate", "sensitive": is_sensitive, "redacted": is_sensitive,
        "model": config.model, "scope": resolved_scope, "applied": applied,
        "warnings": warnings, "trace_html": str(recorder.html_path),
        "items": out_items, **stats, "elapsed_ms": _elapsed_ms(started),
    }


def _execute_anomaly_scan(ctx: dict[str, Any]) -> dict:
    payload, request, session, config = ctx["payload"], ctx["request"], ctx["session"], ctx["config"]
    is_sensitive, recorder, started = ctx["is_sensitive"], ctx["recorder"], ctx["started"]
    first, last, resolved_scope = ctx["first"], ctx["last"], ctx["resolved_scope"]

    try:
        anomalies, warnings, stats = ai_local_batch.run_local_anomaly_scan(
            ctx["scope_texts"], config, batch_size=payload.batch_size,
            context=payload.context, cue_span=ctx["cue_span"], prior_context=ctx["prior_context"],
            cancel=ctx["cancel_ev"], allow_partial=ctx["allow_partial"],
            on_exchange=ctx["trace_hook"], on_progress=ctx["on_progress"], on_metrics=ctx["on_metrics"],
        )
    except ai_client.AiCancelled:
        return {
            "kind": "anomaly_scan", "sensitive": is_sensitive, "redacted": is_sensitive,
            "model": config.model, "range": {"from": first, "to": last}, "scope": resolved_scope,
            "anomalies": [], "anomaly_indices": [], "cancelled": True, "completed_batches": 0,
            "warnings": ["本地异常巡检已取消"], "trace_html": str(recorder.html_path),
            "elapsed_ms": _elapsed_ms(started),
        }
    except ai_client.AiError as exc:
        raise from_ai_error(exc) from exc

    anomaly_indices = [int(a["i"]) for a in anomalies]
    session._last_anomaly_scan = {
        "revision": session.workspace_revision, "range": {"from": first, "to": last},
        "count": len(anomalies), "indices": anomaly_indices, "anomalies": anomalies,
        "updated_at": round(time.time(), 3),
    }
    note_actor_activity(
        request, session,
        f"本地短批异常巡检（第 {first}–{last} 条，检出 {len(anomalies)} 处）",
        focus_index=first - 1,
    )
    return {
        "kind": "anomaly_scan", "sensitive": is_sensitive, "redacted": is_sensitive,
        "model": config.model, "range": {"from": first, "to": last}, "scope": resolved_scope,
        "total_anomalies": len(anomalies), "anomaly_indices": anomaly_indices,
        "anomalies": anomalies, "warnings": warnings,
        "trace_html": str(recorder.html_path), **stats, "elapsed_ms": _elapsed_ms(started),
    }


def _execute_structure(ctx: dict[str, Any]) -> dict:
    payload, request, session, config = ctx["payload"], ctx["request"], ctx["session"], ctx["config"]
    cues, is_sensitive, recorder, started = ctx["cues"], ctx["is_sensitive"], ctx["recorder"], ctx["started"]
    first, last, resolved_scope = ctx["first"], ctx["last"], ctx["resolved_scope"]
    scope_cues = cues[first - 1 : last]
    scope_translation_langs = [] if payload.force_overwrite else [
        lang_key
        for lang_key, track in session.translations.items()
        if any(str(track.texts[pos] or "").strip() for pos in range(first - 1, min(last, len(track.texts))))
    ]
    try:
        struct_res, warnings, stats = ai_local_batch.run_local_structure(
            scope_cues, config, lang=(payload.lang or "ja").strip(), batch_size=payload.batch_size,
            context=payload.context, cue_span=ctx["cue_span"],
            prior_context=ctx["prior_context"], following_context=ctx["following_context"],
            scan_all=bool(payload.scan_all), translation_langs=scope_translation_langs,
            cancel=ctx["cancel_ev"], allow_partial=ctx["allow_partial"],
            on_exchange=ctx["trace_hook"], on_progress=ctx["on_progress"], on_metrics=ctx["on_metrics"],
        )
    except ai_client.AiCancelled:
        return {
            "kind": "structure", "sensitive": is_sensitive, "redacted": is_sensitive,
            "model": config.model, "range": {"from": first, "to": last}, "scope": resolved_scope,
            "applied": False, "cancelled": True, "completed_batches": 0, "batch_count": 0,
            "total_items": 0, "changed": 0, "ops_count": 0, "ops": [],
            "warnings": ["本地结构整理已取消"], "trace_html": str(recorder.html_path),
            "elapsed_ms": _elapsed_ms(started),
        }
    except ai_client.AiError as exc:
        raise from_ai_error(exc) from exc

    if struct_res.get("skipped"):
        return {
            "kind": "structure", "sensitive": is_sensitive, "redacted": is_sensitive,
            "model": config.model, "range": {"from": first, "to": last}, "scope": resolved_scope,
            "skipped": True, "reason": struct_res.get("reason") or "no_structure_issues",
            "applied": False, "input_count": len(scope_cues), "output_count": len(scope_cues),
            "ops": [], "heuristics": struct_res.get("heuristics"), "warnings": warnings,
            "trace_html": str(recorder.html_path), **stats, "elapsed_ms": _elapsed_ms(started),
        }

    global_ops = list(struct_res.get("global_ops") or [])
    new_scope_cues = list(struct_res.get("new_scope_cues") or scope_cues)
    proposal_path_str: str | None = None
    if payload.save_proposal and global_ops and not payload.auto_apply:
        dest = ai_structure.structure_path(
            _output_dir(request), _media_stem(request, session) or "subtitles",
            project_dir=session.project_dir or None,
        )
        dest.parent.mkdir(parents=True, exist_ok=True)
        write_text_atomic(dest, ai_structure.dump_proposal(ai_structure.build_proposal(cues, global_ops, revision=uuid.uuid4().hex)))
        proposal_path_str = str(dest)
        session.bump()

    applied, applied_info = False, None
    if payload.auto_apply and global_ops:
        cancel_tag = "，已中断保留" if stats.get("cancelled") else ""
        apply_label = (payload.checkpoint_label or "").strip()[:120] or f"本地结构整理（第 {first}–{last} 条，{len(global_ops)} 项{cancel_tag}）"
        applied_info = session.replace_range(first, last, new_scope_cues, label=apply_label)
        applied = bool(applied_info.get("changed"))
        if applied:
            note_actor_activity(
                request, session, apply_label, category="local_llm", stage="structure",
                delta=f"{len(scope_cues)}→{len(new_scope_cues)} 条",
                replace_key=ctx["replace_key"], focus_index=first - 1, focus_time=cues[first - 1].start,
            )

    out_ops = [
        {k: item[k] for k in ("id", "op", "index_label", "from_index", "to_index", "i", "char_count_before", "char_count_after")}
        if is_sensitive else item
        for item in (struct_res.get("op_summaries") or [])
    ]
    return {
        "kind": "structure", "sensitive": is_sensitive, "redacted": is_sensitive,
        "model": config.model, "range": {"from": first, "to": last}, "scope": resolved_scope,
        "proposal_path": proposal_path_str, "applied": applied,
        "input_count": len(scope_cues), "output_count": len(new_scope_cues),
        "total_cues_after": len(session.review_cues),
        "shifted_translations": (applied_info or {}).get("shifted_translations", []),
        "ops": out_ops, "heuristics": struct_res.get("heuristics"),
        "warnings": warnings, "trace_html": str(recorder.html_path),
        **stats, "elapsed_ms": _elapsed_ms(started),
    }


def _execute_polish(ctx: dict[str, Any]) -> dict:
    payload, request, session, config = ctx["payload"], ctx["request"], ctx["session"], ctx["config"]
    cues, total, alt_cues = ctx["cues"], ctx["total"], ctx["alt_cues"]
    is_sensitive, recorder, started = ctx["is_sensitive"], ctx["recorder"], ctx["started"]
    first, last, resolved_scope, cue_span = ctx["first"], ctx["last"], ctx["resolved_scope"], ctx["cue_span"]

    polish_targets: list[int] | None = None
    if payload.indices:
        polish_targets = []
        for raw_i in payload.indices:
            idx = int(raw_i)
            if not 1 <= idx <= total:
                raise HTTPException(status_code=422, detail=f"条号 #{idx} 越界（共 {total} 条）")
            if first <= idx <= last and idx not in polish_targets:
                polish_targets.append(idx)
    elif payload.from_anomalies:
        cached = getattr(session, "_last_anomaly_scan", None)
        if not isinstance(cached, dict) or not cached.get("indices"):
            return {
                "kind": "polish", "sensitive": is_sensitive, "redacted": is_sensitive,
                "model": config.model, "range": {"from": first, "to": last}, "scope": resolved_scope,
                "skipped": True, "reason": "no_cached_anomalies", "applied": False,
                "applied_changed": 0, "total_items": 0, "changed": 0, "changed_indices": [],
                "batch_count": 0, "warnings": ["没有缓存的异常巡检条号，已跳过"],
                "trace_html": str(recorder.html_path), "elapsed_ms": _elapsed_ms(started),
            }
        polish_targets = sorted({int(i) for i in cached["indices"] if first <= int(i) <= last})

    if polish_targets is not None and not polish_targets:
        return {
            "kind": "polish", "sensitive": is_sensitive, "redacted": is_sensitive,
            "model": config.model, "range": {"from": first, "to": last}, "scope": resolved_scope,
            "skipped": True, "reason": "empty_target_indices", "applied": False,
            "applied_changed": 0, "total_items": 0, "changed": 0, "changed_indices": [],
            "batch_count": 0, "warnings": [], "trace_html": str(recorder.html_path),
            "elapsed_ms": _elapsed_ms(started),
        }

    texts_b = [cue.text for cue in alt_cues] if (payload.dual and alt_cues) else None
    try:
        proposal, warnings, stats = ai_local_batch.run_local_polish(
            ctx["scope_texts"], config, lang=(payload.lang or "ja").strip(),
            batch_size=payload.batch_size, context=payload.context, cue_span=cue_span,
            target_indices=polish_targets, prior_context=ctx["prior_context"],
            following_context=ctx["following_context"], glossary=ctx["glossary_entries"],
            b_refs=ctx["b_refs"] if payload.dual else None, texts_b=texts_b,
            cancel=ctx["cancel_ev"], allow_partial=ctx["allow_partial"],
            on_exchange=ctx["trace_hook"], on_progress=ctx["on_progress"], on_metrics=ctx["on_metrics"],
        )
    except ai_client.AiCancelled:
        return {
            "kind": "polish", "sensitive": is_sensitive, "redacted": is_sensitive,
            "model": config.model, "range": {"from": first, "to": last}, "scope": resolved_scope,
            "applied": False, "applied_changed": 0, "cancelled": True, "completed_batches": 0,
            "total_items": 0, "changed": 0, "changed_indices": [],
            "warnings": ["本地润色在完成第 1 批前已取消"],
            "trace_html": str(recorder.html_path), "elapsed_ms": _elapsed_ms(started),
        }
    except ai_client.AiError as exc:
        raise from_ai_error(exc) from exc

    proposal_path_str: str | None = None
    if payload.save_proposal:
        dest = _proposal_path(request, session, "polish", "")
        dest.parent.mkdir(parents=True, exist_ok=True)
        write_text_atomic(dest, proposals.dump_proposal(proposal))
        proposal_path_str = str(dest)
        session.bump()

    applied, applied_changed = False, 0
    if payload.auto_apply and stats["changed"] > 0:
        cancel_tag = "，已中断保留" if stats.get("cancelled") else ""
        new_cues, applied_changed = proposals.apply_polish_range(cues, list(proposal.get("items") or []), cue_span)
        if applied_changed > 0:
            apply_label = (payload.checkpoint_label or "").strip()[:120] or (
                f"本地短批润色（第 {first}–{last} 条，{applied_changed} 处{cancel_tag}）"
                if cue_span is not None else f"本地短批润色（{applied_changed} 处{cancel_tag}）"
            )
            session.replace_review(new_cues, label=apply_label)
            note_actor_activity(
                request, session, apply_label, category="local_llm", stage="polish",
                delta=f"改 {applied_changed} 处", replace_key=ctx["replace_key"],
                focus_index=first - 1, focus_time=cues[first - 1].start,
            )
            applied = True
    elif proposal_path_str:
        note_actor_activity(
            request, session, f"本地短批润色提案（第 {first}–{last} 条，{stats['changed']} 处）",
            category="local_llm", stage="polish", delta=f"{stats['changed']} 处",
            replace_key=ctx["replace_key"], focus_index=first - 1,
        )

    return {
        "kind": "polish", "sensitive": is_sensitive, "redacted": is_sensitive,
        "model": config.model, "range": {"from": first, "to": last}, "scope": resolved_scope,
        "proposal_path": proposal_path_str, "applied": applied, "applied_changed": applied_changed,
        "warnings": warnings, "trace_html": str(recorder.html_path),
        **stats, "elapsed_ms": _elapsed_ms(started),
    }


def _execute_translate(ctx: dict[str, Any]) -> dict:
    payload, request, session, config = ctx["payload"], ctx["request"], ctx["session"], ctx["config"]
    cues, all_texts, total = ctx["cues"], ctx["all_texts"], ctx["total"]
    is_sensitive, recorder, started = ctx["is_sensitive"], ctx["recorder"], ctx["started"]
    first, last, resolved_scope, cue_span = ctx["first"], ctx["last"], ctx["resolved_scope"], ctx["cue_span"]

    dst_lang = (payload.dst_lang or "").strip()
    if not dst_lang:
        raise HTTPException(status_code=422, detail="本地短批翻译必须指定目标语种 dst_lang")
    existing_track = session.translations.get(dst_lang)
    track_aligned = existing_track is not None and len(existing_track.texts) == total
    existing_scope_texts = list(existing_track.texts[first - 1 : last]) if track_aligned else None

    translate_targets: list[int] | None = None
    if payload.indices:
        translate_targets = []
        for raw_i in payload.indices:
            idx = int(raw_i)
            if not 1 <= idx <= total:
                raise HTTPException(status_code=422, detail=f"条号 #{idx} 越界（共 {total} 条）")
            if first <= idx <= last and idx not in translate_targets:
                translate_targets.append(idx)
    elif payload.only_missing or payload.only_stale:
        translate_targets = []
        for idx in range(first, last + 1):
            pos = idx - 1
            if not track_aligned:
                if payload.only_missing:
                    translate_targets.append(idx)
                continue
            cur_tr = (existing_track.texts[pos] or "").strip()
            base_text = existing_track.base[pos] if pos < len(existing_track.base) else ""
            if (payload.only_missing and not cur_tr) or (payload.only_stale and cur_tr and base_text != all_texts[pos]):
                translate_targets.append(idx)

    if translate_targets is not None and not translate_targets:
        return {
            "kind": "translate", "lang": dst_lang, "sensitive": is_sensitive, "redacted": is_sensitive,
            "model": config.model, "range": {"from": first, "to": last}, "scope": resolved_scope,
            "skipped": True, "reason": "all_up_to_date", "applied": False, "applied_changed": 0,
            "incremental": True, "batch_count": 0, "total_items": 0, "changed": 0, "changed_indices": [],
            "warnings": [], "trace_html": str(recorder.html_path), "elapsed_ms": _elapsed_ms(started),
        }

    prior_pairs = [
        {"src": all_texts[pos], "dst": existing_track.texts[pos] if track_aligned and pos < len(existing_track.texts) else ""}
        for pos in range(max(0, first - 1 - ai_local_batch.ROLLING_CONTEXT_CUES), first - 1)
    ]
    try:
        proposal, warnings, stats = ai_local_batch.run_local_translate(
            ctx["scope_texts"], config, dst_lang=dst_lang, src_lang=(payload.lang or "ja").strip(),
            batch_size=payload.batch_size, context=payload.context, cue_span=cue_span,
            target_indices=translate_targets, existing_translations=existing_scope_texts,
            prior_pairs=prior_pairs, glossary=ctx["glossary_entries"],
            style_profile=resolve_effective_style_profile(
                request, session, str(payload.style_profile if payload.style_profile is not None else ""), empty_means_off=True
            ),
            cancel=ctx["cancel_ev"], allow_partial=ctx["allow_partial"],
            on_exchange=ctx["trace_hook"], on_progress=ctx["on_progress"], on_metrics=ctx["on_metrics"],
        )
    except ai_client.AiCancelled:
        return {
            "kind": "translate", "lang": dst_lang, "sensitive": is_sensitive, "redacted": is_sensitive,
            "model": config.model, "range": {"from": first, "to": last}, "scope": resolved_scope,
            "applied": False, "applied_changed": 0, "cancelled": True, "completed_batches": 0,
            "total_items": 0, "changed": 0, "changed_indices": [],
            "warnings": ["本地翻译在完成第 1 批前已取消"],
            "trace_html": str(recorder.html_path), "elapsed_ms": _elapsed_ms(started),
        }
    except ai_client.AiError as exc:
        raise from_ai_error(exc) from exc

    proposal_path_str = None
    if payload.save_proposal:
        dest = _proposal_path(request, session, "translate", dst_lang)
        dest.parent.mkdir(parents=True, exist_ok=True)
        write_text_atomic(dest, proposals.dump_proposal(proposal))
        proposal_path_str = str(dest)
        session.bump()

    applied, applied_changed = False, 0
    if payload.auto_apply and stats["changed"] > 0:
        cancel_tag = "，已中断保留" if stats.get("cancelled") else ""
        changed_set = set(stats.get("changed_indices") or [])
        updates = {
            int(item["i"]) - 1: str(item.get("after") or "")
            for item in proposal.get("items") or []
            if (not changed_set or int(item["i"]) in changed_set) and str(item.get("after") or "").strip()
        }
        track = session.translations.get(dst_lang)
        merged_texts, merged_base, changed_pos, _kept = merge_translation_texts(
            all_texts,
            track.texts if track is not None and len(track.texts) == total else None,
            track.base if track is not None and len(track.base) == total else None,
            updates, skip_empty=True, sync_unchanged_base=True,
        )
        applied_changed = len(changed_pos)
        inc_tag = "增量" if stats.get("incremental") else ""
        apply_label = (payload.checkpoint_label or "").strip()[:120] or (
            f"本地短批{inc_tag}翻译 {dst_lang}（第 {first}–{last} 条，{len(updates)} 条{cancel_tag}）"
            if cue_span is not None else f"本地短批{inc_tag}翻译 {dst_lang}（{len(updates)} 条{cancel_tag}）"
        )
        session.set_translation(
            TranslationTrack(
                lang=dst_lang, texts=merged_texts, base=merged_base,
                created_at=track.created_at if track is not None else time.time(), entry="local-batch",
            ),
            label=apply_label, ai_indices=set(updates.keys()),
        )
        note_actor_activity(
            request, session, apply_label, category="local_llm", stage="translate",
            delta=f"+{len(updates)} 条译文", replace_key=ctx["replace_key"],
            focus_index=first - 1, focus_time=cues[first - 1].start,
        )
        applied = True
    elif proposal_path_str:
        note_actor_activity(
            request, session, f"本地短批翻译提案 {dst_lang}（第 {first}–{last} 条，{stats['changed']} 条）",
            category="local_llm", stage="translate", delta=f"{stats['changed']} 条",
            replace_key=ctx["replace_key"], focus_index=first - 1,
        )

    return {
        "kind": "translate", "lang": dst_lang, "sensitive": is_sensitive, "redacted": is_sensitive,
        "model": config.model, "range": {"from": first, "to": last}, "scope": resolved_scope,
        "proposal_path": proposal_path_str, "applied": applied, "applied_changed": applied_changed,
        "warnings": warnings, "trace_html": str(recorder.html_path),
        **stats, "elapsed_ms": _elapsed_ms(started),
    }


_DISPATCH = {
    "arbitrate": _execute_arbitrate,
    "anomaly_scan": _execute_anomaly_scan,
    "structure": _execute_structure,
    "polish": _execute_polish,
    "translate": _execute_translate,
}


def execute_local_batch(
    *,
    payload: Any,
    kind: str,
    request: Request,
    session: Session,
    config: ai_client.AiConfig,
    is_sensitive: bool,
    recorder: ai_trace.LocalTraceRecorder,
    trace_hook,
    on_progress,
    on_metrics=None,
    cancel_ev: threading.Event | None = None,
    resolved_first: int = 1,
    resolved_last: int | None = None,
    resolved_scope: dict | None = None,
    replace_key: str = "",
) -> dict:
    """统一准备共享上下文并分派到对应本地批处理策略函数。"""
    cues = session.review_cues
    all_texts = [cue.text for cue in cues]
    total = len(all_texts)
    alt_cues = list(session.alt_review.cues) if session.alt_review else None
    b_refs = aligned_b_refs(cues, alt_cues) if (payload.dual or kind == "arbitrate") and alt_cues else None
    glossary_entries = [
        entry.to_dict()
        for entry in glossary_store.load_entities(
            _output_dir(request),
            session.media_path,
            project_dir=session.project_dir or None,
            collection_id=resolve_project_collection_id(request, session),
        )
    ]
    first = resolved_first
    last = resolved_last if resolved_last is not None else total
    cue_span = None if (first, last) == (1, total) else (first, last)
    ctx = {
        "payload": payload, "kind": kind, "request": request, "session": session,
        "config": config, "is_sensitive": is_sensitive, "recorder": recorder,
        "trace_hook": trace_hook, "on_progress": on_progress, "on_metrics": on_metrics,
        "cancel_ev": cancel_ev, "allow_partial": bool(payload.save_partial_on_cancel),
        "cues": cues, "all_texts": all_texts, "total": total, "alt_cues": alt_cues,
        "b_refs": b_refs, "glossary_entries": glossary_entries,
        "first": first, "last": last, "cue_span": cue_span,
        "resolved_scope": resolved_scope, "replace_key": replace_key,
        "scope_texts": all_texts[first - 1 : last],
        "prior_context": all_texts[max(0, first - 1 - ai_local_batch.ROLLING_CONTEXT_CUES) : first - 1],
        "following_context": all_texts[last : last + 1],
        "started": time.perf_counter(),
    }
    return _DISPATCH[kind](ctx)
