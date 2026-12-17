"""本机 AnkiConnect（127.0.0.1:8765）可选集成客户端（仅使用标准库）。

设计原则：
1. 纯可选集成：Anki 未启动或未装 AnkiConnect 插件时，返回结构化离线状态，绝不阻塞词库主流程。
2. 零外部依赖：仅用 ``urllib.request`` / ``json`` / ``html``，严守 ``core/`` 边界红线。
3. 复用现有词库卡片结构（``term`` / ``romaji`` / ``meaning`` / ``examples`` / ``note`` / ``tags``）。
"""

from __future__ import annotations

import html
import json
import urllib.error
import urllib.parse
import urllib.request
from typing import Any, Iterable

DEFAULT_ANKI_CONNECT_URL = "http://127.0.0.1:8765"
DEFAULT_TIMEOUT = 3.0
ANKI_CONNECT_VERSION = 6


class AnkiConnectError(RuntimeError):
    """AnkiConnect 调用失败（协议错误、牌组/模板不存在、重复卡片等）。"""


class AnkiConnectUnavailable(AnkiConnectError):
    """本机 Anki 未启动或 AnkiConnect 端口不可达。"""


def _validate_url(url: str) -> str:
    target = (url or DEFAULT_ANKI_CONNECT_URL).strip()
    parsed = urllib.parse.urlparse(target)
    if parsed.scheme not in {"http", "https"} or not parsed.netloc:
        raise AnkiConnectError(f"无效的 AnkiConnect 地址：{target}")
    return target


def invoke(
    action: str,
    params: dict[str, Any] | None = None,
    *,
    url: str = DEFAULT_ANKI_CONNECT_URL,
    timeout: float = DEFAULT_TIMEOUT,
) -> Any:
    """调用本机 AnkiConnect JSON-RPC 接口并返回 ``result`` 字段。"""
    target = _validate_url(url)
    payload = json.dumps(
        {
            "action": action,
            "version": ANKI_CONNECT_VERSION,
            "params": params or {},
        },
        ensure_ascii=False,
    ).encode("utf-8")
    req = urllib.request.Request(
        target,
        data=payload,
        headers={"Content-Type": "application/json"},
        method="POST",
    )
    try:
        with urllib.request.urlopen(req, timeout=float(timeout)) as resp:
            raw = resp.read().decode("utf-8", errors="replace")
    except (urllib.error.URLError, TimeoutError, OSError) as exc:
        raise AnkiConnectUnavailable(
            "无法连接本机 Anki（请确认 Anki 已启动且已安装 AnkiConnect 插件）"
        ) from exc

    try:
        data = json.loads(raw)
    except json.JSONDecodeError as exc:
        raise AnkiConnectUnavailable("AnkiConnect 返回了无效响应") from exc

    if not isinstance(data, dict):
        raise AnkiConnectError("AnkiConnect 响应格式异常")
    err = data.get("error")
    if err:
        raise AnkiConnectError(str(err))
    return data.get("result")


def check_status(
    *,
    url: str = DEFAULT_ANKI_CONNECT_URL,
    timeout: float = DEFAULT_TIMEOUT,
) -> dict[str, Any]:
    """探测本机 AnkiConnect 连通性并拉取牌组与笔记模板列表。"""
    try:
        version = invoke("version", url=url, timeout=timeout)
        decks = invoke("deckNames", url=url, timeout=timeout) or []
        models = invoke("modelNames", url=url, timeout=timeout) or []
        return {
            "connected": True,
            "version": int(version or 0),
            "decks": [str(d) for d in decks if str(d).strip()],
            "models": [str(m) for m in models if str(m).strip()],
            "error": "",
        }
    except AnkiConnectError as exc:
        return {
            "connected": False,
            "version": 0,
            "decks": [],
            "models": [],
            "error": str(exc),
        }


def _card_attr(card: Any, key: str, default: Any = "") -> Any:
    if isinstance(card, dict):
        return card.get(key, default)
    return getattr(card, key, default)


def _format_examples_html(examples: Any) -> str:
    chunks: list[str] = []
    for item in examples or ():
        if not isinstance(item, dict):
            continue
        jp = str(item.get("jp") or "").strip()
        if not jp:
            continue
        zh = str(item.get("zh") or "").strip()
        source = str(item.get("source") or "").strip()
        chunk = f"<div>{html.escape(jp, quote=True)}"
        if source:
            chunk += f"<br><small>{html.escape(source, quote=True)}</small>"
        if zh:
            chunk += f"<br>{html.escape(zh, quote=True)}"
        chunk += "</div>"
        chunks.append(chunk)
    return "".join(chunks)


def card_to_anki_fields(
    card: Any,
    model_fields: list[str] | None = None,
) -> dict[str, str]:
    """将词库卡片映射为 Anki Note 的字段字典，兼容 Basic 与常见多字段模板。"""
    term = str(_card_attr(card, "term", "") or "").strip()
    romaji = str(_card_attr(card, "romaji", "") or "").strip()
    meaning = str(_card_attr(card, "meaning", "") or "").strip()
    note = str(_card_attr(card, "note", "") or "").strip()
    examples_html = _format_examples_html(_card_attr(card, "examples", ()))

    front_html = html.escape(term, quote=True)
    if romaji:
        front_html += f"<br><small>{html.escape(romaji, quote=True)}</small>"

    back_parts: list[str] = []
    if meaning:
        back_parts.append(f"<div>{html.escape(meaning, quote=True)}</div>")
    if examples_html:
        back_parts.append(examples_html)
    if note:
        back_parts.append(f"<div><small>{html.escape(note, quote=True)}</small></div>")
    back_html = "<hr>".join(back_parts) if back_parts else html.escape(term, quote=True)

    if not model_fields:
        return {"Front": front_html, "Back": back_html}

    fields: dict[str, str] = {}
    lower_map = {name.strip().lower(): name for name in model_fields if str(name).strip()}

    def _assign_first(candidates: tuple[str, ...], value: str) -> bool:
        for key in candidates:
            actual = lower_map.get(key)
            if actual and actual not in fields:
                fields[actual] = value
                return True
        return False

    has_structured = any(
        k in lower_map
        for k in ("term", "word", "expression", "vocab", "romaji", "reading", "meaning", "definition", "examples")
    )
    if has_structured:
        _assign_first(("term", "word", "expression", "vocab", "front", "正面"), html.escape(term, quote=True))
        _assign_first(("romaji", "reading", "furigana", "pronunciation"), html.escape(romaji, quote=True))
        _assign_first(("meaning", "definition", "translation", "back", "背面"), html.escape(meaning, quote=True))
        _assign_first(("examples", "example", "sentence", "sentences"), examples_html)
        _assign_first(("note", "notes", "remark"), html.escape(note, quote=True))
    else:
        _assign_first(("front", "正面", "question"), front_html)
        _assign_first(("back", "背面", "answer"), back_html)

    if not fields and model_fields:
        fields[model_fields[0]] = front_html
        if len(model_fields) > 1:
            fields[model_fields[1]] = back_html

    return fields


def _sanitize_tags(card: Any) -> list[str]:
    raw_tags = _card_attr(card, "tags", ()) or ()
    tags: list[str] = []
    for tag in raw_tags:
        clean = "".join(ch for ch in str(tag) if not ch.isspace())
        if clean and clean not in tags:
            tags.append(clean)
    if "kikusub" not in tags:
        tags.append("kikusub")
    return tags


def push_cards(
    cards: Iterable[Any],
    *,
    deck_name: str,
    model_name: str = "Basic",
    url: str = DEFAULT_ANKI_CONNECT_URL,
    allow_duplicate: bool = False,
    timeout: float = DEFAULT_TIMEOUT,
) -> dict[str, Any]:
    """将词库卡片批量推送到本机 Anki 指定牌组。"""
    deck = str(deck_name or "").strip()
    if not deck:
        raise AnkiConnectError("请指定目标 Anki 牌组名称")
    model = str(model_name or "Basic").strip() or "Basic"

    card_list = list(cards or ())
    if not card_list:
        return {"ok": True, "total": 0, "added": 0, "skipped": 0, "failed": []}

    model_fields: list[str] | None = None
    try:
        raw_fields = invoke(
            "modelFieldNames",
            {"modelName": model},
            url=url,
            timeout=timeout,
        )
        if isinstance(raw_fields, list) and raw_fields:
            model_fields = [str(f) for f in raw_fields]
    except AnkiConnectUnavailable:
        raise
    except AnkiConnectError:
        model_fields = None

    added = 0
    skipped = 0
    failed: list[dict[str, str]] = []

    for card in card_list:
        card_id = str(_card_attr(card, "id", "") or "")
        term = str(_card_attr(card, "term", "") or "")
        fields = card_to_anki_fields(card, model_fields=model_fields)
        note_payload = {
            "note": {
                "deckName": deck,
                "modelName": model,
                "fields": fields,
                "options": {"allowDuplicate": bool(allow_duplicate)},
                "tags": _sanitize_tags(card),
            }
        }
        try:
            invoke("addNote", note_payload, url=url, timeout=timeout)
            added += 1
        except AnkiConnectUnavailable:
            raise
        except AnkiConnectError as exc:
            msg = str(exc)
            if "duplicate" in msg.lower():
                skipped += 1
            else:
                failed.append({"id": card_id, "term": term, "error": msg})

    return {
        "ok": True,
        "total": len(card_list),
        "added": added,
        "skipped": skipped,
        "failed": failed,
    }


__all__ = [
    "ANKI_CONNECT_VERSION",
    "AnkiConnectError",
    "AnkiConnectUnavailable",
    "DEFAULT_ANKI_CONNECT_URL",
    "DEFAULT_TIMEOUT",
    "card_to_anki_fields",
    "check_status",
    "invoke",
    "push_cards",
]
