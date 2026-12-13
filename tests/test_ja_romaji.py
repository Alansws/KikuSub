"""纯本地日文 → 罗马音（`core/ja_romaji.py`）。

分三层：

1. **规范化纯函数**：促音 `~tsu`、macron 长音、空格 / 标点 / 连字符清理；
2. **纯假名快路径**：不走 CoreFoundation，结果与 `romaji_kana` 一致；
3. **macOS 汉字路径**：`CFStringTokenizer` 的实测样例（用户 2026-12-11 报障的 16 条
   真实词条 / 语块）。非 macOS 或调用失败时降级只转假名片段，断言不依赖平台。
"""

from __future__ import annotations

import pytest

from core import ja_romaji
from core.ja_romaji import auto_romaji, auto_romaji_with_source
from core.romaji_kana import kana_romaji


@pytest.fixture(autouse=True)
def _fresh_cache():
    """`auto_romaji` 带 lru_cache：每条用例前清掉，测降级路径时不会读到旧值。"""
    ja_romaji.auto_romaji.cache_clear()
    yield
    ja_romaji.auto_romaji.cache_clear()


# --------------------------------------------------------------------------- 规范化


def test_normalize_sokuon_and_macron():
    assert ja_romaji._normalize("i~tsu teru") == "itteru"
    assert ja_romaji._normalize("ta~tsu teru") == "tatteru"
    assert ja_romaji._normalize("ma~tsu cha") == "matcha"
    assert ja_romaji._normalize("kōfun") == "koufun"
    assert ja_romaji._normalize("  Kimochi   yoku  ") == "kimochi yoku"


def test_normalize_keeps_hyphenated_numbers_tight():
    assert ja_romaji._normalize("dmow - 132") == "dmow-132"
    assert ja_romaji._normalize("kikoeteru ,") == "kikoeteru,"


# --------------------------------------------------------------------------- 快路径


def test_kana_only_uses_local_table_without_tokenizer(monkeypatch):
    """纯假名绝不调 CoreFoundation（零开销、平台无关）。"""

    def boom(_text: str):  # pragma: no cover - 被调到这里就是失败
        raise AssertionError("纯假名不该走分词器")

    monkeypatch.setattr(ja_romaji, "_via_tokenizer", boom)
    assert auto_romaji("ぐちゅぐちゅ") == kana_romaji("ぐちゅぐちゅ") == "guchuguchu"
    assert auto_romaji("おはよう") == "ohayou"
    assert auto_romaji_with_source("ギンギン") == ("gingin", "kana")


def test_empty_and_latin_only():
    assert auto_romaji("") == ""
    assert auto_romaji("   ") == ""
    assert auto_romaji_with_source("") == ("", "none")


# --------------------------------------------------------------------------- 汉字路径


requires_tokenizer = pytest.mark.skipif(
    not ja_romaji.tokenizer_available(), reason="需要 macOS CoreFoundation 分词器"
)

#: 用户 2026-12-11 报障时给出的真实词条 / 语块（执行方案 §0.4 与 §2.1 的验收样例）。
TOKENIZER_CASES = [
    ("言ってる", "itteru"),
    ("手まんこ", "te manko"),
    ("口まんこ", "kuchi manko"),
    ("耳元で", "mimimoto de"),
    ("聞こえてる", "kikoeteru"),
    ("興奮", "koufun"),
    ("気持ちよくしてあげる", "kimochi yoku shite ageru"),
    ("すっごい立ってるわ", "suggoi tatteru wa"),
    ("焦らされて怒ってるでしょ", "jirasarete okotteru desho"),
    ("ちんぽ汁溜まってる?", "chinpo shiru tamatteru?"),
]


@requires_tokenizer
@pytest.mark.parametrize("term,expected", TOKENIZER_CASES)
def test_macos_tokenizer_reads_kanji_terms(term, expected):
    romaji, source = auto_romaji_with_source(term)
    assert romaji == expected
    assert source == "macos_tokenizer"


@requires_tokenizer
def test_tokenizer_handles_phrase_without_kanji_glue():
    """语块里的格助词不连写（可读性优先），动词活用连写。"""
    assert auto_romaji("金玉も") == "kintama mo"
    assert auto_romaji("我慢汁出ちゃってるなの？") == "gaman shiru de chatteru na no?"


@requires_tokenizer
@pytest.mark.parametrize(
    "term,expected",
    [
        # 用户 2026-12-13 实测到的四条脏读音（115 张真实词卡里挑出来的）
        ("最初は", "saisho wa"),
        ("身体", "karada"),
        ("金玉も", "kintama mo"),
        ("私も", "watashi mo"),
        ("弱っ", "yowa"),
    ],
)
def test_spoken_readings_beat_the_written_form(term, expected):
    """助词 `は` 读 `wa`、口语词按覆写表读、词尾孤立促音不拖 `tsu`。

    这三条都是**分词器给的是书面读音**（书面语确实那样念），所以只能在词边界上
    用一张确定性的表纠回来，绝不能改成模糊启发式。
    """
    assert auto_romaji(term) == expected


@requires_tokenizer
def test_spoken_fixes_never_touch_real_words():
    """`はな` / `はい` / `こんにちは` 的 `ha` 是实词读音，绝不能被助词规则改掉。"""
    assert auto_romaji("はな") == "hana"
    assert auto_romaji("はい") == "hai"
    assert "ha" in auto_romaji("こんにちは")


def test_fallback_without_tokenizer_only_reads_kana(monkeypatch):
    """非 macOS / 调用失败：只转假名片段，汉字跳过，绝不抛错、绝不编造读音。"""
    monkeypatch.setattr(ja_romaji, "_via_tokenizer", lambda _text: None)
    assert auto_romaji("耳元で") == "de"
    # 汉字被跳过，促音失去前一音节时只剩辅音：`言ってる` → `tteru`（宁可残缺不编造）
    assert auto_romaji("言ってる") == "tteru"
    assert auto_romaji("手まんこ") == "manko"
    romaji, source = auto_romaji_with_source("興奮")
    assert (romaji, source) == ("", "none")


def test_tokenizer_never_raises_on_odd_input(monkeypatch):
    """任何内部异常都收敛成空串：保存词条不该因为读音补全失败而失败。"""

    def boom(_text: str):
        raise RuntimeError("cf 炸了")

    monkeypatch.setattr(ja_romaji, "_via_tokenizer", boom)
    assert auto_romaji("耳元で") == "de"
    assert auto_romaji("漢字") == ""
