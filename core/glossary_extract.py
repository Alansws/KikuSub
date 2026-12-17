"""双模式 AI 专名提取器（自动 API + 外部手动）。

两条通道共用同一套候选结构与宽容解析器：
- **外部手动**：``build_extract_prompt()`` 生成可一键复制的提示词，用户在任意网页端
  大模型跑完后把结果粘回 ``parse_extract_reply()``；
- **自动 API**：``extract_entities_via_api()`` 复用 :func:`core.ai_client.chat_json`
  （短片单次提取，长片按字符分块提取后本地归并去重）。
"""

from __future__ import annotations

import json
import re
from typing import Any, Iterable, Sequence

from . import ai_client
from .glossary import KINDS, MAX_ALIASES, MAX_NOTE, MAX_READING, MAX_TERM, _clean
from .glossary_scan import _pair_by_time

_THINK_RE = re.compile(r"<think>.*?</think>", re.DOTALL | re.IGNORECASE)
_FENCE_RE = re.compile(r"```(?:json|markdown|md|text)?\s*(.*?)```", re.DOTALL | re.IGNORECASE)
_ARROW_RE = re.compile(r"^\s*(?:[-*•]\s*)?(.+?)\s*(?:->|→|=>|：|:)\s*(.+?)\s*$")
_TABLE_SEP_RE = re.compile(r"^\s*\|?\s*:?-{2,}:?\s*(?:\|\s*:?-{2,}:?\s*)+\|?\s*$")

SINGLE_CALL_MAX_CHARS = 16000
CHUNK_MAX_CHARS = 12000

_SYSTEM_PROMPT = (
    "你是专业的日语影视/动画/广播剧字幕专名提取助手。"
    "你的任务是从字幕台词中提取需要统一译名或纠正 ASR 错听的专有名词"
    "（角色人名、地名、作品专有术语），严禁提取普通名词、动词、形容词或语法短语。"
)


def _format_cue_lines(
    cues: Sequence[dict],
    alt_cues: Sequence[dict] | None = None,
    *,
    max_chars: int = 18000,
) -> tuple[list[str], int, bool]:
    """将台词整理为紧凑带序号文本，并在不超过 ``max_chars`` 时附带差异副稿。"""
    pairs = _pair_by_time(cues, alt_cues)
    lines: list[str] = []
    used_chars = 0
    truncated = False
    cue_count = 0

    for pos, (cue, alt) in enumerate(pairs):
        text = str((cue or {}).get("text") or "").strip()
        if not text:
            continue
        index = int((cue or {}).get("index") or pos + 1)
        line = f"#{index} {text}"
        alt_text = str((alt or {}).get("text") or "").strip()
        if alt_text and alt_text != text:
            line += f"  [副稿: {alt_text}]"
        projected = used_chars + len(line) + 1
        if projected > max_chars and lines:
            truncated = True
            break
        lines.append(line)
        used_chars = projected
        cue_count += 1

    return lines, cue_count, truncated


def build_extract_prompt(
    cues: Sequence[dict],
    *,
    alt_cues: Sequence[dict] | None = None,
    existing: Iterable[dict | Any] | None = None,
    max_chars: int = 18000,
) -> dict:
    """构建可供用户复制到外部网页端大模型的专名提取提示词。"""
    lines, cue_count, truncated = _format_cue_lines(cues, alt_cues, max_chars=max_chars)
    existing_names: list[str] = []
    for item in existing or ():
        name = _clean(
            item.get("canonical") if isinstance(item, dict) else getattr(item, "canonical", ""),
            MAX_TERM,
        )
        if name and name not in existing_names:
            existing_names.append(name)

    existing_block = ""
    if existing_names:
        existing_block = (
            "\n已收录专名（请勿重复提取，除非补充新的错写 aliases）："
            + "、".join(existing_names[:60])
            + "\n"
        )

    prompt = (
        f"{_SYSTEM_PROMPT}\n\n"
        "请阅读以下日语字幕台词，提取其中的专有名词（人名、地名、核心术语）。\n"
        "要求：\n"
        "1. 只提取真正的专有名词，严禁输出普通名词、常见称谓（如 お兄さん/先生 单独出现）或语法短语。\n"
        "2. 若台词或 [副稿] 中出现同音错写（如 カンナ 被听成 甘夏 / 栞菜），请把错写收入 aliases。\n"
        "3. 只输出严格 JSON 数组，不要输出解释或多余文字，格式如下：\n"
        '[{"canonical": "雪野", "reading": "yukino", "target": "雪野", '
        '"aliases": ["雪乃", "由乃"], "kind": "person", "note": "女主角，古文老师"}]\n'
        "字段说明：canonical=原文规范写法，reading=罗马音或假名读音，target=中文译名，"
        "aliases=ASR 常见错写列表，kind=person|place|term|other，note=简短备注。\n"
        f"{existing_block}\n"
        "【字幕台词】\n"
        + ("\n".join(lines) if lines else "（当前无台词）")
    )
    return {
        "prompt": prompt,
        "cue_count": cue_count,
        "truncated": truncated,
    }


def _strip_wrappers(raw_text: str) -> str:
    text = _THINK_RE.sub("", str(raw_text or "")).strip()
    fence = _FENCE_RE.search(text)
    if fence:
        return fence.group(1).strip()
    return text


def _normalize_candidate(
    raw: dict,
    existing_set: set[str],
) -> dict | None:
    canonical = _clean(
        raw.get("canonical") or raw.get("src") or raw.get("source") or raw.get("name"),
        MAX_TERM,
    )
    if not canonical:
        return None
    kind = str(raw.get("kind") or "person").strip().lower()
    if kind not in KINDS:
        kind = "other"
    reading = _clean(raw.get("reading") or raw.get("kana") or raw.get("romaji"), MAX_READING)
    target = _clean(raw.get("target") or raw.get("dst") or raw.get("translation"), MAX_TERM)
    note = _clean(raw.get("note") or raw.get("desc"), MAX_NOTE)

    raw_aliases = raw.get("aliases")
    aliases: list[str] = []
    if isinstance(raw_aliases, (list, tuple)):
        for item in raw_aliases:
            cleaned = _clean(item, MAX_TERM)
            if cleaned and cleaned != canonical and cleaned not in aliases:
                aliases.append(cleaned)
    elif isinstance(raw_aliases, str):
        for item in re.split(r"[,，、/|]+", raw_aliases):
            cleaned = _clean(item, MAX_TERM)
            if cleaned and cleaned != canonical and cleaned not in aliases:
                aliases.append(cleaned)

    return {
        "canonical": canonical,
        "reading": reading,
        "target": target,
        "aliases": aliases[:MAX_ALIASES],
        "kind": kind,
        "note": note,
        "already_exists": canonical in existing_set,
    }


def _try_parse_json(text: str) -> list[dict] | None:
    candidates = [text]
    start_arr = text.find("[")
    end_arr = text.rfind("]")
    if start_arr >= 0 and end_arr > start_arr:
        candidates.append(text[start_arr : end_arr + 1])
    start_obj = text.find("{")
    end_obj = text.rfind("}")
    if start_obj >= 0 and end_obj > start_obj:
        candidates.append(text[start_obj : end_obj + 1])

    for snippet in candidates:
        try:
            parsed = json.loads(snippet)
        except ValueError:
            continue
        if isinstance(parsed, list):
            return [item for item in parsed if isinstance(item, dict)]
        if isinstance(parsed, dict):
            for key in ("entities", "items", "glossary", "results"):
                val = parsed.get(key)
                if isinstance(val, list):
                    return [item for item in val if isinstance(item, dict)]
    return None


def _try_parse_markdown_table(text: str) -> list[dict]:
    rows: list[dict] = []
    lines = [line.strip() for line in text.splitlines() if "|" in line]
    if len(lines) < 2:
        return rows

    headers: list[str] = []
    for line in lines:
        if _TABLE_SEP_RE.match(line):
            continue
        cells = [cell.strip() for cell in line.strip("|").split("|")]
        if not headers:
            lowered = [c.lower() for c in cells]
            if any(k in "".join(lowered) for k in ("原文", "canonical", "原名", "译名", "target", "读音")):
                headers = lowered
                continue
        if not any(cells):
            continue
        if headers:
            row: dict[str, str] = {}
            for idx, cell in enumerate(cells):
                if idx >= len(headers):
                    break
                h = headers[idx]
                if any(k in h for k in ("原文", "原名", "canonical", "src")):
                    row["canonical"] = cell
                elif any(k in h for k in ("译名", "中文", "target", "dst")):
                    row["target"] = cell
                elif any(k in h for k in ("读音", "假名", "罗马", "reading")):
                    row["reading"] = cell
                elif any(k in h for k in ("别名", "错写", "alias")):
                    row["aliases"] = cell
                elif any(k in h for k in ("类型", "分类", "kind")):
                    row["kind"] = cell
                elif any(k in h for k in ("备注", "说明", "note")):
                    row["note"] = cell
            if row.get("canonical"):
                rows.append(row)
        elif len(cells) >= 2:
            rows.append(
                {
                    "canonical": cells[0],
                    "target": cells[1],
                    "reading": cells[2] if len(cells) >= 3 else "",
                    "aliases": cells[3] if len(cells) >= 4 else "",
                    "note": cells[4] if len(cells) >= 5 else "",
                }
            )
    return rows


def _try_parse_arrow_lines(text: str) -> list[dict]:
    rows: list[dict] = []
    for line in text.splitlines():
        match = _ARROW_RE.match(line)
        if not match:
            continue
        left, right = match.group(1).strip(), match.group(2).strip()
        if not left or not right or left.startswith("#"):
            continue
        note = ""
        if " | " in right:
            right, note = [seg.strip() for seg in right.split(" | ", 1)]
        rows.append({"canonical": left, "target": right, "note": note})
    return rows


def _merge_candidates(items: Iterable[dict], existing_set: set[str]) -> list[dict]:
    by_canonical: dict[str, dict] = {}
    for raw in items:
        norm = _normalize_candidate(raw, existing_set)
        if norm is None:
            continue
        key = norm["canonical"]
        prev = by_canonical.get(key)
        if prev is None:
            by_canonical[key] = norm
            continue
        prev["aliases"] = list(dict.fromkeys([*prev["aliases"], *norm["aliases"]]))[:MAX_ALIASES]
        if not prev["target"] and norm["target"]:
            prev["target"] = norm["target"]
        if not prev["reading"] and norm["reading"]:
            prev["reading"] = norm["reading"]
        if not prev["note"] and norm["note"]:
            prev["note"] = norm["note"]
    return list(by_canonical.values())


def parse_extract_reply(
    raw_text: str,
    *,
    existing_canonicals: set[str] | None = None,
) -> list[dict]:
    """宽容解析外部或 API 模型回复（JSON / Markdown 表格 / 箭头行），清洗并去重。"""
    existing_set = {str(item or "").strip() for item in (existing_canonicals or set()) if str(item or "").strip()}
    cleaned = _strip_wrappers(raw_text)
    if not cleaned:
        return []

    raw_items = _try_parse_json(cleaned)
    if raw_items is None:
        raw_items = _try_parse_markdown_table(cleaned)
    if not raw_items:
        raw_items = _try_parse_arrow_lines(cleaned)
    return _merge_candidates(raw_items, existing_set)


def _chunk_cues(cues: Sequence[dict], max_chars: int = CHUNK_MAX_CHARS) -> list[list[dict]]:
    chunks: list[list[dict]] = []
    current: list[dict] = []
    chars = 0
    for cue in cues:
        text = str((cue or {}).get("text") or "")
        step = len(text) + 12
        if current and chars + step > max_chars:
            chunks.append(current)
            current = [cue]
            chars = step
        else:
            current.append(cue)
            chars += step
    if current:
        chunks.append(current)
    return chunks


def extract_entities_via_api(
    cfg: ai_client.AiConfig,
    cues: Sequence[dict],
    *,
    alt_cues: Sequence[dict] | None = None,
    existing: Iterable[dict | Any] | None = None,
    cancel: Any = None,
) -> list[dict]:
    """通过已配置的 OpenAI 兼容接口提取专名候选（长片自动分块后本地归并）。"""
    cue_list = [dict(c) for c in (cues or ())]
    if not cue_list:
        return []

    existing_set = {
        _clean(item.get("canonical") if isinstance(item, dict) else getattr(item, "canonical", ""), MAX_TERM)
        for item in (existing or ())
    }
    existing_set.discard("")

    total_chars = sum(len(str(c.get("text") or "")) for c in cue_list)
    chunks = [cue_list] if total_chars <= SINGLE_CALL_MAX_CHARS else _chunk_cues(cue_list)

    collected: list[dict] = []
    for chunk in chunks:
        if cancel is not None and getattr(cancel, "is_set", lambda: False)():
            break
        built = build_extract_prompt(
            chunk,
            alt_cues=alt_cues,
            existing=existing,
            max_chars=SINGLE_CALL_MAX_CHARS,
        )
        user_msg = (
            built["prompt"]
            + '\n\n请以 JSON 对象返回：{"entities": [...]}'
        )
        result = ai_client.chat_json(
            cfg,
            [
                {"role": "system", "content": _SYSTEM_PROMPT},
                {"role": "user", "content": user_msg},
            ],
            temperature=0.1,
            cancel=cancel,
        )
        raw_entities = result.get("entities") if isinstance(result, dict) else result
        if isinstance(raw_entities, list):
            collected.extend(item for item in raw_entities if isinstance(item, dict))

    return _merge_candidates(collected, existing_set)
