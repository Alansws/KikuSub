"""`kikusub lexicon` — 跨影片个人词库 CLI（从 `cmd_ai.py` 拆出并扩展）。

覆盖既有子命令（`search` / `add` / `export` / `match` / `delete` / `autofill` /
`merge` / `batch-tag` / `review-queue` / `review-grade` / `undo` / `redo`）与
深度整理/词族/标签/近形词/罗马音回填/原声切条子命令（`update` / `batch-delete` /
`tags` / `family` / `near-forms` / `backfill-romaji` / `capture-clip`）。
"""

from __future__ import annotations

import json
import os
import re
import urllib.parse
from pathlib import Path

try:
    from tools.kikusub.cli_common import (
        CliError,
        Client,
        _json_out,
        _resolve_cli_scope_cues,
        table,
    )
except ImportError:  # pragma: no cover - 直接运行脚本或 PyInstaller 冻结态回退同级导入
    from cli_common import (  # type: ignore[no-redef]
        CliError,
        Client,
        _json_out,
        _resolve_cli_scope_cues,
        table,
    )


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


def _load_cards_file(file_arg: str) -> tuple[Path, list[dict]]:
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
    return src, cards


def _norm_term(term: str) -> str:
    return " ".join(str(term or "").split()).casefold()


_FORBIDDEN_UPDATE_REL_KEYS = ("parent_id", "related_ids", "relation_notes")
_GRADE_MAP = {"again": 1, "hard": 2, "good": 3, "easy": 4, "1": 1, "2": 2, "3": 3, "4": 4}
_MAX_RELATED = 12


def _write_secure_json(out_arg: str, data: dict) -> str:
    out_path = Path(out_arg).expanduser().resolve()
    out_path.parent.mkdir(parents=True, exist_ok=True)
    out_path.write_text(json.dumps(data, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    try:
        os.chmod(out_path, 0o600)
    except OSError:
        pass
    return str(out_path)


def _load_ops_file(file_arg: str) -> tuple[Path, list[dict]]:
    src = Path(file_arg).expanduser()
    if not src.exists():
        raise CliError(f"批量关系 JSON 文件不存在：{src}")
    try:
        raw = json.loads(src.read_text(encoding="utf-8-sig"))
    except ValueError as exc:
        raise CliError(f"不是合法的批量关系 JSON：{src}（{exc}）") from exc
    ops = raw.get("ops") if isinstance(raw, dict) else raw
    if not isinstance(ops, list) or not ops:
        raise CliError('批量关系 JSON 需为非空数组或包含非空 "ops" 数组的对象')
    return src, ops


def _redact_payload(payload: dict, *, sensitive: bool) -> dict:
    if not sensitive:
        return payload
    return {**payload, "mode": "sensitive", "redacted": True}


def _emit(payload: dict, args, message: str) -> dict:
    if args.json:
        _json_out(payload)
    else:
        print(message)
    return payload


def cmd_lexicon(client: Client, args) -> dict:
    """个人词库 CLI：严格遵守敏感模式隔离，不写影片工作区撤销栈。"""
    action = str(getattr(args, "lexicon_action", "") or "").strip()
    sensitive = client.is_sensitive()

    if action == "stats":
        data = client.get("/api/lexicon/audit?near_form_limit=0&include_suggestions=false", timeout=30)
        summary = data.get("summary") or {}
        integ = data.get("integrity") or {}
        payload = _redact_payload(
            {
                "ok": bool(data.get("ok", True)),
                "summary": summary,
                "integrity": {"healthy": bool(integ.get("healthy", True))},
                "audio": data.get("audio") or {},
                "history": data.get("history") or {},
            },
            sensitive=sensitive,
        )
        msg = (
            f"个人词库统计  共 {summary.get('total', 0)} 张 · "
            f"缺释义 {summary.get('missing_meaning', 0)} · "
            f"缺罗马音 {summary.get('missing_romaji', 0)} · "
            f"关系健康 {'是' if integ.get('healthy', True) else '否'}"
        )
        return _emit(payload, args, msg)

    if action == "audit":
        limit = max(0, min(200, int(getattr(args, "near_form_limit", 50))))
        qs = urllib.parse.urlencode({"near_form_limit": limit, "include_suggestions": "true"})
        data = client.get(f"/api/lexicon/audit?{qs}", timeout=60)
        out_arg = str(getattr(args, "out", "") or "").strip()
        out_file = _write_secure_json(out_arg, data) if out_arg else ""
        if sensitive:
            issues = dict(data.get("issues") or {})
            issues["near_forms"] = []
            payload = {
                **data,
                "tags": [],
                "tag_count": data.get("tag_count", len(data.get("tags") or [])),
                "top_sources": [],
                "issues": issues,
                "mode": "sensitive",
                "redacted": True,
            }
        else:
            payload = dict(data)
        if out_file:
            payload["out_file"] = out_file
        summary = payload.get("summary") or {}
        integ = payload.get("integrity") or {}
        msg = (
            f"词库体检  共 {summary.get('total', 0)} 张 · "
            f"缺释义 {summary.get('missing_meaning', 0)} · "
            f"缺罗马音 {summary.get('missing_romaji', 0)} · "
            f"括号标签 {summary.get('bracket_tag_cards', 0)} · "
            f"健康 {'是' if integ.get('healthy', True) else '否'}"
        )
        if out_file:
            msg += f"\n已写入    {out_file}"
        return _emit(payload, args, msg)

    if action == "get":
        card_id = str(args.card_id).strip()
        data = client.get(f"/api/lexicon/cards/{card_id}", timeout=30)
        out_arg = str(getattr(args, "out", "") or "").strip()
        out_file = _write_secure_json(out_arg, data) if out_arg else ""
        card = data.get("card") or {}
        rels = data.get("relations") or {}
        if sensitive:
            payload = {
                "id": str(card.get("id") or card_id),
                "kind": str(card.get("kind") or ""),
                "tags_count": len(card.get("tags") or []),
                "examples_count": len(card.get("examples") or []),
                "parent_id": str((rels.get("parent") or {}).get("id") or card.get("parent_id") or ""),
                "children_ids": [str(c.get("id") or "") for c in (rels.get("children") or [])],
                "related_ids": [str(r.get("id") or "") for r in (rels.get("related") or [])],
                "relation_notes_count": len(card.get("relation_notes") or {}),
                "mode": "sensitive",
                "redacted": True,
            }
            if out_file:
                payload["out_file"] = out_file
            msg = f"词卡 {payload['id']}（[敏感脱敏]）"
            if out_file:
                msg += f" · 已写入 {out_file}"
            else:
                msg += " · 如需本地查看请传 --out <file>"
            return _emit(payload, args, msg)
        payload = dict(data)
        if out_file:
            payload["out_file"] = out_file
        msg = f"{card.get('term', card_id)}（{card.get('romaji', '')}）：{card.get('meaning', '')}"
        if out_file:
            msg += f"\n已写入    {out_file}"
        return _emit(payload, args, msg)

    if action == "search":
        query = str(getattr(args, "query", "") or "").strip()
        raw_tags = str(getattr(args, "tags", "") or "").strip()
        if sensitive and raw_tags:
            raise CliError("敏感隔离模式下禁止在命令行明文传入 --tags")
        tags = [t.strip() for t in raw_tags.split(",") if t.strip()]
        sort = str(getattr(args, "sort", "updated_desc") or "updated_desc").strip()
        body: dict = {
            "query": query,
            "kind": str(getattr(args, "kind", "") or "").strip(),
            "limit": int(getattr(args, "limit", 0) or 0),
        }
        if tags:
            body["tags"] = tags
        if sort != "updated_desc":
            body["sort"] = sort
        rows = client.post("/api/lexicon/search", body, timeout=30)
        items = list(rows.get("items") or [])
        out_arg = str(getattr(args, "out", "") or "").strip()
        out_file = (
            _write_secure_json(
                out_arg,
                {"query": query, "items": items, "total": rows.get("total", len(items))},
            )
            if out_arg
            else ""
        )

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
        dry_run = bool(getattr(args, "dry_run", False))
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
            src, cards = _load_cards_file(file_arg)
            if dry_run:
                existing_cards = list((client.get("/api/lexicon") or {}).get("cards") or [])
                existing_terms = {_norm_term(c.get("term", "")) for c in existing_cards if isinstance(c, dict)}
                valid_count = 0
                new_count = 0
                dup_count = 0
                missing_term = 0
                for item in cards:
                    term = str(item.get("term") or "").strip() if isinstance(item, dict) else ""
                    if not term:
                        missing_term += 1
                        continue
                    valid_count += 1
                    if _norm_term(term) in existing_terms:
                        dup_count += 1
                    else:
                        new_count += 1
                        existing_terms.add(_norm_term(term))
                payload = _redact_payload(
                    {
                        "dry_run": True,
                        "source": str(src),
                        "total_in_file": len(cards),
                        "valid": valid_count,
                        "new_estimate": new_count,
                        "duplicate_estimate": dup_count,
                        "missing_term": missing_term,
                    },
                    sensitive=sensitive,
                )
                return _emit(
                    payload,
                    args,
                    f"[dry-run] 词库导入预览：共 {len(cards)} 条 · 预计新增 {new_count} · 疑似重复 {dup_count} · 缺 term {missing_term}",
                )

            result = client.post("/api/lexicon/import", {"payload": {"cards": cards}}, timeout=60)
            raw_added = [r for r in (result.get("added") or []) if isinstance(r, dict) and r.get("id")]
            base_payload: dict = {
                "imported": result.get("imported", 0),
                "skipped": result.get("skipped", 0),
                "count": result.get("count", 0),
                "source": str(src),
            }
            if sensitive:
                base_payload["added_ids"] = [str(r["id"]) for r in raw_added]
            else:
                base_payload["added"] = [
                    {"id": str(r["id"]), "term": str(r.get("term") or "")} for r in raw_added
                ]
            payload = _redact_payload(base_payload, sensitive=sensitive)
            tag = " · [敏感脱敏]" if sensitive else ""
            return _emit(
                payload,
                args,
                f"已导入个人词库  新增 {payload['imported']} 张"
                f" · 跳过 {payload['skipped']} 张 · 共 {payload['count']} 张{tag}",
            )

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
        if dry_run:
            existing_cards = list((client.get("/api/lexicon") or {}).get("cards") or [])
            dup = any(_norm_term(c.get("term", "")) == _norm_term(term) for c in existing_cards if isinstance(c, dict))
            payload = {
                "dry_run": True,
                "term": term,
                "kind": card["kind"],
                "duplicate_estimate": 1 if dup else 0,
            }
            return _emit(payload, args, f"[dry-run] 词条「{term}」校验通过（疑似重复：{'是' if dup else '否'}）")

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

    if action == "update":
        file_arg = str(getattr(args, "file", "") or "").strip()
        if not file_arg:
            raise CliError("update 必须传 --file <json>")
        dry_run = bool(getattr(args, "dry_run", False))
        src, updates = _load_cards_file(file_arg)
        if not updates:
            raise CliError("更新列表不能为空")
        existing_cards = list((client.get("/api/lexicon") or {}).get("cards") or [])
        by_id = {str(c.get("id") or ""): c for c in existing_cards if isinstance(c, dict) and c.get("id")}
        owner_by_term: dict[str, str] = {}
        for cid, card in by_id.items():
            nt = _norm_term(card.get("term", ""))
            if nt:
                owner_by_term[nt] = cid

        merged_items: list[dict] = []
        diffs: list[dict] = []
        for idx, item in enumerate(updates, start=1):
            if not isinstance(item, dict):
                raise CliError(f"第 {idx} 项不是 JSON 对象")
            cid = str(item.get("id") or "").strip()
            if not cid:
                raise CliError(f"第 {idx} 项缺少非空 id")
            forbidden = [k for k in _FORBIDDEN_UPDATE_REL_KEYS if k in item]
            if forbidden:
                raise CliError(
                    "lexicon update 不允许直接修改 parent_id / related_ids / relation_notes，"
                    "请改用 kikusub lexicon family link --file 以保证双向对称与 12 条上限校验"
                )
            orig = by_id.get(cid)
            if orig is None:
                raise CliError(f"第 {idx} 项的卡片 id 不存在：{cid}")
            merged = dict(item)
            if not str(merged.get("term") or "").strip():
                merged["term"] = str(orig.get("term") or "")
            new_norm = _norm_term(merged["term"])
            conflict_id = owner_by_term.get(new_norm)
            if conflict_id and conflict_id != cid:
                raise CliError(f"第 {idx} 项（{cid}）的 term 与另一张卡片冲突（{conflict_id}）")
            owner_by_term[new_norm] = cid
            changed_fields = sorted(
                k for k, v in merged.items() if k != "id" and orig.get(k) != v
            )
            diffs.append({"id": cid, "changed_fields": changed_fields})
            merged_items.append(merged)

        if dry_run:
            payload = _redact_payload(
                {
                    "dry_run": True,
                    "source": str(src),
                    "total": len(merged_items),
                    "diffs": diffs,
                },
                sensitive=sensitive,
            )
            if args.json:
                _json_out(payload)
                return payload
            print(f"[dry-run] 词库批量更新预览（{len(merged_items)} 张）：")
            for row in diffs:
                fields = ", ".join(row["changed_fields"]) or "（无变化）"
                print(f"  {row['id']}: {fields}")
            return payload

        result = client.post("/api/lexicon/cards", {"cards": merged_items}, timeout=60)
        payload = _redact_payload(
            {
                "ok": bool(result.get("ok", True)),
                "written": result.get("written", len(merged_items)),
                "count": result.get("count", 0),
                "source": str(src),
                "ids": [item["id"] for item in merged_items],
            },
            sensitive=sensitive,
        )
        return _emit(payload, args, f"已批量更新 {payload['written']} 张卡片（词库共 {payload['count']} 张）")

    if action == "export":
        fmt = str(getattr(args, "format", "json") or "json").strip().lower()
        out_arg = str(getattr(args, "out", "") or "").strip()
        if not out_arg:
            raise CliError("export 必须传 --out <file>：这是唯一的读出口（响应里不回正文）")
        resolved_out = str(Path(out_arg).expanduser().resolve())
        ids = [str(x).strip() for x in (getattr(args, "ids", None) or []) if str(x).strip()]
        theme = str(getattr(args, "theme", "washi") or "washi").strip()
        no_embed_audio = bool(getattr(args, "no_embed_audio", False))
        if not ids and fmt in ("json", "csv") and theme == "washi" and not no_embed_audio:
            params = {"format": fmt, "out": resolved_out}
            data = client.get("/api/lexicon/export?" + urllib.parse.urlencode(params), timeout=60)
        else:
            req_body: dict = {
                "format": fmt,
                "out": resolved_out,
                "html_theme": theme,
                "embed_audio": not no_embed_audio,
            }
            if ids:
                req_body["card_ids"] = ids
            data = client.post("/api/lexicon/export", req_body, timeout=60)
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
            start, end, _scope_meta = _lexicon_match_span(client, args)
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

    if action == "delete":
        payload = client.delete(f"/api/lexicon/cards/{args.card_id}")
        return _emit(payload, args, f"已删除词库卡片 {args.card_id}")

    if action == "batch-delete":
        ids = [str(x).strip() for x in (getattr(args, "ids", None) or []) if str(x).strip()]
        if not ids:
            raise CliError("batch-delete 需要至少一个 --ids")
        payload = _redact_payload(
            client.post("/api/lexicon/batch-delete", {"ids": ids}, timeout=60),
            sensitive=sensitive,
        )
        return _emit(payload, args, f"已批量删除 {payload.get('deleted', len(ids))} 张卡片")

    if action == "autofill":
        if sensitive:
            raise CliError("敏感隔离模式下禁止明文传入词条")
        data = client.post("/api/lexicon/autofill", {"term": str(args.term)})
        return _emit(data, args, f"词条自动补全：{data}")

    if action == "romaji":
        if sensitive:
            raise CliError("敏感隔离模式下禁止明文传入词条")
        data = client.post("/api/lexicon/romaji", {"term": str(args.term)})
        return _emit(data, args, f"{args.term} → {data.get('romaji', '')}")

    if action == "audio":
        sub_act = str(getattr(args, "audio_action", "") or "").strip()
        if sub_act == "stats":
            data = _redact_payload(client.get("/api/lexicon/audio-stats"), sensitive=sensitive)
            return _emit(
                data,
                args,
                f"原声切片：共 {data.get('clips', 0)} 段 · 引用 {data.get('referenced', 0)} · 孤儿 {data.get('orphans', 0)}",
            )
        if sub_act == "sweep":
            data = _redact_payload(client.post("/api/lexicon/audio-sweep", {}), sensitive=sensitive)
            return _emit(
                data,
                args,
                f"孤儿切片回收：标记 {data.get('marked', 0)} · 删除 {data.get('removed', 0)} · 保留 {data.get('kept', 0)}",
            )
        raise CliError(f"未知的 lexicon audio 子命令：{sub_act}")

    if action == "merge":
        keep_id = str(args.keep_id).strip()
        drop_ids: list[str] = []
        for raw_drop in list(args.drop_ids):
            did = str(raw_drop).strip()
            if did and did not in drop_ids:
                drop_ids.append(did)
        if bool(getattr(args, "dry_run", False)):
            existing_cards = list((client.get("/api/lexicon") or {}).get("cards") or [])
            by_id = {str(c.get("id") or ""): c for c in existing_cards if isinstance(c, dict) and c.get("id")}
            if keep_id not in by_id:
                raise CliError(f"keep_id 不存在：{keep_id}")
            for did in drop_ids:
                if did == keep_id:
                    raise CliError(f"drop_id 不能与 keep_id 相同：{did}")
                if did not in by_id:
                    raise CliError(f"drop_id 不存在：{did}")
            keep_card = by_id[keep_id]
            drop_set = set(drop_ids)
            ex_keys: set[str] = set()
            tags_set: set[str] = set()
            merged_related: list[str] = []
            for card in [keep_card, *(by_id[did] for did in drop_ids)]:
                for ex in card.get("examples") or []:
                    if isinstance(ex, dict):
                        ex_keys.add(f"{ex.get('jp', '')}|{ex.get('source', '')}")
                for t in card.get("tags") or []:
                    if str(t).strip():
                        tags_set.add(str(t).strip())
                for rid in card.get("related_ids") or []:
                    rid_s = str(rid).strip()
                    if rid_s and rid_s != keep_id and rid_s not in drop_set and rid_s not in merged_related:
                        merged_related.append(rid_s)
            # 对齐 merge_cards_in_place：把反向单边指向任一 drop_id 的卡也计入候选关联
            for cid, card in by_id.items():
                if cid == keep_id or cid in drop_set:
                    continue
                if any(did in (card.get("related_ids") or []) for did in drop_set):
                    if cid not in merged_related:
                        merged_related.append(cid)
            overflow = merged_related[_MAX_RELATED:]
            payload = _redact_payload(
                {
                    "dry_run": True,
                    "keep_id": keep_id,
                    "drop_ids": drop_ids,
                    "examples_count": len(ex_keys),
                    "tags_count": len(tags_set),
                    "related_union_count": len(merged_related),
                    "related_overflow_count": len(overflow),
                    "related_overflow_ids": overflow,
                },
                sensitive=sensitive,
            )
            warn = f" · 警告：超出 12 条上限将截断 {len(overflow)} 条" if overflow else ""
            return _emit(payload, args, f"[dry-run] 合并预览 {keep_id} ← {','.join(drop_ids)}：关联并集 {len(merged_related)}{warn}")

        results = []
        for drop_id in drop_ids:
            results.append(client.post("/api/lexicon/merge", {"keep_id": keep_id, "drop_id": drop_id}))
        if sensitive:
            payload = _redact_payload(
                {"ok": True, "keep_id": keep_id, "merged": len(results), "count": len(results)},
                sensitive=True,
            )
        else:
            payload = {"keep_id": keep_id, "merged": len(results), "results": results}
        return _emit(payload, args, f"已合并 {len(results)} 张重复卡到 {keep_id}")

    if action == "batch-tag":
        if sensitive:
            raise CliError("敏感隔离模式下禁止在命令行明文传入 --tags，请改用 `kikusub lexicon update --file`")
        mode = str(getattr(args, "mode", "add") or "add").strip()
        if mode == "set":
            raise CliError("后端 batch-tag 不支持 mode=set；请改用 `kikusub lexicon update --file <json>` 原地覆盖 tags")
        tags = [t.strip() for t in str(args.tags or "").split(",") if t.strip()]
        body = {
            "ids": [str(x) for x in list(args.ids)],
            "add_tags": tags if mode == "add" else [],
            "remove_tags": tags if mode == "remove" else [],
        }
        payload = client.post("/api/lexicon/batch-tag", body)
        return _emit(payload, args, f"已批量{'加标' if mode == 'add' else '去标'} {len(args.ids)} 张卡片")

    if action == "tags":
        sub_act = str(getattr(args, "tags_action", "") or "").strip()
        if sub_act == "rename":
            if sensitive:
                raise CliError("敏感隔离模式下禁止在命令行明文传入 --from/--to")
            payload = client.post(
                "/api/lexicon/tags/rename",
                {"old_tag": str(args.old_tag), "new_tag": str(args.new_tag)},
            )
            return _emit(payload, args, f"已重命名标签：{args.old_tag} → {args.new_tag}")
        if sub_act == "delete":
            if sensitive:
                raise CliError("敏感隔离模式下禁止在命令行明文传入 --tag")
            payload = client.post("/api/lexicon/tags/delete", {"tag": str(args.tag)})
            return _emit(payload, args, f"已删除标签：{args.tag}")
        if sub_act == "migrate-brackets":
            payload = client.post("/api/lexicon/migrate-bracket-tags", {})
            return _emit(payload, args, "已完成方括号标签迁移")
        raise CliError(f"未知的 lexicon tags 子命令：{sub_act}")

    if action == "family":
        sub_act = str(getattr(args, "family_action", "") or "").strip()
        if sub_act == "tree":
            data = client.get("/api/lexicon/family-tree")
            roots = list(data.get("roots") or [])
            ungrouped = list(data.get("ungrouped") or [])
            if sensitive:
                payload = _redact_payload(
                    {"roots_count": len(roots), "ungrouped_count": len(ungrouped)},
                    sensitive=True,
                )
            else:
                payload = data
            return _emit(payload, args, f"已读取词族树：根卡 {len(roots)} · 未归组 {len(ungrouped)}")
        if sub_act == "suggest":
            data = client.post("/api/lexicon/family-suggestions", {})
            count = int(data.get("count", len(data.get("pairs") or [])))
            clusters_count = len(data.get("clusters") or [])
            if sensitive:
                payload = _redact_payload(
                    {"count": count, "clusters_count": clusters_count},
                    sensitive=True,
                )
            else:
                payload = data
            return _emit(payload, args, f"词族候选：{count} 条（{clusters_count} 簇）")
        if sub_act == "link":
            file_arg = str(getattr(args, "file", "") or "").strip()
            dry_run = bool(getattr(args, "dry_run", False))
            label = str(getattr(args, "label", "") or "").strip()
            link_action = str(getattr(args, "link_action", "parent") or "parent").strip()
            parent_arg = str(getattr(args, "parent", "") or "").strip()
            child_arg = str(getattr(args, "child", "") or "").strip()
            a_arg = str(getattr(args, "a_id", "") or "").strip()
            b_arg = str(getattr(args, "b_id", "") or "").strip()
            children_arg = list(getattr(args, "children", None) or [])
            note_arg = getattr(args, "note", None)
            clear_note = bool(getattr(args, "clear_note", False))

            if note_arg is not None and clear_note:
                raise CliError("--note 与 --clear-note 互斥，请只传其中一个")
            if sensitive and note_arg is not None:
                raise CliError(
                    "敏感隔离模式下禁止在命令行明文传入 --note，"
                    "请改用 `kikusub lexicon family link --file <json>`"
                )
            if file_arg:
                has_single = any(
                    [parent_arg, child_arg, a_arg, b_arg, children_arg, note_arg is not None, clear_note]
                )
                if has_single:
                    raise CliError("--file 不可与 --parent/--child/--a/--b/--children/--note/--clear-note 混用")
                src, ops = _load_ops_file(file_arg)
                res = client.post(
                    "/api/lexicon/family-link/batch",
                    {"ops": ops, "dry_run": dry_run, "label": label},
                    timeout=60,
                )
                summary_payload: dict = {
                    "ok": bool(res.get("ok", True)),
                    "dry_run": bool(res.get("dry_run", dry_run)),
                    "applied": int(res.get("applied", 0)),
                    "counts": res.get("counts") or {},
                    "history": res.get("history") or {},
                    "source": str(src),
                }
                if sensitive:
                    payload = _redact_payload(summary_payload, sensitive=True)
                else:
                    summary_payload["results"] = res.get("results") or []
                    payload = summary_payload
                prefix = "[dry-run] " if dry_run else ""
                return _emit(payload, args, f"{prefix}批量词族关系完成：共 {payload['applied']} 条")

            if dry_run or label:
                raise CliError("--dry-run 与 --label 仅限与 --file 联用（单条模式会直接落盘）")

            parent_id = parent_arg or b_arg
            child_id = child_arg or a_arg
            req_body: dict = {"action": link_action}
            if link_action == "batch":
                if not parent_id or not children_arg:
                    raise CliError("family link --action batch 需要同时传 --parent 与 --children")
                req_body["parent_id"] = parent_id
                req_body["child_ids"] = [str(c).strip() for c in children_arg if str(c).strip()]
            elif link_action == "unparent":
                if not child_id:
                    raise CliError("family link --action unparent 需要传 --child（或 --a）")
                req_body["a_id"] = child_id
                req_body["b_id"] = ""
            else:
                if not parent_id or not child_id:
                    raise CliError(f"family link --action {link_action} 需要同时传 --parent/--child（或 --a/--b）")
                # 注意顺序：后端 link_parent(cards, child_id, parent_id) 对应 a_id=child_id, b_id=parent_id
                req_body["a_id"] = child_id
                req_body["b_id"] = parent_id
            if clear_note:
                req_body["note"] = ""
            elif note_arg is not None:
                req_body["note"] = str(note_arg)

            res = client.post("/api/lexicon/family-link", req_body)
            count = len(res.get("cards") or []) if isinstance(res.get("cards"), list) else int(res.get("count", 0))
            payload = _redact_payload(
                {
                    "ok": bool(res.get("ok", True)),
                    "action": link_action,
                    "count": count,
                    "history": res.get("history") or {},
                },
                sensitive=sensitive,
            )
            return _emit(payload, args, f"已更新词族关系（{link_action}）")
        if sub_act == "ignore":
            left_id = str(args.a_id).strip()
            right_id = str(args.b_id).strip()
            payload = _redact_payload(
                client.post("/api/lexicon/family-ignore", {"left_id": left_id, "right_id": right_id}),
                sensitive=sensitive,
            )
            return _emit(payload, args, f"已忽略词族建议：{left_id} ↔ {right_id}")
        if sub_act == "ignore-all":
            payload = _redact_payload(client.post("/api/lexicon/family-ignore-all", {}), sensitive=sensitive)
            return _emit(payload, args, "已忽略全部词族建议")
        raise CliError(f"未知的 lexicon family 子命令：{sub_act}")

    if action == "near-forms":
        limit = int(getattr(args, "limit", 50) or 50)
        data = client.post("/api/lexicon/near-forms", {"limit": limit}, timeout=60)
        if sensitive:
            items = list(data.get("items") or [])
            payload = _redact_payload({"count": data.get("count", len(items))}, sensitive=True)
        else:
            payload = data
        return _emit(payload, args, f"近形重复候选：{data.get('count', len(data.get('items') or []))} 组")

    if action == "backfill-romaji":
        payload = _redact_payload(client.post("/api/lexicon/backfill-romaji", {}, timeout=60), sensitive=sensitive)
        return _emit(
            payload,
            args,
            f"罗马音回填完成：更新 {payload.get('updated', 0)} 张，缺失 {payload.get('missing', 0)} 张",
        )

    if action == "capture-clip":
        return _cmd_capture_clip(client, args, sensitive=sensitive)

    if action == "review-queue":
        scope = str(getattr(args, "scope", "due") or "due").strip()
        tag = str(getattr(args, "tag", "") or "").strip()
        source = str(getattr(args, "source", "") or "").strip()
        family_id = str(getattr(args, "family_id", "") or "").strip()
        if sensitive and (tag or source):
            raise CliError("敏感隔离模式下禁止在命令行明文传入 --tag 或 --source")
        req_body: dict = {"scope": scope, "limit": int(getattr(args, "limit", 20))}
        if tag:
            req_body["tag"] = tag
        if source:
            req_body["source"] = source
        if family_id:
            req_body["family_id"] = family_id
        data = client.post("/api/lexicon/review/queue", req_body)
        if sensitive:
            payload = {"count": len(data.get("cards") or data.get("items") or []), "mode": "sensitive", "redacted": True}
        else:
            payload = data
        return _emit(payload, args, f"词库复习队列：{len(data.get('cards') or data.get('items') or [])} 张")

    if action == "review-grade":
        raw_grade = str(args.grade).strip().lower()
        grade_int = _GRADE_MAP[raw_grade]
        res = client.post("/api/lexicon/review/grade", {"card_id": str(args.card_id), "grade": grade_int})
        if sensitive:
            payload = _redact_payload(
                {
                    "ok": bool(res.get("ok", True)),
                    "card_id": str(args.card_id),
                    "grade": grade_int,
                    "history": res.get("history") or {},
                },
                sensitive=True,
            )
        else:
            payload = res
        return _emit(payload, args, f"已记录复习评分 {args.card_id} → {grade_int}")

    if action in ("undo", "redo"):
        payload = client.post(f"/api/lexicon/{action}", {})
        return _emit(payload, args, f"词库已{'撤回' if action == 'undo' else '重做'}")

    raise CliError(f"未知的 lexicon 子命令：{action}")


def _cmd_capture_clip(client: Client, args, *, sensitive: bool) -> dict:
    file_arg = str(getattr(args, "file", "") or "").strip()
    no_bind = bool(getattr(args, "no_bind", False))
    items: list[dict] = []
    if file_arg:
        src = Path(file_arg).expanduser()
        if not src.exists():
            raise CliError(f"切条清单 JSON 不存在：{src}")
        try:
            raw = json.loads(src.read_text(encoding="utf-8-sig"))
        except ValueError as exc:
            raise CliError(f"不是合法的切条清单 JSON：{src}（{exc}）") from exc
        if not isinstance(raw, list):
            raise CliError("切条清单 JSON 需为数组")
        items = raw
    else:
        item: dict = {
            "card_id": str(getattr(args, "card_id", "") or "").strip(),
            "example_index": int(getattr(args, "example_index", 0) or 0),
        }
        cue_arg = getattr(args, "cue", None)
        if cue_arg is not None:
            item["cue"] = int(cue_arg)
        else:
            start_arg = getattr(args, "start", None)
            end_arg = getattr(args, "end", None)
            if start_arg is None or end_arg is None:
                raise CliError("capture-clip 单条模式需要 --cue <1-based> 或同时提供 --start 与 --end")
            item["start"] = float(start_arg)
            item["end"] = float(end_arg)
        items = [item]

    need_cues = any(row.get("cue") is not None for row in items if isinstance(row, dict))
    cues = list((client.get("/api/cues") or {}).get("cues") or []) if need_cues else []

    by_id: dict[str, dict] = {}
    media_stem = ""
    if not no_bind:
        existing_cards = list((client.get("/api/lexicon") or {}).get("cards") or [])
        by_id = {str(c.get("id") or ""): c for c in existing_cards if isinstance(c, dict) and c.get("id")}
        try:
            sess = client.get("/api/session") or {}
            m_info = sess.get("media") if isinstance(sess.get("media"), dict) else {}
            raw_name = str(m_info.get("name") or m_info.get("path") or "").strip()
            if raw_name:
                media_stem = Path(raw_name).stem
        except Exception:
            media_stem = ""

    succeeded = 0
    failed: list[dict] = []
    bind_updates: dict[str, dict] = {}
    results: list[dict] = []

    for idx, row in enumerate(items, start=1):
        if not isinstance(row, dict):
            failed.append({"index": idx, "error": "条目不是 JSON 对象"})
            continue
        card_id = str(row.get("card_id") or "").strip()
        example_index = int(row.get("example_index", 0) or 0)
        cue_text = ""
        if row.get("cue") is not None:
            cue_no = int(row["cue"])
            if not (1 <= cue_no <= len(cues)):
                failed.append({"index": idx, "card_id": card_id, "error": f"cue 越界：{cue_no}"})
                continue
            cue_obj = cues[cue_no - 1]
            start = float(cue_obj["start"])
            end = float(cue_obj["end"])
            cue_text = str(cue_obj.get("text") or "")
        else:
            start = float(row["start"])
            end = float(row["end"])

        try:
            clip_res = client.post(
                "/api/lexicon/capture-clip",
                {"card_id": card_id, "start": start, "end": end},
                timeout=60,
            )
        except Exception as exc:
            failed.append({"index": idx, "card_id": card_id, "error": str(exc)})
            continue

        audio_clip = str(clip_res.get("audio_clip") or clip_res.get("filename") or "")
        succeeded += 1
        results.append({"index": idx, "card_id": card_id, "audio_clip": audio_clip})

        if not no_bind and card_id and audio_clip:
            card = bind_updates.get(card_id) or by_id.get(card_id)
            if card is None:
                failed.append({"index": idx, "card_id": card_id, "error": "切条成功但未找到对应卡片 id"})
                continue
            examples = [dict(e) if isinstance(e, dict) else {} for e in (card.get("examples") or [])]
            sec_i = max(0, int(start))
            hms = f"{sec_i // 3600:02d}:{(sec_i % 3600) // 60:02d}:{sec_i % 60:02d}"
            default_source = f"{media_stem} {hms}" if media_stem else ""
            if not examples:
                examples = [{
                    "jp": cue_text,
                    "zh": "",
                    "source": default_source,
                    "cue_start": round(start, 3),
                    "cue_end": round(end, 3),
                    "audio_clip": audio_clip,
                }]
            else:
                target_idx = max(0, min(example_index, len(examples) - 1))
                ex = examples[target_idx]
                ex["audio_clip"] = audio_clip
                if not str(ex.get("source") or "").strip() and default_source:
                    ex["source"] = default_source
                if ex.get("cue_start") is None:
                    ex["cue_start"] = round(start, 3)
                if ex.get("cue_end") is None:
                    ex["cue_end"] = round(end, 3)
            bind_updates[card_id] = {
                "id": card_id,
                "term": str(card.get("term") or ""),
                "examples": examples,
            }

    bound = 0
    if bind_updates:
        client.post("/api/lexicon/cards", {"cards": list(bind_updates.values())}, timeout=60)
        bound = len(bind_updates)

    payload: dict = {
        "succeeded": succeeded,
        "failed": len(failed),
        "bound": bound,
    }
    if not sensitive:
        payload["results"] = results
        if failed:
            payload["errors"] = failed
    else:
        payload.update({"mode": "sensitive", "redacted": True})
    return _emit(payload, args, f"原声切条完成：成功 {succeeded} · 失败 {len(failed)} · 回写卡片 {bound}")
