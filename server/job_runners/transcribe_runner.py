"""转写、双引擎协同、复核比对与区间合并执行器。"""

from __future__ import annotations

import difflib
import logging
import time
from pathlib import Path

from core.procutil import CommandCancelled

from .. import payloads
from ..job_registry import JobManagerBase, JobRecord

log = logging.getLogger("kikusub.server.jobs")


def _range_replaces_cue(cue, start_s: float, limit: float) -> bool:
    """判断旧字幕是否真的被这次区间重转“覆盖”，而不是只在边缘被切到。"""
    overlap = min(float(cue.end), limit) - max(float(cue.start), start_s)
    if overlap <= 0:
        return False
    cue_dur = max(0.001, float(cue.end) - float(cue.start))
    midpoint = (float(cue.start) + float(cue.end)) / 2.0
    return overlap / cue_dur >= 0.5 or (start_s <= midpoint <= limit)


def _range_similarity(
    old_cues,
    fresh_cues,
    start_s: float | None,
    end_s: float | None,
) -> tuple[int, float | None]:
    """比较旧字幕区间与本次新识别字幕的覆盖条数和文本相似度（不改写会话）。"""
    if start_s is None:
        return 0, None
    limit = end_s if end_s is not None else float("inf")
    old_in_range = [cue for cue in old_cues if _range_replaces_cue(cue, start_s, limit)]
    old_text = "".join(str(cue.text or "").strip() for cue in old_in_range)
    new_text = "".join(str(cue.text or "").strip() for cue in fresh_cues)
    if not old_text and not new_text:
        ratio = 1.0
    elif not old_text or not new_text:
        ratio = 0.0
    else:
        ratio = round(difflib.SequenceMatcher(None, old_text, new_text).ratio(), 4)
    return len(old_in_range), ratio


def _should_save_receipt(request, apply: str) -> bool:
    return (
        apply not in {"dry_run", "replace_range"}
        and not bool(getattr(request, "alt_review", False))
        and not bool(getattr(request, "dry_run", False))
        and bool(getattr(request, "persist_files", True))
    )


def _engine_label(key: str) -> str:
    from core import engines

    spec = engines.spec_or_none(str(key or "").strip())
    return spec.label if spec is not None else str(key or "")


def _alignment_summary_from_report(report: dict | None) -> str:
    if not isinstance(report, dict):
        return ""
    for sec in report.get("sections") or []:
        if isinstance(sec, dict) and sec.get("id") == "align":
            return str(sec.get("headline") or "")
    return ""


def _persist_run_receipt(
    manager: JobManagerBase,
    request,
    result_dict: dict,
    *,
    job_id: str,
    mode: str = "single",
    secondary_engine: str = "",
    secondary_error: str = "",
    secondary_cancelled: bool = False,
    elapsed_s: float | None = None,
    cue_count_initial: int | None = None,
    alt_cue_count: int = 0,
    ensemble_count: int = 0,
) -> dict | None:
    try:
        from core import report_v2

        primary_key = str(getattr(request, "engine_key", "") or "")
        report_data = result_dict.get("report") if isinstance(result_dict.get("report"), dict) else {}
        media_p = str(getattr(request, "media_path", "") or "")
        dur_s = float(getattr(request, "media_duration_s", 0.0) or 0.0)
        elapsed_val = float(
            elapsed_s if elapsed_s is not None else (result_dict.get("elapsed") or 0.0)
        )
        cues_cnt = int(
            cue_count_initial
            if cue_count_initial is not None
            else (result_dict.get("cue_count") or len(result_dict.get("cues") or []))
        )
        receipt = report_v2.build_run_receipt(
            media_path=media_p,
            media_name=Path(media_p).name if media_p else "",
            media_duration_s=dur_s,
            job_id=job_id,
            mode=mode,
            primary_engine=primary_key,
            primary_engine_label=_engine_label(primary_key),
            secondary_engine=secondary_engine,
            secondary_engine_label=_engine_label(secondary_engine) if secondary_engine else "",
            secondary_error=secondary_error,
            secondary_cancelled=secondary_cancelled,
            elapsed_s=elapsed_val,
            cue_count_initial=cues_cnt,
            alt_cue_count=alt_cue_count,
            ensemble_count=ensemble_count,
            separate_vocals=bool(getattr(request, "separate_vocals", False)),
            separate_mode=str(getattr(request, "separate_mode", "") or "")
            if getattr(request, "separate_vocals", False)
            else "",
            alignment_summary=_alignment_summary_from_report(report_data),
            interrupted=bool(result_dict.get("interrupted", False)),
            time_slice_desc=str(result_dict.get("time_slice_desc") or "全片完整转录"),
            out_filename=str(result_dict.get("out_filename") or ""),
            out_path=str(result_dict.get("out_path") or ""),
            report_data=report_data,
        )
        report_v2.save_run_receipt(
            manager._output_dir,
            media_p,
            receipt,
            project_dir=getattr(request, "project_dir", None) or None,
        )
        return receipt
    except Exception:  # noqa: BLE001
        log.debug("落盘 Report v2 转写回执失败", exc_info=True)
        return None


def _clip_retry_request_to_gap(
    review_cues,
    start_s: float,
    end_s: float,
    *,
    pad_s: float = 0.05,
    min_gap_s: float = 0.6,
) -> tuple[float, float, bool]:
    """短选区 retry 音频窗安全边界保护。"""
    if not review_cues or end_s <= start_s:
        return start_s, end_s, False
    kept = [cue for cue in review_cues if not _range_replaces_cue(cue, start_s, end_s)]
    new_s = float(start_s)
    new_e = float(end_s)
    left_clips = [float(c.end) for c in kept if float(c.start) < start_s < float(c.end)]
    if left_clips:
        new_s = max(left_clips) + pad_s
    right_clips = [float(c.start) for c in kept if float(c.start) < end_s < float(c.end)]
    if right_clips:
        new_e = min(right_clips) - pad_s
    if (new_s > start_s or new_e < end_s) and (new_e - new_s) >= min_gap_s:
        return round(new_s, 3), round(new_e, 3), True
    return start_s, end_s, False


def _clamp_fresh_to_kept(
    kept,
    fresh,
    *,
    min_dur: float = 0.25,
    max_eaten_ratio: float = 0.60,
    strict: bool = True,
):
    """将局部重识出的新句边界夹紧到邻近保留句之间，并拦截残片/邻句尾音泄露/邻句重复。"""
    from core.subtitles import SubtitleCue

    if not kept or not fresh:
        return list(fresh)
    effective_min_dur = float(min_dur) if strict else 0.05
    out = []
    for cue in fresh:
        s0, e0 = float(cue.start), float(cue.end)
        orig_dur = max(0.0, e0 - s0)
        s, e = s0, e0
        covered = False
        invaded_neighbors = []
        for other in kept:
            os, oe = float(other.start), float(other.end)
            if os <= s0 and oe >= e0:
                covered = True
                break
            if oe > s and os < s:
                if s0 < oe - 0.05:
                    invaded_neighbors.append(other)
                s = oe
            if os < e and oe > e:
                if e0 > os + 0.05:
                    invaded_neighbors.append(other)
                e = os
        if covered or s >= e:
            continue

        clamped_dur = e - s
        if clamped_dur < effective_min_dur:
            continue
        if strict and orig_dur > 0.0 and (orig_dur - clamped_dur) / orig_dur > max_eaten_ratio:
            continue

        if strict:
            fk = payloads.clean_text_key(cue.text)
            if invaded_neighbors:
                leaked = False
                for nb in invaded_neighbors:
                    nk = payloads.clean_text_key(nb.text)
                    if not fk or len(fk) <= 3:
                        leaked = True
                        break
                    if nk:
                        sim = difflib.SequenceMatcher(None, fk, nk, autojunk=False).ratio()
                        if (
                            sim >= 0.55
                            or nk.endswith(fk)
                            or nk.startswith(fk)
                            or fk.endswith(nk)
                            or fk.startswith(nk)
                        ):
                            leaked = True
                            break
                if leaked:
                    continue

            if fk:
                dup = False
                for other in kept:
                    gap = max(0.0, s - float(other.end), float(other.start) - e)
                    if gap > 0.5:
                        continue
                    nk = payloads.clean_text_key(other.text)
                    if not nk:
                        continue
                    if fk == nk or (len(fk) >= 3 and (nk.endswith(fk) or nk.startswith(fk))):
                        dup = True
                        break
                if dup:
                    continue

        out.append(SubtitleCue(round(s, 3), round(e, 3), cue.text))
    return out


def merge_replace_range(
    review_cues,
    fresh,
    start_s: float,
    end_s: float | None,
    *,
    strict_clamp: bool = True,
):
    """``replace_range`` 的纯函数版本：只替换真正被区间覆盖的旧字幕，并对新句做邻句边界避让。"""
    from core.cues import _unique_sorted_cues

    limit = end_s if end_s is not None else float("inf")
    kept = [cue for cue in review_cues if not _range_replaces_cue(cue, start_s, limit)]
    clamped = _clamp_fresh_to_kept(kept, fresh, strict=strict_clamp)
    clamped = [cue for cue in clamped if str(cue.text or "").strip()]
    return _unique_sorted_cues([*kept, *clamped], keep_empty=True)


def first_cue_in_range(cues, start_s: float, end_s: float | None) -> int | None:
    """时间轴里第一条与区间真正重叠的字幕（0 基）。"""
    limit = end_s if end_s is not None else float("inf")
    for index, cue in enumerate(cues):
        if float(cue.end) > start_s and float(cue.start) < limit:
            return index
    return None


def target_cue_index(merged, fresh, start_s: float, end_s: float | None) -> int | None:
    """这次局部转写完成后，核对台应该选中的那一条在合并时间轴里的下标。"""
    fresh_hit = first_cue_in_range(fresh, start_s, end_s)
    if fresh_hit is not None:
        wanted = fresh[fresh_hit]
        limit = end_s if end_s is not None else float("inf")
        for index, cue in enumerate(merged):
            if cue.start == wanted.start and cue.end == wanted.end and cue.text == wanted.text:
                return index
        for index, cue in enumerate(merged):
            if cue.text == wanted.text and float(cue.end) > start_s and float(cue.start) < limit:
                return index
    return first_cue_in_range(merged, start_s, end_s)


def resolve_engine(manager: JobManagerBase, engine_key: str):
    if manager._engine_resolver is not None:
        return manager._engine_resolver(engine_key)
    from core.pipeline import resolve_engine as core_resolve_engine

    return core_resolve_engine(engine_key)


def transcribe_windows_separated(
    manager: JobManagerBase,
    job: JobRecord,
    media_path: Path,
    engine_key: str,
    engine_config,
    windows: list[dict],
    on_window,
) -> list[dict]:
    """先分离每个窗口的人声，再把分离轨送引擎（`listen --separate`）。"""
    from core import audio_cache, separate as separate_mod
    from core.transcribe import load_audio_for_transcription

    if not separate_mod.available():
        raise RuntimeError("人声分离依赖未安装（缺少 demucs）。")
    manager._idle.release_now("人声分离前让出显存")
    manager._progress(job, 0.04, "正在准备人声分离（Demucs htdemucs）…")
    engine = resolve_engine(manager, engine_key)
    loudnorm = bool(getattr(engine_config, "enable_loudnorm", True))
    results: list[dict] = []
    total = len(windows)
    for position, window in enumerate(windows):
        if job.token is not None and job.token.is_set():
            raise CommandCancelled("复核已取消")
        start = float(window["start"])
        end = float(window["end"])
        ratio = 0.06 + 0.9 * (position / max(1, total))

        def _progress(part: float, message: str) -> None:
            manager._progress(job, ratio + 0.9 / total * max(0.0, min(1.0, part)), message)

        vocals = audio_cache.ensure_vocals_wav(
            media_path,
            start=start,
            end=end,
            separator=separate_mod.separate_to_wav,
            cancel_event=job.token,
            progress_cb=_progress,
        )
        audio = load_audio_for_transcription(vocals, enable_loudnorm=loudnorm)
        text = engine.transcribe_window(audio, config=engine_config)
        results.append(
            {
                "index": int(window.get("index", position)),
                "start": round(start, 3),
                "end": round(end, 3),
                "text": (text or "").strip(),
            }
        )
        on_window(position + 1, total)
    return results


def run_compare(
    manager: JobManagerBase,
    job: JobRecord,
    media_path: Path,
    engine_key: str,
    engine_config,
    windows: list[dict],
    media_id: str = "",
    separate_vocals: bool = False,
) -> None:
    from core import engines as engine_registry
    from core.second_opinion import transcribe_windows

    job.status = "running"
    job.started_at = time.time()
    name = engine_registry.get(engine_key).label
    manager._emit(job, {"type": "start", "job": job.snapshot()})
    started = time.time()
    try:
        manager._idle.release_others(engine_key, reason="另一引擎复核")
        manager._progress(job, 0.02, f"正在加载 {name}（换引擎约 20–40 秒）…")

        def on_window(done: int, total: int) -> None:
            ratio = 0.05 + 0.93 * (done / max(1, total))
            manager._progress(job, ratio, f"正在用 {name} 复核第 {done}/{total} 条…")

        if separate_vocals:
            with manager._idle.hold(engine_key, reason="另一引擎复核"):
                texts = transcribe_windows_separated(
                    manager, job, media_path, engine_key, engine_config, windows, on_window
                )
        else:
            with manager._idle.hold(engine_key, reason="另一引擎复核"):
                texts = transcribe_windows(
                    resolve_engine(manager, engine_key),
                    windows,
                    media_path=media_path,
                    config=engine_config,
                    progress_cb=on_window,
                    cancel_event=job.token,
                )
        job.ratio = 1.0
        job.percent = 100
        job.stage = f"{name} 复核完成"
        job.result = {
            "kind": "compare",
            "engine": engine_key,
            "engine_name": name,
            "media_id": media_id,
            "elapsed": round(time.time() - started, 2),
            "separate": bool(separate_vocals),
            "texts": texts,
        }
        manager._idle.touch(engine_key)
        log.info("复核完成 | job=%s | engine=%s | 条数=%s", job.id, engine_key, len(texts))
        manager._finish(job, "done")
    except CommandCancelled:
        manager._idle.touch(engine_key)
        manager._finish(job, "cancelled", error="复核已取消")
    except Exception as exc:  # noqa: BLE001
        manager._idle.touch(engine_key)
        log.exception("复核失败 | job=%s", job.id)
        manager._finish(job, "error", error=str(exc))
    finally:
        manager._idle.touch(engine_key)
        manager._registry.finish(job.token)


def rescue_baseline_text(session, start_s, end_s) -> str:
    """急救候选条里「当前稿」那一行：选区里现有字幕的原文（只读）。"""
    if session is None or start_s is None:
        return ""
    limit = float(end_s) if end_s is not None else float("inf")
    try:
        with session.lock:
            cues = [
                cue
                for cue in session.review_cues
                if _range_replaces_cue(cue, float(start_s), limit)
            ]
    except Exception:  # noqa: BLE001 - 对照文字读不到不影响候选
        return ""
    return "\n".join(str(cue.text or "").strip() for cue in cues if str(cue.text or "").strip())


def rescue_alt_text(session, start_s, end_s) -> dict:
    """急救候选里并列展示的 B 轨同窗字幕（只读）。"""
    empty = {"exists": False, "engine": "", "text": ""}
    if session is None or start_s is None:
        return empty
    limit = float(end_s) if end_s is not None else float("inf")
    try:
        with session.lock:
            alt = getattr(session, "alt_review", None)
            if alt is None or not getattr(alt, "cues", None):
                return empty
            engine = str(getattr(alt, "engine", "") or "")
            cues = [
                cue
                for cue in alt.cues
                if _range_replaces_cue(cue, float(start_s), limit)
            ]
    except Exception:  # noqa: BLE001 - B 轨对照读不到不影响候选
        return empty
    joined = "\n".join(str(cue.text or "").strip() for cue in cues if str(cue.text or "").strip())
    return {"exists": True, "engine": engine, "text": joined}


def dry_run_summary(
    session,
    request,
    cues,
    job=None,
    *,
    drop_noisy_cues: bool = False,
    rescue=None,
) -> dict:
    """试探重识摘要：只读取原区间对照计算指标，绝不写回或推进工作区版本。"""
    from core.cues import _unique_sorted_cues
    from core.retry_quality import assess_retry_cues, filter_noisy_cues

    raw_fresh = _unique_sorted_cues(cues)
    start_s = getattr(request, "start_s", None)
    end_s = getattr(request, "end_s", None)
    would_replace = 0
    similarity: float | None = None
    session_cue_count = 0
    dropped_noisy = 0
    fresh = raw_fresh
    if session is not None:
        with session.lock:
            session_cue_count = len(session.review_cues)
            if start_s is not None:
                limit = end_s if end_s is not None else float("inf")
                kept = [
                    cue
                    for cue in session.review_cues
                    if not _range_replaces_cue(cue, start_s, limit)
                ]
                fresh = _clamp_fresh_to_kept(kept, raw_fresh, strict=True)
            if drop_noisy_cues:
                fresh, dropped_noisy = filter_noisy_cues(fresh)
            would_replace, similarity = _range_similarity(
                session.review_cues, fresh, start_s, end_s
            )
    elif drop_noisy_cues:
        fresh, dropped_noisy = filter_noisy_cues(fresh)
    quality = assess_retry_cues(fresh)
    job_result = getattr(job, "result", None) or {}
    seg_stats = job_result.get("segment_stats") or {}
    summary = {
        "applied": "dry_run",
        "dry_run": True,
        "engine": str(getattr(request, "engine_key", "") or ""),
        "range": {"start": start_s, "end": end_s},
        "cues": [{"start": c.start, "end": c.end, "text": c.text} for c in fresh],
        "cue_count": len(fresh),
        "char_count": sum(len(c.text) for c in fresh),
        "quality": quality,
        "would_replace": would_replace,
        "similarity": similarity,
        "short_clip_fallback": bool(seg_stats.get("short_clip_fallback", False)),
        "clipped_to_gap": bool(job_result.get("clipped_to_gap", False)),
        "dropped_noisy": dropped_noisy,
        "session_cue_count": session_cue_count,
    }
    if rescue is not None:
        payload = rescue.to_dict()
        payload["baseline"]["text"] = rescue_baseline_text(session, start_s, end_s)
        payload["b_track"] = rescue_alt_text(session, start_s, end_s)
        summary["rescue"] = payload
        summary["dry_run"] = True
    return summary


def apply_cues(
    session,
    request,
    cues,
    apply: str,
    job=None,
    *,
    checkpoint_label: str | None = None,
    actor: str = "",
    reject_noisy: bool = False,
    reject_weak: bool = False,
    drop_noisy_cues: bool = False,
) -> dict:
    """把一次转写的结果合并进会话。返回给前端的状态摘要。"""
    from core.cues import _unique_sorted_cues
    from core.retry_quality import assess_retry_cues, filter_noisy_cues

    raw_fresh = _unique_sorted_cues(cues)
    start_s = getattr(request, "start_s", None)
    end_s = getattr(request, "end_s", None)
    is_formal_range = (
        apply == "replace_range"
        and start_s is not None
        and (
            bool(getattr(request, "write_audit", False))
            or (job is not None and getattr(job, "kind", "") == "dual")
        )
    )
    dropped_noisy = 0
    with session.lock:
        before = len(session.review_cues)
        similarity: float | None = None
        would_replace = 0
        if apply == "append":
            fresh = raw_fresh
            merged = _unique_sorted_cues([*session.review_cues, *fresh], keep_empty=True)
        elif apply == "replace_range" and start_s is not None:
            limit = end_s if end_s is not None else float("inf")
            kept = [
                cue
                for cue in session.review_cues
                if not _range_replaces_cue(cue, start_s, limit)
            ]
            fresh = _clamp_fresh_to_kept(kept, raw_fresh, strict=not is_formal_range)
            if not is_formal_range and drop_noisy_cues:
                fresh, dropped_noisy = filter_noisy_cues(fresh)
            would_replace, similarity = _range_similarity(session.review_cues, fresh, start_s, end_s)
            merged = _unique_sorted_cues([*kept, *fresh], keep_empty=True)
        else:
            fresh = raw_fresh
            merged = fresh
        quality = assess_retry_cues(fresh)
        job_result = getattr(job, "result", None) or {}
        seg_stats = job_result.get("segment_stats") or {}

        if (
            apply == "replace_range"
            and start_s is not None
            and not is_formal_range
            and (reject_noisy or reject_weak)
        ):
            blocked: set[str] = set()
            if reject_noisy:
                blocked.update({"empty", "noisy_sfx", "repetitive"})
            if reject_weak:
                blocked.update({"empty", "weak"})
            q_flag = str(quality.get("quality_flag") or "clean")
            if q_flag in blocked:
                return {
                    "applied": "dry_run",
                    "dry_run": True,
                    "rejected_reason": q_flag,
                    "engine": str(getattr(request, "engine_key", "") or ""),
                    "range": {"start": start_s, "end": end_s},
                    "cues": [{"start": c.start, "end": c.end, "text": c.text} for c in fresh],
                    "cue_count": len(fresh),
                    "fresh_count": len(fresh),
                    "char_count": sum(len(c.text) for c in fresh),
                    "quality": quality,
                    "would_replace": would_replace,
                    "similarity": similarity,
                    "short_clip_fallback": bool(seg_stats.get("short_clip_fallback", False)),
                    "clipped_to_gap": bool(job_result.get("clipped_to_gap", False)),
                    "dropped_noisy": dropped_noisy,
                    "session_cue_count": before,
                }

        session.latest_cues = list(fresh)
        if apply == "replace_range" and start_s is not None:
            limit = end_s if end_s is not None else float("inf")
            default_label = (
                f"局部转写 {start_s:.1f}s–{limit:.1f}s"
                if end_s is not None
                else f"局部转写 {start_s:.1f}s 起"
            )
        elif apply == "append":
            default_label = f"追加转写（{len(fresh)} 条）"
        else:
            default_label = f"整片转写（{len(merged)} 条）"
        custom_label = str(checkpoint_label or "").strip()[:120]
        label = custom_label or default_label
        media_p = session.media_path or str(getattr(request, "media_path", "") or "")
        review_kind = str((session.review_source or {}).get("kind") or "")
        qa_synced = 0
        if apply == "replace_range" and start_s is not None and fresh and not is_formal_range:
            from ..payloads import is_qa_detached

            if media_p and not is_qa_detached(session, media_p):
                try:
                    from core import qa as qa_core
                    from core.audit import load_audit_payload

                    cur_qa = session.qa_payload or load_audit_payload(
                        media_p, project_dir=getattr(session, "project_dir", None) or None
                    )
                    hi = float(end_s) if end_s is not None else max(float(c.end) for c in fresh)
                    new_qa, qa_synced = qa_core.reconcile_qa_range(
                        cur_qa,
                        media_p,
                        float(start_s),
                        hi,
                        status="done",
                        resolution="filled",
                        kinds={"coverage", "missed", "ensemble"},
                        cue_count=len(merged),
                        project_dir=getattr(session, "project_dir", None) or None,
                    )
                    if qa_synced > 0:
                        session.set_qa_payload(new_qa, bump=True)
                except Exception:  # noqa: BLE001 - QA 联动绝不阻断补录写回
                    log.debug("局部补录联动更新 QA 队列失败", exc_info=True)
        if is_formal_range:
            audit_payload = str(job_result.get("audit_payload") or "")
            if audit_payload:
                try:
                    from core.audit import (
                        load_audit_payload,
                        merge_audit_payload_range,
                        write_audit_payload,
                    )

                    pdir = getattr(session, "project_dir", None) or None
                    cur_qa = session.qa_payload or (
                        load_audit_payload(media_p, project_dir=pdir) if media_p else ""
                    )
                    merged_qa = merge_audit_payload_range(
                        cur_qa,
                        audit_payload,
                        float(start_s),
                        end_s,
                        cue_count=len(merged),
                    )
                    if media_p:
                        write_audit_payload(media_p, merged_qa, project_dir=pdir)
                    session.set_qa_payload(merged_qa, bump=True)
                except Exception:  # noqa: BLE001 - QA 区间合并不阻断主稿写回
                    log.debug("分章转写区间合并 QA 队列失败", exc_info=True)
        elif apply != "replace_range" and getattr(request, "write_audit", False):
            audit_payload = str(job_result.get("audit_payload") or "")
            if audit_payload:
                session.set_qa_payload(audit_payload, bump=True)
        source = None
        if (
            apply != "replace_range"
            or (is_formal_range and review_kind != "import")
        ) and job is not None:
            source = {
                "kind": "transcription",
                "engine": str(getattr(request, "engine_key", "") or ""),
                "name": Path(str(job_result.get("out_filename") or "")).name,
                "path": str(job_result.get("out_path") or ""),
                "job_id": job.id,
                "at": time.time(),
                "apply": apply,
            }
        session.replace_review(
            merged,
            label=label,
            source=source,
            keep_translations=apply == "replace_range" and start_s is not None,
        )
        session.updated_at = time.time()
        target_index = None
        if apply == "replace_range" and start_s is not None:
            target_index = target_cue_index(merged, fresh, start_s, end_s)
        if actor:
            is_short_retry = (
                apply == "replace_range"
                and not bool(getattr(request, "write_audit", False))
            )
            added_cnt = max(0, len(merged) - before)
            delta_str = f"+{added_cnt} 条" if added_cnt > 0 else f"{len(fresh)} 条"
            session.note_activity(
                source=actor,
                label=label,
                category="retry" if is_short_retry else "transcribe",
                stage="retry" if is_short_retry else "transcribe",
                scope_label=getattr(job, "scope_label", "") if job is not None else "",
                delta=delta_str,
                focus_index=target_index,
                focus_time=start_s,
            )
        return {
            "applied": apply,
            "engine": str(getattr(request, "engine_key", "") or ""),
            "checkpoint_label": label,
            "cues": [{"start": c.start, "end": c.end, "text": c.text} for c in fresh],
            "cue_count": len(merged),
            "fresh_count": len(fresh),
            "char_count": sum(len(c.text) for c in fresh),
            "quality": quality,
            "added": max(0, len(merged) - before),
            "qa_synced": qa_synced,
            "removed": max(0, before + len(fresh) - len(merged)),
            "target_index": target_index,
            "similarity": similarity,
            "short_clip_fallback": bool(seg_stats.get("short_clip_fallback", False)),
            "clipped_to_gap": bool(job_result.get("clipped_to_gap", False)),
            "dropped_noisy": dropped_noisy,
        }


def apply_alt_review(manager: JobManagerBase, session, request, cues, job=None) -> dict:
    """把一次整片转写写进「双引擎复核」第二列，核对台零改动。"""
    from core.cues import _unique_sorted_cues

    fresh = _unique_sorted_cues(cues)
    job_result = getattr(job, "result", None) or {}
    with session.lock:
        source = {
            "kind": "transcription",
            "engine": str(getattr(request, "engine_key", "") or ""),
            "name": Path(str(job_result.get("out_filename") or "")).name,
            "path": str(job_result.get("out_path") or ""),
            "job_id": job.id if job is not None else "",
            "at": time.time(),
            "apply": "alt_review",
        }
        media_path = session.media_path or str(getattr(request, "media_path", "") or "")
        replace_range = None
        if getattr(request, "alt_review_range", False) and request.start_s is not None:
            replace_range = (float(request.start_s), request.end_s)
        session.set_alt_review(
            engine=str(getattr(request, "engine_key", "") or ""),
            cues=fresh,
            source=source,
            params=dict(getattr(request, "param_values", {}) or {}),
            media_path=media_path,
            output_dir=manager._output_dir,
            replace_range=replace_range,
        )
        return {
            "applied": "alt_review_range" if replace_range else "alt_review",
            "alt_review": True,
            "alt_engine": str(getattr(request, "engine_key", "") or ""),
            "alt_count": len(fresh),
            "cue_count": len(session.review_cues),
            "added": 0,
            "removed": 0,
            "target_index": None,
        }


def run_transcribe(
    manager: JobManagerBase,
    job: JobRecord,
    request,
    session=None,
    apply: str = "replace",
    checkpoint_label: str | None = None,
    actor: str = "",
    reject_noisy: bool = False,
    reject_weak: bool = False,
    drop_noisy_cues: bool = False,
) -> None:
    job.status = "running"
    job.started_at = time.time()
    manager._emit(job, {"type": "start", "job": job.snapshot()})
    try:
        runner = manager._runner
        if runner is None:
            from core.pipeline import run_transcription

            runner = run_transcription
        engine_key = str(getattr(request, "engine_key", "") or "")
        if engine_key:
            manager._idle.release_others(engine_key, reason="整片任务开始")
        clipped_to_gap = False
        if (
            session is not None
            and not getattr(request, "alt_review", False)
            and apply in {"dry_run", "replace_range"}
            and not bool(getattr(request, "write_audit", False))
            and getattr(request, "start_s", None) is not None
            and getattr(request, "end_s", None) is not None
        ):
            with session.lock:
                existing_cues = list(session.review_cues)
            eff_s, eff_e, clipped_to_gap = _clip_retry_request_to_gap(
                existing_cues, float(request.start_s), float(request.end_s)
            )
            if clipped_to_gap:
                request.start_s = eff_s
                request.end_s = eff_e
        out_dir = Path(getattr(request, "export_dir", None) or manager._output_dir)
        with manager._idle.hold(engine_key, reason="整片任务"):
            result = runner(
                request,
                on_progress=lambda ratio, stage: manager._progress(job, ratio, stage),
                cancel_event=job.token,
                output_dir=out_dir,
            )
        job.ratio = 1.0
        job.percent = 100
        job.result = result.to_dict()
        job.result["media_id"] = request.media_id
        job.result["export_dir"] = str(out_dir)
        job.result["clipped_to_gap"] = clipped_to_gap
        if apply == "dry_run":
            job.result.update(
                dry_run_summary(
                    session,
                    request,
                    result.cues,
                    job,
                    drop_noisy_cues=drop_noisy_cues,
                    rescue=getattr(result, "rescue", None),
                )
            )
        elif session is not None:
            if getattr(request, "alt_review", False):
                job.result.update(apply_alt_review(manager, session, request, result.cues, job))
            else:
                job.result.update(
                    apply_cues(
                        session,
                        request,
                        result.cues,
                        apply,
                        job,
                        checkpoint_label=checkpoint_label,
                        actor=actor,
                        reject_noisy=reject_noisy,
                        reject_weak=reject_weak,
                        drop_noisy_cues=drop_noisy_cues,
                    )
                )
        effective_apply = (
            "dry_run"
            if (apply == "dry_run" or bool((job.result or {}).get("dry_run")))
            else apply
        )
        if session is not None and apply in {"dry_run", "replace_range"} and getattr(request, "start_s", None) is not None:
            s0 = float(request.start_s)
            s1 = float(request.end_s) if getattr(request, "end_s", None) is not None else s0 + 5.0
            eng = str(getattr(request, "engine_key", "") or "")
            sep = bool(getattr(request, "separate_vocals", False))
            sep_mode = str(getattr(request, "separate_mode", "vad_only") or "vad_only")
            qual = (job.result or {}).get("quality") if isinstance(job.result, dict) else {}
            q_flag = (qual or {}).get("quality_flag") if isinstance(qual, dict) else ""
            sep_tag = f" separate={sep_mode}" if sep else ""
            effective_cues_cnt = len((job.result or {}).get("cues") or []) if isinstance(job.result, dict) else len(result.cues)
            session.record_attempt(
                "retry",
                s0,
                s1,
                f"{eng}{sep_tag} ({effective_apply}, {effective_cues_cnt}条{f', {q_flag}' if q_flag else ''})",
                {
                    "engine": eng,
                    "apply": effective_apply,
                    "separate_vocals": sep,
                    "separate_mode": sep_mode if sep else "",
                    "short_clip_fallback": bool(getattr(request, "short_clip_fallback", False)),
                    "cue_count": effective_cues_cnt,
                    "quality_flag": q_flag,
                    "rejected_reason": (job.result or {}).get("rejected_reason") if isinstance(job.result, dict) else None,
                },
            )
        finished_at = time.time()
        if _should_save_receipt(request, apply) and isinstance(job.result, dict):
            receipt = _persist_run_receipt(
                manager,
                request,
                job.result,
                job_id=job.id,
                mode="single",
                elapsed_s=float(job.result.get("elapsed") or max(0.0, finished_at - job.started_at)),
                cue_count_initial=len(result.cues),
            )
            if receipt is not None:
                job.result["run_receipt"] = receipt
        if actor == "cli":
            try:
                from core import agent_diag

                media_p = (
                    getattr(session, "media_path", "")
                    if session is not None
                    else str(getattr(request, "media_path", "") or "")
                )
                stem = Path(media_p).stem if media_p else "session"
                is_formal_rng = (
                    apply == "replace_range"
                    and bool(getattr(request, "write_audit", False))
                )
                op_name = (
                    "retry"
                    if (apply == "dry_run" or (apply == "replace_range" and not is_formal_rng))
                    else "transcribe"
                )
                qual = (job.result or {}).get("quality") if isinstance(job.result, dict) else None
                run_id = str(getattr(session, "diag_run_id", "") or "") if session is not None else ""
                active_scope = getattr(session, "active_scope", None) if session is not None else None
                scope_label = str(active_scope.get("label") or "") if isinstance(active_scope, dict) else ""
                rec = agent_diag.AgentRunRecorder(
                    manager._output_dir,
                    media_stem=stem,
                    run_id=run_id,
                    scope_label=scope_label,
                )
                rec.record(
                    op=op_name,
                    actor=actor,
                    method="JOB",
                    path=f"/api/jobs/{job.id}",
                    http_status=200,
                    ok=True,
                    elapsed_ms=int(max(0.0, (finished_at - job.started_at) * 1000)),
                    params={
                        "job_id": job.id,
                        "engine": str(getattr(request, "engine_key", "") or ""),
                        "apply": apply,
                        "start": getattr(request, "start_s", None),
                        "end": getattr(request, "end_s", None),
                        "from": getattr(request, "start_s", None),
                        "to": getattr(request, "end_s", None),
                        "chapter": scope_label or None,
                        "whole_clip": bool(getattr(request, "short_clip_fallback", False)),
                    },
                    state_after={
                        "cue_count": len(session.review_cues) if session is not None else 0,
                        "workspace_revision": getattr(session, "workspace_revision", 0) if session is not None else 0,
                        "mode": getattr(session, "mode", "standard") if session is not None else "standard",
                        "scope_label": scope_label,
                        "session_run_id": run_id,
                    },
                    metrics={
                        "applied": effective_apply != "dry_run",
                        "fresh_count": len((job.result or {}).get("cues") or []) if isinstance(job.result, dict) else len(result.cues),
                        "added": (job.result or {}).get("added", 0) if isinstance(job.result, dict) else 0,
                        "quality_flag": (qual or {}).get("quality_flag") if isinstance(qual, dict) else None,
                        "effective_char_count": (qual or {}).get("effective_char_count") if isinstance(qual, dict) else None,
                        "sfx_moan_ratio": (qual or {}).get("sfx_moan_ratio") if isinstance(qual, dict) else None,
                        "repeat_cue_ratio": (qual or {}).get("repeat_cue_ratio") if isinstance(qual, dict) else None,
                    },
                    session_run_id=run_id,
                    scope_label=scope_label,
                )
            except Exception:  # noqa: BLE001
                log.debug("记录 CLI 任务诊断事件失败", exc_info=True)
        log.info(
            "任务完成 | job=%s | cues=%s | apply=%s | session=%s",
            job.id,
            len(result.cues),
            apply,
            getattr(session, "id", "-"),
        )
        manager._finish(job, "done")
    except Exception as exc:  # noqa: BLE001
        cancelled = bool(job.token is not None and job.token.is_set())
        if not cancelled:
            log.exception("任务失败 | job=%s", job.id)
        manager._finish(
            job,
            "cancelled" if cancelled else "error",
            error="任务已取消" if cancelled else str(exc),
        )
    finally:
        manager._registry.finish(job.token)


def run_dual(
    manager: JobManagerBase,
    job: JobRecord,
    primary_request,
    secondary_request,
    session=None,
    apply: str = "replace",
    actor: str = "",
) -> None:
    """顺序跑两个引擎：A 写主稿，B 写第二列；B 取消/失败都不影响 A。"""
    import gc
    import json

    from core import memory

    job.status = "running"
    job.started_at = time.time()
    manager._emit(job, {"type": "start", "job": job.snapshot()})
    primary_key = str(getattr(primary_request, "engine_key", "") or "")
    secondary_key = str(getattr(secondary_request, "engine_key", "") or "")
    out_dir = Path(getattr(primary_request, "export_dir", None) or manager._output_dir)

    def pass_progress(lo: float, hi: float, label: str):
        def cb(ratio: float, stage: str) -> None:
            manager._progress(
                job,
                lo + (hi - lo) * max(0.0, min(1.0, float(ratio))),
                f"{label} · {stage}",
            )

        return cb

    try:
        blocked = memory.dual_memory_error()
        if blocked:
            raise RuntimeError(blocked)

        runner = manager._runner
        if runner is None:
            from core.pipeline import run_transcription

            runner = run_transcription

        manager._progress(job, 0.01, "[1/2] 主引擎 · 准备转写…")
        with manager._idle.hold(primary_key, reason="双引擎 Pass A"):
            result_a = runner(
                primary_request,
                on_progress=pass_progress(0.02, 0.47, "[1/2] 主引擎"),
                cancel_event=job.token,
                output_dir=out_dir,
            )
        job.result = result_a.to_dict()
        job.result["media_id"] = getattr(primary_request, "media_id", "")
        apply_info: dict = {}
        if session is not None:
            apply_info = apply_cues(
                session, primary_request, result_a.cues, apply, job, actor=actor
            )
            job.result.update(apply_info)

        if result_a.interrupted:
            manager._finish(job, "cancelled", error="任务已取消（主稿已保存已完成部分）")
            return

        save_dual_receipt = _should_save_receipt(primary_request, apply)
        if save_dual_receipt:
            pass_a_receipt = _persist_run_receipt(
                manager,
                primary_request,
                job.result,
                job_id=job.id,
                mode="dual",
                secondary_engine=secondary_key,
                elapsed_s=float(job.result.get("elapsed") or max(0.0, time.time() - job.started_at)),
                cue_count_initial=len(result_a.cues),
            )
            if pass_a_receipt is not None:
                job.result["run_receipt"] = pass_a_receipt

        manager._progress(job, 0.48, "切换模型，释放显存…")
        try:
            from core.pipeline import release_engine

            release_engine(primary_key)
        except Exception:  # noqa: BLE001
            log.warning("释放主引擎失败 | engine=%s", primary_key, exc_info=True)
        gc.collect()
        available_ram_gb = memory.available_ram_gb()
        try:
            import torch

            if torch.backends.mps.is_available():
                torch.mps.empty_cache()
            elif torch.cuda.is_available():
                torch.cuda.empty_cache()
        except Exception:  # noqa: BLE001
            log.debug("清理设备缓存失败", exc_info=True)

        secondary_request.alt_review = True
        secondary_request.write_audit = False
        manager._progress(job, 0.50, "[2/2] 副引擎复核 · 准备转写…")
        try:
            with manager._idle.hold(secondary_key, reason="双引擎 Pass B"):
                result_b = runner(
                    secondary_request,
                    on_progress=pass_progress(0.51, 0.95, "[2/2] 副引擎复核"),
                    cancel_event=job.token,
                    output_dir=out_dir,
                )
        except CommandCancelled:
            result_b = None
        except Exception as exc:  # noqa: BLE001
            log.exception("副引擎失败 | engine=%s", secondary_key)
            job.result.update({
                "dual": True,
                "primary_engine": primary_key,
                "secondary_engine": secondary_key,
                "primary_cues": len(result_a.cues),
                "secondary_error": str(exc),
                "summary": f"主稿 {len(result_a.cues)} 条已保留；副引擎失败：{exc}",
            })
            if save_dual_receipt:
                receipt = _persist_run_receipt(
                    manager,
                    primary_request,
                    job.result,
                    job_id=job.id,
                    mode="dual",
                    secondary_engine=secondary_key,
                    secondary_error=str(exc),
                    elapsed_s=round(max(0.0, time.time() - job.started_at), 2),
                    cue_count_initial=len(result_a.cues),
                )
                if receipt is not None:
                    job.result["run_receipt"] = receipt
            job.ratio = 1.0
            job.percent = 100
            job.stage = "副引擎失败，主稿已保留"
            manager._finish(job, "done")
            return

        cancelled = bool(result_b is None or result_b.interrupted or job.token.is_set())
        if cancelled:
            job.result.update({
                "dual": True,
                "primary_engine": primary_key,
                "secondary_engine": secondary_key,
                "primary_cues": len(result_a.cues),
                "secondary_cancelled": True,
                "summary": f"主稿已完整保留（{len(result_a.cues)} 条），副引擎已取消",
            })
            if save_dual_receipt:
                receipt = _persist_run_receipt(
                    manager,
                    primary_request,
                    job.result,
                    job_id=job.id,
                    mode="dual",
                    secondary_engine=secondary_key,
                    secondary_cancelled=True,
                    elapsed_s=round(max(0.0, time.time() - job.started_at), 2),
                    cue_count_initial=len(result_a.cues),
                )
                if receipt is not None:
                    job.result["run_receipt"] = receipt
            job.ratio = 1.0
            job.percent = 100
            job.stage = "主稿已完整保留，副引擎已取消"
            manager._finish(job, "done")
            return

        from core.audit import (
            make_audit_payload,
            merge_ensemble_items,
            merge_uncovered_missed_items,
            write_audit_payload,
        )
        from core.ensemble import build_ensemble_suggestions

        b_missed_spans = list(getattr(result_b, "missed_spans", None) or [])
        alt_info: dict = {}
        suggestions: list[dict] = []
        if result_b.cues:
            job.result = result_b.to_dict()
            alt_info = (
                apply_alt_review(manager, session, secondary_request, result_b.cues, job)
                if session is not None
                else {}
            )
            manager._progress(job, 0.96, "正在整理补漏建议…")
            suggestions = build_ensemble_suggestions(
                result_a.cues,
                result_b.cues,
                engine=secondary_key,
            )

        final = result_a.to_dict()
        final["media_id"] = primary_request.media_id
        final.update(apply_info)
        payload_raw = str(final.get("audit_payload") or "")
        base_raw = (
            str(session.qa_payload or "")
            if (session is not None and apply == "replace_range" and session.qa_payload)
            else payload_raw
        )
        added_high_energy = 0
        if (suggestions or b_missed_spans) and base_raw:
            try:
                parsed = json.loads(base_raw)
                items = list(parsed.get("items") or [])
                if suggestions:
                    items = merge_ensemble_items(
                        items,
                        suggestions,
                        result_a.cues,
                    )
                if b_missed_spans:
                    before_len = len(items)
                    coverage_cues = (
                        list(session.review_cues)
                        if (session is not None and apply == "replace_range")
                        else result_a.cues
                    )
                    items = merge_uncovered_missed_items(
                        items,
                        b_missed_spans,
                        coverage_cues,
                    )
                    added_high_energy = max(0, len(items) - before_len)
                cue_total = (
                    len(session.review_cues)
                    if (session is not None and apply == "replace_range")
                    else int(parsed.get("latest_cue_count") or len(result_a.cues))
                )
                merged = make_audit_payload(
                    str(parsed.get("media") or ""),
                    items,
                    parsed.get("statuses") or {},
                    cue_total,
                    int(parsed.get("hidden_missed") or 0),
                    int(parsed.get("revision") or 0) + 1,
                    None,
                    engine=str(parsed.get("engine") or primary_key),
                    phase=str(parsed.get("phase") or "done"),
                    scanned=parsed.get("scanned") or {},
                    transcribed_at=parsed.get("transcribed_at") or time.time(),
                )
                final["audit_payload"] = merged
                write_audit_payload(
                    primary_request.media_path,
                    merged,
                    project_dir=(getattr(session, "project_dir", None) if session else None)
                    or getattr(primary_request, "project_dir", None)
                    or None,
                )
                if session is not None:
                    session.set_qa_payload(merged, bump=True)
            except Exception:  # noqa: BLE001
                log.exception("合并 ensemble / high_energy_gap 质检项失败")

        if not result_b.cues:
            final.update({
                "dual": True,
                "primary_engine": primary_key,
                "secondary_engine": secondary_key,
                "primary_cues": len(result_a.cues),
                "high_energy_missed_added": added_high_energy,
                "secondary_error": "副引擎未产出字幕，第二列保持不变",
                "summary": f"主稿 {len(result_a.cues)} 条已保留；副引擎没有产出字幕",
            })
            if save_dual_receipt:
                receipt = _persist_run_receipt(
                    manager,
                    primary_request,
                    final,
                    job_id=job.id,
                    mode="dual",
                    secondary_engine=secondary_key,
                    secondary_error="副引擎未产出字幕，第二列保持不变",
                    elapsed_s=round(max(0.0, time.time() - job.started_at), 2),
                    cue_count_initial=len(result_a.cues),
                )
                if receipt is not None:
                    final["run_receipt"] = receipt
            job.result = final
            job.ratio = 1.0
            job.percent = 100
            job.stage = "副引擎无结果，主稿已保留"
            manager._finish(job, "done")
            return

        summary = (
            f"主稿 {len(result_a.cues)} 条 / 第二列 {len(result_b.cues)} 条 / "
            f"新增 {len(suggestions)} 条补漏建议"
        )
        report = final.get("report")
        if isinstance(report, dict):
            from core.subtitles import format_srt_timestamp

            rows = [
                {
                    "start": item["start"],
                    "end": item["end"],
                    "dur": item["duration"],
                    "time_text": (
                        f"{format_srt_timestamp(item['start']).replace(',', '.')} → "
                        f"{format_srt_timestamp(item['end']).replace(',', '.')}"
                    ),
                    "text": item["text"],
                    "rule_text": "副引擎补漏",
                }
                for item in suggestions[:20]
            ]
            report.setdefault("sections", []).append({
                "id": "dual",
                "title": "双引擎协同",
                "headline": summary,
                "note": "副稿只进第二列；以下条目经时间排重与置信度筛选，采纳后插回主稿。",
                "items": rows,
                "truncated": max(0, len(suggestions) - 20),
            })
            report.setdefault("quality", {})["ensemble"] = len(suggestions)
        final.update({
            "dual": True,
            "primary_engine": primary_key,
            "secondary_engine": secondary_key,
            "primary_cues": len(result_a.cues),
            "secondary_cues": len(result_b.cues),
            "ensemble_count": len(suggestions),
            "alt_summary": alt_info,
            "available_ram_gb": available_ram_gb,
            "summary": summary,
        })
        if save_dual_receipt:
            receipt = _persist_run_receipt(
                manager,
                primary_request,
                final,
                job_id=job.id,
                mode="dual",
                secondary_engine=secondary_key,
                elapsed_s=round(max(0.0, time.time() - job.started_at), 2),
                cue_count_initial=len(result_a.cues),
                alt_cue_count=len(result_b.cues),
                ensemble_count=len(suggestions),
            )
            if receipt is not None:
                final["run_receipt"] = receipt
        job.result = final
        job.ratio = 1.0
        job.percent = 100
        job.stage = summary
        if secondary_key:
            manager._idle.touch(secondary_key)
        log.info(
            "双引擎完成 | primary=%s | secondary=%s | A=%d | B=%d | ensemble=%d",
            primary_key,
            secondary_key,
            len(result_a.cues),
            len(result_b.cues),
            len(suggestions),
        )
        manager._finish(job, "done")
    except Exception as exc:  # noqa: BLE001
        cancelled = bool(job.token is not None and job.token.is_set())
        if not cancelled:
            log.exception("双引擎任务失败 | job=%s", job.id)
        manager._finish(
            job,
            "cancelled" if cancelled else "error",
            error="任务已取消" if cancelled else str(exc),
        )
    finally:
        manager._registry.finish(job.token)
