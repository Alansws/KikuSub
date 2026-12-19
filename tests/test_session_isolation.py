"""多工程会话隔离、CLI --session 与词表未译告警回归测试。"""

from __future__ import annotations

import json
from pathlib import Path
from unittest.mock import patch

from fastapi.testclient import TestClient

from core.rescue import store as rescue_store
from server.app import create_app
from server.config import ServerConfig
from server.runtime_file import RuntimeFile
from tools.kikusub import cli_common, kikusub


def test_session_isolation_runtime_and_purge_guard(tmp_path: Path):
    rt_path = tmp_path / "runtime.json"
    runtime = RuntimeFile(rt_path)
    runtime.write(port=9999, token="tok-iso", version="1", output_dir=tmp_path)
    app = create_app(ServerConfig(token="tok-iso", output_dir=tmp_path, settings_path=tmp_path / "settings.json"))
    app.state.runtime = runtime

    m1 = tmp_path / "media1.wav"
    m2 = tmp_path / "media2.wav"
    m1.write_bytes(b"RIFF1")
    m2.write_bytes(b"RIFF2")

    client = TestClient(app)
    gui_h = {"Authorization": "Bearer tok-iso", "X-Kikusub-Session": "gui-sess-001"}
    cli_h = {
        "Authorization": "Bearer tok-iso",
        "X-Kikusub-Session": "cli-test01",
        "X-Kikusub-Actor": "cli",
    }

    # GUI 打开 media1，记录到 runtime.json
    mid1 = client.post("/api/media", headers=gui_h, json={"path": str(m1)}).json()["id"]
    client.post("/api/session/bind", headers=gui_h, json={"media_id": mid1})
    assert runtime._session_id == "gui-sess-001"

    # CLI 独立会话打开 media2，绝不能劫持 runtime.json
    mid2 = client.post("/api/media", headers=cli_h, json={"path": str(m2)}).json()["id"]
    client.post("/api/session/bind", headers=cli_h, json={"media_id": mid2})
    assert runtime._session_id == "gui-sess-001"

    # CLI 与 GUI 各自独立读写字幕互不串扰
    client.post(
        "/api/cues",
        headers=gui_h,
        json={"cues": [{"start": 0.0, "end": 1.0, "text": "GUI"}], "label": "gui"},
    )
    client.post(
        "/api/cues",
        headers=cli_h,
        json={"cues": [{"start": 0.0, "end": 1.0, "text": "CLI"}], "label": "cli"},
    )
    assert client.get("/api/cues", headers=gui_h).json()["cues"][0]["text"] == "GUI"
    assert client.get("/api/cues", headers=cli_h).json()["cues"][0]["text"] == "CLI"

    # 空隔离 CLI 会话不传 media_path 调 purge，绝不能误删 GUI 的 media1
    empty_cli_h = {
        "Authorization": "Bearer tok-iso",
        "X-Kikusub-Session": "cli-empty99",
        "X-Kikusub-Actor": "cli",
    }
    r_purge = client.post("/api/projects/purge", headers=empty_cli_h, json={"mode": "delete"})
    assert r_purge.status_code == 400


def test_bind_media_skips_rescue_clear_when_other_session_uses_it(tmp_path: Path):
    app = create_app(ServerConfig(token="tok-res", output_dir=tmp_path, settings_path=tmp_path / "settings.json"))
    m1 = tmp_path / "a.wav"
    m2 = tmp_path / "b.wav"
    m1.write_bytes(b"RIFFa")
    m2.write_bytes(b"RIFFb")
    client = TestClient(app)
    ha = {"Authorization": "Bearer tok-res", "X-Kikusub-Session": "sess-a"}
    hb = {"Authorization": "Bearer tok-res", "X-Kikusub-Session": "sess-b", "X-Kikusub-Actor": "cli"}

    mid1 = client.post("/api/media", headers=ha, json={"path": str(m1)}).json()["id"]
    mid2 = client.post("/api/media", headers=ha, json={"path": str(m2)}).json()["id"]
    client.post("/api/session/bind", headers=ha, json={"media_id": mid1})
    client.post("/api/session/bind", headers=hb, json={"media_id": mid1})

    with patch.object(rescue_store, "clear_for_media") as mock_clear:
        client.post("/api/session/bind", headers=ha, json={"media_id": mid2})
        mock_clear.assert_not_called()


def test_cli_session_new_and_override(tmp_path: Path, capsys, monkeypatch):
    rc = kikusub.main(["session", "new", "--json"])
    assert rc == 0
    out = json.loads(capsys.readouterr().out)
    assert out["session_id"].startswith("cli-")
    assert len(out["session_id"]) == 16
    assert out["env_hint"] == f"export KIKUSUB_SESSION={out['session_id']}"

    rt = tmp_path / "runtime.json"
    rt.write_text(
        json.dumps({"port": 12345, "token": "t", "session_id": "", "pid": 1}),
        encoding="utf-8",
    )
    monkeypatch.setenv("KIKUSUB_SESSION", "cli-env123456")
    with patch.object(cli_common, "_pid_alive", return_value=True), patch.object(
        cli_common.Client, "get", return_value={"ok": True}
    ):
        c_env = cli_common.connect(str(rt))
        assert c_env.session_id == "cli-env123456"
        c_arg = cli_common.connect(str(rt), session_id="cli-arg999999")
        assert c_arg.session_id == "cli-arg999999"


def test_glossary_list_missing_target_warning(capsys):
    from types import SimpleNamespace
    from tools.kikusub import cmd_ai

    fake_data = {
        "entities": [
            {"canonical": "花子", "target": "花子", "aliases": []},
            {"canonical": "美咲", "target": "", "aliases": ["みさき"]},
        ],
        "entries": [],
    }

    class FakeClient:
        def __init__(self, sens: bool):
            self._sens = sens

        def is_sensitive(self):
            return self._sens

        def get(self, path: str):
            return fake_data

    # standard mode
    args = SimpleNamespace(glossary_action="list", out="", json=True)
    res_std = cmd_ai.cmd_glossary(FakeClient(False), args)
    capsys.readouterr()
    assert res_std["missing_target_count"] == 1
    assert res_std["missing_target_canonicals"] == ["美咲"]
    assert "warning" in res_std

    # sensitive mode: count & warning kept, canonicals NOT exposed
    res_sens = cmd_ai.cmd_glossary(FakeClient(True), args)
    capsys.readouterr()
    assert res_sens["missing_target_count"] == 1
    assert "missing_target_canonicals" not in res_sens
    assert "warning" in res_sens
