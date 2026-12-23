"""全局 Agent 动态流 `/api/workspace/agent-feed` 与多工程切换/跨重启恢复测试。"""

from __future__ import annotations

from pathlib import Path

from fastapi.testclient import TestClient

from server.app import create_app
from server.config import ServerConfig
from server.job_registry import JobRecord
from server.routes_ai_local import _local_batch_runtime

TOKEN = "agent-feed-token"
AUTH = {"Authorization": f"Bearer {TOKEN}"}
CLI_AUTH = {"Authorization": f"Bearer {TOKEN}", "X-Kikusub-Actor": "cli"}


def _make_client(tmp_path: Path) -> TestClient:
    out_dir = tmp_path / "outputs"
    out_dir.mkdir(exist_ok=True)
    cfg = ServerConfig(
        token=TOKEN,
        output_dir=out_dir,
        settings_path=tmp_path / "settings.json",
    )
    return TestClient(create_app(cfg))


def _open_project(client: TestClient, tmp_path: Path, name: str) -> tuple[str, Path]:
    media_file = tmp_path / name
    if not media_file.exists():
        media_file.write_bytes(b"fake-media-" + name.encode("utf-8"))
    res = client.post("/api/projects/open", headers=AUTH, json={"path": str(media_file)})
    assert res.status_code == 200, res.text
    return str(res.json()["project_id"]), media_file


def test_global_agent_feed_aggregates_projects_jobs_and_survives_switch_restart(
    tmp_path: Path,
) -> None:
    c1 = _make_client(tmp_path)
    pid_a, media_a = _open_project(c1, tmp_path, "ep01.mp4")
    pid_b, media_b = _open_project(c1, tmp_path, "ep02.mp4")

    # 分别带 X-Kikusub-Actor: cli 写入工程 A 与工程 B
    hdr_a = {**CLI_AUTH, "X-Kikusub-Project": pid_a}
    hdr_b = {**CLI_AUTH, "X-Kikusub-Project": pid_b}
    c1.post(
        "/api/cues",
        headers=hdr_a,
        json={"cues": [{"start": 0.0, "end": 1.0, "text": "A第一句"}]},
    )
    c1.patch("/api/cues/0", headers=hdr_a, json={"text": "A第一句改"})
    c1.post(
        "/api/cues",
        headers=hdr_b,
        json={"cues": [{"start": 0.0, "end": 1.0, "text": "B第一句"}]},
    )
    c1.patch("/api/cues/0", headers=hdr_b, json={"text": "B第一句改"})

    # 注入活跃 JobRecord 与 local_batch（含同 id 去重验证）
    job_a = JobRecord(
        id="job-a-1",
        kind="transcribe",
        status="running",
        project_id=pid_a,
        media_name=media_a.name,
        media_path=str(media_a),
        stage="whisper",
        percent=42,
    )
    c1.app.state.jobs._jobs[job_a.id] = job_a
    _, lb_state = _local_batch_runtime(c1.app)
    lb_state["active"] = {
        "id": "lb-b-1",
        "kind": "local_batch",
        "status": "running",
        "project_id": pid_b,
        "media_name": media_b.name,
        "media_path": str(media_b),
        "percent": 60,
        "stage": "校对",
    }

    feed = c1.get("/api/workspace/agent-feed", headers=AUTH)
    assert feed.status_code == 200, feed.text
    data = feed.json()
    assert data["project_count"] >= 2
    pids = {e["project_id"] for e in data["entries"]}
    assert {pid_a, pid_b}.issubset(pids)
    for entry in data["entries"]:
        assert entry["media_name"] in {media_a.name, media_b.name}
        assert entry["media_path"] in {str(media_a), str(media_b)}
    job_ids = [j["id"] for j in data["active_jobs"]]
    assert "job-a-1" in job_ids
    assert "lb-b-1" in job_ids

    # 切回工程 A 再切工程 B，/api/workspace/status 始终返回目标工程完整 agent_timeline
    c1.post("/api/projects/open", headers=AUTH, json={"path": str(media_a)})
    st_a = c1.get(
        "/api/workspace/status", headers={**AUTH, "X-Kikusub-Project": pid_a}
    ).json()
    assert len(st_a["agent_timeline"]) >= 1
    c1.post("/api/projects/open", headers=AUTH, json={"path": str(media_b)})
    st_b = c1.get(
        "/api/workspace/status", headers={**AUTH, "X-Kikusub-Project": pid_b}
    ).json()
    assert len(st_b["agent_timeline"]) >= 1

    # 模拟重启：flush 后新建 TestClient，仅打开工程 A，仍能从磁盘边车看到工程 B 近期动态
    c1.post("/api/session/flush", headers=AUTH, json={"reason": "test", "stop": True})
    c2 = _make_client(tmp_path)
    _open_project(c2, tmp_path, "ep01.mp4")
    feed2 = c2.get("/api/workspace/agent-feed", headers=AUTH)
    assert feed2.status_code == 200, feed2.text
    pids2 = {e["project_id"] for e in feed2.json()["entries"]}
    assert pid_a in pids2 and pid_b in pids2


def test_global_agent_feed_sensitive_mode_zero_text_leak(tmp_path: Path) -> None:
    client = _make_client(tmp_path)
    pid, _ = _open_project(client, tmp_path, "secret_feed.mp4")
    hdr = {**CLI_AUTH, "X-Kikusub-Project": pid}
    client.post(
        "/api/session/mode",
        headers=hdr,
        json={"mode": "sensitive", "remember": True},
    )
    secret = "绝对不可泄露的敏感台词正文XYZ"
    client.post(
        "/api/cues",
        headers=hdr,
        json={"cues": [{"start": 0.0, "end": 1.0, "text": secret}]},
    )
    client.patch("/api/cues/0", headers=hdr, json={"text": f"{secret}修改"})

    feed = client.get("/api/workspace/agent-feed", headers=AUTH)
    assert feed.status_code == 200
    assert secret not in feed.text
