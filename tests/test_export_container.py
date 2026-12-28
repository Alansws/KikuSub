"""容器 / 音轨 / 音频编码决策（E9，纯函数）。

守三件事：默认值等于旧行为、MKV 才用 ASS 样式软字幕、显式 MP4 装不下时降级
MKV 而不是产出一个打不开的文件。
"""

from __future__ import annotations

from pathlib import Path

from core import export_container as ec


def test_defaults_match_legacy_behaviour():
    assert ec.DEFAULT_CONTAINER == "auto"
    assert ec.DEFAULT_AUDIO_TRACK == "auto"
    assert ec.DEFAULT_AUDIO_CODEC == "auto"
    # auto + copy：编码兼容 → MP4；不兼容 → MKV（旧 `_copy_container` 的逐字符等价）
    assert ec.resolve_container(
        "copy", "auto", video_codec="h264", audio_codec="aac", has_audio=True
    ) == ("mp4", ".mp4", [])
    assert ec.resolve_container(
        "copy", "auto", video_codec="h264", audio_codec="flac", has_audio=True
    ) == ("mkv", ".mkv", [])
    # auto + burn/soft：恒 MP4
    assert ec.resolve_container("burn", "auto") == ("mp4", ".mp4", [])


def test_explicit_mkv_wins_for_every_mode():
    assert ec.resolve_container("burn", "mkv")[0] == "mkv"
    assert ec.resolve_container("soft", "mkv")[0] == "mkv"
    assert ec.resolve_container("copy", "mkv") == ("mkv", ".mkv", [])


def test_explicit_mp4_downgrades_with_warning_when_incompatible():
    container, ext, warnings = ec.resolve_container(
        "copy", "mp4", video_codec="h264", audio_codec="flac", has_audio=True
    )
    assert (container, ext) == ("mkv", ".mkv")
    assert warnings and "装不进 MP4" in warnings[0]


def test_subtitle_codec_and_suffix_follow_container():
    assert ec.subtitle_codec("mkv") == "ass"
    assert ec.subtitle_codec("mp4") == "mov_text"
    assert ec.subtitle_suffix("mkv") == ".ass"
    assert ec.subtitle_suffix("mp4") == ".srt"


def test_audio_map_args():
    assert ec.audio_map_args("auto") == ["-map", "0:a:0?"]
    assert ec.audio_map_args("all") == ["-map", "0:a?"]
    assert ec.audio_map_args("none") == ["-map", "-0:a"]
    assert ec.audio_map_args("2") == ["-map", "0:a:2?"]
    # 未知值退回主音轨，绝不产出「没有音轨」的意外结果
    assert ec.audio_map_args("bogus") == ["-map", "0:a:0?"]


def test_audio_codec_args():
    assert ec.audio_codec_args("auto", copy_ok=True) == ["-c:a", "copy"]
    assert ec.audio_codec_args("auto", copy_ok=False, bitrate=192_000) == [
        "-c:a",
        "aac",
        "-b:a",
        "192000",
    ]
    assert ec.audio_codec_args("aac128", copy_ok=True) == ["-c:a", "aac", "-b:a", "128000"]
    assert ec.audio_codec_args("aac192", copy_ok=True) == ["-c:a", "aac", "-b:a", "192000"]
    assert ec.audio_codec_args("none", copy_ok=True) == ["-an"]


def test_collect_audio_streams_keeps_only_audio():
    streams = [
        {"codec_type": "video", "codec_name": "hevc"},
        {"codec_type": "audio", "codec_name": "aac", "channels": 2, "tags": {"language": "jpn", "title": "日本語"}},
        {"codec_type": "audio", "codec_name": "ac3", "channels": 6, "tags": {"language": "zho"}},
    ]
    collected = ec.collect_audio_streams(streams)
    assert [item["index"] for item in collected] == [0, 1]
    assert collected[0]["lang"] == "jpn"
    assert collected[0]["channels"] == 2
    assert collected[1]["codec"] == "ac3"
    assert ec.audio_label(collected[0]) == "#1 日本語 jpn AAC 2ch"


def test_write_subtitle_sidecar_picks_format_by_container(tmp_path: Path):
    srt = "1\n00:00:00,000 --> 00:00:01,000\n你好\n"
    ass = "[Script Info]\nScriptType: v4.00+\n"
    mp4_path = ec.write_subtitle_sidecar(tmp_path, "subtitles", container="mp4", srt_text=srt, ass_text=ass)
    assert mp4_path.suffix == ".srt"
    assert mp4_path.read_text(encoding="utf-8") == srt
    mkv_path = ec.write_subtitle_sidecar(tmp_path, "subtitles", container="mkv", srt_text=srt, ass_text=ass)
    assert mkv_path.suffix == ".ass"
    assert mkv_path.read_text(encoding="utf-8") == ass
    # 没有 ASS 文本时退回 SRT（不让 MKV 路径写出空字幕）
    fallback = ec.write_subtitle_sidecar(tmp_path, "empty", container="mkv", srt_text=srt)
    assert fallback.read_text(encoding="utf-8") == srt


def test_lang_code():
    assert ec.lang_code("zh-Hans", "target") == "zho"
    assert ec.lang_code("zh-Hant", "target") == "chi"
    assert ec.lang_code("en", "target") == "eng"
    assert ec.lang_code("ja", "target") == "jpn"
    assert ec.lang_code("zh-Hans", "source") == "jpn"
    assert ec.lang_code("xx", "target") == "und"


def test_resolve_container_checks_all_audio_codecs_in_copy_mode():
    assert ec.resolve_container(
        "copy", "auto", video_codec="h264", audio_codec="aac", has_audio=True,
        audio_codecs=["aac", "flac"],
    ) == ("mkv", ".mkv", [])
    assert ec.resolve_container(
        "copy", "auto", video_codec="h264", audio_codec="aac", has_audio=True,
        audio_codecs=["aac", "ac3"],
    ) == ("mp4", ".mp4", [])
    container, ext, warnings = ec.resolve_container(
        "copy", "mp4", video_codec="h264", audio_codec="aac", has_audio=True,
        audio_codecs=["aac", "flac"],
    )
    assert (container, ext) == ("mkv", ".mkv")
    assert warnings and "装不进 MP4" in warnings[0]

