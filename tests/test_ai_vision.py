"""Step 3.2：本地全模态视觉探查（core/ai_vision.py + POST /api/ai/local-vision）。"""

from __future__ import annotations

import io
import json
import subprocess
import sys
from pathlib import Path

import pytest

from core import ai_client, ai_vision, evidence_frames

REPO_ROOT = Path(__file__).resolve().parent.parent


def _envelope(payload: dict | str) -> str:
    content = payload if isinstance(payload, str) else json.dumps(payload, ensure_ascii=False)
    return json.dumps({"choices": [{"message": {"content": content}}]}, ensure_ascii=False)


# --------------------------------------------------------------------------- core/ai_vision 纯内核


def test_parse_vision_result_whitelists_and_redacts_in_sensitive_mode():
    raw = {
        "mouth_moving": True,
        "speech_likely": True,
        "scene_changed": False,
        "has_onscreen_text": True,
        "onscreen_text": "SENSITIVE_EXPLICIT_CAPTION",
        "speaker_switched": False,
        "confidence": 0.9123,
        # 模型额外胡说八道的自由描述字段必须被彻底剥离
        "description": "SHOULD_NOT_LEAK",
        "reasoning": "ALSO_SHOULD_NOT_LEAK",
    }
    std = ai_vision.parse_vision_result(raw, sensitive=False)
    assert std == {
        "mouth_moving": True,
        "speech_likely": True,
        "scene_changed": False,
        "has_onscreen_text": True,
        "onscreen_text": "SENSITIVE_EXPLICIT_CAPTION",
        "speaker_switched": False,
        "confidence": 0.912,
    }
    assert "description" not in std and "reasoning" not in std

    sens = ai_vision.parse_vision_result(raw, sensitive=True)
    assert sens["has_onscreen_text"] is True
    assert sens["onscreen_text"] is None
    serialized = json.dumps(sens, ensure_ascii=False)
    assert "SENSITIVE_EXPLICIT_CAPTION" not in serialized
    assert "SHOULD_NOT_LEAK" not in serialized


def test_parse_vision_result_rejects_missing_required_booleans():
    with pytest.raises(ai_vision.VisionParseError):
        ai_vision.parse_vision_result({"mouth_moving": True})


def test_analyze_frames_strict_reasks_once_and_keeps_system_fixed(monkeypatch):
    seen = []

    def fake_post(url, payload, conf):
        seen.append(payload)
        if len(seen) == 1:
            return 200, _envelope({"mouth_moving": "maybe"})
        return 200, _envelope(
            {
                "mouth_moving": True,
                "speech_likely": True,
                "scene_changed": False,
                "has_onscreen_text": False,
                "onscreen_text": None,
                "speaker_switched": False,
                "confidence": 0.85,
            }
        )

    monkeypatch.setattr(ai_client, "_post", fake_post)
    cfg = ai_client.AiConfig(
        base_url="http://127.0.0.1:1234/v1",
        model="qwen2.5-vl-7b",
        allow_no_key=True,
    )
    out = ai_vision.analyze_frames(
        cfg,
        [b"\xff\xd8\xff\xd9"],
        question_kind="speech_check",
        start=10.0,
        end=13.0,
        timestamps=[10.2, 11.1, 12.0, 12.8],
        sensitive=True,
    )
    assert out["mouth_moving"] is True
    assert out["speech_likely"] is True
    assert out["confidence"] == 0.85
    assert len(seen) == 2
    assert seen[0]["messages"][0]["content"] == seen[1]["messages"][0]["content"]


def test_downscale_jpeg_max_edge_clamps_portrait_and_landscape():
    PIL = pytest.importorskip("PIL")
    from PIL import Image

    buf = io.BytesIO()
    Image.new("RGB", (600, 1400), color=(40, 80, 120)).save(buf, format="JPEG")
    scaled = ai_vision.downscale_jpeg_max_edge(buf.getvalue(), max_edge=768)
    with Image.open(io.BytesIO(scaled)) as img:
        assert max(img.size) <= 768


def test_ai_vision_core_boundary_clean_import():
    code = (
        "import sys, core.ai_vision\n"
        "leak = [m for m in ('fastapi', 'starlette', 'uvicorn', 'gradio') if m in sys.modules]\n"
        "sys.exit(1 if leak else 0)\n"
    )
    proc = subprocess.run([sys.executable, "-c", code], cwd=str(REPO_ROOT), capture_output=True)
    assert proc.returncode == 0, proc.stderr.decode("utf-8", "replace")


# --------------------------------------------------------------------------- /api/ai/local-vision 路由


pytest.importorskip("fastapi")
from fastapi.testclient import TestClient  # noqa: E402
from server.app import create_app  # noqa: E402
from server.config import ServerConfig  # noqa: E402

TOKEN = "vision-token"
AUTH = {"Authorization": f"Bearer {TOKEN}", "X-Kikusub-Actor": "cli"}


@pytest.fixture()
def vision_app(tmp_path: Path):
    settings_file = tmp_path / "settings.json"
    settings_file.write_text(
        json.dumps(
            {
                "ai_arbitrate_base_url": "http://127.0.0.1:1234/v1",
                "ai_arbitrate_model": "qwen2.5-vl-7b",
            }
        ),
        encoding="utf-8",
    )
    app = create_app(
        ServerConfig(
            token=TOKEN,
            output_dir=tmp_path,
            settings_path=settings_file,
        )
    )
    client = TestClient(app)
    media = tmp_path / "clip.mp4"
    media.write_bytes(b"fake-video")
    media_id = client.post("/api/media", headers=AUTH, json={"path": str(media)}).json()["id"]
    client.post("/api/session/bind", headers=AUTH, json={"media_id": media_id})
    return client


def test_local_vision_route_sanitizes_in_sensitive_mode(vision_app, monkeypatch):
    def fake_extract(media, *, start, end, count, grid, max_width, duration=None, timeout=60.0):
        assert grid is True
        assert max_width <= 768
        return [start + 0.2, end - 0.2], (2, 1), [b"\xff\xd8\xff\xe0MOCKJPEG\xff\xd9"]

    def fake_post(url, payload, conf):
        assert url == "http://127.0.0.1:1234/v1/chat/completions"
        return 200, _envelope(
            {
                "mouth_moving": True,
                "speech_likely": True,
                "scene_changed": False,
                "has_onscreen_text": True,
                "onscreen_text": "SECRET_SCREEN_TEXT",
                "speaker_switched": False,
                "confidence": 0.92,
                "free_description": "EXPLICIT_PROSE_NEVER_LEAK",
            }
        )

    monkeypatch.setattr(evidence_frames, "extract_range_frames", fake_extract)
    monkeypatch.setattr(ai_client, "_post", fake_post)

    # 先测 standard 模式保留中性 onscreen_text，但剥离自由描述字段
    r_std = vision_app.post(
        "/api/ai/local-vision",
        headers=AUTH,
        json={"start": 1.0, "end": 4.0, "frames": 2, "question_kind": "scene_text"},
    )
    assert r_std.status_code == 200, r_std.text
    d_std = r_std.json()
    assert d_std["mouth_moving"] is True
    assert d_std["onscreen_text"] == "SECRET_SCREEN_TEXT"
    assert "free_description" not in d_std
    assert "EXPLICIT_PROSE_NEVER_LEAK" not in r_std.text

    # 切到 sensitive 模式：onscreen_text 也必须被强制清空为 null，零自由文本、零图路径
    vision_app.post("/api/session/mode", headers=AUTH, json={"mode": "sensitive", "remember": False})
    r_sens = vision_app.post(
        "/api/ai/local-vision",
        headers=AUTH,
        json={"start": 1.0, "end": 4.0, "frames": 2, "question_kind": "speech_check"},
    )
    assert r_sens.status_code == 200, r_sens.text
    d_sens = r_sens.json()
    assert d_sens["sensitive"] is True
    assert d_sens["mouth_moving"] is True
    assert d_sens["speech_likely"] is True
    assert d_sens["has_onscreen_text"] is True
    assert d_sens["onscreen_text"] is None
    assert "SECRET_SCREEN_TEXT" not in r_sens.text
    assert "EXPLICIT_PROSE_NEVER_LEAK" not in r_sens.text
    assert "MOCKJPEG" not in r_sens.text
    assert "clip.mp4" not in r_sens.text

    # 验证外部 CLI 活动态已记录（供 GUI 展示）
    ws = vision_app.get("/api/workspace/status", headers=AUTH).json()
    assert ws["agent_activity"] is not None
    assert "本地视觉分析" in ws["agent_activity"]["label"]


def test_local_vision_route_blocks_remote_base_url(vision_app):
    res = vision_app.post(
        "/api/ai/local-vision",
        headers=AUTH,
        json={
            "start": 1.0,
            "end": 3.0,
            "base_url": "https://api.openai.com/v1",
            "model": "gpt-4o",
        },
    )
    assert res.status_code == 403


def test_local_vision_route_validates_inputs(vision_app):
    r_bad_kind = vision_app.post(
        "/api/ai/local-vision",
        headers=AUTH,
        json={"start": 1.0, "end": 3.0, "question_kind": "invalid_kind"},
    )
    assert r_bad_kind.status_code == 422

    r_bad_range = vision_app.post(
        "/api/ai/local-vision",
        headers=AUTH,
        json={"start": 5.0, "end": 3.0},
    )
    assert r_bad_range.status_code == 422
