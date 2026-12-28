"""sidecar 优雅关闭与内核退出收尾（内存生命周期专项 Phase 0）。

两条守卫：

1. `uvicorn.Config` 必须带 `timeout_graceful_shutdown`（缺陷 A-5）。不设的话，
   `<video>` 的 Range 长连接 / WebSocket 不会主动断，SIGTERM 会无限挂起，每次退出
   都撞满 Electron 那边 4 秒的强杀超时，sidecar 带着几 GB 模型被 SIGKILL。
2. `_lifespan` 退出必须**停掉空闲巡检线程并卸载全部已加载模型**（缺陷 A-6）。
   原先只调了 `app.state.tts.close()`，ASR / VAD / 对齐器 / 本机 LM Studio 模型
   全都留在内存里。
"""

from __future__ import annotations

from fastapi.testclient import TestClient

from server.__main__ import GRACEFUL_SHUTDOWN_S, build_server
from server.app import create_app
from server.config import ServerConfig

TOKEN = "shutdown-token"
AUTH = {"Authorization": f"Bearer {TOKEN}"}


def test_uvicorn_config_has_graceful_shutdown_budget():
    app = create_app(ServerConfig())
    server = build_server(app)
    assert server.config.timeout_graceful_shutdown == GRACEFUL_SHUTDOWN_S
    assert 0 < GRACEFUL_SHUTDOWN_S <= 3.0, "太长会让 ⌘Q 等满强杀超时，太短会丢刷盘"


class _FakeIdle:
    """`EngineIdleReleaser` 的替身：只记录被调了什么。"""

    def __init__(self) -> None:
        self.shutdown_calls: list[str] = []
        self.stop_calls = 0

    def shutdown(self, reason: str = "") -> list[str]:
        self.shutdown_calls.append(reason)
        return ["whisper"]

    def stop(self) -> None:
        self.stop_calls += 1


class _FakeTracker:
    def __init__(self) -> None:
        self.stopped = 0
        self.unload_calls: list[float] = []
        self.unload_kwargs: list[dict] = []

    def stop(self) -> None:
        self.stopped += 1

    def unload_managed(self, timeout: float = 2.0, respect_policy: bool = False) -> dict:
        self.unload_calls.append(timeout)
        self.unload_kwargs.append({"timeout": timeout, "respect_policy": respect_policy})
        return {"ok": True, "unloaded": ["qwen3-27b"]}


def test_lifespan_shutdown_stops_idle_thread_and_releases_models(tmp_path):
    config = ServerConfig(output_dir=tmp_path, settings_path=tmp_path / "settings.json")
    app = create_app(config)
    idle = _FakeIdle()
    tracker = _FakeTracker()
    app.state.jobs._idle = idle
    app.state.local_models = tracker

    with TestClient(app) as client:
        assert client.get("/api/health").status_code == 200

    assert idle.shutdown_calls, "退出必须停巡检线程并卸载 ASR 引擎"
    assert tracker.stopped == 1, "退出必须停掉本地模型的空闲巡检线程"
    assert tracker.unload_calls, "退出必须卸载 Kikusub 托管加载的本机模型"
    assert tracker.unload_kwargs[-1]["respect_policy"] is True


def test_shutdown_kernel_does_not_release_shared_twice(tmp_path, monkeypatch):
    from core import shared_release
    from core.engine_idle import EngineIdleReleaser
    from server.shutdown import shutdown_kernel

    calls = 0

    def fake_shared() -> list[str]:
        nonlocal calls
        calls += 1
        return ["vad"]

    monkeypatch.setattr(shared_release, "release_shared_caches", fake_shared)
    config = ServerConfig(output_dir=tmp_path, settings_path=tmp_path / "settings.json")
    app = create_app(config)
    idle = EngineIdleReleaser(
        release=lambda key: True,
        release_shared=fake_shared,
        autostart=False,
    )
    idle.touch("whisper")
    app.state.jobs._idle = idle
    app.state.local_models = _FakeTracker()

    summary = shutdown_kernel(app, reason="测试退出")
    assert calls == 1
    assert summary["asr"] == ["whisper"]
    assert summary["shared"] == ["vad"]


def test_shutdown_kernel_respects_auto_unload_off(tmp_path):
    from core import local_model_idle
    from server.shutdown import shutdown_kernel

    calls: list[tuple[str, str]] = []

    def spy(base_url, model):
        calls.append((base_url, model))
        return {"ok": True, "unloaded": [model]}

    tracker = local_model_idle.LocalModelIdleTracker(autostart=False, unload=spy)
    tracker.note_loaded("http://127.0.0.1:1234/v1", "qwen3-27b")
    local_model_idle.configure_from_settings({"auto_unload_local_llm_on_quit": False}, tracker)

    config = ServerConfig(output_dir=tmp_path, settings_path=tmp_path / "settings.json")
    app = create_app(config)
    app.state.jobs._idle = _FakeIdle()
    app.state.local_models = tracker

    summary = shutdown_kernel(app, reason="测试退出")
    assert summary["local_llm"] == []
    assert calls == []
    assert summary["errors"] == []


def test_shutdown_kernel_reports_what_it_released(tmp_path):
    from server.shutdown import shutdown_kernel

    config = ServerConfig(output_dir=tmp_path, settings_path=tmp_path / "settings.json")
    app = create_app(config)
    app.state.jobs._idle = _FakeIdle()
    app.state.local_models = _FakeTracker()

    summary = shutdown_kernel(app, reason="测试退出")
    assert summary["asr"] == ["whisper"]
    assert summary["local_llm"] == ["qwen3-27b"]
    assert summary["errors"] == []


def test_shutdown_kernel_survives_broken_components(tmp_path):
    """退出路径绝不能抛：任何一步炸掉都只记日志。"""
    from server.shutdown import shutdown_kernel

    class Boom:
        def shutdown(self, reason: str = "") -> list[str]:
            raise RuntimeError("boom")

        def stop(self) -> None:
            raise RuntimeError("boom")

        def unload_managed(self, timeout: float = 2.0, respect_policy: bool = False) -> dict:
            raise RuntimeError("boom")

    config = ServerConfig(output_dir=tmp_path, settings_path=tmp_path / "settings.json")
    app = create_app(config)
    app.state.jobs._idle = Boom()
    app.state.local_models = Boom()

    summary = shutdown_kernel(app)
    assert summary["errors"], "失败必须留痕"
    assert summary["asr"] == []


def test_memory_route_is_registered(tmp_path):
    config = ServerConfig(
        token=TOKEN, output_dir=tmp_path, settings_path=tmp_path / "settings.json"
    )
    app = create_app(config)
    with TestClient(app) as client:
        res = client.get("/api/system/memory", headers=AUTH)
    assert res.status_code == 200
    body = res.json()
    assert "rss_mb" in body and body["rss_mb"] > 0
    assert body["loaded_count"] >= 0
    keys = {row["key"] for row in body["loaded"]}
    assert {"asr", "vad", "aligner", "demucs", "tts"}.issubset(keys)


def test_memory_route_requires_token(tmp_path):
    config = ServerConfig(
        token=TOKEN, output_dir=tmp_path, settings_path=tmp_path / "settings.json"
    )
    app = create_app(config)
    with TestClient(app) as client:
        assert client.get("/api/system/memory").status_code == 401


def test_shared_release_never_imports_new_modules():
    """释放共享缓存不许把没加载的模块 import 起来。

    `core.align_layer` 顶层会 import `core.qwen_ctc` → torch（约 7 秒）。一个只做
    字幕核对的会话退出时，绝不能因为「释放」反而多出 350–600 MB 常驻内存。
    """
    import sys

    from core import shared_release

    before = set(sys.modules)
    shared_release.release_shared_caches()
    newly = {name for name in sys.modules if name not in before and name.startswith("core.")}
    assert newly == set(), f"释放路径不该 import 新模块：{sorted(newly)}"
