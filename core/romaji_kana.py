"""把罗马音 / 空耳拉丁转写按日语发音规则切成假名候选。

为什么需要它（2026-12-09 用户报障）：

核对台的听音线索大多是「听到什么就用拉丁字母或中文谐音写下来」（``sugoi`` /
``sigoyi`` / ``斯国一``）。把这种串直接丢给模型，任务形态是**开放生成**——模型可以
随手复述线索、音译成外语，或者干脆输出 ``Hola, Kong Na Ji Su Lu No``。同一批材料
改成「先按发音切出假名候选，再让模型在候选上结合上下文做选择与修正」，任务就从
生成退化成受限选择，本地小模型也稳得多。

这里只做**确定性**的音节切分，不猜词、不查词典：

- 纯规则表驱动，不引 pykakasi / fugashi / jaconv 之类新依赖（本机 venv 一个都没有）；
- 允许「非标准罗马音」：日语母语者听写空耳时 ``l`` 常常就是 ``r``，``ng`` 常常就是
  ``ん``，``si`` / ``ti`` / ``tu`` / ``hu`` 是训令式写法；
- 切不出来就原样跳过并用 ``?`` 占位，**绝不**编造；``confidence`` 如实反映覆盖率。

它只是提示词里的**参考候选**，不是答案：最终文本仍由模型结合前后文决定。
"""

from __future__ import annotations

import re

# 覆盖率低于这个值就不该把候选塞给模型（说明这串根本不是罗马音，可能是描述性中文）。
MIN_CONFIDENCE = 0.6

_LATIN_RE = re.compile(r"[A-Za-z]")
_NON_LATIN_RE = re.compile(r"[^a-z]")

# 三字母以上优先匹配：长音串、拗音、训令式写法。
_TABLE: dict[str, str] = {
    # 元音
    "a": "あ", "i": "い", "u": "う", "e": "え", "o": "お",
    # か行 / が行
    "ka": "か", "ki": "き", "ku": "く", "ke": "け", "ko": "こ",
    "ga": "が", "gi": "ぎ", "gu": "ぐ", "ge": "げ", "go": "ご",
    # さ行 / ざ行（si / zi 是训令式）
    "sa": "さ", "shi": "し", "si": "し", "su": "す", "se": "せ", "so": "そ",
    "za": "ざ", "ji": "じ", "zi": "じ", "zu": "ず", "ze": "ぜ", "zo": "ぞ",
    # た行 / だ行（ti / tu / hu 是训令式）
    "ta": "た", "chi": "ち", "ti": "ち", "tsu": "つ", "tu": "つ", "te": "て", "to": "と",
    "da": "だ", "di": "ぢ", "du": "づ", "de": "で", "do": "ど",
    # な行
    "na": "な", "ni": "に", "nu": "ぬ", "ne": "ね", "no": "の",
    # は行 / ば行 / ぱ行
    "ha": "は", "hi": "ひ", "fu": "ふ", "hu": "ふ", "he": "へ", "ho": "ほ",
    "ba": "ば", "bi": "び", "bu": "ぶ", "be": "べ", "bo": "ぼ",
    "pa": "ぱ", "pi": "ぴ", "pu": "ぷ", "pe": "ぺ", "po": "ぽ",
    # ま行
    "ma": "ま", "mi": "み", "mu": "む", "me": "め", "mo": "も",
    # や行
    "ya": "や", "yu": "ゆ", "yo": "よ",
    # ら行（l 全部当 r：空耳里几乎不分）
    "ra": "ら", "ri": "り", "ru": "る", "re": "れ", "ro": "ろ",
    "la": "ら", "li": "り", "lu": "る", "le": "れ", "lo": "ろ",
    # わ行
    "wa": "わ", "wo": "を", "o ": "お",
    # ん
    "n": "ん", "nn": "ん", "ng": "ん", "n'": "ん",
    # 拗音
    "kya": "きゃ", "kyu": "きゅ", "kyo": "きょ",
    "gya": "ぎゃ", "gyu": "ぎゅ", "gyo": "ぎょ",
    "sha": "しゃ", "shu": "しゅ", "sho": "しょ", "she": "しぇ",
    "sya": "しゃ", "syu": "しゅ", "syo": "しょ",
    "ja": "じゃ", "ju": "じゅ", "jo": "じょ", "je": "じぇ",
    "jya": "じゃ", "jyu": "じゅ", "jyo": "じょ",
    "cha": "ちゃ", "chu": "ちゅ", "cho": "ちょ", "che": "ちぇ",
    "tya": "ちゃ", "tyu": "ちゅ", "tyo": "ちょ",
    "nya": "にゃ", "nyu": "にゅ", "nyo": "にょ",
    "hya": "ひゃ", "hyu": "ひゅ", "hyo": "ひょ",
    "bya": "びゃ", "byu": "びゅ", "byo": "びょ",
    "pya": "ぴゃ", "pyu": "ぴゅ", "pyo": "ぴょ",
    "mya": "みゃ", "myu": "みゅ", "myo": "みょ",
    "rya": "りゃ", "ryu": "りゅ", "ryo": "りょ",
    "lya": "りゃ", "lyu": "りゅ", "lyo": "りょ",
    # 外来音
    "fa": "ふぁ", "fi": "ふぃ", "fe": "ふぇ", "fo": "ふぉ",
    "va": "ゔぁ", "vi": "ゔぃ", "vu": "ゔ", "ve": "ゔぇ", "vo": "ゔぉ",
    "thi": "てぃ", "dhi": "でぃ",
}

_MAX_KEY = max(len(key) for key in _TABLE)

#: 长音 / 促音：``kk`` 这种叠辅音先在原位产出一个「っ」。
#:
#: 故意**不含 `n`**：``onna`` / ``anna`` 里的 ``nn`` 是「ん + な」，不是促音；
#: 把 ``nn`` 当促音会切出「おっな」这种不存在的词。
_SOKUON_CONSONANTS = set("kgsztdhbpmr")

#: 中文谐音里最常见的假名读音映射。
#:
#: 只收**多字**短语：单字映射（「那」→な、「一」→い）会在任何中文句子里的常用字上
#: 误命中，把一段正常的中文描述切出半个假名，反而误导模型。
_CJK_HINTS: dict[str, str] = {
    "斯国": "すご", "斯勾": "すご", "思过": "すご",
}


class RomajiKana:
    """一次切分的结果。``text`` 为空表示这串根本不像罗马音。"""

    __slots__ = ("text", "confidence", "unknown")

    def __init__(self, text: str, confidence: float, unknown: int) -> None:
        self.text = text
        self.confidence = confidence
        self.unknown = unknown

    def __bool__(self) -> bool:
        return bool(self.text)

    def __repr__(self) -> str:  # pragma: no cover - 调试用
        return f"RomajiKana(text={self.text!r}, confidence={self.confidence:.2f})"


def is_latin_hint(hint: str) -> bool:
    """线索里拉丁字母占主导（而不是中文描述或已经是日语表记）。"""
    text = str(hint or "")
    latin = len(_LATIN_RE.findall(text))
    if latin < 2:
        return False
    return latin >= len(text.strip()) * 0.5


def _segment(text: str) -> RomajiKana:
    lowered = text.lower()
    # 只留字母，其它一律当音节边界（空格、逗号、连字符、破折号都可能断词）。
    pieces = _NON_LATIN_RE.split(lowered)
    out: list[str] = []
    consumed = 0
    unknown = 0

    for piece in pieces:
        if not piece:
            continue
        i = 0
        while i < len(piece):
            # 「ん」先单独判：n 后面不是元音 / y 才是拨音（kong / nna / n）。
            # 交给贪心表去匹配会先吃掉 "n"，`onna` 就切成「おんあ」而不是「おんな」。
            if piece[i] == "n":
                nxt = piece[i + 1] if i + 1 < len(piece) else ""
                if nxt == "n":
                    out.append("ん")
                    consumed += 1
                    i += 1
                    continue
                if nxt == "" or nxt not in "aiueoy":
                    out.append("ん")
                    consumed += 1
                    i += 1
                    continue
            # 促音：kk / tt / pp … 先产出一个「っ」再继续切后面的音节。
            if (
                i + 1 < len(piece)
                and piece[i] == piece[i + 1]
                and piece[i] in _SOKUON_CONSONANTS
            ):
                out.append("っ")
                consumed += 1
                i += 1
                continue
            matched = False
            for size in range(min(_MAX_KEY, len(piece) - i), 0, -1):
                chunk = piece[i : i + size]
                kana = _TABLE.get(chunk)
                if kana is None:
                    continue
                out.append(kana)
                consumed += size
                i += size
                matched = True
                break
            if matched:
                continue
            # 单辅音后面直接跟辅音（如「sh」被拆剩）——跳过，不编造。
            consumed += 1
            unknown += 1
            i += 1

    letters = len(_LATIN_RE.findall(lowered))
    if not letters:
        return RomajiKana("", 0.0, 0)
    confidence = max(0.0, min(1.0, consumed / letters)) if letters else 0.0
    text_out = "".join(out)
    if not text_out:
        return RomajiKana("", 0.0, unknown)
    return RomajiKana(text_out, confidence, unknown)


def to_kana(hint: str) -> RomajiKana:
    """把一段拉丁空耳转成假名候选；中文谐音走内置小表，其余返回空。"""
    text = str(hint or "").strip()
    if not text:
        return RomajiKana("", 0.0, 0)
    if is_latin_hint(text):
        result = _segment(text)
        return result if result.confidence >= MIN_CONFIDENCE else RomajiKana("", result.confidence, result.unknown)
    # 中文谐音：只做整串替换，不做逐字音译（逐字音译错得比模型还离谱）。
    for zh, kana in _CJK_HINTS.items():
        if zh in text:
            return RomajiKana(kana, 0.5, 0)
    return RomajiKana("", 0.0, 0)


_LATIN_SPAN_RE = re.compile(r"[A-Za-z][A-Za-z\s,'-]{1,}[A-Za-z]")
_VOWEL_RE = re.compile(r"[aeiou]")
_NON_ROMAJI_TERMS = frozenset({
    "ok", "ai", "asr", "tts", "bgm", "srt", "vtt", "ass",
    "jp", "ja", "zh", "en", "ng", "op", "ed",
})


def extract_romaji_candidates(hint: str) -> str:
    """从纯罗马音或「中文说明 + 罗马音」混合线索中抽取假名候选。"""
    text = str(hint or "").strip()
    if not text:
        return ""
    if is_latin_hint(text):
        return to_kana(text).text

    seen: set[str] = set()
    candidates: list[str] = []
    for match in _LATIN_SPAN_RE.finditer(text):
        span = match.group(0).strip(" \t\r\n,'-")
        if len(span) < 3:
            continue
        lowered = span.lower()
        if not _VOWEL_RE.search(lowered):
            continue
        words = [w for w in _NON_LATIN_RE.split(lowered) if w]
        if not words or all(w in _NON_ROMAJI_TERMS for w in words):
            continue
        res = _segment(span)
        if res.text and res.confidence >= MIN_CONFIDENCE and res.text not in seen:
            seen.add(res.text)
            candidates.append(res.text)

    if candidates:
        return " / ".join(candidates)

    for zh, kana in _CJK_HINTS.items():
        if zh in text:
            return kana
    return ""


def candidate_line(hint: str) -> str:
    """提示词里那一行候选；不可靠时返回空串（宁可不给，别误导模型）。"""
    return extract_romaji_candidates(hint)


# =========================================================================== 反向：假名 → 罗马音

#: 五十音表（平假名 → 赫本式罗马音）。罗列而不是由 :data:`_TABLE` 反推：
#: 那张表里 `si` / `shi` 是同一个「し」，反推只能挑一个，挑谁是隐式约定。
#: 这里把约定写明白——`し → shi`、`ち → chi`、`つ → tsu`、`ふ → fu`、`じ → ji`。
_ROWS: tuple[tuple[str, tuple[str, ...]], ...] = (
    ("あいうえお", ("a", "i", "u", "e", "o")),
    ("かきくけこ", ("ka", "ki", "ku", "ke", "ko")),
    ("がぎぐげご", ("ga", "gi", "gu", "ge", "go")),
    ("さしすせそ", ("sa", "shi", "su", "se", "so")),
    ("ざじずぜぞ", ("za", "ji", "zu", "ze", "zo")),
    ("たちつてと", ("ta", "chi", "tsu", "te", "to")),
    ("だぢづでど", ("da", "ji", "zu", "de", "do")),
    ("なにぬねの", ("na", "ni", "nu", "ne", "no")),
    ("はひふへほ", ("ha", "hi", "fu", "he", "ho")),
    ("ばびぶべぼ", ("ba", "bi", "bu", "be", "bo")),
    ("ぱぴぷぺぽ", ("pa", "pi", "pu", "pe", "po")),
    ("まみむめも", ("ma", "mi", "mu", "me", "mo")),
    ("やゆよ", ("ya", "yu", "yo")),
    ("らりるれろ", ("ra", "ri", "ru", "re", "ro")),
    ("わをん", ("wa", "o", "n")),
    ("ゐゑ", ("i", "e")),
    ("ぁぃぅぇぉ", ("a", "i", "u", "e", "o")),
    ("ゎゕゖ", ("wa", "ka", "ke")),
)

_BASE_ROMAJI: dict[str, str] = {}
for _chars, _sounds in _ROWS:
    for _ch, _sound in zip(_chars, _sounds):
        _BASE_ROMAJI.setdefault(_ch, _sound)

#: 两字符组合（拗音 + 外来音）。**显式列表而不是推导**：赫本式里 `しゃ` 是 `sha`
#: 不是 `shya`、`じゃ` 是 `ja` 不是 `jya`，推导规则每次都要特判，不如把约定写下来。
_COMBO_ROMAJI: dict[str, str] = {
    # 拗音
    "きゃ": "kya", "きゅ": "kyu", "きょ": "kyo",
    "ぎゃ": "gya", "ぎゅ": "gyu", "ぎょ": "gyo",
    "しゃ": "sha", "しゅ": "shu", "しょ": "sho",
    "じゃ": "ja", "じゅ": "ju", "じょ": "jo",
    "ちゃ": "cha", "ちゅ": "chu", "ちょ": "cho",
    "ぢゃ": "ja", "ぢゅ": "ju", "ぢょ": "jo",
    "にゃ": "nya", "にゅ": "nyu", "にょ": "nyo",
    "ひゃ": "hya", "ひゅ": "hyu", "ひょ": "hyo",
    "びゃ": "bya", "びゅ": "byu", "びょ": "byo",
    "ぴゃ": "pya", "ぴゅ": "pyu", "ぴょ": "pyo",
    "みゃ": "mya", "みゅ": "myu", "みょ": "myo",
    "りゃ": "rya", "りゅ": "ryu", "りょ": "ryo",
    "ゔゃ": "vya", "ゔゅ": "vyu", "ゔょ": "vyo",
    # 外来音
    "ふぁ": "fa", "ふぃ": "fi", "ふぇ": "fe", "ふぉ": "fo", "ふゅ": "fyu",
    "てぃ": "ti", "てゅ": "tyu", "でぃ": "di", "でゅ": "dyu",
    "うぃ": "wi", "うぇ": "we", "うぉ": "wo",
    "ゔぁ": "va", "ゔぃ": "vi", "ゔぇ": "ve", "ゔぉ": "vo",
    "しぇ": "she", "じぇ": "je", "ちぇ": "che", "いぇ": "ye",
    "きぇ": "kye", "ぎぇ": "gye", "にぇ": "nye", "ひぇ": "hye",
    "びぇ": "bye", "ぴぇ": "pye", "みぇ": "mye", "りぇ": "rye",
    "とぅ": "tu", "どぅ": "du", "すぃ": "si", "ずぃ": "zi",
}

_VOWELS = "aiueo"
#: 长音符。片假名写作 `ー`，平假名偶尔也用；两种都按长音处理。
_CHOON = "ー"
#: 原样保留的标点：它们是语块的停顿标记，删掉用户就分不清「一段还是两段」。
_KEEP_CHARS = frozenset("・、。！？「」『』（）,.!?…〜~-")


#: 能被确定性转写的全部假名字符（单字 + 组合里的第二个字 + 促音 / 长音）。
_KANA_CHARS = (
    frozenset(_BASE_ROMAJI)
    | frozenset(ch for combo in _COMBO_ROMAJI for ch in combo)
    | frozenset("っー")
)


def fold_script(text: str) -> str:
    """片假名折成平假名（长音符 `ー` 原样保留，它在两种写法里都是长音）。

    公开别名：个人词库要用它把「片假名词条 ⇒ 平假名假名」补齐
    （`ギンギン` 的 `reading` 是 `ぎんぎん`，不是它自己）。
    """
    out: list[str] = []
    for ch in text:
        code = ord(ch)
        out.append(chr(code - 0x60) if 0x30A1 <= code <= 0x30F6 else ch)
    return "".join(out)


def _sokuon(rest: str) -> str:
    """`っ` 单独占的那个辅音：`gakkou` 的 `k`、`matcha` 的 `t`。

    只返回辅音本身——后面的音节由主循环照常输出，两处都写就会变成 `gakkokou`。
    """
    if not rest:
        return ""
    if rest.startswith("ch"):
        return "t"
    if rest[0] in _VOWELS:
        return "'"
    return rest[0]


def _rest_romaji(text: str, start: int) -> str:
    """`start` 起那个**音节**的罗马音（含拗音 / 外来音，只探一步不递归）。"""
    if start >= len(text):
        return ""
    pair = text[start : start + 2]
    if len(pair) == 2 and pair in _COMBO_ROMAJI:
        return _COMBO_ROMAJI[pair]
    return _BASE_ROMAJI.get(text[start], "")


def to_romaji(kana: str) -> RomajiKana:
    """把假名转成赫本式罗马音（**纯本地、零延迟**，不查词典、不调模型）。

    为什么需要它（2026-12-09 用户报障）：收录面板里录 `ぐちゅぐちゅ` 这种纯假名
    词条时，用户不该再手打一遍 `guchuguchu`——两个字段重复描述同一个读音。
    反向的 :func:`to_kana` 早就有（罗马音 → 假名），这里补上对称的一半。

    口径（与 :func:`to_kana` 对称的两条）：

    - **只做确定性的逐音转换**：平/片假名、促音 `っ`、长音 `ー`、拗音、外来音；
      汉字一律跳过并计入 `unknown`，绝不猜读音（猜读音是 AI 补全那一路的事）；
    - **切不出来就返回空**：`confidence` 是「被认出来的字符占比」，任何调用方都能
      据此决定「补还是不补」——宁可空着让用户写，也不填一串半截罗马音。

    ``text`` 里保留原有空格与中点：它们常常是语块的停顿标记，删掉就丢失了信息。
    """
    raw = str(kana or "").strip()
    if not raw:
        return RomajiKana("", 0.0, 0)
    text = fold_script(raw)
    out: list[str] = []
    consumed = 0
    unknown = 0
    i = 0
    total = len(text)

    while i < total:
        ch = text[i]
        rest = _rest_romaji(text, i + 1)
        # 促音：把后一个音节的起音再写一遍（`がっこう` → gakkou、`まっちゃ` → matcha）。
        if ch == "っ":
            if rest:
                out.append(_sokuon(rest))
                consumed += 1
            else:
                unknown += 1
            i += 1
            continue
        # 长音：重复上一个词的收尾元音（`らーめん` → raamen）。
        if ch == _CHOON:
            if rest and rest[0] in _VOWELS:
                out.append(rest)
                consumed += 1
                i += 1
                continue
            tail = next(
                (c for ch_out in reversed(out) for c in reversed(ch_out) if c in _VOWELS), ""
            )
            if tail:
                out.append(tail)
                consumed += 1
            i += 1
            continue
        # 拗音 / 外来音：两字符组合优先于单字（`きゃ` 不能先被「き」吃掉）。
        combo = _COMBO_ROMAJI.get(text[i : i + 2])
        if combo:
            out.append(combo)
            consumed += 2
            i += 2
            continue
        base = _BASE_ROMAJI.get(ch)
        if base:
            # ん 后面接元音 / y 时写撇号（`しんよう` → shin'you），否则会读串。
            if base == "n" and rest and (rest[0] in _VOWELS or rest[0] == "y"):
                base = "n'"
            out.append(base)
            consumed += 1
            i += 1
            continue
        # 非假名：标点与空格原样保留（停顿标记），其余（汉字、拉丁）跳过并计入 unknown。
        if ch.isspace() or ch in _KEEP_CHARS:
            out.append(ch)
        else:
            unknown += 1
        i += 1

    result = "".join(out).strip()
    if not result:
        return RomajiKana("", 0.0, unknown)
    confidence = max(0.0, min(1.0, consumed / total)) if total else 0.0
    return RomajiKana(result, confidence, unknown)


def kana_romaji(kana: str) -> str:
    """只要罗马音字符串的薄封装（前端预览与 CLI 的默认出口）。"""
    return to_romaji(kana).text


def kana_ratio(kana: str) -> float:
    """假名占比（= :func:`to_romaji` 的 `confidence`，同一口径算一次）。

    调用方据此判断「这串够不够纯，值得自动补罗马音」：`ぐちゅぐちゅ` 是 1.0，
    `気持ちよく` 只有 0.6（汉字那部分认不出来），后者应该走 AI 补全。
    """
    return to_romaji(kana).confidence


def is_kana_only(kana: str, *, allow_space: bool = True) -> bool:
    """整串是不是纯假名（含促音 / 长音，可选允许空格）。

    收录面板的「实时补全」用它当闸门：只有纯假名才敢零延迟地补罗马音；
    带汉字的一律留给用户或 AI 补全按钮。
    """
    text = fold_script(str(kana or "").strip())
    if not text:
        return False
    for ch in text:
        if ch in _KANA_CHARS:
            continue
        if allow_space and ch.isspace():
            continue
        return False
    return True
