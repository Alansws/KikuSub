"""音频片段导出（核对台「导出音频片段」，2026-12-08）。

两段：`core.audio_clip` 的纯参数（夹边界、默认留白、文件名、冲突编号）与真实
ffmpeg 抽取（时长 / 采样率 / 声道 / 无音轨 / 越界 / 半成品清理）。后者用 lavfi
直接合成一段 8 秒 48kHz 立体声，不依赖仓库里的测试片源。
"""

from __future__ import annotations

import subprocess
import wave
from pathlib import Path

import pytest

pytest.importorskip("fastapi")

from core.audio_clip import (  # noqa: E402
    DEFAULT_PAD_S,
    AudioClipError,
    clamp_pad,
    clip_filename,
    plan_clip_range,
    unique_target,
)


def _ffmpeg_available() -> bool:
    from core.paths import ffmpeg_bin, ffprobe_bin

    try:
        subprocess.run([ffmpeg_bin(), "-version"], capture_output=True, check=True)
        subprocess.run([ffprobe_bin(), "-version"], capture_output=True, check=True)
        return True
    except Exception:  # noqa: BLE001
        return False


# ---------------------------------------------------------------------------
# 纯参数
# ---------------------------------------------------------------------------


def test_default_pad_is_half_second():
    assert DEFAULT_PAD_S == 0.5
    assert clamp_pad(None) == 0.5
    assert clamp_pad(-3) == 0.0
    assert clamp_pad(99) == 5.0
    assert clamp_pad("bad") == 0.5
    assert clamp_pad(float("nan")) == 0.5


def test_plan_clip_range_applies_pad_and_clamps_to_media():
    clip = plan_clip_range(10.0, 12.0, 60.0, pad=0.5)
    assert (clip.start, clip.end) == (9.5, 12.5)
    assert clip.duration == 3.0
    assert clip.pad == 0.5
    # 片头：留白不能变成负起点
    head = plan_clip_range(0.1, 1.0, 60.0, pad=0.5)
    assert head.start == 0.0
    # 片尾：留白不能超过媒体时长
    tail = plan_clip_range(59.5, 60.0, 60.0, pad=0.5)
    assert tail.end == 60.0
    # pad=0 就是原样
    raw = plan_clip_range(3.0, 4.0, 60.0, pad=0)
    assert (raw.start, raw.end) == (3.0, 4.0)


@pytest.mark.parametrize(
    "start,end,duration,pad",
    [
        (-1.0, 2.0, 60.0, 0.5),  # 负起点
        (5.0, 5.0, 60.0, 0.5),  # 空区间
        (6.0, 5.0, 60.0, 0.5),  # 反向
        (1.0, 61.0, 60.0, 0.5),  # 越界
        (1.0, 1.0 + 0.01, 60.0, 0),  # 太短
        (0.0, 1.0, 0.0, 0.5),  # 没有时长
    ],
)
def test_plan_clip_range_rejects_bad_input(start, end, duration, pad):
    with pytest.raises(AudioClipError):
        plan_clip_range(start, end, duration, pad=pad)


def test_clip_filename_is_readable_and_safe():
    name = clip_filename("测试用_言叶之庭.mkv", 119, 3.48, 5.12)
    assert name == "测试用_言叶之庭.mkv - #0120 00m03.480s-00m05.120s.wav"
    # 路径分隔符与冒号被替换，不会在别的文件系统上炸
    assert "/" not in name and ":" not in name and "\\" not in name
    # 超长片名截断
    long_name = clip_filename("x" * 300, 0, 0, 1.0)
    assert len(Path(long_name).name) < 200
    assert clip_filename("", 0, 0, 1.0).startswith("clip - #0001")


def test_unique_target_never_overwrites(tmp_path):
    target = tmp_path / "a.wav"
    assert unique_target(target) == target
    target.write_bytes(b"x")
    assert unique_target(target).name == "a (2).wav"
    (tmp_path / "a (2).wav").write_bytes(b"x")
    assert unique_target(target).name == "a (3).wav"


# ---------------------------------------------------------------------------
# 真实 ffmpeg 抽取
# ---------------------------------------------------------------------------

pytestmark_ffmpeg = [
    pytest.mark.needs_ffmpeg,
    pytest.mark.skipif(not _ffmpeg_available(), reason="需要 ffmpeg/ffprobe"),
]

SOURCE_S = 8.0
SOURCE_RATE = 48000
SOURCE_CH = 2


@pytest.fixture()
def source(tmp_path: Path) -> Path:
    """8 秒 48kHz 立体声 m4a：用来核对「保留源采样率 / 声道」。"""
    path = tmp_path / "src.m4a"
    subprocess.run(
        [
            "ffmpeg", "-hide_banner", "-loglevel", "error", "-y",
            "-f", "lavfi", "-i", f"sine=frequency=440:sample_rate={SOURCE_RATE}:duration={SOURCE_S}",
            "-ac", str(SOURCE_CH), "-c:a", "aac", str(path),
        ],
        check=True,
    )
    return path


@pytest.mark.needs_ffmpeg
@pytest.mark.skipif(not _ffmpeg_available(), reason="需要 ffmpeg/ffprobe")
def test_extract_wav_keeps_source_rate_and_channels(source: Path, tmp_path: Path):
    from core.audio_clip import extract_wav

    clip = plan_clip_range(2.0, 4.0, SOURCE_S, pad=0.5)
    target = tmp_path / "out.wav"
    written = extract_wav(source, target, clip)
    assert written == target and target.is_file()
    with wave.open(str(target), "rb") as fh:
        assert fh.getframerate() == SOURCE_RATE
        assert fh.getnchannels() == SOURCE_CH
        assert fh.getsampwidth() == 2  # pcm_s16le
        duration = fh.getnframes() / fh.getframerate()
    # 2 → 4 秒 + 前后 0.5 = 3 秒（允许编码器首尾各差几十毫秒）
    assert abs(duration - 3.0) < 0.1
    # 没有留下 .part.wav 半成品
    assert not list(tmp_path.glob("*.part.wav"))


@pytest.mark.needs_ffmpeg
@pytest.mark.skipif(not _ffmpeg_available(), reason="需要 ffmpeg/ffprobe")
def test_extract_wav_clamps_at_media_edges(source: Path, tmp_path: Path):
    from core.audio_clip import extract_wav

    head = plan_clip_range(0.2, 1.0, SOURCE_S, pad=0.5)
    assert head.start == 0.0
    written = extract_wav(source, tmp_path / "head.wav", head)
    with wave.open(str(written), "rb") as fh:
        duration = fh.getnframes() / fh.getframerate()
    assert abs(duration - 1.5) < 0.1  # 0 → 1.5s


@pytest.mark.needs_ffmpeg
@pytest.mark.skipif(not _ffmpeg_available(), reason="需要 ffmpeg/ffprobe")
def test_extract_wav_without_audio_track_reports_readable_error(tmp_path: Path):
    from core.audio_clip import extract_wav

    silent_video = tmp_path / "noaudio.mp4"
    subprocess.run(
        [
            "ffmpeg", "-hide_banner", "-loglevel", "error", "-y",
            "-f", "lavfi", "-i", "color=c=black:size=160x90:rate=10:duration=3",
            "-pix_fmt", "yuv420p", "-c:v", "libx264", "-preset", "ultrafast",
            str(silent_video),
        ],
        check=True,
    )
    clip = plan_clip_range(0.5, 1.5, 3.0, pad=0.2)
    target = tmp_path / "nope.wav"
    with pytest.raises(AudioClipError) as exc:
        extract_wav(silent_video, target, clip)
    assert "没有音轨" in str(exc.value)
    assert not target.exists()
    assert not list(tmp_path.glob("*.part.wav"))


# ---------------------------------------------------------------------------
# HTTP 路由
# ---------------------------------------------------------------------------

from fastapi.testclient import TestClient  # noqa: E402

from server.app import create_app  # noqa: E402
from server.config import ServerConfig  # noqa: E402

TOKEN = "clip-token"
AUTH = {"Authorization": f"Bearer {TOKEN}"}


def _client(tmp_path: Path) -> TestClient:
    return TestClient(
        create_app(
            ServerConfig(token=TOKEN, output_dir=tmp_path, settings_path=tmp_path / "settings.json")
        )
    )


@pytest.mark.needs_ffmpeg
@pytest.mark.skipif(not _ffmpeg_available(), reason="需要 ffmpeg/ffprobe")
def test_audio_clip_route_writes_into_save_dialog_path(source: Path, tmp_path: Path):
    client = _client(tmp_path)
    media = client.post("/api/media", headers=AUTH, json={"path": str(source)}).json()
    client.post("/api/session/bind", headers=AUTH, json={"media_id": media["id"]})
    client.post(
        "/api/cues",
        headers=AUTH,
        json={"cues": [{"start": 2.0, "end": 3.0, "text": "这句"}], "label": "测试"},
    )

    plan = client.post(
        "/api/audio-clip/plan",
        headers=AUTH,
        json={"start": 2.0, "end": 3.0, "pad": 0.5},
    ).json()
    assert plan["has_audio"] is True
    assert plan["start"] == 1.5 and plan["end"] == 3.5
    assert plan["filename"].endswith(".wav") and "#0001" in plan["filename"]

    target = tmp_path / "saved" / "my-clip.wav"
    resp = client.post(
        "/api/audio-clip",
        headers=AUTH,
        json={"start": 2.0, "end": 3.0, "pad": 0.5, "path": str(target)},
    )
    assert resp.status_code == 200, resp.text
    body = resp.json()
    assert body["path"] == str(target)
    assert target.is_file()
    with wave.open(str(target), "rb") as fh:
        assert fh.getframerate() == SOURCE_RATE
        assert fh.getnchannels() == SOURCE_CH

    # 同一个目标再导一次：自动编号，绝不覆盖
    again = client.post(
        "/api/audio-clip",
        headers=AUTH,
        json={"start": 2.0, "end": 3.0, "pad": 0.5, "path": str(target)},
    ).json()
    assert again["path"] != str(target)
    assert Path(again["path"]).is_file()


@pytest.mark.needs_ffmpeg
@pytest.mark.skipif(not _ffmpeg_available(), reason="需要 ffmpeg/ffprobe")
def test_audio_clip_route_rejects_out_of_range(source: Path, tmp_path: Path):
    client = _client(tmp_path)
    media = client.post("/api/media", headers=AUTH, json={"path": str(source)}).json()
    client.post("/api/session/bind", headers=AUTH, json={"media_id": media["id"]})
    resp = client.post(
        "/api/audio-clip",
        headers=AUTH,
        json={"start": 5.0, "end": 99.0, "pad": 0.5, "path": str(tmp_path / "x.wav")},
    )
    assert resp.status_code == 422
    assert "超出媒体时长" in resp.json()["detail"]
    assert not list(tmp_path.glob("*.part.wav"))


@pytest.mark.needs_ffmpeg
@pytest.mark.skipif(not _ffmpeg_available(), reason="需要 ffmpeg/ffprobe")
def test_audio_clip_route_defaults_into_output_dir(source: Path, tmp_path: Path):
    """没给 path 时落在运行数据目录的 clips/ 下，而不是隐藏缓存。"""
    client = _client(tmp_path)
    media = client.post("/api/media", headers=AUTH, json={"path": str(source)}).json()
    client.post("/api/session/bind", headers=AUTH, json={"media_id": media["id"]})
    body = client.post(
        "/api/audio-clip", headers=AUTH, json={"start": 0.5, "end": 1.5, "pad": 0.0}
    ).json()
    written = Path(body["path"])
    assert written.is_file()
    assert written.parent == tmp_path / "clips"
    assert written.suffix == ".wav"


def test_audio_clip_route_without_media_is_conflict(tmp_path: Path):
    client = _client(tmp_path)
    resp = client.post("/api/audio-clip", headers=AUTH, json={"start": 0, "end": 1})
    assert resp.status_code == 409


# ---------------------------------------------------------------------------
# 急救候选的默认文件名（2026-12-10）
# ---------------------------------------------------------------------------


def test_rescue_filename_uses_label_instead_of_cue_number():
    from core.audio_clip import rescue_filename

    name = rescue_filename("测试用_言叶之庭.mkv", 3.48, 5.12, "候选L")
    # 急救候选不一定对应现有稿里的某一句，所以用短标签而不是「#第几句」。
    assert name == "测试用_言叶之庭.mkv - 候选L 00m03.480s-00m05.120s.wav"


def test_rescue_filename_falls_back_to_default_label():
    from core.audio_clip import rescue_filename

    assert rescue_filename("片名", 0, 1, "").startswith("片名 - 候选 ")
    # 片名里的路径分隔符同样被替换
    assert "/" not in rescue_filename("a/b", 0, 1, "原始")


def test_extract_wav_variants_split_lr_and_mono_with_normalize(tmp_path: Path, monkeypatch):
    from core import audio_clip

    src = tmp_path / "ep.mkv"
    src.write_bytes(b"fake-media")
    clip = audio_clip.ClipRange(start=1.0, end=2.5, pad=0.0)
    calls: list[list[str]] = []

    monkeypatch.setattr(audio_clip, "probe_audio_stream", lambda _p: True)

    def fake_run(cmd, **_kwargs):
        calls.append(list(cmd))
        part = Path(cmd[-1])
        part.write_bytes(b"RIFF" + b"\x00" * 64)
        return type("Proc", (), {"returncode": 0, "stderr": ""})()

    monkeypatch.setattr(audio_clip, "run_command", fake_run)

    # 立体声：产出 _L.wav 与 _R.wav 并附带 dynaudnorm
    monkeypatch.setattr(audio_clip, "probe_audio_channels", lambda _p: 2)
    out_stereo = audio_clip.extract_wav_variants(
        src, clip, tmp_path / "out", "seg", split_lr=True, normalize=True
    )
    assert [p.name for p in out_stereo] == ["seg_L.wav", "seg_R.wav"]
    assert all(p.is_file() for p in out_stereo)
    assert "pan=mono|c0=c0,dynaudnorm=" in " ".join(calls[0])
    assert "pan=mono|c0=c1,dynaudnorm=" in " ".join(calls[1])

    # 单声道：产出 _M.wav
    calls.clear()
    monkeypatch.setattr(audio_clip, "probe_audio_channels", lambda _p: 1)
    out_mono = audio_clip.extract_wav_variants(
        src, clip, tmp_path / "out", "seg_m", split_lr=True, normalize=False
    )
    assert [p.name for p in out_mono] == ["seg_m_M.wav"]
    assert "pan=mono|c0=c0" in " ".join(calls[0])
    assert "dynaudnorm=" not in " ".join(calls[0])


def test_analyze_stereo_divergence_modes():
    import numpy as np
    from core.audio_clip import analyze_stereo_divergence

    sr = 16000
    t = np.linspace(0, 2.0, sr * 2, endpoint=False, dtype=np.float32)

    # 1. 居中相同 L == R
    sig = 0.25 * np.sin(2 * np.pi * 440.0 * t)
    centered = np.stack([sig, sig], axis=1)
    res_centered = analyze_stereo_divergence(centered, sr)
    assert res_centered.needs_split is False
    assert res_centered.reason == "centered"
    assert res_centered.corr > 0.99
    assert res_centered.db_diff < 0.01

    # 2. 模拟 KU100 轻微相位/电平差（corr ≈ 0.70, db_diff ≈ 2.5 dB）
    rng = np.random.default_rng(42)
    base = 0.2 * rng.standard_normal(sr * 2).astype(np.float32)
    indep = 0.2 * rng.standard_normal(sr * 2).astype(np.float32)
    ku_l = base
    ku_r = 0.75 * (0.7 * base + 0.714 * indep)
    res_ku = analyze_stereo_divergence(np.stack([ku_l, ku_r], axis=1), sr)
    assert 0.55 <= res_ku.corr <= 0.85
    assert 1.5 <= res_ku.db_diff <= 4.0
    assert res_ku.needs_split is False
    assert res_ku.reason == "centered"

    # 3. 单耳偏置（db_diff >= 6 dB）
    ear_whisper = np.stack([sig, 0.1 * sig], axis=1)
    res_imbalance = analyze_stereo_divergence(ear_whisper, sr)
    assert res_imbalance.needs_split is True
    assert res_imbalance.reason == "level_imbalance"
    assert res_imbalance.db_diff >= 6.0

    # 4. 前半纯左耳（R=0）后半纯右耳（L=0）：块内不触发 ZeroDivisionError 且命中 block_panning
    half = sr
    pan_l = np.concatenate([sig[:half], np.zeros(half, dtype=np.float32)])
    pan_r = np.concatenate([np.zeros(half, dtype=np.float32), sig[:half]])
    res_pan = analyze_stereo_divergence(np.stack([pan_l, pan_r], axis=1), sr)
    assert res_pan.needs_split is True
    assert res_pan.reason == "block_panning"
    assert res_pan.panned_ratio >= 0.20

    # 5. 双人独立低相关（corr < 0.45）
    s1 = 0.2 * rng.standard_normal(sr * 2).astype(np.float32)
    s2 = 0.2 * rng.standard_normal(sr * 2).astype(np.float32)
    res_low_corr = analyze_stereo_divergence(np.stack([s1, s2], axis=1), sr)
    assert res_low_corr.needs_split is True
    assert res_low_corr.reason == "low_correlation"
    assert res_low_corr.corr < 0.45

    # 6. 全静音与单声道数组
    res_silence = analyze_stereo_divergence(np.zeros((sr, 2), dtype=np.float32), sr)
    assert res_silence.needs_split is False
    assert res_silence.reason == "silence"

    res_mono_1d = analyze_stereo_divergence(np.zeros((sr,), dtype=np.float32), sr)
    assert res_mono_1d.needs_split is False
    assert res_mono_1d.reason == "mono_input"

    res_mono_2d = analyze_stereo_divergence(np.zeros((sr, 1), dtype=np.float32), sr)
    assert res_mono_2d.needs_split is False
    assert res_mono_2d.reason == "mono_input"


def test_extract_wav_variants_channel_mode_auto_mono_lr_and_fallback(tmp_path: Path, monkeypatch):
    import pytest
    from core import audio_clip

    src = tmp_path / "ep.mkv"
    src.write_bytes(b"fake-media")
    clip = audio_clip.ClipRange(start=1.0, end=2.5, pad=0.0)
    calls: list[list[str]] = []

    monkeypatch.setattr(audio_clip, "probe_audio_stream", lambda _p: True)

    def fake_run(cmd, **_kwargs):
        calls.append(list(cmd))
        part = Path(cmd[-1])
        part.write_bytes(b"RIFF" + b"\x00" * 64)
        return type("Proc", (), {"returncode": 0, "stderr": ""})()

    monkeypatch.setattr(audio_clip, "run_command", fake_run)

    # 1. channel_mode="auto" + 居中立体声 -> 仅产出 1 个 _M.wav 且含 0.5*c0+0.5*c1
    monkeypatch.setattr(audio_clip, "probe_audio_channels", lambda _p: 2)
    monkeypatch.setattr(
        audio_clip,
        "probe_clip_stereo_divergence",
        lambda *_a, **_kw: audio_clip.StereoAnalysis(
            needs_split=False, corr=0.85, db_diff=0.5, panned_ratio=0.0, reason="centered"
        ),
    )
    out_auto_m = audio_clip.extract_wav_variants(
        src, clip, tmp_path / "out1", "seg", channel_mode="auto", normalize=True
    )
    assert [p.name for p in out_auto_m] == ["seg_M.wav"]
    assert "pan=mono|c0=0.5*c0+0.5*c1" in " ".join(calls[-1])

    # 2. channel_mode="auto" + 5.1 声道 + needs_split=False -> 走 aformat=channel_layouts=mono
    calls.clear()
    monkeypatch.setattr(audio_clip, "probe_audio_channels", lambda _p: 6)
    out_auto_51 = audio_clip.extract_wav_variants(
        src, clip, tmp_path / "out2", "seg51", channel_mode="auto", normalize=True
    )
    assert [p.name for p in out_auto_51] == ["seg51_M.wav"]
    assert "aformat=channel_layouts=mono" in " ".join(calls[-1])

    # 3. channel_mode="auto" + needs_split=True -> 产出 _L.wav + _R.wav
    calls.clear()
    monkeypatch.setattr(audio_clip, "probe_audio_channels", lambda _p: 2)
    monkeypatch.setattr(
        audio_clip,
        "probe_clip_stereo_divergence",
        lambda *_a, **_kw: audio_clip.StereoAnalysis(
            needs_split=True, corr=0.15, db_diff=8.0, panned_ratio=0.5, reason="level_imbalance"
        ),
    )
    out_auto_lr = audio_clip.extract_wav_variants(
        src, clip, tmp_path / "out3", "seg_lr", channel_mode="auto", normalize=True
    )
    assert [p.name for p in out_auto_lr] == ["seg_lr_L.wav", "seg_lr_R.wav"]

    # 4. channel_mode="mono" / "lr" 不调用探针
    def _must_not_probe(*_a, **_kw):
        raise AssertionError("probe_clip_stereo_divergence should not be called")

    monkeypatch.setattr(audio_clip, "probe_clip_stereo_divergence", _must_not_probe)
    out_force_m = audio_clip.extract_wav_variants(
        src, clip, tmp_path / "out4", "force_m", channel_mode="mono", normalize=True
    )
    assert [p.name for p in out_force_m] == ["force_m_M.wav"]

    out_force_lr = audio_clip.extract_wav_variants(
        src, clip, tmp_path / "out5", "force_lr", channel_mode="lr", normalize=True
    )
    assert [p.name for p in out_force_lr] == ["force_lr_L.wav", "force_lr_R.wav"]

    # 5. 假 WAV 触发 wave.Error -> probe_clip_stereo_divergence 安全回退 needs_split=True 产出 2 个文件
    monkeypatch.undo()
    monkeypatch.setattr(audio_clip, "probe_audio_stream", lambda _p: True)
    monkeypatch.setattr(audio_clip, "probe_audio_channels", lambda _p: 2)
    monkeypatch.setattr(audio_clip, "run_command", fake_run)
    out_fallback = audio_clip.extract_wav_variants(
        src, clip, tmp_path / "out6", "fb", channel_mode="auto", normalize=True
    )
    assert [p.name for p in out_fallback] == ["fb_L.wav", "fb_R.wav"]

    # 6. 非法 channel_mode -> 入口即抛 AudioClipError（不调用 probe_audio_stream）
    monkeypatch.setattr(
        audio_clip,
        "probe_audio_stream",
        lambda _p: (_ for _ in ()).throw(AssertionError("should not probe stream")),
    )
    with pytest.raises(audio_clip.AudioClipError):
        audio_clip.extract_wav_variants(
            src, clip, tmp_path / "out7", "bad", channel_mode="quad"
        )


@pytest.mark.needs_ffmpeg
@pytest.mark.skipif(not _ffmpeg_available(), reason="需要 ffmpeg/ffprobe")
def test_extract_wav_variants_mp3_and_16k_wav(source: Path, tmp_path: Path):
    from core.audio_clip import AGENT_WAV_SAMPLE_RATE, extract_wav_variants

    clip = plan_clip_range(1.0, 6.0, SOURCE_S, pad=0.0)
    wav_48k = extract_wav_variants(
        source, clip, tmp_path / "wav48", "s", channel_mode="mono", audio_format="wav"
    )[0]
    wav_16k = extract_wav_variants(
        source,
        clip,
        tmp_path / "wav16",
        "s",
        channel_mode="mono",
        audio_format="wav",
        sample_rate=AGENT_WAV_SAMPLE_RATE,
    )[0]
    mp3_file = extract_wav_variants(
        source, clip, tmp_path / "mp3", "s", channel_mode="mono", audio_format="mp3"
    )[0]

    assert wav_16k.suffix == ".wav"
    assert mp3_file.suffix == ".mp3"
    assert mp3_file.is_file() and mp3_file.stat().st_size > 1000
    with wave.open(str(wav_16k), "rb") as fh:
        assert fh.getframerate() == 16000
        assert fh.getnchannels() == 1
    # 48kbps MP3 应远小于 48kHz WAV（至少 10 倍以上压缩）
    assert wav_48k.stat().st_size > mp3_file.stat().st_size * 10


def test_extract_wav_variants_mp3_falls_back_to_16k_wav_when_lame_missing(
    tmp_path: Path, monkeypatch
):
    from core import audio_clip

    src = tmp_path / "ep.mkv"
    src.write_bytes(b"fake-media")
    clip = audio_clip.ClipRange(start=0.0, end=2.0, pad=0.0)
    calls: list[list[str]] = []

    monkeypatch.setattr(audio_clip, "probe_audio_stream", lambda _p: True)
    monkeypatch.setattr(audio_clip, "probe_audio_channels", lambda _p: 1)

    def fake_run(cmd, **_kwargs):
        calls.append(list(cmd))
        if "libmp3lame" in cmd:
            return type("Proc", (), {"returncode": 1, "stderr": "Unknown encoder 'libmp3lame'"})()
        Path(cmd[-1]).write_bytes(b"RIFF" + b"\x00" * 64)
        return type("Proc", (), {"returncode": 0, "stderr": ""})()

    monkeypatch.setattr(audio_clip, "run_command", fake_run)
    outs = audio_clip.extract_wav_variants(
        src, clip, tmp_path / "fb", "seg", channel_mode="mono", audio_format="mp3"
    )
    assert len(outs) == 1
    assert outs[0].name == "seg_M.wav"
    assert outs[0].is_file()
    assert len(calls) == 2
    assert "-ar" in calls[1] and "16000" in calls[1]


def test_extract_wav_variants_side_channel_and_mono_fallback(tmp_path: Path, monkeypatch):
    from core import audio_clip

    src = tmp_path / "ep.mkv"
    src.write_bytes(b"fake-media")
    clip = audio_clip.ClipRange(start=1.0, end=3.0, pad=0.0)
    calls: list[list[str]] = []

    monkeypatch.setattr(audio_clip, "probe_audio_stream", lambda _p: True)

    def _must_not_probe(*_a, **_kw):
        raise AssertionError("side 模式不应调用立体声分歧探针")

    monkeypatch.setattr(audio_clip, "probe_clip_stereo_divergence", _must_not_probe)

    def fake_run(cmd, **_kwargs):
        calls.append(list(cmd))
        part = Path(cmd[-1])
        part.write_bytes(b"RIFF" + b"\x00" * 64)
        return type("Proc", (), {"returncode": 0, "stderr": ""})()

    monkeypatch.setattr(audio_clip, "run_command", fake_run)

    # 1. 立体声源 + side -> 输出 _S.wav 且含 pan=mono|c0=0.5*c0-0.5*c1 + dynaudnorm
    monkeypatch.setattr(audio_clip, "probe_audio_channels", lambda _p: 2)
    out_side = audio_clip.extract_wav_variants(
        src, clip, tmp_path / "out_s", "seg", channel_mode="side", normalize=True
    )
    assert [p.name for p in out_side] == ["seg_S.wav"]
    assert audio_clip.infer_output_channel_mode(out_side) == "side"
    assert "pan=mono|c0=0.5*c0-0.5*c1,dynaudnorm=" in " ".join(calls[-1])

    # 2. 同名编号文件 seg_S (2).wav 仍能正确识别为 side
    assert audio_clip.infer_output_channel_mode([tmp_path / "seg_S (2).wav"]) == "side"

    # 3. 单声道源（或显式传入 source_channels=1 覆写 Demucs 2ch 输出）-> 优雅退回 _M.wav
    calls.clear()
    out_mono_override = audio_clip.extract_wav_variants(
        src,
        clip,
        tmp_path / "out_m",
        "seg_m",
        channel_mode="side",
        normalize=True,
        source_channels=1,
    )
    assert [p.name for p in out_mono_override] == ["seg_m_M.wav"]
    assert audio_clip.infer_output_channel_mode(out_mono_override) == "mono"
    assert "pan=mono|c0=c0,dynaudnorm=" in " ".join(calls[-1])


@pytest.mark.needs_ffmpeg
@pytest.mark.skipif(not _ffmpeg_available(), reason="需要 ffmpeg/ffprobe")
def test_extract_wav_variants_side_cancels_center_signal_and_audio_clip_route(tmp_path: Path):
    import numpy as np
    from core.audio_clip import extract_wav_variants

    # 合成 2s 立体声：中央 440Hz（L=R）+ 左声道独有 880Hz（模拟旁白压背景对话）
    sr = 16000
    t = np.linspace(0, 2.0, sr * 2, endpoint=False, dtype=np.float64)
    center = 0.5 * np.sin(2 * np.pi * 440.0 * t)
    side_only = 0.2 * np.sin(2 * np.pi * 880.0 * t)
    left = np.clip(center + side_only, -1.0, 1.0)
    right = np.clip(center, -1.0, 1.0)
    pcm = (np.stack([left, right], axis=1) * 32767.0).astype("<i2")

    stereo_wav = tmp_path / "center_plus_side.wav"
    with wave.open(str(stereo_wav), "wb") as wf:
        wf.setnchannels(2)
        wf.setsampwidth(2)
        wf.setframerate(sr)
        wf.writeframes(pcm.tobytes())

    clip = plan_clip_range(0.2, 1.8, 2.0, pad=0.0)
    outs = extract_wav_variants(
        stereo_wav, clip, tmp_path / "s_out", "demo", channel_mode="side", normalize=False
    )
    assert len(outs) == 1 and outs[0].name == "demo_S.wav"

    with wave.open(str(outs[0]), "rb") as wf:
        assert wf.getnchannels() == 1
        data = np.frombuffer(wf.readframes(wf.getnframes()), dtype="<i2").astype(np.float64) / 32768.0
    # FFT 检验：440Hz 中央信号被大幅抵消，880Hz 偏置信号成为主峰
    freqs = np.fft.rfftfreq(len(data), d=1.0 / sr)
    mag = np.abs(np.fft.rfft(data))
    mag_440 = float(mag[np.argmin(np.abs(freqs - 440.0))])
    mag_880 = float(mag[np.argmin(np.abs(freqs - 880.0))])
    assert mag_880 > mag_440 * 20.0

    # 路由层检验：/api/audio-clip 传 channels="side" 正常返回 channel_mode="side"
    client = _client(tmp_path)
    media = client.post("/api/media", headers=AUTH, json={"path": str(stereo_wav)}).json()
    client.post("/api/session/bind", headers=AUTH, json={"media_id": media["id"]})
    resp = client.post(
        "/api/audio-clip",
        headers=AUTH,
        json={"start": 0.2, "end": 1.8, "pad": 0.0, "channels": "side", "format": "mp3"},
    )
    assert resp.status_code == 200, resp.text
    body = resp.json()
    assert body["channel_mode"] == "side"
    assert "channel_fallback" not in body
    assert Path(body["path"]).stem.endswith("_S")

    # 单声道源通过 /api/audio-clip 请求 channels="side" -> 安全退回 mono + channel_fallback
    mono_wav = tmp_path / "mono_only.wav"
    with wave.open(str(mono_wav), "wb") as wf:
        wf.setnchannels(1)
        wf.setsampwidth(2)
        wf.setframerate(sr)
        wf.writeframes((center * 32767.0).astype("<i2").tobytes())
    media_m = client.post("/api/media", headers=AUTH, json={"path": str(mono_wav)}).json()
    client.post("/api/session/bind", headers=AUTH, json={"media_id": media_m["id"]})
    resp_m = client.post(
        "/api/audio-clip",
        headers=AUTH,
        json={"start": 0.2, "end": 1.8, "pad": 0.0, "channels": "side"},
    )
    assert resp_m.status_code == 200, resp_m.text
    body_m = resp_m.json()
    assert body_m["channel_mode"] == "mono"
    assert body_m["channel_fallback"] == "mono_source"
    assert Path(body_m["path"]).stem.endswith("_M")
