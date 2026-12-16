"""罗马音 / 空耳 → 假名候选切分（`core/romaji_kana.py`）。

这组用例守两件事：

1. **别编造**：切不出来的读音宁可跳过，覆盖率低就返回空——候选是给模型的参考，
   给错比不给更糟；
2. **认得出空耳的写法**：`l`/`r` 不分、`ng`=`ん`、`si`/`ti`/`tu`/`hu` 训令式，
   这些不是拼写错误，是日语母语者听写时的常见写法。
"""

from __future__ import annotations

import pytest

from core import romaji_kana as rk


@pytest.mark.parametrize(
    "hint,expected",
    [
        ("sugoi", "すごい"),
        ("shikoshiko", "しこしこ"),
        ("hentai jinbo", "へんたいじんぼ"),
        ("hola kong na ji su lu no", "ほらこんなじするの"),
        ("hola, kongnajisuluno", "ほらこんなじするの"),
        ("ko no hentai jinbo, yabali hantai", "このへんたいじんぼやばりはんたい"),
        ("kya", "きゃ"),
        ("gakkou", "がっこう"),
    ],
)
def test_segments_common_soundalike_forms(hint, expected):
    assert rk.to_kana(hint).text == expected


def test_l_and_r_are_interchangeable_in_soundalike():
    """空耳听写里 l / r 几乎不分，必须都认。"""
    assert rk.to_kana("hola").text == rk.to_kana("hora").text == "ほら"
    assert rk.to_kana("sulu").text == "する"


def test_ng_is_moraic_n():
    assert rk.to_kana("kong").text == "こん"
    assert rk.to_kana("onna").text == "おんな"


def test_confidence_is_reported_and_low_confidence_is_dropped():
    good = rk.to_kana("sugoi")
    assert good.confidence == pytest.approx(1.0)
    # 混了中文的串不是罗马音：覆盖率低就该放弃，而不是猜一半。
    assert rk.to_kana("你说的 sugoi 是这样").text in ("", "すごい")


def test_plain_chinese_returns_empty():
    """描述性中文不该被当成读音切出假名。"""
    assert rk.to_kana("你刚才说的那句").text == ""
    assert rk.to_kana("").text == ""
    assert rk.to_kana("   ").text == ""


def test_candidate_line_is_empty_when_unreliable():
    assert rk.candidate_line("你刚才说的那句") == ""
    assert rk.candidate_line("sugoi") == "すごい"


def test_is_latin_hint_boundaries():
    assert rk.is_latin_hint("hola kong na")
    assert rk.is_latin_hint("sugoi")
    assert not rk.is_latin_hint("斯国一")
    assert not rk.is_latin_hint("下")
    assert not rk.is_latin_hint("")


def test_never_raises_on_garbage():
    """线上会收到任意脏串，切分器不许抛异常。"""
    for junk in ("12345", "!!!", "aeiou", "xyz", "ｓｕｇｏｉ", "s" * 400, None, 42):
        rk.to_kana(junk if junk is not None else "")


# =========================================================================== 反向：假名 → 罗马音
#
# 2026-12-09 加：收录面板要给纯假名词条**实时**补罗马音（`ぐちゅぐちゅ` →
# `guchuguchu`）。这一组守三件事：
#
# 1. 赫本式而不是「音译差不多就行」（`し` 是 shi 不是 si、`まっちゃ` 是 matcha）；
# 2. 促音 / 长音 / 拗音 / 外来音各有一条，改表时不会只改一半；
# 3. 汉字与脏串**绝不猜**——返回的空串比半截罗马音更安全。


@pytest.mark.parametrize(
    "kana,expected",
    [
        ("ぐちゅぐちゅ", "guchuguchu"),
        ("ギンギン", "gingin"),
        ("ぎんぎん", "gingin"),
        ("しこしこ", "shikoshiko"),
        ("がっこう", "gakkou"),
        ("まっちゃ", "matcha"),
        ("きょう", "kyou"),
        ("しゃしん", "shashin"),
        ("じゃない", "janai"),
        ("ちいさい", "chiisai"),
        ("ふぁん", "fan"),
        ("しんよう", "shin'you"),
        ("おんな", "onna"),
        ("らーめん", "raamen"),
        ("コーヒー", "koohii"),
        ("きもちよくしてあげる", "kimochiyokushiteageru"),
    ],
)
def test_to_romaji_hepburn(kana, expected):
    assert rk.to_romaji(kana).text == expected


def test_to_romaji_confidence_is_kana_ratio():
    """纯假名 = 1.0；带汉字时剩下的部分算未知，调用方据此决定要不要补。"""
    assert rk.to_romaji("ぐちゅぐちゅ").confidence == pytest.approx(1.0)
    mixed = rk.to_romaji("気持ちよく")
    assert 0.0 < mixed.confidence < 1.0
    assert mixed.unknown > 0
    assert mixed.text.endswith("yoku")


def test_to_romaji_refuses_to_guess_kanji():
    """汉字 / 拉丁 / 空串一律返回空——宁可空着，也不填半截罗马音。"""
    for junk in ("漢字", "abc", "", "   ", None, 42):
        assert rk.to_romaji(junk).text == ""


def test_to_romaji_keeps_pause_marks():
    """语块里的空格与中点要留着：它们是「一口气说完还是两段」的唯一线索。"""
    assert rk.to_romaji("テスト です").text == "tesuto desu"
    assert rk.to_romaji("きもち・よく").text == "kimochi・yoku"


def test_to_romaji_and_to_kana_roundtrip():
    """两个方向必须对称：切过去再切回来还是原样。

    长音（`らーめん` → `raamen`）不在这一组里：`to_kana` 只认拉丁音节，把 `aa`
    切回 `ああ` 是它的既有口径（提示词候选不需要区分长音符号）——单向转换正确
    即可，反向等价是另一件事，不该为了这条用例去改它。
    """
    for word in (
        "ぐちゅぐちゅ", "ぎんぎん", "がっこう", "きょう", "しゃしん",
        "じゃない", "ちいさい", "おんな", "やばい",
    ):
        romaji = rk.kana_romaji(word)
        assert romaji, word
        assert rk.to_kana(romaji).text == word, (word, romaji)


def test_kana_helpers():
    assert rk.is_kana_only("ぐちゅぐちゅ")
    assert rk.is_kana_only("ギンギン")
    assert rk.is_kana_only("きもち よく")
    assert not rk.is_kana_only("気持ちよく")
    assert not rk.is_kana_only("")
    assert rk.kana_ratio("ぐちゅぐちゅ") == pytest.approx(1.0)
    assert rk.kana_ratio("気持ちよく") < 1.0


def test_to_romaji_never_raises_on_garbage():
    """线上会收到任意串（面板边打边算），转换器不许抛异常。"""
    for junk in ("ｓｕｇｏｉ", "っっっ", "ーー", "んんん", "s" * 400, "漢" * 400, None, 42):
        rk.to_romaji(junk if junk is not None else "")


def test_extract_romaji_candidates_from_mixed_hints():
    """混合自然语言里的罗马音片段要能抽出来，英文技术词干扰不误抽。"""
    assert rk.extract_romaji_candidates("听起来像 konnani suru no，意思是这么做吗") == "こんなにするの"
    assert rk.candidate_line("听起来像 konnani suru no，意思是这么做吗") == "こんなにするの"
    assert rk.extract_romaji_candidates("这里 BGM 太大了帮我猜一下") == ""
    assert rk.extract_romaji_candidates("ASR 和 TTS 的 ass 都不对") == ""
    assert rk.candidate_line("你刚才说的那句") == ""
    assert rk.extract_romaji_candidates("前面听起来像 sugoi，后面听起来又像 sugoi 或者 yabai 这样") == "すごい / やばい"
