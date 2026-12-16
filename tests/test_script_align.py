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
