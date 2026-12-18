"""UI 语义遥控桥（`server/routes_ui_bridge.py`）与 `kikusub ui` CLI 单元测试。"""

from __future__ import annotations

import base64
import threading

import pytest
from fastapi.testclient import TestClient

from core.sensitive import MODE_SENSITIVE
from server.app import create_app
from server.config import ServerConfig
from tools.kikusub import kikusub as cli


TOKEN = "test-ui-bridge-token"
HEADERS = {"Authorization": f"Bearer {TOKEN}", "x-kikusub-session": "sid-ui-1"}
PNG_1X1_B64 = (
    "iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mNk"
    "+A8AAQUBAScY42YAAAAASUVORK5CYII="
)


@pytest.fixture()
def ui_app(tmp_path):
    cfg = ServerConfig(
        token=TOKEN,
        output_dir=tmp_path / "outputs",
        settings_path=tmp_path / "settings.json",
    )
    app = create_app(cfg)
    with TestClient(app) as client:
        yield client, app


def test_ui_command_returns_503_without_ws_subscriber(ui_app):
    client, _app = ui_app
    resp = client.post(
        "/api/ui/command",
        headers=HEADERS,
        json={"action": "ui.state", "params": {}},
    )
    assert resp.status_code == 503
    assert "GUI" in resp.json()["detail"]


def test_ui_command_ws_roundtrip_and_reply(ui_app):
    client, _app = ui_app
    with client.websocket_connect(f"/ws/workspace?token={TOKEN}") as ws:
        hello = ws.receive_json()
        assert hello["type"] == "connected"

        result_box: dict = {}

        def _post_cmd():
            r = client.post(
                "/api/ui/command",
                headers=HEADERS,
                json={"action": "ui.goto", "params": {"view": "review"}, "timeout_s": 5.0},
            )
            result_box["status"] = r.status_code
            result_box["body"] = r.json()

        t = threading.Thread(target=_post_cmd, daemon=True)
        t.start()

        ev = ws.receive_json()
        assert ev["type"] == "ui_command"
        assert ev["action"] == "ui.goto"
        assert ev["params"] == {"view": "review"}

        reply_resp = client.post(
            "/api/ui/reply",
            headers=HEADERS,
            json={"id": ev["id"], "ok": True, "data": {"view": "review", "cueCount": 5}},
        )
        assert reply_resp.status_code == 200
        assert reply_resp.json()["accepted"] is True

        t.join(timeout=3.0)
        assert result_box["status"] == 200
        assert result_box["body"]["ok"] is True
        assert result_box["body"]["data"]["view"] == "review"


def test_ui_command_timeout_returns_504(ui_app):
    client, _app = ui_app
    with client.websocket_connect(f"/ws/workspace?token={TOKEN}") as ws:
        hello = ws.receive_json()
        assert hello["type"] == "connected"

        resp = client.post(
            "/api/ui/command",
            headers=HEADERS,
            json={"action": "ui.state", "params": {}, "timeout_s": 0.5},
        )
        assert resp.status_code == 504


def test_ui_screenshot_respects_sensitive_mode(ui_app):
    client, app = ui_app
    session = app.state.sessions.get("sid-ui-1")
    session.mode = MODE_SENSITIVE

    # 默认禁止敏感模式截屏 -> 403
    blocked = client.post(
        "/api/ui/command",
        headers=HEADERS,
        json={"action": "ui.screenshot", "params": {}},
    )
    assert blocked.status_code == 403

    # 显式 allow_sensitive=True 放行（无 WS 客户端则走到 503）
    allowed = client.post(
        "/api/ui/command",
        headers=HEADERS,
        json={"action": "ui.screenshot", "params": {"allow_sensitive": True}},
    )
    assert allowed.status_code == 503


def test_ui_capabilities_returns_full_manifest(ui_app):
    client, _app = ui_app
    resp = client.get("/api/ui/capabilities", headers=HEADERS)
    assert resp.status_code == 200
    body = resp.json()
    view_ids = {v["id"] for v in body["views"]}
    assert {"import", "transcribe", "review", "glossary", "prompts", "lexicon", "settings"} <= view_ids
    assert set(body["ui_commands"]) == {"ui.state", "ui.goto", "ui.act", "ui.screenshot"}
    assert "review.toggle_glossary" in body["ui_actions"]
    assert {"review.toggle_fullscreen", "batch.open", "batch.close", "style.open_drawer", "style.close_drawer"} <= set(body["ui_actions"])
    cli_groups = {d["group"] for d in body["cli_domains"]}
    assert {"batch", "style", "script", "translate", "system", "anki"} <= cli_groups
    assert any(d["group"] == "ui" for d in body["cli_domains"])


def test_cli_ui_subcommands_and_screenshot_output(tmp_path):
    parser = cli.build_parser()

    args_state = parser.parse_args(["ui", "state", "--json"])
    assert args_state.ui_action == "state"
    assert args_state.json is True

    args_goto = parser.parse_args(["ui", "goto", "review", "--tab", "qa", "--cue", "3"])
    assert args_goto.ui_action == "goto"
    assert args_goto.view == "review"
    assert args_goto.tab == "qa"
    assert args_goto.cue == 3

    args_act = parser.parse_args(["ui", "act", "review.select_cue", "--params", '{"index": 2}'])
    assert args_act.ui_action == "act"
    assert args_act.action == "review.select_cue"

    out_png = tmp_path / "shot.png"
    args_shot = parser.parse_args(["ui", "screenshot", "--out", str(out_png), "--allow-sensitive"])
    assert args_shot.ui_action == "screenshot"
    assert args_shot.allow_sensitive is True

    args_caps = parser.parse_args(["ui", "capabilities", "--json"])
    assert args_caps.ui_action == "capabilities"

    calls: list[tuple[str, str, dict | None]] = []

    class _FakeClient:
        def get(self, path: str, **kw):
            calls.append(("GET", path, None))
            return {
                "views": [{"id": "review", "label": "核对台"}],
                "ui_actions": ["review.toggle_glossary"],
                "cli_domains": [{"group": "ui", "summary": "GUI"}],
            }

        def post(self, path: str, body: dict | None = None, **kw):
            calls.append(("POST", path, body))
            action = (body or {}).get("action")
            if action == "ui.screenshot":
                return {
                    "ok": True,
                    "data": {"pngBase64": PNG_1X1_B64, "size": {"width": 1, "height": 1}},
                }
            return {
                "ok": True,
                "data": {"view": "review", "cueCount": 3, "selectedCueIndex": 0, "availableActions": []},
            }

    fake = _FakeClient()
    args_state.func(fake, args_state)
    args_goto.func(fake, args_goto)
    args_act.func(fake, args_act)
    args_shot.func(fake, args_shot)
    args_caps.func(fake, args_caps)

    assert out_png.exists()
    assert out_png.read_bytes() == base64.b64decode(PNG_1X1_B64)
    assert calls[0][1] == "/api/ui/command"
    assert calls[1][2]["params"] == {"view": "review", "tab": "qa", "cue_index": 3}
    assert calls[2][2]["params"] == {"name": "review.select_cue", "args": {"index": 2}}
    assert calls[3][2]["params"] == {"allow_sensitive": True}
    assert calls[4] == ("GET", "/api/ui/capabilities", None)


def test_pid_alive_treats_permission_error_as_alive(monkeypatch) -> None:
    from tools.kikusub.cli_common import _pid_alive

    def _raise_perm(_pid: int, _sig: int) -> None:
        raise PermissionError(1, "Operation not permitted")

    def _raise_lookup(_pid: int, _sig: int) -> None:
        raise ProcessLookupError(3, "No such process")

    monkeypatch.setattr("os.kill", _raise_perm)
    assert _pid_alive(12345) is True

    monkeypatch.setattr("os.kill", _raise_lookup)
    assert _pid_alive(12345) is False
