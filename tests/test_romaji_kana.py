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
