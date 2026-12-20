"""立体声声道分析与 VAD 确认人声耳路由单测。"""

from __future__ import annotations

import numpy as np

from core.stereo_routing import (
    StereoTrackReader,
    channel_pan_and_corr,
    open_stereo_reader,
    route_segment_audio,
)


class _MemStereoHandle:
    def __init__(self, data: np.ndarray) -> None:
        self._data = np.asarray(data, dtype=np.float32)
        self.frames = int(self._data.shape[0])
        self._pos = 0
        self.closed = False

    def seek(self, pos: int) -> None:
        self._pos = max(0, min(int(pos), self.frames))

    def read(self, count: int, dtype: str = "float32", always_2d: bool = True) -> np.ndarray:
        out = self._data[self._pos : self._pos + int(count)]
        self._pos += out.shape[0]
        return out.astype(dtype, copy=False)

    def close(self) -> None:
        self.closed = True


class _FreqVad:
    """220Hz 视为人声（高概率），900Hz 视为环境/水声（低概率）。"""

    def __init__(self) -> None:
        self.calls = 0

    def reset_states(self) -> None:
        pass

    def __call__(self, chunk, sample_rate):
        self.calls += 1
        arr = chunk.numpy() if hasattr(chunk, "numpy") else np.asarray(chunk)
        if arr.size == 0:
            return 0.0
        spec = np.abs(np.fft.rfft(arr))
        freqs = np.fft.rfftfreq(arr.size, d=1.0 / sample_rate)
        peak_hz = float(freqs[int(np.argmax(spec))])
        return 0.90 if 150.0 <= peak_hz <= 350.0 else 0.05


def test_channel_pan_and_corr_basic():
    t = np.arange(16000) / 16000.0
    sig = (0.2 * np.sin(2 * np.pi * 220 * t)).astype(np.float32)
    pan, corr = channel_pan_and_corr(sig, sig)
    assert abs(pan) < 1e-4
    assert corr > 0.999

    pan_l, corr_l = channel_pan_and_corr(sig, sig * 0.25)
    assert pan_l > 11.0
    assert corr_l > 0.999

    sig2 = (0.2 * np.sin(2 * np.pi * 733 * t)).astype(np.float32)
    _, corr_un = channel_pan_and_corr(sig, sig2)
    assert abs(corr_un) < 0.1


def test_centered_stereo_fast_path_skips_vad():
    t = np.arange(16000) / 16000.0
    sig = (0.2 * np.sin(2 * np.pi * 220 * t)).astype(np.float32)
    stereo = np.stack([sig, sig * 0.9], axis=1)
    reader = StereoTrackReader(handle=_MemStereoHandle(stereo))
    vad = _FreqVad()
    stats: dict = {}
    out = route_segment_audio(sig, reader, 0, 16000, vad, stats)
    assert out is sig
    assert vad.calls == 0
    assert "stereo_routed_segments" not in stats


def test_vad_picks_quiet_speech_ear_over_loud_water_noise_ear():
    sr = 16000
    t = np.arange(sr) / sr
    # L: 大声 900Hz 噪声；R: 轻声 220Hz 人声
    left = (0.40 * np.sin(2 * np.pi * 900 * t)).astype(np.float32)
    right = (0.05 * np.sin(2 * np.pi * 220 * t)).astype(np.float32)
    stereo = np.stack([left, right], axis=1)
    mono = (left + right) * 0.5
    reader = StereoTrackReader(handle=_MemStereoHandle(stereo))
    vad = _FreqVad()
    stats: dict = {}

    out = route_segment_audio(mono, reader, 0, sr, vad, stats, enable_loudnorm=True)
    assert np.allclose(out, right)
    assert stats["stereo_routed_segments"] == {"L": 0, "R": 1, "total": 1}


def test_dual_speakers_both_ears_keeps_mono_mix():
    sr = 16000
    t = np.arange(sr) / sr
    left = (0.20 * np.sin(2 * np.pi * 220 * t)).astype(np.float32)
    right = (0.20 * np.sin(2 * np.pi * 280 * t)).astype(np.float32)
    stereo = np.stack([left, right], axis=1)
    mono = (left + right) * 0.5
    reader = StereoTrackReader(handle=_MemStereoHandle(stereo))
    vad = _FreqVad()
    stats: dict = {}

    out = route_segment_audio(mono, reader, 0, sr, vad, stats)
    assert out is mono
    assert "stereo_routed_segments" not in stats


def test_slice_clamping_and_disabled_reader():
    sr = 16000
    stereo = np.zeros((sr, 2), dtype=np.float32)
    reader = StereoTrackReader(handle=_MemStereoHandle(stereo))
    assert reader.read_slice(sr + 100, sr + 500) is None
    assert reader.read_slice(-100, 100).shape == (100, 2)

    noop = open_stereo_reader(None, enabled=True)
    assert not noop.active
    disabled = open_stereo_reader("/nonexistent.mp4", enabled=False)
    assert not disabled.active
