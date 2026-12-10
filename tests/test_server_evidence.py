"""证据接口：单句电平 / 帧 / 音频 / 第二版对照（CLI 的只读证据来源）。"""

from __future__ import annotations

from pathlib import Path

import numpy as np
import pytest

pytest.importorskip("fastapi")
sf = pytest.importorskip("soundfile")

from fastapi.testclient import TestClient  # noqa: E402

from server.app import create_app  # noqa: E402
from server.config import ServerConfig  # noqa: E402

TOKEN = "evidence-token"
AUTH = {"Authorization": f"Bearer {TOKEN}"}
CUES = [
    {"start": 0.0, "end": 1.0, "text": "おはよう"},
    {"start": 2.0, "end": 3.0, "text": "今日は雨だ"},
]


def _tone(path: Path, value: float, *, rate: int = 16000, seconds: float = 4.0, channels: int = 1):
    data = np.full(int(rate * seconds), value, dtype=np.float32)
    if channels == 2:
        data = np.stack([data, data], axis=1)
    sf.write(path, data, rate, subtype="PCM_16")
    return path


@pytest.fixture()
def ctx(tmp_path: Path, monkeypatch):
    raw = _tone(tmp_path / "raw.wav", 0.01)
    vocals = _tone(tmp_path / "vocals.wav", 0.001, rate=44100, channels=2)

    app = create_app(
        ServerConfig(token=TOKEN, output_dir=tmp_path, settings_path=tmp_path / "settings.json")
    )
    client = TestClient(app)
    media = tmp_path / "episode.mkv"
    media.write_bytes(b"x")
    media_id = client.post("/api/media", headers=AUTH, json={"path": str(media)}).json()["id"]
    client.post("/api/session/bind", headers=AUTH, json={"media_id": media_id})
    client.post("/api/cues", headers=AUTH, json={"cues": CUES})

    import server.routes_evidence as evidence

    calls: dict = {"vocals": vocals}

    monkeypatch.setattr(evidence.audio_cache, "ensure_wav", lambda *a, **k: raw)
    monkeypatch.setattr(
        evidence.audio_cache,
        "vocals_wav_path",
        lambda media, *, start, end: calls["vocals"],
    )
    return client, raw, vocals


def test_batch_evidence_reports_raw_and_vocals_levels(ctx):
    client, _raw, _vocals = ctx
    res = client.get("/api/evidence/cues", headers=AUTH)
    assert res.status_code == 200, res.text
    body = res.json()
    assert body["vocals_cached"] is True
    assert [item["i"] for item in body["items"]] == [1, 2]
    for item in body["items"]:
        assert item["raw_dbfs"] == pytest.approx(-40.0, abs=0.3)
        assert item["vocals_dbfs"] == pytest.approx(-60.0, abs=0.4)


def test_evidence_without_vocals_cache_returns_null(ctx, monkeypatch):
    client, _raw, _vocals = ctx
    import server.routes_evidence as evidence

    missing = Path("/nonexistent/vocals.wav")
    monkeypatch.setattr(
        evidence.audio_cache, "vocals_wav_path", lambda *a, **k: missing
    )
    body = client.get("/api/evidence/cues/1", headers=AUTH).json()
    assert body["vocals_cached"] is False
    assert body["vocals_dbfs"] is None


def test_single_cue_with_second_opinion(ctx, tmp_path: Path):
    client, _raw, _vocals = ctx
    alt = tmp_path / "alt.srt"
    alt.write_text(
        "1\n00:00:00,000 --> 00:00:01,000\nおはようございます\n\n"
        "2\n00:00:02,000 --> 00:00:03,000\n今日は雨ですね\n",
        "utf-8",
    )
    imported = client.post("/api/alt-review/import", headers=AUTH, json={"path": str(alt)})
    assert imported.status_code == 200, imported.text

    body = client.get("/api/evidence/cues/1?with_b=1", headers=AUTH).json()
    assert body["text"] == "おはよう"
    assert body["b"]["text"] == "おはようございます"
    assert body["b"]["kind"] in {"diff", "same"}


def test_frame_and_audio_endpoints(ctx, monkeypatch):
    client, _raw, _vocals = ctx
    import server.routes_evidence as evidence

    monkeypatch.setattr(evidence, "_frame_bytes", lambda media, at: b"\xff\xd8\xff\xe0fakejpg")
    frame = client.get("/api/evidence/cues/1/frame", headers=AUTH)
    assert frame.status_code == 200
    assert frame.headers["content-type"] == "image/jpeg"
    assert frame.content.startswith(b"\xff\xd8")

    audio = client.get("/api/evidence/cues/1/audio?track=original", headers=AUTH)
    assert audio.status_code == 200, audio.text
    assert audio.content[:4] == b"RIFF"

    vocals = client.get("/api/evidence/cues/1/audio?track=vocals", headers=AUTH)
    assert vocals.status_code == 200, vocals.text
    assert vocals.content[:4] == b"RIFF"


def test_vocals_audio_409_when_not_cached(ctx, monkeypatch):
    client, _raw, _vocals = ctx
    import server.routes_evidence as evidence

    monkeypatch.setattr(
        evidence.audio_cache, "vocals_wav_path", lambda *a, **k: Path("/nope.wav")
    )
    res = client.get("/api/evidence/cues/1/audio?track=vocals", headers=AUTH)
    assert res.status_code == 409
    assert "分离人声" in res.json()["detail"]


def test_out_of_range_cue_is_404(ctx):
    client, _raw, _vocals = ctx
    assert client.get("/api/evidence/cues/9", headers=AUTH).status_code == 404


class _FakeGapVad:
    def __init__(self, prob: float = 0.85) -> None:
        self.prob = prob

    def reset_states(self) -> None:
        pass

    def __call__(self, chunk, sample_rate):
        return self.prob


def test_evidence_gaps_detects_three_second_gap_and_respects_params(tmp_path: Path, monkeypatch):
    """Step 1.1：/api/evidence/gaps 能扫出 3 秒空白漏句、支持区间与 vocals/original 切换。"""
    sr = 16000
    duration = 12.0
    rng = np.random.default_rng(31)
    raw_audio = rng.normal(0.0, 0.0008, int(duration * sr)).astype(np.float32)
    # 3.0–6.0s 空白中 4.0–5.2s 放一段语音能量
    t = np.arange(int(1.2 * sr)) / sr
    raw_audio[int(4.0 * sr) : int(5.2 * sr)] += (0.12 * np.sin(2 * np.pi * 220 * t)).astype(np.float32)
    raw_wav = tmp_path / "raw_gaps.wav"
    sf.write(raw_wav, raw_audio, sr, subtype="PCM_16")

    # 44.1k 立体声 vocals 缓存（放同样位置的语音，振幅略小）
    vr = 44100
    voc_mono = rng.normal(0.0, 0.0005, int(duration * vr)).astype(np.float32)
    tv = np.arange(int(1.2 * vr)) / vr
    voc_mono[int(4.0 * vr) : int(5.2 * vr)] += (0.06 * np.sin(2 * np.pi * 220 * tv)).astype(np.float32)
    voc_wav = tmp_path / "vocals_gaps.wav"
    sf.write(voc_wav, np.stack([voc_mono, voc_mono], axis=1), vr, subtype="PCM_16")

    app = create_app(
        ServerConfig(token=TOKEN, output_dir=tmp_path, settings_path=tmp_path / "settings.json")
    )
    client = TestClient(app)
    media = tmp_path / "episode.mkv"
    media.write_bytes(b"x")
    media_id = client.post("/api/media", headers=AUTH, json={"path": str(media)}).json()["id"]
    client.post("/api/session/bind", headers=AUTH, json={"media_id": media_id})
    client.post(
        "/api/cues",
        headers=AUTH,
        json={
            "cues": [
                {"start": 0.0, "end": 3.0, "text": "前一句"},
                {"start": 6.0, "end": 12.0, "text": "后一句"},
            ]
        },
    )

    import server.routes_evidence as evidence

    monkeypatch.setattr(evidence.audio_cache, "ensure_wav", lambda *a, **k: raw_wav)
    monkeypatch.setattr(evidence.audio_cache, "vocals_wav_path", lambda *a, **k: voc_wav)
    monkeypatch.setattr(evidence, "_load_coverage_vad", lambda: _FakeGapVad(0.85))

    res = client.get("/api/evidence/gaps", headers=AUTH)
    assert res.status_code == 200, res.text
    body = res.json()
    assert body["track"] == "vocals"
    assert body["vocals_cached"] is True
    assert body["count"] == 1
    item = body["items"][0]
    assert item["gap_start"] == 3.0
    assert item["gap_end"] == 6.0
    assert 3.8 <= item["start"] <= 4.2
    assert 5.0 <= item["end"] <= 5.4
    assert item["vad_mean"] == 0.85
    assert item["vad_max"] == 0.85
    assert item["score"] > 0
    assert item["raw_dbfs"] is not None and item["raw_dbfs"] > -30.0
    assert item["vocals_dbfs"] is not None and item["vocals_dbfs"] > -36.0

    # 关闭 use_vocals 时回退原声轨
    orig = client.get("/api/evidence/gaps?use_vocals=0", headers=AUTH)
    assert orig.status_code == 200
    assert orig.json()["track"] == "original"
    assert orig.json()["count"] == 1

    # 分章/子区间扫描（6s-12s 内全被字幕覆盖，应为 0）
    sub = client.get("/api/evidence/gaps?start=6&end=12", headers=AUTH)
    assert sub.status_code == 200
    assert sub.json()["count"] == 0

    # 非法范围返回 422
    bad = client.get("/api/evidence/gaps?start=8&end=6", headers=AUTH)
    assert bad.status_code == 422


def test_evidence_frames_pure_helpers():
    from core import evidence_frames

    pts = evidence_frames.sample_timestamps(10.0, 14.0, 4, duration=120.0)
    assert len(pts) == 4
    assert pts[0] > 10.0 and pts[-1] < 14.0
    assert pts == sorted(pts)

    assert evidence_frames.grid_layout(1) == (1, 1)
    assert evidence_frames.grid_layout(2) == (2, 1)
    assert evidence_frames.grid_layout(4) == (2, 2)
    assert evidence_frames.grid_layout(6) == (3, 2)
    assert evidence_frames.format_timestamp_badge(75.4) == "01:15.4"
    assert evidence_frames.format_timestamp_badge(3661.2) == "1:01:01.2"


def test_range_metrics_returns_step_dbfs_peaks_and_overlapping_cues(ctx):
    client, _raw, _vocals = ctx
    res = client.get("/api/evidence/range/metrics?from=0.5&to=2.5&step=0.5", headers=AUTH)
    assert res.status_code == 200, res.text
    body = res.json()
    assert body["from"] == 0.5
    assert body["to"] == 2.5
    assert body["step"] == 0.5
    assert body["vocals_cached"] is True
    assert len(body["bins"]) == 4
    for row in body["bins"]:
        assert row["raw_dbfs"] == pytest.approx(-40.0, abs=0.4)
        assert row["vocals_dbfs"] == pytest.approx(-60.0, abs=0.5)
    assert body["peaks"]["bins"] >= 8
    assert len(body["peaks"]["values"]) == body["peaks"]["bins"]
    assert body["peaks"]["max"] > 0
    # 0.5–2.5 与 cue 1 (0–1) 和 cue 2 (2–3) 都有重叠
    assert body["cue_indices"] == [1, 2]
    assert [c["i"] for c in body["cues"]] == [1, 2]

    # 仅落入空白间隙 1.1–1.9 时无重叠字幕
    empty = client.get("/api/evidence/range/metrics?from=1.1&to=1.9&step=0.25", headers=AUTH)
    assert empty.status_code == 200
    assert empty.json()["cue_indices"] == []

    # 非法范围 422
    assert client.get("/api/evidence/range/metrics?from=3.0&to=2.0", headers=AUTH).status_code == 422


def test_range_audio_exact_duration_and_vocals_guard(ctx, monkeypatch):
    import io

    client, _raw, _vocals = ctx
    res = client.get("/api/evidence/range/audio?from=1.0&to=2.5&track=original", headers=AUTH)
    assert res.status_code == 200, res.text
    assert res.headers["content-type"] == "audio/wav"
    with sf.SoundFile(io.BytesIO(res.content)) as handle:
        dur = float(handle.frames) / float(handle.samplerate)
    assert dur == pytest.approx(1.5, abs=0.02)

    voc = client.get("/api/evidence/range/audio?from=0.5&to=1.5&track=vocals", headers=AUTH)
    assert voc.status_code == 200, voc.text
    with sf.SoundFile(io.BytesIO(voc.content)) as handle:
        dur_v = float(handle.frames) / float(handle.samplerate)
    assert dur_v == pytest.approx(1.0, abs=0.02)

    import server.routes_evidence as evidence

    monkeypatch.setattr(
        evidence.audio_cache, "vocals_wav_path", lambda *a, **k: Path("/missing/vocals.wav")
    )
    missing = client.get("/api/evidence/range/audio?from=0.5&to=1.5&track=vocals", headers=AUTH)
    assert missing.status_code == 409


@pytest.mark.needs_ffmpeg
def test_range_frames_and_audio_with_real_ffmpeg(tmp_path: Path):
    import base64
    import io
    import subprocess

    from core.paths import ffmpeg_bin

    sample = tmp_path / "sample.mp4"
    cmd = [
        ffmpeg_bin(),
        "-nostdin",
        "-hide_banner",
        "-loglevel",
        "error",
        "-f",
        "lavfi",
        "-i",
        "testsrc=duration=4:size=320x180:rate=15",
        "-f",
        "lavfi",
        "-i",
        "sine=frequency=440:sample_rate=16000:duration=4",
        "-c:v",
        "mpeg4",
        "-c:a",
        "aac",
        "-shortest",
        "-y",
        str(sample),
    ]
    subprocess.run(cmd, check=True, timeout=30)

    app = create_app(
        ServerConfig(token=TOKEN, output_dir=tmp_path, settings_path=tmp_path / "settings.json")
    )
    client = TestClient(app)
    media_id = client.post("/api/media", headers=AUTH, json={"path": str(sample)}).json()["id"]
    client.post("/api/session/bind", headers=AUTH, json={"media_id": media_id})
    client.post(
        "/api/cues",
        headers=AUTH,
        json={"cues": [{"start": 0.2, "end": 1.2, "text": "テスト"}]},
    )

    # 1) metrics 真实解码
    metrics = client.get("/api/evidence/range/metrics?from=0.5&to=3.5&step=0.5", headers=AUTH)
    assert metrics.status_code == 200, metrics.text
    mbody = metrics.json()
    assert len(mbody["bins"]) == 6
    assert mbody["cue_indices"] == [1]
    assert mbody["raw_dbfs"] is not None

    # 2) grid=1 接触网格图 JPEG
    grid_res = client.get(
        "/api/evidence/range/frames?from=0.5&to=3.5&count=4&grid=1&max_width=640",
        headers=AUTH,
    )
    assert grid_res.status_code == 200, grid_res.text
    assert grid_res.headers["content-type"] == "image/jpeg"
    assert grid_res.headers.get("x-kikusub-grid") == "2x2"
    ts_header = (grid_res.headers.get("x-kikusub-timestamps") or "").split(",")
    assert len(ts_header) == 4
    assert grid_res.content.startswith(b"\xff\xd8")
    try:
        from PIL import Image

        with Image.open(io.BytesIO(grid_res.content)) as im:
            assert im.format == "JPEG"
            # 2x2 网格：每格宽 <= 320，高 180 -> 网格总高应大于单帧 180
            assert im.width >= 320
            assert im.height >= 360
    except ImportError:
        pass

    # 3) grid=0 返回单帧列表
    list_res = client.get(
        "/api/evidence/range/frames?from=0.5&to=3.5&count=3&grid=0&max_width=320",
        headers=AUTH,
    )
    assert list_res.status_code == 200, list_res.text
    lbody = list_res.json()
    assert lbody["grid"] is False
    assert lbody["count"] == 3
    for frame in lbody["frames"]:
        raw = base64.b64decode(frame["jpeg_base64"])
        assert raw.startswith(b"\xff\xd8")

    # 4) audio 切片时长精确
    aud = client.get("/api/evidence/range/audio?from=1.0&to=2.5&track=original", headers=AUTH)
    assert aud.status_code == 200, aud.text
    with sf.SoundFile(io.BytesIO(aud.content)) as handle:
        dur = float(handle.frames) / float(handle.samplerate)
    assert dur == pytest.approx(1.5, abs=0.03)
