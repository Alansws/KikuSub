"""作品集 / 文件夹（Collection）CLI 命令实现。"""

from __future__ import annotations

from pathlib import Path
from typing import Any

try:
    from tools.kikusub.cli_common import Client, _json_out
except ImportError:  # pragma: no cover
    from cli_common import Client, _json_out  # type: ignore[no-redef]


def _print_table(headers: list[str], rows: list[list[str]]) -> None:
    widths = [len(h) for h in headers]
    for row in rows:
        for i, cell in enumerate(row):
            widths[i] = max(widths[i], len(cell))
    fmt = "  ".join(f"{{:<{w}}}" for w in widths)
    print(fmt.format(*headers))
    print("  ".join("-" * w for w in widths))
    for row in rows:
        print(fmt.format(*row))


def _resolve_local_paths(raw_paths: list[str]) -> list[str]:
    out: list[str] = []
    for raw in raw_paths:
        text = str(raw or "").strip()
        if not text:
            continue
        p = Path(text).expanduser()
        try:
            out.append(str(p.resolve()))
        except OSError:
            out.append(str(p))
    return out


def cmd_collection(client: Client, args: Any) -> dict:
    action = str(getattr(args, "collection_action", "list") or "list").strip()

    if action == "list":
        res = client.get("/api/collections")
        if args.json:
            _json_out(res)
            return res
        items = res.get("items") or []
        if not items:
            print("暂无作品集文件夹。")
            return res
        rows = []
        for idx, col in enumerate(items, 1):
            rows.append([
                str(idx),
                str(col.get("collection_id") or ""),
                str(col.get("name") or ""),
                f"{col.get('transcribed_count', 0)}/{col.get('track_count', 0)}",
                f"{col.get('translated_count', 0)}/{col.get('track_count', 0)}",
                str(col.get("style_profile_name") or col.get("style_profile_id") or "-"),
                str(col.get("glossary_count", 0)),
            ])
        _print_table(
            ["#", "ID", "名称", "已转写", "已译", "风格分组", "词表"],
            rows,
        )
        return res

    if action == "show":
        cid = str(getattr(args, "collection_id", "") or "").strip()
        res = client.get(f"/api/collections/{cid}")
        if args.json:
            _json_out(res)
            return res
        col = res.get("collection") or {}
        print(f"作品集：{col.get('name', '')} ({col.get('collection_id', cid)})")
        if col.get("style_profile_id"):
            print(f"风格分组：{col.get('style_profile_name', '')} ({col.get('style_profile_id')})")
        if col.get("root_dir"):
            print(f"源目录：{col.get('root_dir')}")
        if col.get("notes"):
            print(f"备注：{col.get('notes')}")
        members = col.get("members") or []
        rows = [
            [
                str(i),
                str(m.get("project_id") or ""),
                str(m.get("name") or ""),
                str(m.get("cue_count", 0)),
                ",".join(m.get("translation_langs") or []) or "-",
            ]
            for i, m in enumerate(members, 1)
        ]
        if rows:
            _print_table(["#", "Project ID", "文件名", "条数", "译文"], rows)
        return res

    if action == "create":
        media_paths = _resolve_local_paths(list(getattr(args, "paths", None) or []))
        project_ids = [str(p).strip() for p in (getattr(args, "project_ids", None) or []) if str(p).strip()]
        root_dir = str(getattr(args, "root_dir", "") or "").strip()
        if root_dir:
            root_dir = str(Path(root_dir).expanduser().resolve())
        name = str(getattr(args, "name", "") or "").strip()
        if not name:
            if root_dir:
                name = Path(root_dir).name
            elif media_paths:
                name = Path(media_paths[0]).parent.name
            else:
                name = "未命名作品集"

        payload: dict[str, Any] = {
            "name": name,
            "root_dir": root_dir,
            "media_paths": media_paths,
            "project_ids": project_ids,
            "notes": str(getattr(args, "notes", "") or "").strip(),
        }
        style_profile = str(getattr(args, "style_profile", "") or "").strip()
        new_style = str(getattr(args, "new_style_profile", "") or "").strip()
        if style_profile:
            payload["style_profile_id"] = style_profile
        elif new_style:
            payload["create_style_profile"] = {
                "name": new_style,
                "inherit_default": bool(getattr(args, "inherit_default", False)),
            }

        res = client.post("/api/collections", payload)
        if args.json:
            _json_out(res)
            return res
        col = res.get("collection") or {}
        print(f"已创建作品集：{col.get('name', '')} ({col.get('collection_id', '')})，共 {res.get('created_count', 0)} 轨")
        return res

    if action == "update":
        cid = str(getattr(args, "collection_id", "") or "").strip()
        payload = {}
        if getattr(args, "name", None) is not None:
            payload["name"] = str(args.name)
        if getattr(args, "root_dir", None) is not None:
            payload["root_dir"] = str(args.root_dir)
        if getattr(args, "style_profile", None) is not None:
            payload["style_profile_id"] = str(args.style_profile)
        if getattr(args, "notes", None) is not None:
            payload["notes"] = str(args.notes)
        res = client.patch(f"/api/collections/{cid}", payload)
        if args.json:
            _json_out(res)
            return res
        col = res.get("collection") or {}
        print(f"已更新作品集：{col.get('name', '')} ({col.get('collection_id', cid)})")
        return res

    if action == "add":
        cid = str(getattr(args, "collection_id", "") or "").strip()
        media_paths = _resolve_local_paths(list(getattr(args, "paths", None) or []))
        project_ids = [str(p).strip() for p in (getattr(args, "project_ids", None) or []) if str(p).strip()]
        res = client.post(
            f"/api/collections/{cid}/members",
            {"media_paths": media_paths, "project_ids": project_ids},
        )
        if args.json:
            _json_out(res)
            return res
        print(f"已向作品集 {cid} 追加 {res.get('added_count', 0)} 条成员")
        return res

    if action == "remove":
        cid = str(getattr(args, "collection_id", "") or "").strip()
        pid = str(getattr(args, "project_id", "") or "").strip()
        res = client.delete(f"/api/collections/{cid}/members/{pid}")
        if args.json:
            _json_out(res)
            return res
        print(f"已将工程 {pid} 移出作品集 {cid}")
        return res

    if action == "delete":
        cid = str(getattr(args, "collection_id", "") or "").strip()
        if not bool(getattr(args, "yes", False)):
            raise SystemExit("解散作品集需要传入 --yes 确认（不会删除原媒体与工程文件）")
        res = client.delete(f"/api/collections/{cid}")
        if args.json:
            _json_out(res)
            return res
        print(f"已解散作品集 {cid}（原媒体与工程未删）")
        return res

    raise SystemExit(f"未知子动作：{action}")


def register_collection_parser(sub: Any, child: Any, cmds: dict[str, Any]) -> None:
    col = sub.add_parser("collection", parents=[child], help="作品集文件夹归档与整包入库")
    csub = col.add_subparsers(dest="collection_action", required=True)

    csub.add_parser("list", parents=[child], help="列出全部作品集").set_defaults(func=cmds["cmd_collection"])

    c_create = csub.add_parser("create", parents=[child], help="创建作品集并批量注册成员轨")
    c_create.add_argument("--name", default="", help="作品集展示名称（省略时取目录名）")
    c_create.add_argument("--root-dir", dest="root_dir", default="", help="源目录路径")
    c_create.add_argument("--style-profile", dest="style_profile", default="", help="绑定已有风格分组 ID 或名称")
    c_create.add_argument("--new-style-profile", dest="new_style_profile", default="", help="新建并绑定专属风格分组名称")
    c_create.add_argument("--inherit-default", dest="inherit_default", action="store_true", help="新建风格分组时继承 default 规则")
    c_create.add_argument("--notes", default="", help="轻量参考备注")
    c_create.add_argument("--project-id", dest="project_ids", action="append", default=[], help="已有工程 ID（可多次传入）")
    c_create.add_argument("paths", nargs="*", help="要批量录入的媒体文件路径")
    c_create.set_defaults(func=cmds["cmd_collection"])

    c_show = csub.add_parser("show", parents=[child], help="查看作品集详情与成员列表")
    c_show.add_argument("collection_id", help="作品集 ID（col_...）")
    c_show.set_defaults(func=cmds["cmd_collection"])

    c_upd = csub.add_parser("update", parents=[child], help="更新作品集名称、风格分组或备注")
    c_upd.add_argument("collection_id", help="作品集 ID（col_...）")
    c_upd.add_argument("--name", default=None, help="新名称")
    c_upd.add_argument("--root-dir", dest="root_dir", default=None, help="新源目录")
    c_upd.add_argument("--style-profile", dest="style_profile", default=None, help="绑定风格分组 ID/名称（空串解除）")
    c_upd.add_argument("--notes", default=None, help="新备注")
    c_upd.set_defaults(func=cmds["cmd_collection"])

    c_add = csub.add_parser("add", parents=[child], help="向作品集追加成员轨")
    c_add.add_argument("collection_id", help="作品集 ID（col_...）")
    c_add.add_argument("--project-id", dest="project_ids", action="append", default=[], help="已有工程 ID（可多次传入）")
    c_add.add_argument("paths", nargs="*", help="要追加的媒体文件路径")
    c_add.set_defaults(func=cmds["cmd_collection"])

    c_rem = csub.add_parser("remove", parents=[child], help="将单个工程移出作品集")
    c_rem.add_argument("collection_id", help="作品集 ID（col_...）")
    c_rem.add_argument("project_id", help="工程 ID（prj_...）")
    c_rem.set_defaults(func=cmds["cmd_collection"])

    c_del = csub.add_parser("delete", parents=[child], help="解散作品集（不删原媒体与工程）")
    c_del.add_argument("collection_id", help="作品集 ID（col_...）")
    c_del.add_argument("--yes", action="store_true", help="确认解散")
    c_del.set_defaults(func=cmds["cmd_collection"])
