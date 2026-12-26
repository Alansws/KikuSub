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
from core.chapters import ChapterMark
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
    write_audit_payload(media_file, raw_qa, project_dir=None)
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

    qa_data = json.loads(load_audit_payload(media_file) or "{}")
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
    qa_data2 = json.loads(load_audit_payload(media_file) or "{}")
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
    client, headers, _, _, media_file, out_dir = _build_env(tmp_path)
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
    items = handoff_store.load_handoffs(out_dir, str(media_file))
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
