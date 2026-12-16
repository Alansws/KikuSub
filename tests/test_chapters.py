"""章节 / 时刻点标记：纯逻辑、持久化与统一历史。

不依赖 ffmpeg：FFMETADATA 的 **实际可读性** 由 `tests/test_export_chapters.py`
用 `ffprobe -show_chapters` 验证；这里锁住归一化、衔接、转义与历史语义。
"""

from __future__ import annotations

import json
from pathlib import Path

from core import chapters
from core.chapters import ChapterMark


def mark(start: float, end: float | None = None, title: str = "", id: str = "") -> ChapterMark:
    return ChapterMark(id=id or f"m{start}", start=start, end=end, title=title)


def test_points_do_not_split_chapters_and_point_only_layout_falls_back():
    # 章节内部/之间的时刻点不切分章节、不充数：3 章 + 4 个内部时刻点 → 仍只有 3 段
    marks = [
        mark(0, 10, "场景1", id="c1"),
        mark(1.0, None, "点1", id="p1"),
        mark(5.0, None, "点2", id="p2"),
        mark(10, 20, "场景2", id="c2"),
        mark(12.0, None, "点3", id="p3"),
        mark(20, 30, "场景3", id="c3"),
        mark(25.0, None, "点4", id="p4"),
    ]
    laid = chapters.layout_chapters(marks, 30, pad_start=False)
    assert [(c.start, c.end, c.title) for c in laid] == [
        (0, 10, "场景1"),
        (10, 20, "场景2"),
        (20, 30, "场景3"),
    ]
    # 兼容回退：全表没有任何区间章节时，时刻点仍按旧规则衔接到下一标记 / 片尾
    only_points = [mark(23.5, None, "倒计时开始"), mark(25.166, None, "发射点")]
    laid_points = chapters.layout_chapters(only_points, 30, pad_start=False)
    assert [(c.start, c.end) for c in laid_points] == [(23.5, 25.166), (25.166, 30)]
    assert [c.title for c in laid_points] == ["倒计时开始", "发射点"]
    # 显式关闭回退：只有时刻点时导出为空
    assert chapters.layout_chapters(only_points, 30, include_points=False) == []


def test_find_chapter_and_interval_matching_ignore_points():
    import pytest

    marks = [
        mark(0, 10, "场景1", id="c1"),
        mark(5.0, None, "内部时刻点", id="p1"),
        mark(10, 20, "场景2", id="c2"),
    ]
    with pytest.raises(ValueError, match="找不到章节"):
        chapters.find_chapter(marks, "内部时刻点", 30)
    with pytest.raises(ValueError, match="找不到章节"):
        chapters.find_chapter(marks, "p1", 30)
    assert chapters.find_chapter(marks, "场景1", 30)["end"] == 10
    # 时刻点不在任何章节之外凭空生成区间；落在章节内时命中的是真章节
    hit = chapters.chapter_for_interval(marks, 5.0, 5.0, 30)
    assert hit and hit["id"] == "c1" and hit["end"] == 10
    # 只有时刻点 → 没有章节可匹配
    assert chapters.chapter_for_interval([mark(5.0, None, "点")], 5.0, 6.0, 30) is None


def test_marks_are_sorted_even_if_input_is_shuffled():
    laid = chapters.layout_chapters([mark(10, 12, "B"), mark(0, 4, "A")], 20, pad_start=False)
    assert [c.title for c in laid] == ["A", "B"]


def test_overlapping_intervals_are_clipped_to_the_next_start():
    laid = chapters.layout_chapters([mark(0, 15, "长区间"), mark(8, 12, "后一个")], 20, pad_start=False)
    assert [(c.start, c.end) for c in laid] == [(0, 8), (8, 12)]


def test_interval_is_clamped_to_duration():
    laid = chapters.layout_chapters([mark(0, 999, "超长")], 10, pad_start=False)
    assert [(c.start, c.end) for c in laid] == [(0, 10)]


def test_zero_length_interval_becomes_point_and_tail_marks_drop():
    marks = [mark(5, 5, "零长度"), mark(10, None, "片尾之后")]
    # 零长度区间退化成时刻点（结束于片尾）；起点已在片尾的标记丢弃
    laid = chapters.layout_chapters(marks, 10, pad_start=False)
    assert [(c.start, c.end, c.title) for c in laid] == [(5, 10, "零长度")]


def test_first_mark_after_zero_gets_an_opening_chapter():
    """MP4 会把首章拉回 0：先补一段「开场」，真实起点才保得住。"""
    laid = chapters.layout_chapters([mark(12, None, "倒计时开始")], 60)
    assert [(c.start, c.end, c.title) for c in laid] == [
        (0, 12, "开场"),
        (12, 60, "倒计时开始"),
    ]
    # 忠实布局（不补开场）仍然可用
    assert chapters.layout_chapters([mark(12, 20, "x")], 60, pad_start=False)[0].start == 12
    # 首个标记本来就在 0：不重复补
    assert [c.title for c in chapters.layout_chapters([mark(0, 5, "开场")], 60)] == ["开场"]


def test_duplicate_ids_are_made_unique():
    marks = [mark(0, 1, "A", id="same"), mark(2, 3, "B", id="same")]
    normalized = chapters.normalize_marks(marks, 10)
    assert [m.id for m in normalized] == ["same", "same-2"]


def test_timebase_is_milliseconds_and_sorted():
    text = chapters.ffmetadata_text([mark(0, 5.679, "章节")], 10)
    assert text.startswith(";FFMETADATA1")
    assert "TIMEBASE=1/1000" in text
    assert "START=0" in text
    assert "END=5679" in text


def test_escaping_covers_semicolon_hash_backslash_equal_and_newline():
    escaped = chapters.escape_ffmetadata("a;b#c\\d=e")
    assert escaped == "a\\;b\\#c\\\\d\\=e"
    # 换行 = 反斜杠 + 真实换行（ffmetadata 的行继续）
    assert chapters.escape_ffmetadata("第一行\n第二行") == "第一行\\\n第二行"


def test_persistence_round_trip(tmp_path: Path):
    media = tmp_path / "movie.mkv"
    media.write_bytes(b"x")
    chapters.save_marks(tmp_path, media, [mark(0, 5, "开头"), mark(20, None, "转折")])
    loaded = chapters.load_marks(tmp_path, media)
    assert [(m.start, m.end, m.title) for m in loaded] == [(0, 5, "开头"), (20, None, "转折")]
    # 写在 chapters/ 子目录，且按媒体身份分段（同名不同文件不会串）
    path = chapters.store_path(tmp_path, media)
    assert path.parent.name == "chapters"
    assert path.name.endswith(".chapters.json")
    other = tmp_path / "other.mkv"
    other.write_bytes(b"y")
    assert chapters.store_path(tmp_path, other) != path
    assert chapters.load_marks(tmp_path, other) == []


def test_load_marks_tolerates_broken_files(tmp_path: Path):
    media = tmp_path / "movie.mkv"
    media.write_bytes(b"x")
    path = chapters.store_path(tmp_path, media)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("{not json", encoding="utf-8")
    assert chapters.load_marks(tmp_path, media) == []


def _session(tmp_path: Path):
    from server.sessions import Session

    media = tmp_path / "movie.mkv"
    media.write_bytes(b"x")
    session = Session(id="sid")
    session.media_path = str(media)
    session.sync_chapters(media_path=str(media), output_dir=tmp_path, duration=30)
    return session, media


def test_chapter_edit_is_one_history_step_and_undo_restores(tmp_path: Path):
    session, media = _session(tmp_path)
    session.set_chapters([{"id": "a", "start": 0, "end": 5, "title": "开场"}], label="新建章节", duration=30)
    session.set_chapters(
        [{"id": "a", "start": 0, "end": 5, "title": "改名后"}], label="重命名章节", duration=30
    )
    assert [m.title for m in session.chapters] == ["改名后"]
    assert session.undo_label() == "重命名章节"

    session.undo()
    assert [m.title for m in session.chapters] == ["开场"]
    # 磁盘也要跟着回到上一版：重启后不能看到撤销前的内容
    assert [m.title for m in chapters.load_marks(tmp_path, media)] == ["开场"]

    session.redo()
    assert [m.title for m in session.chapters] == ["改名后"]


def test_chapters_reload_from_disk_after_binding(tmp_path: Path):
    session, media = _session(tmp_path)
    session.set_chapters([{"id": "a", "start": 3, "end": 8, "title": "保存的章节"}], label="新建", duration=30)
    # 模拟重启：新会话从边车恢复
    from server.sessions import Session

    fresh = Session(id="sid2")
    fresh.media_path = str(media)
    restored = fresh.sync_chapters(media_path=str(media), output_dir=tmp_path, duration=30)
    assert [m.title for m in restored] == ["保存的章节"]


def test_reset_for_media_clears_chapters():
    from server.sessions import Session

    session = Session(id="sid")
    session.chapters = [mark(0, 3, "旧片")]
    session.reset_for_media()
    assert session.chapters == []


def test_save_writes_versioned_json(tmp_path: Path):
    session, media = _session(tmp_path)
    session.set_chapters([{"id": "a", "start": 0, "end": 2, "title": "x"}], label="新建", duration=10)
    raw = json.loads(chapters.store_path(tmp_path, media).read_text(encoding="utf-8"))
    assert raw["version"] == chapters.CHAPTERS_VERSION
    assert raw["marks"][0]["title"] == "x"


def test_chinese_number_and_template_matching():
    assert chapters.chinese_number(1) == "一"
    assert chapters.chinese_number(10) == "十"
    assert chapters.chinese_number(11) == "十一"
    assert chapters.chinese_number(20) == "二十"
    assert chapters.chinese_number(105) == "一百零五"
    assert chapters.chinese_number(110) == "一百一十"
    assert chapters.chinese_number(1000) == "1000"

    assert chapters.format_chapter_name("章节{num}", 4) == "章节四"
    assert chapters.format_chapter_name("Scene {n}", 3) == "Scene 3"
    assert chapters.format_chapter_name("{num}·{n}", 2) == "二·2"

    assert chapters.matches_chapter_template("章节四", "章节{num}") is True
    assert chapters.matches_chapter_template("章节十二", "章节{num}") is True
    assert chapters.matches_chapter_template("章节零", "章节{num}") is False
    assert chapters.matches_chapter_template("开场访谈", "章节{num}") is False
    assert chapters.matches_chapter_template("章节一 访谈", "章节{num}") is False
    assert chapters.matches_chapter_template("Scene 3", "Scene {n}") is True
    assert chapters.matches_chapter_template("章节一", "Scene {n}") is False
    assert chapters.matches_chapter_template("二·2", "{num}·{n}") is True
    assert chapters.matches_chapter_template("二·3", "{num}·{n}") is False

    assert chapters.is_auto_chapter_title("", "章节{num}") is True
    assert chapters.is_auto_chapter_title("时刻点 14:06", "章节{num}") is True
    assert chapters.is_auto_chapter_title("场景 00:10–14:06", "章节{num}") is True
    assert chapters.is_auto_chapter_title("章节四", "章节{num}") is True
    assert chapters.is_auto_chapter_title("开场访谈", "章节{num}") is False


def test_out_of_order_detection_and_renumber_by_time():
    marks = [
        mark(23.67, 854.69, "章节四", id="m-head"),
        mark(4854.0, 6652.0, "章节一", id="m-1"),
        mark(6652.0, 8325.0, "章节二", id="m-2"),
        mark(8325.0, 9600.0, "章节三", id="m-3"),
        mark(100.0, None, "重要时刻点", id="p-1"),
    ]
    assert chapters.has_out_of_order_auto_numbers(marks, "章节{num}") is True

    renumbered = chapters.renumber_marks_by_time(marks, "章节{num}", only_auto=True)
    assert [(m.id, m.title) for m in renumbered] == [
        ("m-head", "章节一"),
        ("p-1", "重要时刻点"),
        ("m-1", "章节二"),
        ("m-2", "章节三"),
        ("m-3", "章节四"),
    ]
    assert chapters.has_out_of_order_auto_numbers(renumbered, "章节{num}") is False


def test_renumber_preserves_custom_titles_unless_only_auto_false():
    marks = [
        mark(0, 60, "开场访谈", id="c1"),
        mark(60, 120, "章节三", id="a1"),
        mark(120, 180, "高潮段", id="c2"),
        mark(180, 240, "章节一", id="a2"),
    ]
    assert chapters.has_out_of_order_auto_numbers(marks, "章节{num}") is True

    keep_custom = chapters.renumber_marks_by_time(marks, "章节{num}", only_auto=True)
    assert [m.title for m in keep_custom] == ["开场访谈", "章节一", "高潮段", "章节二"]

    all_renum = chapters.renumber_marks_by_time(marks, "章节{num}", only_auto=False)
    assert [m.title for m in all_renum] == ["章节一", "章节二", "章节三", "章节四"]


def test_split_mark_auto_and_custom_titles():
    import pytest

    marks = [
        mark(0, 100, "章节一", id="c1"),
        mark(100, 200, "章节二", id="c2"),
    ]
    split_auto = chapters.split_mark(marks, "c1", 40.0, duration=300, template="章节{num}", auto_renumber=True)
    assert len(split_auto) == 3
    assert [(m.start, m.end, m.title) for m in split_auto] == [
        (0.0, 40.0, "章节一"),
        (40.0, 100.0, "章节二"),
        (100.0, 200.0, "章节三"),
    ]
    assert split_auto[0].id == "c1"
    assert split_auto[2].id == "c2"

    custom_marks = [mark(0, 100, "开场访谈", id="k1")]
    split_custom = chapters.split_mark(custom_marks, "k1", 50.0, duration=100, template="章节{num}", auto_renumber=True)
    assert [(m.start, m.end, m.title) for m in split_custom] == [
        (0.0, 50.0, "开场访谈"),
        (50.0, 100.0, "开场访谈（续）"),
    ]

    with pytest.raises(ValueError, match="太近"):
        chapters.split_mark(marks, "c1", 0.1, duration=300)
    with pytest.raises(ValueError, match="时刻点"):
        chapters.split_mark([mark(10, None, "时刻点", id="p1")], "p1", 15.0, duration=100)


def test_find_uncovered_gaps():
    marks = [
        mark(100, 200, "章节一", id="c1"),
        mark(210, 300, "章节二", id="c2"),  # 10s 小空隙低于 30s 阈值
        mark(150, None, "内部时刻点", id="p1"),
    ]
    gaps = chapters.find_uncovered_gaps(marks, duration=400.0, min_gap_s=30.0)
    assert [(g["start"], g["end"], g["duration"]) for g in gaps] == [
        (0.0, 100.0, 100.0),
        (300.0, 400.0, 100.0),
    ]
    assert gaps[0]["range_tc"] == "00:00–01:40"


def test_layout_chapters_include_points_with_prefix() -> None:
    marks = [
        ChapterMark(id="r1", start=0.0, end=20.0, title="开场"),
        ChapterMark(id="p1", start=8.0, end=None, title="高能时刻"),
        ChapterMark(id="r2", start=20.0, end=40.0, title="中段"),
        ChapterMark(id="p2", start=30.0, end=None, title="◆ 已有前缀"),
    ]
    laid_out = chapters.layout_chapters(
        marks, duration=40.0, include_points=True, point_prefix="◆ "
    )
    assert [(c.start, c.end, c.title) for c in laid_out] == [
        (0.0, 8.0, "开场"),
        (8.0, 20.0, "◆ 高能时刻"),
        (20.0, 30.0, "中段"),
        (30.0, 40.0, "◆ 已有前缀"),
    ]


def test_layout_chapters_range_wins_same_ms_as_point() -> None:
    marks = [
        ChapterMark(id="p0", start=10.0001, end=None, title="重合点"),
        ChapterMark(id="r1", start=10.0004, end=25.0, title="主章节"),
    ]
    laid_out = chapters.layout_chapters(
        marks, duration=25.0, pad_start=False, include_points=True, point_prefix="◆ "
    )
    assert [(c.start, c.end, c.title) for c in laid_out] == [
        (10.0, 25.0, "主章节"),
    ]


def test_ffmetadata_text_passes_include_points() -> None:
    marks = [
        ChapterMark(id="r1", start=0.0, end=10.0, title="章节一"),
        ChapterMark(id="p1", start=5.0, end=None, title="跳转点"),
    ]
    text = chapters.ffmetadata_text(
        marks, duration=10.0, include_points=True, point_prefix="◆ "
    )
    assert "title=章节一" in text
    assert "title=◆ 跳转点" in text
