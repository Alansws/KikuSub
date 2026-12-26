"""`kikusub` 转写/任务查询/成片导出命令族（T6 从 kikusub.py 拆出）。"""

from __future__ import annotations

from pathlib import Path

try:
    from tools.kikusub.cli_common import (
        JOB_TIMEOUT,
        CliError,
    Client,
    _fmt_dur,
    _format_job_progress_line,
    _json_out,
    _parse_param_overrides,
    _poll_job,
    _range_with_tc,
    _resolve_cli_chapter_window,
    _resolve_transcribe_engine_and_params,
    _tc,
    )
except ImportError:  # pragma: no cover - 直接运行脚本或 PyInstaller 冻结态回退同级导入
    from cli_common import (  # type: ignore[no-redef]
        JOB_TIMEOUT,
        CliError,
    Client,
    _fmt_dur,
    _format_job_progress_line,
    _json_out,
    _parse_param_overrides,
    _poll_job,
    _range_with_tc,
    _resolve_cli_chapter_window,
    _resolve_transcribe_engine_and_params,
    _tc,
    )


def cmd_transcribe(client: Client, args) -> dict:
    session = client.get("/api/session")
    media_id = (session.get("media") or {}).get("id") or session.get("media_id") or ""
    if not media_id:
        raise CliError("当前会话没有绑定媒体，请先运行 `kikusub open <media_path>`")

    start = float(args.start) if args.start is not None else None
    end = float(args.end) if args.end is not None else None
    chapter_arg = str(getattr(args, "chapter", "") or "").strip()
    if chapter_arg and (start is None and end is None):
        start, end, _ = _resolve_cli_chapter_window(client, chapter_arg)
    if start is not None and start < 0:
        raise CliError(f"起始时间不能为负：{start}")
    if start is not None and end is not None and end <= start:
        raise CliError(f"时间窗不合法：--to ({end}) 必须大于 --from ({start})")

    apply_mode = str(args.apply or "replace").strip()
    if apply_mode == "replace_range" and start is None:
        raise CliError("`--apply replace_range` 需要填写 `--from` 起始时间")

    engine, params = _resolve_transcribe_engine_and_params(
        client,
        str(args.engine or ""),
        str(args.preset or ""),
    )
    overrides = _parse_param_overrides(engine, getattr(args, "param", None))
    if overrides:
        params = {**params, **overrides}
    dual_engine = str(args.dual or "").strip()
    if dual_engine and dual_engine == engine:
        raise CliError(f"主引擎与副引擎不能相同：{engine}")

    kind = "dual" if dual_engine else "transcribe"
    body: dict = {
        "media_id": media_id,
        "kind": kind,
        "engine": engine,
        "output_format": str(args.format or "SRT").upper(),
        "save_beside": bool(getattr(args, "save_beside", False)),
        "keep_absolute_timeline": True,
        "apply": apply_mode,
        "write_audit": True,
        "persist_files": True,
        "separate_vocals": bool(args.separate),
        "separate_mode": args.separate or "vad_only",
        "params": params,
    }
    if apply_mode == "replace_range":
        body["short_clip_fallback"] = False
    if dual_engine:
        body["secondary_engine"] = dual_engine
    if start is not None:
        body["start"] = start
    if end is not None:
        body["end"] = end
    if bool(getattr(args, "alt_review", False)):
        body["alt_review"] = True
    if getattr(args, "label", ""):
        body["checkpoint_label"] = str(args.label).strip()[:120]

    job = client.post(
        "/api/jobs",
        body,
        actor_label=("转写探针（dry-run）" if apply_mode == "dry_run" else "提交转写任务"),
    )
    job_id = str(job.get("id") or "")
    if not job_id:
        raise CliError("服务端没有返回任务 id")

    rng_info = _range_with_tc(start, end) if (start is not None or end is not None) else None
    if bool(getattr(args, "run_async", False)):
        async_payload: dict = {
            "job_id": job_id,
            "status": job.get("status") or "queued",
            "kind": kind,
            "engine": engine,
            "dual": bool(dual_engine),
            "apply": apply_mode,
            "format": body["output_format"],
            "separate": args.separate or None,
            "range": rng_info,
            "start_tc": rng_info["start_tc"] if rng_info else None,
            "end_tc": rng_info["end_tc"] if rng_info else None,
            "range_tc": rng_info["range_tc"] if rng_info else "",
            "next_cmd": f"kikusub job wait {job_id} --json",
        }
        if dual_engine:
            async_payload["secondary_engine"] = dual_engine
        if args.json:
            _json_out(async_payload)
            return async_payload
        print(f"已提交后台任务  {job_id}  ·  {kind} ({engine}{(' + ' + dual_engine) if dual_engine else ''})")
        print(f"等待完成：{async_payload['next_cmd']}")
        return async_payload

    state = _poll_job(
        client,
        job_id,
        timeout=float(args.timeout),
        quiet=bool(getattr(args, "quiet", False)),
        action_name="双引擎转写" if dual_engine else "转写",
    )
    result = state.get("result") or {}
    report = result.get("report") if isinstance(result.get("report"), dict) else {}
    quality = report.get("quality") if isinstance(report.get("quality"), dict) else {}
    raw_cues = result.get("cues") or []
    cue_count = (
        int(result["cue_count"])
        if result.get("cue_count") is not None
        else len(raw_cues)
    )
    sensitive = client.is_sensitive()

    payload: dict = {
        "job_id": job_id,
        "status": state.get("status") or "done",
        "kind": kind,
        "engine": result.get("engine") or engine,
        "dual": bool(dual_engine or result.get("dual")),
        "apply": apply_mode,
        "format": body["output_format"],
        "separate": args.separate or None,
        "preset": str(args.preset or "").strip() or None,
        "range": rng_info,
        "start_tc": rng_info["start_tc"] if rng_info else None,
        "end_tc": rng_info["end_tc"] if rng_info else None,
        "range_tc": rng_info["range_tc"] if rng_info else "",
        "cue_count": cue_count,
        "char_count": result.get("char_count"),
        "pending_qa": result.get("pending_qa", 0),
        "elapsed": result.get("elapsed"),
        "out_path": result.get("out_path") or None,
        "export_dir": result.get("export_dir") or None,
        "quality": quality,
        "summary": result.get("summary") or result.get("status_summary") or "",
        "warnings": list(result.get("warnings") or []),
    }
    if payload["dual"]:
        payload["primary_engine"] = result.get("primary_engine") or engine
        payload["secondary_engine"] = result.get("secondary_engine") or dual_engine
        payload["primary_cues"] = result.get("primary_cues", cue_count)
        payload["secondary_cues"] = result.get("secondary_cues")
        payload["ensemble_count"] = result.get("ensemble_count", 0)
        if result.get("secondary_error"):
            payload["secondary_error"] = result["secondary_error"]
        if result.get("secondary_cancelled"):
            payload["secondary_cancelled"] = True
    if sensitive:
        payload["mode"] = "sensitive"
        payload["redacted"] = True

    if args.json:
        _json_out(payload)
        return payload

    title = (
        f"双引擎转写完成  {payload['primary_engine']} + {payload['secondary_engine']}"
        if payload["dual"]
        else f"转写完成  {payload['engine']}"
    )
    elapsed_str = f" · {float(payload['elapsed']):.1f}s" if payload.get("elapsed") is not None else ""
    print(f"{title}  ·  {cue_count} 条{elapsed_str}" + ("  ·  [敏感脱敏]" if sensitive else ""))
    if payload.get("range"):
        r = payload["range"]
        r_start = _tc(r["start"]) if r["start"] is not None else "00:00"
        r_end = _tc(r["end"]) if r["end"] is not None else "片尾"
        print(f"范围    {r_start} → {r_end}  ·  apply={apply_mode}")
    if payload.get("dual"):
        print(
            f"双引擎  主稿 {payload.get('primary_cues', 0)} 条 · "
            f"第二列 {payload.get('secondary_cues', 0) or 0} 条 · "
            f"补漏建议 {payload.get('ensemble_count', 0)} 条"
        )
        if payload.get("secondary_error"):
            print(f"副引擎  失败：{payload['secondary_error']}")
    if quality:
        q_str = "  ".join(f"{k}={v}" for k, v in quality.items() if v)
        if q_str:
            print(f"质检    {q_str}")
    if payload.get("out_path"):
        print(f"输出    {payload['out_path']}")
    if payload.get("summary"):
        print(f"摘要    {payload['summary']}")
    return payload


def cmd_job(client: Client, args) -> dict:
    """查看、阻塞等待或取消后台重任务（替代多路 sleep 轮询）。"""
    action = str(getattr(args, "job_action", "") or "").strip()
    job_id = str(getattr(args, "job_id", "") or "").strip()

    if action == "list":
        active_res = client.get("/api/jobs", timeout=15)
        ws = client.get("/api/workspace/status", timeout=15)
        active = active_res.get("active") if isinstance(active_res, dict) else None
        raw_slots = active_res.get("slots") if isinstance(active_res, dict) else None
        safe_slots = (
            {
                slot: ({k: v for k, v in rec.items() if k != "result"} if isinstance(rec, dict) else None)
                for slot, rec in raw_slots.items()
            }
            if isinstance(raw_slots, dict)
            else {}
        )
        bg_jobs = [
            {k: v for k, v in rec.items() if k != "result"}
            for rec in (ws.get("background_jobs") or [])
            if isinstance(rec, dict)
        ]
        active_local = ws.get("active_local_batch")
        jobs_list: list[dict] = []
        seen_ids: set[str] = set()
        for slot_name, rec in safe_slots.items():
            if isinstance(rec, dict):
                jid = str(rec.get("id") or "")
                entry = {**rec, "slot": slot_name}
                if jid:
                    seen_ids.add(jid)
                jobs_list.append(entry)
        if isinstance(active, dict):
            safe_active = {k: v for k, v in active.items() if k != "result"}
            jid = str(safe_active.get("id") or "")
            if not jid or jid not in seen_ids:
                if jid:
                    seen_ids.add(jid)
                jobs_list.append(safe_active)
        else:
            safe_active = None
        for rec in bg_jobs:
            jid = str(rec.get("id") or "")
            if jid and jid in seen_ids:
                continue
            if jid:
                seen_ids.add(jid)
            jobs_list.append(rec)
        payload = {
            "jobs": jobs_list,
            "count": len(jobs_list),
            "active_job": safe_active,
            "slots": safe_slots,
            "background_jobs": bg_jobs,
            "active_local_batch": active_local,
        }
        if args.json:
            _json_out(payload)
            return payload
        if not jobs_list and not active_local:
            print("当前没有正在运行的后台任务")
            return payload
        for rec in jobs_list:
            slot_part = f"[{rec['slot']}] " if rec.get("slot") else ""
            proj = rec.get("media_name") or rec.get("project_id") or ""
            proj_part = f"「{proj}」  ·  " if proj else ""
            print(
                f"{slot_part}{proj_part}任务 {rec.get('id', '—')}  ·  {rec.get('kind', '—')}  ·  "
                f"{rec.get('status', '—')}  ·  {_format_job_progress_line(rec)}"
            )
        if isinstance(active_local, dict):
            print(
                f"[local_batch] 任务 {active_local.get('id', '—')}  ·  {active_local.get('kind', '—')}  ·  "
                f"{active_local.get('status', 'running')}  ·  {_format_job_progress_line(active_local)}"
            )
        return payload

    if action == "status":
        if job_id:
            snap = client.get(f"/api/jobs/{job_id}", timeout=15)
            payload = {
                "job": {k: v for k, v in snap.items() if k != "result"},
                "has_result": snap.get("result") is not None,
            }
        else:
            active_res = client.get("/api/jobs", timeout=15)
            ws = client.get("/api/workspace/status", timeout=15)
            active = active_res.get("active") if isinstance(active_res, dict) else None
            raw_slots = active_res.get("slots") if isinstance(active_res, dict) else None
            safe_slots = (
                {
                    slot: ({k: v for k, v in rec.items() if k != "result"} if isinstance(rec, dict) else None)
                    for slot, rec in raw_slots.items()
                }
                if isinstance(raw_slots, dict)
                else {}
            )
            payload = {
                "active_job": {k: v for k, v in active.items() if k != "result"}
                if isinstance(active, dict)
                else None,
                "slots": safe_slots,
                "active_local_batch": ws.get("active_local_batch"),
                "active_scope": ws.get("active_scope"),
            }
        if args.json:
            _json_out(payload)
            return payload
        slot_items = [
            (slot_name, rec)
            for slot_name, rec in (payload.get("slots") or {}).items()
            if isinstance(rec, dict)
        ]
        if len(slot_items) > 1:
            for slot_name, rec in slot_items:
                proj = rec.get("media_name") or rec.get("project_id") or ""
                proj_part = f"「{proj}」  ·  " if proj else ""
                print(
                    f"[{slot_name}] {proj_part}任务 {rec.get('id', '—')}  ·  {rec.get('kind', '—')}  ·  "
                    f"{rec.get('status', '—')}  ·  {_format_job_progress_line(rec)}"
                )
            return payload
        cur = payload.get("job") or payload.get("active_job") or payload.get("active_local_batch")
        if not cur:
            print("当前没有正在运行的后台任务")
            return payload
        print(
            f"任务 {cur.get('id', '—')}  ·  {cur.get('kind', '—')}  ·  {cur.get('status', '—')}  ·  "
            f"{_format_job_progress_line(cur)}"
        )
        return payload

    if action == "wait":
        if not job_id:
            active_res = client.get("/api/jobs", timeout=15)
            active = active_res.get("active")
            if not isinstance(active, dict) or not active.get("id"):
                raise CliError("当前没有正在运行的后台任务；请指定 <job_id>")
            job_id = str(active["id"])
        state = _poll_job(
            client,
            job_id,
            timeout=float(getattr(args, "timeout", JOB_TIMEOUT)),
            quiet=bool(getattr(args, "quiet", False)),
            action_name="后台任务",
            poll_interval=max(0.2, float(getattr(args, "interval", 0.5))),
            return_on_timeout=bool(getattr(args, "soft_timeout", False)),
        )
        sensitive = client.is_sensitive()
        if state.get("timed_out"):
            payload = {
                "job_id": job_id,
                "kind": state.get("kind"),
                "status": state.get("status") or "running",
                "timed_out": True,
                "percent": state.get("percent", 0),
                "stage": state.get("stage", ""),
                "elapsed_s": state.get("elapsed_s", state.get("elapsed", 0.0)),
                "eta_s": state.get("eta_s"),
                "rate_label": state.get("rate_label", ""),
            }
            if sensitive:
                payload["mode"] = "sensitive"
                payload["redacted"] = True
            if args.json:
                _json_out(payload)
                return payload
            print(
                f"任务仍在运行（已达等待上限）  {job_id}  ·  {payload.get('kind') or 'job'}  ·  "
                f"{_format_job_progress_line(payload)}；可继续执行 job wait {job_id} --soft-timeout"
            )
            return payload
        result = state.get("result") if isinstance(state.get("result"), dict) else {}
        summary_result = {
            k: v
            for k, v in result.items()
            if k not in {"cues", "texts", "srt_text"}
        }
        payload = {
            "job_id": job_id,
            "kind": state.get("kind"),
            "status": state.get("status") or "done",
            "percent": state.get("percent", 100),
            "stage": state.get("stage", ""),
            "elapsed_s": state.get("elapsed_s", state.get("elapsed", 0.0)),
            "cue_count": result.get("cue_count"),
            "result": summary_result,
        }
        if sensitive:
            payload["mode"] = "sensitive"
            payload["redacted"] = True
        if args.json:
            _json_out(payload)
            return payload
        print(
            f"任务完成  {job_id}  ·  {payload.get('kind') or 'job'}  ·  "
            f"耗时 {_fmt_dur(payload.get('elapsed_s')) or '0s'}"
            + (f"  ·  {payload['cue_count']} 条" if payload.get("cue_count") is not None else "")
        )
        return payload

    if action == "cancel":
        if not job_id:
            active_res = client.get("/api/jobs", timeout=15)
            active = active_res.get("active")
            if isinstance(active, dict) and active.get("id"):
                job_id = str(active["id"])
            else:
                res = client.post("/api/ai/local-batch/cancel", {}, timeout=15)
                if args.json:
                    _json_out(res)
                    return res
                print("已发送本地批处理停止指令" if res.get("cancelled") else "当前没有正在运行的任务")
                return res
        res = client.delete(f"/api/jobs/{job_id}", timeout=15)
        payload = {"job_id": job_id, "cancelled": bool(res.get("cancelled"))}
        if args.json:
            _json_out(payload)
            return payload
        print(f"已发送取消指令：{job_id}" if payload["cancelled"] else f"任务 {job_id} 已结束或不可取消")
        return payload

    if action in ("pause", "resume"):
        if not job_id:
            active_res = client.get("/api/jobs", timeout=15)
            active = active_res.get("active")
            if not isinstance(active, dict) or not active.get("id"):
                raise CliError("当前没有正在运行的后台任务；请指定 <job_id>")
            job_id = str(active["id"])
        res = client.post(f"/api/jobs/{job_id}/{action}", {}, timeout=15)
        payload = {"job_id": job_id, "paused": bool(res.get("paused"))}
        if args.json:
            _json_out(payload)
            return payload
        print(f"已暂停任务 {job_id}" if action == "pause" else f"已恢复任务 {job_id}")
        return payload

    raise CliError(f"未知的 job 子命令：{action}")


def cmd_export(client: Client, args) -> dict:
    action = str(getattr(args, "export_action", "") or "").strip()
    track = str(getattr(args, "track", "source") or "source").strip().lower()
    lang = str(getattr(args, "lang", "") or "").strip()
    if track in ("target", "both") and not lang:
        raise CliError("导出译文或双语时必须指定 --lang（如 zh-Hans）")

    start = float(args.start) if getattr(args, "start", None) is not None else None
    end = float(args.end) if getattr(args, "end", None) is not None else None
    chapter_arg = str(getattr(args, "chapter", "") or "").strip()
    if chapter_arg and (start is None and end is None):
        start, end, _ = _resolve_cli_chapter_window(client, chapter_arg)
    if start is not None and start < 0:
        raise CliError(f"起始时间不能为负：{start}")
    if start is not None and end is not None and end <= start:
        raise CliError(f"时间窗不合法：--to ({end}) 必须大于 --from ({start})")
    export_rng = _range_with_tc(start, end) if (start is not None or end is not None) else None

    if action == "srt":
        sensitive = client.is_sensitive()
        fmt = str(getattr(args, "format", "SRT") or "SRT").strip().upper()
        keep_abs = bool(getattr(args, "keep_absolute", False))
        out_dir_raw = str(getattr(args, "out_dir", "") or "").strip()
        body = {
            "format": fmt,
            "track": track,
            "lang": lang,
            "clip_start": start if start is not None else 0.0,
            "clip_end": end if end is not None else 0.0,
            "clip_label": str(getattr(args, "clip_label", "") or "").strip(),
            "keep_absolute_timeline": keep_abs,
        }
        if out_dir_raw:
            body["out_dir"] = str(Path(out_dir_raw).expanduser().resolve())
        data = client.post("/api/cues/export", body, timeout=60)
        timeline = str(
            data.get("timeline")
            or (
                "absolute"
                if (start is None and end is None) or keep_abs
                else "clip_relative"
            )
        )
        # 严禁将整份字幕正文回显到 stdout（常规模式防刷屏，敏感模式零泄露）
        payload: dict = {
            "path": data.get("path"),
            "name": data.get("name"),
            "requested_name": data.get("requested_name"),
            "renamed": bool(data.get("renamed")),
            "format": data.get("format") or fmt,
            "count": data.get("count", 0),
            "track": data.get("track") or track,
            "lang": data.get("lang") or lang,
            "clip": data.get("clip"),
            "timeline": timeline,
            "first_cue_tc": data.get("first_cue_tc"),
            "last_cue_tc": data.get("last_cue_tc"),
            "range": export_rng,
            "start_tc": export_rng["start_tc"] if export_rng else None,
            "end_tc": export_rng["end_tc"] if export_rng else None,
            "range_tc": export_rng["range_tc"] if export_rng else "",
            "skipped": data.get("skipped", 0),
            "char_count": len(str(data.get("text") or "")),
        }
        if sensitive:
            payload["mode"] = "sensitive"
            payload["redacted"] = True
        if args.json:
            _json_out(payload)
            return payload
        track_desc = f"{payload['track']}/{payload['lang']}" if payload.get("lang") else payload["track"]
        tag = "  ·  [敏感脱敏]" if sensitive else ""
        print(
            f"已导出字幕  {payload['format']}  ·  {track_desc}  ·  {payload['count']} 条{tag}"
        )
        print(f"路径    {payload.get('path')}")
        tl_label = "片段归零" if timeline == "clip_relative" else "原片绝对时间轴"
        span_desc = (
            f"  ({payload['first_cue_tc']}–{payload['last_cue_tc']})"
            if payload.get("first_cue_tc") and payload.get("last_cue_tc")
            else ""
        )
        print(f"时间轴  {tl_label} ({timeline}){span_desc}")
        if payload.get("renamed"):
            print(f"说明    同名内容不同，已另存为 {payload.get('name')}")
        if payload.get("skipped"):
            print(f"跳过    {payload['skipped']} 条空译文")
        return payload

    if action == "video":
        session = client.get("/api/session")
        media_id = (session.get("media") or {}).get("id") or session.get("media_id") or ""
        if not media_id:
            raise CliError("当前会话没有绑定媒体，请先运行 `kikusub open <media_path>`")
        out_dir_raw = str(getattr(args, "out_dir", "") or "").strip()
        out_dir = str(Path(out_dir_raw).expanduser().resolve()) if out_dir_raw else ""
        style_preset = str(getattr(args, "style_preset", "") or "").strip()
        style_json_raw = str(getattr(args, "style_json", "") or "").strip()
        style_payload: dict | None = None
        if style_preset:
            styles_res = client.get("/api/export/styles", timeout=15)
            matched = None
            for p in list(styles_res.get("presets") or []):
                if not isinstance(p, dict):
                    continue
                if style_preset in (str(p.get("key") or ""), str(p.get("label") or "")):
                    matched = p
                    break
            if matched is None:
                avail = ", ".join(
                    str(p.get("key") or "") for p in list(styles_res.get("presets") or []) if isinstance(p, dict)
                )
                raise CliError(f"未知字幕样式预设：{style_preset}（可选：{avail or '无'}）")
            style_payload = dict(matched.get("style") or {"preset": matched.get("key")})
        if style_json_raw:
            import json as _json

            if style_json_raw.startswith("@"):
                src = Path(style_json_raw[1:]).expanduser()
                if not src.exists():
                    raise CliError(f"样式 JSON 文件不存在：{src}")
                raw_text = src.read_text(encoding="utf-8-sig")
            else:
                raw_text = style_json_raw
            try:
                override = _json.loads(raw_text)
            except ValueError as exc:
                raise CliError(f"不是合法的 --style-json：{exc}") from exc
            if not isinstance(override, dict):
                raise CliError("--style-json 必须是 JSON 对象")
            style_payload = {**(style_payload or {}), **override}

        quality_arg = getattr(args, "quality", None)
        body = {
            "media_id": media_id,
            "mode": str(getattr(args, "mode", "burn") or "burn"),
            "track": track,
            "lang": "" if track == "none" else lang,
            "resolution": str(getattr(args, "resolution", "1080p") or "1080p"),
            "preset": str(getattr(args, "preset", "standard") or "standard"),
            "rate_control": str(getattr(args, "rate_control", "quality") or "quality"),
            "bitrate_kbps": int(getattr(args, "bitrate_kbps", 0) or 0),
            "encoder_engine": str(getattr(args, "encoder_engine", "auto") or "auto"),
            "container": str(getattr(args, "container", "auto") or "auto"),
            "audio_track": str(getattr(args, "audio_track", "auto") or "auto"),
            "fps_mode": str(getattr(args, "fps_mode", "source") or "source"),
            "cfr": bool(getattr(args, "cfr", False)),
            "output_name": str(getattr(args, "output_name", "") or "").strip(),
            "split_by_chapter": bool(getattr(args, "split_by_chapter", False)),
            "aspect": str(getattr(args, "aspect", "source") or "source"),
            "fit_mode": str(getattr(args, "fit_mode", "cover") or "cover"),
            "codec": str(getattr(args, "codec", "h264") or "h264"),
            "audio_codec": str(getattr(args, "audio_codec", "auto") or "auto"),
            "color_space": str(getattr(args, "color_space", "auto") or "auto"),
            "performance": str(getattr(args, "performance", "balanced") or "balanced"),
            "export_srt": False if track == "none" else (not bool(getattr(args, "no_srt", False))),
            "write_chapters": not bool(getattr(args, "no_chapters", False)),
            "clip_start": start if start is not None else 0.0,
            "clip_end": end if end is not None else 0.0,
            "clip_label": str(getattr(args, "clip_label", "") or "").strip(),
            "out_dir": out_dir,
        }
        if quality_arg is not None:
            body["quality"] = float(quality_arg)
        if style_payload:
            body["style"] = style_payload
        if bool(getattr(args, "plan_only", False)):
            res = client.post("/api/export/plan", body, timeout=60)
            payload = {"plan_only": True, **res}
            if args.json:
                _json_out(payload)
                return payload
            plan = res.get("plan") or {}
            size_str = (
                f"{plan.get('width')}x{plan.get('height')}"
                if plan.get("width") and plan.get("height")
                else body["resolution"]
            )
            print(
                f"导出预案  mode={body['mode']}  ·  track={track}"
                f"{('/' + lang) if lang else ''}  ·  {size_str}  ·  {body['codec']} / {body['preset']}"
            )
            print(f"目录    {res.get('out_dir') or '—'}")
            if plan.get("estimated_mb") is not None:
                print(f"预估    约 {float(plan['estimated_mb']):.1f} MB")
            if not res.get("fonts_ok", True):
                print(f"字体    警告：{res.get('font_error') or '不可用'}")
            for warn in plan.get("warnings") or []:
                print(f"提醒    {warn}")
            return payload

        job = client.post("/api/export", body, timeout=60)
        job_id = str(job.get("id") or "")
        if not job_id:
            raise CliError("服务端没有返回导出任务 id")
        state = _poll_job(
            client,
            job_id,
            timeout=float(args.timeout),
            quiet=bool(getattr(args, "quiet", False)),
            action_name="成片导出",
        )
        result = state.get("result") or {}
        payload = {
            "plan_only": False,
            "job_id": job_id,
            "status": state.get("status") or "done",
            "path": result.get("path"),
            "name": result.get("name"),
            "size": result.get("size"),
            "elapsed": result.get("elapsed"),
            "srt_path": result.get("srt_path"),
            "mode": body["mode"],
            "track": track,
            "lang": lang,
            "range": export_rng,
            "start_tc": export_rng["start_tc"] if export_rng else None,
            "end_tc": export_rng["end_tc"] if export_rng else None,
            "range_tc": export_rng["range_tc"] if export_rng else "",
            "preset": body["preset"],
            "resolution": body["resolution"],
            "codec": body["codec"],
        }
        if args.json:
            _json_out(payload)
            return payload
        size_mb = float(payload["size"] or 0) / (1024 * 1024) if payload.get("size") else 0.0
        elapsed_str = f" · {float(payload['elapsed']):.1f}s" if payload.get("elapsed") is not None else ""
        size_part = f" · {size_mb:.1f} MB" if size_mb > 0 else ""
        print(f"成片已导出  {payload.get('name') or '—'}{size_part}{elapsed_str}")
        print(f"路径    {payload.get('path') or '—'}")
        if payload.get("srt_path"):
            print(f"附带    {payload['srt_path']}")
        return payload

    if action == "options":
        payload = client.get("/api/export/options")
        if args.json:
            _json_out(payload)
        else:
            print(f"导出选项已获取（{len(payload)} 项）")
        return payload

    if action == "styles":
        payload = client.get("/api/export/styles")
        if args.json:
            _json_out(payload)
        else:
            presets = list(payload.get("presets") or [])
            print(f"内置字幕样式预设（{len(presets)} 套）：")
            for p in presets:
                print(f"  - {p.get('key')} ({p.get('label')}): {p.get('hint')}")
        return payload

    if action == "presets":
        p_act = str(getattr(args, "presets_action", "") or "").strip()
        if p_act == "list":
            payload = client.get("/api/export/presets")
        elif p_act == "save":
            payload = client.post("/api/export/presets", {"name": str(args.name)})
        elif p_act == "delete":
            payload = client.delete(f"/api/export/presets/{args.preset_id}")
        else:
            raise CliError(f"未知的 export presets 子命令：{p_act}")
        if args.json:
            _json_out(payload)
        else:
            print(f"导出预设 {p_act} 完成")
        return payload

    if action == "estimate":
        session = client.get("/api/session")
        media_id = (session.get("media") or {}).get("id") or session.get("media_id") or ""
        if not media_id:
            raise CliError("当前会话没有绑定媒体，请先运行 `kikusub open <media_path>`")
        body = {
            "media_id": media_id,
            "mode": str(getattr(args, "mode", "soft") or "soft"),
            "preset": str(getattr(args, "preset", "standard") or "standard"),
            "resolution": str(getattr(args, "resolution", "1080p") or "1080p"),
            "codec": str(getattr(args, "codec", "h264") or "h264"),
            "rate_control": str(getattr(args, "rate_control", "quality") or "quality"),
            "bitrate_kbps": int(getattr(args, "bitrate_kbps", 0) or 0),
            "encoder_engine": str(getattr(args, "encoder_engine", "auto") or "auto"),
        }
        quality_arg = getattr(args, "quality", None)
        if quality_arg is not None:
            body["quality"] = float(quality_arg)
        payload = client.post("/api/export/estimate", body)
        if args.json:
            _json_out(payload)
        else:
            print(f"导出体积预估：{payload}")
        return payload

    if action == "audio-clip":
        vocals_flag = bool(getattr(args, "vocals", False))
        fmt_arg = str(getattr(args, "format", "wav") or "wav").strip().lower()
        channels_arg = getattr(args, "channels", None)
        body: dict = {
            "start": float(args.start),
            "end": float(args.end),
            "pad": float(getattr(args, "pad", 0.5)),
            "overwrite": bool(getattr(args, "overwrite", False)),
            "split_lr": bool(getattr(args, "split_lr", False)),
            "normalize": bool(getattr(args, "normalize", False)),
            "vocals": vocals_flag,
        }
        if channels_arg:
            body["channels"] = str(channels_arg).strip().lower()
        if fmt_arg != "wav":
            body["format"] = fmt_arg
        out_arg = str(getattr(args, "out", "") or "").strip()
        if out_arg:
            body["path"] = str(Path(out_arg).expanduser().resolve())
        endpoint = "/api/audio-clip/plan" if getattr(args, "plan_only", False) else "/api/audio-clip"
        if vocals_flag and not getattr(args, "plan_only", False):
            payload = client.post(endpoint, body, timeout=180)
        else:
            payload = client.post(endpoint, body)
        if args.json:
            _json_out(payload)
        else:
            print(f"音频切片{'预案' if getattr(args, 'plan_only', False) else '导出'}完成：{payload.get('path') or ''}")
        return payload

    raise CliError(f"未知的 export 子命令：{action}")

