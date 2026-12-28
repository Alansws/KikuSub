"""MKV + ASS 样式软字幕 / 多音轨 / 音频档位（E9，真跑 ffmpeg）。

这是「字幕工作台刚需」的落地验证：MKV 里封的是 **ASS**（保留字体/描边/双语排版），
不是 MP4 的 mov_text；多音轨能按选择保留；音频档位能强制重编或静音。
"""

from __future__ import annotations

import json
import shutil
import subprocess
import time
from pathlib import Path

import pytest

pytest.importorskip("fastapi")

from fastapi.testclient import TestClient  # noqa: E402

from server.app import create_app  # noqa: E402
from server.config import ServerConfig  # noqa: E402

TOKEN = "mkv-token"
AUTH = {"Authorization": f"Bearer {TOKEN}"}


def _ffmpeg_available() -> bool:
    return bool(shutil.which("ffmpeg") and shutil.which("ffprobe"))


pytestmark = [
    pytest.mark.needs_ffmpeg,
    pytest.mark.needs_macos,
    pytest.mark.skipif(not _ffmpeg_available(), reason="需要 ffmpeg/ffprobe"),
]


def _probe(path: Path) -> dict:
    proc = subprocess.run(
        [
            "ffprobe", "-v", "error", "-show_streams", "-show_format", "-of", "json", str(path),
        ],
        capture_output=True,
        text=True,
        check=True,
    )
    return json.loads(proc.stdout)


@pytest.fixture()
def ctx(tmp_path: Path):
    """双音轨（日语 AAC 2ch + 国语 AC3 6ch）的 4 秒彩条。"""
    video = tmp_path / "dual.mp4"
    subprocess.run(
        [
            "ffmpeg", "-hide_banner", "-loglevel", "error", "-y",
            "-f", "lavfi", "-i", "color=c=0x203040:size=640x360:rate=24:duration=4",
            "-f", "lavfi", "-i", "sine=frequency=440:duration=4",
            "-f", "lavfi", "-i", "sine=frequency=880:duration=4",
            "-map", "0:v", "-map", "1:a", "-map", "2:a",
            "-c:v", "libx264", "-pix_fmt", "yuv420p",
            "-c:a", "aac", "-metadata:s:a:0", "language=jpn",
            "-c:a:1", "ac3", "-metadata:s:a:1", "language=zho",
            str(video),
        ],
        check=True,
    )
    client = TestClient(
        create_app(
            ServerConfig(token=TOKEN, output_dir=tmp_path, settings_path=tmp_path / "settings.json")
        )
    )
    media = client.post("/api/media", headers=AUTH, json={"path": str(video)}).json()
    client.post("/api/session/bind", headers=AUTH, json={"media_id": media["id"]})
    cues = [
        {"start": 0.2, "end": 1.4, "text": "こんにちは、世界！"},
        {"start": 1.6, "end": 3.4, "text": "二行目の字幕です。"},
    ]
    assert client.post("/api/cues", headers=AUTH, json={"cues": cues}).status_code == 200
    return client, media, tmp_path


def _wait(client: TestClient, job_id: str) -> dict:
    deadline = time.time() + 60
    snap: dict = {}
    while time.time() < deadline:
        snap = client.get(f"/api/jobs/{job_id}", headers=AUTH).json()
        if snap["status"] in {"done", "error", "cancelled"}:
            return snap
        time.sleep(0.05)
    raise AssertionError(f"导出超时：{snap}")


def test_mkv_soft_export_writes_ass_subtitle_track(ctx):
    client, media, out_dir = ctx
    created = client.post(
        "/api/export",
        headers=AUTH,
        json={
            "media_id": media["id"],
            "mode": "soft",
            "track": "source",
            "resolution": "source",
            "container": "mkv",
        },
    )
    assert created.status_code == 201, created.text
    snap = _wait(client, created.json()["id"])
    assert snap["status"] == "done", snap
    result = snap["result"]
    assert result["container"] == "mkv"
    assert result["name"].endswith(".mkv")

    probe = _probe(Path(result["path"]))
    subs = [s for s in probe["streams"] if s["codec_type"] == "subtitle"]
    assert subs, "MKV 里应该有字幕轨"
    # 关键：封的是 ASS（保样式），不是 mov_text
    assert subs[0]["codec_name"] == "ass"


def test_mp4_soft_export_still_uses_mov_text(ctx):
    client, media, _ = ctx
    created = client.post(
        "/api/export",
        headers=AUTH,
        json={
            "media_id": media["id"],
            "mode": "soft",
            "track": "source",
            "resolution": "source",
            "container": "mp4",
        },
    )
    assert created.status_code == 201, created.text
    snap = _wait(client, created.json()["id"])
    assert snap["status"] == "done", snap
    probe = _probe(Path(snap["result"]["path"]))
    subs = [s for s in probe["streams"] if s["codec_type"] == "subtitle"]
    assert subs and subs[0]["codec_name"] == "mov_text"


def test_audio_track_selection_keeps_only_requested_track(ctx):
    client, media, _ = ctx
    created = client.post(
        "/api/export",
        headers=AUTH,
        json={
            "media_id": media["id"],
            "mode": "copy",
            "track": "source",
            "container": "mkv",
            # 只留第二条（国语 AC3）
            "audio_track": "1",
        },
    )
    assert created.status_code == 201, created.text
    snap = _wait(client, created.json()["id"])
    assert snap["status"] == "done", snap
    probe = _probe(Path(snap["result"]["path"]))
    audio = [s for s in probe["streams"] if s["codec_type"] == "audio"]
    assert len(audio) == 1, audio
    assert audio[0]["codec_name"] == "ac3"


def test_audio_track_all_keeps_both(ctx):
    client, media, _ = ctx
    created = client.post(
        "/api/export",
        headers=AUTH,
        json={
            "media_id": media["id"],
            "mode": "copy",
            "track": "source",
            "container": "mkv",
            "audio_track": "all",
        },
    )
    assert created.status_code == 201, created.text
    snap = _wait(client, created.json()["id"])
    assert snap["status"] == "done", snap
    probe = _probe(Path(snap["result"]["path"]))
    assert len([s for s in probe["streams"] if s["codec_type"] == "audio"]) == 2


def test_audio_codec_none_drops_audio(ctx):
    client, media, _ = ctx
    created = client.post(
        "/api/export",
        headers=AUTH,
        json={
            "media_id": media["id"],
            "mode": "copy",
            "track": "source",
            "container": "mkv",
            "audio_codec": "none",
        },
    )
    assert created.status_code == 201, created.text
    snap = _wait(client, created.json()["id"])
    assert snap["status"] == "done", snap
    probe = _probe(Path(snap["result"]["path"]))
    assert not [s for s in probe["streams"] if s["codec_type"] == "audio"]


def test_plan_exposes_audio_streams_and_container(ctx):
    client, media, _ = ctx
    res = client.post(
        "/api/export/plan",
        headers=AUTH,
        json={
            "media_id": media["id"],
            "mode": "soft",
            "resolution": "source",
            "container": "mkv",
        },
    )
    assert res.status_code == 200, res.text
    plan = res.json()["plan"]
    assert plan["container"] == "mkv"
    streams = plan["source"]["audio_streams"]
    assert [item["lang"] for item in streams] == ["jpn", "zho"]


def test_fps_force_30_actually_resamples(ctx):
    """E8：24fps 源强制 30fps，走输出侧 `-r`，容器里读回来就是 30。

    注意 `cap_30` 只降不升：24fps 源选它会**不动**（这是刻意的，测试素材就是 24fps）。
    """
    client, media, _ = ctx
    created = client.post(
        "/api/export",
        headers=AUTH,
        json={
            "media_id": media["id"],
            "mode": "soft",
            "track": "source",
            "resolution": "source",
            "fps_mode": "30",
        },
    )
    assert created.status_code == 201, created.text
    snap = _wait(client, created.json()["id"])
    assert snap["status"] == "done", snap
    probe = _probe(Path(snap["result"]["path"]))
    video = [s for s in probe["streams"] if s["codec_type"] == "video"][0]
    num, _, den = str(video.get("avg_frame_rate") or "0/1").partition("/")
    assert float(num) / float(den or 1) == pytest.approx(30.0, abs=0.5)
    # 结果里也要回显实际帧率
    assert snap["result"]["fps"] == pytest.approx(30.0, abs=0.5)


def test_copy_mode_ignores_fps_request(ctx):
    """仅封装是 `-c:v copy`：带 `-r` 会逼重采样，必须忽略而不是报错。"""
    client, media, _ = ctx
    created = client.post(
        "/api/export",
        headers=AUTH,
        json={
            "media_id": media["id"],
            "mode": "copy",
            "track": "source",
            "container": "mkv",
            "fps_mode": "cap_30",
        },
    )
    assert created.status_code == 201, created.text
    snap = _wait(client, created.json()["id"])
    assert snap["status"] == "done", snap


def test_merged_mkv_soft_export_preserves_ass_codec(ctx):
    """多段合并 MKV 软字幕必须保留 ASS 编码（不是 srt / mov_text）。"""
    client, media, _ = ctx
    created = client.post(
        "/api/export",
        headers=AUTH,
        json={
            "media_id": media["id"],
            "mode": "soft",
            "track": "source",
            "resolution": "source",
            "container": "mkv",
            "segments": [
                {"start": 0.0, "end": 1.5, "label": "S1"},
                {"start": 2.5, "end": 4.0, "label": "S2"},
            ],
        },
    )
    assert created.status_code == 201, created.text
    snap = _wait(client, created.json()["id"])
    assert snap["status"] == "done", snap
    probe = _probe(Path(snap["result"]["path"]))
    subs = [s for s in probe["streams"] if s["codec_type"] == "subtitle"]
    assert subs and subs[0]["codec_name"] == "ass"
