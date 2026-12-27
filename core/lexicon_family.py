"""词族树、双向关联与零联网本地词族发现（2026-12-15）。

纯函数 + 显式传卡列表；持锁与写盘由调用方（routes）负责。算法三类：

1. containment —— 折叠后短词是长词真子串（有效长度 ≥2），建议挂成母卡 → 子卡；
2. stem —— 共享 ≥2 字前缀 / 叠词关系（まだ ↔ まだまだ）；
3. near_duplicate —— 高编辑距离相似度且非长派生，优先建议「合并」。
"""

from __future__ import annotations

from typing import Any, Iterable

from . import lexicon_ops

MIN_CONTAIN_LEN = 2
MAX_RELATED = 12
MAX_RELATION_NOTE = 80
MAX_RELATION_NOTES = 12


def normalize_relation_notes(raw: Any) -> dict[str, str]:
    """归一化自由关系备注映射：只收非空字符串键值，裁剪 64/80，最多 12 条。"""
    if not isinstance(raw, dict):
        return {}
    out: dict[str, str] = {}
    for raw_key, raw_value in raw.items():
        if not isinstance(raw_key, str) or not isinstance(raw_value, str):
            continue
        key = raw_key.strip()[:64]
        value = raw_value.strip()[:MAX_RELATION_NOTE]
        if not key or not value:
            continue
        out[key] = value
        if len(out) >= MAX_RELATION_NOTES:
            break
    return out


def pair_key(left_id: str, right_id: str) -> str:
    a, b = sorted([str(left_id), str(right_id)])
    return f"{a}|{b}"


class FamilyError(ValueError):
    """关系操作被拒绝（找不到卡 / 自指 / 成环）。"""


def _by_id(cards: Iterable[Any]) -> dict[str, Any]:
    return {card.id: card for card in cards or ()}


def _fold(term: str) -> str:
    return lexicon_ops.fold_key(term)


def find_cycle(cards: Iterable[Any], child_id: str, parent_id: str) -> bool:
    """把 child 挂到 parent 下是否会成环（parent 是 child 自己或其后代）。"""
    if child_id == parent_id:
        return True
    index = _by_id(cards)
    current = parent_id
    seen: set[str] = set()
    while current and current not in seen:
        if current == child_id:
            return True
        seen.add(current)
        row = index.get(current)
        current = str(getattr(row, "parent_id", "") or "") if row else ""
    return False


def link_parent(cards: list[Any], child_id: str, parent_id: str) -> dict:
    """设 / 改 / 解绑母卡（parent_id 为空 = 解绑）；含自指与防环。"""
    index = _by_id(cards)
    if child_id not in index:
        raise FamilyError(f"找不到子卡：{child_id}")
    parent = str(parent_id or "").strip()
    if parent:
        if parent not in index:
            raise FamilyError(f"找不到母卡：{parent}")
        if find_cycle(cards, child_id, parent):
            raise FamilyError("不能把词条挂到自己或自己的衍生词下")
    index[child_id].parent_id = parent
    return {"child_id": child_id, "parent_id": parent}


def link_related(
    cards: list[Any],
    a_id: str,
    b_id: str,
    remove: bool = False,
    note: str | None = None,
) -> dict:
    """双向维护 related_ids 与可选自由关系备注 relation_notes；解绑时两边都去掉。"""
    index = _by_id(cards)
    if a_id not in index or b_id not in index:
        raise FamilyError("找不到要关联的词条")
    if a_id == b_id:
        raise FamilyError("不能把词条关联到自己")
    a, b = index[a_id], index[b_id]
    a_notes = getattr(a, "relation_notes", None)
    if not isinstance(a_notes, dict):
        a_notes = {}
        a.relation_notes = a_notes
    b_notes = getattr(b, "relation_notes", None)
    if not isinstance(b_notes, dict):
        b_notes = {}
        b.relation_notes = b_notes
    if remove:
        a.related_ids = [x for x in (a.related_ids or []) if x != b_id]
        b.related_ids = [x for x in (b.related_ids or []) if x != a_id]
        a_notes.pop(b_id, None)
        b_notes.pop(a_id, None)
        return {"a_id": a_id, "b_id": b_id, "linked": False}
    a_rel = list(a.related_ids or [])
    b_rel = list(b.related_ids or [])
    if (b_id not in a_rel and len(a_rel) >= MAX_RELATED) or (
        a_id not in b_rel and len(b_rel) >= MAX_RELATED
    ):
        raise FamilyError(f"每张词条最多关联 {MAX_RELATED} 个词条")
    if b_id not in a_rel:
        a.related_ids = [*a_rel, b_id]
    if a_id not in b_rel:
        b.related_ids = [*b_rel, a_id]
    result: dict[str, Any] = {"a_id": a_id, "b_id": b_id, "linked": True}
    if note is not None:
        cleaned = str(note).strip()[:MAX_RELATION_NOTE]
        if cleaned:
            a_notes[b_id] = cleaned
            b_notes[a_id] = cleaned
        else:
            a_notes.pop(b_id, None)
            b_notes.pop(a_id, None)
        result["note"] = cleaned
    return result


def batch_group_family(cards: list[Any], parent_id: str, child_ids: Iterable[str]) -> dict:
    """把多选卡一键挂到母卡下（自动跳过母卡自身与非法项）。"""
    index = _by_id(cards)
    if parent_id not in index:
        raise FamilyError(f"找不到母卡：{parent_id}")
    changed: list[str] = []
    skipped: list[str] = []
    for child_id in child_ids or ():
        child_id = str(child_id or "").strip()
        if not child_id or child_id == parent_id or child_id not in index:
            skipped.append(child_id)
            continue
        if find_cycle(cards, child_id, parent_id):
            skipped.append(child_id)
            continue
        index[child_id].parent_id = parent_id
        changed.append(child_id)
    return {"parent_id": parent_id, "changed": changed, "skipped": skipped}


def ignore_pair(ignored_pairs: list[str], left_id: str, right_id: str) -> bool:
    key = pair_key(left_id, right_id)
    if key in ignored_pairs:
        return False
    ignored_pairs.append(key)
    return True


def existing_relations(cards: Iterable[Any]) -> set[str]:
    keys: set[str] = set()
    for card in cards or ():
        for other in card.related_ids or []:
            keys.add(pair_key(card.id, other))
        parent = str(card.parent_id or "").strip()
        if parent:
            keys.add(pair_key(parent, card.id))
    return keys


def _suggestion(
    kind: str, parent: Any, child: Any, *, score: float, action: str, reason: str
) -> dict:
    return {
        "kind": kind,
        "parent_id": parent.id,
        "parent_term": parent.term,
        "child_id": child.id,
        "child_term": child.term,
        "score": round(float(score), 3),
        "action": action,
        "reason": reason,
        "key": pair_key(parent.id, child.id),
    }


# 只由助词 / 助动词构成的「尾巴」不算构词差异（より ← よりも、最初 ← 最初は 这类噪声）。
_FUNCTION_PIECES = (
    "ている", "ています", "ていた", "ていて", "てる", "てた", "ておく", "てしまう", "てみる",
    "ました", "ません", "でした", "です", "ます", "だ", "た", "て", "で", "し", "は", "が",
    "を", "に", "と", "も", "の", "へ", "や", "ね", "よ", "な", "さ", "か", "わ", "ば",
    "より", "から", "まで", "など", "って", "たら", "なら", "れば", "ちゃう", "じゃう",
    "ない", "なかった", "たい", "たかった", "そう", "らしい", "っぽい",
    "されて", "される", "され", "られて", "られる", "られ", "れて", "れる",
    "させて", "させる", "させ", "せて", "せる", "して", "した", "する",
    "それ", "これ", "あれ", "どれ", "どう", "じゃ", "とも",
)


def _has_kanji(text: str) -> bool:
    return any("\u4e00" <= ch <= "\u9fff" or ch == "々" for ch in text)


def _strip_function_edges(text: str) -> str:
    """剥离首尾纯助词/助动词片段，用于判断短词是否仍具实义。"""
    cur = text
    changed = True
    while cur and changed:
        changed = False
        for piece in _FUNCTION_PIECES:
            if cur.startswith(piece):
                cur = cur[len(piece) :]
                changed = True
                break
            if cur.endswith(piece):
                cur = cur[: -len(piece)]
                changed = True
                break
    return cur


def _is_function_only(text: str) -> bool:
    """``text`` 能否被完全切分成助词 / 助动词片段（空串也算）。"""
    if not text:
        return True
    dp = [False] * (len(text) + 1)
    dp[0] = True
    for i in range(len(text)):
        if not dp[i]:
            continue
        for piece in _FUNCTION_PIECES:
            if text.startswith(piece, i):
                dp[i + len(piece)] = True
    return dp[len(text)]


def _is_function_tail(shorter: str, longer: str) -> bool:
    """长词只是短词后面粘了助词 / 助动词（短词必须是长词的子串）。"""
    at = longer.find(shorter)
    if at < 0:
        return False
    extra = longer[:at] + longer[at + len(shorter) :]
    return _is_function_only(extra)


def _prefix_len(a: str, b: str) -> int:
    n = 0
    while n < min(len(a), len(b)) and a[n] == b[n]:
        n += 1
    return n


def _stem_ok(a: str, b: str) -> bool:
    if not a or not b or a == b:
        return False
    if min(len(a), len(b)) < 2:
        return False
    # 叠词（まだ ↔ まだまだ）或共享前缀（≥3 字，或含汉字且 ≥2 字）
    shorter, longer = (a, b) if len(a) <= len(b) else (b, a)
    if longer.startswith(shorter * 2):
        return True
    if _is_function_only(shorter):
        return False
    pref = _prefix_len(a, b)
    return pref >= 3 or (pref >= 2 and _has_kanji(a[:pref]))


def discover_family_suggestions(
    cards: Iterable[Any], ignored_pairs: Iterable[str] = ()
) -> dict:
    """三类本地词族发现，自动按母词聚成「建议簇」，剔除已关联与已忽略。"""
    pool = [card for card in (cards or ()) if str(getattr(card, "term", "") or "").strip()]
    ignored = {str(item) for item in (ignored_pairs or ())}
    relations = existing_relations(pool)
    by_fold = _fold
    pairs: list[dict] = []
    for i, left in enumerate(pool):
        a = by_fold(left.term)
        for right in pool[i + 1 :]:
            b = by_fold(right.term)
            if a == b:
                continue
            key = pair_key(left.id, right.id)
            if key in ignored or key in relations:
                continue
            shorter, longer = (left, right) if len(a) <= len(b) else (right, left)
            sa, sb = by_fold(shorter.term), by_fold(longer.term)
            if len(sa) >= MIN_CONTAIN_LEN and sa in sb and sa != sb and not sb.startswith(sa * 2):
                # 纯助词/助动词尾巴或剥离助词后不足 2 字的活用尾巴（されて ← 犯されて）不算构词关系
                stripped = _strip_function_edges(sa)
                if _is_function_only(sa) or len(stripped) < 2 or _is_function_only(stripped):
                    continue
                if _is_function_tail(sa, sb):
                    continue
                # 过短子串（2 字）的 containment 降权，避免把巧合子串顶到首屏
                base = len(sa) / max(1, len(sb))
                weight = 0.75 if len(sa) <= MIN_CONTAIN_LEN else 1.0
                pairs.append(
                    _suggestion(
                        "containment", shorter, longer,
                        score=base * weight,
                        action="link", reason=f"「{shorter.term}」是「{longer.term}」的构词成分",
                    )
                )
                continue
            score = lexicon_ops.similarity(a, b)
            elongated_match = a.replace("ー", "") == b.replace("ー", "")
            stem = _stem_ok(sa, sb)
            if stem and _is_function_tail(sa, sb):
                continue
            if not (longer.term.startswith(shorter.term) or stem or elongated_match) and score < lexicon_ops.NEAR_FORM_FLOOR:
                continue
            if stem:
                # 共享前缀只有 2 字时降权（叠词不受影响）
                shorter_f, longer_f = (sa, sb) if len(sa) <= len(sb) else (sb, sa)
                redup = longer_f.startswith(shorter_f * 2)
                weight = 1.0 if redup or _prefix_len(sa, sb) >= 3 else 0.8
                pairs.append(
                    _suggestion(
                        "stem", shorter, longer,
                        score=score * weight, action="link",
                        reason="共享词干或叠词关系",
                    )
                )
            else:
                pairs.append(
                    _suggestion(
                        "near_duplicate", left, right,
                        score=max(score, 0.9) if elongated_match else score, action="merge",
                        reason="词形高度相似，可能是重复收录",
                    )
                )
    clusters: dict[str, dict] = {}
    for row in pairs:
        key = row["parent_id"]
        cluster = clusters.setdefault(
            key,
            {
                "parent_id": row["parent_id"],
                "parent_term": row["parent_term"],
                "kind": row["kind"],
                "children": [],
                "score": 0.0,
            },
        )
        if not any(child["child_id"] == row["child_id"] for child in cluster["children"]):
            cluster["children"].append(dict(row))
        cluster["score"] = max(cluster["score"], row["score"])
        if row["kind"] == "containment":
            cluster["kind"] = "containment"
    rows = sorted(clusters.values(), key=lambda row: (-row["score"], row["parent_term"]))
    flat = sorted(pairs, key=lambda row: -row["score"])
    return {"clusters": rows, "pairs": flat, "count": len(flat)}


def _related_entries(card: Any, index: dict[str, Any]) -> list[dict]:
    notes = getattr(card, "relation_notes", None) or {}
    out: list[dict] = []
    for rid in getattr(card, "related_ids", None) or ():
        rel = index.get(rid)
        if rel is not None and rel.id != card.id:
            out.append(
                {
                    "id": rel.id,
                    "term": rel.term,
                    "romaji": getattr(rel, "romaji", ""),
                    "note": str(notes.get(rel.id, "") or ""),
                }
            )
    return out


def apply_family_batch(cards: list[Any], ops: Iterable[dict[str, Any]]) -> dict:
    """单事务批量应用词族关系（任一条校验失败抛 FamilyError 触发整体回滚）。"""
    counts: dict[str, int] = {
        "parent": 0,
        "unparent": 0,
        "related": 0,
        "unrelate": 0,
        "batch": 0,
    }
    results: list[dict[str, Any]] = []
    for idx, op in enumerate(ops or (), start=1):
        action = str((op or {}).get("action") or "").strip().lower()
        try:
            if action == "parent":
                child_id = str(op.get("child_id") or op.get("a_id") or "").strip()
                parent_id = str(op.get("parent_id") or op.get("b_id") or "").strip()
                if not child_id or not parent_id:
                    raise FamilyError("parent 操作必须同时提供 child_id 与 parent_id")
                res = link_parent(cards, child_id, parent_id)
            elif action == "unparent":
                child_id = str(op.get("child_id") or op.get("a_id") or "").strip()
                if not child_id:
                    raise FamilyError("unparent 操作必须提供 child_id")
                res = link_parent(cards, child_id, "")
            elif action == "related":
                a_id = str(op.get("a_id") or op.get("child_id") or "").strip()
                b_id = str(op.get("b_id") or op.get("parent_id") or "").strip()
                if not a_id or not b_id:
                    raise FamilyError("related 操作必须同时提供 a_id 与 b_id")
                note = op.get("note", None)
                res = link_related(cards, a_id, b_id, remove=False, note=note)
            elif action == "unrelate":
                a_id = str(op.get("a_id") or op.get("child_id") or "").strip()
                b_id = str(op.get("b_id") or op.get("parent_id") or "").strip()
                if not a_id or not b_id:
                    raise FamilyError("unrelate 操作必须同时提供 a_id 与 b_id")
                res = link_related(cards, a_id, b_id, remove=True)
            elif action == "batch":
                parent_id = str(op.get("parent_id") or op.get("b_id") or "").strip()
                child_ids = list(op.get("child_ids") or ())
                if not parent_id:
                    raise FamilyError("batch 操作必须提供 parent_id")
                if not child_ids:
                    raise FamilyError("batch 操作的 child_ids 不能为空")
                res = batch_group_family(cards, parent_id, child_ids)
            else:
                raise FamilyError(f"不支持的关系操作：{action}")
        except FamilyError as exc:
            raise FamilyError(f"第 {idx} 条操作失败（{action}）：{exc}") from exc
        counts[action] += 1
        results.append({"index": idx, "action": action, **res})
    return {"applied": len(results), "counts": counts, "results": results}


def family_tree(cards: Iterable[Any]) -> dict:
    """母卡 → 子卡列表（跳过自指 / 缺失母卡，depth≤1 防脏数据成环）。"""
    pool = list(cards or ())
    index = _by_id(pool)
    children: dict[str, list[Any]] = {}
    for card in pool:
        parent = str(getattr(card, "parent_id", "") or "").strip()
        if parent and parent in index and parent != card.id:
            children.setdefault(parent, []).append(card)
    roots = [
        card for card in pool
        if not card.parent_id or card.parent_id not in index or card.parent_id == card.id
    ]
    out = []
    for root in roots:
        kids = children.get(root.id, [])
        out.append(
            {
                "id": root.id,
                "term": root.term,
                "romaji": getattr(root, "romaji", ""),
                "meaning": getattr(root, "meaning", ""),
                "encounters": max(1, int(getattr(root, "encounters", 1) or 1)),
                "children": [
                    {
                        "id": kid.id,
                        "term": kid.term,
                        "romaji": getattr(kid, "romaji", ""),
                        "meaning": getattr(kid, "meaning", ""),
                        "encounters": max(1, int(getattr(kid, "encounters", 1) or 1)),
                        "related": _related_entries(kid, index),
                    }
                    for kid in kids
                ],
                "related": _related_entries(root, index),
            }
        )
    return {"roots": out, "ungrouped": [card.id for card in pool if not card.parent_id]}


__all__ = [
    "FamilyError", "MAX_RELATED", "MAX_RELATION_NOTE", "normalize_relation_notes",
    "pair_key", "find_cycle", "link_parent", "link_related",
    "batch_group_family", "apply_family_batch", "ignore_pair",
    "discover_family_suggestions", "family_tree", "existing_relations",
]
