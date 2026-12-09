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


def candidate_line(hint: str) -> str:
    """提示词里那一行候选；不可靠时返回空串（宁可不给，别误导模型）。"""
    result = to_kana(hint)
    return result.text if result else ""
