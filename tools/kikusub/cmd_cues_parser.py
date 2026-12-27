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

    cp = sub.add_parser("cues-patch", parents=[child], help="从 JSON 文件批量执行合并、删除与插入（仅占 1 步撤销）")
    cp.add_argument("--file", required=True, help="JSON 文件路径（{\"ops\": [...]} 或直接数组 [...]）")
    cp.add_argument("--dry-run", action="store_true", help="仅预演校验，不落盘不压撤销栈")
    cp.add_argument("--label", default="", help="可选撤销栈说明")
    cp.add_argument("--chapter", default="", help="并行分章模式专用：指定章节并按章内 1..N 寻址（须配合 --lease）")
    cp.set_defaults(func=cmds["cmd_cues_patch"])

    ra = sub.add_parser("replace-all", parents=[child], help="全片字幕查找替换（默认 dry-run 预览）")
    ra.add_argument("--find", required=True, help="查找文本或正则")
    ra.add_argument("--replace", required=True, help="替换为文本")
    ra.add_argument("--regex", action="store_true", help="按正则表达式匹配")
    ra.add_argument("--apply", action="store_true", help="实际提交写回并压历史检查点")
    ra.add_argument("--label", default="", help="检查点说明")
    ra.set_defaults(func=cmds["cmd_replace_all"])

    unc_p = sub.add_parser("uncertain", parents=[child], help="管理核对台疑难句协同工作流（v2）")
    usub = unc_p.add_subparsers(dest="uncertain_action", required=True)
    u_ls = usub.add_parser("list", parents=[child], help="列出疑难句富列表")
    u_ls.add_argument("--status", choices=["open", "reviewed", "needs_human", "all"], default="all", help="按状态筛选")
    u_ls.add_argument("--with-context", type=int, default=0, help="附带前后 N 句上下文")
    u_ls.add_argument("--include-rules", action="store_true", help="附带专名词表与活跃风格规则")
    u_ls.add_argument("--chapter", default="", help="按章节名或 ID 筛选")
    u_ls.add_argument("--from", dest="start", type=int, default=None, help="起始 1-based 条号")
    u_ls.add_argument("--to", dest="end", type=int, default=None, help="结束 1-based 条号")
    u_ls.set_defaults(func=cmds["cmd_uncertain"])

    u_mk = usub.add_parser("mark", parents=[child], help="标记或取消标记某句")
    u_mk.add_argument("index", type=int, help="1-based 字幕条号")
    u_mk.add_argument("--on", action="store_true", help="设为疑难")
    u_mk.add_argument("--off", action="store_true", help="取消疑难")
    u_mk.add_argument("--note", default=None, help="可选人工备注")
    u_mk.add_argument("--status", choices=["open", "reviewed", "needs_human"], default=None, help="可选初始状态")
    u_mk.add_argument("--label", default="", help="说明")
    u_mk.set_defaults(func=cmds["cmd_uncertain"])

    u_nt = usub.add_parser("note", parents=[child], help="更新疑难句人工备注")
    u_nt.add_argument("target", help="1-based 字幕条号或 cue_id")
    u_nt.add_argument("--text", required=True, help="备注内容")
    u_nt.set_defaults(func=cmds["cmd_uncertain"])

    u_ec = usub.add_parser("export-clips", parents=[child], help="聚窗批量切出疑难句归一化单/双声道音频（默认 MP3）")
    u_ec.add_argument("--out", required=True, help="导出目录")
    u_ec.add_argument("--status", default="open", help="筛选状态（默认 open）")
    u_ec.add_argument(
        "--channels",
        choices=["auto", "lr", "mono", "side"],
        default="mono",
        help="声道导出模式（默认 mono 混单声道省读；双耳同时说不同内容切 lr，auto=按偏耳自动判，side=消中央声道提取侧声道）",
    )
    u_ec.add_argument(
        "--format",
        choices=["mp3", "wav"],
        default="mp3",
        help="导出音频格式（默认 mp3：24kHz 48kbps 单声道；wav 为 16kHz PCM）",
    )
    u_ec.add_argument("--pad", type=float, default=0.5, help="前后留白秒数")
    u_ec.add_argument("--merge-gap", type=float, default=2.0, help="聚窗合并间隔秒数")
    u_ec.add_argument(
        "--vocals",
        action="store_true",
        help="先走 Demucs 分离局部纯人声再切片，遇强 BGM/歌曲压人声时使用（单次总长 ≤ 120s）",
    )
    u_ec.set_defaults(func=cmds["cmd_uncertain"])

    u_ap = usub.add_parser("apply", parents=[child], help="全校验原子写回疑难句复核结果")
    u_ap.add_argument("--file", required=True, help="修订 JSON 文件路径")
    u_ap.add_argument("--lang", default="zh-Hans", help="目标译文语种（默认 zh-Hans）")
    u_ap.add_argument("--label", default="", help="历史操作说明")
    u_ap.set_defaults(func=cmds["cmd_uncertain"])

    u_cl = usub.add_parser("clear", parents=[child], help="清空或验收疑难标记")
    u_cl.add_argument("--only-reviewed", action="store_true", help="仅验收清除已复核（reviewed）绿旗")
    u_cl.set_defaults(func=cmds["cmd_uncertain"])

    ew_p = sub.add_parser("export-windows", parents=[child], help="按连续时间窗分批导出听音音频（默认 MP3）与当窗字幕")
    ew_p.add_argument("--out", required=True, help="导出目录（建议 $GEMINI_WORKSPACE_DIR）")
    ew_p.add_argument("--from-time", dest="from_time", type=parse_timecode, default=0.0, help="起始时间（MM:SS / HH:MM:SS / 秒，默认 0）")
    ew_p.add_argument("--to-time", dest="to_time", type=parse_timecode, default=None, help="结束时间（默认到媒体末尾）")
    ew_p.add_argument("--window", type=float, default=25.0, help="单窗时长秒数（默认 25s）")
    ew_p.add_argument("--overlap", type=float, default=0.5, help="相邻窗重叠秒数（默认 0.5s）")
    ew_p.add_argument("--count", type=int, default=3, help="本次导出连续窗数量（默认 3，上限 10）")
    ew_p.add_argument(
        "--channels",
        choices=["auto", "lr", "mono", "side"],
        default="auto",
        help="声道模式（auto=居中单轨/偏耳拆L,R，mono=混单声道，lr=拆左右，side=消中央声道提取侧声道）",
    )
    ew_p.add_argument(
        "--format",
        choices=["mp3", "wav"],
        default="mp3",
        help="导出音频格式（默认 mp3：24kHz 48kbps 单声道；wav 为 16kHz PCM）",
    )
    ew_p.add_argument("--no-b", action="store_true", help="不附带 B 轨文本")
    ew_p.add_argument("--lang", default="", help="指定随附译文语种（默认自动选主译文轨）")
    ew_p.add_argument(
        "--vocals",
        action="store_true",
        help="先走 Demucs 分离局部纯人声再切片，遇强 BGM/歌曲压人声时使用（单次总长 ≤ 120s）",
    )
    ew_p.set_defaults(func=cmds["cmd_export_windows"])

    dr_p = sub.add_parser("draft", parents=[child], help="字幕草稿状态、保存与恢复")
    dsub = dr_p.add_subparsers(dest="draft_action", required=True)
    dsub.add_parser("status", parents=[child], help="查看草稿状态").set_defaults(func=cmds["cmd_draft"])
    dsub.add_parser("save", parents=[child], help="立即保存草稿").set_defaults(func=cmds["cmd_draft"])
    dsub.add_parser("restore", parents=[child], help="从草稿恢复字幕").set_defaults(func=cmds["cmd_draft"])

    tr_p = sub.add_parser("translate", parents=[child], help="管理译文轨（列表、单句修改、导入、替换、撤回）")
    tsub = tr_p.add_subparsers(dest="translate_action", required=True)
    tr_ls = tsub.add_parser("list", parents=[child], help="列出已加载译文轨")
    tr_ls.add_argument("--from", dest="start", type=int, default=None, help="起始 1-based 条号")
    tr_ls.add_argument("--to", dest="end", type=int, default=None, help="结束 1-based 条号")
    tr_ls.add_argument("--indices", default="", help="指定 1-based 条号切片（如 1,5,10-12）")
    tr_ls.add_argument("--lang", default="", help="可选：仅显示指定语种译文轨（如 zh-Hans）")
    tr_ls.add_argument("--include-initial", action="store_true", help="包含 ai_initial 与 ai_initial_base 大数组")
    tr_ls.set_defaults(func=cmds["cmd_translate"])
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
