"""Python 侧时长与时间码格式化（>=1 小时规范进位 + 厘秒/毫秒防溢出）单测。"""

from __future__ import annotations

from core.clip_range import _clock
from core.subtitles import format_duration


def test_format_duration_boundaries_and_hours():
    assert format_duration(0) == "0.00 秒"
    assert format_duration(59.999) == "1 分 0.00 秒"
    assert format_duration(3599.9999) == "1 小时 0 分 0.00 秒"
    assert format_duration(3725) == "1 小时 2 分 5.00 秒"
    assert format_duration(4288.12) == "1 小时 11 分 28.12 秒"
    assert format_duration(10712) == "2 小时 58 分 32.00 秒"


def test_clip_range_clock_boundaries_and_hours():
    assert _clock(0) == "00:00.000"
    assert _clock(59.9999) == "01:00.000"
    assert _clock(3599.9999) == "1:00:00.000"
    assert _clock(3725) == "1:02:05.000"
    assert _clock(4288.12) == "1:11:28.120"
    assert _clock(10712) == "2:58:32.000"
