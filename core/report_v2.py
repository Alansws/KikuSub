"""Report v2 纯函数内核：工程体检、转写回执持久化与敏感模式全量脱敏（零框架依赖）。

遵守 P1/P2/P7：仅依赖标准库与 `core.sidecar`、`core.subtitles`、`core.textio`；
严禁导入 `server` / `fastapi` / `pydantic` / `torch`。
"""

from __future__ import annotations

import datetime
import json
from pathlib import Path
from typing import Any, Mapping, Sequence

from core import sidecar
from core.subtitles import format_duration, format_srt_timestamp
from core.textio import write_text_atomic


def _fmt_tc(seconds: float | int | None) -> str:
    sec = max(0.0, float(seconds or 0.0))
    return format_srt_timestamp(sec).replace(",", ".")


def _fmt_range(start: float | int | None, end: float | int | None) -> str:
    return f"{_fmt_tc(start)} → {_fmt_tc(end)}"


def _clip_text(text: str, limit: int = 48) -> str:
    clean = " ".join(str(text or "").split())
    if len(clean) <= limit:
        return clean
    return clean[: max(1, limit - 1)] + "…"


# ---------------------------------------------------------------------------
# 1. 转写回执持久化（复用 core/sidecar.py）
# ---------------------------------------------------------------------------


def receipt_path(
    output_dir: str | Path,
    media_path: str | Path,
    *,
    project_dir: str | Path | None = None,
) -> Path:
    """返回 `{project_dir}/report.json` 或 `{output_dir}/reports/{stem}.{media_identity}.report.json`。"""
    if project_dir:
        return Path(project_dir) / "report.json"
    return sidecar.sidecar_path(
        output_dir,
        media_path,
        subdir="reports",
        suffix="report.json",
        strip_whitespace=True,
    )


def _extract_diagnostics(report_data: Mapping[str, Any] | None) -> dict[str, Any]:
    data = report_data if isinstance(report_data, Mapping) else {}
    raw_params = data.get("params") or []
    params: list[dict[str, str]] = []
    if isinstance(raw_params, Sequence) and not isinstance(raw_params, (str, bytes)):
        for row in raw_params:
            if isinstance(row, Mapping):
                label = str(row.get("label") or "").strip()
                value = str(row.get("value") or "").strip()
                if label:
                    params.append({"label": label, "value": value})

    quality = data.get("quality") if isinstance(data.get("quality"), Mapping) else {}
    overview = data.get("overview") if isinstance(data.get("overview"), Sequence) else []
    overview_map = {
        str(row.get("label") or ""): str(row.get("value") or "")
        for row in overview
        if isinstance(row, Mapping)
    }

    sections = data.get("sections") if isinstance(data.get("sections"), Sequence) else []
    section_headlines: dict[str, str] = {}
    for sec in sections:
        if isinstance(sec, Mapping):
            sid = str(sec.get("id") or "")
            if sid:
                section_headlines[sid] = str(sec.get("headline") or "")

    engine_details = {
        "engine_family": str(quality.get("engine_family") or ""),
        "vad_backend": section_headlines.get("vad_backend") or overview_map.get("切分器", ""),
        "cut_snap": section_headlines.get("cut_snap") or "",
        "onset_pad": section_headlines.get("onset_pad") or "",
        "start_repair": section_headlines.get("start_repair") or "",
        "hallucination_dropped": int(quality.get("dropped") or 0),
        "hallucination_suspect": int(quality.get("suspect") or 0),
        "nonverbal": int(quality.get("nonverbal") or 0),
        "degraded": int(quality.get("degraded") or 0),
    }
    return {
        "params": params,
        "engine_details": engine_details,
    }


def build_run_receipt(
    *,
    media_path: str | Path = "",
    media_name: str = "",
    media_duration_s: float = 0.0,
    job_id: str = "",
    mode: str = "single",
    primary_engine: str = "",
    primary_engine_label: str = "",
    secondary_engine: str = "",
    secondary_engine_label: str = "",
    secondary_error: str = "",
    secondary_cancelled: bool = False,
    elapsed_s: float = 0.0,
    cue_count_initial: int = 0,
    alt_cue_count: int = 0,
    ensemble_count: int = 0,
    separate_vocals: bool = False,
    separate_mode: str = "",
    alignment_summary: str = "",
    interrupted: bool = False,
    time_slice_desc: str = "全片完整转录",
    out_filename: str = "",
    out_path: str = "",
    finished_at: float | None = None,
    report_data: Mapping[str, Any] | None = None,
) -> dict[str, Any]:
    """构造精简、零台词正文的转写回执字典。"""
    raw_media_path = str(media_path or "").strip()
    dur = float(media_duration_s or 0.0)
    elapsed = max(0.0, float(elapsed_s or 0.0))
    if dur > 0.0 and elapsed > 0.0:
        rtf: float | None = round(elapsed / dur, 4)
        speed_x: float | None = round(dur / elapsed, 2)
    else:
        rtf = None
        speed_x = None

    m_identity = sidecar.media_identity(raw_media_path) if raw_media_path else ""
    resolved_name = str(media_name or "").strip() or (
        Path(raw_media_path).name if raw_media_path else ""
    )

    return {
        "version": 2,
        "media_identity": m_identity,
        "media_path": raw_media_path,
        "job_id": str(job_id or ""),
        "media_name": resolved_name,
        "media_duration_s": round(max(0.0, dur), 3),
        "mode": "dual" if str(mode or "").strip() == "dual" else "single",
        "primary_engine": str(primary_engine or ""),
        "primary_engine_label": str(primary_engine_label or primary_engine or ""),
        "secondary_engine": str(secondary_engine or ""),
        "secondary_engine_label": str(secondary_engine_label or secondary_engine or ""),
        "secondary_error": str(secondary_error or ""),
        "secondary_cancelled": bool(secondary_cancelled),
        "elapsed_s": round(elapsed, 2),
        "rtf": rtf,
        "speed_x": speed_x,
        "cue_count_initial": max(0, int(cue_count_initial or 0)),
        "alt_cue_count": max(0, int(alt_cue_count or 0)),
        "ensemble_count": max(0, int(ensemble_count or 0)),
        "separate_vocals": bool(separate_vocals),
        "separate_mode": str(separate_mode or ""),
        "alignment_summary": str(alignment_summary or ""),
        "interrupted": bool(interrupted),
        "time_slice_desc": str(time_slice_desc or "全片完整转录"),
        "out_filename": str(out_filename or ""),
        "out_path": str(out_path or ""),
        "finished_at": float(finished_at if finished_at is not None else datetime.datetime.now().timestamp()),
        "diagnostics": _extract_diagnostics(report_data),
    }


def save_run_receipt(
    output_dir: str | Path,
    media_path: str | Path,
    receipt: Mapping[str, Any],
    *,
    project_dir: str | Path | None = None,
) -> Path | None:
    """原子落盘转写回执；空媒体路径直接返回 None，防止污染 cwd 指纹。"""
    raw = str(media_path or "").strip()
    if not raw and not project_dir:
        return None
    target = receipt_path(output_dir, raw, project_dir=project_dir)
    target.parent.mkdir(parents=True, exist_ok=True)
    payload = dict(receipt)
    if raw:
        payload.setdefault("media_identity", sidecar.media_identity(raw))
        payload.setdefault("media_path", raw)
    write_text_atomic(target, json.dumps(payload, ensure_ascii=False, indent=2) + "\n")
    return target


def load_run_receipt(
    output_dir: str | Path,
    media_path: str | Path,
    *,
    project_dir: str | Path | None = None,
) -> dict[str, Any] | None:
    """读取并校验媒体指纹（`project_dir` 模式跳过 `media_identity` 校验）。"""
    raw = str(media_path or "").strip()
    if not raw and not project_dir:
        return None
    target = receipt_path(output_dir, raw, project_dir=project_dir)
    if project_dir and not target.is_file() and raw:
        legacy_target = receipt_path(output_dir, raw, project_dir=None)
        if legacy_target.is_file():
            target = legacy_target
            project_dir = None
    if not target.is_file():
        return None
    try:
        data = json.loads(target.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError, ValueError):
        return None
    if not isinstance(data, dict):
        return None
    if not project_dir and data.get("media_identity") != sidecar.media_identity(raw):
        return None
    return data


# ---------------------------------------------------------------------------
# 2. 实时字幕与双语实况统计
# ---------------------------------------------------------------------------


def compute_subtitle_metrics(
    cues: Sequence[Any] | None,
    *,
    translation_summary: Mapping[str, Any] | None = None,
    alt_cues: Sequence[Any] | None = None,
    chapters: Sequence[Any] | None = None,
    media_duration_s: float = 0.0,
) -> dict[str, Any]:
    """根据当前会话字幕、译文轨、B 轨与章节计算实时交付指标。"""
    cue_list = list(cues or [])
    cue_count = len(cue_list)
    char_count = 0
    speech_duration_s = 0.0
    cps_values: list[float] = []

    for cue in cue_list:
        text = str(getattr(cue, "text", "") or "").strip()
        start = float(getattr(cue, "start", 0.0) or 0.0)
        end = float(getattr(cue, "end", start) or start)
        dur = max(0.0, end - start)
        char_count += len(text)
        speech_duration_s += dur
        if text and dur >= 0.1:
            cps_values.append(len(text) / dur)

    speech_duration_s = round(speech_duration_s, 3)
    m_dur = max(0.0, float(media_duration_s or 0.0))
    coverage_ratio: float | None = (
        round(min(1.0, speech_duration_s / m_dur), 4) if m_dur > 0.0 else None
    )

    if cps_values:
        sorted_cps = sorted(cps_values)
        p95_idx = min(len(sorted_cps) - 1, int(0.95 * (len(sorted_cps) - 1)))
        avg_cps = round(sum(cps_values) / len(cps_values), 2)
        p95_cps = round(sorted_cps[p95_idx], 2)
        max_cps = round(sorted_cps[-1], 2)
    else:
        avg_cps = 0.0
        p95_cps = 0.0
        max_cps = 0.0

    alt_list = list(alt_cues or [])
    chapter_list = list(chapters or [])

    tr = translation_summary or {}
    tr_exists = bool(tr.get("track_exists", False))
    tr_lang = str(tr.get("lang") or "")
    tr_total = int(tr.get("total_cues", cue_count) or 0)
    tr_translated = int(tr.get("translated_count", 0) or 0)
    tr_missing = int(tr.get("missing_count", 0) or 0)
    tr_stale = int(tr.get("stale_count", 0) or 0)
    if tr_total > 0 and tr_exists:
        completion_ratio = round(min(1.0, max(0.0, tr_translated / tr_total)), 4)
    else:
        completion_ratio = 0.0

    return {
        "cue_count": cue_count,
        "char_count": char_count,
        "speech_duration_s": speech_duration_s,
        "media_duration_s": round(m_dur, 3),
        "coverage_ratio": coverage_ratio,
        "avg_cps": avg_cps,
        "p95_cps": p95_cps,
        "max_cps": max_cps,
        "has_alt_track": bool(alt_list),
        "alt_cue_count": len(alt_list),
        "chapter_count": len(chapter_list),
        "translation": {
            "exists": tr_exists,
            "lang": tr_lang,
            "translated": tr_translated,
            "missing": tr_missing,
            "stale": tr_stale,
            "completion_ratio": completion_ratio,
        },
    }


# ---------------------------------------------------------------------------
# 3. 融合组装 build_project_report
# ---------------------------------------------------------------------------


def _cue_span(cue_list: Sequence[Any], cue_index_1based: int | None) -> tuple[float, float, str]:
    if cue_index_1based is not None and 1 <= cue_index_1based <= len(cue_list):
        c = cue_list[cue_index_1based - 1]
        s = round(max(0.0, float(getattr(c, "start", 0.0) or 0.0)), 3)
        e = round(max(s, float(getattr(c, "end", s) or s)), 3)
        return s, e, _fmt_range(s, e)
    return 0.0, 0.0, ""


def _make_group(
    *,
    group_id: str,
    title: str,
    items: list[dict[str, Any]],
    action: str,
    total_count: int | None = None,
    limit: int = 50,
) -> dict[str, Any] | None:
    count = int(total_count if total_count is not None else len(items))
    if count <= 0:
        return None
    capped = items[: max(1, int(limit))]
    return {
        "id": group_id,
        "title": title,
        "count": count,
        "truncated": max(0, count - len(capped)),
        "action": action,
        "items": capped,
    }


def _build_raw_markdown(
    *,
    media_name: str,
    readiness: Mapping[str, Any],
    metrics: Mapping[str, Any],
    blockers: Sequence[Mapping[str, Any]],
    advisories: Sequence[Mapping[str, Any]],
    last_run: Mapping[str, Any] | None,
    sensitive: bool,
) -> str:
    lines: list[str] = []
    title_name = media_name or "当前工程"
    lines.append(f"# KikuSub 工程体检报告 · {title_name}")
    if sensitive:
        lines.append("> 敏感模式已开启：已隐藏所有台词正文、译文与专名细节。")
    lines.append("")
    lines.append(f"## 交付就绪度：{readiness.get('headline', '')}")
    lines.append(
        f"- 状态：{readiness.get('status')} | 硬阻断：{readiness.get('blocker_count', 0)} | 建议复核：{readiness.get('advisory_count', 0)}"
    )
    lines.append("")
    lines.append("## 字幕与双语实况")
    cov = metrics.get("coverage_ratio")
    cov_txt = f"{cov * 100:.1f}%" if isinstance(cov, (int, float)) else "—"
    lines.append(
        f"- 字幕：{metrics.get('cue_count', 0)} 条 / {metrics.get('char_count', 0)} 字 / 语音覆盖 {cov_txt} / 平均语速 {metrics.get('avg_cps', 0.0)} 字/秒"
    )
    tr = metrics.get("translation") or {}
    if tr.get("exists"):
        lines.append(
            f"- 译文（{tr.get('lang') or 'zh-Hans'}）：已译 {tr.get('translated', 0)} / 漏翻 {tr.get('missing', 0)} / 过期 {tr.get('stale', 0)}"
        )
    else:
        lines.append("- 译文：尚未翻译")

    if blockers:
        lines.append("")
        lines.append("## 硬阻断（需修复后导出）")
        for g in blockers:
            lines.append(f"### {g['title']}（{g['count']}）")
            for it in g.get("items") or []:
                prefix = f"#{it['cue_index']} " if it.get("cue_index") else ""
                tc = f"[{it['time_text']}] " if it.get("time_text") else ""
                lines.append(f"- {prefix}{tc}{it.get('summary', '')}")
            if g.get("truncated", 0) > 0:
                lines.append(f"- … 另有 {g['truncated']} 项未展开")

    if advisories:
        lines.append("")
        lines.append("## 建议复核")
        for g in advisories:
            lines.append(f"### {g['title']}（{g['count']}）")
            for it in g.get("items") or []:
                prefix = f"#{it['cue_index']} " if it.get("cue_index") else ""
                tc = f"[{it['time_text']}] " if it.get("time_text") else ""
                lines.append(f"- {prefix}{tc}{it.get('summary', '')}")
            if g.get("truncated", 0) > 0:
                lines.append(f"- … 另有 {g['truncated']} 项未展开")

    if last_run:
        lines.append("")
        lines.append("## 最近一次转写回执")
        eng = last_run.get("primary_engine_label") or last_run.get("primary_engine") or "—"
        if last_run.get("mode") == "dual" and last_run.get("secondary_engine_label"):
            eng = f"{eng} + {last_run.get('secondary_engine_label')}"
        elapsed_txt = format_duration(float(last_run.get("elapsed_s") or 0.0))
        spd = last_run.get("speed_x")
        spd_txt = f"（{spd}× 实时）" if isinstance(spd, (int, float)) and spd > 0 else ""
        lines.append(f"- 引擎：{eng}")
        lines.append(f"- 耗时：{elapsed_txt}{spd_txt}")
        if last_run.get("alignment_summary"):
            lines.append(f"- 对齐：{last_run['alignment_summary']}")
        diag = last_run.get("diagnostics") or {}
        params = diag.get("params") or []
        if params:
            lines.append("")
            lines.append("## 技术诊断参数")
            for p in params[:20]:
                lines.append(f"- {p.get('label', '')}: {p.get('value', '')}")

    return "\n".join(lines).strip()


def build_project_report(
    *,
    media_name: str,
    review_source: str,
    metrics: Mapping[str, Any],
    final_qa: Mapping[str, Any],
    triage_qa: Mapping[str, Any],
    cues: Sequence[Any] | None,
    timeline_issues: Sequence[Mapping[str, Any]] | None = None,
    handoff_items: Sequence[Mapping[str, Any]] | None = None,
    translation_gap_indices: Sequence[int] | None = None,
    translation_stale_indices: Sequence[int] | None = None,
    style_warnings: Sequence[Mapping[str, Any]] | None = None,
    style_warning_count: int | None = None,
    last_run: Mapping[str, Any] | None = None,
    sensitive: bool = False,
    max_items_per_group: int = 50,
) -> dict[str, Any]:
    """组装 Report v2 完整工程体检报告，严格对齐 QA v2 口径与 1 基条号。"""
    cue_list = list(cues or [])
    limit = max(1, int(max_items_per_group or 50))
    source_only = bool(final_qa.get("source_only", False))

    triage_blockers = triage_qa.get("blockers") or {}
    triage_adv = triage_qa.get("advisories") or {}

    # ---------------- Blockers ----------------
    blocker_groups: list[dict[str, Any]] = []

    # 1. garble_errors (来源已 1 基)
    raw_garble_errs = list(triage_blockers.get("garble_errors") or [])
    g_err_items: list[dict[str, Any]] = []
    for it in raw_garble_errs:
        c_idx = int(it.get("cue_index") or 0) or None
        s = float(it.get("start", 0.0) or 0.0)
        e = float(it.get("end", s) or s)
        if s == 0.0 and e == 0.0 and c_idx is not None:
            s, e, tc = _cue_span(cue_list, c_idx)
        else:
            tc = _fmt_range(s, e)
        reason = str(it.get("reason") or it.get("kind") or "garble")
        summary = f"乱码风险（{reason}）" if sensitive else (
            f"乱码风险（{reason}）：{_clip_text(str(it.get('text') or ''))}"
            if it.get("text")
            else f"乱码风险（{reason}）"
        )
        g_err_items.append({
            "id": str(it.get("id") or f"garble:{c_idx or len(g_err_items)}"),
            "cue_index": c_idx,
            "start": round(s, 3),
            "end": round(e, 3),
            "time_text": tc,
            "tag": reason,
            "summary": summary,
        })
    g = _make_group(
        group_id="garble_errors",
        title="高置信乱码",
        items=g_err_items,
        action="review",
        limit=limit,
    )
    if g:
        blocker_groups.append(g)

    # 2. glossary_missing
    gl_missing_cnt = int(triage_blockers.get("glossary_missing_target_count") or 0)
    if gl_missing_cnt > 0:
        canonicals = list(triage_blockers.get("glossary_missing_target_canonicals") or [])
        gl_items: list[dict[str, Any]] = []
        if sensitive or not canonicals:
            for idx in range(min(gl_missing_cnt, limit)):
                gl_items.append({
                    "id": f"glossary:{idx + 1}",
                    "cue_index": None,
                    "start": 0.0,
                    "end": 0.0,
                    "time_text": "",
                    "tag": "glossary_missing",
                    "summary": f"术语 #{idx + 1} 缺少译名",
                })
        else:
            for idx, term in enumerate(canonicals[:limit]):
                gl_items.append({
                    "id": f"glossary:{idx + 1}",
                    "cue_index": None,
                    "start": 0.0,
                    "end": 0.0,
                    "time_text": "",
                    "tag": "glossary_missing",
                    "summary": f"「{term}」缺少译名",
                })
        g = _make_group(
            group_id="glossary_missing",
            title="术语表缺译名",
            items=gl_items,
            action="glossary",
            total_count=gl_missing_cnt,
            limit=limit,
        )
        if g:
            blocker_groups.append(g)

    # 3. timeline_errors (timeline_qa 来源 0 基 -> +1)
    tl_all = list(timeline_issues or [])
    tl_err_items: list[dict[str, Any]] = []
    tl_warn_items: list[dict[str, Any]] = []
    for raw_idx_pos, it in enumerate(tl_all):
        sev = str(it.get("severity") or "warning")
        raw_c_idx = it.get("cue_index")
        c_idx = int(raw_c_idx) + 1 if raw_c_idx is not None else None
        s = float(it.get("start", 0.0) or 0.0)
        e = float(it.get("end", s) or s)
        if s == 0.0 and e == 0.0 and c_idx is not None:
            s, e, tc = _cue_span(cue_list, c_idx)
        else:
            tc = _fmt_range(s, e)
        kind = str(it.get("kind") or "timeline")
        summary = (
            f"时间轴规则：{kind}"
            if sensitive
            else str(it.get("detail") or f"时间轴异常（{kind}）")
        )
        entry = {
            "id": str(it.get("id") or f"tl:{kind}:{c_idx or raw_idx_pos}"),
            "cue_index": c_idx,
            "start": round(s, 3),
            "end": round(e, 3),
            "time_text": tc,
            "tag": kind,
            "summary": summary,
        }
        if sev == "error":
            tl_err_items.append(entry)
        else:
            tl_warn_items.append(entry)

    g = _make_group(
        group_id="timeline_errors",
        title="时间轴错误",
        items=tl_err_items,
        action="align_timeline",
        limit=limit,
    )
    if g:
        blocker_groups.append(g)

    # 4. translation_gaps (仅非 source_only；0 基 -> +1)
    if not source_only:
        gap_indices = list(translation_gap_indices or [])
        stale_indices = list(translation_stale_indices or [])
        tr_meta = (metrics.get("translation") or {})
        total_gap_cnt = max(
            len(gap_indices) + len(stale_indices),
            int(tr_meta.get("missing") or 0) + int(tr_meta.get("stale") or 0),
        )
        tr_items: list[dict[str, Any]] = []
        for raw_idx in gap_indices:
            c_idx = int(raw_idx) + 1
            s, e, tc = _cue_span(cue_list, c_idx)
            preview = ""
            if not sensitive and 0 <= int(raw_idx) < len(cue_list):
                preview = f"：{_clip_text(getattr(cue_list[int(raw_idx)], 'text', ''))}"
            tr_items.append({
                "id": f"tr_missing:{c_idx}",
                "cue_index": c_idx,
                "start": s,
                "end": e,
                "time_text": tc,
                "tag": "missing",
                "summary": f"缺少译文{preview}",
            })
        for raw_idx in stale_indices:
            c_idx = int(raw_idx) + 1
            s, e, tc = _cue_span(cue_list, c_idx)
            preview = ""
            if not sensitive and 0 <= int(raw_idx) < len(cue_list):
                preview = f"：{_clip_text(getattr(cue_list[int(raw_idx)], 'text', ''))}"
            tr_items.append({
                "id": f"tr_stale:{c_idx}",
                "cue_index": c_idx,
                "start": s,
                "end": e,
                "time_text": tc,
                "tag": "stale",
                "summary": f"原文已改，译文过期{preview}",
            })
        g = _make_group(
            group_id="translation_gaps",
            title="漏翻与过期译文",
            items=tr_items,
            action="translate",
            total_count=total_gap_cnt,
            limit=limit,
        )
        if g:
            blocker_groups.append(g)

    # 5. style_warnings (仅非 source_only；w["i"] 已是 1 基)
    if not source_only:
        raw_style = list(style_warnings or [])
        total_style_cnt = int(
            style_warning_count if style_warning_count is not None else len(raw_style)
        )
        if total_style_cnt > 0:
            st_items: list[dict[str, Any]] = []
            for pos, w in enumerate(raw_style[:limit]):
                raw_i = w.get("i")
                c_idx = int(raw_i) if raw_i is not None else None
                s, e, tc = _cue_span(cue_list, c_idx)
                kind = str(w.get("kind") or "style")
                summary = (
                    f"风格校验：{kind}"
                    if sensitive
                    else str(w.get("detail") or f"风格校验：{kind}")
                )
                st_items.append({
                    "id": f"style:{c_idx or pos}:{kind}",
                    "cue_index": c_idx,
                    "start": s,
                    "end": e,
                    "time_text": tc,
                    "tag": kind,
                    "summary": summary,
                })
            g = _make_group(
                group_id="style_warnings",
                title="译文风格校准提醒",
                items=st_items,
                action="review",
                total_count=total_style_cnt,
                limit=limit,
            )
            if g:
                blocker_groups.append(g)

    # 6. pending_qa（高置信待核 QA 销项门禁）
    checks_obj = final_qa.get("checks") or {}
    pending_qa_chk = checks_obj.get("pending_qa")
    pending_qa_total = (
        int(pending_qa_chk.get("total") or 0)
        if isinstance(pending_qa_chk, Mapping)
        else 0
    )
    if pending_qa_total > 0:
        pq_items: list[dict[str, Any]] = []
        raw_gaps_for_pq = list(triage_adv.get("acoustic_gaps") or [])
        for idx, it in enumerate(raw_gaps_for_pq):
            if it.get("priority") != "high":
                continue
            s = float(it.get("start", 0.0) or 0.0)
            e = float(it.get("end", s) or s)
            dur = float(it.get("duration") or max(0.0, e - s))
            kind = str(it.get("kind") or "missed")
            pq_items.append({
                "id": str(it.get("id") or f"gap:{idx + 1}"),
                "cue_index": None,
                "start": round(s, 3),
                "end": round(e, 3),
                "time_text": _fmt_range(s, e),
                "tag": kind,
                "summary": f"声学高置信空档（{dur:.1f}s）",
            })
        for tag, list_key in (("ensemble_clean", "ensemble_clean"), ("ensemble_pending", "ensemble_pending")):
            for idx, it in enumerate(list(triage_adv.get(list_key) or [])):
                s = float(it.get("start", 0.0) or 0.0)
                e = float(it.get("end", s) or s)
                dur = float(it.get("duration") or max(0.0, e - s))
                summary = (
                    f"B 轨待核补漏（{dur:.1f}s）"
                    if sensitive
                    else (
                        f"B 轨待核补漏（{dur:.1f}s）：{_clip_text(str(it.get('text') or ''))}"
                        if it.get("text")
                        else f"B 轨待核补漏（{dur:.1f}s）"
                    )
                )
                pq_items.append({
                    "id": str(it.get("id") or f"{tag}:{idx + 1}"),
                    "cue_index": None,
                    "start": round(s, 3),
                    "end": round(e, 3),
                    "time_text": _fmt_range(s, e),
                    "tag": tag,
                    "summary": summary,
                })
        g = _make_group(
            group_id="pending_qa",
            title="高置信待核 QA",
            items=pq_items,
            action="qa",
            total_count=pending_qa_total,
            limit=limit,
        )
        if g:
            blocker_groups.append(g)

    # ---------------- Advisories ----------------
    advisory_groups: list[dict[str, Any]] = []

    # 1. handoff (只计 status == "pending")
    pending_handoffs = [
        it for it in (handoff_items or [])
        if str(it.get("status") or "pending") == "pending"
    ]
    if pending_handoffs:
        hf_items: list[dict[str, Any]] = []
        for idx, it in enumerate(pending_handoffs[:limit]):
            s = float(it.get("start", 0.0) or 0.0)
            e = float(it.get("end", s) or s)
            tc = _fmt_range(s, e)
            summary = (
                "待人耳复核区间"
                if sensitive
                else (str(it.get("reason") or "").strip() or "待人耳复核区间")
            )
            hf_items.append({
                "id": str(it.get("id") or f"handoff:{idx + 1}"),
                "cue_index": None,
                "start": round(s, 3),
                "end": round(e, 3),
                "time_text": tc,
                "tag": "handoff",
                "summary": summary,
            })
        g = _make_group(
            group_id="handoff",
            title="人耳交接待核",
            items=hf_items,
            action="review",
            total_count=len(pending_handoffs),
            limit=limit,
        )
        if g:
            advisory_groups.append(g)

    # 2. ensemble_clean（若已归入 pending_qa 阻断组则不再重复写入 advisories）
    raw_ensemble = list(triage_adv.get("ensemble_clean") or [])
    if raw_ensemble and pending_qa_total == 0:
        ens_items: list[dict[str, Any]] = []
        for idx, it in enumerate(raw_ensemble[:limit]):
            s = float(it.get("start", 0.0) or 0.0)
            e = float(it.get("end", s) or s)
            tc = _fmt_range(s, e)
            dur = float(it.get("duration") or max(0.0, e - s))
            summary = (
                f"B 轨干净补漏（{dur:.1f}s）"
                if sensitive
                else (
                    f"B 轨干净补漏（{dur:.1f}s）：{_clip_text(str(it.get('text') or ''))}"
                    if it.get("text")
                    else f"B 轨干净补漏（{dur:.1f}s）"
                )
            )
            ens_items.append({
                "id": str(it.get("id") or f"ensemble:{idx + 1}"),
                "cue_index": None,
                "start": round(s, 3),
                "end": round(e, 3),
                "time_text": tc,
                "tag": "ensemble_clean",
                "summary": summary,
            })
        g = _make_group(
            group_id="ensemble_clean",
            title="副引擎可采纳补漏",
            items=ens_items,
            action="qa",
            total_count=len(raw_ensemble),
            limit=limit,
        )
        if g:
            advisory_groups.append(g)

    # 3. acoustic_gaps（低优空档已在上游 build_triage_report 剔除；保留兼容分支处理旧 triage dict）
    raw_gaps = list(triage_adv.get("acoustic_gaps") or [])
    gaps_total = int(triage_adv.get("acoustic_gaps_total") or len(raw_gaps))
    if isinstance(pending_qa_chk, Mapping) and pending_qa_total > 0:
        raw_gaps = [g for g in raw_gaps if g.get("priority") != "high"]
        gaps_total = max(0, gaps_total - int(pending_qa_chk.get("high_priority_gaps") or 0))
    if gaps_total > 0:
        gap_items: list[dict[str, Any]] = []
        for idx, it in enumerate(raw_gaps[:limit]):
            s = float(it.get("start", 0.0) or 0.0)
            e = float(it.get("end", s) or s)
            dur = float(it.get("duration") or max(0.0, e - s))
            kind = str(it.get("kind") or "missed")
            gap_items.append({
                "id": str(it.get("id") or f"gap:{idx + 1}"),
                "cue_index": None,
                "start": round(s, 3),
                "end": round(e, 3),
                "time_text": _fmt_range(s, e),
                "tag": kind,
                "summary": f"声学未覆盖片段（{dur:.1f}s）",
            })
        g = _make_group(
            group_id="acoustic_gaps",
            title="声学空档候选",
            items=gap_items,
            action="review",
            total_count=gaps_total,
            limit=limit,
        )
        if g:
            advisory_groups.append(g)

    # 4. garble_warnings (来源已 1 基)
    raw_garble_warns = list(triage_adv.get("garble_warnings") or [])
    if raw_garble_warns:
        gw_items: list[dict[str, Any]] = []
        for idx, it in enumerate(raw_garble_warns[:limit]):
            c_idx = int(it.get("cue_index") or 0) or None
            s = float(it.get("start", 0.0) or 0.0)
            e = float(it.get("end", s) or s)
            if s == 0.0 and e == 0.0 and c_idx is not None:
                s, e, tc = _cue_span(cue_list, c_idx)
            else:
                tc = _fmt_range(s, e)
            reason = str(it.get("reason") or it.get("kind") or "garble_warn")
            summary = f"疑似乱码/口癖（{reason}）" if sensitive else (
                f"疑似乱码（{reason}）：{_clip_text(str(it.get('text') or ''))}"
                if it.get("text")
                else f"疑似乱码（{reason}）"
            )
            gw_items.append({
                "id": str(it.get("id") or f"garble_warn:{c_idx or idx + 1}"),
                "cue_index": c_idx,
                "start": round(s, 3),
                "end": round(e, 3),
                "time_text": tc,
                "tag": reason,
                "summary": summary,
            })
        g = _make_group(
            group_id="garble_warnings",
            title="乱码复核提醒",
            items=gw_items,
            action="review",
            total_count=len(raw_garble_warns),
            limit=limit,
        )
        if g:
            advisory_groups.append(g)

    # 6. timeline_warnings
    g = _make_group(
        group_id="timeline_warnings",
        title="时间轴可读性提醒",
        items=tl_warn_items,
        action="review",
        limit=limit,
    )
    if g:
        advisory_groups.append(g)

    # ---------------- Readiness ----------------
    blocker_total = sum(int(grp["count"]) for grp in blocker_groups)
    advisory_total = sum(int(grp["count"]) for grp in advisory_groups)
    cue_count = int(metrics.get("cue_count") or 0)
    tr_exists = bool((metrics.get("translation") or {}).get("exists", False))

    if cue_count == 0:
        status = "empty"
        headline = "当前还没有字幕，转写或导入字幕后即可查看实时体检"
    elif not bool(final_qa.get("passed", True)):
        status = "needs_fix"
        headline = f"建议先修 {blocker_total} 项硬问题再导出"
    elif advisory_total > 0:
        status = "ready_with_notes"
        headline = f"可导出（另有 {advisory_total} 项建议复核）"
    else:
        status = "ready"
        headline = f"可放心导出 · {cue_count} 条{'双语' if tr_exists else '原文'}字幕全部就绪"

    readiness = {
        "status": status,
        "headline": headline,
        "blocker_count": blocker_total,
        "advisory_count": advisory_total,
        "source_only": source_only,
    }

    last_run_out = dict(last_run) if last_run else None
    diagnostics = (
        dict(last_run_out.get("diagnostics") or {})
        if last_run_out
        else {"params": [], "engine_details": {}}
    )
    raw_text = _build_raw_markdown(
        media_name=media_name,
        readiness=readiness,
        metrics=metrics,
        blockers=blocker_groups,
        advisories=advisory_groups,
        last_run=last_run_out,
        sensitive=sensitive,
    )

    return {
        "version": 2,
        "media_name": str(media_name or ""),
        "review_source": str(review_source or "empty"),
        "sensitive": bool(sensitive),
        "readiness": readiness,
        "metrics": dict(metrics),
        "blockers": blocker_groups,
        "advisories": advisory_groups,
        "last_run": last_run_out,
        "diagnostics": diagnostics,
        "raw_text": raw_text,
    }
