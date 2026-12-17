"""任务执行器子包（从 `server/jobs.py` 拆出）。

按任务类型拆分，所有执行器均接收 `manager`（`JobManagerBase` 实例）作为首个参数，
保持对测试注入（`_runner` / `_engine_resolver` / `_idle`）与 `STATE_LAYER` 单向依赖的完全兼容。
"""

from .export_runner import run_export
from .misc_runner import (
    proxy_progress,
    run_asset_download,
    run_custom_job,
    run_download,
    run_fetch,
    run_proxy,
)
from .transcribe_runner import (
    _clamp_fresh_to_kept,
    _clip_retry_request_to_gap,
    _range_replaces_cue,
    _range_similarity,
    apply_alt_review,
    apply_cues,
    dry_run_summary,
    first_cue_in_range,
    merge_replace_range,
    rescue_baseline_text,
    resolve_engine,
    run_compare,
    run_dual,
    run_transcribe,
    target_cue_index,
    transcribe_windows_separated,
)
from .translate_runner import run_ai_generation, write_partial_ai_proposal

__all__ = [
    "_clamp_fresh_to_kept",
    "_clip_retry_request_to_gap",
    "_range_replaces_cue",
    "_range_similarity",
    "apply_alt_review",
    "apply_cues",
    "dry_run_summary",
    "first_cue_in_range",
    "merge_replace_range",
    "proxy_progress",
    "rescue_baseline_text",
    "resolve_engine",
    "run_ai_generation",
    "run_asset_download",
    "run_compare",
    "run_custom_job",
    "run_download",
    "run_dual",
    "run_export",
    "run_fetch",
    "run_proxy",
    "run_transcribe",
    "target_cue_index",
    "transcribe_windows_separated",
    "write_partial_ai_proposal",
]
