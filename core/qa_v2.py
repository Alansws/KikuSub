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

from difflib import SequenceMatcher
import re
from typing import Iterable, Sequence

from . import garble_qa, retry_quality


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

_STRIP_KANA_PUNCT_RE = re.compile(
    r"[\s\u3000、。！？!?…‥⋯・：:；;，,．.\-ー〜～♪♬「」『』（）()\[\]【】\"']+"
)
_PURE_KANA_RE = re.compile(r"^[\u3041-\u3096\u30a1-\u30f6]+$")
_SHORT_KANA_CLUSTER_WINDOW_S = 15.0
_SHORT_KANA_CLUSTER_MIN_COUNT = 3
_SHORT_KANA_SIM_MAX = 0.35


def _fold_kana(text: str) -> str:
    cleaned = _STRIP_KANA_PUNCT_RE.sub("", str(text or ""))
    return "".join(chr(ord(ch) - 0x60) if 0x30A1 <= ord(ch) <= 0x30F6 else ch for ch in cleaned)


def detect_short_kana_mismatch_clusters(
    cues: Sequence,
    alt_cues: Sequence | None,
    *,
    edited_ids: Iterable[str] | None = None,
    rescued_ranges: Sequence[tuple[float, float]] | None = None,
    handoff_ranges: Sequence[tuple[float, float]] | None = None,
    index_map: list[int] | None = None,
) -> list[dict]:
    """按时间重叠检测连续短假名双轨失配簇（仅作 advisory，不阻塞翻译与导出）。"""
    alt_list = list(alt_cues or [])
    if not cues or not alt_list:
        return []
    edited = {str(x) for x in (edited_ids or []) if x}
    rescued = list(rescued_ranges or [])
    handoff = list(handoff_ranges or [])

    mismatches: list[dict] = []
    for pos, cue in enumerate(cues):
        cue_id = str(getattr(cue, "id", "") or (cue.get("id") if isinstance(cue, dict) else "") or "")
        if cue_id and cue_id in edited:
            continue
        start = float(getattr(cue, "start", None) if not isinstance(cue, dict) else cue.get("start") or 0.0)
        end = float(getattr(cue, "end", None) if not isinstance(cue, dict) else cue.get("end") or start)
        if _range_covered_by(start, end, rescued) or _range_covered_by(start, end, handoff):
            continue
        a_text = str(getattr(cue, "text", None) if not isinstance(cue, dict) else cue.get("text") or "")
        a_folded = _fold_kana(a_text)
        if not (1 <= len(a_folded) <= 4) or not _PURE_KANA_RE.match(a_folded):
            continue

        b_parts: list[str] = []
        for alt in alt_list:
            b_s = float(getattr(alt, "start", None) if not isinstance(alt, dict) else alt.get("start") or 0.0)
            b_e = float(getattr(alt, "end", None) if not isinstance(alt, dict) else alt.get("end") or b_s)
            if b_e > start and b_s < end:
                b_txt = str(getattr(alt, "text", None) if not isinstance(alt, dict) else alt.get("text") or "")
                if b_txt.strip():
                    b_parts.append(b_txt.strip())
        if not b_parts:
            continue
        b_joined = "".join(b_parts)
        b_folded = _fold_kana(b_joined)
        if not b_folded:
            continue
        # 子串包含视为断句差异而非听错，直接豁免。
        if a_folded in b_folded or (len(b_folded) >= 2 and b_folded in a_folded):
            continue
        if SequenceMatcher(None, a_folded, b_folded).ratio() >= _SHORT_KANA_SIM_MAX:
            continue
        cue_idx = index_map[pos] if (index_map and pos < len(index_map)) else (pos + 1)
        mismatches.append(
            {
                "start": start,
                "end": end,
                "cue_index": int(cue_idx),
                "a_text": a_text.strip(),
                "b_text": b_joined,
            }
        )

    if len(mismatches) < _SHORT_KANA_CLUSTER_MIN_COUNT:
        return []

    mismatches.sort(key=lambda item: (item["start"], item["end"]))
    clusters: list[dict] = []
    i = 0
    while i < len(mismatches):
        win_start = mismatches[i]["start"]
        j = i
        while j + 1 < len(mismatches) and (mismatches[j + 1]["start"] - win_start) <= _SHORT_KANA_CLUSTER_WINDOW_S:
            j += 1
        group = mismatches[i : j + 1]
        if len(group) >= _SHORT_KANA_CLUSTER_MIN_COUNT:
            clusters.append(
                {
                    "kind": "short_kana_mismatch_cluster",
                    "severity": "advisory",
                    "start": round(group[0]["start"], 3),
                    "end": round(max(item["end"] for item in group), 3),
                    "cue_indices": [item["cue_index"] for item in group],
                    "count": len(group),
                    "a_sample": " / ".join(item["a_text"] for item in group[:3]),
                    "b_sample": " / ".join(item["b_text"] for item in group[:3]),
                }
            )
            i = j + 1
        else:
            i += 1
    return clusters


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


def _dedupe_acoustic_gaps(candidates: list[dict]) -> list[dict]:
    """按时间重叠 `overlap / min_dur >= 0.5` 去重，保留能量或时长更高者。"""
    if not candidates:
        return []
    ranked = sorted(
        candidates,
        key=lambda x: (float(x.get("_score", 0.0)), float(x.get("duration", 0.0))),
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
    short_kana_clusters = detect_short_kana_mismatch_clusters(
        cue_list,
        alt_cues,
        edited_ids=edited_ids,
        rescued_ranges=rescued,
        handoff_ranges=handoff,
        index_map=index_map,
    )

    # 3. 从 .qa.json 提取 pending ensemble / acoustic_gaps（detached 或空时优雅降级）
    ensemble_clean: list[dict] = []
    ensemble_noisy_count = 0
    acoustic_gaps: list[dict] = []
    acoustic_gaps_total = 0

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
                item_cues = raw.get("cues") or (
                    [{"start": start, "end": end, "text": str(raw.get("text") or "")}]
                    if raw.get("text")
                    else []
                )
                assess = retry_quality.assess_retry_cues(item_cues)
                flag = str(assess.get("quality_flag") or "")
                if flag == "clean":
                    ensemble_clean.append(
                        {
                            "id": str(raw.get("id") or ""),
                            "kind": "ensemble",
                            "severity": "advisory",
                            "start": round(start, 3),
                            "end": round(end, 3),
                            "duration": round(dur, 2),
                            "quality_flag": flag,
                            "text": str(raw.get("text") or ""),
                        }
                    )
                else:
                    ensemble_noisy_count += 1
            elif kind in {"missed", "coverage"}:
                if end <= start:
                    continue
                if _overlap_ratio(start, end, cue_list) >= 0.3:
                    continue
                if _range_covered_by(start, end, rescued) or _range_covered_by(start, end, handoff):
                    continue
                raw_rms = raw.get("rms")
                raw_peak = raw.get("peak")
                energy = (
                    float(raw_rms)
                    if isinstance(raw_rms, (int, float))
                    else (float(raw_peak) if isinstance(raw_peak, (int, float)) else 0.05)
                )
                score = (energy if energy > 0 else 0.05) * dur if (raw_rms is not None or raw_peak is not None) else dur
                gap_candidates.append(
                    {
                        "id": str(raw.get("id") or ""),
                        "kind": kind,
                        "severity": "advisory",
                        "start": round(start, 3),
                        "end": round(end, 3),
                        "duration": round(dur, 2),
                        "rms": round(float(raw_rms), 4) if isinstance(raw_rms, (int, float)) else None,
                        "peak": round(float(raw_peak), 3) if isinstance(raw_peak, (int, float)) else None,
                        "_score": score,
                    }
                )
        deduped_gaps = _dedupe_acoustic_gaps(gap_candidates)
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
        short_kana_out = [_redact_item(it) for it in short_kana_clusters]
        missing_canonicals_out: list[str] | None = None
    else:
        garble_errors_out = garble_errors
        garble_warnings_out = garble_warnings
        ensemble_clean_out = ensemble_clean
        short_kana_out = short_kana_clusters
        missing_canonicals_out = missing_canonicals

    # 5. 硬门禁与 next_action（与 propose translate 100% 对齐）
    ready_for_translate = (len(garble_errors) == 0 and missing_cnt == 0)
    if garble_errors:
        next_action = "fix_garble_errors"
    elif missing_cnt > 0:
        next_action = "fix_glossary_targets"
    elif ensemble_clean:
        next_action = "adopt_clean_ensemble"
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
            "ensemble_noisy_count": ensemble_noisy_count,
            "garble_warnings": garble_warnings_out,
            "short_kana_clusters": short_kana_out,
            "acoustic_gaps": acoustic_gaps,
            "acoustic_gaps_total": acoustic_gaps_total,
            "counts": {
                "ensemble_clean": len(ensemble_clean_out),
                "garble_warnings": len(garble_warnings_out),
                "short_kana_clusters": len(short_kana_out),
                "acoustic_gaps": len(acoustic_gaps),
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

    advisories = {
        "acoustic_gaps_total": acoustic_gaps_total,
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
