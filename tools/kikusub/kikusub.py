#!/usr/bin/env python3
"""`kikusub` — 连接正在运行的 KikuSub，读取工程证据、提交审阅提案。

它是**纯 stdlib 客户端**（urllib + json + pathlib），不 import `core/`、不加载
模型、不读写字幕。端口与 token 来自 sidecar 写的 `runtime.json`（0600）。

三条红线：

1. **只读证据**：`project / cues / cue / qa / listen` 都不改字幕；`listen` 只是
   用另一个引擎把这一句重听一遍，输出文本，不写回会话。
2. **提案只提交、不应用**：`propose` 走现有 `/api/ai/proposal`、
   `/api/ai/structure/from-json`、`/api/ai/reshape/proposal`，digest 校验由
   服务端完成；应用永远由用户在 KikuSub 里点。
3. **不给 Agent 猜路径**：找不到运行中的 App 时直接报清楚，不扫描磁盘、不新建会话。
"""

from __future__ import annotations

import argparse
import base64
import json
import os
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
    def __init__(self, message: str, code: int = EXIT_USAGE, *, status: int | None = None) -> None:
        super().__init__(message)
        self.code = code
        self.status = status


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
        if actor_label:
            request.add_header("X-Kikusub-Actor-Label", actor_label[:120])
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
            try:
                parsed = json.loads(payload.decode("utf-8"))
                detail = str(parsed.get("detail") or "")
                errors = [str(item) for item in (parsed.get("errors") or [])]
            except (ValueError, UnicodeDecodeError):
                detail = payload.decode("utf-8", "replace")[:400]
            message = detail or f"HTTP {exc.code}"
            if errors:
                message += "\n  - " + "\n  - ".join(errors)
            raise CliError(message, EXIT_USAGE, status=exc.code) from exc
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
        return f"{hours}:{minutes:02d}:{secs:02d}"
    return f"{minutes:02d}:{secs:02d}"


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


def cmd_cues(client: Client, args) -> dict:
    sensitive = client.is_sensitive()
    snapshot = client.get("/api/cues")
    cues = snapshot.get("cues") or []
    total = len(cues)
    start = max(1, int(args.start))
    end = min(total, int(args.end)) if args.end else total
    if start > end:
        raise CliError(f"范围不合法：第 {start}–{end} 条（共 {total} 条）")
    window = cues[start - 1 : end]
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


def cmd_qa(client: Client, args) -> dict:
    sensitive = client.is_sensitive()
    payload = client.get("/api/qa")
    items = payload.get("items") or []
    if args.kind:
        items = [item for item in items if (item.get("kind") or "") == args.kind]
    if args.limit:
        items = items[: int(args.limit)]
    if sensitive:
        safe_items = [_redact_qa_item(item) for item in items]
        out_payload = {
            "phase": payload.get("phase"),
            "engine": payload.get("engine"),
            "detached": bool(payload.get("detached")),
            "total": len(payload.get("items") or []),
            "items": safe_items,
            "mode": "sensitive",
            "redacted": True,
        }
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
    job = client.post("/api/jobs", body)
    job_id = str(job.get("id") or "")
    if not job_id:
        raise CliError("服务端没有返回任务 id")
    started = time.time()
    last_stage = ""
    while True:
        if time.time() - started > float(args.timeout):
            raise CliError(f"重听超时（{args.timeout:.0f}s），任务仍在跑：{job_id}", EXIT_JOB_FAILED)
        state = client.get(f"/api/jobs/{job_id}", timeout=15)
        status = state.get("status")
        stage = str(state.get("stage") or "")
        if stage and stage != last_stage and not args.json:
            print(f"… {stage}", file=sys.stderr)
            last_stage = stage
        if status in {"done", "error", "cancelled"}:
            break
        time.sleep(0.4)
    if status != "done":
        raise CliError(f"重听失败：{state.get('error') or status}", EXIT_JOB_FAILED)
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


def cmd_propose(client: Client, args) -> dict:
    path = Path(args.file).expanduser()
    if not path.exists():
        raise CliError(f"提案文件不存在：{path}")
    if args.kind == "structure":
        text = _decode_srt(path, "")
        payload = client.post("/api/ai/structure/from-json", {"text": text})
        summary = {
            "kind": "structure",
            "path": payload.get("path"),
            "ops": len(payload.get("ops") or []),
            "summary": payload.get("summary"),
            "warnings": payload.get("warnings") or [],
        }
    elif args.kind == "reshape":
        text = _decode_srt(path, "")
        body = {"text": text, "from_index": int(args.start), "to_index": args.end}
        payload = client.post("/api/ai/reshape/proposal", body)
        summary = {
            "kind": "reshape",
            "path": payload.get("path"),
            "count": payload.get("count"),
            "range": payload.get("range"),
        }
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
        }
    summary["next"] = "已提交到审阅队列；回 KikuSub 对照后手动应用，agent 不直接改字幕。"
    if args.json:
        _json_out(summary)
        return summary
    print(f"已提交  {summary['kind']} → {summary.get('path')}")
    if summary.get("count") is not None:
        print(f"条目    {summary['count']} 条" + (f"  ·  范围 {summary['range']}" if summary.get("range") else ""))
    if summary.get("ops") is not None:
        print(f"操作    {summary['ops']} 项  ·  {summary.get('summary') or ''}")
    for warning in summary.get("warnings") or []:
        print(f"提醒    {warning}")
    print(summary["next"])
    return summary


def cmd_scan_gaps(client: Client, args) -> dict:
    params: dict[str, str] = {
        "start": f"{float(args.start):.3f}",
        "min_gap": f"{float(args.min_gap):.3f}",
        "min_run": f"{float(args.min_run):.3f}",
        "max_items": str(max(0, int(args.max_items))),
        "use_vocals": "0" if args.no_vocals else "1",
        "per_gap_limit": str(max(0, int(args.per_gap_limit))),
        "sort": str(args.sort or "score"),
    }
    if args.end is not None:
        params["end"] = f"{float(args.end):.3f}"
    query = urllib.parse.urlencode(params)
    payload = client.get(f"/api/evidence/gaps?{query}", timeout=180)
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

    payload = {**metrics, "exports": exports}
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
    query = urllib.parse.urlencode(
        {
            "diff": "1",
            "ignore_punct": "0" if args.strict_punct else "1",
            "scope": str(args.scope or "auto"),
        }
    )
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
            if float(row.get("ratio") or 0.0) > float(args.low_sim):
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
        description="连接正在运行的 KikuSub：读工程/证据、提交审阅提案（不改字幕）。",
        parents=[common],
    )
    sub = parser.add_subparsers(dest="command", required=True)

    project = sub.add_parser("project", parents=[child], help="工程概览")
    project.set_defaults(func=cmd_project)

    cues = sub.add_parser("cues", parents=[child], help="字幕表 + 电平证据")
    cues.add_argument("--from", dest="start", type=int, default=1, help="起始条号（1 起）")
    cues.add_argument("--to", dest="end", type=int, default=0, help="结束条号（含）")
    cues.add_argument("--with-b", action="store_true", help="附带第二版文本")
    cues.add_argument("--no-metrics", action="store_true", help="不查 raw/vocals dBFS")
    cues.set_defaults(func=cmd_cues)

    cue = sub.add_parser("cue", parents=[child], help="单句详情 + 图片/音频证据导出")
    cue.add_argument("index", type=int)
    cue.add_argument("--with-b", action="store_true", help="附带第二版文本")
    cue.add_argument("--evidence", default="", help="导出目录（生成 frame.jpg / audio-original.wav）")
    cue.set_defaults(func=cmd_cue)

    qa = sub.add_parser("qa", parents=[child], help="质检待核队列")
    qa.add_argument("--kind", default="", help="只显示某一类（missed / suspect / …）")
    qa.add_argument("--limit", type=int, default=0, help="最多显示多少条（0 = 全部）")
    qa.set_defaults(func=cmd_qa)

    scan_gaps = sub.add_parser("scan-gaps", parents=[child], help="全片/区间可调参空洞扫描")
    scan_gaps.add_argument("--from", dest="start", type=float, default=0.0, help="扫描起始秒数")
    scan_gaps.add_argument("--to", dest="end", type=float, default=None, help="扫描结束秒数")
    scan_gaps.add_argument("--min-gap", type=float, default=2.5, help="最小空白间隙（秒，默认 2.5）")
    scan_gaps.add_argument("--min-run", type=float, default=0.6, help="最短发声时长（秒，默认 0.6）")
    scan_gaps.add_argument("--max-items", type=int, default=200, help="最多返回条数（0 = 不限）")
    scan_gaps.add_argument("--per-gap-limit", type=int, default=0, help="单间隙最多保留条数（0 = 不限）")
    scan_gaps.add_argument("--no-vocals", action="store_true", help="忽略人声分离缓存，强制测原声轨")
    scan_gaps.add_argument("--sort", choices=["score", "time"], default="score", help="排序方式")
    scan_gaps.set_defaults(func=cmd_scan_gaps)

    probe = sub.add_parser("probe", parents=[child], help="任意时间窗波形/电平/多帧网格图/音频探查")
    probe.add_argument("--from", dest="start", type=float, required=True, help="区间起始秒数")
    probe.add_argument("--to", dest="end", type=float, required=True, help="区间结束秒数")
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
        help="仅显示相似度低于阈值的差异行（不传值默认 0.7）",
    )
    diff.add_argument("--only-a", action="store_true", help="仅显示主稿独有行（only_a）")
    diff.add_argument("--only-b", action="store_true", help="仅显示第二版独有行（only_b）")
    diff.add_argument("--from", dest="start", type=int, default=1, help="起始 A 条号（1 起）")
    diff.add_argument("--to", dest="end", type=int, default=0, help="结束 A 条号（含，0 = 全部）")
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

    propose = sub.add_parser("propose", parents=[child], help="提交审阅提案（不应用）")
    propose_sub = propose.add_subparsers(dest="kind", required=True)

    polish = propose_sub.add_parser("polish", parents=[child], help="润色提案 JSON")
    polish.add_argument("--file", required=True)
    polish.set_defaults(func=cmd_propose)

    translate = propose_sub.add_parser("translate", parents=[child], help="翻译提案 JSON")
    translate.add_argument("--file", required=True)
    translate.add_argument("--lang", required=True, help="目标语种（如 zh-Hans）")
    translate.set_defaults(func=cmd_propose)

    structure = propose_sub.add_parser("structure", parents=[child], help='结构建议 {"ops":[...]}')
    structure.add_argument("--file", required=True)
    structure.set_defaults(func=cmd_propose)

    reshape = propose_sub.add_parser("reshape", parents=[child], help="整份重排的新 SRT")
    reshape.add_argument("--file", required=True)
    reshape.add_argument("--from", dest="start", type=int, default=1)
    reshape.add_argument("--to", dest="end", type=int, default=None)
    reshape.set_defaults(func=cmd_propose)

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
    return parser


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    try:
        client = connect(args.runtime)
        args.func(client, args)
        return 0
    except CliError as exc:
        print(f"kikusub: {exc}", file=sys.stderr)
        return exc.code
    except KeyboardInterrupt:
        print("kikusub: 已中断", file=sys.stderr)
        return 130


if __name__ == "__main__":
    sys.exit(main())
