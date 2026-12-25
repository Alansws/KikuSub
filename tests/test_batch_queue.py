"""Phase 8 多文件串行批量队列测试。"""

from __future__ import annotations

import json
import threading
import time
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from server.app import create_app
from server.batch_queue import BatchItemBusy, BatchItemNotFound, BatchQueueManager
from server.config import ServerConfig


def _wait_until(pred, timeout: float = 5.0) -> bool:
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        if pred():
            return True
        time.sleep(0.02)
    return False


def test_serial_execution_and_error_isolation(tmp_path: Path) -> None:
    active_count = 0
    max_concurrent = 0
    lock = threading.Lock()
    events: list[dict] = []

    def runner(item, step: str) -> dict:
        nonlocal active_count, max_concurrent
        with lock:
            active_count += 1
            max_concurrent = max(max_concurrent, active_count)
        try:
            time.sleep(0.03)
            if "bad" in item.media_path and step == "transcribe":
                raise RuntimeError("模拟单文件转写失败")
            return {"session_id": f"sess_{item.id}", "output_path": f"/tmp/{item.id}.srt"}
        finally:
            with lock:
                active_count -= 1

    mgr = BatchQueueManager(
        state_path=tmp_path / "batch_queue.json",
        on_workspace_event=events.append,
        step_runner=runner,
    )
    try:
        added = mgr.enqueue(
            ["/tmp/good1.mp4", "/tmp/bad.mp4", "/tmp/good2.mp4"],
            steps=["transcribe", "export"],
        )
        assert len(added) == 3

        ok = _wait_until(
            lambda: all(it["status"] in {"done", "failed"} for it in mgr.snapshot()["items"])
        )
        assert ok, "队列未在超时时间内完成"

        snap = mgr.snapshot()
        assert max_concurrent == 1
        assert snap["counts"]["done"] == 2
        assert snap["counts"]["failed"] == 1
        assert snap["items"][0]["status"] == "done"
        assert snap["items"][0]["output_path"].endswith(".srt")
        assert snap["items"][1]["status"] == "failed"
        assert "模拟单文件转写失败" in snap["items"][1]["error"]
        assert snap["items"][2]["status"] == "done"
        assert any(ev.get("type") == "batch_changed" for ev in events)
    finally:
        mgr.stop()


def test_pause_resume_and_retry(tmp_path: Path) -> None:
    should_fail = True

    def runner(item, step: str) -> dict:
        if should_fail:
            raise RuntimeError("暂不可用")
        return {"session_id": f"sess_{item.id}"}

    mgr = BatchQueueManager(
        state_path=tmp_path / "batch_queue.json",
        step_runner=runner,
    )
    try:
        mgr.pause()
        added = mgr.enqueue(["/tmp/a.mp4"], steps=["transcribe"])
        item_id = added[0]["id"]
        time.sleep(0.1)
        assert mgr.snapshot()["items"][0]["status"] == "queued"

        mgr.resume()
        assert _wait_until(lambda: mgr.snapshot()["items"][0]["status"] == "failed")

        should_fail = False
        mgr.retry(item_id)
        assert _wait_until(lambda: mgr.snapshot()["items"][0]["status"] == "done")
        assert mgr.snapshot()["items"][0]["error"] == ""
    finally:
        mgr.stop()


def test_running_item_cannot_be_removed_or_retried(tmp_path: Path) -> None:
    entered = threading.Event()
    release = threading.Event()

    def runner(item, step: str) -> dict:
        entered.set()
        release.wait(timeout=3.0)
        return {}

    mgr = BatchQueueManager(
        state_path=tmp_path / "batch_queue.json",
        step_runner=runner,
    )
    try:
        added = mgr.enqueue(["/tmp/lock.mp4"], steps=["transcribe"])
        item_id = added[0]["id"]
        assert entered.wait(timeout=2.0)

        with pytest.raises(BatchItemBusy):
            mgr.remove(item_id)
        with pytest.raises(BatchItemBusy):
            mgr.retry(item_id)
        with pytest.raises(BatchItemNotFound):
            mgr.remove("nonexistent")

        release.set()
        assert _wait_until(lambda: mgr.snapshot()["items"][0]["status"] == "done")
        assert mgr.remove(item_id) is True
        assert mgr.snapshot()["counts"]["total"] == 0
    finally:
        release.set()
        mgr.stop()


def test_startup_recovery_resets_running_to_queued(tmp_path: Path) -> None:
    state_path = tmp_path / "batch_queue.json"
    state_path.write_text(
        json.dumps(
            {
                "version": 1,
                "paused": True,
                "items": [
                    {
                        "id": "abc123",
                        "media_path": "/tmp/recover.mp4",
                        "title": "recover.mp4",
                        "steps": ["transcribe", "export"],
                        "status": "running",
                        "current_step": "transcribe",
                        "percent": 50,
                    }
                ],
            }
        ),
        encoding="utf-8",
    )

    mgr = BatchQueueManager(state_path=state_path, auto_start=False)
    snap = mgr.snapshot()
    assert snap["paused"] is True
    assert snap["items"][0]["status"] == "queued"
    assert snap["items"][0]["current_step"] == ""
    assert snap["items"][0]["percent"] == 0


def test_batch_routes_rest_api(tmp_path: Path) -> None:
    cfg = ServerConfig(
        token="test-token",
        output_dir=tmp_path / "out",
        settings_path=tmp_path / "settings.json",
    )
    app = create_app(cfg)
    app.state.batch_queue.stop()
    app.state.batch_queue = BatchQueueManager(
        state_path=tmp_path / "out" / "batch_queue.json",
        on_workspace_event=app.state.ws_hub.publish,
        step_runner=lambda item, step: {"session_id": "s1"},
    )
    headers = {"Authorization": "Bearer test-token"}

    with TestClient(app) as client:
        r0 = client.get("/api/batch", headers=headers)
        assert r0.status_code == 200
        assert r0.json()["counts"]["total"] == 0

        r_pause = client.post("/api/batch/pause", headers=headers)
        assert r_pause.status_code == 200
        assert r_pause.json()["paused"] is True

        r_enq = client.post(
            "/api/batch/enqueue",
            headers=headers,
            json={
                "media_paths": ["/tmp/ep01.mp4", "/tmp/ep02.mp4"],
                "steps": ["transcribe", "translate", "export"],
                "target_lang": "zh-CN",
                "export_format": "srt",
            },
        )
        assert r_enq.status_code == 200
        added = r_enq.json()["added"]
        assert len(added) == 2

        r_resume = client.post("/api/batch/resume", headers=headers)
        assert r_resume.status_code == 200
        assert r_resume.json()["paused"] is False

        assert _wait_until(
            lambda: client.get("/api/batch", headers=headers).json()["counts"]["done"] == 2
        )

        r_del = client.delete(f"/api/batch/{added[0]['id']}", headers=headers)
        assert r_del.status_code == 200
        assert r_del.json()["snapshot"]["counts"]["total"] == 1


def test_default_step_runner_polish_translate_and_export(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.delenv("KIKUSUB_AI_KEY", raising=False)
    monkeypatch.delenv("OPENAI_API_KEY", raising=False)
    from types import SimpleNamespace
    from core import ai_proposal as proposals
    from core.subtitles import SubtitleCue
    from server.batch_queue import BatchItem, VALID_STEPS
    from server.sessions import Session

    assert "reshape" not in VALID_STEPS

    media_file = tmp_path / "ep01.mp4"
    media_file.write_bytes(b"fake")
    settings_file = tmp_path / "settings.json"
    settings_file.write_text(
        json.dumps(
            {
                "ai_base_url": "http://127.0.0.1:1234/v1",
                "ai_model": "local-model",
                "export_dir": str(tmp_path / "exports"),
            }
        ),
        encoding="utf-8",
    )

    session = Session(id="s_test", media_id="m_test")
    session.replace_review([SubtitleCue(start=0.0, end=1.5, text="こんにちは", id="c1")], label="init")

    class FakeMedia:
        def register(self, path: Path):
            return SimpleNamespace(id="m_test", path=path, name=path.name, size=4, duration=12.5)

    class FakeSessions:
        def peek(self, sid: str):
            return session if sid == session.id else None

        def get(self, sid: str | None):
            return session if sid in (None, session.id) else None

    class FakeJobs:
        def get(self, jid: str):
            return SimpleNamespace(id=jid, status="done", error="")

        def start_ai_polish(self, *, session, config, out_path: Path, **kwargs):
            prop = proposals.build_proposal(
                kind="polish",
                src_lang="ja",
                texts=[c.text for c in session.review_cues],
                items=[{"i": 1, "before": "こんにちは", "after": "こんにちは！"}],
            )
            out_path.write_text(proposals.dump_proposal(prop), encoding="utf-8")
            return SimpleNamespace(id="j_polish", snapshot=lambda: {"status": "done", "error": ""})

        def start_ai_translate(self, *, session, config, dst_lang: str, out_path: Path, **kwargs):
            prop = proposals.build_proposal(
                kind="translate",
                src_lang="ja",
                dst_lang=dst_lang,
                texts=[c.text for c in session.review_cues],
                items=[{"i": 1, "before": "こんにちは！", "after": "你好！"}],
            )
            out_path.write_text(proposals.dump_proposal(prop), encoding="utf-8")
            return SimpleNamespace(id="j_trans", snapshot=lambda: {"status": "done", "error": ""})

    mgr = BatchQueueManager(
        state_path=tmp_path / "batch_queue.json",
        output_dir=tmp_path / "out",
        settings_path=settings_file,
        media=FakeMedia(),
        sessions=FakeSessions(),
        jobs=FakeJobs(),
    )
    try:
        item = BatchItem(
            id="b1",
            media_path=str(media_file),
            title="ep01",
            steps=["polish", "translate", "export"],
            session_id=session.id,
            target_lang="zh-CN",
            export_format="srt",
        )
        res_p = mgr._default_step_runner(item, "polish")
        assert res_p == {"session_id": "s_test"}
        assert session.review_cues[0].text == "こんにちは！"

        res_t = mgr._default_step_runner(item, "translate")
        assert res_t == {"session_id": "s_test"}
        assert session.translations["zh-CN"].texts == ["你好！"]

        res_e = mgr._default_step_runner(item, "export")
        assert res_e is not None and Path(res_e["output_path"]).exists()
        assert "こんにちは！" in Path(res_e["output_path"]).read_text(encoding="utf-8")

        # 远程 URL 缺少 API Key 时给出清晰中文提示
        settings_file.write_text(
            json.dumps({"ai_base_url": "https://api.openai.com/v1", "ai_model": "gpt-4o"}),
            encoding="utf-8",
        )
        with pytest.raises(RuntimeError, match="未配置有效的 AI API Key"):
            mgr._default_step_runner(item, "polish")
    finally:
        mgr.stop()


def test_default_step_runner_real_stores_full_pipeline(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.delenv("KIKUSUB_AI_KEY", raising=False)
    monkeypatch.delenv("OPENAI_API_KEY", raising=False)
    from types import SimpleNamespace
    from core import ai_proposal as proposals
    from core.subtitles import SubtitleCue
    from server.batch_queue import BatchItem
    from server.media import MediaStore
    from server.sessions import SessionStore

    source_dir = tmp_path / "media_src"
    source_dir.mkdir(parents=True, exist_ok=True)
    media_file = source_dir / "ep02.mp4"
    media_file.write_bytes(b"fake-mp4-bytes")

    out_dir = tmp_path / "out"
    export_dir = tmp_path / "exports"
    settings_file = tmp_path / "settings.json"
    settings_file.write_text(
        json.dumps(
            {
                "ai_base_url": "http://127.0.0.1:1234/v1",
                "ai_model": "local-model",
                "export_dir": str(export_dir),
            }
        ),
        encoding="utf-8",
    )

    media_store = MediaStore()
    session_store = SessionStore()

    class StubJobs:
        def start_transcribe(self, req, *, session, apply="replace", **kwargs):
            session.replace_review(
                [SubtitleCue(start=0.0, end=2.0, text="おはようございます", id="c1")],
                label="stub transcribe",
            )
            return SimpleNamespace(id="j_tr", snapshot=lambda: {"status": "done", "error": ""})

        def start_ai_polish(self, *, session, config, out_path: Path, **kwargs):
            prop = proposals.build_proposal(
                kind="polish",
                src_lang="ja",
                texts=[c.text for c in session.review_cues],
                items=[{"i": 1, "before": "おはようございます", "after": "おはようございます！"}],
            )
            out_path.write_text(proposals.dump_proposal(prop), encoding="utf-8")
            return SimpleNamespace(id="j_po", snapshot=lambda: {"status": "done", "error": ""})

        def start_ai_translate(self, *, session, config, dst_lang: str, out_path: Path, **kwargs):
            prop = proposals.build_proposal(
                kind="translate",
                src_lang="ja",
                dst_lang=dst_lang,
                texts=[c.text for c in session.review_cues],
                items=[{"i": 1, "before": "おはようございます！", "after": "早上好！"}],
            )
            out_path.write_text(proposals.dump_proposal(prop), encoding="utf-8")
            return SimpleNamespace(id="j_tl", snapshot=lambda: {"status": "done", "error": ""})

    mgr = BatchQueueManager(
        state_path=out_dir / "batch_queue.json",
        output_dir=out_dir,
        settings_path=settings_file,
        media=media_store,
        sessions=session_store,
        jobs=StubJobs(),
        auto_start=False,
    )
    try:
        item = BatchItem(
            id="real1",
            media_path=str(media_file),
            title="ep02.mp4",
            steps=["transcribe", "polish", "translate", "export"],
            target_lang="zh-CN",
            export_format="srt",
            export_track="auto",
            output_mode="export_dir",
        )
        res_tr = mgr._default_step_runner(item, "transcribe")
        assert res_tr and res_tr["session_id"]
        item.session_id = res_tr["session_id"]

        mgr._default_step_runner(item, "polish")
        mgr._default_step_runner(item, "translate")
        res_ex = mgr._default_step_runner(item, "export")
        assert res_ex is not None
        srt_path = Path(res_ex["output_path"])
        assert srt_path.exists()
        assert srt_path.name == "ep02.bilingual.srt"
        srt_content = srt_path.read_text(encoding="utf-8")
        assert "おはようございます！" in srt_content
        assert "早上好！" in srt_content

        # 工作区快照已落盘
        ws_files = list(out_dir.rglob("*.workspace.json"))
        assert ws_files, "应生成 *.workspace.json 工作区快照"

        # 验证 ASS 双语导出 + source_dir 输出模式
        item.export_format = "ass"
        item.output_mode = "source_dir"
        res_ass = mgr._default_step_runner(item, "export")
        assert res_ass is not None
        ass_path = Path(res_ass["output_path"])
        assert ass_path.parent == source_dir
        assert ass_path.name == "ep02.bilingual.ass"
        ass_content = ass_path.read_text(encoding="utf-8")
        assert "おはようございます！" in ass_content
        assert "早上好！" in ass_content
    finally:
        session_store.flush_all(stop=True)
        mgr.stop()


def test_batch_routes_extended_operations(tmp_path: Path) -> None:
    media1 = tmp_path / "a.mp4"
    media2 = tmp_path / "b.mp4"
    media1.write_bytes(b"1234")
    media2.write_bytes(b"56789")
    missing = tmp_path / "missing.mp4"

    entered = threading.Event()
    release = threading.Event()
    fail_ids: set[str] = set()

    def runner(item, step: str) -> dict:
        if item.id in fail_ids:
            raise RuntimeError("模拟失败")
        if "lock" in item.media_path:
            entered.set()
            release.wait(timeout=3.0)
        return {"session_id": f"s_{item.id}"}

    cfg = ServerConfig(
        token="test-token",
        output_dir=tmp_path / "out",
        settings_path=tmp_path / "settings.json",
    )
    app = create_app(cfg)
    app.state.batch_queue.stop()
    app.state.batch_queue = BatchQueueManager(
        state_path=tmp_path / "out" / "batch_queue.json",
        media=app.state.media,
        on_workspace_event=app.state.ws_hub.publish,
        step_runner=runner,
    )
    headers = {"Authorization": "Bearer test-token"}

    with TestClient(app) as client:
        # 1. probe
        r_probe = client.post(
            "/api/batch/probe",
            headers=headers,
            json={"media_paths": [str(media1), str(missing)]},
        )
        assert r_probe.status_code == 200
        probed = r_probe.json()["items"]
        assert len(probed) == 2
        assert probed[0]["exists"] is True
        assert probed[0]["size"] == 4
        assert probed[1]["exists"] is False
        assert probed[1]["error"] != ""

        # 2. enqueue with start_paused=True
        r_enq = client.post(
            "/api/batch/enqueue",
            headers=headers,
            json={
                "media_paths": [str(media1), str(media2)],
                "steps": ["transcribe", "export"],
                "export_format": "ass",
                "export_track": "both",
                "output_mode": "source_dir",
                "start_paused": True,
            },
        )
        assert r_enq.status_code == 200
        enq_data = r_enq.json()
        assert enq_data["snapshot"]["paused"] is True
        id1, id2 = enq_data["added"][0]["id"], enq_data["added"][1]["id"]
        assert enq_data["added"][0]["export_format"] == "ass"
        assert enq_data["added"][0]["export_track"] == "both"
        assert enq_data["added"][0]["output_mode"] == "source_dir"

        # 3. reorder while paused
        r_reord = client.post(
            "/api/batch/reorder",
            headers=headers,
            json={"ordered_ids": [id2, id1]},
        )
        assert r_reord.status_code == 200
        assert [it["id"] for it in r_reord.json()["items"]] == [id2, id1]

        # 4. update_item (PATCH)
        r_patch = client.patch(
            f"/api/batch/{id1}",
            headers=headers,
            json={"export_format": "vtt", "output_mode": "export_dir"},
        )
        assert r_patch.status_code == 200
        assert r_patch.json()["export_format"] == "vtt"
        assert r_patch.json()["output_mode"] == "export_dir"

        # 5. mark id2 to fail, resume, then retry-failed & clear-finished
        fail_ids.add(id2)
        client.post("/api/batch/resume", headers=headers)
        assert _wait_until(
            lambda: client.get("/api/batch", headers=headers).json()["counts"]["done"] == 1
            and client.get("/api/batch", headers=headers).json()["counts"]["failed"] == 1
        )

        # clear-finished removes id1 (done), keeps id2 (failed)
        r_clear = client.post("/api/batch/clear-finished", headers=headers)
        assert r_clear.status_code == 200
        assert [it["id"] for it in r_clear.json()["items"]] == [id2]

        # retry-failed resets id2 and runs it to done
        fail_ids.clear()
        r_retry_all = client.post("/api/batch/retry-failed", headers=headers)
        assert r_retry_all.status_code == 200
        assert _wait_until(
            lambda: client.get("/api/batch", headers=headers).json()["counts"]["done"] == 1
        )

        # 6. PATCH running item returns 409
        lock_file = tmp_path / "lock.mp4"
        lock_file.write_bytes(b"lock")
        r_lock = client.post(
            "/api/batch/enqueue",
            headers=headers,
            json={"media_paths": [str(lock_file)], "steps": ["transcribe"]},
        )
        lock_id = r_lock.json()["added"][0]["id"]
        assert entered.wait(timeout=2.0)
        r_busy = client.patch(
            f"/api/batch/{lock_id}",
            headers=headers,
            json={"export_format": "srt"},
        )
        assert r_busy.status_code == 409
        release.set()
        assert _wait_until(
            lambda: client.get("/api/batch", headers=headers).json()["counts"]["running"] == 0
        )


def test_pause_cancels_active_job_and_requeues_item(tmp_path: Path) -> None:
    started = threading.Event()
    cancelled_ids: list[str] = []

    class FakeJob:
        def __init__(self, jid: str) -> None:
            self.id = jid
            self.status = "running"

        def snapshot(self) -> dict:
            return {"id": self.id, "status": self.status, "percent": 30}

    class FakeJobs:
        def __init__(self) -> None:
            self.job: FakeJob | None = None
            self.calls = 0

        def start_step(self) -> FakeJob:
            self.calls += 1
            self.job = FakeJob(f"job-{self.calls}")
            started.set()
            return self.job

        def cancel(self, job_id: str) -> None:
            cancelled_ids.append(job_id)
            if self.job and self.job.id == job_id:
                self.job.status = "cancelled"

    fake_jobs = FakeJobs()
    mgr_holder: dict[str, BatchQueueManager] = {}

    def runner(item, step: str) -> dict:
        if fake_jobs.calls == 0:
            mgr_holder["mgr"]._wait_job(fake_jobs.start_step)
        return {"session_id": f"sess_{item.id}"}

    mgr = BatchQueueManager(
        state_path=tmp_path / "batch_queue.json",
        jobs=fake_jobs,
        step_runner=runner,
    )
    mgr_holder["mgr"] = mgr
    try:
        mgr.enqueue(["/tmp/pause_cancel.mp4"], steps=["transcribe"])
        assert started.wait(timeout=2.0)
        assert _wait_until(lambda: mgr._active_job_id == "job-1")

        snap = mgr.pause()
        assert snap["paused"] is True
        assert "job-1" in cancelled_ids
        assert _wait_until(
            lambda: mgr.snapshot()["counts"]["running"] == 0
            and mgr.snapshot()["items"][0]["status"] == "queued"
        )
        assert mgr.snapshot()["items"][0]["error"] == ""

        mgr.resume()
        assert _wait_until(lambda: mgr.snapshot()["items"][0]["status"] == "done")
    finally:
        mgr.stop()


def test_pause_handles_interrupted_done_transcribe_without_advancing(tmp_path: Path) -> None:
    started = threading.Event()
    step_calls: list[str] = []

    class FakeJob:
        def __init__(self, jid: str) -> None:
            self.id = jid
            self.status = "running"
            self.result: dict = {}

        def snapshot(self) -> dict:
            return {"id": self.id, "status": self.status, "percent": 40, "result": self.result}

    class FakeJobs:
        def __init__(self) -> None:
            self.job = FakeJob("job-int")

        def start_step(self) -> FakeJob:
            started.set()
            return self.job

        def cancel(self, job_id: str) -> None:
            self.job.status = "done"
            self.job.result = {"interrupted": True, "cues": 3}

    fake_jobs = FakeJobs()
    mgr_holder: dict[str, BatchQueueManager] = {}

    def runner(item, step: str) -> dict:
        step_calls.append(step)
        if step == "transcribe":
            mgr_holder["mgr"]._wait_job(fake_jobs.start_step)
        return {"session_id": "s1"}

    mgr = BatchQueueManager(
        state_path=tmp_path / "batch_queue.json",
        jobs=fake_jobs,
        step_runner=runner,
    )
    mgr_holder["mgr"] = mgr
    try:
        mgr.enqueue(["/tmp/int.mp4"], steps=["transcribe", "export"])
        assert started.wait(timeout=2.0)
        assert _wait_until(lambda: mgr._active_job_id == "job-int")

        mgr.pause()
        assert _wait_until(
            lambda: mgr.snapshot()["counts"]["running"] == 0
            and mgr.snapshot()["items"][0]["status"] == "queued"
        )
        assert step_calls == ["transcribe"]
        assert mgr.snapshot()["items"][0]["step_index"] == 0
    finally:
        mgr.stop()


def test_pause_at_step_boundary_requeues_without_sticking_running(tmp_path: Path) -> None:
    step1_done = threading.Event()
    mgr_holder: dict[str, BatchQueueManager] = {}
    steps_ran: list[str] = []

    def runner(item, step: str) -> dict:
        steps_ran.append(step)
        if step == "transcribe":
            mgr_holder["mgr"].pause()
            step1_done.set()
        return {"session_id": "s1"}

    mgr = BatchQueueManager(
        state_path=tmp_path / "batch_queue.json",
        step_runner=runner,
    )
    mgr_holder["mgr"] = mgr
    try:
        mgr.enqueue(["/tmp/boundary.mp4"], steps=["transcribe", "export"])
        assert step1_done.wait(timeout=2.0)
        assert _wait_until(
            lambda: mgr.snapshot()["counts"]["running"] == 0
            and mgr.snapshot()["items"][0]["status"] == "queued"
        )
        item = mgr.snapshot()["items"][0]
        assert item["step_index"] == 1
        assert item["percent"] == 50
        assert steps_ran == ["transcribe"]

        mgr.resume()
        assert _wait_until(lambda: mgr.snapshot()["items"][0]["status"] == "done")
        assert steps_ran == ["transcribe", "export"]
    finally:
        mgr.stop()


def test_startup_recovery_forces_paused_when_queued_items_exist(tmp_path: Path) -> None:
    state_path = tmp_path / "batch_queue.json"
    state_path.write_text(
        json.dumps(
            {
                "version": 1,
                "paused": False,
                "items": [
                    {
                        "id": "rec1",
                        "media_path": "/tmp/rec1.mp4",
                        "title": "rec1.mp4",
                        "steps": ["transcribe", "export"],
                        "status": "running",
                        "current_step": "export",
                        "step_index": 1,
                        "percent": 50,
                    }
                ],
            }
        ),
        encoding="utf-8",
    )

    called: list[str] = []
    mgr = BatchQueueManager(
        state_path=state_path,
        step_runner=lambda item, step: called.append(step) or {},
        auto_start=True,
    )
    try:
        time.sleep(0.1)
        snap = mgr.snapshot()
        assert snap["paused"] is True
        assert snap["items"][0]["status"] == "queued"
        assert snap["items"][0]["step_index"] == 1
        assert snap["items"][0]["percent"] == 50
        assert called == []
    finally:
        mgr.stop()


def test_retry_with_start_paused_does_not_autostart(tmp_path: Path) -> None:
    should_fail = True

    def runner(item, step: str) -> dict:
        if should_fail:
            raise RuntimeError("boom")
        return {"session_id": f"s_{item.id}"}

    cfg = ServerConfig(
        token="test-token",
        output_dir=tmp_path / "out",
        settings_path=tmp_path / "settings.json",
    )
    app = create_app(cfg)
    app.state.batch_queue.stop()
    app.state.batch_queue = BatchQueueManager(
        state_path=tmp_path / "out" / "batch_queue.json",
        on_workspace_event=app.state.ws_hub.publish,
        step_runner=runner,
    )
    headers = {"Authorization": "Bearer test-token"}

    with TestClient(app) as client:
        r_enq = client.post(
            "/api/batch/enqueue",
            headers=headers,
            json={"media_paths": ["/tmp/f1.mp4", "/tmp/f2.mp4"], "steps": ["transcribe"]},
        )
        assert r_enq.status_code == 200
        id1 = r_enq.json()["added"][0]["id"]
        assert _wait_until(
            lambda: client.get("/api/batch", headers=headers).json()["counts"]["failed"] == 2
        )

        should_fail = False
        r_retry_one = client.post(
            f"/api/batch/{id1}/retry",
            headers=headers,
            json={"start_paused": True},
        )
        assert r_retry_one.status_code == 200
        assert r_retry_one.json()["status"] == "queued"
        time.sleep(0.1)
        snap = client.get("/api/batch", headers=headers).json()
        assert snap["paused"] is True
        assert snap["counts"]["queued"] == 1
        assert snap["counts"]["done"] == 0

        r_retry_all = client.post(
            "/api/batch/retry-failed",
            headers=headers,
            json={"start_paused": True},
        )
        assert r_retry_all.status_code == 200
        assert r_retry_all.json()["paused"] is True
        assert r_retry_all.json()["counts"]["queued"] == 2

        client.post("/api/batch/resume", headers=headers)
        assert _wait_until(
            lambda: client.get("/api/batch", headers=headers).json()["counts"]["done"] == 2
        )


def test_wait_job_propagates_step_progress(tmp_path: Path) -> None:
    events: list[dict] = []

    class FakeJob:
        def __init__(self) -> None:
            self.id = "job-prog"
            self.calls = 0

        def snapshot(self) -> dict:
            self.calls += 1
            if self.calls == 1:
                return {"id": self.id, "status": "running", "percent": 0}
            if self.calls == 2:
                return {"id": self.id, "status": "running", "percent": 50}
            return {"id": self.id, "status": "done", "percent": 100, "result": {}}

    job = FakeJob()
    mgr_holder: dict[str, BatchQueueManager] = {}
    seen_percents: list[int] = []

    def on_event(ev: dict) -> None:
        events.append(ev)
        if "mgr" in mgr_holder:
            items = mgr_holder["mgr"].snapshot()["items"]
            if items:
                seen_percents.append(items[0]["percent"])

    mgr = BatchQueueManager(
        state_path=tmp_path / "batch_queue.json",
        on_workspace_event=on_event,
        step_runner=lambda item, step: mgr_holder["mgr"]._wait_job(lambda: job),
    )
    mgr_holder["mgr"] = mgr
    try:
        mgr.enqueue(["/tmp/prog.mp4"], steps=["transcribe", "export"])
        assert _wait_until(lambda: mgr.snapshot()["items"][0]["status"] == "done")
        assert any(0 < p < 50 for p in seen_percents)
    finally:
        mgr.stop()


def test_clear_failed_and_apply_config_routes(tmp_path: Path) -> None:
    cfg = ServerConfig(
        token="test-token",
        output_dir=tmp_path / "out",
        settings_path=tmp_path / "settings.json",
    )
    app = create_app(cfg)
    app.state.batch_queue.stop()
    fail_paths = {"/tmp/fail.mp4"}

    def runner(item, step: str) -> dict:
        if item.media_path in fail_paths:
            raise RuntimeError("fail")
        return {"session_id": f"s_{item.id}"}

    app.state.batch_queue = BatchQueueManager(
        state_path=tmp_path / "out" / "batch_queue.json",
        on_workspace_event=app.state.ws_hub.publish,
        step_runner=runner,
    )
    headers = {"Authorization": "Bearer test-token"}

    with TestClient(app) as client:
        r_enq = client.post(
            "/api/batch/enqueue",
            headers=headers,
            json={"media_paths": ["/tmp/done.mp4", "/tmp/fail.mp4"]},
        )
        assert r_enq.status_code == 200
        assert r_enq.json()["added"][0]["steps"] == ["transcribe"]
        assert _wait_until(
            lambda: client.get("/api/batch", headers=headers).json()["counts"]["done"] == 1
            and client.get("/api/batch", headers=headers).json()["counts"]["failed"] == 1
        )

        # 再入队一个暂停的 queued 项
        r_q = client.post(
            "/api/batch/enqueue",
            headers=headers,
            json={"media_paths": ["/tmp/queued.mp4"], "start_paused": True},
        )
        assert r_q.status_code == 200

        r_apply = client.post(
            "/api/batch/apply-config",
            headers=headers,
            json={
                "steps": ["transcribe", "export"],
                "engine_key": "qwen3_asr",
                "export_format": "ass",
            },
        )
        assert r_apply.status_code == 200
        items_by_name = {it["title"]: it for it in r_apply.json()["items"]}
        # done 项不受影响
        assert items_by_name["done.mp4"]["steps"] == ["transcribe"]
        assert items_by_name["done.mp4"]["export_format"] == "srt"
        # failed 与 queued 项同步更新
        assert items_by_name["fail.mp4"]["steps"] == ["transcribe", "export"]
        assert items_by_name["fail.mp4"]["engine_key"] == "qwen3_asr"
        assert items_by_name["queued.mp4"]["steps"] == ["transcribe", "export"]
        assert items_by_name["queued.mp4"]["export_format"] == "ass"

        r_clear = client.post("/api/batch/clear-failed", headers=headers)
        assert r_clear.status_code == 200
        titles = [it["title"] for it in r_clear.json()["items"]]
        assert "fail.mp4" not in titles
        assert "done.mp4" in titles
        assert "queued.mp4" in titles


def test_batch_polish_uses_ja_lang_and_cleans_temp_proposals(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """批量队列 polish 传给 start_ai_polish 的 lang 必须为 'ja'，且完成后清理临时提案文件。"""
    import json
    from core.subtitles import SubtitleCue
    from server.batch_queue import BatchItem
    from server.media import MediaStore
    from server.project_runtime import ProjectStore
    from core.project_registry import ProjectRegistry

    monkeypatch.setenv("KIKUSUB_AI_KEY", "sk-test")
    monkeypatch.delenv("OPENAI_API_KEY", raising=False)

    out = tmp_path / "out"
    out.mkdir(parents=True, exist_ok=True)
    settings_path = tmp_path / "settings.json"
    settings_path.write_text(
        json.dumps({"ai_base_url": "https://example.com/v1"}), encoding="utf-8"
    )

    media_file = tmp_path / "ep01.wav"
    media_file.write_bytes(b"RIFF0000WAVE")
    reg = ProjectRegistry(out)
    sessions = ProjectStore(reg, output_dir=out, max_loaded=2)
    media_store = MediaStore()

    recorded_polish_langs: list[str] = []

    class FakeJob:
        def __init__(self, jid: str) -> None:
            self.id = jid
            self.status = "done"

        def snapshot(self) -> dict:
            return {"id": self.id, "status": "done", "percent": 100}

    class FakeJobs:
        def start_ai_polish(self, *, session, config, chunk_cues, context_cues, lang, source_path, out_path, session_id):
            recorded_polish_langs.append(lang)
            out_path.write_text(
                json.dumps({"version": 1, "items": [{"i": 1, "before": "orig", "after": "polished"}]}),
                encoding="utf-8",
            )
            return FakeJob("j-polish")

        def start_ai_translate(self, *, session, config, dst_lang, chunk_cues, context_cues, source_path, out_path, session_id):
            out_path.write_text(
                json.dumps({"version": 1, "items": [{"i": 1, "before": "polished", "after": "译文"}]}),
                encoding="utf-8",
            )
            return FakeJob("j-trans")

    mgr = BatchQueueManager(
        state_path=out / "batch_queue.json",
        output_dir=out,
        settings_path=settings_path,
        media=media_store,
        sessions=sessions,
        jobs=FakeJobs(),
    )
    try:
        sess, _ = sessions.open_project(media_file, media_store=media_store)
        sess.replace_review([SubtitleCue(start=0.0, end=1.0, text="orig")], label="init")

        item = BatchItem(
            id="b1",
            media_path=str(media_file),
            title="ep01.wav",
            steps=["polish", "translate"],
            target_lang="zh-CN",
            project_id=sess.project_id,
        )
        mgr._default_step_runner(item, "polish")
        assert recorded_polish_langs == ["ja"]
        assert not (out / f"{sess.id}_batch_polish.json").exists()

        mgr._default_step_runner(item, "translate")
        assert not (out / f"{sess.id}_batch_translate.json").exists()
        assert "zh-CN" in sess.translations
        assert sess.translations["zh-CN"].texts == ["译文"]
    finally:
        mgr.stop()


def test_batch_bind_session_protects_active_project_when_max_loaded_1(tmp_path: Path) -> None:
    """max_loaded=1 且存在 active_project_id 时，批量队列打开新文件不淘汰活跃工程也不淘汰自身。"""
    from core.project_registry import ProjectRegistry
    from server.media import MediaStore
    from server.project_runtime import ProjectStore

    out = tmp_path / "out"
    out.mkdir(parents=True, exist_ok=True)
    media_a = tmp_path / "active.wav"
    media_b = tmp_path / "batch.wav"
    media_a.write_bytes(b"aaa")
    media_b.write_bytes(b"bbb")

    reg = ProjectRegistry(out)
    sessions = ProjectStore(reg, output_dir=out, max_loaded=1)
    media_store = MediaStore()

    sess_a, _ = sessions.open_project(media_a, media_store=media_store)
    sessions.active_project_id = sess_a.project_id

    mgr = BatchQueueManager(
        state_path=out / "batch_queue.json",
        output_dir=out,
        media=media_store,
        sessions=sessions,
    )
    try:
        sess_b = mgr._bind_batch_session(media_b)
        assert sessions.peek(sess_a.project_id) is sess_a
        assert sessions.peek(sess_b.project_id) is sess_b
        assert not sess_a.persister._stopped
        assert not sess_b.persister._stopped
    finally:
        mgr.stop()
