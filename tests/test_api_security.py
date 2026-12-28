"""API 鉴权缺口与 CORS 白名单回归守卫。"""

from __future__ import annotations

import pytest
from fastapi.routing import APIRoute
from fastapi.testclient import TestClient

from server.app import create_app
from server.config import ServerConfig
from server.security import require_token

TOKEN = "security-test-token"
AUTH = {"Authorization": f"Bearer {TOKEN}"}


@pytest.fixture()
def client(tmp_path):
    cfg = ServerConfig(
        token=TOKEN,
        output_dir=tmp_path / "outputs",
        settings_path=tmp_path / "settings.json",
    )
    app = create_app(cfg)
    with TestClient(app) as c:
        yield c, app


def _iter_http_routes(app):
    """FastAPI 0.162：app.routes 含 _IncludedRouter 包装，必须展开 effective contexts。"""
    for route in app.routes:
        if isinstance(route, APIRoute):
            yield route.path, set(route.methods or ()), route.dependant
            continue
        contexts = getattr(route, "effective_route_contexts", None)
        if callable(contexts):
            for ctx in contexts():
                if isinstance(ctx.original_route, APIRoute):
                    yield ctx.path, set(ctx.methods or ()), ctx.dependant


def _has_require_token(dependant) -> bool:
    stack = list(dependant.dependencies)
    while stack:
        dep = stack.pop()
        if dep.call is require_token:
            return True
        stack.extend(dep.dependencies)
    return False


def test_all_api_routes_are_fail_closed(client):
    _c, app = client
    routes = list(_iter_http_routes(app))
    assert len(routes) >= 300, f"路由枚举疑似失效：只发现 {len(routes)} 条 HTTP 路由"
    assert any(path == "/api/cues/resplit" for path, _m, _d in routes)
    unprotected = [
        (path, sorted(methods))
        for path, methods, dependant in routes
        if path.startswith("/api/")
        and path != "/api/health"
        and not _has_require_token(dependant)
    ]
    assert unprotected == [], f"以下 /api/* 路由未挂 require_token：{unprotected}"


def test_cues_resplit_requires_bearer(client):
    c, _app = client
    body = {"indices": [0], "at": 1.0, "left_text": "a", "right_text": "b"}
    assert c.post("/api/cues/resplit", json=body).status_code == 401
    assert c.post(f"/api/cues/resplit?token={TOKEN}", json=body).status_code == 401
    assert c.post("/api/cues/resplit", json=body, headers=AUTH).status_code != 401


def test_api_rejects_query_token_but_accepts_bearer(client):
    c, _app = client
    for path in ("/api/session", "/api/rescue/status"):
        assert c.get(f"{path}?token={TOKEN}").status_code == 401, path
        assert c.get(path, headers=AUTH).status_code == 200, path


def test_whitelisted_media_routes_accept_query_token(client):
    c, _app = client
    thumb = "/api/media/thumb"
    assert c.get(f"{thumb}?path=/nonexistent&token={TOKEN}").status_code == 404
    assert c.get(f"{thumb}?path=/nonexistent").status_code == 401
    audio = "/api/lexicon/audio/lex_00000000_000000.ogg"
    assert c.get(f"{audio}?token={TOKEN}").status_code == 404
    assert c.get(audio).status_code == 401


def test_cors_allows_loopback_and_null_only(client):
    c, _app = client
    for origin in ("null", "http://127.0.0.1:5173", "http://localhost:5173"):
        r = c.get("/api/health", headers={"Origin": origin})
        assert r.headers.get("access-control-allow-origin") == origin, origin
    r = c.get("/api/health", headers={"Origin": "https://evil.example"})
    assert "access-control-allow-origin" not in r.headers
    pre = c.options(
        "/api/health",
        headers={
            "Origin": "http://127.0.0.1:5173",
            "Access-Control-Request-Method": "POST",
            "Access-Control-Request-Headers": "authorization",
        },
    )
    assert pre.status_code == 200
    assert pre.headers.get("access-control-allow-origin") == "http://127.0.0.1:5173"
    bad = c.options(
        "/api/health",
        headers={"Origin": "https://evil.example", "Access-Control-Request-Method": "POST"},
    )
    assert bad.status_code == 400
    assert "access-control-allow-origin" not in bad.headers
