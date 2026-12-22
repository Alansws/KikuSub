"""稳定错误码注册表与统一错误响应的契约测试。

这些断言保护三件事：
1. 注册表本身自洽（code 唯一、与 key 一致、状态码合法）；
2. 响应体同时满足新客户端（`code`）与旧客户端（`detail` 是字符串）；
3. 未改造的 `HTTPException` 仍然逐字节兼容（只有 `detail`）。
"""

from __future__ import annotations

from pathlib import Path

import pytest

pytest.importorskip("fastapi")

from fastapi.testclient import TestClient  # noqa: E402

from server.app import create_app  # noqa: E402
from server.config import ServerConfig  # noqa: E402
from server.errors import ERRORS, ApiError, error_body, from_ai_error  # noqa: E402

TOKEN = "errors-token"
AUTH = {"Authorization": f"Bearer {TOKEN}"}


@pytest.fixture()
def client(tmp_path: Path) -> TestClient:
    config = ServerConfig(
        token=TOKEN,
        output_dir=tmp_path,
        settings_path=tmp_path / "settings.json",
    )
    return TestClient(create_app(config))


def test_registry_is_self_consistent():
    for key, spec in ERRORS.items():
        assert key == spec.code
        assert 400 <= spec.status <= 599, spec
        assert spec.message.strip(), spec
    codes = [spec.code for spec in ERRORS.values()]
    assert len(codes) == len(set(codes))


def test_error_body_keeps_detail_a_string():
    body = error_body(ApiError("JOB_BUSY"), request_id="abc123")
    assert body["detail"] == "当前有任务在跑"
    assert isinstance(body["detail"], str)
    assert body["code"] == "JOB_BUSY"
    assert body["request_id"] == "abc123"
    assert body["retryable"] is True
    assert body["details"] == {}


def test_unknown_code_is_rejected_early():
    with pytest.raises(KeyError):
        ApiError("NOT_A_REAL_CODE")


def test_message_override_wins_but_detail_stays_string():
    body = error_body(ApiError("MEDIA_MOVED", message="媒体文件已被移走：/x/y.mkv"))
    assert body["detail"] == "媒体文件已被移走：/x/y.mkv"
    assert body["message"] == body["detail"]


def test_ai_error_mapping_preserves_http_status():
    class FakeAiError(Exception):
        def __init__(self, status: int, kind: str = "") -> None:
            self.status = status
            self.kind = kind
            self.message = f"boom-{status}"

    assert from_ai_error(FakeAiError(401)).code == "AI_NOT_CONFIGURED"
    assert from_ai_error(FakeAiError(403)).code == "AI_AUTH_FAILED"
    assert from_ai_error(FakeAiError(429)).code == "AI_RATE_LIMITED"
    assert from_ai_error(FakeAiError(500)).code == "AI_UPSTREAM_ERROR"
    # 状态码保持改造前的 403 / 429 / 502，避免老客户端按状态分支时行为变化
    assert from_ai_error(FakeAiError(403)).status == 403
    assert from_ai_error(FakeAiError(401)).status == 502
    assert from_ai_error(FakeAiError(0, kind="timeout")).code == "AI_TIMEOUT"


def test_job_not_found_returns_code_and_detail(client: TestClient):
    resp = client.get("/api/jobs/does-not-exist", headers=AUTH)
    assert resp.status_code == 404
    body = resp.json()
    assert body["code"] == "JOB_NOT_FOUND"
    assert isinstance(body["detail"], str) and body["detail"]
    assert resp.headers.get("X-Request-Id")


def test_legacy_http_exception_is_unchanged(client: TestClient):
    """未改造的站点必须仍然只回 `detail`——否则旧客户端会看到不认识的字段。"""
    resp = client.get("/api/jobs/does-not-exist", headers={})
    assert resp.status_code == 401
    body = resp.json()
    assert set(body) == {"detail"}


def test_nonexistent_project_header_returns_404_not_500(client: TestClient):
    resp = client.get(
        "/api/session",
        headers={**AUTH, "X-Kikusub-Project": "prj_nonexistent"},
    )
    assert resp.status_code == 404
    body = resp.json()
    assert body["code"] == "PROJECT_NOT_FOUND"
    assert isinstance(body["detail"], str) and body["detail"]
