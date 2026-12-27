"""`kikusub style` — 翻译风格记忆库 CLI（纯 stdlib，严格遵守敏感模式隔离）。"""

from __future__ import annotations

import argparse
import json
import os
import re
import urllib.parse
from pathlib import Path

try:
    from tools.kikusub.cli_common import CliError, Client, _json_out, _parse_indices_spec
except ImportError:  # pragma: no cover
    from cli_common import CliError, Client, _json_out, _parse_indices_spec  # type: ignore[no-redef]


def _redact_stats(stats: dict) -> dict:
    """脱敏聚合统计：剥离 recent_pass_rates[].media_name。"""
    out = dict(stats or {})
    out["recent_pass_rates"] = [
        {"pass_rate": r.get("pass_rate"), "recorded_at": r.get("recorded_at")}
        for r in (out.get("recent_pass_rates") or [])
        if isinstance(r, dict)
    ]
    return out


def _redact_profile_meta(p: dict) -> dict:
    return {
        "id": p.get("id"),
        "name": p.get("name"),
        "max_inject": p.get("max_inject"),
        "max_pinned": p.get("max_pinned"),
        "forbid_mid_ellipsis": bool(p.get("forbid_mid_ellipsis", False)),
        "inherit_default": bool(p.get("inherit_default", False)),
        "banned_zh_count": len(p.get("banned_zh") or []),
    }


def _redact_style_store(data: dict) -> dict:
    profiles = [
        _redact_profile_meta(p)
        for p in (data.get("profiles") or [])
        if isinstance(p, dict)
    ]
    return {
        "ok": bool(data.get("ok", True)),
        "active_profile": data.get("active_profile"),
        "profiles": profiles,
        "stats": _redact_stats(data.get("stats") or {}),
        "example_count": len(data.get("examples") or []),
        "term_pref_count": len(data.get("term_prefs") or []),
        "project_bound_profile": data.get("project_bound_profile", ""),
        "project_bound_collection_name": data.get("project_bound_collection_name", ""),
        "history": data.get("history") or {},
        "mode": "sensitive",
        "redacted": True,
    }


def _redact_audit_payload(data: dict) -> dict:
    """敏感模式兜底脱敏：剔除任何可能泄露的明文键。"""
    effective = data.get("effective_view")
    redacted_effective = None
    if isinstance(effective, dict):
        counts = dict(effective.get("counts") or {})
        redacted_effective = {
            "profile": effective.get("profile", ""),
            "inherit_default": bool(effective.get("inherit_default", False)),
            "effective_forbid_mid_ellipsis": bool(
                effective.get("effective_forbid_mid_ellipsis", False)
            ),
            "counts": counts,
            "effective_term_pref_count": int(
                effective.get("effective_term_pref_count")
                if "effective_term_pref_count" in effective
                else len(effective.get("effective_term_prefs") or [])
            ),
            "effective_banned_zh_count": int(
                effective.get("effective_banned_zh_count")
                if "effective_banned_zh_count" in effective
                else len(effective.get("effective_banned_zh") or [])
            ),
        }
    return {
        "ok": bool(data.get("ok", True)),
        "profile": data.get("profile", "all"),
        "summary": dict(data.get("summary") or {}),
        "integrity": dict(data.get("integrity") or {}),
        "orphan_examples": dict(data.get("orphan_examples") or {}),
        "low_info_examples": dict(data.get("low_info_examples") or {}),
        "pinned_quota": dict(data.get("pinned_quota") or {}),
        "dangling_profile_term_prefs": list(
            data.get("dangling_profile_term_prefs") or []
        ),
        "duplicate_clusters": [
            {
                "profile": c.get("profile", ""),
                "keep_id": c.get("keep_id", ""),
                "remove_ids": list(c.get("remove_ids") or []),
                "similarity": c.get("similarity", 0.0),
            }
            for c in (data.get("duplicate_clusters") or [])
            if isinstance(c, dict)
        ],
        "banned_pref_conflicts": [
            {"profile": c.get("profile", ""), "pref_id": c.get("pref_id", "")}
            for c in (data.get("banned_pref_conflicts") or [])
            if isinstance(c, dict)
        ],
        "duplicate_term_pref_groups": [
            {
                "profile": g.get("profile", ""),
                "effective_pref_id": g.get("effective_pref_id", ""),
                "shadowed_ids": list(g.get("shadowed_ids") or []),
            }
            for g in (data.get("duplicate_term_pref_groups") or [])
            if isinstance(g, dict)
        ],
        "cross_profile_term_overrides": [
            {
                "profile": o.get("profile", ""),
                "pref_id": o.get("pref_id", ""),
                "default_pref_id": o.get("default_pref_id", ""),
                "inherit_default": bool(o.get("inherit_default", False)),
            }
            for o in (data.get("cross_profile_term_overrides") or [])
            if isinstance(o, dict)
        ],
        "effective_view": redacted_effective,
        "sensitive": True,
        "redacted": True,
        "mode": "sensitive",
    }


def _fold_name(value: str) -> str:
    return " ".join(str(value or "").split()).casefold()


def _resolve_profile_id(data: dict, value: str) -> str:
    target = str(value or "").strip()
    if target == "active":
        return str(data.get("active_profile") or "default")
    profiles = [p for p in (data.get("profiles") or []) if isinstance(p, dict)]
    for p in profiles:
        if str(p.get("id") or "") == target:
            return str(p.get("id") or "")
    folded_target = _fold_name(target)
    for p in profiles:
        folded_name = _fold_name(str(p.get("name") or ""))
        if folded_name and folded_name == folded_target:
            return str(p.get("id") or "")
    raise CliError(f"未找到风格分组：{target}")


def _split_words(raw: str) -> list[str]:
    return [w.strip() for w in re.split(r"[\r\n,，、]+", str(raw or "")) if w.strip()]


def _parse_banned_zh_file(path_str: str) -> tuple[str, dict[str, list[str]]]:
    """解析 `--banned-zh-file`：返回 `("replace", {"replace": [...]})` 或 `("delta", {"add": [...], "remove": [...]})`。"""
    src = Path(path_str).expanduser()
    if not src.exists():
        raise CliError(f"禁词文件不存在：{src}")
    text = src.read_text(encoding="utf-8-sig").strip()
    if not text:
        raise CliError("禁词文件内容为空")
    try:
        parsed = json.loads(text)
    except ValueError:
        words = _split_words(text)
        if not words:
            raise CliError("禁词文件内容为空")
        return "replace", {"replace": words}

    if isinstance(parsed, list):
        if not all(isinstance(x, str) for x in parsed):
            raise CliError("禁词 JSON 数组元素必须全为字符串")
        cleaned = [x.strip() for x in parsed if x.strip()]
        if not cleaned:
            raise CliError("禁词 JSON 数组不能为空")
        return "replace", {"replace": cleaned}

    if isinstance(parsed, dict):
        allowed = {"replace", "add", "remove"}
        unknown = sorted(set(parsed.keys()) - allowed)
        if unknown:
            raise CliError(f"禁词 JSON 对象包含不支持的键：{', '.join(unknown)}")
        if "replace" in parsed and ("add" in parsed or "remove" in parsed):
            raise CliError("禁词 JSON 对象中 replace 不能与 add/remove 同时使用")
        ops: dict[str, list[str]] = {}
        for k in ("replace", "add", "remove"):
            if k in parsed:
                val = parsed[k]
                if not isinstance(val, list) or not all(isinstance(x, str) for x in val):
                    raise CliError(f"禁词 JSON 键 {k} 必须是字符串数组")
                ops[k] = [x.strip() for x in val if x.strip()]
        if not ops:
            raise CliError("禁词 JSON 对象至少需要包含 replace / add / remove 之一")
        if "replace" in ops:
            return "replace", {"replace": ops["replace"]}
        if not ops.get("add") and not ops.get("remove"):
            raise CliError("禁词增量操作 add / remove 不能同时为空")
        return "delta", {"add": ops.get("add", []), "remove": ops.get("remove", [])}

    raise CliError("禁词文件必须是 JSON 数组、JSON 对象（replace/add/remove）或纯文本词表")


def _apply_banned_delta(base: list[str], add: list[str], remove: list[str]) -> list[str]:
    rm_set = {w.strip() for w in remove if w.strip()}
    out: list[str] = []
    seen: set[str] = set()
    for w in base:
        word = str(w or "").strip()
        if not word or word in rm_set or word in seen:
            continue
        seen.add(word)
        out.append(word)
    for w in add:
        word = str(w or "").strip()
        if not word or word in seen:
            continue
        seen.add(word)
        out.append(word)
    return out


def _chmod_private(path: Path) -> None:
    try:
        os.chmod(path, 0o600)
    except OSError:
        pass


def cmd_style(client: Client, args) -> dict:
    action = str(getattr(args, "style_action", "") or "").strip()
    sensitive = client.is_sensitive()

    if action == "status":
        data = client.get("/api/style-memory")
        profile_filter = str(getattr(args, "profile", "") or "").strip()
        no_examples = bool(getattr(args, "no_examples", False))
        resolved_flag = bool(getattr(args, "resolved", False))
        resolved_id = _resolve_profile_id(data, profile_filter) if profile_filter else ""
        audit_data: dict = {}
        effective_view = None
        if resolved_flag:
            target_pid = resolved_id or _resolve_profile_id(data, "active")
            qs = urllib.parse.urlencode({"profile": target_pid})
            audit_data = client.get(f"/api/style-memory/audit?{qs}")
            effective_view = audit_data.get("effective_view")
        is_sensitive = sensitive or bool(data.get("sensitive")) or bool(audit_data.get("sensitive"))
        if is_sensitive:
            payload = _redact_style_store(data)
            if resolved_id:
                payload["filtered_profile"] = resolved_id
                payload["example_count"] = sum(
                    1 for e in (data.get("examples") or []) if e.get("profile") == resolved_id
                )
                payload["term_pref_count"] = sum(
                    1 for t in (data.get("term_prefs") or []) if t.get("profile") == resolved_id
                )
            if resolved_flag and isinstance(effective_view, dict):
                payload["resolved_view"] = {
                    "profile": effective_view.get("profile", ""),
                    "inherit_default": bool(effective_view.get("inherit_default", False)),
                    "effective_forbid_mid_ellipsis": bool(
                        effective_view.get("effective_forbid_mid_ellipsis", False)
                    ),
                    "counts": dict(effective_view.get("counts") or {}),
                }
        else:
            payload = dict(data)
            if resolved_id:
                payload["filtered_profile"] = resolved_id
                payload["examples"] = [
                    e for e in (data.get("examples") or []) if e.get("profile") == resolved_id
                ]
                payload["term_prefs"] = [
                    t for t in (data.get("term_prefs") or []) if t.get("profile") == resolved_id
                ]
            if no_examples:
                examples_list = payload.pop("examples", None) or []
                payload["example_count"] = len(examples_list)
                payload["examples_omitted"] = True
            if resolved_flag and effective_view is not None:
                payload["resolved_view"] = effective_view
        if args.json:
            _json_out(payload)
            return payload
        stats = payload.get("stats") or {}
        print(
            f"风格记忆库  激活分组 {payload.get('active_profile') or '—'}  ·  "
            f"样本 {payload.get('example_count', len(payload.get('examples') or [])) if (resolved_id or no_examples) else stats.get('examples', stats.get('total', payload.get('example_count', len(payload.get('examples') or []))))} 条"
            + ("  ·  [敏感脱敏]" if payload.get("redacted") else "")
        )
        return payload

    if action == "search":
        query = str(getattr(args, "query", "") or "").strip()
        if not query:
            raise CliError("style search 需要提供非空查询关键词")
        data = client.get("/api/style-memory")
        profile_filter = str(getattr(args, "profile", "") or "").strip()
        resolved_id = _resolve_profile_id(data, profile_filter) if profile_filter else ""
        limit = max(1, int(getattr(args, "limit", 20) or 20))
        needle = query.casefold()

        profiles = [p for p in (data.get("profiles") or []) if isinstance(p, dict)]
        if resolved_id:
            profiles = [p for p in profiles if str(p.get("id") or "") == resolved_id]
        banned_hits = []
        for p in profiles:
            pid = str(p.get("id") or "")
            pname = str(p.get("name") or pid)
            for word in (p.get("banned_zh") or []):
                w = str(word or "").strip()
                if w and needle in w.casefold():
                    banned_hits.append({"profile": pid, "profile_name": pname, "term": w})

        term_prefs_src = [t for t in (data.get("term_prefs") or []) if isinstance(t, dict)]
        if resolved_id:
            term_prefs_src = [t for t in term_prefs_src if str(t.get("profile") or "") == resolved_id]
        matched_terms = []
        for t in term_prefs_src:
            haystack = [
                str(t.get("jp") or ""),
                str(t.get("prefer") or ""),
                *[str(a or "") for a in (t.get("avoid") or [])],
            ]
            if any(needle in h.casefold() for h in haystack if h):
                matched_terms.append(t)

        examples_src = [e for e in (data.get("examples") or []) if isinstance(e, dict)]
        if resolved_id:
            examples_src = [e for e in examples_src if str(e.get("profile") or "") == resolved_id]
        matched_examples = []
        for e in examples_src:
            haystack = [
                str(e.get("jp") or ""),
                str(e.get("bad_zh") or ""),
                str(e.get("good_zh") or ""),
                str(e.get("reason") or ""),
                *[str(tm or "") for tm in (e.get("terms") or [])],
            ]
            if any(needle in h.casefold() for h in haystack if h):
                matched_examples.append(e)

        if sensitive or data.get("sensitive"):
            payload = {
                "query_len": len(query),
                "active_profile": data.get("active_profile"),
                "counts": {
                    "banned_zh": len(banned_hits),
                    "term_prefs": len(matched_terms),
                    "examples": len(matched_examples),
                    "total": len(banned_hits) + len(matched_terms) + len(matched_examples),
                },
                "mode": "sensitive",
                "redacted": True,
            }
            if resolved_id:
                payload["filtered_profile"] = resolved_id
        else:
            shown_examples = matched_examples[:limit]
            payload = {
                "query": query,
                "active_profile": data.get("active_profile"),
                "banned_zh_hits": banned_hits,
                "term_prefs": matched_terms,
                "examples": shown_examples,
                "counts": {
                    "banned_zh": len(banned_hits),
                    "term_prefs": len(matched_terms),
                    "examples": len(matched_examples),
                    "examples_shown": len(shown_examples),
                    "total": len(banned_hits) + len(matched_terms) + len(matched_examples),
                },
            }
            if resolved_id:
                payload["filtered_profile"] = resolved_id
        if args.json:
            _json_out(payload)
            return payload
        c = payload["counts"]
        print(
            f"风格库搜索命中 {c['total']} 条（禁词 {c['banned_zh']} · 词偏好 {c['term_prefs']} · 样本 {c['examples']}）"
            + (" · [敏感脱敏]" if payload.get("redacted") else "")
        )
        return payload

    if action == "profiles":
        sub_act = str(getattr(args, "profiles_action", "") or "").strip()
        if sub_act in ("create", "update"):
            prof_id = str(getattr(args, "id", "") or "").strip()
            prof_name = str(getattr(args, "name", "") or "").strip()
            if sub_act == "update" and not prof_id and not prof_name:
                raise CliError("style profiles update 至少需要传入 --id 或 --name")
            body: dict = {"activate": bool(getattr(args, "activate", False))}
            if prof_id:
                body["id"] = prof_id
            if prof_name:
                body["name"] = prof_name
            desc = getattr(args, "description", None)
            if desc is not None:
                body["description"] = str(desc)
            max_inj = getattr(args, "max_inject", None)
            if max_inj is not None:
                body["max_inject"] = int(max_inj)
            max_pin = getattr(args, "max_pinned", None)
            if max_pin is not None:
                val = int(max_pin)
                if not (0 <= val <= 10):
                    raise CliError("--max-pinned 必须在 0 到 10 之间")
                body["max_pinned"] = val

            banned_arg = getattr(args, "banned_zh", None)
            banned_file = str(getattr(args, "banned_zh_file", "") or "").strip()
            add_banned = getattr(args, "add_banned_zh", None)
            remove_banned = getattr(args, "remove_banned_zh", None)
            if sensitive and (
                (add_banned is not None and str(add_banned).strip())
                or (remove_banned is not None and str(remove_banned).strip())
            ):
                raise CliError(
                    "敏感隔离模式下禁止明文传入 --add-banned-zh/--remove-banned-zh，请使用 --banned-zh-file"
                )
            if banned_arg is not None:
                if sensitive and str(banned_arg).strip():
                    raise CliError("敏感隔离模式下禁止明文传入 --banned-zh")
                body["banned_zh"] = [
                    w.strip() for w in str(banned_arg).replace("，", ",").split(",") if w.strip()
                ]
            elif banned_file or add_banned is not None or remove_banned is not None:
                if banned_file:
                    op_kind, op_data = _parse_banned_zh_file(banned_file)
                else:
                    op_kind = "delta"
                    op_data = {
                        "add": _split_words(add_banned or ""),
                        "remove": _split_words(remove_banned or ""),
                    }
                    if not op_data["add"] and not op_data["remove"]:
                        raise CliError("--add-banned-zh / --remove-banned-zh 不能为空")
                if op_kind == "replace":
                    body["banned_zh"] = op_data["replace"]
                else:
                    store_now = client.get("/api/style-memory")
                    profiles_now = [
                        p for p in (store_now.get("profiles") or []) if isinstance(p, dict)
                    ]
                    existing = None
                    if sub_act == "update":
                        if prof_id:
                            existing = next(
                                (p for p in profiles_now if str(p.get("id") or "") == prof_id),
                                None,
                            )
                        if existing is None and prof_name:
                            folded = _fold_name(prof_name)
                            existing = next(
                                (p for p in profiles_now if _fold_name(str(p.get("name") or "")) == folded),
                                None,
                            )
                        if existing is None:
                            raise CliError(f"未找到风格分组：{prof_id or prof_name}")
                    else:
                        if prof_name:
                            folded = _fold_name(prof_name)
                            existing = next(
                                (p for p in profiles_now if _fold_name(str(p.get("name") or "")) == folded),
                                None,
                            )
                    if existing is not None:
                        body["id"] = str(existing.get("id") or "")
                        base_words = list(existing.get("banned_zh") or [])
                    else:
                        base_words = []
                    body["banned_zh"] = _apply_banned_delta(
                        base_words, op_data["add"], op_data["remove"]
                    )

            if getattr(args, "forbid_mid_ellipsis", False):
                body["forbid_mid_ellipsis"] = True
            elif getattr(args, "allow_mid_ellipsis", False):
                body["forbid_mid_ellipsis"] = False
            if getattr(args, "inherit_default", False):
                body["inherit_default"] = True
            elif getattr(args, "no_inherit_default", False):
                body["inherit_default"] = False
            payload = client.post("/api/style-memory/profiles", body)
            if sensitive:
                prof_obj = payload.get("profile") or {}
                out = {
                    "ok": bool(payload.get("ok", True)),
                    "profile": _redact_profile_meta(prof_obj) if isinstance(prof_obj, dict) else {},
                    "profiles": [
                        _redact_profile_meta(p)
                        for p in (payload.get("profiles") or [])
                        if isinstance(p, dict)
                    ],
                    "active_profile": payload.get("active_profile"),
                    "stats": _redact_stats(payload.get("stats") or {}),
                    "history": payload.get("history") or {},
                    "mode": "sensitive",
                    "redacted": True,
                }
            else:
                out = payload
        elif sub_act == "delete":
            payload = client.delete(f"/api/style-memory/profiles/{args.profile_id}")
            if sensitive:
                out = {
                    "ok": bool(payload.get("ok", True)),
                    "deleted": args.profile_id,
                    "active_profile": payload.get("active_profile"),
                    "profiles": [
                        _redact_profile_meta(p)
                        for p in (payload.get("profiles") or [])
                        if isinstance(p, dict)
                    ],
                    "stats": _redact_stats(payload.get("stats") or {}),
                    "history": payload.get("history") or {},
                    "mode": "sensitive",
                    "redacted": True,
                }
            else:
                out = payload
        elif sub_act == "activate":
            target = "" if args.profile_id == "off" else str(args.profile_id)
            payload = client.put("/api/style-memory/active-profile", {"profile": target})
            if sensitive:
                out = {
                    "ok": bool(payload.get("ok", True)),
                    "active_profile": payload.get("active_profile"),
                    "mode": "sensitive",
                    "redacted": True,
                }
            else:
                out = payload
        else:
            raise CliError(f"未知的 style profiles 子命令：{sub_act}")
        if args.json:
            _json_out(out)
        else:
            print(f"风格分组操作完成  激活={out.get('active_profile') or '关闭'}")
        return out

    if action == "add":
        src_path = Path(args.file).expanduser()
        if not src_path.exists():
            raise CliError(f"样本 JSON 文件不存在：{src_path}")
        try:
            raw = json.loads(src_path.read_text("utf-8-sig"))
        except ValueError as exc:
            raise CliError(f"不是合法的 JSON：{src_path}（{exc}）") from exc
        prof = str(getattr(args, "profile", "") or "").strip()
        batch_rows = None
        if isinstance(raw, list):
            batch_rows = raw
        elif isinstance(raw, dict):
            if isinstance(raw.get("rows"), list):
                batch_rows = raw["rows"]
            elif isinstance(raw.get("examples"), list):
                batch_rows = raw["examples"]
        if batch_rows is not None:
            body = {"rows": batch_rows}
            if prof:
                body["profile"] = prof
            payload = client.post("/api/style-memory/import", body, timeout=60)
            if sensitive:
                out = {
                    "ok": bool(payload.get("ok", True)),
                    "imported": int(payload.get("imported", 0) or 0),
                    "skipped": int(payload.get("skipped", 0) or 0),
                    "count": int(payload.get("count", 0) or 0),
                    "stats": _redact_stats(payload.get("stats") or {}),
                    "history": payload.get("history") or {},
                    "mode": "sensitive",
                    "redacted": True,
                }
            else:
                out = payload
        else:
            card = raw.get("card") if isinstance(raw, dict) and isinstance(raw.get("card"), dict) else raw
            if not isinstance(card, dict):
                raise CliError("样本 JSON 必须是对象或数组")
            if prof and not card.get("profile"):
                card = {**card, "profile": prof}
            payload = client.post("/api/style-memory/examples", {"card": card})
            out = {"ok": True, "redacted": True, "mode": "sensitive"} if sensitive else payload
        if args.json:
            _json_out(out)
        else:
            print("已添加风格样本" + (" · [敏感脱敏]" if sensitive else ""))
        return out

    if action == "update":
        example_id = str(getattr(args, "example_id", "") or "").strip()
        file_arg = str(getattr(args, "file", "") or "").strip()
        dry_run = bool(getattr(args, "dry_run", False))
        label_arg = str(getattr(args, "label", "") or "")
        single_flags = {
            "jp": getattr(args, "jp", None),
            "bad_zh": getattr(args, "bad_zh", None),
            "good_zh": getattr(args, "good_zh", None),
            "reason": getattr(args, "reason", None),
            "terms": getattr(args, "terms", None),
            "profile": getattr(args, "profile", None),
        }
        has_single_flag = any(v is not None for v in single_flags.values()) or bool(
            getattr(args, "pinned", False)
        ) or bool(getattr(args, "unpin", False))

        if not example_id:
            if not file_arg:
                raise CliError("请传入样本 ID，或使用 --file 传入批量更新数组")
            if has_single_flag:
                raise CliError("批量 --file 模式不支持单条字段参数")
            src_path = Path(file_arg).expanduser()
            if not src_path.exists():
                raise CliError(f"批量更新 JSON 文件不存在：{src_path}")
            try:
                raw = json.loads(src_path.read_text("utf-8-sig"))
            except ValueError as exc:
                raise CliError(f"不是合法的 JSON：{src_path}（{exc}）") from exc
            if isinstance(raw, list):
                items = raw
            elif isinstance(raw, dict) and isinstance(raw.get("items"), list):
                items = raw["items"]
            elif isinstance(raw, dict) and isinstance(raw.get("examples"), list):
                items = raw["examples"]
            else:
                raise CliError('批量更新 JSON 需为数组或包含 "items"/"examples" 数组的对象')
            if not items:
                raise CliError("批量更新 JSON 数组不能为空")
            for idx, it in enumerate(items, start=1):
                if not isinstance(it, dict):
                    raise CliError(f"第 {idx} 项：必须是对象")
            data = client.post(
                "/api/style-memory/examples/batch-patch",
                {"items": items, "dry_run": dry_run, "label": label_arg},
                timeout=60,
            )
            if sensitive:
                out = {
                    "ok": bool(data.get("ok", True)),
                    "dry_run": bool(data.get("dry_run", dry_run)),
                    "updated": int(data.get("updated", 0) or 0),
                    "unchanged": int(data.get("unchanged", 0) or 0),
                    "ids": list(data.get("ids") or []),
                    "results": [
                        {
                            "id": r.get("id", ""),
                            "changed_fields": list(r.get("changed_fields") or []),
                            "updated": bool(r.get("updated")),
                        }
                        for r in (data.get("results") or [])
                        if isinstance(r, dict)
                    ],
                    "stats": _redact_stats(data.get("stats") or {}),
                    "history": data.get("history") or {},
                    "mode": "sensitive",
                    "redacted": True,
                }
            else:
                out = data
            if args.json:
                _json_out(out)
            else:
                if out.get("dry_run"):
                    print(
                        f"预检完成：将更新 {out.get('updated', 0)} 条，未变化 {out.get('unchanged', 0)} 条"
                        + (" · [敏感脱敏]" if sensitive else "")
                    )
                else:
                    print(
                        f"已批量更新 {out.get('updated', 0)} 条风格样本（未变化 {out.get('unchanged', 0)} 条）"
                        + (" · [敏感脱敏]" if sensitive else "")
                    )
            return out

        if dry_run or label_arg:
            raise CliError("单条更新不支持 --dry-run/--label；批量更新请省略样本 ID 并使用 --file")

        patch: dict = {}
        if file_arg:
            src_path = Path(file_arg).expanduser()
            if not src_path.exists():
                raise CliError(f"样本 JSON 文件不存在：{src_path}")
            try:
                raw = json.loads(src_path.read_text("utf-8-sig"))
            except ValueError as exc:
                raise CliError(f"不是合法的 JSON：{src_path}（{exc}）") from exc
            obj = raw.get("card") if isinstance(raw, dict) and isinstance(raw.get("card"), dict) else raw
            if not isinstance(obj, dict):
                raise CliError("样本 JSON 必须是对象")
            for k in ("profile", "jp", "bad_zh", "good_zh", "reason", "terms", "source", "pinned"):
                if k in obj:
                    patch[k] = obj[k]
        plaintext_flags = {
            "jp": single_flags["jp"],
            "bad_zh": single_flags["bad_zh"],
            "good_zh": single_flags["good_zh"],
            "reason": single_flags["reason"],
            "terms": single_flags["terms"],
        }
        if sensitive and any(v is not None for v in plaintext_flags.values()):
            raise CliError("敏感隔离模式下禁止通过命令行明文传入样本内容，请使用 --file")
        for field_name in ("jp", "bad_zh", "good_zh", "reason"):
            val = plaintext_flags[field_name]
            if val is not None:
                patch[field_name] = str(val)
        if plaintext_flags["terms"] is not None:
            patch["terms"] = [
                t.strip()
                for t in str(plaintext_flags["terms"]).replace("，", ",").split(",")
                if t.strip()
            ]
        if single_flags["profile"] is not None:
            patch["profile"] = str(single_flags["profile"])
        if getattr(args, "pinned", False):
            patch["pinned"] = True
        elif getattr(args, "unpin", False):
            patch["pinned"] = False
        if not patch:
            raise CliError("请至少传入一个要修改的字段或 --file")
        payload = client.patch(f"/api/style-memory/examples/{example_id}", patch)
        out = (
            {
                "ok": True,
                "redacted": True,
                "mode": "sensitive",
                "example_id": example_id,
                "stats": _redact_stats(payload.get("stats") or {}),
                "history": payload.get("history") or {},
            }
            if sensitive
            else payload
        )
        if args.json:
            _json_out(out)
        else:
            print(f"已更新风格样本 {example_id}" + (" · [敏感脱敏]" if sensitive else ""))
        return out

    if action == "delete":
        payload = client.delete(f"/api/style-memory/examples/{args.example_id}")
        if sensitive:
            out = {
                "ok": bool(payload.get("ok", True)),
                "deleted": args.example_id,
                "stats": _redact_stats(payload.get("stats") or {}),
                "history": payload.get("history") or {},
                "mode": "sensitive",
                "redacted": True,
            }
        else:
            out = payload
        if args.json:
            _json_out(out)
        else:
            print(f"已删除样本 {args.example_id}" + (" · [敏感脱敏]" if sensitive else ""))
        return out

    if action == "batch-delete":
        ids = [str(x).strip() for x in (getattr(args, "ids", None) or []) if str(x).strip()]
        if not ids:
            raise CliError("style batch-delete 需要至少一个样本 ID")
        data = client.post("/api/style-memory/batch-delete", {"ids": ids})
        deleted = int(data.get("deleted", 0) or 0)
        if sensitive:
            out = {
                "ok": bool(data.get("ok", True)),
                "deleted": deleted,
                "stats": _redact_stats(data.get("stats") or {}),
                "history": data.get("history") or {},
                "mode": "sensitive",
                "redacted": True,
            }
        else:
            out = data
        if args.json:
            _json_out(out)
        else:
            print(f"已批量删除 {deleted} 条风格样本" + (" · [敏感脱敏]" if sensitive else ""))
        return out

    if action == "pin":
        pinned = not bool(getattr(args, "unpin", False))
        payload = client.post(
            f"/api/style-memory/examples/{args.example_id}/pin",
            {"pinned": pinned},
        )
        if sensitive:
            out = {
                "ok": bool(payload.get("ok", True)),
                "pinned": pinned,
                "count": int(payload.get("count", 0) or 0),
                "stats": _redact_stats(payload.get("stats") or {}),
                "history": payload.get("history") or {},
                "mode": "sensitive",
                "redacted": True,
            }
        else:
            out = payload
        if args.json:
            _json_out(out)
        else:
            print(f"已{'取消' if not pinned else ''}置顶样本 {args.example_id}")
        return out

    if action == "term-pref":
        tp_act = str(getattr(args, "term_pref_action", "") or "").strip()
        if tp_act == "add":
            file_arg = str(getattr(args, "file", "") or "").strip()
            if file_arg:
                has_plain = (
                    bool(str(getattr(args, "jp", "") or "").strip())
                    or bool(str(getattr(args, "prefer", "") or "").strip())
                    or bool(getattr(args, "avoid", None))
                )
                if sensitive and has_plain:
                    raise CliError("敏感隔离模式下禁止通过命令行明文传入术语偏好，请仅使用 --file")
                src_path = Path(file_arg).expanduser()
                if not src_path.exists():
                    raise CliError(f"术语偏好 JSON 文件不存在：{src_path}")
                try:
                    raw = json.loads(src_path.read_text("utf-8-sig"))
                except ValueError as exc:
                    raise CliError(f"不是合法的 JSON：{src_path}（{exc}）") from exc
                if isinstance(raw, list):
                    rows = raw
                elif isinstance(raw, dict) and isinstance(raw.get("items"), list):
                    rows = raw["items"]
                elif isinstance(raw, dict) and isinstance(raw.get("term_prefs"), list):
                    rows = raw["term_prefs"]
                elif isinstance(raw, dict):
                    rows = [raw]
                else:
                    raise CliError("术语偏好 JSON 必须是对象或数组")
                if not rows:
                    raise CliError("术语偏好 JSON 中没有可导入的条目")
                payload = client.post(
                    "/api/style-memory/term-prefs/batch",
                    {
                        "items": rows,
                        "profile": str(getattr(args, "profile", "") or "").strip(),
                    },
                )
                if sensitive:
                    out = {
                        "ok": bool(payload.get("ok", True)),
                        "imported": payload.get("imported", 0),
                        "skipped": payload.get("skipped", 0),
                        "ids": [
                            str(it.get("id") or "")
                            for it in (payload.get("items") or [])
                            if it.get("id")
                        ],
                        "stats": _redact_stats(payload.get("stats") or {}),
                        "history": payload.get("history") or {},
                        "mode": "sensitive",
                        "redacted": True,
                    }
                else:
                    out = {
                        "ok": bool(payload.get("ok", True)),
                        "imported": payload.get("imported", 0),
                        "skipped": payload.get("skipped", 0),
                        "items": payload.get("items") or [],
                        "stats": payload.get("stats") or {},
                        "history": payload.get("history") or {},
                    }
            else:
                if sensitive:
                    raise CliError("敏感隔离模式下禁止通过命令行明文传入术语偏好")
                jp = str(getattr(args, "jp", "") or "").strip()
                prefer = str(getattr(args, "prefer", "") or "").strip()
                if not jp or not prefer:
                    raise CliError("新增术语偏好必须提供 --jp 与 --prefer（或使用 --file 批量导入）")
                body = {
                    "id": str(getattr(args, "id", "") or ""),
                    "profile": str(getattr(args, "profile", "") or "").strip() or "default",
                    "jp": jp,
                    "prefer": prefer,
                    "avoid": [a.strip() for a in (getattr(args, "avoid", None) or []) if a.strip()],
                }
                payload = client.post("/api/style-memory/term-prefs", body)
                if getattr(args, "full", False):
                    out = payload
                else:
                    out = {
                        "ok": bool(payload.get("ok", True)),
                        "item": payload.get("item"),
                        "stats": payload.get("stats"),
                        "history": payload.get("history"),
                    }
        elif tp_act == "delete":
            payload = client.delete(f"/api/style-memory/term-prefs/{args.pref_id}")
            if sensitive:
                out = {
                    "ok": bool(payload.get("ok", True)),
                    "stats": _redact_stats(payload.get("stats") or {}),
                    "history": payload.get("history") or {},
                    "mode": "sensitive",
                    "redacted": True,
                }
            else:
                out = payload
        else:
            raise CliError(f"未知的 style term-pref 子命令：{tp_act}")
        if args.json:
            _json_out(out)
        else:
            print("术语偏好已更新")
        return out

    if action == "audit":
        profile_arg = str(getattr(args, "profile", "") or "").strip()
        if profile_arg:
            store_data = client.get("/api/style-memory")
            pid = _resolve_profile_id(store_data, profile_arg)
            qs = urllib.parse.urlencode({"profile": pid})
            data = client.get(f"/api/style-memory/audit?{qs}", timeout=30)
        else:
            data = client.get("/api/style-memory/audit", timeout=30)
        is_sensitive = sensitive or bool(data.get("sensitive"))
        payload = _redact_audit_payload(data) if is_sensitive else dict(data)
        out_arg = str(getattr(args, "out", "") or "").strip()
        if out_arg:
            p = Path(out_arg).expanduser().resolve()
            p.parent.mkdir(parents=True, exist_ok=True)
            p.write_text(json.dumps(payload, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
            _chmod_private(p)
            payload["out_file"] = str(p)
        if args.json:
            _json_out(payload)
        else:
            s = payload.get("summary") or {}
            healthy = "是" if (payload.get("integrity") or {}).get("healthy") else "否"
            print(
                f"风格体检：样本 {s.get('scoped_examples', 0)}/{s.get('total_examples', 0)} · "
                f"孤岛 {s.get('orphan_examples', 0)} · 重复簇 {s.get('duplicate_cluster_count', 0)} · "
                f"禁词冲突 {s.get('banned_pref_conflict_count', 0)} · "
                f"置顶超限 {s.get('over_pinned_profile_count', 0)} · 健康 {healthy}"
                + (" · [敏感脱敏]" if is_sensitive else "")
            )
        return payload

    if action == "lint":
        file_arg = str(getattr(args, "file", "") or "").strip()
        from_arg = getattr(args, "from_index", None)
        to_arg = getattr(args, "to_index", None)
        lang_arg = str(getattr(args, "lang", "") or "").strip()
        if file_arg and (from_arg is not None or to_arg is not None or lang_arg):
            raise CliError("--file 与 --from/--to/--lang 互斥")

        raw_profile = str(getattr(args, "profile", "auto") or "auto").strip()
        if raw_profile in ("auto", "off", ""):
            pid = raw_profile or "auto"
        else:
            store_data = client.get("/api/style-memory")
            pid = _resolve_profile_id(store_data, raw_profile)

        max_cpl = getattr(args, "max_cpl", None)
        if file_arg:
            src = Path(file_arg).expanduser()
            if not src.exists():
                raise CliError(f"质检输入文件不存在：{src}")
            try:
                raw = json.loads(src.read_text(encoding="utf-8-sig"))
            except ValueError as exc:
                raise CliError(f"不是合法的 JSON：{src}（{exc}）") from exc
            if isinstance(raw, list):
                raw_items = raw
            elif isinstance(raw, dict) and isinstance(raw.get("items"), list):
                raw_items = raw["items"]
            else:
                raise CliError('质检 JSON 需为数组或包含 "items" 数组的对象')
            items: list[dict] = []
            for idx, item in enumerate(raw_items, start=1):
                if not isinstance(item, dict):
                    raise CliError(f"第 {idx} 项：必须是对象")
                if "after" not in item and "zh" not in item:
                    raise CliError(f"第 {idx} 项缺少 after/zh 字段")
                after_val = item["after"] if "after" in item else item["zh"]
                before_val = item["before"] if "before" in item else item.get("jp", "")
                items.append(
                    {
                        "i": item.get("i", idx),
                        "before": "" if before_val is None else str(before_val),
                        "after": "" if after_val is None else str(after_val),
                    }
                )
            body = {"items": items, "profile": pid}
        else:
            if (from_arg is None) != (to_arg is None):
                raise CliError("--from 与 --to 必须同时提供")
            if from_arg is not None and to_arg is not None:
                if not (1 <= int(from_arg) <= int(to_arg)):
                    raise CliError("区间不合法：要求 1 <= --from <= --to")
            body = {
                "items": [],
                "source": "track",
                "profile": pid,
                "lang": lang_arg,
                "from_index": int(from_arg) if from_arg is not None else 0,
                "to_index": int(to_arg) if to_arg is not None else 0,
            }
        if max_cpl is not None:
            body["max_cpl"] = int(max_cpl)
        data = client.post("/api/style-memory/lint", body)
        is_sensitive = sensitive or bool(data.get("redacted"))
        if is_sensitive:
            payload = {
                "profile": data.get("profile", pid),
                "warning_count": int(data.get("warning_count", 0) or 0),
                "warnings": [
                    {"i": w.get("i"), "kind": w.get("kind")}
                    for w in (data.get("warnings") or [])
                    if isinstance(w, dict)
                ],
                "counts": dict(data.get("counts") or {}),
                "mode": "sensitive",
                "redacted": True,
            }
            if "lang" in data:
                payload["lang"] = data["lang"]
            if "cue_count" in data:
                payload["cue_count"] = data["cue_count"]
        else:
            payload = data
        if args.json:
            _json_out(payload)
        else:
            counts = payload.get("counts") or {}
            detail = ", ".join(f"{k}: {v}" for k, v in counts.items())
            suffix = f"（{detail}）" if detail else ""
            print(
                f"风格质检：{payload.get('warning_count', 0)} 条告警{suffix}"
                + (" · [敏感脱敏]" if is_sensitive else "")
            )
        return payload

    if action == "film-metrics":
        total_cues = int(getattr(args, "total_cues", 0) or 0)
        accepted = int(getattr(args, "accepted", 0) or 0)
        if total_cues < 1:
            raise CliError("--total-cues 必须 >= 1")
        if accepted < 0:
            raise CliError("--accepted 必须 >= 0")
        body = {
            "total_cues": total_cues,
            "ai_accepted_as_is": accepted,
        }
        for key in ("profile", "media_key", "media_name"):
            val = str(getattr(args, key, "") or "").strip()
            if val:
                body[key] = val
        data = client.post("/api/style-memory/film-metrics", body)
        if sensitive:
            payload = {
                "ok": bool(data.get("ok", True)),
                "stats": _redact_stats(data.get("stats") or {}),
                "mode": "sensitive",
                "redacted": True,
            }
        else:
            payload = data
        if args.json:
            _json_out(payload)
        else:
            print("已记录本片初译通过率" + (" · [敏感脱敏]" if sensitive else ""))
        return payload

    if action == "candidates":
        params = {}
        if getattr(args, "lang", ""):
            params["lang"] = args.lang
        if getattr(args, "max_items", None) is not None:
            params["max_items"] = str(args.max_items)
        if getattr(args, "profile", ""):
            params["profile"] = args.profile
        qs = ("?" + urllib.parse.urlencode(params)) if params else ""
        data = client.get(f"/api/style-memory/candidates{qs}")
        if sensitive:
            payload = {
                "count": len(data.get("candidates") or data.get("items") or []),
                "skipped_source_changed": int(data.get("skipped_source_changed", 0) or 0),
                "lang": data.get("lang"),
                "metrics": data.get("metrics"),
                "mode": "sensitive",
                "redacted": True,
            }
        else:
            payload = data
        if args.json:
            _json_out(payload)
        else:
            cnt = len(data.get("candidates") or data.get("items") or [])
            skipped = int(data.get("skipped_source_changed", 0) or 0)
            extra = f" · 已自动跳过 {skipped} 条（日语原文已修改/拆并，旧初译不再对应）" if skipped else ""
            print(f"风格差异候选：{cnt} 条{extra}" + (" · [敏感脱敏]" if sensitive else ""))
        return payload

    if action == "preview":
        indices_spec = str(getattr(args, "indices", "") or "").strip()
        start = getattr(args, "start", None)
        end = getattr(args, "end", None)
        if indices_spec and (start is not None or end is not None):
            raise CliError("--indices 与 --from/--to 互斥")
        body = {"profile": str(getattr(args, "profile", "") or "")}
        if indices_spec:
            one_based = _parse_indices_spec(indices_spec)
            body["indices"] = [i - 1 for i in one_based]
        else:
            if start is not None:
                body["from_index"] = int(start)
            if end is not None:
                body["to_index"] = int(end)
        if getattr(args, "max_total", None) is not None:
            body["max_total"] = int(args.max_total)
        if getattr(args, "max_chars", None) is not None:
            body["max_chars"] = int(args.max_chars)
        data = client.post("/api/style-memory/preview-match", body)
        preview_data = data.get("preview") if isinstance(data.get("preview"), dict) else {}
        count = int(preview_data.get("count") or 0)
        term_pref_count = int(preview_data.get("term_prefs") or 0)
        if sensitive:
            payload = {
                "count": count,
                "term_prefs": term_pref_count,
                "profile": preview_data.get("profile") or body["profile"],
                "mode": "sensitive",
                "redacted": True,
            }
        else:
            payload = data
        if args.json:
            _json_out(payload)
        else:
            print(
                f"预览召回样例：{count} 条（词偏好 {term_pref_count} 条）"
                + (" · [敏感脱敏]" if sensitive else "")
            )
        return payload

    if action == "mine":
        data = client.post("/api/style-memory/mine", {"profile": str(getattr(args, "profile", "") or "")})
        if sensitive:
            payload = {
                "counts": {
                    "term_prefs": len(data.get("term_prefs") or []),
                    "duplicates": len(data.get("duplicates") or []),
                    "suggested_pins": len(data.get("suggested_pins") or []),
                },
                "mode": "sensitive",
                "redacted": True,
            }
        else:
            payload = data
        if args.json:
            _json_out(payload)
        else:
            print("已完成风格三元组挖掘" + (" · [敏感脱敏]" if sensitive else ""))
        return payload

    if action == "distill":
        body = {
            "profile": str(getattr(args, "profile", "") or ""),
            "template_id": str(getattr(args, "template_id", "") or ""),
            "include_default": bool(getattr(args, "include_default", False)),
            "include_base_prompt": not bool(getattr(args, "no_base_prompt", False)),
        }
        data = client.post("/api/style-memory/distill-prompt", body)
        out_arg = str(getattr(args, "out", "") or "").strip()
        out_file = ""
        if out_arg:
            p = Path(out_arg).expanduser().resolve()
            p.parent.mkdir(parents=True, exist_ok=True)
            p.write_text(str(data.get("prompt") or data.get("text") or ""), encoding="utf-8")
            if sensitive:
                _chmod_private(p)
            out_file = str(p)
        if sensitive:
            payload = {"ok": True, "out_file": out_file, "mode": "sensitive", "redacted": True}
        else:
            payload = {**data, **({"out_file": out_file} if out_file else {})}
        if args.json:
            _json_out(payload)
        else:
            print("已生成风格蒸馏提示词" + (f" → {out_file}" if out_file else ""))
        return payload

    if action == "distill-local":
        data = client.post(
            "/api/style-memory/distill-local",
            {
                "profile": str(getattr(args, "profile", "") or ""),
                "max_items": int(getattr(args, "max_items", 60)),
            },
        )
        payload = {"ok": True, "mode": "sensitive", "redacted": True} if sensitive else data
        if args.json:
            _json_out(payload)
        else:
            print("本机风格蒸馏完成" + (" · [敏感脱敏]" if sensitive else ""))
        return payload

    if action == "dedupe":
        remove_ids = [str(x).strip() for x in (getattr(args, "remove_ids", None) or []) if str(x).strip()]
        if not remove_ids:
            raise CliError("style dedupe 需要传入 --remove-ids（先运行 style audit 或 style mine 查看重复簇）")
        data = client.post(
            "/api/style-memory/dedupe",
            {
                "profile": str(getattr(args, "profile", "") or ""),
                "remove_ids": remove_ids,
            },
        )
        deleted = int(data.get("deleted", 0) or 0)
        if sensitive:
            payload = {
                "ok": bool(data.get("ok", True)),
                "deleted": deleted,
                "stats": _redact_stats(data.get("stats") or {}),
                "history": data.get("history") or {},
                "mode": "sensitive",
                "redacted": True,
            }
        else:
            payload = data
        if args.json:
            _json_out(payload)
        else:
            print(f"风格去重完成：已删除 {deleted} 条重复样本" + (" · [敏感脱敏]" if sensitive else ""))
        return payload

    if action == "import":
        file_arg = str(getattr(args, "file", "") or "").strip()
        src = Path(file_arg).expanduser()
        if not src.exists():
            raise CliError(f"导入文件不存在：{src}")
        profile = str(getattr(args, "profile", "") or "").strip()
        text = src.read_text(encoding="utf-8-sig")
        body = {}
        if profile:
            body["profile"] = profile
        if src.suffix.lower() == ".json":
            try:
                raw = json.loads(text)
            except ValueError as exc:
                raise CliError(f"不是合法的 JSON 文件：{src}（{exc}）") from exc
            rows = raw.get("rows") if isinstance(raw, dict) and "rows" in raw else (
                raw.get("examples") if isinstance(raw, dict) and "examples" in raw else raw
            )
            if not isinstance(rows, list):
                raise CliError('风格导入 JSON 需为数组或包含 "rows"/"examples" 数组的对象')
            body["rows"] = rows
        else:
            body["text"] = text
        data = client.post("/api/style-memory/import", body, timeout=60)
        if sensitive:
            payload = {
                "ok": bool(data.get("ok", True)),
                "imported": int(data.get("imported", 0) or 0),
                "skipped": int(data.get("skipped", 0) or 0),
                "count": int(data.get("count", 0) or 0),
                "stats": _redact_stats(data.get("stats") or {}),
                "history": data.get("history") or {},
                "mode": "sensitive",
                "redacted": True,
            }
        else:
            payload = data
        if args.json:
            _json_out(payload)
        else:
            print(f"已导入风格样本（来源 {src.name}）" + (" · [敏感脱敏]" if sensitive else ""))
        return payload

    if action == "batch-move":
        ids = [str(x).strip() for x in (getattr(args, "ids", None) or []) if str(x).strip()]
        target = str(getattr(args, "to", "") or "").strip()
        mode = "copy" if getattr(args, "copy", False) else "move"
        data = client.post(
            "/api/style-memory/batch-move",
            {"ids": ids, "profile": target, "mode": mode},
        )
        if sensitive:
            payload = {
                "ok": bool(data.get("ok", True)),
                "operation": data.get("mode", mode),
                "moved": int(data.get("moved", 0) or 0),
                "copied": int(data.get("copied", 0) or 0),
                "skipped": int(data.get("skipped", 0) or 0),
                "moved_examples": int(data.get("moved_examples", 0) or 0),
                "moved_term_prefs": int(data.get("moved_term_prefs", 0) or 0),
                "copied_examples": int(data.get("copied_examples", 0) or 0),
                "copied_term_prefs": int(data.get("copied_term_prefs", 0) or 0),
                "skipped_examples": int(data.get("skipped_examples", 0) or 0),
                "skipped_term_prefs": int(data.get("skipped_term_prefs", 0) or 0),
                "profile": data.get("profile", target),
                "stats": _redact_stats(data.get("stats") or {}),
                "history": data.get("history") or {},
                "mode": "sensitive",
                "redacted": True,
            }
        else:
            payload = data
        if args.json:
            _json_out(payload)
        else:
            verb = "复制" if mode == "copy" else "移动"
            total = int(data.get("copied" if mode == "copy" else "moved", len(ids)))
            print(f"已批量{verb} {total} 条风格条目 → {target}")
        return payload

    if action == "batch-pin":
        ids = [str(x).strip() for x in (getattr(args, "ids", None) or []) if str(x).strip()]
        pinned = not bool(getattr(args, "unpin", False))
        data = client.post(
            "/api/style-memory/batch-pin",
            {"ids": ids, "pinned": pinned},
        )
        if sensitive:
            payload = {
                "ok": bool(data.get("ok", True)),
                "pinned": bool(data.get("pinned", pinned)),
                "count": int(data.get("count", len(ids)) or 0),
                "stats": _redact_stats(data.get("stats") or {}),
                "history": data.get("history") or {},
                "mode": "sensitive",
                "redacted": True,
            }
        else:
            payload = data
        if args.json:
            _json_out(payload)
        else:
            print(f"已批量{'置顶' if pinned else '取消置顶'} {len(ids)} 条风格样本")
        return payload

    if action == "export":
        fmt = str(getattr(args, "format", "json") or "json").strip().lower()
        out_file = Path(args.out).expanduser().resolve()
        profiles_arg = str(getattr(args, "profiles", "") or "").strip()
        if profiles_arg:
            if fmt != "json":
                raise CliError("多分组过滤导出（--profiles）仅支持 --format json")
            wanted = {p.strip() for p in profiles_arg.split(",") if p.strip()}
            if not wanted:
                raise CliError("--profiles 不能为空")
            store = client.get("/api/style-memory")
            filtered = {
                "version": store.get("version", 1),
                "active_profile": store.get("active_profile", "default"),
                "profiles": [
                    row for row in (store.get("profiles") or [])
                    if isinstance(row, dict) and row.get("id") in wanted
                ],
                "examples": [
                    row for row in (store.get("examples") or [])
                    if isinstance(row, dict) and row.get("profile") in wanted
                ],
                "term_prefs": [
                    row for row in (store.get("term_prefs") or [])
                    if isinstance(row, dict) and row.get("profile") in wanted
                ],
            }
            out_file.parent.mkdir(parents=True, exist_ok=True)
            out_file.write_text(json.dumps(filtered, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
            if sensitive:
                _chmod_private(out_file)
            payload = {
                "path": str(out_file),
                "format": "json",
                "profiles": sorted(wanted),
                "profile_count": len(filtered["profiles"]),
                "example_count": len(filtered["examples"]),
                "term_pref_count": len(filtered["term_prefs"]),
            }
            if sensitive:
                payload.update({"mode": "sensitive", "redacted": True})
            if args.json:
                _json_out(payload)
            else:
                print(
                    f"已按分组导出风格记忆库 → {out_file}"
                    f"（{payload['profile_count']} 组 · {payload['example_count']} 条样本 · {payload['term_pref_count']} 条词偏好）"
                )
            return payload

        qs = urllib.parse.urlencode({"format": fmt, "out": str(out_file)})
        payload = client.get(f"/api/style-memory/export?{qs}")
        if args.json:
            _json_out(payload)
        else:
            print(f"已导出风格记忆库 → {payload.get('path') or out_file}")
        return payload

    if action in ("undo", "redo"):
        payload = client.post(f"/api/style-memory/{action}", {})
        if sensitive:
            out = _redact_style_store(payload)
            key = "undone" if action == "undo" else "redone"
            if key in payload:
                out[key] = payload[key]
        else:
            out = payload
        if args.json:
            _json_out(out)
        else:
            print(f"风格记忆库已{'撤回' if action == 'undo' else '重做'}")
        return out

    raise CliError(f"未知的 style 子命令：{action}")


def register_style_parser(sub, child: argparse.ArgumentParser, cmds: dict) -> None:
    sp = sub.add_parser("style", parents=[child], help="管理翻译风格记忆库与分组")
    ssub = sp.add_subparsers(dest="style_action", required=True)

    st_p = ssub.add_parser("status", parents=[child], help="查看风格记忆库状态与分组")
    st_p.add_argument("--profile", default="", help="按分组 ID、名称或 active 筛选")
    st_p.add_argument("--no-examples", dest="no_examples", action="store_true", help="省略大样本数组，仅看分组/禁词与术语偏好")
    st_p.add_argument("--resolved", action="store_true", help="附带运行时分组生效视图（继承、覆写与禁词上限）")
    st_p.set_defaults(func=cmds["cmd_style"])

    sr_p = ssub.add_parser("search", parents=[child], help="跨分组轻量检索禁词、术语偏好与风格样本")
    sr_p.add_argument("query", help="查询关键词（不区分大小写子串匹配）")
    sr_p.add_argument("--profile", default="", help="可选：限定分组 ID、名称或 active（默认跨全部分组）")
    sr_p.add_argument("--limit", type=int, default=20, help="最多返回的样本条数（默认 20）")
    sr_p.set_defaults(func=cmds["cmd_style"])

    prof_p = ssub.add_parser("profiles", parents=[child], help="管理风格分组")
    psub = prof_p.add_subparsers(dest="profiles_action", required=True)
    for act in ("create", "update"):
        pp = psub.add_parser(act, parents=[child], help=f"{'新建' if act == 'create' else '更新'}风格分组")
        pp.add_argument("--name", required=(act == "create"), default="", help="分组名称（update 时可仅传 --id）")
        pp.add_argument("--id", default="", help="可选：分组 ID")
        pp.add_argument("--description", default=None, help="分组说明（未传则 update 保留原值）")
        pp.add_argument("--max-inject", type=int, default=None, help="最多注入样例数（未传则 update 保留原值）")
        pp.add_argument("--max-pinned", type=int, default=None, help="最多置顶样例数（0-10，0 表示不注入置顶）")
        bz = pp.add_mutually_exclusive_group()
        bz.add_argument("--banned-zh", dest="banned_zh", default=None, help="逗号分隔的全局禁词（传空串清空）")
        bz.add_argument("--banned-zh-file", dest="banned_zh_file", default="", help="禁词文件（JSON 数组/对象 replace|add|remove 或文本）")
        bz.add_argument("--add-banned-zh", dest="add_banned_zh", default=None, help="增量追加禁词（逗号分隔）")
        bz.add_argument("--remove-banned-zh", dest="remove_banned_zh", default=None, help="增量移除禁词（逗号分隔）")
        ell = pp.add_mutually_exclusive_group()
        ell.add_argument("--forbid-mid-ellipsis", dest="forbid_mid_ellipsis", action="store_true", help="开启句中省略号告警")
        ell.add_argument("--allow-mid-ellipsis", dest="allow_mid_ellipsis", action="store_true", help="关闭句中省略号告警")
        inh = pp.add_mutually_exclusive_group()
        inh.add_argument(
            "--inherit-default",
            dest="inherit_default",
            action="store_true",
            help="开启继承通用默认分组（合并 default 规则、禁词与样本）",
        )
        inh.add_argument(
            "--no-inherit-default",
            dest="no_inherit_default",
            action="store_true",
            help="关闭继承通用默认分组（强隔离）",
        )
        pp.add_argument("--activate", action="store_true", help="创建/更新后立即激活")
        pp.set_defaults(func=cmds["cmd_style"])
    p_del = psub.add_parser("delete", parents=[child], help="删除风格分组")
    p_del.add_argument("profile_id", help="分组 ID")
    p_del.set_defaults(func=cmds["cmd_style"])
    p_act = psub.add_parser("activate", parents=[child], help="切换激活分组（传 off 关闭）")
    p_act.add_argument("profile_id", help="分组 ID 或 off")
    p_act.set_defaults(func=cmds["cmd_style"])

    s_add = ssub.add_parser("add", parents=[child], help="从 JSON 文件添加风格样例（支持单条对象或批量数组）")
    s_add.add_argument("--file", required=True, help="样本 JSON 文件路径（单条对象或数组）")
    s_add.add_argument("--profile", default="", help="可选：目标分组 ID")
    s_add.set_defaults(func=cmds["cmd_style"])

    s_upd = ssub.add_parser("update", parents=[child], help="原地局部修改单条或批量风格样例")
    s_upd.add_argument("example_id", nargs="?", default="", help="样本 ID（省略时走 --file 批量原子更新）")
    s_upd.add_argument("--jp", default=None, help="日语原文")
    s_upd.add_argument("--bad-zh", dest="bad_zh", default=None, help="AI 初译/反例")
    s_upd.add_argument("--good-zh", dest="good_zh", default=None, help="理想译文")
    s_upd.add_argument("--reason", default=None, help="改法说明")
    s_upd.add_argument("--terms", default=None, help="逗号分隔关键术语")
    s_upd.add_argument("--profile", default=None, help="目标分组 ID")
    upd_pin = s_upd.add_mutually_exclusive_group()
    upd_pin.add_argument("--pinned", action="store_true", help="置顶")
    upd_pin.add_argument("--unpin", action="store_true", help="取消置顶")
    s_upd.add_argument("--file", default="", help="从 JSON 文件读取更新字段（无 ID 时为批量原子更新）")
    s_upd.add_argument("--dry-run", dest="dry_run", action="store_true", help="批量更新预检（不落盘、不压撤销栈）")
    s_upd.add_argument("--label", default="", help="批量更新撤销标签")
    s_upd.set_defaults(func=cmds["cmd_style"])

    s_del = ssub.add_parser("delete", parents=[child], help="删除风格样例")
    s_del.add_argument("example_id", help="样本 ID")
    s_del.set_defaults(func=cmds["cmd_style"])

    s_bdel = ssub.add_parser("batch-delete", parents=[child], help="批量删除风格样例")
    s_bdel.add_argument("--ids", nargs="+", required=True, help="样本 ID 列表")
    s_bdel.set_defaults(func=cmds["cmd_style"])

    s_pin = ssub.add_parser("pin", parents=[child], help="置顶或取消置顶风格样例")
    s_pin.add_argument("example_id", help="样本 ID")
    s_pin.add_argument("--unpin", action="store_true", help="取消置顶")
    s_pin.set_defaults(func=cmds["cmd_style"])

    tp_p = ssub.add_parser("term-pref", parents=[child], help="管理术语风格偏好")
    tpsub = tp_p.add_subparsers(dest="term_pref_action", required=True)
    tp_add = tpsub.add_parser("add", parents=[child], help="新增或更新术语偏好")
    tp_add.add_argument("--jp", default="", help="日语原词")
    tp_add.add_argument("--prefer", default="", help="首选译法")
    tp_add.add_argument("--avoid", action="append", default=[], help="避用译法（可重复）")
    tp_add.add_argument("--profile", default="", help="所属分组 ID（单条默认 default；--file 时作整批默认分组）")
    tp_add.add_argument("--id", default="", help="可选：偏好 ID")
    tp_add.add_argument(
        "--file",
        default="",
        help='批量导入术语偏好 JSON（支持单对象、数组或 {"items": [...]} / {"term_prefs": [...]}）',
    )
    tp_add.add_argument("--full", action="store_true", help="返回完整术语偏好表而非精简条目")
    tp_add.set_defaults(func=cmds["cmd_style"])
    tp_del = tpsub.add_parser("delete", parents=[child], help="删除术语偏好")
    tp_del.add_argument("pref_id", help="偏好 ID")
    tp_del.set_defaults(func=cmds["cmd_style"])

    s_aud = ssub.add_parser("audit", parents=[child], help="执行风格库只读体检与分组生效视图")
    s_aud.add_argument("--profile", default="", help="可选：限定分组 ID、名称或 active")
    s_aud.add_argument("--out", default="", help="可选：将报告写入文件（0600 权限）")
    s_aud.set_defaults(func=cmds["cmd_style"])

    s_lint = ssub.add_parser("lint", parents=[child], help="按风格规则质检译文文件或当前工程译文轨")
    s_lint.add_argument("--file", default="", help="待质检 JSON 文件（数组或 items 对象）")
    s_lint.add_argument("--from", dest="from_index", type=int, default=None, help="起始句号（1-based，仅当前工程轨）")
    s_lint.add_argument("--to", dest="to_index", type=int, default=None, help="结束句号（1-based，仅当前工程轨）")
    s_lint.add_argument("--lang", default="", help="目标语言代码（默认当前主译文轨）")
    s_lint.add_argument("--profile", default="auto", help="分组 ID/名称/active，或 auto/off（默认 auto）")
    s_lint.add_argument("--max-cpl", dest="max_cpl", type=int, default=None, help="覆盖单行最大字数")
    s_lint.set_defaults(func=cmds["cmd_style"])

    s_fm = ssub.add_parser("film-metrics", parents=[child], help="记录本片初译通过率指标")
    s_fm.add_argument("--total-cues", dest="total_cues", type=int, required=True, help="总字幕条数")
    s_fm.add_argument("--accepted", type=int, default=0, help="初译原样采纳条数（默认 0）")
    s_fm.add_argument("--profile", default="", help="可选：风格分组 ID")
    s_fm.add_argument("--media-key", dest="media_key", default="", help="可选：媒体标识")
    s_fm.add_argument("--media-name", dest="media_name", default="", help="可选：媒体文件名")
    s_fm.set_defaults(func=cmds["cmd_style"])

    s_cand = ssub.add_parser("candidates", parents=[child], help="查看当前影片风格差异候选")
    s_cand.add_argument("--lang", default="", help="目标语言")
    s_cand.add_argument("--max-items", type=int, default=60, help="最多返回条数")
    s_cand.add_argument("--profile", default="", help="目标分组")
    s_cand.set_defaults(func=cmds["cmd_style"])

    s_prev = ssub.add_parser("preview", parents=[child], help="预览当前语境召回的风格样例")
    s_prev.add_argument("--profile", default="", help="指定分组")
    s_prev.add_argument("--indices", default="", help="1-based 条号或区间（如 1,5,10-14）")
    s_prev.add_argument("--from", dest="start", type=int, default=None, help="起始句号")
    s_prev.add_argument("--to", dest="end", type=int, default=None, help="结束句号")
    s_prev.add_argument("--max-total", dest="max_total", type=int, default=None, help="最多召回总条数")
    s_prev.add_argument("--max-chars", dest="max_chars", type=int, default=None, help="最大字符预算")
    s_prev.set_defaults(func=cmds["cmd_style"])

    s_mine = ssub.add_parser("mine", parents=[child], help="从当前译文收割风格三元组")
    s_mine.add_argument("--profile", default="", help="目标分组")
    s_mine.set_defaults(func=cmds["cmd_style"])

    s_dist = ssub.add_parser("distill", parents=[child], help="生成外带蒸馏提示词")
    s_dist.add_argument("--profile", default="", help="目标分组")
    s_dist.add_argument("--template-id", default="", help="基准翻译模板 ID")
    s_dist.add_argument("--include-default", dest="include_default", action="store_true", help="合并 default 通用默认分组样本")
    s_dist.add_argument("--no-base-prompt", dest="no_base_prompt", action="store_true", help="不附带基准翻译提示词")
    s_dist.add_argument("--out", default="", help="输出提示词文件")
    s_dist.set_defaults(func=cmds["cmd_style"])

    s_dl = ssub.add_parser("distill-local", parents=[child], help="使用本地模型执行风格蒸馏")
    s_dl.add_argument("--profile", default="", help="目标分组")
    s_dl.add_argument("--max-items", type=int, default=60, help="最多打包样本数")
    s_dl.set_defaults(func=cmds["cmd_style"])

    s_dd = ssub.add_parser("dedupe", parents=[child], help="删除指定的重复风格样本")
    s_dd.add_argument("--profile", default="", help="目标分组")
    s_dd.add_argument("--remove-ids", nargs="*", default=[], help="要删除的重复样本 ID")
    s_dd.set_defaults(func=cmds["cmd_style"])

    s_imp = ssub.add_parser("import", parents=[child], help="从 JSON 或文本文件导入风格样本")
    s_imp.add_argument("--file", required=True, help="样本文件（.json 或 .txt/.tsv）")
    s_imp.add_argument("--profile", default="", help="可选：目标分组 ID")
    s_imp.set_defaults(func=cmds["cmd_style"])

    s_bm = ssub.add_parser("batch-move", parents=[child], help="批量移动或复制风格样本或术语偏好到指定分组")
    s_bm.add_argument("--ids", nargs="+", required=True, help="样本或术语偏好 ID 列表（支持 sty_* 与 tp_* 混传）")
    s_bm.add_argument("--to", required=True, help="目标分组 ID")
    s_bm.add_argument("--copy", action="store_true", help="复制而非移动")
    s_bm.set_defaults(func=cmds["cmd_style"])

    s_bp = ssub.add_parser("batch-pin", parents=[child], help="批量置顶或取消置顶风格样本")
    s_bp.add_argument("--ids", nargs="+", required=True, help="样本 ID 列表")
    s_bp.add_argument("--unpin", action="store_true", help="取消置顶")
    s_bp.set_defaults(func=cmds["cmd_style"])

    s_exp = ssub.add_parser("export", parents=[child], help="导出风格记忆库到文件")
    s_exp.add_argument("--out", required=True, help="输出文件路径")
    s_exp.add_argument("--format", choices=["json", "tsv", "md"], default="json", help="导出格式")
    s_exp.add_argument("--profiles", default="", help="可选：逗号分隔分组 ID（多分组联合导出，仅 json）")
    s_exp.set_defaults(func=cmds["cmd_style"])

    ssub.add_parser("undo", parents=[child], help="撤回上一步风格记忆库修改").set_defaults(func=cmds["cmd_style"])
    ssub.add_parser("redo", parents=[child], help="重做风格记忆库修改").set_defaults(func=cmds["cmd_style"])
