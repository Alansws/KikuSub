"""`kikusub batch` — 多文件批量处理队列 CLI（纯 stdlib）。"""

from __future__ import annotations

import argparse
import sys
import time
from pathlib import Path

try:
    from tools.kikusub.cli_common import (
        CliError,
        Client,
        EXIT_JOB_FAILED,
        _fmt_dur,
        _json_out,
        _tc,
        table,
    )
except ImportError:  # pragma: no cover
    from cli_common import (  # type: ignore[no-redef]
        CliError,
        Client,
        EXIT_JOB_FAILED,
        _fmt_dur,
        _json_out,
        _tc,
        table,
    )


def _parse_steps(raw: str | None) -> list[str] | None:
    if raw is None or not str(raw).strip():
        return None
    return [part.strip() for part in str(raw).split(",") if part.strip()]


def _build_config_patch(args) -> dict:
    body: dict = {}
    steps = _parse_steps(getattr(args, "steps", None))
    if steps is not None:
        body["steps"] = steps
    for arg_name, field_name in (
        ("engine", "engine_key"),
        ("lang", "target_lang"),
        ("format", "export_format"),
        ("track", "export_track"),
        ("output_mode", "output_mode"),
    ):
        val = getattr(args, arg_name, None)
        if val is not None:
            body[field_name] = val
    return body


def _print_batch_snapshot(snap: dict) -> None:
    counts = snap.get("counts") or {}
    paused = bool(snap.get("paused"))
    print(
        f"批量队列  ·  {'已暂停' if paused else '运行中/就绪'}  ·  "
        f"总 {counts.get('total', 0)} / 排队 {counts.get('queued', 0)} / "
        f"进行 {counts.get('running', 0)} / 完成 {counts.get('done', 0)} / 失败 {counts.get('failed', 0)}"
    )
    items = snap.get("items") or []
    if not items:
        return
    rows = []
    for item in items:
        rows.append(
            [
                str(item.get("id") or "")[:10],
                str(item.get("title") or Path(str(item.get("media_path") or "")).name),
                str(item.get("status") or ""),
                ",".join(item.get("steps") or []),
                f"{item.get('percent', 0)}%",
                str(item.get("current_step") or ""),
                str(item.get("error") or "")[:36],
            ]
        )
    print(table(["ID", "媒体", "状态", "步骤", "进度", "当前", "错误"], rows))


def cmd_batch(client: Client, args) -> dict:
    action = str(getattr(args, "batch_action", "") or "").strip()

    if action == "list":
        payload = client.get("/api/batch")
        if args.json:
            _json_out(payload)
            return payload
        _print_batch_snapshot(payload)
        return payload

    if action == "probe":
        paths = [str(Path(p).expanduser()) for p in (getattr(args, "paths", None) or [])]
        payload = client.post("/api/batch/probe", {"media_paths": paths})
        if args.json:
            _json_out(payload)
            return payload
        rows = [
            [
                it.get("title") or Path(str(it.get("path") or "")).name,
                "是" if it.get("exists") else "否",
                _tc(it.get("duration") or 0.0),
                str(it.get("size") or 0),
                str(it.get("error") or ""),
            ]
            for it in (payload.get("items") or [])
        ]
        print(table(["名称", "存在", "时长", "字节", "错误"], rows))
        return payload

    if action == "enqueue":
        paths = [str(Path(p).expanduser()) for p in (getattr(args, "paths", None) or [])]
        body: dict = {"media_paths": paths}
        steps = _parse_steps(getattr(args, "steps", None))
        if steps is not None:
            body["steps"] = steps
        if getattr(args, "engine", None):
            body["engine_key"] = args.engine
        if getattr(args, "lang", None):
            body["target_lang"] = args.lang
        if getattr(args, "format", None):
            body["export_format"] = args.format
        if getattr(args, "track", None):
            body["export_track"] = args.track
        if getattr(args, "output_mode", None):
            body["output_mode"] = args.output_mode
        if getattr(args, "paused", False):
            body["start_paused"] = True
        payload = client.post("/api/batch/enqueue", body)
        if args.json:
            _json_out(payload)
            return payload
        added = payload.get("added") or []
        print(f"已入队 {len(added)} 项")
        _print_batch_snapshot(payload.get("snapshot") or {})
        return payload

    if action == "pause":
        payload = client.post("/api/batch/pause", {})
        if args.json:
            _json_out(payload)
            return payload
        _print_batch_snapshot(payload)
        return payload

    if action == "resume":
        payload = client.post("/api/batch/resume", {})
        if args.json:
            _json_out(payload)
            return payload
        _print_batch_snapshot(payload)
        return payload

    if action == "retry":
        item_id = str(args.item_id)
        payload = client.post(
            f"/api/batch/{item_id}/retry",
            {"start_paused": bool(getattr(args, "paused", False))},
        )
        if args.json:
            _json_out(payload)
            return payload
        print(f"已重试 {item_id}（状态：{payload.get('status')}）")
        return payload

    if action == "retry-failed":
        payload = client.post(
            "/api/batch/retry-failed",
            {"start_paused": bool(getattr(args, "paused", False))},
        )
        if args.json:
            _json_out(payload)
            return payload
        _print_batch_snapshot(payload)
        return payload

    if action == "update":
        patch = _build_config_patch(args)
        if not patch:
            raise CliError("请至少指定一项要修改的配置（--steps / --engine / --lang / --format / --track / --output-mode）")
        payload = client.patch(f"/api/batch/{args.item_id}", patch)
        if args.json:
            _json_out(payload)
            return payload
        print(f"已更新 {args.item_id}")
        return payload

    if action == "config":
        patch = _build_config_patch(args)
        if not patch:
            raise CliError("请至少指定一项要修改的配置（--steps / --engine / --lang / --format / --track / --output-mode）")
        payload = client.post("/api/batch/apply-config", patch)
        if args.json:
            _json_out(payload)
            return payload
        _print_batch_snapshot(payload)
        return payload

    if action == "reorder":
        payload = client.post("/api/batch/reorder", {"ordered_ids": list(args.ids)})
        if args.json:
            _json_out(payload)
            return payload
        _print_batch_snapshot(payload)
        return payload

    if action == "remove":
        payload = client.delete(f"/api/batch/{args.item_id}")
        if args.json:
            _json_out(payload)
            return payload
        print(f"已移除 {args.item_id}")
        return payload

    if action == "clear":
        if getattr(args, "failed", False):
            payload = client.post("/api/batch/clear-failed", {})
        elif getattr(args, "finished", False):
            payload = client.post("/api/batch/clear-finished", {})
        else:
            raise CliError("请指定 --failed 或 --finished")
        if args.json:
            _json_out(payload)
            return payload
        _print_batch_snapshot(payload)
        return payload

    if action == "wait":
        timeout = float(getattr(args, "timeout", 1800.0))
        interval = max(0.2, float(getattr(args, "interval", 1.0)))
        quiet = bool(getattr(args, "quiet", False))
        deadline = time.monotonic() + timeout
        last_line = ""
        while True:
            snap = client.get("/api/batch", timeout=15)
            counts = snap.get("counts") or {}
            queued = int(counts.get("queued") or 0)
            running = int(counts.get("running") or 0)
            paused = bool(snap.get("paused"))
            running_id = str(snap.get("running_id") or "")
            if not quiet:
                cur_title = ""
                cur_pct = 0
                for it in snap.get("items") or []:
                    if it.get("id") == running_id or it.get("status") == "running":
                        cur_title = str(it.get("title") or "")
                        cur_pct = int(it.get("percent") or 0)
                        break
                line = f"[batch] 完成 {counts.get('done', 0)}/{counts.get('total', 0)} 失败 {counts.get('failed', 0)}"
                if cur_title:
                    line += f" · {cur_title} ({cur_pct}%)"
                if line != last_line:
                    print(line, file=sys.stderr, flush=True)
                    last_line = line
            if queued == 0 and running == 0:
                if args.json:
                    _json_out(snap)
                else:
                    _print_batch_snapshot(snap)
                return snap
            if paused and running == 0:
                if args.json:
                    _json_out(snap)
                else:
                    print("批量队列已暂停且无运行中任务，停止等待", file=sys.stderr)
                    _print_batch_snapshot(snap)
                return snap
            if time.monotonic() >= deadline:
                raise CliError(f"等待批量队列超时（{int(timeout)}s）", code=EXIT_JOB_FAILED)
            time.sleep(interval)

    raise CliError(f"未知的 batch 子命令：{action}")


def register_batch_parser(sub, child: argparse.ArgumentParser, cmds: dict, job_timeout: float) -> None:
    bp = sub.add_parser("batch", parents=[child], help="管理多文件批量处理队列")
    bsub = bp.add_subparsers(dest="batch_action", required=True)

    bsub.add_parser("list", parents=[child], help="查看批量队列状态与条目").set_defaults(func=cmds["cmd_batch"])

    b_probe = bsub.add_parser("probe", parents=[child], help="探测媒体文件大小与时长")
    b_probe.add_argument("paths", nargs="+", help="媒体文件路径")
    b_probe.set_defaults(func=cmds["cmd_batch"])

    b_enq = bsub.add_parser("enqueue", parents=[child], help="将媒体文件加入批量队列")
    b_enq.add_argument("paths", nargs="+", help="媒体文件路径")
    b_enq.add_argument("--steps", default=None, help="逗号分隔步骤（默认不传即后端极简 ['transcribe']）")
    b_enq.add_argument("--engine", default=None, help="转写引擎 key")
    b_enq.add_argument("--lang", default=None, help="目标语言（如 zh-CN）")
    b_enq.add_argument("--format", default=None, help="导出格式（srt/vtt/txt/mp4）")
    b_enq.add_argument("--track", default=None, help="导出轨道（auto/orig/trans/bi）")
    b_enq.add_argument("--output-mode", default=None, help="输出位置（export_dir/beside）")
    b_enq.add_argument("--paused", action="store_true", help="入队时保持队列暂停")
    b_enq.set_defaults(func=cmds["cmd_batch"])

    bsub.add_parser("pause", parents=[child], help="暂停批量队列").set_defaults(func=cmds["cmd_batch"])
    bsub.add_parser("resume", parents=[child], help="恢复批量队列").set_defaults(func=cmds["cmd_batch"])

    b_ret = bsub.add_parser("retry", parents=[child], help="重试单个失败/已完成条目")
    b_ret.add_argument("item_id", help="条目 ID")
    b_ret.add_argument("--paused", action="store_true", help="重试后保持队列暂停")
    b_ret.set_defaults(func=cmds["cmd_batch"])

    b_retf = bsub.add_parser("retry-failed", parents=[child], help="重试全部失败条目")
    b_retf.add_argument("--paused", action="store_true", help="重试后保持队列暂停")
    b_retf.set_defaults(func=cmds["cmd_batch"])

    for name, need_id, help_text in (
        ("update", True, "修改单个排队条目配置"),
        ("config", False, "批量修改全部排队中条目配置"),
    ):
        p = bsub.add_parser(name, parents=[child], help=help_text)
        if need_id:
            p.add_argument("item_id", help="条目 ID")
        p.add_argument("--steps", default=None, help="逗号分隔步骤")
        p.add_argument("--engine", default=None, help="转写引擎 key")
        p.add_argument("--lang", default=None, help="目标语言")
        p.add_argument("--format", default=None, help="导出格式")
        p.add_argument("--track", default=None, help="导出轨道")
        p.add_argument("--output-mode", default=None, help="输出位置")
        p.set_defaults(func=cmds["cmd_batch"])

    b_ord = bsub.add_parser("reorder", parents=[child], help="重排排队条目顺序")
    b_ord.add_argument("ids", nargs="+", help="按新顺序排列的条目 ID")
    b_ord.set_defaults(func=cmds["cmd_batch"])

    b_rm = bsub.add_parser("remove", parents=[child], help="从队列移除条目")
    b_rm.add_argument("item_id", help="条目 ID")
    b_rm.set_defaults(func=cmds["cmd_batch"])

    b_clr = bsub.add_parser("clear", parents=[child], help="清理已完成或已失败条目")
    b_clr.add_argument("--failed", action="store_true", help="清理失败条目")
    b_clr.add_argument("--finished", action="store_true", help="清理已完成条目")
    b_clr.set_defaults(func=cmds["cmd_batch"])

    b_wait = bsub.add_parser("wait", parents=[child], help="单路阻塞等待批量队列跑完")
    b_wait.add_argument("--timeout", type=float, default=job_timeout, help="最长等待秒数")
    b_wait.add_argument("--interval", type=float, default=1.0, help="轮询间隔秒数（默认 1.0）")
    b_wait.add_argument("--quiet", action="store_true", help="静默，不向 stderr 打印进度")
    b_wait.set_defaults(func=cmds["cmd_batch"])
