"""Phase 2 回归验收测试：
- Step 2.1：分章 replace_range 正式转写后 QA 不再 detached、区间合并、章节作用域 adopt/list；
- Step 2.2：retry --apply 更新会话且可撤回，但 outputs/ 零碎片文件残留；
- Step 2.3：scan-gaps --chapter 作用域聚焦与 only_b_clusters 联动 recommended_next；
- Step 2.4：agent_diag 按会话/作用域分场隔离、--day 全天聚合与 FULL_RERUN 精确范围变化。
"""

from __future__ import annotations

import json
import time
import wave
from pathlib import Path
from types import SimpleNamespace

import pytest

pytest.importorskip("fastapi")

from fastapi.testclient import TestClient  # noqa: E402

from core import agent_diag, audit, coverage  # noqa: E402
from core.chapters import ChapterMark  # noqa: E402
from core.pipeline import TranscribeResult  # noqa: E402
from core.subtitles import SubtitleCue, cues_to_srt  # noqa: E402
from server.app import create_app  # noqa: E402
from server.config import ServerConfig  # noqa: E402
from server.jobs import JobManager  # noqa: E402
from server.sessions import TranslationTrack  # noqa: E402

TOKEN = "phase2-token"
AUTH = {"Authorization": f"Bearer {TOKEN}", "X-Kikusub-Session": "s-phase2"}


def _wait_job(client: TestClient, job_id: str, timeout: float = 10.0) -> dict:
    deadline = time.time() + timeout
    while time.time() < deadline:
        snap = client.get(f"/api/jobs/{job_id}", headers=AUTH).json()
        if snap["status"] in {"done", "error", "cancelled"}:
            return snap
        time.sleep(0.02)
    raise AssertionError(f"job {job_id} did not finish")


def _write_silence_wav(path: Path, seconds: float = 40.0, rate: int = 16000) -> None:
    with wave.open(str(path), "wb") as wf:
        wf.setnchannels(1)
        wf.setsampwidth(2)
        wf.setframerate(rate)
        wf.writeframes(b"\x00\x00" * int(seconds * rate))


# ---------------------------------------------------------------------------
# Step 2.1: replace_range QA 脱离修复 + 区间合并 + 章节作用域过滤
# ---------------------------------------------------------------------------


def test_merge_audit_payload_range_preserves_other_chapters_and_statuses():
    ch1_item = {
        "id": "ensemble:100000:102000",
        "kind": "ensemble",
        "group": "miss",
        "start": 100.0,
        "end": 102.0,
        "dur": 2.0,
        "text": "第一章残余",
        "cues": [{"start": 100.0, "end": 102.0, "text": "第一章残余"}],
    }
    ch2_old = {
        "id": "coverage:6700000:6705000",
        "kind": "coverage",
        "group": "miss",
        "start": 6700.0,
        "end": 6705.0,
        "dur": 5.0,
        "text": "旧空白",
        "cues": [],
    }
    existing = audit.make_audit_payload(
        "DASS-657-U.mp4",
        [ch1_item, ch2_old],
        {"ensemble:100000:102000": {"status": "done", "resolution": "kept"}},
        291,
        engine="qwen",
        phase="done",
    )
    ch2_new = {
        "id": "ensemble:6710000:6712000",
        "kind": "ensemble",
        "group": "miss",
        "start": 6710.0,
        "end": 6712.0,
        "dur": 2.0,
        "text": "第二章新补漏",
        "cues": [{"start": 6710.0, "end": 6712.0, "text": "第二章新补漏"}],
    }
    fresh = audit.make_audit_payload(
        "DASS-657-U.mp4",
        [ch2_new],
        {},
        385,
        engine="qwen",
        phase="done",
    )

    merged = json.loads(
        audit.merge_audit_payload_range(existing, fresh, 6652.0, 8322.0, cue_count=676)
    )
    ids = [it["id"] for it in merged["items"]]
    assert ids == ["ensemble:100000:102000", "ensemble:6710000:6712000"]
    assert merged["statuses"]["ensemble:100000:102000"]["status"] == "done"
    assert merged["latest_cue_count"] == 676


def test_draft_restore_then_dual_replace_range_qa_attached_and_chapter_scoped_adopt(
    tmp_path: Path, monkeypatch
):
    """完整复现第三轮实测：草稿恢复 291 条章节一 → 双引擎 replace_range 转写章节二 →
    qa list 不再 detached、50 条章节二 ensemble 立即可见并可一键采纳、章节一零改动。"""
    from core import memory

    monkeypatch.setattr(audit, "OUTPUT_DIR", tmp_path, raising=False)
    monkeypatch.setattr(memory, "dual_memory_error", lambda: None)

    ch1_cues = [
        SubtitleCue(4854.0 + i * 5.0, 4856.0 + i * 5.0, f"第一章台詞{i + 1}")
        for i in range(291)
    ]
    ch2_primary = [
        SubtitleCue(6655.0 + i * 4.0, 6657.0 + i * 4.0, f"第二章主稿{i + 1}")
        for i in range(60)
    ]
    # 50 条仅副引擎听到的章节二补漏（45 条干净台词 + 5 条纯拟声）
    ch2_b_only_clean = [
        SubtitleCue(7000.0 + i * 5.0, 7002.0 + i * 5.0, f"本当に大丈夫ですか{i + 1}")
        for i in range(45)
    ]
    ch2_b_only_noisy = [
        SubtitleCue(7500.0 + i * 10.0, 7502.0 + i * 10.0, "じゅるっ、じゅるるっ…")
        for i in range(5)
    ]
    ch2_secondary = [*ch2_primary, *ch2_b_only_clean, *ch2_b_only_noisy]

    class _Chapter2DualRunner:
        def __call__(self, request, *, on_progress, cancel_event, output_dir):
            out = tmp_path / f"ch2-{request.engine_key}.srt"
            out.write_text("1\n01:50:55,000 --> 01:50:57,000\nテスト\n", encoding="utf-8")
            if request.engine_key == "qwen":
                payload = audit.make_audit_payload(
                    "DASS-657-U.mp4",
                    [
                        {
                            "id": "coverage:6900000:6906000",
                            "kind": "coverage",
                            "group": "miss",
                            "start": 6900.0,
                            "end": 6906.0,
                            "dur": 6.0,
                            "text": "空白 6.0s 中检测到 2.0s 语音",
                            "cues": [],
                        }
                    ],
                    {},
                    len(ch2_primary),
                    engine="qwen",
                    phase="done",
                    transcribed_at=time.time(),
                )
                return TranscribeResult(
                    cues=ch2_primary,
                    out_path=out,
                    out_filename=out.name,
                    elapsed=1.0,
                    char_count=300,
                    interrupted=False,
                    report_text="report",
                    audit_payload=payload,
                    pending_qa=1,
                    status_summary="ok",
                    final_progress="ok",
                    preview="",
                    table=[],
                )
            return TranscribeResult(
                cues=ch2_secondary,
                out_path=out,
                out_filename=out.name,
                elapsed=1.0,
                char_count=600,
                interrupted=False,
                report_text="report",
                audit_payload="{}",
                pending_qa=0,
                status_summary="ok",
                final_progress="ok",
                preview="",
                table=[],
            )

    app = create_app(ServerConfig(token=TOKEN, output_dir=tmp_path))
    app.state.jobs = JobManager(tmp_path, runner=_Chapter2DualRunner())
    client = TestClient(app)

    media = tmp_path / "DASS-657-U.mp4"
    media.write_bytes(b"fake-video")
    media_id = client.post("/api/media", headers=AUTH, json={"path": str(media)}).json()["id"]
    client.post("/api/session/bind", headers=AUTH, json={"media_id": media_id})

    # 1) 写入并恢复章节一暂存草稿（含 291 条完整译文）-> review_source.kind == "draft"
    session = app.state.sessions.get("s-phase2")
    session.media_path = str(media)
    session.replace_review(ch1_cues, label="载入章节一")
    session.set_translation(
        TranslationTrack(
            lang="zh-Hans",
            texts=[f"第一章译文{i + 1}" for i in range(291)],
            base=[c.text for c in ch1_cues],
        ),
        record=False,
    )
    saved = client.post("/api/cues/draft", headers=AUTH)
    assert saved.status_code == 200
    restored = client.post("/api/cues/draft/restore", headers=AUTH)
    assert restored.status_code == 200
    assert session.review_source["kind"] == "draft"

    # 设置章节标记
    session.set_chapters(
        [
            ChapterMark(id="ch-1", start=4854.0, end=6638.0, title="章节一"),
            ChapterMark(id="ch-2", start=6652.0, end=8322.0, title="章节二"),
        ],
        duration=8400.0,
        label="设置章节",
    )

    # 预置 1 条章节一历史 QA 项，验证区间合并保留它且章节二 adopt 绝不误触它
    ch1_qa_payload = audit.make_audit_payload(
        "DASS-657-U.mp4",
        [
            {
                "id": "ensemble:6400000:6402000",
                "kind": "ensemble",
                "group": "miss",
                "start": 6400.0,
                "end": 6402.0,
                "dur": 2.0,
                "text": "第一章の未処理補完",
                "cues": [{"start": 6400.0, "end": 6402.0, "text": "第一章の未処理補完"}],
            }
        ],
        {},
        291,
        engine="qwen",
        phase="done",
        transcribed_at=time.time(),
    )
    audit.write_audit_payload(str(media), ch1_qa_payload)
    session.set_qa_payload(ch1_qa_payload)

    # 2) 执行章节二双引擎 replace_range 转写
    resp = client.post(
        "/api/jobs",
        headers=AUTH,
        json={
            "media_id": media_id,
            "kind": "dual",
            "engine": "qwen",
            "secondary_engine": "whisper",
            "apply": "replace_range",
            "start": 6652.0,
            "end": 8322.0,
        },
    )
    assert resp.status_code == 201, resp.text
    snap = _wait_job(client, resp.json()["id"])
    assert snap["status"] == "done", snap
    # Phase 2 Step 2.1：ensemble 与 retry_quality 共用拟声判定，5 条纯拟声在源头直接拦下
    assert snap["result"]["ensemble_count"] == 45

    # 3) 验证 review_source 已升级且 /api/qa 不再 detached
    assert session.review_source["kind"] == "transcription"
    qa_ch2 = client.get("/api/qa?chapter=章节二", headers=AUTH).json()
    assert not qa_ch2.get("detached")
    ch2_ensembles = [it for it in qa_ch2["items"] if it["kind"] == "ensemble"]
    assert len(ch2_ensembles) == 45
    assert qa_ch2["total_all"] == 47  # 章节一 1 条 + 章节二 (1 coverage + 45 ensemble)
    assert all(it["start"] >= 6652.0 for it in qa_ch2["items"])

    # 额外注入 5 条章节二历史残留的纯拟声 ensemble 项，验证 qa/batch --skip-noisy 兜底防线依然有效
    cur_qa_data = json.loads(session.qa_payload)
    for i in range(5):
        s_t = 7500.0 + i * 10.0
        cur_qa_data["items"].append(
            {
                "id": f"ensemble:{int(s_t * 1000)}:{int((s_t + 2.0) * 1000)}",
                "kind": "ensemble",
                "group": "miss",
                "start": s_t,
                "end": s_t + 2.0,
                "dur": 2.0,
                "text": "じゅるっ、じゅるるっ…",
                "cues": [{"start": s_t, "end": s_t + 2.0, "text": "じゅるっ、じゅるるっ…"}],
            }
        )
    updated_qa = json.dumps(cur_qa_data, ensure_ascii=False)
    audit.write_audit_payload(str(media), updated_qa, project_dir=getattr(session, "project_dir", None) or None)
    session.set_qa_payload(updated_qa)

    # 4) 章节二一键 adopt --skip-noisy：只采纳章节二 45 条干净补漏，跳过 5 条拟声，绝不碰章节一
    adopt_resp = client.post(
        "/api/qa/batch",
        headers=AUTH,
        json={
            "action": "adopt",
            "chapter": "章节二",
            "clean_only": True,
            "skip_noisy": True,
        },
    )
    assert adopt_resp.status_code == 200, adopt_resp.text
    adopt_data = adopt_resp.json()
    assert adopt_data["adopted"] == 45
    assert adopt_data["skipped_noisy"] == 5
    assert adopt_data["updated"] == 50

    # 验证章节一 291 条原文与译文逐字节零变动
    assert [c.text for c in session.review_cues[:291]] == [c.text for c in ch1_cues]
    assert session.translations["zh-Hans"].texts[:291] == [f"第一章译文{i + 1}" for i in range(291)]
    assert len(session.review_cues) == 291 + 60 + 45

    # 验证章节一的 ensemble QA 项仍保持 pending（未被章节二 adopt 越界处理）
    qa_all = client.get("/api/qa?all_scopes=1", headers=AUTH).json()
    ch1_qa_after = next(it for it in qa_all["items"] if it["id"] == "ensemble:6400000:6402000")
    assert ch1_qa_after["status"] == "pending"


def test_same_media_draft_attaches_valid_qa_while_import_stays_detached(
    tmp_path: Path, monkeypatch
):
    monkeypatch.setattr(audit, "OUTPUT_DIR", tmp_path, raising=False)
    app = create_app(ServerConfig(token=TOKEN, output_dir=tmp_path))
    client = TestClient(app)

    media = tmp_path / "demo.mkv"
    media.write_bytes(b"x")
    media_id = client.post("/api/media", headers=AUTH, json={"path": str(media)}).json()["id"]
    client.post("/api/session/bind", headers=AUTH, json={"media_id": media_id})
    session = app.state.sessions.get("s-phase2")
    session.media_path = str(media)

    qa_payload = audit.make_audit_payload(
        "demo.mkv",
        [
            {
                "id": "ensemble:1000:2000",
                "kind": "ensemble",
                "group": "miss",
                "start": 1.0,
                "end": 2.0,
                "dur": 1.0,
                "text": "补漏句",
                "cues": [{"start": 1.0, "end": 2.0, "text": "补漏句"}],
            }
        ],
        {},
        1,
        engine="qwen",
        phase="done",
        transcribed_at=time.time(),
    )
    audit.write_audit_payload(str(media), qa_payload)

    # 同媒体草稿 + 有效 .qa.json -> 允许附着
    session.review_source = {
        "kind": "draft",
        "name": "demo.deadbeef.autosave_draft.srt",
        "at": time.time(),
    }
    qa_draft = client.get("/api/qa", headers=AUTH).json()
    assert not qa_draft.get("detached")
    assert len(qa_draft["items"]) == 1

    # 外部导入字幕 -> 必须保持 detached=True 且批量接口 409
    ext = tmp_path / "external.srt"
    ext.write_text(cues_to_srt([SubtitleCue(0.0, 1.0, "外部字幕")]), encoding="utf-8")
    client.post("/api/cues/import", headers=AUTH, json={"path": str(ext)})
    qa_imp = client.get("/api/qa", headers=AUTH).json()
    assert qa_imp["detached"] is True
    assert qa_imp["items"] == []
    batch_imp = client.post("/api/qa/batch", headers=AUTH, json={"action": "adopt"})
    assert batch_imp.status_code == 409


# ---------------------------------------------------------------------------
# Step 2.2: retry --apply 零碎片文件落盘
# ---------------------------------------------------------------------------


def test_retry_apply_updates_session_undoable_and_leaves_zero_fragment_files(
    tmp_path: Path, monkeypatch
):
    from core import pipeline

    class _FakeWhisperEngine:
        def __init__(self) -> None:
            self.last_interrupted = False
            self.last_missed_spans = [{"start": 10.2, "end": 10.8, "dur": 0.6, "reason": "empty"}]
            self.last_coverage_spans = []
            self.last_segment_stats = {}
            self.last_align_stats = {}
            self.last_stats = SimpleNamespace(segments=1, describe=lambda: "1 seg")

        def transcribe_file(self, *args, **kwargs):
            return [SubtitleCue(10.0, 11.5, "補完されたセリフ")]

    monkeypatch.setattr(audit, "OUTPUT_DIR", tmp_path, raising=False)
    monkeypatch.setattr(pipeline, "resolve_engine", lambda _k: _FakeWhisperEngine())
    # 跳过真实 ffmpeg 抽取：write_missed_report 写入到 core.report.OUTPUT_DIR，也指向 tmp_path
    from core import report as report_mod

    monkeypatch.setattr(report_mod, "OUTPUT_DIR", tmp_path, raising=False)

    out_dir = tmp_path / "outputs"
    out_dir.mkdir()
    media = tmp_path / "DASS-657-U.mp4"
    media.write_bytes(b"fake")

    app = create_app(ServerConfig(token=TOKEN, output_dir=out_dir))
    client = TestClient(app)
    media_id = client.post("/api/media", headers=AUTH, json={"path": str(media)}).json()["id"]
    client.post("/api/session/bind", headers=AUTH, json={"media_id": media_id})
    session = app.state.sessions.get("s-phase2")
    session.replace_review([SubtitleCue(1.0, 2.0, "第一句")], label="初始字幕")

    before_files = sorted(p.name for p in out_dir.iterdir())

    # 1) CLI retry --apply 模式（write_audit=False, persist_files=False）
    resp = client.post(
        "/api/jobs",
        headers=AUTH,
        json={
            "media_id": media_id,
            "kind": "transcribe",
            "engine": "whisper",
            "start": 10.0,
            "end": 12.0,
            "apply": "replace_range",
            "write_audit": False,
            "persist_files": False,
        },
    )
    assert resp.status_code == 201, resp.text
    snap = _wait_job(client, resp.json()["id"])
    assert snap["status"] == "done", snap

    # 会话已更新且可一步撤回
    assert [c.text for c in session.review_cues] == ["第一句", "補完されたセリフ"]
    assert session.can_undo is True
    # outputs/ 与 tmp_path 中均未产生任何碎片 SRT 或 .missed.json
    after_files = sorted(p.name for p in out_dir.iterdir())
    assert after_files == before_files
    assert not list(tmp_path.glob("*.missed.json"))
    assert not list(out_dir.glob("*.srt"))

    # 撤回恢复原状
    undo_resp = client.post("/api/cues/undo", headers=AUTH)
    assert undo_resp.status_code == 200
    assert [c["text"] for c in undo_resp.json()["cues"]] == ["第一句"]

    # 2) 默认短选区 replace_range（未传 persist_files）同样不产生碎片文件
    resp2 = client.post(
        "/api/jobs",
        headers=AUTH,
        json={
            "media_id": media_id,
            "kind": "transcribe",
            "engine": "whisper",
            "start": 10.0,
            "end": 12.0,
            "apply": "replace_range",
        },
    )
    assert resp2.status_code == 201
    snap2 = _wait_job(client, resp2.json()["id"])
    assert snap2["status"] == "done", snap2
    assert not list(out_dir.glob("*.srt"))
    assert not list(tmp_path.glob("*.missed.json"))
    assert not list(out_dir.glob("*.missed.json"))

    # 3) 显式 persist_files=True（正式分章或 --save-file）仍正常落盘
    resp3 = client.post(
        "/api/jobs",
        headers=AUTH,
        json={
            "media_id": media_id,
            "kind": "transcribe",
            "engine": "whisper",
            "start": 10.0,
            "end": 12.0,
            "apply": "replace_range",
            "persist_files": True,
        },
    )
    assert resp3.status_code == 201
    snap3 = _wait_job(client, resp3.json()["id"])
    assert snap3["status"] == "done", snap3
    assert any(p.name.endswith(".srt") for p in out_dir.iterdir())


# ---------------------------------------------------------------------------
# Step 2.3: scan-gaps --chapter 作用域限定与 recommended_next 提示
# ---------------------------------------------------------------------------


def test_scan_gaps_chapter_scope_and_recommended_next(tmp_path: Path, monkeypatch):
    from core import audio_cache
    from server import routes_evidence

    monkeypatch.setattr(audit, "OUTPUT_DIR", tmp_path, raising=False)
    wav_path = tmp_path / "ep.wav"
    _write_silence_wav(wav_path, seconds=40.0)
    monkeypatch.setattr(audio_cache, "ensure_wav", lambda *a, **k: wav_path)
    monkeypatch.setattr(routes_evidence, "_vocals_path", lambda *a, **k: None)
    monkeypatch.setattr(routes_evidence, "_load_coverage_vad", lambda: object())
    monkeypatch.setattr(coverage, "find_coverage_spans", lambda *a, **k: [])

    app = create_app(ServerConfig(token=TOKEN, output_dir=tmp_path))
    client = TestClient(app)

    media_id = client.post("/api/media", headers=AUTH, json={"path": str(wav_path)}).json()["id"]
    client.post("/api/session/bind", headers=AUTH, json={"media_id": media_id})
    session = app.state.sessions.get("s-phase2")
    session.media_path = str(wav_path)
    session.review_source = {"kind": "transcription", "engine": "qwen", "name": "ep.srt"}

    session.replace_review(
        [SubtitleCue(1.0, 3.0, "第一章句1"), SubtitleCue(21.0, 22.0, "第二章句1")],
        label="初始",
    )
    session.set_chapters(
        [
            ChapterMark(id="ch-1", start=0.0, end=20.0, title="章节一"),
            ChapterMark(id="ch-2", start=20.0, end=40.0, title="章节二"),
        ],
        duration=40.0,
        label="设置章节",
    )
    # B 轨在章节二有 2 条未覆盖台词（构成 only_b_cluster）
    session.set_alt_review(
        engine="whisper",
        cues=[
            SubtitleCue(25.0, 27.0, "副稿補漏一句目"),
            SubtitleCue(28.0, 30.0, "副稿補漏二句目"),
        ],
        media_path=str(wav_path),
        output_dir=tmp_path,
    )
    # 质检队列中存在对应的 pending ensemble 项
    qa_payload = audit.make_audit_payload(
        wav_path.name,
        [
            {
                "id": "ensemble:25000:27000",
                "kind": "ensemble",
                "group": "miss",
                "start": 25.0,
                "end": 27.0,
                "dur": 2.0,
                "text": "副稿補漏一句目",
                "cues": [{"start": 25.0, "end": 27.0, "text": "副稿補漏一句目"}],
            }
        ],
        {},
        2,
        engine="qwen",
        phase="done",
    )
    audit.write_audit_payload(str(wav_path), qa_payload)
    session.set_qa_payload(qa_payload)

    resp = client.get("/api/evidence/gaps?chapter=章节二", headers=AUTH)
    assert resp.status_code == 200, resp.text
    data = resp.json()
    assert data["from"] == 20.0
    assert data["to"] == 40.0
    assert data["from_tc"] == "00:20"
    assert data["to_tc"] == "00:40"
    assert data["scope"]["label"] == "章节二"
    assert len(data["only_b_clusters"]) == 1
    assert data["pending_ensemble_count"] == 1
    assert data["recommended_next"] == 'kikusub qa adopt --chapter "章节二" --skip-noisy --json'
    assert data["summary"]["only_b_clusters"] == 1
    assert data["summary"]["pending_ensemble"] == 1

    # 锁定活跃作用域后不传 --chapter 也自动聚焦章节二；传 all_scopes=1 恢复全片
    client.put("/api/workspace/scope", headers=AUTH, json={"chapter": "章节二"})
    scoped = client.get("/api/evidence/gaps", headers=AUTH).json()
    assert scoped["from"] == 20.0 and scoped["to"] == 40.0
    assert scoped["recommended_next"] == 'kikusub qa adopt --chapter "章节二" --skip-noisy --json'

    full = client.get("/api/evidence/gaps?all_scopes=1", headers=AUTH).json()
    assert full["from"] == 0.0 and full["to"] == 40.0


# ---------------------------------------------------------------------------
# Step 2.4: 诊断场次按会话/作用域隔离 + --day 聚合 + FULL_RERUN 精确范围变化
# ---------------------------------------------------------------------------


def test_agent_diag_isolates_runs_by_scope_and_supports_day_aggregate(tmp_path: Path):
    app = create_app(ServerConfig(token=TOKEN, output_dir=tmp_path))
    client = TestClient(app)

    media = tmp_path / "DASS-657-U.mp4"
    media.write_bytes(b"x")
    media_id = client.post("/api/media", headers=AUTH, json={"path": str(media)}).json()["id"]
    client.post("/api/session/bind", headers=AUTH, json={"media_id": media_id})
    session = app.state.sessions.get("s-phase2")
    session.media_path = str(media)
    session.set_chapters(
        [
            ChapterMark(id="ch-1", start=0.0, end=100.0, title="章节一"),
            ChapterMark(id="ch-2", start=100.0, end=200.0, title="章节二"),
        ],
        duration=200.0,
        label="设置章节",
    )

    cli_hdrs = {**AUTH, "X-Kikusub-Actor": "cli"}

    # 场次一：锁定章节一并写入操作
    client.put("/api/workspace/scope", headers=cli_hdrs, json={"chapter": "章节一"})
    run1_id = session.diag_run_id
    client.post(
        "/api/cues",
        headers={**cli_hdrs, "X-Kikusub-Command": "cues.set"},
        json={"cues": [{"start": 1.0, "end": 2.0, "text": "章节一台词"}]},
    )

    # 场次二：切换到章节二 -> diag_run_id 自动轮转，进入独立诊断桶
    client.put("/api/workspace/scope", headers=cli_hdrs, json={"chapter": "章节二"})
    run2_id = session.diag_run_id
    assert run2_id != run1_id
    client.get("/api/chapters", headers={**cli_hdrs, "X-Kikusub-Command": "chapters.list"})

    # 默认 latest 只包含章节二本轮，绝不混入章节一的事件
    latest = client.get("/api/diagnostics/runs/latest?events=1", headers=AUTH)
    assert latest.status_code == 200, latest.text
    latest_data = latest.json()
    assert latest_data["digest"]["session_run_id"] == run2_id
    assert latest_data["digest"]["scope_label"] == "章节二"
    assert latest_data["digest"]["day_aggregated"] is False
    ops_run2 = {ev["op"] for ev in latest_data["events"]}
    assert "cues.set" not in ops_run2

    # 加 day=1 才聚合全天同片全部场次
    day_resp = client.get("/api/diagnostics/runs/latest?day=1&events=1", headers=AUTH)
    assert day_resp.status_code == 200, day_resp.text
    day_data = day_resp.json()
    assert day_data["digest"]["day_aggregated"] is True
    assert len(day_data["digest"]["included_runs"]) >= 2
    ops_day = {ev["op"] for ev in day_data["events"]}
    assert "cues.set" in ops_day
    assert "chapters.list" in ops_day


def test_full_rerun_alert_reports_exact_range_and_skips_disjoint_chapters():
    # 1) 重叠范围重跑（1-291 → 1-676）：必须触发告警并附带精确范围变化
    overlap_events = [
        {
            "op": "local_batch.translate",
            "elapsed_ms": 200_000,
            "params": {"from": 1, "to": 291, "incremental": False},
            "metrics": {"total_items": 291},
        },
        {
            "op": "local_batch.translate",
            "elapsed_ms": 500_000,
            "params": {"from": 1, "to": 676, "incremental": False},
            "metrics": {"total_items": 676},
        },
    ]
    alerts = agent_diag.detect_anomalies(overlap_events, {})
    rerun = next(a for a in alerts if a["code"] == "FULL_RERUN_AFTER_LATE_EDIT")
    assert rerun["ranges"] == ["1-291", "1-676"]
    assert "1-291 → 1-676" in rerun["detail"]

    # 2) 不相交分章推进（章节一 1-291，章节二 292-676）：绝不误报
    disjoint_events = [
        {
            "op": "local_batch.translate",
            "elapsed_ms": 200_000,
            "params": {"from": 1, "to": 291, "scope_label": "章节一", "incremental": False},
            "metrics": {"total_items": 291},
        },
        {
            "op": "local_batch.translate",
            "elapsed_ms": 300_000,
            "params": {"from": 292, "to": 676, "scope_label": "章节二", "incremental": False},
            "metrics": {"total_items": 385},
        },
    ]
    alerts_disjoint = agent_diag.detect_anomalies(disjoint_events, {})
    assert not any(a["code"] == "FULL_RERUN_AFTER_LATE_EDIT" for a in alerts_disjoint)


# ---------------------------------------------------------------------------
# CLI 参数解析与请求载荷回归（Steps 2.1–2.4）
# ---------------------------------------------------------------------------


def test_cli_phase2_parsers_and_request_payloads(monkeypatch):
    from tools.kikusub import kikusub

    parser = kikusub.build_parser()

    # qa adopt --chapter
    ns_qa = parser.parse_args(["qa", "adopt", "--chapter", "章节二", "--skip-noisy", "--json"])
    assert ns_qa.qa_action == "adopt"
    assert ns_qa.chapter == "章节二"
    assert ns_qa.skip_noisy is True

    # scan-gaps --chapter 默认不强填 start=0.0
    ns_gaps = parser.parse_args(["scan-gaps", "--chapter", "章节二", "--json"])
    assert ns_gaps.chapter == "章节二"
    assert ns_gaps.start is None

    # retry 默认不落盘碎片，--save-file 才落盘
    ns_retry = parser.parse_args(["retry", "--from", "10", "--to", "12", "--apply", "--json"])
    assert ns_retry.save_file is False
    ns_retry_save = parser.parse_args(
        ["retry", "--from", "10", "--to", "12", "--apply", "--save-file", "--json"]
    )
    assert ns_retry_save.save_file is True

    # diag --day
    ns_diag = parser.parse_args(["diag", "--day", "--json"])
    assert ns_diag.day is True


# ---------------------------------------------------------------------------
# 第四轮 Phase 2 Step 2.2：_clamp_fresh_to_kept 防尾音泄露/幽灵条 + 音频窗夹紧
# ---------------------------------------------------------------------------


def test_clamp_fresh_to_kept_blocks_333_377_422_regressions():
    """精确复现第四轮实测的 #332+#333、#376+#377、#422（58ms 幽灵条）及邻句无侵入去重。"""
    from server.jobs import _clamp_fresh_to_kept, merge_replace_range

    # 1) #332+#333：retry 切入前句尾部，Whisper 吐出尾缀「気持ちいいの…」
    kept_332 = [SubtitleCue(8506.5, 8509.192, "私の手まんこで気持ちいいの?")]
    fresh_333 = [SubtitleCue(8507.98, 8511.662, "気持ちいいの…")]
    assert _clamp_fresh_to_kept(kept_332, fresh_333) == []

    # 2) #376+#377：前句末尾「我慢して…」被切入 0.65s，Whisper 变形出 3 字「そして…」
    kept_376 = [SubtitleCue(8699.2, 8701.652, "我慢して…")]
    fresh_377 = [SubtitleCue(8700.98, 8703.574, "そして…")]
    assert _clamp_fresh_to_kept(kept_376, fresh_377) == []

    # 3) #422：被夹紧后只剩 58ms（<0.25s 且被吃掉 >60%），必须直接丢弃而非强撑成幽灵条
    kept_421 = [SubtitleCue(8861.0, 8862.712, "ずっと待ってた")]
    fresh_422 = [SubtitleCue(8861.5, 8862.770, "けどね…")]
    assert _clamp_fresh_to_kept(kept_421, fresh_422) == []

    # 4) 未发生时间侵入但紧邻 <=0.5s 的完全重复或 >=3 字尾缀也应丢弃
    kept_adj = [SubtitleCue(100.0, 102.0, "今日もすごい気持ちいい…")]
    fresh_adj_dup = [
        SubtitleCue(102.2, 103.5, "気持ちいい…"),
        SubtitleCue(104.0, 105.5, "本当にすごかったね"),
    ]
    kept_after = _clamp_fresh_to_kept(kept_adj, fresh_adj_dup)
    assert [c.text for c in kept_after] == ["本当にすごかったね"]

    # 5) 真正的空档新句完整保留
    merged = merge_replace_range(
        kept_332,
        [SubtitleCue(8512.0, 8514.2, "ほら、もっと声出して")],
        8508.0,
        8520.0,
    )
    assert [c.text for c in merged] == [
        "私の手まんこで気持ちいいの?",
        "ほら、もっと声出して",
    ]


def test_retry_request_clips_audio_window_to_safe_gap(tmp_path: Path):
    """短选区 retry 若起点轻微切入前句尾部且空档 >=0.6s，送入 ASR 的窗自动内缩并标记 clipped_to_gap=True。"""
    seen_ranges: list[tuple[float, float]] = []

    class _CaptureRunner:
        def __call__(self, request, *, on_progress, cancel_event, output_dir):
            seen_ranges.append((float(request.start_s), float(request.end_s)))
            out = tmp_path / "cap.srt"
            out.write_text("", encoding="utf-8")
            return TranscribeResult(
                cues=[SubtitleCue(8702.5, 8705.0, "ちゃんと聞こえてるよ")],
                out_path=out,
                out_filename=out.name,
                elapsed=0.1,
                char_count=10,
                interrupted=False,
                report_text="",
                audit_payload="{}",
                pending_qa=0,
                status_summary="ok",
                final_progress="ok",
                preview="",
                table=[],
            )

    app = create_app(ServerConfig(token=TOKEN, output_dir=tmp_path))
    app.state.jobs = JobManager(tmp_path, runner=_CaptureRunner())
    client = TestClient(app)

    media = tmp_path / "demo.mp4"
    media.write_bytes(b"fake")
    media_id = client.post("/api/media", headers=AUTH, json={"path": str(media)}).json()["id"]
    client.post("/api/session/bind", headers=AUTH, json={"media_id": media_id})
    session = app.state.sessions.get("s-phase2")
    session.replace_review(
        [
            SubtitleCue(8699.2, 8701.652, "我慢して…"),
            SubtitleCue(8714.622, 8716.8, "次いくよ"),
        ],
        label="初始",
    )

    # 请求 8701.0–8714.8 轻微切入左右两句尾巴（未被 _range_replaces_cue 判定替换）
    resp = client.post(
        "/api/jobs",
        headers=AUTH,
        json={
            "media_id": media_id,
            "kind": "transcribe",
            "engine": "whisper",
            "start": 8701.0,
            "end": 8714.8,
            "apply": "replace_range",
            "write_audit": False,
        },
    )
    assert resp.status_code == 201, resp.text
    snap = _wait_job(client, resp.json()["id"])
    assert snap["status"] == "done", snap
    assert snap["result"]["clipped_to_gap"] is True
    assert seen_ranges == [(8701.702, 8714.572)]
    assert [c.text for c in session.review_cues] == [
        "我慢して…",
        "ちゃんと聞こえてるよ",
        "次いくよ",
    ]


def test_scan_gaps_returns_precise_safe_retry_bounds_for_items_and_large_gaps(
    tmp_path: Path, monkeypatch
):
    """回归 Step 2.4：scan-gaps 为 items 与 large_gaps 返回毫秒级内缩 0.05s 的 safe_start/safe_end 与区分窗。"""
    from core import audio_cache, audio_metrics
    from server import routes_evidence

    wav_path = tmp_path / "demo.wav"
    _write_silence_wav(wav_path, seconds=60.0)
    media = tmp_path / "demo.mp4"
    media.write_bytes(b"fake")

    monkeypatch.setattr(audio_cache, "ensure_wav", lambda *a, **kw: wav_path)
    monkeypatch.setattr(audio_metrics, "wav_duration", lambda _p: 9000.0)
    monkeypatch.setattr(audio_metrics, "segment_dbfs", lambda *_a, **_kw: -32.0)
    monkeypatch.setattr(routes_evidence, "_vocals_path", lambda *_a, **_kw: None)
    monkeypatch.setattr(routes_evidence, "_load_coverage_vad", lambda: object())
    monkeypatch.setattr(
        coverage,
        "read_mono_16k_window",
        lambda _p, s, e: (__import__("numpy").zeros(1600, dtype="float32"), float(s)),
    )
    # 模拟 #376 止于 8701.652、#378 始于 8714.622，空档内局部语音窗为 8703.200–8705.400
    monkeypatch.setattr(
        coverage,
        "find_coverage_spans",
        lambda *a, **kw: [
            {
                "start": 8703.2,
                "end": 8705.4,
                "dur": 2.2,
                "gap_start": 8701.652,
                "gap_end": 8714.622,
                "gap_dur": 12.97,
                "peak": 0.4,
                "rms": 0.08,
                "vad_mean": 0.65,
                "vad_max": 0.92,
                "score": 2.34,
            }
        ],
    )

    app = create_app(ServerConfig(token=TOKEN, output_dir=tmp_path))
    client = TestClient(app)
    media_id = client.post("/api/media", headers=AUTH, json={"path": str(media)}).json()["id"]
    client.post("/api/session/bind", headers=AUTH, json={"media_id": media_id})
    session = app.state.sessions.get("s-phase2")
    session.media_path = str(media)
    session.replace_review(
        [
            SubtitleCue(8699.0, 8701.652, "我慢して…"),
            SubtitleCue(8714.622, 8716.0, "次いくよ"),
            SubtitleCue(8740.250, 8742.0, "大空档之后"),
        ],
        label="初始",
    )

    resp = client.get(
        "/api/evidence/gaps?start=8695&end=8750",
        headers=AUTH,
    )
    assert resp.status_code == 200, resp.text
    data = resp.json()

    # 1) items：局部语音窗与所属大空档区分清晰，safe_* 精确内缩 0.05s
    assert len(data["items"]) == 1
    it = data["items"][0]
    assert it["safe_start"] == pytest.approx(8701.702, abs=1e-3)
    assert it["safe_end"] == pytest.approx(8714.572, abs=1e-3)
    assert it["safe_start_tc"] == "02:25:01.702"
    assert it["safe_end_tc"] == "02:25:14.572"
    assert it["safe_range_tc"] == "02:25:01.702–02:25:14.572"
    assert it["voice_window"]["start"] == pytest.approx(8703.2, abs=1e-3)
    assert it["voice_window"]["end"] == pytest.approx(8705.4, abs=1e-3)
    assert it["gap_window"]["start"] == pytest.approx(8701.652, abs=1e-3)
    assert it["gap_window"]["end"] == pytest.approx(8714.622, abs=1e-3)

    # 2) large_gaps（8716.0–8740.250，24.25s >= 15s）同样返回精确 safe_*
    assert len(data["large_gaps"]) == 1
    lg = data["large_gaps"][0]
    assert lg["gap_start"] == pytest.approx(8716.0, abs=1e-3)
    assert lg["gap_end"] == pytest.approx(8740.25, abs=1e-3)
    assert lg["safe_start"] == pytest.approx(8716.05, abs=1e-3)
    assert lg["safe_end"] == pytest.approx(8740.2, abs=1e-3)
    assert lg["safe_start_tc"] == "02:25:16.050"
    assert lg["safe_end_tc"] == "02:25:40.200"
