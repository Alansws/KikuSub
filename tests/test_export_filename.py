"""成片文件名：模板、净化与预览（E5，纯函数）。

守住「预览说叫什么，磁盘上就是什么」：`compose_filename` 是预览与落盘的**同一实现**。
"""

from __future__ import annotations

from core import export_filename as ef


PARTS = {
    "res": "1080p",
    "rate": "cq38",
    "codec": ".hevc",
    "aspect": "",
}


def test_default_template_matches_historical_name():
    name = ef.compose_filename(
        **PARTS,
        stem="DJI_0010",
        track=".zh-Hans",
        chapter="",
        ext=".mp4",
    )
    assert name == "DJI_0010.zh-Hans.1080p.cq38.hevc.mp4"


def test_chapter_and_aspect_tags():
    name = ef.compose_filename(
        **{**PARTS, "aspect": ".9x16"},
        stem="ep",
        track=".bilingual",
        chapter=".01-开场",
        ext=".mkv",
    )
    assert name == "ep.bilingual.01-开场.1080p.cq38.hevc.9x16.mkv"


def test_output_name_wins_and_gets_extension():
    assert (
        ef.compose_filename(**PARTS, stem="ep", ext=".mp4", output_name="我的成片")
        == "我的成片.mp4"
    )
    assert (
        ef.compose_filename(**PARTS, stem="ep", ext=".mkv", output_name="我的成片.MKV")
        == "我的成片.mkv"
    )


def test_illegal_characters_are_stripped():
    assert ef.sanitize('a/b:c*d?"e"<f>|g') == "abcdefg"
    assert ef.sanitize("  ..name..  ") == "name"
    assert ef.sanitize("///") == ""
    # 整名里的路径分隔符要净化；净化完只剩空主体时退回默认模板（不借文件名跳目录）
    escaped = ef.compose_filename(**PARTS, stem="x", ext=".mp4", output_name="../../etc/passwd")
    assert "/" not in escaped and escaped == "x.1080p.cq38.hevc.mp4"


def test_template_placeholders_and_unknown_tokens():
    name = ef.compose_filename(
        **PARTS,
        stem="ep01",
        ext=".mp4",
        template="{stem}-{res}-{codec}{ext}",
    )
    assert name == "ep01-1080p-.hevc.mp4"
    # 未知占位符原样保留：用户能立刻看出自己写错了哪个词
    unknown = ef.compose_filename(**PARTS, stem="ep", ext=".mp4", template="{stem}.{nope}{ext}")
    assert unknown == "ep.{nope}.mp4"


def test_missing_extension_is_appended_once():
    assert ef.compose_filename(**PARTS, stem="ep", ext=".mp4", template="{stem}") == "ep.mp4"
    assert ef.compose_filename(**PARTS, stem="ep", ext=".mp4", template="{stem}.mp4") == "ep.mp4"


def test_export_parts_uses_actual_short_side():
    resolutions = {"source": 0, "2160p": 2160, "1080p": 1080, "720p": 720}
    # 源片只有 640×360：选 1080p 不放大，文件名按实际短边落字
    parts = ef.export_parts(
        mode="soft",
        resolution="1080p",
        width=640,
        height=360,
        aspect="source",
        codec="h264",
        rate_tag="cq38",
        preset="standard",
        resolutions=resolutions,
    )
    assert parts["res"] == "360p"
    # 仅封装不改画面：画幅与编码标签都不写
    copy_parts = ef.export_parts(
        mode="copy",
        resolution="source",
        width=1920,
        height=1080,
        aspect="9:16",
        codec="hevc",
        rate_tag="",
        preset="standard",
        resolutions=resolutions,
    )
    assert copy_parts == {"res": "source", "rate": "standard", "aspect": "", "codec": ""}


def test_track_suffix_and_preview_label():
    assert ef.track_suffix("source", "zh-Hans") == ""
    assert ef.track_suffix("target", "zh-Hans") == ".zh-Hans"
    assert ef.track_suffix("both", "") == ".bilingual"
    assert ef.preview_label("a.mp4") == "a.mp4"
    assert ef.preview_label("a.mp4", 3) == "a.mp4 等 3 个文件"
