"""QA v2 服务端路由（triage / triage/adopt / final / glossary 缺译名）集成测试。"""

from __future__ import annotations

import json
from pathlib import Path

from fastapi.testclient import TestClient

from core import audit
from core.subtitles import SubtitleCue
from server.app import create_app
from server.config import ServerConfig
from server.sessions import TranslationTrack


def _make_app(tmp_path: Path, monkeypatch):
    monkeypatch.setattr(audit, "OUTPUT_DIR", tmp_path)
    cfg = ServerConfig(
        token="tok-qa-v2",
        port=0,
        output_dir=tmp_path,
    )
    app = create_app(cfg)
    client = TestClient(app)
    headers = {"Authorization": "Bearer tok-qa-v2", "X-KikuSub-Session": "default"}
    return app, client, headers


def _seed_media_session(app, client, headers, tmp_path: Path, name: str = "demo.wav") -> tuple[str, Path]:
    media_file = tmp_path / name
    media_file.write_bytes(b"RIFF0000WAVEfmt ")
    media_id = client.post("/api/media", headers=headers, json={"path": str(media_file)}).json()["id"]
    client.post("/api/session/bind", headers=headers, json={"media_id": media_id})
    sess = app.state.sessions.get("default")
    sess.media_id = media_id
    sess.media_path = str(media_file)
    sess.review_cues = [
        SubtitleCue(start=1.0, end=3.0, text="こんにちは"),
        SubtitleCue(start=10.0, end=12.0, text="ありがとう"),
    ]
    sess.review_source = {"kind": "transcribe", "name": name}
    return media_id, media_file


def _set_zh(sess, texts: list[str]) -> None:
    track = TranslationTrack(
        lang="zh-Hans",
        texts=texts,
        base=[c.text for c in sess.review_cues],
    )
    sess.set_translation(track, label="seed")


def test_triage_readonly_and_adopt_preserves_translations(tmp_path: Path, monkeypatch):
    app, client, headers = _make_app(tmp_path, monkeypatch)
    _mid, media_file = _seed_media_session(app, client, headers, tmp_path)
    sess = app.state.sessions.get("default")
    _set_zh(sess, ["你好", "谢谢"])

    qa_payload = audit.make_audit_payload(
        media_file.name,
        [
            {
                "id": "ensemble:5000:7000",
                "kind": "ensemble",
                "group": "miss",
                "start": 5.0,
                "end": 7.0,
                "dur": 2.0,
                "text": "今日はいい天気ですね",
                "cues": [{"start": 5.0, "end": 7.0, "text": "今日はいい天気ですね"}],
                "status": "pending",
            },
            {
                "id": "ensemble:8000:9000",
                "kind": "ensemble",
                "group": "miss",
                "start": 8.0,
                "end": 9.0,
                "dur": 1.0,
                "text": "はぁ…んっ…",
                "cues": [{"start": 8.0, "end": 9.0, "text": "はぁ…んっ…"}],
                "status": "pending",
            },
            {
                "id": "missed:20000:23000",
                "kind": "missed",
                "group": "miss",
                "start": 20.0,
                "end": 23.0,
                "dur": 3.0,
                "rms": 0.08,
                "status": "pending",
            },
        ],
        {},
        2,
    )
    audit.write_audit_payload(media_file, qa_payload)

    # 1. GET /api/qa/triage 严格只读
    r1 = client.get("/api/qa/triage", headers=headers)
    assert r1.status_code == 200
    body1 = r1.json()
    assert body1["version"] == 2
    assert body1["ready_for_translate"] is True
    assert body1["advisories"]["counts"]["ensemble_clean"] == 1
    assert body1["advisories"]["ensemble_noisy_count"] == 1
    assert body1["advisories"]["acoustic_gaps_total"] == 1
    assert len(sess.review_cues) == 2

    # 2. POST /api/qa/triage/adopt 原子采纳干净补漏并保留已有译文
    r2 = client.post("/api/qa/triage/adopt", json={"label": "auto"}, headers=headers)
    assert r2.status_code == 200
    body2 = r2.json()
    assert body2["auto_adopt"]["adopted"] == 1
    assert body2["auto_adopt"]["skipped_noisy"] == 1
    assert len(sess.review_cues) == 3
    tr = sess.translations["zh-Hans"]
    assert "你好" in tr.texts and "谢谢" in tr.texts
    assert sess.can_undo is True


def test_glossary_missing_target_and_final_endpoint(tmp_path: Path, monkeypatch):
    app, client, headers = _make_app(tmp_path, monkeypatch)
    _mid, media_file = _seed_media_session(app, client, headers, tmp_path)
    sess = app.state.sessions.get("default")
    _set_zh(sess, ["你好", "谢谢"])

    # 写入一个 pending 3.0s missed（高置信待核，未销项时阻塞 final）与一个纯 noisy_sfx ensemble（不阻塞）
    audit.write_audit_payload(
        media_file,
        audit.make_audit_payload(
            media_file.name,
            [
                {"id": "missed:20000:23000", "kind": "missed", "group": "miss", "start": 20.0, "end": 23.0, "dur": 3.0, "rms": 0.09, "status": "pending"},
                {"id": "ens:sfx", "kind": "ensemble", "group": "miss", "start": 25.0, "end": 26.5, "dur": 1.5, "text": "はぁ…んっ…", "status": "pending"},
            ],
            {},
            2,
        ),
    )
    rf_pending = client.get("/api/qa/final", headers=headers)
    assert rf_pending.status_code == 200
    assert rf_pending.json()["passed"] is False
    assert "pending_qa" in rf_pending.json()["blocking_reasons"]
    assert rf_pending.json()["checks"]["pending_qa"]["high_priority_gaps"] == 1
    assert rf_pending.json()["checks"]["pending_qa"]["ensemble_pending"] == 0
    assert rf_pending.json()["advisories"]["acoustic_gaps_total"] == 1

    # 销项后再次查询 /api/qa/final → passed is True
    rm = client.post(
        "/api/qa/batch",
        json={"action": "mark", "ids": ["missed:20000:23000"], "status": "skipped", "resolution": "not-speech"},
        headers=headers,
    )
    assert rm.status_code == 200
    rf_ok = client.get("/api/qa/final", headers=headers)
    assert rf_ok.status_code == 200
    assert rf_ok.json()["passed"] is True
    assert rf_ok.json()["advisories"]["acoustic_gaps_total"] == 0

    # 写入缺 target 词条 → /api/glossary 真实返回 missing_target_count & /api/qa/final 真实拦截
    rg_save = client.post(
        "/api/glossary",
        json={"entities": [{"canonical": "栞那", "target": "", "aliases": []}]},
        headers=headers,
    )
    assert rg_save.status_code == 200
    assert rg_save.json()["missing_target_count"] == 1
    assert rg_save.json()["missing_target_canonicals"] == ["栞那"]

    rf_blk = client.get("/api/qa/final", headers=headers)
    assert rf_blk.status_code == 200
    assert rf_blk.json()["passed"] is False
    assert "glossary" in rf_blk.json()["blocking_reasons"]

    # 敏感模式下 /api/glossary 仅省略 missing_target_canonicals，保留 entities/entries
    sess.mode = "sensitive"
    rg_sens = client.get("/api/glossary", headers=headers)
    assert rg_sens.status_code == 200
    assert rg_sens.json()["missing_target_count"] == 1
    assert "missing_target_canonicals" not in rg_sens.json()
    assert len(rg_sens.json()["entities"]) == 1
    assert "entries" in rg_sens.json()

    # 既有 GET /api/qa 契约零回归
    r_qa = client.get("/api/qa", headers=headers)
    assert r_qa.status_code == 200
    for key in ("phase", "engine", "scanned", "transcribed_at", "items", "counts"):
        assert key in r_qa.json()
