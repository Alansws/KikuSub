"""Phase 1–2 回归：多工程模式下 qa.json 统一落盘并读回 project_dir/qa.json。"""

from __future__ import annotations

import json
import wave
from pathlib import Path
from types import SimpleNamespace

import pytest

pytest.importorskip("fastapi")

from fastapi.testclient import TestClient  # noqa: E402

from core import audit, pipeline, qa  # noqa: E402
from core.audit import make_audit_payload, write_audit_payload  # noqa: E402
from core.subtitles import SubtitleCue  # noqa: E402
from server.app import create_app  # noqa: E402
from server.config import ServerConfig  # noqa: E402
from server.payloads import sync_qa_after_range  # noqa: E402
from server.routes_handoff import _reconcile_qa_for_handoff  # noqa: E402

TOKEN = "qa-persist-token"
AUTH = {"Authorization": f"Bearer {TOKEN}"}


def _seed_items() -> list[dict]:
    return [
        {
            "id": "missed:1000:2000",
            "kind": "missed",
            "start": 1.0,
            "end": 2.0,
            "dur": 1.0,
            "text": "",
            "cues": [],
        },
        {
            "id": "ensemble:3000:4000",
            "kind": "ensemble",
            "start": 3.0,
            "end": 4.0,
            "dur": 1.0,
            "text": "大丈夫ですか",
            "cues": [{"start": 3.0, "end": 4.0, "text": "大丈夫ですか"}],
        },
    ]


def _setup_app(tmp_path: Path, monkeypatch):
    out_dir = tmp_path / "outputs"
    out_dir.mkdir(parents=True, exist_ok=True)
    monkeypatch.setattr(audit, "OUTPUT_DIR", out_dir, raising=False)
    app = create_app(ServerConfig(token=TOKEN, output_dir=out_dir))
    client = TestClient(app)

    media = tmp_path / "episode.wav"
    with wave.open(str(media), "wb") as wf:
        wf.setnchannels(1)
        wf.setsampwidth(2)
        wf.setframerate(16000)
        wf.writeframes(b"\x00\x00" * 16000)
    media_id = client.post("/api/media", headers=AUTH, json={"path": str(media)}).json()["id"]
    bound = client.post("/api/session/bind", headers=AUTH, json={"media_id": media_id}).json()
    pid = bound["project_id"]
    session = app.state.projects.peek(pid)
    project_dir = Path(session.project_dir)

    items = _seed_items()
    payload = make_audit_payload(
        "episode.wav",
        items,
        {},
        1,
        0,
        engine="whisper",
        phase="done",
        scanned={"segments": 4, "cues": 1},
    )
    legacy_path = out_dir / "episode.qa.json"
    write_audit_payload(str(media), payload)
    write_audit_payload(str(media), payload, project_dir=project_dir)
    assert legacy_path.exists()
    assert (project_dir / "qa.json").exists()
    return client, app, session, media, out_dir, legacy_path, project_dir


def test_qa_action_persists_to_project_dir_only(tmp_path: Path, monkeypatch):
    client, _, _, _, _, legacy_path, project_dir = _setup_app(tmp_path, monkeypatch)
    legacy_before = legacy_path.read_text(encoding="utf-8")

    final_before = client.get("/api/qa/final", headers=AUTH).json()
    assert final_before["checks"]["pending_qa"]["total"] == 1

    resp = client.post(
        "/api/qa/action",
        headers=AUTH,
        json={"id": "ensemble:3000:4000", "action": "mark", "status": "done", "resolution": "not-speech"},
    )
    assert resp.status_code == 200, resp.text
    assert legacy_path.read_text(encoding="utf-8") == legacy_before

    proj_qa = json.loads((project_dir / "qa.json").read_text(encoding="utf-8"))
    assert proj_qa["statuses"]["ensemble:3000:4000"]["status"] == "done"

    qa_res = client.get("/api/qa", headers=AUTH).json()
    final_res = client.get("/api/qa/final", headers=AUTH).json()
    assert qa_res["counts"]["pending"] == 1
    assert final_res["checks"]["pending_qa"]["total"] == 0


def test_qa_batch_persists_to_project_dir_only(tmp_path: Path, monkeypatch):
    client, _, _, _, _, legacy_path, project_dir = _setup_app(tmp_path, monkeypatch)
    legacy_before = legacy_path.read_text(encoding="utf-8")

    resp = client.post(
        "/api/qa/batch",
        headers=AUTH,
        json={"action": "mark", "ids": ["missed:1000:2000"], "status": "skipped", "resolution": "manual"},
    )
    assert resp.status_code == 200, resp.text
    assert legacy_path.read_text(encoding="utf-8") == legacy_before

    proj_qa = json.loads((project_dir / "qa.json").read_text(encoding="utf-8"))
    assert proj_qa["statuses"]["missed:1000:2000"]["status"] == "skipped"


def test_qa_triage_adopt_persists_to_project_dir_only(tmp_path: Path, monkeypatch):
    client, _, _, _, _, legacy_path, project_dir = _setup_app(tmp_path, monkeypatch)
    legacy_before = legacy_path.read_text(encoding="utf-8")

    resp = client.post("/api/qa/triage/adopt", headers=AUTH, json={})
    assert resp.status_code == 200, resp.text
    assert legacy_path.read_text(encoding="utf-8") == legacy_before

    proj_qa = json.loads((project_dir / "qa.json").read_text(encoding="utf-8"))
    assert proj_qa["statuses"]["ensemble:3000:4000"]["status"] == "done"


def test_reconcile_qa_range_and_sync_helpers_persist_to_project_dir(tmp_path: Path, monkeypatch):
    _, app, session, media, _, legacy_path, project_dir = _setup_app(tmp_path, monkeypatch)
    legacy_before = legacy_path.read_text(encoding="utf-8")
    session.set_qa_payload((project_dir / "qa.json").read_text(encoding="utf-8"), bump=False)

    req = SimpleNamespace(app=app)
    assert sync_qa_after_range(req, session, 0.5, 2.5, resolution="filled") is True
    assert legacy_path.read_text(encoding="utf-8") == legacy_before
    proj_qa = json.loads((project_dir / "qa.json").read_text(encoding="utf-8"))
    assert proj_qa["statuses"]["missed:1000:2000"]["status"] == "done"

    updated = _reconcile_qa_for_handoff(session, str(media), 2.5, 4.5)
    assert updated == 1
    assert legacy_path.read_text(encoding="utf-8") == legacy_before
    proj_qa2 = json.loads((project_dir / "qa.json").read_text(encoding="utf-8"))
    assert proj_qa2["statuses"]["ensemble:3000:4000"]["status"] == "skipped"


class _FakePipelineEngine:
    last_interrupted = False
    last_missed_spans: list = []
    last_segment_stats: dict = {}
    last_align_stats: dict = {}
    last_stats = SimpleNamespace(describe=lambda: "ok")

    def transcribe_file(self, media_path, **kwargs):
        return [SubtitleCue(0.0, 1.2, "こんにちは")]


def test_pipeline_run_transcription_persists_to_project_dir(tmp_path: Path, monkeypatch):
    from core import paths, report

    out_dir = tmp_path / "outputs"
    out_dir.mkdir(parents=True, exist_ok=True)
    for mod in (paths, report, audit):
        monkeypatch.setattr(mod, "OUTPUT_DIR", out_dir, raising=False)

    project_dir = tmp_path / "projects" / "proj-a"
    project_dir.mkdir(parents=True, exist_ok=True)
    media = tmp_path / "episode.mkv"
    media.write_bytes(b"x")

    pipeline.run_transcription(
        pipeline.TranscribeRequest(media_path=media, project_dir=str(project_dir)),
        output_dir=out_dir,
        engine=_FakePipelineEngine(),
    )
    assert (project_dir / "qa.json").exists()
    assert not (out_dir / "episode.qa.json").exists()


def test_evidence_gaps_prefers_project_dir_when_session_qa_payload_empty(tmp_path: Path, monkeypatch):
    from server import routes_evidence

    client, _, session, media, _, legacy_path, project_dir = _setup_app(tmp_path, monkeypatch)
    monkeypatch.setattr(routes_evidence, "_load_coverage_vad", lambda: object())
    # 故意让 legacy 保留 pending ensemble，而 project_dir 里的 ensemble 已消项
    done_payload = make_audit_payload(
        "episode.wav",
        _seed_items(),
        {"ensemble:3000:4000": {"status": "done", "resolution": "adopted"}},
        1,
        0,
        engine="whisper",
        phase="done",
    )
    write_audit_payload(str(media), done_payload, project_dir=project_dir)
    session.set_qa_payload("", bump=False)
    assert json.loads(legacy_path.read_text(encoding="utf-8"))["statuses"] == {}

    resp = client.get("/api/evidence/gaps", headers=AUTH)
    assert resp.status_code == 200, resp.text
    assert resp.json()["pending_ensemble_count"] == 0


def test_legacy_project_dir_none_writes_output_dir(tmp_path: Path, monkeypatch):
    out_dir = tmp_path / "outputs"
    out_dir.mkdir(parents=True, exist_ok=True)
    monkeypatch.setattr(audit, "OUTPUT_DIR", out_dir, raising=False)

    media = tmp_path / "legacy_ep.mkv"
    media.write_bytes(b"x")
    payload = make_audit_payload("legacy_ep.mkv", _seed_items(), {}, 1, 0, engine="whisper", phase="done")
    write_audit_payload(str(media), payload)

    qa.apply_action(
        {"id": "missed:1000:2000", "action": "skip"},
        [SubtitleCue(0.0, 1.0, "a")],
        media,
        payload,
        project_dir=None,
    )
    legacy_file = out_dir / "legacy_ep.qa.json"
    assert legacy_file.exists()
    data = json.loads(legacy_file.read_text(encoding="utf-8"))
    assert data["statuses"]["missed:1000:2000"]["status"] == "skipped"
