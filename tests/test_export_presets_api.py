"""导出预设端点 + 文件名预览（E4 / E5，服务层）。

预设端点不依赖媒体，所以这组用例只起一个空 app；文件名预览需要一条真媒体
（走 ffmpeg 生成 3 秒彩条），与 `test_export.py` 同口径按环境 skip。
"""

from __future__ import annotations

import shutil
import subprocess
from pathlib import Path

import pytest

pytest.importorskip("fastapi")

from fastapi.testclient import TestClient  # noqa: E402

from core import export_presets  # noqa: E402
from server.app import create_app  # noqa: E402
from server.config import ServerConfig  # noqa: E402

TOKEN = "preset-token"
AUTH = {"Authorization": f"Bearer {TOKEN}"}


@pytest.fixture()
def client(tmp_path: Path, monkeypatch) -> TestClient:
    # 预设文件落在临时目录：绝不碰用户真实的 export_presets.json。
    monkeypatch.setattr(
        export_presets, "EXPORT_PRESETS_PATH", tmp_path / "export_presets.json"
    )
    app = create_app(
        ServerConfig(token=TOKEN, output_dir=tmp_path, settings_path=tmp_path / "settings.json")
    )
    return TestClient(app)


def test_presets_list_includes_builtins(client: TestClient):
    res = client.get("/api/export/presets", headers=AUTH)
    assert res.status_code == 200, res.text
    presets = res.json()["presets"]
    assert [item["id"] for item in presets][:3] == [
        "builtin:daily",
        "builtin:archive",
        "builtin:remux",
    ]
    assert presets[0]["config"]["mode"] == "burn"


def test_preset_save_update_delete_roundtrip(client: TestClient):
    created = client.post(
        "/api/export/presets",
        headers=AUTH,
        json={
            "name": "我的 B站预设",
            "note": "CQ 42",
            "config": {"mode": "burn", "resolution": "1080p", "codec": "hevc", "quality": 42},
        },
    )
    assert created.status_code == 201, created.text
    body = created.json()
    preset = body["preset"]
    assert preset["id"].startswith("user:")
    assert preset["config"]["quality"] == 42

    updated = client.post(
        "/api/export/presets",
        headers=AUTH,
        json={
            "id": preset["id"],
            "name": "我的 B站预设",
            "config": {"mode": "burn", "quality": 60},
        },
    )
    assert updated.status_code == 201, updated.text
    assert updated.json()["preset"]["config"]["quality"] == 60

    removed = client.delete(f"/api/export/presets/{preset['id']}", headers=AUTH)
    assert removed.status_code == 200
    assert all(item["id"] != preset["id"] for item in removed.json()["presets"])


def test_builtin_preset_cannot_be_deleted(client: TestClient):
    res = client.delete("/api/export/presets/builtin:daily", headers=AUTH)
    assert res.status_code == 422
    assert "出厂预设" in res.json()["detail"]


def test_bad_preset_config_is_rejected(client: TestClient):
    res = client.post(
        "/api/export/presets",
        headers=AUTH,
        json={"name": "坏画质", "config": {"quality": 999}},
    )
    assert res.status_code == 422


def _ffmpeg_available() -> bool:
    return bool(shutil.which("ffmpeg") and shutil.which("ffprobe"))


@pytest.mark.skipif(not _ffmpeg_available(), reason="需要 ffmpeg/ffprobe")
def test_plan_returns_planned_filename_and_honours_output_name(tmp_path: Path):
    video = tmp_path / "DJI_0010.mp4"
    subprocess.run(
        [
            "ffmpeg", "-hide_banner", "-loglevel", "error", "-y",
            "-f", "lavfi", "-i", "color=c=0x203040:size=640x360:rate=24:duration=2",
            "-pix_fmt", "yuv420p", "-c:v", "libx264", str(video),
        ],
        check=True,
    )
    client = TestClient(
        create_app(
            ServerConfig(token=TOKEN, output_dir=tmp_path, settings_path=tmp_path / "settings.json")
        )
    )
    media = client.post("/api/media", headers=AUTH, json={"path": str(video)}).json()
    base = {"media_id": media["id"], "mode": "soft", "resolution": "1080p", "codec": "hevc"}

    default = client.post("/api/export/plan", headers=AUTH, json=base)
    assert default.status_code == 200, default.text
    name = default.json()["plan"]["planned_filename"]
    # 源片只有 640×360：文件名按实际短边落字，不骗人
    assert name == "DJI_0010.360p.cq38.hevc.mp4"

    custom = client.post(
        "/api/export/plan",
        headers=AUTH,
        json={**base, "output_name": "我的成片/第1话"},
    )
    assert custom.status_code == 200, custom.text
    assert custom.json()["plan"]["planned_filename"] == "我的成片第1话.mp4"

    templated = client.post(
        "/api/export/plan",
        headers=AUTH,
        json={**base, "name_template": "{stem}-{res}-{rate}{ext}"},
    )
    assert templated.status_code == 200, templated.text
    assert templated.json()["plan"]["planned_filename"] == "DJI_0010-360p-cq38.mp4"
