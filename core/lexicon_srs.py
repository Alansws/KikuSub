"""个人词库的轻量自适应 SRS 调度（2026-12-15）。

4 档评分（1 没记住 / 2 模糊 / 3 记住了 / 4 秒懂）。纯函数、不碰盘；
`core/lexicon_srs.py` 与前端 `lib/lexiconSrs.ts` 用同一组公式，单测交叉锁定。

老卡没有 stability_days 时由 mastery 折算（0→0 / 1→1 / 2→3 / 3→7 天），
写回时维持 mastery 0–3 供旧组件使用。
"""

from __future__ import annotations

import math
import time
from datetime import datetime, timezone
from typing import Any, Iterable

from fsrs import Card, Rating, Scheduler, State

from . import lexicon_ops

GRADES = (1, 2, 3, 4)
DEFAULT_LIMIT = 20
SUGGESTED_STABILITY = (0.0, 1.0, 3.0, 7.0)
SRS_VERSION = 2

_SCHEDULER = Scheduler(
    learning_steps=(),
    relearning_steps=(),
    enable_fuzzing=False,
)
_RATING_MAP = {
    1: Rating.Again,
    2: Rating.Hard,
    3: Rating.Good,
    4: Rating.Easy,
}


def _f(card: Any, key: str, fallback: float = 0.0) -> float:
    value = getattr(card, key, None) if not isinstance(card, dict) else card.get(key)
    try:
        return float(value) if value is not None else fallback
    except (TypeError, ValueError):
        return fallback


def _i(card: Any, key: str, fallback: int = 0) -> int:
    value = getattr(card, key, None) if not isinstance(card, dict) else card.get(key)
    try:
        return int(value) if value is not None else fallback
    except (TypeError, ValueError):
        return fallback


def initial_stability(mastery: int) -> float:
    return SUGGESTED_STABILITY[max(0, min(3, int(mastery or 0)))]


def migrate_legacy_card(card: Any) -> dict:
    """无损迁移旧版 SRS 字段到 FSRS-6 刻度（不修改入参）。

    旧版 ``difficulty`` 在 ``0.0–1.0``，FSRS 难度 ``D`` 在 ``1.0–10.0``，
    按 ``1.0 + d * 9.0`` 线性映射并写入 ``srs_version=2``。
    """
    mastery = max(0, min(3, _i(card, "mastery")))
    stability = _f(card, "stability_days", -1.0)
    if stability < 0:
        stability = initial_stability(mastery)
    version = _i(card, "srs_version", 1)
    if version >= SRS_VERSION:
        raw_d = _f(card, "difficulty", 5.0)
        difficulty = max(1.0, min(10.0, raw_d))
    else:
        raw_d = max(0.0, min(1.0, _f(card, "difficulty", 0.3)))
        difficulty = round(1.0 + raw_d * 9.0, 4)
    return {
        "mastery": mastery,
        "stability_days": max(0.0, stability),
        "difficulty": difficulty,
        "lapses": max(0, _i(card, "lapses")),
        "review_count": max(0, _i(card, "review_count")),
        "next_review_at": _f(card, "next_review_at"),
        "last_review_at": _f(card, "last_review_at"),
        "srs_version": SRS_VERSION,
    }


def ensure_srs(card: Any) -> dict:
    """补齐并规范化卡片的 FSRS 字段（不修改入参），返回纯 dict。"""
    return migrate_legacy_card(card)


def mastery_for_stability(stability: float) -> int:
    if stability < 1.0:
        return 0
    if stability < 3.0:
        return 1
    if stability < 7.0:
        return 2
    return 3


def grade_card(card: Any, grade: int, *, now: float | None = None) -> dict:
    """使用 FSRS-6 给一张卡评分，返回新的 SRS 字段（不修改入参）。"""
    if grade not in GRADES:
        raise ValueError(f"不支持的评分：{grade}")
    stamp = time.time() if now is None else float(now)
    now_dt = datetime.fromtimestamp(stamp, tz=timezone.utc)
    state = ensure_srs(card)
    is_fresh = (
        state["review_count"] == 0
        and state["last_review_at"] <= 0
        and state["stability_days"] <= 0
    )
    if is_fresh:
        fsrs_card = Card()
    else:
        last_ts = state["last_review_at"] if state["last_review_at"] > 0 else stamp
        due_ts = state["next_review_at"] if state["next_review_at"] > 0 else stamp
        fsrs_card = Card(
            state=State.Review,
            stability=max(0.1, state["stability_days"]),
            difficulty=state["difficulty"],
            due=datetime.fromtimestamp(due_ts, tz=timezone.utc),
            last_review=datetime.fromtimestamp(last_ts, tz=timezone.utc),
        )
    next_card, _ = _SCHEDULER.review_card(fsrs_card, _RATING_MAP[grade], now_dt)
    next_stability = round(float(next_card.stability or 0.0), 4)
    next_difficulty = round(float(next_card.difficulty or state["difficulty"]), 4)
    lapses = state["lapses"]
    if grade == 1:
        mastery = 0
        lapses += 1
        next_at = stamp
    else:
        interval_days = max(1, int(math.floor(next_stability + 0.5)))
        next_at = stamp + interval_days * 86400
        mapped = mastery_for_stability(next_stability)
        mastery = max(1, mapped) if grade == 2 else min(3, max(1, mapped))
    return {
        "mastery": int(mastery),
        "stability_days": next_stability,
        "difficulty": next_difficulty,
        "lapses": int(lapses),
        "review_count": state["review_count"] + 1,
        "next_review_at": round(float(next_at), 4),
        "last_review_at": round(float(stamp), 4),
        "srs_version": SRS_VERSION,
    }


def preview_intervals(card: Any, now: float | None = None) -> dict[int, str]:
    """4 颗评分按钮的间隔文案（本轮重测 / N 天）。"""
    stamp = time.time() if now is None else float(now)
    out: dict[int, str] = {}
    for grade in GRADES:
        if grade == 1:
            out[grade] = "本轮重测"
            continue
        state = grade_card(card, grade, now=stamp)
        days = (state["next_review_at"] - stamp) / 86400
        rounded = max(1, int(math.floor(days + 0.5)))
        out[grade] = f"{rounded} 天"
    return out


def is_due(card: Any, now: float | None = None) -> bool:
    stamp = time.time() if now is None else float(now)
    due = _f(card, "next_review_at")
    return due <= 0 or due <= stamp


def is_new(card: Any) -> bool:
    return _f(card, "last_review_at") <= 0 and _i(card, "review_count") == 0


def due_order(cards: Iterable[Any], *, now: float | None = None) -> list[Any]:
    """到期池排序：遗忘过的优先 → 到期早的优先 → 高频优先 → 新卡 → id。"""
    stamp = time.time() if now is None else float(now)
    rows = [card for card in cards or () if is_due(card, stamp)]
    return sorted(
        rows,
        key=lambda c: (
            0 if _i(c, "lapses") > 0 else 1,
            _f(c, "next_review_at", 0.0) if not is_new(c) else stamp,
            -max(1, _i(c, "encounters", 1)),
            0 if is_new(c) else 1,
            str(c.id if not isinstance(c, dict) else c.get("id") or ""),
        ),
    )


def apply_review(
    cards: list[Any],
    card_id: str,
    grade: int,
    *,
    now: float | None = None,
    previous_state: dict | None = None,
) -> dict:
    """就地给一张卡评分并返回更新后的卡 + previous_state（供 Z 撤回）。"""
    for card in cards:
        if card.id != card_id:
            continue
        state = ensure_srs(card)
        previous = (
            dict(previous_state)
            if isinstance(previous_state, dict)
            else {
                **state,
                "card": card.to_dict()
                if hasattr(card, "to_dict")
                else {**state, "id": getattr(card, "id", "")},
            }
        )
        result = grade_card(card, grade, now=now)
        for key, value in result.items():
            setattr(card, key, value)
        card.updated_at = time.time() if now is None else float(now)
        return {"card": card, "grade": grade, "state": result, "previous_state": previous}
    raise KeyError(card_id)


def restore_state(card: Any, previous: dict) -> None:
    """把 previous_state 写回卡片（撤回评分）。"""
    rows = previous.get("card") if isinstance(previous, dict) else None
    if isinstance(rows, dict):
        for key in (
            "mastery", "stability_days", "difficulty", "lapses",
            "review_count", "next_review_at", "last_review_at", "srs_version", "updated_at",
        ):
            if key in rows:
                setattr(card, key, rows[key])
        return
    for key in (
        "mastery", "stability_days", "difficulty", "lapses",
        "review_count", "next_review_at", "last_review_at", "srs_version",
    ):
        if key in (previous or {}):
            setattr(card, key, previous[key])


def build_due_queue(
    cards: Iterable[Any],
    *,
    scope: str = "due",
    limit: int = DEFAULT_LIMIT,
    now: float | None = None,
    tag: str = "",
    source: str = "",
    family_id: str = "",
) -> list[str]:
    """按范围构建今日队列；未到期卡不混入 due 池。"""
    stamp = time.time() if now is None else float(now)
    rows = list(cards or ())
    if source:
        rows = [c for c in rows if any(lexicon_ops.film_name(e.get("source") if isinstance(e, dict) else "") == source for e in (getattr(c, "examples", None) or []))]
    if tag:
        rows = [c for c in rows if tag in (c.tags or [])]
    if family_id:
        ids = {family_id}
        for c in rows:
            if c.parent_id == family_id:
                ids.add(c.id)
        rows = [c for c in rows if c.id in ids]
    if scope == "repeated":
        rows = [c for c in rows if max(1, int(c.encounters or 1)) >= 2]
        ordered = due_order(rows, now=stamp)
    elif scope == "unmastered":
        rows = [c for c in rows if int(c.mastery or 0) < 3]
        ordered = due_order(rows, now=stamp)
    elif scope == "new":
        rows = [c for c in rows if is_new(c)]
        ordered = sorted(rows, key=lambda c: (-c.created_at, c.id))
    elif scope == "all":
        ordered = due_order(rows, now=stamp) + [
            c for c in rows if not is_due(c, stamp)
        ]
    else:
        ordered = due_order(rows, now=stamp)
    cap = len(ordered) if int(limit or 0) <= 0 else max(1, int(limit))
    return [c.id for c in ordered[:cap]]


def merge_progress(cards: Iterable[Any], records: Iterable[dict]) -> dict:
    """合并离线复习进度：按 id 匹配，只推进 last_review_at 更新的记录（幂等、防旧进度倒灌）。

    只接受七个 SRS 字段（mastery / stability_days / difficulty / lapses /
    review_count / next_review_at / last_review_at），缺失或非法值跳过，绝不触碰
    词条正文、例句与词族关系。返回 ``{matched, updated, skipped}``（就地改 cards）。
    """
    index = {str(getattr(card, "id", "") or ""): card for card in cards or ()}
    matched = 0
    updated = 0
    skipped = 0
    for record in records or ():
        if not isinstance(record, dict):
            skipped += 1
            continue
        card_id = str(record.get("id") or "").strip()
        card = index.get(card_id)
        if card is None:
            skipped += 1
            continue
        matched += 1
        try:
            incoming_at = float(record.get("last_review_at") or 0.0)
        except (TypeError, ValueError):
            skipped += 1
            continue
        current_at = _f(card, "last_review_at")
        if incoming_at <= current_at:
            skipped += 1
            continue
        norm = migrate_legacy_card(record)
        fields = {
            "mastery": norm["mastery"],
            "stability_days": max(0.0, min(36500.0, norm["stability_days"])),
            "difficulty": norm["difficulty"],
            "lapses": norm["lapses"],
            "review_count": norm["review_count"],
            "next_review_at": max(0.0, norm["next_review_at"]),
            "last_review_at": max(0.0, incoming_at),
            "srs_version": SRS_VERSION,
        }
        for key, value in fields.items():
            setattr(card, key, value)
        card.updated_at = max(_f(card, "updated_at"), incoming_at)
        updated += 1
    return {"matched": matched, "updated": updated, "skipped": skipped}


__all__ = [
    "GRADES", "DEFAULT_LIMIT", "SRS_VERSION", "migrate_legacy_card", "ensure_srs",
    "grade_card", "preview_intervals", "is_due", "is_new", "due_order",
    "apply_review", "restore_state", "build_due_queue", "mastery_for_stability",
    "merge_progress",
]
