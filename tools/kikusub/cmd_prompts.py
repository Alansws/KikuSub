"""`kikusub prompts` — 提示词模板库 CLI（纯 stdlib）。"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import tempfile
import time
import urllib.parse
from pathlib import Path

try:
    from tools.kikusub.cli_common import CliError, Client, _json_out, table
except ImportError:  # pragma: no cover
    from cli_common import CliError, Client, _json_out, table  # type: ignore[no-redef]


def _validate_prompt_placeholders(category: str, content: str) -> list[str]:
    """校验模板内容是否包含该分类必需的占位符，返回缺失列表。"""
    cat = str(category or "").strip()
    text = str(content or "")
    missing: list[str] = []
    if cat in ("translate", "polish_single"):
        if "{{SRT}}" not in text and "__SRT__" not in text:
            missing.append("{{SRT}}")
    elif cat == "polish_dual":
        if "{{SRT_A}}" not in text and "__SRT_A__" not in text:
            missing.append("{{SRT_A}}")
        if "{{SRT_B}}" not in text and "__SRT_B__" not in text:
            missing.append("{{SRT_B}}")
    return missing


def _detect_placeholders(content: str) -> list[str]:
    candidates = ("{{SRT}}", "__SRT__", "{{SRT_A}}", "__SRT_A__", "{{SRT_B}}", "__SRT_B__", "{{LANG}}", "__LANG__")
    return [tok for tok in candidates if tok in str(content or "")]


def prompt_state_path(client: Client, chapter: str = "") -> Path:
    ch = str(chapter or "").strip()
    suffix = f"_{hashlib.sha1(ch.encode('utf-8')).hexdigest()[:8]}" if ch else ""
    return (
        Path(tempfile.gettempdir())
        / f"kikusub_prompt_state_{client.port}_{client.project_id or 'default'}{suffix}.json"
    )


def _record_prompt_render_state(client: Client, payload: dict, *, chapter: str = "") -> None:
    """将最近一次 prompts render 元信息按 (port, project_id, chapter_hash) 原子隔离落盘。"""
    try:
        kind = str(payload.get("category") or "").strip()
        if kind.startswith("polish"):
            slot = "polish"
        elif kind == "translate":
            slot = "translate"
        else:
            slot = kind or "translate"
        ch = str(chapter or payload.get("chapter") or "").strip()
        state_path = prompt_state_path(client, ch)
        existing: dict = {}
        if state_path.exists():
            try:
                loaded = json.loads(state_path.read_text(encoding="utf-8"))
                if isinstance(loaded, dict):
                    existing = loaded
            except (OSError, ValueError):
                existing = {}
        existing[slot] = {
            "kind": slot,
            "lang": str(payload.get("lang") or ""),
            "from": int(payload.get("from") or 1),
            "to": int(payload.get("to") or 0),
            "total": int(payload.get("total") or 0),
            "chapter": ch,
            "ts": time.time(),
        }
        state_path.parent.mkdir(parents=True, exist_ok=True)
        fd, tmp_name = tempfile.mkstemp(prefix=".kikusub_ps_", dir=str(state_path.parent))
        try:
            with os.fdopen(fd, "w", encoding="utf-8") as fh:
                fh.write(json.dumps(existing, ensure_ascii=False))
            os.replace(tmp_name, state_path)
        except Exception:
            try:
                os.unlink(tmp_name)
            except OSError:
                pass
            raise
    except Exception:  # noqa: BLE001 - 新鲜度记录失败绝不阻断渲染
        pass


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
        missing = _validate_prompt_placeholders(str(args.category), content)
        if missing and not getattr(args, "allow_missing_placeholder", False):
            raise CliError(
                f"模板内容缺少必需占位符：{', '.join(missing)}"
                "（如确需保存请显式传 --allow-missing-placeholder）"
            )
        if getattr(args, "dry_run", False):
            payload = {
                "dry_run": True,
                "category": str(args.category),
                "chars": len(content),
                "placeholders": _detect_placeholders(content),
                "missing_placeholders": missing,
            }
            if args.json:
                _json_out(payload)
            else:
                print(
                    f"[dry-run] 模板校验通过：{args.category} · {payload['chars']} 字"
                    f" · 占位符 {', '.join(payload['placeholders']) or '无'}"
                )
            return payload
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
        has_content = bool(getattr(args, "file", None)) or getattr(args, "content", None) is not None
        missing: list[str] = []
        cat = "translate"
        if has_content:
            content = _read_prompt_content(args)
            patch["content"] = content
            listing = client.get("/api/prompts")
            for tpl in (listing.get("templates") or []):
                if isinstance(tpl, dict) and str(tpl.get("id") or "") == str(args.template_id):
                    cat = str(tpl.get("category") or "translate")
                    break
            missing = _validate_prompt_placeholders(cat, content)
            if missing and not getattr(args, "allow_missing_placeholder", False):
                raise CliError(
                    f"模板内容缺少必需占位符：{', '.join(missing)}"
                    "（如确需保存请显式传 --allow-missing-placeholder）"
                )
        if not patch:
            raise CliError("请至少指定 --name / --description / --file / --content 之一")
        if getattr(args, "dry_run", False):
            content_val = str(patch.get("content") or "")
            payload = {
                "dry_run": True,
                "template_id": str(args.template_id),
                "category": cat,
                "fields": sorted(patch.keys()),
                "chars": len(content_val),
                "placeholders": _detect_placeholders(content_val),
                "missing_placeholders": missing,
            }
            if args.json:
                _json_out(payload)
            else:
                print(
                    f"[dry-run] 模板更新校验通过：{args.template_id}（{cat}）"
                    f" · 字段 {', '.join(payload['fields'])}"
                )
            return payload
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

    if action == "render":
        sensitive = client.is_sensitive()
        out_arg = str(getattr(args, "out", "") or "").strip()
        if sensitive and not out_arg:
            raise CliError("敏感隔离模式下禁止直接回显渲染后的提示词正文；请传 --out <文件> 落盘")
        params: dict[str, object] = {
            "kind": str(getattr(args, "kind", "translate") or "translate"),
            "lang": str(getattr(args, "lang", "zh-Hans") or "zh-Hans"),
            "mode": str(getattr(args, "mode", "single") or "single"),
        }
        template_id = str(getattr(args, "template_id", "") or "").strip()
        if template_id:
            params["template_id"] = template_id
        from_idx = getattr(args, "from_index", None)
        if from_idx is not None:
            params["from_index"] = int(from_idx)
        to_idx = getattr(args, "to_index", None)
        if to_idx is not None:
            params["to_index"] = int(to_idx)
        indices = str(getattr(args, "indices", "") or "").strip()
        if indices:
            params["indices"] = indices
        style_profile = str(getattr(args, "style_profile", "") or "").strip()
        if style_profile in {"off", "关闭"}:
            params["style_profile"] = "off"
        elif style_profile:
            params["style_profile"] = style_profile
        elif params["kind"] == "translate":
            params["style_profile"] = "auto"
        background = str(getattr(args, "background", "") or "").strip()
        if background:
            if sensitive:
                raise CliError("敏感隔离模式下禁止通过 --background 传入明文背景")
            params["background"] = background
        chapter_arg = str(getattr(args, "chapter", "") or "").strip()
        if chapter_arg:
            if not getattr(client, "lease", ""):
                raise CliError(
                    "prompts render --chapter 为并行分章章内 1..N 专用，请先 `chapters claim` 并传 --lease"
                )
            params["chapter"] = chapter_arg
        qs = urllib.parse.urlencode(params)
        payload = client.get(f"/api/ai/prompt?{qs}")
        _record_prompt_render_state(client, payload, chapter=chapter_arg)
        prompt_text = str(payload.get("prompt") or "")
        if out_arg:
            out_path = Path(out_arg).expanduser()
            out_path.parent.mkdir(parents=True, exist_ok=True)
            out_path.write_text(prompt_text, encoding="utf-8")
            result = {k: v for k, v in payload.items() if k != "prompt"}
            result["out"] = str(out_path.resolve())
            if sensitive:
                result["mode"] = "sensitive"
                result["redacted"] = True
            if args.json:
                _json_out(result)
            else:
                print(
                    f"已渲染提示词 → {result['out']}"
                    f"（模板 {result.get('template_name') or result.get('template_id') or '—'} · "
                    f"{result.get('count', 0)} 条 · {result.get('chars', len(prompt_text))} 字）"
                )
            return result
        if args.json:
            _json_out(payload)
        else:
            print(prompt_text)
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

    pren = psub.add_parser(
        "render",
        parents=[child],
        help="按当前选中模板渲染完整提示词（自动拼入术语表、风格记忆与分段字幕）",
    )
    pren.add_argument("--kind", default="translate", choices=["translate", "polish"], help="提示词类型（默认 translate）")
    pren.add_argument("--lang", default="zh-Hans", help="目标语言（仅 translate 生效，默认 zh-Hans）")
    pren.add_argument("--mode", default="single", choices=["single", "dual"], help="润色模式（single 或 dual）")
    pren.add_argument("--template-id", dest="template_id", default="", help="可选：指定模板 ID；留空则使用软件当前选中的模板")
    pren.add_argument("--from", dest="from_index", type=int, default=None, help="可选：1-based 起始字幕条号（分批渲染）")
    pren.add_argument("--to", dest="to_index", type=int, default=None, help="可选：1-based 结束字幕条号（分批渲染）")
    pren.add_argument("--indices", default="", help="可选：稀疏补译条号（如 12,40-44，仅 translate）")
    pren.add_argument(
        "--style-profile",
        dest="style_profile",
        default="",
        help="可选：指定风格记忆分组 ID（translate 默认 auto 自动使用当前活跃分组；传 off 关闭）",
    )
    pren.add_argument("--background", default="", help="可选：补充作品背景说明（敏感模式禁用）")
    pren.add_argument("--chapter", default="", help="并行分章模式专用：指定章节（须配合 --lease）")
    pren.add_argument("--out", default="", help="可选：将渲染后的完整提示词写入文件（敏感模式必填）")
    pren.set_defaults(func=cmds["cmd_prompts"])

    pc = psub.add_parser("create", parents=[child], help="新建提示词模板")
    pc.add_argument("--name", required=True, help="模板名称")
    pc.add_argument("--category", default="translate", choices=["polish_single", "polish_dual", "translate"], help="模板分类")
    pc.add_argument("--description", default="", help="模板说明")
    pc.add_argument("--file", default="", help="从文本文件读取模板内容")
    pc.add_argument("--content", default="", help="直接传入模板内容")
    pc.add_argument("--allow-missing-placeholder", dest="allow_missing_placeholder", action="store_true", help="允许缺少必需占位符")
    pc.add_argument("--dry-run", dest="dry_run", action="store_true", help="仅做占位符校验与预览，不写库")
    pc.set_defaults(func=cmds["cmd_prompts"])

    pu = psub.add_parser("update", parents=[child], help="更新提示词模板")
    pu.add_argument("template_id", help="模板 ID")
    pu.add_argument("--name", default=None, help="新名称")
    pu.add_argument("--description", default=None, help="新说明")
    pu.add_argument("--file", default="", help="从文件更新内容")
    pu.add_argument("--content", default=None, help="直接更新内容")
    pu.add_argument("--allow-missing-placeholder", dest="allow_missing_placeholder", action="store_true", help="允许缺少必需占位符")
    pu.add_argument("--dry-run", dest="dry_run", action="store_true", help="仅做占位符校验与预览，不写库")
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
