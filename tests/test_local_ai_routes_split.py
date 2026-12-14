"""2026-12-14（T6）：本地 AI 路由拆出 `routes_ai_local.py` 后的兼容导出守卫。

大文件 `server/routes_ai.py` 只许变短；本地视觉 / 本地短批 / 本机模型这一域
（约 1,700 行）搬进 `routes_ai_local.py`，`routes_ai.py` 以显式 import 再导出，
保证既有调用方（`routes_session.active_local_batch`、`tests/test_server_dual.py`
的 `_aligned_b_refs`、`app.py` 的 router 装配）路径不变。
"""

from __future__ import annotations

from server import routes_ai
from server import routes_ai_local


def test_router_is_assembled_from_local_module():
    # 两条仍共用同一个 router：app.py 只 include 一次，不重复注册。
    assert routes_ai.router is routes_ai_local.router
    paths = {getattr(route, "path", "") for route in routes_ai.router.routes}
    for path in (
        "/api/ai/local-vision",
        "/api/ai/local-vision/ocr",
        "/api/ai/local-batch",
        "/api/ai/local-batch/cancel",
        "/api/ai/local-traces",
        "/api/ai/local-model/status",
        "/api/ai/local-model/load",
    ):
        assert path in paths, path


def test_local_handlers_live_in_local_module():
    # 兼容导出只保留真正仍被其他模块引用的公开符号（active_local_batch）；其余
    # 处理器归属 `routes_ai_local`，旧测试改从新模块导入。
    import importlib
    session_routes = importlib.import_module("server.routes_session")
    assert session_routes.active_local_batch is routes_ai_local.active_local_batch
    for name in (
        "_aligned_b_refs",
        "local_batch_run",
        "LocalVisionOcrRequest",
        "local_vision_ocr",
    ):
        assert getattr(routes_ai_local, name) is not None
        assert not hasattr(routes_ai, name), f"{name} 不该在 routes_ai 里继续留一份"


def test_local_module_owns_no_private_cross_route_imports():
    # P4 的同一口径：新路由只从 payloads / deps / errors 等共享层借实现。
    source = (__import__("pathlib").Path(routes_ai_local.__file__)).read_text(encoding="utf-8")
    assert "from .routes_ai import" not in source
    assert "from .routes_cues import" not in source
