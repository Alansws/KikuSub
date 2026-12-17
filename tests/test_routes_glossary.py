"""专名总库与双模式提取 FastAPI 路由（`server.routes_glossary`）回归测试。"""

from __future__ import annotations

import json
from pathlib import Path
from unittest.mock import patch

import pytest

pytest.importorskip("fastapi")

from fastapi.testclient import TestClient  # noqa: E402

from core import glossary  # noqa: E402
from server.app import create_app  # noqa: E402
from server.config import ServerConfig  # noqa: E402

TOKEN = "test-token-routes-glossary"


@pytest.fixture()
def client(tmp_path: Path) -> TestClient:
    cfg = ServerConfig(
        token=TOKEN,
        output_dir=tmp_path,
        settings_path=tmp_path / "settings.json",
    )
    return TestClient(create_app(cfg))


def _headers(extra: dict[str, str] | None = None) -> dict[str, str]:
    out = {"Authorization": f"Bearer {TOKEN}"}
    if extra:
        out.update(extra)
    return out


def _import_sample_srt(client: TestClient, tmp_path: Path) -> None:
    srt_file = tmp_path / "sample.srt"
    srt_file.write_text(
        "1\n00:00:00,500 --> 00:00:02,000\n高橋先生、おはよう\n\n"
        "2\n00:00:02,500 --> 00:00:04,000\n雪乃も来たよ\n",
        encoding="utf-8",
    )
    r = client.post("/api/cues/import", headers=_headers(), json={"path": str(srt_file)})
    assert r.status_code == 200


def test_global_glossary_get_seed_save_and_promote(client: TestClient):
    r = client.get("/api/glossary/global", headers=_headers())
    assert r.status_code == 200
    assert r.json()["count"] == 0
    assert r.json()["starter_count"] == len(glossary.STARTER_GLOBAL_ENTITIES)

    # 一键导入常见日语人名种子
    r = client.post("/api/glossary/global", headers=_headers(), json={"seed_starter": True})
    assert r.status_code == 200
    assert r.json()["count"] == len(glossary.STARTER_GLOBAL_ENTITIES)

    # 沉淀当前工程词条到总库
    r = client.post(
        "/api/glossary/global/promote",
        headers=_headers(),
        json={
            "entities": [
                {"canonical": "雪野", "reading": "yukino", "target": "雪野", "aliases": ["雪乃"], "kind": "person"}
            ]
        },
    )
    assert r.status_code == 200
    assert r.json()["added"] == 1
    assert r.json()["total"] == len(glossary.STARTER_GLOBAL_ENTITIES) + 1

    # 显式清空总库
    r = client.post("/api/glossary/global", headers=_headers(), json={"entities": []})
    assert r.status_code == 200
    assert r.json()["count"] == 0


def test_global_glossary_match_empty_and_with_cues(client: TestClient, tmp_path: Path):
    # 空会话直接返回 0 命中
    r = client.post("/api/glossary/global/match", headers=_headers(), json={})
    assert r.status_code == 200
    assert r.json() == {"matches": [], "count": 0}

    # 导入种子并导入字幕
    client.post("/api/glossary/global", headers=_headers(), json={"seed_starter": True})
    _import_sample_srt(client, tmp_path)

    r = client.post("/api/glossary/global/match", headers=_headers(), json={})
    assert r.status_code == 200
    body = r.json()
    assert body["count"] >= 1
    assert body["matches"][0]["entity"]["canonical"] == "高橋"
    assert body["matches"][0]["hit_count"] == 1


def test_extract_prompt_and_parse_routes(client: TestClient, tmp_path: Path):
    _import_sample_srt(client, tmp_path)
    r = client.post("/api/glossary/extract-prompt", headers=_headers(), json={})
    assert r.status_code == 200
    assert r.json()["cue_count"] == 2
    assert "高橋先生" in r.json()["prompt"]

    r = client.post(
        "/api/glossary/extract-parse",
        headers=_headers(),
        json={"raw_text": '```json\n[{"canonical": "雪野", "target": "雪野", "aliases": ["雪乃"]}]\n```'},
    )
    assert r.status_code == 200
    assert r.json()["count"] == 1
    assert r.json()["candidates"][0]["canonical"] == "雪野"


def test_extract_via_api_requires_config_and_returns_candidates(client: TestClient, tmp_path: Path):
    _import_sample_srt(client, tmp_path)

    # 未配置 AI API 时返回清晰的 400 错误
    r = client.post("/api/glossary/extract", headers=_headers(), json={})
    assert r.status_code == 400
    assert "外部手动模式" in r.json()["detail"]

    # 写入非本地 API 配置但不传 key 仍返回 400
    settings_file = tmp_path / "settings.json"
    settings_file.write_text(
        json.dumps({"ai_base_url": "https://api.example.com/v1", "ai_model": "gpt-4o-mini"}),
        encoding="utf-8",
    )
    r = client.post("/api/glossary/extract", headers=_headers(), json={})
    assert r.status_code == 400

    # 传入 X-AI-Key 后成功调用提取
    with patch(
        "core.ai_client.chat_json",
        return_value={"entities": [{"canonical": "雪野", "target": "雪野", "aliases": ["雪乃"]}]},
    ):
        r = client.post(
            "/api/glossary/extract",
            headers=_headers({"X-AI-Key": "sk-test-key"}),
            json={},
        )
    assert r.status_code == 200
    assert r.json()["count"] == 1
    assert r.json()["candidates"][0]["canonical"] == "雪野"
