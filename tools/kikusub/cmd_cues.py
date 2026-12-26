"""`kikusub` 工程/字幕/章节/作用域/清理命令族（T6 从 kikusub.py 拆出）。"""

from __future__ import annotations

import difflib
import json
import re
import urllib.parse
from pathlib import Path

try:
    from tools.kikusub.cli_common import (
        CliError,
        Client,
        EXIT_USAGE,
        _alt_rows,
        _cue_metrics,
        _db,
        _edit_summary,
        _json_out,
        _parse_cli_time,
        _parse_indices_spec,
        _redact_text_meta,
        _require_1based_index,
        _resolve_cli_scope_cues,
        _tc,
        auto_checkpoint,
        clear_pinned_project,
        media_audio_channels,
        session_pin_path,
        table,
        write_pinned_project,
    )
except ImportError:  # pragma: no cover - 直接运行脚本或 PyInstaller 冻结态回退同级导入
    from cli_common import (  # type: ignore[no-redef]
        CliError,
        Client,
        EXIT_USAGE,
        _alt_rows,
        _cue_metrics,
        _db,
        _edit_summary,
        _json_out,
        _parse_cli_time,
        _parse_indices_spec,
        _redact_text_meta,
        _require_1based_index,
        _resolve_cli_scope_cues,
        _tc,
        auto_checkpoint,
        clear_pinned_project,
        media_audio_channels,
        session_pin_path,
        table,
        write_pinned_project,
    )


def cmd_project(client: Client, args) -> dict:
    action = str(getattr(args, "project_action", "status") or "status").strip()
    if action == "open":
        if not str(getattr(args, "path", "") or "").strip():
            args.path = str(getattr(args, "target", "") or "").strip()
        return cmd_open(client, args)

    if action == "pin":
        pid = str(
            getattr(args, "target", "")
            or getattr(args, "project", "")
            or getattr(client, "project_id", "")
            or ""
        ).strip()
        if not pid:
            raise CliError("请提供要锁定的 project_id，或先在 KikuSub 打开工程")
        pin_file = write_pinned_project(pid)
        res = {"pinned": True, "project_id": pid, "pin_file": str(pin_file)}
        if args.json:
            _json_out(res)
            return res
        print(f"已锁定工程 {pid} -> {pin_file}")
        return res

    if action == "unpin":
        removed, pin_file = clear_pinned_project()
        res = {
            "unpinned": True,
            "removed": removed,
            "pin_file": str(pin_file) if pin_file else "",
        }
        if args.json:
            _json_out(res)
            return res
        print(f"已解除工程锁定（{pin_file or '未设置 Pin 文件'}）")
        return res

    if action == "list":
        params: dict[str, object] = {"limit": int(getattr(args, "limit", 50) or 50)}
        query = str(getattr(args, "query", "") or "").strip()
        if query:
            params["query"] = query
        cid = str(getattr(args, "collection", "") or "").strip()
        if cid:
            params["collection_id"] = cid
        if bool(getattr(args, "only_existing", False)):
            params["only_existing"] = "true"
        qs = urllib.parse.urlencode(params)
        res = client.get(f"/api/projects?{qs}")
        if args.json:
            _json_out(res)
            return res
        items = res.get("items") or []
        if not items:
            print("暂无匹配的工程记录。")
            return res
        rows = []
        for idx, it in enumerate(items, 1):
            mark = "*" if it.get("is_current") else ""
            tr = it.get("translations") or {}
            tr_str = ",".join(f"{k}:{v}" for k, v in sorted(tr.items())) if tr else "-"
            status_flag = "" if it.get("exists", True) else " [缺失]"
            rows.append([
                f"{idx}{mark}",
                str(it.get("project_id") or "-"),
                f"{it.get('name') or ''}{status_flag}",
                str(it.get("cue_count", 0)),
                tr_str,
                str(it.get("mode") or "standard"),
                str(it.get("media_path") or ""),
            ])
        print(table(["#", "工程ID", "文件名", "条数", "译文", "模式", "路径"], rows))
        return res

    if action in ("reset", "delete", "purge"):
        purge_mode = str(getattr(args, "mode", "") or "reset") if action == "purge" else action
        if not bool(getattr(args, "yes", False)):
            raise CliError(
                f"project {action} 会清空磁盘工程数据，请显式传入 --yes 确认（原媒体文件绝不会被删）。"
            )
        target_path = str(getattr(args, "path", "") or getattr(args, "target", "") or "").strip()
        if target_path:
            target_path = str(Path(target_path).expanduser().resolve())
        delete_exports = bool(getattr(args, "delete_exports", False)) and purge_mode == "delete"
        body: dict[str, object] = {
            "media_path": target_path,
            "mode": purge_mode,
            "delete_exports": delete_exports,
        }
        explicit_pid = str(getattr(args, "project", "") or "").strip()
        if explicit_pid:
            body["project_id"] = explicit_pid
        res = client.post("/api/projects/purge", body)
        if args.json:
            _json_out(res)
            return res
        verb = "已重置工程进度" if purge_mode == "reset" else "已删除工程数据"
        freed_kb = round(float(res.get("freed") or 0) / 1024, 1)
        print(
            f"{verb}：{res.get('media_path') or res.get('project_id') or '当前工程'} "
            f"（清理 {res.get('removed', 0)} 个文件，释放 {freed_kb} KB；原媒体文件未动）"
        )
        return res

    config = client.get("/api/config")
    session = client.get("/api/session")
    cues = client.get("/api/cues")
    proposals = client.get("/api/proposals/status")
    media = session.get("media") or {}
    source = session.get("review_source") or {}
    engines = [
        {
            "key": item.get("key"),
            "label": item.get("label"),
            "languages": list(item.get("languages") or ()),
            "enabled": bool(item.get("enabled")),
            "installed": bool(item.get("installed")),
            "reviewable": bool(item.get("reviewable")),
        }
        for item in (config.get("engines") or [])
        if isinstance(item, dict) and item.get("key")
    ]
    payload = {
        "project_id": str(getattr(client, "project_id", "") or ""),
        "project_pinned": bool(getattr(client, "project_pinned", False)),
        "project_source": str(getattr(client, "project_source", "runtime")),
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
            "audio_channels": media_audio_channels(media),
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
        "engines": engines,
        "output_dir": config.get("output_dir"),
        "export_dir": config.get("export_dir"),
    }
    if args.json:
        _json_out(payload)
        return payload
    print(f"KikuSub {config.get('version') or '?'}  ·  {client.base}  ·  pid {client.pid}")
    if media:
        ch = payload["media"].get("audio_channels")
        ch_tag = (
            f"  ·  {ch}ch 双声道（支持 rescue 拆声道）"
            if ch and ch >= 2
            else (f"  ·  {ch}ch" if ch else "")
        )
        print(
            f"媒体    {media.get('path') or '—'}\n"
            f"        {_tc(float(media.get('duration') or 0))}  ·  id {media.get('id') or '—'}{ch_tag}"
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


def cmd_open(client: Client, args) -> dict:
    raw_path = str(getattr(args, "path", "") or "").strip()
    if not raw_path:
        raise CliError("请提供本地媒体文件路径")
    media_path = str(Path(raw_path).expanduser().resolve())
    pin_requested = bool(getattr(args, "pin", False))
    if pin_requested and session_pin_path() is None:
        raise CliError(
            "当前环境未设置 KIKUSUB_PROJECT_FILE 或 GEMINI_WORKSPACE_DIR，无法写入会话 Pin 文件；请显式传 --project <id> 或设 KIKUSUB_PROJECT_FILE",
            EXIT_USAGE,
        )
    focus_gui = bool(getattr(args, "focus_gui", False))
    bound = client.post("/api/projects/open", {"path": media_path, "focus_gui": focus_gui})
    project_id = str(bound.get("project_id") or "")
    if project_id:
        client.project_id = project_id
    mode = str(bound.get("mode") or "standard")
    sensitive = bool(bound.get("sensitive")) or mode == "sensitive"
    client._sensitive_cache = sensitive

    bookmark_raw = bound.get("bookmark")
    bookmark_out = bookmark_raw
    if sensitive and isinstance(bookmark_raw, dict) and "text" in bookmark_raw:
        bookmark_out = {k: v for k, v in bookmark_raw.items() if k != "text"}
        bookmark_out["char_count"] = _redact_text_meta(bookmark_raw.get("text"))

    media_out = bound.get("media") or {"path": media_path, "name": Path(media_path).name}
    ws_info = bound.get("workspace") if isinstance(bound.get("workspace"), dict) else {}
    cue_count = int(ws_info.get("cues") or 0)
    payload: dict = {
        "project_id": project_id,
        "media": media_out,
        "cue_count": cue_count,
        "review_cleared": bool(bound.get("review_cleared")),
        "alt_review": bound.get("alt_review"),
        "bookmark": bookmark_out,
        "mode": mode,
        "sensitive": sensitive,
        "env_hint": f"export KIKUSUB_PROJECT={project_id}" if project_id else "",
    }
    if pin_requested and project_id:
        pin_file = write_pinned_project(project_id)
        payload["pinned"] = True
        payload["pin_file"] = str(pin_file)
    if sensitive:
        payload["redacted"] = True

    if args.json:
        _json_out(payload)
        return payload

    name = media_out.get("name") or Path(media_path).name
    dur = float(media_out.get("duration") or 0.0)
    media_id = str(media_out.get("id") or "")
    print(f"已打开  {name}  ·  {_tc(dur)}  ·  {project_id or media_id or '—'}  ·  字幕 {cue_count} 条")
    print(f"路径    {media_out.get('path') or media_path}")
    print(f"模式    {mode}" + ("（敏感零泄露隔离）" if sensitive else ""))
    if project_id:
        print(f"锁定    export KIKUSUB_PROJECT={project_id}")
    alt = payload.get("alt_review")
    if isinstance(alt, dict) and (alt.get("has") or alt.get("count")):
        print(f"第二版  已恢复 {alt.get('count', 0)} 条（{alt.get('engine') or '—'}）")
    return payload


WITH_B_MAX_WINDOW = 50
_GAP_KINDS = frozenset({"missed", "coverage", "ensemble"})


def _qa_item_status(item: dict, statuses: dict) -> str:
    item_id = str(item.get("id") or "")
    rec = statuses.get(item_id) if item_id else None
    if isinstance(rec, dict):
        return str(rec.get("status") or item.get("status") or "pending").strip().lower()
    if isinstance(rec, str) and rec.strip():
        return rec.strip().lower()
    return str(item.get("status") or "pending").strip().lower()


def _window_pending_gaps(
    client: Client,
    *,
    win_start: float,
    win_end: float,
    sensitive: bool,
    clamp_start: float | None = None,
    clamp_end: float | None = None,
) -> list[dict]:
    try:
        qa_resp = client.get("/api/qa?all_scopes=1&mode=v2")
    except CliError:
        return []
    if not isinstance(qa_resp, dict) or qa_resp.get("detached"):
        return []
    statuses = qa_resp.get("statuses") if isinstance(qa_resp.get("statuses"), dict) else {}
    out: list[dict] = []
    for raw in qa_resp.get("items") or []:
        if not isinstance(raw, dict):
            continue
        kind = str(raw.get("kind") or "").strip().lower()
        if kind not in _GAP_KINDS:
            continue
        if _qa_item_status(raw, statuses) != "pending":
            continue
        it_start = float(raw.get("start") or 0.0)
        it_end = float(raw.get("end") if raw.get("end") is not None else it_start)
        if not (it_end > win_start and it_start < win_end):
            continue
        clamped_start = max(it_start, clamp_start) if clamp_start is not None else it_start
        clamped_end = min(it_end, clamp_end) if clamp_end is not None else it_end
        if clamped_end <= clamped_start + 1e-3:
            continue
        was_clamped = (clamped_start > it_start + 1e-3) or (clamped_end < it_end - 1e-3)
        raw_dur = raw.get("dur")
        dur = (
            max(0.0, clamped_end - clamped_start)
            if was_clamped
            else (float(raw_dur) if raw_dur is not None else max(0.0, it_end - it_start))
        )
        entry: dict = {
            "id": str(raw.get("id") or ""),
            "kind": kind,
            "start": round(clamped_start, 3),
            "end": round(clamped_end, 3),
            "start_tc": _tc(clamped_start),
            "end_tc": _tc(clamped_end),
            "duration": round(max(0.0, dur), 2),
        }
        if was_clamped:
            entry["clamped"] = True
            entry["raw_start"] = round(it_start, 3)
            entry["raw_end"] = round(it_end, 3)
        if clamp_start is not None and it_start < clamp_start - 1e-3:
            entry["qa_markable"] = False
        if str(raw.get("reason") or "").strip():
            entry["reason"] = str(raw["reason"]).strip()
        if isinstance(raw.get("sub_spans"), list) and raw["sub_spans"]:
            sub_out = []
            for sub in raw["sub_spans"]:
                if not isinstance(sub, dict):
                    continue
                ss = float(sub.get("start") or 0.0)
                se = float(sub.get("end") if sub.get("end") is not None else ss)
                if clamp_start is not None:
                    ss = max(ss, clamp_start)
                if clamp_end is not None:
                    se = min(se, clamp_end)
                if se <= ss + 1e-3:
                    continue
                sub_item: dict = {
                    "start": round(ss, 3),
                    "end": round(se, 3),
                    "start_tc": _tc(ss),
                    "end_tc": _tc(se),
                    "dur": round(se - ss, 2),
                }
                if sub.get("channel"):
                    sub_item["channel"] = str(sub["channel"])
                sub_out.append(sub_item)
            if sub_out:
                entry["sub_spans"] = sub_out
        if sensitive:
            entry["char_count"] = _redact_text_meta(raw.get("text"))
        else:
            entry["text"] = str(raw.get("text") or "")
        out.append(entry)
    out.sort(key=lambda g: (g["start"], g["end"]))
    return out


_DIVERGENCE_STRIP_RE = re.compile(
    r"[\s\u3000、。，．,.!！?？…‥・:：;；「」『』（）()【】〔〕\"'`\-—―ー〜～♪♫]+"
)


def _fold_kana_and_strip(text: str) -> str:
    """去除标点空白并将片假名折回平假名（纯标准库，用于双引擎窗口相似度校验）。"""
    stripped = _DIVERGENCE_STRIP_RE.sub("", str(text or ""))
    out_chars: list[str] = []
    for ch in stripped:
        code = ord(ch)
        if 0x30A1 <= code <= 0x30F6:
            out_chars.append(chr(code - 0x60))
        else:
            out_chars.append(ch)
    return "".join(out_chars)


def _detect_divergence_clusters(
    window_cues: list[dict],
    alt_map: dict[int, dict],
    *,
    sensitive: bool,
) -> list[dict]:
    """检测连续 >= 3 条低相似度/非对称双引擎分歧簇，并以窗口拼接相似度过滤断句错位。"""
    del sensitive  # 常规与敏感模式均仅输出索引、时间码与数值相似度，绝不泄露正文
    if not alt_map or not window_cues:
        return []

    clusters: list[dict] = []
    run: list[dict] = []

    def _flush() -> None:
        if len(run) >= 3 and any(r["kind"] == "diff" for r in run):
            cat_a = _fold_kana_and_strip("".join(r["a_text"] for r in run))
            cat_b = _fold_kana_and_strip("".join(r["b_text"] for r in run))
            if cat_a and cat_b:
                win_sim = difflib.SequenceMatcher(None, cat_a, cat_b, autojunk=False).ratio()
                if win_sim >= 0.40:
                    run.clear()
                    return
            else:
                avg_ratio = sum(r["ratio"] for r in run) / len(run)
                if avg_ratio >= 0.35:
                    run.clear()
                    return
                win_sim = avg_ratio
            t0 = float(run[0]["start"])
            t1 = float(run[-1]["end"])
            clusters.append(
                {
                    "from_i": run[0]["i"],
                    "to_i": run[-1]["i"],
                    "count": len(run),
                    "start": t0,
                    "end": t1,
                    "start_tc": _tc(t0),
                    "end_tc": _tc(t1),
                    "window_similarity": round(win_sim, 3),
                }
            )
        run.clear()

    for cue in window_cues:
        idx = cue.get("global_index", cue["i"])
        row = alt_map.get(idx)
        if not row:
            _flush()
            continue
        kind = str(row.get("kind") or "")
        if kind not in ("diff", "only_a") or row.get("kana_only"):
            _flush()
            continue
        raw_ratio = row.get("ratio")
        ratio = float(raw_ratio) if raw_ratio is not None else 1.0
        if ratio < 0.40 or row.get("b_flag") == "asymmetric_diff":
            a_text = str(
                row.get("a_text") if row.get("a_text") is not None else (cue.get("text") or "")
            )
            b_text = str(row.get("b_text") or "")
            run.append(
                {
                    "i": idx,
                    "kind": kind,
                    "ratio": ratio,
                    "start": float(cue.get("start") or 0.0),
                    "end": float(cue.get("end") or 0.0),
                    "a_text": a_text,
                    "b_text": b_text,
                }
            )
        else:
            _flush()
    _flush()
    return clusters


def _load_translation_map(client: Client, lang_arg: str) -> tuple[str, list[str]]:
    if not lang_arg:
        return "", []
    data = client.get("/api/translations") or {}
    items = [it for it in (data.get("items") or []) if isinstance(it, dict)]
    picked: dict | None = None
    if lang_arg == "auto":
        picked = next((it for it in items if str(it.get("lang") or "") == "zh-Hans"), None)
        if picked is None:
            picked = next((it for it in items if str(it.get("lang") or "").strip()), None)
    else:
        picked = next((it for it in items if str(it.get("lang") or "") == lang_arg), None)
    if picked is None:
        return "", []
    resolved_lang = str(picked.get("lang") or "")
    texts = [str(t or "") for t in (picked.get("texts") or [])]
    return resolved_lang, texts


def cmd_cues(client: Client, args) -> dict:
    sensitive = client.is_sensitive()
    with_tr_arg = str(getattr(args, "with_translation", "") or "").strip()
    lang_arg = str(getattr(args, "lang", "") or "").strip()
    if lang_arg:
        if with_tr_arg in ("", "auto"):
            with_tr_arg = lang_arg
        elif with_tr_arg != lang_arg:
            raise CliError(
                f"--with-translation {with_tr_arg} 与 --lang {lang_arg} 冲突，二者只能保留一个语种"
            )
    chapter_arg = str(getattr(args, "chapter", "") or "").strip()
    parallel_local = bool(chapter_arg and getattr(client, "lease", ""))
    if parallel_local:
        import urllib.parse

        snapshot = client.get(f"/api/cues?chapter={urllib.parse.quote(chapter_arg, safe='')}")
        cues = snapshot.get("cues") or []
        total = len(cues)
        req_from = getattr(args, "start", None)
        req_to = getattr(args, "end", None)
        start = max(1, int(req_from)) if req_from is not None else 1
        end = min(total, int(req_to)) if req_to is not None else total
        if total == 0:
            start, end = 1, 0
        scope_meta = {
            "kind": "chapter",
            "chapter_id": snapshot.get("chapter_id"),
            "label": snapshot.get("chapter") or chapter_arg,
            "start": snapshot.get("chapter_start"),
            "end": snapshot.get("chapter_end"),
            "chapter_local": True,
        }
    else:
        snapshot = client.get("/api/cues")
        cues = snapshot.get("cues") or []
        total = len(cues)
        start, end, scope_meta = _resolve_cli_scope_cues(
            client,
            cues,
            chapter=chapter_arg,
            from_time=getattr(args, "from_time", None),
            to_time=getattr(args, "to_time", None),
            from_index=getattr(args, "start", None),
            to_index=getattr(args, "end", None),
            all_scopes=bool(getattr(args, "all_scopes", False)),
        )
    orig_start, orig_end = start, end
    truncated = False
    has_more = False
    next_from: int | None = None
    remaining = 0
    if args.with_b and total > 0 and start <= end:
        end = min(end, start + WITH_B_MAX_WINDOW - 1)
        truncated = end < orig_end
        has_more = truncated
        next_from = (end + 1) if has_more else None
        remaining = max(0, orig_end - end)

    window = cues[start - 1 : end] if total > 0 and start <= end else []
    for offset, cue in enumerate(window, start=start):
        if parallel_local:
            cue["global_index"] = int(cue.get("index") or offset)
            cue["i"] = int(cue.get("local_index") or offset)
        else:
            cue["i"] = offset

    if parallel_local and window:
        g_list = [int(c["global_index"]) for c in window]
        metric_payload = _cue_metrics(client, min(g_list), max(g_list), not args.no_metrics)
    else:
        metric_payload = _cue_metrics(client, start, end, not args.no_metrics)
    metrics = metric_payload["items"]
    alt = _alt_rows(client) if args.with_b else {}
    resolved_lang, tr_texts = _load_translation_map(client, with_tr_arg) if with_tr_arg else ("", [])
    items = []
    for cue in window:
        index = cue["i"]
        g_index = int(cue.get("global_index", index))
        text = str(cue.get("text") or "")
        item: dict = {
            "i": index,
            "start": cue.get("start"),
            "end": cue.get("end"),
            "start_tc": _tc(cue.get("start") or 0.0),
            "end_tc": _tc(cue.get("end") or 0.0),
            "raw_dbfs": (metrics.get(g_index) or {}).get("raw_dbfs"),
            "vocals_dbfs": (metrics.get(g_index) or {}).get("vocals_dbfs"),
        }
        if parallel_local:
            item["global_index"] = g_index
        if sensitive:
            item["char_count"] = _redact_text_meta(text)
        else:
            item["text"] = text
        if args.with_b:
            row = alt.get(g_index)
            if sensitive:
                item["b_char_count"] = _redact_text_meta((row or {}).get("b_text")) if row else 0
                item["b_kind"] = (row or {}).get("kind")
                item["b_ratio"] = (row or {}).get("ratio")
            else:
                item["b_text"] = (row or {}).get("b_text")
                item["b_kind"] = (row or {}).get("kind")
            if (row or {}).get("b_flag"):
                item["b_flag"] = row["b_flag"]
        if with_tr_arg:
            zh = tr_texts[g_index - 1] if 0 <= g_index - 1 < len(tr_texts) else ""
            if sensitive:
                item["translation_char_count"] = _redact_text_meta(zh)
            else:
                item["translation"] = zh
        items.append(item)
    payload: dict = {
        "total": total,
        "from": start,
        "to": end,
        "scope": scope_meta,
        "vocals_cached": metric_payload["vocals_cached"],
        "items": items,
    }
    if with_tr_arg:
        payload["translation_lang"] = resolved_lang
    gaps: list[dict] = []
    divergence_clusters: list[dict] = []
    if args.with_b:
        if window:
            if (
                scope_meta is not None
                and start == orig_start
                and scope_meta.get("start") is not None
            ):
                win_start = float(scope_meta["start"])
            elif scope_meta is None and start == 1:
                win_start = 0.0
            else:
                win_start = float(window[0].get("start") or 0.0)

            if scope_meta is not None and not has_more:
                win_end = (
                    float(scope_meta["end"])
                    if scope_meta.get("end") is not None
                    else float("inf")
                )
            elif scope_meta is None and end == total:
                win_end = float("inf")
            else:
                win_end = float(window[-1].get("end") or 0.0)
            clamp_start = (
                float(scope_meta["start"])
                if scope_meta and scope_meta.get("start") is not None
                else None
            )
            clamp_end = (
                float(scope_meta["end"])
                if scope_meta and scope_meta.get("end") is not None
                else None
            )
            gaps = _window_pending_gaps(
                client,
                win_start=win_start,
                win_end=win_end,
                sensitive=sensitive,
                clamp_start=clamp_start,
                clamp_end=clamp_end,
            )
            divergence_clusters = _detect_divergence_clusters(
                window, alt, sensitive=sensitive
            )
        payload.update(
            {
                "with_b_limit": WITH_B_MAX_WINDOW,
                "truncated": truncated,
                "has_more": has_more,
                "next_from": next_from,
                "remaining": remaining,
                "gaps": gaps,
                "divergence_clusters": divergence_clusters,
            }
        )
    if sensitive:
        payload["mode"] = "sensitive"
        payload["redacted"] = True
    if args.json:
        _json_out(payload)
        return payload
    headers = ["#", "开始", "结束", "raw dBFS", "vocals dBFS", "文本"]
    if args.with_b:
        headers.insert(5, "B 版")
    if with_tr_arg:
        headers.append("译文")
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
                cell = f"[已脱敏 · {b_cnt}字]" if b_cnt else "—"
            else:
                cell = item.get("b_text") or "—"
            if cell != "—" and item.get("b_flag") == "asymmetric_diff":
                cell = f"[!] {cell}"
            row.append(cell)
        if sensitive:
            row.append(f"[已脱敏 · {item.get('char_count', 0)}字]")
        else:
            row.append(item.get("text") or "")
        if with_tr_arg:
            if sensitive:
                tr_cnt = item.get("translation_char_count") or 0
                row.append(f"[已脱敏 · {tr_cnt}字]" if tr_cnt else "—")
            else:
                row.append(item.get("translation") or "—")
        rows.append(row)
    print(
        table(
            headers,
            rows,
            max_widths=[6, 8, 8, 9, 11] + ([40] if args.with_b else []) + [60] + ([50] if with_tr_arg else []),
        )
    )
    tag = " · [敏感脱敏]" if sensitive else ""
    print(f"\n{total} 条 · 显示第 {start}–{end} 条 · 人声缓存 {'有' if payload['vocals_cached'] else '无'}{tag}")
    if args.with_b and truncated and next_from is not None:
        print(
            f"已按 {WITH_B_MAX_WINDOW} 条分片截断，下一批请加 "
            f"--from {next_from} --to {min(orig_end, next_from + WITH_B_MAX_WINDOW - 1)}"
        )
    if args.with_b and gaps:
        summary = "；".join(f"{g['start_tc']}–{g['end_tc']} [{g['kind']}] {g['id']}" for g in gaps)
        print(f"本窗待核空档（{len(gaps)}）：{summary}")
    if args.with_b and divergence_clusters:
        cl_summary = "；".join(
            f"#{c['from_i']}–#{c['to_i']} ({c['start_tc']}–{c['end_tc']}, {c['count']}条, sim={c['window_similarity']:.2f})"
            for c in divergence_clusters
        )
        print(f"本窗双引擎分歧簇（{len(divergence_clusters)}）：{cl_summary}")
    return payload


def cmd_cue(client: Client, args) -> dict:
    sensitive = client.is_sensitive()
    index = int(args.index)
    raw_payload = client.get(f"/api/evidence/cues/{index}?with_b={'1' if args.with_b else '0'}")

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
            "mode": "sensitive",
            "redacted": True,
        }
    else:
        payload = dict(raw_payload)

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
    stale_langs = [str(x) for x in (snap.get("stale_translations") or []) if x]
    if stale_langs:
        payload["stale_translations"] = stale_langs
        if sensitive:
            payload["hint"] = (
                f"第 {index} 条原文已改，译文轨 {', '.join(stale_langs)} 已标为过期，请同步补译"
            )
        else:
            payload["hint"] = (
                f"第 {index} 条原文已改，译文轨 {', '.join(stale_langs)} 已标为过期，"
                f"请同步执行 kikusub translate edit {index} --lang {stale_langs[0]} --text <新译文>"
            )
    if args.json:
        _json_out(payload)
        return payload
    print(f"已更新  第 {index} 条（共 {payload['count']} 条 · 可用 kikusub undo 撤回）")
    if payload.get("hint"):
        print(f"提醒    {payload['hint']}")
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
    qa_synced = bool(snap.get("qa_synced"))
    payload = _edit_summary(
        snap,
        sensitive=sensitive,
        index=inserted_1,
        start=s0,
        end=s1,
        char_count=_redact_text_meta(text),
        qa_synced=qa_synced,
    )
    if args.json:
        _json_out(payload)
        return payload
    qa_tag = " · 已同步消项 QA" if qa_synced else ""
    print(f"已插入  第 {inserted_1} 条  {_tc(s0)} → {_tc(s1)}（共 {payload['count']} 条{qa_tag}）")
    return payload


def cmd_cues_patch(client: Client, args) -> dict:
    path = Path(args.file)
    try:
        raw_text = path.read_text(encoding="utf-8-sig")
    except OSError as exc:
        raise CliError(f"无法读取 patch 文件 {path}：{exc}") from exc
    try:
        raw = json.loads(raw_text)
    except json.JSONDecodeError as exc:
        raise CliError(f"patch 文件不是合法 JSON（{path}）：{exc}") from exc

    expected_digest = ""
    if isinstance(raw, list):
        ops = raw
    elif isinstance(raw, dict) and isinstance(raw.get("ops"), list):
        ops = raw["ops"]
        expected_digest = str(raw.get("expected_digest") or "").strip()
    else:
        raise CliError("patch JSON 必须为包含 ops 数组的对象或直接为操作数组")

    body: dict = {
        "ops": ops,
        "dry_run": bool(getattr(args, "dry_run", False)),
        "label": str(getattr(args, "label", "") or "").strip(),
    }
    chapter_arg = str(getattr(args, "chapter", "") or "").strip()
    if chapter_arg:
        if not getattr(client, "lease", ""):
            raise CliError(
                "cues-patch --chapter 为并行分章章内 1..N 专用，请先 `chapters claim` 并传 --lease；非并行单会话请直接用全局条号"
            )
        body["chapter"] = chapter_arg
        body["lease"] = client.lease
    if expected_digest:
        body["expected_digest"] = expected_digest

    res = client.post("/api/cues/batch-ops", body)
    if args.json:
        _json_out(res)
        return res
    prefix = "[dry-run] 预演完成" if res.get("dry_run") else "批量结构修订完成"
    qa_tag = " · 已同步消项 QA" if res.get("qa_synced") else ""
    print(
        f"{prefix}  {res.get('count_before')} → {res.get('count_after')} 条"
        f"（合并 {res.get('merged', 0)} · 删除 {res.get('deleted', 0)} · 插入 {res.get('inserted', 0)}）{qa_tag}"
    )
    if not res.get("dry_run") and res.get("can_undo"):
        print(f"  提示：可用 kikusub undo 一步撤回（{res.get('undo_label') or '批量结构修订'}）")
    return res


def cmd_status(client: Client, args) -> dict:
    payload = client.get("/api/proposals/status")
    workspace = None
    try:
        workspace = client.get("/api/workspace/status")
    except CliError:
        workspace = None
    project_id = str((workspace or {}).get("project_id") or client.project_id or "")
    active_pid = str((workspace or {}).get("active_project_id") or "")
    gui_focused = bool(project_id and active_pid and project_id == active_pid)
    active_job = (workspace or {}).get("active_job")
    background_jobs = list((workspace or {}).get("background_jobs") or [])
    if workspace is not None:
        payload = {
            **payload,
            "project_id": project_id,
            "gui_focused": gui_focused,
            "active_job": active_job,
            "background_jobs": background_jobs,
            "workspace": workspace,
        }
    payload["project_pinned"] = bool(getattr(client, "project_pinned", False))
    payload["project_source"] = str(getattr(client, "project_source", "runtime"))
    if args.json:
        _json_out(payload)
        return payload
    if workspace is not None:
        focus_tag = "GUI 聚焦中" if gui_focused else f"后台作业中（GUI 当前: {active_pid or '未打开'}）"
        print(
            f"工程 {project_id or '—'} ({focus_tag})  ·  版本 r{workspace.get('workspace_revision', 0)}"
            f"  ·  模式 {workspace.get('mode', 'standard')}  ·  字幕 {workspace.get('cue_count', 0)} 条"
        )
        if isinstance(active_job, dict):
            print(f"当前任务    [{active_job.get('kind')}] {active_job.get('percent', 0)}% {active_job.get('stage') or ''}")
        for bg in background_jobs:
            print(f"后台任务    [{bg.get('project_id') or bg.get('media_name') or '?'}] {bg.get('kind')} {bg.get('percent', 0)}%")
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
    snap = client.post("/api/history/checkpoint", {"label": label, "record": True}) or {}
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


def cmd_chapters(client: Client, args) -> dict:
    action = str(getattr(args, "chapters_action", "") or "").strip()

    if action == "claim":
        from .cli_common import write_session_lease

        target = str(getattr(args, "target", "") or "").strip()
        res = client.post(
            "/api/chapters/claim",
            {"chapter": target, "owner": str(getattr(args, "owner", "") or "").strip()},
        )
        saved_path = write_session_lease(str(res.get("lease_id") or ""))
        res["lease_persisted"] = bool(saved_path is not None)
        if saved_path is not None:
            res["lease_file"] = str(saved_path)
        else:
            res["usage_hint"] = f"--lease {res.get('lease_id')}"
        if args.json:
            _json_out(res)
            return res
        print(f"已锁定章节「{res.get('title')}」  lease={res.get('lease_id')}")
        return res

    if action == "release":
        from .cli_common import clear_session_lease

        req_body: dict = {"all": bool(getattr(args, "all", False))}
        arg_lease = str(getattr(args, "lease", "") or getattr(client, "lease", "") or "").strip()
        arg_chapter = str(getattr(args, "chapter", "") or "").strip()
        if not req_body["all"]:
            if arg_lease:
                req_body["lease_id"] = arg_lease
            elif arg_chapter:
                req_body["chapter"] = arg_chapter
        res = client.post("/api/chapters/release", req_body)
        if req_body["all"] or arg_lease:
            clear_session_lease()
        if args.json:
            _json_out(res)
            return res
        print(f"已释放 {res.get('released', 0)} 个租约")
        return res

    if action == "status":
        data = client.get("/api/chapters")
        marks = list(data.get("marks") or [])
        active_leases = list(data.get("active_leases") or [])
        lease_by_ch = {
            str(lease.get("chapter_id") or ""): lease
            for lease in active_leases
            if isinstance(lease, dict) and lease.get("chapter_id")
        }

        def _row(mark: dict) -> dict:
            cov = mark.get("coverage") if isinstance(mark.get("coverage"), dict) else {}
            start_v = float(mark.get("start") or 0.0)
            end_raw = mark.get("end")
            end_v = float(end_raw) if end_raw is not None else None
            duration_s = 0.0 if end_v is None else round(max(0.0, end_v - start_v), 3)
            cid = str(mark.get("id") or "")
            return {
                "chapter_id": cid,
                "title": str(mark.get("title") or ""),
                "start": start_v,
                "end": end_v,
                "range_tc": str(mark.get("range_tc") or ""),
                "duration_s": duration_s,
                "cue_count": int(cov.get("cue_count") or 0),
                "translated_count": int(cov.get("translated_count") or 0),
                "missing_count": int(cov.get("missing_count") or 0),
                "stale_count": int(cov.get("stale_count") or 0),
                "qa_pending": int(cov.get("qa_pending") or 0),
                "handoff_pending": int(cov.get("handoff_pending") or 0),
                "active_lease": lease_by_ch.get(cid),
            }

        chapter_q = str(getattr(args, "chapter", "") or "").strip()
        if chapter_q:
            _, mark = _resolve_chapter_mark(marks, chapter_q)
            res = _row(mark)
            if args.json:
                _json_out(res)
                return res
            lease_label = (res["active_lease"] or {}).get("lease_id") if isinstance(res["active_lease"], dict) else "-"
            print(
                f"{res['title']}  {res['range_tc']}  "
                f"条数={res['cue_count']}  缺失={res['missing_count']}  过期={res['stale_count']}  "
                f"QA待核={res['qa_pending']}  交接={res['handoff_pending']}  租约={lease_label}"
            )
            return res

        items = [_row(m) for m in marks if m.get("end") is not None]
        res = {"count": len(items), "chapters": items, "active_leases": active_leases}
        if args.json:
            _json_out(res)
            return res
        print(f"区间章节状态：{len(items)} 章")
        for it in items:
            lease_label = (it["active_lease"] or {}).get("lease_id") if isinstance(it["active_lease"], dict) else "-"
            print(
                f"  - {it['title']}  {it['range_tc']}  "
                f"条={it['cue_count']} 缺={it['missing_count']} 旧={it['stale_count']} "
                f"QA={it['qa_pending']} 交接={it['handoff_pending']} 租约={lease_label}"
            )
        return res

    if action == "leases":
        res = client.get("/api/chapters/leases")
        if args.json:
            _json_out(res)
            return res
        items = res.get("items") or []
        print(f"当前活跃租约：{len(items)} 个")
        for it in items:
            print(f"  - {it.get('lease_id')}  {it.get('chapter_title')}  owner={it.get('owner') or '-'}")
        return res

    if action == "auto-split":
        body = {
            "start": float(getattr(args, "start", 0.0) or 0.0),
            "end": getattr(args, "end", None),
            "parts": getattr(args, "parts", None),
            "chunk_min": float(getattr(args, "chunk_min", 15.0) or 15.0),
            "prefix": str(getattr(args, "prefix", "P") or "P").strip(),
            "dry_run": bool(getattr(args, "dry_run", False)),
        }
        res = client.post("/api/chapters/auto-split", body)
        if args.json:
            _json_out(res)
            return res
        print(
            f"自动分章完成（{res.get('parts')} 章"
            f" · 最长章 {float(res.get('max_duration_s') or 0.0):.1f}s"
            f"{' · 预演' if res.get('dry_run') else ''}）："
        )
        for ch in res.get("chapters") or []:
            print(f"  - {ch['title']}  {ch['range_tc']}  ({ch['cue_count']} 条)")
        print("派单词：")
        for p in res.get("prompts") or []:
            print(f"  {p}")
        return res

    if action == "pin":
        pid = str(
            getattr(args, "target", "")
            or getattr(args, "project", "")
            or getattr(client, "project_id", "")
            or ""
        ).strip()
        if not pid:
            raise CliError("请提供要锁定的 project_id，或先在 KikuSub 打开工程")
        pin_file = write_pinned_project(pid)
        res = {"pinned": True, "project_id": pid, "pin_file": str(pin_file)}
        if args.json:
            _json_out(res)
            return res
        print(f"已锁定工程 {pid} -> {pin_file}")
        return res

    if action == "unpin":
        removed, pin_file = clear_pinned_project()
        res = {
            "unpinned": True,
            "removed": removed,
            "pin_file": str(pin_file) if pin_file else "",
        }
        if args.json:
            _json_out(res)
            return res
        print(f"已解除工程锁定（{pin_file or '未设置 Pin 文件'}）")
        return res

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
        "target_ellipsis": str(getattr(args, "target_ellipsis", "auto") or "auto").strip(),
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
        out["hits"] = [
            {**h, "index_1based": int(h["index"]) + 1}
            if isinstance(h, dict) and "index" in h
            else h
            for h in (payload.get("hits") or [])
        ]
        out["samples"] = list(payload.get("samples") or [])
    return out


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
    if getattr(client, "lease", ""):
        body["lease"] = client.lease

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


def cmd_fillers(client: Client, args) -> dict:
    """句首词表读改：`list` / `add`（归安全档）/ `mute` / `unmute` / `remove`。

    与 `cmd_glossary` 同一条守卫：sensitive 模式下不回显词条正文，也不接受
    `add` 的明文参数（词条本身就是内容）。`add` 没有 `--tier`——「加了但不删」
    用 `mute`，这条必须与 ``{"extra": [], "muted": []}`` 的 schema 严格一致。
    """
    action = str(getattr(args, "fillers_action", "") or "").strip()
    sensitive = client.is_sensitive()

    if action == "pin":
        pid = str(
            getattr(args, "target", "")
            or getattr(args, "project", "")
            or getattr(client, "project_id", "")
            or ""
        ).strip()
        if not pid:
            raise CliError("请提供要锁定的 project_id，或先在 KikuSub 打开工程")
        pin_file = write_pinned_project(pid)
        res = {"pinned": True, "project_id": pid, "pin_file": str(pin_file)}
        if args.json:
            _json_out(res)
            return res
        print(f"已锁定工程 {pid} -> {pin_file}")
        return res

    if action == "unpin":
        removed, pin_file = clear_pinned_project()
        res = {
            "unpinned": True,
            "removed": removed,
            "pin_file": str(pin_file) if pin_file else "",
        }
        if args.json:
            _json_out(res)
            return res
        print(f"已解除工程锁定（{pin_file or '未设置 Pin 文件'}）")
        return res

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


def cmd_cues_import(client: Client, args) -> dict:
    sensitive = client.is_sensitive()
    path = str(Path(args.path).expanduser().resolve())
    data = client.post("/api/cues/import", {"path": path})
    payload = _edit_summary(data, sensitive=sensitive, imported_path=path) if sensitive else data
    if args.json:
        _json_out(payload)
    else:
        print(f"已导入字幕：{path}（共 {payload.get('count', len(data.get('cues') or []))} 条）")
    return payload


def cmd_replace_all(client: Client, args) -> dict:
    sensitive = client.is_sensitive()
    if sensitive:
        raise CliError("敏感隔离模式下禁止通过命令行参数明文查找替换")
    find_str = str(args.find or "")
    replace_str = str(args.replace or "")
    if not find_str:
        raise CliError("--find 不能为空")
    use_regex = bool(getattr(args, "regex", False))
    pattern = re.compile(find_str) if use_regex else None

    snap = client.get("/api/cues")
    cues = list(snap.get("cues") or [])
    matched_cues = 0
    updated_cues = []
    for cue in cues:
        text = str(cue.get("text") or "")
        new_text = pattern.sub(replace_str, text) if pattern is not None else text.replace(find_str, replace_str)
        if new_text != text:
            matched_cues += 1
        updated_cues.append({**cue, "text": new_text})

    apply_now = bool(getattr(args, "apply", False))
    if not apply_now:
        payload = {"dry_run": True, "matched_cues": matched_cues, "total_cues": len(cues), "applied": False}
        if args.json:
            _json_out(payload)
        else:
            print(f"[预览] 将修改 {matched_cues}/{len(cues)} 条字幕（加 --apply 提交）")
        return payload

    label = str(getattr(args, "label", "") or f"全部替换：{find_str}")
    auto_checkpoint(client, label)
    res = client.post("/api/cues/replace-all", {"cues": updated_cues, "label": label})
    payload = {"dry_run": False, "matched_cues": matched_cues, "applied": True, "count": res.get("count", len(updated_cues))}
    if args.json:
        _json_out(payload)
    else:
        print(f"已替换 {matched_cues} 条字幕")
    return payload


def cmd_draft(client: Client, args) -> dict:
    action = str(getattr(args, "draft_action", "") or "").strip()
    if action == "status":
        payload = client.get("/api/cues/draft")
    elif action == "save":
        payload = client.post("/api/cues/draft", {})
    elif action == "restore":
        auto_checkpoint(client, "恢复字幕草稿前")
        payload = client.post("/api/cues/draft/restore", {})
    else:
        raise CliError(f"未知的 draft 子命令：{action}")
    if args.json:
        _json_out(payload)
    else:
        print(f"草稿 {action} 完成")
    return payload


def cmd_translate(client: Client, args) -> dict:
    action = str(getattr(args, "translate_action", "") or "").strip()
    sensitive = client.is_sensitive()

    if action == "pin":
        pid = str(
            getattr(args, "target", "")
            or getattr(args, "project", "")
            or getattr(client, "project_id", "")
            or ""
        ).strip()
        if not pid:
            raise CliError("请提供要锁定的 project_id，或先在 KikuSub 打开工程")
        pin_file = write_pinned_project(pid)
        res = {"pinned": True, "project_id": pid, "pin_file": str(pin_file)}
        if args.json:
            _json_out(res)
            return res
        print(f"已锁定工程 {pid} -> {pin_file}")
        return res

    if action == "unpin":
        removed, pin_file = clear_pinned_project()
        res = {
            "unpinned": True,
            "removed": removed,
            "pin_file": str(pin_file) if pin_file else "",
        }
        if args.json:
            _json_out(res)
            return res
        print(f"已解除工程锁定（{pin_file or '未设置 Pin 文件'}）")
        return res

    if action == "list":
        data = client.get("/api/translations")
        raw_items = [it for it in (data.get("items") or []) if isinstance(it, dict)]
        lang_filter = str(getattr(args, "lang", "") or "").strip()
        if lang_filter:
            raw_items = [it for it in raw_items if str(it.get("lang") or "") == lang_filter]
        include_initial = bool(getattr(args, "include_initial", False))
        spec = str(getattr(args, "indices", "") or "").strip()
        from_i = getattr(args, "start", None)
        to_i = getattr(args, "end", None)
        explicit_indices = _parse_indices_spec(spec) if spec else None

        if sensitive:
            safe_items = [
                {
                    "lang": it.get("lang"),
                    "count": len(it.get("texts") or []),
                    "stale_count": it.get("stale_count", 0),
                    "redacted": True,
                }
                for it in raw_items
            ]
            payload = {
                "items": safe_items,
                "count": len(safe_items),
                "cue_count": data.get("cue_count", 0),
                "mode": "sensitive",
                "redacted": True,
            }
        else:
            out_items = []
            for it in raw_items:
                item = dict(it)
                if not include_initial:
                    item.pop("ai_initial", None)
                    item.pop("ai_initial_base", None)
                texts = list(item.get("texts") or [])
                base = list(item.get("base") or [])
                if explicit_indices is not None or from_i is not None or to_i is not None:
                    n = len(texts)
                    if explicit_indices is not None:
                        picked = [i for i in explicit_indices if 1 <= i <= n]
                    else:
                        s_i = max(1, int(from_i or 1))
                        e_i = min(n, int(to_i or n))
                        picked = list(range(s_i, e_i + 1)) if s_i <= e_i else []
                    item["indices"] = picked
                    item["texts"] = [texts[i - 1] for i in picked]
                    item["base"] = [base[i - 1] if i - 1 < len(base) else "" for i in picked]
                    if include_initial:
                        ai_init = list(item.get("ai_initial") or [])
                        ai_base = list(item.get("ai_initial_base") or [])
                        item["ai_initial"] = [ai_init[i - 1] if i - 1 < len(ai_init) else "" for i in picked]
                        item["ai_initial_base"] = [ai_base[i - 1] if i - 1 < len(ai_base) else "" for i in picked]
                out_items.append(item)
            payload = {**data, "items": out_items, "count": len(out_items)}

        if args.json:
            _json_out(payload)
        else:
            langs = [str(it.get("lang") or "") for it in raw_items]
            print(f"译文轨：{langs}")
        return payload

    if action == "edit":
        if sensitive:
            raise CliError("敏感隔离模式下禁止通过命令行明文传入译文")
        idx_1 = _require_1based_index(int(args.index), "字幕条号")
        lang = urllib.parse.quote(str(args.lang), safe="")
        payload = client.patch(f"/api/translations/{lang}/{idx_1 - 1}?compact=1", {"text": str(args.text)})
        if args.json:
            _json_out(payload)
        else:
            print(f"已修改第 {idx_1} 句译文（{args.lang}）")
        return payload

    if action == "import":
        path = str(Path(args.file).expanduser().resolve())
        data = client.post("/api/translations/import", {"lang": str(args.lang), "path": path})
        payload = {"ok": True, "lang": args.lang, "count": data.get("count"), "mode": "sensitive", "redacted": True} if sensitive else data
        if args.json:
            _json_out(payload)
        else:
            print(f"已导入译文轨 {args.lang}：{path}")
        return payload

    if action == "replace":
        lang_raw = str(args.lang)
        lang_q = urllib.parse.quote(lang_raw, safe="")
        file_arg = str(getattr(args, "file", "") or "").strip()
        if file_arg:
            raw = json.loads(Path(file_arg).expanduser().read_text("utf-8-sig"))
            texts = raw.get("texts") if isinstance(raw, dict) else raw
            if not isinstance(texts, list):
                raise CliError('译文 JSON 需为字符串数组或包含 "texts" 数组的对象')
            data = client.post(f"/api/translations/{lang_q}/replace", {"texts": [str(t) for t in texts]})
            payload = {"ok": True, "lang": lang_raw, "count": len(texts), "mode": "sensitive", "redacted": True} if sensitive else data
            if args.json:
                _json_out(payload)
            else:
                print(f"已整轨替换译文 {lang_raw}（{len(texts)} 条）")
            return payload

        if sensitive:
            raise CliError("敏感隔离模式下禁止通过命令行明文查找替换，请改用 --file <json>")
        find_str = str(getattr(args, "find", "") or "")
        replace_str = str(getattr(args, "replace", "") or "")
        if not find_str:
            raise CliError("请提供 --file 或 --find / --replace")
        pattern = re.compile(find_str) if getattr(args, "regex", False) else None
        all_tr = client.get("/api/translations")
        track = next(
            (it for it in (all_tr.get("items") or []) if isinstance(it, dict) and it.get("lang") == lang_raw),
            {},
        )
        texts = list(track.get("texts") or [])
        matched = 0
        updated = []
        for t in texts:
            s = str(t or "")
            ns = pattern.sub(replace_str, s) if pattern is not None else s.replace(find_str, replace_str)
            if ns != s:
                matched += 1
            updated.append(ns)
        if not getattr(args, "apply", False):
            payload = {"dry_run": True, "lang": lang_raw, "matched": matched, "total": len(texts), "applied": False}
            if args.json:
                _json_out(payload)
            else:
                print(f"[预览] 将替换 {matched}/{len(texts)} 条译文（加 --apply 提交）")
            return payload
        res = client.post(f"/api/translations/{lang_q}/replace", {"texts": updated})
        payload = {"dry_run": False, "lang": lang_raw, "matched": matched, "applied": True, "result": res}
        if args.json:
            _json_out(payload)
        else:
            print(f"已替换 {matched} 条译文（{lang_raw}）")
        return payload

    if action == "undo":
        payload = client.post("/api/translations/undo", {"lang": str(args.lang)})
        if args.json:
            _json_out(payload)
        else:
            print(f"已撤回译文轨 {args.lang} 修改")
        return payload

    if action == "delete":
        lang_q = urllib.parse.quote(str(args.lang), safe="")
        payload = client.delete(f"/api/translations/{lang_q}")
        if args.json:
            _json_out(payload)
        else:
            print(f"已删除译文轨 {args.lang}")
        return payload

    raise CliError(f"未知的 translate 子命令：{action}")


def cmd_alt(client: Client, args) -> dict:
    action = str(getattr(args, "alt_action", "") or "").strip()
    sensitive = client.is_sensitive()
    if action == "status":
        data = client.get("/api/alt-review")
        payload = {"has": bool(data.get("has")), "count": len(data.get("cues") or []), "engine": data.get("engine"), "mode": "sensitive", "redacted": True} if sensitive else data
        if args.json:
            _json_out(payload)
        else:
            print(f"B 轨状态：{'有' if data.get('has') else '无'}（{len(data.get('cues') or [])} 条）")
        return payload
    if action == "import":
        path = str(Path(args.path).expanduser().resolve())
        data = client.post("/api/alt-review/import", {"path": path})
        payload = {"ok": True, "count": data.get("count"), "mode": "sensitive", "redacted": True} if sensitive else data
        if args.json:
            _json_out(payload)
        else:
            print(f"已导入 B 轨：{path}")
        return payload
    if action == "promote":
        body: dict = {
            "mode": str(getattr(args, "mode", "auto") or "auto"),
            "clear_alt": not bool(getattr(args, "keep_alt", False)),
            "confirm_trim": bool(getattr(args, "confirm_trim", False)),
        }
        if getattr(args, "start", None) is not None:
            body["start"] = float(args.start)
        if getattr(args, "end", None) is not None:
            body["end"] = float(args.end)
        auto_checkpoint(client, "B 轨转正为主轨前")
        data = client.post("/api/alt-review/replace-primary", body)
        payload = {"ok": True, "count": data.get("count"), "mode": "sensitive", "redacted": True} if sensitive else data
        if args.json:
            _json_out(payload)
        else:
            print("已将 B 轨转正为主轨")
        return payload
    if action == "clear":
        payload = client.delete("/api/alt-review")
        if args.json:
            _json_out(payload)
        else:
            print("已清空 B 轨")
        return payload
    raise CliError(f"未知的 alt 子命令：{action}")


def _format_bookmark_cli(bm: object, *, sensitive: bool) -> dict:
    if not isinstance(bm, dict) or not bm:
        return {}
    out = dict(bm)
    cue_idx = out.get("cue_index")
    if isinstance(cue_idx, int) and not isinstance(cue_idx, bool) and cue_idx >= 0:
        out["i"] = cue_idx + 1
    if sensitive and "text" in out:
        out.pop("text", None)
        out["char_count"] = _redact_text_meta(bm.get("text"))
    return out


def cmd_bookmark(client: Client, args) -> dict:
    action = str(getattr(args, "bookmark_action", "") or "").strip()
    sensitive = client.is_sensitive()
    if action == "get":
        data = client.get("/api/bookmark")
        bm = _format_bookmark_cli(data.get("bookmark"), sensitive=sensitive)
        payload = {"bookmark": bm, **({"mode": "sensitive", "redacted": True} if sensitive else {})}
    elif action == "set":
        body: dict = {"label": str(getattr(args, "label", "") or "")}
        if getattr(args, "time", None) is not None:
            body["time"] = float(args.time)
        if getattr(args, "cue_index", None) is not None:
            body["cue_index"] = _require_1based_index(int(args.cue_index), "字幕条号") - 1
        data = client.post("/api/bookmark", body)
        bm = _format_bookmark_cli(data.get("bookmark"), sensitive=sensitive)
        payload = {"ok": True, "bookmark": bm, **({"mode": "sensitive", "redacted": True} if sensitive else {})}
    elif action == "clear":
        payload = client.delete("/api/bookmark")
    else:
        raise CliError(f"未知的 bookmark 子命令：{action}")
    if args.json:
        _json_out(payload)
    else:
        print(f"书签 {action} 完成")
    return payload



