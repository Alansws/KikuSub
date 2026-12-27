"""QA v2 统一分诊引擎（纯内核模块，零 FastAPI / Pydantic / Gradio / UI 依赖）。

设计目标：
1. 复用已落盘的 `.qa.json` 转写证据与客观乱码检测，把分诊收口为一次 `build_triage_report()`；
2. 明确两级严重度：
   - ``blocker``（高确定性硬门禁）：``garble``（error）、``glossary``（missing_target）、
     ``timeline``（error）、``translation``（missing/stale）、``style_memory``（warning）；
   - ``advisory``（建议项，不阻塞翻译与导出）：``ensemble_clean``、``garble``（warn）、
     ``acoustic_gaps``、``timeline``（warn）、``handoff``；
3. 敏感模式（``sensitive=True``）下严格零正文脱敏。
"""

from __future__ import annotations

import difflib
import re
from typing import Iterable, Sequence

from . import garble_qa, retry_quality
from .dual_review import compare_key, fold_kana

_WAVE_TRIM_RE = re.compile(r"[〜～ー]+")


def _norm_jp_text(text: str) -> str:
    """日文轻量归一：复用双引擎 compare_key + 平片假名归一，再剥离波浪号/长音尾饰。"""
    return _WAVE_TRIM_RE.sub("", fold_kana(compare_key(text, ignore_punct=True)))


def _is_ensemble_covered(
    start: float,
    end: float,
    text: str,
    cues: Sequence,
    *,
    margin_s: float = 2.0,
) -> bool:
    """判定副引擎 ``ensemble`` 候选项是否已被主轨覆盖（几何重叠或 ±2.0s 文本同源覆盖）。"""
    if end > start and _overlap_ratio(start, end, cues) >= 0.3:
        return True
    norm_ens = _norm_jp_text(text)
    if len(norm_ens) < 2:
        return False
    lo = float(start) - margin_s
    hi = float(end) + margin_s
    for cue in cues or []:
        c_s = float(getattr(cue, "start", 0.0) or 0.0)
        c_e = float(getattr(cue, "end", c_s) or c_s)
        if c_e < lo or c_s > hi:
            continue
        norm_cue = _norm_jp_text(str(getattr(cue, "text", "") or ""))
        if not norm_cue:
            continue
        if len(norm_ens) >= 3 and norm_ens in norm_cue:
            return True
        if len(norm_cue) >= 3 and norm_cue in norm_ens and (len(norm_cue) / len(norm_ens)) >= 0.6:
            return True
        if difflib.SequenceMatcher(None, norm_ens, norm_cue, autojunk=False).ratio() >= 0.55:
            return True
    return False


_SENSITIVE_STRIP_KEYS = (
    "text",
    "alt_text",
    "a_text",
    "b_text",
    "a_sample",
    "b_sample",
    "snippet",
    "detail",
    "nearest_a",
)

def _redact_item(item: dict) -> dict:
    """脱敏单条记录：剥离一切可能包含台词正文的字段。"""
    out = {k: v for k, v in item.items() if k not in _SENSITIVE_STRIP_KEYS}
    if "cues" in out:
        out.pop("cues", None)
    return out


def _status_of(item: dict, statuses: dict) -> str:
    """安全解析条目状态：兼容 `statuses[id]` 为 `str` 或 `dict` 两种历史形态。"""
    item_id = str(item.get("id") or "")
    record = statuses.get(item_id) if item_id else None
    if isinstance(record, dict):
        return str(record.get("status") or item.get("status") or "pending").strip().lower()
    if isinstance(record, str) and record.strip():
        return record.strip().lower()
    return str(item.get("status") or "pending").strip().lower()


def _overlap_ratio(start: float, end: float, cues: Sequence) -> float:
    """计算区间 `[start, end]` 被现有字幕累计覆盖的比例（区间合并防重复累加）。"""
    dur = max(0.001, end - start)
    intervals: list[tuple[float, float]] = []
    for cue in cues or []:
        c_s = float(getattr(cue, "start", 0.0) or 0.0)
        c_e = float(getattr(cue, "end", c_s) or c_s)
        ov_s = max(start, c_s)
        ov_e = min(end, c_e)
        if ov_e > ov_s:
            intervals.append((ov_s, ov_e))
    if not intervals:
        return 0.0
    intervals.sort()
    cur_s, cur_e = intervals[0]
    covered = 0.0
    for nx_s, nx_e in intervals[1:]:
        if nx_s <= cur_e:
            cur_e = max(cur_e, nx_e)
        else:
            covered += cur_e - cur_s
            cur_s, cur_e = nx_s, nx_e
    covered += cur_e - cur_s
    return covered / dur


def _range_covered_by(start: float, end: float, ranges: Sequence[tuple[float, float]]) -> bool:
    for r_s, r_e in ranges or []:
        ov = min(end, float(r_e)) - max(start, float(r_s))
        if ov > 0:
            return True
    return False


def _is_actionable_gap(kind: str, dur: float, peak: float | None) -> bool:
    """判定声学空档是否属于需销项的高置信待核 QA。"""
    if kind == "coverage":
        return True
    if kind == "missed":
        return dur >= 2.0 or (dur >= 1.5 and peak is not None and peak >= 0.25)
    return False


def _dedupe_acoustic_gaps(candidates: list[dict]) -> list[dict]:
    """按时间重叠 `overlap / min_dur >= 0.5` 去重，保留高优先级、能量或时长更高者。"""
    if not candidates:
        return []
    ranked = sorted(
        candidates,
        key=lambda x: (
            1 if x.get("priority") == "high" else 0,
            float(x.get("_score", 0.0)),
            float(x.get("duration", 0.0)),
        ),
        reverse=True,
    )
    kept: list[dict] = []
    for cand in ranked:
        c_s = float(cand["start"])
        c_e = float(cand["end"])
        c_dur = max(0.001, c_e - c_s)
        dup = False
        for prev in kept:
            p_s = float(prev["start"])
            p_e = float(prev["end"])
            p_dur = max(0.001, p_e - p_s)
            ov = min(c_e, p_e) - max(c_s, p_s)
            if ov > 0 and (ov / min(c_dur, p_dur)) >= 0.5:
                dup = True
                break
        if not dup:
            kept.append(cand)
    return kept


def _classify_ensemble_item(raw: dict, start: float, end: float, dur: float) -> tuple[bool, dict | None]:
    """判定 ensemble 条目质量。返回 (is_clean, summary_dict_or_none)。"""
    item_cues = raw.get("cues") or (
        [{"start": start, "end": end, "text": str(raw.get("text") or "")}]
        if raw.get("text")
        else []
    )
    if retry_quality.is_auto_adoptable_ensemble(item_cues):
        return True, {
            "id": str(raw.get("id") or ""),
            "kind": "ensemble",
            "severity": "advisory",
            "start": round(start, 3),
            "end": round(end, 3),
            "duration": round(dur, 2),
            "quality_flag": "clean",
            "text": str(raw.get("text") or ""),
        }
    q_flag = str(retry_quality.assess_retry_cues(item_cues).get("quality_flag") or "weak")
    if q_flag in {"clean", "weak"}:
        return False, {
            "id": str(raw.get("id") or ""),
            "kind": "ensemble",
            "severity": "advisory",
            "start": round(start, 3),
            "end": round(end, 3),
            "duration": round(dur, 2),
            "quality_flag": q_flag,
            "text": str(raw.get("text") or ""),
        }
    return False, None


def _make_gap_candidate(raw: dict, kind: str, start: float, end: float, dur: float) -> dict:
    """构造声学空档候选记录（供分诊与 /api/qa?mode=v2 同源打分去重）。"""
    raw_rms = raw.get("rms")
    raw_peak = raw.get("peak")
    raw_peak_float = float(raw_peak) if isinstance(raw_peak, (int, float)) else None
    energy = (
        float(raw_rms)
        if isinstance(raw_rms, (int, float))
        else (raw_peak_float if raw_peak_float is not None else 0.05)
    )
    score = (
        (energy if energy > 0 else 0.05) * dur
        if (raw_rms is not None or raw_peak is not None)
        else dur
    )
    priority = "high" if _is_actionable_gap(kind, dur, raw_peak_float) else "low"
    return {
        "id": str(raw.get("id") or ""),
        "kind": kind,
        "severity": "advisory",
        "priority": priority,
        "start": round(start, 3),
        "end": round(end, 3),
        "duration": round(dur, 2),
        "rms": round(float(raw_rms), 4) if isinstance(raw_rms, (int, float)) else None,
        "peak": round(raw_peak_float, 3) if raw_peak_float is not None else None,
        "_score": score,
    }


def filter_actionable_qa_items(
    raw_items: Sequence[dict] | None,
    statuses: dict | None,
    cues: Sequence,
    *,
    rescued_ranges: Sequence[tuple[float, float]] = (),
    handoff_ranges: Sequence[tuple[float, float]] = (),
    include_done: bool = True,
) -> list[dict]:
    """按 QA v2 同源口径过滤待核队列条目，并同步 `item['status']` 与去重声学空档。

    与 `build_triage_report()` 保持 100% 一致的判定与去重规则：
    - 仅保留 `ensemble`（clean/weak，剔除 noisy）、`coverage`、高置信 `missed`；
    - 剔除 `dropped`、`suspect`、`nonverbal` 与低能短促 `missed`；
    - 对 `pending` 项剔除已被现有字幕（>=30%）、急救区间或人耳交接区间覆盖的条目；
    - 对保留的 `pending` 态 `coverage`/`missed` 执行同源 `_dedupe_acoustic_gaps()` 去重；
    - `include_done=True` 时保留 `status in {'done', 'skipped'}` 的上述 3 类项便于回看。
    """
    cue_list = list(cues or [])
    statuses_map = statuses if isinstance(statuses, dict) else {}
    rescued = list(rescued_ranges or [])
    handoff = list(handoff_ranges or [])

    out: list[dict] = []
    pending_gap_cands: list[dict] = []
    pending_gap_refs: dict[int, dict] = {}

    for raw in raw_items or []:
        if not isinstance(raw, dict):
            continue
        kind = str(raw.get("kind") or "").strip().lower()
        if kind not in {"ensemble", "missed", "coverage"}:
            continue
        status = _status_of(raw, statuses_map)
        start = float(raw.get("start", 0.0) or 0.0)
        end = float(raw.get("end", start) or start)
        dur = max(0.0, float(raw.get("dur") if raw.get("dur") is not None else (end - start)))

        if kind == "ensemble":
            _, entry = _classify_ensemble_item(raw, start, end, dur)
            if entry is None:
                continue
            if status == "pending":
                if _is_ensemble_covered(start, end, str(raw.get("text") or ""), cue_list):
                    continue
                if _range_covered_by(start, end, rescued) or _range_covered_by(start, end, handoff):
                    continue
                item_copy = dict(raw)
                item_copy["status"] = status
                out.append(item_copy)
            elif include_done and status in {"done", "skipped"}:
                item_copy = dict(raw)
                item_copy["status"] = status
                out.append(item_copy)
        else:
            if end <= start:
                continue
            cand = _make_gap_candidate(raw, kind, start, end, dur)
            if cand["priority"] != "high":
                continue
            if status == "pending":
                if _overlap_ratio(start, end, cue_list) >= 0.3:
                    continue
                if _range_covered_by(start, end, rescued) or _range_covered_by(start, end, handoff):
                    continue
                item_copy = dict(raw)
                item_copy["status"] = status
                cand_key = id(cand)
                pending_gap_refs[cand_key] = item_copy
                cand["_ref_key"] = cand_key
                pending_gap_cands.append(cand)
            elif include_done and status in {"done", "skipped"}:
                item_copy = dict(raw)
                item_copy["status"] = status
                out.append(item_copy)

    if pending_gap_cands:
        deduped = _dedupe_acoustic_gaps(pending_gap_cands)
        kept_keys = {g["_ref_key"] for g in deduped if "_ref_key" in g}
        for cand in pending_gap_cands:
            key = cand.get("_ref_key")
            if key in kept_keys:
                out.append(pending_gap_refs[key])

    return out


def build_triage_report(
    cues,
    alt_cues=None,
    qa_payload_dict: dict | None = None,
    *,
    edited_ids: Iterable[str] | None = None,
    rescued_ranges: Sequence[tuple[float, float]] | None = None,
    handoff_ranges: Sequence[tuple[float, float]] | None = None,
    dismissed_ids: Iterable[str] | None = None,
    index_map: list[int] | None = None,
    glossary_missing_target_count: int = 0,
    glossary_missing_target_canonicals: Sequence[str] | None = None,
    top_gaps: int = 15,
    sensitive: bool = False,
    detached: bool = False,
    auto_adopt_stats: dict | None = None,
    scope: dict | None = None,
) -> dict:
    """单次构建 QA v2 统一分诊报告。"""
    _ = alt_cues
    cue_list = list(cues or [])
    rescued = list(rescued_ranges or [])
    handoff = list(handoff_ranges or [])

    # 1. 客观乱码检测（kana_repeat_4+ / corrupt_or_foreign_script）
    garble_res = garble_qa.scan_garble_cues(
        cue_list,
        None,
        edited_ids=edited_ids,
        rescued_ranges=rescued,
        handoff_ranges=handoff,
        dismissed_ids=dismissed_ids,
        index_map=index_map,
    )
    garble_errors = list(garble_res.get("errors") or [])
    garble_warnings = list(garble_res.get("warnings") or [])

    # 3. 从 .qa.json 提取 pending ensemble / acoustic_gaps（detached 或空时优雅降级）
    ensemble_clean: list[dict] = []
    ensemble_pending: list[dict] = []
    ensemble_noisy_count = 0
    acoustic_gaps: list[dict] = []
    acoustic_gaps_total = 0
    high_priority_gaps_count = 0

    if not detached and isinstance(qa_payload_dict, dict):
        raw_items = qa_payload_dict.get("items") or []
        statuses = qa_payload_dict.get("statuses") or {}
        if not isinstance(statuses, dict):
            statuses = {}
        gap_candidates: list[dict] = []
        for raw in raw_items:
            if not isinstance(raw, dict):
                continue
            if _status_of(raw, statuses) != "pending":
                continue
            kind = str(raw.get("kind") or "").strip().lower()
            start = float(raw.get("start", 0.0) or 0.0)
            end = float(raw.get("end", start) or start)
            dur = max(0.0, float(raw.get("dur") if raw.get("dur") is not None else (end - start)))
            if kind == "ensemble":
                if _is_ensemble_covered(start, end, str(raw.get("text") or ""), cue_list):
                    continue
                if _range_covered_by(start, end, rescued) or _range_covered_by(start, end, handoff):
                    continue
                is_clean, entry = _classify_ensemble_item(raw, start, end, dur)
                if is_clean and entry is not None:
                    ensemble_clean.append(entry)
                else:
                    ensemble_noisy_count += 1
                    if entry is not None:
                        ensemble_pending.append(entry)
            elif kind in {"missed", "coverage"}:
                if end <= start:
                    continue
                if _overlap_ratio(start, end, cue_list) >= 0.3:
                    continue
                if _range_covered_by(start, end, rescued) or _range_covered_by(start, end, handoff):
                    continue
                cand = _make_gap_candidate(raw, kind, start, end, dur)
                if cand["priority"] != "high":
                    continue
                gap_candidates.append(cand)
        deduped_gaps = _dedupe_acoustic_gaps(gap_candidates)
        deduped_gaps.sort(
            key=lambda x: (
                1 if x.get("priority") == "high" else 0,
                float(x.get("_score", 0.0)),
                float(x.get("duration", 0.0)),
            ),
            reverse=True,
        )
        high_priority_gaps_count = sum(1 for g in deduped_gaps if g.get("priority") == "high")
        acoustic_gaps_total = len(deduped_gaps)
        limit_gaps = max(0, int(top_gaps))
        acoustic_gaps = [
            {k: v for k, v in g.items() if k != "_score"}
            for g in deduped_gaps[:limit_gaps]
        ]

    # 4. 敏感脱敏
    missing_cnt = int(glossary_missing_target_count or 0)
    missing_canonicals = list(glossary_missing_target_canonicals or [])
    if sensitive:
        garble_errors_out = [_redact_item(it) for it in garble_errors]
        garble_warnings_out = [_redact_item(it) for it in garble_warnings]
        ensemble_clean_out = [_redact_item(it) for it in ensemble_clean]
        ensemble_pending_out = [
            _redact_item({**it, "char_count": len(str(it.get("text") or ""))})
            for it in ensemble_pending
        ]
        missing_canonicals_out: list[str] | None = None
    else:
        garble_errors_out = garble_errors
        garble_warnings_out = garble_warnings
        ensemble_clean_out = ensemble_clean
        ensemble_pending_out = ensemble_pending
        missing_canonicals_out = missing_canonicals

    # 5. 硬门禁与 next_action（与 propose translate 100% 对齐）
    ready_for_translate = (len(garble_errors) == 0 and missing_cnt == 0)
    if garble_errors:
        next_action = "fix_garble_errors"
    elif missing_cnt > 0:
        next_action = "fix_glossary_targets"
    elif ensemble_clean:
        next_action = "adopt_clean_ensemble"
    elif high_priority_gaps_count > 0 or len(ensemble_pending) > 0:
        next_action = "resolve_pending_qa"
    else:
        next_action = "ready_to_translate"

    blockers_obj: dict = {
        "garble_errors": garble_errors_out,
        "glossary_missing_target_count": missing_cnt,
        "counts": {
            "garble_errors": len(garble_errors_out),
            "glossary_missing_target": missing_cnt,
        },
    }
    if not sensitive and missing_canonicals_out is not None:
        blockers_obj["glossary_missing_target_canonicals"] = missing_canonicals_out

    report: dict = {
        "version": 2,
        "detached": bool(detached),
        "scope": scope,
        "ready_for_translate": ready_for_translate,
        "blockers": blockers_obj,
        "advisories": {
            "ensemble_clean": ensemble_clean_out,
            "ensemble_pending": ensemble_pending_out,
            "ensemble_noisy_count": ensemble_noisy_count,
            "garble_warnings": garble_warnings_out,
            "acoustic_gaps": acoustic_gaps,
            "acoustic_gaps_total": acoustic_gaps_total,
            "high_priority_gaps_count": high_priority_gaps_count,
            "counts": {
                "ensemble_clean": len(ensemble_clean_out),
                "ensemble_pending": len(ensemble_pending_out),
                "garble_warnings": len(garble_warnings_out),
                "acoustic_gaps": len(acoustic_gaps),
                "high_priority_gaps": high_priority_gaps_count,
            },
        },
        "next_action": next_action,
        "sensitive": bool(sensitive),
        "redacted": bool(sensitive),
    }
    if auto_adopt_stats is not None:
        report["auto_adopt"] = dict(auto_adopt_stats)
    return report


def build_final_report(
    triage_report: dict,
    timeline_summary: dict | None,
    glossary_summary: dict | None,
    translation_summary: dict | None,
    style_lint_summary: dict | None,
    *,
    handoff_count: int = 0,
    source_only: bool = False,
    scope: dict | None = None,
    sensitive: bool = False,
) -> dict:
    """构建 QA v2 原子总检报告（5 类硬门禁 + advisory 汇总）。"""
    triage_blockers = (triage_report or {}).get("blockers") or {}
    triage_adv = (triage_report or {}).get("advisories") or {}
    triage_b_counts = triage_blockers.get("counts") or {}
    triage_a_counts = triage_adv.get("counts") or {}

    garble_err_cnt = int(triage_b_counts.get("garble_errors") or 0)
    garble_warn_cnt = int(triage_a_counts.get("garble_warnings") or 0)
    acoustic_gaps_total = int(triage_adv.get("acoustic_gaps_total") or 0)
    ensemble_clean_cnt = int(triage_a_counts.get("ensemble_clean") or 0)

    if bool((triage_report or {}).get("detached")):
        high_gaps_cnt = 0
        ensemble_clean_cnt = 0
        ens_pending_cnt = 0
        pending_actionable = 0
    else:
        high_gaps_cnt = int(triage_adv.get("high_priority_gaps_count") or 0)
        ensemble_clean_cnt = int(triage_a_counts.get("ensemble_clean") or 0)
        ens_pending_cnt = int(triage_a_counts.get("ensemble_pending") or 0)
        pending_actionable = high_gaps_cnt + ensemble_clean_cnt + ens_pending_cnt

    gl = glossary_summary or {}
    gl_missing_cnt = int(gl.get("missing_target_count") or 0)

    tl = timeline_summary or {}
    tl_err_cnt = int(tl.get("errors") or 0)
    tl_warn_cnt = int(tl.get("warnings") or 0)

    tr = translation_summary or {}
    target_lang = str(tr.get("lang") or "zh-Hans")
    tr_missing = int(tr.get("missing_count") or 0)
    tr_stale = int(tr.get("stale_count") or 0)
    tr_exists = bool(tr.get("track_exists", False))

    st = style_lint_summary or {}
    style_warn_cnt = int(st.get("warning_count") or 0)
    style_warnings_raw = list(st.get("warnings") or [])
    if sensitive:
        style_warnings_out = [
            {"i": w.get("i"), "kind": w.get("kind")}
            for w in style_warnings_raw
            if isinstance(w, dict)
        ]
    else:
        style_warnings_out = style_warnings_raw

    if source_only:
        tr_check: dict = {"passed": True, "skipped": True, "lang": target_lang}
    else:
        tr_passed = (tr_missing == 0 and tr_stale == 0 and style_warn_cnt == 0)
        tr_check = {
            "passed": tr_passed,
            "skipped": False,
            "lang": target_lang,
            "track_exists": tr_exists,
            "translation_missing": tr_missing,
            "translation_stale": tr_stale,
            "style_warning_count": style_warn_cnt,
        }
        if style_warnings_out:
            tr_check["style_warnings"] = style_warnings_out

    glossary_check: dict = {
        "passed": gl_missing_cnt == 0,
        "missing_target_count": gl_missing_cnt,
    }
    if not sensitive and "missing_target_canonicals" in gl:
        glossary_check["missing_target_canonicals"] = list(gl.get("missing_target_canonicals") or [])

    checks = {
        "garble": {
            "passed": garble_err_cnt == 0,
            "error_count": garble_err_cnt,
            "warn_count": garble_warn_cnt,
        },
        "glossary": glossary_check,
        "timeline": {
            "passed": tl_err_cnt == 0,
            "error_count": tl_err_cnt,
            "warn_count": tl_warn_cnt,
        },
        "translation_and_style": tr_check,
        "acoustic_gaps": {
            "advisory_only": True,
            "total": acoustic_gaps_total,
        },
        "pending_qa": {
            "passed": pending_actionable == 0,
            "high_priority_gaps": high_gaps_cnt,
            "ensemble_clean": ensemble_clean_cnt,
            "ensemble_pending": ens_pending_cnt,
            "total": pending_actionable,
        },
    }

    blockers: list[dict] = []
    blocking_reasons: list[str] = []
    if garble_err_cnt > 0:
        blocking_reasons.append("garble")
        blockers.append(
            {
                "check": "garble",
                "count": garble_err_cnt,
                "message": f"存在 {garble_err_cnt} 条高置信乱码 error",
                "fix": "kikusub qa garble --json（修正 / rescue / handoff 或 --dismiss 放行）",
            }
        )
    if gl_missing_cnt > 0:
        blocking_reasons.append("glossary")
        blockers.append(
            {
                "check": "glossary",
                "count": gl_missing_cnt,
                "message": f"术语表有 {gl_missing_cnt} 条缺少译名 target",
                "fix": "kikusub glossary list --json（补齐空 target）",
            }
        )
    if tl_err_cnt > 0:
        blocking_reasons.append("timeline")
        blockers.append(
            {
                "check": "timeline",
                "count": tl_err_cnt,
                "message": f"存在 {tl_err_cnt} 处时间轴 error",
                "fix": "kikusub qa timeline --align --json",
            }
        )
    if not source_only and (tr_missing > 0 or tr_stale > 0):
        blocking_reasons.append("translation")
        blockers.append(
            {
                "check": "translation",
                "count": tr_missing + tr_stale,
                "translation_missing": tr_missing,
                "translation_stale": tr_stale,
                "message": f"译文缺失 {tr_missing} 条、过期 {tr_stale} 条",
                "fix": f"kikusub translate-gap --lang {target_lang} --file <gap.json> --apply",
            }
        )
    if not source_only and style_warn_cnt > 0:
        blocking_reasons.append("style_memory")
        blockers.append(
            {
                "check": "style_memory",
                "count": style_warn_cnt,
                "style_warning_count": style_warn_cnt,
                "message": f"译文触发 {style_warn_cnt} 条风格校准提醒",
                "fix": f"kikusub qa final --lang {target_lang} --json（修复 style_warnings 后重试）",
            }
        )

    if pending_actionable > 0:
        blocking_reasons.append("pending_qa")
        blockers.append(
            {
                "check": "pending_qa",
                "count": pending_actionable,
                "high_priority_gaps": high_gaps_cnt,
                "ensemble_pending": ensemble_clean_cnt + ens_pending_cnt,
                "message": f"仍有 {pending_actionable} 项高置信待核 QA 未销项（空档 {high_gaps_cnt} / 补漏 {ensemble_clean_cnt + ens_pending_cnt}）",
                "fix": "逐项听音核查（有配乐/弱音加 --vocals）后 rescue --adopt / edit / insert / handoff add；确认无台词再执行 kikusub qa mark --ids <id> --status skipped --resolution not-speech --json",
            }
        )

    advisories = {
        "acoustic_gaps_total": acoustic_gaps_total,
        "high_priority_gaps_count": high_gaps_cnt,
        "ensemble_pending_count": ens_pending_cnt,
        "garble_warning_count": garble_warn_cnt,
        "timeline_warning_count": tl_warn_cnt,
        "ensemble_clean_count": ensemble_clean_cnt,
        "handoff_count": int(handoff_count or 0),
    }

    return {
        "version": 2,
        "passed": len(blockers) == 0,
        "source_only": bool(source_only),
        "scope": scope,
        "checks": checks,
        "blockers": blockers,
        "blocking_reasons": blocking_reasons,
        "advisories": advisories,
        "sensitive": bool(sensitive),
        "redacted": bool(sensitive),
    }
