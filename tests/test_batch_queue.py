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
        def probe(self, path: Path):
            return SimpleNamespace(id="m_test", path=str(path))

    class FakeSessions:
        def get(self, sid: str):
            return session if sid == session.id else None

        def open_or_create(self, info, actor: str = ""):
            return session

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
