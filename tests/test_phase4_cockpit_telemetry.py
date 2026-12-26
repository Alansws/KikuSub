"""Phase 4（Step 4.1 & 4.4）：Agent 活动时间线、实时任务遥测与本地批处理中途进度指标回归。"""

from __future__ import annotations

import os
import time
from pathlib import Path
from urllib.parse import quote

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


def seed_session(client: TestClient, tmp_path: Path, name: str = "ep02.mp4") -> str:
    """建一个绑定好媒体、有两句字幕的会话，返回媒体 id。"""
    media = tmp_path / name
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
    return mid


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


# -- 回归：时间线兜底标签不得复用 undo_label --------------------------------


def add_touch_route(client: TestClient, *, bump: bool) -> None:
    """挂一个最小写路由，专门钉住中间件兜底那段逻辑。

    现网里「bump 但自己不 note_actor_activity」的写路由很少（词表 / 质检 / 字幕
    都会自己打标签），靠它们测不到兜底分支，所以这里直接构造一个：
    `bump=True` 模拟真正改了工作区的写操作，`bump=False` 模拟 dry-run 探针。
    """
    from fastapi import Depends  # noqa: PLC0415

    from server.deps import get_session  # noqa: PLC0415
    from server.sessions import Session as _Session  # noqa: PLC0415

    def _touch(session: _Session = Depends(get_session)) -> dict:
        if bump:
            session.bump("cues")
        return {"ok": True}

    client.app.add_api_route("/api/__touch", _touch, methods=["POST"])


def test_cli_fallback_activity_label_never_reuses_undo_label(tmp_path: Path) -> None:
    """现场 80 条同名：中间件把「上一次撤销标签」当成了之后每次写操作的标签。"""
    client = make_client(tmp_path)
    seed_session(client, tmp_path)
    add_touch_route(client, bump=True)
    client.patch(
        "/api/cues/0",
        headers=auth(actor="cli"),
        json={"text": "おはようございます", "label": "修改第 426 条时间"},
    )
    st = client.get("/api/workspace/status", headers=auth()).json()
    assert st["agent_timeline"][-1]["label"] == "修改第 426 条时间"

    # 真的 bump 工作区、但没有带 X-Kikusub-Actor-Label 的 CLI 写请求
    client.post("/api/__touch", headers=auth(actor="cli"))
    labels = [row["label"] for row in client.get("/api/workspace/status", headers=auth()).json()["agent_timeline"]]
    assert labels[-1] == "POST /api/__touch"
    assert labels.count("修改第 426 条时间") == 1
    merged_len = len(labels)

    # 有 X-Kikusub-Command 时用它当标签，且同类连续操作就地替换而不是新增
    client.post("/api/__touch", headers={**auth(actor="cli"), "X-Kikusub-Command": "jobs"})
    labels = [row["label"] for row in client.get("/api/workspace/status", headers=auth()).json()["agent_timeline"]]
    assert labels[-1] == "jobs"
    assert len(labels) == merged_len

    # 显式 actor-label 优先级最高
    client.post(
        "/api/__touch",
        headers={
            **auth(actor="cli"),
            "X-Kikusub-Command": "jobs",
            # 头只能装 latin-1：CLI 侧是百分号编码后发出去的，服务端负责解码
            "X-Kikusub-Actor-Label": quote("换片到第 4 部", safe=""),
        },
    )
    labels = [row["label"] for row in client.get("/api/workspace/status", headers=auth()).json()["agent_timeline"]]
    assert labels[-1] == "换片到第 4 部"
    assert len(labels) == merged_len
    assert "修改第 426 条时间" not in labels[merged_len - 1 :]


def test_cli_non_mutating_writes_stay_out_of_timeline(tmp_path: Path) -> None:
    """dry-run 探针 / 轨道偏好这类写请求不 bump 工作区，就不该进时间线。"""
    client = make_client(tmp_path)
    seed_session(client, tmp_path)
    add_touch_route(client, bump=False)
    before = client.get("/api/workspace/status", headers=auth()).json()["agent_timeline"]
    assert before

    for i in range(6):
        assert client.post("/api/__touch", headers=auth(actor="cli")).status_code == 200
        resp = client.post(
            "/api/session/track-pref",
            headers=auth(actor="cli"),
            json={"track_pref": {"track": "src", "lang": ""}, "playhead": float(i)},
        )
        assert resp.status_code == 200

    after = client.get("/api/workspace/status", headers=auth()).json()["agent_timeline"]
    assert [row["id"] for row in after] == [row["id"] for row in before]
    # 真正的写操作仍然要留痕
    client.patch(
        "/api/cues/1",
        headers=auth(actor="cli"),
        json={"text": "元気ですか", "label": "修补第 2 句"},
    )
    fresh = client.get("/api/workspace/status", headers=auth()).json()["agent_timeline"]
    assert fresh[-1]["label"] == "修补第 2 句"


# -- 回归：回放页路径按磁盘最新场次算，不看会话缓存 ------------------------


def write_trace_session(
    tmp_path: Path, folder: str, *, mtime: float, kind: str = "translate"
) -> Path:
    folder_path = tmp_path / "local_llm_traces" / folder
    folder_path.mkdir(parents=True, exist_ok=True)
    jsonl = folder_path / "traces.jsonl"
    jsonl.write_text('{"kind":"%s"}\n' % kind, encoding="utf-8")
    html = folder_path / "index.html"
    html.write_text("<html></html>", encoding="utf-8")
    os.utime(jsonl, (mtime, mtime))
    return html


def test_trace_html_follows_disk_newest_session(tmp_path: Path) -> None:
    """旧场次 index.html 还在时，不能压住磁盘上更新的场次。"""
    client = make_client(tmp_path)
    seed_session(client, tmp_path, "ep20.mp4")
    write_trace_session(tmp_path, "2026-12-09_ep20", mtime=1000.0, kind="translate")
    newest = write_trace_session(tmp_path, "2026-12-10_ep20", mtime=2000.0, kind="vision")

    st = client.get("/api/workspace/status", headers=auth()).json()
    assert st["trace_html"] == str(newest)


def test_trace_html_ignores_sessions_of_other_media(tmp_path: Path) -> None:
    """换片后不能把上一部片的场次当成「最新」。"""
    client = make_client(tmp_path)
    seed_session(client, tmp_path, "ep21.mp4")
    mine = write_trace_session(tmp_path, "2026-12-10_ep21", mtime=1000.0)
    # 另一部片的场次更新，但当前会话绑定的是 ep21
    write_trace_session(tmp_path, "2026-12-11_ep22", mtime=5000.0)

    st = client.get("/api/workspace/status", headers=auth()).json()
    assert st["trace_html"] == str(mine)


def test_trace_html_falls_back_to_overview_when_media_has_no_trace(tmp_path: Path) -> None:
    """当前媒体没有留痕时退回总览页，而不是别人的场次。"""
    client = make_client(tmp_path)
    seed_session(client, tmp_path, "ep23.mp4")
    write_trace_session(tmp_path, "2026-12-11_ep24", mtime=5000.0)
    overview = tmp_path / "local_llm_traces" / "index.html"
    overview.write_text("<html></html>", encoding="utf-8")

    st = client.get("/api/workspace/status", headers=auth()).json()
    assert st["trace_html"] == str(overview)


def test_list_trace_sessions_filters_by_media_stem_exactly(tmp_path: Path) -> None:
    """`ep02` 不能误中 `my_ep02` 的场次。"""
    from core import ai_trace

    write_trace_session(tmp_path, "2026-12-10_ep02", mtime=1000.0)
    write_trace_session(tmp_path, "2026-12-10_my_ep02", mtime=2000.0)

    listing = ai_trace.list_trace_sessions(tmp_path, media_stem="ep02")
    assert [row["name"] for row in listing["sessions"]] == ["2026-12-10_ep02"]
    assert listing["sessions"][0]["media_stem"] == "ep02"
    assert listing["total_sessions"] == 1

    every = ai_trace.list_trace_sessions(tmp_path)
    assert every["total_sessions"] == 2
    assert [row["name"] for row in every["sessions"]] == [
        "2026-12-10_my_ep02",
        "2026-12-10_ep02",
    ]


def test_infer_activity_category_aligns_with_latest_cli_workflow() -> None:
    from server.session_activity import infer_activity_category

    cases = [
        ("导出音频片段：第 3 句", "/api/audio-clip", "edit", "review"),
        ("批量结构操作", "/api/cues/batch-ops", "edit", "review"),
        ("采纳疑难句修订", "/api/cues/uncertain/apply", "edit", "review"),
        ("修改第 1 条文本", "/api/cues/0", "edit", "review"),
        ("清理标点", "/api/cues/clean-punct", "edit", "qa"),
        ("时间轴对齐质检", "/api/qa/timeline/align", "qa", "qa"),
        ("导出字幕 SRT（12 条）", "/api/cues/export", "export", "export"),
        ("导出人工中转包（translate · 2 批）", "/api/ai/relay/export", "local_llm", ""),
        ("导入人工中转润色（12 处）", "/api/ai/relay/import", "local_llm", "review"),
        ("导入人工中转翻译 zh-Hans（50 条）", "/api/ai/relay/import", "local_llm", "translate"),
        ("初始化字幕", "/api/cues", "edit", ""),
        ("打开工程：ep01.mp4", "", "edit", ""),
    ]
    for label, path, expected_cat, expected_stage in cases:
        cat, stg = infer_activity_category(label, path=path)
        assert (cat, stg) == (expected_cat, expected_stage), (label, path, cat, stg)


def test_timeline_non_mutating_entry_never_marks_can_rollback() -> None:
    session = Session(id="s-non-mut")
    cur_seq = int(session.history[session.history_cursor].seq) if session.history else 0
    session.note_activity(
        source="cli",
        label="打开工程：ep01.mp4",
        category="edit",
        history_seq=None,
        pre_history_seq=cur_seq,
        milestone_id="",
    )
    snap = session.timeline_snapshot(limit=10)
    assert len(snap) == 1
    assert snap[0]["undone"] is False
    assert snap[0]["can_rollback"] is False


def test_save_proposal_silent_activity_omits_timeline_entry(tmp_path: Path) -> None:
    from core import ai_proposal

    client = make_client(tmp_path)
    seed_session(client, tmp_path, "ep25.mp4")
    before_st = client.get("/api/workspace/status", headers=auth()).json()
    before_labels = [row["label"] for row in before_st["agent_timeline"]]

    resp = client.post(
        "/api/ai/proposal",
        headers=auth(actor="cli"),
        json={
            "kind": "polish",
            "silent_activity": True,
            "proposal": {
                "source": {"digest": ai_proposal.source_digest(["おはよう", "元気？"])},
                "items": [
                    {"i": 1, "before": "おはよう", "after": "おはようございます"},
                    {"i": 2, "before": "元気？", "after": "元気？"},
                ],
            },
        },
    )
    assert resp.status_code == 201, resp.text
    after_st = client.get("/api/workspace/status", headers=auth()).json()
    after_labels = [row["label"] for row in after_st["agent_timeline"]]
    assert after_labels == before_labels
    assert not any("提交 AI polish 提案" in lbl for lbl in after_labels)


def test_export_cues_records_export_stage_activity(tmp_path: Path) -> None:
    client = make_client(tmp_path)
    seed_session(client, tmp_path, "ep26.mp4")

    resp = client.post(
        "/api/cues/export",
        headers=auth(actor="cli"),
        json={"format": "SRT", "track": "source"},
    )
    assert resp.status_code == 200, resp.text
    st = client.get("/api/workspace/status", headers=auth()).json()
    last = st["agent_timeline"][-1]
    assert last["category"] == "export"
    assert last["stage"] == "export"
    assert "导出字幕 SRT" in last["label"]
    assert "おはよう" not in last["label"]
