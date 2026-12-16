"""480p 监看代理：命名规则、复用判定、真实压制、任务接口。"""

from __future__ import annotations

import shutil
import subprocess
from pathlib import Path

import pytest

from core import procutil, proxy

HAS_FFMPEG = shutil.which("ffmpeg") is not None and shutil.which("ffprobe") is not None


def _make_source(path: Path, seconds: int = 3) -> Path:
    """造一段足够复杂的测试片源。

    注意：1 秒的 testsrc 压出来只有 ~34 KB，低于 `MIN_PROXY_BYTES`（50 KB）的
    「半成品」阈值，会被正确判成损坏。所以这里用 testsrc2（熵更高）+ 3 秒。
    """
    subprocess.run(
        [
            "ffmpeg", "-y", "-v", "error",
            "-f", "lavfi", "-i", "testsrc2=size=320x240:rate=10",
            "-f", "lavfi", "-i", "sine=frequency=440",
            "-t", str(seconds), "-pix_fmt", "yuv420p", "-shortest",
            str(path),
        ],
        check=True,
        capture_output=True,
        timeout=60,
    )
    return path


def _make(path: Path, size: int = 60 * 1024) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(b"0" * size)
    return path


@pytest.fixture()
def media(tmp_path: Path) -> Path:
    path = tmp_path / "clip.mkv"
    path.write_bytes(b"v" * 100)
    return path


# ---------------------------------------------------------------------------
# 命名与复用
# ---------------------------------------------------------------------------


def test_high_bitrate_h264_still_suggests_proxy():
    from server.media import HIGH_BITRATE_BPS, MediaInfo

    info = MediaInfo(
        id="x",
        path=Path("episode.mp4"),
        name="episode.mp4",
        size=1024,
        video_codec="h264",
        has_video=True,
        video_bitrate=HIGH_BITRATE_BPS + 1,
    )
    assert info.needs_proxy is True
    assert info.proxy_reason == "bitrate"
    assert info.to_dict()["proxy_reason"] == "bitrate"


def test_proxy_paths_embed_media_size(media, tmp_path):
    standard, partial = proxy.proxy_paths(media, tmp_path)
    assert standard.name == f"clip_{media.stat().st_size}_preview.mp4"
    assert partial.name == f"clip_{media.stat().st_size}_preview.part.mp4"
    assert standard.parent == tmp_path / "web_proxies"


def test_reuses_proxy_with_matching_size(media, tmp_path):
    standard, _ = proxy.proxy_paths(media, tmp_path)
    _make(standard)
    assert proxy.get_existing_proxy(media, tmp_path) == standard


def test_ignores_proxy_from_replaced_media(media, tmp_path):
    folder = tmp_path / "web_proxies"
    _make(folder / "clip_999999_preview.mp4")  # 旧片源留下的代理
    assert proxy.get_existing_proxy(media, tmp_path) is None


def test_ignores_legacy_proxy_without_size(media, tmp_path):
    _make(tmp_path / "web_proxies" / "clip_preview.mp4")
    assert proxy.get_existing_proxy(media, tmp_path) is None


def test_ignores_tiny_broken_proxy(media, tmp_path):
    standard, _ = proxy.proxy_paths(media, tmp_path)
    _make(standard, size=1024)
    assert proxy.get_existing_proxy(media, tmp_path) is None


def test_external_monitor_pointer_roundtrip(media, tmp_path):
    """导入代理 = 只记指针：用户的文件留在原地，缓存目录里不许多出任何东西。"""
    source = _make(tmp_path / "outside" / "my-preview.mp4")
    marker = proxy.write_monitor_source(media, source, tmp_path)
    assert marker == proxy.monitor_path(media, tmp_path)
    assert proxy.read_monitor_source(media, tmp_path) == source.resolve()
    # 缓存目录里绝不允许出现外部文件的副本 / 硬链接
    assert not (tmp_path / "web_proxies").exists()
    assert source.exists()

    assert proxy.clear_monitor_source(media, tmp_path) is True
    assert proxy.read_monitor_source(media, tmp_path) is None
    # 清除监看覆盖只删 json，源文件必须还在（且内容不变）
    assert source.exists()
    assert source.read_bytes() == b"0" * (60 * 1024)
    assert not marker.exists()


def test_external_monitor_pointer_is_bound_to_media_path(media, tmp_path):
    """同名的 EP01.mkv 放在另一个目录时不许复用别人的监看指针（P3-5 教训）。"""
    source = _make(tmp_path / "outside" / "my-preview.mp4")
    proxy.write_monitor_source(media, source, tmp_path)
    twin = tmp_path / "other" / "clip.mkv"
    twin.parent.mkdir(parents=True, exist_ok=True)
    twin.write_bytes(b"v" * 100)
    assert proxy.read_monitor_source(twin, tmp_path) is None


def test_external_monitor_pointer_ignores_missing_source(media, tmp_path):
    """源文件被移走后指针失效，回落到缓存代理，不抛异常、不删东西。"""
    source = _make(tmp_path / "outside" / "my-preview.mp4")
    proxy.write_monitor_source(media, source, tmp_path)
    source.unlink()
    assert proxy.read_monitor_source(media, tmp_path) is None


def test_external_monitor_pointer_accepts_the_original(media, tmp_path):
    """用户想让核对台直接放原片：这是合法选择，不再被拦截。"""
    marker = proxy.write_monitor_source(media, media, tmp_path)
    assert marker.exists()
    assert proxy.read_monitor_source(media, tmp_path) == media.resolve()


def test_drop_broken_proxy_removes_file(media, tmp_path):
    _, partial = proxy.proxy_paths(media, tmp_path)
    _make(partial)
    proxy.drop_broken_proxy(partial)
    assert not partial.exists()


def test_reuse_short_circuits_without_ffmpeg(media, tmp_path):
    standard, _ = proxy.proxy_paths(media, tmp_path)
    _make(standard)
    result = proxy.run_proxy_job(media, output_dir=tmp_path)
    assert result.reused is True
    assert result.path == standard


def test_missing_media_raises(media, tmp_path):
    media.unlink()
    with pytest.raises(RuntimeError, match="代理压制未能成功"):
        proxy.run_proxy_job(media, output_dir=tmp_path)


def test_streaming_proxy_refuses_to_spawn_while_shutting_down(media, tmp_path):
    """红线 3：退出流程开始后不许再 spawn ffmpeg（否则留下孤儿进程继续压）。

    之前 `run_proxy_job` 直接 `subprocess.Popen`，绕过了 `SPAWN_LOCK` 与
    `is_shutting_down()`；sidecar 收到 SIGTERM 后仍可能起一个新的 ffmpeg。
    """
    procutil.begin_shutdown()
    try:
        with pytest.raises(procutil.CommandCancelled):
            proxy.run_proxy_job(media, output_dir=tmp_path)
    finally:
        procutil.reset_shutdown()
    assert procutil.active_processes() == []


# ---------------------------------------------------------------------------
# 真实压制（需要 ffmpeg）
# ---------------------------------------------------------------------------


@pytest.mark.needs_ffmpeg
@pytest.mark.skipif(not HAS_FFMPEG, reason="缺少 ffmpeg")
def test_real_transcode_produces_playable_proxy(tmp_path):
    source = _make_source(tmp_path / "src.mkv")

    events: list[dict] = []
    result = proxy.run_proxy_job(
        source, on_progress=events.append, output_dir=tmp_path
    )

    assert result.reused is False
    assert result.path.exists()
    assert result.path.stat().st_size > proxy.MIN_PROXY_BYTES
    assert result.path.name.endswith("_preview.mp4")
    assert not result.path.name.endswith(".part.mp4")
    # 半成品必须已被 rename 掉
    assert not proxy.proxy_paths(source, tmp_path)[1].exists()

    # 进度事件：percent 单调不减，且最后一条是 100 或 None
    percents = [e["percent"] for e in events if e["percent"] is not None]
    assert percents == sorted(percents)
    assert events, "至少要有一次进度回调"

    # 产物真的能被 ffprobe 解析
    probe = subprocess.run(
        ["ffprobe", "-v", "error", "-show_entries", "stream=height",
         "-of", "default=nw=1:nk=1", str(result.path)],
        capture_output=True, text=True, timeout=30,
    )
    assert probe.stdout.strip() == "480"


@pytest.mark.needs_ffmpeg
@pytest.mark.skipif(not HAS_FFMPEG, reason="缺少 ffmpeg")
def test_second_run_reuses_freshly_built_proxy(tmp_path):
    source = _make_source(tmp_path / "src2.mkv")
    first = proxy.run_proxy_job(source, output_dir=tmp_path)
    second = proxy.run_proxy_job(source, output_dir=tmp_path)
    assert first.reused is False
    assert second.reused is True
    assert second.path == first.path


# ---------------------------------------------------------------------------
# 任务接口
# ---------------------------------------------------------------------------


@pytest.mark.needs_ffmpeg
@pytest.mark.skipif(not HAS_FFMPEG, reason="缺少 ffmpeg")
def test_api_proxy_job_runs_and_reports(tmp_path):
    from fastapi.testclient import TestClient

    from server.app import create_app
    from server.config import ServerConfig

    token = "proxy-token"
    auth = {"Authorization": f"Bearer {token}"}
    app = create_app(ServerConfig(token=token, output_dir=tmp_path))
    client = TestClient(app)

    source = _make_source(tmp_path / "src3.mkv")

    media_id = client.post("/api/media", headers=auth, json={"path": str(source)}).json()["id"]
    created = client.post("/api/jobs", headers=auth, json={"media_id": media_id, "kind": "proxy"})
    assert created.status_code == 201, created.text
    job_id = created.json()["id"]

    import time

    deadline = time.time() + 120
    snapshot = None
    while time.time() < deadline:
        snapshot = client.get(f"/api/jobs/{job_id}", headers=auth).json()
        if snapshot["status"] in {"done", "error", "cancelled"}:
            break
        time.sleep(0.1)

    assert snapshot["status"] == "done", snapshot
    assert snapshot["result"]["proxy"]["reused"] is False
    assert Path(snapshot["result"]["proxy"]["path"]).exists()
    assert snapshot["result"]["media_id"] == media_id


def test_api_proxy_job_reuses_existing(tmp_path):
    from fastapi.testclient import TestClient

    from server.app import create_app
    from server.config import ServerConfig

    token = "proxy-token2"
    auth = {"Authorization": f"Bearer {token}"}
    app = create_app(ServerConfig(token=token, output_dir=tmp_path))
    client = TestClient(app)

    source = tmp_path / "src4.mkv"
    source.write_bytes(b"v" * 100)
    standard, _ = proxy.proxy_paths(source, tmp_path)
    _make(standard)

    media_id = client.post("/api/media", headers=auth, json={"path": str(source)}).json()["id"]
    job_id = client.post(
        "/api/jobs", headers=auth, json={"media_id": media_id, "kind": "proxy"}
    ).json()["id"]

    import time

    deadline = time.time() + 30
    while time.time() < deadline:
        snapshot = client.get(f"/api/jobs/{job_id}", headers=auth).json()
        if snapshot["status"] in {"done", "error", "cancelled"}:
            break
        time.sleep(0.05)
    assert snapshot["status"] == "done"
    assert snapshot["result"]["proxy"]["reused"] is True


# ---------------------------------------------------------------------------
# 代理在 API 上的暴露（proxy_ready / ?proxy=1）
# ---------------------------------------------------------------------------


def _client(tmp_path):
    from fastapi.testclient import TestClient

    from server.app import create_app
    from server.config import ServerConfig

    app = create_app(ServerConfig(token="proxy-api", output_dir=tmp_path))
    return TestClient(app), {"Authorization": "Bearer proxy-api"}


def test_media_reports_proxy_ready_after_proxy_exists(tmp_path):
    client, auth = _client(tmp_path)
    source = tmp_path / "clip.mkv"
    source.write_bytes(b"v" * 100)

    media = client.post("/api/media", headers=auth, json={"path": str(source)}).json()
    # 这里用的是空壳文件，ffprobe 探不到视频流，所以不断言 needs_proxy
    # （needs_proxy 的判定由 test_proxy_paths_embed_media_size 那一组覆盖）
    assert media["proxy_ready"] is False

    # 压好一份代理后再问一次
    standard, _ = proxy.proxy_paths(source, tmp_path)
    _make(standard)
    again = client.get(f"/api/media/{media['id']}", headers=auth).json()
    assert again["proxy_ready"] is True


def test_proxy_stream_404_before_ready(tmp_path):
    client, auth = _client(tmp_path)
    source = tmp_path / "clip.mkv"
    source.write_bytes(b"v" * 100)
    media = client.post("/api/media", headers=auth, json={"path": str(source)}).json()
    resp = client.get(f"/media/{media['id']}?token=proxy-api&proxy=1")
    assert resp.status_code == 404
    assert "代理" in resp.json()["detail"]


def test_proxy_stream_serves_mp4_with_range(tmp_path):
    client, auth = _client(tmp_path)
    source = tmp_path / "clip.mkv"
    source.write_bytes(b"v" * 100)
    media = client.post("/api/media", headers=auth, json={"path": str(source)}).json()

    standard, _ = proxy.proxy_paths(source, tmp_path)
    _make(standard, size=200 * 1024)

    resp = client.get(
        f"/media/{media['id']}?token=proxy-api&proxy=1", headers={"Range": "bytes=0-1023"}
    )
    assert resp.status_code == 206
    assert len(resp.content) == 1024
    assert resp.headers["content-type"] == "video/mp4"


def test_streaming_cmd_uses_multicore_cpu_not_videotoolbox():
    """默认压制必须走多核 CPU。

    2026-11-25 在 M4 Pro 实测：同样的 1080p H.264 120 秒，
    `-hwaccel videotoolbox` 只有 14.8×，软解 + libx264 ultrafast 是 51×。
    用户看到 CPU / GPU 都闲着，就是因为硬解固定功能块反而不如多核软解；
    不要为了「看起来用了硬件」把它改回去。
    """
    cmd, stage, note = proxy.build_streaming_cmd(Path("clip.mp4"), Path("dest.mp4"))
    assert cmd[cmd.index("-c:v") + 1] == "libx264"
    assert cmd[cmd.index("-threads") + 1] == "0"
    assert "-hwaccel" not in cmd
    assert "CPU" in stage or "CPU" in note


# ---------------------------------------------------------------- 监看画面 = 视频或封面图
# 2026-12-12（问题三 B）：「代理」这个词只描述实现手段，用户真正要控制的是「核对台画面
# 放什么」。所以指针升到 v2，多出 visual / fit；图片与视频走同一个 attach 入口。


def _make_image(path: Path) -> Path:
    """1×1 PNG 的字节（服务端不解码校验，只要求存在可读）。"""
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(
        bytes.fromhex(
            "89504e470d0a1a0a0000000d49484452000000010000000108060000001f15c4"
            "890000000a49444154789c6360000002000100ffff03000006000557bfabd400"
            "00000049454e44ae426082"
        )
    )
    return path


def test_monitor_pointer_v2_records_visual_and_fit(media, tmp_path):
    """封面图指针：visual=image + fit 落盘，源图一个字节都不动。"""
    cover = _make_image(tmp_path / "outside" / "cover.png")
    before = cover.read_bytes()
    marker = proxy.write_monitor_source(media, cover, tmp_path, fit="cover")
    meta = proxy.read_monitor_meta(media, tmp_path)
    assert meta == {"source": cover.resolve(), "visual": "image", "fit": "cover"}
    # read_monitor_source 的返回契约不变（Path | None），旧调用方零改动
    assert proxy.read_monitor_source(media, tmp_path) == cover.resolve()
    payload = marker.read_text(encoding="utf-8")
    assert '"version": 2' in payload
    # 只记指针：不复制、不进 web_proxies/
    assert not (tmp_path / "web_proxies").exists()
    assert cover.read_bytes() == before


def test_monitor_pointer_v1_still_readable(media, tmp_path):
    """v1 指针（没有 visual / fit）继续可读：按后缀推断 visual，fit 缺省 contain。"""
    import json

    cover = _make_image(tmp_path / "outside" / "cover.jpg")
    marker = proxy.monitor_path(media, tmp_path)
    marker.parent.mkdir(parents=True, exist_ok=True)
    marker.write_text(
        json.dumps(
            {
                "version": 1,
                "media_path": str(media.resolve()),
                "source": cover.resolve().as_posix(),
                "at": 0,
            }
        ),
        encoding="utf-8",
    )
    meta = proxy.read_monitor_meta(media, tmp_path)
    assert meta is not None
    assert meta["visual"] == "image"
    assert meta["fit"] == "contain"
    assert proxy.read_monitor_source(media, tmp_path) == cover.resolve()


def test_monitor_pointer_rejects_unknown_fit(media, tmp_path):
    cover = _make_image(tmp_path / "outside" / "cover.png")
    with pytest.raises(ValueError):
        proxy.write_monitor_source(media, cover, tmp_path, fit="stretch")


def test_attach_proxy_accepts_image_and_clear_returns_to_source(tmp_path):
    """纯音频的主场景：选一张封面图 → monitor_visual=image → 清除后回原片。"""
    client, auth = _client(tmp_path)
    audio = tmp_path / "track.wav"
    audio.write_bytes(b"a" * 100)
    media = client.post("/api/media", headers=auth, json={"path": str(audio)}).json()
    cover = _make_image(tmp_path / "art" / "cover.png")

    resp = client.post(
        f"/api/media/{media['id']}/proxy",
        headers=auth,
        json={"path": str(cover), "fit": "cover"},
    )
    assert resp.status_code == 200, resp.text
    body = resp.json()
    assert body["monitor_visual"] == "image"
    assert body["monitor_fit"] == "cover"
    assert body["monitor_label"] == "封面图"
    assert body["monitor_kind"] == "external"
    assert body["proxy_ready"] is True  # 语义扩展：?proxy=1 有内容可读
    assert body["monitor_path"] == str(cover.resolve())
    assert cover.exists()

    cleared = client.delete(f"/api/media/{media['id']}/proxy", headers=auth).json()
    assert cleared["monitor_visual"] == "video"
    assert cleared["monitor_fit"] == "contain"
    assert cleared["monitor_kind"] == "source"
    assert cleared["proxy_ready"] is False
    assert cleared["monitor_path"] == str(audio.resolve())
    assert cover.exists(), "清除监看覆盖绝不能碰用户的图"


def test_attach_proxy_rejects_unknown_suffix(tmp_path):
    client, auth = _client(tmp_path)
    source = tmp_path / "clip.mkv"
    source.write_bytes(b"v" * 100)
    media = client.post("/api/media", headers=auth, json={"path": str(source)}).json()
    junk = tmp_path / "notes.txt"
    junk.write_text("hello", encoding="utf-8")
    resp = client.post(
        f"/api/media/{media['id']}/proxy", headers=auth, json={"path": str(junk)}
    )
    assert resp.status_code == 400
    assert "视频或图片" in resp.json()["message"]


def test_proxy_stream_serves_image_mime(tmp_path):
    """`?proxy=1` 读封面图必须给 image/png：否则 <img> 会拿到 octet-stream 当下载。"""
    client, auth = _client(tmp_path)
    audio = tmp_path / "track.wav"
    audio.write_bytes(b"a" * 100)
    media = client.post("/api/media", headers=auth, json={"path": str(audio)}).json()
    cover = _make_image(tmp_path / "art" / "cover.png")
    client.post(f"/api/media/{media['id']}/proxy", headers=auth, json={"path": str(cover)})

    resp = client.get(f"/media/{media['id']}?token=proxy-api&proxy=1")
    assert resp.status_code == 200
    assert resp.headers["content-type"] == "image/png"
    assert resp.content == cover.read_bytes()


def test_streaming_cmd_uses_veryfast_and_maxrate():
    cmd, _, _ = proxy.build_streaming_cmd(Path("clip.mp4"), Path("dest.mp4"))
    assert cmd[cmd.index("-preset") + 1] == "veryfast"
    assert cmd[cmd.index("-crf") + 1] == "24"
    assert cmd[cmd.index("-maxrate") + 1] == "1800k"
    assert cmd[cmd.index("-bufsize") + 1] == "3600k"


def test_prune_proxy_cache_lru_and_keeps_active(tmp_path):
    import os
    import time

    folder = tmp_path / "web_proxies"
    folder.mkdir(parents=True)
    old_p = _make(folder / "old_1_preview.mp4", size=1000)
    mid_p = _make(folder / "mid_2_preview.mp4", size=1000)
    keep_p = _make(folder / "keep_3_preview.mp4", size=1000)
    orphan_part = _make(folder / "orphan_4_preview.part.mp4", size=500)
    fresh_part = _make(folder / "fresh_5_preview.part.mp4", size=500)

    now = time.time()
    os.utime(old_p, (now - 300, now - 300))
    os.utime(mid_p, (now - 200, now - 200))
    os.utime(keep_p, (now - 400, now - 400))  # 最旧但被 keep_paths 保护
    os.utime(orphan_part, (now - 7200, now - 7200))  # 超过 1 小时孤儿

    removed, freed = proxy.prune_proxy_cache(
        folder, keep_paths=(keep_p,), max_bytes=2000
    )
    assert not orphan_part.exists()
    assert fresh_part.exists()
    assert not old_p.exists()
    assert mid_p.exists()
    assert keep_p.exists()
    assert removed == 2
    assert freed == 1500


def test_run_proxy_job_emits_eta_and_float_progress(media, tmp_path, monkeypatch):
    """压制代理复用 ProgressTracker：越过预热期后事件带 eta_s 与浮点 progress_pct。"""
    clock = {"now": 100.0}

    class _FakeTime:
        @staticmethod
        def time():
            return clock["now"]

        @staticmethod
        def monotonic():
            return clock["now"]

        @staticmethod
        def perf_counter():
            return clock["now"]

    lines = [
        "out_time_us=5000000\n",
        "speed=8.0x\n",
        "out_time_us=10000000\n",
        "out_time_us=15000000\n",
        "out_time_us=20000000\n",
        "out_time_us=25000000\n",
    ]

    class _FakeProc:
        def __init__(self, cmd, **kwargs):
            self.cmd = cmd
            self.pid = 424242
            self.returncode = None
            self.index = 0
            self.stdout = self

        def readline(self):
            if self.index >= len(lines):
                self.returncode = 0
                return ""
            line = lines[self.index]
            self.index += 1
            clock["now"] += 0.6
            return line

        def poll(self):
            return self.returncode

        def wait(self, timeout=None):
            self.returncode = 0
            dest = Path(self.cmd[-1])
            dest.write_bytes(b"0" * (proxy.MIN_PROXY_BYTES + 64))
            return 0

    real_tracker = proxy.ProgressTracker
    monkeypatch.setattr(proxy, "time", _FakeTime)
    monkeypatch.setattr(
        proxy,
        "ProgressTracker",
        lambda duration: real_tracker(duration, clock=_FakeTime.monotonic),
    )
    monkeypatch.setattr(proxy, "probe_duration", lambda _path: 100.0)
    monkeypatch.setattr(proxy.subprocess, "Popen", _FakeProc)

    events: list[dict] = []
    result = proxy.run_proxy_job(media, on_progress=events.append, output_dir=tmp_path)

    assert result.reused is False
    assert result.path.exists()
    with_eta = [e for e in events if e.get("eta_s") is not None]
    assert with_eta, events
    assert all(e["eta_s"] > 0 for e in with_eta)
    assert all(isinstance(e["progress_pct"], float) for e in with_eta)
    assert any(0 < e["progress_pct"] < 100 for e in with_eta)
    assert all(isinstance(e["percent"], int) for e in with_eta)
