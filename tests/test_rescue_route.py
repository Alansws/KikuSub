"""`/media/rescue/{token}` 只读试听路由的契约测试（P3）。

锁四件事（方案 §2.6）：

1. `?token=` 与 `Authorization: Bearer` 两种鉴权都认（`<audio>` 发不了自定义头）；
2. 令牌**不是路径**：`../` 一类穿越尝试在正则那一步就被挡掉，返回 404；
3. 支持单段 Range（Chromium 拖进度条必需），复用 `_media_response()`；
4. 只读：路由不清理、不改任何文件。
"""

from __future__ import annotations

import wave
from pathlib import Path

import pytest

pytest.importorskip("fastapi")

from fastapi.testclient import TestClient  # noqa: E402

from core.rescue import store  # noqa: E402
from server.app import create_app  # noqa: E402
from server.config import ServerConfig  # noqa: E402


@pytest.fixture()
def rescue_root(tmp_path: Path, monkeypatch):
    from core import paths

    monkeypatch.setattr(paths, "OUTPUT_DIR", tmp_path, raising=False)
    return tmp_path


@pytest.fixture()
def client(tmp_path: Path, rescue_root):
    config = ServerConfig(
        output_dir=tmp_path,
        settings_path=tmp_path / "settings.json",
        tts_model_dir=tmp_path / "tts",
    )
    app = create_app(config)
    with TestClient(app) as test_client:
        test_client.token = config.token  # type: ignore[attr-defined]
        yield test_client


@pytest.fixture()
def sample_token(rescue_root) -> str:
    source = rescue_root / "src.wav"
    frames = b""
    with wave.open(str(source), "wb") as handle:
        handle.setnchannels(1)
        handle.setsampwidth(2)
        handle.setframerate(16000)
        # 1 秒 440Hz 正弦的 16bit 样本
        import math
        import struct

        frames = b"".join(
            struct.pack("<h", int(12000 * math.sin(2 * math.pi * 440 * i / 16000)))
            for i in range(16000)
        )
        handle.writeframes(frames)
    return store.copy_into("m.mp4", 0.0, 1.0, "L", source)


def test_requires_token(client):
    assert client.get("/media/rescue/0123456789abcdef").status_code == 401


def test_accepts_auth_header(client, sample_token):
    token = client.token  # type: ignore[attr-defined]
    res = client.get(f"/media/rescue/{sample_token}", headers={"Authorization": f"Bearer {token}"})
    assert res.status_code == 200
    assert res.headers["content-type"].startswith("audio/wav")
    assert res.headers.get("accept-ranges") == "bytes"


def test_accepts_query_token_and_wav_suffix(client, sample_token):
    token = client.token  # type: ignore[attr-defined]
    res = client.get(f"/media/rescue/{sample_token}.wav?token={token}")
    assert res.status_code == 200


def test_range_request_returns_partial(client, sample_token):
    token = client.token  # type: ignore[attr-defined]
    res = client.get(
        f"/media/rescue/{sample_token}?token={token}", headers={"Range": "bytes=0-99"}
    )
    assert res.status_code == 206
    assert res.headers["content-range"].startswith("bytes 0-99/")
    assert len(res.content) == 100


def test_rejects_path_traversal(client):
    token = client.token  # type: ignore[attr-defined]
    for bad in ("..%2F..%2Fetc%2Fpasswd", "etc-passwd", "../../etc/passwd", "abc", "0" * 20):
        res = client.get(f"/media/rescue/{bad}?token={token}")
        assert res.status_code == 404, bad


def test_missing_token_returns_readable_404(client):
    token = client.token  # type: ignore[attr-defined]
    res = client.get(f"/media/rescue/0123456789abcdef?token={token}")
    assert res.status_code == 404
    assert "重新点一次" in res.json()["detail"]


def test_status_endpoint_reports_counts(client, sample_token):
    token = client.token  # type: ignore[attr-defined]
    res = client.get(f"/api/rescue/status?token={token}")
    assert res.status_code == 200
    payload = res.json()
    assert payload["files"] >= 1
    assert payload["bytes"] > 44
    assert payload["max_age_s"] == store.MAX_AGE_S


def test_status_requires_token(client):
    assert client.get("/api/rescue/status").status_code == 401


def test_route_is_read_only(client, sample_token):
    """GET 不能改动任何文件：mtime 与内容都要一致。"""
    token = client.token  # type: ignore[attr-defined]
    path = store.path_for_token(sample_token)
    assert path is not None
    before = (path.stat().st_mtime_ns, path.read_bytes())
    client.get(f"/media/rescue/{sample_token}?token={token}")
    after = (path.stat().st_mtime_ns, path.read_bytes())
    assert before == after
