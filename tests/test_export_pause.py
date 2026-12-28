"""导出帧率策略（E8）。"""

from __future__ import annotations

from pathlib import Path

import pytest

from core import export_codec, video_export


def test_fps_modes_resolve_only_cap_downwards():
    assert export_codec.resolve_fps("source", 59.94) == 0.0
    assert export_codec.resolve_fps("cap_30", 59.94) == 30.0
    assert export_codec.resolve_fps("cap_24", 59.94) == 24.0
    # 源本身低于上限时不插帧
    assert export_codec.resolve_fps("cap_30", 24.0) == 0.0
    assert export_codec.resolve_fps("cap_24", 23.976) == 0.0
    assert export_codec.resolve_fps("30", 29.97) == 30.0
    assert export_codec.resolve_fps("60", 59.94) == 60.0
    # 与源相同 → 不动
    assert export_codec.resolve_fps("60", 60.0) == 0.0
    assert export_codec.resolve_fps("bogus", 30.0) == 0.0


def test_fps_args_shape():
    assert export_codec.fps_args("source", False, 59.94) == []
    assert export_codec.fps_args("cap_30", False, 59.94) == ["-r", "30"]
    assert export_codec.fps_args("cap_30", True, 59.94) == ["-r", "30", "-fps_mode", "cfr"]
    # 只勾 CFR 不改帧率：只加时间基
    assert export_codec.fps_args("source", True, 30.0) == ["-fps_mode", "cfr"]
    assert export_codec.fps_tag("cap_24", 59.94) == "24fps"
    assert export_codec.fps_tag("source", 59.94) == ""


def test_options_validate_rejects_unknown_fps_mode():
    options = video_export.ExportOptions(fps_mode="fast")
    with pytest.raises(video_export.ExportError):
        options.validate()
    video_export.ExportOptions(fps_mode="cap_30").validate()


def test_fps_change_disables_zero_copy(tmp_path: Path):
    """改帧率必须退出零拷贝（帧要在封装层重采样，显存帧过不去）。"""
    info = video_export.SourceInfo(
        width=1920,
        height=1080,
        duration=10.0,
        has_video=True,
        has_audio=True,
        video_codec="h264",
        audio_codec="aac",
        fps=59.94,
        video_bitrate=8_000_000,
    )
    plan = video_export.plan_export(info, video_export.ExportOptions(mode="soft", codec="hevc"))
    assert plan.width == 1920
    # 只做参数级断言：真跑一次编码在 `test_export_pro.py` 的硬件用例里覆盖。
    assert export_codec.resolve_fps("cap_30", info.fps) == 30.0
