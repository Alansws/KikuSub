"""跨影片个人词库：卡片 schema、搜索 / 匹配、提示词块与原子落盘。

与 :mod:`core.glossary` 是**两个东西**，不要合并：

- `glossary` 是「本片专名必须严格统一」（按媒体指纹隔离、上限 200、`src → dst` 一条法条）；
- 本模块是「我的语言知识」（跨片、长期、可搜、含例句，是**提示**不是法条）。

一个文件两个区段（`cards` + `fillers`），刻意同存：两者都是「我的语言知识」，一次原子写，
用户备份 / 迁移只搬一个文件。并发与落盘有三条硬要求（执行方案 §2.3）：

1. 模块级 ``_LOCK``：所有「读 → 改 → 写」整段持锁（不是只锁写），否则 A 线程读到的旧
   ``fillers`` 会覆盖 B 线程刚写进去的 ``cards``；
2. 落盘后**显式 0600**：``write_text_atomic`` 用 ``mkstemp``，权限受 umask 影响；
3. ``hits`` 只在内存累加（``_HIT_DELTAS``），随**下一次真实写盘**合并进去——每命中一次就
   写盘会让打字卡顿（一次 ``$derived`` 重算可能几十次命中）。

``search`` 与 ``match`` 是两个口径，不要合并实现：前者给人翻找（长尾、子串、多字段），
后者给提示词 / Agent（只认 ``term`` 与 ``wrong_forms``、宁缺勿滥）。
"""

from __future__ import annotations

import copy
import json
import logging
import threading
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Iterable, Literal

from . import lexicon_family, lexicon_ops
from .ja_romaji import auto_romaji
from .lexicon_ops import MAX_EXAMPLE, MAX_MEANING, MAX_NOTE, TermConflictError
from .romaji_kana import fold_script, is_kana_only
from .textio import write_text_atomic

log = logging.getLogger(__name__)

LEXICON_VERSION = 1
MAX_CARDS = 5000
MAX_TERM = 80
MAX_ROMANJI = lexicon_ops.MAX_ROMANJI
#: 例句池上限（2026-12-13 由 5 放宽到 10，定义在 `lexicon_ops` 里与合并逻辑同源）。
MAX_EXAMPLES = lexicon_ops.MAX_EXAMPLES
MAX_WRONG_FORMS = lexicon_ops.MAX_WRONG_FORMS
MAX_TAGS = lexicon_ops.MAX_TAGS

#: 提示词注入上限（执行方案 §2.6：5000 条全塞会撑爆上下文，还会串题材）。
MAX_PROMPT_HITS = 30
#: `search` 空查询返回最近更新的张数。
DEFAULT_SEARCH_LIMIT = 20
#: `match` 的最短有效长度：折叠假名并去空白后短于这个长度的词条不参与匹配。
MIN_MATCH_LEN = 2

KIND_VALUES = ("mishearing", "chunk", "term")
Kind = Literal["mishearing", "chunk", "term"]

# 所有「读 → 改 → 写」整段持这把锁（两个区段耦合在同一文件里的固有风险）。
_LOCK = threading.RLock()
#: 只存在内存里的命中增量：`{card_id: delta}`，下一次真实写盘时合并。
_HIT_DELTAS: dict[str, int] = {}


# --------------------------------------------------------------------------- 路径


def default_path() -> Path:
    """`lexicon.json` 的默认位置，**每次调用时**解析。

    不缓存 `core.paths.LEXICON_PATH`：那个值在 import 时就固定了，而测试与 CLI 都用
    ``KIKUSUB_LEXICON_PATH`` 在运行期指向 tmp（`tests/test_glossary.py` 同款做法）。
    """
    import os

    raw = (os.environ.get("KIKUSUB_LEXICON_PATH") or "").strip()
    if raw:
        return Path(raw).expanduser()
    from . import paths

    return paths.LEXICON_PATH


def _target(path: str | Path | None) -> Path:
    return Path(path) if path else default_path()


def chmod_private(path: Path) -> None:
    """0600 落盘；与 `server/runtime_file.py` 同口径（umask 与既有文件都可能让 0600 落空）。

    公开别名（`_chmod_private` 保留给内部与旧测试）：导出接口写的是**用户数据目录之外**
    的文件，但同样是词条正文，权限口径必须一致。
    """
    import os

    try:
        os.chmod(path, 0o600)
    except OSError:
        pass


#: 兼容旧名（`tests/test_lexicon.py` 与早期实现用过）。
_chmod_private = chmod_private


# --------------------------------------------------------------------------- 归一化


def _clip(value: Any, limit: int) -> str:
    return str(value or "").strip()[:limit]


def normalize_query(text: str) -> str:
    """NFKC + 去首尾空白（唯一实现在 `lexicon_ops.normalize_query`）。"""
    return lexicon_ops.normalize_query(text)


def _fold_key(text: str) -> str:
    """折叠假名后的小写键（唯一实现在 `lexicon_ops.fold_key`）。"""
    return lexicon_ops.fold_key(text)


# --------------------------------------------------------------------------- 卡片


@dataclass
class Card:
    """一张卡：既记「我错过」，也记「它是什么」。

    2026-12-13 起多了两簇字段，都是**可选、零迁移风险**的：

    - 复现统计：``encounters``（遇见过几次）/ ``last_seen_at``（最近一次）；
    - 词族与复习：``parent_id``（衍生自哪张母卡）/ ``related_ids``（横向近形）/
      ``mastery``（0–3 掌握度）/ ``review_count``（复习过几次）/ ``next_review_at``。

    旧 `lexicon.json` 里没有这些键，`from_mapping` 给默认值时**永不丢老卡**：
    `encounters` 回落 `max(1, len(examples))`，`last_seen_at` 回落 `updated_at`。
    """

    id: str = ""
    term: str = ""
    reading: str = ""
    romaji: str = ""
    meaning: str = ""
    preferred_zh: str = ""
    wrong_forms: list[str] = field(default_factory=list)
    kind: str = "chunk"
    tags: list[str] = field(default_factory=list)
    examples: list[dict] = field(default_factory=list)
    note: str = ""
    created_at: float = 0.0
    updated_at: float = 0.0
    hits: int = 0
    encounters: int = 1
    last_seen_at: float = 0.0
    parent_id: str = ""
    related_ids: list[str] = field(default_factory=list)
    relation_notes: dict[str, str] = field(default_factory=dict)
    mastery: int = 0
    review_count: int = 0
    next_review_at: float = 0.0
    # -- 2026-12-15 自适应 SRS（老卡由 mastery 折算） --
    stability_days: float = 0.0
    difficulty: float = 0.3
    lapses: int = 0
    last_review_at: float = 0.0
    srs_version: int = 1
    # 未识别字段原样保留，避免编辑 / 合并把兼容字段抹掉。
    extra: dict = field(default_factory=dict)

    def to_dict(self) -> dict:
        data = copy.deepcopy(self.extra)
        for key, value in vars(self).items():
            if key == "extra":
                continue
            data[key] = copy.deepcopy(value)
        return data

    @classmethod
    def from_mapping(cls, raw: dict | "Card") -> "Card":
        if isinstance(raw, Card):
            return raw
        data = raw if isinstance(raw, dict) else {}
        # `kind` 已降级为静默兼容字段（2026-12-11 词库回归「极简本」）：旧文件照读，
        # 新卡默认 `chunk`，不再作为业务分流或界面分类。
        kind = str(data.get("kind") or "chunk").strip().lower()
        if kind not in KIND_VALUES:
            kind = "chunk"
        wrong = [
            _clip(item, MAX_TERM)
            for item in (data.get("wrong_forms") or data.get("wrong") or [])
            if _clip(item, MAX_TERM)
        ]
        tags = [
            _clip(item, 32)
            for item in (data.get("tags") or [])
            if _clip(item, 32)
        ]
        examples: list[dict] = []
        for item in data.get("examples") or []:
            if not isinstance(item, dict):
                continue
            jp = _clip(item.get("jp"), MAX_EXAMPLE)
            if not jp:
                continue
            row = copy.deepcopy(item)
            row.update(
                {
                    "jp": jp,
                    "zh": _clip(item.get("zh"), MAX_EXAMPLE),
                    "source": _clip(item.get("source"), 120),
                }
            )
            examples.append(row)
            if len(examples) >= MAX_EXAMPLES:
                break
        created = float(data.get("created_at") or 0.0)
        updated = float(data.get("updated_at") or 0.0)
        related = [
            _clip(item, 64) for item in (data.get("related_ids") or []) if _clip(item, 64)
        ]
        # 老卡没有 `encounters`：按「已经留下几条例句」回填，至少 1（永不丢老卡）。
        raw_encounters = data.get("encounters")
        encounters = (
            max(1, int(raw_encounters))
            if isinstance(raw_encounters, (int, float)) and int(raw_encounters) > 0
            else max(1, len(examples))
        )
        mastery = max(0, min(3, int(data.get("mastery") or 0)))
        raw_stability = data.get("stability_days")
        if isinstance(raw_stability, (int, float)) and float(raw_stability) >= 0:
            stability = float(raw_stability)
        else:
            stability = (0.0, 1.0, 3.0, 7.0)[mastery]
        raw_difficulty = data.get("difficulty")
        difficulty = (
            max(0.0, min(10.0, float(raw_difficulty)))
            if isinstance(raw_difficulty, (int, float))
            else 0.3
        )
        known = {
            "id", "term", "reading", "romaji", "meaning", "preferred_zh",
            "wrong_forms", "wrong", "kind", "tags", "examples", "note",
            "created_at", "updated_at", "hits", "encounters", "last_seen_at",
            "parent_id", "related_ids", "mastery", "review_count", "next_review_at",
            "stability_days", "difficulty", "lapses", "last_review_at", "meaning_mode",
            "srs_version", "relation_notes",
        }
        return cls(
            id=_clip(data.get("id"), 64),
            term=_clip(data.get("term"), MAX_TERM),
            reading=_clip(data.get("reading"), MAX_TERM),
            romaji=_clip(data.get("romaji"), MAX_ROMANJI),
            meaning=_clip(data.get("meaning"), MAX_MEANING),
            preferred_zh=_clip(data.get("preferred_zh"), MAX_TERM),
            wrong_forms=_dedupe(wrong)[:MAX_WRONG_FORMS],
            kind=kind,  # type: ignore[arg-type]
            tags=_dedupe(tags)[:MAX_TAGS],
            examples=examples,
            note=_clip(data.get("note"), MAX_NOTE),
            created_at=created,
            updated_at=updated,
            hits=max(0, int(data.get("hits") or 0)),
            encounters=encounters,
            # `last_seen_at` 缺失时回落 `updated_at`：老卡「最近一次遇见」= 最后一次改它。
            last_seen_at=float(data.get("last_seen_at") or updated),
            parent_id=_clip(data.get("parent_id"), 64),
            related_ids=_dedupe(related)[:12],
            relation_notes=lexicon_family.normalize_relation_notes(data.get("relation_notes")),
            mastery=mastery,
            review_count=max(0, int(data.get("review_count") or 0)),
            next_review_at=float(data.get("next_review_at") or 0.0),
            stability_days=stability,
            difficulty=difficulty,
            lapses=max(0, int(data.get("lapses") or 0)),
            last_review_at=float(data.get("last_review_at") or 0.0),
            srs_version=max(1, int(data.get("srs_version") or 1)),
            extra={key: copy.deepcopy(value) for key, value in data.items() if key not in known},
        )


def _dedupe(items: Iterable[str]) -> list[str]:
    seen: dict[str, None] = {}
    for item in items:
        seen.setdefault(item, None)
    return list(seen)


def _new_id(term: str, existing: set[str]) -> str:
    """稳定的卡片 id：同 term 重复收录时不会因为时间不同而抖动。"""
    import hashlib

    seed = normalize_query(term)
    digest = hashlib.sha1(seed.encode("utf-8")).hexdigest()[:8]
    candidate = f"lex_{digest}"
    suffix = 1
    while candidate in existing:
        suffix += 1
        candidate = f"lex_{digest}{suffix}"
    return candidate


def _fill_romaji(card: Card) -> Card:
    """保存 / 读取时自动补读音，**绝不覆盖用户已填的值**。

    三条口径（2026-12-11 词库重构）：

    1. `reading` 空、`romaji` 有 → 罗马音补假名（`gingin → ぎんぎん`，旧数据兼容）；
    2. 纯假名词条：假名从词条折出（`ギンギン → ぎんぎん`），罗马音走快路径；
    3. **带汉字也算**：`romaji` 空时统一交给 `core.ja_romaji.auto_romaji()`（macOS
       系统分词器，带汉字也能秒出 `mimimoto de` / `koufun`）。这一条不出现在前端——
       CLI、Agent、批量导入都走同一条路，前端再写一份映射表就一定会跟这里漂开。
    """
    try:
        # 注意：**不从罗马音反推假名**。带汉字的词条补出 `koufun` 之后反推会得到
        # `こうふん`（看起来对），但 `金玉` → `kingyoku` 反推成 `きんぎょく` 就是
        # 编造读音。假名只从纯假名词条折出来；汉字词条的 `reading` 留空（兼容字段）。
        if is_kana_only(card.term) and not card.reading:
            # 纯假名：词条本身就是读音（片假名词条要折成平假名）。
            card.reading = fold_script(card.term)[:MAX_TERM]
        if not card.romaji:
            romaji = auto_romaji(card.term)
            if romaji:
                card.romaji = romaji[:MAX_ROMANJI]
    except Exception:  # noqa: BLE001 - 补全失败绝不该影响收录
        return card
    return card


#: 兼容旧名（旧测试与第三方脚本引用过）。
_fill_reading = _fill_romaji


def normalize_cards(raw: Iterable[dict | Card]) -> list[Card]:
    """清洗、去重（后写入覆盖同 `id` / 同 `term` 前项）、补假名、按 `updated_at` 淘汰。

    同 `term` 的重复卡按 **term 折叠键** 去重（不是按 id）：用户手改过 id 也仍算同一张，
    否则搜「ギンギン」会冒出两张一模一样的卡。
    """
    result: list[Card] = []
    by_term: dict[str, int] = {}
    by_id: dict[str, int] = {}
    for item in raw or ():
        if not isinstance(item, (dict, Card)):
            continue
        card = _fill_romaji(Card.from_mapping(item))
        if not card.term:
            continue
        term_key = _fold_key(card.term)
        idx = by_term.get(term_key)
        if idx is None and card.id:
            idx = by_id.get(card.id)
        if idx is not None:
            previous = result[idx]
            card.id = card.id or previous.id
            card.created_at = card.created_at or previous.created_at
            card.updated_at = card.updated_at or previous.updated_at
            if previous.id and by_id.get(previous.id) == idx:
                by_id.pop(previous.id, None)
            prev_term = _fold_key(previous.term)
            if prev_term and by_term.get(prev_term) == idx:
                by_term.pop(prev_term, None)
            result[idx] = card
        else:
            idx = len(result)
            result.append(card)
        if card.id:
            by_id[card.id] = idx
        by_term[term_key] = idx

    final: list[Card] = []
    for card in result:
        if not card.id:
            card.id = _new_id(card.term, {c.id for c in final})
        final.append(card)
    if len(final) > MAX_CARDS:
        final = _evict(final, MAX_CARDS)
    return final


def _evict(cards: list[Card], limit: int) -> list[Card]:
    """超限时先淘汰「最旧且 hits == 0」的卡；都被用过就淘汰最旧的（响应里回报 evicted）。"""
    order = sorted(cards, key=lambda c: (c.hits > 0, c.updated_at))
    keep = set(id(card) for card in order[len(order) - limit :])
    return [card for card in cards if id(card) in keep]


# --------------------------------------------------------------------------- 文件


def _empty_payload() -> dict:
    return {
        "version": LEXICON_VERSION,
        "cards": [],
        "fillers": {"extra": [], "muted": []},
        "ignored_pairs": [],
    }


def _read_payload(path: Path) -> dict:
    """读整份文件；不存在 / 损坏都退回空库并 warning（绝不抛给界面）。"""
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except FileNotFoundError:
        return _empty_payload()
    except (OSError, ValueError) as exc:
        log.warning("词库文件损坏，按空库处理：%s（%s）", path, exc)
        return _empty_payload()
    if not isinstance(data, dict):
        log.warning("词库文件结构不是对象，按空库处理：%s", path)
        return _empty_payload()
    return data


def _fillers_from(data: dict) -> dict[str, list[str]]:
    raw = data.get("fillers") if isinstance(data.get("fillers"), dict) else {}
    extra = [str(x).strip() for x in (raw.get("extra") or []) if str(x).strip()]
    muted = [str(x).strip() for x in (raw.get("muted") or []) if str(x).strip()]
    return {"extra": _dedupe(extra), "muted": _dedupe(muted)}


def _backup_payload(path: Path) -> None:
    """写盘前把上一份**非空**词库滚动备份到同目录 `<name>.bak`（0600）。

    为什么只备份非空：`lexicon.json` 被意外空写时，真正要救的是「上一次有内容的那份」；
    如果空库也照写一份 `.bak`，第一次事故之后的每次空写都会把唯一的备份挤掉，等于没备份。
    备份失败只 warning——它是保险丝，不该让一次正常保存失败。
    """
    try:
        raw = path.read_text(encoding="utf-8")
        data = json.loads(raw)
    except (OSError, ValueError):
        return
    cards = data.get("cards") if isinstance(data, dict) else None
    if not cards:
        return
    try:
        backup = path.with_name(f"{path.name}.bak")
        write_text_atomic(backup, raw)
        chmod_private(backup)
    except OSError as exc:  # pragma: no cover - 磁盘满 / 只读目录
        log.warning("词库滚动备份失败：%s（%s）", path, exc)


# 写盘 / 撤销 / 改写的存储编排在 lexicon_ops（控行数），这里保留公开别名。
_write_payload = lexicon_ops.write_payload
history_state = lexicon_ops.history_state
_mutate = lexicon_ops.mutate_store
undo_change = lexicon_ops.undo_change
redo_change = lexicon_ops.redo_change
_top_extra = lexicon_ops.top_extra
_ignored_pairs_from = lexicon_ops.ignored_pairs_from


def load_cards(path: str | Path | None = None) -> list[Card]:
    """读取全部卡片（损坏时返回空库 + warning）。"""
    target = _target(path)
    with _LOCK:
        data = _read_payload(target)
        return normalize_cards(data.get("cards") or [])


def load_fillers(path: str | Path | None = None) -> dict[str, list[str]]:
    """读取句首词表两段：`extra`（用户新加，归安全档）/ `muted`（明确别删）。"""
    target = _target(path)
    with _LOCK:
        return _fillers_from(_read_payload(target))


# --------------------------------------------------------------------------- 写


def upsert_card(raw: dict | Card, path: str | Path | None = None) -> dict:
    """新增或按 `id` / 同 `term` 更新一张卡；返回落盘后的卡（含自动补的 `reading` / `id`）。

    整段「读 → 改 → 写」持锁：否则并发的词表增删会被这次写冲掉。
    批量场景走 :func:`upsert_cards`（一次读写），不要把这条循环调用——每次都要重写整份 JSON。

    2026-12-13 起返回的卡里多了 ``action`` / ``added_examples`` 两个**说明字段**：
    前端 toast 要能分清「新建了」「改好了」「又遇见一次（第 3 次）· 追加了本句例句」。
    它们不落盘（`_write_payload` 写的是 `Card.to_dict()`）。
    """
    target = _target(path)
    with _LOCK:
        index = _CardIndex(load_cards(target))
        fillers = load_fillers(target)
        card, meta = _apply_upsert(index, raw)
        raw_data = _read_payload(target)
        _write_payload(
            target, index.cards, fillers,
            label=("编辑词条" if meta.get("action") == "updated" else "收录词条"),
            top_extra=_top_extra(raw_data),
            ignored_pairs=_ignored_pairs_from(raw_data),
        )
        return {**card.to_dict(), **meta}


def upsert_cards(items: Iterable[dict | Card], path: str | Path | None = None) -> int:
    """批量 upsert（一次读、一次写），返回落盘后的张数。

    批量导入 5000 张必须走这条：单条 :func:`upsert_card` 每次都要重写整份 JSON，
    循环调用是 O(n²)（实测 5000 张要 10 秒）。这里同时维护 id / term 索引，
    查重也是 O(1)。
    """
    target = _target(path)
    with _LOCK:
        cards = load_cards(target)
        fillers = load_fillers(target)
        index = _CardIndex(cards)
        for item in items or ():
            _apply_upsert(index, item)
        raw_data = _read_payload(target)
        _write_payload(
            target, index.cards, fillers,
            label="批量更新词条", top_extra=_top_extra(raw_data),
            ignored_pairs=_ignored_pairs_from(raw_data),
        )
        return len(index.cards)


class _CardIndex:
    """`cards` 的 id / term 折叠键双重索引（upsert 查重用）。"""

    def __init__(self, cards: list[Card]) -> None:
        self.cards = cards
        self.by_id: dict[str, int] = {}
        self.by_term: dict[str, int] = {}
        for position, card in enumerate(cards):
            self._index_at(position, card)

    def _index_at(self, position: int, card: Card) -> None:
        if card.id:
            self.by_id[card.id] = position
        self.by_term[_fold_key(card.term)] = position

    def find(self, incoming: Card) -> int:
        if incoming.id and incoming.id in self.by_id:
            return self.by_id[incoming.id]
        return self.by_term.get(_fold_key(incoming.term), -1)

    def put(self, position: int, card: Card) -> None:
        old = self.cards[position]
        if old.id and self.by_id.get(old.id) == position:
            del self.by_id[old.id]
        old_key = _fold_key(old.term)
        if old_key and self.by_term.get(old_key) == position:
            del self.by_term[old_key]
        self.cards[position] = card
        self._index_at(position, card)

    def append(self, card: Card) -> None:
        self.cards.append(card)
        self._index_at(len(self.cards) - 1, card)

    def drop_oldest_if_over(self) -> None:
        if len(self.cards) <= MAX_CARDS:
            return
        self.cards = _evict(self.cards, MAX_CARDS)
        self.by_id = {}
        self.by_term = {}
        for position, card in enumerate(self.cards):
            self._index_at(position, card)


def _apply_upsert(index: _CardIndex, raw: dict | Card) -> tuple[Card, dict]:
    """把一张卡合并进索引（就地），返回 ``(合并后的卡, 这次做了什么)``。

    两条路径刻意分开（2026-12-13，用户实测 `ゆっくり` 的老例句被覆盖掉之后定的）：

    - **编辑**（请求带了 `id`）：原地改字段，``encounters`` 不动——改错别字不等于
      又遇见了一次；
    - **再次遇见**（没带 `id`，但 `term` 折叠后命中已有卡）：``encounters += 1``、
      刷新 ``last_seen_at``、例句**去重追加**、释义与备注非破坏性合并。

    ``meta`` 形状：``{"action": "created"|"updated"|"encountered", "added_examples": n}``。
    """
    now = time.time()
    incoming = _fill_romaji(Card.from_mapping(raw))
    if not incoming.term:
        raise ValueError("term 不能为空")
    # 请求体统一成 dict：批量导入传的是 `Card` 对象（`parse_bulk_text` 的产物），
    # 而「这次提了哪些字段」的判断必须有键名可用，否则合并逻辑会被整段跳过。
    request: dict = raw.to_dict() if isinstance(raw, Card) else (raw if isinstance(raw, dict) else {})
    carried_id = bool(str(request.get("id") or "").strip())
    position = index.find(incoming)
    if position >= 0:
        card = index.cards[position]
        is_edit = carried_id
        if is_edit:
            other_pos = index.by_term.get(_fold_key(incoming.term), -1)
            if other_pos >= 0 and other_pos != position:
                other = index.cards[other_pos]
                if other.id != card.id:
                    raise TermConflictError(
                        f"词库中已存在「{other.term}」",
                        conflict_id=other.id,
                        conflict_term=other.term,
                        incoming_id=card.id,
                    )
        # 局部更新：请求里**没提**的字段沿用旧值。前端只发改过的/非空字段，缺字段
        # 不等于「把它清空」；尤其是手改过的 `romaji`，不能被自动补全抢回去。
        if isinstance(raw, dict):
            for names, key in (
                (("reading",), "reading"),
                (("romaji",), "romaji"),
                (("meaning",), "meaning"),
                (("preferred_zh",), "preferred_zh"),
                # 兼容旧客户端的 `wrong` 别名：两个键名都算「这次提了这件事」。
                (("wrong_forms", "wrong"), "wrong_forms"),
                (("tags",), "tags"),
                (("examples",), "examples"),
                (("note",), "note"),
                (("kind",), "kind"),
                (("parent_id",), "parent_id"),
                (("related_ids",), "related_ids"),
                (("relation_notes",), "relation_notes"),
                (("mastery",), "mastery"),
                (("review_count",), "review_count"),
                (("next_review_at",), "next_review_at"),
                (("stability_days",), "stability_days"),
                (("difficulty",), "difficulty"),
                (("lapses",), "lapses"),
                (("last_review_at",), "last_review_at"),
            ):
                if any(name in raw for name in names):
                    continue
                setattr(incoming, key, getattr(card, key))
        meta = {"action": "updated", "added_examples": 0}
        if is_edit:
            # 改词条后不能让旧读音残留：`ドキドキする` 改成别的词，`reading`
            # 还留着「どきどきすること」是一眼可见的脏数据（用户实测到过）。
            _refresh_derived(incoming, card, request)
        else:
            meaning_mode = str(raw.get("meaning_mode") or "append").strip().lower() if isinstance(raw, dict) else "append"
            plan = lexicon_ops.plan_encounter(card, request, now=now, meaning_mode=meaning_mode)
            incoming.examples = plan["examples"]
            incoming.meaning = plan["meaning"]
            incoming.note = plan["note"]
            incoming.encounters = plan["encounters"]
            incoming.last_seen_at = plan["last_seen_at"]
            # 再次遇见但这次没带新例句：沿用旧的，别把例句池清空。
            meta = {"action": "encountered", "added_examples": plan["added_examples"]}
        incoming.id = card.id
        incoming.created_at = card.created_at or now
        incoming.updated_at = now
        if is_edit:
            # 编辑不动复现次数，也不动「最近一次遇见」（那只由真正的遇见推进）。
            incoming.encounters = max(1, int(card.encounters or 1))
            incoming.last_seen_at = card.last_seen_at or card.updated_at or now
        # 编辑不该清零命中次数：hits 只由 match / 速查推进
        incoming.hits = card.hits + _HIT_DELTAS.pop(card.id, 0)
        index.put(position, incoming)
        return incoming, meta
    incoming.id = incoming.id or _new_id(incoming.term, set(index.by_id))
    incoming.created_at = now
    incoming.updated_at = now
    incoming.encounters = max(1, int(incoming.encounters or 1))
    incoming.last_seen_at = incoming.last_seen_at or now
    index.append(incoming)
    index.drop_oldest_if_over()
    return incoming, {"action": "created", "added_examples": len(incoming.examples)}


def _refresh_derived(incoming: Card, previous: Card, raw: dict) -> None:
    """改词条时同步纠正**派生字段**，但绝不覆盖用户手填的值。

    只有两种情况会重算：

    - `reading`（假名）在旧卡上是「从纯假名词条折出来的」或为空 → 重新折/清空；
    - `romaji` 在旧卡上等于 `ja_romaji` 对**旧词条**的自动结果 → 按新词条重算。

    判据是「旧值是否恰好等于系统会对旧词条算出的值」——这是唯一能区分
    「用户手写 `karada`」与「系统给 `身体` 的 `shintai`」的确定性办法。
    """
    if lexicon_ops.fold_key(incoming.term) == lexicon_ops.fold_key(previous.term):
        return
    old_term = previous.term
    if "reading" not in raw:
        auto_old = fold_script(old_term) if is_kana_only(old_term) else ""
        if not previous.reading or previous.reading == auto_old:
            incoming.reading = fold_script(incoming.term) if is_kana_only(incoming.term) else ""
    if "romaji" not in raw:
        auto_old = auto_romaji(old_term)
        if not previous.romaji or (auto_old and previous.romaji == auto_old):
            incoming.romaji = auto_romaji(incoming.term)


def delete_card(card_id: str, path: str | Path | None = None) -> int:
    """删一张卡，返回删除后的剩余张数。

    2026-12-13：删母卡时**自动解绑**指向它的衍生卡（`parent_id` 清空），
    衍生卡保留为独立卡——绝不级联误删用户手写的笔记。
    """
    target = _target(path)
    with _LOCK:
        data = _read_payload(target)
        cards = normalize_cards(data.get("cards") or [])
        fillers = _fillers_from(data)
        removed = str(card_id or "").strip()
        kept = [card for card in cards if card.id != removed]
        _HIT_DELTAS.pop(removed, None)
        if len(kept) != len(cards):
            lexicon_ops.detach_children(kept, removed)
            _write_payload(
                target, kept, fillers,
                label="删除词条", top_extra=_top_extra(data),
                ignored_pairs=_ignored_pairs_from(data),
            )
        return len(kept)


def set_fillers(
    *,
    extra: Iterable[str] | None = None,
    muted: Iterable[str] | None = None,
    path: str | Path | None = None,
) -> dict[str, list[str]]:
    """整段替换句首词表（传 None 表示不动那一段）。"""
    target = _target(path)
    with _LOCK:
        data = _read_payload(target)
        cards = normalize_cards(data.get("cards") or [])
        fillers = _fillers_from(data)
        if extra is not None:
            fillers["extra"] = _dedupe([str(x).strip() for x in extra if str(x).strip()])
        if muted is not None:
            fillers["muted"] = _dedupe([str(x).strip() for x in muted if str(x).strip()])
        _write_payload(target, cards, fillers, label="修改句首词表", top_extra=_top_extra(data), ignored_pairs=_ignored_pairs_from(data))
        return fillers


def update_fillers(
    *,
    add_extra: str = "",
    add_muted: str = "",
    remove_extra: str = "",
    remove_muted: str = "",
    path: str | Path | None = None,
) -> dict[str, list[str]]:
    """单条增删（CLI 的 `fillers add` / `mute` / `unmute` 走这里）。"""
    target = _target(path)
    with _LOCK:
        data = _read_payload(target)
        cards = normalize_cards(data.get("cards") or [])
        fillers = _fillers_from(data)
        if add_extra.strip():
            fillers["extra"] = _dedupe(fillers["extra"] + [add_extra.strip()])
        if add_muted.strip():
            fillers["muted"] = _dedupe(fillers["muted"] + [add_muted.strip()])
        if remove_extra.strip():
            fillers["extra"] = [x for x in fillers["extra"] if x != remove_extra.strip()]
        if remove_muted.strip():
            fillers["muted"] = [x for x in fillers["muted"] if x != remove_muted.strip()]
        _write_payload(target, cards, fillers, label="修改句首词表", top_extra=_top_extra(data), ignored_pairs=_ignored_pairs_from(data))
        return fillers


def replace_all(cards: Iterable[dict | Card], path: str | Path | None = None) -> int:
    """整表导入（保留既有 `fillers`），返回导入后的张数。"""
    target = _target(path)
    with _LOCK:
        data = _read_payload(target)
        fillers = _fillers_from(data)
        now = time.time()
        normalized: list[Card] = []
        for item in cards or ():
            card = _fill_romaji(Card.from_mapping(item))
            if not card.term:
                continue
            card.created_at = card.created_at or now
            card.updated_at = card.updated_at or now
            normalized.append(card)
        stored = normalize_cards(normalized)
        _write_payload(
            target, stored, fillers,
            label="整表替换词库", top_extra=_top_extra(data),
            ignored_pairs=_ignored_pairs_from(data),
        )
        return len(stored)


# --------------------------------------------------------------------------- 搜索


def backfill_romaji(path: str | Path | None = None) -> dict:
    """给所有 `romaji` 为空的历史词条补罗马音并落盘（一次读写）。

    返回 `{updated, total, missing}`：`updated` 是这次真的从空变非空的张数，
    `missing` 是补完仍为空（无法确定性转写，需要用户手填）的张数。
    一条读 + 一条写，不逐卡 `upsert_card`（5000 张会重写 5000 次整份 JSON）。
    """
    target = _target(path)
    with _LOCK:
        data = _read_payload(target)
        raw_cards = [item for item in (data.get("cards") or []) if isinstance(item, dict)]
        before = {
            str(item.get("id") or ""): str(item.get("romaji") or "").strip()
            for item in raw_cards
        }
        cards = normalize_cards(raw_cards)
        updated = 0
        missing = 0
        for card in cards:
            if not card.romaji:
                missing += 1
            elif not before.get(card.id, ""):
                updated += 1
        fillers = _fillers_from(data)
        if updated:
            _write_payload(
                target, cards, fillers,
                label="补齐罗马音", top_extra=_top_extra(data),
                ignored_pairs=_ignored_pairs_from(data),
            )
        return {"updated": updated, "total": len(cards), "missing": missing}


def lexicon_stats(cards: Iterable[Card], *, now: float | None = None) -> dict:
    """词库统计（实现在 :func:`core.lexicon_ops.lexicon_stats`，与前端同源）。

    2026-12-13 修「来源 48 部片」：来源按**影片名**聚合（剥掉尾部时间码），
    另加 `encounters_total` / `repeated` 两个复现指标。
    """
    return lexicon_ops.lexicon_stats(cards, now=now)


#: `search_cards(sort=...)` 的四个合法口径（前端下拉的唯一定义处）。
SEARCH_SORTS = lexicon_ops.SEARCH_SORTS


def search_cards(
    query: str,
    *,
    tags: Iterable[str] | None = None,
    kind: str = "",
    limit: int = 0,
    sort: str = "updated_desc",
    path: str | Path | None = None,
) -> dict:
    """人用的搜索：多字段子串、长尾、允许很散。空查询返回最近更新的 20 张。

    搜索字段（2026-12-11 重构后）：`term` / `romaji`（**忽略空格与连字符**）/
    `reading` / `meaning` / `note` / `examples[].jp` / `examples[].source`。
    `kind` 仍可作为显式过滤器传入（向后兼容），但不再有权重、也不再有默认值。
    打分与排序规则在 :mod:`core.lexicon_ops`（纯函数、可单测）。
    """
    tag_filter = {str(t).strip() for t in (tags or ()) if str(t).strip()}
    kind_filter = str(kind or "").strip().lower()
    cards = load_cards(path)
    if tag_filter or kind_filter:
        cards = [
            card
            for card in cards
            if (not tag_filter or tag_filter & set(card.tags))
            and (not kind_filter or card.kind == kind_filter)
        ]
    ranked = lexicon_ops.rank_cards(
        cards,
        query,
        limit=max(1, int(limit or DEFAULT_SEARCH_LIMIT)),
        sort=sort,
    )
    order = str(sort or "updated_desc").strip().lower()
    return {
        "items": [c.to_dict() for c in ranked["items"]],
        "total": ranked["total"],
        "sort": order if order in SEARCH_SORTS else "updated_desc",
    }


# --------------------------------------------------------------------------- 匹配（给提示词 / Agent）


def match_cards(
    texts: Iterable[str],
    *,
    limit: int = MAX_PROMPT_HITS,
    path: str | Path | None = None,
) -> dict:
    """按当前批次字幕做预匹配（**只认 `term` 与 `wrong_forms`**，宁缺勿滥）。

    排序与门槛规则在 :func:`core.lexicon_ops.rank_matches`。
    """
    ranked = lexicon_ops.rank_matches(load_cards(path), texts, limit=limit)
    picked = ranked["rows"]
    for row in picked:
        _HIT_DELTAS[row["card"].id] = _HIT_DELTAS.get(row["card"].id, 0) + 1
    return {
        "items": [
            {
                "id": row["card"].id,
                "term": row["card"].term,
                "matched": row["matched"],
                "kind": row["card"].kind,
                "preferred_zh": row["card"].preferred_zh,
                "count": row["count"],
            }
            for row in picked
        ],
        "count": len(picked),
        "total": ranked["total"],
        "redacted": False,
    }


# --------------------------------------------------------------------------- 提示词块


def format_prompt_block(
    hits: Iterable[dict],
    *,
    sensitive: bool = False,
    limit: int = MAX_PROMPT_HITS,
) -> str:
    """把命中项格式化成**仅供参考**的提示词块；空命中返回空串。

    必须与 `core.glossary.format_prompt_block` 的块分开命名（一个是「必须严格统一」，
    一个是「仅供参考」），混在一起模型会把个人库当法条执行。

    ``sensitive=True`` 时**只输出 `wrong_forms` 与 `term`**（错写对照是纯听写信息），
    绝不输出 `meaning` / `preferred_zh` / `examples`——后者发到云端等于把台词内容漏出去。
    """
    items = [item for item in (hits or ()) if isinstance(item, dict)]
    if not items:
        return ""
    lines = ["【个人词库（本片命中，仅供参考；不要当成术语强制约束）】"]
    used = 0
    for item in items:
        card = item.get("card") if isinstance(item.get("card"), dict) else item
        term = str(card.get("term") or "").strip()
        if not term:
            continue
        wrong = [str(x).strip() for x in (card.get("wrong_forms") or []) if str(x).strip()]
        count = item.get("count")
        suffix = f"（这批出现 {count} 次）" if count else ""
        if wrong:
            lines.append(f"- 错写 {' / '.join(wrong[:4])} → 正确写法 {term}{suffix}")
        else:
            lines.append(f"- 语块 {term}{suffix}")
        if sensitive:
            used += 1
            if used >= limit:
                break
            continue
        preferred = str(card.get("preferred_zh") or "").strip()
        meaning = str(card.get("meaning") or "").strip()
        example = ""
        examples = card.get("examples") or []
        if isinstance(examples, list) and examples and isinstance(examples[0], dict):
            example = str(examples[0].get("jp") or "").strip()
        tail: list[str] = []
        if preferred:
            tail.append(f"惯用译法：{preferred}")
        if meaning:
            tail.append(meaning)
        if example:
            tail.append(f"例句：{example}")
        if tail:
            lines[-1] += f"（{'；'.join(tail)}）"
        used += 1
        if used >= limit:
            break
    if sensitive:
        log.info("lexicon_inject blocked_fields=semantic")
    return "\n".join(lines) if len(lines) > 1 else ""


# --------------------------------------------------------------------------- 导入 / 导出


def parse_bulk_text(text: str) -> list[Card]:
    """纯文本导入（实现在 :func:`core.lexicon_ops.parse_bulk_text`）。

    每行 `词条<TAB>罗马音<TAB>释义`（Tab 硬分隔，释义里可以有空格）。
    """
    return lexicon_ops.parse_bulk_text(text)


#: `import_payload` 的两种口径。
IMPORT_REPLACE = "replace"
IMPORT_MERGE = "merge"
IMPORT_MODES = (IMPORT_REPLACE, IMPORT_MERGE)
DEFAULT_IMPORT_MODE = IMPORT_REPLACE


def import_payload(
    payload: Any,
    *,
    path: str | Path | None = None,
    mode: str = DEFAULT_IMPORT_MODE,
) -> dict:
    """导入卡片（JSON 卡数组 / 纯文本 Tab），返回 `{imported, skipped, mode}`。

    两种口径，**默认仍是整表替换**（恢复备份的语义，2026-12-09 前的唯一行为）：

    - ``replace`` —— 整表替换。给「我在表格里改完导回来」「恢复备份」用；
    - ``merge`` —— 并入现有词库（按 `id` / `term` upsert，冲突时以导入的为准）。
      给「手边攒了十几行新词，加进去」用。

    为什么不能只有 replace：导入是**不可撤销**的跨片删除。原来设置页只有一个「导入」
    按钮，用户贴三行新词点一下，整份词库就没了（实测：导入 1 条新词后列表剩 0 条，
    因为那行文本自己都没解析成功）。界面默认走 `merge`，`replace` 要显式选。
    """
    normalized = str(mode or DEFAULT_IMPORT_MODE).strip().lower()
    if normalized not in IMPORT_MODES:
        raise ValueError(f"不支持的导入方式：{mode}（仅支持 replace / merge）")
    if isinstance(payload, str):
        incoming: list[Any] = parse_bulk_text(payload)
    elif isinstance(payload, dict):
        raw_cards = payload.get("cards")
        incoming = list(raw_cards) if isinstance(raw_cards, list) else []
    elif isinstance(payload, list):
        incoming = list(payload)
    else:
        incoming = []
    before = {_fold_key(card.term) for card in load_cards(path)}
    kept = [
        item
        for item in incoming
        if isinstance(item, (dict, Card)) and Card.from_mapping(item).term
    ]
    if normalized == IMPORT_MERGE:
        upsert_cards(kept, path)
    else:
        replace_all(kept, path)
    after_by_key = {_fold_key(c.term): c for c in load_cards(path)}
    seen_added: set[str] = set()
    added: list[dict[str, str]] = []
    for item in kept:
        key = _fold_key(Card.from_mapping(item).term)
        if key in before or key in seen_added:
            continue
        seen_added.add(key)
        saved = after_by_key.get(key)
        if saved is not None:
            added.append({"id": saved.id, "term": saved.term})
    return {
        "imported": len(added),
        "skipped": len(incoming) - len(kept),
        "mode": normalized,
        "added": added,
    }


__all__ = [
    "LEXICON_VERSION",
    "MAX_CARDS",
    "MAX_PROMPT_HITS",
    "Card",
    "default_path",
    "chmod_private",
    "normalize_query",
    "normalize_cards",
    "load_cards",
    "load_fillers",
    "upsert_card",
    "delete_card",
    "set_fillers",
    "update_fillers",
    "replace_all",
    "search_cards",
    "SEARCH_SORTS",
    "lexicon_stats",
    "backfill_romaji",
    "match_cards",
    "format_prompt_block",
    "parse_bulk_text",
    "import_payload",
    "IMPORT_MODES",
    "DEFAULT_IMPORT_MODE",
]
