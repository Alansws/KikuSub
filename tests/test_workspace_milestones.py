"""工作区里程碑存档、跨重启近期历史与 Agent 时间线联动回归测试。"""

from __future__ import annotations

import json
import time
from pathlib import Path

from fastapi.testclient import TestClient

from core.project_purge import purge_project
from core.workspace_history import (
    AUTO_MILESTONE_LIMIT,
    MANUAL_MILESTONE_LIMIT,
    agent_timeline_path,
    history_path,
    milestones_path,
)
from core.workspace_snapshot import workspace_path
from server.app import create_app
from server.config import ServerConfig
from server.sessions import media_cache_key

TOKEN = "milestone-test-token"
AUTH = {"Authorization": f"Bearer {TOKEN}"}


def _make_client(tmp_path: Path) -> TestClient:
    out_dir = tmp_path / "outputs"
    out_dir.mkdir(exist_ok=True)
    cfg = ServerConfig(
        token=TOKEN,
        output_dir=out_dir,
        settings_path=tmp_path / "settings.json",
    )
    app = create_app(cfg)
    return TestClient(app)


def _bind_media(client: TestClient, tmp_path: Path, name: str = "ep01.mp4") -> tuple[str, Path]:
    media_file = tmp_path / name
    if not media_file.exists():
        media_file.write_bytes(b"fake-media-" + name.encode("utf-8"))
    imported = client.post("/api/media", headers=AUTH, json={"path": str(media_file)})
    assert imported.status_code == 200, imported.text
    mid = imported.json()["id"]
    bound = client.post("/api/session/bind", headers=AUTH, json={"media_id": mid})
    assert bound.status_code == 200, bound.text
    return mid, media_file


def test_milestones_and_history_persist_across_restart_with_bak_fallback(tmp_path: Path) -> None:
    c1 = _make_client(tmp_path)
    _, media_file = _bind_media(c1, tmp_path)
    out_dir = tmp_path / "outputs"
    mkey = media_cache_key(str(media_file))

    c1.post(
        "/api/cues",
        headers=AUTH,
        json={"cues": [{"start": 0.0, "end": 1.0, "text": "第一句"}]},
    )
    c1.patch("/api/cues/0", headers=AUTH, json={"text": "第二版"})
    ms = c1.post(
        "/api/cues/milestones",
        headers=AUTH,
        json={"title": "精校前备份", "kind": "manual"},
    )
    assert ms.status_code == 200, ms.text
    ms_id = ms.json()["item"]["id"]

    c1.post("/api/history/checkpoint", headers=AUTH, json={"label": "手动节点"})
    c1.patch("/api/cues/0", headers=AUTH, json={"text": "第三版"})
    flushed = c1.post("/api/session/flush", headers=AUTH, json={"reason": "test", "stop": True})
    assert flushed.status_code == 200

    # 故意写坏主 .milestones.json 与 .history.json，但保留先前的 .bak
    pdir = out_dir / "projects" / c1.app.state.projects.active_project_id
    ms_file = milestones_path(out_dir, media_file, mkey, project_dir=pdir)
    hist_file = history_path(out_dir, media_file, mkey, project_dir=pdir)
    assert ms_file.is_file() and hist_file.is_file()
    # 再写入一次以生成 .bak，然后破坏主文件
    c1.post("/api/cues/milestones", headers=AUTH, json={"title": "临时触发bak", "kind": "auto"})
    ms_file.write_text("{corrupt-json", encoding="utf-8")

    # 重启新 TestClient 并重新绑定同一部片
    c2 = _make_client(tmp_path)
    _bind_media(c2, tmp_path)

    listed = c2.get("/api/cues/milestones", headers=AUTH).json()
    assert any(item["id"] == ms_id for item in listed["items"])
    hist = c2.get("/api/cues/history", headers=AUTH).json()
    assert hist["limit"] == 200
    assert len(hist["items"]) >= 3
    assert c2.post("/api/cues/undo", headers=AUTH).status_code == 200
    assert c2.get("/api/cues", headers=AUTH).json()["cues"][0]["text"] == "第二版"


def test_reconcile_when_workspace_newer_than_history(tmp_path: Path) -> None:
    c1 = _make_client(tmp_path)
    _, media_file = _bind_media(c1, tmp_path)
    out_dir = tmp_path / "outputs"
    mkey = media_cache_key(str(media_file))

    c1.post("/api/cues", headers=AUTH, json={"cues": [{"start": 0.0, "end": 1.0, "text": "旧台词"}]})
    c1.post("/api/session/flush", headers=AUTH, json={"reason": "test", "stop": True})

    # 模拟崩溃：.workspace.json 比 .history.json 更新
    pdir = out_dir / "projects" / c1.app.state.projects.active_project_id
    ws_file = workspace_path(out_dir, media_file, mkey, project_dir=pdir)
    ws_doc = json.loads(ws_file.read_text(encoding="utf-8"))
    ws_doc["cues"][0]["text"] = "崩前最新台词"
    ws_file.write_text(json.dumps(ws_doc, ensure_ascii=False), encoding="utf-8")

    c2 = _make_client(tmp_path)
    _bind_media(c2, tmp_path)
    hist = c2.get("/api/cues/history", headers=AUTH).json()
    assert hist["items"][-1]["label"] == "恢复上次自动保存"
    assert c2.get("/api/cues", headers=AUTH).json()["cues"][0]["text"] == "崩前最新台词"

    # 按 ⌘Z 可平滑退回到崩前记录点
    undone = c2.post("/api/cues/undo", headers=AUTH)
    assert undone.status_code == 200
    assert undone.json()["cues"][0]["text"] == "旧台词"


def test_milestone_capacity_limits_and_restore_undo(tmp_path: Path) -> None:
    client = _make_client(tmp_path)
    _bind_media(client, tmp_path)
    client.post("/api/cues", headers=AUTH, json={"cues": [{"start": 0.0, "end": 1.0, "text": "初始"}]})

    # 1 条手动 + 35 条自动：自动淘汰到 30 条，手动永不淘汰
    manual_id = client.post(
        "/api/cues/milestones", headers=AUTH, json={"title": "永久手动", "kind": "manual"}
    ).json()["item"]["id"]
    for i in range(AUTO_MILESTONE_LIMIT + 5):
        r = client.post(
            "/api/cues/milestones", headers=AUTH, json={"title": f"自动{i}", "kind": "auto"}
        )
        assert r.status_code == 200

    items = client.get("/api/cues/milestones", headers=AUTH).json()["items"]
    auto_items = [x for x in items if x["kind"] == "auto"]
    assert len(auto_items) == AUTO_MILESTONE_LIMIT
    assert any(x["id"] == manual_id for x in items)

    # 手动达 50 条后第 51 条返回 422
    for i in range(MANUAL_MILESTONE_LIMIT - 1):
        r = client.post(
            "/api/cues/milestones", headers=AUTH, json={"title": f"手动{i}", "kind": "manual"}
        )
        assert r.status_code == 200
    over = client.post(
        "/api/cues/milestones", headers=AUTH, json={"title": "超限", "kind": "manual"}
    )
    assert over.status_code == 422

    # 恢复里程碑生成可撤销历史
    client.patch("/api/cues/0", headers=AUTH, json={"text": "修改后"})
    restored = client.post(f"/api/cues/milestones/{manual_id}/restore", headers=AUTH)
    assert restored.status_code == 200
    assert restored.json()["cues"][0]["text"] == "初始"
    undone = client.post("/api/cues/undo", headers=AUTH)
    assert undone.status_code == 200
    assert undone.json()["cues"][0]["text"] == "修改后"


def test_branch_backup_on_jump_and_edit_with_dedup(tmp_path: Path) -> None:
    client = _make_client(tmp_path)
    _bind_media(client, tmp_path)
    client.post("/api/cues", headers=AUTH, json={"cues": [{"start": 0.0, "end": 1.0, "text": "v0"}]})
    client.patch("/api/cues/0", headers=AUTH, json={"text": "v1"})
    time.sleep(0.02)
    client.post("/api/cues/1/delete" if False else "/api/history/checkpoint", headers=AUTH, json={"label": "中间点"})
    client.patch("/api/cues/0", headers=AUTH, json={"text": "v2-future"})

    hist = client.get("/api/cues/history", headers=AUTH).json()
    first_seq = hist["items"][1]["seq"]
    client.post("/api/cues/history/jump", headers=AUTH, json={"seq": first_seq})
    client.patch("/api/cues/0", headers=AUTH, json={"text": "v1-new-branch"})

    items = client.get("/api/cues/milestones", headers=AUTH).json()["items"]
    backups = [x for x in items if x["category"] == "branch_backup"]
    assert len(backups) == 1
    assert "回退前自动存档" in backups[0]["title"]

    # 恢复该自动分支存档可找回 v2-future
    res = client.post(f"/api/cues/milestones/{backups[0]['id']}/restore", headers=AUTH)
    assert res.status_code == 200
    assert res.json()["cues"][0]["text"] == "v2-future"


def test_agent_timeline_monotonic_seq_and_no_crosstalk(tmp_path: Path) -> None:
    client = _make_client(tmp_path)
    _bind_media(client, tmp_path)
    client.post("/api/cues", headers=AUTH, json={"cues": [{"start": 0.0, "end": 1.0, "text": "原文"}]})

    cli_headers = {**AUTH, "X-Kikusub-Actor": "cli", "X-Kikusub-Actor-Label": "Agent%20%E6%94%B9%E5%AD%97"}
    ms = client.post(
        "/api/cues/milestones",
        headers=cli_headers,
        json={"title": "改字前", "kind": "auto", "category": "agent_pre_op", "silent_timeline": True},
    )
    assert ms.status_code == 200
    ms_id = ms.json()["item"]["id"]

    # 紧接着改字幕
    client.patch("/api/cues/0", headers=cli_headers, json={"text": "Agent改后"})
    status = client.get("/api/workspace/status", headers=AUTH).json()
    timeline = [e for e in status["agent_timeline"] if e.get("source") == "cli"]
    assert len(timeline) == 1
    entry = timeline[0]
    assert entry["milestone_id"] == ms_id
    assert entry["history_seq"] is not None
    assert entry["pre_history_seq"] is not None
    assert entry["undone"] is False
    assert entry["can_rollback"] is True

    # 撤回后实时变为 undone=True
    client.post("/api/cues/undo", headers=AUTH)
    status2 = client.get("/api/workspace/status", headers=AUTH).json()
    entry2 = [e for e in status2["agent_timeline"] if e.get("source") == "cli"][0]
    assert entry2["undone"] is True
    assert entry2["can_rollback"] is False

    # 防串扰：建自动里程碑后下一个请求 422 失败，再后续无关写操作不应绑定旧 milestone_id
    ms2 = client.post(
        "/api/cues/milestones",
        headers=cli_headers,
        json={"title": "失败前", "kind": "auto", "category": "agent_pre_op", "silent_timeline": True},
    )
    assert ms2.status_code == 200
    bad = client.patch("/api/cues/999", headers=cli_headers, json={"text": "越界"})
    assert bad.status_code in (404, 422)
    client.patch("/api/cues/0", headers=cli_headers, json={"text": "无关写入"})
    status3 = client.get("/api/workspace/status", headers=AUTH).json()
    last_entry = status3["agent_timeline"][-1]
    assert last_entry["milestone_id"] == ""


def test_purge_and_relink_and_sensitive_mode(tmp_path: Path) -> None:
    client = _make_client(tmp_path)
    _, media_file = _bind_media(client, tmp_path, "secret_ep.mp4")
    out_dir = tmp_path / "outputs"
    mkey = media_cache_key(str(media_file))

    client.post("/api/session/mode", headers=AUTH, json={"mode": "sensitive", "remember": True})
    client.post("/api/cues", headers=AUTH, json={"cues": [{"start": 0.0, "end": 1.0, "text": "敏感台词正文"}]})
    ms = client.post("/api/cues/milestones", headers=AUTH, json={"title": "自动存档", "kind": "auto"}).json()["item"]
    assert "敏感台词正文" not in ms.get("title", "")
    assert "敏感台词正文" not in ms.get("summary", "")

    client.post("/api/session/flush", headers=AUTH, json={"reason": "test", "stop": False})
    pdir = out_dir / "projects" / client.app.state.projects.active_project_id
    assert milestones_path(out_dir, media_file, mkey, project_dir=pdir).is_file()
    assert history_path(out_dir, media_file, mkey, project_dir=pdir).is_file()

    # relink 迁移到新路径（O(1) 保持同 project_id 与 project_dir）
    new_media = tmp_path / "renamed_ep.mp4"
    new_media.write_bytes(b"renamed-media")
    rel = client.post(
        "/api/media/relink",
        headers=AUTH,
        json={"old_path": str(media_file), "new_path": str(new_media)},
    )
    assert rel.status_code == 200
    assert milestones_path(out_dir, new_media, mkey, project_dir=pdir).is_file()
    assert history_path(out_dir, new_media, mkey, project_dir=pdir).is_file()

    # purge_project 清理工程的 milestones.json 和 history.json
    purge_project(out_dir, new_media, mode="reset", project_dir=pdir)
    assert not milestones_path(out_dir, new_media, mkey, project_dir=pdir).exists()
    assert not history_path(out_dir, new_media, mkey, project_dir=pdir).exists()


def test_history_persists_up_to_100_steps_and_agent_timeline_survives_restart(tmp_path: Path) -> None:
    c1 = _make_client(tmp_path)
    _, media_file = _bind_media(c1, tmp_path, "long_hist.mp4")
    out_dir = tmp_path / "outputs"
    mkey = media_cache_key(str(media_file))

    c1.post(
        "/api/cues",
        headers=AUTH,
        json={"cues": [{"start": 0.0, "end": 1.0, "text": "初始句"}]},
    )
    cli_headers = {**AUTH, "X-Kikusub-Actor": "cli"}
    for i in range(105):
        # 跳过合并窗口：用 insert 写入独立历史步
        resp = c1.post(
            "/api/cues/0/insert",
            headers=cli_headers if i == 104 else AUTH,
            json={"index": 0, "start": float(i), "end": float(i) + 0.5, "text": f"步{i}"},
        )
        assert resp.status_code == 200, resp.text

    c1.post("/api/session/flush", headers=AUTH, json={"reason": "test", "stop": True})
    pdir = out_dir / "projects" / c1.app.state.projects.active_project_id
    tl_file = agent_timeline_path(out_dir, media_file, mkey, project_dir=pdir)
    assert tl_file.is_file()

    # 重启新 TestClient 绑定同一部片：历史尾段应保留 100 步，agent_timeline 完整恢复且 id 单调递增
    c2 = _make_client(tmp_path)
    _bind_media(c2, tmp_path, "long_hist.mp4")
    hist = c2.get("/api/cues/history", headers=AUTH).json()
    assert len(hist["items"]) == 100

    st1 = c2.get("/api/workspace/status", headers=AUTH).json()
    assert len(st1["agent_timeline"]) >= 1
    prev_id = st1["agent_timeline"][-1]["id"]
    resp2 = c2.post(
        "/api/cues/0/insert",
        headers=cli_headers,
        json={"index": 0, "start": 200.0, "end": 201.0, "text": "重启后追加"},
    )
    assert resp2.status_code == 200, resp2.text
    st2 = c2.get("/api/workspace/status", headers=AUTH).json()
    assert st2["agent_timeline"][-1]["id"] > prev_id

    # 空字幕工程只做 CLI note_activity（history 为空、payload is None）经 flush 与重启后依然恢复
    c3 = _make_client(tmp_path)
    _, empty_media = _bind_media(c3, tmp_path, "empty_audit.mp4")
    empty_mkey = media_cache_key(str(empty_media))
    empty_pdir = out_dir / "projects" / c3.app.state.projects.active_project_id
    sess3 = c3.app.state.sessions.get(c3.cookies.get("kikusub_sid") or "")
    assert sess3 is not None
    sess3.note_activity(source="cli", label="只读审计：检查时间轴", category="audit")
    flushed = c3.post("/api/session/flush", headers=AUTH, json={"reason": "test", "stop": True})
    assert flushed.status_code == 200
    assert agent_timeline_path(out_dir, empty_media, empty_mkey, project_dir=empty_pdir).is_file()

    c4 = _make_client(tmp_path)
    _bind_media(c4, tmp_path, "empty_audit.mp4")
    st4 = c4.get("/api/workspace/status", headers=AUTH).json()
    assert len(st4["agent_timeline"]) == 1
    assert st4["agent_timeline"][0]["label"] == "只读审计：检查时间轴"

    # purge_project(mode="reset") 后 agent_timeline.json 被彻底清理
    purge_project(out_dir, empty_media, mode="reset", project_dir=empty_pdir)
    assert not agent_timeline_path(out_dir, empty_media, empty_mkey, project_dir=empty_pdir).exists()
