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
    res = client.get("/api/rescue/status", headers={"Authorization": f"Bearer {token}"})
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


# ---------------------------------------------------------------------------
# 导出候选（2026-12-10）
# ---------------------------------------------------------------------------


def test_export_requires_token(client):
    res = client.post("/api/rescue/export", json={"token": "0123456789abcdef", "path": "/tmp/x.wav"})
    assert res.status_code == 401


def test_export_copies_candidate_bytes(client, sample_token, tmp_path):
    """导出**不重编码**：落盘内容必须与候选文件逐字节相同。"""
    token = client.token  # type: ignore[attr-defined]
    source = store.path_for_token(sample_token)
    assert source is not None
    target = tmp_path / "out" / "candidate.wav"
    res = client.post(
        "/api/rescue/export",
        json={"token": sample_token, "path": str(target)},
        headers={"Authorization": f"Bearer {token}"},
    )
    assert res.status_code == 200, res.text
    body = res.json()
    assert body["filename"] == "candidate.wav"
    assert Path(body["path"]).read_bytes() == source.read_bytes()
    assert body["token"] == sample_token


def test_export_never_overwrites(client, sample_token, tmp_path):
    token = client.token  # type: ignore[attr-defined]
    target = tmp_path / "dup.wav"
    target.write_bytes(b"existing")
    res = client.post(
        "/api/rescue/export",
        json={"token": sample_token, "path": str(target)},
        headers={"Authorization": f"Bearer {token}"},
    )
    assert res.status_code == 200
    # 原文件一个字节都不动，新文件自动编号
    assert target.read_bytes() == b"existing"
    assert Path(res.json()["path"]).name == "dup (2).wav"


def test_export_rejects_unknown_or_traversal_token(client, tmp_path):
    token = client.token  # type: ignore[attr-defined]
    for bad in ("0123456789abcdef", "../../etc/passwd"):
        res = client.post(
            "/api/rescue/export",
            json={"token": bad, "path": str(tmp_path / "x.wav")},
            headers={"Authorization": f"Bearer {token}"},
        )
        assert res.status_code == 404, bad


def test_export_builds_readable_default_name(client, sample_token, tmp_path):
    """没给 path 时落在 `clips/` 下，文件名带片名 / 标签 / 时间码。"""
    token = client.token  # type: ignore[attr-defined]
    res = client.post(
        "/api/rescue/export",
        json={
            "token": sample_token,
            "target_dir": str(tmp_path),
            "media_name": "测试片.mkv",
            "label": "候选L",
        },
        headers={"Authorization": f"Bearer {token}"},
    )
    assert res.status_code == 200, res.text
    name = res.json()["filename"]
    assert name.startswith("测试片.mkv - 候选L ")
    assert name.endswith(".wav")


def test_export_blocks_cli_actor_in_sensitive_mode_but_allows_desktop_user(
    client, sample_token, tmp_path
):
    token = client.token  # type: ignore[attr-defined]
    auth = {"Authorization": f"Bearer {token}"}
    mode_res = client.post("/api/session/mode", json={"mode": "sensitive"}, headers=auth)
    assert mode_res.status_code == 200, mode_res.text

    # CLI / Agent actor 被 403 硬拦截
    cli_res = client.post(
        "/api/rescue/export",
        json={"token": sample_token, "path": str(tmp_path / "cli_blocked.wav")},
        headers={**auth, "X-Kikusub-Actor": "cli"},
    )
    assert cli_res.status_code == 403

    # 桌面端人工导出（不带 actor 或 actor=user）100% 放行
    gui_res = client.post(
        "/api/rescue/export",
        json={"token": sample_token, "path": str(tmp_path / "gui_ok.wav")},
        headers=auth,
    )
    assert gui_res.status_code == 200, gui_res.text

    user_res = client.post(
        "/api/rescue/export",
        json={"token": sample_token, "path": str(tmp_path / "user_ok.wav")},
        headers={**auth, "X-Kikusub-Actor": "user"},
    )
    assert user_res.status_code == 200, user_res.text


def test_export_mp3_transcodes_candidate_and_rewrites_suffix(client, sample_token, tmp_path):
    """format='mp3' 时原子转码为单声道 MP3 并统一后缀为 .mp3。"""
    token = client.token  # type: ignore[attr-defined]
    target = tmp_path / "out" / "candidate.wav"
    res = client.post(
        "/api/rescue/export",
        json={"token": sample_token, "path": str(target), "format": "mp3"},
        headers={"Authorization": f"Bearer {token}"},
    )
    assert res.status_code == 200, res.text
    body = res.json()
    assert body["format"] == "mp3"
    assert body["filename"] == "candidate.mp3"
    out_path = Path(body["path"])
    assert out_path.is_file()
    assert out_path.suffix == ".mp3"
    assert out_path.stat().st_size > 100
