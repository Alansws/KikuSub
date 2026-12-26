"""本地短批推理公共循环引擎（Package 1 Step 1.1）。

从 ``core/ai_local_batch.py`` 5 个 runner 抽出的唯一批处理状态机：
- 统一负责上下文校准（``ensure_local_context``，整轮至多一次）；
- 统一负责取消检查与 ``allow_partial`` 收口；
- 统一负责 ``on_progress`` / ``on_metrics`` 节拍；
- 统一负责可配置重试次数（``max_attempts``）与失败二分折半恢复（``split_recoveries``）；
- 各任务（polish / translate / anomaly_scan / arbitrate / structure）仅注入策略回调。
"""

from __future__ import annotations

import logging
import time
from dataclasses import dataclass, field
from typing import Any, Callable, Generic, TypeVar

from . import ai_client as client
from . import obs

log = logging.getLogger(__name__)

TUnit = TypeVar("TUnit")
TParsed = TypeVar("TParsed")


@dataclass
class BatchLoopResult:
    """公共循环执行结束后的统一统计与状态。"""

    context_length: int
    reloaded: bool
    cancelled: bool
    batch_count: int
    completed_batches: int
    split_recoveries: int
    failed_indices: list[int] = field(default_factory=list)
    extra_warnings: list[str] = field(default_factory=list)
    batch_stats: list[dict[str, Any]] = field(default_factory=list)
    done_items: int = 0
    changed_so_far: int = 0


@dataclass
class BatchLoopSpec(Generic[TUnit, TParsed]):
    """单个本地批处理任务的差异配置与策略回调。"""

    cfg: client.AiConfig
    system: str
    units: list[TUnit]
    chosen_ctx: int
    load_info: dict[str, Any]
    unit_size: Callable[[TUnit], int]
    unit_range_label: Callable[[TUnit], str]
    stage_text: Callable[[int, int, TUnit], str]
    batch_label: Callable[[int, int, TUnit], str]
    build_request: Callable[[TUnit, int, int], tuple[str, str, dict[str, Any]]]
    parse_response: Callable[[dict[str, Any], TUnit, int], TParsed]
    on_unit_ok: Callable[[TUnit, TParsed, int, int, int], tuple[int, dict[str, Any]]]
    # chat_json 参数
    temperature: float = 0.1
    assistant_prefill: str = ""
    no_think: bool = True
    seed: int | None = 0
    strict_hint: str = ""
    max_attempts: int = 2
    # 折半恢复与单条降级
    allow_split: bool = False
    split_unit: Callable[[TUnit], tuple[TUnit, TUnit]] | None = None
    split_log_label: str = "本地短批"
    retry_log_label: str = "本地短批"
    fail_error_label: str = "失败"
    fallback_on_error: Callable[[TUnit, Exception | None, list[int], list[str]], TParsed | None] | None = None
    # 可观测与自定义执行（如 arbitrate 的 ScriptMismatch / ArbitrationError 定向重问）
    custom_call: Callable[[TUnit, str, str, dict[str, Any], int, int], tuple[TParsed, int]] | None = None
    obs_event: str = ""
    obs_extra: Callable[[int, int], dict[str, Any]] | None = None
    # 控制流与回调
    cancel: Any = None
    allow_partial: bool = False
    on_exchange: Callable[[dict[str, Any]], None] | None = None
    on_progress: Callable[[int, int, str], None] | None = None
    on_metrics: Callable[[dict[str, Any]], None] | None = None


def execute_local_batch_loop(spec: BatchLoopSpec[TUnit, TParsed]) -> BatchLoopResult:
    """运行统一的本地短批处理循环并返回汇总结果。"""
    pending_queue: list[TUnit] = list(spec.units)
    total_planned = len(pending_queue)
    total_target_items = sum(spec.unit_size(u) for u in pending_queue)
    ctx_effective = int(spec.load_info.get("context_length") or spec.chosen_ctx)

    batch_stats: list[dict[str, Any]] = []
    extra_warnings: list[str] = []
    failed_indices: list[int] = []
    split_recoveries = 0
    cancelled = False
    done_items_so_far = 0
    changed_so_far = 0
    b_num = 0

    while pending_queue:
        if spec.cancel is not None and spec.cancel.is_set():
            if spec.allow_partial and batch_stats:
                cancelled = True
                break
            raise client.AiCancelled()

        unit = pending_queue.pop(0)
        b_num += 1
        total_now = max(total_planned, b_num)
        range_label = spec.unit_range_label(unit)
        stage = spec.stage_text(b_num, total_now, unit)

        if spec.on_progress is not None:
            spec.on_progress(min(b_num - 1, total_planned), total_now, stage)
        if spec.on_metrics is not None:
            spec.on_metrics(
                {
                    "phase": "batch_start",
                    "done_batches": len(batch_stats),
                    "total_batches": total_now,
                    "current_range": range_label,
                    "total_items": total_target_items,
                    "done_items": done_items_so_far,
                    "changed_so_far": changed_so_far,
                    "split_recoveries": split_recoveries,
                    "context_length": ctx_effective,
                    "stage": stage,
                }
            )

        sys_msg, user_msg, trace_extra = spec.build_request(unit, b_num, total_now)
        batch_meta = {
            "batch_label": spec.batch_label(b_num, total_now, unit),
            "context_length": ctx_effective,
            **trace_extra,
        }
        t0 = time.perf_counter()
        last_exc: Exception | None = None
        parsed: TParsed | None = None
        retries_used = 0

        try:
            if spec.custom_call is not None:
                parsed, retries_used = spec.custom_call(
                    unit, sys_msg, user_msg, batch_meta, b_num, total_now
                )
            else:
                for attempt in range(max(1, spec.max_attempts)):
                    try:
                        prompt_user = (
                            user_msg
                            if attempt == 0 or not spec.strict_hint
                            else (user_msg + spec.strict_hint)
                        )
                        data = client.chat_json(
                            spec.cfg,
                            sys_msg,
                            prompt_user,
                            cancel=spec.cancel,
                            retries=1,
                            temperature=spec.temperature,
                            assistant_prefill=spec.assistant_prefill,
                            no_think=spec.no_think,
                            seed=spec.seed,
                            on_exchange=spec.on_exchange,
                            trace_meta=batch_meta,
                        )
                        parsed = spec.parse_response(data, unit, b_num)
                        retries_used = attempt
                        break
                    except client.AiCancelled:
                        raise
                    except client.AiError as exc:
                        if exc.status != 0 or exc.retryable:
                            raise
                        last_exc = exc
                        if spec.max_attempts > 1:
                            log.warning(
                                "%s第 %d/%d 批结构不合规（第 %d 次）：%s",
                                spec.retry_log_label,
                                b_num,
                                total_now,
                                attempt + 1,
                                exc,
                            )
        except client.AiCancelled:
            if spec.allow_partial and batch_stats:
                cancelled = True
                break
            raise

        if parsed is None:
            if spec.allow_split and spec.split_unit is not None and spec.unit_size(unit) > 1:
                left, right = spec.split_unit(unit)
                log.warning(
                    "%s %s 连续格式不合规，自动拆分为 %d+%d 句重试",
                    spec.split_log_label,
                    range_label,
                    spec.unit_size(left),
                    spec.unit_size(right),
                )
                pending_queue.insert(0, right)
                pending_queue.insert(0, left)
                total_planned += 1
                split_recoveries += 1
                b_num -= 1
                if spec.on_metrics is not None:
                    spec.on_metrics(
                        {
                            "phase": "split_recovery",
                            "done_batches": len(batch_stats),
                            "total_batches": max(
                                total_planned, len(batch_stats) + len(pending_queue)
                            ),
                            "current_range": range_label,
                            "total_items": total_target_items,
                            "done_items": done_items_so_far,
                            "changed_so_far": changed_so_far,
                            "split_recoveries": split_recoveries,
                            "context_length": ctx_effective,
                        }
                    )
                continue

            if spec.fallback_on_error is not None and (batch_stats or spec.allow_partial):
                parsed = spec.fallback_on_error(unit, last_exc, failed_indices, extra_warnings)
            if parsed is None:
                raise last_exc or client.AiError(f"第 {b_num} 批{spec.fail_error_label}")

        elapsed_ms = int((time.perf_counter() - t0) * 1000)
        delta_changed, stat_row = spec.on_unit_ok(unit, parsed, b_num, retries_used, elapsed_ms)
        u_size = spec.unit_size(unit)
        done_items_so_far += u_size
        changed_so_far += delta_changed

        if spec.obs_event:
            extra = spec.obs_extra(u_size, delta_changed) if spec.obs_extra else {}
            obs.emit(
                spec.obs_event,
                ok=True,
                duration_ms=elapsed_ms,
                batch=b_num,
                items=u_size,
                **extra,
            )

        batch_stats.append(stat_row)
        if spec.on_metrics is not None:
            spec.on_metrics(
                {
                    "phase": "batch_done",
                    "done_batches": len(batch_stats),
                    "total_batches": max(total_planned, len(batch_stats)),
                    "current_range": range_label,
                    "total_items": total_target_items,
                    "done_items": done_items_so_far,
                    "changed_so_far": changed_so_far,
                    "split_recoveries": split_recoveries,
                    "last_batch_s": round(elapsed_ms / 1000.0, 2),
                    "context_length": ctx_effective,
                }
            )

    return BatchLoopResult(
        context_length=ctx_effective,
        reloaded=bool(spec.load_info.get("reloaded")),
        cancelled=cancelled,
        batch_count=max(total_planned, len(batch_stats)),
        completed_batches=len(batch_stats),
        split_recoveries=split_recoveries,
        failed_indices=failed_indices,
        extra_warnings=extra_warnings,
        batch_stats=batch_stats,
        done_items=done_items_so_far,
        changed_so_far=changed_so_far,
    )
