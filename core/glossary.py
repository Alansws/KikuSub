"""项目级专名词表 v2（Entity-Centric Glossary）：实体卡、作用域、通道投影与边车落盘。

## 为什么从 v1 升到 v2（2026-12-13 调研 Q1）

v1 只有扁平 ``src → dst``（以 ``src`` 去重），却同时喂给「日语润色」「断句重排」与
「中文翻译」三条通道。实测三种填法全都坏：

- 填 ``甘夏 → カンナ``：管得了原文错词，管不了译文译名；
- 填 ``甘夏 → 环奈``：日语润色会把中文写进日语轨；
- 填 ``カンナ → 环奈``：管不了原文里散着的一堆错词 ``甘夏 / 栞菜 / 叶``。

根因是**一张表被当成三种语义用**。v2 把「一个角色 / 术语」收成一张**实体卡**
（:class:`GlossaryEntity`），再按通道投影：原文轨只拿 ``aliases → canonical``，
译文轨只拿 ``canonical + aliases → target``，ASR 只拿 ``canonical``。

## 作用域（``scope``）

词表默认按**媒体父目录**共享（``series``）——``RJ01737618/WAV/TRACK1..5`` 共享同一对
角色，切轨不用重录；媒体躺在 ``Downloads`` / ``Desktop`` 这类通用大根目录时自动退回
``media``（单片隔离），否则不同散片会互相串词表。

## 向下兼容

``version: 1`` 的旧文件读入时**无损折叠**成实体卡（按 ``dst`` 聚合、日文 ``src`` +
中文 ``dst`` 拆成 ``canonical/target``），见 :func:`migrate_v1_entries`。
``GlossaryEntry`` 保留为读旧格式与 CLI 的兼容视图。
"""

from __future__ import annotations

import hashlib
import json
import logging
import re
import secrets
import threading
from dataclasses import dataclass, field
from pathlib import Path
from typing import Iterable

from . import asset_io, asset_snapshots
from .textio import write_text_atomic
from . import sidecar

log = logging.getLogger(__name__)
_LOCK = threading.RLock()

GLOSSARY_VERSION = 2
MAX_ENTRIES = 200
MAX_ALIASES = 24
MAX_TERM = 60
MAX_NOTE = 120
MAX_READING = 60

#: 实体类型：只有 ``person`` / ``term`` / ``place`` / ``other``，前端据此显示标签。
KINDS = ("person", "term", "place", "other")

#: 作用域：``collection``（作品集共享）/ ``series``（同目录系列共享，默认）/ ``media``（仅本片）。
SCOPES = ("collection", "series", "media")

#: 这几类目录是「通用大根目录」：媒体直接躺在这里时按单片隔离，避免不同散片串词表。
#: 判定只看**父目录名**（不递归 cmp 整条路径），因为用户的实际布局千奇百怪，
#: 而稳定的信号只有「这一层是不是一个特意建的作品目录」。
GENERIC_ROOTS = (
    "downloads",
    "desktop",
    "documents",
    "movies",
    "music",
    "pictures",
    "volumes",
    "tmp",
    "temp",
    "公共",
    "下载",
    "桌面",
    "文稿",
    "影片",
)

_SEP_RE = re.compile(r"\s*(?:->|→|\t|：|:|=)\s*")
#: 中日文判据：假名或汉字任一出现即视为日文侧（用作 v1 → v2 折叠时的启发式）。
_KANA_RE = re.compile(r"[ぁ-ゟ゠-ヿ]")
_HAN_RE = re.compile(r"[\u3400-\u4dbf\u4e00-\u9fff]")
_CJK_PUNCT_RE = re.compile(r"[\s\u3000-\u303f\uff00-\uffef]")


def _id_token() -> str:
    """稳定 ID 的随机段：只在**新建**实体时生成一次，之后存盘跟随实体。"""
    return secrets.token_hex(4)


def _clean(value: object, limit: int) -> str:
    return re.sub(r"\s+", " ", str(value or "")).strip()[:limit]


# --------------------------------------------------------------------------- 实体卡


@dataclass
class GlossaryEntity:
    """一个角色 / 术语的**唯一**真相：规范写法、读音、译名与 ASR 错词池。

    - ``canonical``：原文规范写法（``カンナ`` / ``Orchestrator``），原文轨的替换目标；
    - ``reading``：原文读音（``かんな`` / ``kanna``），0-token 音近扫描的锚点；
    - ``target``：目标语译名（``环奈``），**只**进译文通道，可空；
    - ``aliases``：ASR 错词池（``甘夏 / 栞菜 / 栞那 / 叶``），只进原文轨与译文轨；
    - ``asr_hint``：是否作为热词注入 ASR（只送 ``canonical``，绝不送别名）。
    """

    id: str = field(default_factory=lambda: f"ent_{_id_token()}")
    kind: str = "person"
    canonical: str = ""
    reading: str = ""
    target: str = ""
    aliases: list[str] = field(default_factory=list)
    note: str = ""
    asr_hint: bool = True
    conflict_candidates: list[str] = field(default_factory=list)

    def to_dict(self) -> dict:
        return {
            "id": self.id,
            "kind": self.kind,
            "canonical": self.canonical,
            "reading": self.reading,
            "target": self.target,
            "aliases": list(self.aliases),
            "note": self.note,
            "asr_hint": bool(self.asr_hint),
            "conflict_candidates": list(self.conflict_candidates),
        }

    @classmethod
    def from_mapping(cls, raw: dict | "GlossaryEntity") -> "GlossaryEntity":
        if isinstance(raw, GlossaryEntity):
            return cls(
                id=raw.id,
                kind=raw.kind,
                canonical=_clean(raw.canonical, MAX_TERM),
                reading=_clean(raw.reading, MAX_READING),
                target=_clean(raw.target, MAX_TERM),
                aliases=[_clean(a, MAX_TERM) for a in raw.aliases if _clean(a, MAX_TERM)],
                note=_clean(raw.note, MAX_NOTE),
                asr_hint=bool(raw.asr_hint),
                conflict_candidates=list(
                    dict.fromkeys(
                        _clean(c, MAX_TERM)
                        for c in (raw.conflict_candidates or [])
                        if _clean(c, MAX_TERM)
                    )
                ),
            )
        data = raw or {}
        kind = str(data.get("kind") or "person").strip().lower()
        if kind not in KINDS:
            kind = "other"
        raw_aliases = data.get("aliases")
        aliases: list[str] = []
        if isinstance(raw_aliases, (list, tuple)):
            for item in raw_aliases:
                text = _clean(item, MAX_TERM)
                if text and text not in aliases:
                    aliases.append(text)
        elif isinstance(raw_aliases, str):
            for item in re.split(r"[,，、/|\s]+", raw_aliases):
                text = _clean(item, MAX_TERM)
                if text and text not in aliases:
                    aliases.append(text)
        canonical = _clean(
            data.get("canonical") or data.get("src") or data.get("source"), MAX_TERM
        )
        target = _clean(data.get("target") or data.get("dst"), MAX_TERM)
        aliases = [a for a in aliases if a != canonical][:MAX_ALIASES]
        raw_conflicts = data.get("conflict_candidates")
        conflicts: list[str] = []
        if isinstance(raw_conflicts, (list, tuple)):
            for item in raw_conflicts:
                c = _clean(item, MAX_TERM)
                if c and c not in conflicts:
                    conflicts.append(c)
        return cls(
            id=_clean(data.get("id"), 40) or f"ent_{_id_token()}",
            kind=kind,
            canonical=canonical,
            reading=_clean(data.get("reading"), MAX_READING),
            target=target,
            aliases=aliases,
            note=_clean(data.get("note"), MAX_NOTE),
            asr_hint=bool(data.get("asr_hint", True)),
            conflict_candidates=conflicts,
        )


@dataclass
class GlossaryEntry:
    """v1 兼容视图（``src → dst``）：只在读旧 JSON、CLI 与既有测试里出现。

    真正参与注入的是 :class:`GlossaryEntity`；两者之间由
    :func:`migrate_v1_entries` / :func:`legacy_view` 单向转换。
    """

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


# --------------------------------------------------------------------------- 作用域


def _dir_digest(folder: str) -> str:
    """系列目录的稳定摘要：跨机器 / 跨会话同一目录必须算出同一串。"""
    return hashlib.sha1(folder.encode("utf-8")).hexdigest()[:12]


def resolve_scope(
    media_path: str | Path,
    scope: str = "series",
    *,
    collection_id: str = "",
) -> tuple[str, str]:
    """决定这份词表归谁：``(作用域, 分组键)``。

    返回 ``("collection", collection_id)``、``("series", 绝对父目录)`` 或 ``("media", 媒体绝对路径)``。
    显式传 ``scope="media"`` 或父目录是通用大根目录（:data:`GENERIC_ROOTS`）时退回单片。
    没有媒体（还没导入片子）时也是单片——那时只剩 ``default.glossary.json``。
    """
    want = str(scope or "series").strip().lower()
    if want not in SCOPES:
        want = "series"
    cid = str(collection_id or "").strip()
    if want != "media" and cid:
        return "collection", cid
    raw = str(media_path or "").strip()
    if not raw:
        return "media", ""
    path = Path(raw).expanduser()
    try:
        resolved = path.resolve()
    except OSError:
        resolved = path
    parent = resolved.parent
    if want == "media" or not parent.name or parent.name.lower() in GENERIC_ROOTS:
        return "media", str(resolved)
    return "series", str(parent)


def store_path(
    output_dir: str | Path,
    media_path: str | Path = "",
    *,
    scope: str = "series",
    project_dir: str | Path | None = None,
    collection_id: str = "",
) -> Path:
    """词表边车路径。

    - 作品集作用域：``{output_dir}/glossary/collection.{collection_id}.glossary.json``
      （同一作品集下所有成员音轨共享一份）；
    - 系列作用域：``{output_dir}/glossary/series.{目录摘要}.glossary.json``
      （同一目录下所有音轨 / 分集共享一份）；
    - 单片作用域：``{project_dir}/glossary.json``（若传入 `project_dir`）
      或 ``{output_dir}/glossary/{stem}.{指纹}.glossary.json``；
    - 没有媒体：``{output_dir}/glossary/default.glossary.json``（v1 跨片占位）。
    """
    kind, key = resolve_scope(media_path, scope, collection_id=collection_id)
    base = Path(output_dir) / "glossary"
    if kind == "collection" and key:
        return base / f"collection.{key}.glossary.json"
    if kind == "series" and key:
        return base / f"series.{_dir_digest(key)}.glossary.json"
    if project_dir and kind == "media":
        return Path(project_dir) / "glossary.json"
    return sidecar.sidecar_path(
        output_dir,
        media_path,
        subdir="glossary",
        suffix="glossary.json",
        empty_name="default.glossary.json",
        strip_whitespace=True,
    )


def global_store_path(output_dir: str | Path) -> Path:
    """唯一全局总库路径：固定落盘于 ``{output_dir}/glossary/global.glossary.json``。"""
    return Path(output_dir) / "glossary" / "global.glossary.json"


STARTER_GLOBAL_ENTITIES: tuple[dict, ...] = (
    {"id": "ent_global_takahashi", "kind": "person", "canonical": "高橋", "reading": "たかはし", "target": "高桥", "aliases": [], "note": "常见日语姓氏", "asr_hint": True},
    {"id": "ent_global_sato", "kind": "person", "canonical": "佐藤", "reading": "さとう", "target": "佐藤", "aliases": [], "note": "常见日语姓氏", "asr_hint": True},
    {"id": "ent_global_suzuki", "kind": "person", "canonical": "鈴木", "reading": "すずき", "target": "铃木", "aliases": [], "note": "常见日语姓氏", "asr_hint": True},
    {"id": "ent_global_tanaka", "kind": "person", "canonical": "田中", "reading": "たなか", "target": "田中", "aliases": [], "note": "常见日语姓氏", "asr_hint": True},
    {"id": "ent_global_watanabe", "kind": "person", "canonical": "渡辺", "reading": "わたなべ", "target": "渡边", "aliases": [], "note": "常见日语姓氏", "asr_hint": True},
    {"id": "ent_global_ito", "kind": "person", "canonical": "伊藤", "reading": "いとう", "target": "伊藤", "aliases": [], "note": "常见日语姓氏", "asr_hint": True},
    {"id": "ent_global_yamamoto", "kind": "person", "canonical": "山本", "reading": "やまもと", "target": "山本", "aliases": [], "note": "常见日语姓氏", "asr_hint": True},
    {"id": "ent_global_nakamura", "kind": "person", "canonical": "中村", "reading": "なかむら", "target": "中村", "aliases": [], "note": "常见日语姓氏", "asr_hint": True},
    {"id": "ent_global_kobayashi", "kind": "person", "canonical": "小林", "reading": "こばやし", "target": "小林", "aliases": [], "note": "常见日语姓氏", "asr_hint": True},
    {"id": "ent_global_kato", "kind": "person", "canonical": "加藤", "reading": "かとう", "target": "加藤", "aliases": [], "note": "常见日语姓氏", "asr_hint": True},
    {"id": "ent_global_yoshida", "kind": "person", "canonical": "吉田", "reading": "よしだ", "target": "吉田", "aliases": [], "note": "常见日语姓氏", "asr_hint": True},
    {"id": "ent_global_yamada", "kind": "person", "canonical": "山田", "reading": "やまだ", "target": "山田", "aliases": [], "note": "常见日语姓氏", "asr_hint": True},
    {"id": "ent_global_sasaki", "kind": "person", "canonical": "佐々木", "reading": "ささき", "target": "佐佐木", "aliases": [], "note": "常见日语姓氏", "asr_hint": True},
    {"id": "ent_global_yamaguchi", "kind": "person", "canonical": "山口", "reading": "やまぐち", "target": "山口", "aliases": [], "note": "常见日语姓氏", "asr_hint": True},
    {"id": "ent_global_matsumoto", "kind": "person", "canonical": "松本", "reading": "まつもと", "target": "松本", "aliases": [], "note": "常见日语姓氏", "asr_hint": True},
    {"id": "ent_global_inoue", "kind": "person", "canonical": "井上", "reading": "いのうえ", "target": "井上", "aliases": [], "note": "常见日语姓氏", "asr_hint": True},
    {"id": "ent_global_kimura", "kind": "person", "canonical": "木村", "reading": "きむら", "target": "木村", "aliases": [], "note": "常见日语姓氏", "asr_hint": True},
    {"id": "ent_global_hayashi", "kind": "person", "canonical": "林", "reading": "はやし", "target": "林", "aliases": [], "note": "常见日语姓氏", "asr_hint": True},
    {"id": "ent_global_shimizu", "kind": "person", "canonical": "清水", "reading": "しみず", "target": "清水", "aliases": [], "note": "常见日语姓氏", "asr_hint": True},
    {"id": "ent_global_yamazaki", "kind": "person", "canonical": "山崎", "reading": "やまざき", "target": "山崎", "aliases": [], "note": "常见日语姓氏", "asr_hint": True},
)


# --------------------------------------------------------------------------- 归一化 / 迁移


def normalize_entities(raw: Iterable[dict | GlossaryEntity] | None) -> list[GlossaryEntity]:
    """清洗、去重（同 ``canonical`` 后者覆盖前者）并限制上限。

    别名做**跨实体**互斥：同一个错词只能归一个角色，否则批量替换时两条法条打架。
    先到先得——用户的录入顺序就是他的判断顺序。
    """
    deduped: dict[str, GlossaryEntity] = {}
    claimed: set[str] = set()
    for item in raw or ():
        entity = GlossaryEntity.from_mapping(item)
        if not entity.canonical:
            continue
        entity.aliases = [a for a in entity.aliases if a not in claimed][:MAX_ALIASES]
        if entity.canonical in claimed:
            # 规范名已被别的实体占用：把后来者的别名并进去，而不是制造两个同名片。
            host = next((e for e in deduped.values() if e.canonical == entity.canonical), None)
            if host is not None:
                host.aliases = list(dict.fromkeys([*host.aliases, *entity.aliases]))[:MAX_ALIASES]
                if not host.target and entity.target:
                    host.target = entity.target
                if not host.reading and entity.reading:
                    host.reading = entity.reading
                if entity.conflict_candidates:
                    host.conflict_candidates = list(
                        dict.fromkeys([*host.conflict_candidates, *entity.conflict_candidates])
                    )
            continue
        if entity.canonical in deduped:
            deduped[entity.canonical] = entity
        elif len(deduped) < MAX_ENTRIES:
            deduped[entity.canonical] = entity
            claimed.add(entity.canonical)
            claimed.update(entity.aliases)
    return list(deduped.values())


def missing_target_canonicals(entities: Iterable[dict | GlossaryEntity] | None) -> list[str]:
    """返回缺 ``target`` 的实体规范名列表（去重保序），作为服务端与 CLI 唯一真相源。"""
    out: list[str] = []
    seen: set[str] = set()
    for entity in normalize_entities(entities):
        canonical = str(entity.canonical or "").strip()
        target = str(entity.target or "").strip()
        if canonical and not target and canonical not in seen:
            seen.add(canonical)
            out.append(canonical)
    return out


#: **简体中文特有字**（日文不用的字形）。它只用来给 v1 折叠加一层「这确实是译文」
#: 的正证据，所以刻意只收最常用的一批，而不是整张简繁对照表：漏收的后果是
#: 「按原文纠错处理」（可修复），误收的后果是「中文写进日语轨」（毁稿）。
_SIMPLIFIED_ONLY = set(
    "这们个么让过还对问题时学习电话欢喜见谁车马门问间闻言说语认识讲论议"
    "钱银铁错钢长发头买卖读书写画卫办务东气凤风鸟鱼龙龟岁历"
    "击节艺叶号台账单电器开关闭启谈讨证据实验测检"
    "级组织统计计划标准标记记录储觉视听应该"
    "认真际业务产业农业"
    "妇科术医疗药医院"
    "优秀质力"
    "红黑绿蓝黄紫橙粉灰"
    "爱情感"
    "结紧张开"
    "变转化成为"
    "涨无脸谁"
    "汤婆婆们"
)


def _has_simplified_chinese(text: str) -> bool:
    return any(ch in _SIMPLIFIED_ONLY for ch in str(text or ""))


def _has_kana(text: str) -> bool:
    return bool(_KANA_RE.search(text))


def _hiragana_only(text: str) -> bool:
    """整串只有平假名／长音符（`きおう` / `かんな`）。

    这是「原文纠错」的最强信号：**平假名不承载专名**。`カンナ`（片假名）是名字，
    `きおう`（平假名）只是「这台机器把这个音听成了别的汉字」。
    """
    return bool(text) and all(
        ("ぁ" <= ch <= "ゖ") or ch in "ー〜～" or ch.isspace() for ch in str(text)
    )


def _has_han(text: str) -> bool:
    return bool(_HAN_RE.search(text))


def migrate_v1_entries(raw_entries: Iterable[dict | GlossaryEntry] | None) -> list[GlossaryEntity]:
    """把 v1 的扁平 ``src → dst`` 无损折叠成 v2 实体卡。

    折叠规则（按顺序命中第一条，覆盖用户落盘的全部真实形态）：

    | 条件 | 判为 | 例子 |
    | --- | --- | --- |
    | ``dst`` 含假名（日文写法） | **原文纠错**：``canonical=dst`` / ``aliases=[src]`` | ``甘夏 → カンナ``、``エリ → エリー`` |
    | ``dst`` 含简体中文特有字 | **翻译**：``canonical=src`` / ``target=dst`` | ``千尋 → 千寻``、``ハク → 白龙`` |
    | 其余 | **原文纠错**（默认） | ``きおう → 気圧``、``ARCADE → Orchestrator``、``ギンギン → 収まる`` |
    | 同 ``dst`` 的多条 | 合并成一张卡的别名池 | 5 条 ``… → Orchestrator`` |

    「``src`` 只有平假名」这一条是唯一需要直觉的地方：**平假名不承载专名**，
    所以 `きおう → 気圧` 不可能是译名，只能是「这个音被听成了另一个汉字」。
    反过来说，片假名（``ハク`` / ``カンナ``）是名字，它的 ``dst`` 若是汉字，
    就是译名（``ハク → 白龙``）。
    """
    grouped: dict[str, GlossaryEntity] = {}
    for item in raw_entries or ():
        entry = GlossaryEntry.from_mapping(item)
        if not entry.src or not entry.dst or entry.src == entry.dst:
            continue
        src, dst = entry.src, entry.dst
        # 判据（按代价不对称设计）：**只有拿到「dst 是译文」的正证据才判为翻译**，
        # 其余一律按原文纠错处理。两种错的代价不对称：
        # - 纠错对误判成翻译：只是原文错词没被自动改，用户还能在巡检里再抓；
        # - 翻译对误判成纠错：中文会被塞进日语润色提示词，**属于会毁稿的错**。
        # 正证据：dst 不带假名，且（src 含汉字，或 dst 含简体中文特有字）。
        as_translation = not _has_kana(dst) and (
            _has_han(src)
            or _has_simplified_chinese(dst)
            # 片假名单独出现时是名字（`ギンギン`），它的汉字 dst 就是译名。
            or (_has_kana(src) and _has_simplified_chinese(dst))
        )
        as_correction = not as_translation
        if as_correction:
            host = grouped.get(dst)
            if host is None:
                grouped[dst] = GlossaryEntity(
                    kind="person", canonical=dst, aliases=[src], note=entry.note
                )
            else:
                if src not in host.aliases:
                    host.aliases.append(src)
                if entry.note and not host.note:
                    host.note = entry.note
            continue
        host = grouped.get(src)
        if host is None:
            grouped[src] = GlossaryEntity(
                kind="person", canonical=src, target=dst, note=entry.note
            )
        else:
            host.target = host.target or dst
            if entry.note and not host.note:
                host.note = entry.note
    return normalize_entities(grouped.values())


def legacy_view(entities: Iterable[dict | GlossaryEntity]) -> list[dict]:
    """实体卡 → v1 ``{src, dst, note}`` 视图（CLI / 旧调用方用）。

    只输出 **``aliases → canonical``** 这一侧：那是 v1 唯一语义正确的用法，
    其余（``target`` / 空译名）在这里没有位置，也不该有——译文通道看
    :func:`format_prompt_block` 的 ``kind="translate"`` 投影。
    """
    out: list[dict] = []
    for entity in normalize_entities(entities):
        for alias in entity.aliases:
            out.append({"src": alias, "dst": entity.canonical, "note": entity.note})
    return out


# --------------------------------------------------------------------------- 落盘


def _read_payload(path: Path) -> dict | None:
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    if isinstance(data, list):
        return {"version": 1, "entries": data}
    return data if isinstance(data, dict) else None


def load_entities(
    output_dir: str | Path,
    media_path: str | Path = "",
    *,
    scope: str = "series",
    project_dir: str | Path | None = None,
    collection_id: str = "",
) -> list[GlossaryEntity]:
    """读取当前作用域的词表；不存在 / 损坏时返回空列表。

    顺序固定为「先读本次作用域（collection → series → media）」，保证老工程归入
    作品集或系列后人名不会突然消失。
    """
    candidates = [
        store_path(
            output_dir,
            media_path,
            scope=scope,
            project_dir=project_dir,
            collection_id=collection_id,
        )
    ]
    if str(scope or "series").lower() != "media":
        if str(collection_id or "").strip():
            series_only = store_path(
                output_dir, media_path, scope="series", project_dir=project_dir
            )
            if series_only not in candidates:
                candidates.append(series_only)
        media_only = store_path(
            output_dir, media_path, scope="media", project_dir=project_dir
        )
        if media_only not in candidates:
            candidates.append(media_only)
    for path in candidates:
        data = _read_payload(path)
        if not data:
            continue
        if int(data.get("version") or 1) >= 2 and isinstance(data.get("entities"), list):
            return normalize_entities(data["entities"])
        raw_entries = data.get("entries")
        if isinstance(raw_entries, list):
            return migrate_v1_entries(raw_entries)
    return []


def save_entities(
    output_dir: str | Path,
    media_path: str | Path,
    entities: Iterable[dict | GlossaryEntity],
    *,
    scope: str = "series",
    project_dir: str | Path | None = None,
    collection_id: str = "",
) -> Path:
    """原子落盘 v2 词表；空列表也写回可读 JSON 以便显式清空。"""
    resolved_scope, resolved_group = resolve_scope(
        media_path, scope, collection_id=collection_id
    )
    path = store_path(
        output_dir,
        media_path,
        scope=scope,
        project_dir=project_dir,
        collection_id=collection_id,
    )
    path.parent.mkdir(parents=True, exist_ok=True)
    normalized = normalize_entities(entities)
    payload = {
        "version": GLOSSARY_VERSION,
        "scope": (
            "collection"
            if resolved_scope == "collection"
            else (
                str(scope or "series").lower()
                if str(scope or "series").lower() in SCOPES
                else "series"
            )
        ),
        "group": resolved_group,
        "media_path": str(media_path or ""),
        "entities": [entity.to_dict() for entity in normalized],
    }
    write_text_atomic(path, json.dumps(payload, ensure_ascii=False, indent=2) + "\n")
    return path


def load_global_glossary(
    output_dir: str | Path,
    *,
    seed_if_missing: bool = False,
) -> list[dict]:
    """读取唯一全局总库；主文件损坏时只读回退 `.bak`，不存在时按 ``seed_if_missing`` 处理。"""
    path = global_store_path(output_dir)
    with _LOCK:
        data, _ = asset_io.read_json_with_bak(
            path,
            validator=lambda d: isinstance(d, dict) and isinstance(d.get("entities"), list),
            label="全局专名词表",
        )
        if data is not None:
            return [entity.to_dict() for entity in normalize_entities(data["entities"])]
        if seed_if_missing:
            return save_global_glossary(output_dir, STARTER_GLOBAL_ENTITIES)
        return []


def _backup_global_glossary(path: Path) -> None:
    if not path.exists():
        return
    try:
        raw = path.read_text(encoding="utf-8")
        data = json.loads(raw)
    except (OSError, ValueError):
        return
    if not (isinstance(data, dict) and data.get("entities")):
        return
    try:
        backup = path.with_name(f"{path.name}.bak")
        write_text_atomic(backup, raw)
        asset_snapshots.chmod_private(backup)
    except OSError as exc:  # pragma: no cover
        log.warning("全局专名词表备份失败：%s（%s）", path, exc)


def save_global_glossary(
    output_dir: str | Path,
    entities: Iterable[dict | GlossaryEntity],
    *,
    record_snapshot: bool = True,
    snapshot_root: Path | None = None,
) -> list[dict]:
    """原子落盘全局总库；空列表也写回可读 JSON 以便显式清空。"""
    path = global_store_path(output_dir)
    normalized = normalize_entities(entities)
    serialized = [entity.to_dict() for entity in normalized]
    payload = {
        "version": GLOSSARY_VERSION,
        "scope": "global",
        "entities": serialized,
    }
    with _LOCK:
        _backup_global_glossary(path)
        if record_snapshot:
            asset_snapshots.capture_before_write(
                "glossary_global",
                path,
                label="修改全局专名词表",
                root=snapshot_root,
            )
        path.parent.mkdir(parents=True, exist_ok=True)
        write_text_atomic(path, json.dumps(payload, ensure_ascii=False, indent=2) + "\n")
        asset_snapshots.chmod_private(path)
    return serialized


def promote_to_global(
    output_dir: str | Path,
    entities: Iterable[dict | GlossaryEntity],
    *,
    snapshot_root: Path | None = None,
) -> dict:
    """将当前工程词条单向沉淀到全局总库，按 ``canonical`` 去重并合并别名与非空字段。"""
    with _LOCK:
        current = [GlossaryEntity.from_mapping(item) for item in load_global_glossary(output_dir)]
        by_canonical = {entity.canonical.strip(): entity for entity in current if entity.canonical.strip()}
        added = 0
        updated = 0

        for raw in entities or ():
            incoming = GlossaryEntity.from_mapping(raw)
            key = incoming.canonical.strip()
            if not key:
                continue
            existing = by_canonical.get(key)
            if existing is None:
                current.append(incoming)
                by_canonical[key] = incoming
                added += 1
                continue

            changed = False
            merged_aliases = list(dict.fromkeys([*existing.aliases, *incoming.aliases]))[:MAX_ALIASES]
            if merged_aliases != existing.aliases:
                existing.aliases = merged_aliases
                changed = True
            if not existing.target and incoming.target:
                existing.target = incoming.target
                changed = True
            if not existing.reading and incoming.reading:
                existing.reading = incoming.reading
                changed = True
            if not existing.note and incoming.note:
                existing.note = incoming.note
                changed = True
            if changed:
                updated += 1

        saved = save_global_glossary(output_dir, current, snapshot_root=snapshot_root)
    return {
        "added": added,
        "updated": updated,
        "total": len(saved),
        "entities": saved,
    }


def delete_collection_glossary(output_dir: str | Path, collection_id: str) -> bool:
    """删除指定合集的专名词表主文件与 `.bak`；拒绝非法/越界 `collection_id`。"""
    cid = str(collection_id or "").strip()
    if not re.fullmatch(r"[A-Za-z0-9_-]{1,64}", cid):
        return False
    base = (Path(output_dir) / "glossary").resolve()
    target = base / f"collection.{cid}.glossary.json"
    if target.resolve().parent != base:
        return False
    backup = target.with_name(f"{target.name}.bak")
    deleted = False
    with _LOCK:
        for candidate in (target, backup):
            try:
                if candidate.is_file():
                    candidate.unlink(missing_ok=True)
                    deleted = True
            except OSError as exc:
                log.warning("删除合集专名词表失败 | %s | %s", candidate, exc)
    return deleted


def match_global_entities(
    cues: Iterable[dict],
    global_entities: Iterable[dict | GlossaryEntity],
    *,
    existing_canonicals: set[str] | None = None,
) -> list[dict]:
    """纯本地 0-token 扫描当前字幕，匹配全局总库中尚未引入本工程的熟人名/术语。"""
    skip = {str(item or "").strip() for item in (existing_canonicals or set()) if str(item or "").strip()}
    cue_texts = [str((cue or {}).get("text") or "") for cue in (cues or ())]
    matches: list[dict] = []

    for raw in global_entities or ():
        entity = GlossaryEntity.from_mapping(raw)
        if not entity.canonical or entity.canonical in skip:
            continue
        needles = [term for term in [entity.canonical, *entity.aliases] if len(term) >= 2]
        if not needles:
            continue
        hit_count = 0
        samples: list[str] = []
        for text in cue_texts:
            if any(needle in text for needle in needles):
                hit_count += 1
                if len(samples) < 3 and text not in samples:
                    samples.append(text)
        if hit_count > 0:
            matches.append(
                {
                    "entity": entity.to_dict(),
                    "hit_count": hit_count,
                    "samples": samples,
                }
            )

    matches.sort(key=lambda item: (-int(item["hit_count"]), str(item["entity"]["canonical"])))
    return matches


# --------------------------------------------------------------------------- v1 兼容入口


def load_glossary(output_dir: str | Path, media_path: str | Path = "") -> list[GlossaryEntry]:
    """读 v1 视图（内部走 v2 实体卡再投影），既有调用方不必改。"""
    entities = load_entities(output_dir, media_path)
    out: list[GlossaryEntry] = []
    for item in legacy_view(entities):
        out.append(GlossaryEntry(src=item["src"], dst=item["dst"], note=item["note"]))
    return out


def save_glossary(
    output_dir: str | Path,
    media_path: str | Path,
    entries: Iterable[dict | GlossaryEntry],
) -> Path:
    """按 v1 语义（``src → dst``）写入，落成 v2 实体卡。"""
    raw = [
        item.to_dict() if isinstance(item, GlossaryEntry) else dict(item or {})
        for item in entries or ()
    ]
    return save_entities(output_dir, media_path, migrate_v1_entries(raw))


def parse_bulk_text(text: str) -> list[GlossaryEntity]:
    """从多行文本解析词条：支持 `->` / `→` / `=` / `:` / `：` / Tab 分隔。

    解析出来的仍是 ``src → dst``，所以直接走 :func:`migrate_v1_entries` 折叠——
    人工批量粘贴与读旧文件用的是**同一条**折叠规则，不可能出现两种语义。
    """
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
    return migrate_v1_entries(parsed)


# --------------------------------------------------------------------------- 通道投影


def project_entities(
    entities: Iterable[dict | GlossaryEntity] | None,
    *,
    kind: str = "translate",
) -> list[dict]:
    """按输出通道投影成提示词条目（**这是「精神分裂」的唯一解药**）。

    - ``asr``：只给 ``canonical``（热词偏置绝不吃别名，否则等于教模型认错词）；
    - ``translate``：``canonical`` + 残余别名 → ``target`` + ``note``（译文轨负责
      兜住原文轨还没改干净的那些别名）；
    - 其余（``polish`` / ``reshape`` / ``anime``）：``aliases → canonical``，
      **绝不带中文 ``target``**，否则日语润色会把中文写进日语轨。
    """
    chan = str(kind or "translate").strip().lower()
    out: list[dict] = []
    for entity in _coerce_entities(entities):
        if chan == "asr":
            if entity.asr_hint and entity.canonical:
                item = {"canonical": entity.canonical}
                if entity.reading:
                    item["reading"] = entity.reading
                out.append(item)
            continue
        if chan == "translate":
            if not entity.target:
                continue
            item = {"canonical": entity.canonical, "target": entity.target}
            if entity.aliases:
                item["aliases"] = list(entity.aliases)
            if entity.note:
                item["note"] = entity.note
            out.append(item)
            continue
        if not entity.aliases:
            continue
        # 兜底闸门：原文轨的 canonical 一旦带着简体中文特有字，说明这张卡其实是
        # 一条「译名」，把它塞进日语润色只会让模型输出中文（毁稿）。宁可这条不投影。
        if _has_simplified_chinese(entity.canonical):
            continue
        item = {"aliases": list(entity.aliases), "canonical": entity.canonical}
        if entity.reading:
            item["reading"] = entity.reading
        out.append(item)
    return out


def format_prompt_block(
    entities: Iterable[dict | GlossaryEntity | GlossaryEntry],
    *,
    kind: str = "translate",
) -> str:
    """格式化为追加到手动提示词末尾的专名约束块；空词表返回空串。

    ``kind="translate"`` 与 ``kind="polish"`` / ``"reshape"`` 是**两块不同的法条**：
    前者管译名统一，后者管原文写法统一。传 v1 的 ``{src, dst}`` 也能工作
    （自动走一遍折叠），所以旧调用方不需要改签名。
    """
    items = _coerce_entities(entities)
    projected = project_entities(items, kind=kind)
    if not projected:
        return ""
    chan = str(kind or "translate").strip().lower()
    if chan == "asr":
        return "【专名热词（转写偏置）】\n" + "、".join(
            str(item["canonical"]) for item in projected
        )
    if chan == "translate":
        lines = ["【专名词表（译文必须严格统一）】"]
        for item in projected:
            src = str(item["canonical"])
            if item.get("aliases"):
                src += "（含：" + "、".join(item["aliases"]) + "）"
            line = f"- {src} → {item['target']}"
            if item.get("note"):
                line += f"（{item['note']}）"
            lines.append(line)
        return "\n".join(lines)
    lines = ["【专名词表（人名与术语必须按以下写法统一）】"]
    for item in projected:
        src = "、".join(item["aliases"])
        line = f"- {src} → {item['canonical']}"
        if item.get("reading"):
            line += f"（读音 {item['reading']}）"
        lines.append(line)
    return "\n".join(lines)


# --------------------------------------------------------------------------- 批量通道（本地短批 / 固定 system）


def normalize_prompt_items(glossary: Iterable[dict | GlossaryEntity] | None) -> list[dict]:
    """规范化成 ``{src, dst, note?}``（v1 形状，供提案的 ``glossary`` 字段与旧消费方）。

    **按 ``canonical → target``** 取：提案里记的是这次替换法条，原文侧写规范名、
    译文侧写译名。没有 ``target`` 的实体（只统一原文的角色）退化成
    ``canonical → canonical``，不会被当成一条「翻译成自己」的噪声法条。
    """
    out: list[dict] = []
    for item in project_entities(glossary, kind="translate")[:MAX_ENTRIES]:
        canonical = str(item.get("canonical") or "")
        if not canonical:
            continue
        out.append(
            {
                "src": canonical,
                "dst": str(item.get("target") or canonical),
                **({"note": str(item["note"])} if item.get("note") else {}),
            }
        )
    return out


def format_fixed_block(glossary: Iterable[dict | GlossaryEntity] | None, *, kind: str = "translate") -> str:
    """本地短批的**固定字节前缀**（拼进 system 才能命中 KV Prefix Cache）。

    两条通道各投影一次、绝不混用：

    - ``translate``：``canonical -> target``，并把残余别名括起来提醒模型；
    - 其余（``polish`` 等原文轨）：``aliases => canonical`` + 读音。
      **绝不出现中文 target**——那是 v1 把中文写进日语轨的直接原因。
    """
    if not glossary:
        return ""
    chan = "translate" if str(kind or "").strip().lower() == "translate" else "polish"
    lines: list[str] = []
    for item in project_entities(glossary, kind=chan)[:MAX_ENTRIES]:
        if chan == "translate":
            line = f"- {item['canonical']} -> {item['target']}"
            if item.get("aliases"):
                line += f"（原文还可能是：{'、'.join(item['aliases'])}）"
        else:
            line = f"- {'、'.join(item['aliases'])} => {item['canonical']}"
            if item.get("reading"):
                line += f"（读音 {item['reading']}）"
        lines.append(line)
    if not lines:
        return ""
    return "\n\n【固定专名词表（严格遵守）】\n" + "\n".join(lines)


def _coerce_entities(
    raw: Iterable[dict | GlossaryEntity | GlossaryEntry] | None,
) -> list[GlossaryEntity]:
    """把「可能是 v1 条目、也可能是 v2 实体」的混合输入统一成实体卡。

    判据：带 ``canonical`` / ``entities`` 语义的走 v2；纯 ``src → dst`` 的走折叠。
    这条兼容层让 ``ai_translate`` / ``relay`` / CLI 都不必先迁移才有正确行为。
    """
    items = list(raw or ())
    if not items:
        return []
    if any(
        isinstance(item, GlossaryEntity)
        or (isinstance(item, dict) and ("canonical" in item or "aliases" in item))
        for item in items
    ):
        return normalize_entities(items)
    legacy: list[dict] = []
    for item in items:
        if isinstance(item, GlossaryEntry):
            legacy.append(item.to_dict())
        elif isinstance(item, dict):
            legacy.append(dict(item))
    return migrate_v1_entries(legacy)


def _prompt_item(item: GlossaryEntity, kind: str) -> dict:
    """v1 形状的提示词条目（给只认 ``src → dst`` 的旧消费方）。"""
    return {"src": item.canonical, "dst": item.target or item.canonical}


def merge_glossaries(
    user_entries: Iterable[dict | GlossaryEntity | GlossaryEntry] | None,
    auto_entries: Iterable[dict | GlossaryEntity | GlossaryEntry] | None,
) -> list[dict]:
    """合并用户词表与自动抽取词表；用户词条优先且覆盖同 ``src`` 自动词条。

    自动抽取也走同一套 v2 实体（``extract_glossary`` 抽出来的就是 ``src → dst``，
    在这里折叠），所以它不会与用户词表打架——用户卡已含该别名时自动条目被忽略。
    """
    merged: dict[str, dict] = {}
    claimed: set[str] = set()
    for item in _coerce_entities(user_entries):
        merged[item.canonical] = _prompt_item(item, "translate")
        claimed.add(item.canonical)
        claimed.update(item.aliases)
    for item in _coerce_entities(auto_entries):
        if item.canonical in claimed or len(merged) >= MAX_ENTRIES:
            continue
        merged[item.canonical] = _prompt_item(item, "translate")
        claimed.add(item.canonical)
        claimed.update(item.aliases)
    return list(merged.values())


def upsert_entity(
    entities: list[GlossaryEntity],
    *,
    canonical: str,
    target: str = "",
    aliases: list[str] | None = None,
    note: str = "",
    alias_only: bool = False,
    match_dst_as_canonical: bool = False,
) -> tuple[list[GlossaryEntity], dict]:
    """原子幂等追加/合并专名词条（绝不静默覆盖既有不同译名）。

    返回 ``(新实体列表, 元信息 dict)``，其中 ``meta["status"]`` 为：
    ``added`` / ``noop`` / ``merged_aliases`` / ``filled`` / ``conflict``。
    """
    canon = _clean(canonical, MAX_TERM)
    tgt = _clean(target, MAX_TERM)
    nt = _clean(note, MAX_NOTE)
    extra_aliases = [
        _clean(a, MAX_TERM)
        for a in (aliases or [])
        if _clean(a, MAX_TERM)
    ]
    result = [GlossaryEntity.from_mapping(e) for e in (entities or [])]
    if not canon:
        return result, {"status": "noop", "warning": "", "entity": None}

    by_canon = {e.canonical: e for e in result}

    def _merge_meta(host: GlossaryEntity, new_aliases: list[str], new_note: str) -> bool:
        changed = False
        cur = list(host.aliases)
        for a in new_aliases:
            if a and a != host.canonical and a not in cur and len(cur) < MAX_ALIASES:
                cur.append(a)
                changed = True
        if changed:
            host.aliases = cur
        if new_note and not host.note:
            host.note = new_note
            changed = True
        return changed

    # 兼容现有 `glossary add <错词> <正词>`：目标已作为 canonical 存在时归为别名
    if match_dst_as_canonical and tgt and canon not in by_canon and tgt in by_canon:
        host = by_canon[tgt]
        _merge_meta(host, [canon, *extra_aliases], nt)
        return result, {"status": "merged_aliases", "warning": "", "entity": host.to_dict()}

    host = by_canon.get(canon)
    if host is None:
        if alias_only and not tgt:
            tgt = ""
        new_ent = GlossaryEntity(
            canonical=canon,
            target="" if alias_only else tgt,
            aliases=list(dict.fromkeys([a for a in extra_aliases if a != canon]))[:MAX_ALIASES],
            note=nt,
        )
        result.append(new_ent)
        return result, {"status": "added", "warning": "", "entity": new_ent.to_dict()}

    alias_changed = _merge_meta(host, extra_aliases, nt)
    if alias_only or not tgt:
        return result, {
            "status": "merged_aliases" if alias_changed else "noop",
            "warning": "",
            "entity": host.to_dict(),
        }

    if not host.target:
        host.target = tgt
        return result, {"status": "filled", "warning": "", "entity": host.to_dict()}

    if host.target == tgt:
        return result, {
            "status": "merged_aliases" if alias_changed else "noop",
            "warning": "",
            "entity": host.to_dict(),
        }

    # 同名异译：不覆盖原 target，记录进 conflict_candidates 并给出 warning
    if tgt not in host.conflict_candidates:
        host.conflict_candidates.append(tgt)
    warning = (
        f"词条「{canon}」已有译名「{host.target}」，新译名「{tgt}」已记入 conflict_candidates，"
        "未覆盖原译名；请继续沿用已有译名，待收尾统一裁决。"
    )
    return result, {"status": "conflict", "warning": warning, "entity": host.to_dict()}
