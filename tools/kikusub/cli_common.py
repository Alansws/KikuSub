"""`kikusub` CLI 公共基础设施：运行时发现、HTTP Client、格式化与通用参数解析。

纯 stdlib，不 import `core/` / `server/`（G1 P5）。
"""

from __future__ import annotations

import argparse
import json
import os
import sys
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


# 与 core/short_clip.py 保持一致（cli_common 纯 stdlib 不 import core/）
WHOLE_CLIP_MAX_S = 12.0
LOW_THRESHOLD_MAX_S = 20.0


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


def session_pin_path() -> Path | None:
    pin_file = os.environ.get("KIKUSUB_PROJECT_FILE", "").strip()
    if pin_file:
        return Path(pin_file).expanduser()
    ws_dir = os.environ.get("GEMINI_WORKSPACE_DIR", "").strip()
    if ws_dir:
        return Path(ws_dir).expanduser() / ".kikusub_project"
    return None


def read_pinned_project() -> str:
    path = session_pin_path()
    if path is None or not path.is_file():
        return ""
    try:
        lines = path.read_text("utf-8").splitlines()
    except (OSError, ValueError):
        return ""
    return lines[0].strip() if lines else ""


def write_pinned_project(project_id: str) -> Path:
    pid = str(project_id or "").strip()
    path = session_pin_path()
    if not pid or path is None:
        raise CliError(
            "当前环境未设置 KIKUSUB_PROJECT_FILE 或 GEMINI_WORKSPACE_DIR，无法写入会话 Pin 文件；请显式传 --project <id> 或设 KIKUSUB_PROJECT_FILE",
            EXIT_USAGE,
        )
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(f"{pid}\n", encoding="utf-8")
    return path


def clear_pinned_project() -> tuple[bool, Path | None]:
    path = session_pin_path()
    if path is not None and path.exists():
        path.unlink()
        return True, path
    return False, path


def session_lease_path() -> Path | None:
    """会话级租约文件路径：仅认 ``KIKUSUB_LEASE_FILE`` 或 ``GEMINI_WORKSPACE_DIR``，绝不落共享路径。"""
    lease_file = os.environ.get("KIKUSUB_LEASE_FILE", "").strip()
    if lease_file:
        return Path(lease_file).expanduser()
    ws_dir = os.environ.get("GEMINI_WORKSPACE_DIR", "").strip()
    if ws_dir:
        return Path(ws_dir).expanduser() / ".kikusub_lease"
    return None


def read_session_lease() -> str:
    path = session_lease_path()
    if path is None or not path.is_file():
        return ""
    try:
        lines = path.read_text("utf-8").splitlines()
    except (OSError, ValueError):
        return ""
    return lines[0].strip() if lines else ""


def write_session_lease(lease_id: str) -> Path | None:
    lid = str(lease_id or "").strip()
    path = session_lease_path()
    if not lid or path is None:
        return None
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(f"{lid}\n", encoding="utf-8")
    return path


def clear_session_lease() -> tuple[bool, Path | None]:
    path = session_lease_path()
    if path is not None and path.exists():
        path.unlink()
        return True, path
    return False, path


def _pid_alive(pid: int) -> bool:
    if pid <= 0:
        return False
    try:
        os.kill(pid, 0)
    except PermissionError:
        return True
    except OSError:
        return False
    return True


class Client:
    def __init__(self, runtime: dict, *, actor: str | None = None, lease: str = "") -> None:
        self.port = int(runtime.get("port") or 0)
        self.token = str(runtime.get("token") or "")
        self.project_id = str(runtime.get("active_project_id") or runtime.get("session_id") or "")
        self.project_pinned: bool = False
        self.project_source: str = "runtime"
        self.pid = int(runtime.get("pid") or 0)
        self.version = str(runtime.get("api_version") or "")
        self.actor = str(actor or os.environ.get("KIKUSUB_ACTOR") or "cli").strip() or "cli"
        self.lease = str(lease or "").strip()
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
        headers: dict[str, str] | None = None,
    ):
        data = None if body is None else json.dumps(body, ensure_ascii=False).encode("utf-8")
        request = urllib.request.Request(self.base + path, data=data, method=method)
        request.add_header("Authorization", f"Bearer {self.token}")
        if self.project_id:
            request.add_header("X-Kikusub-Project", self.project_id)
        if self.actor:
            request.add_header("X-Kikusub-Actor", self.actor)
        if self.lease:
            request.add_header("X-KikuSub-Lease", self.lease)
        if self.command:
            request.add_header("X-Kikusub-Command", self.command[:64])
        if actor_label:
            # HTTP 头只能装 latin-1：中文标签先百分号编码，服务端用 unquote 还原
            # （server/deps.py:actor_label）。否则 urllib 会直接抛 UnicodeEncodeError。
            request.add_header(
                "X-Kikusub-Actor-Label",
                urllib.parse.quote(str(actor_label).strip()[:120], safe=""),
            )
        if headers:
            for k, v in headers.items():
                if v is not None and str(v) != "":
                    request.add_header(str(k), str(v))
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
        if self.project_id:
            request.add_header("X-Kikusub-Project", self.project_id)
        if self.actor:
            request.add_header("X-Kikusub-Actor", self.actor)
        if self.lease:
            request.add_header("X-KikuSub-Lease", self.lease)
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
    """写操作前置静默自动里程碑：失败时静默降级不阻塞主命令。"""
    if not enabled:
        return None
    clean = str(label or "").strip()[:80] or "CLI 自动存档"
    try:
        return client.post(
            "/api/cues/milestones",
            {
                "title": clean,
                "kind": "auto",
                "category": "agent_pre_op",
                "silent_timeline": True,
            },
        )
    except Exception:  # noqa: BLE001 - 里程碑创建失败不能阻断主命令
        return None


def connect(
    explicit: str | None,
    *,
    project_id: str | None = None,
    lease: str | None = None,
    require_project: bool = False,
) -> Client:
    arg_lease = str(lease or "").strip()
    env_lease = os.environ.get("KIKUSUB_LEASE", "").strip()
    file_lease = read_session_lease()
    resolved_lease = arg_lease or env_lease or file_lease
    arg_pid = str(project_id or "").strip()
    env_pid = os.environ.get("KIKUSUB_PROJECT", "").strip()
    pin_pid = read_pinned_project()
    if arg_pid:
        override_pid, project_source, project_pinned = arg_pid, "arg", True
    elif env_pid:
        override_pid, project_source, project_pinned = env_pid, "env", True
    elif pin_pid:
        override_pid, project_source, project_pinned = pin_pid, "pin_file", True
    else:
        override_pid, project_source, project_pinned = "", "runtime", False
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
        client = Client(data, lease=resolved_lease)
        client.project_source = project_source
        client.project_pinned = project_pinned
        if override_pid:
            client.project_id = override_pid
        try:
            client.get("/api/health", timeout=3)
        except CliError as exc:
            tried.append(f"{path}（{exc}）")
            continue
        strict_env = os.environ.get("KIKUSUB_REQUIRE_PROJECT", "").strip().lower() in {"1", "true", "yes"}
        if require_project and strict_env and not client.project_pinned:
            raise CliError(
                "已启用 KIKUSUB_REQUIRE_PROJECT 防漂移门禁：请显式传 --project <id>、设 KIKUSUB_PROJECT，或先执行 `kikusub project pin <id>`。",
                EXIT_USAGE,
            )
        if require_project and not client.project_id:
            raise CliError(
                "KikuSub 正在运行，但尚未打开任何工程。请先在界面打开影片，或运行 `kikusub open <路径>` / `kikusub project list`。",
                EXIT_NOT_RUNNING,
            )
        return client
    detail = "\n  ".join(tried) if tried else "没有找到 runtime.json"
    raise CliError(
        "没有找到正在运行的 KikuSub。先打开应用，再运行 `kikusub`。\n  已检查：\n  " + detail,
        EXIT_NOT_RUNNING,
    )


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


def _redact_text_meta(text: str | None) -> int:
    return len(str(text or ""))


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


def _parse_handoff_time(value) -> float:
    if isinstance(value, (int, float)) and not isinstance(value, bool):
        return float(value)
    return parse_timecode(str(value))


def _parse_cli_time(raw: str, label: str) -> float:
    try:
        return _parse_handoff_time(raw)
    except Exception as exc:
        raise CliError(f"{label} 时间格式不合法：{raw!r}（{exc}）") from exc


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
    if "parakeet" in raw or "transcribepsy" in raw:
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
    return_on_timeout: bool = False,
) -> dict:
    started = time.time()
    last_stage = ""
    last_pct = -1
    last_print_at = 0.0
    while True:
        state = client.get(f"/api/jobs/{job_id}", timeout=15)
        now = time.time()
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
        if status == "done":
            return state
        if status in {"error", "cancelled"}:
            raise CliError(f"{action_name}失败：{state.get('error') or status}", EXIT_JOB_FAILED)
        remaining = float(timeout) - (now - started)
        if remaining <= 0:
            if return_on_timeout:
                return {**state, "timed_out": True}
            raise CliError(f"{action_name}超时（{timeout:.0f}s），任务仍在跑：{job_id}", EXIT_JOB_FAILED)
        time.sleep(min(poll_interval, max(0.05, remaining)))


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


def media_audio_channels(media: dict | None) -> int | None:
    """从 `/api/session` 的 `media` 字段解析主音轨声道数（无音频流时返回 None）。"""
    if not isinstance(media, dict):
        return None
    streams = media.get("audio_streams")
    if isinstance(streams, list):
        for st in streams:
            if isinstance(st, dict) and st.get("channels"):
                try:
                    ch = int(st["channels"])
                    if ch > 0:
                        return ch
                except (TypeError, ValueError):
                    continue
    if media.get("audio_channels"):
        try:
            ch = int(media["audio_channels"])
            return ch if ch > 0 else None
        except (TypeError, ValueError):
            return None
    return None


def try_session_audio_channels(client: Client) -> int | None:
    """尽力读取当前会话主音轨声道数；若服务端未提供或请求失败则安静返回 None。"""
    try:
        session = client.get("/api/session")
    except CliError:
        return None
    return media_audio_channels((session or {}).get("media"))


