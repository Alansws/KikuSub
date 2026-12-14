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


def link_related(cards: list[Any], a_id: str, b_id: str, remove: bool = False) -> dict:
    """双向维护 related_ids；解绑时两边都去掉。"""
    index = _by_id(cards)
    if a_id not in index or b_id not in index:
        raise FamilyError("找不到要关联的词条")
    if a_id == b_id:
        raise FamilyError("不能把词条关联到自己")
    a, b = index[a_id], index[b_id]
    if remove:
        a.related_ids = [x for x in (a.related_ids or []) if x != b_id]
        b.related_ids = [x for x in (b.related_ids or []) if x != a_id]
    else:
        if b_id not in (a.related_ids or []):
            a.related_ids = [*(a.related_ids or []), b_id]
        if a_id not in (b.related_ids or []):
            b.related_ids = [*(b.related_ids or []), a_id]
    return {"a_id": a_id, "b_id": b_id, "linked": not remove}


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


def _stem_ok(a: str, b: str) -> bool:
    if not a or not b or a == b:
        return False
    if min(len(a), len(b)) < 2:
        return False
    # 叠词（まだ ↔ まだまだ）或共享 ≥2 字前缀
    shorter, longer = (a, b) if len(a) <= len(b) else (b, a)
    if longer.startswith(shorter * 2):
        return True
    prefix = 0
    while prefix < min(len(a), len(b)) and a[prefix] == b[prefix]:
        prefix += 1
    return prefix >= 2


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
            if len(sa) >= MIN_CONTAIN_LEN and sa in sb and sa != sb:
                pairs.append(
                    _suggestion(
                        "containment", shorter, longer,
                        score=len(sa) / max(1, len(sb)),
                        action="link", reason=f"「{shorter.term}」是「{longer.term}」的构词成分",
                    )
                )
                continue
            score = lexicon_ops.similarity(a, b)
            if not (longer.term.startswith(shorter.term) or _stem_ok(sa, sb)) and score < lexicon_ops.NEAR_FORM_FLOOR:
                continue
            if _stem_ok(sa, sb):
                pairs.append(
                    _suggestion(
                        "stem", shorter, longer,
                        score=score, action="link",
                        reason="共享词干或叠词关系",
                    )
                )
            else:
                pairs.append(
                    _suggestion(
                        "near_duplicate", left, right,
                        score=score, action="merge",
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
            cluster["children"].append(
                {
                    **{k: v for k, v in row.items() if k not in {"parent_id", "parent_term"}},
                }
            )
        cluster["score"] = max(cluster["score"], row["score"])
        if row["kind"] == "containment":
            cluster["kind"] = "containment"
    rows = sorted(clusters.values(), key=lambda row: (-row["score"], row["parent_term"]))
    flat = sorted(pairs, key=lambda row: -row["score"])
    return {"clusters": rows, "pairs": flat, "count": len(flat)}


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
        related = [index[x] for x in (root.related_ids or []) if x in index and x != root.id]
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
                    }
                    for kid in kids
                ],
                "related": [
                    {"id": rel.id, "term": rel.term, "romaji": getattr(rel, "romaji", "")}
                    for rel in related
                ],
            }
        )
    return {"roots": out, "ungrouped": [card.id for card in pool if not card.parent_id]}


__all__ = [
    "FamilyError", "pair_key", "find_cycle", "link_parent", "link_related",
    "batch_group_family", "ignore_pair", "discover_family_suggestions",
    "family_tree", "existing_relations",
]
