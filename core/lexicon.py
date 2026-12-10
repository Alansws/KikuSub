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

import json
import logging
import re
import threading
import time
import unicodedata
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Iterable, Literal

from .dual_review import fold_kana
from .ja_romaji import auto_romaji
from .romaji_kana import fold_script, is_kana_only
from .textio import write_text_atomic

log = logging.getLogger(__name__)

LEXICON_VERSION = 1
MAX_CARDS = 5000
MAX_TERM = 80
MAX_MEANING = 200
MAX_ROMANJI = 80
MAX_EXAMPLE = 240
MAX_EXAMPLES = 5
MAX_WRONG_FORMS = 12
MAX_NOTE = 400
MAX_TAGS = 12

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

_ASCII_LETTER = re.compile(r"[A-Za-z]")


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
    """NFKC + 去首尾空白（搜索口径的第一步，唯一实现）。"""
    return unicodedata.normalize("NFKC", str(text or "")).strip()


def _fold_key(text: str) -> str:
    """折叠假名后的小写键：`キンキン` 与 `きんきん` 自动等价。"""
    return fold_kana(normalize_query(text)).lower()


def _is_ascii_token(text: str) -> bool:
    return bool(_ASCII_LETTER.search(text)) and all(ord(ch) < 0x80 for ch in text)


# --------------------------------------------------------------------------- 卡片


@dataclass
class Card:
    """一张卡：既记「我错过」，也记「它是什么」。"""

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

    def to_dict(self) -> dict:
        return {
            "id": self.id,
            "term": self.term,
            "reading": self.reading,
            "romaji": self.romaji,
            "meaning": self.meaning,
            "preferred_zh": self.preferred_zh,
            "wrong_forms": list(self.wrong_forms),
            "kind": self.kind,
            "tags": list(self.tags),
            "examples": [dict(item) for item in self.examples],
            "note": self.note,
            "created_at": self.created_at,
            "updated_at": self.updated_at,
            "hits": self.hits,
        }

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
            examples.append(
                {
                    "jp": jp,
                    "zh": _clip(item.get("zh"), MAX_EXAMPLE),
                    "source": _clip(item.get("source"), 120),
                }
            )
            if len(examples) >= MAX_EXAMPLES:
                break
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
            created_at=float(data.get("created_at") or 0.0),
            updated_at=float(data.get("updated_at") or 0.0),
            hits=max(0, int(data.get("hits") or 0)),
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
    by_key: dict[str, Card] = {}
    order: list[str] = []
    for item in raw or ():
        if not isinstance(item, (dict, Card)):
            continue
        card = _fill_romaji(Card.from_mapping(item))
        if not card.term:
            continue
        # id 优先、否则按 term 折叠键；两者都指向「同一张卡」
        key = f"id:{card.id}" if card.id else f"term:{_fold_key(card.term)}"
        term_key = f"term:{_fold_key(card.term)}"
        alias = next((k for k in (key, term_key) if k in by_key), "")
        if alias:
            # 保留既有位置与 id / created_at，值以这次写入的为准
            previous = by_key.pop(alias)
            order = [k for k in order if k != alias]
            card.id = card.id or previous.id
            card.created_at = card.created_at or previous.created_at
            card.updated_at = card.updated_at or previous.updated_at
            key = alias
        by_key[key] = card
        order.append(key)

    final: list[Card] = []
    for key in order:
        card = by_key[key]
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


def _read_payload(path: Path) -> dict:
    """读整份文件；不存在 / 损坏都退回空库并 warning（绝不抛给界面）。"""
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except FileNotFoundError:
        return {"version": LEXICON_VERSION, "cards": [], "fillers": {"extra": [], "muted": []}}
    except (OSError, ValueError) as exc:
        log.warning("词库文件损坏，按空库处理：%s（%s）", path, exc)
        return {"version": LEXICON_VERSION, "cards": [], "fillers": {"extra": [], "muted": []}}
    if not isinstance(data, dict):
        log.warning("词库文件结构不是对象，按空库处理：%s", path)
        return {"version": LEXICON_VERSION, "cards": [], "fillers": {"extra": [], "muted": []}}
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


def _write_payload(path: Path, cards: list[Card], fillers: dict[str, list[str]]) -> None:
    _backup_payload(path)
    # 合并只在内存里累加的 hits（必须合并，不能重读文件覆盖）
    for card in cards:
        card.hits += _HIT_DELTAS.pop(card.id, 0)
    _HIT_DELTAS.clear()
    payload = {
        "version": LEXICON_VERSION,
        "cards": [card.to_dict() for card in cards],
        "fillers": {
            "extra": list(fillers.get("extra") or []),
            "muted": list(fillers.get("muted") or []),
        },
    }
    write_text_atomic(path, json.dumps(payload, ensure_ascii=False, indent=2) + "\n")
    chmod_private(path)


# --------------------------------------------------------------------------- 读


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
    """
    target = _target(path)
    with _LOCK:
        index = _CardIndex(load_cards(target))
        fillers = load_fillers(target)
        card = _apply_upsert(index, raw)
        _write_payload(target, index.cards, fillers)
        return card.to_dict()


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
        _write_payload(target, index.cards, fillers)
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


def _apply_upsert(index: _CardIndex, raw: dict | Card) -> Card:
    """把一张卡合并进索引（就地），返回合并后的卡。"""
    now = time.time()
    incoming = _fill_romaji(Card.from_mapping(raw))
    if not incoming.term:
        raise ValueError("term 不能为空")
    position = index.find(incoming)
    if position >= 0:
        card = index.cards[position]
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
            ):
                if any(name in raw for name in names):
                    continue
                setattr(incoming, key, getattr(card, key))
        incoming.id = card.id
        incoming.created_at = card.created_at or now
        incoming.updated_at = now
        # 编辑不该清零命中次数：hits 只由 match / 速查推进
        incoming.hits = card.hits + _HIT_DELTAS.pop(card.id, 0)
        index.put(position, incoming)
        return incoming
    incoming.id = incoming.id or _new_id(incoming.term, set(index.by_id))
    incoming.created_at = now
    incoming.updated_at = now
    index.append(incoming)
    index.drop_oldest_if_over()
    return incoming


def delete_card(card_id: str, path: str | Path | None = None) -> int:
    """删一张卡，返回删除后的剩余张数。"""
    target = _target(path)
    with _LOCK:
        data = _read_payload(target)
        cards = normalize_cards(data.get("cards") or [])
        fillers = _fillers_from(data)
        kept = [card for card in cards if card.id != str(card_id or "").strip()]
        _HIT_DELTAS.pop(str(card_id or "").strip(), None)
        if len(kept) != len(cards):
            _write_payload(target, kept, fillers)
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
        _write_payload(target, cards, fillers)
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
        _write_payload(target, cards, fillers)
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
        _write_payload(target, stored, fillers)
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
            _write_payload(target, cards, fillers)
        return {"updated": updated, "total": len(cards), "missing": missing}


def lexicon_stats(cards: Iterable[Card], *, now: float | None = None) -> dict:
    """词库的紧凑统计（页头统计条与 `GET /api/lexicon` 共用，纯函数）。

    三个数字回答三个真实问题：**总共有多少**、**这周新学了什么**、
    **还有多少条没写中文释义**（看片时来不及写的那些，事后要一批补齐）。
    `top_sources` 只列前 5 部片：列表页不需要「来源全表」，那是导出的事。
    """
    items = list(cards or ())
    stamp = time.time() if now is None else float(now)
    week = 7 * 24 * 3600
    month = 30 * 24 * 3600
    sources: dict[str, int] = {}
    with_meaning = 0
    added_7d = 0
    added_30d = 0
    for card in items:
        if str(card.meaning or "").strip():
            with_meaning += 1
        created = float(card.created_at or 0.0)
        if created and stamp - created <= week:
            added_7d += 1
        if created and stamp - created <= month:
            added_30d += 1
        for example in card.examples or ():
            source = str(example.get("source") or "").strip()
            if source:
                sources[source] = sources.get(source, 0) + 1
    top = sorted(sources.items(), key=lambda row: (-row[1], row[0]))[:5]
    return {
        "total": len(items),
        "with_meaning": with_meaning,
        "missing_meaning": len(items) - with_meaning,
        "added_7d": added_7d,
        "added_30d": added_30d,
        "sources_count": len(sources),
        "top_sources": [{"source": name, "count": count} for name, count in top],
    }


def _compact(text: str) -> str:
    """折叠假名并去掉空白 / 连字符：`te manko`、`temanko`、`te-manko` 等价。"""
    return re.sub(r"[\s\-]", "", _fold_key(text))


def _search_score(
    card: Card, needle_folded: str, needle_raw: str, needle_compact: str
) -> int:
    """命中档位：词条精确 > 词条 > 读音 > 释义 / 备注 / 例句 / 出处。

    `kind`（错听 / 语块 / 专名）**不参与**打分与分流（2026-12-11：个人词库回归
    「极简词汇本」，分类不再是业务逻辑）。
    """
    if _fold_key(card.term) == needle_folded:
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
    if needle_folded in _fold_key(card.term):
        return 3
    return -1


#: `search_cards(sort=...)` 的四个合法口径（前端下拉的唯一定义处）。
SEARCH_SORTS = ("updated_desc", "created_desc", "romaji_asc", "missing_meaning_first")


def _sort_key(sort: str):
    """排序键；未知值回落到「最近更新」。"""
    if sort == "created_desc":
        return lambda c: (-c.created_at, c.term)
    if sort == "romaji_asc":
        # 没罗马音的排最后（它们多半是还没补全的词条，不该占住列表顶部）。
        return lambda c: (not c.romaji.strip(), c.romaji.casefold(), c.term)
    if sort == "missing_meaning_first":
        return lambda c: (bool(c.meaning.strip()), -c.updated_at, c.term)
    return lambda c: (-c.updated_at, c.term)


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
    """
    raw = normalize_query(query)
    folded = _fold_key(raw)
    compact = _compact(raw)
    tag_filter = {str(t).strip() for t in (tags or ()) if str(t).strip()}
    kind_filter = str(kind or "").strip().lower()
    cap = max(1, int(limit or DEFAULT_SEARCH_LIMIT))
    order = str(sort or "updated_desc").strip().lower()
    if order not in SEARCH_SORTS:
        order = "updated_desc"
    key = _sort_key(order)

    cards = load_cards(path)
    if tag_filter or kind_filter:
        cards = [
            card
            for card in cards
            if (not tag_filter or tag_filter & set(card.tags))
            and (not kind_filter or card.kind == kind_filter)
        ]
    if not raw:
        rows = sorted(cards, key=key)[:cap]
        return {"items": [c.to_dict() for c in rows], "total": len(cards), "sort": order}

    scored: list[tuple[int, int, float, Card]] = []
    for card in cards:
        score = _search_score(card, folded, raw, compact)
        if score < 0:
            continue
        scored.append((score, -card.hits, card.updated_at, card))
    # 两次稳定排序：先按用户选的排序口径铺底，再按「命中档位 > 命中次数」收上来。
    scored.sort(key=lambda row: key(row[3]))
    scored.sort(key=lambda row: (row[0], row[1]))
    rows = [card for _s, _h, _u, card in scored[:cap]]
    return {"items": [c.to_dict() for c in rows], "total": len(scored), "sort": order}


# --------------------------------------------------------------------------- 匹配（给提示词 / Agent）


def _match_len(text: str) -> int:
    return len(_fold_key(text).replace(" ", "").replace("\u3000", ""))


def _ascii_word_span(text: str, needle: str, *, ignore_case: bool = True) -> int:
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


def _count_occurrences(
    texts: list[str], folded_texts: list[str], needle: str
) -> tuple[int, str]:
    """返回 `(批次内出现次数, 实际命中的错写形态)`。日文子串、ASCII 走词边界。"""
    if not needle:
        return 0, ""
    if _is_ascii_token(needle):
        return sum(_ascii_word_span(text, needle) for text in texts), needle
    pin = _fold_key(needle)
    if not pin:
        return 0, ""
    return sum(text.count(pin) for text in folded_texts), needle


def match_cards(
    texts: Iterable[str],
    *,
    limit: int = MAX_PROMPT_HITS,
    path: str | Path | None = None,
) -> dict:
    """按当前批次字幕做预匹配（**只认 `term` 与 `wrong_forms`**，宁缺勿滥）。

    三条硬规则：最短长度门槛（折叠假名并去空白后 < 2 不参与）、ASCII 词边界、
    截断排序固定（wrong_forms > term → 命中长度降序 → 频次降序 → hits 降序 → term 字典序）。
    """
    batch = [str(t or "") for t in (texts or ())]
    folded = [_fold_key(t) for t in batch]
    cards = load_cards(path)
    cap = max(1, int(limit or MAX_PROMPT_HITS))

    rows: list[dict] = []
    for card in cards:
        matched_forms: list[tuple[str, int]] = []
        term_count, term_hit = (0, "")
        if _match_len(card.term) >= MIN_MATCH_LEN and not _is_ascii_token(card.term):
            term_count, term_hit = _count_occurrences(batch, folded, card.term)
        for form in card.wrong_forms:
            if _match_len(form) < MIN_MATCH_LEN:
                continue
            count, hit = _count_occurrences(batch, folded, form)
            if count:
                matched_forms.append((hit, count))
        total = term_count + sum(count for _f, count in matched_forms)
        if not total:
            continue
        wrong_count = sum(count for _f, count in matched_forms)
        # 排序键：wrong_forms 命中优先（0），term 命中其次（1）
        bucket = 0 if wrong_count else 1
        longest = max(
            [len(_fold_key(form)) for form, _c in matched_forms]
            + ([] if wrong_count else [len(_fold_key(card.term))])
        )
        matched = matched_forms[0][0] if matched_forms else term_hit
        rows.append(
            {
                "card": card,
                "count": total,
                "matched": matched,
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
    picked = rows[:cap]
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
        "total": len(rows),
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
    """纯文本导入：每行 `词条<TAB>罗马音<TAB>释义`（Tab 硬分隔，释义里可以有空格）。

    2026-12-11 起第二列是**罗马音**（词库回归「日语 + 读音 + 中文释义」三要素）。
    旧格式里第二列是「错写形态」：那种行现在会落进 `romaji`，UI 不展示错写；
    老数据请用 JSON 备份导入（`import_payload` 的 `cards` 分支原样保留所有字段）。
    """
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
    added_keys = {
        _fold_key(Card.from_mapping(item).term)
        for item in kept
        if _fold_key(Card.from_mapping(item).term) not in before
    }
    return {
        "imported": len(added_keys),
        "skipped": len(incoming) - len(kept),
        "mode": normalized,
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
