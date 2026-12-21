"""双引擎未覆盖高能 missed_spans 贯通与 apply-range 自动消项测试。"""

from __future__ import annotations

import json
from types import SimpleNamespace

from fastapi.testclient import TestClient

from core.audit import make_audit_payload, merge_uncovered_missed_items, write_audit_payload
from core.subtitles import SubtitleCue
from server import app as server_app
from server.config import ServerConfig
from server.job_runners import transcribe_runner


def test_merge_uncovered_missed_items_filters_properly():
    cues = [
        SubtitleCue(start=1.0, end=4.0, text="既にある字幕", id="c1"),
    ]
    existing = [
        {
            "id": "ensemble:10000:12000",
            "kind": "ensemble",
            "group": "miss",
            "start": 10.0,
            "end": 12.0,
            "dur": 2.0,
            "status": "pending",
        },
        {
            "id": "coverage:20000:22000",
            "kind": "coverage",
            "group": "miss",
            "start": 20.0,
            "end": 22.0,
            "dur": 2.0,
            "status": "pending",
        },
    ]
    spans = [
        # 短于 min_dur → 滤掉
        {"start": 5.0, "end": 5.7, "dur": 0.7, "rms": 0.08, "peak": 0.4},
        # 低音量静音 → 滤掉
        {"start": 6.0, "end": 8.0, "dur": 2.0, "rms": 0.01, "peak": 0.05},
        # 已被主稿覆盖 (>= 30%) → 滤掉
        {"start": 2.0, "end": 5.0, "dur": 3.0, "rms": 0.06, "peak": 0.3},
        # 已被 ensemble 覆盖 (±0.5s) → 滤掉
        {"start": 12.3, "end": 14.0, "dur": 1.7, "rms": 0.06, "peak": 0.3},
        # 已被 coverage 覆盖 (±0.5s) → 滤掉
        {"start": 18.0, "end": 19.6, "dur": 1.6, "rms": 0.06, "peak": 0.3},
        # 高能未覆盖 (rms) → 入队
        {"start": 30.0, "end": 32.5, "dur": 2.5, "rms": 0.04, "peak": 0.2},
        # 无 rms 老数据回退 peak >= 0.15 → 入队
        {"start": 40.0, "end": 41.5, "dur": 1.5, "peak": 0.22},
        # 无 rms 老数据 peak < 0.15 → 滤掉
        {"start": 45.0, "end": 46.5, "dur": 1.5, "peak": 0.10},
    ]
    merged = merge_uncovered_missed_items(existing, spans, cues)
    missed = [it for it in merged if it["kind"] == "missed"]
    assert len(missed) == 2
    assert missed[0]["start"] == 30.0
    assert missed[0]["group"] == "miss"
    assert missed[0]["rule"] == "high_energy_gap"
    assert missed[0]["status"] == "pending"
    assert missed[1]["start"] == 40.0


def test_run_dual_merges_missed_when_b_cues_empty(tmp_path, monkeypatch):
    """result_b.cues 为空但 result_b.missed_spans 非空时，仍应把高能空档并入 qa.json。"""
    import core.memory as mem_mod
    import core.audit as audit_mod

    monkeypatch.setattr(mem_mod, "dual_memory_error", lambda: "")
    monkeypatch.setattr(mem_mod, "available_ram_gb", lambda: 16.0)
    monkeypatch.setattr(audit_mod, "OUTPUT_DIR", tmp_path)

    media_path = tmp_path / "demo.wav"
    media_path.write_bytes(b"RIFF")

    base_payload = make_audit_payload(
        "demo.wav",
        [],
        {},
        latest_cue_count=1,
        engine="qwen",
        phase="done",
    )

    class _FakeResult:
        def __init__(self, cues, missed_spans=None, audit_payload=""):
            self.cues = cues
            self.missed_spans = missed_spans or []
            self.interrupted = False
            self._audit_payload = audit_payload

        def to_dict(self):
            return {
                "cues": [{"start": c.start, "end": c.end, "text": c.text} for c in self.cues],
                "audit_payload": self._audit_payload,
                "report": {"sections": [], "quality": {}},
            }

    calls = {"n": 0}

    def _fake_runner(req, on_progress=None, cancel_event=None, output_dir=None):
        calls["n"] += 1
        if calls["n"] == 1:
            return _FakeResult([SubtitleCue(0.0, 2.0, "主稿一句", id="a1")], [], base_payload)
        return _FakeResult(
            [],
            [{"start": 10.0, "end": 12.0, "dur": 2.0, "rms": 0.05, "peak": 0.3}],
            "",
        )

    class _FakeIdle:
        def hold(self, *a, **k):
            class _Ctx:
                def __enter__(self_inner):
                    return None

                def __exit__(self_inner, *exc):
                    return False

            return _Ctx()

        def touch(self, *a, **k):
            pass

    class _FakeRegistry:
        def finish(self, *a, **k):
            pass

    import threading

    qa_saved: list[str] = []

    mpath_str = str(media_path)

    class _FakeSession:
        id = "s1"
        media_path = mpath_str
        lock = threading.RLock()
        review_cues = [SubtitleCue(0.0, 2.0, "主稿一句", id="a1")]
        review_source = {"kind": "transcription"}
        qa_payload = base_payload
        latest_cues = []
        updated_at = 0.0

        def set_qa_payload(self, val, bump=False):
            self.qa_payload = val
            qa_saved.append(val)

        def replace_review(self, cues, **k):
            self.review_cues = list(cues)

        def note_activity(self, **k):
            pass

    job = SimpleNamespace(
        id="j1",
        kind="dual",
        status="queued",
        started_at=0.0,
        ratio=0.0,
        percent=0,
        stage="",
        result=None,
        token=threading.Event(),
        snapshot=lambda: {},
    )
    mgr = SimpleNamespace(
        _runner=_fake_runner,
        _output_dir=tmp_path,
        _idle=_FakeIdle(),
        _registry=_FakeRegistry(),
        _emit=lambda *a, **k: None,
        _progress=lambda *a, **k: None,
        _finish=lambda j, status, error="": setattr(j, "status", status),
    )
    req_a = SimpleNamespace(
        media_id="m1",
        engine_key="qwen",
        media_path=str(media_path),
        export_dir=tmp_path,
        start_s=None,
        end_s=None,
        write_audit=True,
    )
    req_b = SimpleNamespace(
        engine_key="whisper",
        media_path=str(media_path),
        export_dir=tmp_path,
        start_s=None,
        end_s=None,
        alt_review=True,
        write_audit=False,
    )
    sess = _FakeSession()
    transcribe_runner.run_dual(mgr, job, req_a, req_b, session=sess, apply="replace")

    assert job.status == "done"
    assert job.result.get("high_energy_missed_added") == 1
    assert qa_saved
    parsed = json.loads(qa_saved[-1])
    missed = [it for it in parsed["items"] if it["kind"] == "missed"]
    assert len(missed) == 1
    assert missed[0]["rule"] == "high_energy_gap"


def test_apply_range_reconciles_missed_and_keeps_dropped(tmp_path, monkeypatch):
    """apply-range 采纳急救字幕后应消项 missed 为 done，且不误伤 dropped/suspect。"""
    import core.audit as audit_mod

    monkeypatch.setattr(audit_mod, "OUTPUT_DIR", tmp_path)
    media_path = tmp_path / "ep01.wav"
    media_path.write_bytes(b"RIFF" + b"\x00" * 32)

    cfg = ServerConfig(
        output_dir=tmp_path,
        token="tok",
        settings_path=tmp_path / "settings.json",
    )
    app = server_app.create_app(cfg)
    client = TestClient(app)
    headers = {"Authorization": "Bearer tok"}

    session = app.state.sessions.get(None)
    headers["X-KikuSub-Session"] = session.id
    info = app.state.media.register(media_path)
    session.media_id = info.id
    session.media_path = str(media_path)
    session.media_key = "k_ep01"
    session.review_source = {"kind": "transcription"}
    session.replace_review(
        [
            SubtitleCue(0.0, 2.0, "最初", id="c1"),
            SubtitleCue(10.0, 12.0, "最後", id="c2"),
        ],
        label="seed",
    )
    qa_text = make_audit_payload(
        media_path.name,
        [
            {
                "id": "missed:5000:7000",
                "kind": "missed",
                "group": "miss",
                "start": 5.0,
                "end": 7.0,
                "dur": 2.0,
                "status": "pending",
                "resolution": "",
                "text": "高音量空档",
            },
            {
                "id": "dropped:5200:6800",
                "kind": "dropped",
                "group": "low",
                "start": 5.2,
                "end": 6.8,
                "dur": 1.6,
                "status": "pending",
                "resolution": "",
                "text": "幻觉句",
            },
        ],
        {},
        latest_cue_count=2,
        engine="qwen",
        phase="done",
    )
    write_audit_payload(media_path, qa_text)
    session.set_qa_payload(qa_text)

    resp = client.post(
        "/api/cues/apply-range",
        headers=headers,
        json={
            "start": 4.8,
            "end": 7.2,
            "cues": [{"start": 5.0, "end": 7.0, "text": "急救补回"}],
            "label": "rescue adopt",
        },
    )
    assert resp.status_code == 200
    body = resp.json()
    assert body["qa_synced"] is True

    qa_parsed = json.loads(session.qa_payload)
    by_id = {it["id"]: it for it in qa_parsed["items"]}
    assert by_id["missed:5000:7000"]["status"] == "done"
    assert by_id["dropped:5200:6800"]["status"] == "pending"


def test_insert_cue_reconciles_overlapping_missed_qa(tmp_path, monkeypatch):
    """POST /api/cues/{index}/insert 手工补条后应返回 qa_synced=True 并消项重叠 missed。"""
    import core.audit as audit_mod

    monkeypatch.setattr(audit_mod, "OUTPUT_DIR", tmp_path)
    media_path = tmp_path / "ep02.wav"
    media_path.write_bytes(b"RIFF" + b"\x00" * 32)

    cfg = ServerConfig(
        output_dir=tmp_path,
        token="tok",
        settings_path=tmp_path / "settings.json",
    )
    app = server_app.create_app(cfg)
    client = TestClient(app)
    session = app.state.sessions.get(None)
    headers = {"Authorization": "Bearer tok", "X-KikuSub-Session": session.id}
    info = app.state.media.register(media_path)
    session.media_id = info.id
    session.media_path = str(media_path)
    session.media_key = "k_ep02"
    session.review_source = {"kind": "transcription"}
    session.replace_review(
        [
            SubtitleCue(0.0, 2.0, "最初", id="c1"),
            SubtitleCue(10.0, 12.0, "最後", id="c2"),
        ],
        label="seed",
    )
    qa_text = make_audit_payload(
        media_path.name,
        [
            {
                "id": "missed:5000:7000",
                "kind": "missed",
                "group": "miss",
                "start": 5.0,
                "end": 7.0,
                "dur": 2.0,
                "status": "pending",
                "resolution": "",
                "text": "高音量空档",
            },
            {
                "id": "dropped:5200:6800",
                "kind": "dropped",
                "group": "low",
                "start": 5.2,
                "end": 6.8,
                "dur": 1.6,
                "status": "pending",
                "resolution": "",
                "text": "幻觉句",
            },
        ],
        {},
        latest_cue_count=2,
        engine="qwen",
        phase="done",
    )
    write_audit_payload(media_path, qa_text)
    session.set_qa_payload(qa_text)

    resp = client.post(
        "/api/cues/1/insert",
        headers=headers,
        json={"index": 1, "start": 5.0, "end": 7.0, "text": "手工补回", "label": "manual insert"},
    )
    assert resp.status_code == 200
    body = resp.json()
    assert body["qa_synced"] is True

    qa_parsed = json.loads(session.qa_payload)
    by_id = {it["id"]: it for it in qa_parsed["items"]}
    assert by_id["missed:5000:7000"]["status"] == "done"
    assert by_id["dropped:5200:6800"]["status"] == "pending"
