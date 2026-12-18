"""Phase 4 核对台高频编辑/译文/B轨/书签命令组 argparse 注册（拆分自 cmd_parser.py）。"""

from __future__ import annotations

import argparse
from typing import Callable


def register_cues_extra_parser(
    sub,
    child: argparse.ArgumentParser,
    cmds: dict,
    parse_timecode: Callable[[str], float],
) -> None:
    ci = sub.add_parser("cues-import", parents=[child], help="导入本地字幕文件覆盖当前主轨")
    ci.add_argument("path", help="字幕文件路径（SRT/VTT）")
    ci.set_defaults(func=cmds["cmd_cues_import"])

    ra = sub.add_parser("replace-all", parents=[child], help="全片字幕查找替换（默认 dry-run 预览）")
    ra.add_argument("--find", required=True, help="查找文本或正则")
    ra.add_argument("--replace", required=True, help="替换为文本")
    ra.add_argument("--regex", action="store_true", help="按正则表达式匹配")
    ra.add_argument("--apply", action="store_true", help="实际提交写回并压历史检查点")
    ra.add_argument("--label", default="", help="检查点说明")
    ra.set_defaults(func=cmds["cmd_replace_all"])

    unc_p = sub.add_parser("uncertain", parents=[child], help="管理核对台疑难句标记")
    usub = unc_p.add_subparsers(dest="uncertain_action", required=True)
    usub.add_parser("list", parents=[child], help="列出疑难句标记").set_defaults(func=cmds["cmd_uncertain"])
    u_mk = usub.add_parser("mark", parents=[child], help="标记或取消标记某句")
    u_mk.add_argument("index", type=int, help="1-based 字幕条号")
    u_mk.add_argument("--on", action="store_true", help="设为疑难")
    u_mk.add_argument("--off", action="store_true", help="取消疑难")
    u_mk.add_argument("--label", default="", help="说明")
    u_mk.set_defaults(func=cmds["cmd_uncertain"])
    usub.add_parser("clear", parents=[child], help="清空全部疑难标记").set_defaults(func=cmds["cmd_uncertain"])

    dr_p = sub.add_parser("draft", parents=[child], help="字幕草稿状态、保存与恢复")
    dsub = dr_p.add_subparsers(dest="draft_action", required=True)
    dsub.add_parser("status", parents=[child], help="查看草稿状态").set_defaults(func=cmds["cmd_draft"])
    dsub.add_parser("save", parents=[child], help="立即保存草稿").set_defaults(func=cmds["cmd_draft"])
    dsub.add_parser("restore", parents=[child], help="从草稿恢复字幕").set_defaults(func=cmds["cmd_draft"])

    tr_p = sub.add_parser("translate", parents=[child], help="管理译文轨（列表、单句修改、导入、替换、撤回）")
    tsub = tr_p.add_subparsers(dest="translate_action", required=True)
    tsub.add_parser("list", parents=[child], help="列出已加载译文轨").set_defaults(func=cmds["cmd_translate"])
    tr_ed = tsub.add_parser("edit", parents=[child], help="修改单句译文")
    tr_ed.add_argument("index", type=int, help="1-based 字幕条号")
    tr_ed.add_argument("--lang", required=True, help="译文语种（如 zh-Hans）")
    tr_ed.add_argument("--text", required=True, help="新译文内容")
    tr_ed.set_defaults(func=cmds["cmd_translate"])
    tr_imp = tsub.add_parser("import", parents=[child], help="导入本地译文文件")
    tr_imp.add_argument("--lang", required=True, help="译文语种")
    tr_imp.add_argument("--file", required=True, help="SRT/VTT 文件路径")
    tr_imp.set_defaults(func=cmds["cmd_translate"])
    tr_rep = tsub.add_parser("replace", parents=[child], help="整轨查找替换或从 JSON 整表替换")
    tr_rep.add_argument("--lang", required=True, help="译文语种")
    tr_rep.add_argument("--file", default="", help="包含 texts 数组的 JSON 文件")
    tr_rep.add_argument("--find", default="", help="查找文本或正则")
    tr_rep.add_argument("--replace", default="", help="替换为文本")
    tr_rep.add_argument("--regex", action="store_true", help="按正则表达式匹配")
    tr_rep.add_argument("--apply", action="store_true", help="实际提交写回")
    tr_rep.set_defaults(func=cmds["cmd_translate"])
    tr_un = tsub.add_parser("undo", parents=[child], help="撤回译文轨上一步修改")
    tr_un.add_argument("--lang", required=True, help="译文语种")
    tr_un.set_defaults(func=cmds["cmd_translate"])
    tr_del = tsub.add_parser("delete", parents=[child], help="删除指定语种译文轨")
    tr_del.add_argument("--lang", required=True, help="译文语种")
    tr_del.set_defaults(func=cmds["cmd_translate"])

    alt_p = sub.add_parser("alt", parents=[child], help="管理双引擎复核 B 轨")
    asub = alt_p.add_subparsers(dest="alt_action", required=True)
    asub.add_parser("status", parents=[child], help="查看 B 轨状态").set_defaults(func=cmds["cmd_alt"])
    a_imp = asub.add_parser("import", parents=[child], help="导入字幕作为 B 轨")
    a_imp.add_argument("path", help="字幕文件路径")
    a_imp.set_defaults(func=cmds["cmd_alt"])
    a_pro = asub.add_parser("promote", parents=[child], help="将 B 轨转正为主轨")
    a_pro.add_argument("--mode", choices=["auto", "range", "all"], default="auto", help="替换模式")
    a_pro.add_argument("--keep-alt", action="store_true", help="转正后保留 B 轨对照")
    a_pro.add_argument("--from", dest="start", type=parse_timecode, default=None, help="区间起点")
    a_pro.add_argument("--to", dest="end", type=parse_timecode, default=None, help="区间终点")
    a_pro.add_argument("--confirm-trim", action="store_true", help="确认截断范围外主轨")
    a_pro.set_defaults(func=cmds["cmd_alt"])
    asub.add_parser("clear", parents=[child], help="清空 B 轨").set_defaults(func=cmds["cmd_alt"])

    bm_p = sub.add_parser("bookmark", parents=[child], help="管理审阅校对断点书签")
    bmsub = bm_p.add_subparsers(dest="bookmark_action", required=True)
    bmsub.add_parser("get", parents=[child], help="读取当前书签").set_defaults(func=cmds["cmd_bookmark"])
    bm_s = bmsub.add_parser("set", parents=[child], help="设置校对断点书签")
    bm_s.add_argument("--time", type=parse_timecode, default=None, help="时间码")
    bm_s.add_argument("--cue-index", type=int, default=None, help="1-based 字幕条号")
    bm_s.add_argument("--label", default="", help="书签说明")
    bm_s.set_defaults(func=cmds["cmd_bookmark"])
    bmsub.add_parser("clear", parents=[child], help="清除书签").set_defaults(func=cmds["cmd_bookmark"])
