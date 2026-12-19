"""Standard 模式 Agent 诊断反模式规则集（从 core/agent_diag.py 拆出，纯 stdlib）。

与 Sensitive 模式本地 LLM 告警互补，专门捕捉 Standard 模式下常见但此前无告警的坑：
1. `WHOLE_CLIP_OVER_LIMIT`：对 >12s（尤其是 >20s）长区间盲跑 `retry --whole-clip`；
2. `STEREO_HANDOFF_WITHOUT_RESCUE`：双声道媒体未跑 `rescue` 就直接登记 `handoff` 或多次 `retry`；
3. `FILLERS_AFTER_TRANSLATE`：在翻译之后才跑 `clean-fillers` 导致译文批量变 `stale`；
4. `TRANSLATE_WITHOUT_PROMPT_RENDER`：Standard 模式直接提交翻译提案前未调用 `prompts render` 拉取用户选中提示词。
"""

from __future__ import annotations

from typing import Any

WHOLE_CLIP_MAX_S = 12.0
LOW_THRESHOLD_MAX_S = 20.0


def _event_audio_channels(events: list[dict[str, Any]]) -> int:
    for ev in events:
        for key in ("state_before", "state_after", "params"):
            box = ev.get(key)
            if isinstance(box, dict) and box.get("audio_channels"):
                try:
                    ch = int(box["audio_channels"])
                    if ch > 0:
                        return ch
                except (TypeError, ValueError):
                    continue
    return 0


def _is_whole_clip_retry(ev: dict[str, Any]) -> tuple[bool, float]:
    op = str(ev.get("op") or "")
    path = str(ev.get("path") or "")
    params = ev.get("params") if isinstance(ev.get("params"), dict) else {}
    if op not in {"retry", "job.submit"} and path != "/api/jobs":
        return False, 0.0
    if not (params.get("whole_clip") or params.get("short_clip_fallback")):
        return False, 0.0
    try:
        s0 = float(params.get("start"))
        s1 = float(params.get("end"))
    except (TypeError, ValueError):
        return False, 0.0
    return True, max(0.0, s1 - s0)


def _is_rescue_event(ev: dict[str, Any]) -> bool:
    op = str(ev.get("op") or "").lower()
    path = str(ev.get("path") or "").lower()
    return op == "rescue" or "/rescue" in path


def _is_handoff_add_event(ev: dict[str, Any]) -> bool:
    method = str(ev.get("method") or "").upper()
    path = str(ev.get("path") or "")
    op = str(ev.get("op") or "").lower()
    if method != "POST":
        return False
    return path in {"/api/handoff", "/api/handoff/batch"} or op in {"handoff", "handoff.add"}


def _is_translate_apply_event(ev: dict[str, Any]) -> bool:
    op = str(ev.get("op") or "").lower()
    path = str(ev.get("path") or "").lower()
    params = ev.get("params") if isinstance(ev.get("params"), dict) else {}
    if op == "local_batch.translate":
        return True
    if str(ev.get("method") or "").upper() != "POST":
        return False
    if "/proposals/translate" in path or "/translate-gap" in path:
        return True
    if op == "propose" and str(params.get("kind") or "").lower() == "translate":
        return True
    return False


def _is_fillers_apply_event(ev: dict[str, Any]) -> bool:
    op = str(ev.get("op") or "").lower()
    path = str(ev.get("path") or "").lower()
    params = ev.get("params") if isinstance(ev.get("params"), dict) else {}
    metrics = ev.get("metrics") if isinstance(ev.get("metrics"), dict) else {}
    if str(ev.get("method") or "").upper() != "POST":
        return False
    if op != "clean-fillers" and "/clean-fillers" not in path:
        return False
    if params.get("dry_run") is True or params.get("apply") is False:
        return False
    if metrics.get("applied") is False:
        return False
    return True


def _is_prompt_render_event(ev: dict[str, Any]) -> bool:
    op = str(ev.get("op") or "").lower()
    path = str(ev.get("path") or "").lower()
    return op in {"prompts", "prompts.render"} or "/prompts/render" in path


def detect_standard_anomalies(
    events: list[dict[str, Any]],
    trace_stats: dict[str, Any] | None = None,
) -> list[dict[str, Any]]:
    """检出 Standard 模式（及通用双声道）工作流反模式。"""
    del trace_stats
    alerts: list[dict[str, Any]] = []
    if not events:
        return alerts

    # 9. 对 >12s / >20s 长区间盲跑 retry --whole-clip
    over_20: list[float] = []
    over_12: list[float] = []
    seen_job_ids: set[str] = set()
    for ev in events:
        ok_wc, dur = _is_whole_clip_retry(ev)
        if not ok_wc or dur <= WHOLE_CLIP_MAX_S:
            continue
        params = ev.get("params") if isinstance(ev.get("params"), dict) else {}
        jid = str(params.get("job_id") or "")
        if jid:
            if jid in seen_job_ids:
                continue
            seen_job_ids.add(jid)
        if dur > LOW_THRESHOLD_MAX_S:
            over_20.append(round(dur, 1))
        else:
            over_12.append(round(dur, 1))
    if over_20 or over_12:
        total_over = len(over_20) + len(over_12)
        max_dur = max(over_20 + over_12)
        alerts.append(
            {
                "code": "WHOLE_CLIP_OVER_LIMIT",
                "severity": "high" if over_20 else "medium",
                "count": total_over,
                "over_20s_count": len(over_20),
                "max_duration_s": max_dur,
                "detail": (
                    f"有 {total_over} 次 retry --whole-clip 区间超过 12s 上限（最长 {max_dur:.1f}s，"
                    f"其中 >20s 完全跳过兜底链 {len(over_20)} 次）；长空档须先 probe 定位再对 ≤12s 切片重听"
                ),
            }
        )

    # 10. 双声道媒体未跑 rescue 就交接人耳（或多次 retry 仍 0 次 rescue）
    channels = _event_audio_channels(events)
    rescue_count = sum(1 for ev in events if _is_rescue_event(ev))
    handoff_adds = [ev for ev in events if _is_handoff_add_event(ev)]
    if channels >= 2 and handoff_adds and rescue_count == 0:
        unrescued = [
            ev
            for ev in handoff_adds
            if not (isinstance(ev.get("params"), dict) and ev["params"].get("has_rescue"))
        ]
        if unrescued:
            alerts.append(
                {
                    "code": "STEREO_HANDOFF_WITHOUT_RESCUE",
                    "severity": "high",
                    "audio_channels": channels,
                    "handoff_count": len(unrescued),
                    "rescue_count": 0,
                    "detail": (
                        f"双声道媒体（{channels}ch）在 0 次 kikusub rescue 拆声道的情况下直接登记了 "
                        f"{len(unrescued)} 次人耳交接；双耳/ASMR 交接前必须先跑 rescue 核实 L/R 单声道"
                    ),
                }
            )
    elif channels >= 2 and rescue_count == 0:
        retry_posts = [
            ev
            for ev in events
            if str(ev.get("op") or "") == "retry" and str(ev.get("method") or "").upper() in {"POST", "JOB"}
        ]
        if len(retry_posts) >= 3:
            alerts.append(
                {
                    "code": "STEREO_RETRY_WITHOUT_RESCUE",
                    "severity": "medium",
                    "audio_channels": channels,
                    "retry_count": len(retry_posts),
                    "rescue_count": 0,
                    "detail": (
                        f"双声道媒体（{channels}ch）执行了 {len(retry_posts)} 次混合声道 retry 但 0 次 rescue；"
                        "建议改用 kikusub rescue 拆 L/R 声道"
                    ),
                }
            )

    # 11. 翻译之后才跑 clean-fillers（导致译文批量变 stale）
    first_translate_idx: int | None = None
    late_fillers = 0
    for idx, ev in enumerate(events):
        if _is_translate_apply_event(ev) and first_translate_idx is None:
            first_translate_idx = idx
        elif _is_fillers_apply_event(ev) and first_translate_idx is not None:
            late_fillers += 1
    if late_fillers > 0:
        alerts.append(
            {
                "code": "FILLERS_AFTER_TRANSLATE",
                "severity": "medium",
                "count": late_fillers,
                "detail": (
                    f"在翻译之后执行了 {late_fillers} 次 clean-fillers --apply，会导致已译条目变 stale；"
                    "应把 clean-fillers 放在润色后、翻译前"
                ),
            }
        )

    # 12. Standard 模式提交翻译提案前从未调用 prompts render
    saw_prompt_render = False
    unanchored_translate = 0
    for ev in events:
        if _is_prompt_render_event(ev):
            saw_prompt_render = True
            continue
        if _is_translate_apply_event(ev) and str(ev.get("op") or "") != "local_batch.translate":
            mode = str((ev.get("state_before") or {}).get("mode") or "standard")
            if mode != "sensitive" and not saw_prompt_render:
                unanchored_translate += 1
    if unanchored_translate > 0:
        alerts.append(
            {
                "code": "TRANSLATE_WITHOUT_PROMPT_RENDER",
                "severity": "medium",
                "count": unanchored_translate,
                "detail": (
                    f"Standard 模式有 {unanchored_translate} 次翻译提案在未先调用 prompts render 的情况下提交，"
                    "可能导致未遵循用户软件内选中的翻译提示词与术语表"
                ),
            }
        )

    return alerts
