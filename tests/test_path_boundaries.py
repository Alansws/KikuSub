"""Core 与 Server 路径边界回归测试。"""

from __future__ import annotations

from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from core import asset_snapshots
from core.project_registry import ProjectRegistry
from server.app import create_app
from server.config import ServerConfig

TOKEN = "path-boundary-token"
AUTH = {"Authorization": f"Bearer {TOKEN}"}


def test_asset_snapshot_blob_path_boundary(tmp_path: Path):
    for bad in ("../escape", "/tmp/x", ""):
        with pytest.raises(ValueError):
            asset_snapshots._blob_path("lexicon", bad, tmp_path)
    expected = (tmp_path / "lexicon" / "snap_20261228_120000_abcdef.json.gz").resolve()
    assert asset_snapshots._blob_path("lexicon", "snap_20261228_120000_abcdef", tmp_path) == expected


def test_project_registry_dir_boundary(tmp_path: Path):
    reg = ProjectRegistry(tmp_path)
    for bad in ("../escape", "/tmp/x", ".."):
        with pytest.raises(ValueError):
            reg.project_dir(bad)
    expected = (tmp_path / "projects" / "prj_0123456789ab").resolve()
    assert reg.project_dir("prj_0123456789ab") == expected


def test_rescue_and_audio_clip_require_absolute_paths(tmp_path: Path):
    cfg = ServerConfig(
        token=TOKEN,
        output_dir=tmp_path / "outputs",
        settings_path=tmp_path / "settings.json",
    )
    app = create_app(cfg)
    with TestClient(app) as client:
        assert (
            client.post(
                "/api/rescue/export",
                headers=AUTH,
                json={"token": "0123456789abcdef", "path": "relative.wav"},
            ).status_code
            == 422
        )
        assert (
            client.post(
                "/api/rescue/export",
                headers=AUTH,
                json={"token": "0123456789abcdef", "target_dir": "../clips"},
            ).status_code
            == 422
        )
        assert (
            client.post(
                "/api/audio-clip",
                headers=AUTH,
                json={"start": 0, "end": 1, "path": "relative.wav"},
            ).status_code
            == 422
        )
        assert (
            client.post(
                "/api/audio-clip",
                headers=AUTH,
                json={"start": 0, "end": 1, "target_dir": "../clips"},
            ).status_code
            == 422
        )
