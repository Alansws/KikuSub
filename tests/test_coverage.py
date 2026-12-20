"""音频覆盖审计：不经过主 VAD 判决，找出空白里还有声音的区间。"""

from __future__ import annotations

import numpy as np

from core.coverage import _channel_energy_mask, find_coverage_spans


class _FakeVad:
    def __init__(self, prob: float = 0.9) -> None:
        self.prob = prob
        self.calls = 0

    def reset_states(self) -> None:
        pass

    def __call__(self, chunk, sample_rate):
        self.calls += 1
        return self.prob


def _audio_with_burst(duration: float = 20.0, start: float = 5.0, end: float = 7.0):
    sr = 16000
    rng = np.random.default_rng(7)
    audio = rng.normal(0.0, 0.0008, int(duration * sr)).astype(np.float32)
    t = np.arange(int((end - start) * sr)) / sr
    audio[int(start * sr) : int(end * sr)] += (0.1 * np.sin(2 * np.pi * 220 * t)).astype(np.float32)
    return audio


def _cue(start: float, end: float) -> dict:
    return {"start": start, "end": end}


def test_finds_burst_inside_long_cue_gap():
    audio = _audio_with_burst()
    cues = [_cue(0.0, 3.0), _cue(11.0, 20.0)]
    spans = find_coverage_spans(audio, cues, _FakeVad())
    assert len(spans) == 1
    span = spans[0]
    assert span["gap_start"] == 3.0
    assert span["gap_end"] == 11.0
    assert 4.5 <= span["start"] <= 5.5
    assert 6.5 <= span["end"] <= 7.5
    assert span["vad_mean"] == 0.9


def test_short_gap_is_ignored():
    audio = _audio_with_burst(duration=10.0, start=4.0, end=5.0)
    cues = [_cue(0.0, 2.0), _cue(8.0, 10.0)]
    # 2s-8s 的间隙只有 6s，小于默认 8s
    assert find_coverage_spans(audio, cues, _FakeVad()) == []


def test_silent_gap_is_ignored_even_if_vad_is_positive():
    audio = np.full(16000 * 20, 0.0005, dtype=np.float32)
    cues = [_cue(0.0, 3.0), _cue(11.0, 20.0)]
    assert find_coverage_spans(audio, cues, _FakeVad(0.99)) == []


def test_time_offset_returns_absolute_timeline():
    audio = _audio_with_burst()
    # 音频是 100s-120s 这一段的局部数组；字幕用绝对时间。
    cues = [_cue(100.0, 103.0), _cue(111.0, 120.0)]
    spans = find_coverage_spans(audio, cues, _FakeVad(), time_offset=100.0)
    assert len(spans) == 1
    span = spans[0]
    assert span["gap_start"] == 103.0
    assert span["gap_end"] == 111.0
    assert 104.5 <= span["start"] <= 105.5
    assert 106.5 <= span["end"] <= 107.5


def test_low_local_vad_score_is_filtered():
    audio = _audio_with_burst()
    cues = [_cue(0.0, 3.0), _cue(11.0, 20.0)]
    assert find_coverage_spans(audio, cues, _FakeVad(0.1)) == []


def test_three_second_gap_detected_with_tunable_params_without_changing_default():
    """3 秒漏句空白：默认参数保持不检出（守卫旧基线），可调参巡检能精准检出。"""
    sr = 16000
    duration = 12.0
    rng = np.random.default_rng(11)
    audio = rng.normal(0.0, 0.0008, int(duration * sr)).astype(np.float32)
    # 已覆盖区间放响亮对白（高对白密度场景）
    t1 = np.arange(int(3.0 * sr)) / sr
    audio[0 : int(3.0 * sr)] += (0.2 * np.sin(2 * np.pi * 240 * t1)).astype(np.float32)
    t2 = np.arange(int(6.0 * sr)) / sr
    audio[int(6.0 * sr) : int(12.0 * sr)] += (0.2 * np.sin(2 * np.pi * 260 * t2)).astype(np.float32)
    # 3.0s–6.0s 是 3 秒空白，在 4.0s–5.2s 放一段轻声漏句
    t_miss = np.arange(int(1.2 * sr)) / sr
    audio[int(4.0 * sr) : int(5.2 * sr)] += (0.04 * np.sin(2 * np.pi * 220 * t_miss)).astype(np.float32)

    cues = [_cue(0.0, 3.0), _cue(6.0, 12.0)]
    # 默认行为必须不变（<8s 间隙忽略）
    assert find_coverage_spans(audio, cues, _FakeVad(0.88)) == []

    spans = find_coverage_spans(
        audio,
        cues,
        _FakeVad(0.88),
        min_gap_s=2.5,
        min_run_s=0.6,
        per_gap_limit=0,
        max_items=0,
        gap_local_threshold=True,
    )
    assert len(spans) == 1
    span = spans[0]
    assert span["gap_start"] == 3.0
    assert span["gap_end"] == 6.0
    assert 3.8 <= span["start"] <= 4.2
    assert 5.0 <= span["end"] <= 5.4
    assert span["vad_mean"] == 0.88


def test_per_gap_limit_zero_returns_multiple_spans_in_single_gap():
    sr = 16000
    rng = np.random.default_rng(19)
    audio = rng.normal(0.0, 0.0008, int(20.0 * sr)).astype(np.float32)
    for start, end in ((4.0, 5.8), (8.0, 9.8)):
        lo, hi = int(round(start * sr)), int(round(end * sr))
        t = np.arange(hi - lo) / sr
        audio[lo:hi] += (0.12 * np.sin(2 * np.pi * 220 * t)).astype(np.float32)

    cues = [_cue(0.0, 2.0), _cue(13.0, 20.0)]
    # 显式 per_gap_limit=1 严格保留单候选旧行为
    assert len(find_coverage_spans(audio, cues, _FakeVad(0.9), per_gap_limit=1)) == 1
    # 默认 per_gap_limit=None 弹性多候选（<15s 最多 2 条）
    assert len(find_coverage_spans(audio, cues, _FakeVad(0.9))) == 2
    # per_gap_limit=0 同一大空白可检出多句
    multi = find_coverage_spans(audio, cues, _FakeVad(0.9), per_gap_limit=0)
    assert len(multi) == 2


def test_max_items_zero_disables_twenty_item_cap():
    sr = 16000
    # 构造 25 个独立的 3s 空白，每个里有一段 1.0s 语音（步长 4s，总长 104s）
    n_gaps = 25
    duration = n_gaps * 4.0 + 4.0
    rng = np.random.default_rng(23)
    audio = rng.normal(0.0, 0.0008, int(duration * sr)).astype(np.float32)
    cues = [_cue(0.0, 1.0)]
    for i in range(n_gaps):
        g0 = i * 4.0 + 1.0
        g1 = g0 + 3.0
        s0, s1 = g0 + 0.8, g0 + 1.8
        lo, hi = int(round(s0 * sr)), int(round(s1 * sr))
        t = np.arange(hi - lo) / sr
        audio[lo:hi] += (0.12 * np.sin(2 * np.pi * 220 * t)).astype(np.float32)
        cues.append(_cue(g1, g1 + 1.0))

    capped = find_coverage_spans(audio, cues, _FakeVad(0.9), min_gap_s=2.5, min_run_s=0.6)
    assert len(capped) == 20
    uncapped = find_coverage_spans(
        audio, cues, _FakeVad(0.9), min_gap_s=2.5, min_run_s=0.6, max_items=0
    )
    assert len(uncapped) == 25


def test_read_mono_16k_window_resamples_stereo_44k(tmp_path):
    import pytest

    sf = pytest.importorskip("soundfile")
    from core.coverage import read_mono_16k_window

    rate = 44100
    t = np.arange(int(4.0 * rate)) / rate
    tone = (0.15 * np.sin(2 * np.pi * 300 * t)).astype(np.float32)
    stereo = np.stack([tone, tone], axis=1)
    wav = tmp_path / "stereo44k.wav"
    sf.write(wav, stereo, rate, subtype="PCM_16")

    audio, offset = read_mono_16k_window(wav, start=1.0, end=3.0)
    assert offset == 1.0
    assert audio.dtype == np.float32
    assert abs(audio.size - 32000) <= 2


def test_elastic_per_gap_limit_allows_three_in_long_gap():
    sr = 16000
    rng = np.random.default_rng(31)
    audio = rng.normal(0.0, 0.0008, int(30.0 * sr)).astype(np.float32)
    for start, end in ((3.0, 4.8), (8.0, 9.8), (13.0, 14.8), (18.0, 19.8)):
        lo, hi = int(round(start * sr)), int(round(end * sr))
        t = np.arange(hi - lo) / sr
        audio[lo:hi] += (0.12 * np.sin(2 * np.pi * 220 * t)).astype(np.float32)
    cues = [_cue(0.0, 2.0), _cue(22.0, 30.0)]  # 20s 空白 (>=15s -> 上限 3)
    spans = find_coverage_spans(audio, cues, _FakeVad(0.9))
    assert len(spans) == 3
    assert all(s["reason"] == "uncovered-energy" for s in spans)


def test_stereo_three_way_vad_picks_quiet_speech_ear_over_loud_noise_ear():
    sr = 16000
    duration = 20.0
    rng = np.random.default_rng(41)
    left = rng.normal(0.0, 0.001, int(duration * sr)).astype(np.float32)
    right = rng.normal(0.0, 0.001, int(duration * sr)).astype(np.float32)
    lo, hi = int(5.0 * sr), int(7.5 * sr)
    t = np.arange(hi - lo) / sr
    # 左耳是响亮噪声（高频 900Hz），右耳是轻声语音（220Hz）
    left[lo:hi] += (0.25 * np.sin(2 * np.pi * 900 * t)).astype(np.float32)
    right[lo:hi] += (0.04 * np.sin(2 * np.pi * 220 * t)).astype(np.float32)
    stereo = np.stack([left, right], axis=1)
    mono = (left + right) * 0.5

    class _FreqAwareVad:
        def reset_states(self) -> None:
            pass

        def __call__(self, chunk, sample_rate):
            arr = chunk.numpy() if hasattr(chunk, "numpy") else np.asarray(chunk)
            if arr.size == 0:
                return 0.0
            spec = np.abs(np.fft.rfft(arr))
            freqs = np.fft.rfftfreq(arr.size, d=1.0 / sample_rate)
            peak_hz = float(freqs[int(np.argmax(spec))])
            return 0.92 if 150.0 <= peak_hz <= 350.0 else 0.05

    cues = [_cue(0.0, 2.0), _cue(12.0, 20.0)]
    assert find_coverage_spans(mono, cues, _FreqAwareVad()) == []
    spans = find_coverage_spans(mono, cues, _FreqAwareVad(), stereo_audio=stereo)
    assert len(spans) == 1
    assert spans[0]["vad_mean"] >= 0.85


def test_burst_cluster_detects_three_short_voiced_segments_and_ignores_two():
    sr = 16000
    rng = np.random.default_rng(53)
    cues = [_cue(0.0, 2.0), _cue(16.0, 22.0)]

    # 3 段 0.6s 短发声（累计 1.8s >= 1.2s，间隔 1.5s <= 3.0s）-> 应合并成 1 条 burst-cluster
    audio3 = rng.normal(0.0, 0.0005, int(22.0 * sr)).astype(np.float32)
    for start, end in ((4.0, 4.6), (6.1, 6.7), (8.2, 8.8)):
        lo, hi = int(round(start * sr)), int(round(end * sr))
        t = np.arange(hi - lo) / sr
        audio3[lo:hi] += (0.15 * np.sin(2 * np.pi * 220 * t)).astype(np.float32)
    spans3 = find_coverage_spans(audio3, cues, _FakeVad(0.9))
    assert len(spans3) == 1
    assert spans3[0]["reason"] == "burst-cluster"
    assert 3.8 <= spans3[0]["start"] <= 4.2
    assert 8.6 <= spans3[0]["end"] <= 9.0

    # 仅 2 段 0.6s 短喘息 -> 绝不误报
    audio2 = rng.normal(0.0, 0.0005, int(22.0 * sr)).astype(np.float32)
    for start, end in ((4.0, 4.6), (6.1, 6.7)):
        lo, hi = int(round(start * sr)), int(round(end * sr))
        t = np.arange(hi - lo) / sr
        audio2[lo:hi] += (0.15 * np.sin(2 * np.pi * 220 * t)).astype(np.float32)
    assert find_coverage_spans(audio2, cues, _FakeVad(0.9)) == []


def test_burst_cluster_survives_intervening_sfx_and_slow_countdown_spacing():
    sr = 16000
    rng = np.random.default_rng(61)
    cues = [_cue(0.0, 2.0), _cue(32.0, 36.0)]

    class _FreqAwareVad:
        def reset_states(self) -> None:
            pass

        def __call__(self, chunk, sample_rate):
            arr = chunk.numpy() if hasattr(chunk, "numpy") else np.asarray(chunk)
            if arr.size == 0:
                return 0.0
            spec = np.abs(np.fft.rfft(arr))
            freqs = np.fft.rfftfreq(arr.size, d=1.0 / sample_rate)
            peak_hz = float(freqs[int(np.argmax(spec))])
            return 0.85 if 150.0 <= peak_hz <= 350.0 else 0.02

    # 30s 空白内放入 3 段 0.6s 人声（间隔 4–5s），中间穿插 2 段 900Hz 水声短块
    audio3 = rng.normal(0.0, 0.0005, int(36.0 * sr)).astype(np.float32)
    for start, end in ((5.0, 5.6), (10.2, 10.8), (15.6, 16.2)):
        lo, hi = int(round(start * sr)), int(round(end * sr))
        t = np.arange(hi - lo) / sr
        audio3[lo:hi] += (0.15 * np.sin(2 * np.pi * 220 * t)).astype(np.float32)
    for start, end in ((7.8, 8.3), (12.8, 13.3)):
        lo, hi = int(round(start * sr)), int(round(end * sr))
        t = np.arange(hi - lo) / sr
        audio3[lo:hi] += (0.18 * np.sin(2 * np.pi * 900 * t)).astype(np.float32)

    spans = find_coverage_spans(audio3, cues, _FreqAwareVad())
    assert len(spans) == 1
    assert spans[0]["reason"] == "burst-cluster"
    assert 4.8 <= spans[0]["start"] <= 5.2
    assert 16.0 <= spans[0]["end"] <= 16.4

    # 仅 2 段人声 + 3 段水声 -> 不检出
    audio2 = rng.normal(0.0, 0.0005, int(36.0 * sr)).astype(np.float32)
    for start, end in ((5.0, 5.6), (15.6, 16.2)):
        lo, hi = int(round(start * sr)), int(round(end * sr))
        t = np.arange(hi - lo) / sr
        audio2[lo:hi] += (0.15 * np.sin(2 * np.pi * 220 * t)).astype(np.float32)
    for start, end in ((7.8, 8.3), (10.2, 10.8), (12.8, 13.3)):
        lo, hi = int(round(start * sr)), int(round(end * sr))
        t = np.arange(hi - lo) / sr
        audio2[lo:hi] += (0.18 * np.sin(2 * np.pi * 900 * t)).astype(np.float32)
    assert find_coverage_spans(audio2, cues, _FreqAwareVad()) == []


def test_stereo_independent_channel_threshold_detects_quiet_burst_cluster_under_loud_other_ear():
    sr = 16000
    rng = np.random.default_rng(73)
    cues = [_cue(0.0, 2.0), _cue(27.0, 30.0)]
    n_samples = int(30.0 * sr)

    left = rng.normal(0.0, 0.00015, n_samples).astype(np.float32)
    right = rng.normal(0.0, 0.04, n_samples).astype(np.float32)
    # R 声道持续高能量水声/底噪（~0.04 RMS），L 声道仅 4 段 0.4s 轻声人声岛（~0.01 RMS，间隔 3s）
    t_all = np.arange(n_samples) / sr
    right += (0.04 * np.sin(2 * np.pi * 900 * t_all)).astype(np.float32)
    islands = ((5.0, 5.4), (8.4, 8.8), (11.8, 12.2), (15.2, 15.6))
    for start, end in islands:
        lo, hi = int(round(start * sr)), int(round(end * sr))
        t = np.arange(hi - lo) / sr
        left[lo:hi] += (0.014 * np.sin(2 * np.pi * 220 * t)).astype(np.float32)

    stereo = np.stack([left, right], axis=1)
    mono = ((left + right) * 0.5).astype(np.float32)

    class _ChannelAwareVad:
        def reset_states(self) -> None:
            pass

        def __call__(self, chunk, sample_rate):
            arr = chunk.numpy() if hasattr(chunk, "numpy") else np.asarray(chunk)
            if arr.size == 0:
                return 0.0
            spec = np.abs(np.fft.rfft(arr))
            freqs = np.fft.rfftfreq(arr.size, d=1.0 / sample_rate)
            peak_hz = float(freqs[int(np.argmax(spec))])
            return 0.85 if 150.0 <= peak_hz <= 350.0 else 0.02

    spans = find_coverage_spans(mono, cues, _ChannelAwareVad(), stereo_audio=stereo)
    assert len(spans) == 1
    span = spans[0]
    assert span["reason"] == "burst-cluster"
    assert "sub_spans" in span
    assert len(span["sub_spans"]) == 4
    for sub, (exp_s, exp_e) in zip(span["sub_spans"], islands):
        assert sub["channel"] == "L"
        assert exp_s - 0.25 <= sub["start"] <= exp_e
        assert exp_s <= sub["end"] <= exp_e + 0.25


def test_non_burst_coverage_span_omits_sub_spans_key():
    sr = 16000
    rng = np.random.default_rng(79)
    cues = [_cue(0.0, 2.0), _cue(14.0, 16.0)]
    audio = rng.normal(0.0, 0.001, int(16.0 * sr)).astype(np.float32)
    lo, hi = int(4.5 * sr), int(7.5 * sr)
    t = np.arange(hi - lo) / sr
    audio[lo:hi] += (0.12 * np.sin(2 * np.pi * 240 * t)).astype(np.float32)

    spans = find_coverage_spans(audio, cues, _FakeVad(0.85))
    assert len(spans) == 1
    assert spans[0]["reason"] == "uncovered-energy"
    assert "sub_spans" not in spans[0]


def test_audit_build_items_preserves_burst_cluster_reason_and_sub_spans():
    from core import audit

    cues = [_cue(0.0, 2.0), _cue(20.0, 22.0)]
    sub_spans = [
        {"start": 5.0, "end": 5.4, "dur": 0.4, "channel": "L"},
        {"start": 8.4, "end": 8.8, "dur": 0.4, "channel": "L"},
        {"start": 11.8, "end": 12.2, "dur": 0.4, "channel": "L"},
    ]
    spans = [
        {
            "start": 5.0,
            "end": 12.2,
            "dur": 7.2,
            "gap_start": 2.0,
            "gap_end": 20.0,
            "peak": 0.02,
            "rms": 0.01,
            "vad_mean": 0.85,
            "vad_max": 0.90,
            "score": 3.6,
            "reason": "burst-cluster",
            "rule": "audio-gap",
            "sub_spans": sub_spans,
        }
    ]
    items = audit.build_audit_items([], None, cues, coverage_spans=spans)
    cov = [it for it in items if it.get("kind") == "coverage"]
    assert len(cov) == 1
    assert cov[0]["rule"] == "audio-gap"
    assert cov[0]["reason"] == "burst-cluster"
    assert cov[0]["sub_spans"] == sub_spans


def test_channel_energy_mask_sliding_window_catches_early_quiet_islands():
    hop = 0.02
    # 32s 长空白（1600 帧）：前半段 3 个轻声短岛（0.05），后半段持续高能噪声（0.80）
    n = int(32.0 / hop)
    rms = np.full(n, 0.002, dtype=np.float32)
    for sec in (2.0, 5.0, 8.0):
        lo = int(sec / hop)
        rms[lo : lo + 15] = 0.05
    rms[int(18.0 / hop) :] = 0.80

    mask = _channel_energy_mask(rms, 65.0, frame_hop_s=hop)
    assert mask.shape == (n,)
    for sec in (2.0, 5.0, 8.0):
        lo = int(sec / hop)
        assert bool(mask[lo : lo + 15].all()), f"前半段 {sec}s 轻声岛未被滑窗检出"

    # < 20s 短空白保持单窗阈值零回归
    short_rms = np.full(int(12.0 / hop), 0.002, dtype=np.float32)
    short_rms[100:120] = 0.05
    short_mask = _channel_energy_mask(short_rms, 65.0, frame_hop_s=hop)
    assert bool(short_mask[100:120].all())
    assert not bool(short_mask[:90].any())

    # 非整步长尾部（24.04s）不因极短尾窗拉低阈值引发静默误检
    tail_n = int(round(24.04 / hop))
    tail_rms = np.full(tail_n, 0.0005, dtype=np.float32)
    tail_mask = _channel_energy_mask(tail_rms, 65.0, frame_hop_s=hop)
    assert not bool(tail_mask.any())


def test_find_coverage_spans_passes_true_hop_s_to_channel_energy_mask(monkeypatch):
    import pytest
    import core.coverage as cov_mod

    sr = 16000
    dur = 10.0
    t = np.linspace(0.0, dur, int(sr * dur), endpoint=False, dtype=np.float32)
    left = (0.25 * np.sin(2.0 * np.pi * 220.0 * t)).astype(np.float32)
    right = (0.01 * np.sin(2.0 * np.pi * 330.0 * t)).astype(np.float32)
    stereo = np.stack([left, right], axis=1)
    mono = stereo.mean(axis=1).astype(np.float32)

    recorded_hops: list[float] = []
    orig_mask = cov_mod._channel_energy_mask

    def spy_mask(rms, energy_percentile, *, frame_hop_s=0.02):
        recorded_hops.append(float(frame_hop_s))
        return orig_mask(rms, energy_percentile, frame_hop_s=frame_hop_s)

    monkeypatch.setattr(cov_mod, "_channel_energy_mask", spy_mask)
    cov_mod.find_coverage_spans(
        mono,
        [],
        vad_model=object(),
        sample_rate=sr,
        stereo_audio=stereo,
        min_gap_s=2.0,
        min_run_s=0.5,
    )
    assert recorded_hops, "期望立体声分声道路径调用 _channel_energy_mask"
    for h in recorded_hops:
        assert h == pytest.approx(0.02, abs=1e-6)
