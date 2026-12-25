"""第二轮 CLI 演进回归测试：稀疏润色、紧凑翻译、增量补译、可取消短批、质量护栏与 Agent 诊断日志。"""

from __future__ import annotations

import json
import os
import subprocess
import sys
import threading
from pathlib import Path

import pytest

from core import agent_diag, agent_diag_paths, ai_client, ai_local_batch, ai_local_model, retry_quality

REPO_ROOT = Path(__file__).resolve().parent.parent


def _envelope(payload: dict | str, *, in_tok: int = 100, out_tok: int = 40) -> str:
    content = payload if isinstance(payload, str) else json.dumps(payload, ensure_ascii=False)
    return json.dumps(
        {
            "choices": [{"message": {"content": content}}],
            "usage": {"prompt_tokens": in_tok, "completion_tokens": out_tok},
        },
        ensure_ascii=False,
    )


def test_core_new_modules_clean_boundary():
    code = (
        "import sys, core.agent_diag, core.retry_quality\n"
        "leak = [m for m in ('fastapi', 'starlette', 'uvicorn', 'gradio') if m in sys.modules]\n"
        "sys.exit(1 if leak else 0)\n"
    )
    proc = subprocess.run([sys.executable, "-c", code], cwd=str(REPO_ROOT), capture_output=True)
    assert proc.returncode == 0, proc.stderr.decode("utf-8", "replace")


def test_retry_quality_flags_clean_sfx_repetitive_weak():
    clean = retry_quality.assess_retry_cues(
        [
            {"text": "よくここまで来れたわね"},
            {"text": "またこのパンツはいてんの?"},
        ]
    )
    assert clean["quality_flag"] == "clean"
    assert clean["effective_char_count"] >= 15

    sfx = retry_quality.assess_retry_cues(
        [
            {"text": "れろれろれろ…"},
            {"text": "くちゅ、"},
            {"text": "ぴちゃ、ぴちゃ…"},
            {"text": "…"},
        ]
    )
    assert sfx["quality_flag"] == "noisy_sfx"
    assert sfx["punct_only_count"] == 1
    assert sfx["sfx_moan_ratio"] >= 0.75

    rep = retry_quality.assess_retry_cues(
        [
            {"text": "くれて…"},
            {"text": "くれて…"},
            {"text": "くれて…"},
            {"text": "そーっとくれて…"},
        ]
    )
    assert rep["quality_flag"] == "repetitive"
    assert rep["dup_adjacent_count"] >= 2

    weak = retry_quality.assess_retry_cues([{"text": "…"}])
    assert weak["quality_flag"] == "weak"

    empty = retry_quality.assess_retry_cues([])
    assert empty["quality_flag"] == "empty"


def test_sparse_polish_and_compact_translate_parsers(monkeypatch):
    monkeypatch.setattr(
        ai_local_model,
        "status",
        lambda u, m: {"available": True, "loaded": True, "context_length": 4096},
    )
    cfg = ai_client.AiConfig(
        base_url="http://127.0.0.1:1234/v1",
        model="qwen3.8-27b",
        allow_no_key=True,
    )

    seen_prefills: list[str] = []

    def fake_polish_post(_url, payload, _cfg, **_kw):
        msgs = payload["messages"]
        if len(msgs) >= 3 and msgs[-1]["role"] == "assistant":
            seen_prefills.append(msgs[-1]["content"])
        # 模型使用稀疏 diff 格式，仅返回第 2 条改动（由于有 prefill '{"edits":[', 返回剩余部分）
        return 200, _envelope('{"i":2,"t":"四階へようこそ","n":"同音"}]}')

    monkeypatch.setattr(ai_client, "_post_cancelable", fake_polish_post)
    prop, warnings, stats = ai_local_batch.run_local_polish(
        ["よく来たわね", "四回 ようこそ", "ありがとう"],
        cfg,
        batch_size=12,
        context=4096,
    )
    assert seen_prefills == ['{"edits":[']
    assert stats["changed"] == 1
    assert stats["changed_indices"] == [2]
    assert [it["after"] for it in prop["items"]] == ["よく来たわね", "四階へようこそ", "ありがとう"]

    # 紧凑数组翻译格式 [[1, "..."], [2, "..."]]
    def fake_trans_post(_url, payload, _cfg, **_kw):
        return 200, _envelope('[1,"欢迎来到这里"],[2,"欢迎来到四楼"],[3,"谢谢"]]}')

    monkeypatch.setattr(ai_client, "_post_cancelable", fake_trans_post)
    t_prop, _, t_stats = ai_local_batch.run_local_translate(
        ["よく来たわね", "四階へようこそ", "ありがとう"],
        cfg,
        dst_lang="zh-Hans",
        batch_size=12,
        context=4096,
    )
    assert t_stats["changed"] == 3
    assert [it["after"] for it in t_prop["items"]] == ["欢迎来到这里", "欢迎来到四楼", "谢谢"]


def test_cli_parse_indices_spec():
    from tools.kikusub import kikusub

    assert kikusub._parse_indices_spec("1,5,10-12") == [1, 5, 10, 11, 12]
    assert kikusub._parse_indices_spec("3 1 3") == [1, 3]
    assert kikusub._parse_indices_spec("") == []


pytest.importorskip("fastapi")
from fastapi.testclient import TestClient  # noqa: E402
from server import app as server_app  # noqa: E402
from server.app import create_app  # noqa: E402
from server.config import ServerConfig  # noqa: E402

TOKEN = "v2-token"
AUTH = {
    "Authorization": f"Bearer {TOKEN}",
    "X-Kikusub-Session": "s-v2",
    "X-Kikusub-Actor": "cli",
}


@pytest.fixture()
def v2_client(tmp_path: Path, monkeypatch):
    monkeypatch.setattr(server_app.warmup_mod, "warmup_async", lambda _app: False)
    monkeypatch.setattr(
        ai_local_model,
        "status",
        lambda u, m: {"available": True, "loaded": True, "context_length": 4096},
    )
    settings_file = tmp_path / "settings.json"
    settings_file.write_text(
        json.dumps(
            {
                "ai_arbitrate_base_url": "http://127.0.0.1:1234/v1",
                "ai_arbitrate_model": "qwen3.8-27b",
            }
        ),
        encoding="utf-8",
    )
    app = create_app(ServerConfig(token=TOKEN, output_dir=tmp_path, settings_path=settings_file))
    client = TestClient(app)
    media = tmp_path / "DASS-TEST.mp4"
    media.write_bytes(b"video")
    mid = client.post("/api/media", headers=AUTH, json={"path": str(media)}).json()["id"]
    client.post("/api/session/bind", headers=AUTH, json={"media_id": mid})
    client.post(
        "/api/cues",
        headers=AUTH,
        json={
            "cues": [
                {"start": 1.0, "end": 2.0, "text": "SECRET_LINE_1"},
                {"start": 3.0, "end": 4.0, "text": "SECRET_LINE_2"},
                {"start": 5.0, "end": 6.0, "text": "SECRET_LINE_3"},
                {"start": 7.0, "end": 8.0, "text": "SECRET_LINE_4"},
            ]
        },
    )
    client.post("/api/session/mode", headers=AUTH, json={"mode": "sensitive", "remember": False})
    return client, app, tmp_path


def test_incremental_translate_only_missing_and_status_coverage(v2_client, monkeypatch):
    client, app, _tmp = v2_client
    session = app.state.sessions.get("s-v2")

    # 预置部分已有译文：#1 和 #3 已译，#2 缺译，#4 过期（base 不一致）
    from server.sessions import TranslationTrack

    session.set_translation(
        TranslationTrack(
            lang="zh-Hans",
            texts=["旧译1", "", "旧译3", "旧译4"],
            base=["SECRET_LINE_1", "SECRET_LINE_2", "SECRET_LINE_3", "OLD_SOURCE_4"],
            entry="local-batch",
        ),
        label="seed-tr",
    )

    st = client.get("/api/workspace/status", headers=AUTH).json()
    tr_info = st["translations"]["zh-Hans"]
    assert tr_info["total"] == 4
    assert tr_info["translated"] == 3
    assert tr_info["missing"] == 1
    assert tr_info["stale"] == 1
    assert tr_info["missing_indices"] == [2]
    assert tr_info["stale_indices"] == [4]
    assert "SECRET_LINE_" not in json.dumps(st, ensure_ascii=False)

    requested_ids: list[int] = []

    def fake_post(_url, payload, _cfg, **_kw):
        req = json.loads(payload["messages"][1]["content"].split("\n\n")[0])
        ids = [r["i"] for r in req["items"]]
        requested_ids.extend(ids)
        arr = ",".join(f'[{i},"新译{i}"]' for i in ids)
        return 200, _envelope(arr + "]}")

    monkeypatch.setattr(ai_client, "_post_cancelable", fake_post)

    res = client.post(
        "/api/ai/local-batch",
        headers=AUTH,
        json={
            "kind": "translate",
            "dst_lang": "zh-Hans",
            "only_missing": True,
            "only_stale": True,
            "auto_apply": True,
        },
    )
    assert res.status_code == 200, res.text
    data = res.json()
    assert requested_ids == [2, 4]
    assert data["incremental"] is True
    assert data["changed_indices"] == [2, 4]
    assert data["applied"] is True
    assert "新译" not in res.text
    assert "SECRET_LINE_" not in res.text

    # 核对译文轨：#1 和 #3 原样保留，#2 和 #4 已补齐更新
    track = session.translations["zh-Hans"]
    assert track.texts == ["旧译1", "新译2", "旧译3", "新译4"]

    # 再次调用 only_missing + only_stale 应零模型调用直接跳过
    requested_ids.clear()
    res2 = client.post(
        "/api/ai/local-batch",
        headers=AUTH,
        json={
            "kind": "translate",
            "dst_lang": "zh-Hans",
            "only_missing": True,
            "only_stale": True,
            "auto_apply": True,
        },
    )
    assert res2.status_code == 200
    assert res2.json()["skipped"] is True
    assert requested_ids == []


def test_local_batch_cancel_saves_completed_batches(v2_client, monkeypatch):
    client, app, _tmp = v2_client
    session = app.state.sessions.get("s-v2")

    calls = {"n": 0}
    first_done = threading.Event()
    allow_finish_first = threading.Event()

    def fake_post(_url, payload, _cfg, **_kw):
        calls["n"] += 1
        req = json.loads(payload["messages"][1]["content"].split("\n\n")[0])
        ids = [r["i"] for r in req["items"]]
        if calls["n"] == 1:
            first_done.set()
            allow_finish_first.wait(timeout=20.0)
        arr = ",".join(f'[{i},"批译{i}"]' for i in ids)
        return 200, _envelope(arr + "]}")

    monkeypatch.setattr(ai_client, "_post_cancelable", fake_post)

    result_box: dict = {}

    def run_batch():
        try:
            # 独立 TestClient，避免并发线程共享同一个 httpx.Client 连接池状态
            worker_client = TestClient(app)
            resp = worker_client.post(
                "/api/ai/local-batch",
                headers=AUTH,
                json={
                    "kind": "translate",
                    "dst_lang": "zh-Hans",
                    "batch_size": 2,
                    "auto_apply": True,
                    "save_partial_on_cancel": True,
                },
            )
            result_box["status"] = resp.status_code
            result_box["body"] = resp.json()
        except Exception as exc:  # noqa: BLE001 - 保留线程异常便于定位
            result_box["error"] = repr(exc)

    worker = threading.Thread(target=run_batch, daemon=True)
    worker.start()
    try:
        assert first_done.wait(timeout=20.0), f"local-batch 未进入第 1 批：{result_box}"

        cancel_resp = client.post("/api/ai/local-batch/cancel", headers=AUTH)
        assert cancel_resp.status_code == 200
        assert cancel_resp.json()["cancelled"] is True
    finally:
        allow_finish_first.set()
        worker.join(timeout=20.0)

    assert "error" not in result_box, f"local-batch 线程异常：{result_box}"
    assert result_box["status"] == 200
    body = result_box["body"]
    assert body["cancelled"] is True
    assert body["completed_batches"] == 1
    assert body["applied"] is True
    assert calls["n"] == 1  # 第 2 批未发往 LM Studio

    track = session.translations["zh-Hans"]
    assert track.texts[:2] == ["批译1", "批译2"]
    assert track.texts[2:] == ["", ""]


def test_agent_diag_records_events_detects_antipatterns_and_zero_plaintext(v2_client, monkeypatch):
    client, _app, tmp_path = v2_client

    # 连跑 2 次同一 revision 上的 anomaly-scan，触发 DUPLICATE_HEAVY_CALL 告警
    def fake_anom_post(_url, _payload, _cfg, **_kw):
        return 200, _envelope('{"i":2,"kind":"garbled","severity":"high"}]}', in_tok=300, out_tok=25)

    monkeypatch.setattr(ai_client, "_post_cancelable", fake_anom_post)

    r1 = client.post(
        "/api/ai/local-batch",
        headers={**AUTH, "X-Kikusub-Command": "local-llm.anomaly-scan"},
        json={"kind": "anomaly_scan", "batch_size": 15},
    )
    r2 = client.post(
        "/api/ai/local-batch",
        headers={**AUTH, "X-Kikusub-Command": "local-llm.anomaly-scan"},
        json={"kind": "anomaly_scan", "batch_size": 15},
    )
    assert r1.status_code == 200 and r2.status_code == 200
    assert r1.json()["anomaly_indices"] == [2]

    # polish --from-anomalies 复用缓存条号，仅送第 2 条
    seen_polish_ids: list[int] = []

    def fake_pol_post(_url, payload, _cfg, **_kw):
        req = json.loads(payload["messages"][1]["content"].split("\n\n")[0])
        seen_polish_ids.extend(r["i"] for r in req["items"])
        return 200, _envelope('{"i":2,"t":"FIXED_2","n":"修"}]}')

    monkeypatch.setattr(ai_client, "_post_cancelable", fake_pol_post)
    rp = client.post(
        "/api/ai/local-batch",
        headers={**AUTH, "X-Kikusub-Command": "local-llm.polish"},
        json={"kind": "polish", "from_anomalies": True, "auto_apply": True},
    )
    assert rp.status_code == 200
    assert seen_polish_ids == [2]
    assert rp.json()["applied"] is True

    # 检查诊断列表与单场诊断报告
    runs_resp = client.get("/api/diagnostics/runs", headers=AUTH)
    assert runs_resp.status_code == 200
    runs_data = runs_resp.json()
    assert runs_data["total_runs"] >= 1

    latest_resp = client.get("/api/diagnostics/runs/latest?events=1", headers=AUTH)
    assert latest_resp.status_code == 200
    raw_diag_text = latest_resp.text
    # 物理零正文校验
    assert "SECRET_LINE_" not in raw_diag_text
    assert "FIXED_2" not in raw_diag_text

    diag_data = latest_resp.json()
    digest = diag_data["digest"]
    alert_codes = {a["code"] for a in digest["anomalies"]}
    assert "DUPLICATE_HEAVY_CALL" in alert_codes
    assert digest["local_llm"]["total_calls"] == 3
    assert "# KikuSub Agent Run Digest" in diag_data["summary_md"]

    # 校验落盘文件权限 0600
    ev_file = Path(digest["files"]["events_jsonl"])
    assert ev_file.is_file()
    if os.name == "posix":
        assert (ev_file.stat().st_mode & 0o777) == 0o600


def test_prefilled_json_missing_outer_bracket_and_trailing_comma():
    """本地模型在 {"items":[ 前缀续写 [[i,"译文"],...]} 时漏闭合外层 ] 应确定性修复。"""
    parsed = ai_client._parse_prefilled_json(
        '{"items":[',
        '[157,"我的小穴也…"],[158,"要开始了哦"]}',
    )
    assert parsed == {"items": [[157, "我的小穴也…"], [158, "要开始了哦"]]}

    parsed2 = ai_client._parse_prefilled_json(
        '{"items":[',
        '[1,"第一句"],[2,"第二句"],]}',
    )
    assert parsed2 == {"items": [[1, "第一句"], [2, "第二句"]]}


def test_local_translate_auto_splits_failing_batch(monkeypatch):
    """单批结构不合规（如漏条）时自动二分拆小就地自愈，绝不整轮 502 丢弃已完成批次。"""
    monkeypatch.setattr(
        ai_local_model,
        "status",
        lambda u, m: {"available": True, "loaded": True, "context_length": 4096},
    )
    cfg = ai_client.AiConfig(
        base_url="http://127.0.0.1:1234/v1",
        model="qwen3.8-27b",
        allow_no_key=True,
    )
    batch_sizes_seen: list[int] = []

    def fake_post(_url, payload, _cfg, **_kw):
        req = json.loads(payload["messages"][1]["content"].split("\n\n")[0])
        ids = [r["i"] for r in req["items"]]
        batch_sizes_seen.append(len(ids))
        # 4 条整批故意漏掉最后 1 条以触发拆分自愈；拆成 2+2 后正常返回
        if len(ids) >= 4:
            arr = ",".join(f'[{i},"译{i}"]' for i in ids[:-1])
            return 200, _envelope(arr + "]}")
        arr = ",".join(f'[{i},"译{i}"]' for i in ids)
        return 200, _envelope(arr + "]}")

    monkeypatch.setattr(ai_client, "_post_cancelable", fake_post)
    prop, warnings, stats = ai_local_batch.run_local_translate(
        ["一", "二", "三", "四"],
        cfg,
        dst_lang="zh-Hans",
        batch_size=4,
        context=4096,
    )
    assert stats["split_recoveries"] == 1
    assert stats["changed"] == 4
    assert [it["after"] for it in prop["items"]] == ["译1", "译2", "译3", "译4"]
    assert 4 in batch_sizes_seen and 2 in batch_sizes_seen


def test_retry_quality_catches_long_sfx_and_keeps_short_real_dialogue():
    """修复双向误判：长拟声标 noisy_sfx，真实短台词与倒计时数字标 clean。"""
    for sfx_line in ("ちゅ…れろ…れろ…", "じゅるっ、じゅるるっ…", "ぺろっ、ぺろぺろ…", "れろれろれろ… ぺろっ"):
        res = retry_quality.assess_retry_cues([{"text": sfx_line}])
        assert res["quality_flag"] == "noisy_sfx", (sfx_line, res)

    for real_short in ("変態…", "ダメ…", "なに?", "出して…", "7", "6", "頭…"):
        res = retry_quality.assess_retry_cues([{"text": real_short}])
        assert res["quality_flag"] == "clean", (real_short, res)


def test_diag_isolates_traces_by_event_time_window(tmp_path: Path):
    """同一天同片两次运行的 traces.jsonl 必须按本次 events 时间窗隔离，不串台。"""
    run_dir = tmp_path / "agent_runs" / "2026-12-06_DEMO"
    run_dir.mkdir(parents=True)
    tr_dir = tmp_path / "local_llm_traces" / "2026-12-06_DEMO"
    tr_dir.mkdir(parents=True)

    # 旧场次（18:00，epoch=1000）与本次（20:40，epoch=10000）混在同一份 traces.jsonl
    (tr_dir / "traces.jsonl").write_text(
        "\n".join(
            [
                json.dumps({"epoch": 1000.0, "kind": "vision", "ok": True, "elapsed_ms": 5000}),
                json.dumps({"epoch": 1005.0, "kind": "anomaly_scan", "ok": True, "elapsed_ms": 4000}),
                json.dumps({"epoch": 10010.0, "kind": "translate", "ok": True, "elapsed_ms": 2000}),
            ]
        )
        + "\n",
        encoding="utf-8",
    )
    events = [
        {"epoch": 10000.0, "timestamp": "2026-12-06 20:40:00", "op": "project", "ok": True, "elapsed_ms": 1},
        {"epoch": 10020.0, "timestamp": "2026-12-06 20:40:20", "op": "local_batch.translate", "ok": True, "elapsed_ms": 2000},
    ]
    digest = agent_diag.build_digest(run_dir, events, output_dir=tmp_path, media_stem="DEMO")
    assert digest["local_llm"]["total_calls"] == 1
    assert set(digest["local_llm"]["by_kind"].keys()) == {"translate"}


def test_agent_diag_run_dir_locks_day_across_midnight(tmp_path: Path, monkeypatch):
    agent_diag._RUN_DAY_CACHE.clear()
    monkeypatch.setattr(agent_diag_paths, "_today_str", lambda: "2026-12-20")
    agent_diag.AgentRunRecorder(tmp_path, media_stem="ep1", run_id="235958-ab12").record(op="cues")

    monkeypatch.setattr(agent_diag_paths, "_today_str", lambda: "2026-12-21")
    agent_diag.AgentRunRecorder(tmp_path, media_stem="ep1", run_id="235958-ab12").record(op="propose")

    runs = [p for p in (tmp_path / "agent_runs").iterdir() if p.is_dir()]
    assert [p.name for p in runs] == ["2026-12-20_235958-ab12_ep1"]
    events_lines = [
        ln
        for ln in (runs[0] / "events.jsonl").read_text(encoding="utf-8").splitlines()
        if ln.strip()
    ]
    assert len(events_lines) == 2
    latest = json.loads((tmp_path / "agent_runs" / "latest.json").read_text(encoding="utf-8"))
    assert latest["run_name"] == "2026-12-20_235958-ab12_ep1"
    assert latest["event_count"] == 2


def test_agent_diag_run_dir_reuses_disk_day_after_cache_clear(tmp_path: Path, monkeypatch):
    (tmp_path / "agent_runs" / "2026-12-20_235958-ab12_ep1").mkdir(parents=True)
    agent_diag._RUN_DAY_CACHE.clear()
    monkeypatch.setattr(agent_diag_paths, "_today_str", lambda: "2026-12-21")

    assert agent_diag.run_dir(tmp_path, "ep1", run_id="235958-ab12").name == "2026-12-20_235958-ab12_ep1"
    assert (
        agent_diag.run_dir(tmp_path, "ep1", day="2026-12-22", run_id="235958-ab12").name
        == "2026-12-22_235958-ab12_ep1"
    )
    assert agent_diag.run_dir(tmp_path, "ep1", run_id="235958-ab12").name == "2026-12-20_235958-ab12_ep1"


def test_cli_timecode_accepts_minutes_ge_60_and_rejects_bad_seconds():
    from tools.kikusub import kikusub

    assert kikusub.parse_timecode("96:47.340") == pytest.approx(5807.34)
    with pytest.raises(Exception):
        kikusub.parse_timecode("12:75")
    with pytest.raises(Exception):
        kikusub.parse_timecode("1:65:00")


def test_qa_batch_adopt_sync_and_handoff_batch_reconcile(v2_client):
    """QA 批量采纳/同步 + Handoff 批量登记联动消项 + 邻句边界避让。"""
    from core.audit import make_audit_payload, write_audit_payload

    client, app, _tmp = v2_client
    session = app.state.sessions.get("s-v2")
    media_path = session.media_path
    session.review_source = {"kind": "transcription", "engine": "qwen", "name": "DASS-TEST.srt"}

    # 预置 4 条 pending 质检项：
    # 1) clean ensemble (不重叠) → adopt 应直接写入核对台并标 done/kept
    # 2) noisy_sfx ensemble → adopt --skip-noisy 应标 skipped/not-speech 不写入
    # 3) 已与现有 #1 (1.0-2.0) 重叠的 coverage → sync 应标 done/filled
    # 4) 空洞 coverage (15.0-18.0) → handoff/batch 登记后应自动联动标 skipped/handoff
    qa_items = [
        {
            "id": "ensemble:10000:12000",
            "kind": "ensemble",
            "group": "miss",
            "start": 10.0,
            "end": 12.0,
            "text": "変態になっちゃったんだもんね…",
            "cues": [{"start": 10.0, "end": 12.0, "text": "変態になっちゃったんだもんね…"}],
        },
        {
            "id": "ensemble:12500:14000",
            "kind": "ensemble",
            "group": "miss",
            "start": 12.5,
            "end": 14.0,
            "text": "ちゅ…れろ…れろ…",
            "cues": [{"start": 12.5, "end": 14.0, "text": "ちゅ…れろ…れろ…"}],
        },
        {
            "id": "coverage:1200:1800",
            "kind": "coverage",
            "group": "miss",
            "start": 1.2,
            "end": 1.8,
            "text": "",
        },
        {
            "id": "coverage:15000:18000",
            "kind": "coverage",
            "group": "miss",
            "start": 15.0,
            "end": 18.0,
            "text": "",
        },
    ]
    payload = make_audit_payload("DASS-TEST.mp4", qa_items, {}, 4, 0, 1, None, engine="qwen", phase="done")
    write_audit_payload(media_path, payload)
    session.set_qa_payload(payload)

    # 1. 批量采纳干净 B 轨 + 跳过纯拟声
    r_adopt = client.post(
        "/api/qa/batch",
        headers=AUTH,
        json={"action": "adopt", "clean_only": True, "skip_noisy": True},
    )
    assert r_adopt.status_code == 200, r_adopt.text
    d_adopt = r_adopt.json()
    assert d_adopt["adopted"] == 1
    assert d_adopt["skipped_noisy"] == 1
    assert d_adopt["cue_count"] == 5
    assert "変態" not in r_adopt.text  # 敏感模式零正文

    # 2. 同步已被现有字幕覆盖的 coverage
    r_sync = client.post("/api/qa/batch", headers=AUTH, json={"action": "sync"})
    assert r_sync.status_code == 200
    assert r_sync.json()["updated"] == 1

    # 3. 批量登记 handoff，联动消除 coverage:15000:18000
    r_ho = client.post(
        "/api/handoff/batch",
        headers=AUTH,
        json={"items": [{"start": 15.0, "end": 18.0, "reason": "三轮重识未收敛"}]},
    )
    assert r_ho.status_code == 201, r_ho.text
    assert r_ho.json()["added"] == 1
    assert r_ho.json()["qa_synced"] == 1

    # 此时全部 4 条 QA 应无 pending 残留
    qa_after = client.get("/api/qa", headers=AUTH).json()
    assert qa_after["counts"]["pending"] == 0
    assert qa_after["statuses"]["coverage:15000:18000"]["resolution"] == "handoff"
