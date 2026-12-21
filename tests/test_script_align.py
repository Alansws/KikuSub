"""已有台本强制对齐内核（`core/script_align.py`）单测：纯函数锚定 + 替身对齐器端到端。"""

from __future__ import annotations

import json
import subprocess
import sys

import numpy as np
import pytest

from core.script_align import (
    AsrSegment,
    ScriptAlignConfig,
    anchor_script_to_segments,
    build_script_qa_items,
    merge_script_qa_payload,
    normalize_align_text,
    run_script_alignment,
)
from core.subtitles import SubtitleCue
from core.text_cues_zh import TimedChar


def _lines(*texts):
    return [{"line_no": i + 1, "text": t} for i, t in enumerate(texts)]


def _segs(*items):
    return [AsrSegment(start=s, end=e, text=t) for s, e, t in items]


# --------------------------------------------------------------------------- 纯函数锚定


def test_anchor_handles_long_silence_with_monotonic_windows():
    lines = _lines("こんにちは", "さようなら")
    segs = _segs((0.0, 1.5, "こんにちは"), (60.0, 61.5, "さようなら"))
    result = anchor_script_to_segments(lines, segs, total_duration=120.0, buffer_s=0.5)
    assert [a.line_no for a in result.aligned] == [1, 2]
    assert result.unmatched_lines == []
    first, second = result.aligned
    assert first.start == 0.0  # 0 - 0.5 夹紧到 0
    assert first.end == 2.0
    assert second.start == 59.5
    assert second.end == 62.0
    assert first.end <= second.start
    assert result.extra_audio_spans == []


def test_anchor_detects_actor_skipped_line_as_unmatched():
    lines = _lines("おはようございます", "これは読みません", "またあした")
    segs = _segs(
        (0.0, 2.0, "おはようございます"),
        (2.2, 4.0, "またあした"),
    )
    result = anchor_script_to_segments(lines, segs)
    assert [a.line_no for a in result.aligned] == [1, 3]
    assert [u["line_no"] for u in result.unmatched_lines] == [2]
    assert result.unmatched_lines[0]["text"] == "これは読みません"
    # 窗口单调递增；相邻行各带 ±0.5s 缓冲，因此窗口允许在缓冲区内交叠
    assert result.aligned[0].start < result.aligned[1].start
    assert result.aligned[0].end == 2.5
    assert result.aligned[1].start == 1.7


def test_anchor_flags_actor_adlib_extra_speech():
    lines = _lines("こんにちは", "げんきですか")
    segs = _segs(
        (0.0, 1.5, "こんにちは"),
        (1.6, 3.2, "げんきですか"),
        (10.0, 12.5, "えーとこれは台本にない即興の台詞です"),
    )
    result = anchor_script_to_segments(lines, segs, extra_min_s=1.5)
    assert [a.line_no for a in result.aligned] == [1, 2]
    assert result.unmatched_lines == []
    assert len(result.extra_audio_spans) == 1
    extra = result.extra_audio_spans[0]
    assert extra["start"] == 10.0
    assert extra["end"] == 12.5
    assert extra["dur"] == 2.5
    assert "即興" in extra["text"]


def test_anchor_short_unused_segment_below_threshold_is_not_extra():
    lines = _lines("こんにちは")
    segs = _segs((0.0, 1.5, "こんにちは"), (5.0, 5.8, "あ"))
    result = anchor_script_to_segments(lines, segs, extra_min_s=1.5)
    assert result.extra_audio_spans == []


def test_anchor_low_similarity_line_is_unmatched():
    lines = _lines("まったく関係のない文章です")
    segs = _segs((0.0, 2.0, "あいうえおかきくけこ"))
    result = anchor_script_to_segments(lines, segs, min_similarity=0.25)
    assert result.aligned == []
    assert [u["line_no"] for u in result.unmatched_lines] == [1]


def test_anchor_normalizes_katakana_and_punctuation():
    assert normalize_align_text("コンニチハ、世界！") == normalize_align_text("こんにちは世界")
    lines = _lines("「コンニチハ！」")
    segs = _segs((0.0, 1.0, "こんにちは"))
    result = anchor_script_to_segments(lines, segs)
    assert [a.line_no for a in result.aligned] == [1]
    assert result.aligned[0].similarity == 1.0


def test_anchor_clamps_windows_to_total_duration():
    lines = _lines("こんにちは")
    segs = _segs((0.0, 1.0, "こんにちは"))
    result = anchor_script_to_segments(lines, segs, total_duration=1.2, buffer_s=0.5)
    assert result.aligned[0].end == 1.2


def test_anchor_empty_inputs_are_safe():
    result = anchor_script_to_segments([], _segs((0.0, 2.0, "あいう")))
    assert result.aligned == []
    assert len(result.extra_audio_spans) == 1
    result2 = anchor_script_to_segments(_lines("あ"), [])
    assert result2.aligned == []
    assert result2.unmatched_lines == [{"line_no": 1, "text": "あ"}]


# --------------------------------------------------------------------------- 替身对齐器端到端


class _FakeAligner:
    """按时间窗把文本逐字均分的替身对齐器（不加载任何权重）。"""

    def __init__(self):
        self.calls = []

    def align_segment(self, audio, text, seg_start, seg_end, *, language=None):
        self.calls.append(
            {
                "samples": int(len(audio)),
                "text": text,
                "start": seg_start,
                "end": seg_end,
                "language": language,
            }
        )
        chars = list(text)
        if not chars:
            return []
        span = max(0.05, float(seg_end) - float(seg_start))
        step = span / len(chars)
        return [
            TimedChar(ch, seg_start + step * i, seg_start + step * (i + 1))
            for i, ch in enumerate(chars)
        ]


@pytest.fixture()
def fake_audio(monkeypatch):
    def _fake_load(media_path, cancel_event=None):
        return np.zeros(16000 * 90, dtype=np.float32), 16000

    monkeypatch.setattr("core.script_align._load_audio", _fake_load)


def test_run_script_alignment_with_fake_aligner(monkeypatch, fake_audio):
    fake = _FakeAligner()
    monkeypatch.setattr("core.script_align._aligner", lambda: fake)
    cfg = ScriptAlignConfig(
        preset="standard",
        anchor_segments=[
            {"start": 0.0, "end": 2.0, "text": "こんにちは"},
            {"start": 2.5, "end": 4.5, "text": "さようなら"},
            {"start": 30.0, "end": 32.5, "text": "台本にない即興の台詞です"},
        ],
    )
    lines = _lines("こんにちは", "さようなら")
    progress = []
    result = run_script_alignment(
        "/tmp/fake.wav",
        lines,
        cfg,
        on_progress=lambda r, m: progress.append((r, m)),
    )
    assert result.matched_lines == 2
    assert result.windows == 1
    assert len(fake.calls) == 1
    assert fake.calls[0]["text"] == "こんにちは\nさようなら"
    assert fake.calls[0]["language"] == "Japanese"
    assert result.unmatched_lines == []
    assert len(result.extra_audio_spans) == 1
    assert result.extra_audio_spans[0]["start"] == 30.0
    assert result.extra_audio_spans[0]["end"] == 32.5
    assert result.cues, "应切出字幕"
    joined = "".join(c.text for c in result.cues)
    assert "こんにちは" in joined and "さようなら" in joined
    for cue in result.cues:
        assert cue.end > cue.start
        assert 0.0 <= cue.start and cue.end <= 90.0
    assert progress and progress[-1][0] >= 0.99
    # to_dict 结构
    data = result.to_dict()
    assert data["cue_count"] == len(result.cues)
    assert data["preset"] == "standard"


def test_run_script_alignment_chunks_by_max_25s(monkeypatch, fake_audio):
    fake = _FakeAligner()
    monkeypatch.setattr("core.script_align._aligner", lambda: fake)
    cfg = ScriptAlignConfig(
        anchor_segments=[
            {"start": 0.0, "end": 5.0, "text": "いち"},
            {"start": 30.0, "end": 35.0, "text": "に"},
            {"start": 60.0, "end": 65.0, "text": "さん"},
        ],
        max_chunk_s=25.0,
    )
    result = run_script_alignment("/tmp/fake.wav", _lines("いち", "に", "さん"), cfg)
    assert result.windows == 3
    assert len(fake.calls) == 3
    assert all(call["end"] - call["start"] <= 6.0 for call in fake.calls)


def test_run_script_alignment_dlsite_preset_enforces_1_to_12s(monkeypatch, fake_audio):
    fake = _FakeAligner()
    monkeypatch.setattr("core.script_align._aligner", lambda: fake)
    long_line = "あいうえおかきくけこ" * 12  # 120 字，窗口 24s → 必然超过 12s
    cfg = ScriptAlignConfig(
        preset="dlsite",
        anchor_segments=[{"start": 0.0, "end": 24.0, "text": long_line}],
    )
    result = run_script_alignment("/tmp/fake.wav", _lines(long_line), cfg)
    assert len(result.cues) >= 2
    for cue in result.cues:
        dur = cue.end - cue.start
        assert dur <= 12.0 + 1e-6, f"单条超过 12s：{dur}"
        assert dur >= 1.0 - 1e-6, f"单条短于 1s：{dur}"
    assert "".join(c.text for c in result.cues) == long_line


def test_run_script_alignment_falls_back_when_aligner_returns_empty(monkeypatch, fake_audio):
    class _EmptyAligner:
        def align_segment(self, *args, **kwargs):
            return []

    monkeypatch.setattr("core.script_align._aligner", lambda: _EmptyAligner())
    cfg = ScriptAlignConfig(
        anchor_segments=[{"start": 0.0, "end": 2.0, "text": "こんにちは"}]
    )
    result = run_script_alignment("/tmp/fake.wav", _lines("こんにちは"), cfg)
    assert result.cues
    assert "".join(c.text for c in result.cues) == "こんにちは"


def test_run_script_alignment_vad_islands_drive_extra_speech(monkeypatch, fake_audio):
    fake = _FakeAligner()
    monkeypatch.setattr("core.script_align._aligner", lambda: fake)
    monkeypatch.setattr(
        "core.script_align._vad_islands",
        lambda audio, cfg, on_progress, cancel_event=None: [
            AsrSegment(start=0.0, end=2.0, text=""),
            AsrSegment(start=40.0, end=43.0, text=""),
        ],
    )
    monkeypatch.setattr(
        "core.script_align._skeleton_segments",
        lambda media_path, cfg, *, media_duration_s, on_progress, cancel_event=None: [
            AsrSegment(start=0.0, end=2.0, text="こんにちは")
        ],
    )
    cfg = ScriptAlignConfig(engine="whisper")
    result = run_script_alignment("/tmp/fake.wav", _lines("こんにちは"), cfg)
    assert result.matched_lines == 1
    assert len(result.extra_audio_spans) == 1
    assert result.extra_audio_spans[0]["start"] == 40.0
    assert result.extra_audio_spans[0]["dur"] == 3.0


def test_run_script_alignment_cancel_raises(monkeypatch, fake_audio):
    class _Cancelled:
        def is_set(self):
            return True

    with pytest.raises(Exception) as excinfo:
        run_script_alignment("/tmp/fake.wav", _lines("あ"), ScriptAlignConfig(), cancel_event=_Cancelled())
    assert "取消" in str(excinfo.value)


# --------------------------------------------------------------------------- QA 闭环


def test_build_and_merge_script_qa_payload():
    cues = [SubtitleCue(0.0, 2.0, "こんにちは")]
    items = build_script_qa_items(
        [{"line_no": 3, "text": "読まれなかった行"}],
        [{"start": 10.0, "end": 12.5, "dur": 2.5, "text": ""}],
        cues,
    )
    kinds = [it["kind"] for it in items]
    assert kinds == ["unmatched", "extra_speech"]
    assert items[0]["line_no"] == 3
    assert items[0]["status"] == "pending"
    assert items[1]["start"] == 10.0 and items[1]["dur"] == 2.5
    assert items[1]["group"] == "miss"

    existing = json.dumps(
        {
            "version": 1,
            "media": "a.wav",
            "phase": "done",
            "engine": "whisper",
            "items": [
                {"id": "coverage:1:2", "kind": "coverage", "start": 1, "end": 2, "status": "done"},
                {"id": "unmatched:line:1", "kind": "unmatched", "start": 0, "end": 0, "status": "pending"},
            ],
            "statuses": {"coverage:1:2": {"status": "done", "resolution": "filled"}},
            "scanned": {"segments": 3},
        },
        ensure_ascii=False,
    )
    merged_text = merge_script_qa_payload(existing, "a.wav", items, cue_count=1)
    merged = json.loads(merged_text)
    ids = [it["id"] for it in merged["items"]]
    assert "coverage:1:2" in ids  # 其他来源条目保留
    assert "unmatched:line:1" not in ids  # 旧台本异常项被替换
    assert "unmatched:line:3" in ids
    assert any(it["kind"] == "extra_speech" for it in merged["items"])
    kept = next(it for it in merged["items"] if it["id"] == "coverage:1:2")
    assert kept["status"] == "done"
    assert merged["phase"] == "done"
    assert merged["latest_cue_count"] == 1
    assert merged["scanned"] == {"segments": 3}


# --------------------------------------------------------------------------- 冷导入


def test_import_script_align_does_not_load_torch():
    code = (
        "import sys;"
        "import core.script_align;"
        "assert 'torch' not in sys.modules, 'import core.script_align 拉起了 torch';"
        "assert 'transformers' not in sys.modules, 'import core.script_align 拉起了 transformers';"
        "print('ok')"
    )
    proc = subprocess.run(
        [sys.executable, "-c", code],
        capture_output=True,
        text=True,
        timeout=60,
        cwd=str(__import__("pathlib").Path(__file__).resolve().parent.parent),
    )
    assert proc.returncode == 0, proc.stderr
    assert "ok" in proc.stdout


def test_anchor_script_outlier_guard_and_single_long_segment():
    from core.script_align import _chunk_aligned

    # 场景 1：跨 120s 静音的重复短语与中间即兴语音
    segments = [
        AsrSegment(0.0, 3.0, "おはようございます今日もいい天気ですね"),
        AsrSegment(40.0, 44.0, "ここは即兴のアドリブ音声です"),
        AsrSegment(120.0, 121.0, "おはようございます"),
    ]
    res = anchor_script_to_segments(
        [{"line_no": 1, "text": "おはようございます、今日もいい天気ですね"}],
        segments,
        total_duration=130.0,
    )
    assert len(res.aligned) == 1
    assert res.aligned[0].end <= 4.0
    assert any(span["start"] == 40.0 for span in res.extra_audio_spans)

    # 场景 2：单条 18s 长 ASR 段 + 120s 处 1 字噪点，必须允许单段成簇
    segments2 = [
        AsrSegment(0.0, 18.0, "あいうえおかきくけこさしすせそたちつてと"),
        AsrSegment(120.0, 120.5, "と"),
    ]
    res2 = anchor_script_to_segments(
        [{"line_no": 1, "text": "あいうえおかきくけこさしすせそたちつてと"}],
        segments2,
        total_duration=130.0,
    )
    assert len(res2.aligned) == 1
    assert res2.aligned[0].start == 0.0
    assert res2.aligned[0].end <= 19.0

    # _chunk_aligned 遇到 > 4.0s 长静音拆块，且嵌套窗口取 min(start)/max(end)
    from core.script_align import AlignedLine

    chunks = _chunk_aligned(
        [
            AlignedLine(1, "a", 1.0, 5.0, 1.0),
            AlignedLine(2, "b", 2.0, 4.0, 1.0),
            AlignedLine(3, "c", 10.5, 13.0, 1.0),
        ],
        max_chunk_s=25.0,
        max_gap_s=4.0,
    )
    assert len(chunks) == 2
    assert min(x.start for x in chunks[0]) == 1.0
    assert max(x.end for x in chunks[0]) == 5.0


def test_enforce_dlsite_bounds_split_chain_merge_and_gap_qa():
    from core.script_align import _enforce_dlsite_bounds
    from core.timeline_qa import evaluate_timeline_qa

    # 1) 30s 长句（parts=3）均匀切分且 <= 12.0s & <= 28 字
    long_text = "あいうえおかきくけこ" * 4  # 40 字
    split_cues = _enforce_dlsite_bounds(
        [SubtitleCue(0.0, 30.0, long_text)],
        min_dur=1.0,
        max_dur=12.0,
        max_cue_chars=28,
    )
    assert len(split_cues) >= 3
    for idx, cue in enumerate(split_cues):
        assert 1.0 <= cue.end - cue.start <= 12.0 + 1e-6
        assert len(cue.text) <= 28
        if idx > 0:
            assert cue.start >= split_cues[idx - 1].end - 1e-6

    # 2) 连续三条 0.35s 短字幕链式合并至 >= 1.0s
    chained = _enforce_dlsite_bounds(
        [
            SubtitleCue(0.0, 0.35, "あ"),
            SubtitleCue(0.4, 0.75, "い"),
            SubtitleCue(0.8, 1.15, "う"),
        ],
        min_dur=1.0,
        max_dur=12.0,
        max_cue_chars=28,
    )
    assert len(chained) == 1
    assert chained[0].end - chained[0].start >= 1.0

    # 3) 相隔 6s 静音的两条 0.6s 短字幕不跨静音合并，且温和延展后不触发 < 83ms gap 告警
    spaced = _enforce_dlsite_bounds(
        [
            SubtitleCue(0.0, 0.6, "あいう"),
            SubtitleCue(6.6, 7.2, "えおか"),
        ],
        min_dur=1.0,
        max_dur=12.0,
        max_cue_chars=28,
        total_duration=10.0,
    )
    assert len(spaced) == 2
    assert spaced[0].end - spaced[0].start >= 1.0
    assert spaced[1].end - spaced[1].start >= 1.0
    issues = evaluate_timeline_qa(spaced, preset="dlsite", fps=24.0)
    gap_issues = [it for it in issues if it.get("kind") == "gap"]
    assert gap_issues == []


def test_normalize_align_text_digits_and_kanji_numerals():
    from core.script_align import normalize_align_text

    assert normalize_align_text("３、２、１……") == "321"
    assert normalize_align_text("三、二、一") == "321"
    assert normalize_align_text("〇零一二三四五六七八九") == "00123456789"
    assert normalize_align_text("０１２３４５６７８９") == "0123456789"
    # 不误伤 十/百/千 与普通平假名（如 に、いち）
    assert normalize_align_text("十時") == "十時"
    assert normalize_align_text("こんにちは") == "こんにちは"
    assert normalize_align_text("いちにさん") == "いちにさん"


def test_sandwiched_unmatched_line_rescued_only_with_speech_evidence():
    from core.script_align import (
        AlignedLine,
        AsrSegment,
        _rescue_sandwiched_unmatched,
        anchor_script_to_segments,
    )

    # (a1) 跳号 line_no（5, 8, 12），夹心漏行（line_no=8）在空档内有 <1.5s 短未用 ASR 段（islands=None）
    lines = [
        AlignedLine(5, "今日もいい天気ですね", 0.0, 0.0, 0.0),
        AlignedLine(8, "３、２、１……", 0.0, 0.0, 0.0),
        AlignedLine(12, "それじゃあ始めましょう", 0.0, 0.0, 0.0),
    ]
    segs = [
        AsrSegment(1.0, 3.5, "きょうもいい天気ですね"),
        AsrSegment(4.2, 5.2, "あ"),  # < 1.5s 且字符不匹配，但提供了真实语音证据
        AsrSegment(6.0, 8.5, "それじゃあ始めましょう"),
    ]
    anchor = anchor_script_to_segments(lines, segs, total_duration=10.0)
    assert len(anchor.unmatched_lines) == 1
    assert anchor.unmatched_lines[0]["line_no"] == 8

    rescued = _rescue_sandwiched_unmatched(
        lines, anchor, segs, None, buffer_s=0.5, extra_min_s=1.5, total_duration=10.0
    )
    assert [a.line_no for a in rescued.aligned] == [5, 8, 12]
    assert rescued.unmatched_lines == []
    assert 3.5 <= rescued.aligned[1].start <= 4.2
    assert 5.2 <= rescued.aligned[1].end <= 6.0

    # (a2) 有长 extra_audio_spans + VAD 语音岛时，抢救后必须从 extra_audio_spans 扣除重叠部分
    lines2 = [
        AlignedLine(1, "おはようございます", 0.0, 0.0, 0.0),
        AlignedLine(2, "よろしくお願いします", 0.0, 0.0, 0.0),
        AlignedLine(3, "それでは失礼します", 0.0, 0.0, 0.0),
    ]
    segs2 = [
        AsrSegment(0.5, 2.5, "おはようございます"),
        AsrSegment(3.2, 5.2, "別テキスト"),  # >= 1.5s 会进入 extra_audio_spans
        AsrSegment(6.0, 8.0, "それでは失礼します"),
    ]
    islands2 = [AsrSegment(3.2, 5.2, "")]
    anchor2 = anchor_script_to_segments(lines2, segs2, total_duration=10.0)
    assert len(anchor2.extra_audio_spans) == 1
    rescued2 = _rescue_sandwiched_unmatched(
        lines2, anchor2, segs2, islands2, buffer_s=0.5, extra_min_s=1.5, total_duration=10.0
    )
    assert rescued2.unmatched_lines == []
    assert rescued2.extra_audio_spans == []

    # (b) 无语音证据的真漏读仍保留在 unmatched
    lines3 = [
        AlignedLine(1, "おはようございます", 0.0, 0.0, 0.0),
        AlignedLine(2, "声优漏读的一句话", 0.0, 0.0, 0.0),
        AlignedLine(3, "それでは失礼します", 0.0, 0.0, 0.0),
    ]
    segs3 = [
        AsrSegment(0.5, 2.5, "おはようございます"),
        AsrSegment(6.0, 8.0, "それでは失礼します"),
    ]
    anchor3 = anchor_script_to_segments(lines3, segs3, total_duration=10.0)
    rescued3 = _rescue_sandwiched_unmatched(
        lines3, anchor3, segs3, None, buffer_s=0.5, extra_min_s=1.5, total_duration=10.0
    )
    assert len(rescued3.unmatched_lines) == 1
    assert rescued3.unmatched_lines[0]["line_no"] == 2


def test_multiline_drift_triggers_single_line_realign_and_skips_shared_segment(monkeypatch, tmp_path):
    import numpy as np
    from core import script_align
    from core.script_align import ScriptAlignConfig, run_script_alignment
    from core.text_cues_zh import TimedChar, spread_text

    dummy_media = tmp_path / "dummy.wav"
    dummy_media.write_bytes(b"RIFF")

    monkeypatch.setattr(
        script_align,
        "_load_audio",
        lambda path, cancel_event=None: (np.zeros(16000 * 12, dtype=np.float32), 16000),
    )

    class DriftAligner:
        def __init__(self):
            self.calls: list[str] = []

        def align_segment(self, audio, text, seg_start, seg_end, language="Japanese"):
            self.calls.append(text)
            if "\n" in text:
                # 模拟多行块跨行抢跑：第一行提前截断（< line0.end - 0.5 - 0.8 = 2.7），第二行抢跑进第一行窗
                lines = text.split("\n")
                out: list[TimedChar] = []
                out.extend(spread_text(lines[0], 0.5, 1.5))
                nl_t = 1.5
                out.append(TimedChar("\n", nl_t, nl_t))
                out.extend(spread_text(lines[1], 1.6, 5.8))
                return out
            # 单行二次精对齐返回准确窗口
            return spread_text(text, seg_start + 0.2, seg_end - 0.2)

    drift_aligner = DriftAligner()
    monkeypatch.setattr(script_align, "_aligner", lambda: drift_aligner)

    # (a) 独立粗锚定窗（0.5-4.0 与 4.0-6.5，去缓冲分离），应触发单行二次精对齐
    cfg_sep = ScriptAlignConfig(
        preset="standard",
        anchor_segments=[
            {"start": 1.0, "end": 3.5, "text": "これは一行目の台詞です"},
            {"start": 4.5, "end": 6.0, "text": "これは二行目の台詞です"},
        ],
    )
    res_sep = run_script_alignment(
        dummy_media,
        ["これは一行目の台詞です", "これは二行目の台詞です"],
        cfg_sep,
    )
    assert len(drift_aligner.calls) == 3  # 1 次多行 + 2 次单行重对齐
    assert res_sep.cues[0].end >= 2.5
    assert res_sep.cues[1].start >= 3.5

    # (b) 两行共享同一 ASR 段，正常先后切分不应误触发单行重对齐
    class SharedAligner:
        def __init__(self):
            self.calls: list[str] = []

        def align_segment(self, audio, text, seg_start, seg_end, language="Japanese"):
            self.calls.append(text)
            lines = text.split("\n")
            out: list[TimedChar] = []
            out.extend(spread_text(lines[0], 1.0, 2.5))
            out.append(TimedChar("\n", 2.5, 2.5))
            out.extend(spread_text(lines[1], 2.6, 5.0))
            return out

    shared_aligner = SharedAligner()
    monkeypatch.setattr(script_align, "_aligner", lambda: shared_aligner)

    cfg_shared = ScriptAlignConfig(
        preset="standard",
        anchor_segments=[
            {"start": 1.0, "end": 5.0, "text": "これは一行目の台詞ですこれは二行目の台詞です"},
        ],
    )
    run_script_alignment(
        dummy_media,
        ["これは一行目の台詞です", "これは二行目の台詞です"],
        cfg_shared,
    )
    assert len(shared_aligner.calls) == 1  # 未触发单行重对齐


def test_japanese_split_avoids_mid_katakana_kanji_and_okurigana():
    from core.script_align import _split_text_at_target
    from core.text_cues_zh import split_cues, spread_text

    # 1) _split_text_at_target 避开连续片假名（ブラジャー）、连续汉字（恋奴隷）、送假名（食べる）
    pair1 = _split_text_at_target("私のブラジャーを外して", 5)
    assert pair1 is not None
    assert "ブラジャー" in pair1[0] or "ブラジャー" in pair1[1]

    pair2 = _split_text_at_target("君は恋奴隷になるんだ", 4)
    assert pair2 is not None
    assert "恋奴隷" in pair2[0] or "恋奴隷" in pair2[1]

    pair3 = _split_text_at_target("美味しいご飯を食べるよ", 8)
    assert pair3 is not None
    assert "食べる" in pair3[0] or "食べる" in pair3[1]

    # 2) dlsite 模式下 split_cues(..., allow_extend=False) 严守 <= 28 字且不劈开片假名/汉字复合词
    long_jp = "とても柔らかいブラジャーを身に着けて恋奴隷のように静かに微笑むよ"  # 31 chars (> 28)
    chars = spread_text(long_jp, 0.0, 8.0)
    drafts = split_cues(
        chars,
        seg_start=0.0,
        seg_end=8.0,
        max_cue_chars=28,
        max_cue_dur=10.0,
        allow_extend=False,
    )
    assert len(drafts) >= 2
    for d in drafts:
        assert len(d.text) <= 28
    joined = "".join(d.text for d in drafts)
    assert joined == long_jp
    assert any("ブラジャー" in d.text for d in drafts)


def test_resolve_overlaps_midpoint_and_contained_fallback():
    from core.script_align import _resolve_overlaps

    # 1) 轻微重叠（双方剩余 >= 0.2s）按中点切分
    cues = [
        SubtitleCue(0.0, 2.4, "a"),
        SubtitleCue(2.0, 4.0, "b"),
    ]
    resolved = _resolve_overlaps(cues)
    assert len(resolved) == 2
    assert resolved[0].end == 2.2
    assert resolved[1].start == 2.2

    # 2) 包含型短条重叠：退化保短条且严格单调 0 overlap
    contained = [
        SubtitleCue(1.0, 5.0, "outer"),
        SubtitleCue(2.0, 2.3, "inner"),
        SubtitleCue(4.8, 6.0, "next"),
    ]
    resolved2 = _resolve_overlaps(contained)
    for idx in range(1, len(resolved2)):
        assert resolved2[idx].start >= resolved2[idx - 1].end
        assert resolved2[idx].end > resolved2[idx].start


def test_merge_extra_audio_spans_preserves_asr_text_and_filters_short_vad_noise():
    from core.script_align import _merge_extra_audio_spans

    asr_extras = [
        {"start": 10.0, "end": 12.0, "dur": 2.0, "text": "アドリブ台詞A"},
        {"start": 12.5, "end": 14.0, "dur": 1.5, "text": "アドリブ台詞B"},
    ]
    island_extras = [
        {"start": 9.8, "end": 14.2, "dur": 4.4, "text": ""},   # 跨两段 ASR
        {"start": 20.0, "end": 22.1, "dur": 2.1, "text": ""},  # < 2.5s 纯 VAD 噪声，应过滤
        {"start": 30.0, "end": 33.0, "dur": 3.0, "text": ""},  # >= 2.5s 纯 VAD 长段，应保留
    ]
    merged = _merge_extra_audio_spans(asr_extras, island_extras, min_s=1.5)
    assert len(merged) == 2
    assert merged[0]["start"] == 9.8
    assert merged[0]["end"] == 14.2
    assert "アドリブ台詞A" in merged[0]["text"]
    assert "アドリブ台詞B" in merged[0]["text"]
    assert merged[1]["start"] == 30.0
    assert merged[1]["end"] == 33.0


def test_dlsite_preset_auto_snaps_micro_gaps_zero_gap_warnings(monkeypatch, tmp_path):
    import numpy as np
    from core import script_align
    from core.script_align import ScriptAlignConfig, run_script_alignment
    from core.text_cues_zh import spread_text
    from core.timeline_qa import evaluate_timeline_qa

    dummy_media = tmp_path / "dummy.wav"
    dummy_media.write_bytes(b"RIFF")

    monkeypatch.setattr(
        script_align,
        "_load_audio",
        lambda path, cancel_event=None: (np.zeros(16000 * 12, dtype=np.float32), 16000),
    )

    class TwoChunkAligner:
        def align_segment(self, audio, text, seg_start, seg_end, language="Japanese"):
            return spread_text(text, seg_start + 0.05, seg_end - 0.05)

    monkeypatch.setattr(script_align, "_aligner", lambda: TwoChunkAligner())

    # 两行之间存在约 40ms 微间隙（< 83ms @ 24fps），dlsite 预设应自动贴齐为 0 gap 告警
    cfg = ScriptAlignConfig(
        preset="dlsite",
        anchor_buffer_s=0.0,
        anchor_segments=[
            {"start": 0.0, "end": 2.0, "text": "これは一行目のテストです"},
            {"start": 2.04, "end": 4.2, "text": "これは二行目のテストです"},
        ],
    )
    res = run_script_alignment(
        dummy_media,
        ["これは一行目のテストです", "これは二行目のテストです"],
        cfg,
    )
    issues = evaluate_timeline_qa(res.cues, preset="dlsite", fps=24.0)
    assert [it for it in issues if it.get("kind") == "gap"] == []
    assert [it for it in issues if it.get("kind") == "overlap"] == []
    assert all((c.end - c.start) <= 12.0 + 1e-6 for c in res.cues)
