"""一次性 token 鉴权。

两种取 token 的方式：

1. `Authorization: Bearer <token>` —— 前端 fetch / CLI 走这条（XHR 能带自定义头）。
2. `?token=<token>` —— 仅浏览器原生媒体标签与 WebSocket 用（`<video>`/`<audio>`/`<img>`
   与 `WebSocket` 构造函数发不了自定义头）：`/media/*`、`/api/media/thumb`、
   `/api/lexicon/audio/{filename}`、`/ws/*`。其余 `/api/*` 只认 Bearer。

失败统一 401，不区分「没带」和「带错了」，避免给探测者额外信息。
"""

from __future__ import annotations

import hmac
from urllib.parse import urlsplit

from fastapi import HTTPException, Request, WebSocket, status

TOKEN_QUERY_PARAM = "token"

QUERY_TOKEN_PATH_PREFIXES = ("/media/", "/api/lexicon/audio/")
QUERY_TOKEN_EXACT_PATHS = frozenset({"/api/media/thumb"})


def _allows_query_token(path: str) -> bool:
    return path in QUERY_TOKEN_EXACT_PATHS or any(
        path.startswith(prefix) for prefix in QUERY_TOKEN_PATH_PREFIXES
    )


def _candidate_tokens(request: Request | WebSocket, *, allow_query: bool = True) -> list[str]:
    values: list[str] = []
    header = request.headers.get("authorization", "")
    if header.lower().startswith("bearer "):
        values.append(header[7:].strip())
    if allow_query:
        query_token = request.query_params.get(TOKEN_QUERY_PARAM)
        if query_token:
            values.append(query_token.strip())
    return values


def token_ok(request: Request | WebSocket, *, allow_query: bool = True) -> bool:
    expected = getattr(request.app.state, "token", "")
    if not expected:
        return False
    return any(
        hmac.compare_digest(candidate, expected)
        for candidate in _candidate_tokens(request, allow_query=allow_query)
    )


def require_token(request: Request) -> None:
    """FastAPI 依赖：所有 `/api/*` 路由挂这个；仅白名单媒体路径允许 `?token=`。"""
    if not token_ok(request, allow_query=_allows_query_token(request.url.path)):
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="invalid or missing token",
        )


def ws_origin_ok(websocket: WebSocket) -> bool:
    """校验 WebSocket 握手的 Origin（CSWSH 纵深防御）。

    - 无 Origin（原生客户端 / CLI / TestClient）、`null`（Electron file:// 页面）、
      `file://`（部分 Chromium 版本对 file:// 页面发送的 Origin）→ 放行；
    - 仅允许 http/https 且 host 为本机回环（127.0.0.1 / localhost / ::1）的 Origin；
    - 其余（含畸形 Origin：urlsplit 可能抛 ValueError）一律拒绝。
    """
    origin = (websocket.headers.get("origin") or "").strip()
    if not origin or origin == "null" or origin.startswith("file://"):
        return True
    try:
        parsed = urlsplit(origin)
    except ValueError:
        return False
    return parsed.scheme in {"http", "https"} and parsed.hostname in {"127.0.0.1", "localhost", "::1"}
