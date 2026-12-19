"""`kikusub backup` — 全局用户资产持久化快照与回滚 CLI（纯 stdlib）。"""

from __future__ import annotations

import time
import urllib.parse

try:
    from tools.kikusub.cli_common import CliError, Client, _json_out, table
except ImportError:  # pragma: no cover
    from cli_common import CliError, Client, _json_out, table  # type: ignore[no-redef]

DOMAINS = ("lexicon", "style", "prompts", "glossary_global")
DOMAIN_CHOICES = ("all", *DOMAINS)


def _fmt_time(ts: float | int | None) -> str:
    if not ts:
        return ""
    try:
        return time.strftime("%Y-%m-%d %H:%M:%S", time.localtime(float(ts)))
    except (TypeError, ValueError, OSError):
        return str(ts)


def _fmt_summary(summary: dict | None) -> str:
    if not isinstance(summary, dict) or not summary:
        return "-"
    return " ".join(f"{k}={v}" for k, v in summary.items())


def cmd_backup(client: Client, args) -> dict:
    action = str(getattr(args, "backup_action", "") or "").strip()

    if action == "list":
        domain = str(getattr(args, "domain", "all") or "all")
        limit = int(getattr(args, "limit", 30) or 30)
        query = urllib.parse.urlencode({"domain": domain, "limit": limit})
        payload = client.get(f"/api/assets/snapshots?{query}")
        if getattr(args, "json", False):
            _json_out(payload)
            return payload
        items = payload.get("items") or []
        if not items:
            print("（暂无资产快照）")
            return payload
        rows = [
            [
                str(item.get("id") or ""),
                str(item.get("domain") or ""),
                str(item.get("source") or ""),
                _fmt_time(item.get("created_at")),
                _fmt_summary(item.get("summary")),
                str(item.get("label") or ""),
            ]
            for item in items
        ]
        print(table(["ID", "域", "来源", "时间", "摘要", "说明"], rows))
        return payload

    if action == "create":
        domain = str(getattr(args, "domain", "all") or "all")
        label = str(getattr(args, "label", "") or "")
        payload = client.post("/api/assets/snapshots", {"domain": domain, "label": label})
        if getattr(args, "json", False):
            _json_out(payload)
            return payload
        created = payload.get("created") or []
        if not created:
            print("（未生成新快照：目标资产文件不存在）")
            return payload
        rows = [
            [
                str(item.get("id") or ""),
                str(item.get("domain") or ""),
                _fmt_summary(item.get("summary")),
                str(item.get("label") or ""),
            ]
            for item in created
        ]
        print(table(["ID", "域", "摘要", "说明"], rows))
        return payload

    if action == "restore":
        if not getattr(args, "yes", False):
            raise CliError("恢复资产快照会覆盖当前磁盘文件，请显式传入 --yes 确认（恢复前仍会自动打 pre_restore 备份）")
        domain = urllib.parse.quote(str(args.domain), safe="")
        snap_id = urllib.parse.quote(str(args.snapshot_id), safe="")
        payload = client.post(f"/api/assets/snapshots/{domain}/{snap_id}/restore", {})
        if getattr(args, "json", False):
            _json_out(payload)
            return payload
        print(
            f"已恢复 {payload.get('domain')} -> {payload.get('restored_id')}"
            f"（恢复前备份：{payload.get('pre_restore_id') or '无'}）"
        )
        return payload

    if action == "delete":
        if not getattr(args, "yes", False):
            raise CliError("删除快照不可恢复，请显式传入 --yes 确认")
        domain = urllib.parse.quote(str(args.domain), safe="")
        snap_id = urllib.parse.quote(str(args.snapshot_id), safe="")
        payload = client.delete(f"/api/assets/snapshots/{domain}/{snap_id}")
        if getattr(args, "json", False):
            _json_out(payload)
            return payload
        print(f"已删除快照 {args.domain}/{payload.get('deleted')}")
        return payload

    raise CliError(f"未知 backup 子命令：{action!r}")


def register_backup_parser(sub, child, cmds) -> None:
    bp = sub.add_parser("backup", parents=[child], help="管理全局用户资产持久化快照与回滚")
    bsub = bp.add_subparsers(dest="backup_action", required=True)

    bl = bsub.add_parser("list", parents=[child], help="列出资产快照（仅元数据与计数摘要）")
    bl.add_argument("--domain", default="all", choices=DOMAIN_CHOICES, help="资产域（默认 all）")
    bl.add_argument("--limit", type=int, default=30, help="最多返回条数（默认 30）")
    bl.set_defaults(func=cmds["cmd_backup"])

    bc = bsub.add_parser("create", parents=[child], help="手动创建资产快照检查点")
    bc.add_argument("--domain", default="all", choices=DOMAIN_CHOICES, help="资产域（默认 all）")
    bc.add_argument("--label", default="", help="快照说明")
    bc.set_defaults(func=cmds["cmd_backup"])

    br = bsub.add_parser("restore", parents=[child], help="可逆恢复指定快照（自动前置 pre_restore 备份）")
    br.add_argument("domain", choices=DOMAINS, help="目标资产域")
    br.add_argument("snapshot_id", help="快照 ID（或 latest）")
    br.add_argument("--yes", action="store_true", help="确认覆盖当前磁盘资产")
    br.set_defaults(func=cmds["cmd_backup"])

    bd = bsub.add_parser("delete", parents=[child], help="删除指定资产快照")
    bd.add_argument("domain", choices=DOMAINS, help="目标资产域")
    bd.add_argument("snapshot_id", help="快照 ID")
    bd.add_argument("--yes", action="store_true", help="确认删除")
    bd.set_defaults(func=cmds["cmd_backup"])
