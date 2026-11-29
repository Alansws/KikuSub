"""项目级专名词表 / 术语表：数据结构、归一化、边车落盘与提示词注入。

按当前媒体身份（路径 + 大小 + mtime）隔离保存：
``{output_dir}/glossary/{stem}.{指纹}.glossary.json``；
未绑定媒体时落到 ``{output_dir}/glossary/default.glossary.json``。

同一套词表同时服务「锁轴润色」「重排润色」与「双语翻译」：
- 手动通道：在 `/api/ai/prompt` 与 `/api/ai/reshape/prompt` 生成的提示词末尾自动附带术语约束；
- 自动 API：在 `core.ai_polish` 与 `core.ai_translate` 里注入用户词表，且用户词表优先级高于自动抽取。
"""

from __future__ import annotations

import hashlib
import json
import logging
import re
from dataclasses import dataclass
from pathlib import Path
from typing import Iterable

from .textio import write_text_atomic

log = logging.getLogger(__name__)

GLOSSARY_VERSION = 1
MAX_ENTRIES = 200
MAX_TERM = 60
MAX_NOTE = 120

_SEP_RE = re.compile(r"\s*(?:->|→|\t|：|:|=)\s*")


@dataclass
class GlossaryEntry:
    """一条专名词条：`src` 原文 → `dst` 指定写法或译法。"""

    src: str
    dst: str
    note: str = ""

    def to_dict(self) -> dict:
        return {"src": self.src, "dst": self.dst, "note": self.note}

    @classmethod
    def from_mapping(cls, raw: dict | "GlossaryEntry") -> "GlossaryEntry":
        if isinstance(raw, GlossaryEntry):
            return cls(
                src=str(raw.src or "").strip()[:MAX_TERM],
                dst=str(raw.dst or "").strip()[:MAX_TERM],
                note=str(raw.note or "").strip()[:MAX_NOTE],
            )
        data = raw or {}
        src = str(data.get("src") or data.get("source") or "").strip()[:MAX_TERM]
        dst = str(data.get("dst") or data.get("target") or "").strip()[:MAX_TERM]
        note = str(data.get("note") or "").strip()[:MAX_NOTE]
        return cls(src=src, dst=dst, note=note)


def _identity(media_path: str | Path) -> str:
    path = Path(str(media_path or "")).expanduser()
    try:
        resolved = path.resolve()
    except OSError:
        resolved = path
    try:
        stat = resolved.stat()
        fingerprint = f"{resolved}|{stat.st_size}|{int(stat.st_mtime_ns)}"
    except OSError:
        fingerprint = str(resolved)
    return hashlib.sha1(fingerprint.encode("utf-8")).hexdigest()[:16]


def store_path(output_dir: str | Path, media_path: str | Path = "") -> Path:
    """词表边车：`{output_dir}/glossary/{stem}.{指纹}.glossary.json`。"""
    raw = str(media_path or "").strip()
    base_dir = Path(output_dir) / "glossary"
    if not raw:
        return base_dir / "default.glossary.json"
    stem = Path(raw).stem or "media"
    return base_dir / f"{stem}.{_identity(raw)}.glossary.json"


def normalize_entries(raw: Iterable[dict | GlossaryEntry]) -> list[GlossaryEntry]:
    """清洗、去重（后写入覆盖同 `src` 前项）并限制上限。"""
    deduped: dict[str, GlossaryEntry] = {}
    for item in raw or ():
        entry = GlossaryEntry.from_mapping(item)
        if not entry.src or not entry.dst:
            continue
        if entry.src in deduped:
            # 保留既有位置但更新值
            deduped[entry.src] = entry
        elif len(deduped) < MAX_ENTRIES:
            deduped[entry.src] = entry
    return list(deduped.values())


def load_glossary(output_dir: str | Path, media_path: str | Path = "") -> list[GlossaryEntry]:
    """读取项目词表；不存在或损坏时返回空列表。"""
    path = store_path(output_dir, media_path)
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return []
    raw_entries = data.get("entries") if isinstance(data, dict) else data
    if not isinstance(raw_entries, list):
        return []
    return normalize_entries(raw_entries)


def save_glossary(
    output_dir: str | Path,
    media_path: str | Path,
    entries: Iterable[dict | GlossaryEntry],
) -> Path:
    """原子落盘项目词表；空列表也写回可读 JSON 以便显式清空。"""
    path = store_path(output_dir, media_path)
    path.parent.mkdir(parents=True, exist_ok=True)
    normalized = normalize_entries(entries)
    payload = {
        "version": GLOSSARY_VERSION,
        "media_path": str(media_path or ""),
        "entries": [entry.to_dict() for entry in normalized],
    }
    write_text_atomic(path, json.dumps(payload, ensure_ascii=False, indent=2) + "\n")
    return path


def parse_bulk_text(text: str) -> list[GlossaryEntry]:
    """从多行文本解析词条：支持 `->` / `→` / `=` / `:` / `：` / Tab 分隔。"""
    parsed: list[GlossaryEntry] = []
    for raw_line in str(text or "").splitlines():
        line = raw_line.strip()
        if not line or line.startswith("#") or line.startswith("//"):
            continue
        note = ""
        if "\t" in line:
            parts = [part.strip() for part in line.split("\t") if part.strip()]
            if len(parts) < 2:
                continue
            src, dst = parts[0], parts[1]
            if len(parts) >= 3:
                note = " ".join(parts[2:])
        else:
            match = _SEP_RE.split(line, maxsplit=1)
            if len(match) < 2:
                continue
            src, rest = match[0].strip(), match[1].strip()
            if " | " in rest:
                dst, note = [seg.strip() for seg in rest.split(" | ", 1)]
            elif " #" in rest:
                dst, note = [seg.strip() for seg in rest.split(" #", 1)]
            else:
                dst = rest
        if src and dst:
            parsed.append(GlossaryEntry(src=src[:MAX_TERM], dst=dst[:MAX_TERM], note=note[:MAX_NOTE]))
    return normalize_entries(parsed)


def format_prompt_block(
    entries: Iterable[GlossaryEntry | dict],
    *,
    kind: str = "translate",
) -> str:
    """格式化为追加到手动提示词末尾的专名词表约束块；空词表返回空串。"""
    normalized = normalize_entries(entries)
    if not normalized:
        return ""
    header = (
        "【专名词表（译文必须严格统一）】"
        if kind == "translate"
        else "【专名词表（人名与术语必须按以下写法统一）】"
    )
    lines = [header]
    for entry in normalized:
        item = f"- {entry.src} → {entry.dst}"
        if entry.note:
            item += f"（{entry.note}）"
        lines.append(item)
    return "\n".join(lines)


def _prompt_item(entry: GlossaryEntry) -> dict:
    item = {"src": entry.src, "dst": entry.dst}
    if entry.note:
        item["note"] = entry.note
    return item


def merge_glossaries(
    user_entries: Iterable[dict | GlossaryEntry] | None,
    auto_entries: Iterable[dict | GlossaryEntry] | None,
) -> list[dict]:
    """合并用户词表与自动抽取词表；用户词条优先且覆盖同 `src` 自动词条。"""
    merged: dict[str, dict] = {}
    for item in normalize_entries(user_entries or ()):
        merged[item.src] = _prompt_item(item)
    for item in normalize_entries(auto_entries or ()):
        if item.src not in merged and len(merged) < MAX_ENTRIES:
            merged[item.src] = _prompt_item(item)
    return list(merged.values())
