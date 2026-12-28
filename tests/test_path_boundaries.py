"""Core 与 Server 路径边界回归测试。"""

from __future__ import annotations

import json
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from core import asset_snapshots, relay
from core.project_registry import ProjectRegistry
from core.subtitles import SubtitleCue
from server.app import create_app
from server.config import ServerConfig

TOKEN = "path-boundary-token"
AUTH = {"Authorization": f"Bearer {TOKEN}"}


def _cues() -> list[SubtitleCue]:
    return [
        SubtitleCue(0.5, 1.8, "セリフ一"),
        SubtitleCue(2.0, 3.4, "セリフ二"),
    ]


@pytest.mark.parametrize("bad_name", ["../secret.txt", "sub/a.txt", "..", "."])
def test_relay_import_rejects_traversal_and_nested_names(tmp_path: Path, bad_name: str):
    out_dir = tmp_path / "relay_pkg"
    cues = _cues()
    relay.export_relay_bundle(out_dir, cues, kind="polish", batch_size=10)
    manifest_path = out_dir / "manifest.json"
    manifest = json.loads(manifest_path.read_text("utf-8"))
    manifest["batches"][0]["output_file"] = bad_name
    manifest_path.write_text(json.dumps(manifest, ensure_ascii=False), encoding="utf-8")

    with pytest.raises(relay.RelayError) as exc_info:
        relay.import_relay_bundle(out_dir, cues)
    assert exc_info.value.status == 422


def test_relay_import_rejects_absolute_output_file(tmp_path: Path):
    out_dir = tmp_path / "relay_pkg"
    cues = _cues()
    relay.export_relay_bundle(out_dir, cues, kind="polish", batch_size=10)
    outside = tmp_path / "secret.txt"
    outside.write_text("secret", encoding="utf-8")
    manifest_path = out_dir / "manifest.json"
    manifest = json.loads(manifest_path.read_text("utf-8"))
    manifest["batches"][0]["output_file"] = str(outside)
    manifest_path.write_text(json.dumps(manifest, ensure_ascii=False), encoding="utf-8")

    with pytest.raises(relay.RelayError) as exc_info:
        relay.import_relay_bundle(out_dir, cues)
    assert exc_info.value.status == 422


def test_relay_import_rejects_symlink_escape(tmp_path: Path):
    out_dir = tmp_path / "relay_pkg"
    cues = _cues()
    relay.export_relay_bundle(out_dir, cues, kind="polish", batch_size=10)
    outside = tmp_path / "outside.txt"
    outside.write_text("outside", encoding="utf-8")
    manifest = json.loads((out_dir / "manifest.json").read_text("utf-8"))
    out_file = out_dir / manifest["batches"][0]["output_file"]
    out_file.unlink(missing_ok=True)
    out_file.symlink_to(outside)

    with pytest.raises(relay.RelayError) as exc_info:
        relay.import_relay_bundle(out_dir, cues)
    assert exc_info.value.status == 422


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
