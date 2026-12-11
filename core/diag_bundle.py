"""一键诊断包（`.zip`）：把"复现问题要用的东西"打成一个文件。

**为什么不是"把日志复制出来"**：用户能复制的只有屏幕上的几十行；真正的定位材料是
`kikusub.log` + 主进程 `main.log` + `agent_diag` 摘要 + 工程结构 + 环境，分散在四个
地方。少了任何一个，排错就要来回问两轮。

**三条硬约束**（改这个文件前必须读）：

1. **零字幕正文**：`project/` 只放白名单键（条数/修订号/模式/计数），**从完整状态里
   过滤是 fail-open，漏一个键就泄露**——所以这里是"只取白名单"，不是"过滤黑名单"。
2. **零密钥**：不读 `aikey` 文件；`settings` 走白名单；所有成员写进 zip 前都过一遍
   正则扫描（`sk-…` / `Bearer …` / `token=…`），命中即替换并计数。
3. **路径脱敏**：home → `~`，`/Users/<name>` → `/Users/<user>`；`sensitive` 模式下
   媒体文件名替换成 `<media:hash8>.<ext>`。

本模块只依赖标准库（`zipfile` / `hashlib` / `platform`），不 import fastapi，
数据由路由层传进来。体积上限 8MB，超了按优先级裁剪并在 `manifest` 里写明。
"""

from __future__ import annotations

import datetime
import hashlib
import json
import logging
import os
import platform
import re
import shutil
import sys
import zipfile
from pathlib import Path
from typing import Any, Iterable

log = logging.getLogger(__name__)

BUNDLE_PREFIX = "kikusub-diag-"
SCHEMA_VERSION = 1
MAX_BUNDLE_BYTES = 8 * 1024 * 1024
MAX_LOG_BYTES = 2 * 1024 * 1024
MAX_LOG_TOTAL_BYTES = 5 * 1024 * 1024
LOG_LINE_LIMIT = 2000
MAX_PROBLEM_LINES = 200
KEEP_BUNDLES = 5

# 值级兜底扫描：白名单之后仍有漏网时靠它拦住。
_SECRET_PATTERNS: tuple[tuple[re.Pattern[str], str], ...] = (
    (re.compile(r"sk-[A-Za-z0-9_\-]{10,}"), "sk-***"),
    (re.compile(r"(Bearer\s+)[A-Za-z0-9._~+/=\-]{8,}", re.IGNORECASE), r"\1***"),
    (re.compile(r"(?i)\b(token|api_key|apikey|secret|password)\b(\s*[:=]\s*)\S+"), r"\1\2***"),
)
_USER_PATH_RE = re.compile(r"(/Users/|/home/)([^/\s\"']+)")
_WIN_USER_RE = re.compile(r"([A-Za-z]:\\Users\\)([^\\\s\"']+)")


def _now_stamp() -> str:
    return datetime.datetime.now().strftime("%Y%m%d-%H%M%S")


def bundle_name() -> str:
    return f"{BUNDLE_PREFIX}{_now_stamp()}.zip"


def _sha256(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def redact_text(
    text: str, *, home: Path | None = None, mask: Iterable[str] = ()
) -> tuple[str, dict[str, int]]:
    """路径 + 密钥 + 指定词脱敏。返回 (脱敏后文本, 命中计数)。

    `mask` 是调用方给的**具体字符串**（`sensitive` 模式下的媒体 stem）：日志里必然带着
    片名，只把 `project/*.json` 打码没有意义，所以这一层要贯穿所有成员。
    """
    counts = {"paths": 0, "secrets": 0, "values": 0}
    for token in mask:
        if token and len(token) >= 2 and token in text:
            counts["values"] += text.count(token)
            text = text.replace(token, "<redacted>")

    if home is not None:
        home_text = str(home)
        if home_text and home_text in text:
            counts["paths"] += text.count(home_text)
            text = text.replace(home_text, "~")

    def _user_path(match: re.Match[str]) -> str:
        counts["paths"] += 1
        return f"{match.group(1)}<user>"

    text = _USER_PATH_RE.sub(_user_path, text)
    text = _WIN_USER_RE.sub(_user_path, text)

    for pattern, replacement in _SECRET_PATTERNS:
        text, n = pattern.subn(replacement, text)
        counts["secrets"] += n
    return text, counts


def _json_bytes(payload: Any, *, home: Path | None, mask: Iterable[str] = ()) -> tuple[bytes, dict[str, int]]:
    raw = json.dumps(payload, ensure_ascii=False, indent=2, sort_keys=False)
    text, counts = redact_text(raw, home=home, mask=mask)
    return (text + "\n").encode("utf-8"), counts


def _tail_bytes(path: Path, *, max_bytes: int, max_lines: int) -> tuple[bytes, bool]:
    """从**头部**截断，保留最近的日志。返回 (内容, 是否被截断)。"""
    if not path.is_file():
        return b"", False
    try:
        with path.open("rb") as fh:
            fh.seek(0, os.SEEK_END)
            size = fh.tell()
            if size > max_bytes:
                fh.seek(size - max_bytes)
                data = fh.read()
                truncated = True
            else:
                fh.seek(0)
                data = fh.read()
                truncated = False
    except OSError as exc:
        log.debug("读取日志失败 | %s | %s", path.name, exc)
        return b"", False
    text = data.decode("utf-8", "replace")
    lines = text.splitlines()
    if len(lines) > max_lines:
        lines = lines[-max_lines:]
        truncated = True
    return ("\n".join(lines) + ("\n" if lines else "")).encode("utf-8"), truncated


def system_info(output_dir: Path | str | None = None) -> dict:
    """本机环境。**不含用户名与主机名**。"""
    info: dict[str, Any] = {
        "os": platform.system(),
        "os_release": platform.release(),
        "arch": platform.machine(),
        "python": sys.version.split()[0],
        "frozen": bool(getattr(sys, "frozen", False)),
        "cpu_count": os.cpu_count(),
        "locale": os.environ.get("LANG", ""),
    }
    try:
        total = os.sysconf("SC_PAGE_SIZE") * os.sysconf("SC_PHYS_PAGES")
        info["memory_gb"] = round(total / 1_073_741_824, 1)
    except (ValueError, OSError, AttributeError):
        info["memory_gb"] = None
    if output_dir is not None:
        try:
            usage = shutil.disk_usage(str(output_dir))
            info["disk_free_gb"] = round(usage.free / 1_073_741_824, 1)
        except OSError:
            info["disk_free_gb"] = None
    return info


_README = """KikuSub 诊断包
==============

这是应用「设置 → 环境与诊断 → 导出诊断包」生成的一个 zip，用来把问题交给 AI 或开发者分析。
**里面没有字幕正文，也没有 API Key / Token**；本机用户名与 home 目录已脱敏。

建议阅读顺序：

1. manifest.json     —— 生成了什么、每个文件的 sha256、脱敏计数、是否被截断。
2. diag/summary.md   —— 最近一次运行的 Agent 速览（耗时拆解、反模式告警）。
3. logs/kikusub.log  —— 内核与渲染层日志（含 stage= 打点，按 stage 过滤最快）。
4. logs/main.log     —— 主进程日志（窗口、sidecar 生命周期、ffmpeg 定位）。
5. env/*.json        —— 系统/FFmpeg/引擎/路径。
6. project/*.json    —— 工程与会话的结构摘要（只有条数与计数）。

排查小抄：
  grep 'stage=' logs/kikusub.log          看每个阶段耗时
  grep 'ok=false' logs/kikusub.log        看失败阶段与 error_code
  grep ' ERROR ' logs/kikusub.log         看异常堆栈
"""


def build_bundle(
    output_dir: str | Path,
    *,
    logs_dir: str | Path | None = None,
    settings: dict | None = None,
    engines: list[dict] | None = None,
    runtime: dict | None = None,
    ffmpeg: dict | None = None,
    paths: dict | None = None,
    session_summary: dict | None = None,
    workspace_summary: dict | None = None,
    diag_digest: dict | None = None,
    diag_summary: str = "",
    diag_runs: list[dict] | None = None,
    problems: Iterable[str] | None = None,
    home: Path | None = None,
    sensitive: bool = False,
    mask: Iterable[str] = (),
    include_logs: bool = True,
) -> dict:
    """生成诊断包并返回统计。**永不因为某个成员读不到就失败**。"""
    out_root = Path(output_dir)
    logs = Path(logs_dir) if logs_dir else out_root / "logs"
    target_dir = out_root / "diagnostics"
    target_dir.mkdir(parents=True, exist_ok=True)
    home = home or Path.home()
    mask = tuple(token for token in mask if token)

    members: list[tuple[str, bytes]] = []
    redactions = {"paths": 0, "secrets": 0, "values": 0}
    truncated: list[str] = []

    def add_json(arcname: str, payload: Any) -> None:
        data, counts = _json_bytes(payload, home=home, mask=mask)
        for key, value in counts.items():
            redactions[key] = redactions.get(key, 0) + value
        members.append((arcname, data))

    def add_text(arcname: str, text: str) -> None:
        clean, counts = redact_text(text, home=home, mask=mask)
        for key, value in counts.items():
            redactions[key] = redactions.get(key, 0) + value
        members.append((arcname, clean.encode("utf-8")))

    # ---- env ----
    add_json("env/system.json", {**system_info(out_root), **(runtime or {})})
    add_json("env/ffmpeg.json", ffmpeg or {})
    add_json("env/engines.json", {"engines": engines or []})
    add_json("env/paths.json", paths or {})

    # ---- project（白名单已在调用方构造，这里只做兜底脱敏） ----
    add_json("project/session.json", session_summary or {})
    add_json("project/workspace.json", workspace_summary or {})

    # ---- settings（白名单） ----
    add_json("settings/settings.redacted.json", settings or {})

    # ---- diag ----
    if diag_digest:
        add_json("diag/digest.json", diag_digest)
    if diag_summary:
        add_text("diag/summary.md", diag_summary)
    add_json("diag/runs.json", {"runs": (diag_runs or [])[:10]})
    problem_lines = [line for line in (problems or []) if line][-MAX_PROBLEM_LINES:]
    add_text("diag/problems.txt", "\n".join(problem_lines))

    # ---- logs（按优先级最后加，超限先裁它们） ----
    # 注意：日志**必须**过 redact_text。片名、用户名、偶发打出来的 Key 都藏在日志里，
    # 之前这里直接把 _tail_bytes 的字节塞进 zip，等于脱敏只做了三成。
    log_members: list[tuple[str, bytes]] = []
    log_total = 0
    for name, cap in (
        ("kikusub.log", MAX_LOG_BYTES),
        ("kikusub.log.1", MAX_LOG_BYTES),
        ("main.log", MAX_LOG_BYTES),
    ):
        if not include_logs:
            truncated.append(f"logs/{name}:disabled")
            continue
        if log_total >= MAX_LOG_TOTAL_BYTES:
            truncated.append(f"logs/{name}")
            continue
        raw, cut = _tail_bytes(logs / name, max_bytes=cap, max_lines=LOG_LINE_LIMIT)
        if not raw:
            continue
        clean, counts = redact_text(raw.decode("utf-8", "replace"), home=home, mask=mask)
        for key, value in counts.items():
            redactions[key] = redactions.get(key, 0) + value
        data = clean.encode("utf-8")
        if cut:
            truncated.append(f"logs/{name}:head")
        log_members.append((f"logs/{name}", data))
        log_total += len(data)

    # ---- 体积控制：先丢 log.1，再缩 main.log / kikusub.log ----
    members.extend(log_members)
    total = sum(len(data) for _, data in members)
    while total > MAX_BUNDLE_BYTES:
        victim = next((i for i, (name, _) in enumerate(members) if name == "logs/kikusub.log.1"), None)
        if victim is None:
            victim = next(
                (i for i, (name, data) in enumerate(members) if name.startswith("logs/") and len(data) > 200_000),
                None,
            )
        if victim is None:
            break
        name, data = members[victim]
        if name.endswith(".log.1"):
            members.pop(victim)
            truncated.append(f"{name}:dropped")
            total -= len(data)
        else:
            kept = data[-200_000:]
            members[victim] = (name, kept)
            truncated.append(f"{name}:trimmed")
            total -= len(data) - len(kept)

    # ---- README + manifest（manifest 最后写，才能带 sha256） ----
    members.insert(0, ("README.txt", _README.encode("utf-8")))
    total = sum(len(data) for _, data in members)

    manifest = {
        "schema_version": SCHEMA_VERSION,
        "generated_at": datetime.datetime.now().isoformat(timespec="seconds"),
        "app": (runtime or {}).get("version", ""),
        "sensitive": bool(sensitive),
        "entries": [
            {"name": name, "bytes": len(data), "sha256": _sha256(data)} for name, data in members
        ],
        "total_bytes": total,
        "redactions": redactions,
        "truncated": truncated,
        "limits": {
            "max_bundle_bytes": MAX_BUNDLE_BYTES,
            "max_log_bytes": MAX_LOG_BYTES,
            "log_line_limit": LOG_LINE_LIMIT,
        },
    }
    members.append(("manifest.json", json.dumps(manifest, ensure_ascii=False, indent=2).encode("utf-8")))

    target = target_dir / bundle_name()
    tmp = target.with_suffix(".zip.part")
    try:
        with zipfile.ZipFile(tmp, "w", compression=zipfile.ZIP_DEFLATED, compresslevel=6) as zf:
            for name, data in members:
                zf.writestr(name, data)
        os.replace(tmp, target)
    finally:
        if tmp.exists():
            try:
                tmp.unlink()
            except OSError as exc:
                log.debug("清理诊断包临时文件失败 | %s", exc)

    try:
        os.chmod(target, 0o600)
    except OSError as exc:
        log.debug("诊断包权限设置失败 | %s", exc)

    prune_bundles(target_dir)
    result = {
        "path": str(target),
        "name": target.name,
        "bytes": target.stat().st_size,
        "entries": len(members),
        "redactions": redactions,
        "truncated": truncated,
    }
    log.info(
        "诊断包已生成 | %s | %.1fMB | entries=%s | 脱敏 paths=%s secrets=%s | 截断=%s",
        target.name,
        result["bytes"] / 1_048_576,
        result["entries"],
        redactions["paths"],
        redactions["secrets"],
        len(truncated),
    )
    return result


def list_bundles(directory: str | Path) -> list[dict]:
    root = Path(directory)
    if not root.is_dir():
        return []
    items: list[dict] = []
    for path in sorted(root.glob(f"{BUNDLE_PREFIX}*.zip"), key=lambda p: p.stat().st_mtime, reverse=True):
        try:
            stat = path.stat()
        except OSError:
            continue
        items.append({"name": path.name, "bytes": stat.st_size, "mtime": stat.st_mtime})
    return items


def prune_bundles(directory: str | Path, *, keep: int = KEEP_BUNDLES) -> int:
    """只保留最近 `keep` 份。诊断包可能几百 MB，不清理会把磁盘吃满。"""
    root = Path(directory)
    items = list_bundles(root)
    removed = 0
    for item in items[keep:]:
        try:
            (root / item["name"]).unlink()
            removed += 1
        except OSError as exc:
            log.debug("删除旧诊断包失败 | %s | %s", item["name"], exc)
    return removed


def is_bundle_name(name: str) -> bool:
    """防路径穿越：只接受本模块生成的命名。"""
    return bool(re.fullmatch(rf"{BUNDLE_PREFIX}\d{{8}}-\d{{6}}\.zip", name))
