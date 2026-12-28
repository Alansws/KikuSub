"""个人词库的**纯逻辑**操作层：统计、搜索、批量解析、导入、遇见合并与词族整理。

为什么单独一个模块（红线 11）：`core/lexicon.py` 顶在预算上，而「重复遇见怎么合」
「统计怎么按影片名聚合」「搜索怎么打分排序」「词族怎么归组」这四件事都会持续长大。
它们全是**不碰锁、不碰磁盘**的纯函数——输入卡片列表与查询，输出结果——所以搬出来
既不影响并发与落盘纪律，也让 `lexicon.py` 只剩「读 → 改 → 写」的主干。

与 `lexicon.py` 的分工：

- `lexicon.py`：schema（`Card`）、文件读写与锁、`upsert` / 删除、提示词块、导入编派；
- 本模块：一切「算」的部分（统计 / 搜索打分 / 匹配口径 / 遇见合并 / 词族聚合）。

三条口径必须两边一致，因此**都从这里取**，不再各写一份：

1. 折叠键统一 `fold_kana` + NFKC（:func:`fold_key`）；
2. 影片名剥离尾部时间码（:func:`film_name`），否则 `TRACK1 00:10:17` 与
   `TRACK1 00:08:47` 会被数成两部片（实测把 3 部片算成 48 部）；
3. 例句去重按 `(fold(jp), fold(source))`：同源同句不重复追加，不同时间点的同句保留。
"""

from __future__ import annotations

import logging
import re
import time
import unicodedata
from typing import TYPE_CHECKING, Any, Iterable

from .dual_review import fold_kana

log = logging.getLogger(__name__)

if TYPE_CHECKING:  # pragma: no cover - 只为标注，运行期不 import（避免环）
    from .lexicon import Card

#: 例句池上限（2026-12-13 由 5 放宽到 10）：实测用户 115 张卡里 0 张有多条例句，
#: 瓶颈从来不是上限，而是「同 term 再收录直接覆盖」。放宽给「多部片 + 多时间点」留位置。
MAX_EXAMPLES = 20
MAX_EXAMPLE = 240
MAX_MEANING = 200
MAX_NOTE = 400
MAX_ROMANJI = 80
MAX_TERM = 80
MAX_WRONG_FORMS = 12
MAX_TAGS = 12
MAX_TERM_LEN = 80

#: 影片名尾部的时间码与句号索引（`TRACK1 00:10:17` / `foo.mp3 #107` / `foo.mp3 #107 00:01:23`，容忍毫秒及任意组合）。
#: 与前端 `desktop/renderer/src/lib/filmName.ts` 的 `FILM_TAIL` 同一张表。
_FILM_TAIL = re.compile(r"(?:\s+(?:\d{1,2}:\d{2}(?::\d{2})?(?:[.,]\d{1,3})?|#\d+))+$")

#: 播放器 / 素材常见的文件名后缀，剥掉后才是「影片名」。
_MEDIA_EXT = re.compile(
    r"\.(?:mp4|mkv|mov|avi|wmv|flv|webm|m4v|ts|m2ts|mp3|wav|flac|m4a|aac|ogg|opus|aiff?)$",
    re.IGNORECASE,
)

_ASCII_LETTER = re.compile(r"[A-Za-z]")


class TermConflictError(ValueError):
    """编辑词条改名时撞上另一张已有词卡的 term 折叠键。"""

    def __init__(
        self,
        message: str,
        *,
        conflict_id: str,
        conflict_term: str,
        incoming_id: str,
    ) -> None:
        super().__init__(message)
        self.conflict_id = conflict_id
        self.conflict_term = conflict_term
        self.incoming_id = incoming_id


def normalize_query(text: str) -> str:
    """NFKC + 去首尾空白（搜索口径的第一步，唯一实现）。"""
    return unicodedata.normalize("NFKC", str(text or "")).strip()


def fold_key(text: str) -> str:
    """折叠假名后的小写键：`キンキン` 与 `きんきん` 自动等价。"""
    return fold_kana(normalize_query(text)).lower()


def clip(value: Any, limit: int) -> str:
    return str(value or "").strip()[:limit]


def is_ascii_token(text: str) -> bool:
    return bool(_ASCII_LETTER.search(text)) and all(ord(ch) < 0x80 for ch in text)


# --------------------------------------------------------------------------- 影片名


def film_name(source: str) -> str:
    """`GVH-710_restored 00:29:40` → `GVH-710_restored`（统计与筛选的唯一口径）。

    用户实测：115 张卡真实来源只有 3 部片（`TRACK1` 80 条、`GVH-710` 15 条、
    `DMOW-132` 10 条），但页头显示「来源 48 部片」——因为旧实现按含时间码的完整
    `source` 去重。时间码不是影片身份，剥掉它才是。
    """
    text = str(source or "").strip()
    if not text:
        return ""
    stripped = _FILM_TAIL.sub("", text).strip()
    if not stripped:
        return text
    return _MEDIA_EXT.sub("", stripped).strip() or stripped


def _example_key(example: dict) -> str:
    return f"{fold_key(example.get('jp'))}|{fold_key(example.get('source'))}"


# --------------------------------------------------------------------------- 统计


def lexicon_stats(cards: Iterable[Any], *, now: float | None = None) -> dict:
    """词库的紧凑统计（页头统计条与 `GET /api/lexicon` 共用，纯函数）。

    三个数字回答三个真实问题：**总共有多少**、**这周新学了什么**、
    **还有多少条没写中文释义**（看片时来不及写的那些，事后要一批补齐）。
    `top_sources` 只列前 5 部片：列表页不需要「来源全表」，那是导出的事。

    2026-12-13 两处修：来源按 :func:`film_name` 聚合（时间码不是影片身份）；
    新增 `encounters_total` / `repeated`（遇见 ≥2 次的词条数），
    让「这个词我已经遇见过几次」在页头一眼可见。
    """
    items = list(cards or ())
    stamp = time.time() if now is None else float(now)
    week = 7 * 24 * 3600
    month = 30 * 24 * 3600
    sources: dict[str, int] = {}
    with_meaning = 0
    added_7d = 0
    added_30d = 0
    encounters = 0
    repeated = 0
    for card in items:
        if str(getattr(card, "meaning", "") or "").strip():
            with_meaning += 1
        created = float(getattr(card, "created_at", 0.0) or 0.0)
        if created and stamp - created <= week:
            added_7d += 1
        if created and stamp - created <= month:
            added_30d += 1
        count = max(1, int(getattr(card, "encounters", 1) or 1))
        encounters += count
        if count >= 2:
            repeated += 1
        # 一部片一张票：同一张卡在同一部片里出现 3 次，不该把「来源片数」撑成 3。
        seen: set[str] = set()
        for example in getattr(card, "examples", None) or ():
            name = film_name(example.get("source") if isinstance(example, dict) else "")
            if name:
                seen.add(name)
        for name in seen:
            sources[name] = sources.get(name, 0) + 1
    top = sorted(sources.items(), key=lambda row: (-row[1], row[0]))[:5]
    return {
        "total": len(items),
        "with_meaning": with_meaning,
        "missing_meaning": len(items) - with_meaning,
        "added_7d": added_7d,
        "added_30d": added_30d,
        "sources_count": len(sources),
        "top_sources": [{"source": name, "count": count} for name, count in top],
        "encounters_total": encounters,
        "repeated": repeated,
    }


# --------------------------------------------------------------------------- 搜索


#: `search_cards(sort=...)` 的四个合法口径（前端下拉的唯一定义处）。
SEARCH_SORTS = ("updated_desc", "created_desc", "romaji_asc", "missing_meaning_first")


def _compact(text: str) -> str:
    """折叠假名并去掉空白 / 连字符：`te manko`、`temanko`、`te-manko` 等价。"""
    return re.sub(r"[\s\-]", "", fold_key(text))


def search_score(
    card: Any, needle_folded: str, needle_raw: str, needle_compact: str
) -> int:
    """命中档位：词条精确 > 词条 > 读音 > 释义 / 备注 / 例句 / 出处。

    `kind`（错听 / 语块 / 专名）**不参与**打分与分流（2026-12-11：个人词库回归
    「极简词汇本」，分类不再是业务逻辑）。
    """
    if fold_key(card.term) == needle_folded:
        return 0
    if needle_compact and needle_compact in _compact(card.term):
        return 1
    # 错写形态是旧词库里的主力检索入口（`キンキン` 搜 `ギンギン`）：字段本身降级为
    # 兼容字段，但搜索必须继续认它，否则老用户的记忆路径会断。
    for form in card.wrong_forms:
        if needle_compact and needle_compact in _compact(form):
            return 1
    if needle_compact and (
        needle_compact in _compact(card.romaji) or needle_compact in _compact(card.reading)
    ):
        return 2
    needle_lower = needle_raw.lower()
    if needle_raw:
        for text in (card.meaning, card.note):
            if needle_lower in normalize_query(text).lower():
                return 3
        for example in card.examples:
            if needle_lower in normalize_query(example.get("jp")).lower():
                return 3
            if needle_lower in normalize_query(example.get("zh")).lower():
                return 3
            if needle_lower in normalize_query(example.get("source")).lower():
                return 3
    if needle_folded in fold_key(card.term):
        return 3
    return -1


def sort_key(sort: str):
    """排序键；未知值回落到「最近更新」。"""
    if sort == "created_desc":
        return lambda c: (-c.created_at, c.term)
    if sort == "romaji_asc":
        # 没罗马音的排最后（它们多半是还没补全的词条，不该占住列表顶部）。
        return lambda c: (not c.romaji.strip(), c.romaji.casefold(), c.term)
    if sort == "missing_meaning_first":
        return lambda c: (bool(c.meaning.strip()), -c.updated_at, c.term)
    return lambda c: (-c.updated_at, c.term)


def rank_cards(
    cards: Iterable[Any],
    query: str,
    *,
    limit: int = 20,
    sort: str = "updated_desc",
) -> dict:
    """在**已加载的卡片**上做搜索排序（纯函数；读盘由调用方负责）。

    空查询返回按排序口径的前 ``limit`` 张。返回 ``{"items": [Card...], "total": n}``。
    """
    raw = normalize_query(query)
    folded = fold_key(raw)
    compact = _compact(raw)
    cap = max(1, int(limit or 20))
    order = str(sort or "updated_desc").strip().lower()
    if order not in SEARCH_SORTS:
        order = "updated_desc"
    key = sort_key(order)
    pool = list(cards or ())
    if not raw:
        return {"items": sorted(pool, key=key)[:cap], "total": len(pool)}
    scored: list[tuple[int, int, float, Any]] = []
    for card in pool:
        score = search_score(card, folded, raw, compact)
        if score < 0:
            continue
        scored.append((score, -card.hits, card.updated_at, card))
    # 两次稳定排序：先按用户选的排序口径铺底，再按「命中档位 > 命中次数」收上来。
    scored.sort(key=lambda row: key(row[3]))
    scored.sort(key=lambda row: (row[0], row[1]))
    return {"items": [card for _s, _h, _u, card in scored[:cap]], "total": len(scored)}


# --------------------------------------------------------------------------- 匹配（给提示词 / Agent）


def match_len(text: str) -> int:
    return len(fold_key(text).replace(" ", "").replace("\u3000", ""))


def ascii_word_span(text: str, needle: str, *, ignore_case: bool = True) -> int:
    """ASCII 错写必须**左右是非字母边界**：`kingking` 不许命中 `askingking` 的中段。"""
    hay = text.lower() if ignore_case else text
    pin = needle.lower() if ignore_case else needle
    if not pin:
        return 0
    count = 0
    start = 0
    while True:
        found = hay.find(pin, start)
        if found < 0:
            return count
        left = hay[found - 1] if found > 0 else ""
        right = hay[found + len(pin)] if found + len(pin) < len(hay) else ""
        if not _ASCII_LETTER.match(left or " ") and not _ASCII_LETTER.match(right or " "):
            count += 1
        start = found + 1


def count_occurrences(
    texts: list[str], folded_texts: list[str], needle: str
) -> tuple[int, str]:
    """返回 `(批次内出现次数, 实际命中的错写形态)`。日文子串、ASCII 走词边界。"""
    if not needle:
        return 0, ""
    if is_ascii_token(needle):
        return sum(ascii_word_span(text, needle) for text in texts), needle
    pin = fold_key(needle)
    if not pin:
        return 0, ""
    return sum(text.count(pin) for text in folded_texts), needle


def rank_matches(
    cards: Iterable[Any],
    texts: Iterable[str],
    *,
    limit: int = 30,
) -> list[dict]:
    """按批次字幕对卡片排序（**只认 `term` 与 `wrong_forms`**，宁缺勿滥）。

    三条硬规则：最短长度门槛（折叠假名并去空白后 < 2 不参与）、ASCII 词边界、
    截断排序固定（wrong_forms > term → 命中长度降序 → 频次降序 → hits 降序 → term 字典序）。
    返回 ``{"rows": [...], "total": n}``：``rows`` 已截断到 ``limit``，
    ``total`` 是**命中总数**（页面/日志要能说出「还有多少没进来」）。
    """
    from .lexicon import MIN_MATCH_LEN

    batch = [str(t or "") for t in (texts or ())]
    folded = [fold_key(t) for t in batch]
    cap = max(1, int(limit or 30))
    rows: list[dict] = []
    for card in cards or ():
        matched_forms: list[tuple[str, int]] = []
        term_count, term_hit = (0, "")
        if match_len(card.term) >= MIN_MATCH_LEN and not is_ascii_token(card.term):
            term_count, term_hit = count_occurrences(batch, folded, card.term)
        for form in card.wrong_forms:
            if match_len(form) < MIN_MATCH_LEN:
                continue
            count, hit = count_occurrences(batch, folded, form)
            if count:
                matched_forms.append((hit, count))
        total = term_count + sum(count for _f, count in matched_forms)
        if not total:
            continue
        wrong_count = sum(count for _f, count in matched_forms)
        # 排序键：wrong_forms 命中优先（0），term 命中其次（1）
        bucket = 0 if wrong_count else 1
        longest = max(
            [len(fold_key(form)) for form, _c in matched_forms]
            + ([] if wrong_count else [len(fold_key(card.term))])
        )
        rows.append(
            {
                "card": card,
                "count": total,
                "matched": matched_forms[0][0] if matched_forms else term_hit,
                "bucket": bucket,
                "longest": longest,
            }
        )
    rows.sort(
        key=lambda row: (
            row["bucket"],
            -row["longest"],
            -row["count"],
            -row["card"].hits,
            row["card"].term,
        )
    )
    return {"rows": rows[:cap], "total": len(rows)}


# --------------------------------------------------------------------------- 批量文本


def parse_bulk_text(text: str) -> list[Any]:
    """纯文本导入：每行 `词条<TAB>罗马音<TAB>释义`（Tab 硬分隔，释义里可以有空格）。

    2026-12-11 起第二列是**罗马音**（词库回归「日语 + 读音 + 中文释义」三要素）。
    旧格式里第二列是「错写形态」：那种行现在会落进 `romaji`，UI 不展示错写；
    老数据请用 JSON 备份导入（`import_payload` 的 `cards` 分支原样保留所有字段）。
    """
    from .lexicon import Card

    cards: list[Card] = []
    for raw_line in str(text or "").splitlines():
        line = raw_line.rstrip("\n")
        if not line.strip() or line.lstrip().startswith("#"):
            continue
        parts = [seg.strip() for seg in line.split("\t")]
        if len(parts) < 2 or not parts[0]:
            continue
        cards.append(
            Card(
                term=parts[0][:MAX_TERM],
                romaji=parts[1][:MAX_ROMANJI] if parts[1] else "",
                meaning=parts[2][:MAX_MEANING] if len(parts) > 2 else "",
            )
        )
    return cards


# --------------------------------------------------------------------------- 遇见合并


def merge_examples(
    existing: Iterable[dict],
    incoming: Iterable[dict],
    *,
    limit: int = MAX_EXAMPLES,
) -> list[dict]:
    """**去重追加**例句池：新的排在前面，旧的保留，同 `(jp, source)` 只留一条。

    用户实测的痛点：`ゆっくり` 隔 2 分钟在另一句里再收录一次，旧实现整字段覆盖，
    老例句直接消失（115 张卡里 0 张有多条例句）。这里反过来——只有「完全同一句 +
    同一出处」才认为是同一次遇见。
    """
    out: list[dict] = []
    seen: set[str] = set()
    for item in list(incoming or []) + list(existing or []):
        if not isinstance(item, dict):
            continue
        jp = clip(item.get("jp"), MAX_EXAMPLE)
        if not jp:
            continue
        extra_keys = (
            "seen_at", "cue_start", "cue_end", "audio_clip",
        )
        row = {
            **{key: item[key] for key in extra_keys if key in item},
            "jp": jp,
            "zh": clip(item.get("zh"), MAX_EXAMPLE),
            "source": clip(item.get("source"), 120),
        }
        key = _example_key(row)
        if key in seen:
            # 同一句两边都出现时，不带音频的一份不能把带原声切片的那条挤掉。
            for at, prev in enumerate(out):
                if _example_key(prev) != key:
                    continue
                if row.get("audio_clip") and not prev.get("audio_clip"):
                    out[at] = row
                break
            continue
        seen.add(key)
        out.append(row)
        if len(out) >= limit:
            break
    return out


def merge_meaning(old: str, new: str) -> str:
    """释义合并：先按 `；` / `;` / `\\n` 拆成独立义项去重，再以 `；` 连接。"""
    left = clip(old, MAX_MEANING)
    right = clip(new, MAX_MEANING)
    if not left:
        return right
    if not right:
        return left
    parts: list[str] = []
    seen: set[str] = set()
    for chunk in (*re.split(r"[；;\n]+", left), *re.split(r"[；;\n]+", right)):
        item = chunk.strip()
        if not item:
            continue
        key = fold_key(item)
        if key in seen:
            continue
        seen.add(key)
        parts.append(item)
    return clip("；".join(parts), MAX_MEANING)


def merge_note(old: str, new: str) -> str:
    """备注合并：都有且不同时换行增量追加，绝不覆盖旧笔记。"""
    left = clip(old, MAX_NOTE)
    right = clip(new, MAX_NOTE)
    if not left:
        return right
    if not right or right in left:
        return left
    if left in right:
        return clip(right, MAX_NOTE)
    return clip(f"{left}\n{right}", MAX_NOTE)


def plan_encounter(
    card: Any, request: dict, *, now: float | None = None, meaning_mode: str = "append"
) -> dict:
    """把「这次收录」合进一张已有卡：返回要落盘的新字段（不改入参）。

    只在 ``request`` **明确带了** `examples` / `meaning` / `note` 时才合并那一段
    ——没提到的字段不算「清空」，与 `lexicon._apply_upsert` 一贯的局部更新口径一致。
    ``meaning_mode`` 支持 ``"keep"`` / ``"append"``（默认）/ ``"replace"``。

    返回 ``{"encounters", "last_seen_at", "examples", "meaning", "note", "added_examples"}``。
    """
    stamp = time.time() if now is None else float(now)
    current = max(1, int(getattr(card, "encounters", 1) or 1))
    old_examples = list(getattr(card, "examples", None) or ())
    if "examples" in request:
        examples = merge_examples(old_examples, request.get("examples") or ())
    else:
        examples = old_examples
    old_meaning = str(getattr(card, "meaning", "") or "")
    mode = str(meaning_mode or "append").strip().lower()
    if mode not in ("keep", "append", "replace"):
        mode = "append"
    if "meaning" in request:
        new_meaning = str(request.get("meaning") or "")
        if mode == "keep":
            meaning = old_meaning
        elif mode == "replace":
            meaning = clip(new_meaning, MAX_MEANING) if new_meaning.strip() else old_meaning
        else:
            meaning = merge_meaning(old_meaning, new_meaning)
    else:
        meaning = old_meaning
    return {
        "encounters": current + 1,
        "last_seen_at": stamp,
        "examples": examples,
        "meaning": meaning,
        "note": merge_note(
            str(getattr(card, "note", "") or ""), str(request.get("note") or "")
        )
        if "note" in request
        else str(getattr(card, "note", "") or ""),
        "added_examples": max(0, len(examples) - len(old_examples)),
    }


# --------------------------------------------------------------------------- 词族


def family_index(cards: Iterable[Any]) -> dict[str, list[str]]:
    """`parent_id → [子卡 id]`（按 `updated_at` 降序），给「衍生 N」角标与折叠视图用。"""
    index: dict[str, list[tuple[float, str]]] = {}
    for card in cards or ():
        parent = str(getattr(card, "parent_id", "") or "").strip()
        if not parent:
            continue
        index.setdefault(parent, []).append(
            (float(getattr(card, "updated_at", 0.0) or 0.0), card.id)
        )
    return {
        key: [cid for _stamp, cid in sorted(rows, key=lambda row: -row[0])]
        for key, rows in index.items()
    }


def family_root_of(cards: dict[str, Any], card_id: str, *, limit: int = 8) -> str:
    """沿 `parent_id` 往上找根卡 id（防环 + 深度上限，绝不无限循环）。"""
    current = str(card_id or "").strip()
    for _ in range(limit):
        card = cards.get(current)
        parent = str(getattr(card, "parent_id", "") or "").strip() if card else ""
        if not parent or parent not in cards or parent == current:
            return current
        current = parent
    return current


def detach_children(cards: list[Any], parent_id: str) -> int:
    """删母卡前把子卡的 `parent_id` 清空（子卡保留为独立卡，绝不级联误删笔记）。

    返回被解绑的子卡数。就地修改入参里的 `Card` 对象。
    """
    target = str(parent_id or "").strip()
    if not target:
        return 0
    count = 0
    for card in cards or ():
        if str(getattr(card, "parent_id", "") or "").strip() == target:
            card.parent_id = ""
            count += 1
        rel = getattr(card, "related_ids", None)
        if rel and target in rel:
            card.related_ids = [rid for rid in rel if rid != target]
        notes = getattr(card, "relation_notes", None)
        if isinstance(notes, dict):
            notes.pop(target, None)
    return count


#: 近形/词族候选的相似度下限（去标点折叠后的编辑距离相似度）。
NEAR_FORM_FLOOR = 0.82


def similarity(left: str, right: str) -> float:
    """折叠后的字符级相似度（`1 - 编辑距离 / 较长长度`）；空串返回 0。"""
    a = fold_key(left)
    b = fold_key(right)
    if not a or not b:
        return 0.0
    if a == b:
        return 1.0
    previous = list(range(len(b) + 1))
    for i, ch in enumerate(a, start=1):
        current = [i]
        for j, other in enumerate(b, start=1):
            cost = 0 if ch == other else 1
            current.append(min(previous[j] + 1, current[j - 1] + 1, previous[j - 1] + cost))
        previous = current
    return 1.0 - previous[-1] / max(len(a), len(b))


def near_form_candidates(
    cards: Iterable[Any],
    *,
    floor: float = NEAR_FORM_FLOOR,
    limit: int = 40,
) -> list[dict]:
    """找「近形重复候选」（`くっぽり` vs `くっぽりと`、`最初` vs `最初は`）。

    一张卡与另一张卡相似度 ≥ ``floor`` 且**不是同一个折叠键**才算候选；
    同时给出「一个是不是另一个的前缀」（那是派生语块，不是重复），
    让界面能把「合并」与「设为关联词」两类建议分开。
    """
    pool = [card for card in (cards or ()) if str(getattr(card, "term", "") or "").strip()]
    rows: list[dict] = []
    for i, left in enumerate(pool):
        for right in pool[i + 1 :]:
            a, b = fold_key(left.term), fold_key(right.term)
            if a == b:
                continue
            score = similarity(a, b)
            shorter, longer = (a, b) if len(a) <= len(b) else (b, a)
            # 前缀扩展单独放宽：`くっぽり`（4 字）对 `くっぽりと`（5 字）的相似度只有
            # 0.80，卡在 0.82 门槛下——但那正是用户点名的一对。差距 ≤2 字的前缀
            # 关系一律算候选，长出来的部分本来就不影响载荷。
            prefix = longer.startswith(shorter) and len(longer) - len(shorter) <= 2
            if not prefix and score < floor:
                continue
            rows.append(
                {
                    "left_id": left.id,
                    "left_term": left.term,
                    "right_id": right.id,
                    "right_term": right.term,
                    "similarity": round(score, 3),
                    # 前缀关系 = 语法派生（`我慢` → `我慢できない`），不建议合并。
                    "prefix": prefix,
                }
            )
    rows.sort(key=lambda row: -row["similarity"])
    return rows[:limit]


# --------------------------------------------------------------------------- 存储编排（2026-12-15 从 lexicon.py 抽出控行数）


def prune_ignored_pairs(ignored_pairs, valid_ids: set[str]) -> list[str]:
    """剔除引用已删卡片的 ignored_pairs 条目（去重保序）。"""
    out: list[str] = []
    seen: set[str] = set()
    for raw in ignored_pairs or ():
        value = str(raw).strip()
        if not value or value in seen or "|" not in value:
            continue
        left, right = value.split("|", 1)
        left, right = left.strip(), right.strip()
        if not left or not right or left == right:
            continue
        if left not in valid_ids or right not in valid_ids:
            continue
        seen.add(value)
        out.append(value)
    return out


def write_payload(
    path,
    cards,
    fillers,
    *,
    label: str = "修改词库",
    record_history: bool = True,
    ignored_pairs=None,
    top_extra=None,
) -> None:
    """唯一写盘入口：先压撤销快照，再备份、合并 hits、0600 原子落盘。"""
    import copy
    import json

    from . import asset_snapshots, lexicon_history
    from .textio import write_text_atomic

    store = _store()
    is_default_store = store._is_default_path(path)
    if record_history:
        lexicon_history.push(path, snapshot_payload(store._read_payload(path)), label)
        asset_snapshots.capture_before_write("lexicon", path, label=label)
    store._backup_payload(path)
    if is_default_store:
        for card in cards:
            card.hits += store._HIT_DELTAS.pop(card.id, 0)
        store._HIT_DELTAS.clear()
    clean_ignored = prune_ignored_pairs(ignored_pairs or [], {c.id for c in cards})
    payload = copy.deepcopy(top_extra or {})
    payload.update(
        {
            "version": store.LEXICON_VERSION,
            "cards": [card.to_dict() for card in cards],
            "fillers": {
                "extra": list(fillers.get("extra") or []),
                "muted": list(fillers.get("muted") or []),
            },
            "ignored_pairs": clean_ignored,
        }
    )
    write_text_atomic(path, json.dumps(payload, ensure_ascii=False, indent=2) + "\n")
    store.chmod_private(path)
    if is_default_store:
        try:
            from . import lexicon_audio

            lexicon_audio.sweep_orphans(cards)
        except Exception:  # noqa: BLE001 - 孤儿清理失败绝不影响词库正常写盘
            log.debug("词库原声孤儿清理失败", exc_info=True)




def top_extra(data: dict) -> dict:
    """顶层未识别字段（原样保留，避免写盘把兼容字段抹掉）。"""
    return {
        key: data[key]
        for key in data
        if key not in {"version", "cards", "fillers", "ignored_pairs"}
    }


def ignored_pairs_from(data: dict) -> list[str]:
    rows = data.get("ignored_pairs") if isinstance(data.get("ignored_pairs"), list) else []
    out: list[str] = []
    for item in rows:
        value = str(item).strip()
        if value and value not in out:
            out.append(value)
    return out


def snapshot_payload(data: dict) -> dict:
    """把盘上内容归一成可回放的整份快照（含未知顶层字段与卡片额外字段）。"""
    import copy

    from . import lexicon as store

    snap = copy.deepcopy(top_extra(data))
    snap.update(
        {
            "version": store.LEXICON_VERSION,
            "cards": [card.to_dict() for card in store.normalize_cards(data.get("cards") or [])],
            "fillers": store._fillers_from(data),
            "ignored_pairs": ignored_pairs_from(data),
        }
    )
    return snap


def history_state(path=None) -> dict:
    from . import lexicon_history

    return lexicon_history.state(path or _store().default_path())


def mutate_store(fn, label: str = "修改词库", path=None, *, record_history: bool = True):
    """通用「读 → 改 → 写」：``fn(cards, fillers, ignored_pairs, data)`` 就地改。

    ``fn`` 返回 ``(result, changed)``；只有 changed 为真才写盘进撤销栈。
    """
    store = _store()
    target = store._target(path)
    with store._LOCK:
        data = store._read_payload(target)
        cards = store.normalize_cards(data.get("cards") or [])
        fillers = store._fillers_from(data)
        ignored = ignored_pairs_from(data)
        result, changed = fn(cards, fillers, ignored, data)
        if changed:
            store._write_payload(
                target,
                cards,
                fillers,
                label=label,
                record_history=record_history,
                ignored_pairs=ignored,
                top_extra=top_extra(data),
            )
        return result


def _apply_snapshot(target, snapshot: dict, label: str) -> None:
    store = _store()
    store._write_payload(
        target,
        store.normalize_cards(snapshot.get("cards") or []),
        store._fillers_from(snapshot),
        label=label,
        record_history=False,
        ignored_pairs=ignored_pairs_from(snapshot),
        top_extra=top_extra(snapshot),
    )


def undo_change(path=None) -> dict:
    """撤销上一步词库写盘；返回 ``{ok, changed, label, history}``。"""
    from . import lexicon_history

    store = _store()
    target = store._target(path)
    with store._LOCK:
        current = snapshot_payload(store._read_payload(target))
        step = lexicon_history.undo(target, current)
        if step is None:
            return {"ok": False, "changed": False, **history_state(target)}
        snapshot, label = step
        _apply_snapshot(target, snapshot, label)
        return {"ok": True, "changed": True, "label": label, **history_state(target)}


def redo_change(path=None) -> dict:
    """重做上一步被撤销的词库写盘。"""
    from . import lexicon_history

    store = _store()
    target = store._target(path)
    with store._LOCK:
        current = snapshot_payload(store._read_payload(target))
        step = lexicon_history.redo(target, current)
        if step is None:
            return {"ok": False, "changed": False, **history_state(target)}
        snapshot, label = step
        _apply_snapshot(target, snapshot, label)
        return {"ok": True, "changed": True, "label": label, **history_state(target)}


def _store():
    from . import lexicon

    return lexicon


# --------------------------------------------------------------------------- 原子合并 / 批量操作（2026-12-15）


def merge_tags(*groups: Iterable[str], limit: int = MAX_TAGS) -> list[str]:
    out: list[str] = []
    for group in groups:
        for item in group or ():
            value = clip(item, 32)
            if value and value not in out:
                out.append(value)
            if len(out) >= limit:
                return out
    return out


def merge_cards_in_place(cards: list[Any], keep_id: str, drop_id: str):
    """把 drop 并进 keep：例句 / 遇见 / 释义 / 笔记 / 标签 / 子卡 / 关联词全部迁移。

    返回 ``(合并后的 keep 卡, 新的 cards 列表)``。找不到 / 自并抛 ``ValueError``。
    """
    keep_id = str(keep_id or "").strip()
    drop_id = str(drop_id or "").strip()
    if not keep_id or not drop_id or keep_id == drop_id:
        raise ValueError("keep_id 与 drop_id 必须是两张不同的卡")
    index = {card.id: card for card in cards}
    keep = index.get(keep_id)
    drop = index.get(drop_id)
    if keep is None or drop is None:
        raise ValueError("找不到要合并的词卡")
    keep.examples = merge_examples(keep.examples, drop.examples, limit=MAX_EXAMPLES)
    keep.encounters = max(1, int(keep.encounters or 1)) + max(1, int(drop.encounters or 1))
    keep.last_seen_at = max(float(keep.last_seen_at or 0), float(drop.last_seen_at or 0))
    keep.created_at = min(
        [x for x in (float(keep.created_at or 0), float(drop.created_at or 0)) if x > 0] or [0.0]
    )
    keep.meaning = merge_meaning(keep.meaning, drop.meaning)
    keep.note = merge_note(keep.note, drop.note)
    keep.tags = merge_tags(keep.tags, drop.tags)
    keep.mastery = max(int(keep.mastery or 0), int(drop.mastery or 0))
    keep.review_count = max(int(keep.review_count or 0), int(drop.review_count or 0))
    keep.lapses = max(int(getattr(keep, "lapses", 0) or 0), int(getattr(drop, "lapses", 0) or 0))
    keep.stability_days = max(
        float(getattr(keep, "stability_days", 0.0) or 0.0),
        float(getattr(drop, "stability_days", 0.0) or 0.0),
    )
    keep.last_review_at = max(
        float(getattr(keep, "last_review_at", 0.0) or 0.0),
        float(getattr(drop, "last_review_at", 0.0) or 0.0),
    )
    keep_next = float(getattr(keep, "next_review_at", 0.0) or 0.0)
    drop_next = float(getattr(drop, "next_review_at", 0.0) or 0.0)
    keep.next_review_at = max(keep_next, drop_next) if (keep_next > 0 or drop_next > 0) else 0.0
    keep.updated_at = time.time()
    if keep.parent_id == drop_id:
        keep.parent_id = ""
    merged_related: list[str] = []
    for raw_rid in (*(keep.related_ids or ()), *(drop.related_ids or ())):
        rid = clip(str(raw_rid or "").strip(), 64)
        if rid and rid not in (keep_id, drop_id) and rid not in merged_related:
            merged_related.append(rid)
            if len(merged_related) >= 12:
                break
    merged_set = set(merged_related)
    for card in cards:
        if card.id == drop_id or card.id == keep_id:
            continue
        if card.parent_id == drop_id:
            card.parent_id = keep_id
        notes = getattr(card, "relation_notes", None)
        has_drop = bool(card.related_ids and drop_id in card.related_ids)
        # 兼容历史单边关联：keep 未满 12 条时顺手把指向 drop 的卡也收入 merged_related。
        if has_drop and card.id not in merged_set and len(merged_related) < 12:
            merged_related.append(card.id)
            merged_set.add(card.id)
        if card.id in merged_set:
            related: list[str] = []
            for rid in card.related_ids or []:
                target = keep_id if rid == drop_id else rid
                if target != card.id and target not in related:
                    related.append(target)
            card.related_ids = related
            if isinstance(notes, dict) and drop_id in notes:
                dropped_note = notes.pop(drop_id)
                if keep_id not in notes:
                    notes[keep_id] = dropped_note
        else:
            if has_drop:
                card.related_ids = [rid for rid in card.related_ids if rid != drop_id]
            if isinstance(notes, dict):
                notes.pop(drop_id, None)
    keep.related_ids = merged_related
    keep_notes = dict(getattr(keep, "relation_notes", None) or {})
    keep_notes.pop(drop_id, None)
    keep_notes.pop(keep_id, None)
    for rid, note in (getattr(drop, "relation_notes", None) or {}).items():
        if rid in merged_set and rid not in keep_notes:
            keep_notes[rid] = note
    keep.relation_notes = {rid: note for rid, note in keep_notes.items() if rid in merged_set}
    cards[:] = [card for card in cards if card.id != drop_id]
    return keep, cards


def batch_delete_cards(cards: list[Any], ids: Iterable[str]) -> list[str]:
    targets = {str(item or "").strip() for item in ids or () if str(item or "").strip()}
    if not targets:
        raise ValueError("ids 不能为空")
    removed = [card.id for card in cards if card.id in targets]
    kept = [card for card in cards if card.id not in targets]
    for removed_id in removed:
        detach_children(kept, removed_id)
    cards[:] = kept
    return removed


def batch_tag_cards(
    cards: list[Any],
    ids: Iterable[str],
    *,
    add: Iterable[str] = (),
    remove: Iterable[str] = (),
) -> list[str]:
    targets = {str(item or "").strip() for item in ids or () if str(item or "").strip()}
    if not targets:
        raise ValueError("ids 不能为空")
    add_rows = [clip(tag, 32) for tag in (add or ()) if clip(tag, 32)]
    remove_rows = {clip(tag, 32) for tag in (remove or ()) if clip(tag, 32)}
    changed: list[str] = []
    for card in cards:
        if card.id not in targets:
            continue
        before = list(card.tags or [])
        tags = [tag for tag in before if tag not in remove_rows]
        for tag in add_rows:
            if tag not in tags:
                tags.append(tag)
        tags = tags[:MAX_TAGS]
        if tags != before:
            card.tags = tags
            changed.append(card.id)
    return changed


def rename_tag_in_place(cards: list[Any], old_tag: str, new_tag: str) -> list[str]:
    """把标签 ``old_tag`` 重命名 / 合并为 ``new_tag``（目标已存在则自动去重合并）。"""
    old = clip(old_tag, 32)
    new = clip(new_tag, 32)
    if not old:
        raise ValueError("旧标签不能为空")
    if not new:
        raise ValueError("新标签不能为空")
    if old == new:
        return []
    changed: list[str] = []
    for card in cards:
        before = list(card.tags or [])
        if old not in before:
            continue
        merged: list[str] = []
        for tag in before:
            value = new if tag == old else tag
            if value and value not in merged:
                merged.append(value)
        merged = merged[:MAX_TAGS]
        if merged != before:
            card.tags = merged
            changed.append(card.id)
    return changed


def delete_tag_in_place(cards: list[Any], tag: str) -> list[str]:
    """全局删除标签：从所有卡上移除（不改其他标签顺序）。"""
    target = clip(tag, 32)
    if not target:
        raise ValueError("标签不能为空")
    changed: list[str] = []
    for card in cards:
        before = list(card.tags or [])
        if target not in before:
            continue
        card.tags = [item for item in before if item != target]
        changed.append(card.id)
    return changed


def migrate_bracket_tags(cards: list[Any]) -> list[str]:
    """把所有卡释义里的「【...】」抽成 tags 并清掉括号（幂等）。"""
    import re

    pattern = re.compile(r"【([^【】]{1,32})】")
    changed: list[str] = []
    for card in cards:
        raw = str(card.meaning or "")
        found = [m.group(1).strip() for m in pattern.finditer(raw) if m.group(1).strip()]
        if not found:
            continue
        cleaned = pattern.sub("", raw).strip()
        card.tags = merge_tags(card.tags, found)
        card.meaning = clip(cleaned, MAX_MEANING)
        changed.append(card.id)
    return changed
