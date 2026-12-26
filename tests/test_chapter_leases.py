"""Phase 3A: 纯内存章节租约、防重叠、后台任务撞锁、TTL 续期与自动里程碑隔离测试。"""

from __future__ import annotations

import time
from types import SimpleNamespace

from fastapi.testclient import TestClient

from core.chapters import ChapterMark
from core.subtitles import SubtitleCue
from server.app import create_app
from server.config import ServerConfig


def _build(tmp_path) -> tuple[TestClient, dict, object, object]:
    cfg = ServerConfig(
        token="secret",
        output_dir=tmp_path / "out",
        settings_path=tmp_path / "settings.json",
    )
    app = create_app(cfg)
    client = TestClient(app)
    headers = {"Authorization": "Bearer secret", "X-Kikusub-Session": "lease-test"}
    session = app.state.sessions.get_or_create_ephemeral("lease-test")
    session.chapters = [
        ChapterMark(id="ch-p1", start=0.0, end=100.0, title="P1"),
        ChapterMark(id="ch-p2", start=100.0, end=200.0, title="P2"),
        ChapterMark(id="ch-ov", start=50.0, end=150.0, title="OV"),
    ]
    session.review_cues = [
        SubtitleCue(start=10.0, end=15.0, text="P1-1"),
        SubtitleCue(start=110.0, end=115.0, text="P2-1"),
    ]
    return client, headers, session, app


def test_claim_rejects_duplicate_and_overlapping_chapters(tmp_path):
    client, headers, session, _ = _build(tmp_path)
    r1 = client.post("/api/chapters/claim", headers=headers, json={"chapter": "P1", "owner": "agent-a"})
    assert r1.status_code == 200
    lease_1 = r1.json()["lease_id"]

    # 同章再认领 -> 409
    r_dup = client.post("/api/chapters/claim", headers=headers, json={"chapter": "P1"})
    assert r_dup.status_code == 409
    assert r_dup.json()["code"] == "CHAPTER_LEASE_CONFLICT"

    # 直接调用注册表验证区间重叠拒绝（绕过 normalize_marks 截断）
    try:
        session.chapter_leases.claim("ch-ov", "OV", start=50.0, end=150.0)
        assert False, "重叠区间应被拒绝"
    except Exception as exc:  # noqa: BLE001
        assert getattr(exc, "code", "") == "CHAPTER_LEASE_CONFLICT"

    # 不重叠章节 P2 可正常认领
    r2 = client.post("/api/chapters/claim", headers=headers, json={"chapter": "P2", "owner": "agent-b"})
    assert r2.status_code == 200
    lease_2 = r2.json()["lease_id"]
    assert lease_2 != lease_1

    # 释放全部
    r_rel = client.post("/api/chapters/release", headers=headers, json={"all": True})
    assert r_rel.status_code == 200
    assert r_rel.json()["released"] == 2
    assert r_rel.json()["active_leases"] == []


def test_claim_rejects_when_project_has_active_job(tmp_path):
    client, headers, session, app = _build(tmp_path)
    orig_jobs = app.state.jobs
    app.state.jobs = SimpleNamespace(
        active_jobs=lambda: [SimpleNamespace(project_id=session.project_id)]
    )
    try:
        r = client.post("/api/chapters/claim", headers=headers, json={"chapter": "P1"})
        assert r.status_code == 409
        assert r.json()["code"] == "CHAPTER_LEASE_CONFLICT"
    finally:
        app.state.jobs = orig_jobs


def test_lease_ttl_expiry_and_invalid_lease_never_downgrades(tmp_path):
    client, headers, session, _ = _build(tmp_path)
    lease = session.chapter_leases.claim("ch-p1", "P1", start=0.0, end=100.0, ttl_s=0.05)
    lid = lease["lease_id"]
    assert session.chapter_leases.touch_and_validate(lid)["lease_id"] == lid
    time.sleep(0.08)
    assert not session.chapter_leases.has_active_leases()
    # 过期租约必须报错，绝不静默降级
    try:
        session.chapter_leases.touch_and_validate(lid)
        assert False, "过期租约应抛 409"
    except Exception as exc:  # noqa: BLE001
        assert getattr(exc, "code", "") == "CHAPTER_LEASE_CONFLICT"

    # 空媒体 GET /api/chapters 也必须含 active_leases 字段
    r_ch = client.get("/api/chapters", headers=headers)
    assert r_ch.status_code == 200
    assert r_ch.json()["active_leases"] == []


def test_pending_auto_milestones_isolated_per_lease_and_tolerate_rev_bump(tmp_path):
    _, _, session, _ = _build(tmp_path)
    session.set_pending_auto_milestone("ms-a", 10, key="L-aaa")
    session.set_pending_auto_milestone("ms-b", 10, key="L-bbb")

    # 即使 B 先写入推高 revision 到 12，A 仍能正确消费自己的 ms-a
    assert session.consume_pending_auto_milestone(12, key="L-aaa") == "ms-a"
    # B 的未受影响
    assert session.consume_pending_auto_milestone(10, key="L-bbb") == "ms-b"
    # 无 key 路径保持严格相等
    session.set_pending_auto_milestone("ms-legacy", 10, key="")
    assert session.consume_pending_auto_milestone(11, key="") == ""
