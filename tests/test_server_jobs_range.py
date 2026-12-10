"""replace_range 的边界语义：只替换真正被区间覆盖的旧字幕，不能误删邻句。"""

from __future__ import annotations

from core.subtitles import SubtitleCue
from server.jobs import merge_replace_range


def test_edge_clipped_neighbor_is_kept():
    review = [
        SubtitleCue(10.916, 12.508, "あなたも好きに?"),
        SubtitleCue(20.836, 22.716, "チラチラ見なくていいんだよ"),
        SubtitleCue(25.348, 27.068, "好きなだけ見て"),
    ]
    fresh = [SubtitleCue(19.364, 21.020, "今日は…ちら")]
    merged = merge_replace_range(review, fresh, 18.56, 21.02)
    texts = [cue.text for cue in merged]
    # 邻句只在尾部被切到 0.184s，必须保留；补录句照常插入。
    assert "チラチラ見なくていいんだよ" in texts
    assert "今日は…ちら" in texts
    assert len(merged) == 4


def test_fully_covered_cue_is_replaced():
    review = [SubtitleCue(19.0, 20.0, "旧句")]
    fresh = [SubtitleCue(19.2, 19.8, "新句")]
    merged = merge_replace_range(review, fresh, 18.5, 21.0)
    assert [cue.text for cue in merged] == ["新句"]


def test_cue_before_range_is_kept():
    review = [SubtitleCue(10.0, 11.0, "前句")]
    fresh = [SubtitleCue(19.364, 20.0, "新句")]
    merged = merge_replace_range(review, fresh, 18.5, 21.0)
    assert [cue.text for cue in merged] == ["前句", "新句"]


def test_empty_placeholder_outside_range_is_kept():
    """用户手插的「空字幕」占位条不能被不相干的 replace-range 删掉。

    2026-12-11 顺查：`_unique_sorted_cues()` 会过滤空文本条目，而
    `merge_replace_range()` 要拿它收尾——插入一条空字幕（还没打字）之后，
    任何一次区间写回（急救采纳 / 转写选区 / 追加转写）都会把它静默删掉。
    占位条是用户正在等的东西，不是脏数据。
    """
    review = [
        SubtitleCue(0.0, 1.2, "はじめまして"),
        SubtitleCue(2.4, 3.8, "今日はいい天気だね"),
        SubtitleCue(5.7, 6.5, ""),  # 手插的空条，还在等打字
        SubtitleCue(6.8, 8.0, "駅まで歩くよ"),
    ]
    merged = merge_replace_range(review, [SubtitleCue(2.4, 3.8, "今日はいい天気だね。")], 1.9, 5.5)
    assert len(merged) == 4
    placeholder = [cue for cue in merged if not cue.text]
    assert len(placeholder) == 1
    # 时间也没被挪：用户回去还能接着打字
    assert (round(placeholder[0].start, 3), round(placeholder[0].end, 3)) == (5.7, 6.5)


def test_empty_placeholder_inside_range_follows_the_replace():
    """区间内的空占位条跟着区间一起换掉——「这段重来」本来就该覆盖它。"""
    review = [SubtitleCue(1.0, 2.0, ""), SubtitleCue(5.0, 6.0, "後ろ")]
    merged = merge_replace_range(review, [SubtitleCue(1.0, 2.0, "やり直し")], 0.5, 2.5)
    assert [cue.text for cue in merged] == ["やり直し", "後ろ"]


def test_fresh_empty_cue_is_still_dropped():
    """模型侧的空结果仍然丢弃：那是「这条轨没听出字」，不是用户的占位条。"""
    review = [SubtitleCue(1.0, 2.0, "旧"), SubtitleCue(4.0, 5.0, "後ろ")]
    merged = merge_replace_range(
        review,
        [SubtitleCue(1.0, 2.0, "新"), SubtitleCue(3.0, 3.5, "")],
        0.9,
        2.1,
    )
    assert [cue.text for cue in merged] == ["新", "後ろ"]


def test_empty_placeholder_survives_writeback_with_translations(tmp_path):
    """插入空占位条 → 一次区间写回：占位条与整条译文轨都要原样在位、不错位。"""
    from types import SimpleNamespace

    from server.jobs import JobManager, JobRecord
    from server.sessions import Session, TranslationTrack

    manager = JobManager(tmp_path)
    session = Session(id="s")
    media = tmp_path / "demo.mkv"

    def job(job_id: str) -> JobRecord:
        record = JobRecord(id=job_id, kind="transcribe")
        record.result = {"out_filename": "demo.srt", "out_path": ""}
        return record

    manager._apply_cues(
        session,
        SimpleNamespace(start_s=None, end_s=None, media_path=media),
        [
            SubtitleCue(0.0, 1.2, "はじめまして"),
            SubtitleCue(2.4, 3.8, "今日はいい天気だね"),
            SubtitleCue(6.8, 8.0, "駅まで歩くよ"),
        ],
        "replace",
        job("full"),
    )
    session.set_translation(
        TranslationTrack(
            lang="zh-Hans",
            texts=["初次见面。", "今天天气真好。", "走到车站去。"],
            base=["はじめまして", "今日はいい天気だね", "駅まで歩くよ"],
        ),
        record=False,
    )
    # 用户点「添加空字幕」：落在第 2、3 条之间，还没打字
    assert session.insert_cue(2, 5.7, 6.5, "", label="在 00:05.700 添加空字幕")

    manager._apply_cues(
        session,
        SimpleNamespace(start_s=1.9, end_s=5.5, media_path=media),
        [SubtitleCue(2.4, 3.8, "今日はいい天気だね。")],
        "replace_range",
        job("range"),
    )

    texts = [cue.text for cue in session.review_cues]
    assert texts == ["はじめまして", "今日はいい天気だね。", "", "駅まで歩くよ"]
    track = session.translations["zh-Hans"]
    # 条数与字幕一致（占位条算一条，译文轨也留了一个空位），区间外的译文逐字不动
    assert len(track.texts) == 4
    assert track.texts[0] == "初次见面。"
    assert track.texts[2] == ""  # 占位条：待译
    assert track.texts[3] == "走到车站去。"


def test_first_cue_in_range_skips_padding_gap():
    """选区转写完成后前端要跳到「第一条新句」，不能落在 padding 的空白里。"""
    from core.subtitles import SubtitleCue
    from server.jobs import first_cue_in_range

    merged = [
        SubtitleCue(0.0, 2.0, "前一句"),
        SubtitleCue(5.1, 7.8, "这次转出的第一句"),
        SubtitleCue(8.2, 10.0, "第二句"),
        SubtitleCue(12.0, 13.0, "后一句"),
    ]
    # 选区 5.0–8.0 带 0.1 的 padding：合并后 5.1 才是新句
    assert first_cue_in_range(merged, 5.0, 8.0) == 1
    # 区间内没有字幕时返回 None，前端退回播放头定位
    assert first_cue_in_range(merged, 10.1, 11.9) is None


def test_first_cue_prefers_fresh_result_over_overlapping_neighbour():
    """区间起点可能压着上一句的尾巴：应选这次新转出的句子，而不是邻句。"""
    from core.subtitles import SubtitleCue
    from server.jobs import first_cue_in_range, merge_replace_range, target_cue_index

    review = [
        SubtitleCue(0.0, 2.0, "前一句"),
        SubtitleCue(4.9, 5.08, "上一句的尾巴"),
        SubtitleCue(12.0, 13.0, "后一句"),
    ]
    fresh = [SubtitleCue(5.1, 7.8, "这次转出的第一句")]
    merged = merge_replace_range(review, fresh, 5.0, 8.0)
    # 合并后的第一条重叠者是旧邻句
    assert first_cue_in_range(merged, 5.0, 8.0) == 1
    # 但前端应该选中的是 fresh 里的第一句，它的下标是 2
    assert target_cue_index(merged, fresh, 5.0, 8.0) == 2


def test_full_transcription_marks_review_source(tmp_path):
    """整片转写完成后，核对台来源必须是这次任务；局部修正不能顶掉它。"""
    from types import SimpleNamespace

    from server.jobs import JobManager, JobRecord
    from server.sessions import Session

    manager = JobManager(tmp_path)
    session = Session(id="s")
    request = SimpleNamespace(start_s=None, end_s=None, media_path=tmp_path / "demo.mkv")
    job = JobRecord(id="job-full", kind="transcribe")
    job.result = {"out_filename": "demo.srt", "out_path": str(tmp_path / "demo.srt")}

    manager._apply_cues(session, request, [SubtitleCue(0.0, 1.0, "一句")], "replace", job)
    assert session.review_source["kind"] == "transcription"
    assert session.review_source["job_id"] == "job-full"
    assert session.review_source["name"] == "demo.srt"

    # 选区修正保留整片那次任务的来源：报告仍然对得上。
    range_request = SimpleNamespace(start_s=0.0, end_s=2.0, media_path=request.media_path)
    range_job = JobRecord(id="job-range", kind="transcribe")
    range_job.result = {"out_filename": "demo_00m00s-00m02s.srt", "out_path": ""}
    manager._apply_cues(
        session, range_request, [SubtitleCue(0.0, 1.0, "改过")], "replace_range", range_job
    )
    assert session.review_source["job_id"] == "job-full"

    # 第一次 ⌘Z 回到整片转写状态；再退一步回到转写前，来源一起回退。
    session.undo()
    assert session.review_source["job_id"] == "job-full"
    session.undo()
    assert session.review_source == {}


def test_range_transcription_keeps_translation_track(tmp_path):
    """选区转写插入一条新句：译文轨必须按位置搬移，新句留空待译。

    2026-11-25 用户实测：219 条译文的片子里框选补一句，整条轨被
    `_drop_misaligned_translations()` 删掉（只能靠 ⌘Z 救回来）。
    """
    from types import SimpleNamespace

    from server.jobs import JobManager, JobRecord
    from server.sessions import Session, TranslationTrack

    manager = JobManager(tmp_path)
    session = Session(id="s")
    media = tmp_path / "demo.mkv"

    def job(job_id: str) -> JobRecord:
        record = JobRecord(id=job_id, kind="transcribe")
        record.result = {"out_filename": "demo.srt", "out_path": ""}
        return record

    full = SimpleNamespace(start_s=None, end_s=None, media_path=media)
    manager._apply_cues(
        session,
        full,
        [SubtitleCue(0.0, 1.0, "おはよう"), SubtitleCue(2.0, 3.0, "またね")],
        "replace",
        job("full"),
    )
    session.set_translation(
        TranslationTrack(lang="zh-Hans", texts=["早上好", "再见"], base=["おはよう", "またね"]),
        record=False,
    )

    rng = SimpleNamespace(start_s=1.0, end_s=2.0, media_path=media)
    result = manager._apply_cues(
        session, rng, [SubtitleCue(1.1, 1.9, "射精管理")], "replace_range", job("range")
    )
    assert result["applied"] == "replace_range"
    assert [cue.text for cue in session.review_cues] == ["おはよう", "射精管理", "またね"]
    track = session.translations["zh-Hans"]
    # 前后两条译文原样保留，新句留空（待译），没有整体错位
    assert track.texts == ["早上好", "", "再见"]
    assert session.stale_translation("zh-Hans") == []
    assert track.base[0] == "おはよう" and track.base[2] == "またね"

    # 整片重转（时间轴整体换了）仍然整轨丢弃：搬过去只会张冠李戴
    manager._apply_cues(
        session,
        full,
        [SubtitleCue(0.0, 1.0, "ぜんぶ新しい"), SubtitleCue(1.0, 2.0, "別の句")],
        "replace",
        job("full-2"),
    )
    assert "zh-Hans" not in session.translations
