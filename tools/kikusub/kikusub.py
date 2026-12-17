#!/usr/bin/env python3
"""`kikusub` — 连接正在运行的 KikuSub，覆盖全生命周期的纯 stdlib CLI 客户端。

它是**纯 stdlib 客户端**（urllib + json + pathlib），不 import `core/`、不加载
模型、不直接改写字幕文件。端口与 token 来自 sidecar 写的 `runtime.json`（0600）。

三条核心契约：

1. **附着同步 + 检查点兜底**：所有写入命令带 `X-Kikusub-Actor: cli` 头，通过
   KikuSub Sidecar 落进统一 50 步历史栈并实时同步运行中的 GUI；批量应用自动
   前置检查点，支持 `kikusub undo` / `⌘Z` 一步撤回。
2. **敏感内容物理零泄露隔离**：`sensitive` 模式下所有只读/转写/词表/导出命令
   严禁将敏感台词正文或帧图片路径输出到 stdout，视觉与文本批处理留在
   `127.0.0.1` 交由本机 LM Studio 或 `relay` 中转包完成。
3. **不给 Agent 猜路径**：找不到运行中的 App 时直接报清楚，不扫描磁盘、不新建会话。
"""

from __future__ import annotations

import argparse
import sys

try:
    from tools.kikusub import cli_common as _cli_common
    from tools.kikusub import cmd_ai as _cmd_ai_mod
    from tools.kikusub import cmd_cues as _cmd_cues_mod
    from tools.kikusub import cmd_diag as _cmd_diag_mod
    from tools.kikusub import cmd_export as _cmd_export_mod
    from tools.kikusub import cmd_parser as _cmd_parser_mod
    from tools.kikusub import cmd_rescue as _cmd_rescue_mod
    from tools.kikusub import cmd_ui as _cmd_ui_mod
except ImportError:  # pragma: no cover - 直接运行脚本或 PyInstaller 冻结态回退同级导入
    import cli_common as _cli_common  # type: ignore[no-redef]
    import cmd_ai as _cmd_ai_mod  # type: ignore[no-redef]
    import cmd_cues as _cmd_cues_mod  # type: ignore[no-redef]
    import cmd_diag as _cmd_diag_mod  # type: ignore[no-redef]
    import cmd_export as _cmd_export_mod  # type: ignore[no-redef]
    import cmd_parser as _cmd_parser_mod  # type: ignore[no-redef]
    import cmd_rescue as _cmd_rescue_mod  # type: ignore[no-redef]
    import cmd_ui as _cmd_ui_mod  # type: ignore[no-redef]

# 保持对测试及外部调用方原有的模块符号兼容（再导出 cli_common 公共符号）。
DEFAULT_TIMEOUT = _cli_common.DEFAULT_TIMEOUT
JOB_TIMEOUT = _cli_common.JOB_TIMEOUT
EXIT_USAGE = _cli_common.EXIT_USAGE
EXIT_NOT_RUNNING = _cli_common.EXIT_NOT_RUNNING
EXIT_JOB_FAILED = _cli_common.EXIT_JOB_FAILED
CliError = _cli_common.CliError
Client = _cli_common.Client
auto_checkpoint = _cli_common.auto_checkpoint
connect = _cli_common.connect
parse_timecode = _cli_common.parse_timecode
read_runtime = _cli_common.read_runtime
runtime_candidates = _cli_common.runtime_candidates
table = _cli_common.table
_parse_indices_spec = _cli_common._parse_indices_spec
_parse_param_overrides = _cli_common._parse_param_overrides

_CMD_MODULES = (_cmd_cues_mod, _cmd_ai_mod, _cmd_export_mod, _cmd_diag_mod, _cmd_ui_mod)


def cmd_listen(client: Client, args) -> dict:
    return _cmd_rescue_mod.run_listen(
        client,
        args,
        cli_error=CliError,
        default_engine=_cli_common._default_engine,
        poll_job=_cli_common._poll_job,
        redact_text_meta=_cli_common._redact_text_meta,
        tc=_cli_common._tc,
        json_out=_cli_common._json_out,
    )


def cmd_rescue(client: Client, args) -> dict:
    return _cmd_rescue_mod.run_rescue(
        client,
        args,
        cli_error=CliError,
        current_engine_key=_cli_common._current_engine_key,
        poll_job=_cli_common._poll_job,
        redact_text_meta=_cli_common._redact_text_meta,
        tc=_cli_common._tc,
        range_with_tc=_cli_common._range_with_tc,
        json_out=_cli_common._json_out,
    )


def _collect_commands() -> dict[str, object]:
    cmds: dict[str, object] = {
        "cmd_listen": cmd_listen,
        "cmd_rescue": cmd_rescue,
    }
    for mod in _CMD_MODULES:
        for name in dir(mod):
            if name.startswith("cmd_") and callable(getattr(mod, name)):
                fn = getattr(mod, name)
                cmds[name] = fn
                globals().setdefault(name, fn)
    return cmds


_COMMANDS = _collect_commands()


def build_parser() -> argparse.ArgumentParser:
    return _cmd_parser_mod.build_parser(
        _COMMANDS,
        parse_timecode,
        JOB_TIMEOUT,
        _cmd_rescue_mod.register_rescue_parser,
    )


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    try:
        client = connect(args.runtime)
        cmd_name = str(getattr(args, "command", "") or "")
        for sub_attr in (
            "job_action", "scope_action", "local_llm_action", "handoff_action",
            "relay_action", "chapters_action", "glossary_action", "export_action", "ui_action",
        ):
            sub_val = getattr(args, sub_attr, None)
            if sub_val:
                cmd_name = f"{cmd_name}.{sub_val}" if cmd_name else str(sub_val)
                break
        client.command = cmd_name
        args.func(client, args)
        return 0
    except CliError as exc:
        prefix = f"[{exc.error_code}] " if exc.error_code else ""
        print(f"kikusub: {prefix}{exc}", file=sys.stderr)
        return exc.code
    except KeyboardInterrupt:
        print("kikusub: 已中断", file=sys.stderr)
        return 130


if __name__ == "__main__":
    sys.exit(main())
