"""`kikusub script` — 台本清洗解析与强制对齐 CLI（纯 stdlib）。"""

from __future__ import annotations

import argparse
from pathlib import Path

try:
    from tools.kikusub.cli_common import (
        JOB_TIMEOUT,
        CliError,
        Client,
        _json_out,
        _poll_job,
    )
except ImportError:  # pragma: no cover
    from cli_common import (  # type: ignore[no-redef]
        JOB_TIMEOUT,
        CliError,
        Client,
        _json_out,
        _poll_job,
    )


def _current_media_id(client: Client) -> str:
    state = client.get("/api/session")
    media = state.get("media") if isinstance(state, dict) else None
    media_id = str((media or {}).get("id") or state.get("media_id") or "").strip()
    if not media_id:
        raise CliError("当前会话未打开媒体，请先执行 `kikusub open <path>`")
    return media_id


def _extract_script_line_items(data: dict) -> list[dict]:
    """从 `/api/script/parse` 提取保留 1 基 `line_no` 的台词条目列表。"""
    raw = data.get("lines") or []
    out: list[dict] = []
    for idx, item in enumerate(raw, start=1):
        if isinstance(item, dict):
            text = str(item.get("text") or "").strip()
            raw_no = item.get("line_no")
            try:
                line_no = int(raw_no) if raw_no is not None else idx
            except (TypeError, ValueError):
                line_no = idx
        else:
            text = str(item or "").strip()
            line_no = idx
        if text:
            out.append({"line_no": max(1, line_no), "text": text})
    return out


def _extract_script_lines(data: dict) -> list[str]:
    """兼容 `/api/script/parse` 返回的 `[{"line_no": int, "text": str}]` 或 `list[str]`。"""
    return [item["text"] for item in _extract_script_line_items(data)]


def _resolve_default_engine(client: Client) -> str:
    """按 `/api/settings` 当前配置解析默认锚定引擎（404 兼容旧 mock）。"""
    try:
        data = client.get("/api/settings", timeout=5)
    except CliError as exc:
        if exc.status == 404:
            return "whisper"
        raise
    if not isinstance(data, dict):
        return "whisper"
    top_engine = str(data.get("engine") or "").strip()
    if top_engine:
        return top_engine
    for item in data.get("engines") or []:
        if isinstance(item, dict) and item.get("enabled") and item.get("installed"):
            key = str(item.get("key") or "").strip()
            if key:
                return key
    settings_obj = data.get("settings")
    if isinstance(settings_obj, dict):
        for key in settings_obj.get("enabled_engines") or []:
            val = str(key or "").strip()
            if val:
                return val
    return "whisper"


def _build_clean_options(args) -> dict:
    return {
        "strip_brackets": not bool(getattr(args, "keep_brackets", False)),
        "strip_sfx": not bool(getattr(args, "keep_sfx", False)),
        "strip_speakers": not bool(getattr(args, "keep_speakers", False)),
        "strip_separators": not bool(getattr(args, "keep_separators", False)),
    }


def cmd_script(client: Client, args) -> dict:
    action = str(getattr(args, "script_action", "") or "").strip()
    sensitive = client.is_sensitive()

    if action == "parse":
        file_arg = str(getattr(args, "file", "") or "").strip()
        text_arg = str(getattr(args, "text", "") or "")
        if not file_arg and not text_arg:
            raise CliError("请指定 --file <txt|docx> 或 --text <str>")
        if sensitive and text_arg:
            raise CliError("敏感隔离模式下禁止通过 --text 明文传入台本，请改用 --file")
        body: dict = {"options": _build_clean_options(args)}
        if file_arg:
            body["path"] = str(Path(file_arg).expanduser().resolve())
        else:
            body["text"] = text_arg
        data = client.post("/api/script/parse", body)
        line_items = _extract_script_line_items(data)
        lines = [item["text"] for item in line_items]
        out_arg = str(getattr(args, "out", "") or "").strip()
        out_file = ""
        if out_arg:
            p = Path(out_arg).expanduser().resolve()
            p.parent.mkdir(parents=True, exist_ok=True)
            p.write_text("\n".join(lines) + ("\n" if lines else ""), encoding="utf-8")
            out_file = str(p)
        if sensitive:
            payload = {"line_count": len(lines), "out_file": out_file, "mode": "sensitive", "redacted": True}
        else:
            payload = {
                **data,
                "lines": lines,
                "line_items": line_items,
                **({"out_file": out_file} if out_file else {}),
            }
        if args.json:
            _json_out(payload)
        else:
            print(f"台本清洗完成：共 {len(lines)} 行" + (f" → {out_file}" if out_file else ""))
        return payload

    if action == "align":
        file_arg = str(getattr(args, "file", "") or "").strip()
        text_arg = str(getattr(args, "text", "") or "")
        if not file_arg and not text_arg:
            raise CliError("请指定 --file <txt|docx> 或 --text <str>")
        if sensitive and text_arg:
            raise CliError("敏感隔离模式下禁止通过 --text 明文传入台本，请改用 --file")
        media_id = _current_media_id(client)
        no_clean = bool(getattr(args, "no_clean", False))
        line_items: list[dict] = []
        if file_arg or not no_clean:
            parse_opts = (
                {
                    "strip_brackets": False,
                    "strip_sfx": False,
                    "strip_speakers": False,
                    "strip_separators": False,
                }
                if no_clean
                else _build_clean_options(args)
            )
            parse_body: dict = {"options": parse_opts}
            if file_arg:
                parse_body["path"] = str(Path(file_arg).expanduser().resolve())
            else:
                parse_body["text"] = text_arg
            parsed = client.post("/api/script/parse", parse_body)
            line_items = _extract_script_line_items(parsed)
            if not line_items:
                raise CliError("台本解析后没有可对齐的有效台词行")
        engine = str(getattr(args, "engine", "") or "").strip() or _resolve_default_engine(client)
        vad_backend = str(getattr(args, "vad_backend", "") or "").strip()
        body: dict = {
            "media_id": media_id,
            "preset": str(getattr(args, "preset", "standard") or "standard"),
            "engine": engine,
            "language": str(getattr(args, "language", "Japanese") or "Japanese"),
            "reuse_existing_cues": bool(getattr(args, "reuse_cues", False)),
            "separate_vocals": bool(getattr(args, "separate", False)),
            "max_chunk_s": float(getattr(args, "max_chunk", 25.0)),
        }
        if vad_backend:
            body["vad_backend"] = vad_backend
        if line_items:
            body["lines"] = line_items
        else:
            body["text"] = text_arg
        created = client.post("/api/script/align", body)
        job_id = str(created.get("job_id") or created.get("id") or "")
        if bool(getattr(args, "run_async", False)) or not job_id:
            payload = {"job_id": job_id, "submitted": True, **({"mode": "sensitive", "redacted": True} if sensitive else {})}
            if args.json:
                _json_out(payload)
            else:
                print(f"已提交台本对齐任务：{job_id}")
            return payload
        state = _poll_job(
            client,
            job_id,
            timeout=float(getattr(args, "timeout", JOB_TIMEOUT)),
            quiet=bool(getattr(args, "quiet", False)),
            action_name="台本对齐",
        )
        result = state.get("result") if isinstance(state.get("result"), dict) else {}
        payload = {
            "job_id": job_id,
            "status": state.get("status") or "done",
            "cue_count": result.get("cue_count"),
            "matched_lines": result.get("matched_lines"),
            "unmatched": result.get("unmatched"),
            "extra_speech": result.get("extra_speech"),
            "qa_pending": result.get("qa_pending"),
            "reused_existing_cues": result.get("reused_existing_cues"),
            "elapsed": result.get("elapsed"),
            "next_step": "kikusub qa timeline --json",
            **({"mode": "sensitive", "redacted": True} if sensitive else {}),
        }
        if args.json:
            _json_out(payload)
        else:
            details = []
            if payload.get("matched_lines") is not None:
                details.append(f"命中 {payload['matched_lines']} 行")
            if payload.get("unmatched") is not None:
                details.append(f"未对齐 {payload['unmatched']} 行")
            if payload.get("extra_speech") is not None:
                details.append(f"多余语音 {payload['extra_speech']} 段")
            if payload.get("qa_pending") is not None:
                details.append(f"待复核 {payload['qa_pending']} 条")
            suffix = f" · {' / '.join(details)}" if details else ""
            print(f"台本对齐完成（{payload.get('cue_count', '—')} 条{suffix}）")
            print("下一步：kikusub qa timeline --json")
        return payload

    raise CliError(f"未知的 script 子命令：{action}")


def register_script_parser(sub, child: argparse.ArgumentParser, cmds: dict, job_timeout: float) -> None:
    sp = sub.add_parser("script", parents=[child], help="台本清洗解析与强制时间轴对齐")
    ssub = sp.add_subparsers(dest="script_action", required=True)

    p_parse = ssub.add_parser("parse", parents=[child], help="解析并清洗台本（txt/docx）")
    p_parse.add_argument("--file", default="", help="台本文件路径")
    p_parse.add_argument("--text", default="", help="直接传入台本文本（敏感模式禁用）")
    p_parse.add_argument("--keep-brackets", action="store_true", help="保留括号内动作/舞台提示")
    p_parse.add_argument("--keep-sfx", action="store_true", help="保留音效标记")
    p_parse.add_argument("--keep-speakers", action="store_true", help="保留说话人前缀")
    p_parse.add_argument("--keep-separators", action="store_true", help="保留分隔线")
    p_parse.add_argument("--out", default="", help="输出清洗后的文本文件")
    p_parse.set_defaults(func=cmds["cmd_script"])

    p_align = ssub.add_parser("align", parents=[child], help="将台本强制对齐到当前媒体时间轴")
    p_align.add_argument("--file", default="", help="台本文件路径（自动先调 parse 清洗）")
    p_align.add_argument("--text", default="", help="直接传入台本文本（敏感模式禁用）")
    p_align.add_argument("--preset", choices=["standard", "dlsite"], default="standard", help="对齐预设")
    p_align.add_argument("--engine", default="", help="对齐辅助 ASR 引擎（默认取当前启用引擎）")
    p_align.add_argument("--language", default="Japanese", help="语言")
    p_align.add_argument("--vad-backend", dest="vad_backend", default="", help="VAD 后端（可选）")
    p_align.add_argument("--no-clean", dest="no_clean", action="store_true", help="跳过规则清洗")
    p_align.add_argument("--keep-brackets", action="store_true", help="保留括号内动作/舞台提示")
    p_align.add_argument("--keep-sfx", action="store_true", help="保留音效标记")
    p_align.add_argument("--keep-speakers", action="store_true", help="保留说话人前缀")
    p_align.add_argument("--keep-separators", action="store_true", help="保留分隔线")
    p_align.add_argument("--reuse-cues", "--reuse-existing-cues", dest="reuse_cues", action="store_true", help="复用已有字幕时间轴")
    p_align.add_argument("--separate", "--separate-vocals", dest="separate", action="store_true", help="开启人声分离辅助对齐")
    p_align.add_argument("--max-chunk", "--max-chunk-s", dest="max_chunk", type=float, default=25.0, help="最大分块秒数")
    p_align.add_argument("--async", dest="run_async", action="store_true", help="异步提交")
    p_align.add_argument("--quiet", action="store_true", help="静默等待")
    p_align.add_argument("--timeout", type=float, default=job_timeout, help="等待超时秒数")
    p_align.set_defaults(func=cmds["cmd_script"])
