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
