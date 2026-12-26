"""本地无审查模型（LM Studio）短批处理引擎：自动分档 + 单次重载 + KV Cache 前缀复用。

纯内核模块，零 FastAPI / UI 依赖。提示词模板、守卫与解析器在
``core/ai_local_prompts.py``，统一批循环状态机在 ``core/ai_local_runner.py``；
本模块保留 ``ensure_local_context``、5 个 ``run_local_*`` 入口与全部符号再导出。
"""

from __future__ import annotations

import logging
from typing import Any, Callable

from . import ai_arbitrate
from . import ai_client as client
from . import ai_local_model as local_model
from .ai_local_prompts import (
    ANOMALY_KINDS as ANOMALY_KINDS,
    ANOMALY_SEVERITIES as ANOMALY_SEVERITIES,
    ARBITRATE_HALLUCINATION_MAX_SIM as ARBITRATE_HALLUCINATION_MAX_SIM,
    ARBITRATE_SAME_SOUND_SIM as ARBITRATE_SAME_SOUND_SIM,
    BATCH_KINDS as BATCH_KINDS,
    DEFAULT_BATCH_SIZE as DEFAULT_BATCH_SIZE,
    DEFAULT_STRUCTURE_BATCH_SIZE as DEFAULT_STRUCTURE_BATCH_SIZE,
    MAX_BATCH_SIZE as MAX_BATCH_SIZE,
    MAX_GLOSSARY_ITEMS as MAX_GLOSSARY_ITEMS,
    MAX_LOCAL_MERGE_DUR_S as MAX_LOCAL_MERGE_DUR_S,
    MAX_LOCAL_MERGE_SPAN as MAX_LOCAL_MERGE_SPAN,
    MIN_BATCH_SIZE as MIN_BATCH_SIZE,
    ROLLING_CONTEXT_CUES as ROLLING_CONTEXT_CUES,
    SAFE_LOCAL_STRUCTURE_OPS as SAFE_LOCAL_STRUCTURE_OPS,
    STRUCTURE_CONTEXT_CUES as STRUCTURE_CONTEXT_CUES,
    TIER_THRESHOLDS as TIER_THRESHOLDS,
    BatchSlice as BatchSlice,
    _LOCAL_ANOMALY_SYSTEM as _LOCAL_ANOMALY_SYSTEM,
    _LOCAL_POLISH_DUAL_ADDON as _LOCAL_POLISH_DUAL_ADDON,
    _LOCAL_POLISH_SYSTEM_JA as _LOCAL_POLISH_SYSTEM_JA,
    _LOCAL_POLISH_SYSTEM_ZH as _LOCAL_POLISH_SYSTEM_ZH,
    _LOCAL_STRUCTURE_SYSTEM_JA as _LOCAL_STRUCTURE_SYSTEM_JA,
    _LOCAL_TRANSLATE_SYSTEM as _LOCAL_TRANSLATE_SYSTEM,
    _STRICT_ANOMALY_HINT as _STRICT_ANOMALY_HINT,
    _STRICT_BATCH_HINT as _STRICT_BATCH_HINT,
    _STRICT_POLISH_HINT as _STRICT_POLISH_HINT,
    _STRICT_STRUCTURE_HINT as _STRICT_STRUCTURE_HINT,
    _build_anomaly_user as _build_anomaly_user,
    _build_polish_user as _build_polish_user,
    _build_polish_user_for_indices as _build_polish_user_for_indices,
    _build_structure_user as _build_structure_user,
    _build_translate_user as _build_translate_user,
    _build_translate_user_for_indices as _build_translate_user_for_indices,
    _collect_batch_items as _collect_batch_items,
    _collect_polish_items as _collect_polish_items,
    _estimate_max_prompt_tokens as _estimate_max_prompt_tokens,
    _guard_key as _guard_key,
    _parse_anomalies as _parse_anomalies,
    _parse_item_entry as _parse_item_entry,
    _parse_local_structure_ops as _parse_local_structure_ops,
    _shift_structure_op as _shift_structure_op,
    build_batch_system as build_batch_system,
    clamp_batch_size as clamp_batch_size,
    estimate_tokens as estimate_tokens,
    is_arbitrate_hallucination as is_arbitrate_hallucination,
    is_neighbor_dup_or_swallow as is_neighbor_dup_or_swallow,
    normalize_kind as normalize_kind,
    plan_batches as plan_batches,
    plan_index_batches as plan_index_batches,
    select_context_tier as select_context_tier,
)
from .ai_local_runner import BatchLoopSpec, execute_local_batch_loop
from . import ai_proposal as proposals
from . import ai_structure
from . import glossary as glossary_store
from . import structure_heuristics
from . import translation_style as style_store
from .subtitles import SubtitleCue

log = logging.getLogger(__name__)


def ensure_local_context(
    base_url: str,
    model: str,
    target_context: int,
    *,
    explicit: bool = False,
) -> dict[str, Any]:
    """在批次开始前执行**至多一次** LM Studio 档位校准；已满足时零重载。"""
    if not local_model.is_loopback(base_url):
        return {
            "checked": False,
            "reloaded": False,
            "reason": "not_loopback",
            "context_length": target_context,
        }
    st = local_model.status(base_url, model)
    if not st.get("available"):
        return {
            "checked": True,
            "reloaded": False,
            "reason": st.get("reason") or "unavailable",
            "context_length": target_context,
        }
    loaded = bool(st.get("loaded"))
    current = st.get("context_length")
    if loaded and isinstance(current, int):
        if (explicit and current == target_context) or (not explicit and current >= target_context):
            return {"checked": True, "reloaded": False, "context_length": current}
    res = local_model.load(base_url, model, target_context)
    return {
        "checked": True,
        "reloaded": bool(res.get("reloaded", True)),
        "context_length": int(res.get("context_length") or target_context),
        "load_time_seconds": res.get("load_time_seconds"),
    }


def _resolve_index_batches(
    total: int,
    base_i: int,
    batch_size: int,
    valid_set: set[int],
    target_indices: list[int] | None,
) -> tuple[list[list[int]], bool]:
    if target_indices is not None:
        cleaned = sorted({int(i) for i in target_indices if int(i) in valid_set})
        if not cleaned:
            raise client.AiError("指定的条号不在有效字幕范围内")
        return plan_index_batches(cleaned, batch_size), True
    return [
        list(range(b.first_i, b.last_i + 1))
        for b in plan_batches(total, batch_size, base_index=base_i)
    ], False


def _calibrate_context(
    cfg: client.AiConfig,
    max_est: int,
    context: int | None,
    ensure_context: bool,
    *,
    min_auto: int = 0,
) -> tuple[int, dict[str, Any]]:
    if context is not None:
        chosen = select_context_tier(max_est, requested_context=context)
    else:
        chosen = max(min_auto, select_context_tier(max_est))
    load_info = (
        ensure_local_context(cfg.base_url, cfg.model, chosen, explicit=context is not None)
        if ensure_context
        else {"checked": False, "reloaded": False, "context_length": chosen}
    )
    return chosen, load_info


def run_local_polish(
    texts: list[str],
    cfg: client.AiConfig,
    *,
    lang: str = "ja",
    batch_size: int = DEFAULT_BATCH_SIZE,
    context: int | None = None,
    cue_span: tuple[int, int] | None = None,
    target_indices: list[int] | None = None,
    prior_context: list[str] | None = None,
    following_context: list[str] | None = None,
    glossary: list[dict] | None = None,
    b_refs: dict[int, str] | None = None,
    texts_b: list[str] | None = None,
    source_path: str = "",
    ensure_context: bool = True,
    cancel=None,
    allow_partial: bool = False,
    on_exchange: Callable[[dict[str, Any]], None] | None = None,
    on_progress: Callable[[int, int, str], None] | None = None,
    on_metrics: Callable[[dict[str, Any]], None] | None = None,
) -> tuple[dict[str, Any], list[str], dict[str, Any]]:
    """本地短批润色：稀疏 diff 输出 + 支持增量 ``target_indices`` + 可中断保留已完成批次。"""
    if not texts:
        raise client.AiError("没有可润色的字幕")
    base_i = int(cue_span[0]) if cue_span is not None else 1
    orig_map = {base_i + idx: texts[idx] for idx in range(len(texts))}
    index_batches, incremental = _resolve_index_batches(
        len(texts), base_i, batch_size, set(orig_map.keys()), target_indices
    )
    use_dual = bool(b_refs)
    system = build_batch_system("polish", lang=lang, glossary=glossary, dual=use_dual)
    seed_before = [t for t in (prior_context or []) if t][-ROLLING_CONTEXT_CUES:]
    merged: dict[int, dict[str, str]] = {}

    def _ctx_before(first_idx: int, cur_rolling: list[str], prev_last: int | None) -> list[str]:
        if prev_last is not None and first_idx == prev_last + 1:
            return cur_rolling[-ROLLING_CONTEXT_CUES:]
        if first_idx <= base_i:
            return seed_before[-ROLLING_CONTEXT_CUES:]
        return [
            (merged[gi]["text"] if gi in merged else orig_map.get(gi, ""))
            for gi in range(max(base_i, first_idx - ROLLING_CONTEXT_CUES), first_idx)
            if (merged[gi]["text"] if gi in merged else orig_map.get(gi, "")).strip()
        ][-ROLLING_CONTEXT_CUES:]

    max_est = estimate_tokens(system)
    for idxs in index_batches:
        pos = idxs[0] - base_i
        est_before = seed_before if pos <= 0 else [t for t in texts[max(0, pos - ROLLING_CONTEXT_CUES) : pos] if t]
        max_est = max(max_est, estimate_tokens(system) + estimate_tokens(
            _build_polish_user_for_indices(orig_map, idxs, est_before, b_refs=b_refs)
        ))
    chosen_ctx, load_info = _calibrate_context(cfg, max_est, context, ensure_context)
    no_think = client.should_no_think(cfg.model)
    prefill = '{"edits":[' if (no_think and client.is_loopback_url(cfg.base_url)) else ""
    rolling_before, prev_last, last_ctx = list(seed_before), None, list(seed_before)

    def _build_req(idxs: list[int], _b: int, _t: int) -> tuple[str, str, dict[str, Any]]:
        nonlocal last_ctx
        last_ctx = _ctx_before(idxs[0], rolling_before, prev_last)
        return system, _build_polish_user_for_indices(orig_map, idxs, last_ctx, b_refs=b_refs), {
            "dual": use_dual,
            "incremental": incremental,
        }

    def _fallback(idxs: list[int], last_exc: Exception | None, failed: list[int], warns: list[str]):
        idx = idxs[0]
        log.warning("本地短批润色单条 #%d 仍失败，保留原文：%s", idx, last_exc)
        failed.append(idx)
        warns.append(f"#{idx} 润色结构解析失败，已保留原文")
        return {idx: {"text": orig_map[idx], "note": ""}}

    def _on_ok(idxs: list[int], got: dict[int, dict[str, str]], b_num: int, retries: int, elapsed_ms: int):
        nonlocal rolling_before, prev_last
        merged.update(got)
        rolling_before = (last_ctx + [got[i]["text"] for i in idxs if got[i]["text"].strip()])[-ROLLING_CONTEXT_CUES:]
        prev_last = idxs[-1]
        changed = sum(1 for i in idxs if got[i]["text"] != orig_map[i])
        return changed, {
            "batch": b_num, "from": idxs[0], "to": idxs[-1],
            "count": len(idxs), "changed": changed, "retries": retries, "elapsed_ms": elapsed_ms,
        }

    loop_res = execute_local_batch_loop(BatchLoopSpec(
        cfg=cfg, system=system, units=[list(idxs) for idxs in index_batches],
        chosen_ctx=chosen_ctx, load_info=load_info,
        unit_size=len, unit_range_label=lambda idxs: f"#{idxs[0]}–#{idxs[-1]}",
        stage_text=lambda b, t, idxs: f"本地短批润色第 {b}/{t} 批（#{idxs[0]}–#{idxs[-1]}）",
        batch_label=lambda b, t, idxs: f"第 {b}/{t} 批（#{idxs[0]}–#{idxs[-1]}）",
        build_request=_build_req,
        parse_response=lambda data, idxs, b: _collect_polish_items(data, idxs, orig_map, batch_index=b),
        on_unit_ok=_on_ok, temperature=0.1, assistant_prefill=prefill, no_think=no_think, seed=0,
        strict_hint=_STRICT_POLISH_HINT, max_attempts=2, allow_split=True,
        split_unit=lambda idxs: (idxs[: len(idxs) // 2], idxs[len(idxs) // 2 :]),
        split_log_label="本地短批润色", retry_log_label="本地短批润色", fail_error_label="润色失败",
        fallback_on_error=_fallback, obs_event="ai.polish.batch",
        obs_extra=lambda _sz, changed: {"changed": changed},
        cancel=cancel, allow_partial=allow_partial,
        on_exchange=on_exchange, on_progress=on_progress, on_metrics=on_metrics,
    ))
    extra_warnings = list(loop_res.extra_warnings)

    # 防吃句/邻句重复守卫
    seed_after = [t for t in (following_context or []) if t]
    rejected_dup, rejected_dup_indices, accepted = 0, [], {}
    for offset in range(len(texts)):
        gi = base_i + offset
        if gi not in merged:
            accepted[gi] = orig_map[gi]
            continue
        before_t, cand_t = orig_map[gi], merged[gi]["text"]
        if cand_t == before_t:
            accepted[gi] = before_t
            continue
        prev_orig = orig_map[gi - 1] if (gi - 1) in orig_map else (seed_before[-1] if gi == base_i and seed_before else "")
        prev_curr = accepted.get(gi - 1, prev_orig) if (gi - 1) in orig_map else prev_orig
        next_orig = orig_map[gi + 1] if (gi + 1) in orig_map else (seed_after[0] if gi == base_i + len(texts) - 1 and seed_after else "")
        next_curr = (merged[gi + 1]["text"] if (gi + 1) in merged else next_orig) if (gi + 1) in orig_map else next_orig
        if is_neighbor_dup_or_swallow(before_t, cand_t, prev_curr, next_orig) or (
            (prev_orig != prev_curr or next_curr != next_orig)
            and is_neighbor_dup_or_swallow(before_t, cand_t, prev_orig, next_curr)
        ):
            merged[gi] = {"text": before_t, "note": ""}
            accepted[gi] = before_t
            rejected_dup += 1
            rejected_dup_indices.append(gi)
            extra_warnings.append(f"#{gi} 润色输出与邻句重复或吞并邻句，已拒收并保留原稿")
        else:
            accepted[gi] = cand_t

    items = [
        {
            "i": base_i + idx,
            "before": texts[idx],
            "after": merged[base_i + idx]["text"] if (base_i + idx) in merged else texts[idx],
            "note": merged[base_i + idx]["note"] if (base_i + idx) in merged else "",
        }
        for idx in range(len(texts))
    ]
    proposal = proposals.build_proposal(
        kind="polish", src_lang=lang, texts=texts, items=items, model=cfg.model,
        entry="local-batch", chunks=loop_res.completed_batches, source_path=source_path,
        texts_b=texts_b, cue_span=cue_span,
    )
    check = proposals.validate_proposal(proposal, texts, texts_b, span=cue_span)
    if not check.ok:
        raise client.AiError("本地短批润色未通过提案校验：" + "；".join(check.errors[:3]))

    changed_indices = [it["i"] for it in items if it["before"] != it["after"]]
    stats = {
        "context_length": loop_res.context_length,
        "reloaded": loop_res.reloaded,
        "estimated_max_tokens": max_est,
        "incremental": incremental,
        "cancelled": loop_res.cancelled,
        "completed_batches": loop_res.completed_batches,
        "batch_count": loop_res.batch_count,
        "batch_size": clamp_batch_size(batch_size),
        "split_recoveries": loop_res.split_recoveries,
        "failed_indices": loop_res.failed_indices,
        "total_items": sum(b["count"] for b in loop_res.batch_stats) if incremental else len(texts),
        "scope_items": len(texts),
        "changed": len(changed_indices),
        "changed_indices": changed_indices,
        "rejected_neighbor_dup": rejected_dup,
        "rejected_neighbor_dup_indices": rejected_dup_indices,
        "batch_stats": loop_res.batch_stats,
    }
    return proposal, [*check.warnings, *extra_warnings], stats


def run_local_translate(
    texts: list[str],
    cfg: client.AiConfig,
    *,
    dst_lang: str,
    src_lang: str = "ja",
    batch_size: int = DEFAULT_BATCH_SIZE,
    context: int | None = None,
    cue_span: tuple[int, int] | None = None,
    target_indices: list[int] | None = None,
    existing_translations: list[str] | None = None,
    prior_pairs: list[dict[str, str]] | None = None,
    glossary: list[dict] | None = None,
    source_path: str = "",
    style_profile: str = "",
    ensure_context: bool = True,
    cancel=None,
    allow_partial: bool = False,
    on_exchange: Callable[[dict[str, Any]], None] | None = None,
    on_progress: Callable[[int, int, str], None] | None = None,
    on_metrics: Callable[[dict[str, Any]], None] | None = None,
) -> tuple[dict[str, Any], list[str], dict[str, Any]]:
    """本地短批翻译：紧凑单行输出 + 支持增量 ``target_indices`` + 可中断保留已完成批次。"""
    if not texts:
        raise client.AiError("没有可翻译的字幕")
    if not (dst_lang or "").strip():
        raise client.AiError("必须指定目标语种")
    base_i = int(cue_span[0]) if cue_span is not None else 1
    orig_map = {base_i + idx: texts[idx] for idx in range(len(texts))}
    existing_map = (
        {base_i + idx: str(existing_translations[idx] or "") for idx in range(len(texts))}
        if existing_translations and len(existing_translations) == len(texts)
        else {}
    )
    index_batches, incremental = _resolve_index_batches(
        len(texts), base_i, batch_size, set(orig_map.keys()), target_indices
    )
    system = build_batch_system(
        "translate", lang=src_lang, dst_lang=dst_lang, glossary=glossary, style_profile=style_profile
    )
    style_used: set[str] = set()
    seed_pairs = [
        {"src": str(p.get("src") or ""), "dst": str(p.get("dst") or "")}
        for p in (prior_pairs or [])
        if isinstance(p, dict) and str(p.get("src") or "").strip()
    ][-ROLLING_CONTEXT_CUES:]
    merged: dict[int, dict[str, str]] = {}

    def _pairs_before(first_idx: int, cur_rolling: list[dict[str, str]], prev_last: int | None):
        if prev_last is not None and first_idx == prev_last + 1:
            return cur_rolling[-ROLLING_CONTEXT_CUES:]
        if first_idx <= base_i:
            return seed_pairs[-ROLLING_CONTEXT_CUES:]
        return [
            {"src": orig_map.get(gi, ""), "dst": merged[gi]["text"] if gi in merged else existing_map.get(gi, "")}
            for gi in range(max(base_i, first_idx - ROLLING_CONTEXT_CUES), first_idx)
            if orig_map.get(gi, "").strip()
        ][-ROLLING_CONTEXT_CUES:]

    max_est = estimate_tokens(system)
    for idxs in index_batches:
        pos = idxs[0] - base_i
        est_pairs = seed_pairs if pos <= 0 else [
            {"src": t, "dst": existing_map.get(base_i + p, t) or t}
            for p, t in enumerate(texts[max(0, pos - ROLLING_CONTEXT_CUES) : pos], start=max(0, pos - ROLLING_CONTEXT_CUES))
        ]
        max_est = max(max_est, estimate_tokens(system) + estimate_tokens(
            _build_translate_user_for_indices(orig_map, idxs, est_pairs)
        ))
    chosen_ctx, load_info = _calibrate_context(cfg, max_est, context, ensure_context)
    ctx_effective = load_info.get("context_length") or chosen_ctx
    no_think = client.should_no_think(cfg.model)
    prefill = '{"items":[' if (no_think and client.is_loopback_url(cfg.base_url)) else ""
    rolling_pairs, prev_last, last_pairs = list(seed_pairs), None, list(seed_pairs)

    def _build_req(idxs: list[int], _b: int, _t: int) -> tuple[str, str, dict[str, Any]]:
        nonlocal last_pairs
        last_pairs = _pairs_before(idxs[0], rolling_pairs, prev_last)
        user_msg = _build_translate_user_for_indices(orig_map, idxs, last_pairs)
        if style_profile:
            sel = style_store.local_selection([orig_map.get(i, "") for i in idxs], profile=style_profile, context=ctx_effective)
            dyn = style_store.format_local_dynamic_block(sel)
            if dyn:
                user_msg = f"{user_msg}\n\n{dyn}"
                style_used.update(str(r.get("id") or "") for r in sel.get("examples") or [])
        return system, user_msg, {"dst_lang": dst_lang, "incremental": incremental}

    def _fallback(idxs: list[int], last_exc: Exception | None, failed: list[int], warns: list[str]):
        idx = idxs[0]
        log.warning("本地短批翻译单条 #%d 仍失败，留空待 --only-missing 补译：%s", idx, last_exc)
        failed.append(idx)
        warns.append(f"#{idx} 翻译结构解析失败，已保留空位（可 --only-missing 补译）")
        return {idx: {"text": existing_map.get(idx, ""), "note": ""}}

    def _on_ok(idxs: list[int], got: dict[int, dict[str, str]], b_num: int, retries: int, elapsed_ms: int):
        nonlocal rolling_pairs, prev_last
        merged.update(got)
        new_pairs = [{"src": orig_map[i], "dst": got[i]["text"]} for i in idxs if got[i]["text"].strip()]
        rolling_pairs = (last_pairs + new_pairs)[-ROLLING_CONTEXT_CUES:]
        prev_last = idxs[-1]
        filled = sum(1 for i in idxs if got[i]["text"].strip())
        return filled, {
            "batch": b_num, "from": idxs[0], "to": idxs[-1],
            "count": len(idxs), "retries": retries, "elapsed_ms": elapsed_ms,
        }

    loop_res = execute_local_batch_loop(BatchLoopSpec(
        cfg=cfg, system=system, units=[list(idxs) for idxs in index_batches],
        chosen_ctx=chosen_ctx, load_info=load_info,
        unit_size=len, unit_range_label=lambda idxs: f"#{idxs[0]}–#{idxs[-1]}",
        stage_text=lambda b, t, idxs: f"本地短批翻译第 {b}/{t} 批（#{idxs[0]}–#{idxs[-1]}）",
        batch_label=lambda b, t, idxs: f"第 {b}/{t} 批（#{idxs[0]}–#{idxs[-1]}）",
        build_request=_build_req,
        parse_response=lambda data, idxs, b: _collect_batch_items(data, idxs, batch_index=b),
        on_unit_ok=_on_ok, temperature=0.15, assistant_prefill=prefill, no_think=no_think, seed=0,
        strict_hint=_STRICT_BATCH_HINT, max_attempts=2, allow_split=True,
        split_unit=lambda idxs: (idxs[: len(idxs) // 2], idxs[len(idxs) // 2 :]),
        split_log_label="本地短批翻译", retry_log_label="本地短批翻译", fail_error_label="翻译失败",
        fallback_on_error=_fallback, obs_event="ai.translate.batch",
        obs_extra=lambda _sz, filled: {"filled": filled},
        cancel=cancel, allow_partial=allow_partial,
        on_exchange=on_exchange, on_progress=on_progress, on_metrics=on_metrics,
    ))

    items = [
        {
            "i": base_i + idx,
            "before": texts[idx],
            "after": merged[base_i + idx]["text"] if (base_i + idx) in merged else existing_map.get(base_i + idx, ""),
            "note": merged[base_i + idx]["note"] if (base_i + idx) in merged else "",
        }
        for idx in range(len(texts))
    ]
    proposal = proposals.build_proposal(
        kind="translate", src_lang=src_lang, dst_lang=dst_lang, texts=texts, items=items,
        model=cfg.model, entry="local-batch", glossary=glossary_store.normalize_prompt_items(glossary),
        chunks=loop_res.completed_batches, source_path=source_path, cue_span=cue_span,
    )
    check = proposals.validate_proposal(proposal, texts, span=cue_span)
    if not check.ok:
        raise client.AiError("本地短批翻译未通过提案校验：" + "；".join(check.errors[:3]))

    translated_indices = sorted(i for i, row in merged.items() if row["text"].strip())
    stats = {
        "context_length": loop_res.context_length,
        "reloaded": loop_res.reloaded,
        "estimated_max_tokens": max_est,
        "incremental": incremental,
        "cancelled": loop_res.cancelled,
        "completed_batches": loop_res.completed_batches,
        "batch_count": loop_res.batch_count,
        "batch_size": clamp_batch_size(batch_size),
        "split_recoveries": loop_res.split_recoveries,
        "failed_indices": loop_res.failed_indices,
        "total_items": sum(b["count"] for b in loop_res.batch_stats) if incremental else len(texts),
        "scope_items": len(texts),
        "changed": len(translated_indices),
        "changed_indices": translated_indices,
        "batch_stats": loop_res.batch_stats,
    }
    if style_profile and style_used:
        try:
            style_store.bump_used(style_used)
            stats["style_hits"] = len(style_used)
        except OSError as exc:  # pragma: no cover
            log.warning("推进风格样本命中次数失败：%s", exc)
    return proposal, [*check.warnings, *loop_res.extra_warnings], stats


def run_local_anomaly_scan(
    texts: list[str],
    cfg: client.AiConfig,
    *,
    batch_size: int = 15,
    context: int | None = None,
    cue_span: tuple[int, int] | None = None,
    prior_context: list[str] | None = None,
    ensure_context: bool = True,
    cancel=None,
    allow_partial: bool = False,
    on_exchange: Callable[[dict[str, Any]], None] | None = None,
    on_progress: Callable[[int, int, str], None] | None = None,
    on_metrics: Callable[[dict[str, Any]], None] | None = None,
) -> tuple[list[dict[str, Any]], list[str], dict[str, Any]]:
    """本地短批语义异常巡检（敏感模式第 3 层防漏）：仅输出异常条号与分类，零正文。"""
    if not texts:
        raise client.AiError("没有可巡检的字幕")
    base_i = int(cue_span[0]) if cue_span is not None else 1
    batches = plan_batches(len(texts), batch_size, base_index=base_i)
    system = build_batch_system("anomaly_scan")
    seed_before = [t for t in (prior_context or []) if t][-ROLLING_CONTEXT_CUES:]
    max_est = _estimate_max_prompt_tokens(
        system, batches,
        lambda b: _build_anomaly_user(
            texts, b, seed_before if b.start == 0 else texts[max(0, b.start - ROLLING_CONTEXT_CUES) : b.start]
        ),
    )
    chosen_ctx, load_info = _calibrate_context(cfg, max_est, context, ensure_context)
    no_think = client.should_no_think(cfg.model)
    prefill = '{"anomalies":[' if (no_think and client.is_loopback_url(cfg.base_url)) else ""
    anomalies: list[dict[str, Any]] = []
    rolling_before = list(seed_before)

    def _on_ok(batch: BatchSlice, found: list[dict[str, Any]], _bn: int, retries: int, elapsed_ms: int):
        nonlocal rolling_before
        anomalies.extend(found)
        rolling_before = (rolling_before + [texts[o] for o in range(batch.start, batch.end) if texts[o].strip()])[-ROLLING_CONTEXT_CUES:]
        return len(found), {
            "batch": batch.batch_index, "from": batch.first_i, "to": batch.last_i,
            "anomalies": len(found), "retries": retries, "elapsed_ms": elapsed_ms,
        }

    loop_res = execute_local_batch_loop(BatchLoopSpec(
        cfg=cfg, system=system, units=batches, chosen_ctx=chosen_ctx, load_info=load_info,
        unit_size=lambda b: b.end - b.start, unit_range_label=lambda b: f"#{b.first_i}–#{b.last_i}",
        stage_text=lambda _bn, _tn, b: f"本地异常巡检第 {b.batch_index}/{len(batches)} 批（#{b.first_i}–#{b.last_i}）",
        batch_label=lambda _bn, _tn, b: f"第 {b.batch_index}/{len(batches)} 批（#{b.first_i}–#{b.last_i}）",
        build_request=lambda b, _bn, _tn: (system, _build_anomaly_user(texts, b, rolling_before), {}),
        parse_response=lambda data, b, _bn: _parse_anomalies(data, b),
        on_unit_ok=_on_ok, temperature=0.0, assistant_prefill=prefill, no_think=no_think, seed=0,
        strict_hint=_STRICT_ANOMALY_HINT, max_attempts=2, allow_split=False,
        retry_log_label="本地异常巡检", fail_error_label="异常巡检失败",
        cancel=cancel, allow_partial=allow_partial,
        on_exchange=on_exchange, on_progress=on_progress, on_metrics=on_metrics,
    ))
    stats = {
        "context_length": loop_res.context_length,
        "reloaded": loop_res.reloaded,
        "estimated_max_tokens": max_est,
        "cancelled": loop_res.cancelled,
        "completed_batches": loop_res.completed_batches,
        "batch_count": len(batches),
        "batch_size": clamp_batch_size(batch_size),
        "total_items": len(texts),
        "changed": len(anomalies),
        "batch_stats": loop_res.batch_stats,
    }
    return anomalies, [], stats


def run_local_arbitrate(
    all_texts: list[str],
    target_indices: list[int],
    cfg: client.AiConfig,
    *,
    lang: str = "ja",
    b_refs: dict[int, str] | None = None,
    hint: str = "",
    context: int | None = None,
    ensure_context: bool = True,
    cancel=None,
    allow_partial: bool = False,
    on_exchange: Callable[[dict[str, Any]], None] | None = None,
    on_progress: Callable[[int, int, str], None] | None = None,
    on_metrics: Callable[[dict[str, Any]], None] | None = None,
) -> tuple[list[dict[str, Any]], list[str], dict[str, Any]]:
    """本地单句/批量归集仲裁：2048 档位优先，逐条复用 ``core/ai_arbitrate.py``。"""
    if not target_indices:
        raise client.AiError("没有需要仲裁的字幕条号")
    total = len(all_texts)
    no_think = client.should_no_think(cfg.model)
    prefill = '{"text": "' if client.is_local_url(cfg.base_url) else ""
    single_hint = hint if len(target_indices) == 1 else ""
    prepared: list[tuple[int, str, str, str, str]] = []
    max_est = 0
    for idx in target_indices:
        if not 1 <= idx <= total:
            raise client.AiError(f"条号 #{idx} 越界（共 {total} 条）")
        pos = idx - 1
        text_a, text_b = all_texts[pos], (b_refs or {}).get(idx, "")
        system, user = ai_arbitrate.build_prompt(
            lang=lang, text_a=text_a, text_b=text_b,
            before=all_texts[max(0, pos - ROLLING_CONTEXT_CUES) : pos],
            after=all_texts[pos + 1 : min(total, pos + 1 + ROLLING_CONTEXT_CUES)],
            hint=single_hint, no_think=no_think,
        )
        max_est = max(max_est, estimate_tokens(system) + estimate_tokens(user))
        prepared.append((idx, text_a, text_b, system, user))
    chosen_ctx, load_info = _calibrate_context(cfg, max_est, context, ensure_context)

    results: list[dict[str, Any]] = []
    guard_warnings: list[str] = []
    working_texts = list(all_texts)
    rejected_hallucinations = 0
    rejected_neighbor_dup = 0

    def _call(item: tuple[int, str, str, str, str], sys_msg: str, user_msg: str, meta: dict[str, Any], _b: int, _t: int):
        idx, text_a, text_b, _, _ = item
        parse_kw = {"lang": lang, "text_a": text_a, "text_b": text_b, "hint": single_hint}
        retries = 0
        try:
            data = client.chat_json(
                cfg, sys_msg, user_msg, cancel=cancel, retries=1, temperature=0.1,
                assistant_prefill=prefill, on_exchange=on_exchange, trace_meta=meta,
            )
            try:
                return ai_arbitrate.parse_result(data, **parse_kw), retries
            except ai_arbitrate.ScriptMismatch:
                retries = 1
                data = client.chat_json(
                    cfg, sys_msg + ai_arbitrate.STRICT_SCRIPT_HINT, user_msg, cancel=cancel,
                    retries=1, temperature=0.1, assistant_prefill=prefill,
                    on_exchange=on_exchange, trace_meta=meta,
                )
                try:
                    return ai_arbitrate.parse_result(data, **parse_kw), retries
                except ai_arbitrate.ScriptMismatch:
                    return {"text": text_a, "note": "模型只回吐了罗马音，保留原稿"}, retries
            except ai_arbitrate.ArbitrationError:
                retries = 1
                data = client.chat_json(
                    cfg, sys_msg, user_msg + ai_arbitrate.STRICT_HINT, cancel=cancel,
                    retries=1, temperature=0.1, assistant_prefill=prefill,
                    on_exchange=on_exchange, trace_meta=meta,
                )
                return ai_arbitrate.parse_result(data, **parse_kw), retries
        except ai_arbitrate.ArbitrationError as exc:
            raise client.AiError(f"第 #{idx} 条仲裁输出不合法：{exc}") from exc

    def _on_ok(item: tuple[int, str, str, str, str], parsed: dict[str, str], pos_in_batch: int, retries: int, elapsed_ms: int):
        nonlocal rejected_hallucinations, rejected_neighbor_dup
        idx, text_a, text_b, _, _ = item
        after_text, note_text, rejected_reason = parsed["text"], parsed["note"], ""
        pos = idx - 1
        if after_text != text_a:
            if is_arbitrate_hallucination(text_a, text_b, after_text):
                after_text, note_text, rejected_reason = text_a, "", "hallucination"
                rejected_hallucinations += 1
                guard_warnings.append(f"#{idx} 仲裁输出偏离 A/B 共同读音，已拒收并保留原稿")
            else:
                prev_orig = all_texts[pos - 1] if pos > 0 else ""
                prev_curr = working_texts[pos - 1] if pos > 0 else ""
                next_orig = all_texts[pos + 1] if pos + 1 < total else ""
                if is_neighbor_dup_or_swallow(text_a, after_text, prev_curr, next_orig) or (
                    prev_orig != prev_curr and is_neighbor_dup_or_swallow(text_a, after_text, prev_orig, next_orig)
                ):
                    after_text, note_text, rejected_reason = text_a, "", "neighbor_dup"
                    rejected_neighbor_dup += 1
                    guard_warnings.append(f"#{idx} 仲裁输出与邻句重复或吞并邻句，已拒收并保留原稿")
        working_texts[pos] = after_text
        changed = after_text != text_a
        row: dict[str, Any] = {"i": idx, "before": text_a, "after": after_text, "changed": changed, "note": note_text}
        if rejected_reason:
            row["rejected_reason"] = rejected_reason
        results.append(row)
        return (1 if changed else 0), {"batch": pos_in_batch, "from": idx, "to": idx, "retries": retries, "elapsed_ms": elapsed_ms}

    loop_res = execute_local_batch_loop(BatchLoopSpec(
        cfg=cfg, system="", units=prepared, chosen_ctx=chosen_ctx, load_info=load_info,
        unit_size=lambda _it: 1, unit_range_label=lambda it: f"#{it[0]}",
        stage_text=lambda b, t, it: f"本地仲裁第 {b}/{t} 条（#{it[0]}）",
        batch_label=lambda b, t, it: f"第 {b}/{t} 条（#{it[0]}）",
        build_request=lambda it, _b, _t: (it[3], it[4], {"dual": bool(it[2])}),
        parse_response=lambda data, _it, _b: data, on_unit_ok=_on_ok,
        custom_call=_call, max_attempts=1, allow_split=False,
        cancel=cancel, allow_partial=allow_partial,
        on_exchange=on_exchange, on_progress=on_progress, on_metrics=on_metrics,
    ))
    changed_indices = [row["i"] for row in results if row["changed"]]
    stats = {
        "context_length": loop_res.context_length, "reloaded": loop_res.reloaded,
        "estimated_max_tokens": max_est, "cancelled": loop_res.cancelled,
        "completed_batches": len(results), "batch_count": len(prepared), "batch_size": 1,
        "total_items": len(results), "changed": len(changed_indices), "changed_indices": changed_indices,
        "rejected_hallucinations": rejected_hallucinations, "rejected_neighbor_dup": rejected_neighbor_dup,
        "batch_stats": loop_res.batch_stats,
    }
    return results, guard_warnings, stats


def run_local_structure(
    scope_cues: list[SubtitleCue],
    cfg: client.AiConfig,
    *,
    lang: str = "ja",
    batch_size: int = DEFAULT_STRUCTURE_BATCH_SIZE,
    context: int | None = None,
    cue_span: tuple[int, int] | None = None,
    prior_context: list[str] | None = None,
    following_context: list[str] | None = None,
    windows: list[tuple[int, int]] | None = None,
    scan_all: bool = False,
    translation_langs: list[str] | None = None,
    ensure_context: bool = True,
    cancel=None,
    allow_partial: bool = False,
    on_exchange: Callable[[dict[str, Any]], None] | None = None,
    on_progress: Callable[[int, int, str], None] | None = None,
    on_metrics: Callable[[dict[str, Any]], None] | None = None,
) -> tuple[dict[str, Any], list[str], dict[str, Any]]:
    """本地模型局部结构整理：仅对可疑窗口调用 4096 档位，只允许安全 merge/delete/replace_text。"""
    cues = list(scope_cues or [])
    if not cues:
        raise client.AiError("没有可整理结构的字幕")
    base_i = int(cue_span[0]) if cue_span is not None else 1
    last_i = base_i + len(cues) - 1
    bsize = max(4, min(30, int(batch_size or DEFAULT_STRUCTURE_BATCH_SIZE)))
    heuristics = structure_heuristics.scan_structure_issues(cues, base_index=base_i, batch_size=bsize, pad=STRUCTURE_CONTEXT_CUES)

    if windows is not None:
        target_windows = [(max(base_i, int(w[0])), min(last_i, int(w[1]))) for w in windows if int(w[0]) <= int(w[1]) and int(w[1]) >= base_i and int(w[0]) <= last_i]
    elif scan_all:
        target_windows = [(pos, min(last_i, pos + bsize - 1)) for pos in range(base_i, last_i + 1, bsize)]
    else:
        target_windows = [(int(w["from"]), int(w["to"])) for w in heuristics.get("windows") or []]

    if not target_windows:
        return (
            {"skipped": True, "reason": "no_structure_issues", "global_ops": [], "op_summaries": [],
             "new_scope_cues": list(cues), "heuristics": heuristics, "input_count": len(cues), "output_count": len(cues)},
            [],
            {"context_length": context or 4096, "reloaded": False, "estimated_max_tokens": 0, "cancelled": False,
             "completed_batches": 0, "batch_count": 0, "batch_size": bsize, "total_items": 0, "scope_items": len(cues),
             "changed": 0, "ops_count": 0, "dropped_unsafe_ops": 0, "skipped_conflicts": 0, "batch_stats": []},
        )

    cues_by_i = {base_i + pos: cue for pos, cue in enumerate(cues)}
    seed_before = [t for t in (prior_context or []) if t][-STRUCTURE_CONTEXT_CUES:]
    seed_after = [t for t in (following_context or []) if t][:STRUCTURE_CONTEXT_CUES]
    suspects = list(heuristics.get("suspect_indices") or [])

    def _win_ctx(wf: int, wt: int) -> tuple[list[str], list[str]]:
        cb = [cues_by_i[gi].text for gi in range(wf - STRUCTURE_CONTEXT_CUES, wf) if gi in cues_by_i]
        ca = [cues_by_i[gi].text for gi in range(wt + 1, wt + 1 + STRUCTURE_CONTEXT_CUES) if gi in cues_by_i]
        return (cb or (list(seed_before) if wf == base_i else [])), (ca or (list(seed_after) if wt == last_i else []))

    system = build_batch_system("structure", lang=lang)
    max_est = max(
        [estimate_tokens(system)] + [
            estimate_tokens(system) + estimate_tokens(_build_structure_user(cues_by_i, wf, wt, *_win_ctx(wf, wt), suspects))
            for wf, wt in target_windows
        ]
    )
    chosen_ctx, load_info = _calibrate_context(cfg, max_est, context, ensure_context, min_auto=4096)
    no_think = client.should_no_think(cfg.model)
    prefill = '{"ops":[' if (no_think and client.is_loopback_url(cfg.base_url)) else ""
    collected_ops: list[dict[str, Any]] = []
    dropped_unsafe = 0

    def _on_ok(win: tuple[int, int], res: tuple[list[dict[str, Any]], int], w_idx: int, retries: int, elapsed_ms: int):
        nonlocal dropped_unsafe
        wf, wt = win
        ops, dropped = res
        collected_ops.extend(ops)
        dropped_unsafe += dropped
        return len(ops), {"batch": w_idx, "from": wf, "to": wt, "count": wt - wf + 1, "ops": len(ops), "dropped": dropped, "retries": retries, "elapsed_ms": elapsed_ms}

    loop_res = execute_local_batch_loop(BatchLoopSpec(
        cfg=cfg, system=system, units=target_windows, chosen_ctx=chosen_ctx, load_info=load_info,
        unit_size=lambda w: w[1] - w[0] + 1, unit_range_label=lambda w: f"#{w[0]}–#{w[1]}",
        stage_text=lambda wi, tw, w: f"本地结构整理第 {wi}/{tw} 窗（#{w[0]}–#{w[1]}）",
        batch_label=lambda wi, tw, w: f"第 {wi}/{tw} 窗（#{w[0]}–#{w[1]}）",
        build_request=lambda w, _wi, _tw: (system, _build_structure_user(cues_by_i, w[0], w[1], *_win_ctx(w[0], w[1]), suspects), {}),
        parse_response=lambda data, w, wi: _parse_local_structure_ops(data, cues_by_i, w[0], w[1], batch_index=wi),
        on_unit_ok=_on_ok, temperature=0.0, assistant_prefill=prefill, no_think=no_think, seed=0,
        strict_hint=_STRICT_STRUCTURE_HINT, max_attempts=2, allow_split=False,
        retry_log_label="本地结构整理", fail_error_label="结构整理失败",
        fallback_on_error=lambda w, _e, _f, warns: (warns.append(f"#{w[0]}–#{w[1]} 结构整理响应不合规，已跳过该窗") or ([], 0)),
        cancel=cancel, allow_partial=allow_partial,
        on_exchange=on_exchange, on_progress=on_progress, on_metrics=on_metrics,
    ))
    extra_warnings = list(loop_res.extra_warnings)
    local_ops = [_shift_structure_op(op, -(base_i - 1)) for op in collected_ops]
    skipped_conflicts = 0
    new_scope_cues, applied_ops_count = list(cues), 0
    accepted_ops: list[dict[str, Any]] = []
    accepted_views: list[dict[str, Any]] = []
    if local_ops:
        preview = ai_structure.preview(cues, local_ops, translation_langs=translation_langs)
        valid_ids = [v["id"] for v in preview.views if not v["conflict"]]
        skipped_conflicts = len(preview.views) - len(valid_ids)
        if skipped_conflicts:
            extra_warnings.append(f"已自动跳过 {skipped_conflicts} 条存在区间/译文冲突的结构操作")
        if valid_ids:
            new_scope_cues, applied_ops_count = ai_structure.apply_selected(cues, local_ops, valid_ids, translation_langs=translation_langs)
            accepted_ops = [collected_ops[i] for i in valid_ids]
            accepted_views = [preview.views[i] for i in valid_ids]

    op_summaries = [
        {
            "id": new_id, "op": g_op["op"],
            "index_label": f"#{g_op['from']}–#{g_op['to']}" if g_op["op"] == "merge" else f"#{g_op['i']}",
            "from_index": g_op.get("from"), "to_index": g_op.get("to"), "i": g_op.get("i"),
            "before": view.get("before", ""), "after": view.get("after", ""),
            "char_count_before": len(str(view.get("before") or "")),
            "char_count_after": len(str(view.get("after") or "")),
            "reason": g_op.get("reason", ""),
        }
        for new_id, (g_op, view) in enumerate(zip(accepted_ops, accepted_views))
    ]
    counts_by_op = {name: 0 for name in SAFE_LOCAL_STRUCTURE_OPS}
    for op in accepted_ops:
        counts_by_op[op["op"]] += 1

    return (
        {"skipped": False, "global_ops": accepted_ops, "op_summaries": op_summaries,
         "new_scope_cues": new_scope_cues, "heuristics": heuristics,
         "input_count": len(cues), "output_count": len(new_scope_cues), "op_counts": counts_by_op},
        extra_warnings,
        {"context_length": loop_res.context_length, "reloaded": loop_res.reloaded,
         "estimated_max_tokens": max_est, "cancelled": loop_res.cancelled,
         "completed_batches": loop_res.completed_batches, "batch_count": len(target_windows),
         "batch_size": bsize, "total_items": sum(wt - wf + 1 for wf, wt in target_windows),
         "scope_items": len(cues), "changed": applied_ops_count, "ops_count": applied_ops_count,
         "op_counts": counts_by_op, "dropped_unsafe_ops": dropped_unsafe,
         "skipped_conflicts": skipped_conflicts, "batch_stats": loop_res.batch_stats},
    )
