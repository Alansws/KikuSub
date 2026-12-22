"""Phase 3 回归：CLI 会话级工程 Pin 锁与 KIKUSUB_REQUIRE_PROJECT 防漂移门禁。"""

from __future__ import annotations

import json
import os
from pathlib import Path

import pytest

from tools.kikusub import cli_common, kikusub


def _write_runtime(tmp_path: Path, *, active_project_id: str = "proj_gui") -> Path:
    rt = tmp_path / "runtime.json"
    rt.write_text(
        json.dumps(
            {
                "port": 18999,
                "token": "tok",
                "pid": os.getpid(),
                "active_project_id": active_project_id,
                "api_version": "2",
            }
        ),
        encoding="utf-8",
    )
    return rt


def _mock_ok_health(monkeypatch):
    def fake_get(self, path: str, **kwargs):
        if path == "/api/health":
            return {"ok": True}
        return {}

    monkeypatch.setattr(cli_common.Client, "get", fake_get)


def _clear_pin_envs(monkeypatch):
    for key in (
        "KIKUSUB_PROJECT",
        "KIKUSUB_PROJECT_FILE",
        "GEMINI_WORKSPACE_DIR",
        "KIKUSUB_REQUIRE_PROJECT",
    ):
        monkeypatch.delenv(key, raising=False)


def test_connect_priority_and_empty_arg_does_not_swallow(tmp_path: Path, monkeypatch):
    _clear_pin_envs(monkeypatch)
    _mock_ok_health(monkeypatch)
    rt = _write_runtime(tmp_path, active_project_id="proj_rt")

    ws_dir = tmp_path / "ws"
    ws_dir.mkdir()
    (ws_dir / ".kikusub_project").write_text("proj_ws\n", encoding="utf-8")
    monkeypatch.setenv("GEMINI_WORKSPACE_DIR", str(ws_dir))

    # 1. $GEMINI_WORKSPACE_DIR/.kikusub_project 优先于 runtime
    c1 = cli_common.connect(str(rt), project_id="")
    assert c1.project_id == "proj_ws"
    assert c1.project_source == "pin_file"
    assert c1.project_pinned is True

    # 2. KIKUSUB_PROJECT_FILE 优先于 GEMINI_WORKSPACE_DIR
    pin_file = tmp_path / "custom.pin"
    pin_file.write_text("proj_file\n", encoding="utf-8")
    monkeypatch.setenv("KIKUSUB_PROJECT_FILE", str(pin_file))
    c2 = cli_common.connect(str(rt), project_id="")
    assert c2.project_id == "proj_file"
    assert c2.project_source == "pin_file"

    # 3. KIKUSUB_PROJECT 优先于 Pin 文件，且空 project_id="" 不吞掉它
    monkeypatch.setenv("KIKUSUB_PROJECT", "proj_env")
    c3 = cli_common.connect(str(rt), project_id="")
    assert c3.project_id == "proj_env"
    assert c3.project_source == "env"
    assert c3.project_pinned is True

    # 4. --project 最高优先级
    c4 = cli_common.connect(str(rt), project_id="proj_arg")
    assert c4.project_id == "proj_arg"
    assert c4.project_source == "arg"
    assert c4.project_pinned is True


def test_cross_call_pin_survives_gui_active_project_switch(tmp_path: Path, monkeypatch):
    _clear_pin_envs(monkeypatch)
    _mock_ok_health(monkeypatch)
    ws_dir = tmp_path / "ws"
    ws_dir.mkdir()
    (ws_dir / ".kikusub_project").write_text("proj_pinned_a\n", encoding="utf-8")
    monkeypatch.setenv("GEMINI_WORKSPACE_DIR", str(ws_dir))

    rt = _write_runtime(tmp_path, active_project_id="proj_gui_b")
    c = cli_common.connect(str(rt), require_project=True)
    assert c.project_id == "proj_pinned_a"
    assert c.project_pinned is True
    assert c.project_source == "pin_file"


def test_cli_project_pin_and_unpin_including_offline(tmp_path: Path, monkeypatch, capsys):
    _clear_pin_envs(monkeypatch)
    _mock_ok_health(monkeypatch)
    rt = _write_runtime(tmp_path, active_project_id="proj_1")

    # 未设置工作区环境变量时报错 EXIT_USAGE
    rc_err = kikusub.main(["--runtime", str(rt), "project", "pin", "proj_1"])
    assert rc_err == kikusub.EXIT_USAGE
    assert "KIKUSUB_PROJECT_FILE" in capsys.readouterr().err

    # 设置工作区后 pin 成功
    ws_dir = tmp_path / "ws"
    monkeypatch.setenv("GEMINI_WORKSPACE_DIR", str(ws_dir))
    rc_ok = kikusub.main(["--runtime", str(rt), "--json", "project", "pin", "proj_target"])
    assert rc_ok == 0
    pin_out = json.loads(capsys.readouterr().out)
    assert pin_out["pinned"] is True
    assert pin_out["project_id"] == "proj_target"
    assert (ws_dir / ".kikusub_project").read_text("utf-8").strip() == "proj_target"

    # KikuSub 未运行时 project unpin 仍可离线清除本地 Pin 文件
    missing_rt = tmp_path / "missing_runtime.json"
    rc_unpin = kikusub.main(["--runtime", str(missing_rt), "--json", "project", "unpin"])
    assert rc_unpin == 0
    unpin_out = json.loads(capsys.readouterr().out)
    assert unpin_out["unpinned"] is True
    assert unpin_out["removed"] is True
    assert not (ws_dir / ".kikusub_project").exists()


def test_open_pin_precheck_and_write(tmp_path: Path, monkeypatch, capsys):
    _clear_pin_envs(monkeypatch)
    _mock_ok_health(monkeypatch)
    rt = _write_runtime(tmp_path, active_project_id="proj_gui")
    media = tmp_path / "ep.mkv"
    media.write_bytes(b"x")

    post_calls: list[str] = []

    def fake_post(self, path: str, body: dict | None = None, **kwargs):
        post_calls.append(path)
        return {"project_id": "proj_opened", "mode": "standard", "workspace": {"cues": 3}}

    monkeypatch.setattr(cli_common.Client, "post", fake_post)

    # 未设 Pin 环境变量时 --pin 在调用 /api/projects/open 前即失败
    rc_fail = kikusub.main(["--runtime", str(rt), "open", str(media), "--pin"])
    assert rc_fail == kikusub.EXIT_USAGE
    assert post_calls == []
    capsys.readouterr()

    # 设置工作区后 open --pin 与 project open --pin 均自动落盘 Pin 文件
    ws_dir = tmp_path / "ws"
    monkeypatch.setenv("GEMINI_WORKSPACE_DIR", str(ws_dir))
    rc1 = kikusub.main(["--runtime", str(rt), "--json", "open", str(media), "--pin"])
    assert rc1 == 0
    out1 = json.loads(capsys.readouterr().out)
    assert out1["pinned"] is True
    assert Path(out1["pin_file"]).read_text("utf-8").strip() == "proj_opened"

    (ws_dir / ".kikusub_project").unlink()
    rc2 = kikusub.main(["--runtime", str(rt), "--json", "project", "open", str(media), "--pin"])
    assert rc2 == 0
    out2 = json.loads(capsys.readouterr().out)
    assert out2["pinned"] is True
    assert (ws_dir / ".kikusub_project").read_text("utf-8").strip() == "proj_opened"


@pytest.mark.parametrize("strict_val", ["1", "true", "YES"])
def test_require_project_strict_gate(tmp_path: Path, monkeypatch, strict_val: str, capsys):
    _clear_pin_envs(monkeypatch)
    _mock_ok_health(monkeypatch)
    rt = _write_runtime(tmp_path, active_project_id="proj_gui")
    monkeypatch.setenv("KIKUSUB_REQUIRE_PROJECT", strict_val)

    # 需要工程的命令被拦截
    assert kikusub.main(["--runtime", str(rt), "cues"]) == kikusub.EXIT_USAGE
    # local-llm 写子命令被拦截
    assert kikusub.main(["--runtime", str(rt), "local-llm", "polish"]) == kikusub.EXIT_USAGE
    # 未传 --path 的 project delete --yes 被拦截
    assert kikusub.main(["--runtime", str(rt), "project", "delete", "--yes"]) == kikusub.EXIT_USAGE
    capsys.readouterr()

    # 放行命令：project list / local-llm status / project delete <path> --yes
    monkeypatch.setattr(cli_common.Client, "get", lambda self, path, **kw: {"ok": True, "items": []})
    monkeypatch.setattr(cli_common.Client, "post", lambda self, path, body=None, **kw: {"removed": 0, "freed": 0})
    assert kikusub.main(["--runtime", str(rt), "--json", "project", "list"]) == 0
    assert kikusub.main(["--runtime", str(rt), "--json", "local-llm", "status"]) == 0
    assert kikusub.main(["--runtime", str(rt), "--json", "project", "delete", str(tmp_path / "m.mkv"), "--yes"]) == 0
    capsys.readouterr()

    # 写入 Pin 文件后需要工程的命令正常放行
    ws_dir = tmp_path / "ws"
    ws_dir.mkdir()
    (ws_dir / ".kikusub_project").write_text("proj_locked\n", encoding="utf-8")
    monkeypatch.setenv("GEMINI_WORKSPACE_DIR", str(ws_dir))
    assert kikusub.main(["--runtime", str(rt), "--json", "local-llm", "status"]) == 0
    c = cli_common.connect(str(rt), require_project=True)
    assert c.project_id == "proj_locked"


def test_project_status_and_cmd_status_observability_fields(tmp_path: Path, monkeypatch, capsys):
    _clear_pin_envs(monkeypatch)
    _mock_ok_health(monkeypatch)
    rt = _write_runtime(tmp_path, active_project_id="proj_gui")
    ws_dir = tmp_path / "ws"
    ws_dir.mkdir()
    (ws_dir / ".kikusub_project").write_text("proj_obs\n", encoding="utf-8")
    monkeypatch.setenv("GEMINI_WORKSPACE_DIR", str(ws_dir))

    def fake_get(self, path: str, **kwargs):
        if path == "/api/health":
            return {"ok": True}
        if path == "/api/proposals/status":
            return {"items": []}
        if path == "/api/workspace/status":
            raise cli_common.CliError("status unavailable")
        if path == "/api/config":
            return {"version": "1.0", "engines": []}
        if path == "/api/session":
            return {"media": {}, "review_source": {}, "mode": "standard"}
        if path == "/api/cues":
            return {"count": 0}
        return {}

    monkeypatch.setattr(cli_common.Client, "get", fake_get)

    assert kikusub.main(["--runtime", str(rt), "--json", "status"]) == 0
    st_out = json.loads(capsys.readouterr().out)
    assert st_out["project_pinned"] is True
    assert st_out["project_source"] == "pin_file"

    assert kikusub.main(["--runtime", str(rt), "--json", "project", "status"]) == 0
    pj_out = json.loads(capsys.readouterr().out)
    assert pj_out["project_id"] == "proj_obs"
    assert pj_out["project_pinned"] is True
    assert pj_out["project_source"] == "pin_file"


def test_default_backward_compat_no_stdout_noise(tmp_path: Path, monkeypatch, capsys):
    _clear_pin_envs(monkeypatch)
    _mock_ok_health(monkeypatch)
    rt = _write_runtime(tmp_path, active_project_id="proj_default")

    c = cli_common.connect(str(rt), require_project=True)
    assert c.project_id == "proj_default"
    assert c.project_pinned is False
    assert c.project_source == "runtime"
    assert capsys.readouterr().out == ""
