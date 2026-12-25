"""`POST /api/cues/export` 自定义输出目录（out_dir）契约测试。"""

from __future__ import annotations

from pathlib import Path

import pytest

pytest.importorskip("fastapi")

from fastapi.testclient import TestClient  # noqa: E402

from server.app import create_app  # noqa: E402
from server.config import ServerConfig  # noqa: E402

TOKEN = "cues-outdir-token"
AUTH = {"Authorization": f"Bearer {TOKEN}"}


def _make_client(tmp_path: Path) -> tuple[TestClient, Path]:
    default_out = tmp_path / "default_exports"
    client = TestClient(
        create_app(
            ServerConfig(
                token=TOKEN,
                output_dir=default_out,
                settings_path=tmp_path / "settings.json",
            )
        )
    )
    res = client.post(
        "/api/cues",
        headers=AUTH,
        json={"cues": [{"start": 0.5, "end": 2.0, "text": "テスト字幕"}]},
    )
    assert res.status_code == 200, res.text
    return client, default_out


def test_cues_export_honours_custom_absolute_out_dir(tmp_path: Path) -> None:
    client, default_out = _make_client(tmp_path)
    custom_dir = tmp_path / "custom_sub_dir"
    res = client.post(
        "/api/cues/export",
        headers=AUTH,
        json={"format": "SRT", "track": "source", "out_dir": str(custom_dir)},
    )
    assert res.status_code == 200, res.text
    out_path = Path(res.json()["path"])
    assert out_path.exists()
    assert out_path.parent == custom_dir.resolve()
    assert not list(default_out.glob("*.srt"))


def test_cues_export_rejects_relative_out_dir(tmp_path: Path) -> None:
    client, _ = _make_client(tmp_path)
    res = client.post(
        "/api/cues/export",
        headers=AUTH,
        json={"format": "SRT", "track": "source", "out_dir": "relative/sub/dir"},
    )
    assert res.status_code == 422, res.text


def test_cues_export_falls_back_to_default_dir_when_out_dir_empty(tmp_path: Path) -> None:
    client, default_out = _make_client(tmp_path)
    res = client.post(
        "/api/cues/export",
        headers=AUTH,
        json={"format": "SRT", "track": "source"},
    )
    assert res.status_code == 200, res.text
    out_path = Path(res.json()["path"])
    assert out_path.exists()
    assert out_path.parent == default_out.resolve()
