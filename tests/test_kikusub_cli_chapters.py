"""Step 4.3：CLI `kikusub chapters add / rename / remove / renumber / split` 端到端回归测试。"""

from __future__ import annotations

import http.server
import json
import os
import threading
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from server.app import create_app
from server.config import ServerConfig
from server.media import MediaInfo
from tools.kikusub import kikusub


@pytest.fixture()
def live_cli_env(tmp_path: Path):
    settings_path = tmp_path / "settings.json"
    settings_path.write_text(
        json.dumps({"chapter_name_template": "章节{num}", "chapter_auto_renumber": True}),
        encoding="utf-8",
    )
    app = create_app(
        ServerConfig(
            token="cli-ch-tok",
            output_dir=tmp_path,
            settings_path=settings_path,
        )
    )
    media = tmp_path / "movie.mp4"
    media.write_bytes(b"fake-video")
    app.state.media._items["m1"] = MediaInfo(
        id="m1", path=media, name=media.name, size=10, duration=3600.0
    )
    session = app.state.sessions.get("cli-ch-session")
    session.media_path = str(media)
    session.media_id = "m1"
    session.sync_chapters(media_path=str(media), output_dir=tmp_path, duration=3600.0)
    test_client = TestClient(app)

    class _BridgeHandler(http.server.BaseHTTPRequestHandler):
        def _proxy(self, method: str) -> None:
            length = int(self.headers.get("Content-Length") or 0)
            body = self.rfile.read(length) if length > 0 else b""
            hdrs = {
                k: v
                for k, v in self.headers.items()
                if k.lower() not in {"host", "content-length"}
            }
            resp = test_client.request(method, self.path, content=body, headers=hdrs)
            self.send_response(resp.status_code)
            self.send_header("Content-Type", resp.headers.get("content-type", "application/json"))
            self.send_header("Content-Length", str(len(resp.content)))
            self.end_headers()
            self.wfile.write(resp.content)

        def do_GET(self) -> None:
            self._proxy("GET")

        def do_POST(self) -> None:
            self._proxy("POST")

        def do_PUT(self) -> None:
            self._proxy("PUT")

        def do_DELETE(self) -> None:
            self._proxy("DELETE")

        def log_message(self, format: str, *args) -> None:  # noqa: A002
            return

    srv = http.server.ThreadingHTTPServer(("127.0.0.1", 0), _BridgeHandler)
    thread = threading.Thread(target=srv.serve_forever, daemon=True)
    thread.start()
    rt = tmp_path / "runtime.json"
    rt.write_text(
        json.dumps(
            {
                "app": "KikuSub",
                "port": srv.server_address[1],
                "token": "cli-ch-tok",
                "pid": os.getpid(),
                "session_id": session.id,
                "api_version": "9.9.9",
            }
        ),
        encoding="utf-8",
    )
    try:
        yield rt, session
    finally:
        srv.shutdown()
        srv.server_close()


def _run_cli(rt: Path, argv: list[str], capsys) -> tuple[int, str, str]:
    code = kikusub.main(["--runtime", str(rt), *argv])
    cap = capsys.readouterr()
    return code, cap.out, cap.err


def test_cli_chapters_add_auto_renumber_and_single_undo(live_cli_env, capsys):
    rt, session = live_cli_env

    # 1. 先建后半段两章（10:00-20:00，20:00-30:00）
    code, out, _ = _run_cli(rt, ["chapters", "add", "--from", "10:00", "--to", "20:00", "--json"], capsys)
    assert code == 0
    d1 = json.loads(out)
    assert d1["added"]["title"] == "章节一"

    code, out, _ = _run_cli(rt, ["chapters", "add", "--from", "20:00", "--to", "30:00", "--json"], capsys)
    assert code == 0
    assert json.loads(out)["added"]["title"] == "章节二"

    # 2. 片头插章（00:23-08:00），开启自动重排 → 新章叫「章节一」，旧两章顺延为「章节二/三」
    code, out, _ = _run_cli(
        rt, ["chapters", "add", "--from", "00:23", "--to", "08:00", "--auto-renumber", "--json"], capsys
    )
    assert code == 0
    d3 = json.loads(out)
    assert [m["title"] for m in d3["marks"]] == ["章节一", "章节二", "章节三"]
    assert d3["out_of_order_numbers"] is False

    # 3. 单步 undo 完整撤回这次插入与重排
    code, _, _ = _run_cli(rt, ["undo", "--json"], capsys)
    assert code == 0
    assert [m.title for m in session.chapters] == ["章节一", "章节二"]

    # 4. 不传 --to 时创建时刻点
    code, out, _ = _run_cli(rt, ["chapters", "add", "--from", "05:00", "--title", "转场点", "--json"], capsys)
    assert code == 0
    d4 = json.loads(out)
    assert d4["added"]["end"] is None
    assert d4["added"]["title"] == "转场点"


def test_cli_chapters_out_of_order_renumber_rename_split_remove(live_cli_env, capsys):
    rt, session = live_cli_env

    # 用 --no-auto-renumber 构造「片头叫章节三」倒挂场景
    _run_cli(rt, ["chapters", "add", "--from", "10:00", "--to", "20:00", "--no-auto-renumber", "--json"], capsys)
    _run_cli(rt, ["chapters", "add", "--from", "20:00", "--to", "30:00", "--no-auto-renumber", "--json"], capsys)
    _run_cli(rt, ["chapters", "add", "--from", "00:30", "--to", "05:00", "--no-auto-renumber", "--json"], capsys)

    code, out, _ = _run_cli(rt, ["chapters", "list"], capsys)
    assert code == 0
    assert "章节三" in out
    assert "顺序倒挂" in out

    # 锁定 active_scope 到「章节三」
    code, _, _ = _run_cli(rt, ["scope", "set", "--chapter", "章节三", "--json"], capsys)
    assert code == 0
    assert session.get_active_scope()["label"] == "章节三"

    # renumber 重排：章节三 → 章节一，并同步 active_scope.label
    code, out, _ = _run_cli(rt, ["chapters", "renumber", "--json"], capsys)
    assert code == 0
    ren = json.loads(out)
    assert ren["changed"] == 3
    assert ren["scope_refreshed"] is True
    assert [m["title"] for m in ren["marks"]] == ["章节一", "章节二", "章节三"]
    assert session.get_active_scope()["label"] == "章节一"

    # rename 改名并同步 active_scope.label
    code, out, _ = _run_cli(rt, ["chapters", "rename", "章节一", "--to", "开场访谈", "--json"], capsys)
    assert code == 0
    assert json.loads(out)["scope_refreshed"] is True
    assert session.get_active_scope()["label"] == "开场访谈"

    # split 拆分「章节二」（10:00-20:00 @ 15:00）
    code, out, _ = _run_cli(
        rt, ["chapters", "split", "章节二", "--at", "15:00", "--auto-renumber", "--json"], capsys
    )
    assert code == 0
    sp = json.loads(out)
    assert [(m["start"], m["end"], m["title"]) for m in sp["marks"]] == [
        (30.0, 300.0, "开场访谈"),
        (600.0, 900.0, "章节一"),
        (900.0, 1200.0, "章节二"),
        (1200.0, 1800.0, "章节三"),
    ]

    # remove 删除「章节二」，自动重排并可单步撤回
    code, out, _ = _run_cli(rt, ["chapters", "remove", "章节二", "--auto-renumber", "--json"], capsys)
    assert code == 0
    rm = json.loads(out)
    assert [m["title"] for m in rm["marks"]] == ["开场访谈", "章节一", "章节二"]

    code, _, _ = _run_cli(rt, ["undo", "--json"], capsys)
    assert code == 0
    assert [m.title for m in session.chapters] == ["开场访谈", "章节一", "章节二", "章节三"]

    # renumber --all 连自定义名一起重排
    code, out, _ = _run_cli(rt, ["chapters", "renumber", "--all", "--json"], capsys)
    assert code == 0
    assert [m["title"] for m in json.loads(out)["marks"]] == ["章节一", "章节二", "章节三", "章节四"]


def test_cli_chapters_status_and_auto_split_timecode(live_cli_env, capsys):
    """覆盖 chapters status 单章/全章汇总（含租约与时刻点边界）及 auto-split --from MM:SS。"""
    from core.subtitles import SubtitleCue

    rt, session = live_cli_env
    session.review_cues = [
        SubtitleCue(start=850.0 + i * 20.0, end=850.0 + i * 20.0 + 2.0, text=f"c-{i}")
        for i in range(10)
    ]

    # auto-split --from 14:05 (845.0s) --dry-run
    code, out, _ = _run_cli(
        rt, ["chapters", "auto-split", "--from", "14:05", "--parts", "2", "--dry-run", "--json"], capsys
    )
    assert code == 0
    as_data = json.loads(out)
    assert as_data["parts"] == 2
    assert as_data["dry_run"] is True
    assert as_data["chapters"][0]["start"] == pytest.approx(845.0, abs=0.01)
    assert as_data["max_duration_s"] > 0

    # 设置区间章节 + 时刻点
    code, _, _ = _run_cli(
        rt, ["chapters", "add", "--from", "14:05", "--to", "16:00", "--title", "P1", "--json"], capsys
    )
    assert code == 0
    code, _, _ = _run_cli(
        rt, ["chapters", "add", "--from", "16:00", "--to", "20:00", "--title", "P2", "--json"], capsys
    )
    assert code == 0
    code, _, _ = _run_cli(
        rt, ["chapters", "add", "--from", "15:00", "--title", "书签点", "--json"], capsys
    )
    assert code == 0

    # 全章汇总仅包含区间章节
    code, out, _ = _run_cli(rt, ["chapters", "status", "--json"], capsys)
    assert code == 0
    st_all = json.loads(out)
    assert st_all["count"] == 2
    assert [c["title"] for c in st_all["chapters"]] == ["P1", "P2"]
    assert all(c["active_lease"] is None for c in st_all["chapters"])

    # 时刻点单查边界：duration_s == 0.0
    code, out, _ = _run_cli(rt, ["chapters", "status", "--chapter", "书签点", "--json"], capsys)
    assert code == 0
    st_pt = json.loads(out)
    assert st_pt["duration_s"] == 0.0
    assert st_pt["cue_count"] == 0

    # 认领 P1 后 active_lease 命中
    code, out, _ = _run_cli(rt, ["chapters", "claim", "P1", "--json"], capsys)
    assert code == 0
    lease_id = json.loads(out)["lease_id"]
    code, out, _ = _run_cli(rt, ["chapters", "status", "--chapter", "P1", "--json"], capsys)
    assert code == 0
    st_p1 = json.loads(out)
    assert st_p1["active_lease"]["lease_id"] == lease_id

    code, _, _ = _run_cli(rt, ["chapters", "release", "--all", "--json"], capsys)
    assert code == 0

