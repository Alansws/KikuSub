"""并行分章 v2：并行 Handoff、章节边界 QA 防越界消项、并发锁与并行 QA 销项测试。"""

from __future__ import annotations

import json
import threading
from argparse import Namespace
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from core import handoff as handoff_store
from core import qa as qa_core
from core.audit import load_audit_payload, write_audit_payload
from core.subtitles import SubtitleCue
from server.app import create_app
from server.config import ServerConfig
from tools.kikusub import cmd_ai
from tools.kikusub.cli_common import CliError


def _make_qa_payload(media_name: str, items: list[dict], statuses: dict | None = None) -> str:
    return qa_core.make_audit_payload(
        media_name,
        items,
        statuses or {},
        4,
        0,
        1,
        None,
        phase="done",
    )


def _build_env(tmp_path: Path):
    media_file = tmp_path / "ep01.mp4"
    media_file.write_bytes(b"\x00" * 1024)
    out_dir = tmp_path / "out"
    out_dir.mkdir(parents=True, exist_ok=True)
    cfg = ServerConfig(
        token="secret",
        output_dir=out_dir,
        settings_path=tmp_path / "settings.json",
    )
    app = create_app(cfg)
    client = TestClient(app)
    headers = {"Authorization": "Bearer secret", "X-Kikusub-Session": "par-hq"}
    session = app.state.sessions.get_or_create_ephemeral("par-hq")
    media_id = client.post("/api/media", headers=headers, json={"path": str(media_file)}).json()["id"]
    r_bind = client.post("/api/session/bind", headers=headers, json={"media_id": media_id})
    assert r_bind.status_code == 200, r_bind.text
    # 重新取回绑定后的真实会话（可能是 project 会话，与 ephemeral 不同）
    session_key = headers["X-Kikusub-Session"]
    session = app.state.sessions.get_or_create_ephemeral(session_key)
    session.media_id = media_id
    session.media_path = str(media_file)
    r_ch = client.post(
        "/api/chapters",
        headers=headers,
        json={
            "marks": [
                {"id": "ch-p1", "start": 0.0, "end": 100.0, "title": "P1"},
                {"id": "ch-p2", "start": 100.0, "end": 200.0, "title": "P2"},
            ]
        },
    )
    assert r_ch.status_code == 200, r_ch.text
    session.review_cues = [
        SubtitleCue(start=10.0, end=15.0, text="P1-1"),
        SubtitleCue(start=95.0, end=99.0, text="P1-2"),
        SubtitleCue(start=110.0, end=115.0, text="P2-1"),
    ]
    qa_items = [
        {"id": "qa-p1-a", "kind": "coverage", "start": 20.0, "end": 22.0, "text": ""},
        {"id": "qa-p1-edge", "kind": "coverage", "start": 99.5, "end": 101.0, "text": ""},
        {"id": "qa-p2-near", "kind": "coverage", "start": 100.05, "end": 101.0, "text": ""},
        {"id": "qa-p2-b", "kind": "missed", "start": 120.0, "end": 122.0, "text": ""},
    ]
    raw_qa = _make_qa_payload(media_file.name, qa_items)
    write_audit_payload(media_file, raw_qa, project_dir=session.project_dir or None)
    session.set_qa_payload(raw_qa, bump=False)
    return client, headers, session, app, media_file, out_dir


def _claim(client: TestClient, headers: dict, chapter: str) -> str:
    r = client.post("/api/chapters/claim", headers=headers, json={"chapter": chapter})
    assert r.status_code == 200, r.text
    return r.json()["lease_id"]


def test_parallel_handoff_requires_lease_and_validates_empty_batch(tmp_path):
    client, headers, session, _, _, _ = _build_env(tmp_path)
    lease_p1 = _claim(client, headers, "P1")

    # 无租约 -> 409（含空 items 列表）
    r1 = client.post("/api/handoff", headers=headers, json={"start": 10.0, "end": 12.0})
    assert r1.status_code == 409
    assert r1.json()["code"] == "PARALLEL_MODE_LOCKED"

    r2 = client.post("/api/handoff/batch", headers=headers, json={"items": []})
    assert r2.status_code == 409
    assert r2.json()["code"] == "PARALLEL_MODE_LOCKED"

    # 持 P1 租约传 chapter=P2 -> 409 CHAPTER_LEASE_CONFLICT
    r3 = client.post(
        "/api/handoff",
        headers={**headers, "X-KikuSub-Lease": lease_p1},
        json={"start": 110.0, "end": 112.0, "chapter": "P2"},
    )
    assert r3.status_code == 409
    assert r3.json()["code"] == "CHAPTER_LEASE_CONFLICT"

    # 释放后恢复单会话
    assert client.post("/api/chapters/release", headers=headers, json={"lease_id": lease_p1}).status_code == 200
    assert not session.chapter_leases.has_active_leases()


def test_parallel_handoff_and_cues_patch_do_not_reconcile_neighbor_chapter_qa(tmp_path):
    client, headers, session, _, media_file, _ = _build_env(tmp_path)
    lease_p1 = _claim(client, headers, "P1")
    h_p1 = {**headers, "X-KikuSub-Lease": lease_p1}

    # P1 在 [99.5, 100.0] 登记 handoff：应当消掉归属 P1 的 qa-p1-edge(99.5)，绝不能误消 P2 边界 50ms 处的 qa-p2-near(100.05)
    r_ho = client.post(
        "/api/handoff",
        headers=h_p1,
        json={"start": 99.5, "end": 100.0, "reason": "轻耳语", "chapter": "P1", "lease": lease_p1},
    )
    assert r_ho.status_code == 201, r_ho.text
    assert r_ho.json()["qa_synced"] == 1

    qa_data = client.get("/api/qa", headers=headers).json()
    statuses = qa_data.get("statuses") or {}
    assert statuses["qa-p1-edge"]["status"] == "skipped"
    assert statuses["qa-p1-edge"]["resolution"] == "handoff"
    assert "qa-p2-near" not in statuses or statuses["qa-p2-near"].get("status") == "pending"

    # P1 紧贴边界 [99.5, 100.0] 插入字幕：同样绝不能借 tol=0.15 误消 P2 的 qa-p2-near(100.05)
    r_ins = client.post(
        "/api/cues/batch-ops",
        headers=h_p1,
        json={
            "ops": [{"op": "insert", "start": 99.5, "end": 100.0, "text": "補漏"}],
            "chapter": "P1",
            "lease": lease_p1,
        },
    )
    assert r_ins.status_code == 200, r_ins.text
    qa_data2 = client.get("/api/qa", headers=headers).json()
    statuses2 = qa_data2.get("statuses") or {}
    assert "qa-p2-near" not in statuses2 or statuses2["qa-p2-near"].get("status") == "pending"


def test_parallel_handoff_boundary_and_atomic_batch_reject(tmp_path):
    client, headers, _, _, media_file, out_dir = _build_env(tmp_path)
    lease_p1 = _claim(client, headers, "P1")
    h_p1 = {**headers, "X-KikuSub-Lease": lease_p1}

    # 单条越界 -> 422
    r_oob = client.post(
        "/api/handoff",
        headers=h_p1,
        json={"start": 99.0, "end": 100.5, "chapter": "P1"},
    )
    assert r_oob.status_code == 422

    # 批量含 1 条越界 -> 整批零写入（all-or-nothing）
    r_batch = client.post(
        "/api/handoff/batch",
        headers=h_p1,
        json={
            "chapter": "P1",
            "items": [
                {"start": 20.0, "end": 22.0, "reason": "ok"},
                {"start": 105.0, "end": 107.0, "reason": "oob"},
            ],
        },
    )
    assert r_batch.status_code == 422
    assert handoff_store.load_handoffs(out_dir, str(media_file)) == []


def test_parallel_handoff_concurrent_writes_no_lost_updates(tmp_path):
    client, headers, session, _, media_file, out_dir = _build_env(tmp_path)
    lease_p1 = _claim(client, headers, "P1")
    lease_p2 = _claim(client, headers, "P2")
    errors: list[Exception] = []

    def worker(lease: str, ch: str, base_s: float):
        for i in range(10):
            try:
                r = client.post(
                    "/api/handoff",
                    headers={**headers, "X-KikuSub-Lease": lease},
                    json={
                        "start": base_s + i * 2.0,
                        "end": base_s + i * 2.0 + 1.0,
                        "reason": f"{ch}-{i}",
                        "chapter": ch,
                        "lease": lease,
                    },
                )
                assert r.status_code == 201, r.text
            except Exception as exc:  # noqa: BLE001
                errors.append(exc)

    t1 = threading.Thread(target=worker, args=(lease_p1, "P1", 10.0))
    t2 = threading.Thread(target=worker, args=(lease_p2, "P2", 110.0))
    t1.start()
    t2.start()
    t1.join()
    t2.join()
    assert not errors, errors
    items = client.get("/api/handoff", headers=headers).json()["items"]
    assert len(items) == 20


def test_cli_cmd_handoff_parallel_chapter_requires_and_forwards_lease(tmp_path):
    class FakeClient:
        def __init__(self, lease: str = ""):
            self.lease = lease
            self.calls: list[tuple[str, dict]] = []

        def is_sensitive(self) -> bool:
            return False

        def post(self, path: str, body: dict) -> dict:
            self.calls.append((path, body))
            return {"item": {"id": "ho-1"}, "added": len(body.get("items") or []), "pending": 1, "qa_synced": 0}

        def get(self, _path: str) -> dict:
            return {}

    # 单条带 --chapter 但无 --lease -> CliError
    args_single = Namespace(
        handoff_action="add",
        chapter="P1",
        file="",
        start=10.0,
        end=12.0,
        reason="r",
        tried=["multimodal-ear(export-windows)"],
        raw_dbfs=None,
        vocals_dbfs=None,
        skip_ear=False,
        json=True,
    )
    with pytest.raises(CliError):
        cmd_ai.cmd_handoff(FakeClient(lease=""), args_single)

    # 单条带 --lease -> 透传 chapter 与 lease
    fc = FakeClient(lease="L-p1")
    cmd_ai.cmd_handoff(fc, args_single)
    assert fc.calls[0][0] == "/api/handoff"
    assert fc.calls[0][1]["chapter"] == "P1"
    assert fc.calls[0][1]["lease"] == "L-p1"

    # 批量 --file 带 --lease -> 透传 chapter 与 lease
    batch_json = tmp_path / "ho.json"
    batch_json.write_text(
        json.dumps([{"start": 10.0, "end": 12.0, "reason": "b", "tried": ["multimodal-ear(x)"]}]),
        encoding="utf-8",
    )
    args_batch = Namespace(
        handoff_action="add",
        chapter="P1",
        file=str(batch_json),
        start=None,
        end=None,
        reason="",
        tried=[],
        raw_dbfs=None,
        vocals_dbfs=None,
        skip_ear=False,
        json=True,
    )
    fc2 = FakeClient(lease="L-p1")
    cmd_ai.cmd_handoff(fc2, args_batch)
    assert fc2.calls[0][0] == "/api/handoff/batch"
    assert fc2.calls[0][1]["chapter"] == "P1"
    assert fc2.calls[0][1]["lease"] == "L-p1"


def test_window_pending_gaps_clamps_to_chapter_bounds_without_cutting_pages(tmp_path):
    from tools.kikusub import cmd_cues

    class _FakeQaClient:
        def get(self, path: str) -> dict:
            assert path.startswith("/api/qa?")
            return {
                "detached": False,
                "statuses": {},
                "items": [
                    {
                        "id": "gap-cross-left",
                        "kind": "coverage",
                        "start": 90.0,
                        "end": 112.0,
                        "dur": 22.0,
                        "text": "",
                        "sub_spans": [
                            {"start": 92.0, "end": 98.0},
                            {"start": 99.0, "end": 106.0},
                        ],
                    },
                    {
                        "id": "gap-mid-page",
                        "kind": "coverage",
                        "start": 135.0,
                        "end": 155.0,
                        "dur": 20.0,
                        "text": "",
                    },
                ],
            }

    # 1. 跨章缺口按章节边界 [100.0, 200.0] 夹取并标记 clamped / raw_* / qa_markable=False
    gaps = cmd_cues._window_pending_gaps(
        _FakeQaClient(),
        win_start=100.0,
        win_end=140.0,
        sensitive=False,
        clamp_start=100.0,
        clamp_end=200.0,
    )
    by_id = {g["id"]: g for g in gaps}
    g_cross = by_id["gap-cross-left"]
    assert g_cross["start"] == 100.0
    assert g_cross["end"] == 112.0
    assert g_cross["clamped"] is True
    assert g_cross["raw_start"] == 90.0
    assert g_cross["raw_end"] == 112.0
    assert g_cross["qa_markable"] is False
    assert len(g_cross["sub_spans"]) == 1
    assert g_cross["sub_spans"][0]["start"] == 100.0
    assert g_cross["sub_spans"][0]["end"] == 106.0

    # 2. 分页内跨页边界（win_end=140 < clamp_end=200）的章内缺口不被 win_end 误切
    g_mid = by_id["gap-mid-page"]
    assert g_mid["start"] == 135.0
    assert g_mid["end"] == 155.0
    assert "clamped" not in g_mid
    assert "qa_markable" not in g_mid

    # 3. 夹取后的跨章缺口起止可直接被 POST /api/handoff 接收为 201
    client, headers, _, _, _, _ = _build_env(tmp_path)
    lease_p2 = _claim(client, headers, "P2")
    r_ho = client.post(
        "/api/handoff",
        headers={**headers, "X-KikuSub-Lease": lease_p2},
        json={
            "start": g_cross["start"],
            "end": g_cross["end"],
            "chapter": "P2",
            "lease": lease_p2,
            "reason": "clamped gap",
        },
    )
    assert r_ho.status_code == 201, r_ho.text


def test_parallel_qa_batch_gating_and_owner_start_only(tmp_path):
    client, headers, session, _, media_file, _ = _build_env(tmp_path)
    lease_p1 = _claim(client, headers, "P1")
    lease_p2 = _claim(client, headers, "P2")
    h_p1 = {**headers, "X-KikuSub-Lease": lease_p1}
    h_p2 = {**headers, "X-KikuSub-Lease": lease_p2}

    # P1 租约下 adopt -> 409 PARALLEL_MODE_LOCKED
    r_adopt = client.post(
        "/api/qa/batch",
        headers=h_p1,
        json={"action": "adopt", "chapter": "P1", "lease": lease_p1},
    )
    assert r_adopt.status_code == 409
    assert r_adopt.json()["code"] == "PARALLEL_MODE_LOCKED"

    # P1 租约下 mark/skip 省略 ids -> 422
    r_no_ids = client.post(
        "/api/qa/batch",
        headers=h_p1,
        json={"action": "mark", "status": "skipped", "resolution": "not-speech", "chapter": "P1"},
    )
    assert r_no_ids.status_code == 422

    # P1 租约下传入 P2 的 ID -> 422
    r_foreign = client.post(
        "/api/qa/batch",
        headers=h_p1,
        json={"action": "mark", "ids": ["qa-p2-b"], "status": "skipped", "chapter": "P1"},
    )
    assert r_foreign.status_code == 422

    # P1 租约下传 all_scopes=True 或越界 start/end -> 422
    r_all = client.post(
        "/api/qa/batch",
        headers=h_p1,
        json={"action": "sync", "all_scopes": True, "chapter": "P1"},
    )
    assert r_all.status_code == 422
    r_oob = client.post(
        "/api/qa/batch",
        headers=h_p1,
        json={"action": "sync", "start": 0.0, "end": 120.0, "chapter": "P1"},
    )
    assert r_oob.status_code == 422

    # P1 正常 mark 本章条目，撤销 label 自动带 [P1]
    r_mark = client.post(
        "/api/qa/batch",
        headers=h_p1,
        json={
            "action": "mark",
            "ids": ["qa-p1-a"],
            "status": "skipped",
            "resolution": "not-speech",
            "chapter": "P1",
            "lease": lease_p1,
        },
    )
    assert r_mark.status_code == 200, r_mark.text
    body = r_mark.json()
    assert body["updated"] == 1
    assert body["undo_label"].startswith("[P1] ")
    # P1 归属 2 条（qa-p1-a, qa-p1-edge），标完剩 1 条 pending
    assert body["counts"]["pending"] == 1
    assert "counts_all" in body

    # P2 调 qa sync，且返回章内 counts 不应把 P1 跨界条目 qa-p1-edge(99.5-101.0) 算入 P2
    r_p2_sync = client.post(
        "/api/qa/batch",
        headers=h_p2,
        json={"action": "sync", "chapter": "P2", "lease": lease_p2},
    )
    assert r_p2_sync.status_code == 200, r_p2_sync.text
    # P2 归属 2 条（qa-p2-near, qa-p2-b），不含 qa-p1-edge
    assert r_p2_sync.json()["counts"]["total"] == 2

    # qa-p1-edge 仍然 pending（未被 P2 误改）
    qa_data = json.loads(load_audit_payload(media_file) or "{}")
    statuses = qa_data.get("statuses") or {}
    assert "qa-p1-edge" not in statuses or statuses["qa-p1-edge"].get("status") == "pending"


def test_parallel_mixed_qa_handoff_patch_and_get_qa_polling(tmp_path):
    client, headers, session, _, media_file, out_dir = _build_env(tmp_path)
    lease_p1 = _claim(client, headers, "P1")
    lease_p2 = _claim(client, headers, "P2")
    errors: list[Exception] = []

    def do_p1_qa():
        try:
            r = client.post(
                "/api/qa/batch",
                headers={**headers, "X-KikuSub-Lease": lease_p1},
                json={"action": "mark", "ids": ["qa-p1-a"], "status": "skipped", "resolution": "not-speech", "chapter": "P1"},
            )
            assert r.status_code == 200, r.text
        except Exception as exc:  # noqa: BLE001
            errors.append(exc)

    def do_p2_qa():
        try:
            r = client.post(
                "/api/qa/batch",
                headers={**headers, "X-KikuSub-Lease": lease_p2},
                json={"action": "mark", "ids": ["qa-p2-b"], "status": "skipped", "resolution": "not-speech", "chapter": "P2"},
            )
            assert r.status_code == 200, r.text
        except Exception as exc:  # noqa: BLE001
            errors.append(exc)

    def do_handoff():
        try:
            r = client.post(
                "/api/handoff",
                headers={**headers, "X-KikuSub-Lease": lease_p1},
                json={"start": 30.0, "end": 32.0, "reason": "r", "chapter": "P1"},
            )
            assert r.status_code == 201, r.text
        except Exception as exc:  # noqa: BLE001
            errors.append(exc)

    def do_poll():
        for _ in range(5):
            try:
                r = client.get("/api/qa", headers=headers)
                assert r.status_code == 200, r.text
            except Exception as exc:  # noqa: BLE001
                errors.append(exc)

    threads = [
        threading.Thread(target=do_p1_qa),
        threading.Thread(target=do_p2_qa),
        threading.Thread(target=do_handoff),
        threading.Thread(target=do_poll),
    ]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    assert not errors, errors

    qa_data = client.get("/api/qa", headers=headers).json()
    statuses = qa_data.get("statuses") or {}
    assert statuses["qa-p1-a"]["status"] == "skipped"
    assert statuses["qa-p2-b"]["status"] == "skipped"
    assert len(client.get("/api/handoff", headers=headers).json()["items"]) == 1


def test_cli_cmd_qa_parallel_adopt_blocked_and_mark_forwards_lease():
    from tools.kikusub import cmd_diag

    class FakeClient:
        def __init__(self, lease: str = ""):
            self.lease = lease
            self.calls: list[tuple[str, dict]] = []

        def is_sensitive(self) -> bool:
            return False

        def post(self, path: str, body: dict) -> dict:
            self.calls.append((path, body))
            return {"message": "ok", "cue_count": 3, "counts": {"pending": 0}}

    args_adopt = Namespace(
        qa_action="adopt",
        chapter="P1",
        start=None,
        end=None,
        all_scopes=False,
        ids="",
        status="done",
        resolution="",
        include_weak=False,
        skip_noisy=False,
        label="",
        json=True,
    )
    with pytest.raises(CliError):
        cmd_diag.cmd_qa(FakeClient(lease="L-p1"), args_adopt)

    args_mark = Namespace(
        qa_action="mark",
        chapter="P1",
        start=None,
        end=None,
        all_scopes=False,
        ids="qa-1,qa-2",
        status="skipped",
        resolution="not-speech",
        include_weak=False,
        skip_noisy=False,
        label="",
        json=True,
    )
    fc = FakeClient(lease="L-p1")
    cmd_diag.cmd_qa(fc, args_mark)
    assert fc.calls[0][0] == "/api/qa/batch"
    assert fc.calls[0][1]["lease"] == "L-p1"
    assert fc.calls[0][1]["chapter"] == "P1"


def test_cross_chapter_qa_strict_start_ownership_across_endpoints(tmp_path):
    """跨章 QA 严格按起点归前章：chapters status / GET /api/qa / qa final / 无租约 batch 零串章。"""
    client, headers, session, app, _, _ = _build_env(tmp_path)
    app.state.media.get(session.media_id).duration = 200.0

    # chapters 卡片统计（经 filter_actionable_qa_items 去重）：
    # qa-p1-edge [99.5, 101.0) 仅计入 P1（qa-p1-a, qa-p1-edge），不计入 P2；
    # qa-p2-near 与 qa-p1-edge 几乎重叠会被 filter_actionable_qa_items 合并去重，P2 仅余 qa-p2-b。
    r_ch = client.get("/api/chapters", headers=headers)
    assert r_ch.status_code == 200, r_ch.text
    by_title = {c["title"]: c for c in r_ch.json()["chapters"]}
    assert by_title["P1"]["coverage"]["qa_pending"] == 2
    assert by_title["P2"]["coverage"]["qa_pending"] == 1

    # GET /api/qa?chapter=P2 不含 qa-p1-edge，scope.cue_count 与章节卡片一致
    r_qa_p2 = client.get("/api/qa?chapter=P2", headers=headers)
    assert r_qa_p2.status_code == 200, r_qa_p2.text
    p2_qa_ids = [it["id"] for it in r_qa_p2.json()["items"]]
    assert "qa-p1-edge" not in p2_qa_ids
    assert set(p2_qa_ids) == {"qa-p2-near", "qa-p2-b"}
    assert r_qa_p2.json()["scope"]["cue_count"] == by_title["P2"]["coverage"]["cue_count"] == 1

    # GET /api/qa/final?chapter=P2 先按起点切片 P2，故仅计入 P2 自有的 2 项，绝不计入 qa-p1-edge
    r_final_p2 = client.get("/api/qa/final?chapter=P2", headers=headers)
    assert r_final_p2.status_code == 200, r_final_p2.text
    assert r_final_p2.json()["checks"]["pending_qa"]["total"] == 2

    # 无租约 POST /api/qa/batch(action="sync", chapter="P2") 的 counts 不含 qa-p1-edge
    r_sync_p2 = client.post(
        "/api/qa/batch",
        headers=headers,
        json={"action": "sync", "chapter": "P2"},
    )
    assert r_sync_p2.status_code == 200, r_sync_p2.text
    assert r_sync_p2.json()["counts"]["pending"] == 2


def test_claim_and_release_record_labeled_edit_timeline_activity(tmp_path):
    client, headers, session, _, _, _ = _build_env(tmp_path)

    # 无 actor 头调用不产生活动条目
    r_claim_no_actor = client.post("/api/chapters/claim", headers=headers, json={"chapter": "P1"})
    assert r_claim_no_actor.status_code == 200, r_claim_no_actor.text
    lease_no_actor = r_claim_no_actor.json()["lease_id"]
    r_rel_no_actor = client.post("/api/chapters/release", headers=headers, json={"lease_id": lease_no_actor})
    assert r_rel_no_actor.status_code == 200, r_rel_no_actor.text
    assert len(session.agent_timeline) == 0

    # 带 X-Kikusub-Actor: cli 调用时写入带章名标签的 edit 活动（非 checkpoint，确保抽屉可见）
    cli_headers = {**headers, "X-Kikusub-Actor": "cli"}
    r_claim = client.post("/api/chapters/claim", headers=cli_headers, json={"chapter": "P1"})
    assert r_claim.status_code == 200, r_claim.text
    lease_p1 = r_claim.json()["lease_id"]
    claim_entry = session.agent_timeline[-1]
    assert "[P1] 认领章节租约" in claim_entry["label"]
    assert claim_entry["category"] == "edit"
    assert claim_entry["stage"] == ""

    r_rel = client.post("/api/chapters/release", headers=cli_headers, json={"lease_id": lease_p1})
    assert r_rel.status_code == 200, r_rel.text
    rel_entry = session.agent_timeline[-1]
    assert "[P1] 释放章节租约" in rel_entry["label"]
    assert rel_entry["category"] == "edit"
    assert rel_entry["stage"] == ""
    assert all(e.get("label") != "chapters.release" for e in session.agent_timeline)


