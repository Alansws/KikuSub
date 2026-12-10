"""本地 LM Studio 完整交互留痕与离线 HTML 回放器（物理零泄露隔离）。

纯内核模块，零 FastAPI / UI 依赖：
- 仅记录发往本机 loopback（LM Studio）的请求与响应完整上下文，供用户本人在本地
  复盘检查（解决 LM Studio 服务端日志截断与 API 调用不进聊天记录的问题）；
- 落盘路径：`{output_dir}/local_llm_traces/{YYYY-MM-DD}_{stem}/`
  - `traces.jsonl`（权限 0600，逐条追加完整 system / user / prefill / raw_content /
    reasoning_content / parsed / usage / warnings / error）；
  - `images/{trace_id}_{idx}.jpg`（权限 0600，视觉调用附带的网格图原图）；
  - `index.html`（单文件零依赖离线交互回放页，双击即可在浏览器查看）；
- 同时维护总索引 `{output_dir}/local_llm_traces/index.html`，方便一键查看历史场次；
- 绝不记录 API Key；外部 CLI / Agent 在 sensitive 模式下严禁读取本目录正文。
"""

from __future__ import annotations

import datetime
import html
import json
import logging
import os
import re
import shutil
import threading
import time
import uuid
from pathlib import Path
from typing import Any, Callable

from .textio import write_text_atomic

log = logging.getLogger(__name__)

TRACE_DIR_NAME = "local_llm_traces"
DEFAULT_RETENTION_DAYS = 14
DEFAULT_MAX_BYTES = 128 * 1024 * 1024  # 128 MB
ENV_DISABLED = "KIKUSUB_TRACE_DISABLED"
ENV_RETENTION_DAYS = "KIKUSUB_TRACE_RETENTION_DAYS"

_SAFE_NAME_RE = re.compile(r"[^A-Za-z0-9\u4e00-\u9fff._-]+")
_LOCK = threading.Lock()


def is_disabled() -> bool:
    raw = str(os.environ.get(ENV_DISABLED) or "").strip().lower()
    return raw in {"1", "true", "yes", "on"}


def _safe_stem(media_stem: str) -> str:
    cleaned = _SAFE_NAME_RE.sub("_", str(media_stem or "").strip()).strip("._-")
    return (cleaned or "session")[:64]


def _chmod_private(path: Path) -> None:
    try:
        os.chmod(path, 0o600)
    except OSError:
        pass


def _chmod_dir_private(path: Path) -> None:
    try:
        os.chmod(path, 0o700)
    except OSError:
        pass


def traces_root(output_dir: str | Path) -> Path:
    return Path(output_dir) / TRACE_DIR_NAME


def session_dir(output_dir: str | Path, media_stem: str, *, day: str | None = None) -> Path:
    date_tag = day or datetime.datetime.now().strftime("%Y-%m-%d")
    return traces_root(output_dir) / f"{date_tag}_{_safe_stem(media_stem)}"


def _retention_days() -> int:
    try:
        val = int(os.environ.get(ENV_RETENTION_DAYS) or DEFAULT_RETENTION_DAYS)
        return max(1, val)
    except ValueError:
        return DEFAULT_RETENTION_DAYS


def prune_old_traces(output_dir: str | Path, *, max_bytes: int = DEFAULT_MAX_BYTES) -> None:
    """按保留天数与总容量上限清理过期留痕目录，静默忽略 IO 错误。"""
    root = traces_root(output_dir)
    if not root.exists():
        return
    cutoff = time.time() - _retention_days() * 86400
    entries: list[tuple[float, int, Path]] = []
    try:
        for child in root.iterdir():
            if not child.is_dir():
                continue
            try:
                mtime = child.stat().st_mtime
                size = sum(f.stat().st_size for f in child.rglob("*") if f.is_file())
            except OSError:
                continue
            if mtime < cutoff:
                shutil.rmtree(child, ignore_errors=True)
            else:
                entries.append((mtime, size, child))
    except OSError:
        return

    total_size = sum(item[1] for item in entries)
    if total_size <= max_bytes:
        return
    entries.sort(key=lambda item: item[0])
    for _mtime, size, path in entries:
        if total_size <= max_bytes:
            break
        shutil.rmtree(path, ignore_errors=True)
        total_size -= size


def _extract_messages_for_trace(
    messages: list[dict[str, Any]],
) -> tuple[str, str, str]:
    """把 OpenAI chat messages 拆解为 (system, user, assistant_prefill)，剥离巨型 base64。"""
    system_parts: list[str] = []
    user_parts: list[str] = []
    prefill_parts: list[str] = []
    for msg in messages or []:
        if not isinstance(msg, dict):
            continue
        role = str(msg.get("role") or "")
        content = msg.get("content")
        if isinstance(content, str):
            text = content
        elif isinstance(content, list):
            chunks: list[str] = []
            img_idx = 0
            for part in content:
                if not isinstance(part, dict):
                    continue
                ptype = part.get("type")
                if ptype == "text":
                    chunks.append(str(part.get("text") or ""))
                elif ptype == "image_url":
                    img_idx += 1
                    chunks.append(f"[Image #{img_idx}]")
            text = "\n".join(c for c in chunks if c)
        else:
            text = ""
        if role == "system":
            system_parts.append(text)
        elif role == "user":
            user_parts.append(text)
        elif role == "assistant":
            prefill_parts.append(text)
    return (
        "\n\n".join(p for p in system_parts if p),
        "\n\n".join(p for p in user_parts if p),
        "\n\n".join(p for p in prefill_parts if p),
    )


def _render_session_html(folder: Path, records: list[dict[str, Any]]) -> str:
    """生成单文件离线交互回放页（完全无外部 CDN 依赖）。"""
    title = html.escape(folder.name)
    # 嵌入安全 JSON（转义 </script> 防止脚本闭合注入）
    payload_json = json.dumps(records, ensure_ascii=False).replace("</", "<\\/")
    return f"""<!doctype html>
<html lang="zh-CN">
<head>
<meta charset="utf-8" />
<meta name="viewport" content="width=device-width,initial-scale=1" />
<title>KikuSub 本地模型交互记录 · {title}</title>
<style>
  :root {{
    color-scheme: light dark;
    --bg: #0f1115; --panel: #171a21; --panel-2: #1e222b; --border: #2b313f;
    --text: #e6ebf5; --muted: #9aa4b8; --accent: #6ea8fe; --ok: #4ade80;
    --warn: #fbbf24; --err: #f87171; --code-bg: #11141a;
  }}
  @media (prefers-color-scheme: light) {{
    :root {{
      --bg: #f6f7f9; --panel: #ffffff; --panel-2: #f1f3f7; --border: #dce1ea;
      --text: #1c2230; --muted: #5c667a; --accent: #2563eb; --ok: #15803d;
      --warn: #b45309; --err: #b91c1c; --code-bg: #f8f9fb;
    }}
  }}
  * {{ box-sizing: border-box; }}
  body {{
    margin: 0; font-family: -apple-system, BlinkMacSystemFont, "SF Pro Text", "PingFang SC", sans-serif;
    background: var(--bg); color: var(--text); line-height: 1.5;
  }}
  header {{
    position: sticky; top: 0; z-index: 10; background: var(--panel);
    border-bottom: 1px solid var(--border); padding: 14px 20px;
    display: flex; flex-wrap: wrap; gap: 12px; align-items: center; justify-content: space-between;
  }}
  header h1 {{ margin: 0; font-size: 16px; font-weight: 600; }}
  .sub {{ font-size: 12px; color: var(--muted); }}
  .controls {{ display: flex; flex-wrap: wrap; gap: 8px; align-items: center; }}
  select, input[type="search"], button {{
    background: var(--panel-2); color: var(--text); border: 1px solid var(--border);
    border-radius: 6px; padding: 6px 10px; font-size: 13px;
  }}
  button {{ cursor: pointer; }}
  button:hover {{ border-color: var(--accent); }}
  main {{ max-width: 1280px; margin: 0 auto; padding: 16px 20px 60px; display: flex; flex-direction: column; gap: 12px; }}
  .summary-bar {{
    display: flex; flex-wrap: wrap; gap: 14px; font-size: 12px; color: var(--muted);
    background: var(--panel); border: 1px solid var(--border); border-radius: 8px; padding: 10px 14px;
  }}
  .card {{
    background: var(--panel); border: 1px solid var(--border); border-radius: 10px; overflow: hidden;
  }}
  .card-head {{
    padding: 10px 14px; display: flex; flex-wrap: wrap; gap: 8px; align-items: center;
    justify-content: space-between; cursor: pointer; background: var(--panel-2);
  }}
  .card-head:hover {{ filter: brightness(1.04); }}
  .badges {{ display: flex; flex-wrap: wrap; gap: 6px; align-items: center; }}
  .badge {{
    font-size: 11px; padding: 2px 7px; border-radius: 999px; font-weight: 600;
    border: 1px solid var(--border); background: var(--panel);
  }}
  .b-kind {{ color: var(--accent); border-color: var(--accent); }}
  .b-ok {{ color: var(--ok); border-color: var(--ok); }}
  .b-err {{ color: var(--err); border-color: var(--err); }}
  .b-warn {{ color: var(--warn); border-color: var(--warn); }}
  .meta {{ font-size: 12px; color: var(--muted); display: flex; gap: 10px; flex-wrap: wrap; }}
  .card-body {{ padding: 14px; display: none; flex-direction: column; gap: 12px; }}
  .card.open .card-body {{ display: flex; }}
  .grid-2 {{ display: grid; grid-template-columns: 1fr 1fr; gap: 12px; }}
  @media (max-width: 900px) {{ .grid-2 {{ grid-template-columns: 1fr; }} }}
  .pane {{
    border: 1px solid var(--border); border-radius: 8px; background: var(--code-bg);
    display: flex; flex-direction: column; min-width: 0;
  }}
  .pane-title {{
    font-size: 12px; font-weight: 600; color: var(--muted); padding: 6px 10px;
    border-bottom: 1px solid var(--border); display: flex; justify-content: space-between;
  }}
  pre {{
    margin: 0; padding: 10px; font-family: ui-monospace, SFMono-Regular, Menlo, monospace;
    font-size: 12px; white-space: pre-wrap; word-break: break-word; max-height: 460px; overflow: auto;
  }}
  details {{ border: 1px solid var(--border); border-radius: 8px; background: var(--code-bg); }}
  details > summary {{
    padding: 7px 10px; font-size: 12px; font-weight: 600; color: var(--muted); cursor: pointer;
  }}
  .img-strip {{ display: flex; flex-wrap: wrap; gap: 10px; padding: 10px; }}
  .img-strip img {{
    max-width: 100%; max-height: 360px; border-radius: 6px; border: 1px solid var(--border);
  }}
  .empty {{ text-align: center; color: var(--muted); padding: 48px 16px; }}
</style>
</head>
<body>
<header>
  <div>
    <h1>KikuSub 本地 LM Studio 交互留痕 · {title}</h1>
    <div class="sub">仅保存在本机（0600 权限），外部 Agent 禁止读取 · 双击任意卡片展开完整上下文</div>
  </div>
  <div class="controls">
    <select id="kindFilter">
      <option value="all">全部任务类型</option>
      <option value="vision">vision（视觉探查）</option>
      <option value="arbitrate">arbitrate（单句/批量仲裁）</option>
      <option value="polish">polish（短批润色）</option>
      <option value="translate">translate（短批翻译）</option>
      <option value="anomaly_scan">anomaly_scan（异常巡检）</option>
    </select>
    <select id="statusFilter">
      <option value="all">全部状态</option>
      <option value="ok">仅成功</option>
      <option value="err">仅失败/重试</option>
    </select>
    <input id="searchBox" type="search" placeholder="搜索台词、条号、模型或错误信息…" />
    <button id="expandAllBtn" type="button">展开全部</button>
    <button id="collapseAllBtn" type="button">收起全部</button>
  </div>
</header>
<main>
  <div id="summaryBar" class="summary-bar"></div>
  <div id="list"></div>
</main>
<script>
const RECORDS = {payload_json};
function pretty(text) {{
  if (text === null || text === undefined) return "";
  if (typeof text !== "string") return JSON.stringify(text, null, 2);
  const t = text.trim();
  if ((t.startsWith("{{") && t.endsWith("}}")) || (t.startsWith("[") && t.endsWith("]"))) {{
    try {{ return JSON.stringify(JSON.parse(t), null, 2); }} catch (e) {{}}
  }}
  return text;
}}
function esc(s) {{
  return String(s ?? "").replace(/[&<>"]/g, c => ({{"&":"&amp;","<":"&lt;",">":"&gt;",'"':"&quot;"}})[c]);
}}
function fmtTokens(u) {{
  if (!u || typeof u !== "object") return "";
  const p = u.prompt_tokens ?? u.input_tokens;
  const c = u.completion_tokens ?? u.output_tokens;
  if (p == null && c == null) return "";
  return `tok: ${{p ?? "?"}} in / ${{c ?? "?"}} out`;
}}
function render() {{
  const kind = document.getElementById("kindFilter").value;
  const st = document.getElementById("statusFilter").value;
  const q = document.getElementById("searchBox").value.trim().toLowerCase();
  const filtered = RECORDS.filter(r => {{
    if (kind !== "all" && r.kind !== kind) return false;
    if (st === "ok" && !r.ok) return false;
    if (st === "err" && r.ok && !r.attempt) return false;
    if (q) {{
      const hay = JSON.stringify(r).toLowerCase();
      if (!hay.includes(q)) return false;
    }}
    return true;
  }});
  const totalMs = filtered.reduce((a, b) => a + (b.elapsed_ms || 0), 0);
  const errCnt = filtered.filter(r => !r.ok).length;
  const totalInTok = filtered.reduce((a, b) => a + ((b.usage && (b.usage.prompt_tokens ?? b.usage.input_tokens)) || 0), 0);
  const totalOutTok = filtered.reduce((a, b) => a + ((b.usage && (b.usage.completion_tokens ?? b.usage.output_tokens)) || 0), 0);
  const avgTokS = totalMs > 0 && totalOutTok > 0 ? (totalOutTok / (totalMs / 1000)).toFixed(1) : "—";
  document.getElementById("summaryBar").innerHTML = `
    <span>共 <b>${{filtered.length}}</b> / ${{RECORDS.length}} 次调用</span>
    <span>累计耗时 <b>${{(totalMs / 1000).toFixed(1)}}s</b></span>
    <span>Token <b>${{totalInTok}}</b> in / <b>${{totalOutTok}}</b> out（均速 <b>${{avgTokS}}</b> tok/s）</span>
    <span>失败 <b>${{errCnt}}</b> 次</span>
    <span>提示：点击卡片标题可折叠/展开</span>
  `;
  const list = document.getElementById("list");
  if (!filtered.length) {{
    list.innerHTML = '<div class="empty">没有匹配的交互记录</div>';
    return;
  }}
  list.innerHTML = filtered.map((r, idx) => {{
    const openCls = idx === filtered.length - 1 ? " open" : "";
    const metaParts = [];
    if (r.batch_label) metaParts.push(r.batch_label);
    if (r.range_tc) metaParts.push(r.range_tc);
    if (r.context_length) metaParts.push(`ctx=${{r.context_length}}`);
    if (r.dual) metaParts.push("dual");
    if (r.actor) metaParts.push(`actor=${{r.actor}}`);
    const tokStr = fmtTokens(r.usage);
    if (tokStr) metaParts.push(tokStr);
    const imgHtml = (r.images && r.images.length)
      ? `<div class="pane"><div class="pane-title"><span>视觉网格图（${{r.images.length}} 张）</span></div><div class="img-strip">${{r.images.map(src => `<a href="${{esc(src)}}" target="_blank"><img src="${{esc(src)}}" loading="lazy" /></a>`).join("")}}</div></div>`
      : "";
    const reasoningHtml = r.reasoning_content
      ? `<details><summary>模型思考过程（reasoning_content，${{r.reasoning_content.length}} 字）</summary><pre>${{esc(r.reasoning_content)}}</pre></details>`
      : "";
    const warnHtml = (r.warnings && r.warnings.length)
      ? `<div class="pane"><div class="pane-title"><span>校验告警</span></div><pre>${{esc(r.warnings.join("\\n"))}}</pre></div>`
      : "";
    const errHtml = r.error
      ? `<div class="pane"><div class="pane-title" style="color:var(--err)"><span>错误信息（HTTP ${{esc(r.http_status)}}）</span></div><pre>${{esc(r.error)}}</pre></div>`
      : "";
    const parsedHtml = r.parsed
      ? `<details><summary>解析后的结构化 JSON</summary><pre>${{esc(pretty(r.parsed))}}</pre></details>`
      : "";
    return `
      <div class="card${{openCls}}">
        <div class="card-head" onclick="this.parentElement.classList.toggle('open')">
          <div class="badges">
            <span class="badge">#${{idx + 1}}</span>
            <span class="badge b-kind">${{esc(r.kind)}}</span>
            <span class="badge ${{r.ok ? "b-ok" : "b-err"}}">${{r.ok ? "OK" : "FAIL"}}</span>
            ${{r.attempt > 0 ? `<span class="badge b-warn">重试 #${{r.attempt}}</span>` : ""}}
            <span style="font-size:13px;font-weight:600">${{esc(r.model || "-")}}</span>
          </div>
          <div class="meta">
            <span>${{esc(r.timestamp)}}</span>
            <span>${{r.elapsed_ms ?? 0}}ms</span>
            ${{metaParts.map(m => `<span>${{esc(m)}}</span>`).join("")}}
          </div>
        </div>
        <div class="card-body">
          ${{imgHtml}}
          <details>
            <summary>System Prompt（${{(r.system || "").length}} 字）${{r.assistant_prefill ? ` · assistant_prefill=${{esc(r.assistant_prefill)}}` : ""}}</summary>
            <pre>${{esc(r.system || "")}}</pre>
          </details>
          <div class="grid-2">
            <div class="pane">
              <div class="pane-title"><span>发送给本地模型的完整输入（User，${{(r.user || "").length}} 字）</span></div>
              <pre>${{esc(pretty(r.user || ""))}}</pre>
            </div>
            <div class="pane">
              <div class="pane-title"><span>本地模型原始输出（Content，${{(r.raw_content || "").length}} 字）</span></div>
              <pre>${{esc(pretty(r.raw_content || ""))}}</pre>
            </div>
          </div>
          ${{reasoningHtml}}
          ${{parsedHtml}}
          ${{warnHtml}}
          ${{errHtml}}
        </div>
      </div>
    `;
  }}).join("");
}}
document.getElementById("kindFilter").addEventListener("change", render);
document.getElementById("statusFilter").addEventListener("change", render);
document.getElementById("searchBox").addEventListener("input", render);
document.getElementById("expandAllBtn").addEventListener("click", () => {{
  document.querySelectorAll(".card").forEach(c => c.classList.add("open"));
}});
document.getElementById("collapseAllBtn").addEventListener("click", () => {{
  document.querySelectorAll(".card").forEach(c => c.classList.remove("open"));
}});
render();
</script>
</body>
</html>
"""


def _render_root_index(root: Path) -> str:
    """生成顶层目录索引 `local_llm_traces/index.html`，列出全部留痕场次。"""
    rows: list[tuple[float, str, int]] = []
    if root.exists():
        for child in root.iterdir():
            if not child.is_dir():
                continue
            jsonl = child / "traces.jsonl"
            if not jsonl.exists():
                continue
            try:
                mtime = jsonl.stat().st_mtime
                count = sum(1 for line in jsonl.read_text(encoding="utf-8", errors="replace").splitlines() if line.strip())
                rows.append((mtime, child.name, count))
            except OSError:
                continue
    rows.sort(key=lambda r: r[0], reverse=True)
    items_html = "\n".join(
        f'<li><a href="{html.escape(name)}/index.html">{html.escape(name)}</a> '
        f'<span class="meta">（{count} 次调用 · {datetime.datetime.fromtimestamp(mtime).strftime("%Y-%m-%d %H:%M:%S")}）</span></li>'
        for mtime, name, count in rows
    )
    if not items_html:
        items_html = '<li class="meta">暂无本地模型交互记录</li>'
    return f"""<!doctype html>
<html lang="zh-CN">
<head>
<meta charset="utf-8" />
<title>KikuSub 本地模型交互留痕总览</title>
<style>
  body {{ font-family: -apple-system, BlinkMacSystemFont, "PingFang SC", sans-serif; max-width: 820px; margin: 32px auto; padding: 0 20px; line-height: 1.7; }}
  h1 {{ font-size: 20px; }}
  .meta {{ color: #6b7280; font-size: 13px; }}
  ul {{ padding-left: 20px; }}
  li {{ margin: 8px 0; }}
  a {{ color: #2563eb; text-decoration: none; font-weight: 500; }}
  a:hover {{ text-decoration: underline; }}
</style>
</head>
<body>
  <h1>KikuSub 本地 LM Studio 交互留痕总览</h1>
  <p class="meta">仅保存在本机（0600 权限），外部 Agent 禁止读取。点击任意场次查看完整上下文、原始输出与视觉网格图。</p>
  <ul>{items_html}</ul>
</body>
</html>
"""


def _read_records(jsonl_path: Path) -> list[dict[str, Any]]:
    if not jsonl_path.exists():
        return []
    out: list[dict[str, Any]] = []
    try:
        for line in jsonl_path.read_text(encoding="utf-8", errors="replace").splitlines():
            line = line.strip()
            if not line:
                continue
            try:
                obj = json.loads(line)
                if isinstance(obj, dict):
                    out.append(obj)
            except ValueError:
                continue
    except OSError:
        return []
    return out


class LocalTraceRecorder:
    """线程安全的本地模型交互记录器：写 JSONL + 视觉图片 + 离线 HTML 回放页。"""

    def __init__(
        self,
        output_dir: str | Path,
        *,
        media_stem: str = "",
        actor: str = "",
        day: str | None = None,
    ) -> None:
        self.output_dir = Path(output_dir)
        self.media_stem = media_stem or "session"
        self.actor = actor
        self.folder = session_dir(self.output_dir, self.media_stem, day=day)
        self.jsonl_path = self.folder / "traces.jsonl"
        self.html_path = self.folder / "index.html"
        self.root_html_path = traces_root(self.output_dir) / "index.html"

    def record(
        self,
        exchange: dict[str, Any],
        *,
        kind: str = "chat",
        extra: dict[str, Any] | None = None,
    ) -> dict[str, Any] | None:
        if is_disabled():
            return None
        try:
            trace_id = uuid.uuid4().hex[:10]
            now_ts = time.time()
            ts_str = datetime.datetime.fromtimestamp(now_ts).strftime("%Y-%m-%d %H:%M:%S")
            system_text, user_text, prefill_text = _extract_messages_for_trace(
                exchange.get("messages") or []
            )
            saved_images: list[str] = []
            raw_images = exchange.get("images_bytes") or []

            with _LOCK:
                root = traces_root(self.output_dir)
                root.mkdir(parents=True, exist_ok=True)
                _chmod_dir_private(root)
                self.folder.mkdir(parents=True, exist_ok=True)
                _chmod_dir_private(self.folder)

                if raw_images:
                    img_dir = self.folder / "images"
                    img_dir.mkdir(parents=True, exist_ok=True)
                    _chmod_dir_private(img_dir)
                    for idx, blob in enumerate(raw_images, start=1):
                        if not isinstance(blob, (bytes, bytearray)) or not blob:
                            continue
                        img_name = f"{trace_id}_{idx}.jpg"
                        img_path = img_dir / img_name
                        img_path.write_bytes(bytes(blob))
                        _chmod_private(img_path)
                        saved_images.append(f"images/{img_name}")

                usage_obj = exchange.get("usage") if isinstance(exchange.get("usage"), dict) else None
                elapsed_ms_val = int(exchange.get("elapsed_ms") or 0)
                out_tok_val = int((usage_obj or {}).get("completion_tokens") or (usage_obj or {}).get("output_tokens") or 0)
                tok_per_s = round(out_tok_val / (elapsed_ms_val / 1000.0), 2) if (elapsed_ms_val > 0 and out_tok_val > 0) else None
                entry: dict[str, Any] = {
                    "id": trace_id,
                    "timestamp": ts_str,
                    "epoch": round(now_ts, 3),
                    "kind": str(kind or "chat"),
                    "actor": self.actor,
                    "media_stem": self.media_stem,
                    "host": str(exchange.get("host") or ""),
                    "model": str(exchange.get("model") or ""),
                    "http_status": exchange.get("http_status"),
                    "ok": bool(exchange.get("ok")),
                    "attempt": int(exchange.get("attempt") or 0),
                    "elapsed_ms": elapsed_ms_val,
                    "tok_per_s": tok_per_s,
                    "temperature": exchange.get("temperature"),
                    "max_tokens": exchange.get("max_tokens"),
                    "assistant_prefill": str(exchange.get("assistant_prefill") or prefill_text or ""),
                    "system": system_text,
                    "user": user_text,
                    "raw_content": str(exchange.get("raw_content") or ""),
                    "reasoning_content": str(exchange.get("reasoning_content") or ""),
                    "parsed": exchange.get("parsed"),
                    "usage": usage_obj,
                    "error": str(exchange.get("error") or ""),
                    "images": saved_images,
                }
                if extra:
                    for key, val in extra.items():
                        if key not in entry and val is not None:
                            entry[key] = val

                with open(self.jsonl_path, "a", encoding="utf-8") as fh:
                    fh.write(json.dumps(entry, ensure_ascii=False) + "\n")
                _chmod_private(self.jsonl_path)

                records = _read_records(self.jsonl_path)
                write_text_atomic(self.html_path, _render_session_html(self.folder, records))
                _chmod_private(self.html_path)
                write_text_atomic(self.root_html_path, _render_root_index(root))
                _chmod_private(self.root_html_path)
            return entry
        except Exception:  # noqa: BLE001 - 留痕故障绝不能阻断主业务
            log.warning("写入本地模型交互留痕失败", exc_info=True)
            return None

    def make_hook(
        self,
        *,
        kind: str,
        extra: dict[str, Any] | None = None,
    ) -> Callable[[dict[str, Any]], None]:
        """返回一个供 ``ai_client`` 调用的回调函数。"""

        def _hook(exchange: dict[str, Any]) -> None:
            merged_extra = dict(extra or {})
            if isinstance(exchange.get("trace_meta"), dict):
                merged_extra.update(exchange["trace_meta"])
            self.record(exchange, kind=kind, extra=merged_extra)

        return _hook


def session_dir_media_stem(name: str) -> str:
    """从 `YYYY-MM-DD_<safe_stem>` 目录名里取出媒体片段（不合命名时返回空串）。"""
    head, sep, tail = str(name or "").partition("_")
    if sep and len(head) == 10 and head[4] == "-" and head[7] == "-":
        return tail
    return ""


def list_trace_sessions(
    output_dir: str | Path,
    *,
    limit: int = 30,
    media_stem: str = "",
) -> dict[str, Any]:
    """只返回留痕目录与统计元数据（零正文、零台词），可供 CLI 安全查询路径。

    `media_stem` 非空时只返回该媒体的场次：留痕目录名是
    `{日期}_{媒体主干名}`，按目录名精确比对（不做后缀匹配，
    否则 `ep02` 会误中 `my_ep02`）。过滤在排序切片**之前**，
    所以 limit 永远作用在同一媒体的场次上。
    """
    root = traces_root(output_dir)
    want_stem = _safe_stem(media_stem) if str(media_stem or "").strip() else ""
    sessions: list[dict[str, Any]] = []
    if root.exists():
        for child in root.iterdir():
            if not child.is_dir():
                continue
            jsonl = child / "traces.jsonl"
            if not jsonl.exists():
                continue
            stem_part = session_dir_media_stem(child.name)
            if want_stem and stem_part != want_stem:
                continue
            try:
                stat = jsonl.stat()
                count = sum(
                    1
                    for line in jsonl.read_text(encoding="utf-8", errors="replace").splitlines()
                    if line.strip()
                )
            except OSError:
                continue
            sessions.append(
                {
                    "name": child.name,
                    "media_stem": stem_part,
                    "count": count,
                    "updated_at": round(stat.st_mtime, 3),
                    "html_path": str(child / "index.html"),
                    "jsonl_path": str(jsonl),
                }
            )
    sessions.sort(key=lambda item: item["updated_at"], reverse=True)
    return {
        "root": str(root),
        "index_html": str(root / "index.html"),
        "total_sessions": len(sessions),
        "sessions": sessions[: max(1, int(limit))],
    }
