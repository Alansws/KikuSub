"""质检待核队列的数据层：把转写统计变成可逐条处理的 item，并落盘恢复状态。

从 `app.py` 原样搬出。只负责生成 / 读写 JSON payload，不含任何渲染或交互——
动作语义在 `core/qa.py`，服务层（`server/routes_qa.py`）负责把它们接到 HTTP 上。
"""

from __future__ import annotations

import json
import logging
import os
import re
import time
from pathlib import Path

from . import sidecar
from .cues import _coerce_cues, _unique_sorted_cues
from .paths import OUTPUT_DIR
from .report import (
    _hallucination_rule_label,
    _missed_reason_label,
    _visible_missed_spans,
)
from .textio import write_text_atomic
from .subtitles import SubtitleCue

log = logging.getLogger(__name__)

# ---------------------------------------------------------------------------
# 质检待核队列：把「疑似漏句 / 幻觉门控 / 幻觉复核」三类静态清单
# 变成用户能逐条试听、定位、补录、确认的可操作队列。
#
# 设计要点：
# - 后端只负责生成稳定的 item（带 id / 类型 / 时间 / 原文 / 匹配到的字幕），
#   状态（待核 / 已处理 / 已跳过）单独放在 statuses 里，便于落盘恢复；
# - 同一媒体重复处理时按 id 合并状态，绝不因为重新渲染丢掉“已经听过”的进度；
# - 队列数据走一个隐藏 Textbox（#qa-payload），前端 JS 与 reviewer 共用同一次渲染，
#   不额外引入 Gradio 组件刷新，避免面板闪烁。
# ---------------------------------------------------------------------------
# 每次进程启动生成一个会话标识：质检队列只在同一进程内恢复。
# 重启后旧 .qa.json 视为上一次运行的记录，不自动带入，保证面板默认清空。
AUDIT_SESSION_ID = f"{os.getpid()}:{time.time_ns()}"

AUDIT_KIND_ORDER = {
    "coverage": -1,
    "missed": 0,
    "ensemble": 0.5,
    "dropped": 1,
    "suspect": 2,
    "nonverbal": 3,
}

# 对用户只暴露两个大组：真正可能漏台词的「漏检」，和切片内部的
# 短句/空结果/误删「低置信」。kind 仍保留，作为组内原因标签。
GROUP_BY_KIND = {
    "coverage": "miss",
    "missed": "low",
    # 补漏是「主稿没有、副稿听到了」，和覆盖审计一样属于漏检，排在同一组。
    "ensemble": "miss",
    "dropped": "low",
    "suspect": "low",
    "nonverbal": "low",
}

AUDIT_KIND_META = {
    "coverage": {
        "icon": "📭",
        "name": "未覆盖空白",
        "group": "miss",
        "plain": "这段有声音，但一整段没有字幕；主 VAD 没有切到它，Whisper 根本没收到",
        "hint": "先听建议子区间；若确有台词，点「补录」只转这一段；若只是喘息/配乐，点「不是台词」。",
    },
    "missed": {
        "icon": "🔍",
        "name": "切片内为空",
        "group": "low",
        "plain": "VAD 切到了这段，但两次识别都没有出字幕",
        "hint": "听一下：若确实有台词，点「⚡ 补录并插入」；若只是配乐/底噪，点「✓ 不是台词」。",
    },
    "dropped": {
        "icon": "✂️",
        "name": "误删待核",
        "group": "low",
        "plain": "识别出过文字，但复核为空，已自动删除",
        "hint": "若你听到确实有声音，点「↩ 恢复原句」或「⚡ 重新识别」；若确认是脑补，点「✓ 确认删除」。",
    },
    "suspect": {
        "icon": "👂",
        "name": "短句待确认",
        "group": "low",
        "plain": "字幕已保留，但太短或信息量低，容易是模型脑补",
        "hint": "听一遍：没问题点「✓ 保留」（核对台缺这句会自动补回），不对劲点「🗑 删除此句」或「✏️ 定位编辑」。",
    },
    "nonverbal": {
        "icon": "🔇",
        "name": "纯发声待核",
        "group": "low",
        "plain": "整条只有喘息/笑声/拟声，已从字幕移除；以前是静默删除，现在让你决定",
        "hint": "试听：如果是角色笑声/拟声台词，点「保留」插回字幕；确认只是喘息就点「确认删除」。",
    },
    "ensemble": {
        "icon": "🧩",
        "name": "双引擎补漏",
        "group": "miss",
        "plain": "副引擎听到了主稿没有的台词，且时间上不与主稿任何字幕重叠",
        "hint": "试听：确实漏了就点「采纳补漏」插回核对台；只是另一版断句就点「跳过」。",
    },
}


def _audit_media_stem(media_file) -> str:
    """与草稿 / 复核版使用同一套主干规则，保证同名媒体的队列能恢复。"""
    if not media_file:
        return ""
    stem = Path(media_file).stem
    return re.sub(r"(\.autosave_draft|\.reviewed|\.clean|\.part_cancelled)$", "", stem)


def audit_state_path(
    media_file,
    *,
    project_dir: str | Path | None = None,
) -> Path | None:
    if project_dir:
        return Path(project_dir) / "qa.json"
    stem = _audit_media_stem(media_file)
    return OUTPUT_DIR / f"{stem}.qa.json" if stem else None


def _audit_item_id(kind: str, start: float, end: float) -> str:
    return f"{kind}:{int(round(float(start) * 1000))}:{int(round(float(end) * 1000))}"


def _audit_match_cues(cues, start: float, end: float) -> list[dict]:
    """找出被该时间段覆盖的字幕，供「定位编辑 / 删除此句」精确操作。

    短句被断句器拆成多条时，这里会把同一段里的所有子句都带出来；
    只要求“重叠超过自身一半”或“字幕中点落在区间内”，避免误伤相邻句。
    """
    matched: list[dict] = []
    for cue in cues or []:
        c_start = float(cue.start)
        c_end = float(cue.end)
        overlap = min(c_end, end) - max(c_start, start)
        if overlap <= 0:
            continue
        cue_dur = max(0.001, c_end - c_start)
        midpoint = (c_start + c_end) / 2.0
        if overlap / cue_dur >= 0.5 or (start <= midpoint <= end):
            matched.append({
                "start": round(c_start, 3),
                "end": round(c_end, 3),
                "text": str(cue.text or ""),
            })
    return matched


def _same_blank_slot(item: dict, start: float, end: float) -> bool:
    """这条空白待核是否就是补漏句所在的位置。

    ``coverage`` 是较长空白（可能 10s+），补漏句落在里面也算同一处；
    ``missed`` 通常与补漏句几乎同区间。两种都只比较时间，不比文本。
    """
    if str(item.get("kind") or "") not in {"coverage", "missed"}:
        return False
    item_start = float(item.get("start", 0.0) or 0.0)
    item_end = float(item.get("end", 0.0) or 0.0)
    overlap = min(end, item_end) - max(start, item_start)
    if overlap <= 0:
        return False
    cue_dur = max(0.001, end - start)
    return overlap / cue_dur >= 0.5 or abs(item_start - start) <= 0.25


def _ensemble_item_from_span(span: dict, cue_list: list[SubtitleCue]) -> dict | None:
    text = " ".join(str(span.get("text") or "").split())
    if not text:
        return None
    start = round(max(0.0, float(span.get("start", 0.0) or 0.0)), 3)
    end = round(max(start + 0.001, float(span.get("end", 0.0) or 0.0)), 3)
    meta = AUDIT_KIND_META["ensemble"]
    return {
        "id": _audit_item_id("ensemble", start, end),
        "kind": "ensemble",
        "group": GROUP_BY_KIND["ensemble"],
        "severity": "advisory",
        "start": start,
        "end": end,
        "dur": round(end - start, 2),
        "peak": None,
        "rule": "only_b",
        "rule_label": "副引擎补漏",
        "text": text[:160],
        # 补漏句本来就不在主稿里，这里明确给 QA 采纳时要插入的目标。
        "cues": [{"start": start, "end": end, "text": text}],
        "label": meta["name"],
        "plain": meta["plain"],
        "hint": meta["hint"],
        "status": "pending",
        "resolution": "",
        "engine": str(span.get("engine") or ""),
        "nearest_a": str(span.get("nearest_a") or "")[:160],
    }


def merge_ensemble_items(
    items: list[dict],
    ensemble_spans: list[dict] | None,
    cues,
) -> list[dict]:
    """把副稿补漏项合并进已有队列，并升级同一处的空白项。

    这是 `build_audit_items` 与 dual 任务共用的唯一实现：dual 在 Pass B 之后
    拿 Pass A 的 payload 直接调用它，不必重算整张队列。
    """
    cue_list = _coerce_cues(cues or [])
    out = list(items)
    for span in sorted(ensemble_spans or [], key=lambda s: float(s.get("start", 0.0) or 0.0)):
        item = _ensemble_item_from_span(span, cue_list)
        if item is None:
            continue
        out = [
            existing
            for existing in out
            if not _same_blank_slot(existing, item["start"], item["end"])
        ]
        out.append(item)
    out.sort(key=lambda item: (float(item.get("start", 0.0)), AUDIT_KIND_ORDER.get(item["kind"], 9)))
    return out


def merge_uncovered_missed_items(
    existing_items: list[dict],
    missed_spans: list[dict] | None,
    cues,
    *,
    min_dur: float = 1.0,
    min_rms: float = 0.025,
    fallback_peak: float = 0.15,
    max_overlap_ratio: float = 0.30,
    dedupe_tol: float = 0.5,
) -> list[dict]:
    """将副引擎的高能未覆盖 `missed_spans` 并入 `qa.json` 的 `missed` 待办桶。

    严格过滤短噪音、低音量静音、主稿已覆盖区间，以及已被现有
    `coverage`/`ensemble`/`missed` 项覆盖（含 `±dedupe_tol` 容差）的空档。
    显式标记 `group="miss"` 以归入漏检组，同时保留 `kind="missed"` 兼容
    `qa sync` 与 `reconcile_qa_range`。
    """
    if not missed_spans:
        return list(existing_items)
    cue_list = _coerce_cues(cues or [])
    out = list(existing_items)
    seen_ids = {str(it.get("id") or "") for it in out if it.get("id")}
    blocking_items = [
        it
        for it in out
        if str(it.get("kind") or "") in {"coverage", "ensemble", "missed"}
    ]
    meta = AUDIT_KIND_META["missed"]
    added = False
    for span in sorted(missed_spans, key=lambda s: float(s.get("start", 0.0) or 0.0)):
        if not isinstance(span, dict):
            continue
        start = round(max(0.0, float(span.get("start", 0.0) or 0.0)), 3)
        end = round(max(start, float(span.get("end", start) or start)), 3)
        dur = float(span.get("dur") if span.get("dur") is not None else (end - start))
        if dur < min_dur or end <= start:
            continue
        raw_rms = span.get("rms")
        raw_peak = span.get("peak")
        if isinstance(raw_rms, (int, float)):
            if float(raw_rms) < min_rms:
                continue
        elif isinstance(raw_peak, (int, float)):
            if float(raw_peak) < fallback_peak:
                continue
        else:
            continue
        # 与主稿累计重叠占比过滤（按区间合并防止多条重叠字幕重复累加）
        covered = 0.0
        intervals = []
        for cue in cue_list:
            ov_s = max(start, float(cue.start))
            ov_e = min(end, float(cue.end))
            if ov_e > ov_s:
                intervals.append((ov_s, ov_e))
        if intervals:
            intervals.sort()
            cur_s, cur_e = intervals[0]
            for nx_s, nx_e in intervals[1:]:
                if nx_s <= cur_e:
                    cur_e = max(cur_e, nx_e)
                else:
                    covered += cur_e - cur_s
                    cur_s, cur_e = nx_s, nx_e
            covered += cur_e - cur_s
            if covered / max(0.001, end - start) >= max_overlap_ratio:
                continue
        # 已有 coverage / ensemble / missed 项覆盖（含 ±dedupe_tol 容差）则跳过
        already = False
        for it in blocking_items:
            it_s = float(it.get("start", 0.0) or 0.0)
            it_e = float(it.get("end", it_s) or it_s)
            if (it_e + dedupe_tol) >= start and (it_s - dedupe_tol) <= end:
                already = True
                break
        if already:
            continue
        item_id = _audit_item_id("missed", start, end)
        if item_id in seen_ids:
            continue
        seen_ids.add(item_id)
        item = {
            "id": item_id,
            "kind": "missed",
            "group": "miss",
            "severity": "advisory",
            "start": start,
            "end": end,
            "dur": round(end - start, 2),
            "peak": round(float(raw_peak), 3) if isinstance(raw_peak, (int, float)) else None,
            "rms": round(float(raw_rms), 4) if isinstance(raw_rms, (int, float)) else None,
            "rule": "high_energy_gap",
            "rule_label": "高音量漏句空档",
            "text": f"副引擎检出高音量空档（{round(end - start, 1)}s）",
            "cues": [],
            "label": meta["name"],
            "plain": meta["plain"],
            "hint": meta["hint"],
            "status": "pending",
            "resolution": "",
        }
        out.append(item)
        blocking_items.append(item)
        added = True
    if added:
        out.sort(key=lambda item: (float(item.get("start", 0.0)), AUDIT_KIND_ORDER.get(item["kind"], 9)))
    return out


def _audit_item_in_range(item: dict, start_s: float, end_s: float | None) -> bool:
    """判断一条质检项是否落在 ``[start_s, end_s]`` 区间内（用于分章替换而非误伤邻章）。"""
    lo = float(start_s)
    hi = float(end_s) if end_s is not None else float("inf")
    it_s = float(item.get("start", 0.0) or 0.0)
    it_e = float(item.get("end", it_s) or it_s)
    mid = (it_s + it_e) / 2.0
    if lo <= mid <= hi:
        return True
    overlap = min(it_e, hi) - max(it_s, lo)
    dur = max(0.001, it_e - it_s)
    return overlap > 0 and (overlap / dur) >= 0.5


def merge_audit_payload_range(
    existing_payload: str | None,
    fresh_payload: str | None,
    start_s: float,
    end_s: float | None,
    *,
    cue_count: int | None = None,
) -> str:
    """将局部/分章正式转写产出的质检队列按时间区间合并进已有队列。

    - 保留 ``[start_s, end_s]`` 之外的已有质检项与其核对状态（绝不冲掉前序章节）；
    - 用本次新产出的质检项替换 ``[start_s, end_s]`` 内的旧项。
    """
    existing = _parse_audit_payload(existing_payload)
    fresh = _parse_audit_payload(fresh_payload)
    existing_items = [dict(it) for it in (existing.get("items") or []) if isinstance(it, dict)]
    fresh_items = [dict(it) for it in (fresh.get("items") or []) if isinstance(it, dict)]
    existing_statuses = dict(existing.get("statuses") or {})
    fresh_statuses = dict(fresh.get("statuses") or {})

    kept_items = [
        it for it in existing_items if not _audit_item_in_range(it, start_s, end_s)
    ]
    fresh_ids = {str(it.get("id") or "") for it in fresh_items if it.get("id")}
    merged_items: list[dict] = [
        it for it in kept_items if str(it.get("id") or "") not in fresh_ids
    ]
    merged_items.extend(fresh_items)
    merged_items.sort(
        key=lambda item: (
            float(item.get("start", 0.0) or 0.0),
            AUDIT_KIND_ORDER.get(str(item.get("kind") or ""), 9),
        )
    )

    kept_ids = {str(it.get("id") or "") for it in kept_items if it.get("id")} - fresh_ids
    merged_statuses: dict = {}
    for item_id in kept_ids:
        if item_id in existing_statuses:
            merged_statuses[item_id] = existing_statuses[item_id]
    for item_id in fresh_ids:
        if item_id in fresh_statuses:
            merged_statuses[item_id] = fresh_statuses[item_id]

    media_name = str(fresh.get("media") or existing.get("media") or "")
    engine = str(fresh.get("engine") or existing.get("engine") or "")
    phase = str(fresh.get("phase") or existing.get("phase") or "done")
    scanned = dict(fresh.get("scanned") or existing.get("scanned") or {})
    transcribed_at = float(fresh.get("transcribed_at") or existing.get("transcribed_at") or time.time())
    revision = max(int(existing.get("revision") or 0), int(fresh.get("revision") or 0)) + 1
    latest_count = (
        int(cue_count)
        if cue_count is not None
        else int(fresh.get("latest_cue_count") or existing.get("latest_cue_count") or 0)
    )
    hidden_missed = int(fresh.get("hidden_missed") or 0)

    return make_audit_payload(
        media_name,
        merged_items,
        merged_statuses,
        latest_count,
        hidden_missed,
        revision,
        None,
        engine=engine,
        phase=phase,
        scanned=scanned,
        transcribed_at=transcribed_at,
        media_identity=str(fresh.get("media_identity") or existing.get("media_identity") or ""),
    )


def build_audit_items(
    missed_spans: list[dict] | None,
    segment_stats: dict | None,
    cues,
    coverage_spans: list[dict] | None = None,
) -> list[dict]:
    """把五类问题合并成一条按时间排序的待核队列。

    对用户只暴露两个组：

    · ``miss`` 漏检  —— ``coverage``：字幕空白里还有像语音的声音，主 VAD 没切到。
      这是唯一能看见「Whisper 根本没收到这段音频」的类别，必须排在前面。
    · ``low``  低置信 —— ``missed`` / ``dropped`` / ``suspect``：切片内部已经
      送过模型的空结果、被幻觉门控删掉的、以及太短的句子。它们都发生在主 VAD
      已经切出来的片段里，所以对「整段漏切」不敏感，默认折叠。
    """
    cue_list = _coerce_cues(cues or [])
    items: list[dict] = []
    seen: set[str] = set()
    coverage_items: list[dict] = []

    def add(
        kind: str,
        start: float,
        end: float,
        *,
        peak=None,
        rule: str = "",
        text: str = "",
        reason: str = "",
        extra: dict | None = None,
    ) -> dict | None:
        start = round(max(0.0, float(start or 0.0)), 3)
        end = round(max(start + 0.001, float(end or 0.0)), 3)
        item_id = _audit_item_id(kind, start, end)
        if item_id in seen:
            return None
        seen.add(item_id)
        meta = AUDIT_KIND_META[kind]
        matched = _audit_match_cues(cue_list, start, end)
        if kind == "coverage":
            rule_label = "主 VAD 未切到"
        elif kind == "missed":
            rule_label = _missed_reason_label(reason)
        elif kind == "nonverbal":
            rule_label = "纯发声 / 拟声"
        elif kind == "ensemble":
            rule_label = "副引擎补漏"
        else:
            rule_label = _hallucination_rule_label(rule)
        item = {
            "id": item_id,
            "kind": kind,
            "group": GROUP_BY_KIND.get(kind, "low"),
            "start": start,
            "end": end,
            "dur": round(end - start, 2),
            "peak": (round(float(peak), 3) if isinstance(peak, (int, float)) else None),
            "rule": rule or reason,
            "rule_label": rule_label,
            "text": " ".join(str(text or "").split())[:160],
            "cues": matched,
            "label": meta["name"],
            "plain": meta["plain"],
            "hint": meta["hint"],
            "status": "pending",
            "resolution": "",
        }
        if extra:
            item.update(extra)
        items.append(item)
        return item

    # 先放覆盖审计：它是唯一不经过主 VAD 判决的类别，优先级最高。
    for span in coverage_spans or []:
        gap_start = float(span.get("gap_start", span.get("start", 0.0)) or 0.0)
        gap_end = float(span.get("gap_end", span.get("end", 0.0)) or 0.0)
        gap_dur = max(0.0, gap_end - gap_start)
        text = (
            f"空白 {gap_dur:.1f}s 中检测到 "
            f"{float(span.get('dur', 0.0) or 0.0):.1f}s 语音"
        )
        span_reason = str(span.get("reason") or "uncovered-energy")
        extra = {
            "gap_start": round(gap_start, 3),
            "gap_end": round(gap_end, 3),
            "gap_dur": round(gap_dur, 2),
            "rms": span.get("rms"),
            "vad_mean": span.get("vad_mean"),
            "vad_max": span.get("vad_max"),
            "reason": span_reason,
        }
        if isinstance(span.get("sub_spans"), list) and span["sub_spans"]:
            extra["sub_spans"] = list(span["sub_spans"])
        item = add(
            "coverage",
            span.get("start", 0.0),
            span.get("end", 0.0),
            peak=span.get("peak"),
            rule="audio-gap",
            text=text,
            reason=span_reason,
            extra=extra,
        )
        if item is not None:
            coverage_items.append(item)

    def overlaps_coverage(span: dict) -> bool:
        """同一个空白里已经有一条覆盖项时，不再重复放切片内的 missed。"""
        start = float(span.get("start", 0.0) or 0.0)
        end = float(span.get("end", 0.0) or 0.0)
        mid = (start + end) / 2.0
        for item in coverage_items:
            if float(item["start"]) <= mid <= float(item["end"]):
                return True
            if min(float(item["end"]), end) - max(float(item["start"]), start) >= 0.5 * max(0.001, end - start):
                return True
        return False

    for span in _visible_missed_spans(missed_spans):
        if overlaps_coverage(span):
            continue
        add(
            "missed",
            span.get("start", 0.0),
            span.get("end", 0.0),
            peak=span.get("peak") if "peak" in span else None,
            reason=str(span.get("reason") or ""),
        )

    for span in list((segment_stats or {}).get("hallucination_spans") or []):
        verdict = str(span.get("verdict") or "")
        kind = "dropped" if verdict == "dropped" else ("suspect" if verdict == "suspect" else "")
        if not kind:
            continue
        add(
            kind,
            span.get("start", 0.0),
            span.get("end", 0.0),
            peak=span.get("peak") if "peak" in span else None,
            rule=str(span.get("rule") or ""),
            text=str(span.get("text") or ""),
        )

    # P0：纯发声待核。整条只有喘息/笑声/拟声、已被字幕剔除的段，以前只计数
    # （`nonverbal_skips`）就消失；现在最多取 20 条进队列，让用户能保留/确认删除。
    # 先按时长/峰值取最值得听的，再按时间排回去；`add` 里的 id 天然去重。
    nonverbal = [
        span
        for span in list((segment_stats or {}).get("nonverbal_spans") or [])
        if str(span.get("text") or "").strip()
    ]
    if nonverbal:
        top = sorted(
            nonverbal,
            key=lambda span: (float(span.get("dur", 0.0) or 0.0), float(span.get("peak", 0.0) or 0.0)),
            reverse=True,
        )[:20]
        for span in sorted(top, key=lambda span: float(span.get("start", 0.0) or 0.0)):
            add(
                "nonverbal",
                span.get("start", 0.0),
                span.get("end", 0.0),
                peak=span.get("peak") if "peak" in span else None,
                rule="sound-only",
                text=str(span.get("text") or ""),
                extra={"rms": span.get("rms")},
            )

    items = merge_ensemble_items(
        items,
        list((segment_stats or {}).get("ensemble_spans") or []),
        cue_list,
    )
    items.sort(key=lambda item: (float(item.get("start", 0.0)), AUDIT_KIND_ORDER.get(item["kind"], 9)))
    return items


def _audit_cue_overlaps(cues, start: float, end: float) -> bool:
    """核对台里是否已有与 [start, end] 重叠的字幕。

    用重叠关系而不是“起止完全相等”判断，原因有两个：
    - 转写结果会做 cue padding，队列里的区间和表格里的起止可能差几十毫秒；
    - 用户可能已经手动改过这句的文字/时间，不能再把旧文本重复插一遍。
    """
    for cue in cues or []:
        c_start = float(cue.start)
        c_end = float(cue.end)
        overlap = min(c_end, end) - max(c_start, start)
        if overlap <= 0:
            continue
        cue_dur = max(0.001, c_end - c_start)
        midpoint = (c_start + c_end) / 2.0
        if overlap / cue_dur >= 0.5 or (start <= midpoint <= end):
            return True
    return False


def _audit_ensure_item_cues(existing, item: dict) -> tuple[list[SubtitleCue], int]:
    """确保「短句待确认」这条记录对应的字幕确实存在核对台里。

    正常流程里核对台由“本次设为基线”写入，应该天然包含这些 cue；但用户可能
    先设了基线、之后又重转/删改，或表格显示与状态不同步。点“保留”时做一次
    幂等补齐：已经重叠的 cue 不重复插，缺的才按转写时的精确文本补回。
    """
    start = float(item.get("start", 0.0) or 0.0)
    end = float(item.get("end", 0.0) or 0.0)
    targets = [dict(c) for c in (item.get("cues") or []) if isinstance(c, dict)]
    if not targets:
        targets = _audit_match_cues(existing, start, end)
    if not targets and str(item.get("text") or "").strip():
        targets = [{"start": start, "end": end, "text": str(item.get("text") or "")}]

    added: list[SubtitleCue] = []
    for target in targets:
        text = " ".join(str(target.get("text") or "").split())
        if not text:
            continue
        t_start = round(max(0.0, float(target.get("start", start) or 0.0)), 3)
        t_end = round(max(t_start + 0.001, float(target.get("end", end) or 0.0)), 3)
        normalized = " ".join(text.split())
        same_text = any(" ".join(cue.text.split()) == normalized for cue in existing)
        same_text = same_text or any(" ".join(cue.text.split()) == normalized for cue in added)
        if same_text or _audit_cue_overlaps(existing, t_start, t_end) or _audit_cue_overlaps(added, t_start, t_end):
            continue
        added.append(SubtitleCue(t_start, t_end, text))

    if not added:
        return existing, 0
    return _unique_sorted_cues([*existing, *added], keep_empty=True), len(added)


def _audit_counts(items: list[dict]) -> dict:
    counts = {"total": len(items), "pending": 0, "done": 0, "skipped": 0}
    by_kind = {kind: 0 for kind in AUDIT_KIND_ORDER}
    by_group = {"miss": 0, "low": 0}
    for item in items:
        status = str(item.get("status") or "pending")
        if status not in counts:
            status = "pending"
        counts[status] += 1
        kind = str(item.get("kind") or "")
        if kind in by_kind:
            by_kind[kind] += 1
        group = str(item.get("group") or GROUP_BY_KIND.get(kind) or "low")
        if group not in by_group:
            group = "low"
        by_group[group] += 1
    counts["by_kind"] = by_kind
    counts["by_group"] = by_group
    return counts


def _audit_coverage(engine: str) -> dict:
    """本次实际执行的质检类别。

    · ``missed``  —— VAD 判成语音但识别为空，两个引擎都会产出；
    · ``dropped`` / ``suspect`` —— 依赖 Anime Whisper 的「带时间戳重解码」复核，
      Qwen 与两个中文引擎都没有这一步。这里必须如实标成 False，否则空队列会被
      误读成「检查过且干净」。

    空 engine（idle 态）沿用旧口径标 True：那时还没有任何引擎跑过，不该拿
    「本引擎不启用」去解释一个空队列。
    """
    key = str(engine or "")
    is_whisper = key in {"", "whisper"}
    return {
        "missed": True,
        "dropped": is_whisper,
        "suspect": is_whisper,
        # P0：Whisper 与 Qwen 都会把纯发声段记进 `nonverbal_spans`；
        # 中文 sherpa 引擎本轮还没有接这条，标 False 比空队列更诚实。
        "nonverbal": key in {"", "whisper", "qwen"},
        # P2：只有 dual 任务会生成 ensemble 项；单引擎跑出来是空列表，不是缺失。
        "ensemble": key in {"", "whisper", "qwen"},
    }


def empty_audit_payload(media_name: str = "") -> str:
    return json.dumps({
        "version": 1,
        "session": AUDIT_SESSION_ID,
        "media": str(media_name or ""),
        # idle = 还没有可质检的结果。前端据此显示常驻入口，而不是整个功能消失。
        "phase": "idle",
        "engine": "",
        "coverage": _audit_coverage(""),
        "scanned": {},
        "transcribed_at": 0.0,
        "items": [],
        "statuses": {},
        "counts": _audit_counts([]),
        "latest_cue_count": 0,
        "hidden_missed": 0,
        "revision": 0,
        "last_action": None,
    }, ensure_ascii=False)


def make_audit_payload(
    media_name: str,
    items: list[dict],
    statuses: dict | None = None,
    latest_cue_count: int = 0,
    hidden_missed: int = 0,
    revision: int = 0,
    last_action: dict | None = None,
    *,
    engine: str = "",
    phase: str = "done",
    scanned: dict | None = None,
    transcribed_at: float | None = None,
    media_identity: str = "",
) -> str:
    """把 item 与状态合并成前端可直接渲染的 JSON。

    status 记录既接受「done」字符串，也接受 {"status":..., "resolution":...}
    的旧/新两种形状，避免升级后把用户已有的核对进度读丢。
    """
    statuses = dict(statuses or {})
    merged: list[dict] = []
    for raw in items:
        if not isinstance(raw, dict):
            continue
        item = dict(raw)
        record = statuses.get(str(item.get("id") or ""))
        if isinstance(record, dict):
            item["status"] = str(record.get("status") or "pending")
            item["resolution"] = str(record.get("resolution") or "")
        elif isinstance(record, str) and record:
            item["status"] = record
            item["resolution"] = ""
        else:
            # statuses 是唯一真源：没有记录 = 待核。
            # 不能用 setdefault —— 重新放回待核时 item 里还留着上一次的 done。
            item["status"] = "pending"
            item["resolution"] = ""
        merged.append(item)

    payload = {
        "version": 1,
        "session": AUDIT_SESSION_ID,
        "media": str(media_name or ""),
        # phase 描述「这次运行走到了哪一步」，与 items 是否为空解耦：
        # idle 还没结果、done 已完成（0 条也是完成）。前端靠它决定入口是否常驻。
        "phase": str(phase or ("done" if merged else "idle")),
        "engine": str(engine or ""),
        "coverage": _audit_coverage(engine),
        "scanned": dict(scanned or {}),
        "transcribed_at": float(transcribed_at or 0.0),
        "items": merged,
        "statuses": statuses,
        "counts": _audit_counts(merged),
        "latest_cue_count": int(latest_cue_count or 0),
        "hidden_missed": int(hidden_missed or 0),
        "revision": int(revision or 0),
        "last_action": last_action,
    }
    if media_identity:
        payload["media_identity"] = str(media_identity)
    return json.dumps(payload, ensure_ascii=False)


def _parse_audit_payload(text) -> dict:
    try:
        data = json.loads(text or "{}")
    except (TypeError, ValueError):
        return {}
    return data if isinstance(data, dict) else {}


def write_audit_payload(
    media_file,
    payload_text: str,
    *,
    project_dir: str | Path | None = None,
) -> Path | None:
    """把队列与处理进度落到媒体同名 .qa.json 或 project_dir/qa.json；失败不阻断主流程。"""
    path = audit_state_path(media_file, project_dir=project_dir)
    if path is None:
        return None
    text_to_write = payload_text
    if media_file:
        parsed = _parse_audit_payload(payload_text)
        if parsed and not str(parsed.get("media_identity") or "").strip():
            parsed["media_identity"] = sidecar.media_identity(media_file)
            text_to_write = json.dumps(parsed, ensure_ascii=False)
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        write_text_atomic(path, text_to_write)
    except OSError:
        log.debug("质检队列落盘失败 | %s", path, exc_info=True)
        return None
    return path


def load_audit_payload(
    media_file,
    *,
    project_dir: str | Path | None = None,
) -> str:
    """读取同名媒体的历史质检队列；没有/损坏/同名异片时返回空队列。"""
    path = audit_state_path(media_file, project_dir=project_dir)
    if project_dir and (path is None or not path.exists()):
        legacy_path = audit_state_path(media_file, project_dir=None)
        if legacy_path is not None and legacy_path.exists():
            path = legacy_path
            project_dir = None
    if path is None:
        log.info("质检队列路径不可用 | media=%s", media_file)
        return empty_audit_payload()
    if not path.exists():
        log.info("质检队列文件不存在 | path=%s", path)
        return empty_audit_payload()
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        log.warning("质检队列读取失败 | path=%s", path, exc_info=True)
        return empty_audit_payload()
    if not isinstance(data, dict) or not isinstance(data.get("items"), list):
        log.warning("质检队列格式不对 | path=%s | keys=%s", path, list(data)[:8] if isinstance(data, dict) else type(data).__name__)
        return empty_audit_payload()
    expected_id = sidecar.media_identity(media_file) if media_file else ""
    stored_id = str(data.get("media_identity") or "").strip()
    if not project_dir:
        if stored_id and expected_id:
            if stored_id != expected_id:
                log.info("质检队列媒体指纹不匹配（同名异片），已隔离 | %s", path.name)
                return empty_audit_payload()
        else:
            stored_media = str(data.get("media") or "").strip()
            expected_media = Path(media_file).name if media_file else ""
            if stored_media and expected_media and stored_media != expected_media:
                log.info("质检队列媒体名不匹配，已隔离 | %s", path.name)
                return empty_audit_payload()
    data.setdefault("statuses", {})
    data.setdefault("revision", 0)
    data.setdefault("latest_cue_count", 0)
    data.setdefault("hidden_missed", 0)
    data.setdefault("media", Path(media_file).name if media_file else "")
    data.setdefault("engine", "")
    data.setdefault("scanned", {})
    data.setdefault("transcribed_at", 0.0)
    # 老版本 .qa.json 没有 phase：只要有条目就视为已完成的队列，避免入口被误判成 idle。
    data.setdefault("phase", "done" if data.get("items") else "idle")
    log.info(
        "质检队列已载入 | path=%s | phase=%s | items=%s | engine=%s",
        path.name,
        data.get("phase"),
        len(data.get("items") or []),
        data.get("engine") or "-",
    )
    # 重新合并一次，保证老文件里的 status 形状也能被前端识别
    return make_audit_payload(
        data.get("media") or (Path(media_file).name if media_file else ""),
        data.get("items") or [],
        data.get("statuses") or {},
        data.get("latest_cue_count") or 0,
        data.get("hidden_missed") or 0,
        data.get("revision") or 0,
        data.get("last_action"),
        engine=data.get("engine") or "",
        phase=data.get("phase") or "done",
        scanned=data.get("scanned") or {},
        transcribed_at=data.get("transcribed_at") or 0.0,
        media_identity=stored_id or expected_id,
    )
