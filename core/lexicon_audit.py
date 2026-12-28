"""个人词库全库体检纯函数（零 FastAPI / UI 依赖）。

供 `GET /api/lexicon/audit` 与 `kikusub lexicon audit|stats` 复用，把
「缺字段 / 残余方括号标签 / 关系完整性 / 满 12 条上限 / 近形重复 / 词族建议 / 孤儿音频」
一次性汇总成结构化报告。
"""

from __future__ import annotations

import re
from typing import Any, Iterable

from . import lexicon_family, lexicon_ops

#: 严格对齐 `core/lexicon_ops.py::migrate_bracket_tags` 的正则与扫描范围（仅查 meaning）。
BRACKET_TAG_RE = re.compile(r"【([^【】]{1,32})】")


def _has_audio_clip(card: Any) -> bool:
    for example in getattr(card, "examples", None) or ():
        if isinstance(example, dict) and str(example.get("audio_clip") or "").strip():
            return True
    return False


def audit_lexicon(
    cards: Iterable[Any],
    ignored_pairs: Iterable[str] | None = None,
    *,
    audio_stats: dict[str, Any] | None = None,
    near_form_limit: int = 50,
    include_suggestions: bool = True,
) -> dict[str, Any]:
    """执行全库健康与关系完整性体检（纯函数，不碰磁盘与锁）。

    注意：不将带汉字词条的空 `reading` 记为缺漏异常（`core/lexicon.py::_fill_romaji`
    刻意留空汉字词条的 `reading`，避免误导 Agent 编造读音）。
    """
    pool = list(cards or ())
    index = {card.id: card for card in pool}
    base_stats = lexicon_ops.lexicon_stats(pool)

    missing_meaning_ids: list[str] = []
    missing_romaji_ids: list[str] = []
    missing_examples_ids: list[str] = []
    bracket_tag_ids: list[str] = []
    maxed_related_ids: list[str] = []

    missing_audio_clip = 0
    with_parent = 0
    with_related = 0
    with_relation_notes = 0
    untagged_cards = 0
    kind_counts: dict[str, int] = {}
    tag_counts: dict[str, int] = {}

    asymmetric_related: list[dict[str, str]] = []
    dangling_related: list[dict[str, str]] = []
    dangling_parent: list[dict[str, str]] = []
    orphan_relation_notes: list[dict[str, str]] = []
    asymmetric_relation_notes: list[dict[str, str]] = []
    seen_asym_note_pairs: set[str] = set()

    for card in pool:
        cid = str(getattr(card, "id", "") or "")
        meaning = str(getattr(card, "meaning", "") or "")
        if not meaning.strip():
            missing_meaning_ids.append(cid)
        elif BRACKET_TAG_RE.search(meaning):
            bracket_tag_ids.append(cid)

        if not str(getattr(card, "romaji", "") or "").strip():
            missing_romaji_ids.append(cid)

        examples = list(getattr(card, "examples", None) or ())
        if not examples:
            missing_examples_ids.append(cid)
        if not _has_audio_clip(card):
            missing_audio_clip += 1

        kind = str(getattr(card, "kind", "") or "chunk").strip() or "chunk"
        kind_counts[kind] = kind_counts.get(kind, 0) + 1

        tags = [str(t).strip() for t in (getattr(card, "tags", None) or ()) if str(t).strip()]
        if not tags:
            untagged_cards += 1
        for tag in tags:
            tag_counts[tag] = tag_counts.get(tag, 0) + 1

        parent_id = str(getattr(card, "parent_id", "") or "").strip()
        if parent_id:
            with_parent += 1
            if parent_id == cid or parent_id not in index:
                dangling_parent.append({"card_id": cid, "missing_parent_id": parent_id})

        related_ids = list(getattr(card, "related_ids", None) or ())
        if related_ids:
            with_related += 1
        if len(related_ids) >= lexicon_family.MAX_RELATED:
            maxed_related_ids.append(cid)

        notes = getattr(card, "relation_notes", None) or {}
        if not isinstance(notes, dict):
            notes = {}
        if notes:
            with_relation_notes += 1

        related_set = set(related_ids)
        for rid in related_ids:
            if rid == cid or rid not in index:
                dangling_related.append({"card_id": cid, "missing_id": rid})
                continue
            other = index[rid]
            other_rel = list(getattr(other, "related_ids", None) or ())
            if cid not in other_rel:
                asymmetric_related.append({"from_id": cid, "to_id": rid})
                continue
            other_notes = getattr(other, "relation_notes", None) or {}
            if not isinstance(other_notes, dict):
                other_notes = {}
            pk = lexicon_family.pair_key(cid, rid)
            if pk not in seen_asym_note_pairs:
                my_note = str(notes.get(rid, "") or "").strip()
                their_note = str(other_notes.get(cid, "") or "").strip()
                if my_note != their_note:
                    seen_asym_note_pairs.add(pk)
                    a_id, b_id = sorted([cid, rid])
                    asymmetric_relation_notes.append({"a_id": a_id, "b_id": b_id})

        for note_key in notes:
            if note_key not in related_set:
                orphan_relation_notes.append({"card_id": cid, "orphan_key": str(note_key)})

    near_forms: list[dict[str, Any]] = []
    if near_form_limit > 0:
        near_forms = lexicon_ops.near_form_candidates(pool, limit=near_form_limit)

    suggestion_count = 0
    suggestion_clusters = 0
    if include_suggestions:
        sug = lexicon_family.discover_family_suggestions(pool, ignored_pairs or ())
        suggestion_count = int(sug.get("count", len(sug.get("pairs") or ())))
        suggestion_clusters = len(sug.get("clusters") or ())

    healthy = not (
        asymmetric_related
        or dangling_related
        or dangling_parent
        or orphan_relation_notes
        or asymmetric_relation_notes
    )

    tags_sorted = [
        {"tag": tag, "count": count}
        for tag, count in sorted(tag_counts.items(), key=lambda row: (-row[1], row[0]))
    ]

    audio = dict(audio_stats) if isinstance(audio_stats, dict) else {
        "clips": 0,
        "total_bytes": 0,
        "referenced": 0,
        "orphans": 0,
    }

    return {
        "summary": {
            "total": base_stats["total"],
            "with_meaning": base_stats["with_meaning"],
            "missing_meaning": base_stats["missing_meaning"],
            "missing_romaji": len(missing_romaji_ids),
            "missing_examples": len(missing_examples_ids),
            "missing_audio_clip": missing_audio_clip,
            "with_parent": with_parent,
            "with_related": with_related,
            "with_relation_notes": with_relation_notes,
            "maxed_related": len(maxed_related_ids),
            "untagged_cards": untagged_cards,
            "bracket_tag_cards": len(bracket_tag_ids),
            "kind_counts": kind_counts,
            "sources_count": base_stats["sources_count"],
            "encounters_total": base_stats["encounters_total"],
            "repeated": base_stats["repeated"],
        },
        "integrity": {
            "asymmetric_related": asymmetric_related,
            "dangling_related": dangling_related,
            "dangling_parent": dangling_parent,
            "orphan_relation_notes": orphan_relation_notes,
            "asymmetric_relation_notes": asymmetric_relation_notes,
            "healthy": healthy,
        },
        "issues": {
            "missing_meaning_ids": missing_meaning_ids,
            "missing_romaji_ids": missing_romaji_ids,
            "missing_examples_ids": missing_examples_ids,
            "bracket_tag_ids": bracket_tag_ids,
            "maxed_related_ids": maxed_related_ids,
            "near_form_count": len(near_forms),
            "near_forms": near_forms,
            "family_suggestion_count": suggestion_count,
            "family_suggestion_clusters": suggestion_clusters,
        },
        "tags": tags_sorted,
        "top_sources": base_stats["top_sources"],
        "audio": audio,
    }


__all__ = ["BRACKET_TAG_RE", "audit_lexicon"]
