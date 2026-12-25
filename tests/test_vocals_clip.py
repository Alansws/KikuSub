"""按需纯人声听音切片（core/vocals_clip.py + 三条服务端路由）单元测试（2026-12-25）。"""

from __future__ import annotations

from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from core import audio_cache, separate
from core.audio_clip import ClipRange
from core.sensitive import MODE_SENSITIVE
from core.subtitles import SubtitleCue
from core.vocals_clip import (
    MAX_VOCALS_SPAN_S,
    VocalsClipError,
    VocalsSource,
    VocalsSpanLimitError,
    VocalsUnavailableError,
    resolve_vocals_source,
    shift_clip_for_source,
)
from server.app import ServerConfig, create_app

TOKEN = "test-vocals-clip-token"
AUTH = {"Authorization": f"Bearer {TOKEN}"}


def _write_fake_wav(path: Path, size: int = 128) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(b"RIFF" + b"\x00" * max(64, size))
    return path


def _make_app_with_media(
    tmp_path: Path,
    *,
    duration: float = 300.0,
    cues: list[SubtitleCue] | None = None,
    mode: str = "standard",
):
    media_file = tmp_path / "episode.mkv"
    media_file.write_bytes(b"fake-media-bytes")

    app = create_app(
        ServerConfig(
            token=TOKEN,
            output_dir=tmp_path / "out",
            settings_path=tmp_path / "settings.json",
        )
    )
    client = TestClient(app)

    media_id = client.post("/api/media", headers=AUTH, json={"path": str(media_file)}).json()["id"]
    app.state.media.get(media_id).duration = duration
    client.post("/api/session/bind", headers=AUTH, json={"media_id": media_id})

    sess_id = client.get("/api/session", headers=AUTH).json()["id"]
    sess = app.state.sessions.get(sess_id)
    sess.mode = mode
    sess.review_cues = list(
        cues
        or [
            SubtitleCue(start=10.0, end=12.0, text="一句目", id="cue-1"),
            SubtitleCue(start=20.0, end=22.0, text="二句目", id="cue-2"),
            SubtitleCue(start=150.0, end=153.0, text="三句目", id="cue-3"),
        ]
    )
    return app, client, sess, media_file


# ---------------------------------------------------------------------------
# core/vocals_clip.py 单元测试
# ---------------------------------------------------------------------------


def test_resolve_vocals_full_track_cache_hit_exempts_span_limit(tmp_path: Path, monkeypatch):
    monkeypatch.setattr(audio_cache, "CACHE_DIR", tmp_path / "cache")
    media = tmp_path / "movie.mkv"
    media.write_bytes(b"fake-media")

    # 预先放入整片缓存 [0.0, 600.0]
    full_wav = audio_cache.vocals_wav_path(media, start=0.0, end=600.0)
    _write_fake_wav(full_wav)

    called = {"count": 0}

    def boom(*_args, **_kwargs):
        called["count"] += 1
        raise AssertionError("命中整片缓存时不应调用 Demucs")

    monkeypatch.setattr(separate, "available", lambda: False)
    monkeypatch.setattr(separate, "separate_to_wav", boom)

    # 即使请求区间超过 120s，命中整片缓存也应 0ms 直接复用
    src = resolve_vocals_source(media, 600.0, 100.0, 350.0)
    assert src.path == full_wav
    assert src.offset_s == 0.0
    assert src.cache_hit is True
    assert src.full_track_cache is True
    assert src.span_start == 0.0
    assert src.span_end == 600.0
    assert called["count"] == 0

    shifted = shift_clip_for_source(ClipRange(start=120.5, end=145.25, pad=0.0), src)
    assert shifted.start == 120.5
    assert shifted.end == 145.25


def test_resolve_vocals_local_separation_cache_and_shift(tmp_path: Path, monkeypatch):
    monkeypatch.setattr(audio_cache, "CACHE_DIR", tmp_path / "cache")
    media = tmp_path / "ep.mkv"
    media.write_bytes(b"fake-media")

    calls: list[tuple[float, float]] = []

    def fake_sep(_media, out_wav, *, start, end, **_kwargs):
        calls.append((start, end))
        _write_fake_wav(Path(out_wav))
        return Path(out_wav)

    monkeypatch.setattr(separate, "available", lambda: True)
    monkeypatch.setattr(separate, "separate_to_wav", fake_sep)

    # 首次请求：触发 Demucs 局部区间分离
    src1 = resolve_vocals_source(media, 300.0, 40.0, 90.0, release_asr=False)
    assert src1.cache_hit is False
    assert src1.full_track_cache is False
    assert src1.offset_s == 40.0
    assert src1.span_start == 40.0
    assert src1.span_end == 90.0
    assert src1.path.is_file()
    assert calls == [(40.0, 90.0)]

    # shift_clip_for_source 精确换算到局部时间轴，且末尾夹紧到 span_end - offset_s
    shifted = shift_clip_for_source(ClipRange(start=45.25, end=70.5, pad=0.0), src1)
    assert shifted.start == 5.25
    assert shifted.end == 30.5

    clamped = shift_clip_for_source(ClipRange(start=80.0, end=95.0, pad=0.0), src1)
    assert clamped.start == 40.0
    assert clamped.end == 50.0

    # 二次同区间请求：直接命中局部缓存，不再调用 Demucs
    src2 = resolve_vocals_source(media, 300.0, 40.0, 90.0, release_asr=False)
    assert src2.cache_hit is True
    assert src2.path == src1.path
    assert src2.offset_s == 40.0
    assert len(calls) == 1


def test_resolve_vocals_span_limit_and_unavailable_errors(tmp_path: Path, monkeypatch):
    monkeypatch.setattr(audio_cache, "CACHE_DIR", tmp_path / "cache")
    media = tmp_path / "ep.mkv"
    media.write_bytes(b"fake-media")

    monkeypatch.setattr(separate, "available", lambda: True)
    with pytest.raises(VocalsSpanLimitError):
        resolve_vocals_source(media, 600.0, 10.0, 10.0 + MAX_VOCALS_SPAN_S + 1.0)

    monkeypatch.setattr(separate, "available", lambda: False)
    with pytest.raises(VocalsUnavailableError):
        resolve_vocals_source(media, 600.0, 10.0, 30.0)

    # 换算后过短应抛 VocalsClipError
    src = VocalsSource(
        path=tmp_path / "dummy.wav",
        offset_s=40.0,
        cache_hit=True,
        span_start=40.0,
        span_end=50.0,
        full_track_cache=False,
    )
    with pytest.raises(VocalsClipError):
        shift_clip_for_source(ClipRange(start=50.0, end=52.0, pad=0.0), src)


# ---------------------------------------------------------------------------
# 服务端三条链路集成测试
# ---------------------------------------------------------------------------


def test_export_windows_vocals_separates_once_and_shifts_clips(tmp_path: Path, monkeypatch):
    monkeypatch.setattr(audio_cache, "CACHE_DIR", tmp_path / "cache")
    _app, client, _sess, _media = _make_app_with_media(tmp_path, duration=300.0)

    sep_calls: list[tuple[float, float]] = []
    extract_calls: list[tuple[Path, ClipRange, str]] = []

    def fake_sep(_media_path, out_wav, *, start, end, **_kwargs):
        sep_calls.append((start, end))
        _write_fake_wav(Path(out_wav))
        return Path(out_wav)

    def fake_extract(src_path, clip, out_dir, stem, **kwargs):
        extract_calls.append((Path(src_path), clip, stem))
        ext = ".mp3" if kwargs.get("audio_format") == "mp3" else ".wav"
        p = Path(out_dir) / f"{stem}_M{ext}"
        _write_fake_wav(p)
        return [p]

    monkeypatch.setattr(separate, "available", lambda: True)
    monkeypatch.setattr(separate, "separate_to_wav", fake_sep)
    monkeypatch.setattr("core.pipeline.release_engine", lambda _k: False)
    monkeypatch.setattr("server.uncertain_ops.extract_wav_variants", fake_extract)

    out_dir = tmp_path / "win_out"
    resp = client.post(
        "/api/cues/export-windows",
        headers=AUTH,
        json={
            "out_dir": str(out_dir),
            "from_time": 40.0,
            "window": 25.0,
            "overlap": 0.5,
            "count": 3,
            "vocals": True,
        },
    )
    assert resp.status_code == 200, resp.text
    body = resp.json()
    assert body["vocals"] is True
    assert body["vocals_cache_hit"] is False
    assert body["window_count"] == 3

    # 3 个连续窗 [40, 65.5], [65, 90.5], [90, 115.5] 只调用 1 次 Demucs 包络分离 [40.0, 115.5]
    assert sep_calls == [(40.0, 115.5)]
    assert len(extract_calls) == 3
    # 切片输入来自 .vocals.wav，且坐标已减去 offset_s=40.0
    assert all(src.name.endswith(".vocals.wav") for src, _, _ in extract_calls)
    assert [(c.start, c.end) for _, c, _ in extract_calls] == [
        (0.0, 25.5),
        (25.0, 50.5),
        (50.0, 75.5),
    ]
    # 文件名 stem 带 _vocals 后缀，返回体窗口时间保持原片绝对时间
    assert all(stem.endswith("_vocals") for _, _, stem in extract_calls)
    assert body["windows"][0]["start"] == 40.0
    assert body["windows"][0]["end"] == 65.5

    # 第二次相同请求直接命中缓存
    resp2 = client.post(
        "/api/cues/export-windows",
        headers=AUTH,
        json={
            "out_dir": str(out_dir),
            "from_time": 40.0,
            "window": 25.0,
            "overlap": 0.5,
            "count": 3,
            "vocals": True,
        },
    )
    assert resp2.status_code == 200
    assert resp2.json()["vocals_cache_hit"] is True
    assert len(sep_calls) == 1


def test_export_windows_vocals_errors_422_and_503(tmp_path: Path, monkeypatch):
    monkeypatch.setattr(audio_cache, "CACHE_DIR", tmp_path / "cache")
    _app, client, _sess, _media = _make_app_with_media(tmp_path, duration=600.0)
    monkeypatch.setattr("core.pipeline.release_engine", lambda _k: False)

    # 5 × 30s = 150s > 120s → 422
    monkeypatch.setattr(separate, "available", lambda: True)
    r422 = client.post(
        "/api/cues/export-windows",
        headers=AUTH,
        json={"out_dir": str(tmp_path / "w"), "from_time": 0.0, "window": 30.0, "count": 5, "vocals": True},
    )
    assert r422.status_code == 422

    # 缺 demucs → 503
    monkeypatch.setattr(separate, "available", lambda: False)
    r503 = client.post(
        "/api/cues/export-windows",
        headers=AUTH,
        json={"out_dir": str(tmp_path / "w"), "from_time": 0.0, "window": 20.0, "count": 2, "vocals": True},
    )
    assert r503.status_code == 503


def test_uncertain_export_clips_dispersed_windows_separate_individually(tmp_path: Path, monkeypatch):
    monkeypatch.setattr(audio_cache, "CACHE_DIR", tmp_path / "cache")
    cues = [
        SubtitleCue(start=10.0, end=12.0, text="一", id="u-1"),
        SubtitleCue(start=200.0, end=203.0, text="二", id="u-2"),
    ]
    _app, client, sess, _media = _make_app_with_media(tmp_path, duration=400.0, cues=cues)
    sess.uncertain = [
        {"id": cues[0].id, "status": "open"},
        {"id": cues[1].id, "status": "open"},
    ]

    sep_calls: list[tuple[float, float]] = []

    def fake_sep(_media_path, out_wav, *, start, end, **_kwargs):
        sep_calls.append((start, end))
        _write_fake_wav(Path(out_wav))
        return Path(out_wav)

    def fake_extract(src_path, clip, out_dir, stem, **kwargs):
        p = Path(out_dir) / f"{stem}_M.mp3"
        _write_fake_wav(p)
        return [p]

    monkeypatch.setattr(separate, "available", lambda: True)
    monkeypatch.setattr(separate, "separate_to_wav", fake_sep)
    monkeypatch.setattr("core.pipeline.release_engine", lambda _k: False)
    monkeypatch.setattr("server.uncertain_ops.extract_wav_variants", fake_extract)

    resp = client.post(
        "/api/cues/uncertain/export-clips",
        headers=AUTH,
        json={"out_dir": str(tmp_path / "u_out"), "pad": 0.5, "vocals": True},
    )
    assert resp.status_code == 200, resp.text
    body = resp.json()
    assert body["vocals"] is True
    assert body["vocals_cache_hit"] is False
    assert body["window_count"] == 2
    # 两个窗口相距 > 60s：逐窗独立分离，不分离中间 180s 无关音频
    assert sep_calls == [(9.5, 12.5), (199.5, 203.5)]
    assert all("_vocals" in Path(c["files"][0]).stem for c in body["clips"])


def test_audio_clip_route_vocals_mp3_and_errors(tmp_path: Path, monkeypatch):
    monkeypatch.setattr(audio_cache, "CACHE_DIR", tmp_path / "cache")
    _app, client, _sess, _media = _make_app_with_media(tmp_path, duration=300.0)

    sep_calls: list[tuple[float, float]] = []
    extract_calls: list[tuple[Path, ClipRange, str, str]] = []

    def fake_sep(_media_path, out_wav, *, start, end, **_kwargs):
        sep_calls.append((start, end))
        _write_fake_wav(Path(out_wav))
        return Path(out_wav)

    def fake_extract(src_path, clip, out_dir, stem, **kwargs):
        fmt = kwargs.get("audio_format", "wav")
        extract_calls.append((Path(src_path), clip, stem, fmt))
        ext = ".mp3" if fmt == "mp3" else ".wav"
        p = Path(out_dir) / f"{stem}{ext}"
        _write_fake_wav(p)
        return [p]

    monkeypatch.setattr(separate, "available", lambda: True)
    monkeypatch.setattr(separate, "separate_to_wav", fake_sep)
    monkeypatch.setattr("core.pipeline.release_engine", lambda _k: False)
    monkeypatch.setattr("server.routes_audio_clip.extract_wav_variants", fake_extract)

    resp = client.post(
        "/api/audio-clip",
        headers=AUTH,
        json={"start": 30.0, "end": 42.0, "pad": 0.5, "vocals": True, "format": "mp3"},
    )
    assert resp.status_code == 200, resp.text
    body = resp.json()
    assert body["vocals"] is True
    assert body["vocals_cache_hit"] is False
    assert body["path"].endswith(".mp3")
    assert "_vocals" in Path(body["path"]).stem
    assert sep_calls == [(29.5, 42.5)]
    assert extract_calls[0][1].start == 0.0
    assert extract_calls[0][1].end == 13.0
    assert extract_calls[0][3] == "mp3"

    # 缺 demucs → 503
    monkeypatch.setattr(separate, "available", lambda: False)
    r503 = client.post(
        "/api/audio-clip",
        headers=AUTH,
        json={"start": 50.0, "end": 60.0, "pad": 0.0, "vocals": True},
    )
    assert r503.status_code == 503


def test_sensitive_mode_blocks_before_demucs_on_all_three_routes(tmp_path: Path, monkeypatch):
    monkeypatch.setattr(audio_cache, "CACHE_DIR", tmp_path / "cache")
    _app, client, sess, _media = _make_app_with_media(tmp_path, duration=300.0, mode=MODE_SENSITIVE)
    sess.uncertain = [{"id": sess.review_cues[0].id, "status": "open"}]

    called = {"count": 0}

    def boom(*_args, **_kwargs):
        called["count"] += 1
        raise AssertionError("sensitive 模式必须在任何 Demucs 分离之前返回 403")

    monkeypatch.setattr(separate, "available", lambda: True)
    monkeypatch.setattr(separate, "separate_to_wav", boom)

    r1 = client.post(
        "/api/cues/export-windows",
        headers=AUTH,
        json={"out_dir": str(tmp_path / "w"), "from_time": 0.0, "window": 20.0, "count": 1, "vocals": True},
    )
    assert r1.status_code == 403

    r2 = client.post(
        "/api/cues/uncertain/export-clips",
        headers=AUTH,
        json={"out_dir": str(tmp_path / "u"), "vocals": True},
    )
    assert r2.status_code == 403

    r3 = client.post(
        "/api/audio-clip",
        headers={**AUTH, "X-KikuSub-Actor": "cli"},
        json={"start": 10.0, "end": 12.0, "vocals": True},
    )
    assert r3.status_code == 403
    assert called["count"] == 0


def test_export_windows_and_uncertain_vocals_with_side_channel_and_mono_fallback(
    tmp_path: Path, monkeypatch
):
    monkeypatch.setattr(audio_cache, "CACHE_DIR", tmp_path / "cache")
    _app, client, sess, _media = _make_app_with_media(tmp_path, duration=300.0)
    sess.uncertain = [{"id": sess.review_cues[0].id, "status": "open"}]

    def fake_sep(_media_path, out_wav, *, start, end, **_kwargs):
        _write_fake_wav(Path(out_wav))
        return Path(out_wav)

    seen_kwargs: list[dict] = []

    def fake_extract(src_path, clip, out_dir, stem, **kwargs):
        seen_kwargs.append(dict(kwargs))
        src_ch = kwargs.get("source_channels")
        tag = "_M" if src_ch == 1 else ("_S" if kwargs.get("channel_mode") == "side" else "_M")
        p = Path(out_dir) / f"{stem}{tag}.mp3"
        _write_fake_wav(p)
        return [p]

    monkeypatch.setattr(separate, "available", lambda: True)
    monkeypatch.setattr(separate, "separate_to_wav", fake_sep)
    monkeypatch.setattr("core.pipeline.release_engine", lambda _k: False)
    monkeypatch.setattr("server.uncertain_ops.extract_wav_variants", fake_extract)

    # 1. 立体声原片 + vocals + side -> 产出 _S.mp3，窗口上报 channel_mode="side"
    monkeypatch.setattr("server.uncertain_ops.probe_audio_channels", lambda _p: 2)
    r_win = client.post(
        "/api/cues/export-windows",
        headers=AUTH,
        json={
            "out_dir": str(tmp_path / "w_side"),
            "from_time": 10.0,
            "window": 20.0,
            "count": 1,
            "channels": "side",
            "vocals": True,
        },
    )
    assert r_win.status_code == 200, r_win.text
    win0 = r_win.json()["windows"][0]
    assert win0["channel_mode"] == "side"
    assert "channel_fallback" not in win0
    assert Path(win0["files"][0]).stem.endswith("_vocals_S")
    assert seen_kwargs[-1]["source_channels"] == 2

    # 2. 单声道原片 + vocals + side -> 即使 Demucs 产物是 2ch，也因 orig_channels=1 退回 _M 并上报 channel_fallback
    monkeypatch.setattr("server.uncertain_ops.probe_audio_channels", lambda _p: 1)
    r_unc = client.post(
        "/api/cues/uncertain/export-clips",
        headers=AUTH,
        json={
            "out_dir": str(tmp_path / "u_side_mono"),
            "channels": "side",
            "vocals": True,
        },
    )
    assert r_unc.status_code == 200, r_unc.text
    clip0 = r_unc.json()["clips"][0]
    assert clip0["channel_mode"] == "mono"
    assert clip0["channel_fallback"] == "mono_source"
    assert Path(clip0["files"][0]).stem.endswith("_vocals_M")
    assert seen_kwargs[-1]["source_channels"] == 1
