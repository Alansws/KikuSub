"""`kikusub ai` — 云端 AI 通道（配置/连通/模型/单句仲裁/单句补译/整片作业）CLI（纯 stdlib）。"""

from __future__ import annotations

import argparse
import os
import re

try:
    from tools.kikusub.cli_common import (
        JOB_TIMEOUT,
        CliError,
        Client,
        _alt_rows,
        _json_out,
        _poll_job,
        _require_1based_index,
    )
except ImportError:  # pragma: no cover
    from cli_common import (  # type: ignore[no-redef]
        JOB_TIMEOUT,
        CliError,
        Client,
        _alt_rows,
        _json_out,
        _poll_job,
        _require_1based_index,
    )


def _redact_config(data: dict) -> dict:
    out = {}
    for k, v in data.items():
        if "key" in k.lower() and isinstance(v, str) and v:
            out[k] = "***"
        else:
            out[k] = v
    return out


def _ai_headers() -> dict[str, str] | None:
    """从环境变量读取云端 AI API Key（避免命令行参数落入 shell 历史）。"""
    key = (os.environ.get("KIKUSUB_AI_KEY") or "").strip()
    return {"X-Ai-Key": key} if key else None


def cmd_ai(client: Client, args) -> dict:
    action = str(getattr(args, "ai_action", "") or "").strip()
    sensitive = client.is_sensitive()
    ai_headers = _ai_headers()

    if action == "config":
        data = client.get("/api/ai/config")
        payload = _redact_config(data)
        if args.json:
            _json_out(payload)
        else:
            print(f"云端 AI 配置  provider={payload.get('provider', '—')}  model={payload.get('model', '—')}")
        return payload

    if action == "test":
        payload = _redact_config(client.post("/api/ai/test", {}, headers=ai_headers))
        if args.json:
            _json_out(payload)
        else:
            print(f"云端 AI 连通测试：{'成功' if payload.get('ok', True) else '失败'}")
        return payload

    if action == "models":
        payload = client.post("/api/ai/models", {}, headers=ai_headers)
        if args.json:
            _json_out(payload)
        else:
            models = payload.get("models") or []
            print(f"可用云端模型：{len(models)} 个")
        return payload

    if action == "arbitrate":
        hint = str(getattr(args, "hint", "") or "")
        if sensitive and hint:
            raise CliError("敏感隔离模式下禁止通过 --hint 传入明文线索")
        idx_1 = _require_1based_index(int(args.index), "字幕条号")
        idx_0 = idx_1 - 1
        snap = client.get("/api/cues")
        cues = snap.get("cues") or []
        if idx_0 >= len(cues):
            raise CliError(f"条号 {idx_1} 超出范围（共 {len(cues)} 条）")
        ctx = max(0, int(getattr(args, "context", 2)))
        before = [str(c.get("text") or "") for c in cues[max(0, idx_0 - ctx) : idx_0]]
        after = [str(c.get("text") or "") for c in cues[idx_0 + 1 : idx_0 + 1 + ctx]]
        text_a = str(cues[idx_0].get("text") or "")
        alt = _alt_rows(client)
        text_b = str((alt.get(idx_1) or {}).get("b_text") or "")
        data = client.post(
            "/api/ai/arbitrate",
            {
                "text_a": text_a,
                "text_b": text_b,
                "before": before,
                "after": after,
                "lang": str(getattr(args, "lang", "ja") or "ja"),
                "hint": hint,
            },
            headers=ai_headers,
        )
        if sensitive:
            payload = {"ok": True, "index": idx_1, "mode": "sensitive", "redacted": True}
        else:
            payload = data
        if args.json:
            _json_out(payload)
        else:
            print(f"第 {idx_1} 句仲裁完成" + (" · [敏感脱敏]" if sensitive else f"：{data.get('recommendation') or data.get('choice') or ''}"))
        return payload

    if action == "translate-cue":
        idx_1 = _require_1based_index(int(args.index), "字幕条号")
        data = client.post(
            "/api/ai/translate-cue",
            {
                "index": idx_1 - 1,
                "lang": str(args.lang),
                "style_profile": str(getattr(args, "style_profile", "") or ""),
            },
            headers=ai_headers,
        )
        if sensitive:
            payload = {"ok": True, "index": idx_1, "lang": args.lang, "mode": "sensitive", "redacted": True}
        else:
            payload = data
        if args.json:
            _json_out(payload)
        else:
            print(f"第 {idx_1} 句补译完成" + (" · [敏感脱敏]" if sensitive else f"：{data.get('text') or ''}"))
        return payload

    if action == "run":
        kind = str(args.kind)
        body: dict = {"kind": kind}
        mode = str(getattr(args, "mode", "single") or "single").strip()
        if mode:
            body["mode"] = mode
        if kind == "translate":
            dst_lang = str(getattr(args, "dst_lang", "") or getattr(args, "lang", "") or "").strip()
            if not dst_lang:
                raise CliError("翻译任务必须指定目标语种（--lang 或 --dst-lang，如 zh-Hans）")
            body["dst_lang"] = dst_lang
            body["lang"] = str(getattr(args, "src_lang", "ja") or "ja").strip()
        else:
            src_lang = str(getattr(args, "src_lang", "") or getattr(args, "lang", "") or "ja").strip()
            body["lang"] = src_lang
        from_idx = getattr(args, "from_index", None)
        if from_idx is not None:
            body["from_index"] = int(from_idx)
        to_idx = getattr(args, "to_index", None)
        if to_idx is not None:
            body["to_index"] = int(to_idx)
        chunk_cues = getattr(args, "chunk_cues", None)
        if chunk_cues is not None and int(chunk_cues) > 0:
            body["chunk_cues"] = int(chunk_cues)
        indices_raw = str(getattr(args, "indices", "") or "").strip()
        if indices_raw:
            parsed_indices: list[int] = []
            for tok in re.split(r"[,，\s]+", indices_raw):
                if not tok:
                    continue
                try:
                    val = int(tok)
                except ValueError as exc:
                    raise CliError(f"无效的 --indices 条号：{tok}") from exc
                if val <= 0:
                    raise CliError(f"--indices 条号必须为正整数：{val}")
                parsed_indices.append(val)
            if parsed_indices:
                body["indices"] = parsed_indices
        style_profile = str(getattr(args, "style_profile", "") or "").strip()
        if kind == "translate" and style_profile:
            body["style_profile"] = style_profile
        job = client.post("/api/ai/jobs", body, headers=ai_headers)
        job_id = str(job.get("id") or job.get("job_id") or "")
        if getattr(args, "run_async", False) or not job_id:
            payload = {"job_id": job_id, "submitted": True}
            if args.json:
                _json_out(payload)
            else:
                print(f"已提交云端 AI 任务：{job_id}")
            return payload
        state = _poll_job(
            client,
            job_id,
            timeout=float(getattr(args, "timeout", JOB_TIMEOUT)),
            quiet=bool(getattr(args, "quiet", False)),
            action_name=f"云端 AI {args.kind}",
        )
        payload = {
            "job_id": job_id,
            "status": state.get("status") or "done",
            **({"mode": "sensitive", "redacted": True} if sensitive else {}),
        }
        if args.json:
            _json_out(payload)
        else:
            print(f"云端 AI 任务完成：{job_id}")
        return payload

    raise CliError(f"未知的 ai 子命令：{action}")


def register_ai_cloud_parser(sub, child: argparse.ArgumentParser, cmds: dict, job_timeout: float) -> None:
    ap = sub.add_parser("ai", parents=[child], help="云端 AI 配置、连通测试、单句仲裁/补译与整片作业")
    asub = ap.add_subparsers(dest="ai_action", required=True)

    a_cfg = asub.add_parser("config", parents=[child], help="查看云端 AI 配置（自动脱敏 api_key）")
    a_cfg.add_argument("--show", action="store_true", help="显示非敏感配置详情")
    a_cfg.set_defaults(func=cmds["cmd_ai"])

    asub.add_parser("test", parents=[child], help="测试云端 AI 连通性").set_defaults(func=cmds["cmd_ai"])
    asub.add_parser("models", parents=[child], help="列出可用云端模型").set_defaults(func=cmds["cmd_ai"])

    a_arb = asub.add_parser("arbitrate", parents=[child], help="对指定句做双轨 AI 听辨仲裁")
    a_arb.add_argument("index", type=int, help="1-based 字幕条号")
    a_arb.add_argument("--hint", default="", help="听音线索（敏感模式禁用）")
    a_arb.add_argument("--lang", default="ja", help="语言")
    a_arb.add_argument("--context", type=int, default=2, help="前后上下文句数")
    a_arb.set_defaults(func=cmds["cmd_ai"])

    a_tc = asub.add_parser("translate-cue", parents=[child], help="单句 AI 补译")
    a_tc.add_argument("index", type=int, help="1-based 字幕条号")
    a_tc.add_argument("--lang", required=True, help="目标语言（如 zh-Hans）")
    a_tc.add_argument("--style-profile", default="", help="风格分组 ID")
    a_tc.set_defaults(func=cmds["cmd_ai"])

    a_run = asub.add_parser("run", parents=[child], help="提交云端 AI 润色或翻译任务（云端 Key 通过环境变量 KIKUSUB_AI_KEY 传入）")
    a_run.add_argument("--kind", required=True, choices=["polish", "translate"], help="任务类型")
    a_run.add_argument("--lang", default="", help="目标语言（translate）或源语言（polish）")
    a_run.add_argument("--dst-lang", dest="dst_lang", default="", help="显式目标语言（translate 优先于 --lang）")
    a_run.add_argument("--src-lang", dest="src_lang", default="ja", help="源语言（默认 ja）")
    a_run.add_argument("--mode", default="single", choices=["single", "dual"], help="润色模式（single 或 dual）")
    a_run.add_argument("--from", dest="from_index", type=int, default=None, help="可选：1-based 起始条号")
    a_run.add_argument("--to", dest="to_index", type=int, default=None, help="可选：1-based 结束条号")
    a_run.add_argument("--chunk-cues", dest="chunk_cues", type=int, default=None, help="可选：每批字幕条数")
    a_run.add_argument("--indices", default="", help="可选：稀疏补译条号（仅 translate）")
    a_run.add_argument("--style-profile", dest="style_profile", default="", help="可选：翻译风格分组 ID（支持 auto / off）")
    a_run.add_argument("--async", dest="run_async", action="store_true", help="异步提交")
    a_run.add_argument("--quiet", action="store_true", help="静默等待")
    a_run.add_argument("--timeout", type=float, default=job_timeout, help="等待秒数")
    a_run.set_defaults(func=cmds["cmd_ai"])
