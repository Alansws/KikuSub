"""Phase 3B: FastAPI 全仓路由三分类强契约（适配 0.162 _IncludedRouter）与前置守卫测试。"""

from __future__ import annotations

from pathlib import Path

from fastapi.testclient import TestClient

from core.chapters import ChapterMark
from core.subtitles import SubtitleCue
from server import chapter_parallel as cp
from server.app import create_app
from server.config import ServerConfig


def _build(tmp_path: Path) -> tuple[TestClient, dict, object, object]:
    cfg = ServerConfig(
        token="secret",
        output_dir=tmp_path / "out",
        settings_path=tmp_path / "settings.json",
    )
    app = create_app(cfg)
    client = TestClient(app)
    headers = {"Authorization": "Bearer secret", "X-Kikusub-Session": "guard-test"}
    session = app.state.sessions.get_or_create_ephemeral("guard-test")
    session.chapters = [
        ChapterMark(id="ch-p1", start=0.0, end=100.0, title="P1"),
        ChapterMark(id="ch-p2", start=100.0, end=200.0, title="P2"),
    ]
    session.review_cues = [
        SubtitleCue(start=10.0, end=15.0, text="P1-1"),
        SubtitleCue(start=110.0, end=115.0, text="P2-1"),
    ]
    return client, headers, session, app


def test_all_non_get_api_routes_are_explicitly_classified(tmp_path):
    """通过 app.openapi()['paths'] 枚举全仓非 GET/HEAD/OPTIONS 的 /api/* 路由，防止 0 路由空测。"""
    _, _, _, app = _build(tmp_path)
    schema = app.openapi()
    discovered = {
        (method.upper(), path)
        for path, item in schema["paths"].items()
        if path.startswith("/api/")
        for method in item
        if method.upper() not in ("GET", "HEAD", "OPTIONS", "PARAMETERS")
    }
    # 删除批量队列 12 条写路由后实测 221 条
    assert len(discovered) >= 220, f"枚举到的非 GET 路由数异常偏少：{len(discovered)}"

    allow = cp.ALLOW_WITHOUT_LEASE
    leased = cp.LEASE_REQUIRED
    blocked = cp.BLOCK_IN_PARALLEL

    # 三桶互斥
    assert allow.isdisjoint(leased)
    assert allow.isdisjoint(blocked)
    assert leased.isdisjoint(blocked)

    classified = allow | leased | blocked
    missing = sorted(discovered - classified)
    assert not missing, f"存在未归类的写路由（必须在 chapter_parallel.py 显式分类）：{missing}"

    # 允许尚未合入的 Phase 4 预留路由存在，但除此之外不能有幽灵条目
    reserved = {("POST", "/api/glossary/upsert"), ("POST", "/api/chapters/auto-split")}
    ghosts = sorted((classified - discovered) - reserved)
    assert not ghosts, f"存在已删除或路径不匹配的幽灵路由条目：{ghosts}"


def test_parallel_guard_blocks_global_writes_before_handler(tmp_path):
    client, headers, session, _ = _build(tmp_path)
    r_claim = client.post("/api/chapters/claim", headers=headers, json={"chapter": "P1"})
    assert r_claim.status_code == 200
    lease_id = r_claim.json()["lease_id"]

    # 抽检关键全局写路由均在 handler 前被拦成 409 PARALLEL_MODE_LOCKED
    session.qa_payload = '{"phase":"done","items":[]}'
    checks = [
        ("POST", "/api/qa/action", {"item_id": "x", "action": "done"}),
        ("POST", "/api/qa/triage/adopt", {"item_ids": ["x"]}),
        ("POST", "/api/cues/resplit", {"indices": [1]}),
        ("POST", "/api/cues/uncertain/batch", {"ids": ["x"], "status": "resolved"}),
        ("POST", "/api/bookmark", {"index": 0}),
        ("POST", "/api/cues/draft/restore", {}),
        ("POST", "/api/jobs", {"media_id": "m1"}),
        ("POST", "/api/ai/local-batch", {"kind": "polish"}),
        ("POST", "/api/script/align", {"text": "hi"}),
        ("POST", "/api/projects/purge", {"project_id": "p1"}),
        ("PUT", "/api/workspace/scope", {"chapter": "P1"}),
        ("DELETE", "/api/workspace/scope", None),
        ("POST", "/api/chapters", {"marks": []}),
        ("POST", "/api/cues/batch-ops", {"ops": [{"op": "delete", "indices": [1]}]}),
        ("POST", "/api/handoff", {"start": 10.0, "end": 12.0, "reason": "test"}),
        ("POST", "/api/handoff/batch", {"items": []}),
        ("POST", "/api/qa/batch", {"action": "mark", "ids": ["x"]}),
    ]
    for method, path, body in checks:
        resp = client.request(method, path, headers=headers, json=body)
        assert resp.status_code == 409, f"{method} {path} 预期 409，实得 {resp.status_code}"
        assert resp.json().get("code") == "PARALLEL_MODE_LOCKED", f"{method} {path}: {resp.text}"
    assert session.qa_payload == '{"phase":"done","items":[]}'

    # 允许列表里的只读/辅助 POST 路由不被误杀成 PARALLEL_MODE_LOCKED
    r_win = client.post("/api/cues/export-windows", headers=headers, json={"windows": []})
    assert r_win.json().get("code") != "PARALLEL_MODE_LOCKED"
    r_lint = client.post("/api/style-memory/lint", headers=headers, json={"items": []})
    assert r_lint.json().get("code") != "PARALLEL_MODE_LOCKED"
    r_disc = client.post("/api/glossary/discover", headers=headers, json={})
    assert r_disc.json().get("code") != "PARALLEL_MODE_LOCKED"
    r_rescue_probe = client.post(
        "/api/rescue/probe",
        headers=headers,
        json={"media_id": "m1", "start": 0.0, "end": 5.0},
    )
    assert r_rescue_probe.json().get("code") != "PARALLEL_MODE_LOCKED"
    r_retry_probe = client.post(
        "/api/retry/probe",
        headers=headers,
        json={"media_id": "m1", "start": 0.0, "end": 5.0},
    )
    assert r_retry_probe.json().get("code") != "PARALLEL_MODE_LOCKED"

    # 释放后恢复
    assert client.post("/api/chapters/release", headers=headers, json={"lease_id": lease_id}).status_code == 200


def test_expired_lease_header_blocks_cues_but_does_not_deadlock_management(tmp_path):
    client, headers, _, _ = _build(tmp_path)
    expired_headers = {**headers, "X-KikuSub-Lease": "L-expired"}

    # GET /api/cues 带无效/过期头 -> 409
    r_cues = client.get("/api/cues", headers=expired_headers)
    assert r_cues.status_code == 409
    assert r_cues.json().get("code") == "CHAPTER_LEASE_CONFLICT"

    # 租约管理路由豁免，绝不死锁
    assert client.get("/api/chapters/leases", headers=expired_headers).status_code == 200
    assert client.post("/api/chapters/release", headers=expired_headers, json={"all": True}).status_code == 200
    assert client.post("/api/chapters/claim", headers=expired_headers, json={"chapter": "P1"}).status_code == 200
