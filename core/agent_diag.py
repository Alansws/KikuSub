"""面向外部 Agent 复盘的结构化飞行记录器与诊断摘要引擎（物理零正文泄露）。

纯内核模块，零 FastAPI / UI 依赖：
- 与面向人类阅读的 ``core/ai_trace.py``（完整上下文离线 HTML 回放）互补，本模块专为
  「下一轮迭代排查 Agent 在 1 秒、~1000 token 内精准定位卡点」设计；
- 落盘路径：``{output_dir}/agent_runs/{YYYY-MM-DD}_{stem}/``
  - ``events.jsonl``（0600 权限，逐条追加结构化 CLI/Sidecar 关键操作与耗时、前后字幕条数、
    修订号、错误码与指标，**绝不写入任何字幕明文、画面路径、API Key 或 Token**）；
  - ``digest.json``（约 2–4 KB 紧凑结构化诊断报告：按操作耗时拆解、本地 LLM 吞吐/产率统计、
    压缩阶段时间线、自动反模式告警）；
  - ``summary.md``（约 1–2 KB 单次可读 Markdown 诊断简报，供 Agent 一眼定位瓶颈）；
- 同时维护 ``{output_dir}/agent_runs/latest.json`` 指向最近一次运行，供 ``kikusub diag``
  与 ``GET /api/diagnostics/runs`` 直接读取。
"""

from __future__ import annotations

import collections
import datetime
import json
import logging
import os
import re
import shutil
import threading
import time
import uuid
from pathlib import Path
from typing import Any

from .agent_diag_rules import detect_standard_anomalies
from .ai_trace import traces_root
from .textio import write_text_atomic
log = logging.getLogger(__name__)

RUNS_DIR_NAME = "agent_runs"
DEFAULT_RETENTION_DAYS = 14
DEFAULT_MAX_BYTES = 64 * 1024 * 1024  # 64 MB
ENV_DISABLED = "KIKUSUB_DIAG_DISABLED"

_SAFE_NAME_RE = re.compile(r"[^A-Za-z0-9\u4e00-\u9fff._-]+")
_LOCK = threading.Lock()

# 只允许进入 params_summary / metrics 的标量与安全键（物理阻止正文键混入）
_FORBIDDEN_KEY_FRAGMENTS = (
    "text",
    "prompt",
    "content",
    "raw_content",
    "reasoning",
    "message",
    "system",
    "user",
    "before",
    "after",
    "token",
    "api_key",
    "secret",
    "cookie",
    "authorization",
    "base64",
    "jpeg",
)


def is_disabled() -> bool:
    raw = str(os.environ.get(ENV_DISABLED) or "").strip().lower()
    return raw in {"1", "true", "yes", "on"}


_RUN_FOLDER_SEG_RE = re.compile(
    r"^(\d{4}-\d{2}-\d{2})_(\d{6}-[0-9a-fA-F]{4}|\d{4,6})_(.+)$"
)
_RUN_FOLDER_DAY_RE = re.compile(r"^(\d{4}-\d{2}-\d{2})_(.+)$")


def _safe_stem(media_stem: str) -> str:
    cleaned = _SAFE_NAME_RE.sub("_", str(media_stem or "").strip()).strip("._-")
    return (cleaned or "session")[:64]


def _safe_run_id(run_id: str) -> str:
    cleaned = re.sub(r"[^A-Za-z0-9-]+", "", str(run_id or "").strip())
    return cleaned[:24]


def _parse_run_folder_name(name: str) -> tuple[str, str, str]:
    """解析运行目录名，返回 ``(day, run_id, media_stem)``。"""
    text = str(name or "").strip()
    m = _RUN_FOLDER_SEG_RE.match(text)
    if m:
        return m.group(1), m.group(2), m.group(3)
    m2 = _RUN_FOLDER_DAY_RE.match(text)
    if m2:
        return m2.group(1), "", m2.group(2)
    return "", "", text


def _chmod_private(path: Path) -> None:
    try:
        os.chmod(path, 0o600)
    except OSError as exc:
        # 事件流里没有正文，但有片名与路径；权限没设上要留痕，
        # 否则同机其它用户可能读到本不该读的目录结构。
        log.debug("设置事件流文件权限失败 | %s | %s", path.name, exc)


def _chmod_dir_private(path: Path) -> None:
    try:
        os.chmod(path, 0o700)
    except OSError as exc:
        log.debug("设置事件流目录权限失败 | %s | %s", path.name, exc)


def runs_root(output_dir: str | Path) -> Path:
    return Path(output_dir) / RUNS_DIR_NAME


def run_dir(
    output_dir: str | Path,
    media_stem: str,
    *,
    day: str | None = None,
    run_id: str | None = None,
) -> Path:
    date_tag = day or datetime.datetime.now().strftime("%Y-%m-%d")
    safe_rid = _safe_run_id(run_id or "")
    if safe_rid:
        return runs_root(output_dir) / f"{date_tag}_{safe_rid}_{_safe_stem(media_stem)}"
    return runs_root(output_dir) / f"{date_tag}_{_safe_stem(media_stem)}"


def _is_forbidden_key(key: str) -> bool:
    low = str(key or "").strip().lower()
    if low in {"prompt_tokens", "completion_tokens", "total_tokens", "tok_per_s", "tokens_per_sec"}:
        return False
    return any(frag in low for frag in _FORBIDDEN_KEY_FRAGMENTS)


def _sanitize_value(val: Any, *, depth: int = 0) -> Any:
    if depth > 3:
        return None
    if val is None or isinstance(val, (bool, int, float)):
        return val
    if isinstance(val, str):
        # 严格截断并仅保留单行摘要，防止长文本或正文混入
        cleaned = " ".join(val.split())
        return cleaned[:120]
    if isinstance(val, (list, tuple)):
        if len(val) > 30:
            return {"count": len(val), "head": [_sanitize_value(v, depth=depth + 1) for v in val[:10]]}
        return [_sanitize_value(v, depth=depth + 1) for v in val]
    if isinstance(val, dict):
        out: dict[str, Any] = {}
        for k, v in list(val.items())[:30]:
            ks = str(k)
            if _is_forbidden_key(ks):
                continue
            sv = _sanitize_value(v, depth=depth + 1)
            if sv is not None:
                out[ks] = sv
        return out
    return str(val)[:80]


def prune_old_runs(
    output_dir: str | Path,
    *,
    retention_days: int = DEFAULT_RETENTION_DAYS,
    max_bytes: int = DEFAULT_MAX_BYTES,
) -> None:
    root = runs_root(output_dir)
    if not root.exists():
        return
    cutoff = time.time() - max(1, int(retention_days)) * 86400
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

    total = sum(item[1] for item in entries)
    if total <= max_bytes:
        return
    entries.sort(key=lambda item: item[0])
    for _mtime, size, path in entries:
        if total <= max_bytes:
            break
        shutil.rmtree(path, ignore_errors=True)
        total -= size


def aggregate_trace_metrics(
    jsonl_path: Path,
    *,
    min_epoch: float | None = None,
    max_epoch: float | None = None,
) -> dict[str, Any]:
    """从本地模型 ``traces.jsonl`` 提取纯数值统计（物理零台词正文）。

    当传入 ``min_epoch`` / ``max_epoch`` 时，仅聚合落在本次 ``events.jsonl``
    时间窗内的留痕记录，防止同一天同影片的多次运行互相串台污染统计与告警。
    """
    if not jsonl_path.exists():
        return {
            "total_calls": 0,
            "total_elapsed_s": 0.0,
            "by_kind": {},
            "failures": [],
        }

    by_kind: dict[str, dict[str, Any]] = {}
    failures: list[dict[str, Any]] = []
    total_calls = 0
    total_ms = 0
    models: set[str] = set()

    try:
        lines = jsonl_path.read_text(encoding="utf-8", errors="replace").splitlines()
    except OSError:
        return {"total_calls": 0, "total_elapsed_s": 0.0, "by_kind": {}, "failures": []}

    for idx, line in enumerate(lines, start=1):
        line = line.strip()
        if not line:
            continue
        try:
            rec = json.loads(line)
        except ValueError:
            continue
        if not isinstance(rec, dict):
            continue
        rec_epoch = rec.get("epoch")
        if isinstance(rec_epoch, (int, float)) and rec_epoch > 0:
            if min_epoch is not None and float(rec_epoch) < min_epoch:
                continue
            if max_epoch is not None and float(rec_epoch) > max_epoch:
                continue
        total_calls += 1
        kind = str(rec.get("kind") or "chat")
        elapsed_ms = max(0, int(rec.get("elapsed_ms") or 0))
        total_ms += elapsed_ms
        ok = bool(rec.get("ok"))
        attempt = int(rec.get("attempt") or 0)
        model = str(rec.get("model") or "").strip()
        if model:
            models.add(model)

        usage = rec.get("usage") if isinstance(rec.get("usage"), dict) else {}
        in_tok = int(usage.get("prompt_tokens") or usage.get("input_tokens") or 0)
        out_tok = int(usage.get("completion_tokens") or usage.get("output_tokens") or 0)
        reas_chars = len(str(rec.get("reasoning_content") or ""))

        bucket = by_kind.setdefault(
            kind,
            {
                "calls": 0,
                "ok": 0,
                "fail": 0,
                "retries": 0,
                "elapsed_ms": 0,
                "prompt_tokens": 0,
                "completion_tokens": 0,
                "reasoning_chars": 0,
            },
        )
        bucket["calls"] += 1
        if ok:
            bucket["ok"] += 1
        else:
            bucket["fail"] += 1
        if attempt > 0:
            bucket["retries"] += 1
        bucket["elapsed_ms"] += elapsed_ms
        bucket["prompt_tokens"] += in_tok
        bucket["completion_tokens"] += out_tok
        bucket["reasoning_chars"] += reas_chars

        if not ok or rec.get("error"):
            err_msg = str(rec.get("error") or "")[:120]
            failures.append(
                {
                    "seq": idx,
                    "timestamp": rec.get("timestamp"),
                    "kind": kind,
                    "http_status": rec.get("http_status"),
                    "attempt": attempt,
                    "elapsed_ms": elapsed_ms,
                    "batch_label": str(rec.get("batch_label") or "")[:60],
                    "error": err_msg,
                }
            )

    summary_by_kind: dict[str, dict[str, Any]] = {}
    for kind, b in sorted(by_kind.items(), key=lambda kv: kv[1]["elapsed_ms"], reverse=True):
        elapsed_s = b["elapsed_ms"] / 1000.0
        avg_s = elapsed_s / max(1, b["calls"])
        tok_s = (b["completion_tokens"] / elapsed_s) if (elapsed_s > 0 and b["completion_tokens"] > 0) else 0.0
        summary_by_kind[kind] = {
            "calls": b["calls"],
            "ok": b["ok"],
            "fail": b["fail"],
            "retries": b["retries"],
            "total_s": round(elapsed_s, 1),
            "avg_s": round(avg_s, 2),
            "prompt_tokens": b["prompt_tokens"],
            "completion_tokens": b["completion_tokens"],
            "avg_out_tokens": round(b["completion_tokens"] / max(1, b["calls"]), 1),
            "tok_per_s": round(tok_s, 1),
            "reasoning_chars": b["reasoning_chars"],
        }

    return {
        "models": sorted(models),
        "total_calls": total_calls,
        "total_elapsed_s": round(total_ms / 1000.0, 1),
        "by_kind": summary_by_kind,
        "failures": failures[-20:],
        "failure_count": len(failures),
    }


def _compress_timeline(events: list[dict[str, Any]], *, max_rows: int = 40) -> list[dict[str, Any]]:
    """把连续同类型事件（如 49 次 retry、轮询等）折叠为紧凑阶段时间线。"""
    if not events:
        return []
    groups: list[dict[str, Any]] = []
    for ev in events:
        op = str(ev.get("op") or ev.get("path") or "op")
        ok = bool(ev.get("ok", True))
        elapsed_ms = int(ev.get("elapsed_ms") or 0)
        ts = str(ev.get("timestamp") or "")
        st_before = ev.get("state_before") if isinstance(ev.get("state_before"), dict) else {}
        st_after = ev.get("state_after") if isinstance(ev.get("state_after"), dict) else {}
        metrics = ev.get("metrics") if isinstance(ev.get("metrics"), dict) else {}

        if (
            groups
            and groups[-1]["op"] == op
            and op in {"retry", "probe", "local_vision", "local_arbitrate", "status", "cues", "cue"}
        ):
            g = groups[-1]
            g["count"] += 1
            g["end_ts"] = ts
            g["elapsed_ms"] += elapsed_ms
            if not ok:
                g["errors"] += 1
            if st_after.get("cue_count") is not None:
                g["cue_end"] = st_after.get("cue_count")
            if metrics.get("applied"):
                g["applied"] = g.get("applied", 0) + 1
            if metrics.get("quality_flag") in {"noisy_sfx", "repetitive", "weak"} and metrics.get("applied"):
                g["noisy_applied"] = g.get("noisy_applied", 0) + 1
            if isinstance(metrics.get("changed"), int):
                g["changed"] = g.get("changed", 0) + metrics["changed"]
        else:
            row: dict[str, Any] = {
                "op": op,
                "start_ts": ts,
                "end_ts": ts,
                "count": 1,
                "elapsed_ms": elapsed_ms,
                "errors": 0 if ok else 1,
                "cue_start": st_before.get("cue_count"),
                "cue_end": st_after.get("cue_count"),
            }
            if metrics.get("applied"):
                row["applied"] = 1
            if metrics.get("quality_flag") in {"noisy_sfx", "repetitive", "weak"} and metrics.get("applied"):
                row["noisy_applied"] = 1
            if isinstance(metrics.get("changed"), int):
                row["changed"] = metrics["changed"]
            if isinstance(metrics.get("total_items"), int):
                row["total_items"] = metrics["total_items"]
            if metrics.get("cancelled"):
                row["cancelled"] = True
            if not ok and ev.get("error"):
                row["last_error"] = str(ev.get("error"))[:100]
            groups.append(row)

    if len(groups) > max_rows:
        # 保留开头 + 耗时最长/带错误 + 末尾
        head = groups[:8]
        tail = groups[-12:]
        middle = groups[8:-12]
        middle.sort(key=lambda g: (g["errors"] > 0, g["elapsed_ms"]), reverse=True)
        kept_mid = sorted(middle[: max(0, max_rows - len(head) - len(tail))], key=lambda g: g["start_ts"])
        groups = head + kept_mid + tail
    return groups


def detect_anomalies(
    events: list[dict[str, Any]],
    trace_stats: dict[str, Any],
) -> list[dict[str, Any]]:
    """基于事件流与本地模型统计，自动检出常见耗时/循环/质量反模式。"""
    alerts: list[dict[str, Any]] = []

    # 1. 同一修订号上的重复重型调用（例如连跑 3 次 anomaly-scan）
    # 将 range（start/end/from/to/chapter）与 job_id 纳入判重口径：
    # - 跳过 transcribe 附带的辅助 GET（如 GET /api/chapters、GET /api/settings）；
    # - 同一 job_id 的提交 + 轮询/完成归并计为 1 次执行；
    # - 不同区间/章节或不同引擎的 transcribe 不互相误判为重复。
    rev_op_counts: dict[tuple[str, Any, str], list[dict[str, Any]]] = collections.defaultdict(list)
    heavy_ops = {
        "local_batch.anomaly_scan",
        "local_batch.polish",
        "local_batch.translate",
        "scan_gaps",
        "transcribe",
    }
    for ev in events:
        op = str(ev.get("op") or "")
        if op not in heavy_ops:
            continue
        method = str(ev.get("method") or "").upper()
        if op == "transcribe" and method == "GET":
            continue
        st_b = ev.get("state_before") if isinstance(ev.get("state_before"), dict) else {}
        params = ev.get("params") if isinstance(ev.get("params"), dict) else {}
        r_from = params.get("from") if params.get("from") is not None else params.get("start")
        r_to = params.get("to") if params.get("to") is not None else params.get("end")
        chapter = params.get("chapter") or params.get("scope_label") or st_b.get("scope_label") or ""
        if op == "transcribe":
            eng = params.get("engine") or ""
            apply_m = params.get("apply") or ""
            scope_key = f"{chapter or '*'}:{r_from}-{r_to}:{eng}:{apply_m}"
        else:
            base_key = f"{r_from}-{r_to}-{params.get('only_missing')}-{params.get('only_stale')}"
            scope_key = f"{chapter}:{base_key}" if chapter else base_key
        rev = st_b.get("workspace_revision")
        if rev is not None:
            rev_op_counts[(op, rev, scope_key)].append(ev)

    for (op, rev, scope_key), evs in rev_op_counts.items():
        # 同一 job_id 的多条事件（如 POST 提交 + JOB 完成）归并计为 1 次执行
        deduped: list[dict[str, Any]] = []
        seen_job_ids: set[str] = set()
        for e in evs:
            p = e.get("params") if isinstance(e.get("params"), dict) else {}
            m = e.get("metrics") if isinstance(e.get("metrics"), dict) else {}
            ev_path = str(e.get("path") or "")
            jid = str(
                p.get("job_id")
                or m.get("job_id")
                or (ev_path.split("/api/jobs/", 1)[1].split("/", 1)[0] if "/api/jobs/" in ev_path else "")
                or ""
            ).strip()
            if jid:
                if jid in seen_job_ids:
                    continue
                seen_job_ids.add(jid)
            deduped.append(e)
        if len(deduped) >= 2:
            wasted_s = round(sum(int(e.get("elapsed_ms") or 0) for e in deduped[1:]) / 1000.0, 1)
            alerts.append(
                {
                    "code": "DUPLICATE_HEAVY_CALL",
                    "severity": "high",
                    "op": op,
                    "count": len(deduped),
                    "wasted_s": wasted_s,
                    "detail": f"{op} 在同一修订 rev={rev}（范围 {scope_key}）重复执行 {len(deduped)} 次，浪费约 {wasted_s}s",
                }
            )

    # 2. 全量 polish / translate 在同一场次重跑多次（典型的二轮补漏后整段返工）
    for op_name in ("local_batch.polish", "local_batch.translate"):
        full_runs = [
            ev
            for ev in events
            if ev.get("op") == op_name
            and isinstance(ev.get("metrics"), dict)
            and not (ev.get("params") or {}).get("incremental")
            and int(ev["metrics"].get("total_items") or 0) >= 30
        ]
        if len(full_runs) >= 2:
            parsed_ranges: list[tuple[int, int, str]] = []
            for ev in full_runs:
                p = ev.get("params") if isinstance(ev.get("params"), dict) else {}
                tot = int((ev.get("metrics") or {}).get("total_items") or 0)
                f_raw = p.get("from")
                t_raw = p.get("to")
                lo = int(f_raw) if isinstance(f_raw, (int, float)) and int(f_raw) >= 1 else 1
                if isinstance(t_raw, (int, float)) and int(t_raw) >= lo:
                    hi = int(t_raw)
                else:
                    hi = lo + max(1, tot) - 1
                scope_lbl = str(p.get("scope_label") or ev.get("scope_label") or "").strip()
                label = f"{lo}-{hi}" + (f"({scope_lbl})" if scope_lbl else "")
                parsed_ranges.append((lo, hi, label))

            # 若两轮处理的区间完全不相交（例如先处理章节一 1-291，再处理章节二 292-676），
            # 属于分章推进而非整段返工，不误报。
            has_overlap = False
            for idx_a in range(len(parsed_ranges)):
                lo_a, hi_a, _ = parsed_ranges[idx_a]
                for idx_b in range(idx_a + 1, len(parsed_ranges)):
                    lo_b, hi_b, _ = parsed_ranges[idx_b]
                    if lo_a <= hi_b and lo_b <= hi_a:
                        has_overlap = True
                        break
                if has_overlap:
                    break
            if not has_overlap:
                continue

            extra_s = round(sum(int(e.get("elapsed_ms") or 0) for e in full_runs[1:]) / 1000.0, 1)
            cue_progression = [int(e["metrics"].get("total_items") or 0) for e in full_runs]
            range_progression = [item[2] for item in parsed_ranges]
            range_seq = " → ".join(range_progression)
            alerts.append(
                {
                    "code": "FULL_RERUN_AFTER_LATE_EDIT",
                    "severity": "high",
                    "op": op_name,
                    "runs": len(full_runs),
                    "extra_s": extra_s,
                    "ranges": range_progression,
                    "detail": (
                        f"{op_name} 整段全量重跑了 {len(full_runs)} 轮"
                        f"（范围变化 {range_seq}，条数序列 {cue_progression}），"
                        f"额外耗时 {extra_s}s；应改用增量模式（--indices / --only-missing / --only-stale）或前置冻结补漏"
                    ),
                }
            )

    # 3. 低产率润色（耗时 >=30s，处理 >=50 条但仅改 <5%）
    for ev in events:
        if ev.get("op") == "local_batch.polish":
            m = ev.get("metrics") if isinstance(ev.get("metrics"), dict) else {}
            tot = int(m.get("total_items") or 0)
            chg = int(m.get("changed") or 0)
            el_s = int(ev.get("elapsed_ms") or 0) / 1000.0
            if tot >= 50 and el_s >= 30.0 and (chg / max(1, tot)) < 0.05:
                alerts.append(
                    {
                        "code": "LOW_YIELD_POLISH",
                        "severity": "medium",
                        "op": "local_batch.polish",
                        "elapsed_s": round(el_s, 1),
                        "changed": chg,
                        "total_items": tot,
                        "detail": f"润色耗时 {el_s:.1f}s 处理 {tot} 条仅修改 {chg} 处（{chg/tot*100:.1f}%），疑似重复润色或整段冗余回吐",
                    }
                )

    # 4. 噪声/复读重识被直接入稿
    noisy_applied = [
        ev
        for ev in events
        if ev.get("op") == "retry"
        and isinstance(ev.get("metrics"), dict)
        and ev["metrics"].get("applied")
        and ev["metrics"].get("quality_flag") in {"noisy_sfx", "repetitive", "weak"}
    ]
    if noisy_applied:
        flags = collections.Counter(e["metrics"].get("quality_flag") for e in noisy_applied)
        alerts.append(
            {
                "code": "NOISY_RETRY_APPLIED",
                "severity": "medium",
                "count": len(noisy_applied),
                "flags": dict(flags),
                "detail": f"有 {len(noisy_applied)} 次带噪声/复读告警的重识结果被直接 --apply 写入（{dict(flags)}）",
            }
        )

    # 5. HTTP 409 冲突或 4xx/5xx 失败
    err_events = [ev for ev in events if not ev.get("ok", True) or int(ev.get("http_status") or 200) >= 400]
    if err_events:
        status_counts = collections.Counter(int(e.get("http_status") or 0) for e in err_events)
        alerts.append(
            {
                "code": "HTTP_ERRORS_OR_CONFLICTS",
                "severity": "high" if any(s >= 500 or s == 409 for s in status_counts) else "medium",
                "count": len(err_events),
                "statuses": {str(k): v for k, v in status_counts.items()},
                "detail": f"共发生 {len(err_events)} 次 HTTP 异常/冲突（状态码分布 {dict(status_counts)}）",
            }
        )

    # 6. 被取消或超长单次批处理（>10 分钟）
    for ev in events:
        m = ev.get("metrics") if isinstance(ev.get("metrics"), dict) else {}
        el_s = int(ev.get("elapsed_ms") or 0) / 1000.0
        if m.get("cancelled") or el_s >= 600.0:
            alerts.append(
                {
                    "code": "CANCELLED_OR_LONG_BATCH",
                    "severity": "medium" if m.get("cancelled") else "high",
                    "op": ev.get("op"),
                    "elapsed_s": round(el_s, 1),
                    "cancelled": bool(m.get("cancelled")),
                    "detail": f"{ev.get('op')} 耗时 {el_s:.1f}s（cancelled={bool(m.get('cancelled'))}）",
                }
            )

    # 7. 本地 LLM 吞吐/重试/思考链开销告警
    by_kind = trace_stats.get("by_kind") or {}
    for kind, st in by_kind.items():
        if st.get("calls", 0) >= 3 and st.get("tok_per_s", 0) > 0 and st["tok_per_s"] < 15.0 and st.get("total_s", 0) >= 60.0:
            alerts.append(
                {
                    "code": "SLOW_LLM_THROUGHPUT",
                    "severity": "medium",
                    "kind": kind,
                    "tok_per_s": st["tok_per_s"],
                    "avg_s": st["avg_s"],
                    "total_s": st["total_s"],
                    "detail": f"本地模型 {kind} 平均生成速度 {st['tok_per_s']} tok/s（均耗 {st['avg_s']}s/批，总耗 {st['total_s']}s），应减少冗余输出 token 或缩小处理集",
                }
            )
        if st.get("reasoning_chars", 0) >= 1000:
            alerts.append(
                {
                    "code": "REASONING_TOKEN_OVERHEAD",
                    "severity": "high",
                    "kind": kind,
                    "reasoning_chars": st["reasoning_chars"],
                    "detail": f"本地模型 {kind} 输出了 {st['reasoning_chars']} 字思考链（reasoning_content），检查 /no_think 与 assistant_prefill 是否生效",
                }
            )
        if st.get("fail", 0) >= 2 or st.get("retries", 0) >= 3:
            alerts.append(
                {
                    "code": "EXCESSIVE_LLM_RETRIES",
                    "severity": "medium",
                    "kind": kind,
                    "fail": st["fail"],
                    "retries": st["retries"],
                    "detail": f"本地模型 {kind} 出现 {st['fail']} 次失败 / {st['retries']} 次结构重试",
                }
            )

    # 8. 大量逐条仲裁后紧跟全量双轨润色
    arb_calls = (by_kind.get("arbitrate") or {}).get("calls", 0)
    pol_calls = (by_kind.get("polish") or {}).get("calls", 0)
    if arb_calls >= 50 and pol_calls >= 10:
        alerts.append({
            "code": "REDUNDANT_ARBITRATE_AND_POLISH",
            "severity": "low",
            "arbitrate_calls": arb_calls,
            "polish_calls": pol_calls,
            "detail": f"先逐条仲裁 {arb_calls} 次又做 {pol_calls} 批润色；建议仅对极低相似度（sim<0.35，≤30 条）做单句仲裁，其余交给 polish --dual",
        })
    alerts.extend(detect_standard_anomalies(events, trace_stats))
    return alerts


def build_digest(
    folder: Path,
    events: list[dict[str, Any]],
    *,
    output_dir: str | Path | None = None,
    media_stem: str = "",
    day_aggregated: bool = False,
    included_runs: list[str] | None = None,
) -> dict[str, Any]:
    """根据事件流与同场次本地模型留痕构建面向 Agent 的紧凑诊断 JSON。"""
    op_stats: dict[str, dict[str, Any]] = {}
    first_ts = events[0].get("timestamp") if events else ""
    last_ts = events[-1].get("timestamp") if events else ""
    first_epoch = float(events[0].get("epoch") or 0.0) if events else 0.0
    last_epoch = float(events[-1].get("epoch") or 0.0) if events else 0.0
    wall_s = round(max(0.0, last_epoch - first_epoch), 1) if len(events) >= 2 else 0.0

    day_part, folder_run_id, folder_stem = _parse_run_folder_name(folder.name)
    effective_stem = (
        media_stem
        if (media_stem and media_stem != folder.name)
        else (folder_stem or folder.name)
    )
    t_root = (
        traces_root(output_dir)
        if output_dir is not None
        else folder.parent.parent / "local_llm_traces"
    )
    trace_folder = t_root / folder.name
    if not (trace_folder / "traces.jsonl").exists() and day_part and effective_stem:
        cand = t_root / f"{day_part}_{_safe_stem(effective_stem)}"
        if (cand / "traces.jsonl").exists():
            trace_folder = cand
    trace_jsonl = trace_folder / "traces.jsonl"
    trace_html = trace_folder / "index.html"
    # 按本次会话事件时间窗（扣除首个长请求自身耗时）过滤 traces.jsonl，避免同天多次运行串台
    start_epochs = [
        float(e.get("epoch") or 0.0) - max(0.0, float(e.get("elapsed_ms") or 0.0)) / 1000.0
        for e in events
        if float(e.get("epoch") or 0.0) > 0
    ]
    min_trace_epoch = (min(start_epochs) - 5.0) if start_epochs else None
    max_trace_epoch = (last_epoch + 5.0) if last_epoch > 0 else None
    trace_stats = aggregate_trace_metrics(
        trace_jsonl,
        min_epoch=min_trace_epoch,
        max_epoch=max_trace_epoch,
    )

    total_active_ms = 0
    cue_trajectory: list[int] = []
    latest_state: dict[str, Any] = {}
    mode_seen = "standard"
    session_run_id = folder_run_id
    scope_label = ""

    for ev in events:
        op = str(ev.get("op") or ev.get("path") or "op")
        el = max(0, int(ev.get("elapsed_ms") or 0))
        ok = bool(ev.get("ok", True))
        total_active_ms += el

        if ev.get("session_run_id"):
            session_run_id = str(ev["session_run_id"])
        if ev.get("scope_label"):
            scope_label = str(ev["scope_label"])

        st = op_stats.setdefault(op, {"calls": 0, "ok": 0, "errors": 0, "total_ms": 0, "max_ms": 0})
        st["calls"] += 1
        if ok:
            st["ok"] += 1
        else:
            st["errors"] += 1
        st["total_ms"] += el
        st["max_ms"] = max(st["max_ms"], el)

        st_after = ev.get("state_after") if isinstance(ev.get("state_after"), dict) else {}
        if st_after:
            latest_state = st_after
            if st_after.get("mode"):
                mode_seen = str(st_after["mode"])
            if st_after.get("scope_label"):
                scope_label = str(st_after["scope_label"])
            if st_after.get("session_run_id") and not session_run_id:
                session_run_id = str(st_after["session_run_id"])
            cc = st_after.get("cue_count")
            if isinstance(cc, int) and (not cue_trajectory or cue_trajectory[-1] != cc):
                cue_trajectory.append(cc)

    ops_ranked = [
        {
            "op": op,
            "calls": s["calls"],
            "errors": s["errors"],
            "total_s": round(s["total_ms"] / 1000.0, 1),
            "avg_s": round((s["total_ms"] / 1000.0) / max(1, s["calls"]), 2),
            "max_s": round(s["max_ms"] / 1000.0, 1),
        }
        for op, s in sorted(op_stats.items(), key=lambda kv: kv[1]["total_ms"], reverse=True)
    ]

    alerts = detect_anomalies(events, trace_stats)
    timeline = _compress_timeline(events)

    out_digest: dict[str, Any] = {
        "schema_version": 1,
        "run_name": folder.name,
        "day": day_part,
        "session_run_id": session_run_id,
        "scope_label": scope_label,
        "day_aggregated": bool(day_aggregated),
        "media_stem": effective_stem,
        "zero_plaintext": True,
        "mode": mode_seen,
        "started_at": first_ts,
        "updated_at": last_ts,
        "wall_s": wall_s,
        "active_api_s": round(total_active_ms / 1000.0, 1),
        "event_count": len(events),
        "cue_trajectory": cue_trajectory[-12:],
        "latest_state": latest_state,
        "anomalies": alerts,
        "anomaly_count": len(alerts),
        "ops_breakdown": ops_ranked[:20],
        "local_llm": trace_stats,
        "timeline": timeline,
        "files": {
            "events_jsonl": str(folder / "events.jsonl"),
            "digest_json": str(folder / "digest.json"),
            "summary_md": str(folder / "summary.md"),
            "trace_html": str(trace_html) if trace_html.exists() else None,
            "trace_jsonl": str(trace_jsonl) if trace_jsonl.exists() else None,
        },
    }
    if included_runs is not None:
        out_digest["included_runs"] = list(included_runs)
    return out_digest


def render_summary_markdown(digest: dict[str, Any]) -> str:
    """把 ``digest`` 渲染为 <1500 token 的 Agent 专用速览 Markdown 报告。"""
    scope_info = ""
    if digest.get("scope_label"):
        scope_info += f" | Scope: `{digest['scope_label']}`"
    if digest.get("day_aggregated"):
        runs_cnt = len(digest.get("included_runs") or [])
        scope_info += f" | Day Aggregated ({runs_cnt} runs)"
    lines: list[str] = [
        f"# KikuSub Agent Run Digest · {digest.get('run_name', '')}",
        "",
        f"- **Mode**: `{digest.get('mode', 'standard')}` (zero-plaintext diagnostic){scope_info}",
        f"- **Window**: `{digest.get('started_at') or '-'}` → `{digest.get('updated_at') or '-'}` | Wall: **{digest.get('wall_s', 0)}s** | Active API: **{digest.get('active_api_s', 0)}s** | Events: **{digest.get('event_count', 0)}**",
        f"- **Cue Trajectory**: `{' -> '.join(map(str, digest.get('cue_trajectory') or [])) or '-'}`",
    ]
    latest = digest.get("latest_state") or {}
    if latest:
        lines.append(
            f"- **Latest State**: cues={latest.get('cue_count', '-')} | rev={latest.get('workspace_revision', '-')} | translations={latest.get('translations_summary') or '-'}"
        )

    alerts = digest.get("anomalies") or []
    lines.append("")
    lines.append(f"## Auto-Detected Alerts ({len(alerts)})")
    if not alerts:
        lines.append("- None")
    else:
        for a in alerts:
            lines.append(f"- **[{a.get('severity', 'info').upper()}] `{a.get('code')}`**: {a.get('detail')}")

    ops = digest.get("ops_breakdown") or []
    if ops:
        lines.extend(
            [
                "",
                "## Operation Breakdown (Top by Time)",
                "| Op | Calls | Err | Total(s) | Avg(s) | Max(s) |",
                "|---|---:|---:|---:|---:|---:|",
            ]
        )
        for row in ops[:12]:
            lines.append(
                f"| `{row['op']}` | {row['calls']} | {row['errors']} | {row['total_s']} | {row['avg_s']} | {row['max_s']} |"
            )

    llm = digest.get("local_llm") or {}
    by_kind = llm.get("by_kind") or {}
    if by_kind:
        lines.extend(
            [
                "",
                f"## Local LLM Telemetry ({llm.get('total_calls', 0)} calls · {llm.get('total_elapsed_s', 0)}s · models={', '.join(llm.get('models') or ['-'])})",
                "| Kind | Calls | Fail/Retry | Total(s) | Avg(s) | In Tok | Out Tok | Tok/s | Reas Chars |",
                "|---|---:|---:|---:|---:|---:|---:|---:|---:|",
            ]
        )
        for kind, st in by_kind.items():
            lines.append(
                f"| `{kind}` | {st['calls']} | {st['fail']}/{st['retries']} | {st['total_s']} | {st['avg_s']} | {st['prompt_tokens']} | {st['completion_tokens']} | {st['tok_per_s']} | {st['reasoning_chars']} |"
            )

    timeline = digest.get("timeline") or []
    if timeline:
        lines.extend(["", "## Compressed Phase Timeline"])
        for row in timeline[:25]:
            t_start = str(row.get("start_ts") or "")[-8:]
            el_s = round(int(row.get("elapsed_ms") or 0) / 1000.0, 1)
            cue_delta = ""
            if row.get("cue_start") is not None and row.get("cue_end") is not None and row["cue_start"] != row["cue_end"]:
                cue_delta = f" cues:{row['cue_start']}→{row['cue_end']}"
            extras = []
            if row.get("count", 1) > 1:
                extras.append(f"×{row['count']}")
            if row.get("applied"):
                extras.append(f"applied={row['applied']}")
            if row.get("noisy_applied"):
                extras.append(f"noisy={row['noisy_applied']}")
            if row.get("changed") is not None:
                extras.append(f"changed={row['changed']}")
            if row.get("errors"):
                extras.append(f"err={row['errors']}")
            if row.get("cancelled"):
                extras.append("CANCELLED")
            ext_str = (" " + " ".join(extras)) if extras else ""
            lines.append(f"- `{t_start}` **{row['op']}** ({el_s}s{ext_str}{cue_delta})")

    files = digest.get("files") or {}
    lines.extend(["", "## Pointers"])
    for key in ("trace_html", "events_jsonl", "digest_json"):
        if files.get(key):
            lines.append(f"- `{key}`: `{files[key]}`")
    lines.append("")
    return "\n".join(lines)


def _read_events(jsonl_path: Path) -> list[dict[str, Any]]:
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


class AgentRunRecorder:
    """线程安全的 Agent 运行诊断记录器：写零正文 events.jsonl + digest.json + summary.md。"""

    def __init__(
        self,
        output_dir: str | Path,
        *,
        media_stem: str = "",
        day: str | None = None,
        run_id: str = "",
        scope_label: str = "",
    ) -> None:
        self.output_dir = Path(output_dir)
        self.media_stem = media_stem or "session"
        self.run_id = _safe_run_id(run_id)
        self.scope_label = str(scope_label or "").strip()[:80]
        self.folder = run_dir(self.output_dir, self.media_stem, day=day, run_id=self.run_id)
        self.events_path = self.folder / "events.jsonl"
        self.digest_path = self.folder / "digest.json"
        self.summary_path = self.folder / "summary.md"
        self.latest_path = runs_root(self.output_dir) / "latest.json"

    def record(
        self,
        *,
        op: str,
        actor: str = "cli",
        method: str = "",
        path: str = "",
        http_status: int = 200,
        ok: bool = True,
        elapsed_ms: int = 0,
        req_id: str = "",
        params: dict[str, Any] | None = None,
        state_before: dict[str, Any] | None = None,
        state_after: dict[str, Any] | None = None,
        metrics: dict[str, Any] | None = None,
        error: str = "",
        session_run_id: str = "",
        scope_label: str = "",
        refresh_digest: bool = True,
    ) -> dict[str, Any] | None:
        if is_disabled():
            return None
        try:
            now_ts = time.time()
            ts_str = datetime.datetime.fromtimestamp(now_ts).strftime("%Y-%m-%d %H:%M:%S")
            eff_run_id = _safe_run_id(session_run_id or self.run_id)
            eff_scope = str(scope_label or self.scope_label or "").strip()[:80]
            entry: dict[str, Any] = {
                "id": uuid.uuid4().hex[:10],
                "timestamp": ts_str,
                "epoch": round(now_ts, 3),
                "op": str(op or "op")[:64],
                "actor": str(actor or "cli")[:24],
                "method": str(method or "")[:12],
                "path": str(path or "")[:120],
                "http_status": int(http_status),
                "ok": bool(ok),
                "elapsed_ms": max(0, int(elapsed_ms)),
                "req_id": str(req_id or "")[:16],
                "params": _sanitize_value(params or {}) if params else {},
                "state_before": _sanitize_value(state_before or {}) if state_before else {},
                "state_after": _sanitize_value(state_after or {}) if state_after else {},
                "metrics": _sanitize_value(metrics or {}) if metrics else {},
                "error": str(error or "")[:160],
            }
            if eff_run_id:
                entry["session_run_id"] = eff_run_id
            if eff_scope:
                entry["scope_label"] = eff_scope

            with _LOCK:
                root = runs_root(self.output_dir)
                root.mkdir(parents=True, exist_ok=True)
                _chmod_dir_private(root)
                self.folder.mkdir(parents=True, exist_ok=True)
                _chmod_dir_private(self.folder)

                with open(self.events_path, "a", encoding="utf-8") as fh:
                    fh.write(json.dumps(entry, ensure_ascii=False) + "\n")
                _chmod_private(self.events_path)

                if refresh_digest:
                    events = _read_events(self.events_path)
                    digest = build_digest(
                        self.folder,
                        events,
                        output_dir=self.output_dir,
                        media_stem=self.media_stem,
                    )
                    write_text_atomic(self.digest_path, json.dumps(digest, ensure_ascii=False, indent=2))
                    _chmod_private(self.digest_path)
                    write_text_atomic(self.summary_path, render_summary_markdown(digest))
                    _chmod_private(self.summary_path)
                    latest_meta = {
                        "run_name": self.folder.name,
                        "media_stem": self.media_stem,
                        "session_run_id": eff_run_id,
                        "scope_label": eff_scope or digest.get("scope_label") or "",
                        "updated_at": ts_str,
                        "epoch": round(now_ts, 3),
                        "digest_json": str(self.digest_path),
                        "summary_md": str(self.summary_path),
                        "events_jsonl": str(self.events_path),
                        "event_count": digest["event_count"],
                        "anomaly_count": digest["anomaly_count"],
                    }
                    write_text_atomic(self.latest_path, json.dumps(latest_meta, ensure_ascii=False, indent=2))
                    _chmod_private(self.latest_path)
            return entry
        except Exception:  # noqa: BLE001 - 诊断留痕故障绝不能阻断主业务
            log.warning("写入 Agent 诊断事件失败", exc_info=True)
            return None


def list_diagnostic_runs(output_dir: str | Path, *, limit: int = 20) -> dict[str, Any]:
    """列出全部 Agent 运行诊断场次（零正文、零台词）。"""
    root = runs_root(output_dir)
    runs: list[dict[str, Any]] = []
    known_day_stems: set[tuple[str, str]] = set()
    if root.exists():
        for child in root.iterdir():
            if not child.is_dir():
                continue
            events_p = child / "events.jsonl"
            digest_p = child / "digest.json"
            if not events_p.exists() and not digest_p.exists():
                continue
            try:
                stat = (digest_p if digest_p.exists() else events_p).stat()
                digest_meta: dict[str, Any] = {}
                if digest_p.exists():
                    digest_meta = json.loads(digest_p.read_text(encoding="utf-8", errors="replace"))
            except (OSError, ValueError):
                continue
            day_p, rid_p, stem_p = _parse_run_folder_name(child.name)
            m_stem = str(digest_meta.get("media_stem") or stem_p or child.name)
            if day_p and m_stem:
                known_day_stems.add((day_p, _safe_stem(m_stem)))
            runs.append(
                {
                    "name": child.name,
                    "day": day_p,
                    "session_run_id": digest_meta.get("session_run_id") or rid_p,
                    "scope_label": digest_meta.get("scope_label") or "",
                    "media_stem": m_stem,
                    "mode": digest_meta.get("mode") or "unknown",
                    "updated_at": round(stat.st_mtime, 3),
                    "wall_s": digest_meta.get("wall_s", 0.0),
                    "active_api_s": digest_meta.get("active_api_s", 0.0),
                    "event_count": digest_meta.get("event_count", 0),
                    "anomaly_count": digest_meta.get("anomaly_count", 0),
                    "digest_json": str(digest_p),
                    "summary_md": str(child / "summary.md"),
                }
            )

    # 兼容：若某个场次只有 local_llm_traces 而尚无 agent_runs（例如旧版本跑过的测试），也允许按需聚合发现
    t_root = traces_root(output_dir)
    known = {r["name"] for r in runs}
    if t_root.exists():
        for child in t_root.iterdir():
            if not child.is_dir() or child.name in known:
                continue
            day_p, _rid_p, stem_p = _parse_run_folder_name(child.name)
            if day_p and stem_p and (day_p, _safe_stem(stem_p)) in known_day_stems:
                continue
            t_jsonl = child / "traces.jsonl"
            if not t_jsonl.exists():
                continue
            try:
                stat = t_jsonl.stat()
            except OSError:
                continue
            runs.append(
                {
                    "name": child.name,
                    "day": day_p,
                    "session_run_id": "",
                    "scope_label": "",
                    "media_stem": stem_p or child.name,
                    "mode": "trace_only",
                    "updated_at": round(stat.st_mtime, 3),
                    "wall_s": 0.0,
                    "active_api_s": 0.0,
                    "event_count": 0,
                    "anomaly_count": 0,
                    "trace_jsonl": str(t_jsonl),
                    "trace_html": str(child / "index.html"),
                }
            )

    runs.sort(key=lambda r: (r["updated_at"], r["name"]), reverse=True)
    return {
        "root": str(root),
        "total_runs": len(runs),
        "runs": runs[: max(1, int(limit))],
    }


def _resolve_latest_run_name(output_dir: str | Path) -> str | None:
    root = runs_root(output_dir)
    latest_p = root / "latest.json"
    if latest_p.exists():
        try:
            meta = json.loads(latest_p.read_text(encoding="utf-8", errors="replace"))
            rn = str(meta.get("run_name") or "").strip()
            if rn and (root / rn).is_dir():
                return rn
        except (OSError, ValueError):
            pass
    listed = list_diagnostic_runs(output_dir, limit=1)
    if not listed["runs"]:
        return None
    return str(listed["runs"][0]["name"])


def read_diagnostic_run(
    output_dir: str | Path,
    name: str = "latest",
    *,
    include_events: bool = False,
    max_events: int = 120,
    day_aggregate: bool = False,
) -> dict[str, Any] | None:
    """读取指定场次的诊断报告；默认仅汇总单次会话/作用域，``day_aggregate=True`` 时聚合全天同片全部场次。"""
    root = runs_root(output_dir)
    target_name = str(name or "latest").strip()
    if target_name == "latest":
        resolved = _resolve_latest_run_name(output_dir)
        if not resolved:
            return None
        target_name = resolved

    # 防止路径穿越
    if "/" in target_name or "\\" in target_name or target_name in {".", ".."}:
        return None

    folder = root / target_name
    events_p = folder / "events.jsonl"
    trace_p = traces_root(output_dir) / target_name / "traces.jsonl"
    if not folder.exists() and not trace_p.exists():
        return None

    day_p, _rid_p, stem_p = _parse_run_folder_name(target_name)
    digest_meta_stem = ""
    digest_p = folder / "digest.json"
    if digest_p.exists():
        try:
            dm = json.loads(digest_p.read_text(encoding="utf-8", errors="replace"))
            digest_meta_stem = str(dm.get("media_stem") or "")
        except (OSError, ValueError):
            pass
    media_stem = digest_meta_stem or stem_p or target_name

    if day_aggregate and day_p and media_stem:
        target_stem_safe = _safe_stem(media_stem)
        combined_events: list[dict[str, Any]] = []
        included_runs: list[str] = []
        if root.exists():
            for child in sorted(root.iterdir(), key=lambda p: p.name):
                if not child.is_dir():
                    continue
                c_day, _c_rid, c_stem = _parse_run_folder_name(child.name)
                if c_day != day_p or _safe_stem(c_stem) != target_stem_safe:
                    continue
                ev_file = child / "events.jsonl"
                if not ev_file.exists():
                    continue
                included_runs.append(child.name)
                combined_events.extend(_read_events(ev_file))
        combined_events.sort(
            key=lambda e: (float(e.get("epoch") or 0.0), str(e.get("timestamp") or ""))
        )
        day_folder = root / f"{day_p}_{target_stem_safe}"
        digest = build_digest(
            day_folder,
            combined_events,
            output_dir=output_dir,
            media_stem=media_stem,
            day_aggregated=True,
            included_runs=included_runs or [target_name],
        )
        out: dict[str, Any] = {
            "digest": digest,
            "summary_md": render_summary_markdown(digest),
        }
        if include_events:
            limit = max(1, min(1000, int(max_events)))
            out["events"] = combined_events[-limit:]
        return out

    events = _read_events(events_p) if events_p.exists() else []
    # 若旧版单目录 events.jsonl 内混有多个 session_run_id，默认只取最近一轮，加 --day 看全天
    if not day_aggregate and events:
        run_ids = [str(e.get("session_run_id") or "") for e in events if e.get("session_run_id")]
        if len(set(run_ids)) > 1:
            last_rid = run_ids[-1]
            events = [e for e in events if str(e.get("session_run_id") or "") == last_rid]

    digest = build_digest(folder, events, output_dir=output_dir, media_stem=media_stem)
    out = {
        "digest": digest,
        "summary_md": render_summary_markdown(digest),
    }
    if include_events:
        limit = max(1, min(1000, int(max_events)))
        out["events"] = events[-limit:]
    return out
