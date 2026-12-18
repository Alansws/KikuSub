"""`kikusub prompts` — 提示词模板库 CLI（纯 stdlib）。"""

from __future__ import annotations

import argparse
import urllib.parse
from pathlib import Path

try:
    from tools.kikusub.cli_common import CliError, Client, _json_out, table
except ImportError:  # pragma: no cover
    from cli_common import CliError, Client, _json_out, table  # type: ignore[no-redef]


def _read_prompt_content(args) -> str:
    file_arg = str(getattr(args, "file", "") or "").strip()
    if file_arg:
        p = Path(file_arg).expanduser()
        if not p.exists():
            raise CliError(f"提示词文件不存在：{p}")
        return p.read_text(encoding="utf-8")
    return str(getattr(args, "content", "") or "")


def cmd_prompts(client: Client, args) -> dict:
    action = str(getattr(args, "prompts_action", "") or "").strip()

    if action == "list":
        payload = client.get("/api/prompts")
        if args.json:
            _json_out(payload)
            return payload
        selected = payload.get("selected") or {}
        rows = [
            [
                str(t.get("id") or ""),
                str(t.get("category") or ""),
                str(t.get("name") or ""),
                "*" if selected.get(t.get("category")) == t.get("id") else "",
            ]
            for t in (payload.get("templates") or [])
        ]
        print(table(["ID", "分类", "名称", "当前"], rows))
        return payload

    if action == "create":
        content = _read_prompt_content(args)
        if not content.strip():
            raise CliError("请通过 --file 或 --content 提供非空提示词内容")
        payload = client.post(
            "/api/prompts",
            {
                "name": str(args.name),
                "category": str(args.category),
                "description": str(getattr(args, "description", "") or ""),
                "content": content,
            },
        )
        if args.json:
            _json_out(payload)
        else:
            print(f"已创建模板 {payload.get('created')}")
        return payload

    if action == "update":
        patch: dict = {}
        if getattr(args, "name", None) is not None:
            patch["name"] = args.name
        if getattr(args, "description", None) is not None:
            patch["description"] = args.description
        if getattr(args, "file", None) or getattr(args, "content", None) is not None:
            patch["content"] = _read_prompt_content(args)
        if not patch:
            raise CliError("请至少指定 --name / --description / --file / --content 之一")
        payload = client.patch(f"/api/prompts/{args.template_id}", patch)
        if args.json:
            _json_out(payload)
        else:
            print(f"已更新模板 {args.template_id}")
        return payload

    if action == "select":
        cat = str(getattr(args, "category", "") or "").strip()
        qs = ("?" + urllib.parse.urlencode({"category": cat})) if cat else ""
        payload = client.post(f"/api/prompts/{args.template_id}/select{qs}", {})
        if args.json:
            _json_out(payload)
        else:
            print(f"已选中模板 {args.template_id}")
        return payload

    if action == "delete":
        payload = client.delete(f"/api/prompts/{args.template_id}")
        if args.json:
            _json_out(payload)
        else:
            print(f"已删除模板 {args.template_id}")
        return payload

    if action == "reset":
        payload = client.post(f"/api/prompts/{args.template_id}/reset", {})
        if args.json:
            _json_out(payload)
        else:
            print(f"已重置内置模板 {args.template_id}")
        return payload

    raise CliError(f"未知的 prompts 子命令：{action}")


def register_prompts_parser(sub, child: argparse.ArgumentParser, cmds: dict) -> None:
    pp = sub.add_parser("prompts", parents=[child], help="管理润色/翻译提示词模板库")
    psub = pp.add_subparsers(dest="prompts_action", required=True)

    psub.add_parser("list", parents=[child], help="列出全部提示词模板").set_defaults(func=cmds["cmd_prompts"])

    pc = psub.add_parser("create", parents=[child], help="新建提示词模板")
    pc.add_argument("--name", required=True, help="模板名称")
    pc.add_argument("--category", default="translate", choices=["polish_single", "polish_dual", "translate"], help="模板分类")
    pc.add_argument("--description", default="", help="模板说明")
    pc.add_argument("--file", default="", help="从文本文件读取模板内容")
    pc.add_argument("--content", default="", help="直接传入模板内容")
    pc.set_defaults(func=cmds["cmd_prompts"])

    pu = psub.add_parser("update", parents=[child], help="更新提示词模板")
    pu.add_argument("template_id", help="模板 ID")
    pu.add_argument("--name", default=None, help="新名称")
    pu.add_argument("--description", default=None, help="新说明")
    pu.add_argument("--file", default="", help="从文件更新内容")
    pu.add_argument("--content", default=None, help="直接更新内容")
    pu.set_defaults(func=cmds["cmd_prompts"])

    ps = psub.add_parser("select", parents=[child], help="设为当前启用模板")
    ps.add_argument("template_id", help="模板 ID")
    ps.add_argument("--category", default="", help="可选：模板分类（query 参数）")
    ps.set_defaults(func=cmds["cmd_prompts"])

    pd = psub.add_parser("delete", parents=[child], help="删除自定义模板")
    pd.add_argument("template_id", help="模板 ID")
    pd.set_defaults(func=cmds["cmd_prompts"])

    pr = psub.add_parser("reset", parents=[child], help="重置内置模板为默认内容")
    pr.add_argument("template_id", help="模板 ID")
    pr.set_defaults(func=cmds["cmd_prompts"])
