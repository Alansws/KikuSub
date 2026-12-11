"""G4 轨 B：`/api/params` 与 `/api/chapters` 的响应模型必须**逐字段无损**。

给端点加 `response_model` 是唯一能让响应侧进 OpenAPI 的办法，但它有一个安静的
副作用：模型里多一个字段 → 响应多出 `null`；少一个字段 → 数据被丢掉。
两种都不会报错，只会让前端某天拿到 `undefined`。所以这里做两件事：

1. `/api/params`：HTTP 响应 JSON 必须与 `core/params.schema()` 的原始字典**完全相等**；
2. `/api/chapters`：响应的键集必须与模型字段集完全相同，且 `model_dump()` 能原样回放
   （证明没有类型强转：`5` 不会变 `5.0`，`None` 不会消失）。

再顺带断言 OpenAPI 里这两个端点真的挂上了结构化 schema——否则生成器拿不到它们，
轨 B 等于没做。
"""

from __future__ import annotations

import json
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from core import chapters as chapter_store
from core import params as param_specs
from core.chapters import ChapterMark
from server.app import create_app
from server.config import ServerConfig

AUTH = {"Authorization": "Bearer test-token"}


@pytest.fixture
def client(tmp_path: Path) -> TestClient:
    settings_path = tmp_path / "settings.json"
    settings_path.write_text(
        json.dumps({"chapter_name_template": "章节{num}", "chapter_auto_renumber": True}),
        encoding="utf-8",
    )
    app = create_app(
        ServerConfig(token="test-token", output_dir=tmp_path, settings_path=settings_path)
    )
    media = tmp_path / "sample.mp4"
    media.write_bytes(b"fake-media")
    from server.media import MediaInfo

    app.state.media._items["m1"] = MediaInfo(
        id="m1", path=media, name=media.name, size=10, duration=3600.0
    )
    session = app.state.sessions.get(None)
    session.media_path = str(media)
    session.media_id = "m1"
    session.sync_chapters(media_path=str(media), output_dir=tmp_path, duration=3600.0)
    session.set_chapters(
        [
            ChapterMark(id="m-a", start=200.0, end=600.0, title="章节四"),
            ChapterMark(id="m-b", start=1200.0, end=2000.0, title="章节一"),
        ],
        label="初始章节",
        duration=3600.0,
    )
    return TestClient(app, headers={**AUTH, "X-Kikusub-Session": session.id})


def test_params_response_is_byte_identical_to_schema(client: TestClient) -> None:
    """`/api/params` 加了模型之后，返回体必须与 `params.schema()` 一模一样。"""
    resp = client.get("/api/params")
    assert resp.status_code == 200
    assert resp.json() == param_specs.schema(), "响应模型改变了 /api/params 的返回体"


def test_chapters_get_response_matches_model(client: TestClient) -> None:
    from server.routes_chapters import ChaptersPayloadResponse

    resp = client.get("/api/chapters")
    assert resp.status_code == 200
    data = resp.json()
    assert set(data) == set(ChaptersPayloadResponse.model_fields), (
        "GET /api/chapters 的键集与模型字段集不一致：多出的会被丢掉，少的会被补成 null"
    )
    assert ChaptersPayloadResponse.model_validate(data).model_dump() == data


def test_chapters_post_response_matches_model(client: TestClient) -> None:
    from server.routes_chapters import ChaptersSaveResponse

    body = {
        "marks": [
            {"id": "m-a", "start": 200.0, "end": 600.0, "title": "章节四"},
            {"id": "m-b", "start": 1200.0, "end": 2000.0, "title": "章节一"},
        ],
        "label": "改标题",
        "auto_renumber": False,
    }
    resp = client.post("/api/chapters", json=body)
    assert resp.status_code == 200
    data = resp.json()
    assert set(data) == set(ChaptersSaveResponse.model_fields)
    assert ChaptersSaveResponse.model_validate(data).model_dump() == data


def test_chapters_empty_state_matches_model(tmp_path: Path) -> None:
    """没有媒体时的空态也要过模型：`media_path` 是 `""`、`active_scope` 是 `None`。"""
    from server.routes_chapters import ChaptersPayloadResponse

    app = create_app(ServerConfig(token="test-token", output_dir=tmp_path))
    client = TestClient(app, headers=AUTH)
    resp = client.get("/api/chapters")
    assert resp.status_code == 200
    data = resp.json()
    assert data["media_path"] == ""
    assert data["active_scope"] is None
    assert ChaptersPayloadResponse.model_validate(data).model_dump() == data


def test_openapi_exposes_both_response_models() -> None:
    """轨 B 的意义：这两个端点在 OpenAPI 里必须有结构化 200 schema。"""
    schema = create_app().openapi()
    names = schema["components"]["schemas"]
    for name in ("ParamsSchemaResponse", "ChaptersPayloadResponse", "ChaptersSaveResponse"):
        assert name in names, f"{name} 没进 components.schemas"

    def ok_schema(path: str, method: str) -> dict:
        return schema["paths"][path][method]["responses"]["200"]["content"]["application/json"]["schema"]

    for path, method, model in (
        ("/api/params", "get", "ParamsSchemaResponse"),
        ("/api/chapters", "get", "ChaptersPayloadResponse"),
        ("/api/chapters", "post", "ChaptersSaveResponse"),
    ):
        assert ok_schema(path, method).get("$ref", "").endswith("/" + model), (
            f"{method.upper()} {path} 的 200 schema 没有指向 {model}"
        )


def test_chapter_store_is_untouched_by_models() -> None:
    """模型只是描述层：`to_dict()` 的键集不能被它反向影响（防止有人「顺手对齐」）。"""
    mark = ChapterMark(id="x", start=1.0, end=2.0, title="t")
    assert set(mark.to_dict()) == {"id", "start", "end", "title", "start_tc", "end_tc", "range_tc"}
    assert chapter_store.MAX_MARKS > 0
