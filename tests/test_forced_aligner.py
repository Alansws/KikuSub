"""Qwen3-ForcedAligner-0.6B 资产检测、词→字回填映射与离线降级测试（不加载模型）。"""

from __future__ import annotations

import numpy as np

from core import forced_aligner
from core.sherpa_asr import FireRedAsrEngine, SherpaAsrConfig


def test_aligner_asset_reports_missing_and_ready(monkeypatch, tmp_path):
    target = tmp_path / "aligner"
    monkeypatch.setenv(forced_aligner.ALIGNER_ENV, str(target))

    asset = forced_aligner.aligner_asset()
    assert asset["key"] == forced_aligner.ALIGNER_KEY
    assert asset["installed"] is False
    assert asset["approx_bytes"] > 1_000_000_000

    target.mkdir(parents=True)
    for name in forced_aligner.ALIGNER_REQUIRED_FILES:
        (target / name).write_bytes(b"x")

    assert forced_aligner.aligner_ready() is True
    assert forced_aligner.aligner_asset()["installed"] is True


def test_map_aligned_words_to_chars_preserves_punctuation_and_gaps():
    text = "CURRENT CONVERSATION，才消耗9%！"
    items = [
        {"text": "current", "start_time": 0.10, "end_time": 0.50},
        {"text": "conversation", "start_time": 0.55, "end_time": 1.25},
        {"text": "才", "start_time": 1.80, "end_time": 1.95},
        {"text": "消", "start_time": 1.95, "end_time": 2.10},
        {"text": "耗", "start_time": 2.10, "end_time": 2.25},
        {"text": "9", "start_time": 2.30, "end_time": 2.50},
    ]
    chars = forced_aligner.map_aligned_words_to_chars(text, items, seg_start=10.0, seg_end=13.0)
    assert "".join(c.ch for c in chars) == text

    # 逗号与空格不侵占 1.25s -> 1.80s 的真实停顿空隙
    comma = next(c for c in chars if c.ch == "，")
    cai = next(c for c in chars if c.ch == "才")
    assert abs(comma.end - 11.25) < 1e-6
    assert abs(cai.start - 11.80) < 1e-6
    assert cai.start - comma.end > 0.5


def test_map_aligned_words_empty_match_returns_empty():
    assert forced_aligner.map_aligned_words_to_chars("你好", [{"text": "xyz", "start_time": 0.0, "end_time": 0.5}], 0.0, 1.0) == []


def test_firered_falls_back_gracefully_when_aligner_unavailable(monkeypatch, tmp_path):
    """强制对齐模型缺失且离线下载失败时，FireRed 必须自动回退能量对齐而不是报错崩溃。"""
    from core import sherpa_asr

    class _FakeResult:
        text = "一共才消耗了百分之九的额度"
        tokens = []
        timestamps = []

    class _FakeStream:
        def __init__(self):
            self.result = _FakeResult()

        def accept_waveform(self, sr, buf):
            pass

    class _FakeRecognizer:
        def create_stream(self):
            return _FakeStream()

        def decode_stream(self, stream):
            pass

    engine = FireRedAsrEngine(model_dir=tmp_path / "fr")
    monkeypatch.setattr(engine, "ensure_model", lambda progress_cb=None: None)
    monkeypatch.setattr(engine, "_create_recognizer", lambda sherpa_onnx, cfg: _FakeRecognizer())
    monkeypatch.setattr(sherpa_asr, "_import_sherpa", lambda: object())
    monkeypatch.setattr(sherpa_asr, "_load_vad", lambda: object())
    monkeypatch.setattr(
        forced_aligner.LAYER,
        "load",
        lambda progress_cb=None: (_ for _ in ()).throw(forced_aligner.ForcedAlignerError("offline")),
    )

    # 伪造一段 VAD 输出，直接跑 transcribe_array 验证回退 + ITN 生效
    import sys
    import types

    fake_silero = types.ModuleType("silero_vad")
    fake_silero.get_speech_timestamps = lambda *a, **kw: [{"start": 0, "end": 32000}]
    monkeypatch.setitem(sys.modules, "silero_vad", fake_silero)

    audio = np.ones(32000, dtype=np.float32) * 0.2
    cfg = SherpaAsrConfig(use_forced_aligner=True, use_itn=True, use_punc=False)
    cues = engine.transcribe_array(audio, config=cfg)

    assert len(cues) >= 1
    joined = "".join(c.text for c in cues)
    assert "9%" in joined
    assert engine.last_align_stats["degraded"] == 1
