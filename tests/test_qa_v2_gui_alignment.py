"""QA v2 同源过滤内核、/api/qa?mode=v2、章节覆盖率、scan-gaps 与 garble/dismiss 联动单测。"""

from __future__ import annotations

from pathlib import Path

import pytest

pytest.importorskip("fastapi")

from fastapi.testclient import TestClient  # noqa: E402

from core import audit  # noqa: E402
from core.audit import make_audit_payload, write_audit_payload  # noqa: E402
from server.app import create_app  # noqa: E402
from server.config import ServerConfig  # noqa: E402

TOKEN = "qa-v2-align-token"
AUTH = {"Authorization": f"Bearer {TOKEN}"}


def _build_env(tmp_path: Path, monkeypatch):
    monkeypatch.setattr(audit, "OUTPUT_DIR", tmp_path, raising=False)
    app = create_app(ServerConfig(token=TOKEN, output_dir=tmp_path))
    client = TestClient(app)

    media = tmp_path / "ep01.mkv"
    media.write_bytes(b"x")
    media_id = client.post("/api/media", headers=AUTH, json={"path": str(media)}).json()["id"]
    client.post("/api/session/bind", headers=AUTH, json={"media_id": media_id})
    return app, client, media, media_id


def _active_session(app):
    return app.state.sessions._sessions[app.state.sessions.active_project_id]


def test_mode_v2_matches_final_report_pending_qa_and_keeps_done(tmp_path: Path, monkeypatch):
    _, client, media, _ = _build_env(tmp_path, monkeypatch)

    # 铺两条字幕：一条覆盖 coverage_covered，一条带跨边界覆盖 chapter2 边界
    cues = [
        {"start": 10.0, "end": 12.0, "text": "今日はいい天気ですね"},
        {"start": 59.0, "end": 62.0, "text": "次の章の始まりです"},
    ]
    r = client.post("/api/cues", headers=AUTH, json={"cues": cues, "label": "seed"})
    assert r.status_code == 200, r.text

    items: list[dict] = []
    # 16 条短促低能 missed（应被 mode=v2 过滤）
    for i in range(16):
        s = 200.0 + i * 3.0
        items.append(
            {
                "id": f"missed:low:{i}",
                "kind": "missed",
                "start": s,
                "end": s + 0.8,
                "dur": 0.8,
                "peak": 0.08,
                "rms": 0.02,
                "text": "",
                "cues": [],
            }
        )
    # 1 条高置信 missed
    items.append(
        {
            "id": "missed:high:1",
            "kind": "missed",
            "start": 20.0,
            "end": 22.4,
            "dur": 2.4,
            "peak": 0.35,
            "rms": 0.12,
            "text": "",
            "cues": [],
        }
    )
    # 1 条与该高置信 missed 重叠 >=50% 的 coverage（验证去重）
    items.append(
        {
            "id": "coverage:dup:1",
            "kind": "coverage",
            "start": 20.2,
            "end": 22.2,
            "dur": 2.0,
            "peak": 0.28,
            "rms": 0.09,
            "text": "",
            "cues": [],
        }
    )
    # 1 条独立 coverage
    items.append(
        {
            "id": "coverage:indep:1",
            "kind": "coverage",
            "start": 80.0,
            "end": 82.0,
            "dur": 2.0,
            "peak": 0.20,
            "rms": 0.08,
            "text": "",
            "cues": [],
        }
    )
    # 1 条已被字幕覆盖 >=30% 的 coverage（跨 chapter 边界 60.0s）
    items.append(
        {
            "id": "coverage:covered:1",
            "kind": "coverage",
            "start": 60.0,
            "end": 62.0,
            "dur": 2.0,
            "peak": 0.25,
            "rms": 0.10,
            "text": "",
            "cues": [],
        }
    )
    # 1 条 clean ensemble
    items.append(
        {
            "id": "ensemble:clean:1",
            "kind": "ensemble",
            "start": 30.0,
            "end": 32.0,
            "dur": 2.0,
            "text": "ちゃんと聞こえているよ",
            "cues": [{"start": 30.0, "end": 32.0, "text": "ちゃんと聞こえているよ"}],
        }
    )
    # 1 条 noisy ensemble（4+ 假名连复）
    items.append(
        {
            "id": "ensemble:noisy:1",
            "kind": "ensemble",
            "start": 40.0,
            "end": 42.0,
            "dur": 2.0,
            "text": "あああああああああ",
            "cues": [{"start": 40.0, "end": 42.0, "text": "あああああああああ"}],
        }
    )
    # dropped / suspect / nonverbal 各 1 条
    items.append(
        {
            "id": "dropped:1",
            "kind": "dropped",
            "start": 45.0,
            "end": 46.0,
            "dur": 1.0,
            "text": "ん",
            "cues": [{"start": 45.0, "end": 46.0, "text": "ん"}],
        }
    )
    items.append(
        {
            "id": "suspect:1",
            "kind": "suspect",
            "start": 48.0,
            "end": 49.0,
            "dur": 1.0,
            "text": "あっ",
            "cues": [{"start": 48.0, "end": 49.0, "text": "あっ"}],
        }
    )
    items.append(
        {
            "id": "nonverbal:1",
            "kind": "nonverbal",
            "start": 50.0,
            "end": 51.0,
            "dur": 1.0,
            "text": "ふぅ",
            "cues": [{"start": 50.0, "end": 51.0, "text": "ふぅ"}],
        }
    )
    # 1 条已标 done（仅通过 statuses 映射，item 本身未写 status）的 coverage
    items.append(
        {
            "id": "coverage:done:1",
            "kind": "coverage",
            "start": 90.0,
            "end": 92.0,
            "dur": 2.0,
            "peak": 0.22,
            "rms": 0.08,
            "text": "",
            "cues": [],
        }
    )

    statuses = {
        "coverage:done:1": {"status": "done", "resolution": "filled"},
    }
    payload = make_audit_payload(
        "ep01.mkv",
        items,
        statuses,
        len(cues),
        0,
        engine="whisper",
        phase="done",
        scanned={"segments": 20, "cues": len(cues)},
    )
    write_audit_payload(str(media), payload)

    raw_resp = client.get("/api/qa?mode=raw", headers=AUTH)
    assert raw_resp.status_code == 200
    raw_data = raw_resp.json()
    assert len(raw_data["items"]) == len(items)

    v2_resp = client.get("/api/qa?mode=v2", headers=AUTH)
    assert v2_resp.status_code == 200
    v2_data = v2_resp.json()
    assert v2_data["filter_mode"] == "v2"
    assert v2_data["filtered_out_count"] > 0

    final_resp = client.get("/api/qa/final?source_only=true", headers=AUTH)
    assert final_resp.status_code == 200
    final_data = final_resp.json()

    # 严格相等：missed:high:1/coverage:dup:1 去重后 1 + coverage:indep:1 + ensemble:clean:1 = 3
    assert v2_data["counts"]["pending"] == 3
    assert v2_data["counts"]["pending"] == final_data["checks"]["pending_qa"]["total"]
    # include_done=True 保留已标 done 项，且状态从 statuses 同步
    assert v2_data["counts"]["done"] == 1
    assert any(it["id"] == "coverage:done:1" and it["status"] == "done" for it in v2_data["items"])

    # 章节切片：在 scope 切片之前过滤，counts_all / total_all 仍为 v2 口径，且跨边界字幕仍剔除 coverage:covered:1
    scoped = client.get("/api/qa?mode=v2&start=60&end=120", headers=AUTH).json()
    assert scoped["counts_all"]["pending"] == 3
    assert scoped["total_all"] == len(v2_data["items"])
    assert [it["id"] for it in scoped["items"] if it["status"] == "pending"] == ["coverage:indep:1"]


def test_chapters_coverage_uses_qa_v2_and_respects_detached_draft(tmp_path: Path, monkeypatch):
    app, client, media, _ = _build_env(tmp_path, monkeypatch)

    client.post(
        "/api/chapters",
        headers=AUTH,
        json={
            "marks": [
                {"id": "ch1", "start": 0.0, "end": 60.0, "title": "Ch1"},
                {"id": "ch2", "start": 60.0, "end": 120.0, "title": "Ch2"},
            ],
            "label": "chapters",
        },
    )

    items = [
        {"id": "m_low", "kind": "missed", "start": 10.0, "end": 10.8, "dur": 0.8, "peak": 0.05},
        {"id": "m_high", "kind": "missed", "start": 20.0, "end": 22.5, "dur": 2.5, "peak": 0.35},
        {"id": "d_1", "kind": "dropped", "start": 30.0, "end": 31.0, "dur": 1.0, "text": "ん"},
        {"id": "cov_done", "kind": "coverage", "start": 70.0, "end": 72.0, "dur": 2.0, "peak": 0.2},
    ]
    statuses = {"cov_done": "done"}
    write_audit_payload(
        str(media),
        make_audit_payload("ep01.mkv", items, statuses, 0, 0, engine="whisper", phase="done"),
    )
    _active_session(app).qa_payload = ""

    ch_data = client.get("/api/chapters", headers=AUTH).json()
    by_title = {c["title"]: c for c in ch_data["chapters"]}
    assert by_title["Ch1"]["coverage"]["qa_pending"] == 1
    assert by_title["Ch2"]["coverage"]["qa_pending"] == 0

    # detached draft 态下应归零
    sess = _active_session(app)
    sess.review_source = {"kind": "draft", "name": "tmp.srt"}
    ch_detached = client.get("/api/chapters", headers=AUTH).json()
    assert all(c["coverage"]["qa_pending"] == 0 for c in ch_detached["chapters"])


def test_garble_dismiss_bumps_qa_rev(tmp_path: Path, monkeypatch):
    app, client, _, _ = _build_env(tmp_path, monkeypatch)
    sess = _active_session(app)
    client.post(
        "/api/cues",
        headers=AUTH,
        json={"cues": [{"start": 1.0, "end": 2.0, "text": "さみみみみみ"}], "label": "seed"},
    )
    before_rev = sess.qa_rev
    resp = client.post("/api/qa/garble/dismiss", headers=AUTH, json={"cue_indices": [1]})
    assert resp.status_code == 200, resp.text
    assert resp.json()["ok"] is True
    assert sess.qa_rev > before_rev

    # 重复放行相同 id 不再无意义 bump
    rev_after = sess.qa_rev
    resp2 = client.post("/api/qa/garble/dismiss", headers=AUTH, json={"cue_indices": [1]})
    assert resp2.status_code == 200
    assert sess.qa_rev == rev_after


def test_evidence_gaps_excludes_noisy_and_covered_ensemble(tmp_path: Path, monkeypatch):
    import numpy as np

    app, client, media, _ = _build_env(tmp_path, monkeypatch)
    fake_wav = tmp_path / "ep01_16k.wav"
    fake_wav.write_bytes(b"RIFF")
    monkeypatch.setattr(
        "server.routes_evidence._media_or_409",
        lambda _req, _sess: (str(media), 120.0),
    )
    monkeypatch.setattr(
        "server.routes_evidence.audio_cache.ensure_wav",
        lambda _media, loudnorm=False: str(fake_wav),
    )
    monkeypatch.setattr(
        "server.routes_evidence.coverage.read_mono_16k_window",
        lambda _wav, s0, s1: (np.zeros(max(1, int((s1 - s0) * 16000)), dtype=np.float32), s0),
    )
    client.post(
        "/api/cues",
        headers=AUTH,
        json={"cues": [{"start": 10.0, "end": 12.0, "text": "ここは字幕あり"}], "label": "seed"},
    )
    items = [
        # 已被字幕覆盖的 clean ensemble
        {
            "id": "ens:covered",
            "kind": "ensemble",
            "start": 10.0,
            "end": 12.0,
            "dur": 2.0,
            "text": "ここは字幕あり",
            "cues": [{"start": 10.0, "end": 12.0, "text": "ここは字幕あり"}],
        },
        # noisy ensemble
        {
            "id": "ens:noisy",
            "kind": "ensemble",
            "start": 20.0,
            "end": 22.0,
            "dur": 2.0,
            "text": "あああああああああ",
            "cues": [{"start": 20.0, "end": 22.0, "text": "あああああああああ"}],
        },
        # 有效的 clean ensemble
        {
            "id": "ens:valid",
            "kind": "ensemble",
            "start": 30.0,
            "end": 32.0,
            "dur": 2.0,
            "text": "ちゃんと聞こえているよ",
            "cues": [{"start": 30.0, "end": 32.0, "text": "ちゃんと聞こえているよ"}],
        },
    ]
    write_audit_payload(
        str(media),
        make_audit_payload("ep01.mkv", items, {}, 1, 0, engine="whisper", phase="done"),
    )
    # 清除 POST /api/cues 时缓存的空 qa_payload，使其从磁盘读取刚写入的 .qa.json
    _active_session(app).qa_payload = ""

    resp = client.get("/api/evidence/gaps?all_scopes=true", headers=AUTH)
    assert resp.status_code == 200, resp.text
    assert resp.json()["pending_ensemble_count"] == 1
