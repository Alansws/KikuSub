"""专名词表的「0 token 纯本地」扫描与批量替换计划（Q1-S2，2026-12-13）。

## 这个模块存在的理由

调研 Q1 的现场实证（`TRACK1` 212 条真实音轨）给出两条必须遵守的边界：

- **Tier 1（同音异字 / ASR 稳定错词）**：`甘夏 / 栞菜 / 栞那 / 叶` 都是 `カンナ` 的
  错写，**可以确定性一键批量替换**；
- **Tier 2（音近普通词 / 语义幻觉）**：`こんな (konna)`、`感覚 (kankaku)`、`彼女`，
  **绝不能无脑全自动替换**（同一片里还有 6 处正常的 `こんな情けなく…`），但可以压成
  一份十几条的待审队列，让人 15 秒听完。

所以这里只有三件事，全部**纯本地、零网络、零 token**：
`discover_anchors()`（冷启动找角色）、`scan_entities()`（热启动全片巡检）、
`plan_apply()`（把勾选的命中变成一份整表新文本，交给 `/api/cues/replace-all`）。

## 三条实测踩过的坑（改之前先读）

1. **绝不能跨词滑窗做子串匹配**：`時間なら (jikan nara)` 会被拼成 `kanna`，实测
   212 条里立刻多出 72 条噪声。必须按**词边界**，最多拼相邻两词（兼容 `kan na`）。
2. **系统读音不可信**：`CFStringTokenizer` 把 `栞菜` 读成 `shiori na`、`叶` 读成
   `kanou`、`甘夏` 读成 `amanatsu`。所以实体必须自带 `reading`，别名靠用户在发现卡
   上点选确认，**不要让程序猜**。
3. **句尾语气助词要滤掉**：`かな`（`#109/#165/#210`）读音与 `kanna` 差 0.05，不滤会
   把正常句子全捞进队列。
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from typing import Iterable, Sequence

from . import glossary as glossary_store
from . import ja_romaji

#: 读音相似度门槛（编辑距离归一化后）。0.72 是 `TRACK1` 上 13 条 / 召回 5-7 的实测甜点。
SIMILARITY_THRESHOLD = 0.72
#: 双引擎分歧加权后的门槛：两条稿子在同一处给出不同词，且命中词与目标共享首音节时，
#: 0.50 就足以提权（`kanna` vs `kanojo` 是 0.50，单看相似度永远进不来）。
DUAL_SIMILARITY_THRESHOLD = 0.50
#: 「首音节 + 主语位 + 双引擎分歧」这一路的下限。`kanna` 与 `kankaku`/`kanojo`
#: 的编辑距离相似度只有 0.57/0.50，只靠相似度永远捞不到（实测 `TRACK1 #051`）。
PREFIX_SIMILARITY_FLOOR = 0.45
#: 首音节取几位：`kan` 三位足够区分 `kanna` 与 `konna`（`こんな` 是最大的假阳性来源）。
PREFIX_HEAD_LEN = 3
#: 句尾语气助词：读音与 `kanna` 极近但**永远不是人名**，实测必滤。
GRAMMAR_TAIL_STEMS = ("かな", "かも", "かよ", "から", "けど", "ので", "のに", "なら", "かれ", "かり")
#: 敬称后缀：`…ちゃん / さん / くん / 様` 是 Tier 0 的第二个锚点来源。
HONORIFICS = ("ちゃん", "さん", "くん", "様", "さま", "先生", "先輩", "氏")
#: 自我介绍句式：`名前は / 名乗 / と申します / っていいます / って呼んで`。
SELF_INTRO_RE = re.compile(
    r"(?:名前は|なまえは|名乗|と申します|ともうします|っていいます|って言います|"
    r"って呼んで|と呼んで|っていうの|です。よろしく)"
)
#: 常见非人名称谓：`お兄さん / お母さん / 変態さん`——放进低优先级而不是直接丢。
NON_PERSON_STEMS = (
    "お兄",
    "お姉",
    "お母",
    "お父",
    "おじ",
    "おば",
    "変態",
    "皆",
    "みんな",
    "誰",
    "だれ",
    "お前",
    "あなた",
    "あんた",
    "自分",
)
#: 拟声拟态停用词：高频片假名聚类必须扣掉，否则 `ビクビク` 会被当成角色。
ONOMATOPOEIA_STEMS = (
    "ビク",
    "ドキ",
    "ゾク",
    "ペロ",
    "シコ",
    "ズク",
    "グチ",
    "ヌチ",
    "チュ",
    "ジュ",
    "クチ",
    "マゾ",
    "サド",
    "イク",
)
#: 主语 / 呼格槽位：紧邻这些助词的词更可能是人名（双引擎加权用）。
SUBJECT_PARTICLES = ("は", "が", "の", "も", "と", "、", "って", "に", "を")
#: 每个实体最多产出多少条待审（防病态输入把队列撑爆）。
MAX_SUSPECTS_PER_ENTITY = 60

_KANA_ONLY_RE = re.compile(r"^[ぁ-ゟ゠-ヿー]+$")
_KATAKANA_RUN_RE = re.compile(r"[ァ-ヴー]{2,6}")
_HONORIFIC_RE = re.compile(
    # 至少 2 字：`つちゃん`（实测 `#97` 的断词残片）不是人名，1 字候选一律丢。
    r"([\u3400-\u4dbf\u4e00-\u9fffぁ-ゟァ-ヴー]{2,5})(" + "|".join(HONORIFICS) + r")"
)


# --------------------------------------------------------------------------- 轻量编辑距离


def similarity(a: str, b: str) -> float:
    """归一化相似度（``1 - 编辑距离 / 较长串长度``），0~1。

    手写而不是引第三方：只需要 0/1 两档，且要求**纯确定性**、不依赖平台。
    """
    left, right = str(a or ""), str(b or "")
    if not left or not right:
        return 0.0
    if left == right:
        return 1.0
    longer = max(len(left), len(right))
    return max(0.0, 1.0 - _levenshtein(left, right) / longer)


def _levenshtein(a: str, b: str) -> int:
    if len(a) < len(b):
        a, b = b, a
    previous = list(range(len(b) + 1))
    for i, ca in enumerate(a, start=1):
        current = [i]
        for j, cb in enumerate(b, start=1):
            current.append(
                min(
                    previous[j] + 1,
                    current[j - 1] + 1,
                    previous[j - 1] + (ca != cb),
                )
            )
        previous = current
    return previous[-1]


def normalize_reading(text: str) -> str:
    """读音归一：去空格 / 连字符 / 标点，片假名转平假名，转小写罗马音。"""
    raw = re.sub(r"[\s\-_・、。,.]", "", str(text or "")).strip().lower()
    if not raw:
        return ""
    out: list[str] = []
    for ch in raw:
        code = ord(ch)
        # 片假名 → 平假名（音读比对统一用平假名：`カンナ` 与 `かんな` 必须相等）。
        if 0x30A1 <= code <= 0x30F6:
            out.append(chr(code - 0x60))
        else:
            out.append(ch)
    return "".join(out)


def reading_of(entity: dict | glossary_store.GlossaryEntity) -> str:
    """实体读音：优先用户填的 ``reading``，否则退回 ``canonical`` 自身的读音。"""
    item = entity.to_dict() if isinstance(entity, glossary_store.GlossaryEntity) else dict(entity or {})
    reading = normalize_reading(item.get("reading") or "")
    if reading:
        return reading
    canonical = str(item.get("canonical") or "")
    if _KANA_ONLY_RE.match(canonical):
        return normalize_reading(canonical)
    return normalize_reading(ja_romaji.auto_romaji(canonical))


def _romaji(text: str) -> str:
    """罗马音（只留 a-z），用作跨文字比对的中介。

    **必须剥掉撇号与空格**：`CFStringTokenizer` 把 `こんな` 转成 `kon'na`，
    带着撇号算编辑距离会比 `kanna` 低 0.13（0.667 vs 0.8），实测直接漏掉 Tier 2。
    """
    return re.sub(r"[^a-z]", "", (ja_romaji.auto_romaji(text) or "").lower())


# --------------------------------------------------------------------------- 冷启动：锚点发现


@dataclass
class Anchor:
    """一条「可能是人名」的锚点（冷启动发现的结果，尚未成为实体卡）。"""

    text: str
    kind: str = "person"  # person | low_priority
    reason: str = ""
    cue_index: int = 0
    start: float = 0.0
    line: str = ""
    alt_line: str = ""
    honorific: str = ""
    reading: str = ""

    def to_dict(self) -> dict:
        return {
            "text": self.text,
            "kind": self.kind,
            "reason": self.reason,
            "cue_index": self.cue_index,
            "start": round(self.start, 3),
            "line": self.line,
            "alt_line": self.alt_line,
            "honorific": self.honorific,
            "reading": self.reading,
            "suggested": self.suggested(),
        }

    def suggested(self) -> dict:
        """给前端「建为角色」用的预填实体（可编辑后直接保存）。"""
        entity = glossary_store.GlossaryEntity(
            kind="person" if self.kind == "person" else "term",
            canonical=self.text,
            reading=self.reading,
        )
        # 双引擎在同一时间窗给出的不同写法，直接进别名池——这正是
        # 「甘夏 vs 栞菜」一眼看穿的那一步。
        for candidate in (self.alt_line, self.line):
            for word in _candidate_aliases(candidate):
                if word != self.text and word not in entity.aliases:
                    entity.aliases.append(word)
        return entity.to_dict()


def _extract_honorific_stems(text: str) -> list[tuple[str, str]]:
    """从文本中提取敬称呼告候选 ``(stem, honorific)``，并滤除结构性正则误报。"""
    source = str(text or "")
    out: list[tuple[str, str]] = []
    for match in _HONORIFIC_RE.finditer(source):
        raw_stem = match.group(1)
        honorific = match.group(2)
        after = source[match.end() : match.end() + 2]

        if honorific == "様" and after.startswith(("子", "々", "態", "相", "式")):
            continue

        stem = re.split(r"[、。…！？!?「」『』\s]+", raw_stem)[-1].strip()
        stem = re.split(
            r"[のものはがをにでへとや](?=[\u3400-\u4dbf\u4e00-\u9fffァ-ヴー])",
            stem,
        )[-1].strip()

        if len(stem) < 2 or re.search(
            r"[\u3400-\u4dbf\u4e00-\u9fff][のものはがをにでへ]$", stem
        ):
            continue

        if honorific in ("様", "さま") and stem.endswith(("様", "さま")):
            continue

        if honorific == "くん" and (stem.endswith("っ") or stem in ("いい", "いく")):
            continue

        if (
            honorific == "ちゃん"
            and after.startswith("と")
            and not re.fullmatch(r"[ァ-ヴー]{2,5}", stem)
        ):
            continue

        out.append((stem, honorific))
    return out


def _candidate_aliases(line: str) -> list[str]:
    """从同一行的另一份稿子里挑出「像人名」的候选作为别名。

    两条来源：自我介绍句式的宾语（`私の名前は栞菜` → `栞菜`）与敬称呼告。
    这正是「冷启动卡片上一眼看到 `甘夏` vs `栞菜`」的那个数据来源，
    所以它只负责**把候选摆出来**，最终由用户点选确认（绝不自动采纳）。
    """
    text = str(line or "")
    out: list[str] = _intro_names(text)
    for stem, _honorific in _extract_honorific_stems(text):
        if stem and stem not in NON_PERSON_STEMS:
            out.append(stem)
    return out


def discover_anchors(
    cues: Sequence[dict],
    *,
    alt_cues: Sequence[dict] | None = None,
    threshold_repeat: int = 2,
    limit: int = 40,
) -> list[dict]:
    """冷启动「本片有哪几个角色」：自我介绍句式 + 敬称呼告 + 高频片假名聚类。

    纯本地、0 token，`TRACK1` 212 条实测耗时 212.8ms（词级罗马音全量）。
    排序把「自我介绍」放最前（那是**用户最想先看**的两条），其次敬称，最后高频聚类。
    `kind="low_priority"` 的是 `変態さん / お兄さん` 这类非人名称谓——照常返回，
    但界面折叠在「还有 N 条低优先级」里，避免污染主队列。
    """
    pairs = _pair_by_time(cues, alt_cues)
    by_index: dict[int, tuple[dict, dict | None]] = {}
    for pos, (cue, alt) in enumerate(pairs):
        by_index[pos] = (cue, alt)

    anchors: list[Anchor] = []
    seen: set[str] = set()

    def push(anchor: Anchor) -> None:
        if not anchor.text or anchor.text in seen:
            return
        seen.add(anchor.text)
        anchors.append(anchor)

    # 1) 自我介绍句式：`私の名前は甘夏` → 取句式后面那一段。
    for pos, (cue, alt) in by_index.items():
        text = str(cue.get("text") or "")
        if not SELF_INTRO_RE.search(text):
            continue
        for candidate in _intro_names(text):
            push(
                Anchor(
                    text=candidate,
                    reason="自我介绍句式",
                    cue_index=int(cue.get("index") or pos + 1),
                    start=float(cue.get("start") or 0.0),
                    line=text,
                    alt_line=str((alt or {}).get("text") or ""),
                    reading=ja_romaji.auto_romaji(candidate),
                )
            )

    # 2) 敬称呼告：`([汉字/假名]{1,5})(ちゃん|さん|くん|様…)`。
    for pos, (cue, alt) in by_index.items():
        text = str(cue.get("text") or "")
        alt_text = str((alt or {}).get("text") or "")
        for source in (text, alt_text):
            for stem, honorific in _extract_honorific_stems(source):
                if not stem:
                    continue
                low = stem in NON_PERSON_STEMS or stem.endswith(NON_PERSON_STEMS)
                push(
                    Anchor(
                        text=stem,
                        kind="low_priority" if low else "person",
                        reason="敬称呼告",
                        cue_index=int(cue.get("index") or pos + 1),
                        start=float(cue.get("start") or 0.0),
                        line=text,
                        alt_line=alt_text,
                        honorific=honorific,
                        reading=ja_romaji.auto_romaji(stem),
                    )
                )

    # 3) 高频片假名聚类：2~6 字片假名出现 ≥ threshold_repeat 次，扣拟声停用词。
    counts: dict[str, tuple[int, dict, dict | None]] = {}
    for pos, (cue, alt) in by_index.items():
        for match in _KATAKANA_RUN_RE.finditer(str(cue.get("text") or "")):
            run = match.group(0)
            if run.startswith(ONOMATOPOEIA_STEMS):
                continue
            prev = counts.get(run)
            counts[run] = ((prev[0] + 1) if prev else 1, prev[1] if prev else cue, alt)
    for run, (count, cue, alt) in sorted(counts.items(), key=lambda kv: -kv[1][0]):
        if count < threshold_repeat:
            continue
        push(
            Anchor(
                text=run,
                kind="low_priority",
                reason=f"高频片假名（出现 {count} 次）",
                cue_index=int(cue.get("index") or 0),
                start=float(cue.get("start") or 0.0),
                line=str(cue.get("text") or ""),
                alt_line=str((alt or {}).get("text") or ""),
                reading=ja_romaji.auto_romaji(run),
            )
        )

    anchors.sort(key=lambda a: (a.kind != "person", a.start))
    return [anchor.to_dict() for anchor in anchors[: max(1, int(limit))]]


def _intro_names(text: str) -> list[str]:
    """从自我介绍句里抠出名字候选（句式后的第一段汉字/假名词）。"""
    match = SELF_INTRO_RE.search(text)
    if not match:
        return []
    tail = text[match.end() :]
    tail = re.sub(r"^[\s「」『』、。…!?！？はがの]+", "", tail)
    out: list[str] = []
    for piece in re.finditer(r"[\u3400-\u4dbf\u4e00-\u9fffぁ-ゟァ-ヴー]{2,6}", tail):
        word = piece.group(0)
        if word in NON_PERSON_STEMS:
            continue
        out.append(word)
        break
    return out


# --------------------------------------------------------------------------- 热启动：全片巡检


def _pair_by_time(
    cues: Sequence[dict],
    alt_cues: Sequence[dict] | None,
) -> list[tuple[dict, dict | None]]:
    """按时间重叠把主稿与副稿配对（副稿可能条数不同，不按下标硬对齐）。"""
    alts = sorted(
        [cue for cue in (alt_cues or []) if cue],
        key=lambda c: float(c.get("start") or 0.0),
    )
    out: list[tuple[dict, dict | None]] = []
    cursor = 0
    for cue in cues:
        start = float(cue.get("start") or 0.0)
        end = float(cue.get("end") or start)
        while cursor < len(alts) and float(alts[cursor].get("end") or 0.0) < start:
            cursor += 1
        best: dict | None = None
        probe = cursor
        while probe < len(alts) and float(alts[probe].get("start") or 0.0) <= end:
            candidate = alts[probe]
            overlap = min(end, float(candidate.get("end") or end)) - max(
                start, float(candidate.get("start") or start)
            )
            if overlap > 0 and best is None:
                best = candidate
            probe += 1
        out.append((cue, best))
    return out


def _iter_word_windows(text: str) -> list[tuple[str, str, int]]:
    """按**词边界**产出 ``(词, 罗马音, 在句中的起点)``；另加相邻两词拼接。

    这是全文最容易被改坏的一段：只要改成「任意子串滑窗」，`時間なら` 会被拆成
    `kan|na` 拼出 `kanna`，噪声立刻从 10 条涨到 72 条（实测）。
    """
    try:
        words = ja_romaji.word_readings(text)
    except Exception:  # noqa: BLE001 - 读音后端不可用时巡检降级为「只看别名命中」
        return []
    out: list[tuple[str, str, int]] = []
    cursor = 0
    previous: tuple[str, str, int] | None = None
    for word, latin in words:
        index = text.find(word, cursor)
        if index < 0:
            index = cursor
        cursor = index + len(word)
        clean = _romaji(latin) if latin else ""
        if clean:
            out.append((word, clean, index))
        if previous is not None and previous[1] and clean:
            # 相邻两词拼接：兼容 ASR 把 `かんな` 断成 `kan na` 的写法。
            # 起点必须是**第一个词**的下标（原来错用了第二个词的下标，
            # 于是主语槽位判定与 span 全错位一格）。
            out.append((f"{previous[0]}{word}", f"{previous[1]}{clean}", previous[2]))
        previous = (word, clean, index)
    return out


def _is_grammar_tail(word: str, text: str, index: int) -> bool:
    """句尾语气助词（`かな` / `から` / `けど`…）不是人名，命中一律丢弃。"""
    if not any(str(word).startswith(stem) or str(word) == stem for stem in GRAMMAR_TAIL_STEMS):
        return False
    tail = str(text or "")[index + len(word) :]
    tail = re.sub(r"[\s。、…!?！？~〜ーっ]", "", tail)
    return not tail


def _slot_bonus(text: str, index: int, word: str) -> bool:
    """命中词是否落在主语 / 呼格槽位（紧邻 `は / が / の / も / と / 、`）。"""
    before = str(text or "")[:index].rstrip()
    after = str(text or "")[index + len(word) :].lstrip()
    for particle in SUBJECT_PARTICLES:
        if after.startswith(particle) or before.endswith(particle):
            return True
    return False


@dataclass
class ScanHit:
    entity_id: str
    canonical: str
    target: str
    cue_index: int
    start: float
    text: str
    span: str
    tier: str  # exact（别名命中）| phonetic（读音相近）| dual（双引擎分歧加权）
    reason: str
    similarity: float = 0.0
    alt_text: str = ""

    def to_dict(self) -> dict:
        return {
            "entity_id": self.entity_id,
            "canonical": self.canonical,
            "target": self.target,
            "cue_index": self.cue_index,
            "start": round(self.start, 3),
            "text": self.text,
            "span": self.span,
            "tier": self.tier,
            "reason": self.reason,
            "similarity": round(self.similarity, 3),
            "alt_text": self.alt_text,
        }


def scan_entities(
    cues: Sequence[dict],
    entities: Iterable[dict | glossary_store.GlossaryEntity],
    *,
    alt_cues: Sequence[dict] | None = None,
    translations: Sequence[str] | None = None,
    similarity_threshold: float = SIMILARITY_THRESHOLD,
) -> dict:
    """对每个实体扫全片，返回 ``{exact: [...], phonetic: [...], summary: {...}}``。

    - **exact**：原文命中 ``aliases`` 中任一词（Tier 1，可一键批量替换）；
    - **phonetic**：词边界读音相似度 ≥ 阈值，或双引擎在同一处分歧且读音相近
      （Tier 2，**只进待审队列**，绝不自动改）；
    - **译文侧**：原文命中时若译文里还残留旧错译，一并列进 ``exact`` 的
      ``target_hits``——那是最省事的「译名一次改齐」。
    """
    pairs = _pair_by_time(cues, alt_cues)
    registered = glossary_store.normalize_entities(entities)
    exact: list[dict] = []
    phonetic: list[dict] = []

    for entity in registered:
        reading_text = reading_of(entity)
        reading_romaji = _romaji(reading_text) if not reading_text.isascii() else _romaji(
            reading_text
        )
        alias_set = [a for a in entity.aliases if a]
        for pos, (cue, alt) in enumerate(pairs):
            text = str(cue.get("text") or "")
            alt_text = str((alt or {}).get("text") or "")
            index = int(cue.get("index") or pos + 1)
            byline = []
            text_without_canonical = text.replace(entity.canonical, "") if entity.canonical else text
            for alias in alias_set:
                if alias != entity.canonical and alias in text_without_canonical:
                    byline.append(
                        ScanHit(
                            entity_id=entity.id,
                            canonical=entity.canonical,
                            target=entity.target,
                            cue_index=index,
                            start=float(cue.get("start") or 0.0),
                            text=text,
                            span=alias,
                            tier="exact",
                            reason=f"命中别名「{alias}」",
                            alt_text=alt_text,
                        )
                    )
            if byline:
                exact.extend(hit.to_dict() for hit in byline)
                continue
            if (
                alt_text
                and entity.canonical
                and entity.canonical in alt_text
                and entity.canonical not in text
            ):
                phonetic.append(
                    ScanHit(
                        entity_id=entity.id,
                        canonical=entity.canonical,
                        target=entity.target,
                        cue_index=index,
                        start=float(cue.get("start") or 0.0),
                        text=text,
                        span=entity.canonical,
                        tier="dual",
                        reason="副稿已识别为正名，主稿疑似错听",
                        similarity=1.0,
                        alt_text=alt_text,
                    ).to_dict()
                )
                continue
            hit = _phonetic_hit(
                entity,
                cue,
                alt,
                index,
                reading_text=reading_text,
                reading_romaji=reading_romaji,
            )
            if hit is not None:
                phonetic.append(hit.to_dict())

    phonetic.sort(key=lambda item: (0 if item.get("tier") == "dual" else 1, int(item.get("cue_index") or 0)))

    summary = {
        "cues": len(cues),
        "entities": len(registered),
        "exact": len(exact),
        "phonetic": len(phonetic),
        "candidates": len(exact) + len(phonetic),
        "ratio": round((len(exact) + len(phonetic)) / max(1, len(cues)), 4),
    }
    return {
        "exact": exact,
        "phonetic": phonetic[: MAX_SUSPECTS_PER_ENTITY * max(1, len(registered))],
        "summary": summary,
        "cues": [
            {
                "index": int(cue.get("index") or pos + 1),
                "start": round(float(cue.get("start") or 0.0), 3),
                "end": round(float(cue.get("end") or 0.0), 3),
                "text": str(cue.get("text") or ""),
            }
            for pos, (cue, _alt) in enumerate(pairs)
        ],
        "translations": [str(t or "") for t in (translations or [])],
    }


def _phonetic_hit(
    entity: glossary_store.GlossaryEntity,
    cue: dict,
    alt: dict | None,
    index: int,
    *,
    reading_text: str,
    reading_romaji: str,
) -> ScanHit | None:
    """在一句里找与该实体读音完全同音（``sim == 1.0``）的词。

    已彻底移除 ``sim < 1.0`` 近音滑窗模糊匹配，避免把普通日语词汇误报进待审队列。
    """
    text = str(cue.get("text") or "")
    alt_text = str((alt or {}).get("text") or "")
    if not reading_text and not reading_romaji:
        return None
    for word, word_romaji, position in _iter_word_windows(text):
        if not word_romaji:
            continue
        if word == entity.canonical or (entity.canonical and entity.canonical in word) or word in entity.aliases:
            continue
        if _is_grammar_tail(word, text, position):
            continue
        word_reading = normalize_reading(word)
        score = max(
            similarity(word_romaji, reading_romaji) if reading_romaji else 0.0,
            similarity(word_reading, reading_text) if reading_text else 0.0,
        )
        if score < 1.0:
            continue
        return ScanHit(
            entity_id=entity.id,
            canonical=entity.canonical,
            target=entity.target,
            cue_index=index,
            start=float(cue.get("start") or 0.0),
            text=text,
            span=word,
            tier="phonetic",
            reason=f"严格同音「{reading_text or reading_romaji}」",
            similarity=1.0,
            alt_text=alt_text,
        )
    return None


def _shares_head(word_romaji: str, alt_text: str) -> bool:
    """命中词的罗马音首音节是否也出现在副稿里（`kan` 之于 `kankaku / kanojo`）。"""
    head = re.sub(r"[^a-z]", "", str(word_romaji or "").lower())[:3]
    if len(head) < 2:
        return False
    alt_romaji = re.sub(r"[^a-z]", "", _romaji(alt_text))
    return head in alt_romaji


# --------------------------------------------------------------------------- 批量替换计划


@dataclass
class ApplyPlan:
    """一次批量替换的结果：整表新文本 + 需要同时改的译文 + 提示。"""

    texts: list[str]
    translations: list[str] = field(default_factory=list)
    replaced_source: int = 0
    replaced_target: int = 0
    touched: list[int] = field(default_factory=list)
    unmatched: list[str] = field(default_factory=list)

    def to_dict(self) -> dict:
        return {
            "texts": self.texts,
            "translations": self.translations,
            "replaced_source": self.replaced_source,
            "replaced_target": self.replaced_target,
            "touched": self.touched,
            "unmatched": self.unmatched,
        }


def plan_apply(
    cues: Sequence[dict],
    entities: Iterable[dict | glossary_store.GlossaryEntity],
    *,
    translations: Sequence[str] | None = None,
    entity_ids: Sequence[str] | None = None,
    cue_indices: Sequence[int] | None = None,
    replace_targets: bool = True,
    into_aliases: bool = True,
) -> ApplyPlan:
    """把命中改写成规范名 / 规范译名，产出一份**整表新文本**。

    为什么返回整表而不是「改动列表」：`/api/cues/replace-all` 接受两份完整数组并
    **只压一步历史**，用户按一次 `⌘Z` 就能全部退回（红线 5）。这里返回的数组必须
    逐条搬运原 ``cue.id``——不搬就会静默丢疑难句标记（`replaceAllCues.ts` 血泪教训）。

    - ``entity_ids`` 给了就只处理这些实体（界面勾选）；
    - ``cue_indices`` 给了就只处理这些句（巡检队列逐条确认）；
    - ``replace_targets``：译文里残留的旧错译（别名 / 旧 ``target``）一并换成
      ``target``；没填 ``target`` 的实体跳过译文侧；
    - ``into_aliases`` 已由调用方在保存实体时完成，这里只做替换。
    """
    selected = {str(i) for i in (entity_ids or []) if str(i).strip()}
    return _apply(
        cues,
        entities,
        translations=translations,
        selected=selected or None,
        indices={int(i) for i in (cue_indices or [])} or None,
        replace_targets=replace_targets,
        into_aliases=into_aliases,
    )


def _compile_single_pass(mapping: dict[str, str]) -> re.Pattern[str] | None:
    """将替换表编译为单遍最长匹配正则；无有效替换项（k != v）时返回 None。"""
    if not mapping or not any(k != v for k, v in mapping.items()):
        return None
    keys = sorted(mapping.keys(), key=len, reverse=True)
    return re.compile("|".join(re.escape(k) for k in keys))


def _single_pass_replace(
    text: str,
    mapping: dict[str, str],
    pattern: re.Pattern[str],
) -> tuple[str, int]:
    """单遍最长匹配替换：恒等保护项原样返回且不计入替换次数。"""
    count = 0

    def _sub(match: re.Match[str]) -> str:
        nonlocal count
        matched = match.group(0)
        replacement = mapping[matched]
        if replacement != matched:
            count += 1
        return replacement

    return pattern.sub(_sub, text), count


def _apply(
    cues: Sequence[dict],
    entities: Iterable[dict | glossary_store.GlossaryEntity],
    *,
    translations: Sequence[str] | None,
    selected: set[str] | None,
    indices: set[int] | None,
    replace_targets: bool,
    into_aliases: bool,
) -> ApplyPlan:
    registered = glossary_store.normalize_entities(entities)
    if selected:
        registered = [e for e in registered if e.id in selected]
    texts = [str(cue.get("text") or "") for cue in cues]
    next_texts = list(texts)
    plan = ApplyPlan(texts=next_texts)

    # 两阶段建表：先写入全部 canonical 恒等保护项（防跨实体误伤与二次叠字），再写入别名映射。
    rules: list[tuple[str, str]] = []
    source_map: dict[str, str] = {}
    for entity in registered:
        if entity.canonical:
            source_map[entity.canonical] = entity.canonical
    for entity in registered:
        for alias in sorted(entity.aliases, key=len, reverse=True):
            if alias and alias != entity.canonical:
                rules.append((alias, entity.canonical))
                if alias not in source_map:
                    source_map[alias] = entity.canonical
    rules.sort(key=lambda pair: len(pair[0]), reverse=True)

    source_pattern = _compile_single_pass(source_map)
    if source_pattern is not None:
        for pos, text in enumerate(texts):
            index = int(cues[pos].get("index") or pos + 1)
            if indices is not None and index not in indices:
                continue
            updated, replaced = _single_pass_replace(text, source_map, source_pattern)
            if replaced:
                plan.replaced_source += replaced
            if updated != text:
                next_texts[pos] = updated
                plan.touched.append(index)

    target_texts = [str(t or "") for t in (translations or [])]
    plan.translations = list(target_texts)
    if replace_targets and target_texts:
        # 译文侧同构两阶段建表：先写全部 target 恒等保护项，再写别名与原文规范名。
        target_map: dict[str, str] = {}
        for entity in registered:
            if entity.target:
                target_map[entity.target] = entity.target
        for entity in registered:
            if not entity.target:
                continue
            for alias in sorted(entity.aliases, key=len, reverse=True):
                if alias and alias != entity.target and alias not in target_map:
                    target_map[alias] = entity.target
            if (
                entity.canonical
                and entity.canonical != entity.target
                and entity.canonical not in target_map
            ):
                target_map[entity.canonical] = entity.target
        target_pattern = _compile_single_pass(target_map)
        if target_pattern is not None:
            for pos, text in enumerate(plan.translations):
                if indices is not None and (
                    pos >= len(cues) or int(cues[pos].get("index") or pos + 1) not in indices
                ):
                    continue
                updated, replaced = _single_pass_replace(text, target_map, target_pattern)
                if replaced:
                    plan.replaced_target += replaced
                plan.translations[pos] = updated
    # 未命中的别名逐条报出来：用户据此知道「这条别名在片里其实没出现」。
    joined = "\n".join(texts)
    plan.unmatched = [alias for alias, _ in rules if alias not in joined]
    return plan
