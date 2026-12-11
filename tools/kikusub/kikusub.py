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
import base64
import json
import os
import re
import shutil
import sys
import tempfile
import time
import unicodedata
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path

DEFAULT_TIMEOUT = 30.0
JOB_TIMEOUT = 1800.0

EXIT_USAGE = 2
EXIT_NOT_RUNNING = 3
EXIT_JOB_FAILED = 4


class CliError(Exception):
    def __init__(
        self,
        message: str,
        code: int = EXIT_USAGE,
        *,
        status: int | None = None,
        error_code: str = "",
    ) -> None:
        super().__init__(message)
        # `code` 是进程退出码；`error_code` 是服务端给的稳定错误码（JOB_BUSY 等）。
        self.code = code
        self.status = status
        self.error_code = error_code


# --------------------------------------------------------------------------- 运行期发现


def runtime_candidates(explicit: str | None = None) -> list[Path]:
    """按「显式 → 环境变量 → 打包态 → 源码仓库 → 当前目录」找 runtime.json。"""
    candidates: list[Path] = []
    if explicit:
        candidates.append(Path(explicit).expanduser())
    env = (os.environ.get("KIKUSUB_RUNTIME") or "").strip()
    if env:
        candidates.append(Path(env).expanduser())
    home = Path.home()
    # 打包态：主进程（desktop/main/main.cjs，非开发模式）把 KIKUSUB_OUTPUT_DIR 设成
    # `~/Library/Application Support/KikuSub/outputs`，sidecar 就把 runtime.json 写在这里。
    # 这个候选必须排在第一个，终端直接敲 `kikusub` 才不需要 --runtime。
    # 改动路径时同步 `desktop/main/main.cjs` 的 dataDir()/baseDir() 与
    # tests/test_kikusub_cli.py::test_default_runtime_path_matches_packaged_app。
    candidates.append(home / "Library" / "Application Support" / "KikuSub" / "outputs" / "runtime.json")
    candidates.append(home / "Library" / "Application Support" / "KikuSub" / "runtime.json")
    # 源码仓库里跑：tools/kikusub/kikusub.py → 仓库根 / outputs
    here = Path(__file__).resolve()
    for parent in list(here.parents)[:5]:
        candidates.append(parent / "outputs" / "runtime.json")
    candidates.append(Path.cwd() / "outputs" / "runtime.json")
    seen: set[Path] = set()
    unique: list[Path] = []
    for path in candidates:
        try:
            key = path.resolve()
        except OSError:
            key = path
        if key in seen:
            continue
        seen.add(key)
        unique.append(path)
    return unique


def read_runtime(path: Path) -> dict | None:
    try:
        data = json.loads(path.read_text("utf-8"))
    except (OSError, ValueError):
        return None
    return data if isinstance(data, dict) else None


def _pid_alive(pid: int) -> bool:
    if pid <= 0:
        return False
    try:
        os.kill(pid, 0)
    except OSError:
        return False
    return True


class Client:
    def __init__(self, runtime: dict, *, actor: str | None = None) -> None:
        self.port = int(runtime.get("port") or 0)
        self.token = str(runtime.get("token") or "")
        self.session_id = str(runtime.get("session_id") or "")
        self.pid = int(runtime.get("pid") or 0)
        self.version = str(runtime.get("api_version") or "")
        self.actor = str(actor or os.environ.get("KIKUSUB_ACTOR") or "cli").strip() or "cli"
        self.command = ""
        self.base = f"http://127.0.0.1:{self.port}"
        self._sensitive_cache: bool | None = None

    def request(
        self,
        method: str,
        path: str,
        *,
        body: dict | None = None,
        timeout: float = DEFAULT_TIMEOUT,
        raw: bool = False,
        actor_label: str = "",
    ):
        data = None if body is None else json.dumps(body, ensure_ascii=False).encode("utf-8")
        request = urllib.request.Request(self.base + path, data=data, method=method)
        request.add_header("Authorization", f"Bearer {self.token}")
        if self.session_id:
            request.add_header("X-Kikusub-Session", self.session_id)
        if self.actor:
            request.add_header("X-Kikusub-Actor", self.actor)
        if self.command:
            request.add_header("X-Kikusub-Command", self.command[:64])
        if actor_label:
            # HTTP 头只能装 latin-1：中文标签先百分号编码，服务端用 unquote 还原
            # （server/deps.py:actor_label）。否则 urllib 会直接抛 UnicodeEncodeError。
            request.add_header(
                "X-Kikusub-Actor-Label",
                urllib.parse.quote(str(actor_label).strip()[:120], safe=""),
            )
        if data is not None:
            request.add_header("Content-Type", "application/json")
        try:
            with urllib.request.urlopen(request, timeout=timeout) as response:
                payload = response.read()
                if raw:
                    return payload
                return json.loads(payload.decode("utf-8"))
        except urllib.error.HTTPError as exc:
            payload = exc.read()
            detail = ""
            errors: list[str] = []
            error_code = ""
            try:
                parsed = json.loads(payload.decode("utf-8"))
                detail = str(parsed.get("detail") or "")
                error_code = str(parsed.get("code") or "")
                errors = [str(item) for item in (parsed.get("errors") or [])]
            except (ValueError, UnicodeDecodeError):
                detail = payload.decode("utf-8", "replace")[:400]
            message = detail or f"HTTP {exc.code}"
            if errors:
                message += "\n  - " + "\n  - ".join(errors)
            raise CliError(
                message, EXIT_USAGE, status=exc.code, error_code=error_code
            ) from exc
        except urllib.error.URLError as exc:
            raise CliError(f"连接 KikuSub 失败：{exc.reason}（App 可能刚退出）", EXIT_NOT_RUNNING) from exc

    def get(self, path: str, **kwargs):
        return self.request("GET", path, **kwargs)

    def get_raw(self, path: str, *, timeout: float = DEFAULT_TIMEOUT) -> tuple[bytes, dict[str, str]]:
        """返回 `(body_bytes, lowercased_headers)`，供抽帧等需要读响应头的只读接口使用。"""
        request = urllib.request.Request(self.base + path, method="GET")
        request.add_header("Authorization", f"Bearer {self.token}")
        if self.session_id:
            request.add_header("X-Kikusub-Session", self.session_id)
        if self.actor:
            request.add_header("X-Kikusub-Actor", self.actor)
        try:
            with urllib.request.urlopen(request, timeout=timeout) as response:
                headers = {k.lower(): v for k, v in response.headers.items()}
                return response.read(), headers
        except urllib.error.HTTPError as exc:
            payload = exc.read()
            detail = ""
            try:
                parsed = json.loads(payload.decode("utf-8"))
                detail = str(parsed.get("detail") or "")
            except (ValueError, UnicodeDecodeError):
                detail = payload.decode("utf-8", "replace")[:400]
            raise CliError(detail or f"HTTP {exc.code}", EXIT_USAGE, status=exc.code) from exc
        except urllib.error.URLError as exc:
            raise CliError(f"连接 KikuSub 失败：{exc.reason}（App 可能刚退出）", EXIT_NOT_RUNNING) from exc

    def is_sensitive(self) -> bool:
        """查询当前会话是否处于 sensitive 零泄露模式（同次 CLI 执行缓存一次）。"""
        if self._sensitive_cache is not None:
            return self._sensitive_cache
        try:
            data = self.get("/api/session/mode", timeout=5)
            self._sensitive_cache = bool(data.get("sensitive")) or data.get("mode") == "sensitive"
        except CliError as exc:
            if exc.status == 404:
                self._sensitive_cache = False
            else:
                raise
        return self._sensitive_cache

    def post(self, path: str, body: dict | None = None, **kwargs):
        return self.request("POST", path, body=body, **kwargs)

    def put(self, path: str, body: dict | None = None, **kwargs):
        return self.request("PUT", path, body=body, **kwargs)

    def patch(self, path: str, body: dict | None = None, **kwargs):
        return self.request("PATCH", path, body=body, **kwargs)

    def delete(self, path: str, **kwargs):
        return self.request("DELETE", path, **kwargs)


def auto_checkpoint(client: Client, label: str, *, enabled: bool = True) -> dict | None:
    """写操作前置统一检查点：供后续直改/批量应用命令复用，确保 ⌘Z / undo 一键回退。"""
    if not enabled:
        return None
    clean = str(label or "").strip()[:120] or "CLI 自动检查点"
    return client.post("/api/history/checkpoint", {"label": clean, "record": True})


def connect(explicit: str | None) -> Client:
    tried: list[str] = []
    for path in runtime_candidates(explicit):
        if not path.exists():
            continue
        data = read_runtime(path)
        if not data:
            tried.append(f"{path}（内容不合法）")
            continue
        pid = int(data.get("pid") or 0)
        if not _pid_alive(pid):
            tried.append(f"{path}（pid {pid} 已退出，是旧文件）")
            continue
        client = Client(data)
        try:
            client.get("/api/health", timeout=3)
        except CliError as exc:
            tried.append(f"{path}（{exc}）")
            continue
        if not client.session_id:
            raise CliError(
                "KikuSub 正在运行，但界面还没建立会话。先把 KikuSub 窗口打开（或切到主界面）再试。",
                EXIT_NOT_RUNNING,
            )
        return client
    detail = "\n  ".join(tried) if tried else "没有找到 runtime.json"
    raise CliError(
        "没有找到正在运行的 KikuSub。先打开应用，再运行 `kikusub`。\n  已检查：\n  " + detail,
        EXIT_NOT_RUNNING,
    )


# --------------------------------------------------------------------------- 输出


def _width(text: str) -> int:
    return sum(2 if unicodedata.east_asian_width(ch) in "WF" else 1 for ch in text)


def _pad(text: str, width: int) -> str:
    return text + " " * max(0, width - _width(text))


def table(headers: list[str], rows: list[list[str]], *, max_widths: list[int] | None = None) -> str:
    widths = [_width(item) for item in headers]
    for row in rows:
        for index, cell in enumerate(row):
            width = _width(str(cell))
            if max_widths and index < len(max_widths):
                width = min(width, max_widths[index])
            widths[index] = max(widths[index], width)
    lines = ["  ".join(_pad(header, widths[i]) for i, header in enumerate(headers)).rstrip()]
    lines.append("  ".join("-" * width for width in widths))
    for row in rows:
        cells = []
        for index, cell in enumerate(row):
            text = str(cell)
            limit = max_widths[index] if max_widths and index < len(max_widths) else 0
            if limit and _width(text) > limit:
                text = _truncate(text, limit)
            cells.append(_pad(text, widths[index]))
        lines.append("  ".join(cells).rstrip())
    return "\n".join(lines)


def _truncate(text: str, limit: int) -> str:
    out = ""
    for char in text:
        if _width(out + char) > limit - 1:
            return out + "…"
        out += char
    return text


def _tc(seconds: float) -> str:
    total = max(0.0, float(seconds or 0.0))
    hours, rest = divmod(int(total), 3600)
    minutes, secs = divmod(rest, 60)
    if hours:
        return f"{hours:02d}:{minutes:02d}:{secs:02d}"
    return f"{minutes:02d}:{secs:02d}"


def _fmt_dur(seconds: float | None) -> str:
    if seconds is None:
        return ""
    try:
        s = int(round(max(0.0, float(seconds))))
    except (TypeError, ValueError):
        return ""
    if s < 60:
        return f"{s}s"
    m, rem = divmod(s, 60)
    if m < 60:
        return f"{m}m{rem:02d}s" if rem else f"{m}m"
    h, rm = divmod(m, 60)
    return f"{h}h{rm:02d}m"


def _range_with_tc(start: float | None, end: float | None) -> dict:
    start_tc = _tc(start) if start is not None else None
    end_tc = _tc(end) if end is not None else None
    if start_tc and end_tc:
        range_tc = f"{start_tc}–{end_tc}"
    elif start_tc:
        range_tc = f"{start_tc}–"
    elif end_tc:
        range_tc = f"00:00–{end_tc}"
    else:
        range_tc = ""
    return {
        "start": round(float(start), 3) if start is not None else None,
        "end": round(float(end), 3) if end is not None else None,
        "start_tc": start_tc,
        "end_tc": end_tc,
        "range_tc": range_tc,
    }


def parse_timecode(raw: str) -> float:
    """解析秒数或 MM:SS(.mmm) / HH:MM:SS(.mmm)（兼容 SRT 逗号毫秒）。"""
    text = str(raw or "").strip().rstrip("sS").replace(",", ".")
    if not text:
        raise argparse.ArgumentTypeError("时间不能为空")
    if ":" not in text:
        try:
            val = float(text)
        except ValueError as exc:
            raise argparse.ArgumentTypeError(f"无法解析时间：{raw!r}") from exc
        if val < 0:
            raise argparse.ArgumentTypeError(f"时间不能为负：{raw!r}")
        return val
    parts = text.split(":")
    if len(parts) not in (2, 3):
        raise argparse.ArgumentTypeError(f"无效时间码格式：{raw!r}（应为 MM:SS 或 HH:MM:SS）")
    try:
        if len(parts) == 2:
            hours = 0
            minutes = int(parts[0])
            secs = float(parts[1])
        else:
            hours = int(parts[0])
            minutes = int(parts[1])
            secs = float(parts[2])
    except ValueError as exc:
        raise argparse.ArgumentTypeError(f"无法解析时间码：{raw!r}") from exc
    if hours < 0 or minutes < 0 or secs < 0 or secs >= 60 or (len(parts) == 3 and minutes >= 60):
        raise argparse.ArgumentTypeError(f"时间码数值越界：{raw!r}")
    return round(hours * 3600 + minutes * 60 + secs, 3)


def _db(value) -> str:
    return "—" if value is None else f"{float(value):.1f}"


def _json_out(payload: dict) -> None:
    print(json.dumps(payload, ensure_ascii=False, indent=2))


# --------------------------------------------------------------------------- 命令


def cmd_project(client: Client, args) -> dict:
    config = client.get("/api/config")
    session = client.get("/api/session")
    cues = client.get("/api/cues")
    proposals = client.get("/api/proposals/status")
    media = session.get("media") or {}
    source = session.get("review_source") or {}
    payload = {
        "app": {
            "version": config.get("version"),
            "url": client.base,
            "pid": client.pid,
        },
        "media": {
            "path": media.get("path"),
            "name": media.get("name") or (Path(media.get("path") or "").name),
            "duration": media.get("duration"),
            "id": media.get("id") or session.get("media_id"),
        },
        "cues": {
            "count": cues.get("count", 0),
            "digest": cues.get("digest"),
            "source": source,
        },
        "mode": session.get("mode") or "standard",
        "sensitive": bool(session.get("sensitive")),
        "workspace_revision": session.get("workspace_revision", 0),
        "active_scope": session.get("active_scope"),
        "proposals": proposals.get("items") or [],
        "output_dir": config.get("output_dir"),
        "export_dir": config.get("export_dir"),
    }
    if args.json:
        _json_out(payload)
        return payload
    print(f"KikuSub {config.get('version') or '?'}  ·  {client.base}  ·  pid {client.pid}")
    if media:
        print(
            f"媒体    {media.get('path') or '—'}\n"
            f"        {_tc(float(media.get('duration') or 0))}  ·  id {media.get('id') or '—'}"
        )
    else:
        print("媒体    —（还没打开影片）")
    print(
        f"字幕    {cues.get('count', 0)} 条  ·  来源 {source.get('engine') or '—'}"
        f"  ·  {source.get('name') or '—'}"
    )
    print(f"指纹    {cues.get('digest') or '—'}")
    print(f"模式    {payload['mode']}" + ("（敏感零泄露隔离）" if payload["sensitive"] else ""))
    scope_info = payload.get("active_scope")
    if isinstance(scope_info, dict):
        cue_span = (
            f" · #{scope_info['cue_from']}–#{scope_info['cue_to']} ({scope_info.get('cue_count', 0)} 条)"
            if scope_info.get("cue_from") is not None
            else ""
        )
        print(f"作用域  {scope_info.get('label') or '已锁定'} ({scope_info.get('range_tc') or ''}){cue_span}")
    items = payload["proposals"]
    if items:
        print("提案    " + "、".join(f"{item['kind']}{('/' + item['lang']) if item.get('lang') else ''}" for item in items))
    else:
        print("提案    —")
    print(f"导出    {config.get('export_dir') or '—'}")
    return payload


def _decode_srt(path: str, lang: str) -> str:
    data = Path(path).expanduser().read_bytes()
    for encoding in ("utf-8-sig", "utf-8", "utf-16"):
        try:
            return data.decode(encoding)
        except UnicodeDecodeError:
            continue
    raise CliError(f"读不出这个文件的文本（尝试过 UTF-8/UTF-16）：{path}")


def _cue_metrics(client: Client, start: int, end: int, enabled: bool) -> dict:
    if not enabled or end < start:
        return {"items": {}, "vocals_cached": None}
    payload = client.get(f"/api/evidence/cues?start={start}&end={end}", timeout=120)
    return {
        "items": {int(item["i"]): item for item in payload.get("items") or []},
        "vocals_cached": payload.get("vocals_cached"),
    }


def _alt_rows(client: Client) -> dict[int, dict]:
    try:
        payload = client.get("/api/alt-review?diff=1")
    except CliError:
        return {}
    rows = payload.get("rows") or []
    mapping: dict[int, dict] = {}
    for row in rows:
        for index in row.get("a_indices") or []:
            mapping[int(index) + 1] = row
    return mapping


_QA_SAFE_KEYS = (
    "id",
    "index",
    "kind",
    "group",
    "start",
    "end",
    "dur",
    "gap_start",
    "gap_end",
    "gap_dur",
    "status",
    "resolution",
    "rule",
    "reason",
    "score",
    "vad_mean",
    "vad_max",
    "raw_dbfs",
    "vocals_dbfs",
    "ratio",
)


def _redact_qa_item(item: dict) -> dict:
    raw_text = str(item.get("text") or "")
    b_text = str(item.get("b_text") or "")
    orig_text = str(item.get("orig_text") or "")
    safe = {k: item[k] for k in _QA_SAFE_KEYS if k in item}
    safe["char_count"] = len(raw_text)
    if "b_text" in item:
        safe["b_char_count"] = len(b_text)
    if isinstance(safe.get("reason"), str) and safe["reason"]:
        reason = safe["reason"]
        for secret in (raw_text, b_text, orig_text):
            if len(secret) >= 2 and secret in reason:
                reason = reason.replace(secret, "[已脱敏]")
        safe["reason"] = reason
    return safe


def _resolve_cli_scope_cues(
    client: Client,
    cues: list[dict],
    *,
    chapter: str = "",
    from_time: float | None = None,
    to_time: float | None = None,
    from_index: int | None = None,
    to_index: int | None = None,
    all_scopes: bool = False,
) -> tuple[int, int, dict | None]:
    """将 CLI 的 --chapter / --from-time / --from / active_scope 统一解析为 (start_idx, end_idx, scope_meta)。"""
    total = len(cues)
    if total == 0:
        return 1, 0, None
    if all_scopes:
        return 1, total, None

    scope_meta: dict | None = None
    if chapter:
        s0, s1, mark = _resolve_cli_chapter_window(client, chapter)
        hits = [
            pos
            for pos, cue in enumerate(cues, start=1)
            if float(cue.get("end") or 0.0) > s0 and float(cue.get("start") or 0.0) < s1
        ]
        if not hits:
            raise CliError(f"章节「{mark.get('title') or chapter}」内暂无字幕")
        scope_meta = {
            "kind": "chapter",
            "chapter_id": str(mark.get("id") or ""),
            "label": str(mark.get("title") or mark.get("id") or ""),
            "start": round(s0, 3),
            "end": round(s1, 3),
            "start_tc": _tc(s0),
            "end_tc": _tc(s1),
            "range_tc": f"{_tc(s0)}–{_tc(s1)}",
            "cue_from": hits[0],
            "cue_to": hits[-1],
            "cue_count": len(hits),
        }
        return hits[0], hits[-1], scope_meta

    if from_time is not None or to_time is not None:
        s0 = max(0.0, float(from_time or 0.0))
        s1 = float(to_time) if to_time is not None else float("inf")
        if s1 <= s0:
            raise CliError(f"时间范围不合法：{s0:.2f}s – {s1:.2f}s")
        hits = [
            pos
            for pos, cue in enumerate(cues, start=1)
            if float(cue.get("end") or 0.0) > s0 and float(cue.get("start") or 0.0) < s1
        ]
        if not hits:
            raise CliError(f"时间范围 {_tc(s0)}–{_tc(s1) if to_time is not None else '片尾'} 内暂无字幕")
        scope_meta = {
            "kind": "range",
            "label": f"{_tc(s0)}–{_tc(s1) if to_time is not None else '片尾'}",
            "start": round(s0, 3),
            "end": round(s1, 3) if to_time is not None else None,
            "cue_from": hits[0],
            "cue_to": hits[-1],
            "cue_count": len(hits),
        }
        return hits[0], hits[-1], scope_meta

    if from_index is not None or to_index is not None:
        start = max(1, int(from_index or 1))
        end = min(total, int(to_index)) if to_index else total
        if start > end:
            raise CliError(f"范围不合法：第 {start}–{end} 条（共 {total} 条）")
        return start, end, None

    # 继承会话 active_scope
    try:
        sc = (client.get("/api/workspace/scope") or {}).get("active_scope")
    except CliError:
        sc = None
    if isinstance(sc, dict) and sc.get("cue_from") is not None and sc.get("cue_to") is not None:
        return int(sc["cue_from"]), int(sc["cue_to"]), sc
    return 1, total, None


def cmd_cues(client: Client, args) -> dict:
    sensitive = client.is_sensitive()
    snapshot = client.get("/api/cues")
    cues = snapshot.get("cues") or []
    total = len(cues)
    start, end, scope_meta = _resolve_cli_scope_cues(
        client,
        cues,
        chapter=str(getattr(args, "chapter", "") or "").strip(),
        from_time=getattr(args, "from_time", None),
        to_time=getattr(args, "to_time", None),
        from_index=getattr(args, "start", None),
        to_index=getattr(args, "end", None),
        all_scopes=bool(getattr(args, "all_scopes", False)),
    )
    window = cues[start - 1 : end] if total > 0 and start <= end else []
    for offset, cue in enumerate(window, start=start):
        cue["i"] = offset

    metric_payload = _cue_metrics(client, start, end, not args.no_metrics)
    metrics = metric_payload["items"]
    alt = _alt_rows(client) if args.with_b else {}
    items = []
    for cue in window:
        index = cue["i"]
        text = str(cue.get("text") or "")
        item: dict = {
            "i": index,
            "start": cue.get("start"),
            "end": cue.get("end"),
            "start_tc": _tc(cue.get("start") or 0.0),
            "end_tc": _tc(cue.get("end") or 0.0),
            "raw_dbfs": (metrics.get(index) or {}).get("raw_dbfs"),
            "vocals_dbfs": (metrics.get(index) or {}).get("vocals_dbfs"),
        }
        if sensitive:
            item["char_count"] = _redact_text_meta(text)
        else:
            item["text"] = text
        if args.with_b:
            row = alt.get(index)
            if sensitive:
                item["b_char_count"] = _redact_text_meta((row or {}).get("b_text")) if row else 0
                item["b_kind"] = (row or {}).get("kind")
                item["b_ratio"] = (row or {}).get("ratio")
            else:
                item["b_text"] = (row or {}).get("b_text")
                item["b_kind"] = (row or {}).get("kind")
        items.append(item)
    payload: dict = {
        "total": total,
        "from": start,
        "to": end,
        "scope": scope_meta,
        "vocals_cached": metric_payload["vocals_cached"],
        "items": items,
    }
    if sensitive:
        payload["mode"] = "sensitive"
        payload["redacted"] = True
    if args.json:
        _json_out(payload)
        return payload
    headers = ["#", "开始", "结束", "raw dBFS", "vocals dBFS", "文本"]
    if args.with_b:
        headers.insert(5, "B 版")
    rows = []
    for item in items:
        row = [
            str(item["i"]),
            _tc(item["start"]),
            _tc(item["end"]),
            _db(item["raw_dbfs"]),
            _db(item["vocals_dbfs"]),
        ]
        if args.with_b:
            if sensitive:
                b_cnt = item.get("b_char_count") or 0
                row.append(f"[已脱敏 · {b_cnt}字]" if b_cnt else "—")
            else:
                row.append(item.get("b_text") or "—")
        if sensitive:
            row.append(f"[已脱敏 · {item.get('char_count', 0)}字]")
        else:
            row.append(item.get("text") or "")
        rows.append(row)
    print(table(headers, rows, max_widths=[6, 8, 8, 9, 11] + ([40] if args.with_b else []) + [60]))
    tag = " · [敏感脱敏]" if sensitive else ""
    print(f"\n{total} 条 · 显示第 {start}–{end} 条 · 人声缓存 {'有' if payload['vocals_cached'] else '无'}{tag}")
    return payload


def cmd_cue(client: Client, args) -> dict:
    sensitive = client.is_sensitive()
    index = int(args.index)
    raw_payload = client.get(f"/api/evidence/cues/{index}?with_b={'1' if args.with_b else '0'}")
    evidence: dict = {}
    if args.evidence:
        folder = Path(args.evidence).expanduser() / f"cue-{index:04d}"
        folder.mkdir(parents=True, exist_ok=True)
        if sensitive:
            evidence["frame_blocked"] = True
            evidence["frame_hint"] = (
                "敏感隔离模式（sensitive）下禁止导出画面帧，"
                f"请改用：kikusub local-llm vision --from {raw_payload.get('start', 0)} --to {raw_payload.get('end', 0)}"
            )
        else:
            frame = client.get(f"/api/evidence/cues/{index}/frame", raw=True, timeout=90)
            (folder / "frame.jpg").write_bytes(frame)
            evidence["frame"] = str(folder / "frame.jpg")
        audio = client.get(f"/api/evidence/cues/{index}/audio?track=original", raw=True, timeout=90)
        (folder / "audio-original.wav").write_bytes(audio)
        evidence["audio"] = str(folder / "audio-original.wav")
        if raw_payload.get("vocals_cached"):
            try:
                vocals = client.get(
                    f"/api/evidence/cues/{index}/audio?track=vocals", raw=True, timeout=90
                )
                (folder / "audio-vocals.wav").write_bytes(vocals)
                evidence["vocals"] = str(folder / "audio-vocals.wav")
            except CliError as exc:
                evidence["vocals_error"] = str(exc)

    if sensitive:
        b_raw = raw_payload.get("b")
        b_safe = None
        if isinstance(b_raw, dict):
            b_safe = {
                "char_count": _redact_text_meta(b_raw.get("text")),
                "kind": b_raw.get("kind"),
                "ratio": b_raw.get("ratio"),
            }
        payload: dict = {
            "i": raw_payload.get("i", index),
            "start": raw_payload.get("start"),
            "end": raw_payload.get("end"),
            "char_count": _redact_text_meta(raw_payload.get("text")),
            "raw_dbfs": raw_payload.get("raw_dbfs"),
            "vocals_dbfs": raw_payload.get("vocals_dbfs"),
            "vocals_cached": raw_payload.get("vocals_cached"),
            "b": b_safe,
            "evidence": evidence,
            "mode": "sensitive",
            "redacted": True,
        }
    else:
        payload = {**raw_payload, "evidence": evidence}

    if args.json:
        _json_out(payload)
        return payload
    print(
        f"第 {index} 句  {_tc(payload['start'])} → {_tc(payload['end'])}"
        + ("  ·  [敏感脱敏]" if sensitive else "")
    )
    if sensitive:
        print(f"原文    [已脱敏 · {payload.get('char_count', 0)}字]")
        if args.with_b:
            b = payload.get("b")
            print(f"B 版    [已脱敏 · {b.get('char_count', 0)}字]" if b else "B 版    —")
    else:
        print(f"原文    {payload.get('text') or '—'}")
        if args.with_b:
            b = payload.get("b")
            print(f"B 版    {b.get('text') if b else '—'}")
    print(
        f"电平    raw {_db(payload.get('raw_dbfs'))} dBFS  ·  "
        f"vocals {_db(payload.get('vocals_dbfs'))} dBFS"
        + ("" if payload.get("vocals_cached") else "（未缓存分离人声）")
    )
    if evidence:
        print("证据    " + "  ".join(f"{key}={value}" for key, value in evidence.items()))
    return payload


def _parse_qa_ids(raw_values: list[str] | None) -> list[str]:
    out: list[str] = []
    for raw in raw_values or []:
        for part in str(raw or "").split(","):
            token = part.strip()
            if token and token not in out:
                out.append(token)
    return out


def cmd_qa(client: Client, args) -> dict:
    action = str(getattr(args, "qa_action", None) or "list").strip().lower()
    chapter_arg = str(getattr(args, "chapter", "") or "").strip()
    start_arg = getattr(args, "start", None)
    end_arg = getattr(args, "end", None)
    all_scopes = bool(getattr(args, "all_scopes", False))

    if action in {"adopt", "sync", "mark", "skip"}:
        ids = _parse_qa_ids(getattr(args, "ids", None))
        if action in {"mark", "skip"} and not ids:
            raise CliError(f"kikusub qa {action} 需要通过 --ids 指定至少一个条目标识")
        body: dict = {
            "action": action,
            "ids": ids or None,
            "status": str(getattr(args, "status", None) or "done"),
            "resolution": str(getattr(args, "resolution", None) or ""),
            "clean_only": not bool(getattr(args, "include_weak", False)),
            "skip_noisy": bool(getattr(args, "skip_noisy", False)),
            "label": str(getattr(args, "label", None) or "").strip(),
            "all_scopes": all_scopes,
        }
        if chapter_arg:
            body["chapter"] = chapter_arg
        if start_arg is not None:
            body["start"] = float(start_arg)
        if end_arg is not None:
            body["end"] = float(end_arg)
        payload = client.post("/api/qa/batch", body)
        if args.json:
            _json_out(payload)
            return payload
        print(
            f"{payload.get('message') or '已更新质检队列'}  ·  "
            f"当前字幕 {payload.get('cue_count', 0)} 条  ·  "
            f"剩余待核 {(payload.get('counts') or {}).get('pending', 0)} 项"
        )
        return payload

    sensitive = client.is_sensitive()
    qparams: dict[str, str] = {}
    if chapter_arg:
        qparams["chapter"] = chapter_arg
    if start_arg is not None:
        qparams["start"] = f"{float(start_arg):.3f}"
    if end_arg is not None:
        qparams["end"] = f"{float(end_arg):.3f}"
    if all_scopes:
        qparams["all_scopes"] = "1"
    qa_url = f"/api/qa?{urllib.parse.urlencode(qparams)}" if qparams else "/api/qa"
    payload = client.get(qa_url)
    items = payload.get("items") or []
    statuses = payload.get("statuses") or {}
    status_filter = str(getattr(args, "status", None) or "").strip().lower()
    if args.kind:
        items = [item for item in items if (item.get("kind") or "") == args.kind]
    if status_filter in {"pending", "done", "skipped"}:
        items = [
            item
            for item in items
            if str((statuses.get(str(item.get("id") or "")) or {}).get("status") or item.get("status") or "pending")
            == status_filter
        ]
    if args.limit:
        items = items[: int(args.limit)]
    if sensitive:
        safe_items = []
        for item in items:
            redacted = _redact_qa_item(item)
            st_obj = statuses.get(str(item.get("id") or ""))
            if isinstance(st_obj, dict):
                redacted["status"] = st_obj.get("status") or redacted.get("status") or "pending"
                redacted["resolution"] = st_obj.get("resolution") or redacted.get("resolution") or ""
            safe_items.append(redacted)
        out_payload = {
            "phase": payload.get("phase"),
            "engine": payload.get("engine"),
            "detached": bool(payload.get("detached")),
            "total": len(payload.get("items") or []),
            "counts": payload.get("counts") or {},
            "items": safe_items,
            "mode": "sensitive",
            "redacted": True,
        }
        if payload.get("scope") is not None:
            out_payload["scope"] = payload.get("scope")
        if payload.get("total_all") is not None:
            out_payload["total_all"] = payload.get("total_all")
    else:
        safe_items = items
        out_payload = {**payload, "items": items}
    if args.json:
        _json_out(out_payload)
        return out_payload
    counts: dict[str, int] = {}
    for item in payload.get("items") or []:
        kind = str(item.get("kind") or "其它")
        counts[kind] = counts.get(kind, 0) + 1
    if counts:
        print(
            "队列    "
            + "  ".join(f"{kind} {count}" for kind, count in sorted(counts.items()))
            + ("  ·  [敏感脱敏]" if sensitive else "")
        )
    rows = [
        [
            str(item.get("index") or "—"),
            _tc(float(item.get("start") or 0)),
            str(item.get("kind") or "—"),
            (
                f"[已脱敏 · {item.get('char_count', 0)}字]"
                if sensitive
                else (item.get("text") or "")[:40]
            ),
            (item.get("reason") or "")[:50],
        ]
        for item in safe_items
    ]
    if rows:
        print(table(["#", "时间", "类型", "文本", "原因"], rows, max_widths=[6, 8, 12, 42, 52]))
    else:
        print("队列为空")
    return out_payload


def _default_engine(client: Client) -> str:
    config = client.get("/api/config")
    engines = [item for item in (config.get("engines") or []) if item.get("reviewable")]
    session = client.get("/api/session")
    used = str((session.get("review_source") or {}).get("engine") or "").lower()
    for key in ("qwen", "whisper"):
        for item in engines:
            if item.get("key") == key and key not in used:
                return key
    if engines:
        return str(engines[0]["key"])
    raise CliError("这个版本的 KikuSub 没有可复核引擎")


def _current_engine_key(session: dict) -> str:
    raw = str((session.get("review_source") or {}).get("engine") or "").strip().lower()
    if "qwen" in raw:
        return "qwen"
    if "firered" in raw:
        return "firered"
    if "parakeet" in raw:
        return "parakeet"
    return "whisper"


def _format_job_progress_line(state: dict, *, fallback_elapsed: float = 0.0) -> str:
    pct = state.get("percent")
    stage = str(state.get("stage") or "").strip() or "处理中…"
    prefix = f"… [{int(pct)}%] " if pct is not None and int(pct) > 0 else "… "
    parts = [f"{prefix}{stage}"]
    rate_label = str(state.get("rate_label") or "").strip()
    if rate_label:
        parts.append(rate_label)
    elapsed_val = state.get("elapsed_s")
    if elapsed_val is None:
        elapsed_val = state.get("elapsed")
    if elapsed_val is None or float(elapsed_val or 0.0) <= 0.0:
        elapsed_val = fallback_elapsed
    elapsed_str = _fmt_dur(elapsed_val)
    if elapsed_str and float(elapsed_val or 0.0) >= 1.0:
        parts.append(f"已用 {elapsed_str}")
    eta_val = state.get("eta_s")
    if isinstance(eta_val, (int, float)) and float(eta_val) > 0.0:
        parts.append(f"预计还剩 {_fmt_dur(eta_val)}")
    return " · ".join(parts)


def _poll_job(
    client: Client,
    job_id: str,
    *,
    timeout: float,
    quiet: bool = False,
    action_name: str = "任务",
    poll_interval: float = 0.4,
) -> dict:
    started = time.time()
    last_stage = ""
    last_pct = -1
    last_print_at = 0.0
    while True:
        now = time.time()
        if now - started > float(timeout):
            raise CliError(f"{action_name}超时（{timeout:.0f}s），任务仍在跑：{job_id}", EXIT_JOB_FAILED)
        state = client.get(f"/api/jobs/{job_id}", timeout=15)
        status = state.get("status")
        stage = str(state.get("stage") or "")
        pct = int(state.get("percent") or 0)
        should_print = bool(stage) and (
            stage != last_stage
            or pct != last_pct
            or (now - last_print_at >= 10.0)
        )
        if should_print and not quiet:
            line = _format_job_progress_line(state, fallback_elapsed=now - started)
            print(line, file=sys.stderr, flush=True)
            last_stage = stage
            last_pct = pct
            last_print_at = now
        if status in {"done", "error", "cancelled"}:
            break
        time.sleep(poll_interval)
    if status != "done":
        raise CliError(f"{action_name}失败：{state.get('error') or status}", EXIT_JOB_FAILED)
    return state


def cmd_listen(client: Client, args) -> dict:
    snapshot = client.get("/api/cues")
    cues = snapshot.get("cues") or []
    index = int(args.index)
    if index < 1 or index > len(cues):
        raise CliError(f"第 {index} 句不存在（共 {len(cues)} 条）")
    cue = cues[index - 1]
    engine = args.engine or _default_engine(client)
    body = {
        "media_id": (client.get("/api/session").get("media") or {}).get("id") or "",
        "kind": "compare",
        "engine": engine,
        "separate_vocals": bool(args.separate),
        "ranges": [
            {
                "index": index - 1,
                "start": float(cue["start"]),
                "end": float(cue["end"]),
                "prev_end": float(cues[index - 2]["end"]) if index > 1 else None,
                "next_start": float(cues[index]["start"]) if index < len(cues) else None,
            }
        ],
    }
    if not body["media_id"]:
        raise CliError("当前会话没有绑定媒体")
    job = client.post("/api/jobs", body, actor_label=f"重听第 {index} 条")
    job_id = str(job.get("id") or "")
    if not job_id:
        raise CliError("服务端没有返回任务 id")
    state = _poll_job(
        client,
        job_id,
        timeout=float(args.timeout),
        quiet=bool(args.json),
        action_name="重听",
    )
    result = state.get("result") or {}
    text = ""
    for item in result.get("texts") or []:
        if int(item.get("index", -1)) == index - 1:
            text = str(item.get("text") or "")
            break
    sensitive = client.is_sensitive()
    if sensitive:
        payload = {
            "mode": "sensitive",
            "redacted": True,
            "cue": {
                "i": index,
                "start": cue["start"],
                "end": cue["end"],
                "char_count": _redact_text_meta(cue.get("text")),
            },
            "listen": {
                "engine": result.get("engine") or engine,
                "engine_name": result.get("engine_name") or engine,
                "separate": bool(result.get("separate")),
                "char_count": _redact_text_meta(text),
                "changed": str(cue.get("text") or "").strip() != text.strip(),
                "elapsed": result.get("elapsed"),
            },
        }
    else:
        payload = {
            "cue": {
                "i": index,
                "start": cue["start"],
                "end": cue["end"],
                "text": cue.get("text"),
            },
            "listen": {
                "engine": result.get("engine") or engine,
                "engine_name": result.get("engine_name") or engine,
                "separate": bool(result.get("separate")),
                "text": text,
                "elapsed": result.get("elapsed"),
            },
        }
    if args.json:
        _json_out(payload)
        return payload
    print(
        f"第 {index} 句  {_tc(cue['start'])} → {_tc(cue['end'])}"
        + ("  ·  [敏感脱敏]" if sensitive else "")
    )
    mode = "分离人声" if payload["listen"]["separate"] else "原声"
    if sensitive:
        print(f"当前    [已脱敏 · {payload['cue']['char_count']}字]")
        print(
            f"重听    [{payload['listen']['engine_name']} · {mode}] "
            f"[已脱敏 · {payload['listen']['char_count']}字 · "
            f"{'有变化' if payload['listen']['changed'] else '一致'}]"
        )
    else:
        print(f"当前    {cue.get('text') or '—'}")
        print(f"重听    [{payload['listen']['engine_name']} · {mode}] {text or '—'}")
    return payload


def cmd_retry(client: Client, args) -> dict:
    s0 = float(args.start)
    s1 = float(args.end)
    if s0 < 0:
        raise CliError(f"起始时间不能为负：{s0}")
    if s1 <= s0:
        raise CliError(f"时间窗不合法：--to ({s1}) 必须大于 --from ({s0})")

    session = client.get("/api/session")
    media_id = (session.get("media") or {}).get("id") or session.get("media_id") or ""
    if not media_id:
        raise CliError("当前会话没有绑定媒体")

    engine = (args.engine or "").strip() or _current_engine_key(session)
    apply_write = bool(args.apply)
    reject_noisy = bool(getattr(args, "reject_noisy", False))
    reject_weak = bool(getattr(args, "reject_weak", False))
    drop_noisy = bool(getattr(args, "drop_noisy", False))
    apply_mode = "replace_range" if apply_write else "dry_run"

    params: dict = {}
    if args.vad:
        params[f"{engine}.vad_backend"] = args.vad
    if args.threshold is not None:
        params[f"{engine}.vad_threshold"] = float(args.threshold)

    body: dict = {
        "media_id": media_id,
        "kind": "transcribe",
        "engine": engine,
        "start": s0,
        "end": s1,
        "keep_absolute_timeline": True,
        "apply": apply_mode,
        "short_clip_fallback": bool(args.whole_clip),
        "write_audit": False,
        "persist_files": bool(getattr(args, "save_file", False)) if apply_mode != "dry_run" else False,
        "separate_vocals": bool(args.separate),
        "separate_mode": args.separate or "vad_only",
        "reject_noisy": reject_noisy if apply_write else False,
        "reject_weak": reject_weak if apply_write else False,
        "drop_noisy_cues": drop_noisy,
        "params": params,
    }
    if apply_mode == "replace_range":
        body["checkpoint_label"] = (
            str(args.label or "").strip()[:120]
            or f"CLI 局部重识 {_tc(s0)}–{_tc(s1)} ({engine})"
        )
    job = client.post("/api/jobs", body, actor_label=f"区间重识 {_tc(s0)}–{_tc(s1)}")
    job_id = str(job.get("id") or "")
    if not job_id:
        raise CliError("服务端没有返回任务 id")
    state = _poll_job(
        client,
        job_id,
        timeout=float(args.timeout),
        quiet=bool(args.json),
        action_name="区间重识",
    )

    result = state.get("result") or {}
    rejected_reason: str | None = (
        str(result["rejected_reason"]) if result.get("rejected_reason") else None
    )
    if rejected_reason or (apply_write and bool(result.get("dry_run"))):
        apply_write = False
        apply_mode = "dry_run"
    raw_cues = list(result.get("cues") or [])
    sensitive = client.is_sensitive()
    char_count = (
        int(result["char_count"])
        if result.get("char_count") is not None
        else sum(len(str(c.get("text") or "")) for c in raw_cues)
    )
    quality = dict(result["quality"]) if isinstance(result.get("quality"), dict) else None
    if quality is not None and "flag" not in quality and quality.get("quality_flag"):
        # 同时保留 quality_flag 与 flag 别名，避免外部脚本猜错字段名
        quality["flag"] = quality["quality_flag"]
    seg_stats = result.get("segment_stats") or {}
    fallback_hit = bool(
        result.get("short_clip_fallback") or seg_stats.get("short_clip_fallback")
    )

    if sensitive:
        out_cues = [
            {
                "start": c.get("start"),
                "end": c.get("end"),
                "start_tc": _tc(c.get("start") or 0.0),
                "end_tc": _tc(c.get("end") or 0.0),
                "char_count": _redact_text_meta(c.get("text")),
            }
            for c in raw_cues
        ]
    else:
        out_cues = [
            {
                "start": c.get("start"),
                "end": c.get("end"),
                "start_tc": _tc(c.get("start") or 0.0),
                "end_tc": _tc(c.get("end") or 0.0),
                "text": str(c.get("text") or ""),
            }
            for c in raw_cues
        ]

    rng_info = _range_with_tc(s0, s1)
    payload: dict = {
        "applied": apply_write,
        "apply_mode": apply_mode,
        "engine": result.get("engine") or engine,
        "range": rng_info,
        "start_tc": rng_info["start_tc"],
        "end_tc": rng_info["end_tc"],
        "range_tc": rng_info["range_tc"],
        "separate": args.separate or None,
        "whole_clip": bool(args.whole_clip),
        "cue_count": len(raw_cues),
        "char_count": char_count,
        "quality": quality,
        "quality_flag": (quality or {}).get("quality_flag"),
        "short_clip_fallback": fallback_hit,
        "clipped_to_gap": bool(result.get("clipped_to_gap", False)),
        "dropped_noisy": int(result.get("dropped_noisy") or 0),
        "similarity": result.get("similarity"),
        "elapsed": result.get("elapsed"),
        "cues": out_cues,
    }
    if rejected_reason:
        payload["rejected_reason"] = rejected_reason
    if apply_write:
        payload["session_cue_count"] = result.get("cue_count")
        payload["added"] = result.get("added", 0)
        payload["removed"] = result.get("removed", 0)
        payload["qa_synced"] = result.get("qa_synced", 0)
        payload["target_index"] = result.get("target_index")
        payload["checkpoint_label"] = result.get("checkpoint_label") or body.get("checkpoint_label")
    else:
        payload["would_replace"] = result.get("would_replace", 0)
        payload["session_cue_count"] = result.get("session_cue_count")
    if sensitive:
        payload["mode"] = "sensitive"
        payload["redacted"] = True

    if args.json:
        _json_out(payload)
        return payload

    status_tag = (
        f"已拦截未落盘（{rejected_reason}）"
        if rejected_reason
        else ("已写入" if apply_write else "试探未落盘")
    )
    sim_text = "—" if payload["similarity"] is None else f"{float(payload['similarity']):.2f}"
    fb_text = "命中" if fallback_hit else "未触发"
    qf_text = f"  ·  质量 {payload['quality_flag']}" if payload.get("quality_flag") else ""
    print(
        f"区间重识  {_tc(s0)} → {_tc(s1)}  ·  {status_tag}  ·  引擎 {payload['engine']}"
        f"  ·  {len(raw_cues)} 条 / {char_count} 字{qf_text}  ·  相似度 {sim_text}  ·  轻声兜底 {fb_text}"
        + ("  ·  [敏感脱敏]" if sensitive else "")
    )
    if out_cues:
        for item in out_cues:
            if sensitive:
                print(
                    f"  [{float(item['start']):.2f} → {float(item['end']):.2f}] "
                    f"[已脱敏 · {item['char_count']}字]"
                )
            else:
                print(
                    f"  [{float(item['start']):.2f} → {float(item['end']):.2f}] "
                    f"{item['text']}"
                )
    else:
        print("  （未识别出有效语音）")
    if apply_write:
        print(
            f"落盘状态  共 {payload.get('session_cue_count')} 条"
            f"（+{payload.get('added', 0)} / -{payload.get('removed', 0)}）"
            f"  ·  检查点：{payload.get('checkpoint_label') or '—'}（可用 kikusub undo 撤回）"
        )
    return payload


def cmd_propose(client: Client, args) -> dict:
    path = Path(args.file).expanduser()
    if not path.exists():
        raise CliError(f"提案文件不存在：{path}")
    apply_now = bool(getattr(args, "apply", False))

    if args.kind == "structure":
        text = _decode_srt(path, "")
        payload = client.post("/api/ai/structure/from-json", {"text": text})
        ops = list(payload.get("ops") or [])
        summary: dict = {
            "kind": "structure",
            "path": payload.get("path"),
            "ops": len(ops),
            "summary": payload.get("summary"),
            "warnings": payload.get("warnings") or [],
            "applied": False,
        }
        if apply_now and ops:
            auto_checkpoint(client, "应用 structure 建议前")
            accept = [idx for idx, op in enumerate(ops) if op.get("valid", True)]
            if not accept:
                accept = list(range(len(ops)))
            applied = client.post(
                "/api/ai/structure/apply",
                {"accept": accept, "revision": str(payload.get("revision") or "")},
            )
            summary["applied"] = True
            summary["applied_ops"] = applied.get("applied", len(accept))
            summary["changed"] = applied.get("changed", 0)
            summary["output_count"] = applied.get("output_count", applied.get("count"))
            summary["can_undo"] = bool(applied.get("can_undo"))
    elif args.kind == "reshape":
        text = _decode_srt(path, "")
        body = {"text": text, "from_index": int(args.start), "to_index": args.end}
        payload = client.post("/api/ai/reshape/proposal", body)
        summary = {
            "kind": "reshape",
            "path": payload.get("path"),
            "count": payload.get("count"),
            "range": payload.get("range"),
            "applied": False,
        }
        if apply_now:
            loaded = client.get("/api/ai/reshape/proposal")
            span = loaded.get("range") or payload.get("range") or {}
            source = loaded.get("source") or {}
            auto_checkpoint(client, "应用 reshape 重排前")
            applied = client.post(
                "/api/ai/reshape/apply",
                {
                    "cues": loaded.get("cues") or [],
                    "from_index": int(span.get("from") or args.start),
                    "to_index": span.get("to") if span.get("to") is not None else args.end,
                    "digest": str(source.get("digest") or ""),
                },
            )
            rep = applied.get("replace") or {}
            summary["applied"] = True
            summary["replaced"] = rep.get("replaced")
            summary["inserted"] = rep.get("inserted")
            summary["output_count"] = applied.get("count")
            summary["can_undo"] = bool(applied.get("can_undo"))
    else:
        try:
            data = json.loads(path.read_text("utf-8"))
        except ValueError as exc:
            raise CliError(f"不是合法的提案 JSON：{path}（{exc}）") from exc
        if not isinstance(data, dict):
            raise CliError("提案 JSON 顶层必须是对象（见 docs/contracts/ai-proposal.md）")
        body = {"kind": args.kind, "proposal": data}
        if args.kind == "translate":
            body["lang"] = args.lang
        payload = client.post("/api/ai/proposal", body)
        summary = {
            "kind": args.kind,
            "path": payload.get("path"),
            "count": payload.get("count"),
            "range": payload.get("range"),
            "warnings": payload.get("warnings") or [],
            "applied": False,
        }
        if args.kind == "translate":
            summary["lang"] = args.lang
        if apply_now:
            if args.kind == "polish":
                auto_checkpoint(client, "应用 polish 提案前")
                applied = client.post("/api/ai/apply", {"kind": "polish", "proposal": data})
                summary["applied"] = True
                summary["changed"] = applied.get("changed", 0)
                summary["output_count"] = applied.get("count")
                summary["can_undo"] = bool(applied.get("can_undo"))
            elif args.kind == "translate":
                auto_checkpoint(client, f"应用 translate/{args.lang} 提案前")
                applied = client.post(
                    "/api/translations",
                    {"lang": args.lang, "proposal": data},
                )
                summary["applied"] = True
                summary["applied_count"] = applied.get("applied", 0)
                summary["changed"] = applied.get("changed", 0)
                summary["kept_empty"] = applied.get("kept_empty", 0)
                summary["pending"] = applied.get("pending", 0)

    if summary["applied"]:
        summary["next"] = "已自动打检查点并直接应用生效，可用 `kikusub undo` 或 ⌘Z 一步撤回。"
    else:
        summary["next"] = "已提交到审阅队列；可传 `--apply` 直接应用，或回 KikuSub 对照后应用。"

    if args.json:
        _json_out(summary)
        return summary
    verb = "已应用" if summary["applied"] else "已提交"
    print(f"{verb}  {summary['kind']} → {summary.get('path')}")
    if summary.get("count") is not None:
        print(f"条目    {summary['count']} 条" + (f"  ·  范围 {summary['range']}" if summary.get("range") else ""))
    if summary.get("ops") is not None:
        print(f"操作    {summary['ops']} 项  ·  {summary.get('summary') or ''}")
    if summary.get("changed") is not None:
        print(f"变更    {summary['changed']} 处")
    for warning in summary.get("warnings") or []:
        print(f"提醒    {warning}")
    print(summary["next"])
    return summary


def cmd_translate_gap(client: Client, args) -> dict:
    path = Path(args.file).expanduser()
    if not path.exists():
        raise CliError(f"补译文件不存在：{path}")
    try:
        raw = json.loads(path.read_text("utf-8"))
    except ValueError as exc:
        raise CliError(f"不是合法的补译 JSON：{path}（{exc}）") from exc
    if isinstance(raw, dict):
        items = raw.get("items")
    elif isinstance(raw, list):
        items = raw
    else:
        items = None
    if not isinstance(items, list) or not items:
        raise CliError('补译 JSON 需为非空列表或包含非空 "items" 数组')
    normalized: list[dict] = []
    for entry in items:
        if not isinstance(entry, dict) or "i" not in entry:
            raise CliError("补译条目必须包含整型字段 i（1 基条号）与 after（译文）")
        try:
            idx = int(entry["i"])
        except (TypeError, ValueError) as exc:
            raise CliError(f"补译条号不合法：{entry.get('i')!r}") from exc
        if idx < 1:
            raise CliError(f"补译条号必须 ≥ 1：{idx}")
        after = str(entry.get("after") or "")
        if not after.strip():
            raise CliError(f"第 {idx} 条补译译文不能为空")
        normalized.append(
            {
                "i": idx,
                "before": str(entry.get("before") or ""),
                "after": after,
            }
        )

    lang = str(args.lang or "").strip()
    if not lang:
        raise CliError("必须指定目标语种 --lang")

    apply_now = bool(args.apply)
    if not apply_now:
        payload: dict = {
            "lang": lang,
            "applied": False,
            "count": len(normalized),
            "indices": [item["i"] for item in normalized],
            "next": "试运行校验通过；添加 `--apply` 即可自动打检查点并回填补译。",
        }
        if args.json:
            _json_out(payload)
            return payload
        print(f"补译预检  {lang} · {len(normalized)} 条（条号 {payload['indices'][:12]}）")
        print(payload["next"])
        return payload

    auto_checkpoint(client, f"补译 {lang} 译文前")
    res = client.post("/api/translations/gap", {"lang": lang, "items": normalized})
    payload = {
        "lang": lang,
        "applied": True,
        "applied_count": res.get("applied", len(normalized)),
        "changed": res.get("changed", 0),
        "kept": res.get("kept", 0),
        "kept_empty": res.get("kept_empty", 0),
        "pending": res.get("pending", 0),
        "count": res.get("count", 0),
    }
    if args.json:
        _json_out(payload)
        return payload
    print(
        f"补译已应用  {lang}  ·  写入 {payload['applied_count']} 条"
        f"（改动 {payload['changed']} 处 · 剩余待译 {payload['pending']} 条）"
    )
    return payload


def _require_1based_index(raw: int, label: str = "条号") -> int:
    value = int(raw)
    if value < 1:
        raise CliError(f"{label}必须 ≥ 1（收到 {value}）")
    return value


def _edit_summary(snap: dict, *, sensitive: bool, **extra) -> dict:
    payload: dict = {
        "count": snap.get("count", 0),
        "can_undo": bool(snap.get("can_undo")),
        "undo_label": snap.get("undo_label") or "",
        **extra,
    }
    if sensitive:
        payload["mode"] = "sensitive"
        payload["redacted"] = True
    return payload


def cmd_edit(client: Client, args) -> dict:
    index = _require_1based_index(args.index)
    if args.text is None and args.start is None and args.end is None:
        raise CliError("至少需要提供 --text、--start 或 --end 之一")
    sensitive = client.is_sensitive()
    if sensitive and args.text is not None:
        raise CliError(
            "敏感隔离模式（sensitive）禁止在命令行参数中明文传 --text 改写字幕，"
            "请改用 `kikusub local-llm` / `kikusub relay` 或 `kikusub propose --file ... --apply`"
        )
    body: dict = {}
    if args.text is not None:
        body["text"] = args.text
    if args.start is not None:
        body["start"] = float(args.start)
    if args.end is not None:
        body["end"] = float(args.end)
    if getattr(args, "label", ""):
        body["label"] = str(args.label).strip()[:120]
    snap = client.patch(f"/api/cues/{index - 1}", body)
    cues = snap.get("cues") or []
    updated = cues[index - 1] if 0 <= index - 1 < len(cues) else None
    cue_out = None
    if updated is not None:
        cue_out = (
            {
                "i": index,
                "start": updated.get("start"),
                "end": updated.get("end"),
                "char_count": _redact_text_meta(updated.get("text")),
            }
            if sensitive
            else {
                "i": index,
                "start": updated.get("start"),
                "end": updated.get("end"),
                "text": updated.get("text"),
            }
        )
    payload = _edit_summary(snap, sensitive=sensitive, index=index, cue=cue_out)
    if args.json:
        _json_out(payload)
        return payload
    print(f"已更新  第 {index} 条（共 {payload['count']} 条 · 可用 kikusub undo 撤回）")
    return payload


def cmd_retime(client: Client, args) -> dict:
    index = _require_1based_index(args.index)
    if args.start is None and args.end is None:
        raise CliError("retime 至少需要提供 --start 或 --end 之一")
    sensitive = client.is_sensitive()
    body: dict = {}
    if args.start is not None:
        body["start"] = float(args.start)
    if args.end is not None:
        body["end"] = float(args.end)
    body["label"] = str(getattr(args, "label", "") or "").strip()[:120] or f"调整第 {index} 条时间"
    snap = client.patch(f"/api/cues/{index - 1}", body)
    cues = snap.get("cues") or []
    updated = cues[index - 1] if 0 <= index - 1 < len(cues) else None
    payload = _edit_summary(
        snap,
        sensitive=sensitive,
        index=index,
        start=updated.get("start") if updated else args.start,
        end=updated.get("end") if updated else args.end,
    )
    if args.json:
        _json_out(payload)
        return payload
    print(
        f"已调时  第 {index} 条  {_tc(float(payload['start'] or 0))} → {_tc(float(payload['end'] or 0))}"
    )
    return payload


def cmd_merge(client: Client, args) -> dict:
    indices_1 = [_require_1based_index(i) for i in (args.indices or [])]
    if len(set(indices_1)) < 2:
        raise CliError("合并至少需要 2 条连续字幕（如：kikusub merge 12 13）")
    sensitive = client.is_sensitive()
    indices_0 = sorted({i - 1 for i in indices_1})
    snap = client.post("/api/cues/merge", {"indices": indices_0})
    merged_index = int(snap.get("index", indices_0[0])) + 1
    payload = _edit_summary(
        snap,
        sensitive=sensitive,
        merged_indices=sorted(set(indices_1)),
        index=merged_index,
    )
    if args.json:
        _json_out(payload)
        return payload
    print(f"已合并  第 {payload['merged_indices']} 条 → 第 {merged_index} 条（共 {payload['count']} 条）")
    return payload


def cmd_split(client: Client, args) -> dict:
    index = _require_1based_index(args.index)
    at_s = float(args.at)
    sensitive = client.is_sensitive()
    snap = client.post(f"/api/cues/{index - 1}/split", {"at": at_s})
    new_index = int(snap.get("new_index", index)) + 1
    payload = _edit_summary(
        snap,
        sensitive=sensitive,
        index=index,
        new_index=new_index,
        at=at_s,
    )
    if args.json:
        _json_out(payload)
        return payload
    print(f"已拆分  第 {index} 条 @ {at_s:.2f}s → 第 {index} / {new_index} 条（共 {payload['count']} 条）")
    return payload


def cmd_delete(client: Client, args) -> dict:
    indices_1 = sorted({_require_1based_index(i) for i in (args.indices or [])})
    if not indices_1:
        raise CliError("请至少提供 1 个要删除的条号")
    sensitive = client.is_sensitive()
    if len(indices_1) == 1:
        snap = client.delete(f"/api/cues/{indices_1[0] - 1}")
    else:
        snap = client.post("/api/cues/delete", {"indices": [i - 1 for i in indices_1]})
    payload = _edit_summary(
        snap,
        sensitive=sensitive,
        deleted=indices_1,
        removed=snap.get("removed", len(indices_1)),
    )
    if args.json:
        _json_out(payload)
        return payload
    print(f"已删除  {payload['removed']} 条（{indices_1}，剩余 {payload['count']} 条）")
    return payload


def cmd_insert(client: Client, args) -> dict:
    s0 = float(args.start)
    s1 = float(args.end)
    if s0 < 0 or s1 <= s0:
        raise CliError(f"时间区间不合法：{s0} → {s1}")
    text = str(args.text or "")
    sensitive = client.is_sensitive()
    if sensitive and text.strip():
        raise CliError(
            "敏感隔离模式（sensitive）禁止在命令行参数中明文传 --text 插入字幕，"
            "请改用 `kikusub retry --apply` 或本地提案/中转文件导入"
        )
    if args.after is not None:
        after = int(args.after)
        if after < 0:
            raise CliError(f"--after 不能为负：{after}（0 表示插在第 1 条之前）")
        target = after
    else:
        cues = (client.get("/api/cues").get("cues") or [])
        target = len(cues)
        for pos, cue in enumerate(cues):
            if float(cue.get("start") or 0.0) > s0:
                target = pos
                break
    body: dict = {
        "index": target,
        "start": s0,
        "end": s1,
        "text": text,
    }
    if getattr(args, "label", ""):
        body["label"] = str(args.label).strip()[:120]
    snap = client.post(f"/api/cues/{target}/insert", body)
    inserted_1 = int(snap.get("index", target)) + 1
    payload = _edit_summary(
        snap,
        sensitive=sensitive,
        index=inserted_1,
        start=s0,
        end=s1,
        char_count=_redact_text_meta(text),
    )
    if args.json:
        _json_out(payload)
        return payload
    print(f"已插入  第 {inserted_1} 条  {_tc(s0)} → {_tc(s1)}（共 {payload['count']} 条）")
    return payload


def _parse_handoff_time(value) -> float:
    if isinstance(value, (int, float)) and not isinstance(value, bool):
        return float(value)
    return parse_timecode(str(value))


def cmd_handoff(client: Client, args) -> dict:
    action = args.handoff_action
    if action == "add":
        batch_file = str(getattr(args, "file", None) or "").strip()
        if batch_file:
            path = Path(batch_file).expanduser()
            if not path.is_file():
                raise CliError(f"找不到批量交接文件：{path}")
            try:
                raw_data = json.loads(path.read_text(encoding="utf-8"))
            except (OSError, ValueError) as exc:
                raise CliError(f"读取批量交接 JSON 失败：{exc}") from exc
            raw_items = raw_data.get("items") if isinstance(raw_data, dict) else raw_data
            if not isinstance(raw_items, list):
                raise CliError("批量交接 JSON 必须为数组或包含 items 数组的对象")
            entries: list[dict] = []
            for idx, entry in enumerate(raw_items, start=1):
                if not isinstance(entry, dict):
                    raise CliError(f"第 {idx} 项不是对象")
                raw_s = entry.get("start") if "start" in entry else entry.get("from")
                raw_e = entry.get("end") if "end" in entry else entry.get("to")
                if raw_s is None or raw_e is None:
                    raise CliError(f"第 {idx} 项缺少 start/from 或 end/to")
                try:
                    s0 = _parse_handoff_time(raw_s)
                    s1 = _parse_handoff_time(raw_e)
                except argparse.ArgumentTypeError as exc:
                    raise CliError(f"第 {idx} 项时间码无效：{exc}") from exc
                if s0 < 0 or s1 <= s0:
                    raise CliError(f"第 {idx} 项时间区间不合法：{s0} → {s1}")
                tried = entry.get("tried_attempts") if "tried_attempts" in entry else entry.get("tried")
                tried_list = list(tried) if isinstance(tried, list) else ([str(tried)] if tried else [])
                entries.append(
                    {
                        "start": s0,
                        "end": s1,
                        "reason": str(entry.get("reason") or "").strip(),
                        "tried_attempts": tried_list,
                        "raw_dbfs": entry.get("raw_dbfs"),
                        "vocals_dbfs": entry.get("vocals_dbfs"),
                    }
                )
            payload = client.post("/api/handoff/batch", {"items": entries})
            if args.json:
                _json_out(payload)
                return payload
            print(
                f"已批量登记人耳交接 {payload.get('added', 0)} 处"
                f"  ·  待核 {payload.get('pending', 0)} 条"
                f"  ·  联动消项 QA {payload.get('qa_synced', 0)} 条"
            )
            return payload

        if args.start is None or args.end is None:
            raise CliError("请提供 --from 与 --to，或使用 --file 批量导入 JSON")
        s0 = float(args.start)
        s1 = float(args.end)
        if s0 < 0 or s1 <= s0:
            raise CliError(f"时间区间不合法：{s0} → {s1}")
        attempts: list = []
        for raw in args.tried or []:
            text = str(raw or "").strip()
            if not text:
                continue
            if text.startswith("{"):
                try:
                    parsed = json.loads(text)
                    if isinstance(parsed, dict):
                        attempts.append(parsed)
                        continue
                except ValueError:
                    pass
            attempts.append(text)
        body: dict = {
            "start": s0,
            "end": s1,
            "reason": str(args.reason or "").strip(),
            "tried_attempts": attempts,
            "raw_dbfs": args.raw_dbfs,
            "vocals_dbfs": args.vocals_dbfs,
        }
        payload = client.post("/api/handoff", body)
        if args.json:
            _json_out(payload)
            return payload
        item = payload.get("item") or {}
        print(
            f"已登记人耳交接  #{item.get('id')}  {_tc(s0)} → {_tc(s1)}"
            f"  ·  待核 {payload.get('pending', 0)} 条  ·  {item.get('reason') or ''}"
        )
        return payload

    if action == "list":
        status_key = str(args.status or "all").strip().lower()
        params: dict[str, str] = {"status": status_key}
        if getattr(args, "chapter", ""):
            params["chapter"] = str(args.chapter).strip()
        if getattr(args, "start", None) is not None:
            params["start"] = f"{float(args.start):.3f}"
        if getattr(args, "end", None) is not None:
            params["end"] = f"{float(args.end):.3f}"
        if bool(getattr(args, "all_scopes", False)):
            params["all_scopes"] = "1"
        query = urllib.parse.urlencode(params)
        payload = client.get(f"/api/handoff?{query}")
        if args.json:
            _json_out(payload)
            return payload
        items = payload.get("items") or []
        scope_tag = ""
        if isinstance(payload.get("scope"), dict) and payload["scope"].get("label"):
            scope_tag = f"  ·  作用域「{payload['scope']['label']}」"
        print(
            f"人耳交接队列{scope_tag}  待核 {payload.get('pending', 0)} / 已解决 {payload.get('resolved', 0)}"
            f"（当前 {payload.get('total', 0)} 条 / 整片累计 {payload.get('total_all', payload.get('total', 0))} 条）"
        )
        if not items:
            print("队列为空")
            return payload
        rows = []
        for item in items:
            tried_cnt = len(item.get("tried_attempts") or [])
            range_str = item.get("range_tc") or f"{_tc(float(item.get('start') or 0))}–{_tc(float(item.get('end') or 0))}"
            between = (item.get("between_cues") or {}).get("label") or "—"
            rows.append(
                [
                    str(item.get("id") or ""),
                    str(item.get("status") or ""),
                    range_str,
                    between,
                    _db(item.get("raw_dbfs")),
                    f"{tried_cnt} 次",
                    str(item.get("reason") or ""),
                ]
            )
        print(
            table(
                ["ID", "状态", "时间窗", "定位", "raw dBFS", "已试", "原因"],
                rows,
                max_widths=[10, 8, 15, 22, 9, 6, 44],
            )
        )
        return payload

    if action == "resolve":
        item_id = str(args.id or "").strip()
        if not item_id:
            raise CliError("请提供交接条目 ID")
        target_status = "pending" if bool(args.reopen) else "resolved"
        body = {"status": target_status}
        if args.note is not None:
            body["resolution"] = str(args.note).strip()
        payload = client.patch(f"/api/handoff/{urllib.parse.quote(item_id, safe='')}", body)
        if args.json:
            _json_out(payload)
            return payload
        verb = "已重开" if target_status == "pending" else "已解决"
        print(f"{verb}  #{item_id}（剩余待核 {payload.get('pending', 0)} 条）")
        return payload

    if action == "delete":
        item_id = str(args.id or "").strip()
        if not item_id:
            raise CliError("请提供交接条目 ID")
        payload = client.delete(f"/api/handoff/{urllib.parse.quote(item_id, safe='')}")
        if args.json:
            _json_out(payload)
            return payload
        print(f"已删除  #{item_id}（剩余 {payload.get('total', 0)} 条）")
        return payload

    if action == "clear":
        query = urllib.parse.urlencode({"only_resolved": "1" if args.only_resolved else "0"})
        payload = client.delete(f"/api/handoff?{query}")
        if args.json:
            _json_out(payload)
            return payload
        print(f"已清理  {payload.get('removed', 0)} 条（剩余 {payload.get('total', 0)} 条）")
        return payload

    raise CliError(f"不支持的 handoff 子命令：{action}")


def cmd_scan_gaps(client: Client, args) -> dict:
    params: dict[str, str] = {
        "min_gap": f"{float(args.min_gap):.3f}",
        "min_run": f"{float(args.min_run):.3f}",
        "max_items": str(max(0, int(args.max_items))),
        "use_vocals": "0" if args.no_vocals else "1",
        "per_gap_limit": str(max(0, int(args.per_gap_limit))),
        "sort": str(args.sort or "score"),
    }
    if getattr(args, "start", None) is not None:
        params["start"] = f"{float(args.start):.3f}"
    if getattr(args, "end", None) is not None:
        params["end"] = f"{float(args.end):.3f}"
    chapter_arg = str(getattr(args, "chapter", "") or "").strip()
    if chapter_arg:
        params["chapter"] = chapter_arg
    if bool(getattr(args, "all_scopes", False)):
        params["all_scopes"] = "1"
    query = urllib.parse.urlencode(params)
    payload = client.get(f"/api/evidence/gaps?{query}", timeout=180)
    for item in payload.get("items") or []:
        if isinstance(item, dict):
            if "start" in item and "end" in item:
                item.setdefault("range_tc", f"{_tc(float(item['start']))}–{_tc(float(item['end']))}")
            if "gap_start" in item and "gap_end" in item:
                item.setdefault(
                    "gap_range_tc",
                    f"{_tc(float(item['gap_start']))}–{_tc(float(item['gap_end']))}",
                )
    if args.json:
        _json_out(payload)
        return payload
    items = payload.get("items") or []
    track_label = "分离人声" if payload.get("track") == "vocals" else "原声"
    print(
        f"空洞扫描  {_tc(payload.get('from', 0))} → {_tc(payload.get('to', 0))}"
        f"  ·  音轨 {track_label}  ·  命中 {len(items)} 处"
    )
    if not items:
        print("未检出未覆盖语音空洞")
        return payload
    rows = []
    for idx, item in enumerate(items, start=1):
        rows.append(
            [
                str(idx),
                _tc(float(item.get("start") or 0)),
                _tc(float(item.get("end") or 0)),
                f"{float(item.get('dur') or 0):.1f}s",
                f"{_tc(float(item.get('gap_start') or 0))}–{_tc(float(item.get('gap_end') or 0))}",
                _db(item.get("raw_dbfs")),
                _db(item.get("vocals_dbfs")),
                f"{float(item.get('vad_mean') or 0):.2f}",
                f"{float(item.get('score') or 0):.2f}",
            ]
        )
    print(
        table(
            ["#", "开始", "结束", "时长", "所属间隙", "raw dBFS", "vocals dBFS", "VAD", "分数"],
            rows,
            max_widths=[4, 8, 8, 6, 15, 9, 11, 6, 6],
        )
    )
    large_gaps = payload.get("large_gaps") or []
    if large_gaps:
        print(f"\n长字幕空档（≥15s，共 {len(large_gaps)} 处）：")
        for g in large_gaps[:10]:
            print(
                f"  {g.get('range_tc')}  {g.get('dur')}s  raw={_db(g.get('raw_dbfs'))}  "
                f"only_b={g.get('only_b_count', 0)}条/{g.get('only_b_chars', 0)}字"
            )
    b_clusters = payload.get("only_b_clusters") or []
    if b_clusters:
        print(f"\n第二轨独有台词簇（共 {len(b_clusters)} 处）：")
        for cl in b_clusters[:10]:
            print(
                f"  {cl.get('range_tc')}  {cl.get('dur')}s  "
                f"b={cl.get('b_cue_count', 0)}条/{cl.get('b_char_count', 0)}字"
            )
    if payload.get("recommended_next"):
        print(f"\n建议下一步  {payload['recommended_next']}")
    return payload


def _redact_text_meta(text: str | None) -> int:
    return len(str(text or ""))


def cmd_probe(client: Client, args) -> dict:
    s0 = float(args.start)
    s1 = float(args.end)
    if s1 <= s0:
        raise CliError(f"时间窗不合法：--to ({s1}) 必须大于 --from ({s0})")

    want_grid = bool(args.grid)
    frame_count = int(args.frames or 0)
    if want_grid and frame_count <= 0:
        frame_count = 4

    sensitive = client.is_sensitive()
    if sensitive and (frame_count > 0 or want_grid):
        raise CliError(
            "敏感隔离模式（sensitive）下禁止导出供外部读取的画面帧，"
            f"请改用：kikusub local-llm vision --from {s0:.2f} --to {s1:.2f}"
        )

    metrics_query = urllib.parse.urlencode(
        {
            "from": f"{s0:.3f}",
            "to": f"{s1:.3f}",
            "step": f"{float(args.step):.3f}",
        }
    )
    metrics = client.get(f"/api/evidence/range/metrics?{metrics_query}", timeout=120)

    if sensitive:
        safe_cues = [
            {
                "i": c.get("i"),
                "start": c.get("start"),
                "end": c.get("end"),
                "start_tc": _tc(c.get("start") or 0.0),
                "end_tc": _tc(c.get("end") or 0.0),
                "char_count": _redact_text_meta(c.get("text")),
            }
            for c in (metrics.get("cues") or [])
        ]
        metrics = {
            **metrics,
            "mode": "sensitive",
            "redacted": True,
            "cues": safe_cues,
        }
    else:
        metrics = {
            **metrics,
            "cues": [
                {
                    **c,
                    "start_tc": _tc(c.get("start") or 0.0),
                    "end_tc": _tc(c.get("end") or 0.0),
                }
                for c in (metrics.get("cues") or [])
            ],
        }

    exports: dict = {}
    need_files = (frame_count > 0) or bool(args.audio)
    if need_files:
        if args.out:
            folder = Path(args.out).expanduser()
        else:
            folder = Path(tempfile.gettempdir()) / f"kikusub-probe-{s0:.2f}-{s1:.2f}"
        folder.mkdir(parents=True, exist_ok=True)
        exports["out_dir"] = str(folder)

        if frame_count > 0:
            f_query = urllib.parse.urlencode(
                {
                    "from": f"{s0:.3f}",
                    "to": f"{s1:.3f}",
                    "count": str(frame_count),
                    "grid": "1" if want_grid else "0",
                    "max_width": str(int(args.max_width)),
                }
            )
            if want_grid:
                raw_jpg, headers = client.get_raw(
                    f"/api/evidence/range/frames?{f_query}", timeout=120
                )
                grid_path = folder / "grid.jpg"
                grid_path.write_bytes(raw_jpg)
                exports["grid"] = str(grid_path)
                if headers.get("x-kikusub-grid"):
                    exports["grid_layout"] = headers["x-kikusub-grid"]
                if headers.get("x-kikusub-timestamps"):
                    exports["frame_timestamps"] = [
                        float(x) for x in headers["x-kikusub-timestamps"].split(",") if x
                    ]
            else:
                res = client.get(f"/api/evidence/range/frames?{f_query}", timeout=120)
                saved = []
                for frame in res.get("frames") or []:
                    idx = int(frame.get("i") or len(saved) + 1)
                    out_file = folder / f"frame-{idx:02d}.jpg"
                    out_file.write_bytes(base64.b64decode(frame.get("jpeg_base64") or ""))
                    saved.append({"i": idx, "at": frame.get("at"), "path": str(out_file)})
                exports["frames"] = saved

        if args.audio:
            a_query = urllib.parse.urlencode(
                {"from": f"{s0:.3f}", "to": f"{s1:.3f}", "track": "original"}
            )
            wav_bytes = client.get(f"/api/evidence/range/audio?{a_query}", raw=True, timeout=90)
            audio_path = folder / "audio-original.wav"
            audio_path.write_bytes(wav_bytes)
            exports["audio"] = str(audio_path)
            if metrics.get("vocals_cached"):
                try:
                    v_query = urllib.parse.urlencode(
                        {"from": f"{s0:.3f}", "to": f"{s1:.3f}", "track": "vocals"}
                    )
                    voc_bytes = client.get(
                        f"/api/evidence/range/audio?{v_query}", raw=True, timeout=90
                    )
                    voc_path = folder / "audio-vocals.wav"
                    voc_path.write_bytes(voc_bytes)
                    exports["vocals"] = str(voc_path)
                except CliError as exc:
                    exports["vocals_error"] = str(exc)

    probe_rng = _range_with_tc(
        float(metrics.get("from", s0)),
        float(metrics.get("to", s1)),
    )
    payload = {
        **metrics,
        "from_tc": probe_rng["start_tc"],
        "to_tc": probe_rng["end_tc"],
        "range_tc": probe_rng["range_tc"],
        "exports": exports,
    }
    if args.json:
        _json_out(payload)
        return payload

    print(
        f"区间探查  {_tc(payload.get('from', s0))} → {_tc(payload.get('to', s1))}"
        f"  ·  raw {_db(payload.get('raw_dbfs'))} dBFS"
        f"  ·  vocals {_db(payload.get('vocals_dbfs'))} dBFS"
        + ("  ·  [敏感脱敏]" if sensitive else "")
    )
    peaks = payload.get("peaks") or {}
    print(
        f"波形摘要  max={peaks.get('max', 0)}  mean={peaks.get('mean', 0)}"
        f"  bins={peaks.get('bins', 0)}  ·  重叠字幕 {payload.get('cue_indices') or []}"
    )
    bins = payload.get("bins") or []
    if bins:
        rows = [
            [
                f"{float(b['start']):.2f}–{float(b['end']):.2f}s",
                _db(b.get("raw_dbfs")),
                _db(b.get("vocals_dbfs")),
            ]
            for b in bins
        ]
        print(table(["时段", "raw dBFS", "vocals dBFS"], rows, max_widths=[16, 10, 11]))
    cues_in = payload.get("cues") or []
    if cues_in:
        print("重叠字幕:")
        for c in cues_in:
            if sensitive:
                print(
                    f"  #{c['i']}  {_tc(c['start'])}–{_tc(c['end'])}  "
                    f"[已脱敏 · {c.get('char_count', 0)}字]"
                )
            else:
                print(f"  #{c['i']}  {_tc(c['start'])}–{_tc(c['end'])}  {c.get('text') or ''}")
    if exports:
        if exports.get("grid"):
            print(f"网格图    {exports['grid']}")
        for f in exports.get("frames") or []:
            print(f"抽帧 #{f['i']}   {f['path']}  (@{f['at']}s)")
        if exports.get("audio"):
            print(f"原声音频  {exports['audio']}")
        if exports.get("vocals"):
            print(f"人声音频  {exports['vocals']}")
    return payload


def cmd_diff(client: Client, args) -> dict:
    sensitive = client.is_sensitive()
    params: dict[str, str] = {
        "diff": "1",
        "ignore_punct": "0" if args.strict_punct else "1",
        "scope": str(args.scope or "auto"),
    }
    if getattr(args, "chapter", ""):
        params["chapter"] = str(args.chapter).strip()
    if getattr(args, "from_time", None) is not None:
        params["start"] = f"{float(args.from_time):.3f}"
    if getattr(args, "to_time", None) is not None:
        params["end"] = f"{float(args.to_time):.3f}"
    if bool(getattr(args, "all_scopes", False)):
        params["all_scopes"] = "1"
    query = urllib.parse.urlencode(params)
    data = client.get(f"/api/alt-review?{query}", timeout=60)
    if not data.get("exists"):
        payload = {
            "exists": False,
            "total": 0,
            "items": [],
            **({"mode": "sensitive", "redacted": True} if sensitive else {}),
        }
        if args.json:
            _json_out(payload)
            return payload
        print("当前没有第二版字幕，无法执行双引擎差异比对。")
        return payload

    raw_rows = list(data.get("rows") or [])
    from_idx = max(1, int(args.start or 1))
    to_idx = int(args.end or 0)
    has_index_filter = from_idx > 1 or to_idx > 0
    if has_index_filter:
        upper = to_idx if to_idx > 0 else 10**9
        matched_times = [
            (float(r.get("start") or 0.0), float(r.get("end") or 0.0))
            for r in raw_rows
            if any(from_idx <= int(i) + 1 <= upper for i in (r.get("a_indices") or []))
        ]
        t_lo = min((t[0] for t in matched_times), default=None)
        t_hi = max((t[1] for t in matched_times), default=None)
        scoped: list[dict] = []
        for r in raw_rows:
            a_idxs = [int(i) + 1 for i in (r.get("a_indices") or [])]
            if a_idxs:
                if any(from_idx <= i <= upper for i in a_idxs):
                    scoped.append(r)
            elif t_lo is not None and t_hi is not None:
                st = float(r.get("start") or 0.0)
                if t_lo - 0.5 <= st <= t_hi + 0.5:
                    scoped.append(r)
        raw_rows = scoped

    allowed_kinds: set[str] | None = None
    if args.only_a or args.only_b:
        allowed_kinds = set()
        if args.only_a:
            allowed_kinds.add("only_a")
        if args.only_b:
            allowed_kinds.add("only_b")

    include_kana_only = bool(getattr(args, "include_kana_only", False))
    filtered: list[dict] = []
    for row in raw_rows:
        kind = str(row.get("kind") or "")
        if allowed_kinds is not None:
            if kind not in allowed_kinds:
                continue
        elif not args.all and kind == "same":
            continue
        if args.low_sim is not None:
            if kind == "same":
                continue
            if row.get("kana_only"):
                if not include_kana_only:
                    continue
            elif float(row.get("ratio") or 0.0) > float(args.low_sim):
                continue
        filtered.append(row)

    filtered.sort(key=lambda r: (float(r.get("ratio") or 0.0), float(r.get("start") or 0.0)))
    total_matched = len(filtered)
    if args.limit and int(args.limit) > 0:
        filtered = filtered[: int(args.limit)]

    items: list[dict] = []
    for row in filtered:
        a_idxs = [int(i) + 1 for i in (row.get("a_indices") or [])]
        b_idxs = [int(i) + 1 for i in (row.get("b_indices") or [])]
        a_text = str(row.get("a_text") or "")
        b_text = str(row.get("b_text") or "")
        item = {
            "kind": row.get("kind"),
            "a_index": a_idxs[0] if a_idxs else None,
            "b_index": b_idxs[0] if b_idxs else None,
            "a_indices": a_idxs,
            "b_indices": b_idxs,
            "start": row.get("start"),
            "end": row.get("end"),
            "ratio": row.get("ratio"),
        }
        if row.get("kana_only"):
            item["kana_only"] = True
        if sensitive:
            item["a_char_count"] = _redact_text_meta(a_text)
            item["b_char_count"] = _redact_text_meta(b_text)
        else:
            item["a_text"] = a_text
            item["b_text"] = b_text
        items.append(item)

    payload = {
        "exists": True,
        "engine": data.get("engine") or "",
        "scope": data.get("scope"),
        "stats": data.get("stats"),
        "total": total_matched,
        "shown": len(items),
        "items": items,
        **({"mode": "sensitive", "redacted": True} if sensitive else {}),
    }
    if args.json:
        _json_out(payload)
        return payload

    stats = payload.get("stats") or {}
    print(
        f"双引擎差异  B={payload['engine'] or '—'}  ·  匹配 {total_matched} 条"
        f"（diff {stats.get('diff', 0)} / only_a {stats.get('only_a', 0)} / only_b {stats.get('only_b', 0)}）"
        + ("  ·  [敏感脱敏]" if sensitive else "")
    )
    if not items:
        print("没有符合条件的差异条目")
        return payload

    rows_tbl = []
    for item in items:
        a_col = (
            f"[{item['a_char_count']}字]"
            if sensitive
            else (item.get("a_text") or "—")
        )
        b_col = (
            f"[{item['b_char_count']}字]"
            if sensitive
            else (item.get("b_text") or "—")
        )
        rows_tbl.append(
            [
                str(item["a_index"] or "—"),
                _tc(float(item.get("start") or 0)),
                str(item.get("kind") or "—"),
                f"{float(item.get('ratio') or 0):.2f}",
                a_col,
                b_col,
            ]
        )
    print(
        table(
            ["A#", "时间", "类型", "相似度", "主稿 A", "第二版 B"],
            rows_tbl,
            max_widths=[6, 8, 8, 6, 36, 36],
        )
    )
    return payload


def cmd_diag_bundle(client: Client, args) -> dict:
    """一键诊断包：把日志 / 环境 / 工程结构打成一个 zip 交给 AI 或开发者。

    默认包含日志（片名会出现在里面，但 home 路径与本机用户名已脱敏）；
    `--sensitive` 额外把媒体名替换成 `<media:sha1前8位>`，`--no-logs` 直接不带日志。
    """
    action = getattr(args, "diag_action", "bundle") or "bundle"

    if action == "list":
        payload = client.get("/api/diagnostics/bundle")
        if args.json:
            _json_out(payload)
            return payload
        items = payload.get("bundles") or []
        if not items:
            print(
                f"还没有诊断包  ·  目录 {payload.get('dir')}"
                f"  ·  最多保留 {payload.get('keep')} 份"
            )
            return payload
        print(f"诊断包目录  {payload.get('dir')}  ·  最多保留 {payload.get('keep')} 份")
        for item in items:
            print(f"  {item['name']}  {item['bytes'] / 1048576:.2f} MB")
        return payload

    payload = client.post(
        "/api/diagnostics/bundle",
        {"sensitive": bool(getattr(args, "sensitive", False)), "include_logs": not args.no_logs},
    )
    path = str(payload.get("path") or "")
    out_dir = str(getattr(args, "out", "") or "").strip()
    if out_dir and path:
        target_dir = Path(out_dir).expanduser()
        target_dir.mkdir(parents=True, exist_ok=True)
        target = target_dir / Path(path).name
        try:
            shutil.copy2(path, target)
        except OSError as exc:
            raise CliError(f"复制诊断包到 {target_dir} 失败：{exc}") from exc
        payload["path"] = str(target)
        path = str(target)

    if args.json:
        _json_out(payload)
        return payload

    redactions = payload.get("redactions") or {}
    print(
        f"诊断包  {path}\n"
        f"  {payload.get('bytes', 0) / 1048576:.2f} MB  ·  {payload.get('entries', 0)} 个文件"
        f"  ·  脱敏 paths={redactions.get('paths', 0)} secrets={redactions.get('secrets', 0)}"
        f" values={redactions.get('values', 0)}"
    )
    if payload.get("truncated"):
        print(f"  已裁剪：{', '.join(payload['truncated'])}")
    print("  含 README.txt 与 manifest.json（每个成员的 sha256）；不含字幕正文与密钥。")
    return payload


def cmd_status(client: Client, args) -> dict:
    payload = client.get("/api/proposals/status")
    workspace = None
    try:
        workspace = client.get("/api/workspace/status")
    except CliError:
        workspace = None
    if workspace is not None:
        payload = {**payload, "workspace": workspace}
    if args.json:
        _json_out(payload)
        return payload
    if workspace is not None:
        print(
            f"工作区版本  r{workspace.get('workspace_revision', 0)}  ·  模式 {workspace.get('mode', 'standard')}"
            f"  ·  字幕 {workspace.get('cue_count', 0)} 条"
        )
        tr_map = workspace.get("translations") or {}
        for lang, info in tr_map.items():
            print(
                f"译文轨[{lang}]  已译 {info.get('translated', 0)}/{info.get('total', 0)}"
                f"  ·  缺译 {info.get('missing', 0)}  ·  过期 {info.get('stale', 0)}"
            )
        act = workspace.get("agent_activity")
        if isinstance(act, dict) and act.get("label"):
            print(f"最近动态    [{act.get('source') or 'cli'}] {act['label']}")
    print(f"提案版本  {payload.get('revision') or '—'}")
    for item in payload.get("items") or []:
        print(f"  {item['kind']:<10} {item.get('lang') or '':<8} {item['path']}")
    return payload


def cmd_mode(client: Client, args) -> dict:
    target = getattr(args, "target", None)
    if target:
        payload = client.post(
            "/api/session/mode",
            {"mode": target, "remember": not bool(getattr(args, "no_remember", False))},
        )
    else:
        payload = client.get("/api/session/mode")
    if args.json:
        _json_out(payload)
        return payload
    mode = payload.get("mode") or "standard"
    desc = "敏感零泄露隔离" if mode == "sensitive" else "常规模式"
    rem = "已按影片记忆" if payload.get("remembered") else "仅本次会话"
    print(f"安全模式  {mode}（{desc} · {rem}）")
    return payload


def cmd_checkpoint(client: Client, args) -> dict:
    label = str(args.label or "").strip()
    if not label:
        raise CliError("检查点说明不能为空")
    snap = auto_checkpoint(client, label, enabled=True) or {}
    payload = {
        "label": label,
        "count": snap.get("count", 0),
        "can_undo": bool(snap.get("can_undo")),
        "can_redo": bool(snap.get("can_redo")),
        "undo_label": snap.get("undo_label") or "",
        "redo_label": snap.get("redo_label") or "",
    }
    if args.json:
        _json_out(payload)
        return payload
    print(f"已打检查点  {label}（{payload['count']} 条字幕，可用 kikusub undo 或 ⌘Z 撤回）")
    return payload


def cmd_undo(client: Client, args) -> dict:
    snap = client.post("/api/cues/undo", {})
    payload = {
        "undone": snap.get("undone") or "",
        "count": snap.get("count", 0),
        "can_undo": bool(snap.get("can_undo")),
        "can_redo": bool(snap.get("can_redo")),
        "undo_label": snap.get("undo_label") or "",
        "redo_label": snap.get("redo_label") or "",
    }
    if args.json:
        _json_out(payload)
        return payload
    print(f"已撤回  {payload['undone']}（当前 {payload['count']} 条字幕）")
    return payload


def cmd_redo(client: Client, args) -> dict:
    snap = client.post("/api/cues/redo", {})
    payload = {
        "redone": snap.get("redone") or "",
        "count": snap.get("count", 0),
        "can_undo": bool(snap.get("can_undo")),
        "can_redo": bool(snap.get("can_redo")),
        "undo_label": snap.get("undo_label") or "",
        "redo_label": snap.get("redo_label") or "",
    }
    if args.json:
        _json_out(payload)
        return payload
    print(f"已重做  {payload['redone']}（当前 {payload['count']} 条字幕）")
    return payload


def cmd_history(client: Client, args) -> dict:
    jump_id = getattr(args, "jump", None)
    if jump_id is not None:
        snap = client.post("/api/cues/history/jump", {"index": int(jump_id)})
        payload = {
            "jumped_to": int(jump_id),
            "label": snap.get("label") or "",
            "count": snap.get("count", 0),
            "can_undo": bool(snap.get("can_undo")),
            "can_redo": bool(snap.get("can_redo")),
        }
        if args.json:
            _json_out(payload)
            return payload
        print(f"已跳转至历史 #{payload['jumped_to']}  {payload['label']}（{payload['count']} 条字幕）")
        return payload

    data = client.get("/api/cues/history")
    items = list(data.get("items") or [])
    limit = int(getattr(args, "limit", 0) or 0)
    shown = items[-limit:] if limit > 0 else items
    payload = {**data, "items": shown, "total": len(items)}
    if args.json:
        _json_out(payload)
        return payload
    if not shown:
        print("历史为空")
        return payload
    state_labels = {"current": "当前", "past": "可撤回", "undone": "已撤回"}
    rows = [
        [
            str(item.get("id", "")),
            state_labels.get(str(item.get("state") or ""), str(item.get("state") or "")),
            str(item.get("cue_count", 0)),
            str(item.get("label") or ""),
        ]
        for item in shown
    ]
    print(table(["#", "状态", "条数", "操作说明"], rows, max_widths=[4, 8, 6, 56]))
    return payload


def _parse_indices_spec(spec: str | None) -> list[int]:
    """解析逗号/空格/区间格式的 1 基条号列表（如 ``1,5,10-14``）。"""
    if not spec:
        return []
    out: list[int] = []
    for raw in str(spec).replace(",", " ").split():
        tok = raw.strip()
        if not tok:
            continue
        if "-" in tok:
            parts = tok.split("-", 1)
            try:
                lo, hi = int(parts[0]), int(parts[1])
            except ValueError as exc:
                raise CliError(f"不合法的条号区间：{tok}") from exc
            if lo < 1 or hi < lo:
                raise CliError(f"不合法的条号区间：{tok}")
            out.extend(range(lo, hi + 1))
        else:
            try:
                val = int(tok)
            except ValueError as exc:
                raise CliError(f"不合法的条号：{tok}") from exc
            if val < 1:
                raise CliError(f"条号必须 >= 1：{tok}")
            out.append(val)
    return sorted(set(out))


def cmd_diag(client: Client, args) -> dict:
    if bool(getattr(args, "list_runs", False)):
        limit = max(1, int(getattr(args, "limit", 20) or 20))
        payload = client.get(f"/api/diagnostics/runs?limit={limit}", timeout=15)
        if args.json:
            _json_out(payload)
            return payload
        runs = payload.get("runs") or []
        print(f"Agent 运行诊断场次  共 {payload.get('total_runs', 0)} 场  ·  目录 {payload.get('root')}")
        for r in runs:
            scope_tag = f"  scope={r['scope_label']}" if r.get("scope_label") else ""
            print(
                f"  {r.get('name')}  [{r.get('mode')}]{scope_tag}  events={r.get('event_count', 0)}"
                f"  wall={r.get('wall_s', 0)}s  alerts={r.get('anomaly_count', 0)}"
            )
        return payload

    run_name = str(getattr(args, "run", "latest") or "latest").strip()
    include_events = bool(getattr(args, "events", False))
    day_aggregate = bool(getattr(args, "day", False))
    max_events = max(1, int(getattr(args, "max_events", 120) or 120))
    q_dict: dict[str, str] = {
        "events": "1" if include_events else "0",
        "max_events": str(max_events),
    }
    if day_aggregate:
        q_dict["day"] = "1"
    query = urllib.parse.urlencode(q_dict)
    payload = client.get(f"/api/diagnostics/runs/{urllib.parse.quote(run_name, safe='')}?{query}", timeout=30)
    digest = payload.get("digest") or {}
    if bool(getattr(args, "anomalies", False)):
        out = {
            "run_name": digest.get("run_name"),
            "anomaly_count": digest.get("anomaly_count", 0),
            "anomalies": digest.get("anomalies") or [],
        }
        if args.json:
            _json_out(out)
            return out
        print(f"告警清单 · {out['run_name']}（共 {out['anomaly_count']} 条）")
        for a in out["anomalies"]:
            print(f"  [{str(a.get('severity', 'info')).upper()}] {a.get('code')}: {a.get('detail')}")
        if not out["anomalies"]:
            print("  （无告警）")
        return out

    if args.json:
        out_json = {"digest": digest}
        if include_events:
            out_json["events"] = payload.get("events") or []
        _json_out(out_json)
        return out_json

    print(payload.get("summary_md") or "")
    return payload


def cmd_local_llm(client: Client, args) -> dict:
    action = str(getattr(args, "local_llm_action", "") or "").strip()
    base_url = str(getattr(args, "base_url", "") or "").strip()
    model = str(getattr(args, "model", "") or "").strip()

    if action == "cancel":
        payload = client.post("/api/ai/local-batch/cancel", {}, timeout=15)
        if args.json:
            _json_out(payload)
            return payload
        if payload.get("cancelled"):
            print(
                f"已发送取消信号  {payload.get('kind')}（{payload.get('stage') or '进行中'}，"
                f"已完成 {payload.get('done_batches', 0)}/{payload.get('total_batches', 0)} 批）"
            )
        else:
            print("当前没有正在运行的本地短批任务")
        return payload

    if action == "status":
        params: dict[str, str] = {}
        if base_url:
            params["base_url"] = base_url
        if model:
            params["model"] = model
        query = f"?{urllib.parse.urlencode(params)}" if params else ""
        payload = client.get(f"/api/ai/local-model/status{query}", timeout=15)
        if args.json:
            _json_out(payload)
            return payload
        if not payload.get("available"):
            reason = payload.get("error") or payload.get("reason") or "不可用"
            print(f"本地模型  不可用（{reason}）")
            return payload
        state = "已加载" if payload.get("loaded") else "未加载"
        ctx = payload.get("context_length")
        max_ctx = payload.get("max_context_length")
        ctx_str = f"context={ctx}" if ctx else "context=—"
        if max_ctx:
            ctx_str += f" / max={max_ctx}"
        vis = payload.get("vision")
        vis_str = "视觉=支持" if vis is True else ("视觉=不支持（缺 mmproj）" if vis is False else "视觉=未知")
        print(f"本地模型  {payload.get('model') or '—'}  ·  {state}  ·  {ctx_str}  ·  {vis_str}")
        return payload

    if action == "traces":
        limit = max(1, int(getattr(args, "limit", 30) or 30))
        payload = client.get(f"/api/ai/local-traces?limit={limit}", timeout=15)
        if args.json:
            _json_out(payload)
            return payload
        print(
            f"本地模型交互留痕  共 {payload.get('total_sessions', 0)} 个场次  ·  总览页 {payload.get('index_html') or '—'}"
        )
        for sess in payload.get("sessions") or []:
            print(f"  {sess.get('name')}  ({sess.get('count', 0)} 次调用)  {sess.get('html_path')}")
        return payload

    if action == "load":
        body: dict = {"context": int(args.context)}
        if base_url:
            body["base_url"] = base_url
        if model:
            body["model"] = model
        payload = client.post("/api/ai/local-model/load", body, timeout=240)
        if args.json:
            _json_out(payload)
            return payload
        verb = "已重载" if payload.get("reloaded") else "已在目标档位（无需重载）"
        extra = ""
        if payload.get("load_time_seconds") is not None:
            extra = f" · {float(payload['load_time_seconds']):.1f}s"
        print(
            f"本地模型  {payload.get('model') or '—'}  ·  {verb}  ·  context={payload.get('context_length')}{extra}"
        )
        return payload

    if action == "vision":
        start = float(args.start)
        end = float(args.end)
        if end <= start:
            raise CliError(f"时间区间不合法：{start} – {end}")
        body = {
            "start": start,
            "end": end,
            "frames": int(args.frames),
            "question_kind": str(args.kind or "speech_check"),
            "max_width": int(args.max_width),
            "ensure_context": bool(getattr(args, "ensure_context", False)),
        }
        if base_url:
            body["base_url"] = base_url
        if model:
            body["model"] = model
        payload = client.post("/api/ai/local-vision", body, timeout=180)
        if args.json:
            _json_out(payload)
            return payload
        print(
            f"本地视觉  {_tc(start)}–{_tc(end)}（{payload.get('frames', 0)} 帧 · {payload.get('question_kind')}）"
            f"  ·  模型 {payload.get('model') or '—'}  ·  {payload.get('elapsed_ms', 0)}ms"
        )
        print(
            f"  mouth_moving={payload.get('mouth_moving')}  "
            f"speech_likely={payload.get('speech_likely')}  "
            f"scene_changed={payload.get('scene_changed')}  "
            f"speaker_switched={payload.get('speaker_switched')}  "
            f"confidence={payload.get('confidence')}"
        )
        if payload.get("has_onscreen_text"):
            frames_hint = payload.get("text_frames") or []
            frames_note = f"  text_frames={frames_hint}" if frames_hint else ""
            if payload.get("sensitive") or not payload.get("onscreen_text"):
                print(f"  onscreen_text=（敏感模式已脱敏）{frames_note}")
            else:
                print(f"  onscreen_text={payload.get('onscreen_text')}{frames_note}")
        if payload.get("ocr_recommended"):
            print(
                f"  ocr_recommended=True  →  kikusub local-llm vision-ocr "
                f"--from {_tc(start)} --to {_tc(end)} --apply"
            )
        return payload

    if action == "vision-ocr":
        start = float(args.start)
        end = float(args.end)
        if end <= start:
            raise CliError(f"时间区间不合法：{start} – {end}")
        body = {
            "start": start,
            "end": end,
            "apply": bool(getattr(args, "apply", False)),
            "prefix": str(getattr(args, "prefix", "") or ""),
            "max_vlm_calls": int(getattr(args, "max_vlm_calls", 6)),
            "max_edge": int(getattr(args, "max_edge", 1280)),
            "step_s": float(getattr(args, "step_s", 0.5)),
            "resolve_handoff": not bool(getattr(args, "no_resolve_handoff", False)),
            "handoff_id": str(getattr(args, "handoff_id", "") or ""),
            "ensure_context": bool(getattr(args, "ensure_context", False)),
        }
        if base_url:
            body["base_url"] = base_url
        if model:
            body["model"] = model
        payload = client.post("/api/ai/local-vision/ocr", body, timeout=300)
        redacted = bool(payload.get("redacted") or payload.get("sensitive"))
        if redacted and isinstance(payload.get("segments"), list):
            # 纵深防御：敏感模式下 CLI 侧也绝不向外输出 text / lines 字段
            safe_segs = []
            for seg in payload["segments"]:
                if isinstance(seg, dict):
                    safe_segs.append(
                        {k: v for k, v in seg.items() if k not in ("text", "lines", "raw_text")}
                    )
            payload = {**payload, "segments": safe_segs}
        if args.json:
            _json_out(payload)
            return payload
        applied_tag = f"已入轨 {payload.get('inserted', 0)} 条" if payload.get("applied") else "仅预览（未写入）"
        print(
            f"视觉画面文字  {_tc(start)}–{_tc(end)}（{payload.get('mode') or '—'} · "
            f"发现 {payload.get('found', 0)} 条 · {applied_tag} · "
            f"VLM {payload.get('vlm_calls', 0)} 次 · {payload.get('elapsed_ms', 0)}ms）"
        )
        if payload.get("handoff_resolved"):
            print(f"  已自动消化人耳交接：{payload.get('handoff_resolved')} 项")
        for seg in payload.get("segments") or []:
            tc_label = seg.get("range_tc") or f"{_tc(float(seg.get('start', 0)))}–{_tc(float(seg.get('end', 0)))}"
            idx_tag = f"  #{seg['cue_index']}" if seg.get("cue_index") else ""
            meta_tag = f"[{seg.get('text_kind', 'none')}/{seg.get('language', 'unknown')}]"
            if redacted:
                print(
                    f"  {tc_label}{idx_tag}  {meta_tag}  "
                    f"{seg.get('char_count', 0)} 字 / {seg.get('line_count', 0)} 行  "
                    f"conf={seg.get('confidence', 0)}  [敏感模式已脱敏]"
                )
            else:
                print(f"  {tc_label}{idx_tag}  {meta_tag}  {seg.get('text', '')}")
        return payload

    if action == "arbitrate":
        indices = [int(i) for i in (args.indices or [])]
        if not indices:
            raise CliError("至少提供一个字幕条号")
        body = {
            "kind": "arbitrate",
            "indices": indices,
            "lang": str(args.lang or "ja"),
            "hint": str(getattr(args, "hint", "") or ""),
            "dual": True,
            "auto_apply": bool(getattr(args, "apply", False)),
            "checkpoint_label": str(getattr(args, "label", "") or ""),
            "chapter": str(getattr(args, "chapter", "") or "").strip(),
            "all_scopes": bool(getattr(args, "all_scopes", False)),
            "force_overwrite": bool(getattr(args, "force_overwrite", False)),
        }
        if getattr(args, "from_time", None) is not None:
            body["from_time"] = float(args.from_time)
        if getattr(args, "to_time", None) is not None:
            body["to_time"] = float(args.to_time)
        if getattr(args, "context", None) is not None:
            body["context"] = int(args.context)
        if base_url:
            body["base_url"] = base_url
        if model:
            body["model"] = model
        payload = client.post("/api/ai/local-batch", body, timeout=JOB_TIMEOUT)
        if args.json:
            _json_out(payload)
            return payload
        applied_tag = "已应用" if payload.get("applied") else "仅预览（未写入）"
        print(
            f"本地仲裁  共 {payload.get('total_items', 0)} 条 · 变动 {payload.get('changed', 0)} 条 · "
            f"context={payload.get('context_length')} · {applied_tag} · {payload.get('elapsed_ms', 0)}ms"
        )
        redacted = bool(payload.get("redacted") or payload.get("sensitive"))
        for row in payload.get("items") or []:
            if redacted:
                print(
                    f"  #{row.get('i')}  changed={row.get('changed')}  "
                    f"chars={row.get('char_count_before', 0)}→{row.get('char_count_after', 0)}  [敏感模式已脱敏]"
                )
            else:
                flag = "✎" if row.get("changed") else "="
                note = f"（{row['note']}）" if row.get("note") else ""
                print(f"  #{row.get('i')} {flag} {row.get('after', '')}{note}")
        return payload

    if action in ("polish", "translate", "anomaly-scan", "structure"):
        kind = "anomaly_scan" if action == "anomaly-scan" else action
        default_bs = 18 if kind == "structure" else (15 if kind == "anomaly_scan" else 12)
        body = {
            "kind": kind,
            "from_index": getattr(args, "start", None),
            "to_index": getattr(args, "end", None),
            "chapter": str(getattr(args, "chapter", "") or "").strip(),
            "all_scopes": bool(getattr(args, "all_scopes", False)),
            "force_overwrite": bool(getattr(args, "force_overwrite", False)),
            "batch_size": int(getattr(args, "batch_size", default_bs) or default_bs),
            "save_proposal": not bool(getattr(args, "no_save", False)),
            "auto_apply": bool(getattr(args, "apply", False)),
            "save_partial_on_cancel": not bool(getattr(args, "no_partial_save", False)),
            "checkpoint_label": str(getattr(args, "label", "") or ""),
        }
        if getattr(args, "from_time", None) is not None:
            body["from_time"] = float(args.from_time)
        if getattr(args, "to_time", None) is not None:
            body["to_time"] = float(args.to_time)
        if getattr(args, "context", None) is not None:
            body["context"] = int(args.context)
        parsed_indices = _parse_indices_spec(getattr(args, "indices", None))
        if parsed_indices:
            body["indices"] = parsed_indices
        if kind == "polish":
            body["lang"] = str(getattr(args, "lang", "ja") or "ja")
            body["dual"] = bool(getattr(args, "dual", False))
            if bool(getattr(args, "from_anomalies", False)):
                body["from_anomalies"] = True
        elif kind == "translate":
            body["dst_lang"] = str(getattr(args, "lang", "") or "")
            body["lang"] = str(getattr(args, "src_lang", "ja") or "ja")
            if bool(getattr(args, "only_missing", False)):
                body["only_missing"] = True
            if bool(getattr(args, "only_stale", False)):
                body["only_stale"] = True
        elif kind == "structure":
            body["lang"] = str(getattr(args, "lang", "ja") or "ja")
            if bool(getattr(args, "full", False)):
                body["scan_all"] = True
        if base_url:
            body["base_url"] = base_url
        if model:
            body["model"] = model
        payload = client.post("/api/ai/local-batch", body, timeout=JOB_TIMEOUT)
        out_file = str(getattr(args, "out", "") or "").strip()
        if out_file:
            Path(out_file).expanduser().write_text(
                json.dumps(payload, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
            )
        if args.json:
            _json_out(payload)
            return payload
        span = payload.get("range") or {}
        span_str = f"第 {span.get('from', 1)}–{span.get('to', '?')} 条"
        if payload.get("skipped"):
            print(f"本地短批 {kind}  {span_str} · 无需处理（{payload.get('reason') or 'skipped'}）")
            return payload
        reloaded_str = "已重载" if payload.get("reloaded") else "复用已载实例"
        cancel_str = " · [已中断]" if payload.get("cancelled") else ""
        if kind == "anomaly_scan":
            anomalies = payload.get("anomalies") or []
            print(
                f"本地异常巡检  {span_str} · {payload.get('batch_count', 0)} 批 · "
                f"context={payload.get('context_length')}（{reloaded_str}）· "
                f"检出 {len(anomalies)} 处{cancel_str} · {payload.get('elapsed_ms', 0)}ms"
            )
            for item in anomalies:
                print(f"  #{item.get('i')}  [{item.get('severity')}] {item.get('kind')}")
            return payload
        if kind == "structure":
            ops = payload.get("ops") or []
            applied_str = "已自动应用（可 undo）" if payload.get("applied") else "仅预览（未写入）"
            print(
                f"本地结构整理  {span_str} · {payload.get('completed_batches', payload.get('batch_count', 0))}/{payload.get('batch_count', 0)} 窗 · "
                f"操作 {len(ops)} 项（{payload.get('input_count', 0)}→{payload.get('output_count', 0)} 条）· "
                f"context={payload.get('context_length')}（{reloaded_str}）· "
                f"{applied_str}{cancel_str} · {payload.get('elapsed_ms', 0)}ms"
            )
            redacted = bool(payload.get("redacted") or payload.get("sensitive"))
            for op in ops:
                if redacted:
                    print(
                        f"  {op.get('index_label')}  [{op.get('op')}]  "
                        f"chars={op.get('char_count_before', 0)}→{op.get('char_count_after', 0)}  [敏感模式已脱敏]"
                    )
                else:
                    reason = f"（{op.get('reason')}）" if op.get("reason") else ""
                    print(f"  {op.get('index_label')}  [{op.get('op')}]  {op.get('after') or '—'}{reason}")
            if payload.get("proposal_path"):
                print(f"  结构提案  {payload['proposal_path']}")
            if payload.get("trace_html"):
                print(f"  交互回放  {payload['trace_html']}")
            return payload
        applied_str = "已自动应用（可 undo）" if payload.get("applied") else "已保存提案（未应用）"
        print(
            f"本地短批 {kind}  {span_str} · {payload.get('completed_batches', payload.get('batch_count', 0))}/{payload.get('batch_count', 0)} 批 · "
            f"变动 {payload.get('changed', 0)}/{payload.get('total_items', 0)} 条 · "
            f"context={payload.get('context_length')}（{reloaded_str}）· "
            f"{applied_str}{cancel_str} · {payload.get('elapsed_ms', 0)}ms"
        )
        if payload.get("proposal_path"):
            print(f"  提案文件  {payload['proposal_path']}")
        if payload.get("trace_html"):
            print(f"  交互回放  {payload['trace_html']}")
        return payload

    raise CliError(f"未知的 local-llm 子命令：{action}")


def cmd_structure_check(client: Client, args) -> dict:
    params: dict[str, str] = {}
    if getattr(args, "chapter", ""):
        params["chapter"] = str(args.chapter).strip()
    if getattr(args, "from_time", None) is not None:
        params["start"] = f"{float(args.from_time):.3f}"
    if getattr(args, "to_time", None) is not None:
        params["end"] = f"{float(args.to_time):.3f}"
    if getattr(args, "start", None) is not None:
        params["from_index"] = str(int(args.start))
    if getattr(args, "end", None) is not None:
        params["to_index"] = str(int(args.end))
    if bool(getattr(args, "all_scopes", False)):
        params["all_scopes"] = "1"
    if getattr(args, "batch_size", None) is not None:
        params["batch_size"] = str(int(args.batch_size))
    query = f"?{urllib.parse.urlencode(params)}" if params else ""
    payload = client.get(f"/api/ai/structure/check{query}", timeout=30)
    if args.json:
        _json_out(payload)
        return payload
    span = payload.get("range") or {}
    counts = payload.get("counts") or {}
    print(
        f"结构快速体检  第 {span.get('from', 0)}–{span.get('to', 0)} 条（共 {payload.get('total_cues', 0)} 条）· "
        f"检出 {payload.get('issue_count', 0)} 处"
        f"（zero_gap_fragment={counts.get('zero_gap_fragment', 0)}, "
        f"adjacent_dup={counts.get('adjacent_dup', 0)}, "
        f"sliver_cue={counts.get('sliver_cue', 0)}）"
    )
    issues = payload.get("issues") or []
    if not issues:
        print("未检出可疑结构碎片，可直接跳过 local-llm structure。")
        return payload
    rows = []
    for item in issues:
        idxs = item.get("indices") or []
        idx_str = f"#{idxs[0]}–#{idxs[-1]}" if len(idxs) > 1 else f"#{idxs[0]}"
        gap_v = item.get("gap")
        gap_str = f"{float(gap_v):.3f}s" if gap_v is not None else "—"
        rows.append(
            [
                idx_str,
                str(item.get("kind") or ""),
                str(item.get("reason_code") or ""),
                f"{float(item.get('duration') or 0):.2f}s",
                gap_str,
                ",".join(str(c) for c in (item.get("char_counts") or [])),
            ]
        )
    print(table(["条号", "类型", "原因码", "时长", "间隙", "字数"], rows))
    return payload


def cmd_clean_punct(client: Client, args) -> dict:
    if bool(getattr(args, "dry_run", False)) and bool(getattr(args, "apply", False)):
        raise CliError("--dry-run 与 --apply 不能同时使用")
    dry_run = not bool(getattr(args, "apply", False))
    body: dict = {
        "chapter": str(getattr(args, "chapter", "") or "").strip(),
        "start": getattr(args, "from_time", None),
        "end": getattr(args, "to_time", None),
        "from_index": getattr(args, "start", None),
        "to_index": getattr(args, "end", None),
        "all_scopes": bool(getattr(args, "all_scopes", False)),
        "tracks": str(getattr(args, "tracks", "both") or "both").strip(),
        "lang": str(getattr(args, "lang", "") or "").strip(),
        "mid": str(getattr(args, "mid", "delete") or "delete").strip(),
        "ellipsis": str(getattr(args, "ellipsis", "trailing") or "trailing").strip(),
        "target_ellipsis": str(getattr(args, "target_ellipsis", "trailing") or "trailing").strip(),
        "target_pause": str(getattr(args, "pause", "half") or "half").strip(),
        "target_collapse": not bool(getattr(args, "no_collapse", False)),
        "flatten_newlines": bool(getattr(args, "flatten_newlines", False)),
        "skip_long_cards": not bool(getattr(args, "include_long_cards", False)),
        "dry_run": dry_run,
        "label": str(getattr(args, "label", "") or "").strip(),
    }
    payload = client.post("/api/cues/clean-punct", body, timeout=60)
    if args.json:
        _json_out(payload)
        return payload

    span = payload.get("range") or {}
    mode_tag = "已应用" if payload.get("applied") else ("预览" if payload.get("dry_run") else "无变化")
    print(
        f"标点清理（{mode_tag}）  第 {span.get('from', 1)}–{span.get('to', '?')} 条"
        f"（共 {payload.get('total_in_scope', 0)} 条）· tracks={payload.get('tracks')}"
    )
    print(
        f"  变动    原文 {payload.get('changed_source', 0)} 条 · 译文 {payload.get('changed_target', 0)} 条"
        f"  （行尾 {payload.get('end_marks', 0)} 处 · 句中 {payload.get('mid_marks', 0)} 处 · 跳过 {payload.get('skipped', 0)} 条）"
    )
    if payload.get("lang"):
        print(
            f"  译文轨  {payload['lang']} · pause={payload.get('options', {}).get('target_pause', 'half')}"
            f" · stale={payload.get('stale_count', 0)}"
        )
    if payload.get("applied"):
        print(f"  历史    {payload.get('label') or '已写入统一历史栈'}（kikusub undo 可一步撤回）")
    elif payload.get("dry_run") and (
        payload.get("changed_source", 0) or payload.get("changed_target", 0)
    ):
        print("  提示    当前为预览模式，加 --apply 写入工作区。")
    if not payload.get("redacted"):
        samples = payload.get("samples") or []
        if samples:
            rows = [
                [
                    f"#{s.get('index')}",
                    "原文" if s.get("track") == "source" else "译文",
                    str(s.get("before") or ""),
                    str(s.get("after") or ""),
                ]
                for s in samples[:8]
            ]
            print(table(["条号", "轨道", "清理前", "清理后"], rows))
    return payload


def cmd_clean_fillers(client: Client, args) -> dict:
    """句首语气词清理：未传 `--apply` 即预览，`--indices` 只应用勾选的条号。

    语义与 `cmd_clean_punct` 五条一致：预览 = 「dry_run 走同一个内核函数」；`--apply`
    一步压入统一历史；sensitive 模式只回统计与命中数、不回正文；`--indices` 与
    「作用域锁」可以叠加（作用域先夹一遍，再看条号）。
    """
    if bool(getattr(args, "dry_run", False)) and bool(getattr(args, "apply", False)):
        raise CliError("--dry-run 与 --apply 不能同时使用")
    dry_run = not bool(getattr(args, "apply", False))
    sensitive = client.is_sensitive()

    indices: list[int] | None = None
    spec = str(getattr(args, "indices", "") or "").strip()
    if spec:
        # CLI 的条号是 1 基（用户看到的那一列），接口收的是 0 基下标。
        indices = [value - 1 for value in _parse_indices_spec(spec)]
        if not indices:
            raise CliError(f"--indices 没有解析出任何条号：{spec}")

    body: dict = {
        "chapter": str(getattr(args, "chapter", "") or "").strip(),
        "start": getattr(args, "from_time", None),
        "end": getattr(args, "to_time", None),
        "from_index": getattr(args, "start", None),
        "to_index": getattr(args, "end", None),
        "all_scopes": bool(getattr(args, "all_scopes", False)),
        "tier": str(getattr(args, "tier", "safe") or "safe").strip(),
        "dry_run": dry_run,
        "label": str(getattr(args, "label", "") or "").strip(),
    }
    if indices is not None:
        body["indices"] = indices

    payload = client.post("/api/cues/clean-fillers", body, timeout=60)
    if args.json:
        _json_out(_filler_cli_payload(payload, sensitive=sensitive, cli_indices=indices))
        return payload

    span = payload.get("range") or {}
    hits = payload.get("changed") or []
    applied = payload.get("applied_indices") or []
    mode_tag = "已应用" if payload.get("applied") else ("预览" if payload.get("dry_run") else "无变化")
    print(
        f"句首语气词（{mode_tag}）  第 {span.get('from', 1)}–{span.get('to', '?')} 条"
        f"（共 {payload.get('total_in_scope', 0)} 条）· tier={payload.get('tier')}"
    )
    print(
        f"  命中    {len(hits)} 条"
        f"  ·  剥掉 {payload.get('removed', 0)} 个词"
        f"  ·  本次写回 {len(applied)} 条"
    )
    if payload.get("words"):
        words = payload["words"]
        print(f"  词表    自加 {words.get('extra', 0)} 条  ·  别删 {words.get('muted', 0)} 条")
    if payload.get("applied"):
        print(f"  历史    {payload.get('label') or '已写入统一历史栈'}（kikusub undo 可一步撤回）")
    elif payload.get("dry_run") and hits:
        print("  提示    当前为预览模式，加 --apply 写入工作区（或用 --indices 12,40-44 只应用选中条号）。")
    if sensitive:
        print("  模式    敏感隔离（只回条数，不回显字幕正文）")
    else:
        samples = payload.get("samples") or []
        if samples:
            rows = [
                [
                    f"#{item.get('index')}",
                    " / ".join(str(w) for w in (item.get("removed") or [])),
                    str(item.get("before") or ""),
                    str(item.get("after") or ""),
                ]
                for item in samples[:8]
            ]
            print(table(["条号", "剥掉", "清理前", "清理后"], rows, max_widths=[6, 18, 34, 34]))
            if len(hits) > len(samples):
                print(f"…另 {len(hits) - len(samples)} 条命中（--json 可看全部）")
    return payload


def _filler_cli_payload(payload: dict, *, sensitive: bool, cli_indices: list[int] | None) -> dict:
    """CLI 的 `--json` 载荷：Agent 要能直接拿去拼提示词，所以字段固定下来。

    sensitive 模式把 `hits` / `samples`（都是正文片段）整块去掉，只留结构，
    与 `clean-punct` 的脱敏口径一致。
    """
    out: dict = {
        "applied": bool(payload.get("applied")),
        "dry_run": bool(payload.get("dry_run")),
        "tier": payload.get("tier") or "safe",
        "range": payload.get("range") or {},
        "total_in_scope": payload.get("total_in_scope", 0),
        "hit_count": len(payload.get("changed") or []),
        "changed": list(payload.get("changed") or []),
        "applied_indices": list(payload.get("applied_indices") or []),
        "removed_count": payload.get("removed", 0),
        "label": payload.get("label") or "",
        "can_undo": bool(payload.get("can_undo")),
        "words": payload.get("words") or {"extra": 0, "muted": 0},
        "scope": payload.get("scope"),
        "redacted": bool(sensitive),
        "mode": "sensitive" if sensitive else "standard",
    }
    if cli_indices is not None:
        out["requested_indices"] = [value + 1 for value in cli_indices]
    if not sensitive:
        out["hits"] = list(payload.get("hits") or [])
        out["samples"] = list(payload.get("samples") or [])
    return out


def cmd_fillers(client: Client, args) -> dict:
    """句首词表读改：`list` / `add`（归安全档）/ `mute` / `unmute` / `remove`。

    与 `cmd_glossary` 同一条守卫：sensitive 模式下不回显词条正文，也不接受
    `add` 的明文参数（词条本身就是内容）。`add` 没有 `--tier`——「加了但不删」
    用 `mute`，这条必须与 ``{"extra": [], "muted": []}`` 的 schema 严格一致。
    """
    action = str(getattr(args, "fillers_action", "") or "").strip()
    sensitive = client.is_sensitive()

    if action == "list":
        data = client.get("/api/fillers")
        builtin = data.get("builtin") or {}
        extra = list(data.get("extra") or [])
        muted = list(data.get("muted") or [])
        payload: dict = {
            "extra": extra,
            "muted": muted,
            "extra_count": data.get("extra_count", len(extra)),
            "muted_count": data.get("muted_count", len(muted)),
            "builtin": builtin,
            "redacted": bool(data.get("redacted") or sensitive),
        }
        if sensitive:
            payload.update({"extra": [], "muted": [], "mode": "sensitive"})
            if args.json:
                _json_out(payload)
                return payload
            print(
                f"句首词表  自加 {payload['extra_count']} 条  ·  "
                f"别删 {payload['muted_count']} 条  ·  [敏感脱敏]"
            )
            print(
                f"内置档    安全档 {builtin.get('safe_count', 0)} 个字面  ·  "
                f"敏感档 {builtin.get('sensitive_count', 0)} 个字面"
            )
            print("提示      敏感模式下不回显词条正文；增删仍可用（本机侧已脱敏）")
            return payload
        if args.json:
            _json_out(payload)
            return payload
        print(
            f"句首词表  自加 {payload['extra_count']} 条  ·  别删 {payload['muted_count']} 条  ·  "
            f"内置安全档 {builtin.get('safe_count', 0)} 个字面 / 敏感档 {builtin.get('sensitive_count', 0)} 个字面"
        )
        if extra:
            print(f"\n自加（一律归安全档）：{' '.join(extra)}")
        if muted:
            print(f"别删（优先级最高）：{' '.join(muted)}")
        if not extra and not muted:
            print("\n还没有自加词与别删词。加词用 `kikusub fillers add うぅ`，别删用 `kikusub fillers mute ん`。")
        return payload

    if action == "add":
        if sensitive:
            raise CliError(
                "敏感隔离模式（sensitive）禁止在命令行参数中明文传词条，"
                "请改用 `kikusub fillers mute <词>` 屏蔽，或先在常规模式下加词"
            )
        term = str(getattr(args, "term", "") or "").strip()
        if not term:
            raise CliError("要加入句首词表的词不能为空")
        current = client.get("/api/fillers")
        extra = list(current.get("extra") or [])
        if term not in extra:
            extra.append(term)
        saved = client.post("/api/fillers", {"extra": extra})
        payload = {
            "added": term not in (current.get("extra") or []),
            "term": term,
            "extra_count": saved.get("extra_count", len(extra)),
            "muted_count": saved.get("muted_count", 0),
            "tier": "safe",
        }
        if args.json:
            _json_out(payload)
            return payload
        verb = "已加入安全档" if payload["added"] else "已在安全档里"
        print(f"{verb}  {term}（自加 {payload['extra_count']} 条）")
        return payload

    if action in {"mute", "unmute", "remove"}:
        term = str(getattr(args, "term", "") or "").strip()
        if not term:
            raise CliError("要处理的词不能为空")
        current = client.get("/api/fillers")
        extra = list(current.get("extra") or [])
        muted = list(current.get("muted") or [])
        if action == "mute":
            if term not in muted:
                muted.append(term)
            body: dict = {"muted": muted}
            # 「别再删这个词」与「我自加过它」是互斥的：留着 extra 会让面板一直显示它可删。
            if term in extra:
                extra = [item for item in extra if item != term]
                body["extra"] = extra
        elif action == "unmute":
            muted = [item for item in muted if item != term]
            body = {"muted": muted}
        else:
            extra = [item for item in extra if item != term]
            muted = [item for item in muted if item != term]
            body = {"extra": extra, "muted": muted}
        saved = client.post("/api/fillers", body)
        payload = {
            "action": action,
            "term": term,
            "extra_count": saved.get("extra_count", len(extra)),
            "muted_count": saved.get("muted_count", len(muted)),
        }
        if args.json:
            _json_out(payload)
            return payload
        verb = {"mute": "已设为不再删", "unmute": "已恢复可删", "remove": "已移除"}[action]
        print(
            f"{verb}  {term}（自加 {payload['extra_count']} 条 · "
            f"别删 {payload['muted_count']} 条）"
        )
        return payload

    raise CliError(f"未知的 fillers 子命令：{action}")


def cmd_lexicon(client: Client, args) -> dict:
    """个人词库四子命令：`search` / `add` / `export` / `match`。

    与 `cmd_glossary` / `cmd_fillers` 同一条敏感隔离守卫，逐条对齐（不另发明）：

    - `search` / `match` / `export` 三个读出口在 sensitive 模式下**只回条数、id 摘要
      与命中数**（`redacted: true`）。正文只在 `export --out` 落的那份文件里；
    - `add` 的明文参数（`--term` / `--meaning` / `--wrong` / `--example` …）在
      sensitive 模式下**直接拒绝**，只允许 `--file` 本地文件导入——与
      `glossary add` 被拒、必须走 `glossary set --file` 是同一条理由：命令行参数会进
      shell history 与进程列表，那两处都不是本机隔离的一部分；
    - 四个子命令都**不写工作区**（词库是跨片的知识，不属于任何一部片子的历史栈），
      所以不打 Checkpoint，也不进 `localStorage`。

    `search` 与 `match` 是两个口径（见 `core/lexicon.py` 的模块 docstring）：
    前者给人翻找（多字段子串、长尾），后者给提示词 / Agent（只认 `term` 与
    `wrong_forms`、最短长度 ≥2、ASCII 词边界、Top 30 固定排序）。
    """
    action = str(getattr(args, "lexicon_action", "") or "").strip()
    sensitive = client.is_sensitive()

    if action == "search":
        query = str(getattr(args, "query", "") or "").strip()
        rows = client.post(
            "/api/lexicon/search",
            {
                "query": query,
                "kind": str(getattr(args, "kind", "") or "").strip(),
                "limit": int(getattr(args, "limit", 0) or 0),
            },
            timeout=30,
        )
        items = list(rows.get("items") or [])
        out_arg = str(getattr(args, "out", "") or "").strip()
        out_file = ""
        if out_arg:
            out_path = Path(out_arg).expanduser().resolve()
            out_path.parent.mkdir(parents=True, exist_ok=True)
            out_path.write_text(
                json.dumps(
                    {"query": query, "items": items, "total": rows.get("total", len(items))},
                    ensure_ascii=False,
                    indent=2,
                )
                + "\n",
                encoding="utf-8",
            )
            out_file = str(out_path)

        if sensitive:
            payload: dict = {
                "query_len": len(query),
                "count": len(items),
                "total": rows.get("total", len(items)),
                "ids": [str(item.get("id") or "") for item in items],
                "mode": "sensitive",
                "redacted": True,
            }
            if out_file:
                payload["out_file"] = out_file
            if args.json:
                _json_out(payload)
                return payload
            print(f"个人词库速查  命中 {payload['total']} 张  ·  [敏感脱敏]")
            if out_file:
                print(f"已导出    {out_file}（敏感词条未回显到终端）")
            else:
                print("提示      敏感模式下不回显词条正文；如需本地查看请传 --out <file>")
            return payload

        payload = {"query": query, "items": items, "total": rows.get("total", len(items))}
        if out_file:
            payload["out_file"] = out_file
        if args.json:
            _json_out(payload)
            return payload
        if not items:
            print(f"没有匹配「{query}」的词条（共 {payload['total']} 张）")
            return payload
        print(table(_lexicon_columns(), [_lexicon_row(item) for item in items], max_widths=_lexicon_widths()))
        print(f"\n共 {payload['total']} 张命中")
        if out_file:
            print(f"已导出    {out_file}")
        return payload

    if action == "add":
        file_arg = str(getattr(args, "file", "") or "").strip()
        plain = [
            name
            for name in ("term", "reading", "romaji", "meaning", "wrong", "example", "example_zh", "preferred")
            if str(getattr(args, name, "") or "").strip()
        ]
        if sensitive and plain:
            raise CliError(
                "敏感隔离模式（sensitive）禁止在命令行参数中明文传敏感词条，"
                "请改用 `kikusub lexicon add --file <json>` 本地文件导入"
            )
        if file_arg:
            src = Path(file_arg).expanduser()
            if not src.exists():
                raise CliError(f"卡片 JSON 文件不存在：{src}")
            try:
                raw = json.loads(src.read_text(encoding="utf-8-sig"))
            except ValueError as exc:
                raise CliError(f"不是合法的卡片 JSON：{src}（{exc}）") from exc
            cards = raw.get("cards") if isinstance(raw, dict) else raw
            if not isinstance(cards, list):
                raise CliError('卡片 JSON 需为数组或包含 "cards" 数组的对象')
            result = client.post("/api/lexicon/import", {"payload": {"cards": cards}}, timeout=60)
            payload = {
                "imported": result.get("imported", 0),
                "skipped": result.get("skipped", 0),
                "count": result.get("count", 0),
                "source": str(src),
            }
            if sensitive:
                payload.update({"mode": "sensitive", "redacted": True})
            if args.json:
                _json_out(payload)
                return payload
            tag = " · [敏感脱敏]" if sensitive else ""
            print(
                f"已导入个人词库  新增 {payload['imported']} 张"
                f" · 跳过 {payload['skipped']} 张 · 共 {payload['count']} 张{tag}"
            )
            return payload

        term = str(getattr(args, "term", "") or "").strip()
        if not term:
            raise CliError("要收录的词条不能为空（--term 或 --file）")
        wrong = _split_words(str(getattr(args, "wrong", "") or ""))
        example_jp = str(getattr(args, "example", "") or "").strip()
        card: dict = {
            "term": term,
            "reading": str(getattr(args, "reading", "") or "").strip(),
            "romaji": str(getattr(args, "romaji", "") or "").strip(),
            "meaning": str(getattr(args, "meaning", "") or "").strip(),
            "preferred_zh": str(getattr(args, "preferred", "") or "").strip(),
            "wrong_forms": wrong,
            "kind": str(getattr(args, "kind", "mishearing") or "mishearing").strip(),
        }
        if example_jp:
            card["examples"] = [
                {
                    "jp": example_jp,
                    "zh": str(getattr(args, "example_zh", "") or "").strip(),
                    "source": str(getattr(args, "source", "") or "").strip(),
                }
            ]
        saved = client.post("/api/lexicon/cards", {"card": card}, timeout=30)
        saved_card = saved.get("card") or {}
        payload = {
            "id": saved_card.get("id", ""),
            "term": saved_card.get("term", term),
            "reading": saved_card.get("reading", ""),
            "romaji": saved_card.get("romaji", ""),
            "wrong_forms": list(saved_card.get("wrong_forms") or []),
            "kind": saved_card.get("kind", card["kind"]),
            "count": saved.get("count", 0),
        }
        if args.json:
            _json_out(payload)
            return payload
        reading = f"（{payload['reading']}）" if payload["reading"] else ""
        print(f"已收录  {payload['term']}{reading}（词库共 {payload['count']} 张）")
        if payload["wrong_forms"]:
            print(f"  错写    {' / '.join(payload['wrong_forms'])}")
        return payload

    if action == "export":
        fmt = str(getattr(args, "format", "json") or "json").strip().lower()
        out_arg = str(getattr(args, "out", "") or "").strip()
        if not out_arg:
            raise CliError("export 必须传 --out <file>：这是唯一的读出口（响应里不回正文）")
        params = {"format": fmt, "out": str(Path(out_arg).expanduser().resolve())}
        data = client.get("/api/lexicon/export?" + urllib.parse.urlencode(params), timeout=60)
        payload = {
            "path": data.get("path", ""),
            "format": data.get("format", fmt),
            "count": data.get("count", 0),
            "bytes": data.get("bytes", 0),
            "mode": "sensitive" if sensitive else "standard",
            "redacted": bool(data.get("redacted") or sensitive),
        }
        if args.json:
            _json_out(payload)
            return payload
        tag = " · [敏感脱敏]" if sensitive else ""
        print(f"已导出个人词库  {payload['path']}")
        print(f"  条数    {payload['count']} 张  ·  {payload['bytes']} 字节  ·  {payload['format']}{tag}")
        if sensitive:
            print("  提示    敏感模式下词条正文只在这份文件里，未回显到终端")
        return payload

    if action == "match":
        sensitive = client.is_sensitive()
        texts: list[str] = []
        file_arg = str(getattr(args, "file", "") or "").strip()
        if file_arg:
            src = Path(file_arg).expanduser()
            if not src.exists():
                raise CliError(f"文本文件不存在：{src}")
            texts = [
                line.strip()
                for line in src.read_text(encoding="utf-8-sig").splitlines()
                if line.strip()
            ]
        else:
            start, end, scope_meta = _lexicon_match_span(client, args)
            snapshot = client.get("/api/cues")
            cues = list(snapshot.get("cues") or [])
            window = cues[start - 1 : end] if cues and start <= end else []
            texts = [str(cue.get("text") or "") for cue in window]
            if not texts:
                raise CliError("当前区间没有字幕可用于匹配（用 --file 直接给文本）")
        result = client.post("/api/lexicon/match", {"texts": texts}, timeout=30)
        items = list(result.get("items") or [])
        payload: dict = {
            "count": result.get("count", len(items)),
            "total": result.get("total", len(items)),
            "items": [
                {
                    "id": str(item.get("id") or ""),
                    "term": str(item.get("term") or "") if not sensitive else "",
                    "matched": str(item.get("matched") or "") if not sensitive else "",
                    "kind": str(item.get("kind") or ""),
                    "count": int(item.get("count") or 0),
                }
                for item in items
            ],
            "mode": "sensitive" if sensitive else "standard",
            "redacted": sensitive,
        }
        if not sensitive:
            for row, item in zip(payload["items"], items):
                if "preferred_zh" in item:
                    row["preferred_zh"] = str(item.get("preferred_zh") or "")
        if args.json:
            _json_out(payload)
            return payload
        if sensitive:
            print(f"个人词库匹配  命中 {payload['count']} 张  ·  [敏感脱敏]")
            for row in payload["items"]:
                print(f"  {row['id']}  ·  {row['kind']}  ·  本批 {row['count']} 次")
            print("提示      敏感模式下不回显词条与命中的原文")
            return payload
        if not items:
            print("这批字幕没有命中任何已收录的错写")
            return payload
        for row in payload["items"]:
            print(
                f"  {row['term']}  ← {row['matched']}"
                f"  ·  {row['kind']}  ·  本批 {row['count']} 次"
            )
        print(f"\n共命中 {payload['count']} 张（候选 {payload['total']} 张）")
        return payload

    raise CliError(f"未知的 lexicon 子命令：{action}")


def _split_words(raw: str) -> list[str]:
    """把 `kingking,キンキン，king king` 拆成列表（半角/全角逗号与空白都认）。"""
    out: list[str] = []
    for token in re.split(r"[,，、\s]+", str(raw or "")):
        word = token.strip()
        if word and word not in out:
            out.append(word)
    return out


def _lexicon_columns() -> list[str]:
    return ["词条", "假名", "罗马音", "错写", "释义"]


def _lexicon_widths() -> list[int]:
    return [22, 18, 14, 22, 30]


def _lexicon_row(item: dict) -> list[str]:
    return [
        str(item.get("term") or ""),
        str(item.get("reading") or ""),
        str(item.get("romaji") or ""),
        " / ".join(str(w) for w in (item.get("wrong_forms") or [])),
        str(item.get("meaning") or ""),
    ]


def _lexicon_match_span(client: Client, args) -> tuple[int, int, dict | None]:
    """`match` 的区间：与 `cues` 同一套作用域解析（章节 / 时间窗 / 条号 / --all）。"""
    snapshot = client.get("/api/cues")
    cues = list(snapshot.get("cues") or [])
    if not cues:
        return 1, 0, None
    return _resolve_cli_scope_cues(
        client,
        cues,
        chapter=str(getattr(args, "chapter", "") or "").strip(),
        from_time=getattr(args, "from_time", None),
        to_time=getattr(args, "to_time", None),
        from_index=getattr(args, "start", None),
        to_index=getattr(args, "end", None),
        all_scopes=bool(getattr(args, "all_scopes", False)),
    )


def cmd_relay(client: Client, args) -> dict:
    action = str(getattr(args, "relay_action", "") or "").strip()

    if action == "export":
        out_dir = str(Path(args.out).expanduser().resolve())
        body: dict = {
            "kind": str(args.kind),
            "lang": str(getattr(args, "lang", "") or ""),
            "src_lang": str(getattr(args, "src_lang", "ja") or "ja"),
            "mode": "dual" if bool(getattr(args, "dual", False)) else "single",
            "out_dir": out_dir,
            "by_chapters": bool(getattr(args, "by_chapters", False)),
            "batch_size": int(getattr(args, "batch_size", 150) or 150),
            "from_index": getattr(args, "start", None),
            "to_index": getattr(args, "end", None),
        }
        payload = client.post("/api/ai/relay/export", body, timeout=60)
        if args.json:
            _json_out(payload)
            return payload
        span = payload.get("range") or {}
        print(
            f"已导出人工外带中转包  {payload.get('dir')}\n"
            f"  类型 {payload.get('kind')}"
            f"{(' · ' + payload['lang']) if payload.get('lang') else ''}  ·  "
            f"第 {span.get('from', 1)}–{span.get('to', '?')} 条（共 {payload.get('scope_count', 0)} 条）  ·  "
            f"共 {payload.get('batch_count', 0)} 批"
        )
        for batch in payload.get("batches") or []:
            print(
                f"  [{batch['index']:02d}] {batch['input_file']} → {batch['output_file']}  "
                f"(#{batch['from']}–#{batch['to']}, {batch['count']} 条 · {batch.get('label') or ''})"
            )
        print(
            f"请将各 batch-XX-input.txt 粘贴到外部平台处理并填回对应 batch-XX-output.txt，"
            f"完成后运行：\n  kikusub relay import --dir \"{payload.get('dir')}\" --apply"
        )
        return payload

    if action == "import":
        relay_dir = str(Path(args.dir).expanduser().resolve())
        body = {
            "dir": relay_dir,
            "save_proposal": not bool(getattr(args, "no_save", False)),
            "apply": bool(getattr(args, "apply", False)),
            "checkpoint_label": str(getattr(args, "label", "") or ""),
        }
        payload = client.post("/api/ai/relay/import", body, timeout=120)
        if args.json:
            _json_out(payload)
            return payload
        span = payload.get("range") or {}
        applied_str = (
            f"已打检查点并一步应用（变动 {payload.get('applied_changed', 0)} 条，可 undo）"
            if payload.get("applied")
            else "已校验并落标准提案（未应用，可加 --apply 直接生效）"
        )
        print(
            f"中转包导入成功  {payload.get('kind')}"
            f"{(' · ' + payload['lang']) if payload.get('lang') else ''}  ·  "
            f"{payload.get('batch_count', 0)} 批 · 第 {span.get('from', 1)}–{span.get('to', '?')} 条"
            f"（共 {payload.get('total_items', 0)} 条）\n"
            f"  状态  {applied_str}"
        )
        if payload.get("proposal_path"):
            print(f"  提案  {payload['proposal_path']}")
        for warn in payload.get("warnings") or []:
            print(f"  提醒  {warn}")
        return payload

    raise CliError(f"未知的 relay 子命令：{action}")


def cmd_open(client: Client, args) -> dict:
    raw_path = str(args.path or "").strip()
    if not raw_path:
        raise CliError("请提供本地媒体文件路径")
    media_path = str(Path(raw_path).expanduser().resolve())
    media = client.post("/api/media", {"path": media_path})
    media_id = str(media.get("id") or "")
    if not media_id:
        raise CliError("服务端未返回媒体 id")
    bound = client.post("/api/session/bind", {"media_id": media_id})
    mode = str(bound.get("mode") or "standard")
    sensitive = bool(bound.get("sensitive")) or mode == "sensitive"
    client._sensitive_cache = sensitive

    bookmark_raw = bound.get("bookmark")
    bookmark_out = bookmark_raw
    if sensitive and isinstance(bookmark_raw, dict) and "text" in bookmark_raw:
        bookmark_out = {k: v for k, v in bookmark_raw.items() if k != "text"}
        bookmark_out["char_count"] = _redact_text_meta(bookmark_raw.get("text"))

    media_out = bound.get("media") or media
    payload: dict = {
        "media": media_out,
        "review_cleared": bool(bound.get("review_cleared")),
        "alt_review": bound.get("alt_review"),
        "bookmark": bookmark_out,
        "mode": mode,
        "sensitive": sensitive,
    }
    if sensitive:
        payload["redacted"] = True

    if args.json:
        _json_out(payload)
        return payload

    name = media_out.get("name") or Path(media_path).name
    dur = float(media_out.get("duration") or 0.0)
    print(f"已打开  {name}  ·  {_tc(dur)}  ·  id {media_id}")
    print(f"路径    {media_out.get('path') or media_path}")
    print(f"模式    {mode}" + ("（敏感零泄露隔离）" if sensitive else ""))
    if payload["review_cleared"]:
        print("状态    已切换影片并同步工作区（旧字幕已清空）")
    alt = payload.get("alt_review")
    if isinstance(alt, dict) and (alt.get("has") or alt.get("count")):
        print(f"第二版  已恢复 {alt.get('count', 0)} 条（{alt.get('engine') or '—'}）")
    return payload


def _resolve_transcribe_engine_and_params(
    client: Client,
    engine_arg: str,
    preset_arg: str,
) -> tuple[str, dict]:
    engine = str(engine_arg or "").strip()
    preset_name = str(preset_arg or "").strip()
    params: dict = {}

    if preset_name:
        if not engine:
            listed = client.get("/api/presets")
            matched = [
                item
                for item in (listed.get("items") or [])
                if str(item.get("name") or "") == preset_name
            ]
            if not matched:
                raise CliError(f"未找到预设「{preset_name}」")
            engine = str(matched[0].get("engine") or "").strip()
            if not engine:
                raise CliError(f"预设「{preset_name}」未绑定引擎，请显式传 --engine")
        encoded_name = urllib.parse.quote(preset_name, safe="")
        encoded_engine = urllib.parse.quote(engine, safe="")
        preset_data = client.get(f"/api/presets/{encoded_name}?engine={encoded_engine}")
        params = dict(preset_data.get("values") or {})
        return engine, params

    if not engine:
        try:
            settings_data = client.get("/api/settings", timeout=5)
            engine = str(settings_data.get("engine") or "").strip()
        except CliError as exc:
            if exc.status != 404:
                raise
        engine = engine or "whisper"

    return engine, params


def _parse_param_value(raw: str):
    text = raw.strip()
    low = text.lower()
    if low == "true":
        return True
    if low == "false":
        return False
    try:
        if text and (text.isdigit() or (text[0] in "+-" and text[1:].isdigit())):
            return int(text)
    except ValueError:
        pass
    try:
        return float(text)
    except ValueError:
        return text


def _parse_param_overrides(engine: str, raw_items: list[str] | None) -> dict:
    overrides: dict = {}
    for item in raw_items or []:
        text = str(item or "").strip()
        if "=" not in text:
            raise CliError(f"`--param` 格式应为 KEY=VAL：{item!r}")
        key, val = text.split("=", 1)
        key = key.strip()
        if not key:
            raise CliError(f"`--param` 缺少参数名：{item!r}")
        full_key = key if "." in key else f"{engine}.{key}"
        overrides[full_key] = _parse_param_value(val)
    return overrides


def _resolve_cli_chapter_window(client: Client, chapter_query: str) -> tuple[float, float, dict]:
    """根据章节名或 ID 从 /api/chapters 解析出 (start, end, mark_dict)。"""
    q = str(chapter_query or "").strip()
    if q.startswith("ch:"):
        q = q[3:].strip()
    if not q:
        raise CliError("章节名或 ID 不能为空")
    data = client.get("/api/chapters")
    marks = list(data.get("marks") or [])
    if not marks:
        raise CliError("当前影片还没有章节标记")
    duration = float(data.get("duration") or 0.0)
    q_low = q.casefold()
    matched_idx: int | None = None
    for idx, m in enumerate(marks):
        if str(m.get("id") or "") == q:
            matched_idx = idx
            break
    if matched_idx is None:
        exact = [idx for idx, m in enumerate(marks) if str(m.get("title") or "").strip().casefold() == q_low]
        if len(exact) == 1:
            matched_idx = exact[0]
        elif len(exact) > 1:
            raise CliError(f"存在多个同名章节「{q}」，请改用章节 ID")
    if matched_idx is None:
        sub = [idx for idx, m in enumerate(marks) if q_low in str(m.get("title") or "").strip().casefold()]
        if len(sub) == 1:
            matched_idx = sub[0]
        elif len(sub) > 1:
            raise CliError(f"章节关键字「{q}」匹配到多个章节，请提供更精确的名称或 ID")
    if matched_idx is None:
        avail = ", ".join(str(m.get("title") or m.get("id") or "") for m in marks[:6])
        raise CliError(f"找不到章节「{chapter_query}」（可用：{avail}）")
    mark = marks[matched_idx]
    s0 = float(mark.get("start") or 0.0)
    end_raw = mark.get("end")
    if end_raw is not None:
        s1 = float(end_raw)
    else:
        s1 = duration if duration > s0 else s0 + 1.0
        for later in marks[matched_idx + 1 :]:
            ls = float(later.get("start") or 0.0)
            if ls > s0:
                s1 = ls
                break
    return s0, s1, mark


def cmd_scope(client: Client, args) -> dict:
    action = str(getattr(args, "scope_action", "show") or "show").strip().lower()
    if action == "show":
        payload = client.get("/api/workspace/scope")
        if args.json:
            _json_out(payload)
            return payload
        sc = payload.get("active_scope")
        if not sc:
            print("当前未锁定作用域（默认覆盖整片）")
            return payload
        cue_span = (
            f"  ·  #{sc['cue_from']}–#{sc['cue_to']} ({sc.get('cue_count', 0)} 条)"
            if sc.get("cue_from") is not None
            else "  ·  暂无字幕"
        )
        print(f"当前作用域  [{sc.get('kind')}] {sc.get('label')}  ·  {sc.get('range_tc')}{cue_span}")
        return payload

    if action == "clear":
        payload = client.delete("/api/workspace/scope")
        if args.json:
            _json_out(payload)
            return payload
        print("已解除工作作用域锁定（恢复整片视图）")
        return payload

    if action == "set":
        chapter = str(getattr(args, "chapter", "") or "").strip()
        start = getattr(args, "start", None)
        end = getattr(args, "end", None)
        label = str(getattr(args, "label", "") or "").strip()
        if not chapter and (start is None or end is None):
            raise CliError("kikusub scope set 需要提供 --chapter，或同时提供 --from 与 --to")
        body: dict = {"chapter": chapter, "label": label}
        if start is not None:
            body["start"] = float(start)
        if end is not None:
            body["end"] = float(end)
        payload = client.put("/api/workspace/scope", body)
        if args.json:
            _json_out(payload)
            return payload
        sc = payload.get("active_scope") or {}
        cue_span = (
            f"  ·  #{sc['cue_from']}–#{sc['cue_to']} ({sc.get('cue_count', 0)} 条)"
            if sc.get("cue_from") is not None
            else ""
        )
        print(f"已锁定作用域  {sc.get('label')}  ·  {sc.get('range_tc')}{cue_span}")
        return payload

    raise CliError(f"未知的 scope 子命令：{action}")


def cmd_transcribe(client: Client, args) -> dict:
    session = client.get("/api/session")
    media_id = (session.get("media") or {}).get("id") or session.get("media_id") or ""
    if not media_id:
        raise CliError("当前会话没有绑定媒体，请先运行 `kikusub open <media_path>`")

    start = float(args.start) if args.start is not None else None
    end = float(args.end) if args.end is not None else None
    chapter_arg = str(getattr(args, "chapter", "") or "").strip()
    if chapter_arg and (start is None and end is None):
        start, end, _ = _resolve_cli_chapter_window(client, chapter_arg)
    if start is not None and start < 0:
        raise CliError(f"起始时间不能为负：{start}")
    if start is not None and end is not None and end <= start:
        raise CliError(f"时间窗不合法：--to ({end}) 必须大于 --from ({start})")

    apply_mode = str(args.apply or "replace").strip()
    if apply_mode == "replace_range" and start is None:
        raise CliError("`--apply replace_range` 需要填写 `--from` 起始时间")

    engine, params = _resolve_transcribe_engine_and_params(
        client,
        str(args.engine or ""),
        str(args.preset or ""),
    )
    overrides = _parse_param_overrides(engine, getattr(args, "param", None))
    if overrides:
        params = {**params, **overrides}
    dual_engine = str(args.dual or "").strip()
    if dual_engine and dual_engine == engine:
        raise CliError(f"主引擎与副引擎不能相同：{engine}")

    kind = "dual" if dual_engine else "transcribe"
    body: dict = {
        "media_id": media_id,
        "kind": kind,
        "engine": engine,
        "output_format": str(args.format or "SRT").upper(),
        "save_beside": bool(getattr(args, "save_beside", False)),
        "keep_absolute_timeline": True,
        "apply": apply_mode,
        "write_audit": True,
        "persist_files": True,
        "separate_vocals": bool(args.separate),
        "separate_mode": args.separate or "vad_only",
        "params": params,
    }
    if apply_mode == "replace_range":
        body["short_clip_fallback"] = False
    if dual_engine:
        body["secondary_engine"] = dual_engine
    if start is not None:
        body["start"] = start
    if end is not None:
        body["end"] = end
    if bool(getattr(args, "alt_review", False)):
        body["alt_review"] = True
    if getattr(args, "label", ""):
        body["checkpoint_label"] = str(args.label).strip()[:120]

    job = client.post(
        "/api/jobs",
        body,
        actor_label=("转写探针（dry-run）" if apply_mode == "dry_run" else "提交转写任务"),
    )
    job_id = str(job.get("id") or "")
    if not job_id:
        raise CliError("服务端没有返回任务 id")

    rng_info = _range_with_tc(start, end) if (start is not None or end is not None) else None
    if bool(getattr(args, "run_async", False)):
        async_payload: dict = {
            "job_id": job_id,
            "status": job.get("status") or "queued",
            "kind": kind,
            "engine": engine,
            "dual": bool(dual_engine),
            "apply": apply_mode,
            "format": body["output_format"],
            "separate": args.separate or None,
            "range": rng_info,
            "start_tc": rng_info["start_tc"] if rng_info else None,
            "end_tc": rng_info["end_tc"] if rng_info else None,
            "range_tc": rng_info["range_tc"] if rng_info else "",
            "next_cmd": f"kikusub job wait {job_id} --json",
        }
        if dual_engine:
            async_payload["secondary_engine"] = dual_engine
        if args.json:
            _json_out(async_payload)
            return async_payload
        print(f"已提交后台任务  {job_id}  ·  {kind} ({engine}{(' + ' + dual_engine) if dual_engine else ''})")
        print(f"等待完成：{async_payload['next_cmd']}")
        return async_payload

    state = _poll_job(
        client,
        job_id,
        timeout=float(args.timeout),
        quiet=bool(getattr(args, "quiet", False)),
        action_name="双引擎转写" if dual_engine else "转写",
    )
    result = state.get("result") or {}
    report = result.get("report") if isinstance(result.get("report"), dict) else {}
    quality = report.get("quality") if isinstance(report.get("quality"), dict) else {}
    raw_cues = result.get("cues") or []
    cue_count = (
        int(result["cue_count"])
        if result.get("cue_count") is not None
        else len(raw_cues)
    )
    sensitive = client.is_sensitive()

    payload: dict = {
        "job_id": job_id,
        "status": state.get("status") or "done",
        "kind": kind,
        "engine": result.get("engine") or engine,
        "dual": bool(dual_engine or result.get("dual")),
        "apply": apply_mode,
        "format": body["output_format"],
        "separate": args.separate or None,
        "preset": str(args.preset or "").strip() or None,
        "range": rng_info,
        "start_tc": rng_info["start_tc"] if rng_info else None,
        "end_tc": rng_info["end_tc"] if rng_info else None,
        "range_tc": rng_info["range_tc"] if rng_info else "",
        "cue_count": cue_count,
        "char_count": result.get("char_count"),
        "pending_qa": result.get("pending_qa", 0),
        "elapsed": result.get("elapsed"),
        "out_path": result.get("out_path") or None,
        "export_dir": result.get("export_dir") or None,
        "quality": quality,
        "summary": result.get("summary") or result.get("status_summary") or "",
        "warnings": list(result.get("warnings") or []),
    }
    if payload["dual"]:
        payload["primary_engine"] = result.get("primary_engine") or engine
        payload["secondary_engine"] = result.get("secondary_engine") or dual_engine
        payload["primary_cues"] = result.get("primary_cues", cue_count)
        payload["secondary_cues"] = result.get("secondary_cues")
        payload["ensemble_count"] = result.get("ensemble_count", 0)
        if result.get("secondary_error"):
            payload["secondary_error"] = result["secondary_error"]
        if result.get("secondary_cancelled"):
            payload["secondary_cancelled"] = True
    if sensitive:
        payload["mode"] = "sensitive"
        payload["redacted"] = True

    if args.json:
        _json_out(payload)
        return payload

    title = (
        f"双引擎转写完成  {payload['primary_engine']} + {payload['secondary_engine']}"
        if payload["dual"]
        else f"转写完成  {payload['engine']}"
    )
    elapsed_str = f" · {float(payload['elapsed']):.1f}s" if payload.get("elapsed") is not None else ""
    print(f"{title}  ·  {cue_count} 条{elapsed_str}" + ("  ·  [敏感脱敏]" if sensitive else ""))
    if payload.get("range"):
        r = payload["range"]
        r_start = _tc(r["start"]) if r["start"] is not None else "00:00"
        r_end = _tc(r["end"]) if r["end"] is not None else "片尾"
        print(f"范围    {r_start} → {r_end}  ·  apply={apply_mode}")
    if payload.get("dual"):
        print(
            f"双引擎  主稿 {payload.get('primary_cues', 0)} 条 · "
            f"第二列 {payload.get('secondary_cues', 0) or 0} 条 · "
            f"补漏建议 {payload.get('ensemble_count', 0)} 条"
        )
        if payload.get("secondary_error"):
            print(f"副引擎  失败：{payload['secondary_error']}")
    if quality:
        q_str = "  ".join(f"{k}={v}" for k, v in quality.items() if v)
        if q_str:
            print(f"质检    {q_str}")
    if payload.get("out_path"):
        print(f"输出    {payload['out_path']}")
    if payload.get("summary"):
        print(f"摘要    {payload['summary']}")
    return payload


def cmd_job(client: Client, args) -> dict:
    """查看、阻塞等待或取消后台重任务（替代多路 sleep 轮询）。"""
    action = str(getattr(args, "job_action", "") or "").strip()
    job_id = str(getattr(args, "job_id", "") or "").strip()

    if action == "status":
        if job_id:
            snap = client.get(f"/api/jobs/{job_id}", timeout=15)
            payload = {
                "job": {k: v for k, v in snap.items() if k != "result"},
                "has_result": snap.get("result") is not None,
            }
        else:
            active_res = client.get("/api/jobs", timeout=15)
            ws = client.get("/api/workspace/status", timeout=15)
            active = active_res.get("active")
            payload = {
                "active_job": {k: v for k, v in active.items() if k != "result"}
                if isinstance(active, dict)
                else None,
                "active_local_batch": ws.get("active_local_batch"),
                "active_scope": ws.get("active_scope"),
            }
        if args.json:
            _json_out(payload)
            return payload
        cur = payload.get("job") or payload.get("active_job") or payload.get("active_local_batch")
        if not cur:
            print("当前没有正在运行的后台任务")
            return payload
        print(
            f"任务 {cur.get('id', '—')}  ·  {cur.get('kind', '—')}  ·  {cur.get('status', '—')}  ·  "
            f"{_format_job_progress_line(cur)}"
        )
        return payload

    if action == "wait":
        if not job_id:
            active_res = client.get("/api/jobs", timeout=15)
            active = active_res.get("active")
            if not isinstance(active, dict) or not active.get("id"):
                raise CliError("当前没有正在运行的后台任务；请指定 <job_id>")
            job_id = str(active["id"])
        state = _poll_job(
            client,
            job_id,
            timeout=float(getattr(args, "timeout", JOB_TIMEOUT)),
            quiet=bool(getattr(args, "quiet", False)),
            action_name="后台任务",
            poll_interval=max(0.2, float(getattr(args, "interval", 0.5))),
        )
        result = state.get("result") if isinstance(state.get("result"), dict) else {}
        sensitive = client.is_sensitive()
        summary_result = {
            k: v
            for k, v in result.items()
            if k not in {"cues", "texts", "srt_text"}
        }
        payload = {
            "job_id": job_id,
            "kind": state.get("kind"),
            "status": state.get("status") or "done",
            "percent": state.get("percent", 100),
            "stage": state.get("stage", ""),
            "elapsed_s": state.get("elapsed_s", state.get("elapsed", 0.0)),
            "cue_count": result.get("cue_count"),
            "result": summary_result,
        }
        if sensitive:
            payload["mode"] = "sensitive"
            payload["redacted"] = True
        if args.json:
            _json_out(payload)
            return payload
        print(
            f"任务完成  {job_id}  ·  {payload.get('kind') or 'job'}  ·  "
            f"耗时 {_fmt_dur(payload.get('elapsed_s')) or '0s'}"
            + (f"  ·  {payload['cue_count']} 条" if payload.get("cue_count") is not None else "")
        )
        return payload

    if action == "cancel":
        if not job_id:
            active_res = client.get("/api/jobs", timeout=15)
            active = active_res.get("active")
            if isinstance(active, dict) and active.get("id"):
                job_id = str(active["id"])
            else:
                res = client.post("/api/ai/local-batch/cancel", {}, timeout=15)
                if args.json:
                    _json_out(res)
                    return res
                print("已发送本地批处理停止指令" if res.get("cancelled") else "当前没有正在运行的任务")
                return res
        res = client.delete(f"/api/jobs/{job_id}", timeout=15)
        payload = {"job_id": job_id, "cancelled": bool(res.get("cancelled"))}
        if args.json:
            _json_out(payload)
            return payload
        print(f"已发送取消指令：{job_id}" if payload["cancelled"] else f"任务 {job_id} 已结束或不可取消")
        return payload

    raise CliError(f"未知的 job 子命令：{action}")


def _resolve_chapter_mark(marks: list[dict], query: str) -> tuple[int, dict]:
    """在 `/api/chapters` 返回的 marks 中按 ID → 精确标题 → 唯一子串解析章节。"""
    raw = str(query or "").strip()
    if raw.startswith("ch:"):
        raw = raw[3:].strip()
    if not raw:
        raise CliError("章节名或 ID 不能为空")
    if not marks:
        raise CliError("当前影片还没有章节标记")
    q_low = raw.casefold()
    for idx, m in enumerate(marks):
        if str(m.get("id") or "") == raw:
            return idx, m
    exact = [idx for idx, m in enumerate(marks) if str(m.get("title") or "").strip().casefold() == q_low]
    if len(exact) == 1:
        return exact[0], marks[exact[0]]
    if len(exact) > 1:
        ids = ", ".join(str(marks[i].get("id") or "") for i in exact)
        raise CliError(f"存在多个同名章节「{raw}」，请改用章节 ID：{ids}")
    sub = [idx for idx, m in enumerate(marks) if q_low in str(m.get("title") or "").strip().casefold()]
    if len(sub) == 1:
        return sub[0], marks[sub[0]]
    if len(sub) > 1:
        names = ", ".join(f"{marks[i].get('title') or marks[i].get('id')}({marks[i].get('id')})" for i in sub[:6])
        raise CliError(f"章节关键字「{raw}」匹配到多个章节：{names}")
    avail = ", ".join(f"{m.get('title') or m.get('id')}({m.get('id')})" for m in marks[:8])
    raise CliError(f"找不到章节「{query}」（当前可用：{avail}）")


def _parse_cli_time(raw: str, label: str) -> float:
    try:
        return _parse_handoff_time(raw)
    except Exception as exc:
        raise CliError(f"{label} 时间格式不合法：{raw!r}（{exc}）") from exc


def cmd_chapters(client: Client, args) -> dict:
    action = str(getattr(args, "chapters_action", "") or "").strip()

    if action == "list":
        payload = client.get("/api/chapters")
        out_arg = str(getattr(args, "out", "") or "").strip()
        if out_arg:
            out_path = Path(out_arg).expanduser().resolve()
            out_path.parent.mkdir(parents=True, exist_ok=True)
            out_path.write_text(
                json.dumps(
                    {
                        "marks": payload.get("marks") or [],
                        "count": payload.get("count", 0),
                        "duration": payload.get("duration", 0.0),
                        "media_path": payload.get("media_path") or "",
                    },
                    ensure_ascii=False,
                    indent=2,
                )
                + "\n",
                encoding="utf-8",
            )
            payload = {**payload, "out_file": str(out_path)}
        if args.json:
            _json_out(payload)
            return payload
        marks = payload.get("marks") or []
        if not marks:
            print("章节标记为空")
            if payload.get("out_file"):
                print(f"文件    {payload['out_file']}")
            return payload
        rows = []
        for idx, mark in enumerate(marks, start=1):
            start_s = float(mark.get("start") or 0.0)
            end_val = mark.get("end")
            end_str = "—" if end_val is None else (mark.get("end_tc") or _tc(float(end_val)))
            kind_str = "时刻点" if end_val is None else "区间"
            cov = mark.get("coverage") or {}
            if cov.get("cue_count"):
                cue_str = f"#{cov.get('cue_from')}–#{cov.get('cue_to')} ({cov.get('cue_count')})"
                tr_str = f"{cov.get('translated_count', 0)}/{cov.get('cue_count', 0)}"
            else:
                cue_str = "0"
                tr_str = "—"
            rows.append(
                [
                    str(idx),
                    mark.get("start_tc") or _tc(start_s),
                    end_str,
                    kind_str,
                    cue_str,
                    tr_str,
                    str(mark.get("title") or ""),
                ]
            )
        print(table(["#", "起点", "终点", "类型", "字幕条号", "已译", "标题"], rows, max_widths=[4, 9, 9, 6, 16, 8, 44]))
        print(f"\n共 {len(marks)} 条标记（片长 {_tc(float(payload.get('duration') or 0.0))}）")
        if payload.get("out_of_order_numbers"):
            print("提示    检测到章节模板编号顺序倒挂，可执行 `kikusub chapters renumber` 按时间重排")
        gaps = payload.get("uncovered_gaps") or []
        if gaps and any(m.get("end") is not None for m in marks):
            gap_preview = "、".join(str(g.get("range_tc") or "") for g in gaps[:3])
            print(f"空档    {len(gaps)} 段未划章（{gap_preview}{'…' if len(gaps) > 3 else ''}）")
        if payload.get("out_file"):
            print(f"文件    {payload['out_file']}")
        return payload

    if action == "add":
        start_val = _parse_cli_time(args.start, "--from")
        end_val = _parse_cli_time(args.end, "--to") if getattr(args, "end", None) is not None else None
        if end_val is not None and end_val - start_val < 0.2:
            raise CliError(f"终点 {_tc(end_val)} 必须至少晚于起点 {_tc(start_val)} 0.2 秒")
        body: dict = {
            "start": start_val,
            "end": end_val,
            "title": str(getattr(args, "title", "") or "").strip(),
        }
        if getattr(args, "auto_renumber", None) is not None:
            body["auto_renumber"] = bool(args.auto_renumber)
        payload = client.post("/api/chapters/add", body)
        if args.json:
            _json_out(payload)
            return payload
        added = payload.get("added") or {}
        kind_str = "章节" if added.get("end") is not None else "时刻点"
        print(
            f"已添加{kind_str}  {added.get('title') or added.get('id')}  "
            f"({added.get('range_tc') or _tc(start_val)})  ·  共 {payload.get('count', 0)} 条"
            + ("  ·  已同步活跃作用域" if payload.get("scope_refreshed") else "")
            + "（可用 kikusub undo 或 ⌘Z 撤回）"
        )
        return payload

    if action == "rename":
        new_title = str(getattr(args, "to", "") or "").strip()
        if not new_title:
            raise CliError("--to 新标题不能为空")
        cur = client.get("/api/chapters")
        marks = list(cur.get("marks") or [])
        idx, target = _resolve_chapter_mark(marks, args.target)
        old_title = str(target.get("title") or target.get("id") or "")
        next_marks = [
            {
                "id": str(m.get("id") or ""),
                "start": float(m.get("start") or 0.0),
                "end": None if m.get("end") is None else float(m.get("end")),
                "title": new_title if i == idx else str(m.get("title") or ""),
            }
            for i, m in enumerate(marks)
        ]
        payload = client.post(
            "/api/chapters",
            {"marks": next_marks, "label": f"重命名章节 {old_title} → {new_title}"},
        )
        if args.json:
            _json_out(payload)
            return payload
        print(
            f"已重命名章节  {old_title} → {new_title}"
            + ("  ·  已同步活跃作用域" if payload.get("scope_refreshed") else "")
            + "（可用 kikusub undo 或 ⌘Z 撤回）"
        )
        return payload

    if action == "remove":
        cur = client.get("/api/chapters")
        marks = list(cur.get("marks") or [])
        idx, target = _resolve_chapter_mark(marks, args.target)
        removed_title = str(target.get("title") or target.get("id") or "")
        next_marks = [
            {
                "id": str(m.get("id") or ""),
                "start": float(m.get("start") or 0.0),
                "end": None if m.get("end") is None else float(m.get("end")),
                "title": str(m.get("title") or ""),
            }
            for i, m in enumerate(marks)
            if i != idx
        ]
        auto_renum = getattr(args, "auto_renumber", None)
        if auto_renum is None:
            try:
                cfg = (client.get("/api/settings") or {}).get("settings") or {}
                auto_renum = bool(cfg.get("chapter_auto_renumber", True))
            except Exception:
                auto_renum = False
        payload = client.post(
            "/api/chapters",
            {
                "marks": next_marks,
                "label": f"删除章节 {removed_title}",
                "auto_renumber": bool(auto_renum) and target.get("end") is not None,
            },
        )
        if args.json:
            _json_out(payload)
            return payload
        print(
            f"已删除章节  {removed_title}  ·  剩余 {payload.get('count', len(next_marks))} 条"
            + ("  ·  已同步活跃作用域" if payload.get("scope_refreshed") else "")
            + "（可用 kikusub undo 或 ⌘Z 撤回）"
        )
        return payload

    if action == "renumber":
        only_auto = not bool(getattr(args, "all", False))
        payload = client.post("/api/chapters/renumber", {"only_auto": only_auto})
        if args.json:
            _json_out(payload)
            return payload
        changed = int(payload.get("changed") or 0)
        if changed == 0:
            print("章节编号已按时间有序，无需重排")
        else:
            print(
                f"已按时间重排章节编号  更新 {changed} 章"
                + ("  ·  已同步活跃作用域" if payload.get("scope_refreshed") else "")
                + "（可用 kikusub undo 或 ⌘Z 撤回）"
            )
        return payload

    if action == "split":
        split_at = _parse_cli_time(args.at, "--at")
        body = {"target": str(args.target), "at": split_at}
        if getattr(args, "auto_renumber", None) is not None:
            body["auto_renumber"] = bool(args.auto_renumber)
        payload = client.post("/api/chapters/split", body)
        if args.json:
            _json_out(payload)
            return payload
        tgt = payload.get("split_target") or {}
        print(
            f"已拆分章节  {tgt.get('title') or args.target} @ {_tc(split_at)}  ·  共 {payload.get('count', 0)} 条"
            + ("  ·  已同步活跃作用域" if payload.get("scope_refreshed") else "")
            + "（可用 kikusub undo 或 ⌘Z 撤回）"
        )
        return payload

    if action == "set":
        src_path = Path(args.file).expanduser()
        if not src_path.exists():
            raise CliError(f"章节 JSON 文件不存在：{src_path}")
        try:
            raw = json.loads(src_path.read_text(encoding="utf-8-sig"))
        except ValueError as exc:
            raise CliError(f"不是合法的章节 JSON：{src_path}（{exc}）") from exc
        raw_marks = raw.get("marks") if isinstance(raw, dict) else raw
        if not isinstance(raw_marks, list):
            raise CliError('章节 JSON 需为数组或包含 "marks" 数组的对象')
        marks: list[dict] = []
        for idx, item in enumerate(raw_marks, start=1):
            if not isinstance(item, dict):
                raise CliError(f"第 {idx} 条章节标记必须是对象")
            try:
                start_val = float(item.get("start", 0.0))
            except (TypeError, ValueError) as exc:
                raise CliError(f"第 {idx} 条章节 start 不合法：{item.get('start')!r}") from exc
            if start_val < 0:
                raise CliError(f"第 {idx} 条章节 start 不能为负：{start_val}")
            raw_end = item.get("end")
            end_val: float | None = None
            if raw_end is not None and raw_end != "":
                try:
                    end_val = float(raw_end)
                except (TypeError, ValueError) as exc:
                    raise CliError(f"第 {idx} 条章节 end 不合法：{raw_end!r}") from exc
                if end_val < 0:
                    raise CliError(f"第 {idx} 条章节 end 不能为负：{end_val}")
            marks.append(
                {
                    "id": str(item.get("id") or "").strip(),
                    "start": start_val,
                    "end": end_val,
                    "title": str(item.get("title") or "").strip(),
                }
            )
        label = str(getattr(args, "label", "") or "").strip()[:120] or f"CLI 更新章节（{len(marks)} 条）"
        payload = client.post("/api/chapters", {"marks": marks, "label": label})
        if args.json:
            _json_out(payload)
            return payload
        print(
            f"已更新章节  共 {payload.get('count', len(marks))} 条标记"
            f"（可用 kikusub undo 或 ⌘Z 撤回）"
        )
        return payload

    raise CliError(f"未知的 chapters 子命令：{action}")


def cmd_glossary(client: Client, args) -> dict:
    action = str(getattr(args, "glossary_action", "") or "").strip()
    sensitive = client.is_sensitive()

    if action == "list":
        data = client.get("/api/glossary")
        entries = list(data.get("entries") or [])
        out_arg = str(getattr(args, "out", "") or "").strip()
        out_file = ""
        if out_arg:
            out_path = Path(out_arg).expanduser().resolve()
            out_path.parent.mkdir(parents=True, exist_ok=True)
            out_path.write_text(
                json.dumps(
                    {
                        "entries": entries,
                        "count": len(entries),
                        "media_path": data.get("media_path") or "",
                    },
                    ensure_ascii=False,
                    indent=2,
                )
                + "\n",
                encoding="utf-8",
            )
            out_file = str(out_path)

        if sensitive:
            payload: dict = {
                "count": len(entries),
                "media_path": data.get("media_path") or "",
                "mode": "sensitive",
                "redacted": True,
            }
            if out_file:
                payload["out_file"] = out_file
        else:
            payload = {**data}
            if out_file:
                payload["out_file"] = out_file

        if args.json:
            _json_out(payload)
            return payload
        if sensitive:
            print(f"专名词表  共 {len(entries)} 条  ·  [敏感脱敏]")
            if out_file:
                print(f"已导出    {out_file}（敏感词条未回显到终端）")
            else:
                print("提示      敏感模式下不回显词条正文；如需本地读写请传 --out <file> / set --file <file>")
            return payload
        if not entries:
            print("专名词表为空")
            if out_file:
                print(f"已导出    {out_file}")
            return payload
        rows = [
            [str(item.get("src") or ""), str(item.get("dst") or ""), str(item.get("note") or "")]
            for item in entries
        ]
        print(table(["原文", "指定写法/译法", "备注"], rows, max_widths=[28, 28, 36]))
        print(f"\n共 {len(entries)} 条词表")
        if out_file:
            print(f"已导出    {out_file}")
        return payload

    if action == "add":
        if sensitive:
            raise CliError(
                "敏感隔离模式（sensitive）禁止在命令行参数中明文传敏感词条，"
                "请改用 `kikusub glossary set --file <json>` 本地文件导入"
            )
        src = str(args.src or "").strip()
        dst = str(args.dst or "").strip()
        note = str(getattr(args, "note", "") or "").strip()
        if not src or not dst:
            raise CliError("词条的原文（src）与指定写法/译法（dst）均不能为空")
        current = client.get("/api/glossary")
        entries = list(current.get("entries") or [])
        updated = False
        for item in entries:
            if str(item.get("src") or "").strip() == src:
                item["dst"] = dst
                if note or "note" not in item:
                    item["note"] = note
                updated = True
                break
        if not updated:
            entries.append({"src": src, "dst": dst, "note": note})
        saved = client.post("/api/glossary", {"entries": entries})
        payload = {**saved, "added": not updated, "updated": updated, "src": src, "dst": dst}
        if args.json:
            _json_out(payload)
            return payload
        verb = "已更新词条" if updated else "已添加词条"
        print(f"{verb}  {src} → {dst}（词表共 {saved.get('count', len(entries))} 条）")
        return payload

    if action == "set":
        src_path = Path(args.file).expanduser()
        if not src_path.exists():
            raise CliError(f"词表 JSON 文件不存在：{src_path}")
        try:
            raw = json.loads(src_path.read_text(encoding="utf-8-sig"))
        except ValueError as exc:
            raise CliError(f"不是合法的词表 JSON：{src_path}（{exc}）") from exc
        raw_entries = raw.get("entries") if isinstance(raw, dict) else raw
        if not isinstance(raw_entries, list):
            raise CliError('词表 JSON 需为数组或包含 "entries" 数组的对象')
        entries: list[dict] = []
        for idx, item in enumerate(raw_entries, start=1):
            if not isinstance(item, dict):
                raise CliError(f"第 {idx} 条词表项必须是对象")
            src = str(item.get("src") or item.get("source") or "").strip()
            dst = str(item.get("dst") or item.get("target") or "").strip()
            note = str(item.get("note") or "").strip()
            if not src or not dst:
                raise CliError(f"第 {idx} 条词表项缺少非空的 src/dst")
            entries.append({"src": src, "dst": dst, "note": note})
        saved = client.post("/api/glossary", {"entries": entries})
        if sensitive:
            payload = {
                "count": saved.get("count", len(entries)),
                "media_path": saved.get("media_path") or "",
                "mode": "sensitive",
                "redacted": True,
            }
        else:
            payload = saved
        if args.json:
            _json_out(payload)
            return payload
        tag = " · [敏感脱敏]" if sensitive else ""
        print(f"已更新专名词表  共 {payload.get('count', len(entries))} 条{tag}")
        return payload

    raise CliError(f"未知的 glossary 子命令：{action}")


def cmd_export(client: Client, args) -> dict:
    action = str(getattr(args, "export_action", "") or "").strip()
    track = str(getattr(args, "track", "source") or "source").strip().lower()
    lang = str(getattr(args, "lang", "") or "").strip()
    if track in ("target", "both") and not lang:
        raise CliError("导出译文或双语时必须指定 --lang（如 zh-Hans）")

    start = float(args.start) if getattr(args, "start", None) is not None else None
    end = float(args.end) if getattr(args, "end", None) is not None else None
    chapter_arg = str(getattr(args, "chapter", "") or "").strip()
    if chapter_arg and (start is None and end is None):
        start, end, _ = _resolve_cli_chapter_window(client, chapter_arg)
    if start is not None and start < 0:
        raise CliError(f"起始时间不能为负：{start}")
    if start is not None and end is not None and end <= start:
        raise CliError(f"时间窗不合法：--to ({end}) 必须大于 --from ({start})")
    export_rng = _range_with_tc(start, end) if (start is not None or end is not None) else None

    if action == "srt":
        sensitive = client.is_sensitive()
        fmt = str(getattr(args, "format", "SRT") or "SRT").strip().upper()
        keep_abs = bool(getattr(args, "keep_absolute", False))
        body = {
            "format": fmt,
            "track": track,
            "lang": lang,
            "clip_start": start if start is not None else 0.0,
            "clip_end": end if end is not None else 0.0,
            "clip_label": str(getattr(args, "clip_label", "") or "").strip(),
            "keep_absolute_timeline": keep_abs,
        }
        data = client.post("/api/cues/export", body, timeout=60)
        timeline = str(
            data.get("timeline")
            or (
                "absolute"
                if (start is None and end is None) or keep_abs
                else "clip_relative"
            )
        )
        # 严禁将整份字幕正文回显到 stdout（常规模式防刷屏，敏感模式零泄露）
        payload: dict = {
            "path": data.get("path"),
            "name": data.get("name"),
            "requested_name": data.get("requested_name"),
            "renamed": bool(data.get("renamed")),
            "format": data.get("format") or fmt,
            "count": data.get("count", 0),
            "track": data.get("track") or track,
            "lang": data.get("lang") or lang,
            "clip": data.get("clip"),
            "timeline": timeline,
            "first_cue_tc": data.get("first_cue_tc"),
            "last_cue_tc": data.get("last_cue_tc"),
            "range": export_rng,
            "start_tc": export_rng["start_tc"] if export_rng else None,
            "end_tc": export_rng["end_tc"] if export_rng else None,
            "range_tc": export_rng["range_tc"] if export_rng else "",
            "skipped": data.get("skipped", 0),
            "char_count": len(str(data.get("text") or "")),
        }
        if sensitive:
            payload["mode"] = "sensitive"
            payload["redacted"] = True
        if args.json:
            _json_out(payload)
            return payload
        track_desc = f"{payload['track']}/{payload['lang']}" if payload.get("lang") else payload["track"]
        tag = "  ·  [敏感脱敏]" if sensitive else ""
        print(
            f"已导出字幕  {payload['format']}  ·  {track_desc}  ·  {payload['count']} 条{tag}"
        )
        print(f"路径    {payload.get('path')}")
        tl_label = "片段归零" if timeline == "clip_relative" else "原片绝对时间轴"
        span_desc = (
            f"  ({payload['first_cue_tc']}–{payload['last_cue_tc']})"
            if payload.get("first_cue_tc") and payload.get("last_cue_tc")
            else ""
        )
        print(f"时间轴  {tl_label} ({timeline}){span_desc}")
        if payload.get("renamed"):
            print(f"说明    同名内容不同，已另存为 {payload.get('name')}")
        if payload.get("skipped"):
            print(f"跳过    {payload['skipped']} 条空译文")
        return payload

    if action == "video":
        session = client.get("/api/session")
        media_id = (session.get("media") or {}).get("id") or session.get("media_id") or ""
        if not media_id:
            raise CliError("当前会话没有绑定媒体，请先运行 `kikusub open <media_path>`")
        out_dir_raw = str(getattr(args, "out_dir", "") or "").strip()
        out_dir = str(Path(out_dir_raw).expanduser().resolve()) if out_dir_raw else ""
        body = {
            "media_id": media_id,
            "mode": str(getattr(args, "mode", "burn") or "burn"),
            "track": track,
            "lang": lang,
            "resolution": str(getattr(args, "resolution", "1080p") or "1080p"),
            "preset": str(getattr(args, "preset", "balanced") or "balanced"),
            "aspect": str(getattr(args, "aspect", "source") or "source"),
            "fit_mode": str(getattr(args, "fit_mode", "cover") or "cover"),
            "codec": str(getattr(args, "codec", "h264") or "h264"),
            "color_space": str(getattr(args, "color_space", "auto") or "auto"),
            "performance": str(getattr(args, "performance", "balanced") or "balanced"),
            "export_srt": not bool(getattr(args, "no_srt", False)),
            "write_chapters": not bool(getattr(args, "no_chapters", False)),
            "clip_start": start if start is not None else 0.0,
            "clip_end": end if end is not None else 0.0,
            "clip_label": str(getattr(args, "clip_label", "") or "").strip(),
            "out_dir": out_dir,
        }
        if bool(getattr(args, "plan_only", False)):
            res = client.post("/api/export/plan", body, timeout=60)
            payload = {"plan_only": True, **res}
            if args.json:
                _json_out(payload)
                return payload
            plan = res.get("plan") or {}
            size_str = (
                f"{plan.get('width')}x{plan.get('height')}"
                if plan.get("width") and plan.get("height")
                else body["resolution"]
            )
            print(
                f"导出预案  mode={body['mode']}  ·  track={track}"
                f"{('/' + lang) if lang else ''}  ·  {size_str}  ·  {body['codec']} / {body['preset']}"
            )
            print(f"目录    {res.get('out_dir') or '—'}")
            if plan.get("estimated_mb") is not None:
                print(f"预估    约 {float(plan['estimated_mb']):.1f} MB")
            if not res.get("fonts_ok", True):
                print(f"字体    警告：{res.get('font_error') or '不可用'}")
            for warn in plan.get("warnings") or []:
                print(f"提醒    {warn}")
            return payload

        job = client.post("/api/export", body, timeout=60)
        job_id = str(job.get("id") or "")
        if not job_id:
            raise CliError("服务端没有返回导出任务 id")
        state = _poll_job(
            client,
            job_id,
            timeout=float(args.timeout),
            quiet=bool(getattr(args, "quiet", False)),
            action_name="成片导出",
        )
        result = state.get("result") or {}
        payload = {
            "plan_only": False,
            "job_id": job_id,
            "status": state.get("status") or "done",
            "path": result.get("path"),
            "name": result.get("name"),
            "size": result.get("size"),
            "elapsed": result.get("elapsed"),
            "srt_path": result.get("srt_path"),
            "mode": body["mode"],
            "track": track,
            "lang": lang,
            "range": export_rng,
            "start_tc": export_rng["start_tc"] if export_rng else None,
            "end_tc": export_rng["end_tc"] if export_rng else None,
            "range_tc": export_rng["range_tc"] if export_rng else "",
            "preset": body["preset"],
            "resolution": body["resolution"],
            "codec": body["codec"],
        }
        if args.json:
            _json_out(payload)
            return payload
        size_mb = float(payload["size"] or 0) / (1024 * 1024) if payload.get("size") else 0.0
        elapsed_str = f" · {float(payload['elapsed']):.1f}s" if payload.get("elapsed") is not None else ""
        size_part = f" · {size_mb:.1f} MB" if size_mb > 0 else ""
        print(f"成片已导出  {payload.get('name') or '—'}{size_part}{elapsed_str}")
        print(f"路径    {payload.get('path') or '—'}")
        if payload.get("srt_path"):
            print(f"附带    {payload['srt_path']}")
        return payload

    raise CliError(f"未知的 export 子命令：{action}")


# --------------------------------------------------------------------------- argparse


def build_parser() -> argparse.ArgumentParser:
    # 选项写在子命令前后都要能用：子解析器继承同一组参数，但默认值必须 SUPPRESS，
    # 否则 `kikusub --runtime X project` 会被子解析器的 None 覆盖（踩过）。
    common = argparse.ArgumentParser(add_help=False)
    common.add_argument("--json", action="store_true", help="输出机器可读 JSON（agent 默认用它）")
    common.add_argument("--runtime", default=None, help="runtime.json 路径（默认自动发现）")

    child = argparse.ArgumentParser(add_help=False)
    child.add_argument("--json", action="store_true", default=argparse.SUPPRESS)
    child.add_argument("--runtime", default=argparse.SUPPRESS)

    parser = argparse.ArgumentParser(
        prog="kikusub",
        description="连接正在运行的 KikuSub：全流程导入、转写、扫描探查、重识、编辑、本地模型与导出。",
        parents=[common],
    )
    sub = parser.add_subparsers(dest="command", required=True)

    open_p = sub.add_parser("open", parents=[child], help="导入并绑定媒体（触发 GUI 自动同步打开）")
    open_p.add_argument("path", help="本地媒体文件路径")
    open_p.set_defaults(func=cmd_open)

    transcribe_p = sub.add_parser("transcribe", parents=[child], help="发起整片/区间/双引擎/人声分离转写")
    transcribe_p.add_argument("--engine", default="", help="主引擎 key（如 qwen / whisper / firered / parakeet）")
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
    transcribe_p.add_argument("--timeout", type=float, default=JOB_TIMEOUT, help="等待秒数")
    transcribe_p.set_defaults(func=cmd_transcribe)

    job_p = sub.add_parser("job", parents=[child], help="查看、等待或取消后台长任务（严禁多路 sleep 轮询）")
    job_sub = job_p.add_subparsers(dest="job_action", required=True)

    job_st = job_sub.add_parser("status", parents=[child], help="查看当前活跃任务或指定 job_id 的实时状态与 ETA")
    job_st.add_argument("job_id", nargs="?", default="", help="可选：任务 ID（省略则查当前活跃任务）")
    job_st.set_defaults(func=cmd_job)

    job_wait = job_sub.add_parser("wait", parents=[child], help="单路阻塞等待任务完成并在 stderr 持续输出速率与 ETA")
    job_wait.add_argument("job_id", nargs="?", default="", help="可选：任务 ID（省略则等待当前活跃任务）")
    job_wait.add_argument("--timeout", type=float, default=JOB_TIMEOUT, help="最长等待秒数")
    job_wait.add_argument("--interval", type=float, default=0.5, help="轮询间隔秒数（默认 0.5）")
    job_wait.add_argument("--quiet", action="store_true", help="静默，不向 stderr 打印实时进度")
    job_wait.set_defaults(func=cmd_job)

    job_cancel = job_sub.add_parser("cancel", parents=[child], help="安全取消指定或当前活跃任务")
    job_cancel.add_argument("job_id", nargs="?", default="", help="可选：任务 ID（省略则取消当前活跃任务）")
    job_cancel.set_defaults(func=cmd_job)

    project = sub.add_parser("project", parents=[child], help="工程概览")
    project.set_defaults(func=cmd_project)

    cues = sub.add_parser("cues", parents=[child], help="字幕表 + 电平证据")
    cues.add_argument("--from", dest="start", type=int, default=None, help="起始字幕条号（1-based 序号，非时间码；按时间请用 --from-time）")
    cues.add_argument("--to", dest="end", type=int, default=None, help="结束字幕条号（1-based 序号，含）")
    cues.add_argument("--chapter", default="", help="按章节名或 ID 筛选字幕")
    cues.add_argument("--from-time", type=parse_timecode, default=None, help="按时间码筛选起点（秒或 MM:SS / HH:MM:SS）")
    cues.add_argument("--to-time", type=parse_timecode, default=None, help="按时间码筛选终点（秒或 MM:SS / HH:MM:SS）")
    cues.add_argument("--all", dest="all_scopes", action="store_true", help="忽略会话锁定作用域，查看全片全部字幕")
    cues.add_argument("--with-b", action="store_true", help="附带第二版文本")
    cues.add_argument("--no-metrics", action="store_true", help="不查 raw/vocals dBFS")
    cues.set_defaults(func=cmd_cues)

    cue = sub.add_parser("cue", parents=[child], help="单句详情 + 图片/音频证据导出")
    cue.add_argument("index", type=int)
    cue.add_argument("--with-b", action="store_true", help="附带第二版文本")
    cue.add_argument("--evidence", default="", help="导出目录（生成 frame.jpg / audio-original.wav）")
    cue.set_defaults(func=cmd_cue)

    qa = sub.add_parser("qa", parents=[child], help="质检待核队列（查看 / 批量采纳 / 同步 / 标记）")
    qa.add_argument(
        "qa_action",
        nargs="?",
        choices=["list", "adopt", "sync", "mark", "skip"],
        default="list",
        help="子动作（默认 list；可选 adopt=采纳干净B轨补漏 / sync=同步已覆盖项 / mark / skip）",
    )
    qa.add_argument("--kind", default="", help="list 时只显示某一类（coverage / ensemble / suspect / …）")
    qa.add_argument("--status", default="", help="list 时按状态筛选（pending/done/skipped）；mark 时设为目标状态")
    qa.add_argument("--limit", type=int, default=0, help="最多显示多少条（0 = 全部）")
    qa.add_argument("--ids", action="append", default=[], help="批量操作条目标识（支持逗号分隔或重复传入）")
    qa.add_argument("--resolution", default="", help="mark 时的解决标签（filled / kept / not-speech / checked / handoff）")
    qa.add_argument("--include-weak", action="store_true", help="adopt 时放宽质量过滤（默认仅采纳 clean）")
    qa.add_argument("--skip-noisy", action="store_true", help="adopt 时顺便将纯拟声/复读的 ensemble 项标为 not-speech")
    qa.add_argument("--chapter", default="", help="按章节名或 ID 限定质检范围")
    qa.add_argument("--from", dest="start", type=parse_timecode, default=None, help="按起始时间限定质检范围（秒或 MM:SS）")
    qa.add_argument("--to", dest="end", type=parse_timecode, default=None, help="按结束时间限定质检范围（秒或 MM:SS）")
    qa.add_argument("--all", dest="all_scopes", action="store_true", help="忽略会话锁定作用域，查看/操作全片质检项")
    qa.add_argument("--label", default="", help="写入历史检查点说明")
    qa.set_defaults(func=cmd_qa)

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
    scan_gaps.set_defaults(func=cmd_scan_gaps)

    probe = sub.add_parser("probe", parents=[child], help="任意时间窗波形/电平/多帧网格图/音频探查")
    probe.add_argument("--from", dest="start", type=parse_timecode, required=True, help="区间起始时间（秒或 MM:SS）")
    probe.add_argument("--to", dest="end", type=parse_timecode, required=True, help="区间结束时间（秒或 MM:SS）")
    probe.add_argument("--step", type=float, default=0.25, help="分段 RMS 步长（秒，默认 0.25）")
    probe.add_argument("--frames", type=int, default=0, help="均匀抽取帧数（如 4）")
    probe.add_argument("--grid", action="store_true", help="将抽帧拼成一张带时间戳水印的接触网格图")
    probe.add_argument("--max-width", type=int, default=960, help="网格图或单帧最大宽度（默认 960）")
    probe.add_argument("--audio", action="store_true", help="导出区间 WAV 音频切片")
    probe.add_argument("--out", default="", help="导出文件目录（缺省落盘至临时目录）")
    probe.set_defaults(func=cmd_probe)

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
    diff.set_defaults(func=cmd_diff)

    listen = sub.add_parser("listen", parents=[child], help="用另一个引擎只读重听一句")
    listen.add_argument("index", type=int)
    listen.add_argument("--engine", default="", help="引擎 key（默认挑一个与主稿不同的可复核引擎）")
    listen.add_argument("--separate", action="store_true", help="先分离人声，只听分离轨")
    listen.add_argument("--timeout", type=float, default=JOB_TIMEOUT, help="等待秒数")
    listen.set_defaults(func=cmd_listen)

    retry = sub.add_parser("retry", parents=[child], help="任意区间可调参试探/写回重识")
    retry.add_argument("--from", dest="start", type=parse_timecode, required=True, help="区间起始时间（秒或 MM:SS）")
    retry.add_argument("--to", dest="end", type=parse_timecode, required=True, help="区间结束时间（秒或 MM:SS）")
    retry.add_argument("--engine", default="", help="引擎 key（如 whisper / qwen；默认沿用当前主稿引擎）")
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
    retry.add_argument("--timeout", type=float, default=JOB_TIMEOUT, help="等待秒数")
    retry.set_defaults(func=cmd_retry)

    propose = sub.add_parser("propose", parents=[child], help="提交审阅提案（支持 --apply 自动打检查点并直接生效）")
    propose_sub = propose.add_subparsers(dest="kind", required=True)

    polish = propose_sub.add_parser("polish", parents=[child], help="润色提案 JSON")
    polish.add_argument("--file", required=True)
    polish.add_argument("--apply", action="store_true", help="校验通过后自动打检查点并直接应用")
    polish.set_defaults(func=cmd_propose)

    translate = propose_sub.add_parser("translate", parents=[child], help="翻译提案 JSON")
    translate.add_argument("--file", required=True)
    translate.add_argument("--lang", required=True, help="目标语种（如 zh-Hans）")
    translate.add_argument("--apply", action="store_true", help="校验通过后自动打检查点并直接应用到译文轨")
    translate.set_defaults(func=cmd_propose)

    structure = propose_sub.add_parser("structure", parents=[child], help='结构建议 {"ops":[...]}')
    structure.add_argument("--file", required=True)
    structure.add_argument("--apply", action="store_true", help="解析通过后自动打检查点并应用全部有效操作")
    structure.set_defaults(func=cmd_propose)

    reshape = propose_sub.add_parser("reshape", parents=[child], help="整份或分段重排的新 SRT")
    reshape.add_argument("--file", required=True)
    reshape.add_argument("--from", dest="start", type=int, default=1)
    reshape.add_argument("--to", dest="end", type=int, default=None)
    reshape.add_argument("--apply", action="store_true", help="校验通过后自动打检查点并覆盖该段字幕")
    reshape.set_defaults(func=cmd_propose)

    translate_gap = sub.add_parser("translate-gap", parents=[child], help="补译回填（只写显式条号，不动已核对译文）")
    translate_gap.add_argument("--lang", required=True, help="目标语种（如 zh-Hans）")
    translate_gap.add_argument("--file", required=True, help='补译 JSON 文件（{"items":[{"i":N,"before":"...","after":"..."}]}）')
    translate_gap.add_argument("--apply", action="store_true", help="自动打检查点并写入译文轨（默认仅预检）")
    translate_gap.set_defaults(func=cmd_translate_gap)

    edit_p = sub.add_parser("edit", parents=[child], help="修改单条字幕的文本或起止时间（1 起）")
    edit_p.add_argument("index", type=int, help="字幕条号（1 起）")
    edit_p.add_argument("--text", default=None, help="新正文（sensitive 模式禁止明文传参）")
    edit_p.add_argument("--start", type=parse_timecode, default=None, help="新起始时间（秒或 MM:SS）")
    edit_p.add_argument("--end", type=parse_timecode, default=None, help="新结束时间（秒或 MM:SS）")
    edit_p.add_argument("--label", default="", help="历史操作说明")
    edit_p.set_defaults(func=cmd_edit)

    retime_p = sub.add_parser("retime", parents=[child], help="调整单条字幕的起止时间（1 起）")
    retime_p.add_argument("index", type=int, help="字幕条号（1 起）")
    retime_p.add_argument("--start", type=parse_timecode, default=None, help="新起始时间（秒或 MM:SS）")
    retime_p.add_argument("--end", type=parse_timecode, default=None, help="新结束时间（秒或 MM:SS）")
    retime_p.add_argument("--label", default="", help="历史操作说明")
    retime_p.set_defaults(func=cmd_retime)

    merge_p = sub.add_parser("merge", parents=[child], help="合并连续多条字幕（1 起，一步可撤回）")
    merge_p.add_argument("indices", type=int, nargs="+", help="连续条号（如：12 13）")
    merge_p.set_defaults(func=cmd_merge)

    split_p = sub.add_parser("split", parents=[child], help="在指定时间点处拆分一条字幕（1 起）")
    split_p.add_argument("index", type=int, help="字幕条号（1 起）")
    split_p.add_argument("--at", type=parse_timecode, required=True, help="切分时间点（秒或 MM:SS）")
    split_p.set_defaults(func=cmd_split)

    delete_p = sub.add_parser("delete", parents=[child], help="删除一条或多条字幕（1 起，一步可撤回）")
    delete_p.add_argument("indices", type=int, nargs="+", help="要删除的条号（1 起）")
    delete_p.set_defaults(func=cmd_delete)

    insert_p = sub.add_parser("insert", parents=[child], help="插入一条新字幕（默认按起始时间自动排序定位）")
    insert_p.add_argument("--after", type=int, default=None, help="插在第 N 条之后（0 = 插在最前；省略按 --start 自动定位）")
    insert_p.add_argument("--start", type=parse_timecode, required=True, help="起始时间（秒或 MM:SS）")
    insert_p.add_argument("--end", type=parse_timecode, required=True, help="结束时间（秒或 MM:SS）")
    insert_p.add_argument("--text", default="", help="字幕正文（sensitive 模式禁止明文传参）")
    insert_p.add_argument("--label", default="", help="历史操作说明")
    insert_p.set_defaults(func=cmd_insert)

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
    ho_add.set_defaults(func=cmd_handoff)

    ho_list = handoff_sub.add_parser("list", parents=[child], help="查看当前影片的人耳交接清单")
    ho_list.add_argument("--status", choices=["all", "pending", "resolved"], default="all", help="按状态筛选")
    ho_list.add_argument("--chapter", default="", help="按章节名或 ID 筛选")
    ho_list.add_argument("--from", dest="start", type=parse_timecode, default=None, help="按时间码筛选起点（秒或 MM:SS）")
    ho_list.add_argument("--to", dest="end", type=parse_timecode, default=None, help="按时间码筛选终点（秒或 MM:SS）")
    ho_list.add_argument("--all", dest="all_scopes", action="store_true", help="忽略会话作用域锁，查看整片全部交接")
    ho_list.set_defaults(func=cmd_handoff)

    ho_res = handoff_sub.add_parser("resolve", parents=[child], help="标记某条交接记录为已解决（或 --reopen 重开）")
    ho_res.add_argument("id", help="交接条目 ID")
    ho_res.add_argument("--note", default=None, help="处理备注")
    ho_res.add_argument("--reopen", action="store_true", help="重新标记为 pending")
    ho_res.set_defaults(func=cmd_handoff)

    ho_del = handoff_sub.add_parser("delete", parents=[child], help="删除单条交接记录")
    ho_del.add_argument("id", help="交接条目 ID")
    ho_del.set_defaults(func=cmd_handoff)

    ho_clr = handoff_sub.add_parser("clear", parents=[child], help="清空交接队列")
    ho_clr.add_argument("--only-resolved", action="store_true", help="仅清除已解决项")
    ho_clr.set_defaults(func=cmd_handoff)

    status = sub.add_parser("status", parents=[child], help="工作区与提案版本状态")
    status.set_defaults(func=cmd_status)

    mode = sub.add_parser("mode", parents=[child], help="查询或切换会话安全模式（standard / sensitive）")
    mode.add_argument("target", nargs="?", choices=["standard", "sensitive"], help="目标模式（省略则只查询）")
    mode.add_argument("--no-remember", action="store_true", help="仅改当前会话内存，不按媒体指纹落盘记忆")
    mode.set_defaults(func=cmd_mode)

    checkpoint = sub.add_parser("checkpoint", parents=[child], help="在统一历史栈打一个命名检查点")
    checkpoint.add_argument("label", help="检查点说明（如：润色前备份）")
    checkpoint.set_defaults(func=cmd_checkpoint)

    undo = sub.add_parser("undo", parents=[child], help="撤回上一步工作区操作（对应 ⌘Z）")
    undo.set_defaults(func=cmd_undo)

    redo = sub.add_parser("redo", parents=[child], help="重做下一步工作区操作（对应 ⇧⌘Z）")
    redo.set_defaults(func=cmd_redo)

    history = sub.add_parser("history", parents=[child], help="查看统一历史栈或跳转到指定步骤")
    history.add_argument("--limit", type=int, default=0, help="只显示最近 N 条（0 = 全部）")
    history.add_argument("--jump", type=int, default=None, help="直接跳转到指定历史编号")
    history.set_defaults(func=cmd_history)

    local_llm = sub.add_parser(
        "local-llm",
        parents=[child],
        help="本机 LM Studio 全模态/短批引擎（127.0.0.1 零泄露闭环）",
    )
    llm_sub = local_llm.add_subparsers(dest="local_llm_action", required=True)

    llm_status = llm_sub.add_parser("status", parents=[child], help="探测本机 LM Studio 模型与上下文档位")
    llm_status.add_argument("--base-url", default="", help="覆盖本机 LM Studio 地址")
    llm_status.add_argument("--model", default="", help="覆盖模型标识")
    llm_status.set_defaults(func=cmd_local_llm)

    llm_load = llm_sub.add_parser("load", parents=[child], help="按档位加载/重载本机 LM Studio 模型")
    llm_load.add_argument("--context", type=int, choices=[2048, 4096, 8192], required=True, help="目标上下文档位")
    llm_load.add_argument("--base-url", default="", help="覆盖本机 LM Studio 地址")
    llm_load.add_argument("--model", default="", help="覆盖模型标识")
    llm_load.set_defaults(func=cmd_local_llm)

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
    llm_vision.set_defaults(func=cmd_local_llm)

    llm_ocr = llm_sub.add_parser(
        "vision-ocr",
        parents=[child],
        help="本机高清单帧画面文字（On-Screen Text）边界定位与 OCR 入轨",
    )
    llm_ocr.add_argument("--from", dest="start", type=parse_timecode, required=True, help="起始时间（秒或 MM:SS）")
    llm_ocr.add_argument("--to", dest="end", type=parse_timecode, required=True, help="结束时间（秒或 MM:SS）")
    llm_ocr.add_argument("--apply", action="store_true", help="将识别出的画面文字安全插入字幕轨（单步可撤销，译文保序）")
    llm_ocr.add_argument("--prefix", default="", help="可选条目前缀（默认留空纯文本，如 '【画面】'）")
    llm_ocr.add_argument("--max-calls", dest="max_vlm_calls", type=int, default=6, help="最大本机 VLM 调用次数（1–12，默认 6）")
    llm_ocr.add_argument("--max-edge", type=int, default=1280, help="单帧高清 OCR 最长边像素（320–1920，默认 1280）")
    llm_ocr.add_argument("--step", dest="step_s", type=float, default=0.5, help="帧差缩略图采样步长（秒，默认 0.5）")
    llm_ocr.add_argument("--no-resolve-handoff", action="store_true", help="入轨时不自动消化重叠的视觉/静音人耳交接项")
    llm_ocr.add_argument("--handoff-id", default="", help="指定一并消化的人耳交接条目 ID")
    llm_ocr.add_argument("--ensure-context", action="store_true", help="未加载时先按 2048 档位加载")
    llm_ocr.add_argument("--base-url", default="", help="覆盖本机 LM Studio 地址")
    llm_ocr.add_argument("--model", default="", help="覆盖模型标识")
    llm_ocr.set_defaults(func=cmd_local_llm)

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
    llm_arb.set_defaults(func=cmd_local_llm)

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
    llm_polish.add_argument("--base-url", default="", help="覆盖本机 LM Studio 地址")
    llm_polish.add_argument("--model", default="", help="覆盖模型标识")
    llm_polish.set_defaults(func=cmd_local_llm)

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
    llm_trans.add_argument("--base-url", default="", help="覆盖本机 LM Studio 地址")
    llm_trans.add_argument("--model", default="", help="覆盖模型标识")
    llm_trans.set_defaults(func=cmd_local_llm)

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
    llm_scan.set_defaults(func=cmd_local_llm)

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
    llm_struct.set_defaults(func=cmd_local_llm)

    llm_cancel = llm_sub.add_parser("cancel", parents=[child], help="协作取消当前正在运行的本地短批任务（默认保留已完成批次）")
    llm_cancel.set_defaults(func=cmd_local_llm)

    llm_traces = llm_sub.add_parser("traces", parents=[child], help="查看本地 LM Studio 完整交互留痕回放页路径（零正文）")
    llm_traces.add_argument("--limit", type=int, default=30, help="最多列出最近 N 个场次")
    llm_traces.set_defaults(func=cmd_local_llm)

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
    struct_chk.set_defaults(func=cmd_structure_check)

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
        choices=["trailing", "all", "keep"],
        default="trailing",
        help="译文省略号处理（默认 trailing：清行首尾及行尾 ！？!? 前，句中单 … 规范为 ……）",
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
    clean_p.set_defaults(func=cmd_clean_punct)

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
    clean_f.set_defaults(func=cmd_clean_fillers)

    fillers_p = sub.add_parser("fillers", parents=[child], help="读写用户句首词表（自加 / 别删）")
    fillers_sub = fillers_p.add_subparsers(dest="fillers_action", required=True)

    fillers_list = fillers_sub.add_parser("list", parents=[child], help="查看自加词与别删词")
    fillers_list.set_defaults(func=cmd_fillers)

    fillers_add = fillers_sub.add_parser(
        "add",
        parents=[child],
        help="加一个句首词（一律归入安全档；要「加了但不删」用 mute）",
    )
    fillers_add.add_argument("term", help="要加入的词（如 うぅ）")
    fillers_add.set_defaults(func=cmd_fillers)

    fillers_mute = fillers_sub.add_parser("mute", parents=[child], help="设为「以后别删这个词」（优先级最高）")
    fillers_mute.add_argument("term", help="不再删的词（如 あー）")
    fillers_mute.set_defaults(func=cmd_fillers)

    fillers_unmute = fillers_sub.add_parser("unmute", parents=[child], help="取消「以后别删」，恢复可删")
    fillers_unmute.add_argument("term", help="恢复可删的词")
    fillers_unmute.set_defaults(func=cmd_fillers)

    fillers_rm = fillers_sub.add_parser("remove", parents=[child], help="从自加 / 别删两个列表里都移除")
    fillers_rm.add_argument("term", help="要移除的词")
    fillers_rm.set_defaults(func=cmd_fillers)

    diag_p = sub.add_parser("diag", parents=[child], help="面向 Agent 复盘的结构化诊断摘要（零正文泄露）")
    diag_p.add_argument("--run", default="latest", help="场次名称（默认 latest）")
    diag_p.add_argument("--day", action="store_true", help="聚合全天同片全部场次（默认只汇总当前会话/最近一轮）")
    diag_p.add_argument("--list", dest="list_runs", action="store_true", help="列出近期所有诊断场次")
    diag_p.add_argument("--limit", type=int, default=20, help="--list 最多显示条数")
    diag_p.add_argument("--anomalies", action="store_true", help="只看自动检出的反模式/耗时告警")
    diag_p.add_argument("--events", action="store_true", help="附带最近事件流（零正文）")
    diag_p.add_argument("--max-events", type=int, default=120, help="--events 最多附带条数")
    diag_p.set_defaults(func=cmd_diag)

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
    diag_bundle_p.set_defaults(func=cmd_diag_bundle, diag_action="bundle")
    diag_files_p = diag_sub.add_parser(
        "bundles", parents=[child], help="列出已生成的诊断包（只保留最近 5 份）"
    )
    diag_files_p.set_defaults(func=cmd_diag_bundle, diag_action="list")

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
    relay_exp.set_defaults(func=cmd_relay)

    relay_imp = relay_sub.add_parser("import", parents=[child], help="校验人工填回的结果文件，组装标准提案并可选一键应用")
    relay_imp.add_argument("--dir", required=True, help="中转包目录路径")
    relay_imp.add_argument("--apply", action="store_true", help="校验通过后自动前置检查点并一步应用")
    relay_imp.add_argument("--no-save", action="store_true", help="不落盘标准提案文件")
    relay_imp.add_argument("--label", default="", help="前置检查点说明")
    relay_imp.set_defaults(func=cmd_relay)

    chapters = sub.add_parser("chapters", parents=[child], help="读写工程章节/时刻点标记")
    chapters_sub = chapters.add_subparsers(dest="chapters_action", required=True)

    ch_list = chapters_sub.add_parser("list", parents=[child], help="查看当前媒体的章节标记")
    ch_list.add_argument("--out", default="", help="可选：同时导出章节 JSON 到本地文件")
    ch_list.set_defaults(func=cmd_chapters)

    ch_set = chapters_sub.add_parser("set", parents=[child], help="从 JSON 文件整表保存章节标记（一步可撤回）")
    ch_set.add_argument("--file", required=True, help='章节 JSON 文件（{"marks":[...]} 或 [...]）')
    ch_set.add_argument("--label", default="", help="历史操作说明")
    ch_set.set_defaults(func=cmd_chapters)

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
    ch_add.set_defaults(func=cmd_chapters)

    ch_rename = chapters_sub.add_parser("rename", parents=[child], help="重命名指定章节并自动同步活跃作用域（单步可撤回）")
    ch_rename.add_argument("target", help="章节 ID 或标题（支持唯一子串）")
    ch_rename.add_argument("--to", required=True, help="新标题")
    ch_rename.set_defaults(func=cmd_chapters)

    ch_rm = chapters_sub.add_parser("remove", parents=[child], help="删除指定章节或时刻点（单步可撤回）")
    ch_rm.add_argument("target", help="章节 ID 或标题（支持唯一子串）")
    ch_rm.add_argument(
        "--auto-renumber",
        dest="auto_renumber",
        action=argparse.BooleanOptionalAction,
        default=None,
        help="删除后是否按时间自动重排模板编号（默认跟随系统设置）",
    )
    ch_rm.set_defaults(func=cmd_chapters)

    ch_renum = chapters_sub.add_parser("renumber", parents=[child], help="按时间顺序重排章节模板编号（单步可撤回）")
    ch_renum.add_argument("--all", action="store_true", help="连同用户自定义名称的区间章节一并按模板重排")
    ch_renum.set_defaults(func=cmd_chapters)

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
    ch_split.set_defaults(func=cmd_chapters)

    scope_p = sub.add_parser("scope", parents=[child], help="锁定/查看/解除会话级活跃作用域（章节或时间区间）")
    scope_sub = scope_p.add_subparsers(dest="scope_action", required=True)

    sc_set = scope_sub.add_parser("set", parents=[child], help="锁定当前作用域到指定章节或时间区间")
    sc_set.add_argument("--chapter", default="", help="章节名或 ID")
    sc_set.add_argument("--from", dest="start", type=parse_timecode, default=None, help="起始时间（秒或 MM:SS / HH:MM:SS）")
    sc_set.add_argument("--to", dest="end", type=parse_timecode, default=None, help="结束时间（秒或 MM:SS / HH:MM:SS）")
    sc_set.add_argument("--label", default="", help="自定义作用域标签")
    sc_set.set_defaults(func=cmd_scope)

    sc_show = scope_sub.add_parser("show", parents=[child], help="查看当前会话活跃作用域")
    sc_show.set_defaults(func=cmd_scope)

    sc_clear = scope_sub.add_parser("clear", parents=[child], help="清除活跃作用域锁定")
    sc_clear.set_defaults(func=cmd_scope)

    glossary = sub.add_parser("glossary", parents=[child], help="读写项目级专名词表（敏感模式支持文件读写不回显）")
    glossary_sub = glossary.add_subparsers(dest="glossary_action", required=True)

    gl_list = glossary_sub.add_parser("list", parents=[child], help="查看或导出专名词表")
    gl_list.add_argument("--out", default="", help="可选：导出词表 JSON 到本地文件（敏感模式不回显 stdout）")
    gl_list.set_defaults(func=cmd_glossary)

    gl_add = glossary_sub.add_parser("add", parents=[child], help="添加或更新一条专名词条（敏感模式禁用，请改用 set --file）")
    gl_add.add_argument("src", help="原文术语")
    gl_add.add_argument("dst", help="指定写法或译法")
    gl_add.add_argument("--note", default="", help="可选备注")
    gl_add.set_defaults(func=cmd_glossary)

    gl_set = glossary_sub.add_parser("set", parents=[child], help="从 JSON 文件整表写入专名词表")
    gl_set.add_argument("--file", required=True, help='词表 JSON 文件（{"entries":[...]} 或 [...]）')
    gl_set.set_defaults(func=cmd_glossary)

    lexicon_p = sub.add_parser(
        "lexicon",
        parents=[child],
        help="跨影片个人词库：速查 / 收录 / 导出 / 批匹配（敏感模式只回计数或落文件）",
    )
    lexicon_sub = lexicon_p.add_subparsers(dest="lexicon_action", required=True)

    lx_search = lexicon_sub.add_parser("search", parents=[child], help="按假名 / 罗马音 / 错写 / 释义翻找（多字段子串）")
    lx_search.add_argument("query", nargs="?", default="", help="查询串（空 = 最近更新的 20 张）")
    lx_search.add_argument("--kind", default="", help="只保留某类：mishearing / chunk / term")
    lx_search.add_argument("--limit", type=int, default=0, help="最多返回几张（默认 20）")
    lx_search.add_argument("--out", default="", help="可选：导出命中 JSON 到本地文件（敏感模式不回显 stdout）")
    lx_search.set_defaults(func=cmd_lexicon)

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
    lx_add.set_defaults(func=cmd_lexicon)

    lx_export = lexicon_sub.add_parser("export", parents=[child], help="导出整份词库到本地文件（唯一的读出口）")
    lx_export.add_argument(
        "--out",
        default="",
        help="导出文件路径（必须给：响应里不回正文，所以没有默认值）",
    )
    lx_export.add_argument(
        "--format",
        type=lambda s: s.lower(),
        choices=["json", "csv"],
        default="json",
        help="导出格式（默认 json）",
    )
    lx_export.set_defaults(func=cmd_lexicon)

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
    lx_match.set_defaults(func=cmd_lexicon)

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
    exp_srt.set_defaults(func=cmd_export)

    exp_vid = export_sub.add_parser("video", parents=[child], help="规划或压制带字幕成片")
    exp_vid.add_argument("--plan-only", action="store_true", help="仅规划导出参数与预估体积，不执行编码")
    exp_vid.add_argument("--mode", choices=["burn", "soft", "copy"], default="burn", help="字幕封装方式（默认 burn）")
    exp_vid.add_argument(
        "--track",
        choices=["source", "target", "both"],
        default="source",
        help="字幕轨道（默认 source）",
    )
    exp_vid.add_argument("--lang", default="", help="译文语种（track=target|both 必填，如 zh-Hans）")
    exp_vid.add_argument(
        "--preset",
        choices=["small", "balanced", "high", "ultra"],
        default="balanced",
        help="码率画质档位（默认 balanced）",
    )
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
    exp_vid.add_argument("--chapter", default="", help="按章节名或 ID 导出片段成片")
    exp_vid.add_argument("--from", dest="start", type=parse_timecode, default=None, help="片段起始时间（秒或 MM:SS）")
    exp_vid.add_argument("--to", dest="end", type=parse_timecode, default=None, help="片段结束时间（秒或 MM:SS）")
    exp_vid.add_argument("--clip-label", default="", help="片段文件名标签")
    exp_vid.add_argument("--out-dir", default="", help="自定义成片导出目录")
    exp_vid.add_argument("--no-srt", action="store_true", help="不同时附带导出 SRT")
    exp_vid.add_argument("--no-chapters", action="store_true", help="不写入章节元数据")
    exp_vid.add_argument("--quiet", action="store_true", help="静默，不向 stderr 打印编码进度")
    exp_vid.add_argument("--timeout", type=float, default=JOB_TIMEOUT, help="等待秒数")
    exp_vid.set_defaults(func=cmd_export)

    return parser


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    try:
        client = connect(args.runtime)
        cmd_name = str(getattr(args, "command", "") or "")
        for sub_attr in ("job_action", "scope_action", "local_llm_action", "handoff_action", "relay_action", "chapters_action", "glossary_action", "export_action"):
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
