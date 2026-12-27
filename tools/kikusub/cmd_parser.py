"""`kikusub` 的 argparse 定义（从 kikusub.py 拆出，红线 11 行数预算）。

命令实现仍留在 `kikusub.py`，本模块只接收它们与 `parse_timecode` / `JOB_TIMEOUT`；
不反向 import `kikusub`，所以 `__main__` 直接运行与 PyInstaller 冻结态都不会双导入。
"""

from __future__ import annotations

import argparse
from typing import Any, Callable

try:
    from tools.kikusub.cmd_ai_cloud import register_ai_cloud_parser
    from tools.kikusub.cmd_backup import register_backup_parser
    from tools.kikusub.cmd_batch import register_batch_parser
    from tools.kikusub.cmd_collection import register_collection_parser
    from tools.kikusub.cmd_cues_parser import register_cues_extra_parser
    from tools.kikusub.cmd_prompts import register_prompts_parser
    from tools.kikusub.cmd_script import register_script_parser
    from tools.kikusub.cmd_style import register_style_parser
    from tools.kikusub.cmd_system import register_system_parser
except ImportError:  # pragma: no cover
    from cmd_ai_cloud import register_ai_cloud_parser  # type: ignore[no-redef]
    from cmd_backup import register_backup_parser  # type: ignore[no-redef]
    from cmd_batch import register_batch_parser  # type: ignore[no-redef]
    from cmd_collection import register_collection_parser  # type: ignore[no-redef]
    from cmd_cues_parser import register_cues_extra_parser  # type: ignore[no-redef]
    from cmd_prompts import register_prompts_parser  # type: ignore[no-redef]
    from cmd_script import register_script_parser  # type: ignore[no-redef]
    from cmd_style import register_style_parser  # type: ignore[no-redef]
    from cmd_system import register_system_parser  # type: ignore[no-redef]


def build_parser(
    cmds: dict[str, Any],
    parse_timecode: Callable[[str], float],
    job_timeout: float,
    register_rescue: Callable[..., Any],
) -> argparse.ArgumentParser:
    # 选项写在子命令前后都要能用：子解析器继承同一组参数，但默认值必须 SUPPRESS，
    # 否则 `kikusub --runtime X project` 会被子解析器的 None 覆盖（踩过）。
    common = argparse.ArgumentParser(add_help=False)
    common.add_argument("--json", action="store_true", help="输出机器可读 JSON（agent 默认用它）")
    common.add_argument("--runtime", default=None, help="runtime.json 路径（默认自动发现）")
    common.add_argument("--project", default=None, help="目标工程 ID（也可设环境变量 KIKUSUB_PROJECT）")
    common.add_argument("--lease", default=None, help="并行分章租约 ID（也可设环境变量 KIKUSUB_LEASE）")

    child = argparse.ArgumentParser(add_help=False)
    child.add_argument("--json", action="store_true", default=argparse.SUPPRESS)
    child.add_argument("--runtime", default=argparse.SUPPRESS)
    child.add_argument("--project", default=argparse.SUPPRESS)
    child.add_argument("--lease", default=argparse.SUPPRESS)

    parser = argparse.ArgumentParser(
        prog="kikusub",
        description="连接正在运行的 KikuSub：全流程导入、转写、扫描探查、重识、编辑、本地模型与导出。",
        parents=[common],
    )
    sub = parser.add_subparsers(dest="command", required=True)

    open_p = sub.add_parser("open", parents=[child], help="打开/绑定工程（默认后台打开；加 --focus-gui 切 GUI 视口）")
    open_p.add_argument("path", help="本地媒体文件路径")
    open_p.add_argument("--focus-gui", action="store_true", help="同时将 GUI 视口切到该工程")
    open_p.add_argument(
        "--pin",
        action="store_true",
        help="打开后把 project_id 写入会话 Pin 文件（KIKUSUB_PROJECT_FILE 或 $GEMINI_WORKSPACE_DIR/.kikusub_project）",
    )
    open_p.set_defaults(func=cmds["cmd_open"])

    transcribe_p = sub.add_parser("transcribe", parents=[child], help="发起整片/区间/双引擎/人声分离转写")
    transcribe_p.add_argument(
        "--engine",
        default="",
        help="主引擎 key（日语: qwen/whisper；中文: firered；多语: parakeet；详见 kikusub project --json 的 engines）",
    )
    transcribe_p.add_argument("--dual", default="", help="副引擎 key（如 whisper / qwen，开启双引擎顺序协同）")
    transcribe_p.add_argument("--preset", default="", help="调参预设名（自动读取绑定引擎与参数）")
    transcribe_p.add_argument(
        "--param",
        action="append",
        default=[],
        metavar="KEY=VAL",
        help="临时覆盖单个引擎参数，可重复（支持省略引擎前缀，如 strip_trailing_punc=true）",
    )
    transcribe_p.add_argument(
        "--separate",
        nargs="?",
        const="vad_only",
        choices=["vad_only", "to_asr"],
        default=None,
        help="开启 Demucs 人声分离（默认 vad_only；可选 to_asr）",
    )
    transcribe_p.add_argument("--chapter", default="", help="按章节名或 ID 锁定转写时间区间")
    transcribe_p.add_argument("--from", dest="start", type=parse_timecode, default=None, help="区间起始时间（秒或 MM:SS / HH:MM:SS）")
    transcribe_p.add_argument("--to", dest="end", type=parse_timecode, default=None, help="区间结束时间（秒或 MM:SS / HH:MM:SS）")
    transcribe_p.add_argument(
        "--apply",
        choices=["replace", "append", "replace_range"],
        default="replace",
        help="结果写回方式（默认 replace）",
    )
    transcribe_p.add_argument("--format", choices=["SRT", "VTT", "TXT"], default="SRT", help="落盘字幕格式")
    transcribe_p.add_argument("--alt-review", action="store_true", help="结果写入双引擎复核第二列（不覆盖主稿）")
    transcribe_p.add_argument("--save-beside", action="store_true", help="将字幕落盘在原媒体同目录")
    transcribe_p.add_argument("--label", default="", help="写入历史检查点说明")
    transcribe_p.add_argument("--async", dest="run_async", action="store_true", help="提交任务后立即返回 job_id，配合 `kikusub job wait` 等待")
    transcribe_p.add_argument("--quiet", action="store_true", help="静默，不向 stderr 打印实时进度")
    transcribe_p.add_argument("--timeout", type=float, default=job_timeout, help="等待秒数")
    transcribe_p.set_defaults(func=cmds["cmd_transcribe"])

    job_p = sub.add_parser("job", parents=[child], help="查看、等待或取消后台长任务（严禁多路 sleep 轮询）")
    job_sub = job_p.add_subparsers(dest="job_action", required=True)

    job_list = job_sub.add_parser("list", parents=[child], help="列出当前全部活跃与后台任务（含多工程并行槽位与本地批处理）")
    job_list.set_defaults(func=cmds["cmd_job"])

    job_st = job_sub.add_parser("status", parents=[child], help="查看当前活跃任务或指定 job_id 的实时状态与 ETA")
    job_st.add_argument("job_id", nargs="?", default="", help="可选：任务 ID（省略则查当前活跃任务）")
    job_st.set_defaults(func=cmds["cmd_job"])

    job_wait = job_sub.add_parser("wait", parents=[child], help="单路阻塞等待任务完成并在 stderr 持续输出速率与 ETA")
    job_wait.add_argument("job_id", nargs="?", default="", help="可选：任务 ID（省略则等待当前活跃任务）")
    job_wait.add_argument("--timeout", type=float, default=job_timeout, help="最长等待秒数")
    job_wait.add_argument("--interval", type=float, default=0.5, help="轮询间隔秒数（默认 0.5）")
    job_wait.add_argument("--quiet", action="store_true", help="静默，不向 stderr 打印实时进度")
    job_wait.add_argument("--soft-timeout", action="store_true", help="超时不报错，以退出码 0 返回 timed_out:true 与当前进度 JSON（适合短超时 MCP 轮询）")
    job_wait.set_defaults(func=cmds["cmd_job"])

    job_cancel = job_sub.add_parser("cancel", parents=[child], help="安全取消指定或当前活跃任务")
    job_cancel.add_argument("job_id", nargs="?", default="", help="可选：任务 ID（省略则取消当前活跃任务）")
    job_cancel.set_defaults(func=cmds["cmd_job"])

    job_pause = job_sub.add_parser("pause", parents=[child], help="暂停编码中的成片导出任务")
    job_pause.add_argument("job_id", nargs="?", default="", help="可选：任务 ID（省略则暂停当前活跃任务）")
    job_pause.set_defaults(func=cmds["cmd_job"])

    job_resume = job_sub.add_parser("resume", parents=[child], help="恢复已暂停的成片导出任务")
    job_resume.add_argument("job_id", nargs="?", default="", help="可选：任务 ID（省略则恢复当前活跃任务）")
    job_resume.set_defaults(func=cmds["cmd_job"])

    project = sub.add_parser("project", parents=[child], help="工程概览 / 列表 / 打开 / 重置进度 / 删除工程")
    project.add_argument(
        "project_action",
        nargs="?",
        choices=["status", "list", "open", "reset", "delete", "purge", "pin", "unpin"],
        default="status",
        help="子动作（默认 status=工程概览；list=列出已知工程；open=打开工程；pin/unpin=会话工程锁定；reset/delete/purge=清理或删除工程）",
    )
    project.add_argument("target", nargs="?", default="", help="open 时可传媒体文件路径，pin 时可传 project_id")
    project.add_argument("--focus-gui", action="store_true", help="仅 open 生效：同时将 GUI 视口切到该工程")
    project.add_argument("--pin", action="store_true", help="仅 open 生效：打开后把 project_id 写入会话 Pin 文件")
    project.add_argument("--mode", choices=["reset", "delete"], default="reset", help="仅 purge 生效：清理模式")
    project.add_argument("--yes", action="store_true", help="reset / delete / purge 时确认执行（防止误清）")
    project.add_argument(
        "--delete-exports",
        action="store_true",
        help="仅 delete 生效：同时删除输出目录中该工程已导出的 .srt/.vtt（默认不删）",
    )
    project.add_argument("--path", default="", help="可选：目标媒体绝对路径（省略时作用于当前打开的工程）")
    project.add_argument("-q", "--query", default="", help="仅 list 生效：按文件名或路径关键词筛选（兼容 macOS NFD/NFC）")
    project.add_argument("--limit", type=int, default=50, help="仅 list 生效：最多返回条数（默认 50）")
    project.add_argument("--only-existing", action="store_true", help="仅 list 生效：只显示磁盘上原媒体仍存在的工程")
    project.add_argument("--collection", default="", help="仅 list 生效：按作品集 ID（col_...）筛选")
    project.set_defaults(func=cmds["cmd_project"])

    cues = sub.add_parser("cues", parents=[child], help="字幕表 + 电平证据")
    cues.add_argument("--from", dest="start", type=int, default=None, help="起始字幕条号（1-based 序号，非时间码；按时间请用 --from-time）")
    cues.add_argument("--to", dest="end", type=int, default=None, help="结束字幕条号（1-based 序号，含）")
    cues.add_argument("--chapter", default="", help="按章节名或 ID 筛选字幕")
    cues.add_argument("--from-time", type=parse_timecode, default=None, help="按时间码筛选起点（秒或 MM:SS / HH:MM:SS）")
    cues.add_argument("--to-time", type=parse_timecode, default=None, help="按时间码筛选终点（秒或 MM:SS / HH:MM:SS）")
    cues.add_argument("--all", dest="all_scopes", action="store_true", help="忽略会话锁定作用域，查看全片全部字幕")
    cues.add_argument("--with-b", action="store_true", help="附带第二版文本")
    cues.add_argument(
        "--with-translation",
        nargs="?",
        const="auto",
        default="",
        metavar="LANG",
        help="附带平行译文轨（可省略语种自动选用当前译文轨，或显式指定如 zh-Hans）",
    )
    cues.add_argument(
        "--lang",
        default="",
        help="兼容别名：配合 --with-translation 指定译文语种，等价于 --with-translation <LANG>",
    )
    cues.add_argument("--no-metrics", action="store_true", help="不查 raw/vocals dBFS")
    cues.set_defaults(func=cmds["cmd_cues"])

    cue = sub.add_parser("cue", parents=[child], help="单句详情 + 电平证据")
    cue.add_argument("index", type=int)
    cue.add_argument("--with-b", action="store_true", help="附带第二版文本")
    cue.set_defaults(func=cmds["cmd_cue"])

    qa = sub.add_parser("qa", parents=[child], help="质检待核队列与时间轴自检（查看 / 批量采纳 / 同步 / 标记 / 时间轴体检）")
    qa.add_argument(
        "qa_action",
        nargs="?",
        choices=["list", "adopt", "sync", "mark", "skip", "timeline", "garble", "triage", "final"],
        default="list",
        help="子动作（默认 list；可选 triage=QA v2统一分诊 / adopt / sync / mark / skip / timeline / garble=双层乱码哨兵 / final=5项红绿灯总检）",
    )
    qa.add_argument("--kind", default="", help="list/timeline 时只显示某一类（timeline 支持逗号分隔多类，如 glossary,untranslated）")
    qa.add_argument("--status", default="", help="list 时按状态筛选（pending/done/skipped）；mark 时设为目标状态")
    qa.add_argument("--limit", type=int, default=0, help="最多显示多少条（0 = 全部）")
    qa.add_argument("--ids", nargs="+", action="extend", default=[], help="批量操作条目标识（支持空格分隔、逗号分隔或重复传入）")
    qa.add_argument("--resolution", default="", help="mark 时的解决标签（filled / kept / not-speech / checked / handoff）")
    qa.add_argument("--include-weak", action="store_true", help="adopt 时放宽质量过滤（默认仅采纳 clean）")
    qa.add_argument("--skip-noisy", action="store_true", help="adopt 时顺便将纯拟声/复读的 ensemble 项标为 not-speech")
    qa.add_argument(
        "--preset",
        choices=["dlsite", "standard"],
        default="dlsite",
        help="timeline 时的体检规范（默认即 DLsite 官方规范，保留 standard 兼容旧脚本）",
    )
    qa.add_argument("--align", action="store_true", help="timeline 时一键 0ms 贴齐可自动收拢的重叠与极短间隙（一步可撤）")
    qa.add_argument("--dismiss", default="", help="garble 时按 1-based 条号放行告警（如 1,5,10-12）")
    qa.add_argument("--reset-dismiss", action="store_true", help="garble 时清空本会话全部 dismiss 放行")
    qa.add_argument("--auto-adopt", action="store_true", help="triage 时一步采纳干净补漏（clean ensemble）并返回最新分诊")
    qa.add_argument("--top-gaps", type=int, default=15, help="triage 时返回的高能声学空档 Top-K（默认 15）")
    qa.add_argument("--lang", default="zh-Hans", help="final 时检查的目标译文轨语种（默认 zh-Hans）")
    qa.add_argument("--source-only", action="store_true", help="final 时跳过译文与风格验收")
    qa.add_argument("--chapter", default="", help="按章节名或 ID 限定质检范围")
    qa.add_argument("--from", dest="start", type=parse_timecode, default=None, help="按起始时间限定质检范围（秒或 MM:SS）")
    qa.add_argument("--to", dest="end", type=parse_timecode, default=None, help="按结束时间限定质检范围（秒或 MM:SS）")
    qa.add_argument("--all", dest="all_scopes", action="store_true", help="忽略会话锁定作用域，查看/操作全片质检项")
    qa.add_argument("--raw", action="store_true", help="返回未经过 QA v2 过滤的原始质检队列（排障用）")
    qa.add_argument("--label", default="", help="写入历史检查点说明")
    qa.set_defaults(func=cmds["cmd_qa"])

    scan_gaps = sub.add_parser("scan-gaps", parents=[child], help="全片/区间可调参空洞扫描")
    scan_gaps.add_argument("--chapter", default="", help="按章节名或 ID 限定空洞扫描区间")
    scan_gaps.add_argument("--from", dest="start", type=parse_timecode, default=None, help="扫描起始时间（秒或 MM:SS；缺省继承会话作用域或 0）")
    scan_gaps.add_argument("--to", dest="end", type=parse_timecode, default=None, help="扫描结束时间（秒或 MM:SS）")
    scan_gaps.add_argument("--all", dest="all_scopes", action="store_true", help="忽略会话锁定作用域，扫描全片")
    scan_gaps.add_argument("--min-gap", type=float, default=2.5, help="最小空白间隙（秒，默认 2.5）")
    scan_gaps.add_argument("--min-run", type=float, default=0.6, help="最短发声时长（秒，默认 0.6）")
    scan_gaps.add_argument("--max-items", type=int, default=200, help="最多返回条数（0 = 不限）")
    scan_gaps.add_argument("--per-gap-limit", type=int, default=0, help="单间隙最多保留条数（0 = 不限）")
    scan_gaps.add_argument("--no-vocals", action="store_true", help="忽略人声分离缓存，强制测原声轨")
    scan_gaps.add_argument("--sort", choices=["score", "time"], default="score", help="排序方式")
    scan_gaps.set_defaults(func=cmds["cmd_scan_gaps"])

    probe = sub.add_parser("probe", parents=[child], help="任意时间窗波形/电平/多帧网格图探查")
    probe.add_argument("--from", dest="start", type=parse_timecode, required=True, help="区间起始时间（秒或 MM:SS）")
    probe.add_argument("--to", dest="end", type=parse_timecode, required=True, help="区间结束时间（秒或 MM:SS）")
    probe.add_argument("--step", type=float, default=0.25, help="分段 RMS 步长（秒，默认 0.25）")
    probe.add_argument("--frames", type=int, default=0, help="均匀抽取帧数（如 4）")
    probe.add_argument("--grid", action="store_true", help="将抽帧拼成一张带时间戳水印的接触网格图")
    probe.add_argument("--max-width", type=int, default=960, help="网格图或单帧最大宽度（默认 960）")
    probe.add_argument("--out", default="", help="导出文件目录（缺省落盘至临时目录）")
    probe.set_defaults(func=cmds["cmd_probe"])

    diff = sub.add_parser("diff", parents=[child], help="双引擎差异比对（按差异度排序）")
    diff.add_argument(
        "--low-sim",
        nargs="?",
        const=0.7,
        type=float,
        default=None,
        help="仅显示相似度低于阈值的差异行（不传值默认 0.7，默认跳过仅假名写法不同的 kana_only 项）",
    )
    diff.add_argument(
        "--include-kana-only",
        action="store_true",
        help="配合 --low-sim：包含仅片/平假名写法不同的 kana_only 行",
    )
    diff.add_argument("--only-a", action="store_true", help="仅显示主稿独有行（only_a）")
    diff.add_argument("--only-b", action="store_true", help="仅显示第二版独有行（only_b）")
    diff.add_argument("--from", dest="start", type=int, default=1, help="起始 A 条号（1 起）")
    diff.add_argument("--to", dest="end", type=int, default=0, help="结束 A 条号（含，0 = 全部）")
    diff.add_argument("--chapter", default="", help="按章节名或 ID 限定差异比对范围")
    diff.add_argument("--from-time", type=parse_timecode, default=None, help="按时间码限定起点（秒或 MM:SS）")
    diff.add_argument("--to-time", type=parse_timecode, default=None, help="按时间码限定终点（秒或 MM:SS）")
    diff.add_argument("--all-scopes", action="store_true", help="忽略会话作用域锁")
    diff.add_argument("--scope", default="auto", help="对照范围（auto / all / b / ch:<id>）")
    diff.add_argument("--strict-punct", action="store_true", help="严格比对标点与空白")
    diff.add_argument("--all", action="store_true", help="包含一致行（same）")
    diff.add_argument("--limit", type=int, default=0, help="最多显示条数（0 = 全部）")
    diff.set_defaults(func=cmds["cmd_diff"])

    retry = sub.add_parser("retry", parents=[child], help="任意区间可调参试探/写回重识")
    retry.add_argument("--from", dest="start", type=parse_timecode, required=True, help="区间起始时间（秒或 MM:SS）")
    retry.add_argument("--to", dest="end", type=parse_timecode, required=True, help="区间结束时间（秒或 MM:SS）")
    retry.add_argument(
        "--engine",
        default="",
        help="引擎 key（日语: qwen/whisper；中文: firered；默认沿用当前主稿引擎，详见 kikusub project --json 的 engines）",
    )
    retry.add_argument("--vad", choices=["whisperseg", "silero"], default="", help="VAD 切分器")
    retry.add_argument("--threshold", type=float, default=None, help="VAD 判定阈值（如 0.15 / 0.05）")
    retry.add_argument(
        "--separate",
        nargs="?",
        const="vad_only",
        choices=["vad_only", "to_asr"],
        default=None,
        help="开启 Demucs 人声分离（默认 vad_only；可选 to_asr）",
    )
    retry.add_argument("--whole-clip", action="store_true", help="开启短选区轻声兜底链（含整段送模）")
    retry.add_argument("--reject-noisy", action="store_true", help="配合 --apply：若质量判定为纯拟声/复读/空则拦截不写入（不误拦真实短句）")
    retry.add_argument("--reject-weak", action="store_true", help="配合 --apply：同时拦截质量判定为 weak 的极弱片段")
    retry.add_argument("--drop-noisy", action="store_true", help="按条筛除结果中的纯喘息/纯拟声与长静音拉伸幻觉后再评估或写入")
    retry_mode = retry.add_mutually_exclusive_group()
    retry_mode.add_argument("--dry-run", action="store_true", help="试探重识，不改写会话（默认）")
    retry_mode.add_argument("--apply", action="store_true", help="原子替换该区间并写入会话（支持一步撤销）")
    retry.add_argument("--save-file", action="store_true", help="可选：同时在 outputs/ 落盘独立 SRT 与漏句报告（默认不产生碎片文件）")
    retry.add_argument("--label", default="", help="写入时的检查点操作说明")
    retry.add_argument("--timeout", type=float, default=job_timeout, help="等待秒数")
    retry.set_defaults(func=cmds["cmd_retry"])

    register_rescue(
        sub,
        child,
        parse_timecode=parse_timecode,
        job_timeout=job_timeout,
        func=cmds["cmd_rescue"],
    )

    propose = sub.add_parser("propose", parents=[child], help="提交审阅提案（支持 --apply 自动打检查点并直接生效）")
    propose_sub = propose.add_subparsers(dest="kind", required=True)

    polish = propose_sub.add_parser("polish", parents=[child], help="润色提案 JSON")
    polish.add_argument("--file", required=True)
    polish.add_argument("--apply", action="store_true", help="校验通过后自动打检查点并直接应用")
    polish.add_argument(
        "--auto-digest",
        action="store_true",
        help="轻量补丁模式：自动拉取实时原文并计算 source.digest，JSON 只需提供改动项的 i 与 after",
    )
    polish.add_argument("--from", dest="start", type=int, default=None, help="与 --auto-digest 配合指定起始条号（1-based）")
    polish.add_argument("--to", dest="end", type=int, default=None, help="与 --auto-digest 配合指定结束条号（1-based，含）")
    polish.add_argument("--chapter", default="", help="并行分章模式专用：指定章节（须配合 --lease）")
    polish.set_defaults(func=cmds["cmd_propose"])

    translate = propose_sub.add_parser("translate", parents=[child], help="翻译提案 JSON")
    translate.add_argument("--file", required=True)
    translate.add_argument("--lang", required=True, help="目标语种（如 zh-Hans）")
    translate.add_argument("--apply", action="store_true", help="校验通过后自动打检查点并直接应用到译文轨")
    translate.add_argument(
        "--auto-digest",
        action="store_true",
        help="轻量补丁模式：自动拉取实时原文并计算 source.digest，JSON 只需提供 items[].i 与 after",
    )
    translate.add_argument("--from", dest="start", type=int, default=None, help="与 --auto-digest 配合指定起始条号（1-based）")
    translate.add_argument("--to", dest="end", type=int, default=None, help="与 --auto-digest 配合指定结束条号（1-based，含）")
    translate.add_argument("--chapter", default="", help="并行分章模式专用：指定章节（须配合 --lease）")
    translate.add_argument("--allow-missing-glossary", action="store_true", help="显式跳过术语表空 target 硬门禁")
    translate.add_argument("--allow-unreviewed", action="store_true", help="显式跳过区间乱码 error / 未处理 missed 硬门禁")
    translate.add_argument(
        "--style-profile",
        dest="style_profile",
        default="auto",
        help="可选：风格库质检分组 ID（默认 auto 跟随工程绑定或当前活跃分组；传 default 用通用分组，传 off 关闭）",
    )
    translate.set_defaults(func=cmds["cmd_propose"])

    structure = propose_sub.add_parser("structure", parents=[child], help='结构建议 {"ops":[...]}')
    structure.add_argument("--file", required=True)
    structure.add_argument("--apply", action="store_true", help="解析通过后自动打检查点并应用全部有效操作")
    structure.set_defaults(func=cmds["cmd_propose"])

    reshape = propose_sub.add_parser("reshape", parents=[child], help="整份或分段重排的新 SRT")
    reshape.add_argument("--file", required=True)
    reshape.add_argument("--from", dest="start", type=int, default=1)
    reshape.add_argument("--to", dest="end", type=int, default=None)
    reshape.add_argument("--apply", action="store_true", help="校验通过后自动打检查点并覆盖该段字幕")
    reshape.set_defaults(func=cmds["cmd_propose"])

    translate_gap = sub.add_parser("translate-gap", parents=[child], help="补译回填（只写显式条号，不动已核对译文）")
    translate_gap.add_argument("--lang", required=True, help="目标语种（如 zh-Hans）")
    translate_gap.add_argument("--chapter", default="", help="并行分章模式：章节名或 ID（须配合 --lease，条号按章内 1..N 映射）")
    translate_gap.add_argument("--file", required=True, help='补译 JSON 文件（{"items":[{"i":N,"before":"...","after":"..."}]}）')
    translate_gap.add_argument("--apply", action="store_true", help="自动打检查点并写入译文轨（默认仅预检）")
    translate_gap.set_defaults(func=cmds["cmd_translate_gap"])

    edit_p = sub.add_parser("edit", parents=[child], help="修改单条字幕的文本或起止时间（1 起）")
    edit_p.add_argument("index", type=int, help="字幕条号（1 起）")
    edit_p.add_argument("--text", default=None, help="新正文（sensitive 模式禁止明文传参）")
    edit_p.add_argument("--start", type=parse_timecode, default=None, help="新起始时间（秒或 MM:SS）")
    edit_p.add_argument("--end", type=parse_timecode, default=None, help="新结束时间（秒或 MM:SS）")
    edit_p.add_argument("--label", default="", help="历史操作说明")
    edit_p.set_defaults(func=cmds["cmd_edit"])

    merge_p = sub.add_parser("merge", parents=[child], help="合并连续多条字幕（1 起，一步可撤回）")
    merge_p.add_argument("indices", type=int, nargs="+", help="连续条号（如：12 13）")
    merge_p.set_defaults(func=cmds["cmd_merge"])

    split_p = sub.add_parser("split", parents=[child], help="在指定时间点处拆分一条字幕（1 起）")
    split_p.add_argument("index", type=int, help="字幕条号（1 起）")
    split_p.add_argument("--at", type=parse_timecode, required=True, help="切分时间点（秒或 MM:SS）")
    split_p.set_defaults(func=cmds["cmd_split"])

    delete_p = sub.add_parser("delete", parents=[child], help="删除一条或多条字幕（1 起，一步可撤回）")
    delete_p.add_argument("indices", type=int, nargs="+", help="要删除的条号（1 起）")
    delete_p.set_defaults(func=cmds["cmd_delete"])

    insert_p = sub.add_parser("insert", parents=[child], help="插入一条新字幕（默认按起始时间自动排序定位）")
    insert_p.add_argument("--after", type=int, default=None, help="插在第 N 条之后（0 = 插在最前；省略按 --start 自动定位）")
    insert_p.add_argument("--start", type=parse_timecode, required=True, help="起始时间（秒或 MM:SS）")
    insert_p.add_argument("--end", type=parse_timecode, required=True, help="结束时间（秒或 MM:SS）")
    insert_p.add_argument("--text", default="", help="字幕正文（sensitive 模式禁止明文传参）")
    insert_p.add_argument("--label", default="", help="历史操作说明")
    insert_p.set_defaults(func=cmds["cmd_insert"])

    handoff = sub.add_parser("handoff", parents=[child], help="人耳物理边界交接队列（登记/查看/解决/清空）")
    handoff_sub = handoff.add_subparsers(dest="handoff_action", required=True)

    ho_add = handoff_sub.add_parser("add", parents=[child], help="登记无法收敛的人耳兜底片段（支持 --file 批量导入）")
    ho_add.add_argument("--from", dest="start", type=parse_timecode, default=None, help="起始时间（秒或 MM:SS）")
    ho_add.add_argument("--to", dest="end", type=parse_timecode, default=None, help="结束时间（秒或 MM:SS）")
    ho_add.add_argument("--file", default="", help="批量登记 JSON 文件路径（数组或 {\"items\":[...]}，UTF-8 编码）")
    ho_add.add_argument("--reason", default="", help="无法收敛的原因（如：极轻耳语被强噪盖住）")
    ho_add.add_argument("--tried", action="append", default=[], help="已尝试的引擎/参数记录（可重复传入）")
    ho_add.add_argument("--raw-dbfs", type=float, default=None, help="原声轨平均电平 dBFS")
    ho_add.add_argument("--vocals-dbfs", type=float, default=None, help="人声轨平均电平 dBFS")
    ho_add.add_argument(
        "--chapter",
        default="",
        help="并行分章模式专用：指定章节（须配合 --lease）",
    )
    ho_add.add_argument(
        "--skip-ear",
        dest="skip_ear",
        action="store_true",
        help="Standard 模式下显式跳过多模态原声试听前置门禁（仅限无音频读取能力的纯文本 Agent）",
    )
    ho_add.set_defaults(func=cmds["cmd_handoff"])

    ho_list = handoff_sub.add_parser("list", parents=[child], help="查看当前影片的人耳交接清单")
    ho_list.add_argument("--status", choices=["all", "pending", "resolved"], default="all", help="按状态筛选")
    ho_list.add_argument("--chapter", default="", help="按章节名或 ID 筛选")
    ho_list.add_argument("--from", dest="start", type=parse_timecode, default=None, help="按时间码筛选起点（秒或 MM:SS）")
    ho_list.add_argument("--to", dest="end", type=parse_timecode, default=None, help="按时间码筛选终点（秒或 MM:SS）")
    ho_list.add_argument("--all", dest="all_scopes", action="store_true", help="忽略会话作用域锁，查看整片全部交接")
    ho_list.set_defaults(func=cmds["cmd_handoff"])

    ho_res = handoff_sub.add_parser("resolve", parents=[child], help="标记某条交接记录为已解决（或 --reopen 重开）")
    ho_res.add_argument("id", help="交接条目 ID")
    ho_res.add_argument("--note", default=None, help="处理备注")
    ho_res.add_argument("--reopen", action="store_true", help="重新标记为 pending")
    ho_res.set_defaults(func=cmds["cmd_handoff"])

    ho_del = handoff_sub.add_parser("delete", parents=[child], help="删除单条交接记录")
    ho_del.add_argument("id", help="交接条目 ID")
    ho_del.set_defaults(func=cmds["cmd_handoff"])

    ho_clr = handoff_sub.add_parser("clear", parents=[child], help="清空交接队列")
    ho_clr.add_argument("--only-resolved", action="store_true", help="仅清除已解决项")
    ho_clr.set_defaults(func=cmds["cmd_handoff"])

    status = sub.add_parser("status", parents=[child], help="工作区与提案版本状态")
    status.set_defaults(func=cmds["cmd_status"])

    mode = sub.add_parser("mode", parents=[child], help="查询或切换会话安全模式（standard / sensitive）")
    mode.add_argument("target", nargs="?", choices=["standard", "sensitive"], help="目标模式（省略则只查询）")
    mode.add_argument("--no-remember", action="store_true", help="仅改当前会话内存，不按媒体指纹落盘记忆")
    mode.set_defaults(func=cmds["cmd_mode"])

    checkpoint = sub.add_parser("checkpoint", parents=[child], help="在统一历史栈打一个命名检查点")
    checkpoint.add_argument("label", help="检查点说明（如：润色前备份）")
    checkpoint.set_defaults(func=cmds["cmd_checkpoint"])

    undo = sub.add_parser("undo", parents=[child], help="撤回上一步工作区操作（对应 ⌘Z）")
    undo.set_defaults(func=cmds["cmd_undo"])

    redo = sub.add_parser("redo", parents=[child], help="重做下一步工作区操作（对应 ⇧⌘Z）")
    redo.set_defaults(func=cmds["cmd_redo"])

    history = sub.add_parser("history", parents=[child], help="查看统一历史栈或跳转到指定步骤")
    history.add_argument("--limit", type=int, default=0, help="只显示最近 N 条（0 = 全部）")
    history.add_argument("--jump", type=int, default=None, help="直接跳转到指定历史编号")
    history.set_defaults(func=cmds["cmd_history"])

    local_llm = sub.add_parser(
        "local-llm",
        parents=[child],
        help="本机 LM Studio 全模态/短批引擎（127.0.0.1 零泄露闭环）",
    )
    llm_sub = local_llm.add_subparsers(dest="local_llm_action", required=True)

    llm_status = llm_sub.add_parser("status", parents=[child], help="探测本机 LM Studio 模型与上下文档位")
    llm_status.add_argument("--base-url", default="", help="覆盖本机 LM Studio 地址")
    llm_status.add_argument("--model", default="", help="覆盖模型标识")
    llm_status.set_defaults(func=cmds["cmd_local_llm"])

    llm_load = llm_sub.add_parser("load", parents=[child], help="按档位加载/重载本机 LM Studio 模型")
    llm_load.add_argument("--context", type=int, choices=[2048, 4096, 8192], required=True, help="目标上下文档位")
    llm_load.add_argument("--base-url", default="", help="覆盖本机 LM Studio 地址")
    llm_load.add_argument("--model", default="", help="覆盖模型标识")
    llm_load.set_defaults(func=cmds["cmd_local_llm"])

    llm_vision = llm_sub.add_parser("vision", parents=[child], help="本机全模态脱敏看图（最长边 ≤768px）")
    llm_vision.add_argument("--from", dest="start", type=parse_timecode, required=True, help="起始时间（秒或 MM:SS）")
    llm_vision.add_argument("--to", dest="end", type=parse_timecode, required=True, help="结束时间（秒或 MM:SS）")
    llm_vision.add_argument("--frames", type=int, default=4, help="均匀抽帧数量（1–9，默认 4）")
    llm_vision.add_argument(
        "--kind",
        choices=["speech_check", "scene_text", "speaker_switch"],
        default="speech_check",
        help="视觉判断问题类型",
    )
    llm_vision.add_argument("--max-width", type=int, default=768, help="网格图最长边像素（≤768）")
    llm_vision.add_argument("--ensure-context", action="store_true", help="未加载时先按 2048 档位加载")
    llm_vision.add_argument("--base-url", default="", help="覆盖本机 LM Studio 地址")
    llm_vision.add_argument("--model", default="", help="覆盖模型标识")
    llm_vision.set_defaults(func=cmds["cmd_local_llm"])

    llm_ocr = llm_sub.add_parser(
        "vision-ocr",
        parents=[child],
        help="画面文字（On-Screen Text）多段定位与 OCR 入轨：动态实拍镜头里连续多张解说卡也能切出各自的出现/隐藏时间",
    )
    llm_ocr.add_argument("--from", dest="start", type=parse_timecode, required=True, help="起始时间（秒或 MM:SS）")
    llm_ocr.add_argument("--to", dest="end", type=parse_timecode, required=True, help="结束时间（秒或 MM:SS）")
    llm_ocr.add_argument("--apply", action="store_true", help="将识别出的画面文字安全插入字幕轨（单步可撤销，译文保序）")
    llm_ocr.add_argument("--prefix", default="", help="可选条目前缀（默认留空纯文本，如 '【画面】'）")
    llm_ocr.add_argument("--max-calls", dest="max_vlm_calls", type=int, default=0, help="本机 VLM 调用上限（0=自动按文字卡数分配，上限 24；默认 0）")
    llm_ocr.add_argument("--no-replace-empty", action="store_true", help="不把选区内空占位字幕块原地替换成识别结果（默认替换）")
    llm_ocr.add_argument("--vlm", action="store_true", help="启用本机 LM Studio 多模态模型逐帧精校（默认仅用 Apple Vision 极速直出）")
    llm_ocr.add_argument("--no-vision-fallback", action="store_true", help="本机模型不可用时直接报错，不用 Apple Vision 多帧共识兜底（仅配合 --vlm 使用）")
    llm_ocr.add_argument("--max-edge", type=int, default=1280, help="单帧高清 OCR 最长边像素（320–1920，默认 1280）")
    llm_ocr.add_argument("--step", dest="step_s", type=float, default=0.5, help="帧差缩略图采样步长（秒，默认 0.5）")
    llm_ocr.add_argument("--no-resolve-handoff", action="store_true", help="入轨时不自动消化重叠的视觉/静音人耳交接项")
    llm_ocr.add_argument("--handoff-id", default="", help="指定一并消化的人耳交接条目 ID")
    llm_ocr.add_argument("--ensure-context", action="store_true", help="未加载时先按 2048 档位加载")
    llm_ocr.add_argument("--base-url", default="", help="覆盖本机 LM Studio 地址")
    llm_ocr.add_argument("--model", default="", help="覆盖模型标识")
    llm_ocr.set_defaults(func=cmds["cmd_local_llm"])

    llm_arb = llm_sub.add_parser("arbitrate", parents=[child], help="本地模型单句/批量仲裁（1 起）")
    llm_arb.add_argument("indices", type=int, nargs="+", help="字幕条号（1 起，可多个归集）")
    llm_arb.add_argument("--lang", default="ja", help="原文语种（默认 ja）")
    llm_arb.add_argument("--hint", default="", help="听音线索（仅单句时生效）")
    llm_arb.add_argument("--chapter", default="", help="限定章节名或 ID")
    llm_arb.add_argument("--from-time", type=parse_timecode, default=None, help="限定时间起点（秒或 MM:SS）")
    llm_arb.add_argument("--to-time", type=parse_timecode, default=None, help="限定时间终点（秒或 MM:SS）")
    llm_arb.add_argument("--all", dest="all_scopes", action="store_true", help="忽略会话作用域锁")
    llm_arb.add_argument("--force-overwrite", action="store_true", help="允许跨作用域覆盖")
    llm_arb.add_argument("--context", type=int, choices=[2048, 4096, 8192], default=None, help="强制上下文档位")
    llm_arb.add_argument("--apply", action="store_true", help="自动前置检查点并直接写回核对台")
    llm_arb.add_argument("--label", default="", help="前置检查点说明")
    llm_arb.add_argument("--base-url", default="", help="覆盖本机 LM Studio 地址")
    llm_arb.add_argument("--model", default="", help="覆盖模型标识")
    llm_arb.set_defaults(func=cmds["cmd_local_llm"])

    llm_polish = llm_sub.add_parser("polish", parents=[child], help="本地无审查短批润色（稀疏 diff + 3 句滚动上文 + 支持增量条号）")
    llm_polish.add_argument("--from", dest="start", type=int, default=None, help="起始字幕条号（1-based 序号，非时间码）")
    llm_polish.add_argument("--to", dest="end", type=int, default=None, help="结束字幕条号（1-based 序号，含）")
    llm_polish.add_argument("--chapter", default="", help="按章节名或 ID 限定润色范围")
    llm_polish.add_argument("--from-time", type=parse_timecode, default=None, help="按时间码限定起点（秒或 MM:SS / HH:MM:SS）")
    llm_polish.add_argument("--to-time", type=parse_timecode, default=None, help="按时间码限定终点（秒或 MM:SS / HH:MM:SS）")
    llm_polish.add_argument("--all", dest="all_scopes", action="store_true", help="忽略会话作用域锁，覆盖全片")
    llm_polish.add_argument("--force-overwrite", action="store_true", help="允许跨已有译文章节全量重润色")
    llm_polish.add_argument("--indices", default="", help="增量模式：只润色指定条号（如 12,35,40-48）")
    llm_polish.add_argument("--from-anomalies", action="store_true", help="增量模式：直接润色最近一次 anomaly-scan 检出的异常条号")
    llm_polish.add_argument("--lang", default="ja", help="原文语种（默认 ja）")
    llm_polish.add_argument("--batch-size", type=int, default=12, help="每批句数（默认 12）")
    llm_polish.add_argument("--context", type=int, choices=[2048, 4096, 8192], default=None, help="指定上下文档位（默认自动）")
    llm_polish.add_argument("--dual", action="store_true", help="附带第二版 B 对齐参考")
    llm_polish.add_argument("--apply", action="store_true", help="自动前置检查点并一步应用到核对台")
    llm_polish.add_argument("--no-partial-save", action="store_true", help="被 cancel 中断时不保存已完成批次")
    llm_polish.add_argument("--no-save", action="store_true", help="不落盘提案文件")
    llm_polish.add_argument("--out", default="", help="可选：把完整 JSON 落盘到文件避免终端截断")
    llm_polish.add_argument("--label", default="", help="前置检查点说明")
    llm_polish.add_argument("--async", dest="run_async", action="store_true", help="异步提交并立即返回 batch_id，配合 kikusub local-llm wait 单路等待")
    llm_polish.add_argument("--base-url", default="", help="覆盖本机 LM Studio 地址")
    llm_polish.add_argument("--model", default="", help="覆盖模型标识")
    llm_polish.set_defaults(func=cmds["cmd_local_llm"])

    llm_trans = llm_sub.add_parser("translate", parents=[child], help="本地无审查短批翻译（紧凑输出 + 支持增量补译）")
    llm_trans.add_argument("--lang", required=True, help="目标语种（如 zh-Hans）")
    llm_trans.add_argument("--src-lang", default="ja", help="源语种（默认 ja）")
    llm_trans.add_argument("--from", dest="start", type=int, default=None, help="起始字幕条号（1-based 序号，非时间码）")
    llm_trans.add_argument("--to", dest="end", type=int, default=None, help="结束字幕条号（1-based 序号，含）")
    llm_trans.add_argument("--chapter", default="", help="按章节名或 ID 限定翻译范围")
    llm_trans.add_argument("--from-time", type=parse_timecode, default=None, help="按时间码限定起点（秒或 MM:SS / HH:MM:SS）")
    llm_trans.add_argument("--to-time", type=parse_timecode, default=None, help="按时间码限定终点（秒或 MM:SS / HH:MM:SS）")
    llm_trans.add_argument("--all", dest="all_scopes", action="store_true", help="忽略会话作用域锁，覆盖全片")
    llm_trans.add_argument("--force-overwrite", action="store_true", help="确认允许覆盖已有未过期译文")
    llm_trans.add_argument("--indices", default="", help="增量模式：只翻译指定条号（如 12,35,40-48）")
    llm_trans.add_argument("--only-missing", action="store_true", help="增量模式：只补译译文为空的条目")
    llm_trans.add_argument("--only-stale", action="store_true", help="增量模式：只重译原文已改动的过期条目")
    llm_trans.add_argument("--batch-size", type=int, default=12, help="每批句数（默认 12）")
    llm_trans.add_argument("--context", type=int, choices=[2048, 4096, 8192], default=None, help="指定上下文档位（默认自动）")
    llm_trans.add_argument("--apply", action="store_true", help="自动前置检查点并一步应用到译文轨")
    llm_trans.add_argument("--no-partial-save", action="store_true", help="被 cancel 中断时不保存已完成批次")
    llm_trans.add_argument("--no-save", action="store_true", help="不落盘提案文件")
    llm_trans.add_argument("--out", default="", help="可选：把完整 JSON 落盘到文件避免终端截断")
    llm_trans.add_argument("--label", default="", help="前置检查点说明")
    llm_trans.add_argument("--async", dest="run_async", action="store_true", help="异步提交并立即返回 batch_id，配合 kikusub local-llm wait 单路等待")
    llm_trans.add_argument("--base-url", default="", help="覆盖本机 LM Studio 地址")
    llm_trans.add_argument("--model", default="", help="覆盖模型标识")
    llm_trans.set_defaults(func=cmds["cmd_local_llm"])

    llm_scan = llm_sub.add_parser("anomaly-scan", parents=[child], help="本地短批语义异常巡检（零正文，仅返回异常条号）")
    llm_scan.add_argument("--from", dest="start", type=int, default=None, help="起始字幕条号（1-based 序号，非时间码）")
    llm_scan.add_argument("--to", dest="end", type=int, default=None, help="结束字幕条号（1-based 序号，含）")
    llm_scan.add_argument("--chapter", default="", help="按章节名或 ID 限定巡检范围")
    llm_scan.add_argument("--from-time", type=parse_timecode, default=None, help="按时间码限定起点（秒或 MM:SS / HH:MM:SS）")
    llm_scan.add_argument("--to-time", type=parse_timecode, default=None, help="按时间码限定终点（秒或 MM:SS / HH:MM:SS）")
    llm_scan.add_argument("--all", dest="all_scopes", action="store_true", help="忽略会话作用域锁，覆盖全片")
    llm_scan.add_argument("--force-overwrite", action="store_true", help="预留参数（兼容统一 CLI 口径）")
    llm_scan.add_argument("--batch-size", type=int, default=15, help="每批句数（默认 15）")
    llm_scan.add_argument("--context", type=int, choices=[2048, 4096, 8192], default=None, help="指定上下文档位（默认自动）")
    llm_scan.add_argument("--out", default="", help="可选：把完整 JSON 落盘到文件避免终端截断")
    llm_scan.add_argument("--base-url", default="", help="覆盖本机 LM Studio 地址")
    llm_scan.add_argument("--model", default="", help="覆盖模型标识")
    llm_scan.set_defaults(func=cmds["cmd_local_llm"])

    llm_struct = llm_sub.add_parser(
        "structure",
        parents=[child],
        help="本地模型局部结构整理（仅对可疑窗口执行安全 merge/delete/replace_text）",
    )
    llm_struct.add_argument("--from", dest="start", type=int, default=None, help="起始字幕条号（1-based 序号）")
    llm_struct.add_argument("--to", dest="end", type=int, default=None, help="结束字幕条号（1-based 序号，含）")
    llm_struct.add_argument("--chapter", default="", help="按章节名或 ID 限定结构整理范围")
    llm_struct.add_argument("--from-time", type=parse_timecode, default=None, help="按时间码限定起点（秒或 MM:SS / HH:MM:SS）")
    llm_struct.add_argument("--to-time", type=parse_timecode, default=None, help="按时间码限定终点（秒或 MM:SS / HH:MM:SS）")
    llm_struct.add_argument("--all", dest="all_scopes", action="store_true", help="忽略会话作用域锁，覆盖全片")
    llm_struct.add_argument("--full", action="store_true", help="强制扫描范围内全部短批（默认仅扫描 structure-check 检出的可疑窗口）")
    llm_struct.add_argument("--force-overwrite", action="store_true", help="忽略本范围内译文条数保护")
    llm_struct.add_argument("--lang", default="ja", help="原文语种（默认 ja）")
    llm_struct.add_argument("--batch-size", type=int, default=18, help="每窗句数（默认 18）")
    llm_struct.add_argument("--context", type=int, choices=[2048, 4096, 8192], default=None, help="指定上下文档位（默认至少 4096）")
    llm_struct.add_argument("--apply", action="store_true", help="通过唯一结构校验层并单步原子写回（可 undo）")
    llm_struct.add_argument("--no-partial-save", action="store_true", help="被 cancel 中断时不保存已完成窗口")
    llm_struct.add_argument("--no-save", action="store_true", help="预览模式不落盘 .ai-structure.json")
    llm_struct.add_argument("--out", default="", help="可选：把完整 JSON 落盘到文件避免终端截断")
    llm_struct.add_argument("--label", default="", help="统一历史栈操作说明")
    llm_struct.add_argument("--base-url", default="", help="覆盖本机 LM Studio 地址")
    llm_struct.add_argument("--model", default="", help="覆盖模型标识")
    llm_struct.set_defaults(func=cmds["cmd_local_llm"])

    llm_cancel = llm_sub.add_parser("cancel", parents=[child], help="协作取消当前正在运行的本地短批任务（默认保留已完成批次）")
    llm_cancel.set_defaults(func=cmds["cmd_local_llm"])

    llm_wait = llm_sub.add_parser("wait", parents=[child], help="单路轮询等待异步本地短批完成并输出结果")
    llm_wait.add_argument("batch_id", nargs="?", default="", help="可选：指定 batch_id（默认等待当前或最近一次本地短批）")
    llm_wait.add_argument("--timeout", type=float, default=1800.0, help="最长等待秒数（默认 1800）")
    llm_wait.add_argument("--interval", type=float, default=2.0, help="轮询间隔秒数（默认 2.0）")
    llm_wait.add_argument("--out", default="", help="可选：把完整 JSON 落盘到文件避免终端截断")
    llm_wait.add_argument("--quiet", action="store_true", help="静默等待，不向 stderr 打印进度")
    llm_wait.set_defaults(func=cmds["cmd_local_llm"])

    llm_traces = llm_sub.add_parser("traces", parents=[child], help="查看本地 LM Studio 完整交互留痕回放页路径（零正文）")
    llm_traces.add_argument("--limit", type=int, default=30, help="最多列出最近 N 个场次")
    llm_traces.set_defaults(func=cmds["cmd_local_llm"])

    struct_chk = sub.add_parser(
        "structure-check",
        parents=[child],
        help="纯规则字幕结构快速体检（零 LLM 成本、零正文泄露）",
    )
    struct_chk.add_argument("--chapter", default="", help="按章节名或 ID 限定体检范围")
    struct_chk.add_argument("--from", dest="start", type=int, default=None, help="起始字幕条号（1-based 序号）")
    struct_chk.add_argument("--to", dest="end", type=int, default=None, help="结束字幕条号（1-based 序号，含）")
    struct_chk.add_argument("--from-time", type=parse_timecode, default=None, help="按时间码限定起点（秒或 MM:SS / HH:MM:SS）")
    struct_chk.add_argument("--to-time", type=parse_timecode, default=None, help="按时间码限定终点（秒或 MM:SS / HH:MM:SS）")
    struct_chk.add_argument("--all", dest="all_scopes", action="store_true", help="忽略会话作用域锁，扫描全片")
    struct_chk.add_argument("--batch-size", type=int, default=18, help="建议结构整理窗口大小（默认 18）")
    struct_chk.set_defaults(func=cmds["cmd_structure_check"])

    clean_p = sub.add_parser(
        "clean-punct",
        parents=[child],
        help="批量清理原文/译文标点（支持章节作用域锁、三档中文停顿空格与一步撤回）",
    )
    clean_p.add_argument("--chapter", default="", help="按章节名或 ID 限定清理范围")
    clean_p.add_argument("--from", dest="start", type=int, default=None, help="起始字幕条号（1-based 序号）")
    clean_p.add_argument("--to", dest="end", type=int, default=None, help="结束字幕条号（1-based 序号，含）")
    clean_p.add_argument("--from-time", type=parse_timecode, default=None, help="按时间码限定起点（秒或 MM:SS / HH:MM:SS）")
    clean_p.add_argument("--to-time", type=parse_timecode, default=None, help="按时间码限定终点（秒或 MM:SS / HH:MM:SS）")
    clean_p.add_argument("--all", dest="all_scopes", action="store_true", help="忽略会话作用域锁，覆盖全片")
    clean_p.add_argument(
        "--tracks",
        choices=["source", "target", "both"],
        default="both",
        help="清理轨道（source / target / both，默认 both，无译文轨时自动仅清原文）",
    )
    clean_p.add_argument("--lang", default="", help="目标译文轨语种（默认优先 zh-Hans）")
    clean_p.add_argument(
        "--mid",
        choices=["delete", "half", "full"],
        default="delete",
        help="原文句中标点处理（默认 delete）",
    )
    clean_p.add_argument(
        "--ellipsis",
        choices=["trailing", "all", "keep"],
        default="trailing",
        help="原文省略号处理（默认 trailing）",
    )
    clean_p.add_argument(
        "--target-ellipsis",
        choices=["auto", "trailing", "pause", "all", "keep"],
        default="auto",
        help="译文省略号处理（默认 auto：若活跃风格库禁句中省略号则自动用 pause，否则用 trailing）",
    )
    clean_p.add_argument(
        "--pause",
        choices=["half", "wide", "keep"],
        default="half",
        help="中文译文句中停顿逗号风格（默认 half 单半角空格；wide 双全角空格；keep 保留）",
    )
    clean_p.add_argument("--no-collapse", action="store_true", help="译文不折叠连续重复标点")
    clean_p.add_argument(
        "--flatten-newlines",
        action="store_true",
        help="将单条口语字幕内的硬换行合并为单行（CJK 直接拼接，英文补空格；默认跳过 >7s 画面提示卡）",
    )
    clean_p.add_argument(
        "--include-long-cards",
        action="store_true",
        help="配合 --flatten-newlines 使用：连 >7s 的多行画面提示卡一并合为单行",
    )
    clean_p.add_argument("--dry-run", action="store_true", help="仅预演统计，不写回工作区（未传 --apply 时默认预览）")
    clean_p.add_argument("--apply", action="store_true", help="应用标点清理并单步压入统一历史栈（可 undo）")
    clean_p.add_argument("--label", default="", help="自定义历史栈操作说明")
    clean_p.set_defaults(func=cmds["cmd_clean_punct"])

    clean_f = sub.add_parser(
        "clean-fillers",
        parents=[child],
        help="清理句首语气词（あっ / あー / んっ；支持敏感档、条号子集与一步撤回）",
    )
    clean_f.add_argument("--chapter", default="", help="按章节名或 ID 限定清理范围")
    clean_f.add_argument("--from", dest="start", type=int, default=None, help="起始字幕条号（1-based 序号）")
    clean_f.add_argument("--to", dest="end", type=int, default=None, help="结束字幕条号（1-based 序号，含）")
    clean_f.add_argument("--from-time", type=parse_timecode, default=None, help="按时间码限定起点（秒或 MM:SS / HH:MM:SS）")
    clean_f.add_argument("--to-time", type=parse_timecode, default=None, help="按时间码限定终点（秒或 MM:SS / HH:MM:SS）")
    clean_f.add_argument("--all", dest="all_scopes", action="store_true", help="忽略会话作用域锁，覆盖全片")
    clean_f.add_argument(
        "--tier",
        choices=["safe", "all"],
        default="safe",
        help="词表档位（safe 只删纯气声，all 含 うん / いや 等可能有实义的词；默认 safe）",
    )
    clean_f.add_argument(
        "--indices",
        default="",
        help="只应用这些条号（如 12,40-44；人审勾选后用），不传则作用域内全量",
    )
    clean_f.add_argument("--dry-run", action="store_true", help="仅预演命中，不写回工作区（未传 --apply 时默认预览）")
    clean_f.add_argument("--apply", action="store_true", help="应用清理并单步压入统一历史栈（可 undo）")
    clean_f.add_argument("--label", default="", help="自定义历史栈操作说明")
    clean_f.set_defaults(func=cmds["cmd_clean_fillers"])

    fillers_p = sub.add_parser("fillers", parents=[child], help="读写用户句首词表（自加 / 别删）")
    fillers_sub = fillers_p.add_subparsers(dest="fillers_action", required=True)

    fillers_list = fillers_sub.add_parser("list", parents=[child], help="查看自加词与别删词")
    fillers_list.set_defaults(func=cmds["cmd_fillers"])

    fillers_add = fillers_sub.add_parser(
        "add",
        parents=[child],
        help="加一个句首词（一律归入安全档；要「加了但不删」用 mute）",
    )
    fillers_add.add_argument("term", help="要加入的词（如 うぅ）")
    fillers_add.set_defaults(func=cmds["cmd_fillers"])

    fillers_mute = fillers_sub.add_parser("mute", parents=[child], help="设为「以后别删这个词」（优先级最高）")
    fillers_mute.add_argument("term", help="不再删的词（如 あー）")
    fillers_mute.set_defaults(func=cmds["cmd_fillers"])

    fillers_unmute = fillers_sub.add_parser("unmute", parents=[child], help="取消「以后别删」，恢复可删")
    fillers_unmute.add_argument("term", help="恢复可删的词")
    fillers_unmute.set_defaults(func=cmds["cmd_fillers"])

    fillers_rm = fillers_sub.add_parser("remove", parents=[child], help="从自加 / 别删两个列表里都移除")
    fillers_rm.add_argument("term", help="要移除的词")
    fillers_rm.set_defaults(func=cmds["cmd_fillers"])

    diag_p = sub.add_parser("diag", parents=[child], help="面向 Agent 复盘的结构化诊断摘要（零正文泄露）")
    diag_p.add_argument("--run", default="latest", help="场次名称（默认 latest）")
    diag_p.add_argument("--day", action="store_true", help="聚合全天同片全部场次（默认只汇总当前会话/最近一轮）")
    diag_p.add_argument("--list", dest="list_runs", action="store_true", help="列出近期所有诊断场次")
    diag_p.add_argument("--limit", type=int, default=20, help="--list 最多显示条数")
    diag_p.add_argument("--anomalies", action="store_true", help="只看自动检出的反模式/耗时告警")
    diag_p.add_argument("--events", action="store_true", help="附带最近事件流（零正文）")
    diag_p.add_argument("--max-events", type=int, default=120, help="--events 最多附带条数")
    diag_p.set_defaults(func=cmds["cmd_diag"])

    # `diag bundle` / `diag bundles`：把"复现要用的东西"打成一个 zip。
    # 挂在 `diag` 下而不是新开顶层命令，是因为两者回答的是同一个问题
    # （"这次到底发生了什么"），只是粒度不同：摘要 vs 全量材料。
    diag_sub = diag_p.add_subparsers(dest="diag_action", required=False)
    diag_bundle_p = diag_sub.add_parser(
        "bundle", parents=[child], help="生成诊断包 zip（日志/环境/工程结构 + README + manifest）"
    )
    diag_bundle_p.add_argument("--out", default="", help="额外复制一份到指定目录（如 ~/Desktop）")
    diag_bundle_p.add_argument("--no-logs", action="store_true", help="只导环境 + 工程结构，不带日志")
    diag_bundle_p.add_argument(
        "--sensitive",
        action="store_true",
        help="媒体名打码为 <media:sha1前8位>，并从日志里一并抹掉",
    )
    diag_bundle_p.set_defaults(func=cmds["cmd_diag_bundle"], diag_action="bundle")
    diag_files_p = diag_sub.add_parser(
        "bundles", parents=[child], help="列出已生成的诊断包（只保留最近 5 份）"
    )
    diag_files_p.set_defaults(func=cmds["cmd_diag_bundle"], diag_action="list")

    relay = sub.add_parser(
        "relay",
        parents=[child],
        help="人工外带中转接力（零 stdout 正文泄露，支持分批导出与校验回填）",
    )
    relay_sub = relay.add_subparsers(dest="relay_action", required=True)

    relay_exp = relay_sub.add_parser("export", parents=[child], help="导出分批输入文件、空壳输出文件与源指纹清单")
    relay_exp.add_argument("--kind", choices=["polish", "translate"], required=True, help="中转任务类型")
    relay_exp.add_argument("--lang", default="", help="翻译目标语种（translate 必填，如 zh-Hans）")
    relay_exp.add_argument("--src-lang", default="ja", help="原文语种（默认 ja）")
    relay_exp.add_argument("--dual", action="store_true", help="润色时附带第二版 B 对照参考")
    relay_exp.add_argument("--by-chapters", action="store_true", help="优先按工程区间章节切分批次")
    relay_exp.add_argument("--batch-size", type=int, default=150, help="每批最大句数（默认 150）")
    relay_exp.add_argument("--from", dest="start", type=int, default=None, help="片段起始条号（1 起）")
    relay_exp.add_argument("--to", dest="end", type=int, default=None, help="片段结束条号（含）")
    relay_exp.add_argument("--out", required=True, help="导出目录路径")
    relay_exp.set_defaults(func=cmds["cmd_relay"])

    relay_imp = relay_sub.add_parser("import", parents=[child], help="校验人工填回的结果文件，组装标准提案并可选一键应用")
    relay_imp.add_argument("--dir", required=True, help="中转包目录路径")
    relay_imp.add_argument("--apply", action="store_true", help="校验通过后自动前置检查点并一步应用")
    relay_imp.add_argument("--no-save", action="store_true", help="不落盘标准提案文件")
    relay_imp.add_argument("--label", default="", help="前置检查点说明")
    relay_imp.set_defaults(func=cmds["cmd_relay"])

    chapters = sub.add_parser("chapters", parents=[child], help="读写工程章节/时刻点标记")
    chapters_sub = chapters.add_subparsers(dest="chapters_action", required=True)

    ch_list = chapters_sub.add_parser("list", parents=[child], help="查看当前媒体的章节标记")
    ch_list.add_argument("--out", default="", help="可选：同时导出章节 JSON 到本地文件")
    ch_list.set_defaults(func=cmds["cmd_chapters"])

    ch_status = chapters_sub.add_parser("status", parents=[child], help="单章/全章轻量完工自检摘要")
    ch_status.add_argument("--chapter", default="", help="可选：按章节名或 ID 筛选单章")
    ch_status.set_defaults(func=cmds["cmd_chapters"])

    ch_set = chapters_sub.add_parser("set", parents=[child], help="从 JSON 文件整表保存章节标记（一步可撤回）")
    ch_set.add_argument("--file", required=True, help='章节 JSON 文件（{"marks":[...]} 或 [...]）')
    ch_set.add_argument("--label", default="", help="历史操作说明")
    ch_set.set_defaults(func=cmds["cmd_chapters"])

    ch_add = chapters_sub.add_parser("add", parents=[child], help="原子新增一条区间章节或时刻点（单步可撤回）")
    ch_add.add_argument("--from", dest="start", required=True, help="起点时间（秒或 MM:SS / HH:MM:SS）")
    ch_add.add_argument("--to", dest="end", default=None, help="可选：终点时间；不传则创建时刻点")
    ch_add.add_argument("--title", default="", help="可选：章节标题；留空按模板自动命名")
    ch_add.add_argument(
        "--auto-renumber",
        dest="auto_renumber",
        action=argparse.BooleanOptionalAction,
        default=None,
        help="插入后是否按时间自动重排模板编号（默认跟随系统设置）",
    )
    ch_add.set_defaults(func=cmds["cmd_chapters"])

    ch_rename = chapters_sub.add_parser("rename", parents=[child], help="重命名指定章节并自动同步活跃作用域（单步可撤回）")
    ch_rename.add_argument("target", help="章节 ID 或标题（支持唯一子串）")
    ch_rename.add_argument("--to", required=True, help="新标题")
    ch_rename.set_defaults(func=cmds["cmd_chapters"])

    ch_rm = chapters_sub.add_parser("remove", parents=[child], help="删除指定章节或时刻点（单步可撤回）")
    ch_rm.add_argument("target", help="章节 ID 或标题（支持唯一子串）")
    ch_rm.add_argument(
        "--auto-renumber",
        dest="auto_renumber",
        action=argparse.BooleanOptionalAction,
        default=None,
        help="删除后是否按时间自动重排模板编号（默认跟随系统设置）",
    )
    ch_rm.set_defaults(func=cmds["cmd_chapters"])

    ch_renum = chapters_sub.add_parser("renumber", parents=[child], help="按时间顺序重排章节模板编号（单步可撤回）")
    ch_renum.add_argument("--all", action="store_true", help="连同用户自定义名称的区间章节一并按模板重排")
    ch_renum.set_defaults(func=cmds["cmd_chapters"])

    ch_split = chapters_sub.add_parser("split", parents=[child], help="在指定时间点将区间章节一分为二（单步可撤回）")
    ch_split.add_argument("target", help="章节 ID 或标题（支持唯一子串）")
    ch_split.add_argument("--at", required=True, help="拆分时间点（秒或 MM:SS / HH:MM:SS）")
    ch_split.add_argument(
        "--auto-renumber",
        dest="auto_renumber",
        action=argparse.BooleanOptionalAction,
        default=None,
        help="拆分后是否按时间自动重排模板编号（默认跟随系统设置）",
    )
    ch_split.set_defaults(func=cmds["cmd_chapters"])

    ch_claim = chapters_sub.add_parser("claim", parents=[child], help="认领区间章节的并行锁区租约（TTL 2 小时）")
    ch_claim.add_argument("target", help="章节 ID 或标题")
    ch_claim.add_argument("--owner", default="", help="可选占用者标识")
    ch_claim.set_defaults(func=cmds["cmd_chapters"])

    ch_rel = chapters_sub.add_parser("release", parents=[child], help="释放并行分章租约（幂等）")
    ch_rel.add_argument("--chapter", default="", help="按章节 ID/标题释放")
    ch_rel.add_argument("--all", action="store_true", help="释放当前工程全部租约")
    ch_rel.set_defaults(func=cmds["cmd_chapters"])

    ch_leases = chapters_sub.add_parser("leases", parents=[child], help="查看当前工程所有活跃租约")
    ch_leases.set_defaults(func=cmds["cmd_chapters"])

    ch_as = chapters_sub.add_parser("auto-split", parents=[child], help="按条数均衡 + 最大静音空档自动切分章节")
    ch_as.add_argument("--from", dest="start", type=parse_timecode, default=0.0, help="起始时间（秒或 MM:SS / HH:MM:SS，默认 0）")
    ch_as.add_argument("--to", dest="end", type=parse_timecode, default=None, help="结束时间（秒或 MM:SS / HH:MM:SS，默认片尾）")
    ch_as.add_argument("--parts", type=int, default=None, help="切分章数（>=2）")
    ch_as.add_argument("--chunk-min", dest="chunk_min", type=float, default=15.0, help="未传 --parts 时每章目标分钟数")
    ch_as.add_argument("--prefix", default="P", help="章节前缀（默认 P）")
    ch_as.add_argument("--dry-run", action="store_true", help="仅预演不写入章节")
    ch_as.set_defaults(func=cmds["cmd_chapters"])

    scope_p = sub.add_parser("scope", parents=[child], help="锁定/查看/解除会话级活跃作用域（章节或时间区间）")
    scope_sub = scope_p.add_subparsers(dest="scope_action", required=True)

    sc_set = scope_sub.add_parser("set", parents=[child], help="锁定当前作用域到指定章节或时间区间")
    sc_set.add_argument("--chapter", default="", help="章节名或 ID")
    sc_set.add_argument("--from", dest="start", type=parse_timecode, default=None, help="起始时间（秒或 MM:SS / HH:MM:SS）")
    sc_set.add_argument("--to", dest="end", type=parse_timecode, default=None, help="结束时间（秒或 MM:SS / HH:MM:SS）")
    sc_set.add_argument("--label", default="", help="自定义作用域标签")
    sc_set.set_defaults(func=cmds["cmd_scope"])

    sc_show = scope_sub.add_parser("show", parents=[child], help="查看当前会话活跃作用域")
    sc_show.set_defaults(func=cmds["cmd_scope"])

    sc_clear = scope_sub.add_parser("clear", parents=[child], help="清除活跃作用域锁定")
    sc_clear.set_defaults(func=cmds["cmd_scope"])

    glossary = sub.add_parser("glossary", parents=[child], help="读写项目级专名词表（敏感模式支持文件读写不回显）")
    glossary_sub = glossary.add_subparsers(dest="glossary_action", required=True)

    gl_list = glossary_sub.add_parser("list", parents=[child], help="查看或导出专名词表")
    gl_list.add_argument("--out", default="", help="可选：导出词表 JSON 到本地文件（敏感模式不回显 stdout）")
    gl_list.set_defaults(func=cmds["cmd_glossary"])

    gl_add = glossary_sub.add_parser("add", parents=[child], help="添加或更新一条专名词条（敏感模式禁用，请改用 set --file）")
    gl_add.add_argument("src", nargs="?", default="", help="原文规范术语（或未传 --alias 时的错写）")
    gl_add.add_argument("dst", nargs="?", default="", help="固定译名或规范写法")
    gl_add.add_argument("--canonical", default="", help="显式指定日文规范名（可不传位置参数）")
    gl_add.add_argument("--target", default="", help="显式指定中文译名（配合 --canonical 使用）")
    gl_add.add_argument("--alias", action="append", default=[], help="可重复传入的错写别名（显式挂入规范名实体的 aliases）")
    gl_add.add_argument("--alias-only", action="store_true", help="明确仅登记日文错听别名映射（位置参数模式下 src 归入 dst 的 aliases）")
    gl_add.add_argument("--note", default="", help="可选备注")
    gl_add.set_defaults(func=cmds["cmd_glossary"])

    gl_set = glossary_sub.add_parser("set", parents=[child], help="从 JSON 文件整表写入专名词表")
    gl_set.add_argument("--file", required=True, help='词表 JSON 文件（{"entries":[...]} 或 [...]）')
    gl_set.set_defaults(func=cmds["cmd_glossary"])

    gl_disc = glossary_sub.add_parser("discover", parents=[child], help="0-token 冷启动发现专名候选")
    gl_disc.add_argument("--limit", type=int, default=40, help="最多返回候选数")
    gl_disc.add_argument("--repeat", type=int, default=2, help="最少出现次数")
    gl_disc.set_defaults(func=cmds["cmd_glossary"])

    gl_scan = glossary_sub.add_parser("scan", parents=[child], help="全片巡检专名命中与变体")
    gl_scan.add_argument("--threshold", type=float, default=0.72, help="相似度阈值")
    gl_scan.add_argument("--entity-ids", nargs="*", default=[], help="限定实体 ID")
    gl_scan.set_defaults(func=cmds["cmd_glossary"])

    gl_app = glossary_sub.add_parser("apply", parents=[child], help="一步批量应用专名词表替换（自动前置检查点）")
    gl_app.add_argument("--entity-ids", nargs="*", default=[], help="限定实体 ID")
    gl_app.add_argument("--indices", nargs="*", type=int, default=[], help="限定 1-based 句号")
    gl_app.add_argument("--no-targets", action="store_true", help="不替换译文轨")
    gl_app.add_argument("--label", default="", help="检查点说明")
    gl_app.set_defaults(func=cmds["cmd_glossary"])

    glossary_sub.add_parser("extract", parents=[child], help="AI 提取专名词条").set_defaults(func=cmds["cmd_glossary"])
    gl_ep = glossary_sub.add_parser("extract-prompt", parents=[child], help="生成外带术语提取提示词")
    gl_ep.add_argument("--out", default="", help="输出提示词文件")
    gl_ep.set_defaults(func=cmds["cmd_glossary"])

    gl_glob = glossary_sub.add_parser("global", parents=[child], help="跨片全局专名词表")
    ggsub = gl_glob.add_subparsers(dest="glossary_global_action", required=True)
    ggsub.add_parser("list", parents=[child], help="查看全局专名词表").set_defaults(func=cmds["cmd_glossary"])
    gg_set = ggsub.add_parser("set", parents=[child], help="从 JSON 文件写入全局词表")
    gg_set.add_argument("--file", required=True, help="全局词表 JSON 文件")
    gg_set.set_defaults(func=cmds["cmd_glossary"])
    ggsub.add_parser("promote", parents=[child], help="将当前项目词表提升到全局词表").set_defaults(func=cmds["cmd_glossary"])
    ggsub.add_parser("match", parents=[child], help="从全局词表匹配当前影片").set_defaults(func=cmds["cmd_glossary"])

    lexicon_p = sub.add_parser(
        "lexicon",
        parents=[child],
        help="跨影片个人词库：速查 / 收录 / 导出 / 批匹配（敏感模式只回计数或落文件）",
    )
    lexicon_sub = lexicon_p.add_subparsers(dest="lexicon_action", required=True)

    lx_stats = lexicon_sub.add_parser("stats", parents=[child], help="轻量词库统计总览（毫秒级，跳过 O(N²) 扫描）")
    lx_stats.set_defaults(func=cmds["cmd_lexicon"])

    lx_audit = lexicon_sub.add_parser("audit", parents=[child], help="全库健康与关系完整性体检")
    lx_audit.add_argument("--near-form-limit", dest="near_form_limit", type=int, default=50, help="近形候选扫描上限（默认 50，0=跳过）")
    lx_audit.add_argument("--out", default="", help="可选：完整体检报告落盘路径（0600 权限）")
    lx_audit.set_defaults(func=cmds["cmd_lexicon"])

    lx_get = lexicon_sub.add_parser("get", parents=[child], help="精查单卡全文与解析后的词族关系（含备注）")
    lx_get.add_argument("card_id", help="卡片 ID")
    lx_get.add_argument("--out", default="", help="可选：单卡详情落盘路径（0600 权限）")
    lx_get.set_defaults(func=cmds["cmd_lexicon"])

    lx_search = lexicon_sub.add_parser("search", parents=[child], help="按假名 / 罗马音 / 错写 / 释义翻找（多字段子串）")
    lx_search.add_argument("query", nargs="?", default="", help="查询串（空 = 最近更新的 20 张）")
    lx_search.add_argument("--kind", default="", help="只保留某类：mishearing / chunk / term")
    lx_search.add_argument("--tags", default="", help="按标签筛选（逗号分隔；敏感模式禁用明文）")
    lx_search.add_argument(
        "--sort",
        choices=["updated_desc", "created_desc", "romaji_asc", "missing_meaning_first"],
        default="updated_desc",
        help="排序方式（默认 updated_desc）",
    )
    lx_search.add_argument("--limit", type=int, default=0, help="最多返回几张（默认 20）")
    lx_search.add_argument("--out", default="", help="可选：导出命中 JSON 到本地文件（敏感模式不回显 stdout）")
    lx_search.set_defaults(func=cmds["cmd_lexicon"])

    lx_add = lexicon_sub.add_parser(
        "add",
        parents=[child],
        help="收录一张卡（敏感模式禁用明文参数，请改用 --file）",
    )
    lx_add.add_argument("--term", default="", help="正确写法（如 ギンギン）")
    lx_add.add_argument("--reading", default="", help="假名（空则用罗马音自动补）")
    lx_add.add_argument("--romaji", default="", help="罗马音（如 gingin）")
    lx_add.add_argument("--meaning", default="", help="中文释义")
    lx_add.add_argument("--preferred", default="", help="惯用译法")
    lx_add.add_argument("--wrong", default="", help="错写形态，逗号分隔（如 kingking,キンキン）")
    lx_add.add_argument("--example", default="", help="例句原文")
    lx_add.add_argument("--example-zh", dest="example_zh", default="", help="例句译文")
    lx_add.add_argument("--source", default="", help="例句出处（片名 + 时间码，不存绝对路径）")
    lx_add.add_argument(
        "--kind",
        choices=["mishearing", "chunk", "term"],
        default="mishearing",
        help="卡片类型（只影响默认排序与徽标，不影响搜索；默认 mishearing）",
    )
    lx_add.add_argument("--file", default="", help='卡片 JSON 文件（数组或 {"cards":[…]}）；敏感模式唯一入口')
    lx_add.add_argument("--dry-run", dest="dry_run", action="store_true", help="仅预览校验与去重估算，不写库")
    lx_add.set_defaults(func=cmds["cmd_lexicon"])

    lx_upd = lexicon_sub.add_parser("update", parents=[child], help="按 id 批量原地更新词库卡片")
    lx_upd.add_argument("--file", required=True, help='更新 JSON 文件（数组或 {"cards":[…]}，每项须含 id）')
    lx_upd.add_argument("--dry-run", dest="dry_run", action="store_true", help="仅预览每张卡的变更字段，不写库")
    lx_upd.set_defaults(func=cmds["cmd_lexicon"])

    lx_export = lexicon_sub.add_parser("export", parents=[child], help="导出整份或子集词库到本地文件（唯一的读出口）")
    lx_export.add_argument(
        "--out",
        default="",
        help="导出文件路径（必须给：响应里不回正文，所以没有默认值）",
    )
    lx_export.add_argument(
        "--format",
        type=lambda s: s.lower(),
        choices=["json", "csv", "md", "html", "anki_tsv"],
        default="json",
        help="导出格式（默认 json）",
    )
    lx_export.add_argument("--ids", nargs="+", default=None, help="可选：只导出指定卡片 ID 子集")
    lx_export.add_argument(
        "--theme",
        choices=["washi", "midnight", "studio"],
        default="washi",
        help="HTML 导出主题（默认 washi）",
    )
    lx_export.add_argument("--no-embed-audio", dest="no_embed_audio", action="store_true", help="HTML 导出时不内嵌原声")
    lx_export.set_defaults(func=cmds["cmd_lexicon"])

    lx_match = lexicon_sub.add_parser(
        "match",
        parents=[child],
        help="看当前区间会命中哪些卡（只认 term 与 wrong_forms，给提示词 / Agent 用）",
    )
    lx_match.add_argument("--chapter", default="", help="按章节名或 ID 限定区间")
    lx_match.add_argument("--from", dest="start", type=int, default=None, help="起始字幕条号（1-based）")
    lx_match.add_argument("--to", dest="end", type=int, default=None, help="结束字幕条号（1-based，含）")
    lx_match.add_argument("--from-time", type=parse_timecode, default=None, help="按时间码限定起点")
    lx_match.add_argument("--to-time", type=parse_timecode, default=None, help="按时间码限定终点")
    lx_match.add_argument("--all", dest="all_scopes", action="store_true", help="忽略会话作用域锁，覆盖全片")
    lx_match.add_argument("--file", default="", help="直接给一批文本（每行一条），不读当前字幕表")
    lx_match.set_defaults(func=cmds["cmd_lexicon"])

    lx_del = lexicon_sub.add_parser("delete", parents=[child], help="删除词库卡片")
    lx_del.add_argument("card_id", help="卡片 ID")
    lx_del.set_defaults(func=cmds["cmd_lexicon"])
    lx_bdel = lexicon_sub.add_parser("batch-delete", parents=[child], help="批量删除词库卡片")
    lx_bdel.add_argument("--ids", nargs="+", required=True, help="要删除的卡片 ID 列表")
    lx_bdel.set_defaults(func=cmds["cmd_lexicon"])
    lx_af = lexicon_sub.add_parser("autofill", parents=[child], help="自动补全词条假名与释义")
    lx_af.add_argument("term", help="日语词条")
    lx_af.set_defaults(func=cmds["cmd_lexicon"])
    lx_romaji = lexicon_sub.add_parser("romaji", parents=[child], help="纯本地词条转罗马音（敏感模式禁明文）")
    lx_romaji.add_argument("term", help="日语词条")
    lx_romaji.set_defaults(func=cmds["cmd_lexicon"])
    lx_audio = lexicon_sub.add_parser("audio", parents=[child], help="词库原声切片统计与孤儿回收")
    lx_audio_sub = lx_audio.add_subparsers(dest="audio_action", required=True)
    lx_audio_sub.add_parser("stats", parents=[child], help="查看原声切片占用与孤儿数").set_defaults(func=cmds["cmd_lexicon"])
    lx_audio_sub.add_parser("sweep", parents=[child], help="回收超宽限期的孤儿切片").set_defaults(func=cmds["cmd_lexicon"])
    lx_mg = lexicon_sub.add_parser("merge", parents=[child], help="合并重复词库卡片")
    lx_mg.add_argument("keep_id", help="保留卡片 ID")
    lx_mg.add_argument("drop_ids", nargs="+", help="要合并删除的卡片 ID")
    lx_mg.add_argument("--dry-run", dest="dry_run", action="store_true", help="仅预览合并后计数与 12 条关联上限溢出")
    lx_mg.set_defaults(func=cmds["cmd_lexicon"])
    lx_bt = lexicon_sub.add_parser("batch-tag", parents=[child], help="批量给词库卡片打标或去标")
    lx_bt.add_argument("--ids", nargs="+", required=True, help="卡片 ID 列表")
    lx_bt.add_argument("--tags", required=True, help="逗号分隔标签")
    lx_bt.add_argument("--mode", choices=["add", "remove", "set"], default="add", help="打标模式")
    lx_bt.set_defaults(func=cmds["cmd_lexicon"])

    lx_tags = lexicon_sub.add_parser("tags", parents=[child], help="标签重构（重命名 / 删除 / 迁移方括号标签）")
    lx_tags_sub = lx_tags.add_subparsers(dest="tags_action", required=True)
    lx_tr = lx_tags_sub.add_parser("rename", parents=[child], help="重命名标签")
    lx_tr.add_argument("--from", dest="old_tag", required=True, help="旧标签名")
    lx_tr.add_argument("--to", dest="new_tag", required=True, help="新标签名")
    lx_tr.set_defaults(func=cmds["cmd_lexicon"])
    lx_td = lx_tags_sub.add_parser("delete", parents=[child], help="删除标签")
    lx_td.add_argument("--tag", required=True, help="要删除的标签名")
    lx_td.set_defaults(func=cmds["cmd_lexicon"])
    lx_tm = lx_tags_sub.add_parser("migrate-brackets", parents=[child], help="迁移历史方括号标签")
    lx_tm.set_defaults(func=cmds["cmd_lexicon"])

    lx_fam = lexicon_sub.add_parser("family", parents=[child], help="词族树与关联关系")
    lx_fam_sub = lx_fam.add_subparsers(dest="family_action", required=True)
    lx_fam_sub.add_parser("tree", parents=[child], help="查看词族树").set_defaults(func=cmds["cmd_lexicon"])
    lx_fam_sub.add_parser("suggest", parents=[child], help="生成词族建议").set_defaults(func=cmds["cmd_lexicon"])
    lx_fl = lx_fam_sub.add_parser("link", parents=[child], help="建立/修改/解除词族关系（支持 --file 原子批量）")
    lx_fl.add_argument("--parent", default="", help="父卡 ID（或 related 的 b_id）")
    lx_fl.add_argument("--child", default="", help="子卡 ID（或 related 的 a_id）")
    lx_fl.add_argument("--a", dest="a_id", default="", help="对称关联左侧卡片 ID（--child 别名）")
    lx_fl.add_argument("--b", dest="b_id", default="", help="对称关联右侧卡片 ID（--parent 别名）")
    lx_fl.add_argument("--children", nargs="+", default=None, help="batch 模式的子卡 ID 列表")
    lx_fl.add_argument(
        "--action",
        dest="link_action",
        choices=["parent", "related", "unparent", "unrelate", "batch"],
        default="parent",
        help="关系类型（默认 parent）",
    )
    lx_fl.add_argument("--note", default=None, help="自由关系说明（≤80 字；敏感模式禁用明文）")
    lx_fl.add_argument("--clear-note", dest="clear_note", action="store_true", help="显式清除已有关系说明")
    lx_fl.add_argument("--file", default="", help='批量关系操作 JSON 文件（数组或 {"ops":[…]}，原子单步撤销）')
    lx_fl.add_argument("--dry-run", dest="dry_run", action="store_true", help="仅校验批量关系清单（限与 --file 联用）")
    lx_fl.add_argument("--label", default="", help="批量关系操作的单步撤销标签（限与 --file 联用）")
    lx_fl.set_defaults(func=cmds["cmd_lexicon"])
    lx_fi = lx_fam_sub.add_parser("ignore", parents=[child], help="忽略一对词族建议")
    lx_fi.add_argument("--a", dest="a_id", required=True, help="左侧卡片 ID")
    lx_fi.add_argument("--b", dest="b_id", required=True, help="右侧卡片 ID")
    lx_fi.set_defaults(func=cmds["cmd_lexicon"])
    lx_fam_sub.add_parser("ignore-all", parents=[child], help="忽略全部词族建议").set_defaults(func=cmds["cmd_lexicon"])

    lx_nf = lexicon_sub.add_parser("near-forms", parents=[child], help="扫描近形重复候选")
    lx_nf.add_argument("--limit", type=int, default=50, help="最多返回组数（默认 50）")
    lx_nf.set_defaults(func=cmds["cmd_lexicon"])

    lx_bf = lexicon_sub.add_parser("backfill-romaji", parents=[child], help="批量回填缺失罗马音")
    lx_bf.set_defaults(func=cmds["cmd_lexicon"])

    lx_cc = lexicon_sub.add_parser("capture-clip", parents=[child], help="从当前片源切原声并回写卡片例句")
    lx_cc.add_argument("--card-id", dest="card_id", default="", help="目标卡片 ID（单条模式）")
    lx_cc.add_argument("--cue", type=int, default=None, help="1-based 字幕条号（自动读取 start/end）")
    lx_cc.add_argument("--start", type=float, default=None, help="起点秒数")
    lx_cc.add_argument("--end", type=float, default=None, help="终点秒数")
    lx_cc.add_argument("--example-index", dest="example_index", type=int, default=0, help="绑定到第几条例句（默认 0）")
    lx_cc.add_argument("--file", default="", help="批量切条 JSON 清单路径")
    lx_cc.add_argument("--no-bind", dest="no_bind", action="store_true", help="仅切条不回写卡片 examples")
    lx_cc.set_defaults(func=cmds["cmd_lexicon"])
    lx_rq = lexicon_sub.add_parser("review-queue", parents=[child], help="获取词库复习队列")
    lx_rq.add_argument(
        "--scope",
        choices=["all", "due", "repeated", "source", "family", "tag", "unmastered"],
        default="due",
        help="队列范围（默认 due）",
    )
    lx_rq.add_argument("--tag", default="", help="按标签筛选（敏感模式禁明文）")
    lx_rq.add_argument("--source", default="", help="按出处筛选（敏感模式禁明文）")
    lx_rq.add_argument("--family-id", dest="family_id", default="", help="按词族母卡 ID 筛选")
    lx_rq.add_argument("--limit", type=int, default=20, help="最多返回条数")
    lx_rq.set_defaults(func=cmds["cmd_lexicon"])
    lx_rg = lexicon_sub.add_parser("review-grade", parents=[child], help="提交词库复习评分")
    lx_rg.add_argument("card_id", help="卡片 ID")
    lx_rg.add_argument(
        "grade",
        type=lambda s: str(s).strip().lower(),
        choices=["again", "hard", "good", "easy", "1", "2", "3", "4"],
        help="评分（again/1, hard/2, good/3, easy/4）",
    )
    lx_rg.set_defaults(func=cmds["cmd_lexicon"])
    lexicon_sub.add_parser("undo", parents=[child], help="撤回词库修改").set_defaults(func=cmds["cmd_lexicon"])
    lexicon_sub.add_parser("redo", parents=[child], help="重做词库修改").set_defaults(func=cmds["cmd_lexicon"])

    export = sub.add_parser("export", parents=[child], help="导出单语/双语字幕或压制成片")
    export_sub = export.add_subparsers(dest="export_action", required=True)

    exp_srt = export_sub.add_parser("srt", parents=[child], help="导出字幕文件（SRT / VTT / TXT / ASS）")
    exp_srt.add_argument(
        "--format",
        type=lambda s: s.upper(),
        choices=["SRT", "VTT", "TXT", "ASS"],
        default="SRT",
        help="导出格式（默认 SRT）",
    )
    exp_srt.add_argument(
        "--track",
        choices=["source", "target", "both"],
        default="source",
        help="导出轨道：source（原文）/ target（译文）/ both（双语）",
    )
    exp_srt.add_argument("--lang", default="", help="译文语种（track=target|both 必填，如 zh-Hans）")
    exp_srt.add_argument("--chapter", default="", help="按章节名或 ID 导出片段字幕")
    exp_srt.add_argument("--from", dest="start", type=parse_timecode, default=None, help="片段起始时间（秒或 MM:SS）")
    exp_srt.add_argument("--to", dest="end", type=parse_timecode, default=None, help="片段结束时间（秒或 MM:SS）")
    exp_srt.add_argument("--clip-label", default="", help="片段文件名标签")
    exp_srt.add_argument(
        "--keep-absolute",
        action="store_true",
        help="分章或片段导出时保留原片绝对时间轴（默认归零为片段相对时间，配单章切片视频）",
    )
    exp_srt.add_argument("--out-dir", default="", help="自定义字幕导出目录")
    exp_srt.set_defaults(func=cmds["cmd_export"])

    exp_vid = export_sub.add_parser("video", parents=[child], help="规划或压制带字幕成片")
    exp_vid.add_argument("--plan-only", action="store_true", help="仅规划导出参数与预估体积，不执行编码")
    exp_vid.add_argument("--mode", choices=["burn", "soft", "copy"], default="burn", help="字幕封装方式（默认 burn）")
    exp_vid.add_argument(
        "--track",
        choices=["source", "target", "both", "none"],
        default="source",
        help="字幕轨道：source / target / both / none（无字幕纯视频转码，默认 source）",
    )
    exp_vid.add_argument("--lang", default="", help="译文语种（track=target|both 必填，如 zh-Hans）")
    exp_vid.add_argument(
        "--preset",
        choices=[
            "compact",
            "standard",
            "high",
            "near_lossless",
            "archive",
            "small",
            "balanced",
            "ultra",
        ],
        default="standard",
        help="画质档位（默认 standard；兼容旧档位 small/balanced/ultra）",
    )
    exp_vid.add_argument(
        "--rate-control",
        choices=["quality", "bitrate"],
        default="quality",
        help="码控方式：quality（画质优先，默认）/ bitrate（码率优先）",
    )
    exp_vid.add_argument(
        "--quality",
        type=float,
        default=None,
        help="画质优先刻度 0–100（省略则使用服务端默认值）",
    )
    exp_vid.add_argument(
        "--bitrate-kbps",
        type=int,
        default=0,
        help="码率优先平均码率（kbps；0 为按档位自动）",
    )
    exp_vid.add_argument(
        "--encoder-engine",
        choices=["auto", "hardware", "software"],
        default="auto",
        help="编码引擎策略（默认 auto 智能推荐）",
    )
    exp_vid.add_argument(
        "--container",
        choices=["auto", "mp4", "mkv"],
        default="auto",
        help="封装容器（默认 auto）",
    )
    exp_vid.add_argument(
        "--audio-track",
        default="auto",
        help="音轨选择（auto / all / none / 流序号）",
    )
    exp_vid.add_argument(
        "--fps-mode",
        choices=["source", "cap_30", "cap_24", "30", "60"],
        default="source",
        help="帧率策略（默认 source）",
    )
    exp_vid.add_argument("--cfr", action="store_true", help="启用固定帧率（CFR）")
    exp_vid.add_argument("--output-name", default="", help="自定义输出文件名")
    exp_vid.add_argument("--split-by-chapter", action="store_true", help="按章拆分为独立文件")
    exp_vid.add_argument(
        "--resolution",
        choices=["source", "2160p", "1440p", "1080p", "720p", "480p"],
        default="1080p",
        help="输出分辨率（默认 1080p）",
    )
    exp_vid.add_argument(
        "--aspect",
        choices=["source", "9:16", "16:9", "3:4", "4:5", "1:1"],
        default="source",
        help="输出画幅（默认 source）",
    )
    exp_vid.add_argument(
        "--fit-mode",
        choices=["cover", "blur", "pad"],
        default="cover",
        help="画幅适配模式（默认 cover）",
    )
    exp_vid.add_argument("--codec", choices=["h264", "hevc"], default="h264", help="视频编码器（默认 h264）")
    exp_vid.add_argument(
        "--color-space",
        choices=["auto", "bt709", "keep"],
        default="auto",
        help="色彩空间映射（默认 auto）",
    )
    exp_vid.add_argument(
        "--performance",
        choices=["quiet", "balanced", "max"],
        default="balanced",
        help="CPU 控核性能档位（默认 balanced）",
    )
    exp_vid.add_argument(
        "--audio-codec",
        choices=["auto", "aac192", "aac128", "none"],
        default="auto",
        help="音频编码（默认 auto 直通；可选 aac192/aac128/none）",
    )
    exp_vid.add_argument(
        "--style-preset",
        default="",
        help="烧录字幕样式预设（见 `kikusub export styles`，如 fansub/anime-round/movie/clean）",
    )
    exp_vid.add_argument(
        "--style-json",
        default="",
        help="字幕样式微调 JSON 字符串或 @文件路径（覆盖 --style-preset 同名字段）",
    )
    exp_vid.add_argument("--chapter", default="", help="按章节名或 ID 导出片段成片")
    exp_vid.add_argument("--from", dest="start", type=parse_timecode, default=None, help="片段起始时间（秒或 MM:SS）")
    exp_vid.add_argument("--to", dest="end", type=parse_timecode, default=None, help="片段结束时间（秒或 MM:SS）")
    exp_vid.add_argument("--clip-label", default="", help="片段文件名标签")
    exp_vid.add_argument("--out-dir", default="", help="自定义成片导出目录")
    exp_vid.add_argument("--no-srt", action="store_true", help="不同时附带导出 SRT")
    exp_vid.add_argument("--no-chapters", action="store_true", help="不写入章节元数据")
    exp_vid.add_argument("--quiet", action="store_true", help="静默，不向 stderr 打印编码进度")
    exp_vid.add_argument("--timeout", type=float, default=job_timeout, help="等待秒数")
    exp_vid.set_defaults(func=cmds["cmd_export"])

    export_sub.add_parser("options", parents=[child], help="查看导出编码/分辨率选项").set_defaults(func=cmds["cmd_export"])
    export_sub.add_parser("styles", parents=[child], help="查看内置字幕样式预设与本机可用字体").set_defaults(func=cmds["cmd_export"])
    exp_pre = export_sub.add_parser("presets", parents=[child], help="管理导出预设")
    epsub = exp_pre.add_subparsers(dest="presets_action", required=True)
    epsub.add_parser("list", parents=[child], help="列出导出预设").set_defaults(func=cmds["cmd_export"])
    ep_s = epsub.add_parser("save", parents=[child], help="保存当前导出设置为预设")
    ep_s.add_argument("name", help="预设名称")
    ep_s.set_defaults(func=cmds["cmd_export"])
    ep_d = epsub.add_parser("delete", parents=[child], help="删除导出预设")
    ep_d.add_argument("preset_id", help="预设 ID")
    ep_d.set_defaults(func=cmds["cmd_export"])
    exp_est = export_sub.add_parser("estimate", parents=[child], help="预估导出成片体积")
    exp_est.add_argument("--mode", default="soft", help="导出模式")
    exp_est.add_argument(
        "--preset",
        choices=[
            "compact",
            "standard",
            "high",
            "near_lossless",
            "archive",
            "small",
            "balanced",
            "ultra",
        ],
        default="standard",
        help="画质档位（默认 standard）",
    )
    exp_est.add_argument("--resolution", default="1080p", help="分辨率")
    exp_est.add_argument("--codec", default="h264", help="编码器")
    exp_est.add_argument(
        "--rate-control",
        choices=["quality", "bitrate"],
        default="quality",
        help="码控方式（默认 quality）",
    )
    exp_est.add_argument("--quality", type=float, default=None, help="画质刻度 0–100")
    exp_est.add_argument("--bitrate-kbps", type=int, default=0, help="平均码率（kbps）")
    exp_est.add_argument(
        "--encoder-engine",
        choices=["auto", "hardware", "software"],
        default="auto",
        help="编码引擎策略（默认 auto）",
    )
    exp_est.set_defaults(func=cmds["cmd_export"])
    exp_ac = export_sub.add_parser("audio-clip", parents=[child], help="抽取指定区间 WAV 音频切片")
    exp_ac.add_argument("--from", dest="start", type=parse_timecode, required=True, help="起点时间码")
    exp_ac.add_argument("--to", dest="end", type=parse_timecode, required=True, help="终点时间码")
    exp_ac.add_argument("--pad", type=float, default=0.5, help="前后留白秒数（0-5）")
    exp_ac.add_argument("--plan-only", action="store_true", help="仅规划不写盘")
    exp_ac.add_argument("--out", default="", help="输出 WAV 文件路径")
    exp_ac.add_argument("--overwrite", action="store_true", help="允许覆盖同名文件")
    exp_ac.add_argument(
        "--channels",
        choices=["auto", "lr", "mono", "side"],
        default=None,
        help="声道模式（auto=自动判偏耳，mono=混单声道，lr=拆左右，side=消中央声道提取侧声道）",
    )
    exp_ac.add_argument("--split-lr", action="store_true", help="拆分为左右单声道（兼容旧参数，等价于 --channels lr）")
    exp_ac.add_argument("--normalize", action="store_true", help="应用弱人声动态归一化（dynaudnorm）")
    exp_ac.add_argument(
        "--vocals",
        action="store_true",
        help="先走 Demucs 分离局部纯人声再切片，遇强 BGM/歌曲压人声时使用（单次 ≤ 120s）",
    )
    exp_ac.add_argument(
        "--format",
        choices=["wav", "mp3"],
        default="wav",
        help="导出音频格式（默认 wav；Agent 听音可选 mp3）",
    )
    exp_ac.set_defaults(func=cmds["cmd_export"])

    # ---- ui（Agent 语义遥控与原生截屏）----
    ui_p = sub.add_parser("ui", help="语义遥控运行中的 KikuSub GUI 并截屏验收")
    ui_sub = ui_p.add_subparsers(dest="ui_action", required=True)

    ui_state = ui_sub.add_parser("state", help="读取当前 GUI 语义状态快照与可用动作")
    ui_state.add_argument("--json", action="store_true", help="输出 JSON")
    ui_state.add_argument("--timeout", type=float, default=15.0, help="超时秒数")
    ui_state.set_defaults(func=cmds["cmd_ui_state"])

    ui_goto = ui_sub.add_parser("goto", help="切换 GUI 到指定视图（可选 tab / cue）")
    ui_goto.add_argument("view", help="目标视图 ID（如 review / glossary / prompts / lexicon）")
    ui_goto.add_argument("--tab", default="", help="可选子标签（如 cue / qa / chapters）")
    ui_goto.add_argument("--cue", type=int, default=None, help="可选选中条号（0-based）")
    ui_goto.add_argument("--json", action="store_true", help="输出 JSON")
    ui_goto.add_argument("--timeout", type=float, default=15.0, help="超时秒数")
    ui_goto.set_defaults(func=cmds["cmd_ui_goto"])

    ui_act = ui_sub.add_parser("act", help="执行语义 UI 动作")
    ui_act.add_argument("action", help="动作名（如 review.toggle_glossary / sidebar.toggle）")
    ui_act.add_argument("--params", default="", help="JSON 对象参数（如 '{\"index\": 2}'）")
    ui_act.add_argument("--json", action="store_true", help="输出 JSON")
    ui_act.add_argument("--timeout", type=float, default=15.0, help="超时秒数")
    ui_act.set_defaults(func=cmds["cmd_ui_act"])

    ui_shot = ui_sub.add_parser("screenshot", help="抓取当前 GUI 原生渲染画面并保存为 PNG")
    ui_shot.add_argument("--out", default="", help="输出 PNG 路径（默认 /tmp/kikusub-ui-<ts>.png）")
    ui_shot.add_argument("--allow-sensitive", action="store_true", help="显式允许敏感模式截屏")
    ui_shot.add_argument("--json", action="store_true", help="输出 JSON")
    ui_shot.add_argument("--timeout", type=float, default=15.0, help="超时秒数")
    ui_shot.set_defaults(func=cmds["cmd_ui_screenshot"])

    ui_caps = ui_sub.add_parser("capabilities", help="列出全软件 UI 视图、动作与 CLI 能力清单")
    ui_caps.add_argument("--json", action="store_true", help="输出 JSON")
    ui_caps.set_defaults(func=cmds["cmd_ui_capabilities"])

    register_batch_parser(sub, child, cmds, job_timeout)
    register_collection_parser(sub, child, cmds)
    register_system_parser(sub, child, cmds)
    register_style_parser(sub, child, cmds)
    register_prompts_parser(sub, child, cmds)
    register_backup_parser(sub, child, cmds)
    register_script_parser(sub, child, cmds, job_timeout)
    register_cues_extra_parser(sub, child, cmds, parse_timecode)
    register_ai_cloud_parser(sub, child, cmds, job_timeout)

    anki_p = sub.add_parser("anki", parents=[child], help="AnkiConnect 状态检查与卡片推送")
    aksub = anki_p.add_subparsers(dest="anki_action", required=True)
    aksub.add_parser("status", parents=[child], help="检查 AnkiConnect 连接状态").set_defaults(func=cmds["cmd_anki"])
    ak_push = aksub.add_parser("push", parents=[child], help="推送词库卡片到 Anki")
    ak_push.add_argument("--deck", required=True, help="目标牌组名称")
    ak_push.add_argument("--ids", nargs="*", default=[], help="指定卡片 ID")
    ak_push.add_argument("--all", action="store_true", help="推送全部卡片")
    ak_push.add_argument("--model", default="Basic", help="笔记模板（默认 Basic）")
    ak_push.add_argument("--url", default="", help="AnkiConnect 地址")
    ak_push.add_argument("--allow-duplicate", action="store_true", help="允许重复卡片")
    ak_push.set_defaults(func=cmds["cmd_anki"])

    return parser


