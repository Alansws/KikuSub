"""Phase 4（Step 4.1 & 4.4）：Agent 活动时间线、实时任务遥测与本地批处理中途进度指标回归。"""

from __future__ import annotations

import threading
import time
from pathlib import Path

import pytest

pytest.importorskip("fastapi")

from fastapi.testclient import TestClient  # noqa: E402

from core import ai_client, ai_local_batch  # noqa: E402
from server.app import create_app  # noqa: E402
from server.config import ServerConfig  # noqa: E402
from server.jobs import JobRecord  # noqa: E402
from server.sessions import AGENT_TIMELINE_LIMIT, Session  # noqa: E402

TOKEN = "phase4-token"
SID = "phase4-session-1"


def auth(*, actor: str = "", sid: str = SID) -> dict[str, str]:
    headers = {
        "Authorization": f"Bearer {TOKEN}",
        "X-Kikusub-Session": sid,
    }
    if actor:
        headers["X-Kikusub-Actor"] = actor
    return headers


def make_client(tmp_path: Path) -> TestClient:
    config = ServerConfig(
        token=TOKEN,
        output_dir=tmp_path,
        settings_path=tmp_path / "settings.json",
    )
    return TestClient(create_app(config))


def test_session_agent_timeline_ring_buffer_and_incremental_since() -> None:
    session = Session(id="s-ring")
    session.set_active_scope(
        {
            "kind": "chapter",
            "chapter_id": "ch-2",
            "label": "章节二",
            "start": 6652.0,
            "end": 8322.0,
            "start_tc": "1:50:52",
            "end_tc": "2:18:42",
            "range_tc": "1:50:52–2:18:42",
        }
    )

    for i in range(AGENT_TIMELINE_LIMIT + 15):
        session.note_activity(
            source="cli",
            label=f"补漏写回 2:00:{i % 60:02d} (+1 条)",
            category="retry",
            delta="+1 条",
            focus_index=i,
            focus_time=7200.0 + i,
        )

    full = session.timeline_snapshot(limit=AGENT_TIMELINE_LIMIT)
    assert len(full) == AGENT_TIMELINE_LIMIT
    assert full[0]["id"] == 16
    assert full[-1]["id"] == AGENT_TIMELINE_LIMIT + 15
    assert full[-1]["category"] == "retry"
    assert full[-1]["stage"] == "retry"
    assert full[-1]["scope_label"] == "章节二"
    assert full[-1]["delta"] == "+1 条"

    # 增量查询 timeline_since
    inc = session.timeline_snapshot(limit=30, since_id=full[-3]["id"])
    assert [row["id"] for row in inc] == [full[-2]["id"], full[-1]["id"]]

    # replace_key 就地更新，不刷爆 80 条上限
    before_len = len(session.timeline_snapshot(limit=AGENT_TIMELINE_LIMIT))
    session.note_activity(
        source="cli",
        label="本地短批翻译第 1/10 批（#1–#12）",
        category="local_llm",
        stage="translate",
        replace_key="local_batch:lb-1",
    )
    session.note_activity(
        source="cli",
        label="本地短批翻译第 2/10 批（#13–#24）",
        category="local_llm",
        stage="translate",
        replace_key="local_batch:lb-1",
    )
    after = session.timeline_snapshot(limit=AGENT_TIMELINE_LIMIT)
    assert len(after) == before_len
    assert after[-1]["label"] == "本地短批翻译第 2/10 批（#13–#24）"
    assert "_replace_key" not in after[-1]


def test_job_record_telemetry_segment_rate_and_dual_eta() -> None:
    job = JobRecord(
        id="job-1",
        kind="dual",
        status="running",
        started_at=1000.0,
        scope_label="章节二",
        model="Qwen → Whisper",
    )
    job.update_telemetry(0.10, "[1/2] 主引擎 · 正在识别第 10/100 段", now=1010.0)
    job.update_telemetry(0.20, "[1/2] 主引擎 · 正在识别第 30/100 段", now=1020.0)
    # 20 段 / 10 秒 = 2.0 段/秒；剩余 Pass1 70 段 + Pass2 100 段 = 170 段 → 85.0s
    assert job.rate_label == "2.0 段/秒"
    assert job.eta_s == pytest.approx(85.0, abs=0.2)

    snap = job.snapshot()
    assert snap["scope_label"] == "章节二"
    assert snap["model"] == "Qwen → Whisper"
    assert snap["cancelable"] is True
    assert snap["rate_label"] == "2.0 段/秒"
    assert snap["eta_s"] == pytest.approx(85.0, abs=0.2)

    # 切到 Pass 2 后重置段计数并按剩余段算 ETA
    job.update_telemetry(0.60, "[2/2] 副引擎复核 · 正在识别第 20/100 段", now=1060.0)
    job.update_telemetry(0.70, "[2/2] 副引擎复核 · 正在识别第 40/100 段", now=1070.0)
    assert job.rate_label == "2.0 段/秒"
    assert job.eta_s == pytest.approx(30.0, abs=0.2)


def test_workspace_status_exposes_timeline_since_and_trace_html(tmp_path: Path) -> None:
    client = make_client(tmp_path)
    media = tmp_path / "ep02.mp4"
    media.write_bytes(b"video")
    mid = client.post("/api/media", headers=auth(), json={"path": str(media)}).json()["id"]
    client.post("/api/session/bind", headers=auth(), json={"media_id": mid})
    client.post(
        "/api/cues",
        headers=auth(actor="cli"),
        json={
            "cues": [
                {"start": 1.0, "end": 3.0, "text": "おはよう"},
                {"start": 3.5, "end": 5.5, "text": "元気？"},
            ],
            "label": "初始化字幕",
        },
    )
    client.patch(
        "/api/cues/0",
        headers=auth(actor="cli"),
        json={"text": "おはようございます", "label": "修补第 1 句"},
    )

    # 写一个本地留痕 index.html，验证 status 能返回 trace_html
    trace_dir = tmp_path / "local_llm_traces" / "2026-12-07_ep02"
    trace_dir.mkdir(parents=True, exist_ok=True)
    (trace_dir / "traces.jsonl").write_text('{"kind":"translate"}\n', encoding="utf-8")
    html = trace_dir / "index.html"
    html.write_text("<html></html>", encoding="utf-8")

    st = client.get("/api/workspace/status", headers=auth()).json()
    assert isinstance(st["agent_timeline"], list)
    assert len(st["agent_timeline"]) >= 2
    last_id = st["agent_timeline"][-1]["id"]
    assert st["agent_timeline"][-1]["label"] == "修补第 1 句"
    assert st["agent_timeline"][-1]["category"] == "edit"
    # 零台词正文泄露校验
    for entry in st["agent_timeline"]:
        assert "おはよう" not in entry["label"]
        assert "元気" not in entry["label"]
    assert st["trace_html"] == str(html)

    st_inc = client.get(
        f"/api/workspace/status?timeline_since={last_id}", headers=auth()
    ).json()
    assert st_inc["agent_timeline"] == []


def test_local_batch_metrics_updates_changed_eta_and_split_recoveries(
    tmp_path: Path, monkeypatch
) -> None:
    """Step 4.4：验证 active_local_batch 在进度回调中实时更新 changed_so_far / eta_s / split_recoveries。"""
    client = make_client(tmp_path)
    media = tmp_path / "ep03.mp4"
    media.write_bytes(b"video")
    mid = client.post("/api/media", headers=auth(), json={"path": str(media)}).json()["id"]
    client.post("/api/session/bind", headers=auth(), json={"media_id": mid})
    client.post(
        "/api/cues",
        headers=auth(),
        json={
            "cues": [
                {"start": float(i), "end": float(i + 0.8), "text": f"台詞{i}"}
                for i in range(1, 5)
            ],
            "label": "seed",
        },
    )

    monkeypatch.setattr(
        ai_local_batch,
        "ensure_local_context",
        lambda *_a, **_kw: {"checked": True, "reloaded": False, "context_length": 4096},
    )

    observed_snapshots: list[dict] = []
    call_count = 0

    def fake_chat_json(cfg, system, user_msg, **kwargs):
        nonlocal call_count
        call_count += 1
        # 读一次当前活跃本地批处理快照，确保实时遥测在批次进行中即可见
        st = client.get("/api/workspace/status", headers=auth()).json()
        if st.get("active_local_batch"):
            observed_snapshots.append(dict(st["active_local_batch"]))
        time.sleep(0.03)
        # 前两次故意返回格式错误，触发第 1 批（2 句）的二分自愈（split_recoveries = 1）
        if call_count in {1, 2}:
            raise ai_client.AiError("格式不合规", status=0, retryable=False)
        # 解析 user_msg 中 items 里的条号，原样返回译文
        import json as _json

        body = _json.loads(user_msg)
        items = [[row["i"], f"译文{row['i']}"] for row in body.get("items", [])]
        return {"items": items}

    monkeypatch.setattr(ai_client, "chat_json", fake_chat_json)

    resp = client.post(
        "/api/ai/local-batch",
        headers=auth(actor="cli"),
        json={
            "kind": "translate",
            "dst_lang": "zh-Hans",
            "batch_size": 2,
            "base_url": "http://127.0.0.1:1234/v1",
            "model": "qwen3-local",
            "auto_apply": True,
            "save_proposal": False,
        },
    )
    assert resp.status_code == 200, resp.text
    data = resp.json()
    assert data["split_recoveries"] == 1
    assert data["changed"] == 4

    # 校验中途快照：曾出现 split_recoveries == 1、changed_so_far > 0、eta_s/rate_label 与 context_length=4096
    assert observed_snapshots, "未捕获到中途 active_local_batch 快照"
    assert any(s.get("split_recoveries", 0) >= 1 for s in observed_snapshots)
    assert any(s.get("changed_so_far", 0) >= 1 for s in observed_snapshots)
    assert any(
        isinstance(s.get("eta_s"), (int, float)) and s.get("rate_label")
        for s in observed_snapshots
    )
    assert any(s.get("context_length") == 4096 for s in observed_snapshots)
    # 绝不泄露正文
    for snap in observed_snapshots:
        blob = str(snap)
        assert "台詞" not in blob
        assert "译文" not in blob

    # 完成后 timeline 应只含最终汇总（无 60 条刷屏），且不泄露正文
    st_end = client.get("/api/workspace/status", headers=auth()).json()
    assert st_end["active_local_batch"] is None
    tl = st_end["agent_timeline"]
    assert tl and tl[-1]["category"] == "local_llm"
    assert tl[-1]["stage"] == "translate"
    assert "台詞" not in tl[-1]["label"]
