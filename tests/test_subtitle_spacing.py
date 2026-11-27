"""宽间距（双全角空格）必须一路活到观众眼前。

中文译文的「换气停顿」在 `lib/punctuation.ts` 里被换成 `\\u3000\\u3000`。这条链路
任何一环把它折叠成一个半角空格，用户看到的就是「点了没效果」：
字幕表 / 视频叠字（渲染层，另有截图回归）→ SRT/VTT/TXT → 双语排版 → 硬字幕折行。
这里守后四环（纯 Python、可单测）。
"""

from __future__ import annotations

from core.i18n import bilingual_cues, bilingual_entries
from core.subtitles import SubtitleCue, cues_to_srt, cues_to_txt, cues_to_vtt, srt_to_cues
from core.video_export import _wrap_line

WIDE = "\u3000\u3000"
TEXT = f"来{WIDE}乖乖把手指含进嘴里"


def test_srt_vtt_txt_preserve_wide_pause_spaces() -> None:
    cues = [SubtitleCue(0.0, 2.0, TEXT)]
    for rendered in (cues_to_srt(cues), cues_to_vtt(cues), cues_to_txt(cues)):
        assert TEXT in rendered
        # 不允许被压成一个空格 / 收尾 trim 掉
        assert "\u3000\u3000" in rendered
    assert srt_to_cues(cues_to_srt(cues))[0].text == TEXT


def test_bilingual_layout_keeps_inner_spacing() -> None:
    cue = SubtitleCue(0.0, 2.0, "おいで")
    out = bilingual_cues([cue], [TEXT])
    assert out[0].text == f"おいで\n{TEXT}"
    entries = bilingual_entries([cue], [TEXT])
    assert [entry.text for entry in entries] == ["おいで", TEXT]


class _PixelFont:
    """1 个字符 = 1px 的假字体：只为折行逻辑做纯函数测试，不碰真字体。"""

    def getlength(self, text: str) -> float:
        return float(len(text))


def test_hard_subtitle_wrap_keeps_wide_space_when_it_fits() -> None:
    assert _wrap_line(TEXT, _PixelFont(), 1000) == [TEXT]


def test_hard_subtitle_wrap_never_collapses_inner_spacing() -> None:
    # 窄到必须折行：只在宽空格处断开，字符一个不丢（行尾空白照例 trim 掉）
    lines = _wrap_line(TEXT, _PixelFont(), 6)
    assert len(lines) > 1
    assert "".join(lines).replace("\u3000", "") == TEXT.replace("\u3000", "")
    # 折行只允许在断点处去掉空白，绝不允许把「两个全角」折成一个半角
    assert not any("  " in line for line in lines)


# ---------------------------------------------------------------------------
# 2026-11-27 复核：折行点落在「双全角空格」中间时，下一行不许留前导全角空格。
#
# 现象：`来␣␣乖乖把手指含进嘴里` 在窄宽度下从两个全角之间断开，`_wrap_line` 的
# `current[cut:].lstrip()` 之后接上的仍然是空白，于是第二行以 `\u3000` 开头。
# 只 `rstrip()` 去不掉它 → 观众看到「上一行顶格、下一行缩进两格」的歪斜。
# ---------------------------------------------------------------------------


class _PixelFont:
    """1 个字符 = 1px 的假字体（与上面的测试同一口径）。"""

    def getlength(self, text):  # noqa: D102
        return float(len(text))


def test_wrap_never_leaves_leading_wide_space_on_continuation_lines() -> None:
    cases = [
        f"来{WIDE}乖乖把手指含进嘴里",
        f"啊{WIDE}{WIDE}双重停顿{WIDE}再说",
        f"他说：{WIDE}走吧，别等了。",
        f"{WIDE}缩进{WIDE}开头",
    ]
    for text in cases:
        for width in range(2, 30):
            lines = _wrap_line(text, _PixelFont(), width)
            for index, line in enumerate(lines):
                assert line[:1] not in ("\u3000", " "), (
                    f"折行后第 {index + 1} 行以空白开头（width={width}）：{line!r}"
                    f"\n整段：{[ln.replace(chr(0x3000), '<W>') for ln in lines]}"
                )


def test_wrap_keeps_wide_space_when_it_fits_inside_a_line() -> None:
    # 行内（非行首）的双全角必须原样保留：它是用户要的视觉间隔
    lines = _wrap_line(TEXT, _PixelFont(), 1000)
    assert lines == [TEXT]
    assert WIDE in lines[0]
    # 折行后行内也不许把双全角压成一个半角
    wrapped = _wrap_line(TEXT, _PixelFont(), 6)
    assert not any("  " in line for line in wrapped)
    assert all("\u3000" not in line or line.count("\u3000") == 2 for line in wrapped)


def test_wrap_drops_whitespace_only_fragments() -> None:
    # 折行点正好落在连续空白的正中间时，不许产出「只有空白」的一行
    for width in range(2, 40):
        lines = _wrap_line(f"甲{WIDE}{WIDE}{WIDE}{WIDE}乙", _PixelFont(), width)
        assert all(line.strip() for line in lines), f"width={width}: {lines!r}"


# ---------------------------------------------------------------------------
# 句首开引号内紧跟省略号（`「…就让你`）：引号内的省略号是语气，不许当行首清掉。
# 规则实现在 `desktop/renderer/src/lib/punctuation.ts`（TARGET_ELL_LEAD / 原文轨
# 的 atHead 判定）；这里守「它最后能原样活到导出的字幕文本」这一段。
# ---------------------------------------------------------------------------


def test_quote_leading_ellipsis_survives_export_roundtrip() -> None:
    text = "「…就让你慢下来」"
    cues = [SubtitleCue(0.0, 2.0, text)]
    for rendered in (cues_to_srt(cues), cues_to_vtt(cues), cues_to_txt(cues)):
        assert text in rendered
    assert srt_to_cues(cues_to_srt(cues))[0].text == text


def test_quote_leading_ellipsis_wraps_without_orphan_marks() -> None:
    text = "「…就让你慢下来」"
    for width in range(2, 30):
        lines = _wrap_line(text, _PixelFont(), width)
        assert all(line.strip() for line in lines)
        # 省略号不可能被折行吞掉
        assert "…" in "".join(lines)
