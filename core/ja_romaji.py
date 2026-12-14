"""纯本地日文 → 罗马音：假名快路径 + macOS 系统 `CFStringTokenizer` 汉字读音。

为什么需要它（2026-12-11 用户报障）：

个人词库里只要词条带汉字，`core/romaji_kana.to_romaji()` 就只能转出假名那部分，
`手まんこ` / `興奮` / `金玉も` 的罗马音一直是空的；点「AI 补全」又要等本地模型
（实测 25.5 秒后还可能 422）。而 macOS 自带 `CoreFoundation.framework` 里就有
日语分词器与拉丁转写属性——`ctypes` 直接调，**零外部依赖、零打包体积增量、
纯本地离线**（敏感片源 100% 安全），实测亚毫秒级。

三条确定性管线（按顺序走，绝不猜词、绝不联网）：

1. **纯假名快路径**：`core.romaji_kana.to_romaji()`，标准赫本式；
2. **含汉字主路径（macOS）**：`CFStringTokenizer`（`ja_JP` locale +
   `kCFStringTokenizerAttributeLatinTranscription`）逐词取拉丁转写，再做
   确定性的促音 / 长音规范化；
3. **非 macOS / 调用失败降级**：只转假名片段，汉字原样跳过，**绝不报错**。

口径与 :mod:`core.romaji_kana` 一致：只做确定性转换，切不出来就返回空串，让调用方
（词库保存）保留空字段而不是填一串半截的读音；用户手改过的罗马音任何情况下不被覆盖
（这条在 `core/lexicon.py` 的保存链路里守）。
"""

from __future__ import annotations

import ctypes
import re
import unicodedata
from functools import lru_cache

from .romaji_kana import fold_script, is_kana_only, kana_romaji

__all__ = [
    "auto_romaji",
    "auto_romaji_with_source",
    "tokenizer_available",
    "word_readings",
    "apply_spoken_fixes",
]

#: `kCFStringEncodingUTF8`（CoreFoundation 常量，见 CFStringEncodingExt.h）。
_UTF8 = 0x08000100
#: `kCFStringTokenizerUnitWordBoundary`：按词推进，才拿得到逐词的读音。
_UNIT_WORD_BOUNDARY = 4
#: `kCFStringTokenizerAttributeLatinTranscription` = 1 << 16。
_ATTR_LATIN = 1 << 16

_FRAMEWORK = "/System/Library/Frameworks/CoreFoundation.framework/CoreFoundation"

#: `~tsu` 是 CFStringTokenizer 对促音 `っ` 的拉丁转写形态（如 `i~tsu teru`）。
#: 先处理 `ch`（`まっちゃ` → matcha），再处理普通辅音（`言ってる` → itteru）。
_SOKUON_CH = re.compile(r"[~〜]\s*tsu\s*ch", re.IGNORECASE)
_SOKUON = re.compile(r"[~〜]\s*tsu\s*([a-z])", re.IGNORECASE)

#: macron（长音符号）回退成可读拼写：Ō → ou（「東京」とうきょう 的口语罗马音习惯）。
_MACRONS = {
    "ā": "aa",
    "ī": "ii",
    "ū": "uu",
    "ē": "ee",
    "ō": "ou",
    "Ā": "Aa",
    "Ī": "Ii",
    "Ū": "Uu",
    "Ē": "Ee",
    "Ō": "Ou",
}

_SPACE = re.compile(r"\s+")
#: 空格贴在标点前的清理（`kikoeteru ,` → `kikoeteru,`）。
_SPACE_BEFORE_PUNCT = re.compile(r"\s+([,.;:!?、。，．！？])")
#: 片名 / 编号里的连字符两侧不该有空格（`DMOW - 132` → `DMOW-132`）。
_SPACE_AROUND_HYPHEN = re.compile(r"\s*-\s*")

#: 连在**假名动词干**后面的助动词 / 补助动词：分词器会把 `聞こえ|てる`、`し|て`
#: 切成两个词，读音连写才是「一个词」的读法（`kikoeteru` / `shite`）。
#: 只在这些词形上连写——前置词是汉字名词时不连（`耳元|で` 读 `mimimoto de`）。
_MERGE_AFTER = frozenset(
    {"te", "de", "ta", "da", "teru", "deru", "re", "ru", "masu", "masen", "mashita", "nai"}
)

#: 助词 `は` / `へ` 要按**口语**读（`wa` / `e`）。分词器一律给书面音 `ha` / `he`，
#: 于是 `最初は` → `saisho ha`、`私は` → `watakushi ha`——用户实测到的脏读音之一。
#: 只在「独立成词」时替换（`:func:`_via_parts` 的逐词结果里，词形恰好是 `は`），
#: 绝不做全串替换：`はな` / `はい` 这些实词的 `ha` 必须原样留着。
_PARTICLE_SPOKEN = {"は": "wa", "へ": "e"}

#: 高频口语词的确定性读音覆写（词形 → 罗马音）。
#: 用户实测三条：`身体` 被读成 `shintai`（口语是 `karada`）、`私` 被读成 `watakushi`
#: （口语是 `watashi`）。这类偏差不是分词器的 bug——书面语确实那么读——所以只能
#: 用一张**极小、可维护**的表逐条钉住，而不是放宽任何启发式。
#: 表只对「词形完全等于左边」的整词生效，绝不参与部分匹配。
_SPOKEN_OVERRIDES = {
    "身体": "karada",
    "私": "watashi",
    "金玉": "kintama",
    "一人": "hitori",
    "今日": "kyou",
    "本当": "hontou",
    "大丈夫": "daijoubu",
    "気持ち": "kimochi",
    "気持ちいい": "kimochi ii",
}

#: 词尾孤立促音（`弱っ`）的拖尾：分词器把 `っ` 转成 `tsu`，口语里它是被截断的顿挫。
_TRAILING_SOKUON = re.compile(r"tsu$")


class _CFRange(ctypes.Structure):
    """`CFRange`：两个 `CFIndex`（macOS 上是 `long`）。"""

    _fields_ = [("location", ctypes.c_long), ("length", ctypes.c_long)]


class _CoreFoundation:
    """一小撮 CoreFoundation 函数的签名绑定（只读调用，没有所有权转移）。"""

    def __init__(self, lib: ctypes.CDLL) -> None:
        self.lib = lib
        void_p = ctypes.c_void_p
        lib.CFStringCreateWithCString.argtypes = [void_p, ctypes.c_char_p, ctypes.c_uint32]
        lib.CFStringCreateWithCString.restype = void_p
        lib.CFStringCreateWithSubstring.argtypes = [void_p, void_p, _CFRange]
        lib.CFStringCreateWithSubstring.restype = void_p
        lib.CFStringGetLength.argtypes = [void_p]
        lib.CFStringGetLength.restype = ctypes.c_long
        lib.CFStringGetCString.argtypes = [void_p, ctypes.c_char_p, ctypes.c_long, ctypes.c_uint32]
        lib.CFStringGetCString.restype = ctypes.c_bool
        lib.CFStringTokenizerCreate.argtypes = [void_p, void_p, _CFRange, ctypes.c_ulong, void_p]
        lib.CFStringTokenizerCreate.restype = void_p
        lib.CFStringTokenizerAdvanceToNextToken.argtypes = [void_p]
        lib.CFStringTokenizerAdvanceToNextToken.restype = ctypes.c_ulong
        lib.CFStringTokenizerCopyCurrentTokenAttribute.argtypes = [void_p, ctypes.c_ulong]
        lib.CFStringTokenizerCopyCurrentTokenAttribute.restype = void_p
        lib.CFStringTokenizerGetCurrentTokenRange.argtypes = [void_p]
        lib.CFStringTokenizerGetCurrentTokenRange.restype = _CFRange
        lib.CFLocaleCreate.argtypes = [void_p, void_p]
        lib.CFLocaleCreate.restype = void_p
        lib.CFRelease.argtypes = [void_p]
        lib.CFRelease.restype = None

    # -- CFString 与 Python str 互转 ------------------------------------

    def string(self, value: str) -> int | None:
        raw = str(value or "").encode("utf-8")
        return self.lib.CFStringCreateWithCString(None, raw, _UTF8)

    def text_of(self, ref: int | None) -> str:
        if not ref:
            return ""
        length = max(1, int(self.lib.CFStringGetLength(ref)))
        size = length * 4 + 1
        buf = ctypes.create_string_buffer(size)
        if not self.lib.CFStringGetCString(ref, buf, size, _UTF8):
            return ""
        return buf.value.decode("utf-8", "replace")

    def release(self, ref: int | None) -> None:
        if ref:
            self.lib.CFRelease(ref)


_CF: _CoreFoundation | None = None
_CF_TRIED = False


def _cf() -> _CoreFoundation | None:
    """懒加载 CoreFoundation；失败只记一次，之后全部走降级路径。"""
    global _CF, _CF_TRIED
    if _CF_TRIED:
        return _CF
    _CF_TRIED = True
    try:
        _CF = _CoreFoundation(ctypes.CDLL(_FRAMEWORK))
    except (OSError, AttributeError):
        _CF = None
    return _CF


def tokenizer_available() -> bool:
    """本机是否真的能调 CoreFoundation 分词器（测试 / 诊断用）。"""
    return _cf() is not None


def word_readings(text: str) -> list[tuple[str, str]]:
    """**逐词**取 ``(词形, 拉丁转写)``；平台不支持 / 调用失败返回空列表。

    专名巡检（`core/glossary_scan.py`）必须按**词边界**比对读音：跨词滑窗子串匹配
    会把 `時間なら (jikan nara)` 拼成 `kanna`，实测 212 条里立刻多出 72 条噪声。
    所以这里把分词结果原样交出去，调用方自己决定要不要拼相邻两词。
    """
    parts = _via_parts(text)
    return apply_spoken_fixes(parts) if parts else []


def apply_spoken_fixes(parts: list[tuple[str, str]]) -> list[tuple[str, str]]:
    """把逐词 ``(词形, 书面读音)`` 收敛成**口语读音**（确定性、可单测）。

    三件事，全部只在词边界上做：

    1. 助词 `は` / `へ` 读 `wa` / `e`（`最初は` → `saisho wa`）；
    2. 高频口语词按 :data:`_SPOKEN_OVERRIDES` 覆写（`身体` → `karada`）；
    3. 词尾孤立促音去掉 `tsu` 拖尾（`弱っ` → `yowa`）——`っ` 出现在词尾说明
       这个词被截断了，口语里没有 `tsu` 这个音节。
    """
    out: list[tuple[str, str]] = []
    for original, latin in parts:
        word = str(original or "")
        value = str(latin or "").strip()
        override = _SPOKEN_OVERRIDES.get(word)
        if override:
            value = override
        elif word in _PARTICLE_SPOKEN:
            value = _PARTICLE_SPOKEN[word]
        elif word.endswith("っ") and _TRAILING_SOKUON.search(value):
            value = _TRAILING_SOKUON.sub("", value)
        out.append((original, _normalize(value)))
    return out


def _via_parts(text: str) -> list[tuple[str, str]] | None:
    """逐词 ``(原词, 拉丁转写)``；含助动词连写合并（`し|て` → `shite`）。"""
    cf = _cf()
    if cf is None:
        return None
    src = cf.string(text)
    if not src:
        return None
    # 显式 ja_JP：不传时系统语言是中文，纯汉字的 `興奮` 会被读成拼音 xiingfèn。
    locale = cf.lib.CFLocaleCreate(None, cf.string("ja_JP"))
    parts: list[tuple[str, str]] = []
    try:
        tokenizer = cf.lib.CFStringTokenizerCreate(
            None,
            src,
            _CFRange(0, cf.lib.CFStringGetLength(src)),
            _UNIT_WORD_BOUNDARY,
            locale,
        )
        if not tokenizer:
            return None
        while cf.lib.CFStringTokenizerAdvanceToNextToken(tokenizer):
            attr = cf.lib.CFStringTokenizerCopyCurrentTokenAttribute(tokenizer, _ATTR_LATIN)
            piece = cf.text_of(attr)
            if attr:
                cf.release(attr)
            rng = cf.lib.CFStringTokenizerGetCurrentTokenRange(tokenizer)
            sub = cf.lib.CFStringCreateWithSubstring(None, src, rng)
            original = cf.text_of(sub)
            if sub:
                cf.release(sub)
            if not piece:
                # 标点 / 拉丁词 / 数字没有读音属性：原样取回词形（数字与英文要保留，
                # 「DMOW-132」这种片名混在词条里时才有东西可显示）。
                piece = original
            if piece:
                parts.append((original, piece))
        cf.lib.CFRelease(tokenizer)
    finally:
        cf.release(src)
        cf.release(locale)
    if not parts:
        return None
    merged: list[tuple[str, str]] = []
    previous = ""
    for original, latin in parts:
        chunk = latin.strip()
        if not chunk:
            continue
        # 助动词连写：`し|て` → `shite`、`聞こえ|てる` → `kikoeteru`；
        # 前置词是汉字（`耳元|で`）时不连，保留可读的词间空格。
        if merged and chunk in _MERGE_AFTER and _ends_with_kana(previous):
            merged[-1] = (f"{merged[-1][0]}{original}", f"{merged[-1][1]}{chunk}")
        else:
            merged.append((original, chunk))
        previous = original
    return merged or None


def _via_tokenizer(text: str) -> str | None:
    parts = _via_parts(text)
    if not parts:
        return None
    fixed = apply_spoken_fixes(parts)
    return " ".join(latin for _, latin in fixed if latin) or None


def _normalize(raw: str) -> str:
    """促音 / macron / 空白规范化（确定性，可单测）。"""
    text = unicodedata.normalize("NFC", str(raw or "")).strip()
    if not text:
        return ""
    for source, target in _MACRONS.items():
        text = text.replace(source, target)
    text = _SOKUON_CH.sub("tch", text)
    text = _SOKUON.sub(r"\1\1", text)
    text = text.replace("~", "").replace("〜", "")
    text = text.lower()
    text = _SPACE.sub(" ", text)
    text = _SPACE_AROUND_HYPHEN.sub("-", text)
    text = _SPACE_BEFORE_PUNCT.sub(r"\1", text)
    return text.strip()


def _ends_with_kana(text: str) -> bool:
    """上一个词是否以假名收尾（判断「是不是动词活用形」的便宜口径）。

    `聞こえ` / `焦らさ` / `し` 以假名收尾 → 后面的助动词连写；`耳元` 以汉字收尾
    → `で` 是格助词，保留词间空格（`mimimoto de`）。
    """
    return bool(text) and is_kana_only(text[-1])


def _kana_fallback(text: str) -> str:
    """非 macOS 降级：只转假名片段，汉字跳过（宁可短，也不编造读音）。"""
    folded = fold_script(text)
    out: list[str] = []
    run: list[str] = []

    def flush() -> None:
        if run:
            out.append(kana_romaji("".join(run)))
            run.clear()

    for ch in folded:
        if is_kana_only(ch):
            run.append(ch)
            continue
        flush()
        if ch.isspace():
            out.append(" ")
    flush()
    return _normalize(" ".join(part for part in out if part))


def auto_romaji_with_source(term: str) -> tuple[str, str]:
    """`(罗马音, 来源)`；来源 ∈ `kana` / `macos_tokenizer` / `kana_fallback` / `none`。

    词库保存与 `/api/lexicon/romaji` 共用这一个入口，两边口径不会漂开。
    """
    text = unicodedata.normalize("NFKC", str(term or "")).strip()
    if not text:
        return "", "none"
    if is_kana_only(text):
        romaji = _normalize(kana_romaji(text))
        return (romaji, "kana") if romaji else ("", "none")
    try:
        tokenized = _via_tokenizer(text)
    except Exception:  # noqa: BLE001 - 系统框架调用失败只能降级，不能影响收录
        tokenized = None
    if tokenized:
        romaji = _normalize(tokenized)
        if romaji:
            return romaji, "macos_tokenizer"
    fallback = _kana_fallback(text)
    if fallback:
        return fallback, "kana_fallback"
    return "", "none"


@lru_cache(maxsize=2048)
def auto_romaji(term: str) -> str:
    """给任意日语词条 / 语块算罗马音；算不出来返回空串（绝不抛错）。"""
    try:
        return auto_romaji_with_source(term)[0]
    except Exception:  # noqa: BLE001 - 读音补全失败不该影响收录
        return ""
