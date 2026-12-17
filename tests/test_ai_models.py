"""AI 模型列表自动探测（core/ai_client.py::list_models + POST /api/ai/models）。"""

from __future__ import annotations

import json
import urllib.error
from io import BytesIO
from unittest.mock import patch

import pytest
from fastapi.testclient import TestClient

from core import ai_client
from server.app import ServerConfig, create_app


class _FakeResp:
    def __init__(self, payload: dict, status: int = 200) -> None:
        self.status = status
        self._raw = json.dumps(payload).encode("utf-8")

    def read(self) -> bytes:
        return self._raw

    def __enter__(self) -> "_FakeResp":
        return self

    def __exit__(self, *args: object) -> None:
        return None


def test_list_models_sorts_dedupes_and_falls_back_to_v1() -> None:
    calls: list[str] = []

    def fake_urlopen(req, timeout=5.0):
        calls.append(req.full_url)
        if req.full_url.endswith("/models") and "/v1/" not in req.full_url:
            raise urllib.error.HTTPError(req.full_url, 404, "Not Found", {}, BytesIO(b""))
        return _FakeResp({"data": [{"id": "gpt-4o"}, {"id": "deepseek-chat"}, {"id": "gpt-4o"}, {"id": ""}]})

    with patch("urllib.request.urlopen", side_effect=fake_urlopen):
        res = ai_client.list_models("https://example.com", "sk-secret")

    assert calls == ["https://example.com/models", "https://example.com/v1/models"]
    assert res["models"] == ["deepseek-chat", "gpt-4o"]
    assert res["host"] == "example.com"


def test_list_models_auth_error_does_not_leak_key() -> None:
    def fake_urlopen(req, timeout=5.0):
        raise urllib.error.HTTPError(req.full_url, 401, "Unauthorized", {}, BytesIO(b""))

    with patch("urllib.request.urlopen", side_effect=fake_urlopen):
        with pytest.raises(ai_client.AiError) as exc_info:
            ai_client.list_models("https://example.com/v1", "sk-super-secret")

    assert "sk-super-secret" not in exc_info.value.message
    assert exc_info.value.status == 401


def test_route_post_ai_models(tmp_path) -> None:
    app = create_app(ServerConfig(output_dir=tmp_path, token="tok"))
    client = TestClient(app)

    with patch(
        "core.ai_client.list_models",
        return_value={"models": ["model-a", "model-b"], "host": "127.0.0.1:1234"},
    ):
        resp = client.post(
            "/api/ai/models",
            headers={"Authorization": "Bearer tok", "X-AI-Key": "sk-abc"},
            json={"base_url": "http://127.0.0.1:1234/v1"},
        )
    assert resp.status_code == 200
    assert resp.json() == {"models": ["model-a", "model-b"], "host": "127.0.0.1:1234"}
