"""翻译风格记忆库接口（`/api/style-memory*`）与翻译提示词注入的服务端契约。"""

from __future__ import annotations

from pathlib import Path

import pytest

pytest.importorskip("fastapi")

from fastapi.testclient import TestClient  # noqa: E402

from server.app import create_app  # noqa: E402
from server.config import ServerConfig  # noqa: E402

TOKEN = "style-token"
AUTH = {"Authorization": f"Bearer {TOKEN}"}

CUES = [
    {"start": 0.5, "end": 1.5, "text": "おはよう"},
    {"start": 2.0, "end": 3.0, "text": "我慢汁出ちゃってるなの？"},
]
AI_TEXTS = ["早上好", "先走汁都流出来啦？"]
HUMAN_TEXTS = ["早上好", "前列腺液都流出来了？"]

EXAMPLE = {
    "jp": "我慢汁出ちゃってるなの？",
    "bad_zh": "先走汁都流出来啦？",
    "good_zh": "前列腺液都流出来了？",
    "pinned": True,
    "terms": ["我慢汁"],
}


@pytest.fixture()
def client(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> TestClient:
    monkeypatch.setenv("KIKUSUB_STYLE_MEMORY_PATH", str(tmp_path / "translation_style.json"))
    app = create_app(
        ServerConfig(
            token=TOKEN,
            output_dir=tmp_path,
            settings_path=tmp_path / "settings.json",
        )
    )
    test_client = TestClient(app)
    media = tmp_path / "ep.mp4"
    media.write_bytes(b"v")
    mid = test_client.post("/api/media", headers=AUTH, json={"path": str(media)}).json()["id"]
    test_client.post("/api/session/bind", headers=AUTH, json={"media_id": mid})
    assert test_client.post("/api/cues", headers=AUTH, json={"cues": CUES}).status_code == 200
    return test_client


def _seed(client: TestClient) -> dict:
    assert client.post("/api/style-memory/examples", headers=AUTH, json={"card": EXAMPLE}).status_code == 200
    return client.get("/api/style-memory", headers=AUTH).json()


def _apply_ai(client: TestClient, texts: list[str]) -> None:
    res = client.post(
        "/api/translations",
        headers=AUTH,
        json={"lang": "zh-Hans", "texts": texts},
    )
    assert res.status_code in (200, 201), res.text


def test_get_empty_store_has_shape(client: TestClient):
    body = client.get("/api/style-memory", headers=AUTH).json()
    assert body["version"] == 1
    assert [row["id"] for row in body["profiles"]] == ["default"]
    assert body["examples"] == []
    assert body["stats"]["examples"] == 0
    assert body["stats"]["avg_pass_rate"] == 0.0


def test_example_crud_and_pin(client: TestClient):
    body = _seed(client)
    assert body["stats"]["examples"] == 1
    example = body["examples"][0]
    assert example["pinned"] is True

    pinned = client.post(
        f"/api/style-memory/examples/{example['id']}/pin",
        headers=AUTH,
        json={"pinned": False},
    )
    assert pinned.status_code == 200
    assert client.get("/api/style-memory", headers=AUTH).json()["examples"][0]["pinned"] is False

    deleted = client.delete(f"/api/style-memory/examples/{example['id']}", headers=AUTH)
    assert deleted.status_code == 200
    assert deleted.json()["stats"]["examples"] == 0


def test_import_text_and_profiles_and_term_prefs(client: TestClient):
    text = "原文一；错译一；好译一\n原文二\t错译二\t好译二\n"
    imported = client.post(
        "/api/style-memory/import", headers=AUTH, json={"text": text}
    )
    assert imported.status_code == 200, imported.text
    assert imported.json()["imported"] == 2

    profile = client.post(
        "/api/style-memory/profiles", headers=AUTH, json={"name": "成人互动"}
    ).json()["profiles"][-1]
    assert profile["name"] == "成人互动"

    pref = client.post(
        "/api/style-memory/term-prefs",
        headers=AUTH,
        json={"profile": profile["id"], "jp": "我慢汁", "prefer": "前列腺液"},
    )
    assert pref.status_code == 200, pref.text
    pref_id = pref.json()["term_prefs"][0]["id"]

    deleted = client.delete(f"/api/style-memory/term-prefs/{pref_id}", headers=AUTH)
    assert deleted.status_code == 200
    assert deleted.json()["term_prefs"] == []


def test_candidates_track_ai_initial_vs_human(client: TestClient):
    _seed(client)
    # 应用一版 AI 译文（首轮：整轨应用记下 ai_initial）
    _apply_ai(client, AI_TEXTS)
    # 人工只改第二句
    patched = client.patch(
        "/api/translations/zh-Hans/1",
        headers=AUTH,
        json={"text": HUMAN_TEXTS[1]},
    )
    assert patched.status_code == 200, patched.text

    track = client.get("/api/translations", headers=AUTH).json()["items"][0]
    assert track["ai_initial"] == AI_TEXTS, "AI 初译快照要随轨回给本机 GUI"

    body = client.get("/api/style-memory/candidates", headers=AUTH).json()
    assert body["lang"] == "zh-Hans"
    assert body["with_ai"] == 2
    assert body["accepted"] == 1
    assert body["pass_rate"] == 0.5
    # 已入库的这条不再作为候选
    assert body["candidates"] == []

    # 换一条未入库的人工改法 → 出现候选
    client.patch(
        "/api/translations/zh-Hans/1",
        headers=AUTH,
        json={"text": "前列腺液都溢出来了？"},
    )
    body = client.get("/api/style-memory/candidates", headers=AUTH).json()
    assert len(body["candidates"]) == 1
    assert body["candidates"][0]["bad_zh"] == AI_TEXTS[1]
    assert body["candidates"][0]["good_zh"] == "前列腺液都溢出来了？"


def test_preview_match_and_prompt_injection(client: TestClient):
    _seed(client)
    preview = client.post(
        "/api/style-memory/preview-match",
        headers=AUTH,
        json={"profile": "default", "from_index": 2, "to_index": 2},
    )
    assert preview.status_code == 200, preview.text
    body = preview.json()
    assert body["preview"]["count"] >= 1
    assert "【翻译风格校准示例" in body["block"]
    assert "我慢汁 → 前列腺液" not in body["block"]  # 未收录词偏好时不硬编

    prompt = client.get(
        "/api/ai/prompt?kind=translate&style_profile=default", headers=AUTH
    ).json()
    assert "【翻译风格校准示例" in prompt["prompt"]
    assert prompt["style_count"] >= 1

    plain = client.get("/api/ai/prompt?kind=translate", headers=AUTH).json()
    assert "个人词库" not in plain["prompt"]
    assert "翻译风格校准示例" not in plain["prompt"]
    assert plain["style_count"] == 0

    # 润色不吃风格库（串题材的代价比收益大）
    polish = client.get(
        "/api/ai/prompt?kind=polish&style_profile=default", headers=AUTH
    ).json()
    assert "翻译风格校准示例" not in polish["prompt"]


def test_distill_prompt_and_export(client: TestClient, tmp_path: Path):
    _seed(client)
    distill = client.post(
        "/api/style-memory/distill-prompt",
        headers=AUTH,
        json={"base_prompt": "把日语字幕译成简体中文。"},
    )
    assert distill.status_code == 200, distill.text
    assert distill.json()["count"] == 1
    assert "我慢汁出ちゃってるなの？" in distill.json()["prompt"]

    target = tmp_path / "style.tsv"
    exported = client.get(
        "/api/style-memory/export",
        headers=AUTH,
        params={"format": "tsv", "out": str(target)},
    )
    assert exported.status_code == 200, exported.text
    assert exported.json()["count"] == 1
    assert target.read_text(encoding="utf-8").startswith("原文\tAI 初译")


def test_film_metrics(client: TestClient):
    _seed(client)
    _apply_ai(client, AI_TEXTS)
    client.patch("/api/translations/zh-Hans/1", headers=AUTH, json={"text": HUMAN_TEXTS[1]})
    res = client.post(
        "/api/style-memory/film-metrics",
        headers=AUTH,
        json={"total_cues": 2, "ai_accepted_as_is": 1, "profile": "default"},
    )
    assert res.status_code == 200, res.text
    stats = res.json()["stats"]
    assert stats["films"] == 1
    assert stats["avg_pass_rate"] == 0.5
