"""`kikusub ui` — Agent UI 语义遥控与原生截屏子命令（纯 stdlib）。"""

from __future__ import annotations

import base64
import json
import os
import time
from pathlib import Path
from typing import Any

try:
    from tools.kikusub import cli_common as _c
except ImportError:  # pragma: no cover
    import cli_common as _c  # type: ignore[no-redef]


def _run_ui_command(
    client: _c.Client,
    action: str,
    params: dict[str, Any] | None = None,
    *,
    timeout_s: float = 15.0,
) -> dict[str, Any]:
    res = client.post(
        "/api/ui/command",
        {"action": action, "params": params or {}, "timeout_s": float(timeout_s)},
        timeout=max(float(timeout_s) + 5.0, _c.DEFAULT_TIMEOUT),
    )
    if not res.get("ok", True):
        raise _c.CliError(str(res.get("error") or f"UI 指令失败：{action}"))
    data = res.get("data")
    return data if isinstance(data, dict) else {}


def _print_state_summary(state: dict[str, Any]) -> None:
    view = state.get("view") or "?"
    cue_count = state.get("cueCount", 0)
    selected = state.get("selectedCueIndex", 0)
    media = state.get("mediaPath") or "（未绑定媒体）"
    actions = state.get("availableActions") or []
    print(f"视图: {view} | 媒体: {media} | 字幕: {cue_count} 条 (当前 #{selected + 1})")
    print(
        f"状态: inspectorOpen={bool(state.get('inspectorOpen'))} "
        f"glossaryOpen={bool(state.get('glossaryOpen'))} "
        f"sidebarCollapsed={bool(state.get('sidebarCollapsed'))} "
        f"modal={state.get('activeModal') or 'none'}"
    )
    if actions:
        print(f"可用动作: {', '.join(str(a) for a in actions)}")


def cmd_ui_state(client: _c.Client, args) -> dict[str, Any]:
    timeout_s = float(getattr(args, "timeout", 15.0) or 15.0)
    data = _run_ui_command(client, "ui.state", {}, timeout_s=timeout_s)
    if getattr(args, "json", False):
        _c._json_out(data)
    else:
        _print_state_summary(data)
    return data


def cmd_ui_goto(client: _c.Client, args) -> dict[str, Any]:
    timeout_s = float(getattr(args, "timeout", 15.0) or 15.0)
    params: dict[str, Any] = {"view": args.view}
    if getattr(args, "tab", ""):
        params["tab"] = args.tab
    if getattr(args, "cue", None) is not None:
        params["cue_index"] = int(args.cue)
    data = _run_ui_command(client, "ui.goto", params, timeout_s=timeout_s)
    if getattr(args, "json", False):
        _c._json_out(data)
    else:
        _print_state_summary(data)
    return data


def cmd_ui_act(client: _c.Client, args) -> dict[str, Any]:
    timeout_s = float(getattr(args, "timeout", 15.0) or 15.0)
    raw_params = str(getattr(args, "params", "") or "").strip()
    parsed_args: dict[str, Any] = {}
    if raw_params:
        try:
            loaded = json.loads(raw_params)
        except ValueError as exc:
            raise _c.CliError(f"--params 不是合法 JSON：{exc}", code=_c.EXIT_USAGE) from exc
        if not isinstance(loaded, dict):
            raise _c.CliError("--params 必须是 JSON 对象", code=_c.EXIT_USAGE)
        parsed_args = loaded
    data = _run_ui_command(
        client,
        "ui.act",
        {"name": args.action, "args": parsed_args},
        timeout_s=timeout_s,
    )
    if getattr(args, "json", False):
        _c._json_out(data)
    else:
        _print_state_summary(data)
    return data


def cmd_ui_screenshot(client: _c.Client, args) -> dict[str, Any]:
    timeout_s = float(getattr(args, "timeout", 15.0) or 15.0)
    allow_sensitive = bool(getattr(args, "allow_sensitive", False))
    data = _run_ui_command(
        client,
        "ui.screenshot",
        {"allow_sensitive": allow_sensitive},
        timeout_s=timeout_s,
    )
    b64 = str(data.get("pngBase64") or "")
    if not b64:
        raise _c.CliError("截屏返回为空（缺少 pngBase64）")
    raw_png = base64.b64decode(b64)

    out_arg = str(getattr(args, "out", "") or "").strip()
    if out_arg:
        out_path = Path(out_arg).expanduser()
    else:
        tmp_dir = Path(os.environ.get("TMPDIR") or "/tmp")
        out_path = tmp_dir / f"kikusub-ui-{int(time.time())}.png"
    out_path.parent.mkdir(parents=True, exist_ok=True)
    out_path.write_bytes(raw_png)

    size = data.get("size") or {}
    payload = {
        "path": str(out_path),
        "bytes": len(raw_png),
        "size": size,
    }
    if getattr(args, "json", False):
        _c._json_out(payload)
    else:
        w = size.get("width", "?") if isinstance(size, dict) else "?"
        h = size.get("height", "?") if isinstance(size, dict) else "?"
        print(f"已保存截屏: {out_path} ({w}x{h}, {len(raw_png)} bytes)")
    return payload


def cmd_ui_capabilities(client: _c.Client, args) -> dict[str, Any]:
    data = client.get("/api/ui/capabilities")
    if getattr(args, "json", False):
        _c._json_out(data)
    else:
        views = [v.get("id", "") for v in data.get("views") or []]
        actions = data.get("ui_actions") or []
        domains = data.get("cli_domains") or []
        print(f"视图 ({len(views)}): {', '.join(views)}")
        print(f"UI 动作 ({len(actions)}): {', '.join(actions)}")
        print("CLI 数据域:")
        for d in domains:
            print(f"  - {d.get('group')}: {d.get('summary')}")
    return data
