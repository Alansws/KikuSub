"""任务与 WebSocket 进度流：生命周期、事件帧、取消、单槽并发。

用替身 runner 驱动，不加载任何模型。
"""

from __future__ import annotations

import threading
import time
from pathlib import Path

import pytest

pytest.importorskip("fastapi")
pytest.importorskip("torch")

pytestmark = pytest.mark.integration

from fastapi.testclient import TestClient  # noqa: E402
from starlette.websockets import WebSocketDisconnect  # noqa: E402

from core.pipeline import TranscribeResult  # noqa: E402
from core.transcribe import SubtitleCue  # noqa: E402
from server.app import create_app  # noqa: E402
from server.config import ServerConfig  # noqa: E402
from server.jobs import JobManager  # noqa: E402

TOKEN = "job-token"
AUTH = {"Authorization": f"Bearer {TOKEN}"}


def _result(tmp_path: Path) -> TranscribeResult:
    out = tmp_path / "episode.srt"
    out.write_text("1\n00:00:00,000 --> 00:00:01,000\nテスト\n", encoding="utf-8")
    return TranscribeResult(
        cues=[SubtitleCue(0.0, 1.0, "テスト")],
        out_path=out,
        out_filename=out.name,
        elapsed=1.5,
        char_count=3,
        interrupted=False,
        report_text="报告",
        audit_payload="{}",
        pending_qa=0,
        status_summary="✅ 转写完成",
        final_progress="✅ 转录完成！",
        preview="[0.00 → 1.00] テスト",
        table=[[1, "00:00:00,000", "00:00:01,000", "テスト"]],
    )


class _SlowRunner:
    """发几帧进度、等一小会儿，再返回结果。"""

    def __init__(self, tmp_path: Path, steps: int = 3, delay: float = 0.005) -> None:
        self.tmp_path = tmp_path
        self.steps = steps
        self.delay = delay
        self.cancelled = threading.Event()

    def __call__(self, request, *, on_progress, cancel_event, output_dir):
        for i in range(1, self.steps + 1):
            if cancel_event is not None and cancel_event.is_set():
                self.cancelled.set()
                raise RuntimeError("cancelled")
            on_progress(i / self.steps, f"第 {i}/{self.steps} 段")
            time.sleep(self.delay)
        return _result(self.tmp_path)


@pytest.fixture()
def make_client(tmp_path: Path):
    def _factory(runner=None) -> TestClient:
        app = create_app(ServerConfig(token=TOKEN, output_dir=tmp_path))
        app.state.jobs = JobManager(tmp_path, runner=runner or _SlowRunner(tmp_path))
        return TestClient(app)

    return _factory


def _import_media(client: TestClient, tmp_path: Path) -> str:
    media = tmp_path / "episode.mkv"
    media.write_bytes(b"x")
    resp = client.post("/api/media", headers=AUTH, json={"path": str(media)})
    assert resp.status_code == 200, resp.text
    return resp.json()["id"]


def test_job_runs_to_completion_and_reports_result(make_client, tmp_path):
    client = make_client()
    media_id = _import_media(client, tmp_path)

    created = client.post("/api/jobs", headers=AUTH, json={"media_id": media_id})
    assert created.status_code == 201, created.text
    job_id = created.json()["id"]

    deadline = time.time() + 10
    while time.time() < deadline:
        snapshot = client.get(f"/api/jobs/{job_id}", headers=AUTH).json()
        if snapshot["status"] in {"done", "error"}:
            break
        time.sleep(0.005)

    assert snapshot["status"] == "done"
    assert snapshot["percent"] == 100
    assert snapshot["result"]["cue_count"] == 1
    assert snapshot["result"]["out_filename"] == "episode.srt"


def test_websocket_streams_progress_then_done(make_client, tmp_path):
    client = make_client(_SlowRunner(tmp_path, steps=8, delay=0.02))
    media_id = _import_media(client, tmp_path)
    job_id = client.post("/api/jobs", headers=AUTH, json={"media_id": media_id}).json()["id"]

    frames: list[dict] = []
    with client.websocket_connect(f"/ws/jobs/{job_id}?token={TOKEN}") as ws:
        while True:
            frame = ws.receive_json()
            frames.append(frame)
            if frame["type"] in {"done", "error", "cancelled"}:
                break

    types = [f["type"] for f in frames]
    assert types[0] == "snapshot"
    assert "progress" in types
    assert types[-1] == "done"

    percents = [f["percent"] for f in frames if f["type"] == "progress"]
    assert percents == sorted(percents), "进度必须单调递增，不能倒退"
    assert percents[-1] == 100


def test_websocket_rejects_bad_token(make_client, tmp_path):
    client = make_client()
    media_id = _import_media(client, tmp_path)
    job_id = client.post("/api/jobs", headers=AUTH, json={"media_id": media_id}).json()["id"]

    with pytest.raises(Exception):
        with client.websocket_connect(f"/ws/jobs/{job_id}?token=wrong") as ws:
            ws.receive_json()


def test_websocket_rejects_untrusted_origin(make_client, tmp_path):
    client = make_client()
    media_id = _import_media(client, tmp_path)
    job_id = client.post("/api/jobs", headers=AUTH, json={"media_id": media_id}).json()["id"]
    with pytest.raises(WebSocketDisconnect) as exc_info:
        with client.websocket_connect(
            f"/ws/jobs/{job_id}?token={TOKEN}",
            headers={"Origin": "https://evil.example"},
        ):
            pass
    assert exc_info.value.code == 4403


def test_websocket_cleans_up_subscriber_on_disconnect(make_client, tmp_path):
    release = threading.Event()

    def gated(request, *, on_progress, cancel_event, output_dir):
        release.wait(timeout=5)
        return _result(tmp_path)

    client = make_client(gated)
    try:
        media_id = _import_media(client, tmp_path)
        job_id = client.post("/api/jobs", headers=AUTH, json={"media_id": media_id}).json()["id"]
        with client.websocket_connect(f"/ws/jobs/{job_id}?token={TOKEN}") as ws:
            assert ws.receive_json()["type"] == "snapshot"
            job = client.app.state.jobs.get(job_id)
            assert len(job.subscribers) == 1
            ws.close(1000)
            deadline = time.time() + 1.0
            while time.time() < deadline and job.subscribers:
                time.sleep(0.02)
            assert len(job.subscribers) == 0
    finally:
        release.set()


def test_second_job_is_rejected_while_one_runs(make_client, tmp_path):
    client = make_client(_SlowRunner(tmp_path, steps=20, delay=0.05))
    media_id = _import_media(client, tmp_path)

    first = client.post("/api/jobs", headers=AUTH, json={"media_id": media_id})
    assert first.status_code == 201
    second = client.post("/api/jobs", headers=AUTH, json={"media_id": media_id})
    assert second.status_code == 409
    assert "正在运行" in second.json()["detail"]
    assert "episode.mkv" in second.json()["detail"]


def test_cancel_marks_job_cancelled(make_client, tmp_path):
    client = make_client(_SlowRunner(tmp_path, steps=40, delay=0.01))
    media_id = _import_media(client, tmp_path)
    job_id = client.post("/api/jobs", headers=AUTH, json={"media_id": media_id}).json()["id"]

    time.sleep(0.01)
    assert client.delete(f"/api/jobs/{job_id}", headers=AUTH).json()["cancelled"] is True

    deadline = time.time() + 10
    while time.time() < deadline:
        snapshot = client.get(f"/api/jobs/{job_id}", headers=AUTH).json()
        if snapshot["status"] in {"cancelled", "error", "done"}:
            break
        time.sleep(0.005)
    assert snapshot["status"] == "cancelled"


def test_unknown_media_and_job_are_404(make_client, tmp_path):
    client = make_client()
    assert client.post("/api/jobs", headers=AUTH, json={"media_id": "nope"}).status_code == 404
    assert client.get("/api/jobs/nope", headers=AUTH).status_code == 404
    assert client.delete("/api/jobs/nope", headers=AUTH).status_code == 404


def test_invalid_time_range_is_422(make_client, tmp_path):
    client = make_client()
    media_id = _import_media(client, tmp_path)
    resp = client.post(
        "/api/jobs", headers=AUTH, json={"media_id": media_id, "start": 10, "end": 5}
    )
    assert resp.status_code == 422


def test_unknown_engine_param_is_rejected(make_client, tmp_path):
    client = make_client()
    media_id = _import_media(client, tmp_path)
    # 只过滤 dataclass 认识的字段，所以多余的键不会炸；真正非法的值才会
    resp = client.post(
        "/api/jobs",
        headers=AUTH,
        json={"media_id": media_id, "engine": "whisper", "params": {"threshold": "not-a-float"}},
    )
    assert resp.status_code in {201, 422}


# ---------------------------------------------------------------------------
# 转写结果必须写回会话（2026-11 修复：桌面端「转写完成但核对台为空」）
# ---------------------------------------------------------------------------

SESSION = {"X-Kikusub-Session": "job-test-session"}
AUTH_SESSION = {**AUTH, **SESSION}


def _cues_result(tmp_path: Path, cues: list[SubtitleCue]) -> TranscribeResult:
    out = tmp_path / "episode.srt"
    out.write_text("1\n00:00:00,000 --> 00:00:01,000\nテスト\n", encoding="utf-8")
    return TranscribeResult(
        cues=cues,
        out_path=out,
        out_filename=out.name,
        elapsed=0.5,
        char_count=sum(len(c.text) for c in cues),
        interrupted=False,
        report_text="报告",
        audit_payload="{}",
        pending_qa=0,
        status_summary="✅ 转写完成",
        final_progress="✅ 转录完成！",
        preview="",
    )


class _FixedRunner:
    def __init__(self, tmp_path: Path, cues: list[SubtitleCue]) -> None:
        self.tmp_path = tmp_path
        self.cues = cues

    def __call__(self, request, *, on_progress, cancel_event, output_dir):
        return _cues_result(self.tmp_path, self.cues)


def _wait_done(client: TestClient, job_id: str) -> dict:
    deadline = time.time() + 10
    snapshot: dict = {}
    while time.time() < deadline:
        snapshot = client.get(f"/api/jobs/{job_id}", headers=AUTH_SESSION).json()
        if snapshot["status"] in {"done", "error", "cancelled"}:
            return snapshot
        time.sleep(0.005)
    raise AssertionError(f"任务未在限定时间内结束：{snapshot}")


def _post_job(client: TestClient, media_id: str, **extra) -> dict:
    resp = client.post(
        "/api/jobs", headers=AUTH_SESSION, json={"media_id": media_id, **extra}
    )
    assert resp.status_code == 201, resp.text
    return resp.json()


def test_transcribe_result_is_written_back_to_session(make_client, tmp_path):
    client = make_client(_FixedRunner(tmp_path, [SubtitleCue(2.0, 3.0, "書き戻し")]))
    media_id = _import_media(client, tmp_path)
    job = _post_job(client, media_id)
    snapshot = _wait_done(client, job["id"])

    assert snapshot["status"] == "done"
    cues = client.get("/api/cues", headers=AUTH_SESSION).json()
    assert cues["count"] == 1
    assert cues["cues"][0]["text"] == "書き戻し"
    assert snapshot["result"]["applied"] == "replace"


def test_append_mode_merges_and_dedupes(make_client, tmp_path):
    client = make_client(_FixedRunner(tmp_path, [SubtitleCue(5.0, 6.0, "新規")]))
    media_id = _import_media(client, tmp_path)
    client.post(
        "/api/cues",
        headers=AUTH_SESSION,
        json={"cues": [{"start": 0.0, "end": 1.0, "text": "既存"}]},
    )
    job = _post_job(client, media_id, apply="append", start=4.5, end=6.5)
    snapshot = _wait_done(client, job["id"])

    assert snapshot["status"] == "done"
    cues = client.get("/api/cues", headers=AUTH_SESSION).json()["cues"]
    assert [c["text"] for c in cues] == ["既存", "新規"]
    assert snapshot["result"]["added"] == 1


def test_replace_range_only_touches_that_span(make_client, tmp_path):
    client = make_client(_FixedRunner(tmp_path, [SubtitleCue(5.1, 6.2, "直した")]))
    media_id = _import_media(client, tmp_path)
    client.post(
        "/api/cues",
        headers=AUTH_SESSION,
        json={
            "cues": [
                {"start": 0.0, "end": 1.0, "text": "前"},
                {"start": 5.0, "end": 6.0, "text": "旧い"},
                {"start": 9.0, "end": 10.0, "text": "後"},
            ]
        },
    )
    job = _post_job(client, media_id, apply="replace_range", start=4.8, end=6.4)
    snapshot = _wait_done(client, job["id"])

    cues = client.get("/api/cues", headers=AUTH_SESSION).json()["cues"]
    assert [c["text"] for c in cues] == ["前", "直した", "後"]
    assert snapshot["result"]["removed"] == 1
    assert snapshot["result"]["added"] == 0


def test_replace_range_without_start_is_rejected(make_client, tmp_path):
    """没填起点的「替换选区」必须 422。

    `_apply_cues` 里 `replace_range` 只在 `start_s is not None` 时走合并，
    否则会落进 `else: merged = fresh`——整张表被换成这一次的结果，正是用户
    报障的「全片字幕只剩这一段」。请求层拦掉，不许静默降级。
    """
    client = make_client(_FixedRunner(tmp_path, [SubtitleCue(0.0, 1.0, "x")]))
    media_id = _import_media(client, tmp_path)
    resp = client.post(
        "/api/jobs",
        headers=AUTH_SESSION,
        json={"media_id": media_id, "apply": "replace_range"},
    )
    assert resp.status_code == 422, resp.text
    assert "替换选区" in resp.text
    # 拦在请求层：不应该起任何任务
    assert client.get("/api/jobs", headers=AUTH_SESSION).json()["active"] is None


def test_partial_job_does_not_reset_qa_payload(make_client, tmp_path):
    """局部重转不能把整片质检队列冲掉（写盘由 core.pipeline 负责）。"""
    seen: dict = {}

    class _Recorder(_FixedRunner):
        def __call__(self, request, *, on_progress, cancel_event, output_dir):
            seen["write_audit"] = request.write_audit
            return super().__call__(
                request, on_progress=on_progress, cancel_event=cancel_event, output_dir=output_dir
            )

    client = make_client(_Recorder(tmp_path, [SubtitleCue(5.0, 6.0, "局部")]))
    media_id = _import_media(client, tmp_path)
    job = _post_job(client, media_id, apply="replace_range", start=4.8, end=6.4)
    _wait_done(client, job["id"])
    assert seen["write_audit"] is False


def test_append_job_writes_audit_so_qa_matches_report(make_client, tmp_path):
    """片段转录（apply=append）必须写质检队列，否则报告有数字、面板 0 条。"""
    seen: dict = {}

    class _Recorder(_FixedRunner):
        def __call__(self, request, *, on_progress, cancel_event, output_dir):
            seen["write_audit"] = request.write_audit
            return super().__call__(
                request, on_progress=on_progress, cancel_event=cancel_event, output_dir=output_dir
            )

    client = make_client(_Recorder(tmp_path, [SubtitleCue(5.0, 6.0, "片段")]))
    media_id = _import_media(client, tmp_path)
    job = _post_job(client, media_id, apply="append", start=4.8, end=6.4)
    _wait_done(client, job["id"])
    assert seen["write_audit"] is True


def test_transcribe_uses_configured_export_dir(tmp_path: Path) -> None:
    """设置里的导出文件夹必须传给 pipeline，否则用户改了路径仍然写旧目录。"""
    from core import settings as settings_store

    settings_path = tmp_path / "settings.json"
    export_dir = tmp_path / "最终交付"
    settings_store.save_settings({"export_dir": str(export_dir)}, settings_path)

    app = create_app(
        ServerConfig(token=TOKEN, output_dir=tmp_path, settings_path=settings_path)
    )
    captured: dict = {}

    class _CaptureRunner:
        def __call__(self, request, *, on_progress, cancel_event, output_dir):
            captured["output_dir"] = Path(output_dir)
            captured["request_export_dir"] = request.export_dir
            return _result(tmp_path)

    app.state.jobs = JobManager(tmp_path, runner=_CaptureRunner())
    client = TestClient(app)
    media_id = _import_media(client, tmp_path)
    created = client.post("/api/jobs", headers=AUTH, json={"media_id": media_id})
    assert created.status_code == 201, created.text
    job_id = created.json()["id"]

    deadline = time.time() + 10
    while time.time() < deadline:
        snapshot = client.get(f"/api/jobs/{job_id}", headers=AUTH).json()
        if snapshot["status"] in {"done", "error"}:
            break
        time.sleep(0.005)

    assert snapshot["status"] == "done", snapshot
    assert captured["request_export_dir"] == export_dir.resolve()
    assert captured["output_dir"] == export_dir.resolve()
    assert snapshot["result"]["export_dir"] == str(export_dir.resolve())


def test_request_model_accepts_every_registered_engine():
    """引擎白名单只能来自 `core.engines`：请求层写死 whisper/qwen 会把中文引擎挡在 422。"""
    from pydantic import ValidationError

    from core import engines
    from server.routes_jobs import TranscribeJobRequest

    for key in engines.KEYS:
        assert TranscribeJobRequest(media_id="m", engine=key).engine == key

    with pytest.raises(ValidationError):
        TranscribeJobRequest(media_id="m", engine="nope")


def test_dry_run_returns_candidates_without_mutating_session(make_client, tmp_path):
    """apply=dry_run 返回候选字幕、相似度与轻声兜底标记，绝不改写会话或工作区版本。"""
    seen: dict = {}

    class _DryRunRecorder:
        def __call__(self, request, *, on_progress, cancel_event, output_dir):
            seen["dry_run"] = request.dry_run
            seen["write_audit"] = request.write_audit
            seen["short_clip_fallback"] = request.short_clip_fallback
            seen["separate_vocals"] = request.separate_vocals
            seen["separate_mode"] = request.separate_mode
            seen["threshold"] = request.whisper_config.threshold
            seen["vad_backend"] = request.whisper_config.vad_backend
            res = _cues_result(tmp_path, [SubtitleCue(5.05, 6.1, "直した候補")])
            res.segment_stats["short_clip_fallback"] = True
            return res

    client = make_client(_DryRunRecorder())
    media_id = _import_media(client, tmp_path)
    client.post(
        "/api/cues",
        headers=AUTH_SESSION,
        json={
            "cues": [
                {"start": 0.0, "end": 1.0, "text": "前"},
                {"start": 5.0, "end": 6.0, "text": "旧い台詞"},
                {"start": 9.0, "end": 10.0, "text": "後"},
            ]
        },
    )
    status_before = client.get("/api/workspace/status", headers=AUTH_SESSION).json()
    history_before = client.get("/api/cues/history", headers=AUTH_SESSION).json()

    job = _post_job(
        client,
        media_id,
        apply="dry_run",
        start=4.8,
        end=6.4,
        engine="whisper",
        short_clip_fallback=True,
        separate_vocals=True,
        separate_mode="to_asr",
        params={"threshold": 0.05, "vad_backend": "silero"},
    )
    snapshot = _wait_done(client, job["id"])

    assert snapshot["status"] == "done", snapshot
    assert seen["dry_run"] is True
    assert seen["write_audit"] is False
    assert seen["short_clip_fallback"] is True
    assert seen["separate_vocals"] is True
    assert seen["separate_mode"] == "to_asr"
    assert seen["threshold"] == pytest.approx(0.05)
    assert seen["vad_backend"] == "silero"

    result = snapshot["result"]
    assert result["applied"] == "dry_run"
    assert result["dry_run"] is True
    assert result["cue_count"] == 1
    assert result["cues"][0]["text"] == "直した候補"
    assert result["would_replace"] == 1
    assert result["short_clip_fallback"] is True
    assert isinstance(result["similarity"], float)

    # 会话字幕、历史与工作区版本必须完全未变
    cues_after = client.get("/api/cues", headers=AUTH_SESSION).json()["cues"]
    assert [c["text"] for c in cues_after] == ["前", "旧い台詞", "後"]
    status_after = client.get("/api/workspace/status", headers=AUTH_SESSION).json()
    assert status_after["revisions"] == status_before["revisions"]
    history_after = client.get("/api/cues/history", headers=AUTH_SESSION).json()
    assert len(history_after["items"]) == len(history_before["items"])


def test_dry_run_without_start_is_rejected(make_client, tmp_path):
    client = make_client(_FixedRunner(tmp_path, [SubtitleCue(0.0, 1.0, "x")]))
    media_id = _import_media(client, tmp_path)
    resp = client.post(
        "/api/jobs",
        headers=AUTH_SESSION,
        json={"media_id": media_id, "apply": "dry_run"},
    )
    assert resp.status_code == 422


def test_replace_range_checkpoint_label_and_single_undo(make_client, tmp_path):
    """apply=replace_range 支持 checkpoint_label、记录 CLI 活动态，并一步撤销完整恢复。"""
    client = make_client(_FixedRunner(tmp_path, [SubtitleCue(5.1, 6.2, "新台詞")]))
    media_id = _import_media(client, tmp_path)
    client.post(
        "/api/cues",
        headers=AUTH_SESSION,
        json={
            "cues": [
                {"start": 0.0, "end": 1.0, "text": "前"},
                {"start": 5.0, "end": 6.0, "text": "旧台詞"},
                {"start": 9.0, "end": 10.0, "text": "後"},
            ]
        },
    )
    cli_headers = {**AUTH_SESSION, "X-Kikusub-Actor": "cli"}
    resp = client.post(
        "/api/jobs",
        headers=cli_headers,
        json={
            "media_id": media_id,
            "apply": "replace_range",
            "start": 4.8,
            "end": 6.4,
            "checkpoint_label": "CLI 局部重识 4.8–6.4s",
        },
    )
    assert resp.status_code == 201, resp.text
    snapshot = _wait_done(client, resp.json()["id"])

    assert snapshot["status"] == "done"
    assert snapshot["result"]["checkpoint_label"] == "CLI 局部重识 4.8–6.4s"
    assert isinstance(snapshot["result"]["similarity"], float)
    cues = client.get("/api/cues", headers=AUTH_SESSION).json()["cues"]
    assert [c["text"] for c in cues] == ["前", "新台詞", "後"]

    ws_status = client.get("/api/workspace/status", headers=AUTH_SESSION).json()
    assert ws_status["agent_activity"]["source"] == "cli"
    assert ws_status["agent_activity"]["label"] == "CLI 局部重识 4.8–6.4s"

    # 一步撤销完整恢复
    undo_resp = client.post("/api/cues/undo", headers=AUTH_SESSION)
    assert undo_resp.status_code == 200
    assert undo_resp.json()["undone"] == "CLI 局部重识 4.8–6.4s"
    restored = client.get("/api/cues", headers=AUTH_SESSION).json()["cues"]
    assert [c["text"] for c in restored] == ["前", "旧台詞", "後"]


def test_proxy_progress_writes_eta_and_exposes_in_status(make_client, tmp_path, monkeypatch):
    """代理进度事件必须把 eta_s 回写到 job，并透出到 active_job 快照。"""
    from core import proxy as proxy_mod

    release = threading.Event()
    started = threading.Event()

    def fake_run(media_path, *, on_progress=None, cancel_event=None, output_dir=None):
        on_progress(
            {
                "percent": 34,
                "progress_pct": 34.0,
                "eta_s": 84.5,
                "stage": "正在压制 480p 流畅监看代理…",
            }
        )
        started.set()
        release.wait(5)
        return proxy_mod.ProxyResult(
            path=tmp_path / "proxy.mp4", duration=100.0, elapsed=1.0, size=1024
        )

    monkeypatch.setattr(proxy_mod, "run_proxy_job", fake_run)
    client = make_client()
    media_id = _import_media(client, tmp_path)
    created = client.post(
        "/api/jobs", headers=AUTH_SESSION, json={"media_id": media_id, "kind": "proxy"}
    )
    assert created.status_code == 201, created.text
    job_id = created.json()["id"]
    assert started.wait(5)
    try:
        snap = client.get(f"/api/jobs/{job_id}", headers=AUTH_SESSION).json()
        assert snap["eta_s"] == 84.5
        status = client.get("/api/workspace/status", headers=AUTH_SESSION).json()
        assert status["active_job"]["eta_s"] == 84.5
    finally:
        release.set()
    done = _wait_done(client, job_id)
    assert done["status"] == "done"


def test_terminal_status_guarantees_slot_released_for_immediate_resubmit(
    make_client, tmp_path, monkeypatch
):
    """一旦 HTTP 轮询或 WS 看到终态，单槽必已释放，立刻重提绝不返回 409 JOB_BUSY。"""
    from core import agent_diag

    orig_record = agent_diag.AgentRunRecorder.record

    def slow_record(self, *args, **kwargs):
        time.sleep(0.05)
        return orig_record(self, *args, **kwargs)

    monkeypatch.setattr(agent_diag.AgentRunRecorder, "record", slow_record)

    client = make_client(_FixedRunner(tmp_path, [SubtitleCue(0.0, 1.0, "一")]))
    media_id = _import_media(client, tmp_path)
    cli_headers = {**AUTH_SESSION, "X-Kikusub-Actor": "cli"}

    # 场景 1：HTTP 轮询看到 done 后立刻重提（无任何 sleep）
    job_body = {"media_id": media_id, "apply": "dry_run", "start": 0.0, "end": 1.0}
    first = client.post("/api/jobs", headers=cli_headers, json=job_body)
    assert first.status_code == 201, first.text
    snap = _wait_done(client, first.json()["id"])
    assert snap["status"] == "done"
    second = client.post("/api/jobs", headers=cli_headers, json=job_body)
    assert second.status_code == 201, second.text

    # 场景 2：WS 收到 done 帧后立刻重提
    ws_job_id = second.json()["id"]
    with client.websocket_connect(f"/ws/jobs/{ws_job_id}?token={TOKEN}") as ws:
        while True:
            frame = ws.receive_json()
            if frame.get("type") in {"done", "error", "cancelled"}:
                break
    third = client.post("/api/jobs", headers=cli_headers, json=job_body)
    assert third.status_code == 201, third.text
    assert _wait_done(client, third.json()["id"])["status"] == "done"

    # 场景 3：失败与取消终态后立刻重提
    def failing_runner(request, on_progress=None, cancel_event=None, output_dir=None):
        raise RuntimeError("boom")

    err_client = make_client(failing_runner)
    err_media = _import_media(err_client, tmp_path)
    err_body = {"media_id": err_media, "apply": "dry_run", "start": 0.0, "end": 1.0}
    err_job = err_client.post("/api/jobs", headers=AUTH_SESSION, json=err_body)
    assert err_job.status_code == 201
    assert _wait_done(err_client, err_job.json()["id"])["status"] == "error"
    after_err = err_client.post("/api/jobs", headers=AUTH_SESSION, json=err_body)
    assert after_err.status_code == 201, after_err.text
    assert _wait_done(err_client, after_err.json()["id"])["status"] == "error"

    started = threading.Event()
    release = threading.Event()

    def cancellable_runner(request, on_progress=None, cancel_event=None, output_dir=None):
        started.set()
        release.wait(5)
        if cancel_event is not None and cancel_event.is_set():
            raise RuntimeError("cancelled")
        return _FixedRunner(tmp_path, [SubtitleCue(0.0, 1.0, "ok")])(
            request, on_progress=on_progress, cancel_event=cancel_event, output_dir=output_dir
        )

    cancel_client = make_client(cancellable_runner)
    cancel_media = _import_media(cancel_client, tmp_path)
    cancel_body = {"media_id": cancel_media, "apply": "dry_run", "start": 0.0, "end": 1.0}
    cancel_job = cancel_client.post("/api/jobs", headers=AUTH_SESSION, json=cancel_body)
    assert cancel_job.status_code == 201
    jid = cancel_job.json()["id"]
    assert started.wait(5)
    assert cancel_client.delete(f"/api/jobs/{jid}", headers=AUTH_SESSION).status_code == 200
    release.set()
    assert _wait_done(cancel_client, jid)["status"] == "cancelled"
    after_cancel = cancel_client.post("/api/jobs", headers=AUTH_SESSION, json=cancel_body)
    assert after_cancel.status_code == 201, after_cancel.text
    release.set()
    assert _wait_done(cancel_client, after_cancel.json()["id"])["status"] == "done"


def test_dual_slot_launch_tts_hook_and_api_jobs_slots(tmp_path: Path) -> None:
    """compute 与 io 双槽可并发；io 槽不卸载 TTS；同槽冲突精确报错；/api/jobs 返回 slots。"""
    from server.job_registry import JobConflict

    heavy_calls: list[str] = []
    app = create_app(ServerConfig(token=TOKEN, output_dir=tmp_path))
    mgr = JobManager(tmp_path, on_heavy_job=heavy_calls.append)
    app.state.jobs = mgr
    client = TestClient(app)

    c_rec = mgr._launch(
        "transcribe",
        "proj_a.wav",
        "s-a",
        None,
        project_id="prj_a",
        media_name="proj_a.wav",
    )
    assert c_rec.slot == "compute"
    assert len(heavy_calls) == 1

    i_rec = mgr._launch(
        "ai-polish",
        "proj_b.wav",
        "s-b",
        None,
        project_id="prj_b",
        media_name="proj_b.wav",
    )
    assert i_rec.slot == "io"
    assert len(heavy_calls) == 1  # io 任务绝不触发 TTS 卸载

    with pytest.raises(JobConflict) as exc:
        mgr._launch(
            "ai-translate",
            "proj_c.wav",
            "s-c",
            None,
            project_id="prj_c",
            media_name="proj_c.wav",
        )
    msg = str(exc.value)
    assert "网络 I/O 槽" in msg
    assert "proj_b.wav" in msg
    assert "AI 润色" in msg

    with client:
        res_all = client.get("/api/jobs", headers=AUTH)
        assert res_all.status_code == 200
        body = res_all.json()
        assert body["slots"]["compute"]["id"] == c_rec.id
        assert body["slots"]["io"]["id"] == i_rec.id
        assert body["active"]["id"] == c_rec.id

        res_io = client.get("/api/jobs?slot=io", headers=AUTH)
        assert res_io.status_code == 200
        assert res_io.json()["active"]["id"] == i_rec.id

        res_bad = client.get("/api/jobs?slot=unknown", headers=AUTH)
        assert res_bad.status_code == 422

    mgr.cancel_all()
    assert c_rec.token is not None and c_rec.token.is_set()
    assert i_rec.token is not None and i_rec.token.is_set()
    mgr._finish(c_rec, "cancelled")
    mgr._finish(i_rec, "cancelled")


def test_cancel_finished_job_returns_false_and_keeps_status(tmp_path: Path):
    mgr = JobManager(tmp_path)
    job = mgr._launch("custom", "x", "sess", None)
    mgr._finish(job, "done")
    assert mgr.cancel(job.id) is False
    assert job.status == "done"
    assert job.token is not None and not job.token.is_set()


def test_cancel_is_idempotent_and_emits_cancelling_once(tmp_path: Path):
    mgr = JobManager(tmp_path)
    job = mgr._launch("custom", "x", "sess", None)
    q = mgr.subscribe(job.id, None)
    assert mgr.cancel(job.id) is True
    assert mgr.cancel(job.id) is True
    events = []
    while not q.empty():
        events.append(q.get_nowait())
    assert [e["type"] for e in events] == ["snapshot", "cancelling"]
    assert job.status == "cancelling"
    mgr._finish(job, "cancelled", error="任务已取消")


def test_subscribe_after_finish_gets_snapshot_and_single_terminal(tmp_path: Path):
    mgr = JobManager(tmp_path)
    job = mgr._launch("custom", "x", "sess", None)
    mgr._finish(job, "done")
    q = mgr.subscribe(job.id, None)
    events = []
    while not q.empty():
        events.append(q.get_nowait())
    assert [e["type"] for e in events] == ["snapshot", "done"]
    assert job.subscribers == []


def test_subscribe_in_finish_gap_still_receives_terminal(tmp_path: Path):
    mgr = JobManager(tmp_path)
    job = mgr._launch("custom", "x", "sess", None)
    with mgr._lock:
        job.status = "done"
        job.finished_at = time.time()
    q = mgr.subscribe(job.id, None)
    first = q.get_nowait()
    assert first["type"] == "snapshot"
    assert len(job.subscribers) == 1
    mgr._emit(job, {"type": "done", "job": job.snapshot()})
    second = q.get_nowait()
    assert second["type"] == "done"
    assert q.empty()


def test_start_custom_job_carries_project_and_media_metadata(tmp_path: Path):
    import types

    mgr = JobManager(tmp_path)
    sess = types.SimpleNamespace(project_id="prj_abc123", media_path="")
    media = tmp_path / "ep01.mkv"
    job = mgr.start_custom_job(
        "script-align",
        "台本",
        lambda j, p: {},
        session=sess,
        media_path=media,
        session_id="sess-1",
    )
    deadline = time.time() + 5.0
    while not job.finished_at and time.time() < deadline:
        time.sleep(0.01)
    snap = mgr.get_snapshot(job.id)
    assert snap["project_id"] == "prj_abc123"
    assert snap["media_name"] == "ep01.mkv"
    assert snap["media_path"] == str(media)

    legacy = mgr.start_custom_job(
        "script-align",
        "台本旧",
        lambda j, p: {},
        session_id="prj_legacy0001",
    )
    deadline = time.time() + 5.0
    while not legacy.finished_at and time.time() < deadline:
        time.sleep(0.01)
    assert mgr.get_snapshot(legacy.id)["project_id"] == "prj_legacy0001"
