"""Step 2.4：人耳物理边界交接队列（core/handoff.py + /api/handoff + kikusub handoff）回归测试。"""

from __future__ import annotations

import json
import os
import socket
import threading
import time
from pathlib import Path

import pytest

from core import handoff as handoff_store


def test_handoff_core_crud_and_persistence(tmp_path: Path) -> None:
    media = tmp_path / "episode01.mkv"
    media.write_bytes(b"fake-media-bytes")

    # 初始为空
    assert handoff_store.load_handoffs(tmp_path, media) == []

    # 非法区间拒绝
    with pytest.raises(ValueError):
        handoff_store.add_handoff(tmp_path, media, start=10.0, end=8.0)
    with pytest.raises(ValueError):
        handoff_store.add_handoff(tmp_path, media, start=-1.0, end=2.0)

    # 新增两条（逆序添加，落盘自动按时间升序）
    item_b, all_b = handoff_store.add_handoff(
        tmp_path,
        media,
        start=120.5,
        end=123.2,
        reason="强 BGM 覆盖轻声台词",
        tried_attempts=["whisper/silero/0.05", {"engine": "qwen", "whole_clip": True}],
        raw_dbfs=-34.2,
        vocals_dbfs=-49.8,
    )
    item_a, all_a = handoff_store.add_handoff(
        tmp_path,
        media,
        start=15.0,
        end=17.4,
        reason="极轻耳语 3 轮未收敛",
        tried_attempts=["whisper/whisperseg/0.15"],
        raw_dbfs=-52.0,
    )
    assert len(all_b) == 1
    assert [it.id for it in all_a] == [item_a.id, item_b.id]

    # 校验落盘文件名格式 {stem}.{key}.handoff.json 与重新读取一致
    saved_path = handoff_store.store_path(tmp_path, media)
    assert saved_path.is_file()
    assert saved_path.name.startswith("episode01.")
    assert saved_path.name.endswith(".handoff.json")

    reloaded = handoff_store.load_handoffs(tmp_path, media)
    assert [it.id for it in reloaded] == [item_a.id, item_b.id]
    assert reloaded[1].raw_dbfs == -34.2
    assert reloaded[1].vocals_dbfs == -49.8
    assert len(reloaded[1].tried_attempts) == 2

    # 标记已解决 + 仅清已解决
    updated, _ = handoff_store.update_handoff(
        tmp_path, media, item_a.id, status="resolved", resolution="人工听译补入"
    )
    assert updated is not None
    assert updated.status == "resolved"
    assert updated.resolution == "人工听译补入"

    removed, remaining = handoff_store.clear_handoffs(tmp_path, media, only_resolved=True)
    assert removed == 1
    assert [it.id for it in remaining] == [item_b.id]

    # 单条删除与全部清空
    ok, after_del = handoff_store.delete_handoff(tmp_path, media, item_b.id)
    assert ok is True
    assert after_del == []
    assert handoff_store.delete_handoff(tmp_path, media, "nope")[0] is False


def test_handoff_api_and_cli_roundtrip(tmp_path: Path, capsys, monkeypatch) -> None:
    pytest.importorskip("fastapi")
    import uvicorn

    from server import app as server_app
    from server.app import create_app
    from server.config import ServerConfig
    from tools.kikusub import kikusub

    monkeypatch.setattr(server_app.warmup_mod, "warmup_async", lambda _app: False)
    token = "ho-token"
    sid = "ho-session"
    app = create_app(ServerConfig(token=token, output_dir=tmp_path))
    media = tmp_path / "sample.mp4"
    media.write_bytes(b"video")
    info = app.state.media.register(media)
    session = app.state.sessions.get(sid)
    session.media_id = info.id
    session.media_path = str(info.path)

    sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    sock.bind(("127.0.0.1", 0))
    port = sock.getsockname()[1]
    sock.close()

    srv = uvicorn.Server(uvicorn.Config(app, host="127.0.0.1", port=port, log_config=None))
    thread = threading.Thread(target=srv.run, daemon=True)
    thread.start()
    try:
        for _ in range(50):
            if srv.started:
                break
            time.sleep(0.05)

        rt = tmp_path / "runtime.json"
        rt.write_text(
            json.dumps(
                {
                    "app": "KikuSub",
                    "port": port,
                    "token": token,
                    "pid": os.getpid(),
                    "session_id": sid,
                }
            ),
            "utf-8",
        )

        # 1) add
        code = kikusub.main(
            [
                "handoff",
                "add",
                "--from",
                "42.5",
                "--to",
                "45.0",
                "--reason",
                "气声耳语 3 轮未收敛",
                "--tried",
                "whisper/silero/0.05",
                "--tried",
                '{"engine":"qwen","whole_clip":true}',
                "--raw-dbfs",
                "-48.5",
                "--skip-ear",
                "--json",
                "--runtime",
                str(rt),
            ]
        )
        assert code == 0
        added = json.loads(capsys.readouterr().out)
        item_id = added["item"]["id"]
        assert added["pending"] == 1
        assert added["item"]["raw_dbfs"] == -48.5
        assert len(added["item"]["tried_attempts"]) == 2
        assert session.qa_rev >= 1
        assert session.agent_activity is not None

        # 2) list
        assert kikusub.main(["handoff", "list", "--status", "pending", "--json", "--runtime", str(rt)]) == 0
        listed = json.loads(capsys.readouterr().out)
        assert listed["total"] == 1
        assert listed["items"][0]["id"] == item_id

        # 3) resolve
        assert (
            kikusub.main(
                ["handoff", "resolve", item_id, "--note", "人耳已补写", "--json", "--runtime", str(rt)]
            )
            == 0
        )
        resolved = json.loads(capsys.readouterr().out)
        assert resolved["item"]["status"] == "resolved"
        assert resolved["pending"] == 0
        assert resolved["resolved"] == 1

        # 4) clear --only-resolved
        assert kikusub.main(["handoff", "clear", "--only-resolved", "--json", "--runtime", str(rt)]) == 0
        cleared = json.loads(capsys.readouterr().out)
        assert cleared["removed"] == 1
        assert cleared["total"] == 0
    finally:
        srv.should_exit = True
        thread.join(timeout=5)


def test_neighbor_cues_reports_inside_cues_instead_of_skipping_numbers() -> None:
    """回归 Step 2.4：区间内已存在字幕（如 #424）必须明确写出「包含 #424（位于 #423 与 #425 之间）」。"""
    pytest.importorskip("fastapi")
    from core.subtitles import SubtitleCue
    from server.routes_handoff import _neighbor_cues

    cues = [
        SubtitleCue(10.0, 12.0, "第一句"),
        SubtitleCue(15.0, 17.0, "中间已有字幕"),
        SubtitleCue(20.0, 22.0, "第三句"),
        SubtitleCue(30.0, 32.0, "第四句"),
    ]

    # 1) 区间内无字幕：保持「位于 #1 与 #2 之间」
    between_empty = _neighbor_cues(cues, 12.1, 14.9)
    assert between_empty["inside"] == []
    assert between_empty["label"] == "位于 #1 与 #2 之间"

    # 2) 区间内包含单条 #2：明确提示「包含 #2（位于 #1 与 #3 之间）」
    with_single = _neighbor_cues(cues, 12.1, 19.9)
    assert with_single["inside"] == [2]
    assert with_single["prev"]["i"] == 1
    assert with_single["next"]["i"] == 3
    assert with_single["label"] == "包含 #2（位于 #1 与 #3 之间）"

    # 3) 区间内包含连续多条 #2–#3：明确提示「包含 #2–#3（位于 #1 与 #4 之间）」
    with_multi = _neighbor_cues(cues, 12.1, 29.9)
    assert with_multi["inside"] == [2, 3]
    assert with_multi["label"] == "包含 #2–#3（位于 #1 与 #4 之间）"

    # 4) 全覆盖无前后锚点
    all_covered = _neighbor_cues(cues[:2], 0.0, 20.0)
    assert all_covered["inside"] == [1, 2]
    assert all_covered["label"] == "包含 #1–#2"


def test_handoff_post_reconciles_pending_missed_qa(tmp_path: Path, monkeypatch) -> None:
    """POST /api/handoff 覆盖 pending missed 空档后，应返回 qa_synced >= 1 并消项。"""
    pytest.importorskip("fastapi")
    from fastapi.testclient import TestClient

    import core.audit as audit_mod
    from core.audit import make_audit_payload, write_audit_payload
    from core.subtitles import SubtitleCue
    from server import app as server_app
    from server.config import ServerConfig

    monkeypatch.setattr(audit_mod, "OUTPUT_DIR", tmp_path)
    media_path = tmp_path / "ep_ho.wav"
    media_path.write_bytes(b"RIFF" + b"\x00" * 32)

    cfg = ServerConfig(
        output_dir=tmp_path,
        token="tok",
        settings_path=tmp_path / "settings.json",
    )
    app = server_app.create_app(cfg)
    client = TestClient(app)
    session = app.state.sessions.get(None)
    headers = {"Authorization": "Bearer tok", "X-KikuSub-Session": session.id}
    info = app.state.media.register(media_path)
    session.media_id = info.id
    session.media_path = str(media_path)
    session.media_key = "k_ep_ho"
    session.review_source = {"kind": "transcription"}
    session.replace_review([SubtitleCue(0.0, 2.0, "最初", id="c1")], label="seed")

    qa_text = make_audit_payload(
        media_path.name,
        [
            {
                "id": "missed:5000:7000",
                "kind": "missed",
                "group": "miss",
                "start": 5.0,
                "end": 7.0,
                "dur": 2.0,
                "status": "pending",
                "resolution": "",
                "text": "高音量空档",
            }
        ],
        {},
        latest_cue_count=1,
        engine="qwen",
        phase="done",
    )
    write_audit_payload(media_path, qa_text)
    session.set_qa_payload(qa_text)

    resp = client.post(
        "/api/handoff",
        headers=headers,
        json={
            "start": 4.8,
            "end": 7.2,
            "reason": "2 轮复听仍不收敛",
            "tried_attempts": ["rescue(whisper L/R)"],
        },
    )
    assert resp.status_code == 201
    body = resp.json()
    assert body["qa_synced"] >= 1

    qa_parsed = json.loads(session.qa_payload)
    by_id = {it["id"]: it for it in qa_parsed["items"]}
    assert by_id["missed:5000:7000"]["status"] != "pending"
