"""`kikusub` 质检/重识/缺口扫描/探查/对比/诊断包命令族（T6 从 kikusub.py 拆出）。"""

from __future__ import annotations

import base64
import shutil
import tempfile
import urllib.parse
from pathlib import Path

try:
    from tools.kikusub.cli_common import (
        LOW_THRESHOLD_MAX_S,
        WHOLE_CLIP_MAX_S,
        CliError,
        Client,
        _current_engine_key,
        _db,
        _json_out,
        _parse_indices_spec,
        _poll_job,
        _range_with_tc,
        _redact_text_meta,
        _tc,
        media_audio_channels,
        table,
        try_session_audio_channels,
    )
except ImportError:  # pragma: no cover - 直接运行脚本或 PyInstaller 冻结态回退同级导入
    from cli_common import (  # type: ignore[no-redef]
        LOW_THRESHOLD_MAX_S,
        WHOLE_CLIP_MAX_S,
        CliError,
        Client,
        _current_engine_key,
        _db,
        _json_out,
        _parse_indices_spec,
        _poll_job,
        _range_with_tc,
        _redact_text_meta,
        _tc,
        media_audio_channels,
        table,
        try_session_audio_channels,
    )


_QA_SAFE_KEYS = (
    "id",
    "index",
    "kind",
    "group",
    "start",
    "end",
    "dur",
    "gap_start",
    "gap_end",
    "gap_dur",
    "status",
    "resolution",
    "rule",
    "reason",
    "score",
    "vad_mean",
    "vad_max",
    "raw_dbfs",
    "vocals_dbfs",
    "ratio",
)


def _redact_qa_item(item: dict) -> dict:
    raw_text = str(item.get("text") or "")
    b_text = str(item.get("b_text") or "")
    orig_text = str(item.get("orig_text") or "")
    safe = {k: item[k] for k in _QA_SAFE_KEYS if k in item}
    safe["char_count"] = len(raw_text)
    if "b_text" in item:
        safe["b_char_count"] = len(b_text)
    if isinstance(safe.get("reason"), str) and safe["reason"]:
        reason = safe["reason"]
        for secret in (raw_text, b_text, orig_text):
            if len(secret) >= 2 and secret in reason:
                reason = reason.replace(secret, "[已脱敏]")
        safe["reason"] = reason
    return safe


def _parse_qa_ids(raw_values: list[str] | None) -> list[str]:
    out: list[str] = []
    for raw in raw_values or []:
        for part in str(raw or "").split(","):
            token = part.strip()
            if token and token not in out:
                out.append(token)
    return out


def cmd_qa(client: Client, args) -> dict:
    action = str(getattr(args, "qa_action", None) or "list").strip().lower()
    chapter_arg = str(getattr(args, "chapter", "") or "").strip()
    start_arg = getattr(args, "start", None)
    end_arg = getattr(args, "end", None)
    all_scopes = bool(getattr(args, "all_scopes", False))

    if action == "garble":
        dismiss_spec = str(getattr(args, "dismiss", "") or "").strip()
        reset_dismiss = bool(getattr(args, "reset_dismiss", False))
        if dismiss_spec or reset_dismiss:
            indices = _parse_indices_spec(dismiss_spec) if dismiss_spec else []
            d_res = client.post(
                "/api/qa/garble/dismiss",
                {"cue_indices": indices, "reset": reset_dismiss},
            )
        else:
            d_res = None
        gparams: dict[str, str] = {}
        if chapter_arg:
            gparams["chapter"] = chapter_arg
        if start_arg is not None:
            gparams["start"] = f"{float(start_arg):.3f}"
        if end_arg is not None:
            gparams["end"] = f"{float(end_arg):.3f}"
        if all_scopes:
            gparams["all_scopes"] = "1"
        g_url = f"/api/qa/garble?{urllib.parse.urlencode(gparams)}" if gparams else "/api/qa/garble"
        payload = client.get(g_url)
        if d_res is not None:
            payload = {**payload, "dismissed_count": d_res.get("dismissed_count", 0)}
        if args.json:
            _json_out(payload)
            return payload
        cnt = payload.get("counts") or {}
        print(
            f"乱码哨兵  error {cnt.get('error', 0)} · warn {cnt.get('warn', 0)} · "
            f"豁免 {cnt.get('exempted', 0)}"
            + ("  ·  [敏感脱敏]" if payload.get("redacted") else "")
        )
        rows = [
            [
                str(it.get("cue_index") or "—"),
                _tc(float(it.get("start") or 0)),
                str(it.get("severity") or ""),
                str(it.get("kind") or ""),
                "[已脱敏]" if payload.get("redacted") else str(it.get("text") or "")[:36],
            ]
            for it in (list(payload.get("errors") or []) + list(payload.get("warnings") or []))
        ]
        if rows:
            print(table(["#", "时间", "级别", "规则", "文本"], rows, max_widths=[6, 8, 8, 26, 38]))
        else:
            print("未检出乱码或极端双轨分歧")
        return payload

    if action == "final":
        sensitive = client.is_sensitive()
        source_only = bool(getattr(args, "source_only", False))
        target_lang = str(getattr(args, "lang", None) or "zh-Hans").strip() or "zh-Hans"
        fparams: dict[str, str] = {}
        if chapter_arg:
            fparams["chapter"] = chapter_arg
        if start_arg is not None:
            fparams["start"] = f"{float(start_arg):.3f}"
        if end_arg is not None:
            fparams["end"] = f"{float(end_arg):.3f}"
        if all_scopes:
            fparams["all_scopes"] = "1"
        fqs = f"?{urllib.parse.urlencode(fparams)}" if fparams else ""

        qa_res = client.get(f"/api/qa{fqs}")
        pending_missed = [
            it
            for it in (qa_res.get("items") or [])
            if isinstance(it, dict)
            and it.get("kind") == "missed"
            and (it.get("status") or "pending") == "pending"
        ]
        missed_cnt = len(pending_missed)

        garble_res = client.get(f"/api/qa/garble{fqs}")
        garble_err_cnt = int(((garble_res.get("counts") or {}).get("error")) or 0)
        garble_warn_cnt = int(((garble_res.get("counts") or {}).get("warn")) or 0)

        gl_res = client.get("/api/glossary")
        gl_missing_cnt = int((gl_res.get("missing_target_count")) or 0) if isinstance(gl_res, dict) else 0

        tl_res = client.get(f"/api/qa/timeline{fqs}")
        tl_summary = tl_res.get("summary") if isinstance(tl_res.get("summary"), dict) else {}
        tl_err_cnt = int(tl_summary.get("errors") or 0)

        scope_obj = garble_res.get("scope") or qa_res.get("scope") or tl_res.get("scope")
        tr_check: dict
        if source_only:
            tr_check = {"passed": True, "skipped": True, "lang": target_lang}
        else:
            cues_res = client.get("/api/cues")
            cues_list = list(cues_res.get("cues") or []) if isinstance(cues_res, dict) else []
            total_cues = len(cues_list)
            if isinstance(scope_obj, dict) and scope_obj.get("cue_from") is not None and scope_obj.get("cue_to") is not None:
                lo = max(0, int(scope_obj["cue_from"]) - 1)
                hi = min(total_cues - 1, int(scope_obj["cue_to"]) - 1)
            else:
                lo = 0
                hi = total_cues - 1
            in_scope_total = max(0, hi - lo + 1) if total_cues > 0 else 0

            tr_res = client.get("/api/translations")
            tr_items = list(tr_res.get("items") or []) if isinstance(tr_res, dict) else []
            track = next((t for t in tr_items if isinstance(t, dict) and t.get("lang") == target_lang), None)
            if track is None:
                tr_missing = in_scope_total
                tr_stale = 0
                style_warn_cnt = 0
            else:
                texts = list(track.get("texts") or [])
                stale_raw = list(track.get("stale") or [])
                tr_missing = sum(
                    1
                    for idx in range(lo, hi + 1)
                    if idx >= len(texts) or not str(texts[idx] or "").strip()
                )
                tr_stale = sum(1 for s_idx in stale_raw if isinstance(s_idx, int) and lo <= s_idx <= hi)
                lint_items = [
                    {
                        "i": idx + 1,
                        "before": str((cues_list[idx] or {}).get("text") or ""),
                        "after": str(texts[idx] or ""),
                    }
                    for idx in range(lo, hi + 1)
                    if idx < len(cues_list) and idx < len(texts) and str(texts[idx] or "").strip()
                ]
                style_warn_cnt = 0
                if lint_items:
                    try:
                        lint_res = client.post(
                            "/api/style-memory/lint",
                            {"items": lint_items, "profile": "auto"},
                        )
                        if isinstance(lint_res, dict):
                            style_warn_cnt = int(lint_res.get("warning_count") or 0)
                    except CliError:
                        style_warn_cnt = 0
            tr_passed = (tr_missing == 0 and tr_stale == 0 and style_warn_cnt == 0)
            tr_check = {
                "passed": tr_passed,
                "skipped": False,
                "lang": target_lang,
                "track_exists": track is not None,
                "translation_missing": tr_missing,
                "translation_stale": tr_stale,
                "style_warning_count": style_warn_cnt,
            }

        checks = {
            "high_energy_missed": {
                "passed": missed_cnt == 0,
                "pending_count": missed_cnt,
            },
            "garble": {
                "passed": garble_err_cnt == 0,
                "error_count": garble_err_cnt,
                "warn_count": garble_warn_cnt,
            },
            "glossary": {
                "passed": gl_missing_cnt == 0,
                "missing_target_count": gl_missing_cnt,
            },
            "translation_and_style": tr_check,
            "timeline": {
                "passed": tl_err_cnt == 0,
                "error_count": tl_err_cnt,
            },
        }
        blockers: list[dict] = []
        if missed_cnt > 0:
            blockers.append({
                "check": "high_energy_missed",
                "count": missed_cnt,
                "fix": "kikusub qa list --kind missed --status pending --json（急救后 rescue --adopt 自动消项）",
            })
        if garble_err_cnt > 0:
            blockers.append({
                "check": "garble",
                "count": garble_err_cnt,
                "fix": "kikusub qa garble --json（修正 / rescue / handoff 或 --dismiss 放行）",
            })
        if gl_missing_cnt > 0:
            blockers.append({
                "check": "glossary",
                "count": gl_missing_cnt,
                "fix": "kikusub glossary list --json（补齐空 target）",
            })
        if not source_only and not tr_check["passed"]:
            blockers.append({
                "check": "translation_and_style",
                "translation_missing": tr_check.get("translation_missing", 0),
                "translation_stale": tr_check.get("translation_stale", 0),
                "style_warning_count": tr_check.get("style_warning_count", 0),
                "fix": f"kikusub translate-gap --lang {target_lang} --file <gap.json> --apply",
            })
        if tl_err_cnt > 0:
            blockers.append({
                "check": "timeline",
                "count": tl_err_cnt,
                "fix": "kikusub qa timeline --align --json",
            })

        out_final = {
            "passed": len(blockers) == 0,
            "source_only": source_only,
            "scope": scope_obj,
            "checks": checks,
            "blockers": blockers,
            "sensitive": sensitive,
            "redacted": sensitive,
        }
        if args.json:
            _json_out(out_final)
            return out_final
        rows = [
            ["高能空档 missed", "PASS" if missed_cnt == 0 else f"FAIL ({missed_cnt})"],
            ["乱码哨兵 error", "PASS" if garble_err_cnt == 0 else f"FAIL ({garble_err_cnt})"],
            ["术语表缺译名", "PASS" if gl_missing_cnt == 0 else f"FAIL ({gl_missing_cnt})"],
            [
                "译文与风格",
                "SKIP"
                if source_only
                else (
                    "PASS"
                    if tr_check["passed"]
                    else (
                        f"FAIL (漏{tr_check['translation_missing']} / "
                        f"过期{tr_check['translation_stale']} / "
                        f"风格{tr_check['style_warning_count']})"
                    )
                ),
            ],
            ["时间轴 error", "PASS" if tl_err_cnt == 0 else f"FAIL ({tl_err_cnt})"],
        ]
        print(table(["检查项", "状态"], rows))
        print("总检结论  " + ("ALL GREEN · 可交付" if out_final["passed"] else f"BLOCKED · {len(blockers)} 项未通过"))
        for blk in blockers:
            print(f"修复建议  [{blk['check']}] {blk['fix']}")
        return out_final

    if action == "timeline":
        # 唯一默认 DLsite 官方规范（保留 --preset 入参向后兼容，统一归一为 dlsite）。
        preset = "dlsite"
        if bool(getattr(args, "align", False)):
            body: dict = {
                "preset": preset,
                "label": str(getattr(args, "label", None) or "").strip(),
                "all_scopes": all_scopes,
            }
            if chapter_arg:
                body["chapter"] = chapter_arg
            if start_arg is not None:
                body["start"] = float(start_arg)
            if end_arg is not None:
                body["end"] = float(end_arg)
            payload = client.post("/api/qa/timeline/align", body)
            if args.json:
                _json_out(payload)
                return payload
            rem_total = int((payload.get("summary") or {}).get("total", 0))
            print(
                f"时间轴对齐  修改 {payload.get('changed', 0)} 条  ·  "
                f"消除重叠 {payload.get('fixed_overlaps', 0)} / 贴齐间隙 {payload.get('fixed_gaps', 0)} / "
                f"跳过 {payload.get('skipped', 0)}  ·  剩余问题 {rem_total} 项"
            )
            return payload

        qparams: dict[str, str] = {"preset": preset}
        if chapter_arg:
            qparams["chapter"] = chapter_arg
        if start_arg is not None:
            qparams["start"] = f"{float(start_arg):.3f}"
        if end_arg is not None:
            qparams["end"] = f"{float(end_arg):.3f}"
        if all_scopes:
            qparams["all_scopes"] = "1"
        if getattr(args, "kind", ""):
            qparams["kind"] = str(args.kind).strip()
        if getattr(args, "limit", 0):
            qparams["limit"] = str(int(args.limit))
        payload = client.get(f"/api/qa/timeline?{urllib.parse.urlencode(qparams)}")
        if args.json:
            _json_out(payload)
            return payload
        is_redacted = bool(payload.get("redacted"))
        counts = payload.get("counts") or {}
        non_zero = [
            f"{k} {v}" for k, v in counts.items() if k != "total" and int(v or 0) > 0
        ]
        summary_line = "  ".join(non_zero) if non_zero else "全部通过（0 项）"
        print(
            f"时间轴体检 [{payload.get('preset', preset)}]  {summary_line}"
            + ("  ·  [敏感脱敏]" if is_redacted else "")
        )
        issues = payload.get("issues") or []
        if issues:
            rows = [
                [
                    str(int(it.get("cue_index", 0)) + 1),
                    _tc(float(it.get("start") or 0)),
                    str(it.get("kind") or "—"),
                    str(it.get("severity") or "warn"),
                    "[已脱敏]" if is_redacted else str(it.get("text") or "")[:36],
                    "[已脱敏]" if is_redacted else str(it.get("detail") or "")[:52],
                ]
                for it in issues
            ]
            print(table(["#", "时间", "类型", "级别", "文本", "说明"], rows, max_widths=[6, 8, 12, 6, 38, 54]))
        return payload

    if action in {"adopt", "sync", "mark", "skip"}:
        ids = _parse_qa_ids(getattr(args, "ids", None))
        if action in {"mark", "skip"} and not ids:
            raise CliError(f"kikusub qa {action} 需要通过 --ids 指定至少一个条目标识")
        body: dict = {
            "action": action,
            "ids": ids or None,
            "status": str(getattr(args, "status", None) or "done"),
            "resolution": str(getattr(args, "resolution", None) or ""),
            "clean_only": not bool(getattr(args, "include_weak", False)),
            "skip_noisy": bool(getattr(args, "skip_noisy", False)),
            "label": str(getattr(args, "label", None) or "").strip(),
            "all_scopes": all_scopes,
        }
        if chapter_arg:
            body["chapter"] = chapter_arg
        if start_arg is not None:
            body["start"] = float(start_arg)
        if end_arg is not None:
            body["end"] = float(end_arg)
        payload = client.post("/api/qa/batch", body)
        if args.json:
            _json_out(payload)
            return payload
        print(
            f"{payload.get('message') or '已更新质检队列'}  ·  "
            f"当前字幕 {payload.get('cue_count', 0)} 条  ·  "
            f"剩余待核 {(payload.get('counts') or {}).get('pending', 0)} 项"
        )
        return payload

    sensitive = client.is_sensitive()
    qparams: dict[str, str] = {}
    if chapter_arg:
        qparams["chapter"] = chapter_arg
    if start_arg is not None:
        qparams["start"] = f"{float(start_arg):.3f}"
    if end_arg is not None:
        qparams["end"] = f"{float(end_arg):.3f}"
    if all_scopes:
        qparams["all_scopes"] = "1"
    qa_url = f"/api/qa?{urllib.parse.urlencode(qparams)}" if qparams else "/api/qa"
    payload = client.get(qa_url)
    items = payload.get("items") or []
    statuses = payload.get("statuses") or {}
    status_filter = str(getattr(args, "status", None) or "").strip().lower()
    if args.kind:
        items = [item for item in items if (item.get("kind") or "") == args.kind]
    if status_filter in {"pending", "done", "skipped"}:
        items = [
            item
            for item in items
            if str((statuses.get(str(item.get("id") or "")) or {}).get("status") or item.get("status") or "pending")
            == status_filter
        ]
    if args.limit:
        items = items[: int(args.limit)]
    if sensitive:
        safe_items = []
        for item in items:
            redacted = _redact_qa_item(item)
            st_obj = statuses.get(str(item.get("id") or ""))
            if isinstance(st_obj, dict):
                redacted["status"] = st_obj.get("status") or redacted.get("status") or "pending"
                redacted["resolution"] = st_obj.get("resolution") or redacted.get("resolution") or ""
            safe_items.append(redacted)
        out_payload = {
            "phase": payload.get("phase"),
            "engine": payload.get("engine"),
            "detached": bool(payload.get("detached")),
            "total": len(payload.get("items") or []),
            "counts": payload.get("counts") or {},
            "items": safe_items,
            "mode": "sensitive",
            "redacted": True,
        }
        if payload.get("scope") is not None:
            out_payload["scope"] = payload.get("scope")
        if payload.get("total_all") is not None:
            out_payload["total_all"] = payload.get("total_all")
    else:
        safe_items = items
        out_payload = {**payload, "items": items}
    if args.json:
        _json_out(out_payload)
        return out_payload
    counts: dict[str, int] = {}
    for item in payload.get("items") or []:
        kind = str(item.get("kind") or "其它")
        counts[kind] = counts.get(kind, 0) + 1
    if counts:
        print(
            "队列    "
            + "  ".join(f"{kind} {count}" for kind, count in sorted(counts.items()))
            + ("  ·  [敏感脱敏]" if sensitive else "")
        )
    rows = [
        [
            str(item.get("index") or "—"),
            _tc(float(item.get("start") or 0)),
            str(item.get("kind") or "—"),
            (
                f"[已脱敏 · {item.get('char_count', 0)}字]"
                if sensitive
                else (item.get("text") or "")[:40]
            ),
            (item.get("reason") or "")[:50],
        ]
        for item in safe_items
    ]
    if rows:
        print(table(["#", "时间", "类型", "文本", "原因"], rows, max_widths=[6, 8, 12, 42, 52]))
    else:
        print("队列为空")
    return out_payload


def cmd_retry(client: Client, args) -> dict:
    s0 = float(args.start)
    s1 = float(args.end)
    if s0 < 0:
        raise CliError(f"起始时间不能为负：{s0}")
    if s1 <= s0:
        raise CliError(f"时间窗不合法：--to ({s1}) 必须大于 --from ({s0})")

    session = client.get("/api/session")
    media_id = (session.get("media") or {}).get("id") or session.get("media_id") or ""
    if not media_id:
        raise CliError("当前会话没有绑定媒体")

    engine = (args.engine or "").strip() or _current_engine_key(session)
    apply_write = bool(args.apply)
    reject_noisy = bool(getattr(args, "reject_noisy", False))
    reject_weak = bool(getattr(args, "reject_weak", False))
    drop_noisy = bool(getattr(args, "drop_noisy", False))
    apply_mode = "replace_range" if apply_write else "dry_run"

    params: dict = {}
    if args.vad:
        params[f"{engine}.vad_backend"] = args.vad
    if args.threshold is not None:
        params[f"{engine}.vad_threshold"] = float(args.threshold)

    body: dict = {
        "media_id": media_id,
        "kind": "transcribe",
        "engine": engine,
        "start": s0,
        "end": s1,
        "keep_absolute_timeline": True,
        "apply": apply_mode,
        "short_clip_fallback": bool(args.whole_clip),
        "write_audit": False,
        "persist_files": bool(getattr(args, "save_file", False)) if apply_mode != "dry_run" else False,
        "separate_vocals": bool(args.separate),
        "separate_mode": args.separate or "vad_only",
        "reject_noisy": reject_noisy if apply_write else False,
        "reject_weak": reject_weak if apply_write else False,
        "drop_noisy_cues": drop_noisy,
        "params": params,
    }
    if apply_mode == "replace_range":
        body["checkpoint_label"] = (
            str(args.label or "").strip()[:120]
            or f"CLI 局部重识 {_tc(s0)}–{_tc(s1)} ({engine})"
        )
    job = client.post("/api/jobs", body, actor_label=f"区间重识 {_tc(s0)}–{_tc(s1)}")
    job_id = str(job.get("id") or "")
    if not job_id:
        raise CliError("服务端没有返回任务 id")
    state = _poll_job(
        client,
        job_id,
        timeout=float(args.timeout),
        quiet=bool(args.json),
        action_name="区间重识",
    )

    result = state.get("result") or {}
    rejected_reason: str | None = (
        str(result["rejected_reason"]) if result.get("rejected_reason") else None
    )
    if rejected_reason or (apply_write and bool(result.get("dry_run"))):
        apply_write = False
        apply_mode = "dry_run"
    raw_cues = list(result.get("cues") or [])
    sensitive = client.is_sensitive()
    char_count = (
        int(result["char_count"])
        if result.get("char_count") is not None
        else sum(len(str(c.get("text") or "")) for c in raw_cues)
    )
    quality = dict(result["quality"]) if isinstance(result.get("quality"), dict) else None
    if quality is not None and "flag" not in quality and quality.get("quality_flag"):
        # 同时保留 quality_flag 与 flag 别名，避免外部脚本猜错字段名
        quality["flag"] = quality["quality_flag"]
    seg_stats = result.get("segment_stats") or {}
    fallback_hit = bool(
        result.get("short_clip_fallback") or seg_stats.get("short_clip_fallback")
    )

    if sensitive:
        out_cues = [
            {
                "start": c.get("start"),
                "end": c.get("end"),
                "start_tc": _tc(c.get("start") or 0.0),
                "end_tc": _tc(c.get("end") or 0.0),
                "char_count": _redact_text_meta(c.get("text")),
            }
            for c in raw_cues
        ]
    else:
        out_cues = [
            {
                "start": c.get("start"),
                "end": c.get("end"),
                "start_tc": _tc(c.get("start") or 0.0),
                "end_tc": _tc(c.get("end") or 0.0),
                "text": str(c.get("text") or ""),
            }
            for c in raw_cues
        ]

    rng_info = _range_with_tc(s0, s1)
    dur_s = s1 - s0
    audio_channels = media_audio_channels(session.get("media"))
    warnings: list[str] = []
    if args.whole_clip and dur_s > LOW_THRESHOLD_MAX_S:
        warnings.append(
            f"--whole-clip 区间 {dur_s:.1f}s 超过 {LOW_THRESHOLD_MAX_S:.0f}s 上限，"
            f"轻声兜底链与整段直识均已被后端跳过；请先 kikusub probe 定位有声小段，再用 ≤{WHOLE_CLIP_MAX_S:.0f}s 切片重试"
        )
    elif args.whole_clip and dur_s > WHOLE_CLIP_MAX_S:
        warnings.append(
            f"--whole-clip 区间 {dur_s:.1f}s 超过 {WHOLE_CLIP_MAX_S:.0f}s 整段直识上限，"
            f"仅尝试低阈值 VAD 而未触发整段直识；如需整段直识请切至 ≤{WHOLE_CLIP_MAX_S:.0f}s"
        )
    qf = (quality or {}).get("quality_flag")
    weak_or_empty = (len(raw_cues) == 0) or (qf in ("weak", "noisy", "empty"))
    suggest_rescue = bool(audio_channels and audio_channels >= 2 and weak_or_empty)
    if suggest_rescue:
        warnings.append(
            f"当前媒体为 {audio_channels} 声道且本次重识为空/偏弱，"
            f"双声道/ASMR 请改用 kikusub rescue --from {s0:.1f} --to {s1:.1f} 拆左右声道+人声分离"
        )

    payload: dict = {
        "applied": apply_write,
        "apply_mode": apply_mode,
        "engine": result.get("engine") or engine,
        "range": rng_info,
        "start_tc": rng_info["start_tc"],
        "end_tc": rng_info["end_tc"],
        "range_tc": rng_info["range_tc"],
        "separate": args.separate or None,
        "whole_clip": bool(args.whole_clip),
        "cue_count": len(raw_cues),
        "char_count": char_count,
        "quality": quality,
        "quality_flag": qf,
        "short_clip_fallback": fallback_hit,
        "clipped_to_gap": bool(result.get("clipped_to_gap", False)),
        "dropped_noisy": int(result.get("dropped_noisy") or 0),
        "similarity": result.get("similarity"),
        "elapsed": result.get("elapsed"),
        "cues": out_cues,
    }
    if audio_channels is not None:
        payload["audio_channels"] = audio_channels
    if suggest_rescue:
        payload["suggest_rescue"] = True
    if warnings:
        payload["warning"] = warnings[0]
        payload["warnings"] = warnings
    if rejected_reason:
        payload["rejected_reason"] = rejected_reason
    if apply_write:
        payload["session_cue_count"] = result.get("cue_count")
        payload["added"] = result.get("added", 0)
        payload["removed"] = result.get("removed", 0)
        payload["qa_synced"] = result.get("qa_synced", 0)
        payload["target_index"] = result.get("target_index")
        payload["checkpoint_label"] = result.get("checkpoint_label") or body.get("checkpoint_label")
    else:
        payload["would_replace"] = result.get("would_replace", 0)
        payload["session_cue_count"] = result.get("session_cue_count")
    if sensitive:
        payload["mode"] = "sensitive"
        payload["redacted"] = True

    if args.json:
        _json_out(payload)
        return payload

    status_tag = (
        f"已拦截未落盘（{rejected_reason}）"
        if rejected_reason
        else ("已写入" if apply_write else "试探未落盘")
    )
    sim_text = "—" if payload["similarity"] is None else f"{float(payload['similarity']):.2f}"
    fb_text = "命中" if fallback_hit else "未触发"
    qf_text = f"  ·  质量 {payload['quality_flag']}" if payload.get("quality_flag") else ""
    print(
        f"区间重识  {_tc(s0)} → {_tc(s1)}  ·  {status_tag}  ·  引擎 {payload['engine']}"
        f"  ·  {len(raw_cues)} 条 / {char_count} 字{qf_text}  ·  相似度 {sim_text}  ·  轻声兜底 {fb_text}"
        + ("  ·  [敏感脱敏]" if sensitive else "")
    )
    if out_cues:
        for item in out_cues:
            if sensitive:
                print(
                    f"  [{float(item['start']):.2f} → {float(item['end']):.2f}] "
                    f"[已脱敏 · {item['char_count']}字]"
                )
            else:
                print(
                    f"  [{float(item['start']):.2f} → {float(item['end']):.2f}] "
                    f"{item['text']}"
                )
    else:
        print("  （未识别出有效语音）")
    for w in warnings:
        print(f"⚠ 提示    {w}")
    if apply_write:
        print(
            f"落盘状态  共 {payload.get('session_cue_count')} 条"
            f"（+{payload.get('added', 0)} / -{payload.get('removed', 0)}）"
            f"  ·  检查点：{payload.get('checkpoint_label') or '—'}（可用 kikusub undo 撤回）"
        )
    return payload


def cmd_scan_gaps(client: Client, args) -> dict:
    params: dict[str, str] = {
        "min_gap": f"{float(args.min_gap):.3f}",
        "min_run": f"{float(args.min_run):.3f}",
        "max_items": str(max(0, int(args.max_items))),
        "use_vocals": "0" if args.no_vocals else "1",
        "per_gap_limit": str(max(0, int(args.per_gap_limit))),
        "sort": str(args.sort or "score"),
    }
    if getattr(args, "start", None) is not None:
        params["start"] = f"{float(args.start):.3f}"
    if getattr(args, "end", None) is not None:
        params["end"] = f"{float(args.end):.3f}"
    chapter_arg = str(getattr(args, "chapter", "") or "").strip()
    if chapter_arg:
        params["chapter"] = chapter_arg
    if bool(getattr(args, "all_scopes", False)):
        params["all_scopes"] = "1"
    query = urllib.parse.urlencode(params)
    payload = client.get(f"/api/evidence/gaps?{query}", timeout=180)
    for item in payload.get("items") or []:
        if isinstance(item, dict):
            if "start" in item and "end" in item:
                item.setdefault("range_tc", f"{_tc(float(item['start']))}–{_tc(float(item['end']))}")
            if "gap_start" in item and "gap_end" in item:
                item.setdefault(
                    "gap_range_tc",
                    f"{_tc(float(item['gap_start']))}–{_tc(float(item['gap_end']))}",
                )
    audio_channels = try_session_audio_channels(client)
    if audio_channels is not None:
        payload["audio_channels"] = audio_channels
    items = payload.get("items") or []
    large_gaps = payload.get("large_gaps") or []
    if audio_channels and audio_channels >= 2 and (items or large_gaps):
        payload["suggest_rescue"] = True
        payload["rescue_hint"] = (
            "双声道媒体查漏请先 probe 定位有声小段，≤12s 再 retry --whole-clip，"
            "或直接用 kikusub rescue 拆左右声道打捞（禁止对 >12s 长空档盲跑 retry --whole-clip）"
        )
    if args.json:
        _json_out(payload)
        return payload
    track_label = "分离人声" if payload.get("track") == "vocals" else "原声"
    print(
        f"空洞扫描  {_tc(payload.get('from', 0))} → {_tc(payload.get('to', 0))}"
        f"  ·  音轨 {track_label}  ·  命中 {len(items)} 处"
    )
    if not items:
        print("未检出未覆盖语音空洞")
    else:
        rows = []
        for idx, item in enumerate(items, start=1):
            rows.append(
                [
                    str(idx),
                    _tc(float(item.get("start") or 0)),
                    _tc(float(item.get("end") or 0)),
                    f"{float(item.get('dur') or 0):.1f}s",
                    f"{_tc(float(item.get('gap_start') or 0))}–{_tc(float(item.get('gap_end') or 0))}",
                    _db(item.get("raw_dbfs")),
                    _db(item.get("vocals_dbfs")),
                    f"{float(item.get('vad_mean') or 0):.2f}",
                    f"{float(item.get('score') or 0):.2f}",
                ]
            )
        print(
            table(
                ["#", "开始", "结束", "时长", "所属间隙", "raw dBFS", "vocals dBFS", "VAD", "分数"],
                rows,
                max_widths=[4, 8, 8, 6, 15, 9, 11, 6, 6],
            )
        )
    if large_gaps:
        print(f"\n长字幕空档（≥15s，共 {len(large_gaps)} 处）：")
        for g in large_gaps[:10]:
            print(
                f"  {g.get('range_tc')}  {g.get('dur')}s  raw={_db(g.get('raw_dbfs'))}  "
                f"only_b={g.get('only_b_count', 0)}条/{g.get('only_b_chars', 0)}字"
            )
    b_clusters = payload.get("only_b_clusters") or []
    if b_clusters:
        print(f"\n第二轨独有台词簇（共 {len(b_clusters)} 处）：")
        for cl in b_clusters[:10]:
            print(
                f"  {cl.get('range_tc')}  {cl.get('dur')}s  "
                f"b={cl.get('b_cue_count', 0)}条/{cl.get('b_char_count', 0)}字"
            )
    if payload.get("rescue_hint"):
        print(f"\n⚠ 提示    {payload['rescue_hint']}")
    if payload.get("recommended_next"):
        print(f"\n建议下一步  {payload['recommended_next']}")
    return payload


def cmd_probe(client: Client, args) -> dict:
    s0 = float(args.start)
    s1 = float(args.end)
    if s1 <= s0:
        raise CliError(f"时间窗不合法：--to ({s1}) 必须大于 --from ({s0})")

    want_grid = bool(args.grid)
    frame_count = int(args.frames or 0)
    if want_grid and frame_count <= 0:
        frame_count = 4

    warnings: list[str] = []
    if frame_count > 0 or want_grid:
        audio_exts = {".wav", ".mp3", ".flac", ".m4a", ".aac", ".ogg", ".opus", ".wma"}
        try:
            sess = client.get("/api/session", timeout=15)
            media = sess.get("media") if isinstance(sess, dict) else {}
            media_path = str((media or {}).get("path") or (media or {}).get("name") or "")
            if Path(media_path).suffix.lower() in audio_exts:
                frame_count = 0
                want_grid = False
                warnings.append("当前媒体为纯音频，已自动跳过抽帧（--frames/--grid）")
        except CliError:
            pass

    sensitive = client.is_sensitive()
    if sensitive and (frame_count > 0 or want_grid):
        raise CliError(
            "敏感隔离模式（sensitive）下禁止导出供外部读取的画面帧，"
            f"请改用：kikusub local-llm vision --from {s0:.2f} --to {s1:.2f}"
        )

    metrics_query = urllib.parse.urlencode(
        {
            "from": f"{s0:.3f}",
            "to": f"{s1:.3f}",
            "step": f"{float(args.step):.3f}",
        }
    )
    metrics = client.get(f"/api/evidence/range/metrics?{metrics_query}", timeout=120)

    if sensitive:
        safe_cues = [
            {
                "i": c.get("i"),
                "start": c.get("start"),
                "end": c.get("end"),
                "start_tc": _tc(c.get("start") or 0.0),
                "end_tc": _tc(c.get("end") or 0.0),
                "char_count": _redact_text_meta(c.get("text")),
            }
            for c in (metrics.get("cues") or [])
        ]
        metrics = {
            **metrics,
            "mode": "sensitive",
            "redacted": True,
            "cues": safe_cues,
        }
    else:
        metrics = {
            **metrics,
            "cues": [
                {
                    **c,
                    "start_tc": _tc(c.get("start") or 0.0),
                    "end_tc": _tc(c.get("end") or 0.0),
                }
                for c in (metrics.get("cues") or [])
            ],
        }

    exports: dict = {}
    need_files = (frame_count > 0) or bool(args.audio)
    if need_files:
        if args.out:
            folder = Path(args.out).expanduser()
        else:
            folder = Path(tempfile.gettempdir()) / f"kikusub-probe-{s0:.2f}-{s1:.2f}"
        folder.mkdir(parents=True, exist_ok=True)
        exports["out_dir"] = str(folder)

        if frame_count > 0:
            f_query = urllib.parse.urlencode(
                {
                    "from": f"{s0:.3f}",
                    "to": f"{s1:.3f}",
                    "count": str(frame_count),
                    "grid": "1" if want_grid else "0",
                    "max_width": str(int(args.max_width)),
                }
            )
            if want_grid:
                raw_jpg, headers = client.get_raw(
                    f"/api/evidence/range/frames?{f_query}", timeout=120
                )
                grid_path = folder / "grid.jpg"
                grid_path.write_bytes(raw_jpg)
                exports["grid"] = str(grid_path)
                if headers.get("x-kikusub-grid"):
                    exports["grid_layout"] = headers["x-kikusub-grid"]
                if headers.get("x-kikusub-timestamps"):
                    exports["frame_timestamps"] = [
                        float(x) for x in headers["x-kikusub-timestamps"].split(",") if x
                    ]
            else:
                res = client.get(f"/api/evidence/range/frames?{f_query}", timeout=120)
                saved = []
                for frame in res.get("frames") or []:
                    idx = int(frame.get("i") or len(saved) + 1)
                    out_file = folder / f"frame-{idx:02d}.jpg"
                    out_file.write_bytes(base64.b64decode(frame.get("jpeg_base64") or ""))
                    saved.append({"i": idx, "at": frame.get("at"), "path": str(out_file)})
                exports["frames"] = saved

        if args.audio:
            a_query = urllib.parse.urlencode(
                {"from": f"{s0:.3f}", "to": f"{s1:.3f}", "track": "original"}
            )
            wav_bytes = client.get(f"/api/evidence/range/audio?{a_query}", raw=True, timeout=90)
            audio_path = folder / "audio-original.wav"
            audio_path.write_bytes(wav_bytes)
            exports["audio"] = str(audio_path)
            if metrics.get("vocals_cached"):
                try:
                    v_query = urllib.parse.urlencode(
                        {"from": f"{s0:.3f}", "to": f"{s1:.3f}", "track": "vocals"}
                    )
                    voc_bytes = client.get(
                        f"/api/evidence/range/audio?{v_query}", raw=True, timeout=90
                    )
                    voc_path = folder / "audio-vocals.wav"
                    voc_path.write_bytes(voc_bytes)
                    exports["vocals"] = str(voc_path)
                except CliError as exc:
                    exports["vocals_error"] = str(exc)

    probe_rng = _range_with_tc(
        float(metrics.get("from", s0)),
        float(metrics.get("to", s1)),
    )
    payload = {
        **metrics,
        "from_tc": probe_rng["start_tc"],
        "to_tc": probe_rng["end_tc"],
        "range_tc": probe_rng["range_tc"],
        "exports": exports,
    }
    if warnings:
        payload["warnings"] = warnings
    if args.json:
        _json_out(payload)
        return payload

    print(
        f"区间探查  {_tc(payload.get('from', s0))} → {_tc(payload.get('to', s1))}"
        f"  ·  raw {_db(payload.get('raw_dbfs'))} dBFS"
        f"  ·  vocals {_db(payload.get('vocals_dbfs'))} dBFS"
        + ("  ·  [敏感脱敏]" if sensitive else "")
    )
    peaks = payload.get("peaks") or {}
    print(
        f"波形摘要  max={peaks.get('max', 0)}  mean={peaks.get('mean', 0)}"
        f"  bins={peaks.get('bins', 0)}  ·  重叠字幕 {payload.get('cue_indices') or []}"
    )
    bins = payload.get("bins") or []
    if bins:
        rows = [
            [
                f"{float(b['start']):.2f}–{float(b['end']):.2f}s",
                _db(b.get("raw_dbfs")),
                _db(b.get("vocals_dbfs")),
            ]
            for b in bins
        ]
        print(table(["时段", "raw dBFS", "vocals dBFS"], rows, max_widths=[16, 10, 11]))
    cues_in = payload.get("cues") or []
    if cues_in:
        print("重叠字幕:")
        for c in cues_in:
            if sensitive:
                print(
                    f"  #{c['i']}  {_tc(c['start'])}–{_tc(c['end'])}  "
                    f"[已脱敏 · {c.get('char_count', 0)}字]"
                )
            else:
                print(f"  #{c['i']}  {_tc(c['start'])}–{_tc(c['end'])}  {c.get('text') or ''}")
    if exports:
        if exports.get("grid"):
            print(f"网格图    {exports['grid']}")
        for f in exports.get("frames") or []:
            print(f"抽帧 #{f['i']}   {f['path']}  (@{f['at']}s)")
        if exports.get("audio"):
            print(f"原声音频  {exports['audio']}")
        if exports.get("vocals"):
            print(f"人声音频  {exports['vocals']}")
    return payload


def cmd_diff(client: Client, args) -> dict:
    sensitive = client.is_sensitive()
    params: dict[str, str] = {
        "diff": "1",
        "ignore_punct": "0" if args.strict_punct else "1",
        "scope": str(args.scope or "auto"),
    }
    if getattr(args, "chapter", ""):
        params["chapter"] = str(args.chapter).strip()
    if getattr(args, "from_time", None) is not None:
        params["start"] = f"{float(args.from_time):.3f}"
    if getattr(args, "to_time", None) is not None:
        params["end"] = f"{float(args.to_time):.3f}"
    if bool(getattr(args, "all_scopes", False)):
        params["all_scopes"] = "1"
    query = urllib.parse.urlencode(params)
    data = client.get(f"/api/alt-review?{query}", timeout=60)
    if not data.get("exists"):
        payload = {
            "exists": False,
            "total": 0,
            "items": [],
            **({"mode": "sensitive", "redacted": True} if sensitive else {}),
        }
        if args.json:
            _json_out(payload)
            return payload
        print("当前没有第二版字幕，无法执行双引擎差异比对。")
        return payload

    raw_rows = list(data.get("rows") or [])
    from_idx = max(1, int(args.start or 1))
    to_idx = int(args.end or 0)
    has_index_filter = from_idx > 1 or to_idx > 0
    if has_index_filter:
        upper = to_idx if to_idx > 0 else 10**9
        matched_times = [
            (float(r.get("start") or 0.0), float(r.get("end") or 0.0))
            for r in raw_rows
            if any(from_idx <= int(i) + 1 <= upper for i in (r.get("a_indices") or []))
        ]
        t_lo = min((t[0] for t in matched_times), default=None)
        t_hi = max((t[1] for t in matched_times), default=None)
        scoped: list[dict] = []
        for r in raw_rows:
            a_idxs = [int(i) + 1 for i in (r.get("a_indices") or [])]
            if a_idxs:
                if any(from_idx <= i <= upper for i in a_idxs):
                    scoped.append(r)
            elif t_lo is not None and t_hi is not None:
                st = float(r.get("start") or 0.0)
                if t_lo - 0.5 <= st <= t_hi + 0.5:
                    scoped.append(r)
        raw_rows = scoped

    allowed_kinds: set[str] | None = None
    if args.only_a or args.only_b:
        allowed_kinds = set()
        if args.only_a:
            allowed_kinds.add("only_a")
        if args.only_b:
            allowed_kinds.add("only_b")

    include_kana_only = bool(getattr(args, "include_kana_only", False))
    filtered: list[dict] = []
    for row in raw_rows:
        kind = str(row.get("kind") or "")
        if allowed_kinds is not None:
            if kind not in allowed_kinds:
                continue
        elif not args.all and kind == "same":
            continue
        if args.low_sim is not None:
            if kind == "same":
                continue
            if row.get("kana_only"):
                if not include_kana_only:
                    continue
            elif float(row.get("ratio") or 0.0) > float(args.low_sim):
                continue
        filtered.append(row)

    filtered.sort(key=lambda r: (float(r.get("ratio") or 0.0), float(r.get("start") or 0.0)))
    total_matched = len(filtered)
    if args.limit and int(args.limit) > 0:
        filtered = filtered[: int(args.limit)]

    items: list[dict] = []
    for row in filtered:
        a_idxs = [int(i) + 1 for i in (row.get("a_indices") or [])]
        b_idxs = [int(i) + 1 for i in (row.get("b_indices") or [])]
        a_text = str(row.get("a_text") or "")
        b_text = str(row.get("b_text") or "")
        item = {
            "kind": row.get("kind"),
            "a_index": a_idxs[0] if a_idxs else None,
            "b_index": b_idxs[0] if b_idxs else None,
            "a_indices": a_idxs,
            "b_indices": b_idxs,
            "start": row.get("start"),
            "end": row.get("end"),
            "ratio": row.get("ratio"),
        }
        if row.get("kana_only"):
            item["kana_only"] = True
        if sensitive:
            item["a_char_count"] = _redact_text_meta(a_text)
            item["b_char_count"] = _redact_text_meta(b_text)
        else:
            item["a_text"] = a_text
            item["b_text"] = b_text
        items.append(item)

    audio_channels = try_session_audio_channels(client)
    has_low_sim = any(float(it.get("ratio") or 0.0) < 0.5 for it in items)
    suggest_rescue = bool(audio_channels and audio_channels >= 2 and has_low_sim)
    payload = {
        "exists": True,
        "engine": data.get("engine") or "",
        "scope": data.get("scope"),
        "stats": data.get("stats"),
        "total": total_matched,
        "shown": len(items),
        "items": items,
        **({"audio_channels": audio_channels} if audio_channels is not None else {}),
        **(
            {
                "suggest_rescue": True,
                "rescue_hint": "双声道媒体遇低相似度/疑似乱码段，交接前请先用 kikusub rescue 拆左右声道核实",
            }
            if suggest_rescue
            else {}
        ),
        **({"mode": "sensitive", "redacted": True} if sensitive else {}),
    }
    if args.json:
        _json_out(payload)
        return payload

    stats = payload.get("stats") or {}
    print(
        f"双引擎差异  B={payload['engine'] or '—'}  ·  匹配 {total_matched} 条"
        f"（diff {stats.get('diff', 0)} / only_a {stats.get('only_a', 0)} / only_b {stats.get('only_b', 0)}）"
        + ("  ·  [敏感脱敏]" if sensitive else "")
    )
    if not items:
        print("没有符合条件的差异条目")
        return payload

    rows_tbl = []
    for item in items:
        a_col = (
            f"[{item['a_char_count']}字]"
            if sensitive
            else (item.get("a_text") or "—")
        )
        b_col = (
            f"[{item['b_char_count']}字]"
            if sensitive
            else (item.get("b_text") or "—")
        )
        rows_tbl.append(
            [
                str(item["a_index"] or "—"),
                _tc(float(item.get("start") or 0)),
                str(item.get("kind") or "—"),
                f"{float(item.get('ratio') or 0):.2f}",
                a_col,
                b_col,
            ]
        )
    print(
        table(
            ["A#", "时间", "类型", "相似度", "主稿 A", "第二版 B"],
            rows_tbl,
            max_widths=[6, 8, 8, 6, 36, 36],
        )
    )
    if payload.get("rescue_hint"):
        print(f"⚠ 提示    {payload['rescue_hint']}")
    return payload


def cmd_diag_bundle(client: Client, args) -> dict:
    """一键诊断包：把日志 / 环境 / 工程结构打成一个 zip 交给 AI 或开发者。

    默认包含日志（片名会出现在里面，但 home 路径与本机用户名已脱敏）；
    `--sensitive` 额外把媒体名替换成 `<media:sha1前8位>`，`--no-logs` 直接不带日志。
    """
    action = getattr(args, "diag_action", "bundle") or "bundle"

    if action == "list":
        payload = client.get("/api/diagnostics/bundle")
        if args.json:
            _json_out(payload)
            return payload
        items = payload.get("bundles") or []
        if not items:
            print(
                f"还没有诊断包  ·  目录 {payload.get('dir')}"
                f"  ·  最多保留 {payload.get('keep')} 份"
            )
            return payload
        print(f"诊断包目录  {payload.get('dir')}  ·  最多保留 {payload.get('keep')} 份")
        for item in items:
            print(f"  {item['name']}  {item['bytes'] / 1048576:.2f} MB")
        return payload

    payload = client.post(
        "/api/diagnostics/bundle",
        {"sensitive": bool(getattr(args, "sensitive", False)), "include_logs": not args.no_logs},
    )
    path = str(payload.get("path") or "")
    out_dir = str(getattr(args, "out", "") or "").strip()
    if out_dir and path:
        target_dir = Path(out_dir).expanduser()
        target_dir.mkdir(parents=True, exist_ok=True)
        target = target_dir / Path(path).name
        try:
            shutil.copy2(path, target)
        except OSError as exc:
            raise CliError(f"复制诊断包到 {target_dir} 失败：{exc}") from exc
        payload["path"] = str(target)
        path = str(target)

    if args.json:
        _json_out(payload)
        return payload

    redactions = payload.get("redactions") or {}
    print(
        f"诊断包  {path}\n"
        f"  {payload.get('bytes', 0) / 1048576:.2f} MB  ·  {payload.get('entries', 0)} 个文件"
        f"  ·  脱敏 paths={redactions.get('paths', 0)} secrets={redactions.get('secrets', 0)}"
        f" values={redactions.get('values', 0)}"
    )
    if payload.get("truncated"):
        print(f"  已裁剪：{', '.join(payload['truncated'])}")
    print("  含 README.txt 与 manifest.json（每个成员的 sha256）；不含字幕正文与密钥。")
    return payload


def cmd_diag(client: Client, args) -> dict:
    if bool(getattr(args, "list_runs", False)):
        limit = max(1, int(getattr(args, "limit", 20) or 20))
        payload = client.get(f"/api/diagnostics/runs?limit={limit}", timeout=15)
        if args.json:
            _json_out(payload)
            return payload
        runs = payload.get("runs") or []
        print(f"Agent 运行诊断场次  共 {payload.get('total_runs', 0)} 场  ·  目录 {payload.get('root')}")
        for r in runs:
            scope_tag = f"  scope={r['scope_label']}" if r.get("scope_label") else ""
            print(
                f"  {r.get('name')}  [{r.get('mode')}]{scope_tag}  events={r.get('event_count', 0)}"
                f"  wall={r.get('wall_s', 0)}s  alerts={r.get('anomaly_count', 0)}"
            )
        return payload

    run_name = str(getattr(args, "run", "latest") or "latest").strip()
    include_events = bool(getattr(args, "events", False))
    day_aggregate = bool(getattr(args, "day", False))
    max_events = max(1, int(getattr(args, "max_events", 120) or 120))
    q_dict: dict[str, str] = {
        "events": "1" if include_events else "0",
        "max_events": str(max_events),
    }
    if day_aggregate:
        q_dict["day"] = "1"
    query = urllib.parse.urlencode(q_dict)
    payload = client.get(f"/api/diagnostics/runs/{urllib.parse.quote(run_name, safe='')}?{query}", timeout=30)
    digest = payload.get("digest") or {}
    if bool(getattr(args, "anomalies", False)):
        out = {
            "run_name": digest.get("run_name"),
            "anomaly_count": digest.get("anomaly_count", 0),
            "anomalies": digest.get("anomalies") or [],
        }
        if args.json:
            _json_out(out)
            return out
        print(f"告警清单 · {out['run_name']}（共 {out['anomaly_count']} 条）")
        for a in out["anomalies"]:
            print(f"  [{str(a.get('severity', 'info')).upper()}] {a.get('code')}: {a.get('detail')}")
        if not out["anomalies"]:
            print("  （无告警）")
        return out

    if args.json:
        out_json = {"digest": digest}
        if include_events:
            out_json["events"] = payload.get("events") or []
        _json_out(out_json)
        return out_json

    print(payload.get("summary_md") or "")
    return payload

