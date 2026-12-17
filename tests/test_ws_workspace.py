"""工作区实时事件推送 `/ws/workspace` 单元测试（Phase 5）。"""

from __future__ import annotations

import pytest
from fastapi.testclient import TestClient
from starlette.websockets import WebSocketDisconnect

from server.app import create_app
from server.config import ServerConfig
from server.ws_workspace import emit_workspace_event


@pytest.fixture()
def ws_client(tmp_path):
    cfg = ServerConfig(
        token="test-ws-token",
        output_dir=tmp_path / "outputs",
        settings_path=tmp_path / "settings.json",
    )
    app = create_app(cfg)
    with TestClient(app) as client:
        yield client, app


def test_ws_workspace_rejects_bad_token(ws_client):
    client, _app = ws_client
    with pytest.raises(WebSocketDisconnect) as exc_info:
        with client.websocket_connect("/ws/workspace?token=wrong"):
            pass
    assert exc_info.value.code == 4401


def test_ws_workspace_pushes_workspace_proposals_and_job_events(ws_client):
    client, app = ws_client
    with client.websocket_connect("/ws/workspace?token=test-ws-token") as ws:
        hello = ws.receive_json()
        assert hello["type"] == "connected"

        # 1) Session.bump() 触发 workspace_changed
        session = app.state.sessions.get("sid-ws-1")
        rev = session.bump("cues")
        ev = ws.receive_json()
        assert ev["type"] == "workspace_changed"
        assert ev["session_id"] == "sid-ws-1"
        assert ev["rev"] == rev
        assert ev["domains"] == ["cues"]

        # 2) emit_workspace_event 触发 proposals_changed
        emit_workspace_event(app, {"type": "proposals_changed", "session_id": "sid-ws-1", "kind": "polish"})
        ev2 = ws.receive_json()
        assert ev2["type"] == "proposals_changed"
        assert ev2["session_id"] == "sid-ws-1"
        assert ev2["kind"] == "polish"

        # 3) JobManager 任务触发 job_progress
        def _quick_job(job, progress):
            progress(0.5, "halfway")
            return {"ok": True}

        app.state.jobs.start_custom_job("custom", "ws-test", _quick_job, session_id="sid-ws-1")
        seen_types = []
        for _ in range(5):
            msg = ws.receive_json()
            if msg["type"] == "job_progress":
                seen_types.append(msg.get("event"))
                if msg.get("event") == "done":
                    break
        assert "start" in seen_types
        assert "done" in seen_types
