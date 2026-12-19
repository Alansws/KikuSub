"""`kikusub` AI 提案/外带中转/交接/本机模型/结构/词库命令族（T6 从 kikusub.py 拆出）。"""

from __future__ import annotations

import argparse
import json
import re
import urllib.parse
from pathlib import Path

try:
    from tools.kikusub.cli_common import (
        JOB_TIMEOUT,
        CliError,
    Client,
    _db,
    _decode_srt,
    _json_out,
    _parse_handoff_time,
    _parse_indices_spec,
    _resolve_cli_scope_cues,
    _tc,
    auto_checkpoint,
    table,
    try_session_audio_channels,
    )
except ImportError:  # pragma: no cover - 直接运行脚本或 PyInstaller 冻结态回退同级导入
    from cli_common import (  # type: ignore[no-redef]
        JOB_TIMEOUT,
        CliError,
    Client,
    _db,
    _decode_srt,
    _json_out,
    _parse_handoff_time,
    _parse_indices_spec,
    _resolve_cli_scope_cues,
    _tc,
    auto_checkpoint,
    table,
    try_session_audio_channels,
    )


def cmd_propose(client: Client, args) -> dict:
    path = Path(args.file).expanduser()
    if not path.exists():
        raise CliError(f"提案文件不存在：{path}")
    apply_now = bool(getattr(args, "apply", False))

    if args.kind == "structure":
        text = _decode_srt(path, "")
        payload = client.post("/api/ai/structure/from-json", {"text": text})
        ops = list(payload.get("ops") or [])
        summary: dict = {
            "kind": "structure",
            "path": payload.get("path"),
            "ops": len(ops),
            "summary": payload.get("summary"),
            "warnings": payload.get("warnings") or [],
            "applied": False,
        }
        if apply_now and ops:
            auto_checkpoint(client, "应用 structure 建议前")
            accept = [idx for idx, op in enumerate(ops) if op.get("valid", True)]
            if not accept:
                accept = list(range(len(ops)))
            applied = client.post(
                "/api/ai/structure/apply",
                {"accept": accept, "revision": str(payload.get("revision") or "")},
            )
            summary["applied"] = True
            summary["applied_ops"] = applied.get("applied", len(accept))
            summary["changed"] = applied.get("changed", 0)
            summary["output_count"] = applied.get("output_count", applied.get("count"))
            summary["can_undo"] = bool(applied.get("can_undo"))
    elif args.kind == "reshape":
        text = _decode_srt(path, "")
        body = {"text": text, "from_index": int(args.start), "to_index": args.end}
        payload = client.post("/api/ai/reshape/proposal", body)
        summary = {
            "kind": "reshape",
            "path": payload.get("path"),
            "count": payload.get("count"),
            "range": payload.get("range"),
            "applied": False,
        }
        if apply_now:
            loaded = client.get("/api/ai/reshape/proposal")
            span = loaded.get("range") or payload.get("range") or {}
            source = loaded.get("source") or {}
            auto_checkpoint(client, "应用 reshape 重排前")
            applied = client.post(
                "/api/ai/reshape/apply",
                {
                    "cues": loaded.get("cues") or [],
                    "from_index": int(span.get("from") or args.start),
                    "to_index": span.get("to") if span.get("to") is not None else args.end,
                    "digest": str(source.get("digest") or ""),
                },
            )
            rep = applied.get("replace") or {}
            summary["applied"] = True
            summary["replaced"] = rep.get("replaced")
            summary["inserted"] = rep.get("inserted")
            summary["output_count"] = applied.get("count")
            summary["can_undo"] = bool(applied.get("can_undo"))
    else:
        try:
            data = json.loads(path.read_text("utf-8"))
        except ValueError as exc:
            raise CliError(f"不是合法的提案 JSON：{path}（{exc}）") from exc
        if not isinstance(data, dict):
            raise CliError("提案 JSON 顶层必须是对象（见 docs/contracts/ai-proposal.md）")
        body = {"kind": args.kind, "proposal": data}
        if args.kind == "translate":
            body["lang"] = args.lang
        payload = client.post("/api/ai/proposal", body)
        summary = {
            "kind": args.kind,
            "path": payload.get("path"),
            "count": payload.get("count"),
            "range": payload.get("range"),
            "warnings": payload.get("warnings") or [],
            "applied": False,
        }
        if args.kind == "translate":
            summary["lang"] = args.lang
        if apply_now:
            if args.kind == "polish":
                auto_checkpoint(client, "应用 polish 提案前")
                applied = client.post("/api/ai/apply", {"kind": "polish", "proposal": data})
                summary["applied"] = True
                summary["changed"] = applied.get("changed", 0)
                summary["output_count"] = applied.get("count")
                summary["can_undo"] = bool(applied.get("can_undo"))
            elif args.kind == "translate":
                auto_checkpoint(client, f"应用 translate/{args.lang} 提案前")
                applied = client.post(
                    "/api/translations",
                    {"lang": args.lang, "proposal": data},
                )
                summary["applied"] = True
                summary["applied_count"] = applied.get("applied", 0)
                summary["changed"] = applied.get("changed", 0)
                summary["kept_empty"] = applied.get("kept_empty", 0)
                summary["pending"] = applied.get("pending", 0)

    if summary["applied"]:
        summary["next"] = "已自动打检查点并直接应用生效，可用 `kikusub undo` 或 ⌘Z 一步撤回。"
    else:
        summary["next"] = "已提交到审阅队列；可传 `--apply` 直接应用，或回 KikuSub 对照后应用。"

    if args.json:
        _json_out(summary)
        return summary
    verb = "已应用" if summary["applied"] else "已提交"
    print(f"{verb}  {summary['kind']} → {summary.get('path')}")
    if summary.get("count") is not None:
        print(f"条目    {summary['count']} 条" + (f"  ·  范围 {summary['range']}" if summary.get("range") else ""))
    if summary.get("ops") is not None:
        print(f"操作    {summary['ops']} 项  ·  {summary.get('summary') or ''}")
    if summary.get("changed") is not None:
        print(f"变更    {summary['changed']} 处")
    for warning in summary.get("warnings") or []:
        print(f"提醒    {warning}")
    print(summary["next"])
    return summary


def cmd_translate_gap(client: Client, args) -> dict:
    path = Path(args.file).expanduser()
    if not path.exists():
        raise CliError(f"补译文件不存在：{path}")
    try:
        raw = json.loads(path.read_text("utf-8"))
    except ValueError as exc:
        raise CliError(f"不是合法的补译 JSON：{path}（{exc}）") from exc
    if isinstance(raw, dict):
        items = raw.get("items")
    elif isinstance(raw, list):
        items = raw
    else:
        items = None
    if not isinstance(items, list) or not items:
        raise CliError('补译 JSON 需为非空列表或包含非空 "items" 数组')
    normalized: list[dict] = []
    for entry in items:
        if not isinstance(entry, dict) or "i" not in entry:
            raise CliError("补译条目必须包含整型字段 i（1 基条号）与 after（译文）")
        try:
            idx = int(entry["i"])
        except (TypeError, ValueError) as exc:
            raise CliError(f"补译条号不合法：{entry.get('i')!r}") from exc
        if idx < 1:
            raise CliError(f"补译条号必须 ≥ 1：{idx}")
        after = str(entry.get("after") or "")
        if not after.strip():
            raise CliError(f"第 {idx} 条补译译文不能为空")
        normalized.append(
            {
                "i": idx,
                "before": str(entry.get("before") or ""),
                "after": after,
            }
        )

    lang = str(args.lang or "").strip()
    if not lang:
        raise CliError("必须指定目标语种 --lang")

    apply_now = bool(args.apply)
    if not apply_now:
        payload: dict = {
            "lang": lang,
            "applied": False,
            "count": len(normalized),
            "indices": [item["i"] for item in normalized],
            "next": "试运行校验通过；添加 `--apply` 即可自动打检查点并回填补译。",
        }
        if args.json:
            _json_out(payload)
            return payload
        print(f"补译预检  {lang} · {len(normalized)} 条（条号 {payload['indices'][:12]}）")
        print(payload["next"])
        return payload

    auto_checkpoint(client, f"补译 {lang} 译文前")
    res = client.post("/api/translations/gap", {"lang": lang, "items": normalized})
    payload = {
        "lang": lang,
        "applied": True,
        "applied_count": res.get("applied", len(normalized)),
        "changed": res.get("changed", 0),
        "kept": res.get("kept", 0),
        "kept_empty": res.get("kept_empty", 0),
        "pending": res.get("pending", 0),
        "count": res.get("count", 0),
    }
    if args.json:
        _json_out(payload)
        return payload
    print(
        f"补译已应用  {lang}  ·  写入 {payload['applied_count']} 条"
        f"（改动 {payload['changed']} 处 · 剩余待译 {payload['pending']} 条）"
    )
    return payload


def _has_rescue_attempt(attempts: list) -> bool:
    for item in attempts:
        if isinstance(item, dict):
            blob = json.dumps(item, ensure_ascii=False).lower()
        else:
            blob = str(item or "").lower()
        if "rescue" in blob:
            return True
    return False


def cmd_handoff(client: Client, args) -> dict:
    action = args.handoff_action
    if action == "add":
        batch_file = str(getattr(args, "file", None) or "").strip()
        if batch_file:
            path = Path(batch_file).expanduser()
            if not path.is_file():
                raise CliError(f"找不到批量交接文件：{path}")
            try:
                raw_data = json.loads(path.read_text(encoding="utf-8"))
            except (OSError, ValueError) as exc:
                raise CliError(f"读取批量交接 JSON 失败：{exc}") from exc
            raw_items = raw_data.get("items") if isinstance(raw_data, dict) else raw_data
            if not isinstance(raw_items, list):
                raise CliError("批量交接 JSON 必须为数组或包含 items 数组的对象")
            entries: list[dict] = []
            for idx, entry in enumerate(raw_items, start=1):
                if not isinstance(entry, dict):
                    raise CliError(f"第 {idx} 项不是对象")
                raw_s = entry.get("start") if "start" in entry else entry.get("from")
                raw_e = entry.get("end") if "end" in entry else entry.get("to")
                if raw_s is None or raw_e is None:
                    raise CliError(f"第 {idx} 项缺少 start/from 或 end/to")
                try:
                    s0 = _parse_handoff_time(raw_s)
                    s1 = _parse_handoff_time(raw_e)
                except argparse.ArgumentTypeError as exc:
                    raise CliError(f"第 {idx} 项时间码无效：{exc}") from exc
                if s0 < 0 or s1 <= s0:
                    raise CliError(f"第 {idx} 项时间区间不合法：{s0} → {s1}")
                tried = entry.get("tried_attempts") if "tried_attempts" in entry else entry.get("tried")
                tried_list = list(tried) if isinstance(tried, list) else ([str(tried)] if tried else [])
                entries.append(
                    {
                        "start": s0,
                        "end": s1,
                        "reason": str(entry.get("reason") or "").strip(),
                        "tried_attempts": tried_list,
                        "raw_dbfs": entry.get("raw_dbfs"),
                        "vocals_dbfs": entry.get("vocals_dbfs"),
                    }
                )
            payload = client.post("/api/handoff/batch", {"items": entries})
            audio_channels = try_session_audio_channels(client)
            if audio_channels and audio_channels >= 2 and any(
                not _has_rescue_attempt(e.get("tried_attempts") or []) for e in entries
            ):
                payload["audio_channels"] = audio_channels
                payload["suggest_rescue"] = True
                payload["warning"] = (
                    f"当前媒体为 {audio_channels} 声道，批量交接中存在未记录 rescue 拆声道的区间；"
                    "建议先跑 kikusub rescue 核实 L/R 单声道后再交接人耳"
                )
            if args.json:
                _json_out(payload)
                return payload
            print(
                f"已批量登记人耳交接 {payload.get('added', 0)} 处"
                f"  ·  待核 {payload.get('pending', 0)} 条"
                f"  ·  联动消项 QA {payload.get('qa_synced', 0)} 条"
            )
            if payload.get("warning"):
                print(f"⚠ 提示    {payload['warning']}")
            return payload

        if args.start is None or args.end is None:
            raise CliError("请提供 --from 与 --to，或使用 --file 批量导入 JSON")
        s0 = float(args.start)
        s1 = float(args.end)
        if s0 < 0 or s1 <= s0:
            raise CliError(f"时间区间不合法：{s0} → {s1}")
        attempts: list = []
        for raw in args.tried or []:
            text = str(raw or "").strip()
            if not text:
                continue
            if text.startswith("{"):
                try:
                    parsed = json.loads(text)
                    if isinstance(parsed, dict):
                        attempts.append(parsed)
                        continue
                except ValueError:
                    pass
            attempts.append(text)
        body: dict = {
            "start": s0,
            "end": s1,
            "reason": str(args.reason or "").strip(),
            "tried_attempts": attempts,
            "raw_dbfs": args.raw_dbfs,
            "vocals_dbfs": args.vocals_dbfs,
        }
        payload = client.post("/api/handoff", body)
        audio_channels = try_session_audio_channels(client)
        if audio_channels and audio_channels >= 2 and not _has_rescue_attempt(attempts):
            payload["audio_channels"] = audio_channels
            payload["suggest_rescue"] = True
            payload["warning"] = (
                f"当前媒体为 {audio_channels} 声道，登记人耳交接前尚未记录 rescue 拆声道尝试；"
                f"建议先跑 kikusub rescue --from {s0:.1f} --to {s1:.1f} 核实 L/R 单声道"
            )
        if args.json:
            _json_out(payload)
            return payload
        item = payload.get("item") or {}
        print(
            f"已登记人耳交接  #{item.get('id')}  {_tc(s0)} → {_tc(s1)}"
            f"  ·  待核 {payload.get('pending', 0)} 条  ·  {item.get('reason') or ''}"
        )
        if payload.get("warning"):
            print(f"⚠ 提示    {payload['warning']}")
        return payload

    if action == "list":
        status_key = str(args.status or "all").strip().lower()
        params: dict[str, str] = {"status": status_key}
        if getattr(args, "chapter", ""):
            params["chapter"] = str(args.chapter).strip()
        if getattr(args, "start", None) is not None:
            params["start"] = f"{float(args.start):.3f}"
        if getattr(args, "end", None) is not None:
            params["end"] = f"{float(args.end):.3f}"
        if bool(getattr(args, "all_scopes", False)):
            params["all_scopes"] = "1"
        query = urllib.parse.urlencode(params)
        payload = client.get(f"/api/handoff?{query}")
        if args.json:
            _json_out(payload)
            return payload
        items = payload.get("items") or []
        scope_tag = ""
        if isinstance(payload.get("scope"), dict) and payload["scope"].get("label"):
            scope_tag = f"  ·  作用域「{payload['scope']['label']}」"
        print(
            f"人耳交接队列{scope_tag}  待核 {payload.get('pending', 0)} / 已解决 {payload.get('resolved', 0)}"
            f"（当前 {payload.get('total', 0)} 条 / 整片累计 {payload.get('total_all', payload.get('total', 0))} 条）"
        )
        if not items:
            print("队列为空")
            return payload
        rows = []
        for item in items:
            tried_cnt = len(item.get("tried_attempts") or [])
            range_str = item.get("range_tc") or f"{_tc(float(item.get('start') or 0))}–{_tc(float(item.get('end') or 0))}"
            between = (item.get("between_cues") or {}).get("label") or "—"
            rows.append(
                [
                    str(item.get("id") or ""),
                    str(item.get("status") or ""),
                    range_str,
                    between,
                    _db(item.get("raw_dbfs")),
                    f"{tried_cnt} 次",
                    str(item.get("reason") or ""),
                ]
            )
        print(
            table(
                ["ID", "状态", "时间窗", "定位", "raw dBFS", "已试", "原因"],
                rows,
                max_widths=[10, 8, 15, 22, 9, 6, 44],
            )
        )
        return payload

    if action == "resolve":
        item_id = str(args.id or "").strip()
        if not item_id:
            raise CliError("请提供交接条目 ID")
        target_status = "pending" if bool(args.reopen) else "resolved"
        body = {"status": target_status}
        if args.note is not None:
            body["resolution"] = str(args.note).strip()
        payload = client.patch(f"/api/handoff/{urllib.parse.quote(item_id, safe='')}", body)
        if args.json:
            _json_out(payload)
            return payload
        verb = "已重开" if target_status == "pending" else "已解决"
        print(f"{verb}  #{item_id}（剩余待核 {payload.get('pending', 0)} 条）")
        return payload

    if action == "delete":
        item_id = str(args.id or "").strip()
        if not item_id:
            raise CliError("请提供交接条目 ID")
        payload = client.delete(f"/api/handoff/{urllib.parse.quote(item_id, safe='')}")
        if args.json:
            _json_out(payload)
            return payload
        print(f"已删除  #{item_id}（剩余 {payload.get('total', 0)} 条）")
        return payload

    if action == "clear":
        query = urllib.parse.urlencode({"only_resolved": "1" if args.only_resolved else "0"})
        payload = client.delete(f"/api/handoff?{query}")
        if args.json:
            _json_out(payload)
            return payload
        print(f"已清理  {payload.get('removed', 0)} 条（剩余 {payload.get('total', 0)} 条）")
        return payload

    raise CliError(f"不支持的 handoff 子命令：{action}")


def cmd_local_llm(client: Client, args) -> dict:
    action = str(getattr(args, "local_llm_action", "") or "").strip()
    base_url = str(getattr(args, "base_url", "") or "").strip()
    model = str(getattr(args, "model", "") or "").strip()

    if action == "cancel":
        payload = client.post("/api/ai/local-batch/cancel", {}, timeout=15)
        if args.json:
            _json_out(payload)
            return payload
        if payload.get("cancelled"):
            print(
                f"已发送取消信号  {payload.get('kind')}（{payload.get('stage') or '进行中'}，"
                f"已完成 {payload.get('done_batches', 0)}/{payload.get('total_batches', 0)} 批）"
            )
        else:
            print("当前没有正在运行的本地短批任务")
        return payload

    if action == "status":
        params: dict[str, str] = {}
        if base_url:
            params["base_url"] = base_url
        if model:
            params["model"] = model
        query = f"?{urllib.parse.urlencode(params)}" if params else ""
        payload = client.get(f"/api/ai/local-model/status{query}", timeout=15)
        if args.json:
            _json_out(payload)
            return payload
        if not payload.get("available"):
            reason = payload.get("error") or payload.get("reason") or "不可用"
            print(f"本地模型  不可用（{reason}）")
            return payload
        state = "已加载" if payload.get("loaded") else "未加载"
        ctx = payload.get("context_length")
        max_ctx = payload.get("max_context_length")
        ctx_str = f"context={ctx}" if ctx else "context=—"
        if max_ctx:
            ctx_str += f" / max={max_ctx}"
        vis = payload.get("vision")
        vis_str = "视觉=支持" if vis is True else ("视觉=不支持（缺 mmproj）" if vis is False else "视觉=未知")
        print(f"本地模型  {payload.get('model') or '—'}  ·  {state}  ·  {ctx_str}  ·  {vis_str}")
        return payload

    if action == "traces":
        limit = max(1, int(getattr(args, "limit", 30) or 30))
        payload = client.get(f"/api/ai/local-traces?limit={limit}", timeout=15)
        if args.json:
            _json_out(payload)
            return payload
        print(
            f"本地模型交互留痕  共 {payload.get('total_sessions', 0)} 个场次  ·  总览页 {payload.get('index_html') or '—'}"
        )
        for sess in payload.get("sessions") or []:
            print(f"  {sess.get('name')}  ({sess.get('count', 0)} 次调用)  {sess.get('html_path')}")
        return payload

    if action == "load":
        body: dict = {"context": int(args.context)}
        if base_url:
            body["base_url"] = base_url
        if model:
            body["model"] = model
        payload = client.post("/api/ai/local-model/load", body, timeout=240)
        if args.json:
            _json_out(payload)
            return payload
        verb = "已重载" if payload.get("reloaded") else "已在目标档位（无需重载）"
        extra = ""
        if payload.get("load_time_seconds") is not None:
            extra = f" · {float(payload['load_time_seconds']):.1f}s"
        print(
            f"本地模型  {payload.get('model') or '—'}  ·  {verb}  ·  context={payload.get('context_length')}{extra}"
        )
        return payload

    if action == "vision":
        start = float(args.start)
        end = float(args.end)
        if end <= start:
            raise CliError(f"时间区间不合法：{start} – {end}")
        body = {
            "start": start,
            "end": end,
            "frames": int(args.frames),
            "question_kind": str(args.kind or "speech_check"),
            "max_width": int(args.max_width),
            "ensure_context": bool(getattr(args, "ensure_context", False)),
        }
        if base_url:
            body["base_url"] = base_url
        if model:
            body["model"] = model
        payload = client.post("/api/ai/local-vision", body, timeout=180)
        if args.json:
            _json_out(payload)
            return payload
        print(
            f"本地视觉  {_tc(start)}–{_tc(end)}（{payload.get('frames', 0)} 帧 · {payload.get('question_kind')}）"
            f"  ·  模型 {payload.get('model') or '—'}  ·  {payload.get('elapsed_ms', 0)}ms"
        )
        print(
            f"  mouth_moving={payload.get('mouth_moving')}  "
            f"speech_likely={payload.get('speech_likely')}  "
            f"scene_changed={payload.get('scene_changed')}  "
            f"speaker_switched={payload.get('speaker_switched')}  "
            f"confidence={payload.get('confidence')}"
        )
        if payload.get("has_onscreen_text"):
            frames_hint = payload.get("text_frames") or []
            frames_note = f"  text_frames={frames_hint}" if frames_hint else ""
            if payload.get("sensitive") or not payload.get("onscreen_text"):
                print(f"  onscreen_text=（敏感模式已脱敏）{frames_note}")
            else:
                print(f"  onscreen_text={payload.get('onscreen_text')}{frames_note}")
        if payload.get("ocr_recommended"):
            print(
                f"  ocr_recommended=True  →  kikusub local-llm vision-ocr "
                f"--from {_tc(start)} --to {_tc(end)} --apply"
            )
        return payload

    if action == "vision-ocr":
        start = float(args.start)
        end = float(args.end)
        if end <= start:
            raise CliError(f"时间区间不合法：{start} – {end}")
        body = {
            "start": start,
            "end": end,
            "apply": bool(getattr(args, "apply", False)),
            "prefix": str(getattr(args, "prefix", "") or ""),
            "max_vlm_calls": int(getattr(args, "max_vlm_calls", 0)),
            "replace_empty_cues": not bool(getattr(args, "no_replace_empty", False)),
            "allow_vision_only_fallback": not bool(getattr(args, "no_vision_fallback", False)),
            "max_edge": int(getattr(args, "max_edge", 1280)),
            "step_s": float(getattr(args, "step_s", 0.5)),
            "resolve_handoff": not bool(getattr(args, "no_resolve_handoff", False)),
            "handoff_id": str(getattr(args, "handoff_id", "") or ""),
            "ensure_context": bool(getattr(args, "ensure_context", False)),
        }
        if base_url:
            body["base_url"] = base_url
        if model:
            body["model"] = model
        payload = client.post("/api/ai/local-vision/ocr", body, timeout=300)
        redacted = bool(payload.get("redacted") or payload.get("sensitive"))
        if redacted and isinstance(payload.get("segments"), list):
            # 纵深防御：敏感模式下 CLI 侧也绝不向外输出 text / lines 字段
            safe_segs = []
            for seg in payload["segments"]:
                if isinstance(seg, dict):
                    safe_segs.append(
                        {k: v for k, v in seg.items() if k not in ("text", "lines", "raw_text")}
                    )
            payload = {**payload, "segments": safe_segs}
        if args.json:
            _json_out(payload)
            return payload
        applied_tag = f"已入轨 {payload.get('inserted', 0)} 条" if payload.get("applied") else "仅预览（未写入）"
        print(
            f"视觉画面文字  {_tc(start)}–{_tc(end)}（{payload.get('mode') or '—'} · "
            f"发现 {payload.get('found', 0)} 条 · {applied_tag} · "
            f"VLM {payload.get('vlm_calls', 0)} 次 · {payload.get('elapsed_ms', 0)}ms）"
        )
        if payload.get("vision_runs"):
            print(f"  Apple Vision 切出 {payload.get('vision_runs')} 段文字卡")
        if payload.get("replaced_empty_cues"):
            print(f"  已原地替换空占位字幕块：{payload.get('replaced_empty_cues')} 个")
        if payload.get("truncated_by_budget"):
            print("  ⚠ 已达单次 VLM 调用上限，后半段文字卡未精校（缩小区间可补提）")
        if payload.get("vlm_verified") is False:
            print("  ⚠ 未经本机多模态模型精校（Apple Vision 多帧共识直接出条）")
        if payload.get("handoff_resolved"):
            print(f"  已自动消化人耳交接：{payload.get('handoff_resolved')} 项")
        for seg in payload.get("segments") or []:
            tc_label = seg.get("range_tc") or f"{_tc(float(seg.get('start', 0)))}–{_tc(float(seg.get('end', 0)))}"
            idx_tag = f"  #{seg['cue_index']}" if seg.get("cue_index") else ""
            meta_tag = f"[{seg.get('text_kind', 'none')}/{seg.get('language', 'unknown')}]"
            if redacted:
                print(
                    f"  {tc_label}{idx_tag}  {meta_tag}  "
                    f"{seg.get('char_count', 0)} 字 / {seg.get('line_count', 0)} 行  "
                    f"conf={seg.get('confidence', 0)}  [敏感模式已脱敏]"
                )
            else:
                print(f"  {tc_label}{idx_tag}  {meta_tag}  {seg.get('text', '')}")
        return payload

    if action == "arbitrate":
        indices = [int(i) for i in (args.indices or [])]
        if not indices:
            raise CliError("至少提供一个字幕条号")
        body = {
            "kind": "arbitrate",
            "indices": indices,
            "lang": str(args.lang or "ja"),
            "hint": str(getattr(args, "hint", "") or ""),
            "dual": True,
            "auto_apply": bool(getattr(args, "apply", False)),
            "checkpoint_label": str(getattr(args, "label", "") or ""),
            "chapter": str(getattr(args, "chapter", "") or "").strip(),
            "all_scopes": bool(getattr(args, "all_scopes", False)),
            "force_overwrite": bool(getattr(args, "force_overwrite", False)),
        }
        if getattr(args, "from_time", None) is not None:
            body["from_time"] = float(args.from_time)
        if getattr(args, "to_time", None) is not None:
            body["to_time"] = float(args.to_time)
        if getattr(args, "context", None) is not None:
            body["context"] = int(args.context)
        if base_url:
            body["base_url"] = base_url
        if model:
            body["model"] = model
        payload = client.post("/api/ai/local-batch", body, timeout=JOB_TIMEOUT)
        if args.json:
            _json_out(payload)
            return payload
        applied_tag = "已应用" if payload.get("applied") else "仅预览（未写入）"
        print(
            f"本地仲裁  共 {payload.get('total_items', 0)} 条 · 变动 {payload.get('changed', 0)} 条 · "
            f"context={payload.get('context_length')} · {applied_tag} · {payload.get('elapsed_ms', 0)}ms"
        )
        redacted = bool(payload.get("redacted") or payload.get("sensitive"))
        for row in payload.get("items") or []:
            if redacted:
                print(
                    f"  #{row.get('i')}  changed={row.get('changed')}  "
                    f"chars={row.get('char_count_before', 0)}→{row.get('char_count_after', 0)}  [敏感模式已脱敏]"
                )
            else:
                flag = "✎" if row.get("changed") else "="
                note = f"（{row['note']}）" if row.get("note") else ""
                print(f"  #{row.get('i')} {flag} {row.get('after', '')}{note}")
        return payload

    if action in ("polish", "translate", "anomaly-scan", "structure"):
        kind = "anomaly_scan" if action == "anomaly-scan" else action
        default_bs = 18 if kind == "structure" else (15 if kind == "anomaly_scan" else 12)
        body = {
            "kind": kind,
            "from_index": getattr(args, "start", None),
            "to_index": getattr(args, "end", None),
            "chapter": str(getattr(args, "chapter", "") or "").strip(),
            "all_scopes": bool(getattr(args, "all_scopes", False)),
            "force_overwrite": bool(getattr(args, "force_overwrite", False)),
            "batch_size": int(getattr(args, "batch_size", default_bs) or default_bs),
            "save_proposal": not bool(getattr(args, "no_save", False)),
            "auto_apply": bool(getattr(args, "apply", False)),
            "save_partial_on_cancel": not bool(getattr(args, "no_partial_save", False)),
            "checkpoint_label": str(getattr(args, "label", "") or ""),
        }
        if getattr(args, "from_time", None) is not None:
            body["from_time"] = float(args.from_time)
        if getattr(args, "to_time", None) is not None:
            body["to_time"] = float(args.to_time)
        if getattr(args, "context", None) is not None:
            body["context"] = int(args.context)
        parsed_indices = _parse_indices_spec(getattr(args, "indices", None))
        if parsed_indices:
            body["indices"] = parsed_indices
        if kind == "polish":
            body["lang"] = str(getattr(args, "lang", "ja") or "ja")
            body["dual"] = bool(getattr(args, "dual", False))
            if bool(getattr(args, "from_anomalies", False)):
                body["from_anomalies"] = True
        elif kind == "translate":
            body["dst_lang"] = str(getattr(args, "lang", "") or "")
            body["lang"] = str(getattr(args, "src_lang", "ja") or "ja")
            if bool(getattr(args, "only_missing", False)):
                body["only_missing"] = True
            if bool(getattr(args, "only_stale", False)):
                body["only_stale"] = True
        elif kind == "structure":
            body["lang"] = str(getattr(args, "lang", "ja") or "ja")
            if bool(getattr(args, "full", False)):
                body["scan_all"] = True
        if base_url:
            body["base_url"] = base_url
        if model:
            body["model"] = model
        payload = client.post("/api/ai/local-batch", body, timeout=JOB_TIMEOUT)
        out_file = str(getattr(args, "out", "") or "").strip()
        if out_file:
            Path(out_file).expanduser().write_text(
                json.dumps(payload, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
            )
        if args.json:
            _json_out(payload)
            return payload
        span = payload.get("range") or {}
        span_str = f"第 {span.get('from', 1)}–{span.get('to', '?')} 条"
        if payload.get("skipped"):
            print(f"本地短批 {kind}  {span_str} · 无需处理（{payload.get('reason') or 'skipped'}）")
            return payload
        reloaded_str = "已重载" if payload.get("reloaded") else "复用已载实例"
        cancel_str = " · [已中断]" if payload.get("cancelled") else ""
        if kind == "anomaly_scan":
            anomalies = payload.get("anomalies") or []
            print(
                f"本地异常巡检  {span_str} · {payload.get('batch_count', 0)} 批 · "
                f"context={payload.get('context_length')}（{reloaded_str}）· "
                f"检出 {len(anomalies)} 处{cancel_str} · {payload.get('elapsed_ms', 0)}ms"
            )
            for item in anomalies:
                print(f"  #{item.get('i')}  [{item.get('severity')}] {item.get('kind')}")
            return payload
        if kind == "structure":
            ops = payload.get("ops") or []
            applied_str = "已自动应用（可 undo）" if payload.get("applied") else "仅预览（未写入）"
            print(
                f"本地结构整理  {span_str} · {payload.get('completed_batches', payload.get('batch_count', 0))}/{payload.get('batch_count', 0)} 窗 · "
                f"操作 {len(ops)} 项（{payload.get('input_count', 0)}→{payload.get('output_count', 0)} 条）· "
                f"context={payload.get('context_length')}（{reloaded_str}）· "
                f"{applied_str}{cancel_str} · {payload.get('elapsed_ms', 0)}ms"
            )
            redacted = bool(payload.get("redacted") or payload.get("sensitive"))
            for op in ops:
                if redacted:
                    print(
                        f"  {op.get('index_label')}  [{op.get('op')}]  "
                        f"chars={op.get('char_count_before', 0)}→{op.get('char_count_after', 0)}  [敏感模式已脱敏]"
                    )
                else:
                    reason = f"（{op.get('reason')}）" if op.get("reason") else ""
                    print(f"  {op.get('index_label')}  [{op.get('op')}]  {op.get('after') or '—'}{reason}")
            if payload.get("proposal_path"):
                print(f"  结构提案  {payload['proposal_path']}")
            if payload.get("trace_html"):
                print(f"  交互回放  {payload['trace_html']}")
            return payload
        applied_str = "已自动应用（可 undo）" if payload.get("applied") else "已保存提案（未应用）"
        print(
            f"本地短批 {kind}  {span_str} · {payload.get('completed_batches', payload.get('batch_count', 0))}/{payload.get('batch_count', 0)} 批 · "
            f"变动 {payload.get('changed', 0)}/{payload.get('total_items', 0)} 条 · "
            f"context={payload.get('context_length')}（{reloaded_str}）· "
            f"{applied_str}{cancel_str} · {payload.get('elapsed_ms', 0)}ms"
        )
        if payload.get("proposal_path"):
            print(f"  提案文件  {payload['proposal_path']}")
        if payload.get("trace_html"):
            print(f"  交互回放  {payload['trace_html']}")
        return payload

    raise CliError(f"未知的 local-llm 子命令：{action}")


def cmd_structure_check(client: Client, args) -> dict:
    params: dict[str, str] = {}
    if getattr(args, "chapter", ""):
        params["chapter"] = str(args.chapter).strip()
    if getattr(args, "from_time", None) is not None:
        params["start"] = f"{float(args.from_time):.3f}"
    if getattr(args, "to_time", None) is not None:
        params["end"] = f"{float(args.to_time):.3f}"
    if getattr(args, "start", None) is not None:
        params["from_index"] = str(int(args.start))
    if getattr(args, "end", None) is not None:
        params["to_index"] = str(int(args.end))
    if bool(getattr(args, "all_scopes", False)):
        params["all_scopes"] = "1"
    if getattr(args, "batch_size", None) is not None:
        params["batch_size"] = str(int(args.batch_size))
    query = f"?{urllib.parse.urlencode(params)}" if params else ""
    payload = client.get(f"/api/ai/structure/check{query}", timeout=30)
    if args.json:
        _json_out(payload)
        return payload
    span = payload.get("range") or {}
    counts = payload.get("counts") or {}
    print(
        f"结构快速体检  第 {span.get('from', 0)}–{span.get('to', 0)} 条（共 {payload.get('total_cues', 0)} 条）· "
        f"检出 {payload.get('issue_count', 0)} 处"
        f"（zero_gap_fragment={counts.get('zero_gap_fragment', 0)}, "
        f"adjacent_dup={counts.get('adjacent_dup', 0)}, "
        f"sliver_cue={counts.get('sliver_cue', 0)}）"
    )
    issues = payload.get("issues") or []
    if not issues:
        print("未检出可疑结构碎片，可直接跳过 local-llm structure。")
        return payload
    rows = []
    for item in issues:
        idxs = item.get("indices") or []
        idx_str = f"#{idxs[0]}–#{idxs[-1]}" if len(idxs) > 1 else f"#{idxs[0]}"
        gap_v = item.get("gap")
        gap_str = f"{float(gap_v):.3f}s" if gap_v is not None else "—"
        rows.append(
            [
                idx_str,
                str(item.get("kind") or ""),
                str(item.get("reason_code") or ""),
                f"{float(item.get('duration') or 0):.2f}s",
                gap_str,
                ",".join(str(c) for c in (item.get("char_counts") or [])),
            ]
        )
    print(table(["条号", "类型", "原因码", "时长", "间隙", "字数"], rows))
    return payload


def _split_words(raw: str) -> list[str]:
    """把 `kingking,キンキン，king king` 拆成列表（半角/全角逗号与空白都认）。"""
    out: list[str] = []
    for token in re.split(r"[,，、\s]+", str(raw or "")):
        word = token.strip()
        if word and word not in out:
            out.append(word)
    return out


def _lexicon_columns() -> list[str]:
    return ["词条", "假名", "罗马音", "错写", "释义"]


def _lexicon_widths() -> list[int]:
    return [22, 18, 14, 22, 30]


def _lexicon_row(item: dict) -> list[str]:
    return [
        str(item.get("term") or ""),
        str(item.get("reading") or ""),
        str(item.get("romaji") or ""),
        " / ".join(str(w) for w in (item.get("wrong_forms") or [])),
        str(item.get("meaning") or ""),
    ]


def _lexicon_match_span(client: Client, args) -> tuple[int, int, dict | None]:
    """`match` 的区间：与 `cues` 同一套作用域解析（章节 / 时间窗 / 条号 / --all）。"""
    snapshot = client.get("/api/cues")
    cues = list(snapshot.get("cues") or [])
    if not cues:
        return 1, 0, None
    return _resolve_cli_scope_cues(
        client,
        cues,
        chapter=str(getattr(args, "chapter", "") or "").strip(),
        from_time=getattr(args, "from_time", None),
        to_time=getattr(args, "to_time", None),
        from_index=getattr(args, "start", None),
        to_index=getattr(args, "end", None),
        all_scopes=bool(getattr(args, "all_scopes", False)),
    )


def cmd_lexicon(client: Client, args) -> dict:
    """个人词库四子命令：`search` / `add` / `export` / `match`。

    与 `cmd_glossary` / `cmd_fillers` 同一条敏感隔离守卫，逐条对齐（不另发明）：

    - `search` / `match` / `export` 三个读出口在 sensitive 模式下**只回条数、id 摘要
      与命中数**（`redacted: true`）。正文只在 `export --out` 落的那份文件里；
    - `add` 的明文参数（`--term` / `--meaning` / `--wrong` / `--example` …）在
      sensitive 模式下**直接拒绝**，只允许 `--file` 本地文件导入——与
      `glossary add` 被拒、必须走 `glossary set --file` 是同一条理由：命令行参数会进
      shell history 与进程列表，那两处都不是本机隔离的一部分；
    - 四个子命令都**不写工作区**（词库是跨片的知识，不属于任何一部片子的历史栈），
      所以不打 Checkpoint，也不进 `localStorage`。

    `search` 与 `match` 是两个口径（见 `core/lexicon.py` 的模块 docstring）：
    前者给人翻找（多字段子串、长尾），后者给提示词 / Agent（只认 `term` 与
    `wrong_forms`、最短长度 ≥2、ASCII 词边界、Top 30 固定排序）。
    """
    action = str(getattr(args, "lexicon_action", "") or "").strip()
    sensitive = client.is_sensitive()

    if action == "search":
        query = str(getattr(args, "query", "") or "").strip()
        rows = client.post(
            "/api/lexicon/search",
            {
                "query": query,
                "kind": str(getattr(args, "kind", "") or "").strip(),
                "limit": int(getattr(args, "limit", 0) or 0),
            },
            timeout=30,
        )
        items = list(rows.get("items") or [])
        out_arg = str(getattr(args, "out", "") or "").strip()
        out_file = ""
        if out_arg:
            out_path = Path(out_arg).expanduser().resolve()
            out_path.parent.mkdir(parents=True, exist_ok=True)
            out_path.write_text(
                json.dumps(
                    {"query": query, "items": items, "total": rows.get("total", len(items))},
                    ensure_ascii=False,
                    indent=2,
                )
                + "\n",
                encoding="utf-8",
            )
            out_file = str(out_path)

        if sensitive:
            payload: dict = {
                "query_len": len(query),
                "count": len(items),
                "total": rows.get("total", len(items)),
                "ids": [str(item.get("id") or "") for item in items],
                "mode": "sensitive",
                "redacted": True,
            }
            if out_file:
                payload["out_file"] = out_file
            if args.json:
                _json_out(payload)
                return payload
            print(f"个人词库速查  命中 {payload['total']} 张  ·  [敏感脱敏]")
            if out_file:
                print(f"已导出    {out_file}（敏感词条未回显到终端）")
            else:
                print("提示      敏感模式下不回显词条正文；如需本地查看请传 --out <file>")
            return payload

        payload = {"query": query, "items": items, "total": rows.get("total", len(items))}
        if out_file:
            payload["out_file"] = out_file
        if args.json:
            _json_out(payload)
            return payload
        if not items:
            print(f"没有匹配「{query}」的词条（共 {payload['total']} 张）")
            return payload
        print(table(_lexicon_columns(), [_lexicon_row(item) for item in items], max_widths=_lexicon_widths()))
        print(f"\n共 {payload['total']} 张命中")
        if out_file:
            print(f"已导出    {out_file}")
        return payload

    if action == "add":
        file_arg = str(getattr(args, "file", "") or "").strip()
        plain = [
            name
            for name in ("term", "reading", "romaji", "meaning", "wrong", "example", "example_zh", "preferred")
            if str(getattr(args, name, "") or "").strip()
        ]
        if sensitive and plain:
            raise CliError(
                "敏感隔离模式（sensitive）禁止在命令行参数中明文传敏感词条，"
                "请改用 `kikusub lexicon add --file <json>` 本地文件导入"
            )
        if file_arg:
            src = Path(file_arg).expanduser()
            if not src.exists():
                raise CliError(f"卡片 JSON 文件不存在：{src}")
            try:
                raw = json.loads(src.read_text(encoding="utf-8-sig"))
            except ValueError as exc:
                raise CliError(f"不是合法的卡片 JSON：{src}（{exc}）") from exc
            cards = raw.get("cards") if isinstance(raw, dict) else raw
            if not isinstance(cards, list):
                raise CliError('卡片 JSON 需为数组或包含 "cards" 数组的对象')
            result = client.post("/api/lexicon/import", {"payload": {"cards": cards}}, timeout=60)
            payload = {
                "imported": result.get("imported", 0),
                "skipped": result.get("skipped", 0),
                "count": result.get("count", 0),
                "source": str(src),
            }
            if sensitive:
                payload.update({"mode": "sensitive", "redacted": True})
            if args.json:
                _json_out(payload)
                return payload
            tag = " · [敏感脱敏]" if sensitive else ""
            print(
                f"已导入个人词库  新增 {payload['imported']} 张"
                f" · 跳过 {payload['skipped']} 张 · 共 {payload['count']} 张{tag}"
            )
            return payload

        term = str(getattr(args, "term", "") or "").strip()
        if not term:
            raise CliError("要收录的词条不能为空（--term 或 --file）")
        wrong = _split_words(str(getattr(args, "wrong", "") or ""))
        example_jp = str(getattr(args, "example", "") or "").strip()
        card: dict = {
            "term": term,
            "reading": str(getattr(args, "reading", "") or "").strip(),
            "romaji": str(getattr(args, "romaji", "") or "").strip(),
            "meaning": str(getattr(args, "meaning", "") or "").strip(),
            "preferred_zh": str(getattr(args, "preferred", "") or "").strip(),
            "wrong_forms": wrong,
            "kind": str(getattr(args, "kind", "mishearing") or "mishearing").strip(),
        }
        if example_jp:
            card["examples"] = [
                {
                    "jp": example_jp,
                    "zh": str(getattr(args, "example_zh", "") or "").strip(),
                    "source": str(getattr(args, "source", "") or "").strip(),
                }
            ]
        saved = client.post("/api/lexicon/cards", {"card": card}, timeout=30)
        saved_card = saved.get("card") or {}
        payload = {
            "id": saved_card.get("id", ""),
            "term": saved_card.get("term", term),
            "reading": saved_card.get("reading", ""),
            "romaji": saved_card.get("romaji", ""),
            "wrong_forms": list(saved_card.get("wrong_forms") or []),
            "kind": saved_card.get("kind", card["kind"]),
            "count": saved.get("count", 0),
        }
        if args.json:
            _json_out(payload)
            return payload
        reading = f"（{payload['reading']}）" if payload["reading"] else ""
        print(f"已收录  {payload['term']}{reading}（词库共 {payload['count']} 张）")
        if payload["wrong_forms"]:
            print(f"  错写    {' / '.join(payload['wrong_forms'])}")
        return payload

    if action == "export":
        fmt = str(getattr(args, "format", "json") or "json").strip().lower()
        out_arg = str(getattr(args, "out", "") or "").strip()
        if not out_arg:
            raise CliError("export 必须传 --out <file>：这是唯一的读出口（响应里不回正文）")
        params = {"format": fmt, "out": str(Path(out_arg).expanduser().resolve())}
        data = client.get("/api/lexicon/export?" + urllib.parse.urlencode(params), timeout=60)
        payload = {
            "path": data.get("path", ""),
            "format": data.get("format", fmt),
            "count": data.get("count", 0),
            "bytes": data.get("bytes", 0),
            "mode": "sensitive" if sensitive else "standard",
            "redacted": bool(data.get("redacted") or sensitive),
        }
        if args.json:
            _json_out(payload)
            return payload
        tag = " · [敏感脱敏]" if sensitive else ""
        print(f"已导出个人词库  {payload['path']}")
        print(f"  条数    {payload['count']} 张  ·  {payload['bytes']} 字节  ·  {payload['format']}{tag}")
        if sensitive:
            print("  提示    敏感模式下词条正文只在这份文件里，未回显到终端")
        return payload

    if action == "match":
        sensitive = client.is_sensitive()
        texts: list[str] = []
        file_arg = str(getattr(args, "file", "") or "").strip()
        if file_arg:
            src = Path(file_arg).expanduser()
            if not src.exists():
                raise CliError(f"文本文件不存在：{src}")
            texts = [
                line.strip()
                for line in src.read_text(encoding="utf-8-sig").splitlines()
                if line.strip()
            ]
        else:
            start, end, scope_meta = _lexicon_match_span(client, args)
            snapshot = client.get("/api/cues")
            cues = list(snapshot.get("cues") or [])
            window = cues[start - 1 : end] if cues and start <= end else []
            texts = [str(cue.get("text") or "") for cue in window]
            if not texts:
                raise CliError("当前区间没有字幕可用于匹配（用 --file 直接给文本）")
        result = client.post("/api/lexicon/match", {"texts": texts}, timeout=30)
        items = list(result.get("items") or [])
        payload: dict = {
            "count": result.get("count", len(items)),
            "total": result.get("total", len(items)),
            "items": [
                {
                    "id": str(item.get("id") or ""),
                    "term": str(item.get("term") or "") if not sensitive else "",
                    "matched": str(item.get("matched") or "") if not sensitive else "",
                    "kind": str(item.get("kind") or ""),
                    "count": int(item.get("count") or 0),
                }
                for item in items
            ],
            "mode": "sensitive" if sensitive else "standard",
            "redacted": sensitive,
        }
        if not sensitive:
            for row, item in zip(payload["items"], items):
                if "preferred_zh" in item:
                    row["preferred_zh"] = str(item.get("preferred_zh") or "")
        if args.json:
            _json_out(payload)
            return payload
        if sensitive:
            print(f"个人词库匹配  命中 {payload['count']} 张  ·  [敏感脱敏]")
            for row in payload["items"]:
                print(f"  {row['id']}  ·  {row['kind']}  ·  本批 {row['count']} 次")
            print("提示      敏感模式下不回显词条与命中的原文")
            return payload
        if not items:
            print("这批字幕没有命中任何已收录的错写")
            return payload
        for row in payload["items"]:
            print(
                f"  {row['term']}  ← {row['matched']}"
                f"  ·  {row['kind']}  ·  本批 {row['count']} 次"
            )
        print(f"\n共命中 {payload['count']} 张（候选 {payload['total']} 张）")
        return payload

    if action == "delete":
        payload = client.delete(f"/api/lexicon/cards/{args.card_id}")
        if args.json:
            _json_out(payload)
        else:
            print(f"已删除词库卡片 {args.card_id}")
        return payload

    if action == "autofill":
        if sensitive:
            raise CliError("敏感隔离模式下禁止明文传入词条")
        data = client.post("/api/lexicon/autofill", {"term": str(args.term)})
        if args.json:
            _json_out(data)
        else:
            print(f"词条自动补全：{data}")
        return data

    if action == "merge":
        keep_id = str(args.keep_id)
        results = []
        for drop_id in list(args.drop_ids):
            results.append(client.post("/api/lexicon/merge", {"keep_id": keep_id, "drop_id": str(drop_id)}))
        payload = {"keep_id": keep_id, "merged": len(results), "results": results}
        if args.json:
            _json_out(payload)
        else:
            print(f"已合并 {len(results)} 张重复卡到 {keep_id}")
        return payload

    if action == "batch-tag":
        tags = [t.strip() for t in str(args.tags or "").split(",") if t.strip()]
        payload = client.post(
            "/api/lexicon/batch-tag",
            {"card_ids": list(args.ids), "tags": tags, "mode": str(getattr(args, "mode", "add") or "add")},
        )
        if args.json:
            _json_out(payload)
        else:
            print(f"已批量打标 {len(args.ids)} 张卡片")
        return payload

    if action == "review-queue":
        data = client.post("/api/lexicon/review/queue", {"limit": int(getattr(args, "limit", 20))})
        if sensitive:
            payload = {"count": len(data.get("cards") or data.get("items") or []), "mode": "sensitive", "redacted": True}
        else:
            payload = data
        if args.json:
            _json_out(payload)
        else:
            print(f"词库复习队列：{len(data.get('cards') or data.get('items') or [])} 张")
        return payload

    if action == "review-grade":
        payload = client.post("/api/lexicon/review/grade", {"card_id": str(args.card_id), "grade": str(args.grade)})
        if args.json:
            _json_out(payload)
        else:
            print(f"已记录复习评分 {args.card_id} → {args.grade}")
        return payload

    if action in ("undo", "redo"):
        payload = client.post(f"/api/lexicon/{action}", {})
        if args.json:
            _json_out(payload)
        else:
            print(f"词库已{'撤回' if action == 'undo' else '重做'}")
        return payload

    raise CliError(f"未知的 lexicon 子命令：{action}")


def cmd_anki(client: Client, args) -> dict:
    action = str(getattr(args, "anki_action", "") or "").strip()
    if action == "status":
        payload = client.get("/api/anki/status")
        if args.json:
            _json_out(payload)
        else:
            print(f"AnkiConnect：{'已连接' if payload.get('connected') else '未连接'}（{payload.get('url') or '—'}）")
        return payload
    if action == "push":
        body: dict = {
            "deck_name": str(args.deck),
            "model_name": str(getattr(args, "model", "Basic") or "Basic"),
            "allow_duplicate": bool(getattr(args, "allow_duplicate", False)),
            "all_cards": bool(getattr(args, "all", False)),
            "card_ids": list(getattr(args, "ids", None) or []),
        }
        if getattr(args, "url", ""):
            body["url"] = str(args.url)
        payload = client.post("/api/anki/push", body)
        if args.json:
            _json_out(payload)
        else:
            print(f"Anki 推送完成：新增 {payload.get('added', 0)} / 跳过 {payload.get('skipped', 0)} / 失败 {len(payload.get('failed') or [])}")
        return payload
    raise CliError(f"未知的 anki 子命令：{action}")


def cmd_relay(client: Client, args) -> dict:
    action = str(getattr(args, "relay_action", "") or "").strip()

    if action == "export":
        out_dir = str(Path(args.out).expanduser().resolve())
        body: dict = {
            "kind": str(args.kind),
            "lang": str(getattr(args, "lang", "") or ""),
            "src_lang": str(getattr(args, "src_lang", "ja") or "ja"),
            "mode": "dual" if bool(getattr(args, "dual", False)) else "single",
            "out_dir": out_dir,
            "by_chapters": bool(getattr(args, "by_chapters", False)),
            "batch_size": int(getattr(args, "batch_size", 150) or 150),
            "from_index": getattr(args, "start", None),
            "to_index": getattr(args, "end", None),
        }
        payload = client.post("/api/ai/relay/export", body, timeout=60)
        if args.json:
            _json_out(payload)
            return payload
        span = payload.get("range") or {}
        print(
            f"已导出人工外带中转包  {payload.get('dir')}\n"
            f"  类型 {payload.get('kind')}"
            f"{(' · ' + payload['lang']) if payload.get('lang') else ''}  ·  "
            f"第 {span.get('from', 1)}–{span.get('to', '?')} 条（共 {payload.get('scope_count', 0)} 条）  ·  "
            f"共 {payload.get('batch_count', 0)} 批"
        )
        for batch in payload.get("batches") or []:
            print(
                f"  [{batch['index']:02d}] {batch['input_file']} → {batch['output_file']}  "
                f"(#{batch['from']}–#{batch['to']}, {batch['count']} 条 · {batch.get('label') or ''})"
            )
        print(
            f"请将各 batch-XX-input.txt 粘贴到外部平台处理并填回对应 batch-XX-output.txt，"
            f"完成后运行：\n  kikusub relay import --dir \"{payload.get('dir')}\" --apply"
        )
        return payload

    if action == "import":
        relay_dir = str(Path(args.dir).expanduser().resolve())
        body = {
            "dir": relay_dir,
            "save_proposal": not bool(getattr(args, "no_save", False)),
            "apply": bool(getattr(args, "apply", False)),
            "checkpoint_label": str(getattr(args, "label", "") or ""),
        }
        payload = client.post("/api/ai/relay/import", body, timeout=120)
        if args.json:
            _json_out(payload)
            return payload
        span = payload.get("range") or {}
        applied_str = (
            f"已打检查点并一步应用（变动 {payload.get('applied_changed', 0)} 条，可 undo）"
            if payload.get("applied")
            else "已校验并落标准提案（未应用，可加 --apply 直接生效）"
        )
        print(
            f"中转包导入成功  {payload.get('kind')}"
            f"{(' · ' + payload['lang']) if payload.get('lang') else ''}  ·  "
            f"{payload.get('batch_count', 0)} 批 · 第 {span.get('from', 1)}–{span.get('to', '?')} 条"
            f"（共 {payload.get('total_items', 0)} 条）\n"
            f"  状态  {applied_str}"
        )
        if payload.get("proposal_path"):
            print(f"  提案  {payload['proposal_path']}")
        for warn in payload.get("warnings") or []:
            print(f"  提醒  {warn}")
        return payload

    raise CliError(f"未知的 relay 子命令：{action}")


def cmd_glossary(client: Client, args) -> dict:
    action = str(getattr(args, "glossary_action", "") or "").strip()
    sensitive = client.is_sensitive()

    if action == "list":
        data = client.get("/api/glossary")
        entries = list(data.get("entries") or [])
        out_arg = str(getattr(args, "out", "") or "").strip()
        out_file = ""
        if out_arg:
            out_path = Path(out_arg).expanduser().resolve()
            out_path.parent.mkdir(parents=True, exist_ok=True)
            out_path.write_text(
                json.dumps(
                    {
                        "entries": entries,
                        "count": len(entries),
                        "media_path": data.get("media_path") or "",
                    },
                    ensure_ascii=False,
                    indent=2,
                )
                + "\n",
                encoding="utf-8",
            )
            out_file = str(out_path)

        if sensitive:
            payload: dict = {
                "count": len(entries),
                "media_path": data.get("media_path") or "",
                "mode": "sensitive",
                "redacted": True,
            }
            if out_file:
                payload["out_file"] = out_file
        else:
            payload = {**data}
            if out_file:
                payload["out_file"] = out_file

        if args.json:
            _json_out(payload)
            return payload
        if sensitive:
            print(f"专名词表  共 {len(entries)} 条  ·  [敏感脱敏]")
            if out_file:
                print(f"已导出    {out_file}（敏感词条未回显到终端）")
            else:
                print("提示      敏感模式下不回显词条正文；如需本地读写请传 --out <file> / set --file <file>")
            return payload
        entities_list = list(data.get("entities") or [])
        if not entries and not entities_list:
            print("专名词表为空")
            if out_file:
                print(f"已导出    {out_file}")
            return payload
        if entities_list:
            rows = [
                [
                    str(item.get("canonical") or ""),
                    str(item.get("target") or "—"),
                    ", ".join(str(a) for a in (item.get("aliases") or []) if str(a).strip()) or "—",
                    str(item.get("note") or ""),
                ]
                for item in entities_list
            ]
            print(table(["规范原文", "固定译名", "纠错别名", "备注"], rows, max_widths=[24, 24, 28, 32]))
            print(f"\n共 {len(entities_list)} 条词表")
        else:
            rows = [
                [str(item.get("src") or ""), str(item.get("dst") or ""), str(item.get("note") or "")]
                for item in entries
            ]
            print(table(["原文", "指定写法/译法", "备注"], rows, max_widths=[28, 28, 36]))
            print(f"\n共 {len(entries)} 条词表")
        if out_file:
            print(f"已导出    {out_file}")
        return payload

    if action == "add":
        if sensitive:
            raise CliError(
                "敏感隔离模式（sensitive）禁止在命令行参数中明文传敏感词条，"
                "请改用 `kikusub glossary set --file <json>` 本地文件导入"
            )
        src = str(args.src or "").strip()
        dst = str(args.dst or "").strip()
        note = str(getattr(args, "note", "") or "").strip()
        extra_aliases: list[str] = []
        for raw_alias in (getattr(args, "alias", None) or []):
            token = str(raw_alias or "").strip()
            if token and token != src and token not in extra_aliases:
                extra_aliases.append(token)
        if not src or not dst:
            raise CliError("词条的原文（src）与指定写法/译法（dst）均不能为空")
        current = client.get("/api/glossary")
        cur_scope = str(current.get("scope") or "").strip()
        if "entities" in current:
            entities = [dict(item) for item in (current.get("entities") or []) if isinstance(item, dict)]
            updated = False
            if extra_aliases:
                target_val = "" if src == dst else dst
                for item in entities:
                    if str(item.get("canonical") or "").strip() == src:
                        aliases = [str(a).strip() for a in (item.get("aliases") or []) if str(a).strip()]
                        for a in extra_aliases:
                            if a not in aliases:
                                aliases.append(a)
                        item["aliases"] = aliases
                        if target_val:
                            item["target"] = target_val
                        if note:
                            item["note"] = note
                        updated = True
                        break
                if not updated:
                    entities.append(
                        {"canonical": src, "target": target_val, "aliases": extra_aliases, "note": note}
                    )
            else:
                has_kana_dst = any("\u3040" <= ch <= "\u30ff" for ch in dst)
                canonicals = {str(item.get("canonical") or "").strip() for item in entities}
                existing_dst_target = (src != dst) and (dst in canonicals) and (src not in canonicals)
                is_correction = (has_kana_dst and src != dst) or existing_dst_target
                if is_correction:
                    for item in entities:
                        if str(item.get("canonical") or "").strip() == dst:
                            aliases = [str(a).strip() for a in (item.get("aliases") or []) if str(a).strip()]
                            if src not in aliases:
                                aliases.append(src)
                            item["aliases"] = aliases
                            if note:
                                item["note"] = note
                            updated = True
                            break
                    if not updated:
                        entities.append(
                            {"canonical": dst, "target": "", "aliases": [src], "note": note}
                        )
                else:
                    target_val = "" if src == dst else dst
                    for item in entities:
                        if str(item.get("canonical") or "").strip() == src:
                            if target_val:
                                item["target"] = target_val
                            if note:
                                item["note"] = note
                            updated = True
                            break
                    if not updated:
                        entities.append(
                            {"canonical": src, "target": target_val, "aliases": [], "note": note}
                        )
            post_body: dict = {"entities": entities}
            if cur_scope:
                post_body["scope"] = cur_scope
            saved = client.post("/api/glossary", post_body)
            count = saved.get("count", len(entities))
        else:
            entries = list(current.get("entries") or [])
            updated = False
            for item in entries:
                if str(item.get("src") or "").strip() == src:
                    item["dst"] = dst
                    if note or "note" not in item:
                        item["note"] = note
                    updated = True
                    break
            if not updated:
                entries.append({"src": src, "dst": dst, "note": note})
            post_body = {"entries": entries}
            if cur_scope:
                post_body["scope"] = cur_scope
            saved = client.post("/api/glossary", post_body)
            count = saved.get("count", len(entries))
        payload = {
            **saved,
            "added": not updated,
            "updated": updated,
            "src": src,
            "dst": dst,
            "aliases": extra_aliases,
        }
        if args.json:
            _json_out(payload)
            return payload
        verb = "已更新词条" if updated else "已添加词条"
        alias_suffix = f"（别名：{', '.join(extra_aliases)}）" if extra_aliases else ""
        print(f"{verb}  {src} → {dst}{alias_suffix}（词表共 {count} 条）")
        return payload

    if action == "set":
        src_path = Path(args.file).expanduser()
        if not src_path.exists():
            raise CliError(f"词表 JSON 文件不存在：{src_path}")
        try:
            raw = json.loads(src_path.read_text(encoding="utf-8-sig"))
        except ValueError as exc:
            raise CliError(f"不是合法的词表 JSON：{src_path}（{exc}）") from exc
        raw_entries = raw.get("entries") if isinstance(raw, dict) else raw
        if not isinstance(raw_entries, list):
            raise CliError('词表 JSON 需为数组或包含 "entries" 数组的对象')
        entries: list[dict] = []
        for idx, item in enumerate(raw_entries, start=1):
            if not isinstance(item, dict):
                raise CliError(f"第 {idx} 条词表项必须是对象")
            src = str(item.get("src") or item.get("source") or "").strip()
            dst = str(item.get("dst") or item.get("target") or "").strip()
            note = str(item.get("note") or "").strip()
            if not src or not dst:
                raise CliError(f"第 {idx} 条词表项缺少非空的 src/dst")
            entries.append({"src": src, "dst": dst, "note": note})
        saved = client.post("/api/glossary", {"entries": entries})
        if sensitive:
            payload = {
                "count": saved.get("count", len(entries)),
                "media_path": saved.get("media_path") or "",
                "mode": "sensitive",
                "redacted": True,
            }
        else:
            payload = saved
        if args.json:
            _json_out(payload)
            return payload
        tag = " · [敏感脱敏]" if sensitive else ""
        print(f"已更新专名词表  共 {payload.get('count', len(entries))} 条{tag}")
        return payload

    if action == "discover":
        data = client.post(
            "/api/glossary/discover",
            {"limit": int(getattr(args, "limit", 40)), "repeat": int(getattr(args, "repeat", 2))},
        )
        payload = {"count": len(data.get("candidates") or data.get("items") or []), "mode": "sensitive", "redacted": True} if sensitive else data
        if args.json:
            _json_out(payload)
        else:
            print(f"冷启动发现候选：{len(data.get('candidates') or data.get('items') or [])} 项" + (" · [敏感脱敏]" if sensitive else ""))
        return payload

    if action == "scan":
        data = client.post(
            "/api/glossary/scan",
            {
                "threshold": float(getattr(args, "threshold", 0.72)),
                "entity_ids": list(getattr(args, "entity_ids", None) or []),
            },
        )
        payload = {"hit_count": len(data.get("hits") or data.get("items") or []), "mode": "sensitive", "redacted": True} if sensitive else data
        if args.json:
            _json_out(payload)
        else:
            print(f"全片巡检命中：{len(data.get('hits') or data.get('items') or [])} 处" + (" · [敏感脱敏]" if sensitive else ""))
        return payload

    if action == "apply":
        auto_checkpoint(client, str(getattr(args, "label", "") or "应用专名词表前"))
        data = client.post(
            "/api/glossary/apply",
            {
                "entity_ids": list(getattr(args, "entity_ids", None) or []),
                "cue_indices": list(getattr(args, "indices", None) or []),
                "replace_targets": not bool(getattr(args, "no_targets", False)),
                "label": str(getattr(args, "label", "") or ""),
            },
        )
        payload = {"ok": True, "changed": data.get("changed", 0), "mode": "sensitive", "redacted": True} if sensitive else data
        if args.json:
            _json_out(payload)
        else:
            print(f"专名词表批量替换完成（变更 {data.get('changed', 0)} 处）")
        return payload

    if action == "extract":
        data = client.post("/api/glossary/extract", {})
        payload = {"count": len(data.get("entities") or data.get("entries") or []), "mode": "sensitive", "redacted": True} if sensitive else data
        if args.json:
            _json_out(payload)
        else:
            print(f"AI 术语提取完成：{len(data.get('entities') or data.get('entries') or [])} 项")
        return payload

    if action == "extract-prompt":
        data = client.post("/api/glossary/extract-prompt", {})
        out_arg = str(getattr(args, "out", "") or "").strip()
        out_file = ""
        if out_arg:
            p = Path(out_arg).expanduser().resolve()
            p.parent.mkdir(parents=True, exist_ok=True)
            p.write_text(str(data.get("prompt") or ""), encoding="utf-8")
            out_file = str(p)
        payload = {"ok": True, "out_file": out_file, "mode": "sensitive", "redacted": True} if sensitive else {**data, **({"out_file": out_file} if out_file else {})}
        if args.json:
            _json_out(payload)
        else:
            print("已生成术语提取提示词" + (f" → {out_file}" if out_file else ""))
        return payload

    if action == "global":
        g_act = str(getattr(args, "glossary_global_action", "") or "").strip()
        if g_act == "list":
            data = client.get("/api/glossary/global")
            payload = {"count": len(data.get("entities") or data.get("entries") or []), "mode": "sensitive", "redacted": True} if sensitive else data
        elif g_act == "set":
            src_path = Path(args.file).expanduser()
            if not src_path.exists():
                raise CliError(f"全局词表 JSON 文件不存在：{src_path}")
            raw = json.loads(src_path.read_text(encoding="utf-8-sig"))
            entities = raw.get("entities") if isinstance(raw, dict) else raw
            data = client.post("/api/glossary/global", {"entities": entities or []})
            payload = {"count": len(data.get("entities") or []), "mode": "sensitive", "redacted": True} if sensitive else data
        elif g_act == "promote":
            data = client.post("/api/glossary/global/promote", {})
            payload = {"count": len(data.get("entities") or []), "mode": "sensitive", "redacted": True} if sensitive else data
        elif g_act == "match":
            data = client.post("/api/glossary/global/match", {})
            payload = {"matched": len(data.get("matched") or data.get("entities") or []), "mode": "sensitive", "redacted": True} if sensitive else data
        else:
            raise CliError(f"未知的 glossary global 子命令：{g_act}")
        if args.json:
            _json_out(payload)
        else:
            print(f"全局词表 {g_act} 完成")
        return payload

    raise CliError(f"未知的 glossary 子命令：{action}")

