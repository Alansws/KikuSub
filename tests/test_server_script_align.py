"""台本强制对齐服务端路由与任务编排（`/api/script/parse`、`/api/script/align`）测试。"""

from __future__ import annotations

import threading
import time
from pathlib import Path

import pytest

pytest.importorskip("fastapi")

from fastapi.testclient import TestClient  # noqa: E402

from core import forced_aligner  # noqa: E402
from core.script_align import ScriptAlignResult  # noqa: E402
from core.subtitles import SubtitleCue  # noqa: E402
from server.app import create_app  # noqa: E402
from server.config import ServerConfig  # noqa: E402

TOKEN = "script-token"
AUTH = {"Authorization": f"Bearer {TOKEN}"}


class _FakeIdle:
    def __init__(self):
        self.touched: list[str] = []

    def touch(self, key: str) -> None:
        self.touched.append(key)


@pytest.fixture()
def client(tmp_path: Path, monkeypatch):
    monkeypatch.setattr("core.audit.OUTPUT_DIR", tmp_path)
    monkeypatch.setattr(forced_aligner, "aligner_ready", lambda directory=None: True)
    monkeypatch.setattr(forced_aligner.LAYER, "unload", lambda: False)
    app = create_app(ServerConfig(token=TOKEN, output_dir=tmp_path))
    app.state.jobs._idle = _FakeIdle()
    with TestClient(app) as test_client:
        test_client.app.state._fake_idle = app.state.jobs._idle
        yield test_client


def _import_media(client: TestClient, tmp_path: Path, name: str = "voice.wav") -> str:
    media = tmp_path / name
    media.write_bytes(b"RIFFfake")
    resp = client.post("/api/media", headers=AUTH, json={"path": str(media)})
    assert resp.status_code == 200, resp.text
    media_id = resp.json()["id"]
    bound = client.post("/api/session/bind", headers=AUTH, json={"media_id": media_id})
    assert bound.status_code == 200, bound.text
    return media_id


def _wait_job(client: TestClient, job_id: str, timeout: float = 10.0) -> dict:
    deadline = time.time() + timeout
    snap: dict = {}
    while time.time() < deadline:
        snap = client.get(f"/api/jobs/{job_id}", headers=AUTH).json()
        if snap["status"] in {"done", "error", "cancelled"}:
            return snap
        time.sleep(0.01)
    raise AssertionError(f"任务超时未结束：{snap}")


def _fake_result(lines=None, *, cues=None):
    cues = cues or [
        SubtitleCue(0.2, 1.6, "こんにちは"),
        SubtitleCue(2.0, 3.8, "さようなら"),
    ]
    return ScriptAlignResult(
        cues=list(cues),
        unmatched_lines=[{"line_no": 3, "text": "読まれなかった台詞"}],
        extra_audio_spans=[{"start": 20.0, "end": 22.5, "dur": 2.5, "text": ""}],
        matched_lines=len(cues),
        windows=1,
        elapsed_s=0.12,
        preset="dlsite",
    )


def test_script_parse_paste_and_path(client: TestClient, tmp_path: Path):
    resp = client.post(
        "/api/script/parse",
        headers=AUTH,
        json={
            "text": "（ドアを開ける）\nSE: 足音\n「こんにちは」\n太郎：\n「元気？」",
            "options": {"strip_brackets": True, "strip_sfx": True, "strip_speakers": True},
        },
    )
    assert resp.status_code == 200, resp.text
    data = resp.json()
    assert data["line_count"] == 2
    assert data["lines"] == [
        {"line_no": 3, "text": "「こんにちは」"},
        {"line_no": 5, "text": "「元気？」"},
    ]
    assert data["stats"]["removed_annotations"] == 1
    assert data["stats"]["removed_sfx"] == 1
    assert data["stats"]["removed_speakers"] == 1
    assert data["source"] == "paste"

    path = tmp_path / "script.txt"
    path.write_text("「一行目」\n「二行目」\n", encoding="utf-8")
    resp2 = client.post("/api/script/parse", headers=AUTH, json={"path": str(path)})
    assert resp2.status_code == 200
    assert resp2.json()["line_count"] == 2
    assert resp2.json()["source"] == str(path)

    # 空输入 / 文件不存在 / 不支持的格式
    assert client.post("/api/script/parse", headers=AUTH, json={}).status_code == 422
    missing = client.post("/api/script/parse", headers=AUTH, json={"path": str(tmp_path / "no.txt")})
    assert missing.status_code == 404
    bad = tmp_path / "x.pdf"
    bad.write_bytes(b"%PDF")
    assert client.post("/api/script/parse", headers=AUTH, json={"path": str(bad)}).status_code == 422


def test_script_align_rejects_empty_script_missing_media_and_unready_aligner(
    client: TestClient, tmp_path: Path, monkeypatch
):
    media_id = _import_media(client, tmp_path)
    # 空台本 → 422
    empty = client.post(
        "/api/script/align",
        headers=AUTH,
        json={"media_id": media_id, "lines": ["", "   "]},
    )
    assert empty.status_code == 422
    # 媒体不存在 → 404
    missing = client.post(
        "/api/script/align",
        headers=AUTH,
        json={"media_id": "no-such-media", "lines": ["こんにちは"]},
    )
    assert missing.status_code == 404
    # 对齐模型未就绪 → 409
    monkeypatch.setattr(forced_aligner, "aligner_ready", lambda directory=None: False)
    not_ready = client.post(
        "/api/script/align",
        headers=AUTH,
        json={"media_id": media_id, "lines": ["こんにちは"]},
    )
    assert not_ready.status_code == 409
    assert "Qwen3-ForcedAligner" in not_ready.json()["detail"]


def test_script_align_writes_session_history_and_qa_then_undo(
    client: TestClient, tmp_path: Path, monkeypatch
):
    media_id = _import_media(client, tmp_path)
    calls = []

    def fake_run(media_path, lines, cfg, *, on_progress=None, cancel_event=None):
        calls.append({"media": str(media_path), "lines": list(lines), "cfg": cfg})
        if on_progress:
            on_progress(0.5, "正在逐字精对齐…")
        return _fake_result()

    monkeypatch.setattr("core.script_align.run_script_alignment", fake_run)

    resp = client.post(
        "/api/script/align",
        headers=AUTH,
        json={
            "media_id": media_id,
            "lines": ["こんにちは", "さようなら", "読まれなかった台詞"],
            "preset": "dlsite",
            "engine": "whisper",
        },
    )
    assert resp.status_code == 201, resp.text
    created = resp.json()
    assert created["kind"] == "script-align"
    snap = _wait_job(client, created["id"])
    assert snap["status"] == "done", snap
    assert snap["result"]["cue_count"] == 2
    assert snap["result"]["label"] == "台本强制对齐（2 条）"
    assert snap["result"]["unmatched"] == 1
    assert snap["result"]["extra_speech"] == 1
    assert snap["result"]["qa_pending"] == 2
    assert calls and calls[0]["cfg"].preset == "dlsite"
    assert calls[0]["cfg"].anchor_segments is None

    # 会话字幕已原子写入（一步历史）
    cues_resp = client.get("/api/cues", headers=AUTH).json()
    assert cues_resp["count"] == 2
    assert [c["text"] for c in cues_resp["cues"]] == ["こんにちは", "さようなら"]
    assert cues_resp["review_source"]["kind"] == "script_align"
    history = client.get("/api/cues/history", headers=AUTH).json()
    labels = [it["label"] for it in history["items"]]
    assert labels[-1] == "台本强制对齐（2 条）"
    assert history["can_undo"] is True

    # 异常项进入 QA 队列（同时落盘，可被 /api/qa 读回）
    qa = client.get("/api/qa", headers=AUTH).json()
    kinds = [it["kind"] for it in qa["items"]]
    assert "unmatched" in kinds and "extra_speech" in kinds
    assert qa["phase"] == "done"
    unmatched = next(it for it in qa["items"] if it["kind"] == "unmatched")
    assert unmatched["text"] == "読まれなかった台詞"
    extra = next(it for it in qa["items"] if it["kind"] == "extra_speech")
    assert extra["start"] == 20.0 and extra["end"] == 22.5

    # 一步 ⌘Z 撤回
    undo = client.post("/api/cues/undo", headers=AUTH)
    assert undo.status_code == 200, undo.text
    after = client.get("/api/cues", headers=AUTH).json()
    assert after["count"] == 0

    # 收尾释放：对齐器 unload 与 idle.touch 被调用
    assert "whisper" in client.app.state._fake_idle.touched


def test_script_align_reuses_existing_cues_as_anchor(client: TestClient, tmp_path: Path, monkeypatch):
    media_id = _import_media(client, tmp_path)
    seeded = client.post(
        "/api/cues",
        headers=AUTH,
        json={
            "label": "导入基线",
            "cues": [
                {"start": 0.0, "end": 1.5, "text": "こんにちは"},
                {"start": 2.0, "end": 3.5, "text": "さようなら"},
            ],
        },
    )
    assert seeded.status_code == 200, seeded.text
    captured = {}

    def fake_run(media_path, lines, cfg, *, on_progress=None, cancel_event=None):
        captured["anchor"] = cfg.anchor_segments
        return _fake_result()

    monkeypatch.setattr("core.script_align.run_script_alignment", fake_run)
    resp = client.post(
        "/api/script/align",
        headers=AUTH,
        json={
            "media_id": media_id,
            "lines": ["こんにちは", "さようなら"],
            "reuse_existing_cues": True,
        },
    )
    assert resp.status_code == 201, resp.text
    snap = _wait_job(client, resp.json()["id"])
    assert snap["status"] == "done", snap
    assert captured["anchor"] == [
        {"start": 0.0, "end": 1.5, "text": "こんにちは"},
        {"start": 2.0, "end": 3.5, "text": "さようなら"},
    ]


def test_script_align_single_slot_conflict_returns_409(client: TestClient, tmp_path: Path, monkeypatch):
    media_id = _import_media(client, tmp_path)
    started = threading.Event()
    release = threading.Event()

    def blocking_run(media_path, lines, cfg, *, on_progress=None, cancel_event=None):
        started.set()
        release.wait(timeout=5.0)
        return _fake_result()

    monkeypatch.setattr("core.script_align.run_script_alignment", blocking_run)
    first = client.post(
        "/api/script/align",
        headers=AUTH,
        json={"media_id": media_id, "lines": ["こんにちは"]},
    )
    assert first.status_code == 201, first.text
    assert started.wait(timeout=5.0)
    try:
        second = client.post(
            "/api/script/align",
            headers=AUTH,
            json={"media_id": media_id, "lines": ["さようなら"]},
        )
        assert second.status_code == 409, second.text
        assert "已有任务在运行" in second.json()["detail"]
    finally:
        release.set()
    snap = _wait_job(client, first.json()["id"])
    assert snap["status"] == "done"


def test_script_align_preserves_original_line_no_duration_and_reuse_flag(
    client: TestClient, tmp_path: Path, monkeypatch
):
    media_id = _import_media(client, tmp_path)
    media_obj = client.app.state.media.get(media_id)
    media_obj.duration = 42.5
    captured = {}

    def fake_run(media_path, lines, cfg, *, on_progress=None, cancel_event=None):
        from core import script_align

        captured["lines"] = list(lines)
        captured["media_duration_s"] = cfg.media_duration_s
        return script_align.ScriptAlignResult(
            cues=[SubtitleCue(0.0, 2.0, "こんにちは")],
            unmatched_lines=[{"line_no": 5, "text": "読まれなかった台詞"}],
            extra_audio_spans=[],
            preset="standard",
            matched_lines=1,
            windows=1,
            elapsed_s=0.1,
        )

    monkeypatch.setattr("core.script_align.run_script_alignment", fake_run)
    resp = client.post(
        "/api/script/align",
        headers=AUTH,
        json={
            "media_id": media_id,
            "lines": [
                {"line_no": 2, "text": "こんにちは"},
                {"line_no": 5, "text": "読まれなかった台詞"},
            ],
            "reuse_existing_cues": True,
        },
    )
    assert resp.status_code == 201, resp.text
    snap = _wait_job(client, resp.json()["id"])
    assert snap["status"] == "done", snap
    assert snap["result"]["reused_existing_cues"] is False  # 会话无字幕，实际未复用
    assert captured["media_duration_s"] == 42.5
    assert captured["lines"] == [
        {"line_no": 2, "text": "こんにちは"},
        {"line_no": 5, "text": "読まれなかった台詞"},
    ]
    qa = client.get("/api/qa", headers=AUTH).json()
    unmatched = next(it for it in qa["items"] if it["kind"] == "unmatched")
    assert unmatched["id"] == "unmatched:line:5"
    assert unmatched["line_no"] == 5


def test_script_align_blocks_storage_prune_and_project_purge(
    client: TestClient, tmp_path: Path, monkeypatch
):
    media_id = _import_media(client, tmp_path)
    started = threading.Event()
    release = threading.Event()

    def blocking_run(media_path, lines, cfg, *, on_progress=None, cancel_event=None):
        started.set()
        release.wait(timeout=5.0)
        return _fake_result()

    monkeypatch.setattr("core.script_align.run_script_alignment", blocking_run)
    resp = client.post(
        "/api/script/align",
        headers=AUTH,
        json={"media_id": media_id, "lines": ["こんにちは"]},
    )
    assert resp.status_code == 201, resp.text
    assert started.wait(timeout=5.0)
    try:
        prune_resp = client.post(
            "/api/storage/prune",
            headers=AUTH,
            json={"key": "audio_cache"},
        )
        assert prune_resp.status_code == 409, prune_resp.text
        assert prune_resp.json()["code"] == "JOB_BUSY"

        purge_resp = client.post(
            "/api/projects/purge",
            headers=AUTH,
            json={"media_id": media_id},
        )
        assert purge_resp.status_code == 409, purge_resp.text
        assert purge_resp.json()["code"] == "JOB_BUSY"
    finally:
        release.set()
    _wait_job(client, resp.json()["id"])
