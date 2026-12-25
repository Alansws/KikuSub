"""`kikusub uncertain` 疑难句协同工作流（v2）CLI 命令族（2026-12-20）。"""

from __future__ import annotations

import json
import urllib.parse
from pathlib import Path

try:
    from tools.kikusub import cli_common as _cli_common
except ImportError:  # pragma: no cover - 直接运行脚本或 PyInstaller 冻结态回退同级导入
    import cli_common as _cli_common  # type: ignore[no-redef]

Client = _cli_common.Client
CliError = _cli_common.CliError
EXIT_USAGE = _cli_common.EXIT_USAGE
auto_checkpoint = _cli_common.auto_checkpoint
_json_out = _cli_common._json_out
_require_1based_index = _cli_common._require_1based_index
_tc = _cli_common._tc


def _resolve_cue_id(client: Client, target: str) -> str:
    raw = str(target or "").strip()
    if not raw:
        raise CliError("请提供 1-based 字幕条号或 cue_id")
    if raw.isdigit():
        idx_1 = _require_1based_index(int(raw), "字幕条号")
        snap = client.get("/api/cues")
        cues = snap.get("cues") or []
        if not 1 <= idx_1 <= len(cues):
            raise CliError(f"第 {idx_1} 句不存在（共 {len(cues)} 条）")
        return str(cues[idx_1 - 1].get("id") or "")
    return raw


def cmd_uncertain(client: Client, args) -> dict:
    action = str(getattr(args, "uncertain_action", "") or "").strip()

    if action == "list":
        params: dict[str, str] = {}
        st = str(getattr(args, "status", "all") or "all").strip()
        if st and st != "all":
            params["status"] = st
        ctx = int(getattr(args, "with_context", 0) or 0)
        if ctx > 0:
            params["with_context"] = str(ctx)
        if getattr(args, "include_rules", False):
            params["include_rules"] = "1"
        ch = str(getattr(args, "chapter", "") or "").strip()
        if ch:
            params["chapter"] = ch
        if getattr(args, "start", None) is not None:
            params["from"] = str(int(args.start))
        if getattr(args, "end", None) is not None:
            params["to"] = str(int(args.end))
        qs = f"?{urllib.parse.urlencode(params)}" if params else ""
        data = client.get(f"/api/cues/uncertain{qs}")
        if args.json:
            has_filter = any(k in params for k in ("status", "chapter", "from", "to"))
            out = (
                {k: v for k, v in data.items() if k != "uncertain"}
                if ((ctx > 0 or has_filter) and isinstance(data, dict) and "items" in data)
                else data
            )
            _json_out(out)
            return out
        by_st = data.get("by_status") or {}
        print(
            f"疑难句标记：共 {data.get('count', 0)} 条"
            f"（open={by_st.get('open', 0)} / reviewed={by_st.get('reviewed', 0)} / needs_human={by_st.get('needs_human', 0)}）"
        )
        for item in data.get("items") or []:
            if data.get("redacted"):
                print(f"  #{item.get('i')} [{item.get('status')}] {_tc(float(item.get('start') or 0))}→{_tc(float(item.get('end') or 0))} [已脱敏]")
            else:
                note_part = f"  备注={item.get('note')}" if item.get("note") else ""
                print(f"  #{item.get('i')} [{item.get('status')}] {item.get('start_tc')}  {item.get('text')}{note_part}")
        return data

    if action == "mark":
        idx_1 = _require_1based_index(int(args.index), "字幕条号")
        on_val = None
        if getattr(args, "off", False):
            on_val = False
        elif getattr(args, "on", False):
            on_val = True
        body: dict = {
            "index": idx_1 - 1,
            "on": on_val,
            "label": str(getattr(args, "label", "") or ""),
        }
        if getattr(args, "note", None) is not None:
            body["note"] = str(args.note)
        if getattr(args, "status", None) is not None:
            body["status"] = str(args.status)
        payload = client.post("/api/cues/uncertain", body)
        if args.json:
            _json_out(payload)
        else:
            print(f"已更新第 {idx_1} 句疑难标记")
        return payload

    if action == "note":
        cue_id = _resolve_cue_id(client, args.target)
        payload = client.patch(
            f"/api/cues/uncertain/{urllib.parse.quote(cue_id, safe='')}",
            {"note": str(args.text)},
        )
        if args.json:
            _json_out(payload)
        else:
            print(f"已更新疑难句备注（{cue_id}）")
        return payload

    if action == "export-clips":
        out_dir = str(Path(args.out).expanduser().resolve())
        body = {
            "out_dir": out_dir,
            "status": str(getattr(args, "status", "open") or "open"),
            "channels": str(getattr(args, "channels", "auto") or "auto"),
            "format": str(getattr(args, "format", "mp3") or "mp3"),
            "pad": float(getattr(args, "pad", 0.5)),
            "merge_gap": float(getattr(args, "merge_gap", 2.0)),
            "vocals": bool(getattr(args, "vocals", False)),
        }
        payload = client.post(
            "/api/cues/uncertain/export-clips",
            body,
            timeout=180 if body["vocals"] else 120,
        )
        if args.json:
            _json_out(payload)
        else:
            print(f"已导出疑难句音频片段：{payload.get('window_count', 0)} 个窗口 / {payload.get('count', 0)} 条")
        return payload

    if action == "apply":
        raw = json.loads(Path(args.file).expanduser().read_text("utf-8-sig"))
        items = raw.get("items") if isinstance(raw, dict) else raw
        if not isinstance(items, list):
            raise CliError('批量修订 JSON 需为数组或包含 "items" 数组的对象')
        req_pid = str(raw.get("project_id") or "").strip() if isinstance(raw, dict) else ""
        if req_pid:
            cur_pid = str(getattr(client, "project_id", "") or "").strip()
            if not cur_pid:
                try:
                    sess_info = client.get("/api/session")
                    if isinstance(sess_info, dict):
                        cur_pid = str(sess_info.get("project_id") or sess_info.get("id") or "").strip()
                except CliError:
                    cur_pid = ""
            if cur_pid and req_pid != cur_pid:
                raise CliError(
                    f"工程不匹配：文件针对 {req_pid}，当前路由到 {cur_pid}，已拦截防串写（请传 --project {req_pid}）",
                    EXIT_USAGE,
                )
        auto_checkpoint(client, "Agent 复核疑难句前")
        body = {
            "items": items,
            "lang": str(getattr(args, "lang", "zh-Hans") or "zh-Hans"),
            "label": str(getattr(args, "label", "") or ""),
        }
        if req_pid:
            body["project_id"] = req_pid
        payload = client.post("/api/cues/uncertain/apply?compact=1", body)
        if args.json:
            _json_out(payload)
        else:
            print(f"已原子写回 {payload.get('applied', 0)} 条疑难句复核结果（可用 kikusub undo 撤回）")
        return payload

    if action == "clear":
        if getattr(args, "only_reviewed", False):
            payload = client.post("/api/cues/uncertain/accept-reviewed", {})
            if args.json:
                _json_out(payload)
            else:
                print(f"已验收清除 {payload.get('removed', 0)} 条已复核疑难句")
            return payload
        payload = client.put("/api/cues/uncertain", {"cue_ids": [], "label": "清空疑难标记"})
        if args.json:
            _json_out(payload)
        else:
            print("已清空全部疑难标记")
        return payload

    raise CliError(f"未知的 uncertain 子命令：{action}")


def cmd_export_windows(client: Client, args) -> dict:
    """按连续时间窗分批导出听音 WAV 与当窗字幕。"""
    out_dir = str(Path(args.out).expanduser().resolve())
    body: dict[str, object] = {
        "out_dir": out_dir,
        "from_time": float(getattr(args, "from_time", 0.0) or 0.0),
        "window": float(getattr(args, "window", 25.0) or 25.0),
        "overlap": float(getattr(args, "overlap", 0.5)),
        "count": int(getattr(args, "count", 3) or 3),
        "channels": str(getattr(args, "channels", "auto") or "auto"),
        "format": str(getattr(args, "format", "mp3") or "mp3"),
        "with_b": not bool(getattr(args, "no_b", False)),
        "lang": str(getattr(args, "lang", "") or ""),
        "vocals": bool(getattr(args, "vocals", False)),
    }
    to_time = getattr(args, "to_time", None)
    if to_time is not None:
        body["to_time"] = float(to_time)
    payload = client.post(
        "/api/cues/export-windows",
        body,
        timeout=180 if body["vocals"] else 120,
    )
    if args.json:
        _json_out(payload)
    else:
        nxt = payload.get("next_from_tc") or "已到末尾"
        print(f"已导出 {payload.get('window_count', 0)} 个连续听音窗（下一游标：{nxt}）")
    return payload
