"""HTTP 中间件脱敏诊断参数与错误提取器。

统一在 `server/app.py` 的 `_log_requests` 中间件调用，为原本黑盒的路由（propose、
prompts/render、clean-fillers、clean-punct、export/srt、handoff、qa、glossary、rescue、
jobs 等）自动补齐结构化、零明文的 `params` / `metrics` / `error`，避免逐一改写大文件路由。
"""

from __future__ import annotations

import json
from collections.abc import Mapping
from typing import Any

MAX_CAPTURE_BYTES = 2_000_000

_CAPTURE_REQ_PREFIXES = (
    "/api/proposals",
    "/api/ai/prompts/render",
    "/api/cues/clean-fillers",
    "/api/cues/clean-punct",
    "/api/export/srt",
    "/api/handoff",
    "/api/qa",
    "/api/glossary",
    "/api/evidence/rescue",
    "/api/jobs",
    "/api/translate",
)

_CAPTURE_RESP_PREFIXES = (
    "/api/proposals",
    "/api/ai/prompts/render",
    "/api/cues/clean-fillers",
    "/api/cues/clean-punct",
    "/api/export/srt",
    "/api/handoff",
    "/api/qa",
    "/api/glossary",
    "/api/evidence/rescue",
    "/api/evidence/range/metrics",
)

_SAFE_QUERY_KEYS = frozenset(
    {
        "kind",
        "lang",
        "dst_lang",
        "mode",
        "from",
        "to",
        "start",
        "end",
        "step",
        "chapter",
        "scope",
        "status",
        "format",
        "track",
        "tracks",
        "tier",
        "engine",
        "dry_run",
        "apply",
        "all_scopes",
        "min_gap",
        "min_run",
        "max_items",
    }
)

_SAFE_METRIC_KEYS = frozenset(
    {
        "ok",
        "applied",
        "changed",
        "modified",
        "count",
        "added",
        "removed",
        "pending",
        "qa_synced",
        "missing",
        "stale",
        "cue_count",
        "char_count",
        "total",
        "shown",
        "skipped",
        "inserted",
        "updated",
        "adopted",
        "candidate_count",
        "template_id",
        "template_name",
        "source_changed",
        "target_changed",
        "file_count",
        "elapsed",
    }
)


def should_capture_request_body(
    method: str,
    path: str,
    content_type: str,
    content_length: int | None,
) -> bool:
    if method not in {"POST", "PATCH", "PUT"}:
        return False
    if "application/json" not in (content_type or "").lower():
        return False
    if content_length is not None and content_length > MAX_CAPTURE_BYTES:
        return False
    return any(path.startswith(p) for p in _CAPTURE_REQ_PREFIXES)


def should_capture_response_body(path: str, status_code: int, content_type: str) -> bool:
    if "application/json" not in (content_type or "").lower():
        return False
    if status_code >= 400:
        return True
    return any(path.startswith(p) for p in _CAPTURE_RESP_PREFIXES)


def safe_parse_json_object(raw: bytes) -> dict[str, Any] | None:
    if not raw or len(raw) > MAX_CAPTURE_BYTES:
        return None
    try:
        parsed = json.loads(raw.decode("utf-8"))
    except (UnicodeDecodeError, ValueError):
        return None
    return parsed if isinstance(parsed, dict) else None


def _has_rescue_in_attempts(attempts: Any) -> bool:
    if not isinstance(attempts, list):
        return False
    for item in attempts:
        if "rescue" in str(item or "").lower():
            return True
    return False


def extract_diag_params(
    method: str,
    path: str,
    query_params: Mapping[str, str],
    req_json: dict[str, Any] | None,
    existing: dict[str, Any] | None = None,
) -> dict[str, Any] | None:
    """提取纯结构化、零明文的请求参数摘要。"""
    del method
    out: dict[str, Any] = dict(existing) if isinstance(existing, dict) else {}

    for k, v in query_params.items():
        if k in _SAFE_QUERY_KEYS and k not in out and v != "":
            out[k] = v[:64] if isinstance(v, str) else v

    if isinstance(req_json, dict):
        # 通用安全标量字段（严禁收集 text / before / after / reason / prompt 等明文）
        for key in (
            "kind",
            "lang",
            "dst_lang",
            "mode",
            "engine",
            "apply",
            "dry_run",
            "start",
            "end",
            "from",
            "to",
            "chapter",
            "tracks",
            "track",
            "format",
            "tier",
            "pause",
            "keep_absolute",
            "short_clip_fallback",
            "whole_clip",
            "separate_vocals",
            "separate_mode",
            "skip_noisy",
            "adopt",
        ):
            if key in req_json and req_json[key] is not None and key not in out:
                val = req_json[key]
                if isinstance(val, (bool, int, float)):
                    out[key] = val
                elif isinstance(val, str):
                    out[key] = val[:64]

        # 提案结构统计（零正文：只记 range、总条数、实际改动条数）
        proposal = req_json.get("proposal") if isinstance(req_json.get("proposal"), dict) else req_json
        if isinstance(proposal, dict) and path.startswith("/api/proposals"):
            if proposal.get("kind") and "kind" not in out:
                out["kind"] = str(proposal["kind"])[:32]
            if proposal.get("dst_lang") and "dst_lang" not in out:
                out["dst_lang"] = str(proposal["dst_lang"])[:32]
            src = proposal.get("source")
            if isinstance(src, dict):
                rng = src.get("range")
                if isinstance(rng, dict):
                    if rng.get("from") is not None:
                        out["range_from"] = rng.get("from")
                    if rng.get("to") is not None:
                        out["range_to"] = rng.get("to")
                if src.get("count") is not None:
                    out["source_count"] = src.get("count")
            items = proposal.get("items")
            if isinstance(items, list):
                out["item_count"] = len(items)
                changed = sum(
                    1
                    for it in items
                    if isinstance(it, dict)
                    and "before" in it
                    and "after" in it
                    and it.get("before") != it.get("after")
                )
                out["changed_count"] = changed

        # Handoff 尝试记录统计（只记条数与是否含 rescue，不记 reason/文本）
        if path == "/api/handoff":
            attempts = req_json.get("tried_attempts")
            out["tried_count"] = len(attempts) if isinstance(attempts, list) else 0
            out["has_rescue"] = _has_rescue_in_attempts(attempts)
        elif path == "/api/handoff/batch":
            items = req_json.get("items")
            if isinstance(items, list):
                out["item_count"] = len(items)
                out["has_rescue"] = bool(items) and all(
                    _has_rescue_in_attempts(it.get("tried_attempts"))
                    for it in items
                    if isinstance(it, dict)
                )

    return out or None


def extract_diag_metrics_and_error(
    path: str,
    status_code: int,
    resp_json: dict[str, Any] | None,
    existing_metrics: dict[str, Any] | None = None,
    *,
    sensitive: bool = False,
) -> tuple[dict[str, Any] | None, str]:
    """提取脱敏的响应指标与 4xx/5xx 短错误码。"""
    del path
    metrics: dict[str, Any] = dict(existing_metrics) if isinstance(existing_metrics, dict) else {}
    error_text = ""

    if isinstance(resp_json, dict):
        if status_code >= 400:
            code = str(resp_json.get("code") or resp_json.get("error_code") or "").strip()[:48]
            detail = resp_json.get("detail") or resp_json.get("message") or resp_json.get("error") or ""
            if isinstance(detail, dict):
                code = code or str(detail.get("code") or "").strip()[:48]
                detail = detail.get("message") or detail.get("detail") or ""
            detail_str = str(detail or "").strip().replace("\n", " ")[:140]
            if sensitive:
                # 敏感模式下 4xx/5xx 只保留错误码或状态码，绝不带可能含正文的 detail
                error_text = code or f"HTTP_{status_code}"
            elif code and detail_str:
                error_text = f"{code}: {detail_str}"[:160]
            else:
                error_text = (code or detail_str or f"HTTP_{status_code}")[:160]
        else:
            for k in _SAFE_METRIC_KEYS:
                if k in resp_json and resp_json[k] is not None and k not in metrics:
                    v = resp_json[k]
                    if isinstance(v, (bool, int, float)):
                        metrics[k] = v
                    elif isinstance(v, str):
                        metrics[k] = v[:64]
            # 嵌套统计字段（如 clean-punct / clean-fillers / rescue）
            if isinstance(resp_json.get("candidates"), list) and "candidate_count" not in metrics:
                metrics["candidate_count"] = len(resp_json["candidates"])
            if isinstance(resp_json.get("files"), list) and "file_count" not in metrics:
                metrics["file_count"] = len(resp_json["files"])
            if isinstance(resp_json.get("template"), dict):
                tpl = resp_json["template"]
                if tpl.get("id") and "template_id" not in metrics:
                    metrics["template_id"] = str(tpl["id"])[:64]
                if tpl.get("name") and "template_name" not in metrics:
                    metrics["template_name"] = str(tpl["name"])[:64]
    elif status_code >= 400:
        error_text = f"HTTP_{status_code}"

    return (metrics or None), error_text
