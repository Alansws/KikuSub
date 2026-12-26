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


def test_second_line_of_defense_blocks_direct_calls_and_preserves_cursor(tmp_path):
    from server.cue_patch import patch_session_cues
    from server.cue_resplit import resplit_session_cues
    from server.errors import ApiError
    from server.session_history import jump_history_state
    from server.uncertain_ops import accept_reviewed_flags

    _, _, session, _ = _build(tmp_path)
    session.review_cues = [
        SubtitleCue(start=10.0, end=15.0, text="P1-1"),
        SubtitleCue(start=15.0, end=20.0, text="P1-2"),
        SubtitleCue(start=110.0, end=115.0, text="P2-1"),
    ]
    session.update_cue(0, 10.0, 15.0, "P1-1-init")
    cursor_before = session.history_cursor

    session.chapter_leases.claim("ch-p1", "P1", start=0.0, end=100.0)

    def _expect_locked(fn):
        try:
            fn()
            assert False, f"{fn} 应抛 PARALLEL_MODE_LOCKED"
        except ApiError as exc:
            assert exc.code == "PARALLEL_MODE_LOCKED"

    _expect_locked(lambda: patch_session_cues(session, ops=[{"op": "delete", "indices": [1]}], dry_run=False))
    _expect_locked(lambda: resplit_session_cues(session, indices=[0, 1], at=14.0, left_text="a", right_text="b"))
    _expect_locked(lambda: accept_reviewed_flags(session))
    _expect_locked(lambda: session.set_bookmark({"index": 0}))
    _expect_locked(lambda: session.update_cue(0, 10.0, 15.0, "bad"))
    _expect_locked(lambda: jump_history_state(session, index=0))
    assert session.history_cursor == cursor_before


def test_six_thread_parallel_chapter_stress(tmp_path):
    import threading
    from core import ai_proposal as proposals

    client, headers, session, _ = _build(tmp_path)
    session.chapters = [
        ChapterMark(id=f"ch-p{i}", start=float(i * 100), end=float((i + 1) * 100), title=f"P{i}")
        for i in range(6)
    ]
    cues = []
    for i in range(6):
        for j in range(10):
            s = i * 100.0 + j * 5.0 + 1.0
            cues.append(SubtitleCue(start=s, end=s + 2.0, text=f"P{i}-{j + 1}"))
    session.review_cues = cues

    leases = {}
    for i in range(6):
        r = client.post("/api/chapters/claim", headers=headers, json={"chapter": f"P{i}"})
        assert r.status_code == 200
        leases[i] = r.json()["lease_id"]

    errors: list[str] = []

    def worker(idx: int) -> None:
        ch = f"P{idx}"
        hdr = {**headers, "X-KikuSub-Lease": leases[idx]}
        try:
            # 1. insert
            r1 = client.post(
                "/api/cues/batch-ops",
                headers=hdr,
                json={
                    "chapter": ch,
                    "ops": [
                        {
                            "op": "insert",
                            "start": idx * 100.0 + 90.0,
                            "end": idx * 100.0 + 92.0,
                            "text": f"P{idx}-ins",
                            "after": 10,
                        }
                    ],
                },
            )
            assert r1.status_code == 200, r1.text

            # 2. polish subwindow 1..5
            ch_cues = client.get("/api/cues", params={"chapter": ch}, headers=hdr).json()["cues"]
            sub_texts = [c["text"] for c in ch_cues[:5]]
            prop = proposals.build_proposal(
                kind="polish",
                src_lang="ja",
                texts=sub_texts,
                items=[{"i": k, "after": f"{sub_texts[k - 1]}R"} for k in range(1, 6)],
                cue_span=(1, 5),
            )
            r2 = client.post(
                "/api/ai/apply",
                headers=hdr,
                json={"kind": "polish", "chapter": ch, "proposal": prop},
            )
            assert r2.status_code == 200, r2.text

            # 3. translate subwindow 1..5
            r_texts = [f"{sub_texts[k - 1]}R" for k in range(1, 6)]
            tr_prop = proposals.build_proposal(
                kind="translate",
                src_lang="ja",
                dst_lang="zh-Hans",
                texts=r_texts,
                items=[{"i": k, "after": f"中-{ch}-{k}"} for k in range(1, 6)],
                cue_span=(1, 5),
            )
            r3 = client.post(
                "/api/translations",
                headers=hdr,
                json={"lang": "zh-Hans", "chapter": ch, "proposal": tr_prop},
            )
            assert r3.status_code == 201, r3.text
        except Exception as exc:  # noqa: BLE001
            errors.append(f"{ch}: {exc}")

    threads = [threading.Thread(target=worker, args=(i,)) for i in range(6)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()

    assert not errors, errors
    assert len(session.review_cues) == 66
    for i in range(6):
        ch_cues = [c for c in session.review_cues if i * 100.0 <= c.start < (i + 1) * 100.0]
        assert len(ch_cues) == 11
        assert ch_cues[0].text == f"P{i}-1R"
        assert ch_cues[-1].text == f"P{i}-ins"
    track = session.translations["zh-Hans"]
    assert len(track.texts) == 66
    assert sum(1 for t in track.texts if t.startswith("中-P")) == 30
