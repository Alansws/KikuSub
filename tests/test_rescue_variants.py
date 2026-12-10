"""急救纯函数单测：立体声取窗 / 候选配方 / 局部电平归一化 / 令牌层。

三段：

1. `core.rescue.variants`（纯 numpy，零 IO，无需 ffmpeg）；
2. `core.rescue.stereo` 的取音（用 lavfi 合成片源，`needs_ffmpeg`）；
3. `core.rescue.store` 的令牌 / 原子写 / 清理（临时目录，无需 ffmpeg）。

方案见 `outputs/eval/rescue/screenshot-5-r1/reports/PLAN-rescue-p0.md` 的 P1。
"""

from __future__ import annotations

import subprocess
import wave
from pathlib import Path

import numpy as np
import pytest

pytest.importorskip("torch")

from core.rescue import store, variants  # noqa: E402


def _ffmpeg_available() -> bool:
    from core.paths import ffmpeg_bin, ffprobe_bin

    try:
        subprocess.run([ffmpeg_bin(), "-version"], capture_output=True, check=True)
        subprocess.run([ffprobe_bin(), "-version"], capture_output=True, check=True)
        return True
    except Exception:  # noqa: BLE001
        return False


def _stereo_pair(frames: int = 44100, sr: int = 44100) -> np.ndarray:
    """左 440Hz、右 880Hz，电平差 12dB —— 两路内容明确不同。"""
    t = np.arange(frames, dtype=np.float32) / float(sr)
    left = 0.5 * np.sin(2 * np.pi * 440.0 * t)
    right = 0.125 * np.sin(2 * np.pi * 880.0 * t)
    return np.stack([left, right], axis=1).astype(np.float32)


# ---------------------------------------------------------------------------
# variants：声道拆分
# ---------------------------------------------------------------------------


def test_channels_splits_l_r_and_mean():
    data = _stereo_pair(1000, 1000)
    split = variants.channels(data)
    assert set(split) == {"L", "R", "M"}
    assert np.allclose(split["L"], data[:, 0])
    assert np.allclose(split["R"], data[:, 1])
    assert np.allclose(split["M"], (data[:, 0] + data[:, 1]) * 0.5)


def test_channels_accepts_1d_and_single_column():
    mono = np.linspace(-0.5, 0.5, 256, dtype=np.float32)
    for shaped in (mono, mono.reshape(-1, 1)):
        split = variants.channels(shaped)
        # 单声道源：三路内容相同，但必须是独立数组（上游会原地归一化）。
        assert np.allclose(split["L"], split["R"])
        assert np.allclose(split["L"], split["M"])


def test_is_effectively_mono_detects_duplicated_channels():
    data = _stereo_pair(512, 512)
    assert variants.is_effectively_mono(data) is False
    duplicated = np.stack([data[:, 0], data[:, 0]], axis=1)
    assert variants.is_effectively_mono(duplicated) is True
    assert variants.is_effectively_mono(data[:, 0]) is True
    assert variants.is_effectively_mono(np.zeros((0, 2), dtype=np.float32)) is True


# ---------------------------------------------------------------------------
# variants：峰值 / 局部归一化
# ---------------------------------------------------------------------------


def test_peak_normalize_hits_target_and_keeps_shape():
    data = np.array([-0.2, 0.1, 0.05], dtype=np.float32)
    out = variants.peak_normalize(data, target=0.85)
    assert out.shape == data.shape
    assert float(np.max(np.abs(out))) == pytest.approx(0.85, abs=1e-6)
    # 波形形状（各点相对比例）必须保住：归一化不是重新合成。
    assert np.allclose(out / out[0], data / data[0])


def test_peak_normalize_leaves_silence_alone():
    silent = np.zeros(128, dtype=np.float32)
    assert np.array_equal(variants.peak_normalize(silent), silent)


def test_peak_normalize_does_not_amplify_quiet_noise_into_hiss():
    tiny = np.full(64, 1e-7, dtype=np.float32)
    assert np.array_equal(variants.peak_normalize(tiny), tiny)


def test_local_normalize_lifts_quiet_block_without_touching_loud_block():
    """核心行为：一块很响 + 一块很小，局部归一化把小的一块提上来。

    这正是 S324 / S329 的形态——第二个人比第一个人低 20 dB。全局峰值归一化
    会被响的那一块锁死，小的一块永远提不上来。
    """
    sr = 16000
    block = sr // 2  # 0.5s
    loud = 0.9 * np.sin(np.linspace(0, 6.28, block)).astype(np.float32)
    quiet = 0.02 * np.sin(np.linspace(0, 6.28, block)).astype(np.float32)
    out = variants.local_normalize(np.concatenate([loud, quiet]), sr)

    loud_peak = float(np.max(np.abs(out[:block])))
    quiet_peak = float(np.max(np.abs(out[block:])))
    # 响的那块已经接近目标，增益约 1，不会被继续放大到超过限幅。
    assert loud_peak <= variants.LOCAL_CEILING + 1e-6
    # 小的一块被提起（0.02 → 0.85 需要 42 倍，上限 6 倍 → 约 0.12）。
    assert quiet_peak == pytest.approx(0.02 * variants.LOCAL_MAX_GAIN, abs=1e-4)
    assert quiet_peak > 0.02 * 3


def test_local_normalize_respects_max_gain_cap():
    sr = 16000
    quiet = np.full(sr, 1e-3, dtype=np.float32)
    out = variants.local_normalize(quiet, sr)
    # 1e-3 → 目标 0.85 需要 850 倍，被上限 6 倍截住。
    assert float(np.max(np.abs(out))) == pytest.approx(1e-3 * 6.0, abs=1e-5)


def test_local_normalize_never_clips():
    sr = 8000
    rng = np.random.default_rng(7)
    noisy = (rng.standard_normal(sr * 2) * 0.9).astype(np.float32)
    out = variants.local_normalize(noisy, sr)
    assert float(np.max(np.abs(out))) <= variants.LOCAL_CEILING + 1e-6


def test_local_normalize_leaves_silent_blocks_alone():
    sr = 16000
    block = sr // 2
    out = variants.local_normalize(np.zeros(block * 2, dtype=np.float32), sr)
    assert float(np.max(np.abs(out))) == 0.0


def test_local_normalize_preserves_length():
    sr = 44100
    data = _stereo_pair(sr, sr)[:, 0]
    assert variants.local_normalize(data, sr).shape == data.shape


def test_local_normalize_rejects_bad_rate():
    with pytest.raises(ValueError):
        variants.local_normalize(np.zeros(8, dtype=np.float32), 0)


# ---------------------------------------------------------------------------
# variants：重采样 / 低通
# ---------------------------------------------------------------------------


def test_resample_changes_length_proportionally():
    sr = 44100
    data = _stereo_pair(sr, sr)[:, 0]
    out = variants.resample(data, sr, 16000)
    assert abs(out.size - int(sr * 16000 / 44100)) <= 2
    assert out.dtype == np.float32


def test_resample_is_noop_at_same_rate():
    data = _stereo_pair(1000, 1000)[:, 0]
    assert np.array_equal(variants.resample(data, 16000, 16000), data)


def test_resample_attenuates_content_above_target_nyquist():
    """8kHz 以上的能量必须被低通掉，否则折叠回语音带会毁掉识别。

    构造 44.1k 下 14 kHz 的全幅正弦（目标 16k 的 Nyquist 只有 8 kHz）。抗混叠
    低通后输出应当接近零——若不做低通，它会在 16k 下折叠成 2 kHz、幅度仍是
    满幅，直接盖住真实人声。

    只看**内部**样本：滤波器按零延拓处理边界，测试信号在第 0 个样本处是突变的
    （真实音频不会这样），边界几千分之一秒的瞬态不属于本用例要测的东西。
    """
    sr = 44100
    t = np.arange(sr, dtype=np.float32) / float(sr)
    high = np.sin(2 * np.pi * 14000.0 * t).astype(np.float32)
    out = variants.resample(high, sr, 16000)
    interior = out[64:-64]
    assert interior.size > 1000
    # 输入峰值 1.0；通带内几乎无损时输出应当仍在 1.0 量级，这里必须低到 -40dB 以下。
    assert float(np.max(np.abs(interior))) < 1e-2
    assert float(np.sqrt(np.mean(interior.astype(np.float64) ** 2))) < 1e-3


def test_resample_keeps_speech_band_intact():
    """300Hz–3kHz 是人声主干，降采样不得把它削掉（低通截止点不许过低）。"""
    sr = 44100
    t = np.arange(sr, dtype=np.float32) / float(sr)
    speech = (0.5 * np.sin(2 * np.pi * 1200.0 * t)).astype(np.float32)
    out = variants.resample(speech, sr, 16000)
    assert float(np.max(np.abs(out))) == pytest.approx(0.5, abs=0.05)


def test_lowpass_keeps_length_and_low_frequencies():
    sr = 16000
    t = np.arange(sr, dtype=np.float32) / float(sr)
    low = np.sin(2 * np.pi * 300.0 * t).astype(np.float32)
    out = variants.lowpass(low, sr, 2000.0)
    assert out.shape == low.shape
    # 通带内几乎不衰减。
    assert float(np.max(np.abs(out))) == pytest.approx(1.0, abs=0.05)


def test_mix_for_asr_returns_16k_and_bounded():
    sr = 44100
    data = _stereo_pair(sr, sr)[:, 0]
    out = variants.mix_for_asr(data, sr, 16000)
    assert out.dtype == np.float32
    assert abs(out.size - int(sr * 16000 / 44100)) <= 2
    assert float(np.max(np.abs(out))) <= 1.0 + 1e-6


def test_mix_for_asr_does_not_re_normalize():
    """候选已经在配方里归一化过；这里再提增益会抹平「有处理 / 没处理」的差异。"""
    sr = 16000
    quiet = (0.1 * np.sin(np.linspace(0, 6.28, sr))).astype(np.float32)
    out = variants.mix_for_asr(quiet, sr, sr)
    assert float(np.max(np.abs(out))) == pytest.approx(0.1, abs=1e-3)


def test_candidate_order_is_fixed():
    """顺序固定：用户手选，程序不排序、不推荐（方案 §3 取消 select.py）。"""
    assert variants.CANDIDATE_ORDER == ("L", "R", "M_lvl", "M")


# ---------------------------------------------------------------------------
# store：令牌 / 原子写 / 清理
# ---------------------------------------------------------------------------


@pytest.fixture()
def rescue_root(tmp_path: Path, monkeypatch):
    from core import paths

    monkeypatch.setattr(paths, "OUTPUT_DIR", tmp_path, raising=False)
    return tmp_path


def test_token_shape_and_stability(rescue_root):
    token = store.token_for("a.mp4", 1.0, 2.0, "L")
    assert store.TOKEN_RE.match(token)
    assert token == store.token_for("a.mp4", 1.0, 2.0, "L")
    # 配方 / 区间 / 版本任一变化都必须换令牌，否则会命中旧配方的音频。
    assert token != store.token_for("a.mp4", 1.0, 2.0, "R")
    assert token != store.token_for("a.mp4", 1.001, 2.0, "L")
    assert token != store.token_for("a.mp4", 1.0, 2.0, "L", version=99)


def test_path_for_token_rejects_traversal(rescue_root):
    for bad in ("", "../../etc/passwd", "abc", "0" * 15, "0" * 17, "zzzzzzzzzzzzzzzz"):
        assert store.path_for_token(bad) is None
    assert store.path_for_token("0123456789abcdef") is None  # 形态对但文件不存在


def test_write_wav_is_atomic_and_reusable(rescue_root):
    data = _stereo_pair(1600, 16000)[:, 0]
    token = store.write_wav("m.mp4", 3.0, 4.0, "L", data, 16000)
    path = store.path_for_token(token)
    assert path is not None and path.is_file()
    assert path.parent == store.rescue_dir()
    # 不应残留任何 *.part.wav
    assert not list(store.rescue_dir().glob("*.part.wav"))
    # 第二次同参数直接命中，不重新写
    before = path.stat().st_mtime_ns
    assert store.write_wav("m.mp4", 3.0, 4.0, "L", data, 16000) == token
    assert path.stat().st_mtime_ns == before


def test_copy_into_copies_bytes(rescue_root, tmp_path):
    source = tmp_path / "base.wav"
    with wave.open(str(source), "wb") as handle:
        handle.setnchannels(1)
        handle.setsampwidth(2)
        handle.setframerate(16000)
        handle.writeframes(b"\x00\x01" * 800)
    token = store.copy_into("m.mp4", 0.0, 1.0, "baseline", source)
    target = store.path_for_token(token)
    assert target is not None
    assert target.read_bytes() == source.read_bytes()


def test_prune_removes_expired_files(rescue_root):
    import os
    import time

    data = _stereo_pair(800, 16000)[:, 0]
    token = store.write_wav("m.mp4", 0.0, 1.0, "L", data, 16000)
    path = store.path_for_token(token)
    assert path is not None
    old = time.time() - store.MAX_AGE_S - 60
    os.utime(path, (old, old))
    removed = store.prune()
    assert removed >= 1
    assert store.path_for_token(token) is None


def test_clear_all_empties_directory(rescue_root):
    data = _stereo_pair(800, 16000)[:, 0]
    token = store.write_wav("m.mp4", 0.0, 1.0, "M", data, 16000)
    assert store.path_for_token(token) is not None
    assert store.clear_all() >= 1
    assert store.path_for_token(token) is None
    # 目录不存在时也不能抛
    assert store.clear_all() == 0


# ---------------------------------------------------------------------------
# stereo：真实 ffmpeg 取音
# ---------------------------------------------------------------------------

SOURCE_RATE = 44100
SOURCE_S = 6.0


@pytest.fixture()
def stereo_source(tmp_path: Path) -> Path:
    path = tmp_path / "src.m4a"
    subprocess.run(
        [
            "ffmpeg", "-hide_banner", "-loglevel", "error", "-y",
            "-f", "lavfi", "-i", f"sine=frequency=440:sample_rate={SOURCE_RATE}:duration={SOURCE_S}",
            "-ac", "2", "-c:a", "aac", str(path),
        ],
        check=True,
    )
    return path


@pytest.mark.needs_ffmpeg
@pytest.mark.skipif(not _ffmpeg_available(), reason="需要 ffmpeg/ffprobe")
def test_extract_window_keeps_stereo_and_source_rate(stereo_source: Path, tmp_path: Path, rescue_root):
    from core.rescue import stereo

    out = tmp_path / "win.wav"
    stereo.extract_window(stereo_source, 1.0, 2.0, out)
    with wave.open(str(out), "rb") as handle:
        assert handle.getnchannels() == 2
        assert handle.getframerate() == SOURCE_RATE
        # AAC 是帧对齐的：`-ss` 落在帧中间时 ffmpeg 会就近对齐，差一帧（1024 样本）
        # 属于正常。这里只锁「大致是 1 秒」，不锁毫秒。
        assert handle.getnframes() == pytest.approx(SOURCE_RATE, rel=0.05)
    assert not list(tmp_path.glob("*.part.wav"))


@pytest.mark.needs_ffmpeg
@pytest.mark.skipif(not _ffmpeg_available(), reason="需要 ffmpeg/ffprobe")
def test_probe_reports_source_shape(stereo_source: Path):
    from core.rescue import stereo

    assert stereo.probe_audio_channels(stereo_source) == 2
    assert stereo.probe_sample_rate(stereo_source) == SOURCE_RATE


@pytest.mark.needs_ffmpeg
@pytest.mark.skipif(not _ffmpeg_available(), reason="需要 ffmpeg/ffprobe")
def test_extract_window_rejects_bad_range(stereo_source: Path, tmp_path: Path):
    from core.rescue import stereo

    with pytest.raises(stereo.RescueAudioError):
        stereo.extract_window(stereo_source, 2.0, 2.0, tmp_path / "x.wav")
    with pytest.raises(stereo.RescueAudioError):
        stereo.extract_window(stereo_source, 0.0, 0.01, tmp_path / "y.wav")
    with pytest.raises(stereo.RescueAudioError):
        stereo.extract_window(tmp_path / "nope.mkv", 0.0, 1.0, tmp_path / "z.wav")


@pytest.mark.needs_ffmpeg
@pytest.mark.skipif(not _ffmpeg_available(), reason="需要 ffmpeg/ffprobe")
def test_extract_window_mono_source_is_duplicated(tmp_path: Path, rescue_root):
    """单声道源照样解成两路（ffmpeg 复制），由 variants 判重后不出 L/R。"""
    from core.rescue import stereo

    mono = tmp_path / "mono.wav"
    subprocess.run(
        [
            "ffmpeg", "-hide_banner", "-loglevel", "error", "-y",
            "-f", "lavfi", "-i", "sine=frequency=300:sample_rate=16000:duration=3",
            "-ac", "1", "-c:a", "pcm_s16le", str(mono),
        ],
        check=True,
    )
    out = tmp_path / "mono_win.wav"
    stereo.extract_window(mono, 0.5, 1.5, out)
    import soundfile as sf

    data, sr = sf.read(str(out), dtype="float32", always_2d=True)
    assert data.shape[1] == 2
    assert sr == 16000
    assert variants.is_effectively_mono(data) is True
