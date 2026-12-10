"""Phase 1 回归：章节富化、active_scope 锁、local-llm 章节作用域与防误覆硬护栏。"""

from __future__ import annotations

import json
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from core import ai_client, ai_local_model
from core.chapters import ChapterMark
from core.subtitles import SubtitleCue
from server.app import create_app
from server.config import ServerConfig
from server.sessions import TranslationTrack

AUTH = {"Authorization": "Bearer test-token"}


def _envelope(body_json: str, *, in_tok: int = 120, out_tok: int = 40) -> str:
    return json.dumps(
        {
            "model": "qwen3-vl-8b-instruct",
            "choices": [{"message": {"content": body_json}, "finish_reason": "stop"}],
            "usage": {
                "prompt_tokens": in_tok,
                "completion_tokens": out_tok,
                "total_tokens": in_tok + out_tok,
            },
        },
        ensure_ascii=False,
    )


@pytest.fixture
def chapter_client(tmp_path: Path, monkeypatch):
    settings_path = tmp_path / "settings.json"
    settings_path.write_text(
        json.dumps(
            {
                "ai_arbitrate_base_url": "http://127.0.0.1:1234/v1",
                "ai_arbitrate_model": "qwen3-vl-8b-instruct",
            }
        ),
        encoding="utf-8",
    )
    app = create_app(
        ServerConfig(
            token="test-token",
            output_dir=tmp_path,
            settings_path=settings_path,
        )
    )
    media = tmp_path / "DASS-657-U.mp4"
    media.write_bytes(b"fake-video")
    client = TestClient(app)

    session = app.state.sessions.get(None)
    session.media_path = str(media)
    session.media_id = "m1"
    session.sync_chapters(media_path=str(media), output_dir=tmp_path, duration=9000.0)
    session.set_chapters(
        [
            ChapterMark(id="ch-1", start=4854.0, end=6638.0, title="章节一"),
            ChapterMark(id="ch-2", start=6652.0, end=8322.0, title="章节二"),
        ],
        label="设置双章",
        duration=9000.0,
    )

    # 章节一 291 条（4854–6638s）已全部翻译，章节二 385 条（6652–8322s）尚未翻译
    cues: list[SubtitleCue] = []
    tr_texts: list[str] = []
    tr_base: list[str] = []
    for i in range(291):
        s = 4855.0 + i * 5.0
        txt = f"CH1_SRC_{i + 1}"
        cues.append(SubtitleCue(s, s + 2.0, txt))
        tr_texts.append(f"第一章译文_{i + 1}")
        tr_base.append(txt)
    for i in range(385):
        s = 6653.0 + i * 4.0
        txt = f"CH2_SRC_{i + 1}"
        cues.append(SubtitleCue(s, s + 2.0, txt))
        tr_texts.append("")
        tr_base.append("")

    session.replace_review(cues, label="双章字幕", record=False)
    session.set_translation(
        TranslationTrack(lang="zh-Hans", texts=tr_texts, base=tr_base, entry="local-batch"),
        label="第一章已译",
    )

    monkeypatch.setattr(
        ai_local_model,
        "status",
        lambda url, model="": {
            "available": True,
            "loaded": True,
            "model": model or "qwen3-vl-8b-instruct",
            "context_length": 4096,
            "max_context_length": 32768,
            "vision": True,
        },
    )
    return client, app, session, tmp_path


def test_chapters_enriched_with_tc_and_coverage(chapter_client):
    client, _app, session, _tmp = chapter_client
    resp = client.get("/api/chapters", headers={**AUTH, "X-Kikusub-Session": session.id})
    assert resp.status_code == 200
    data = resp.json()
    marks = data["marks"]
    assert len(marks) == 2

    m1, m2 = marks[0], marks[1]
    assert m1["start_tc"] == "01:20:54"
    assert m1["end_tc"] == "01:50:38"
    assert m1["range_tc"] == "01:20:54–01:50:38"
    assert m1["coverage"]["cue_from"] == 1
    assert m1["coverage"]["cue_to"] == 291
    assert m1["coverage"]["cue_count"] == 291
    assert m1["coverage"]["translated_count"] == 291
    assert m1["coverage"]["missing_count"] == 0

    assert m2["start_tc"] == "01:50:52"
    assert m2["end_tc"] == "02:18:42"
    assert m2["coverage"]["cue_from"] == 292
    assert m2["coverage"]["cue_to"] == 676
    assert m2["coverage"]["cue_count"] == 385
    assert m2["coverage"]["translated_count"] == 0
    assert m2["coverage"]["missing_count"] == 385


def test_guardrails_block_unscoped_overwrite_and_allow_chapter_scope(chapter_client, monkeypatch):
    client, _app, session, _tmp = chapter_client
    headers = {**AUTH, "X-Kikusub-Session": session.id}

    # 1. 裸调 translate（既无 chapter/from，又无 only_missing）必须被 409 拦截
    monkeypatch.setattr(
        ai_client,
        "_post_cancelable",
        lambda *_a, **_kw: (_ for _ in ()).throw(AssertionError("should be blocked by 409 before calling LLM")),
    )
    r_tr_block = client.post(
        "/api/ai/local-batch",
        headers=headers,
        json={"kind": "translate", "dst_lang": "zh-Hans", "auto_apply": True},
    )
    assert r_tr_block.status_code == 409
    assert "291 条有效译文" in r_tr_block.json()["detail"]
    assert "385 条待译" in r_tr_block.json()["detail"]

    # 2. 裸调 polish（未限定范围、跨越多章且章节一已译完）必须被 409 拦截
    r_pol_block = client.post(
        "/api/ai/local-batch",
        headers=headers,
        json={"kind": "polish", "auto_apply": True},
    )
    assert r_pol_block.status_code == 409
    assert "章节一" in r_pol_block.json()["detail"]

    # 3. 传 chapter="章节二" 执行 polish：只送 #292–#676（385 条），章节一 291 条零改动
    polish_seen: list[int] = []

    def fake_polish_post(_url, payload, _cfg, **_kw):
        req = json.loads(payload["messages"][1]["content"].split("\n\n")[0])
        items = req["items"]
        polish_seen.extend(it["i"] for it in items)
        rows = [{"i": it["i"], "t": it["text"] + ("！" if idx == 0 else ""), "n": "补标点" if idx == 0 else ""} for idx, it in enumerate(items)]
        return 200, _envelope(json.dumps({"items": rows}, ensure_ascii=False))

    monkeypatch.setattr(ai_client, "_post_cancelable", fake_polish_post)
    r_pol_ch2 = client.post(
        "/api/ai/local-batch",
        headers=headers,
        json={"kind": "polish", "chapter": "章节二", "batch_size": 100, "auto_apply": True},
    )
    assert r_pol_ch2.status_code == 200, r_pol_ch2.text
    d_pol = r_pol_ch2.json()
    assert d_pol["range"] == {"from": 292, "to": 676}
    assert d_pol["scope"]["label"] == "章节二"
    assert min(polish_seen) == 292 and max(polish_seen) == 676
    assert len(polish_seen) == 385
    # 章节一原文完全 untouched
    assert all(session.review_cues[i].text == f"CH1_SRC_{i + 1}" for i in range(291))
    # 章节一译文没有任何一条变成 stale
    tr = session.translations["zh-Hans"]
    assert all(tr.base[i] == session.review_cues[i].text for i in range(291))

    # 4. 传 chapter="章节二" 执行 translate：只送 #292–#676（385 条），章节一译文逐字节不动
    trans_seen: list[int] = []

    def fake_trans_post(_url, payload, _cfg, **_kw):
        req = json.loads(payload["messages"][1]["content"].split("\n\n")[0])
        items = req["items"]
        trans_seen.extend(it["i"] for it in items)
        rows = [{"i": it["i"], "t": f"第二章译_{it['i']}"} for it in items]
        return 200, _envelope(json.dumps({"items": rows}, ensure_ascii=False))

    monkeypatch.setattr(ai_client, "_post_cancelable", fake_trans_post)
    r_tr_ch2 = client.post(
        "/api/ai/local-batch",
        headers=headers,
        json={"kind": "translate", "dst_lang": "zh-Hans", "chapter": "章节二", "batch_size": 100, "auto_apply": True},
    )
    assert r_tr_ch2.status_code == 200, r_tr_ch2.text
    d_tr = r_tr_ch2.json()
    assert d_tr["range"] == {"from": 292, "to": 676}
    assert d_tr["applied_changed"] == 385
    assert min(trans_seen) == 292 and max(trans_seen) == 676
    assert len(trans_seen) == 385
    assert all(session.translations["zh-Hans"].texts[i] == f"第一章译文_{i + 1}" for i in range(291))
    assert session.translations["zh-Hans"].texts[291] == "第二章译_292"


def test_active_scope_lock_auto_focuses_and_blocks_cross_scope_arbitrate(chapter_client, monkeypatch):
    client, _app, session, _tmp = chapter_client
    headers = {**AUTH, "X-Kikusub-Session": session.id}

    # 锁定 active_scope 到章节二
    r_set = client.put("/api/workspace/scope", headers=headers, json={"chapter": "章节二"})
    assert r_set.status_code == 200, r_set.text
    sc = r_set.json()["active_scope"]
    assert sc["kind"] == "chapter"
    assert sc["label"] == "章节二"
    assert sc["cue_from"] == 292 and sc["cue_to"] == 676

    # status 透出 active_scope
    st = client.get("/api/workspace/status", headers=headers).json()
    assert st["active_scope"]["label"] == "章节二"

    # arbitrate 传入章节一的 #11 必须被 active_scope 409 拦截
    r_arb_block = client.post(
        "/api/ai/local-batch",
        headers=headers,
        json={"kind": "arbitrate", "indices": [11, 295]},
    )
    assert r_arb_block.status_code == 409
    assert "章节二" in r_arb_block.json()["detail"]

    # 不传 chapter 的裸 anomaly_scan 自动继承 active_scope，只扫 #292–#676
    seen_anom: list[int] = []

    def fake_anom(_url, payload, _cfg, **_kw):
        req = json.loads(payload["messages"][1]["content"].split("\n\n")[0])
        seen_anom.extend(it["i"] for it in req["items"])
        return 200, _envelope('{"anomalies":[]}')

    monkeypatch.setattr(ai_client, "_post_cancelable", fake_anom)
    r_anom = client.post(
        "/api/ai/local-batch",
        headers=headers,
        json={"kind": "anomaly_scan", "batch_size": 200},
    )
    assert r_anom.status_code == 200, r_anom.text
    assert r_anom.json()["range"] == {"from": 292, "to": 676}
    assert min(seen_anom) == 292 and max(seen_anom) == 676

    # 传 all_scopes=True 显式放开，扫全片 #1–#676
    seen_all: list[int] = []

    def fake_anom_all(_url, payload, _cfg, **_kw):
        req = json.loads(payload["messages"][1]["content"].split("\n\n")[0])
        seen_all.extend(it["i"] for it in req["items"])
        return 200, _envelope('{"anomalies":[]}')

    monkeypatch.setattr(ai_client, "_post_cancelable", fake_anom_all)
    r_all = client.post(
        "/api/ai/local-batch",
        headers=headers,
        json={"kind": "anomaly_scan", "batch_size": 300, "all_scopes": True},
    )
    assert r_all.status_code == 200
    assert r_all.json()["range"] == {"from": 1, "to": 676}
    assert min(seen_all) == 1 and max(seen_all) == 676

    # 解除锁定
    r_del = client.delete("/api/workspace/scope", headers=headers)
    assert r_del.status_code == 200
    assert r_del.json()["active_scope"] is None


def test_handoff_and_diff_chapter_isolation_and_honest_attempts(chapter_client):

    client, _app, session, tmp_path = chapter_client
    headers = {**AUTH, "X-Kikusub-Session": session.id}

    # 造 32 条章节一 handoff + 23 条章节二 handoff
    batch_items = []
    for i in range(32):
        s = 4900.0 + i * 20.0
        batch_items.append({"start": s, "end": s + 3.0, "reason": f"ch1_{i}"})
    for i in range(23):
        s = 6700.0 + i * 20.0
        batch_items.append({"start": s, "end": s + 3.0, "reason": f"ch2_{i}"})
    r_batch = client.post("/api/handoff/batch", headers=headers, json={"items": batch_items})
    assert r_batch.status_code == 201
    assert r_batch.json()["total_all"] == 55

    # 1. handoff list 按章节二过滤：只返回 23 条，且全部落在 6652–8322s
    r_ch2 = client.get("/api/handoff?chapter=章节二", headers=headers)
    assert r_ch2.status_code == 200
    d_ch2 = r_ch2.json()
    assert d_ch2["total_all"] == 55
    assert d_ch2["total"] == 23
    assert d_ch2["shown"] == 23
    assert all(6652.0 <= it["start"] <= 8322.0 for it in d_ch2["items"])
    assert all(it["chapter_title"] == "章节二" for it in d_ch2["items"])

    # 2. 虚假声称 separate=to_asr 与 local_vision 必须检出 unverified_claims
    r_fake = client.post(
        "/api/handoff",
        headers=headers,
        json={
            "start": 7000.0,
            "end": 7004.0,
            "reason": "test fake claim",
            "tried_attempts": ["separate=to_asr", "local_vision"],
        },
    )
    assert r_fake.status_code == 201
    claims = r_fake.json()["unverified_claims"]
    assert len(claims) == 2

    # 3. 真实记录 attempt 后再登记空 tried_attempts 会自动回填
    session.record_attempt("retry", 7100.0, 7103.0, "whisper separate=to_asr (dry_run)", {"separate_vocals": True, "separate_mode": "to_asr"})
    r_auto = client.post(
        "/api/handoff",
        headers=headers,
        json={"start": 7100.0, "end": 7103.0, "reason": "auto backfill"},
    )
    assert r_auto.status_code == 201
    assert r_auto.json()["unverified_claims"] == []
    assert any("to_asr" in str(x) for x in r_auto.json()["item"]["tried_attempts"])

    # 4. diff 按章节二过滤时绝不混入章节一的条目
    alt_cues = [SubtitleCue(c.start, c.end, c.text + "_B") for c in session.review_cues]
    session.set_alt_review(
        engine="whisper",
        cues=alt_cues,
        source={"kind": "transcription", "engine": "whisper"},
        media_path=str(tmp_path / "DASS-657-U.mp4"),
        output_dir=tmp_path,
    )
    r_diff = client.get("/api/alt-review?diff=1&chapter=章节二", headers=headers)
    assert r_diff.status_code == 200
    d_diff = r_diff.json()
    assert d_diff["stats"]["a_count"] == 385
    assert all(min(row["a_indices"]) >= 291 for row in d_diff["rows"] if row.get("a_indices"))

