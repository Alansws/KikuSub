"""Phase 0（Step 0.1 & 0.2）：工作区版本号、Agent 活动态与项目级安全模式回归。"""

from __future__ import annotations

import json
from pathlib import Path

import pytest

pytest.importorskip("fastapi")

from fastapi.testclient import TestClient  # noqa: E402

from core import ai_proposal as proposals  # noqa: E402
from core import audit  # noqa: E402
from core import sensitive  # noqa: E402
from core.audit import make_audit_payload, write_audit_payload  # noqa: E402
from server.app import create_app  # noqa: E402
from server.config import ServerConfig  # noqa: E402

TOKEN = "phase0-token"
SID = "phase0-session-1"


def auth(*, actor: str = "", sid: str = SID) -> dict[str, str]:
    headers = {
        "Authorization": f"Bearer {TOKEN}",
        "X-Kikusub-Session": sid,
    }
    if actor:
        headers["X-Kikusub-Actor"] = actor
    return headers


def make_client(tmp_path: Path) -> TestClient:
    config = ServerConfig(
        token=TOKEN,
        output_dir=tmp_path,
        settings_path=tmp_path / "settings.json",
    )
    return TestClient(create_app(config))


def open_media(client: TestClient, tmp_path: Path, name: str = "ep01.mkv", *, sid: str = SID) -> tuple[str, Path]:
    media = tmp_path / name
    if not media.exists():
        media.write_bytes(b"video-bytes-" + name.encode("utf-8"))
    media_id = client.post("/api/media", headers=auth(sid=sid), json={"path": str(media)}).json()["id"]
    resp = client.post("/api/session/bind", headers=auth(sid=sid), json={"media_id": media_id})
    assert resp.status_code == 200, resp.text
    return media_id, media


def get_status(client: TestClient, *, sid: str = SID) -> dict:
    resp = client.get("/api/workspace/status", headers=auth(sid=sid))
    assert resp.status_code == 200, resp.text
    return resp.json()


# ---------------------------------------------------------------------------
# Step 0.2 纯模块：core/sensitive.py
# ---------------------------------------------------------------------------


def test_sensitive_normalize_and_roundtrip(tmp_path: Path) -> None:
    assert sensitive.normalize_mode(None) == "standard"
    assert sensitive.normalize_mode("SENSITIVE") == "sensitive"
    assert sensitive.normalize_mode("unknown") == "standard"
    with pytest.raises(ValueError):
        sensitive.normalize_mode("unknown", strict=True)

    media = tmp_path / "sample.mp4"
    media.write_bytes(b"m" * 64)
    assert sensitive.load_mode(tmp_path, media)["mode"] == "standard"
    assert sensitive.load_mode(tmp_path, media)["remembered"] is False

    saved = sensitive.save_mode(tmp_path, media, "sensitive")
    assert saved is not None and saved.parent.name == "modes"
    loaded = sensitive.load_mode(tmp_path, media)
    assert loaded["mode"] == "sensitive"
    assert loaded["remembered"] is True

    # 同名不同路径不共享安全模式
    twin = tmp_path / "other" / "sample.mp4"
    twin.parent.mkdir(parents=True)
    twin.write_bytes(b"n" * 64)
    assert sensitive.load_mode(tmp_path, twin)["mode"] == "standard"

    # 损坏的 JSON 退回 standard，不抛异常
    saved.write_text("{broken json", encoding="utf-8")
    assert sensitive.load_mode(tmp_path, media)["mode"] == "standard"


# ---------------------------------------------------------------------------
# Step 0.1：工作区版本号单调递增 + Agent 活动态
# ---------------------------------------------------------------------------


def test_workspace_revisions_monotonic_across_all_write_domains(
    tmp_path: Path, monkeypatch
) -> None:
    monkeypatch.setattr(audit, "OUTPUT_DIR", tmp_path, raising=False)
    client = make_client(tmp_path)
    _, media = open_media(client, tmp_path)

    s0 = get_status(client)
    assert s0["mode"] == "standard"
    assert s0["sensitive"] is False
    assert s0["agent_activity"] is None
    assert s0["active_job"] is None
    prev_ws = s0["workspace_revision"]

    # 1) 字幕写操作：cues rev 递增
    resp = client.post(
        "/api/cues",
        headers=auth(),
        json={
            "cues": [
                {"start": 1.0, "end": 3.0, "text": "こんにちは"},
                {"start": 3.5, "end": 5.5, "text": "元気ですか"},
            ],
            "label": "初始化字幕",
        },
    )
    assert resp.status_code == 200
    s1 = get_status(client)
    assert s1["workspace_revision"] > prev_ws
    assert s1["revisions"]["cues"] > s0["revisions"]["cues"]
    prev_ws = s1["workspace_revision"]

    # 2) 单句修改 + CLI actor header 记录 agent_activity（含 focus）
    resp = client.patch(
        "/api/cues/0",
        headers=auth(actor="cli"),
        json={"text": "こんにちは！", "label": "修补第 1 句"},
    )
    assert resp.status_code == 200
    s2 = get_status(client)
    assert s2["workspace_revision"] > prev_ws
    assert s2["revisions"]["cues"] > s1["revisions"]["cues"]
    assert s2["agent_activity"] is not None
    assert s2["agent_activity"]["source"] == "cli"
    assert s2["agent_activity"]["label"] == "修补第 1 句"
    assert s2["agent_activity"]["focus_index"] == 0
    assert s2["agent_activity"]["focus_time"] == 1.0
    prev_ws = s2["workspace_revision"]

    # 3) 译文写操作：translations rev 递增
    resp = client.post(
        "/api/translations",
        headers=auth(),
        json={"lang": "zh-Hans", "texts": ["你好！", "你好吗"]},
    )
    assert resp.status_code == 201
    s3 = get_status(client)
    assert s3["workspace_revision"] > prev_ws
    assert s3["revisions"]["translations"] > s2["revisions"]["translations"]
    # 非 actor 请求不覆盖 agent_activity
    assert s3["agent_activity"]["label"] == "修补第 1 句"
    prev_ws = s3["workspace_revision"]

    # 4) 章节写操作：chapters rev 递增
    resp = client.post(
        "/api/chapters",
        headers=auth(actor="cli"),
        json={"marks": [{"start": 0.0, "title": "开场"}], "label": "写入章节"},
    )
    assert resp.status_code == 200
    s4 = get_status(client)
    assert s4["workspace_revision"] > prev_ws
    assert s4["revisions"]["chapters"] > s3["revisions"]["chapters"]
    assert s4["agent_activity"]["label"] == "写入章节"
    prev_ws = s4["workspace_revision"]

    # 5) 词表写操作：glossary rev 递增
    resp = client.post(
        "/api/glossary",
        headers=auth(actor="cli"),
        json={"entries": [{"src": "ミク", "dst": "初音未来", "note": "角色"}]},
    )
    assert resp.status_code == 200
    s5 = get_status(client)
    assert s5["workspace_revision"] > prev_ws
    assert s5["revisions"]["glossary"] > s4["revisions"]["glossary"]
    assert "专名词表" in s5["agent_activity"]["label"]
    prev_ws = s5["workspace_revision"]

    # 6) 质检队列：GET /api/qa 不递增版本号，POST /api/qa/action 递增 qa rev
    qa_payload = make_audit_payload(
        media.name,
        [
            {
                "id": "qa-1",
                "kind": "suspect",
                "start": 1.0,
                "end": 3.0,
                "dur": 2.0,
                "text": "こんにちは！",
                "cues": [{"start": 1.0, "end": 3.0, "text": "こんにちは！"}],
            }
        ],
        {},
        1,
        0,
        engine="whisper",
        phase="done",
    )
    write_audit_payload(str(media), qa_payload)
    assert client.get("/api/qa", headers=auth()).status_code == 200
    assert get_status(client)["workspace_revision"] == prev_ws

    resp = client.post(
        "/api/qa/action",
        headers=auth(actor="cli"),
        json={"id": "qa-1", "action": "mark", "status": "done", "resolution": "kept"},
    )
    assert resp.status_code == 200
    assert resp.json()["ok"] is True
    s6 = get_status(client)
    assert s6["workspace_revision"] > prev_ws
    assert s6["revisions"]["qa"] > s5["revisions"]["qa"]
    prev_ws = s6["workspace_revision"]

    # 7) 第二版导入与删除：alt rev 递增
    alt_srt = tmp_path / "alt.srt"
    alt_srt.write_text("1\n00:00:01,000 --> 00:00:03,000\nこんにちは\n", encoding="utf-8")
    resp = client.post("/api/alt-review/import", headers=auth(actor="cli"), json={"path": str(alt_srt)})
    assert resp.status_code == 200
    s7 = get_status(client)
    assert s7["workspace_revision"] > prev_ws
    assert s7["revisions"]["alt"] > s6["revisions"]["alt"]
    prev_ws = s7["workspace_revision"]

    resp = client.delete("/api/alt-review", headers=auth(actor="cli"))
    assert resp.status_code == 200
    s7b = get_status(client)
    assert s7b["workspace_revision"] > prev_ws
    assert s7b["revisions"]["alt"] > s7["revisions"]["alt"]
    prev_ws = s7b["workspace_revision"]

    # 8) AI 提案保存与应用：workspace / cues rev 递增
    texts = ["こんにちは！", "元気ですか"]
    prop = {
        "version": proposals.PROPOSAL_VERSION,
        "kind": "polish",
        "source": {"count": 2, "digest": proposals.source_digest(texts)},
        "items": [
            {"i": 1, "before": "こんにちは！", "after": "こんにちは"},
            {"i": 2, "before": "元気ですか", "after": "元気ですか？"},
        ],
    }
    resp = client.post("/api/ai/proposal", headers=auth(actor="cli"), json={"kind": "polish", "proposal": prop})
    assert resp.status_code == 201
    s8a = get_status(client)
    assert s8a["workspace_revision"] > prev_ws
    prev_ws = s8a["workspace_revision"]

    resp = client.post("/api/ai/apply", headers=auth(actor="cli"), json={"kind": "polish"})
    assert resp.status_code == 200
    s8b = get_status(client)
    assert s8b["workspace_revision"] > prev_ws
    assert s8b["revisions"]["cues"] > s7b["revisions"]["cues"]
    prev_ws = s8b["workspace_revision"]

    # 9) Checkpoint / Undo / Redo 均递增版本号
    resp = client.post("/api/history/checkpoint", headers=auth(actor="cli"), json={"label": "批改前备份"})
    assert resp.status_code == 200
    s9a = get_status(client)
    assert s9a["workspace_revision"] > prev_ws
    assert "批改前备份" in s9a["agent_activity"]["label"]
    prev_ws = s9a["workspace_revision"]

    resp = client.post("/api/cues/undo", headers=auth(actor="cli"))
    assert resp.status_code == 200
    s9b = get_status(client)
    assert s9b["workspace_revision"] > prev_ws
    assert "撤回" in s9b["agent_activity"]["label"]
    prev_ws = s9b["workspace_revision"]

    resp = client.post("/api/cues/redo", headers=auth(actor="cli"))
    assert resp.status_code == 200
    s9c = get_status(client)
    assert s9c["workspace_revision"] > prev_ws
    assert "重做" in s9c["agent_activity"]["label"]


# ---------------------------------------------------------------------------
# Step 0.2：安全模式切换与按媒体指纹持久化恢复
# ---------------------------------------------------------------------------


def test_session_mode_switch_and_media_persistence(tmp_path: Path) -> None:
    client = make_client(tmp_path)
    media_a_id, _ = open_media(client, tmp_path, "sensitive_ep.mp4")

    # 默认 standard
    assert client.get("/api/session/mode", headers=auth()).json()["mode"] == "standard"
    assert client.get("/api/session", headers=auth()).json()["mode"] == "standard"
    assert get_status(client)["sensitive"] is False

    # 非法模式 422
    bad = client.post("/api/session/mode", headers=auth(), json={"mode": "invalid"})
    assert bad.status_code == 422

    # 切到 sensitive 并记忆落盘
    switched = client.post(
        "/api/session/mode",
        headers=auth(actor="cli"),
        json={"mode": "sensitive", "remember": True},
    )
    assert switched.status_code == 200
    body = switched.json()
    assert body["mode"] == "sensitive"
    assert body["sensitive"] is True
    assert body["remembered"] is True

    assert client.get("/api/session", headers=auth()).json()["sensitive"] is True
    status = get_status(client)
    assert status["mode"] == "sensitive"
    assert status["sensitive"] is True
    assert "敏感隔离" in status["agent_activity"]["label"]

    # 切到另一部普通影片 -> 自动复位为 standard
    open_media(client, tmp_path, "normal_ep.mp4")
    assert client.get("/api/session/mode", headers=auth()).json()["mode"] == "standard"

    # 切回敏感影片 -> 自动恢复为 sensitive
    rebind = client.post("/api/session/bind", headers=auth(), json={"media_id": media_a_id})
    assert rebind.status_code == 200
    assert rebind.json()["mode"] == "sensitive"
    assert client.get("/api/session/mode", headers=auth()).json()["mode"] == "sensitive"

    # 模拟重开应用（新 TestClient 实例、新会话）打开同一媒体 -> 自动恢复 sensitive
    fresh_client = make_client(tmp_path)
    open_media(fresh_client, tmp_path, "sensitive_ep.mp4", sid="fresh-sid")
    assert fresh_client.get("/api/session/mode", headers=auth(sid="fresh-sid")).json()["mode"] == "sensitive"

    # remember=False 只改当前会话内存，不覆盖磁盘记忆
    temp = fresh_client.post(
        "/api/session/mode",
        headers=auth(sid="fresh-sid"),
        json={"mode": "standard", "remember": False},
    )
    assert temp.status_code == 200
    assert temp.json()["mode"] == "standard"
    assert temp.json()["remembered"] is False

    # 再开新会话打开同一媒体，磁盘仍记着 sensitive
    third_client = make_client(tmp_path)
    open_media(third_client, tmp_path, "sensitive_ep.mp4", sid="third-sid")
    assert third_client.get("/api/session/mode", headers=auth(sid="third-sid")).json()["mode"] == "sensitive"
