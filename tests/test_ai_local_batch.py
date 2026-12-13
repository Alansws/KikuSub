"""Step 3.3：本地无审查短批处理引擎（core/ai_local_batch.py + POST /api/ai/local-batch）。"""

from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path

import pytest

from core import ai_client, ai_local_batch, ai_local_model

REPO_ROOT = Path(__file__).resolve().parent.parent


def _envelope(payload: dict | str) -> str:
    content = payload if isinstance(payload, str) else json.dumps(payload, ensure_ascii=False)
    return json.dumps({"choices": [{"message": {"content": content}}]}, ensure_ascii=False)


# --------------------------------------------------------------------------- core 纯内核


def test_select_context_tier_thresholds():
    assert ai_local_batch.select_context_tier(500) == 2048
    assert ai_local_batch.select_context_tier(1200) == 2048
    assert ai_local_batch.select_context_tier(1201) == 4096
    assert ai_local_batch.select_context_tier(3000) == 4096
    assert ai_local_batch.select_context_tier(3001) == 8192
    assert ai_local_batch.select_context_tier(5999) == 8192
    assert ai_local_batch.select_context_tier(500, requested_context=4096) == 4096
    with pytest.raises(ValueError):
        ai_local_batch.select_context_tier(500, requested_context=1024)


def test_polish_batches_rolling_context_single_reload_and_single_batch_retry(monkeypatch):
    texts = [f"原文句{i:02d}" for i in range(1, 13)]  # 12 条，batch_size=5 → 3 批（5/5/2）

    load_calls = []

    def fake_status(base_url, model):
        return {
            "available": True,
            "loopback": True,
            "model": model,
            "loaded": True,
            "context_length": 2048,
        }

    def fake_load(base_url, model, context):
        load_calls.append((base_url, model, context))
        return {"ok": True, "reloaded": True, "model": model, "context_length": context}

    monkeypatch.setattr(ai_local_model, "status", fake_status)
    monkeypatch.setattr(ai_local_model, "load", fake_load)

    seen_calls = []
    batch2_failed_once = {"flag": False}

    def fake_post(url, payload, conf, **_kw):
        seen_calls.append(payload)
        user_raw = payload["messages"][1]["content"]
        # 去掉末尾 /no_think 和可能追加的 STRICT_HINT 再解析 JSON
        json_part = user_raw.split("\n\n")[0]
        req = json.loads(json_part)
        items = req["items"]
        first_i = items[0]["i"]
        # 故意让第 2 批（#6..#10）第一次缺条，验证只重试第 2 批而不重跑第 1 批
        if first_i == 6 and not batch2_failed_once["flag"]:
            batch2_failed_once["flag"] = True
            return 200, _envelope({"items": [{"i": 6, "text": "校对06", "note": ""}]})
        resp_items = [
            {"i": row["i"], "text": f"校对{row['i']:02d}", "note": "修"}
            for row in items
        ]
        return 200, _envelope({"items": resp_items})

    monkeypatch.setattr(ai_client, "_post_cancelable", fake_post)

    cfg = ai_client.AiConfig(
        base_url="http://127.0.0.1:1234/v1",
        model="qwen3-14b",
        allow_no_key=True,
    )
    # 2026-12-13（Q1-S1）：本地短批的固定前缀按**通道**投影——
    # 润色通道只拿「原文写法法条」（aliases => canonical），绝不出现中文 target
    # （v1 把中文写进日语轨就是这么来的）。v2 实体卡在这里折叠成同一形状。
    glossary = [{"src": "きおう", "dst": "気圧"}]
    proposal, warnings, stats = ai_local_batch.run_local_polish(
        texts,
        cfg,
        batch_size=5,
        context=4096,
        glossary=glossary,
    )

    # 1) 单次重载不反复卸载
    assert len(load_calls) == 1
    assert load_calls[0][2] == 4096
    assert stats["reloaded"] is True
    assert stats["context_length"] == 4096
    assert stats["batch_count"] == 3
    assert stats["changed"] == 12

    # 2) 共发出 4 次请求（批1 + 批2失败 + 批2重试 + 批3），且所有请求 system 字节级一致（命中 KV Prefix Cache）
    assert len(seen_calls) == 4
    systems = {call["messages"][0]["content"] for call in seen_calls}
    assert len(systems) == 1
    assert "きおう => 気圧" in next(iter(systems))
    assert "千寻" not in next(iter(systems))

    # 3) 3 句滚动上下文：第 1 批为空；第 2 批带批 1 末尾 3 句已校对文本；第 3 批带批 2 末尾 3 句
    req_b1 = json.loads(seen_calls[0]["messages"][1]["content"].split("\n\n")[0])
    req_b2 = json.loads(seen_calls[1]["messages"][1]["content"].split("\n\n")[0])
    req_b3 = json.loads(seen_calls[3]["messages"][1]["content"].split("\n\n")[0])
    assert req_b1["context_before"] == []
    assert req_b2["context_before"] == ["校对03", "校对04", "校对05"]
    assert req_b3["context_before"] == ["校对08", "校对09", "校对10"]
    # Qwen 模型自动带 /no_think
    assert seen_calls[0]["messages"][1]["content"].endswith("/no_think")

    # 4) 第 2 批记录了 retries=1
    assert [b["retries"] for b in stats["batch_stats"]] == [0, 1, 0]
    assert len(proposal["items"]) == 12
    assert proposal["items"][0]["after"] == "校对01"


def test_ensure_local_context_noop_when_already_satisfied(monkeypatch):
    load_calls = []
    monkeypatch.setattr(
        ai_local_model,
        "status",
        lambda u, m: {"available": True, "loaded": True, "context_length": 4096},
    )
    monkeypatch.setattr(ai_local_model, "load", lambda u, m, c: load_calls.append(c))

    info = ai_local_batch.ensure_local_context("http://127.0.0.1:1234/v1", "m", 2048, explicit=False)
    assert info["reloaded"] is False
    assert info["context_length"] == 4096
    assert load_calls == []


def test_core_ai_local_batch_boundary_clean_import():
    code = (
        "import sys, core.ai_local_batch\n"
        "leak = [m for m in ('fastapi', 'starlette', 'uvicorn', 'gradio') if m in sys.modules]\n"
        "sys.exit(1 if leak else 0)\n"
    )
    proc = subprocess.run([sys.executable, "-c", code], cwd=str(REPO_ROOT), capture_output=True)
    assert proc.returncode == 0, proc.stderr.decode("utf-8", "replace")


# --------------------------------------------------------------------------- /api/ai/local-batch 路由


pytest.importorskip("fastapi")
from fastapi.testclient import TestClient  # noqa: E402
from server.app import create_app  # noqa: E402
from server.config import ServerConfig  # noqa: E402

TOKEN = "batch-token"
AUTH = {"Authorization": f"Bearer {TOKEN}", "X-Kikusub-Actor": "cli"}

SECRET_CUES = [
    {"start": 0.5, "end": 1.5, "text": "SENSITIVE_LINE_ALPHA"},
    {"start": 2.0, "end": 3.0, "text": "SENSITIVE_LINE_BETA"},
    {"start": 3.5, "end": 4.5, "text": "SENSITIVE_LINE_GAMMA"},
    {"start": 5.0, "end": 6.0, "text": "SENSITIVE_LINE_DELTA"},
]


@pytest.fixture()
def batch_app(tmp_path: Path, monkeypatch):
    settings_file = tmp_path / "settings.json"
    settings_file.write_text(
        json.dumps(
            {
                "ai_arbitrate_base_url": "http://127.0.0.1:1234/v1",
                "ai_arbitrate_model": "qwen3-14b",
            }
        ),
        encoding="utf-8",
    )
    # 默认 mock LM Studio 已加载 4096，避免联网
    monkeypatch.setattr(
        ai_local_model,
        "status",
        lambda u, m: {"available": True, "loaded": True, "context_length": 4096},
    )
    app = create_app(
        ServerConfig(
            token=TOKEN,
            output_dir=tmp_path,
            settings_path=settings_file,
        )
    )
    client = TestClient(app)
    media = tmp_path / "ep.mp4"
    media.write_bytes(b"v")
    mid = client.post("/api/media", headers=AUTH, json={"path": str(media)}).json()["id"]
    client.post("/api/session/bind", headers=AUTH, json={"media_id": mid})
    client.post("/api/cues", headers=AUTH, json={"cues": SECRET_CUES})
    client.post("/api/session/mode", headers=AUTH, json={"mode": "sensitive", "remember": False})
    return client


def test_local_batch_polish_auto_apply_undo_and_zero_leak(batch_app, monkeypatch):
    def fake_post(url, payload, conf, **_kw):
        req = json.loads(payload["messages"][1]["content"].split("\n\n")[0])
        return 200, _envelope(
            {
                "items": [
                    {"i": row["i"], "text": f"FIXED_SECRET_{row['i']}", "note": "修"}
                    for row in req["items"]
                ]
            }
        )

    monkeypatch.setattr(ai_client, "_post_cancelable", fake_post)

    res = batch_app.post(
        "/api/ai/local-batch",
        headers=AUTH,
        json={
            "kind": "polish",
            "from_index": 1,
            "to_index": 4,
            "batch_size": 2,
            "auto_apply": True,
        },
    )
    assert res.status_code == 200, res.text
    body_text = res.text
    # 敏感模式：响应中绝不允许出现原台词或改后敏感台词
    for forbidden in ("SENSITIVE_LINE_", "FIXED_SECRET_"):
        assert forbidden not in body_text
    data = res.json()
    assert data["sensitive"] is True
    assert data["redacted"] is True
    assert data["applied"] is True
    assert data["changed"] == 4
    assert data["batch_count"] == 2
    assert Path(data["proposal_path"]).exists()

    # 验证核对台实际已更新且时间轴精确不变（D-1）
    cues_after = batch_app.get("/api/cues", headers=AUTH).json()["cues"]
    assert [c["text"] for c in cues_after] == [
        "FIXED_SECRET_1",
        "FIXED_SECRET_2",
        "FIXED_SECRET_3",
        "FIXED_SECRET_4",
    ]
    assert [(c["start"], c["end"]) for c in cues_after] == [
        (c["start"], c["end"]) for c in SECRET_CUES
    ]

    # 一步 undo 完整恢复原文
    undo_res = batch_app.post("/api/cues/undo", headers=AUTH)
    assert undo_res.status_code == 200
    cues_restored = batch_app.get("/api/cues", headers=AUTH).json()["cues"]
    assert [c["text"] for c in cues_restored] == [c["text"] for c in SECRET_CUES]


def test_local_batch_translate_auto_apply_and_zero_leak(batch_app, monkeypatch):
    def fake_post(url, payload, conf, **_kw):
        req = json.loads(payload["messages"][1]["content"].split("\n\n")[0])
        return 200, _envelope(
            {
                "items": [
                    {"i": row["i"], "text": f"SENSITIVE_ZH_{row['i']}", "note": ""}
                    for row in req["items"]
                ]
            }
        )

    monkeypatch.setattr(ai_client, "_post_cancelable", fake_post)

    res = batch_app.post(
        "/api/ai/local-batch",
        headers=AUTH,
        json={
            "kind": "translate",
            "dst_lang": "zh-Hans",
            "batch_size": 2,
            "auto_apply": True,
        },
    )
    assert res.status_code == 200, res.text
    assert "SENSITIVE_LINE_" not in res.text
    assert "SENSITIVE_ZH_" not in res.text
    assert res.json()["applied"] is True

    # 原文不动（D-3），译文轨已写入
    cues_now = batch_app.get("/api/cues", headers=AUTH).json()["cues"]
    assert [c["text"] for c in cues_now] == [c["text"] for c in SECRET_CUES]
    tr = batch_app.get("/api/translations", headers=AUTH).json()["items"][0]
    assert tr["lang"] == "zh-Hans"
    assert tr["texts"] == ["SENSITIVE_ZH_1", "SENSITIVE_ZH_2", "SENSITIVE_ZH_3", "SENSITIVE_ZH_4"]


def test_local_batch_arbitrate_and_anomaly_scan_zero_leak(batch_app, monkeypatch):
    # 1) arbitrate
    monkeypatch.setattr(
        ai_client,
        "_post_cancelable",
        lambda u, p, c, **_kw: (200, _envelope({"text": "ARBITRATED_SECRET", "note": "SECRET_NOTE"})),
    )
    r_arb = batch_app.post(
        "/api/ai/local-batch",
        headers=AUTH,
        json={"kind": "arbitrate", "indices": [2], "auto_apply": True},
    )
    assert r_arb.status_code == 200, r_arb.text
    assert "SENSITIVE_LINE_" not in r_arb.text
    assert "ARBITRATED_SECRET" not in r_arb.text
    assert "SECRET_NOTE" not in r_arb.text
    assert r_arb.json()["items"] == [
        {
            "i": 2,
            "changed": True,
            "char_count_before": len("SENSITIVE_LINE_BETA"),
            "char_count_after": len("ARBITRATED_SECRET"),
        }
    ]
    assert batch_app.get("/api/cues", headers=AUTH).json()["cues"][1]["text"] == "ARBITRATED_SECRET"

    # 2) anomaly_scan
    monkeypatch.setattr(
        ai_client,
        "_post_cancelable",
        lambda u, p, c, **_kw: (
            200,
            _envelope(
                {
                    "anomalies": [
                        {
                            "i": 3,
                            "kind": "repetition",
                            "severity": "high",
                            "quote": "LEAKED_QUOTE_MUST_DROP",
                        }
                    ]
                }
            ),
        ),
    )
    r_scan = batch_app.post(
        "/api/ai/local-batch",
        headers=AUTH,
        json={"kind": "anomaly_scan", "batch_size": 4},
    )
    assert r_scan.status_code == 200, r_scan.text
    assert "LEAKED_QUOTE_MUST_DROP" not in r_scan.text
    assert r_scan.json()["anomalies"] == [{"i": 3, "kind": "repetition", "severity": "high"}]


def test_local_batch_blocks_remote_even_with_allow_remote_in_sensitive_mode(batch_app):
    res = batch_app.post(
        "/api/ai/local-batch",
        headers=AUTH,
        json={
            "kind": "polish",
            "base_url": "https://api.deepseek.com/v1",
            "model": "deepseek-chat",
            "allow_remote": True,
        },
    )
    assert res.status_code == 403


# ---------------------------------------------------------------------------
# Phase 3 Step 3.2：仲裁读音防脑补守卫 + 邻句吃句/重复拦截 + Prompt 增强
# ---------------------------------------------------------------------------


def test_arbitrate_rejects_hallucination_when_a_and_b_share_sound(monkeypatch):
    """#368 现场：A=シコシコシコシコ… B=しこしこ、しこしこ… 模型脑补成 しごいてあげる → 拒收保 A。"""
    monkeypatch.setattr(
        ai_client,
        "_post_cancelable",
        lambda u, p, c, **_kw: (200, _envelope({"text": "しごいてあげる", "note": "脑补"})),
    )
    cfg = ai_client.AiConfig(
        base_url="http://127.0.0.1:1234/v1",
        model="qwen3-27b",
        allow_no_key=True,
    )
    results, warnings, stats = ai_local_batch.run_local_arbitrate(
        ["前句", "シコシコシコシコ…", "後句"],
        [2],
        cfg,
        b_refs={2: "しこしこ、しこしこ…"},
        ensure_context=False,
    )
    assert stats["rejected_hallucinations"] == 1
    assert stats["changed"] == 0
    assert results[0]["after"] == "シコシコシコシコ…"
    assert results[0]["changed"] is False
    assert results[0]["rejected_reason"] == "hallucination"
    assert any("#2" in w for w in warnings)


def test_arbitrate_allows_same_sound_kana_choice_and_blocks_neighbor_dup(monkeypatch):
    """允许从 A/B 中择一写法（如改平假名），但拦截把 #2 改得与 #1 完全重复（#332+#333 现场）。"""
    responses = iter(
        [
            {"text": "しこしこしこしこ…", "note": "选平假名"},
            {"text": "私の手まんこで気持ちいいの?", "note": "误复制上句"},
        ]
    )
    monkeypatch.setattr(
        ai_client,
        "_post_cancelable",
        lambda u, p, c, **_kw: (200, _envelope(next(responses))),
    )
    cfg = ai_client.AiConfig(
        base_url="http://127.0.0.1:1234/v1",
        model="qwen3-27b",
        allow_no_key=True,
    )
    texts = [
        "シコシコシコシコ…",
        "私の手まんこで気持ちいいの?",
        "気持ちいいの…",
    ]
    results, warnings, stats = ai_local_batch.run_local_arbitrate(
        texts,
        [1, 3],
        cfg,
        b_refs={1: "しこしこ、しこしこ…", 3: "私の手まんこで気持ちいいの?"},
        ensure_context=False,
    )
    # #1 合法择一写法 → 放行
    assert results[0]["after"] == "しこしこしこしこ…"
    assert results[0]["changed"] is True
    # #3 被改得与 #2 完全一致 → 拦截保留原稿
    assert results[1]["after"] == "気持ちいいの…"
    assert results[1]["changed"] is False
    assert results[1]["rejected_reason"] == "neighbor_dup"
    assert stats["rejected_hallucinations"] == 0
    assert stats["rejected_neighbor_dup"] == 1
    assert stats["changed"] == 1
    assert any("#3" in w for w in warnings)


def test_polish_rejects_swallowing_next_cue_and_keeps_valid_edits(monkeypatch):
    """#441–442 现场：润色把 #1 改成吞并 #2（見て…ここ…）的句子 → 拒收 #1，合法修改仍放行。"""
    def fake_post(url, payload, conf, **_kw):
        return 200, _envelope(
            {
                "edits": [
                    {"i": 1, "t": "そう…いっぱい見て、ここ…", "n": "误吃下句"},
                    {"i": 3, "t": "しゅこしゅこ…", "n": "近音拟声"},
                ]
            }
        )

    monkeypatch.setattr(ai_client, "_post_cancelable", fake_post)
    cfg = ai_client.AiConfig(
        base_url="http://127.0.0.1:1234/v1",
        model="qwen3-27b",
        allow_no_key=True,
    )
    texts = ["そう…いっぱい…", "見て…ここ…", "しかしか…"]
    proposal, warnings, stats = ai_local_batch.run_local_polish(
        texts,
        cfg,
        b_refs={3: "しゅこしゅこ…"},
        ensure_context=False,
    )
    assert stats["rejected_neighbor_dup"] == 1
    assert stats["rejected_neighbor_dup_indices"] == [1]
    assert proposal["items"][0]["after"] == "そう…いっぱい…"
    assert proposal["items"][1]["after"] == "見て…ここ…"
    assert proposal["items"][2]["after"] == "しゅこしゅこ…"
    assert stats["changed"] == 1
    assert any("#1" in w for w in warnings)


def test_polish_and_translate_system_prompts_include_phase3_guidance():
    polish_sys = ai_local_batch.build_batch_system("polish", lang="ja", dual=True)
    assert "しゅこしゅこ" in polish_sys
    assert "不得合并相邻条的文字进同一条" in polish_sys

    trans_sys = ai_local_batch.build_batch_system("translate", dst_lang="zh-Hans")
    assert "省略号衔接" in trans_sys
    assert "不要把原文句尾的「…」机械复制成中文句尾「……」" in trans_sys


# ---------------------------------------------------------------------------
# Phase 3 Step 3.3：本地模型局部结构整理（local-llm structure）
# ---------------------------------------------------------------------------


def test_run_local_structure_skips_with_zero_llm_calls_when_clean(monkeypatch):
    from core.subtitles import SubtitleCue

    called = {"n": 0}

    def fail_post(*args, **kwargs):
        called["n"] += 1
        raise AssertionError("零碎片时不该调用本地模型")

    monkeypatch.setattr(ai_client, "_post_cancelable", fail_post)
    cfg = ai_client.AiConfig(
        base_url="http://127.0.0.1:1234/v1",
        model="qwen3-27b",
        allow_no_key=True,
    )
    cues = [
        SubtitleCue(0.0, 2.0, "おはよう、元気？"),
        SubtitleCue(3.0, 5.0, "今日はいい天気だね"),
    ]
    res, warnings, stats = ai_local_batch.run_local_structure(
        cues, cfg, ensure_context=False
    )
    assert res["skipped"] is True
    assert res["reason"] == "no_structure_issues"
    assert called["n"] == 0
    assert stats["batch_count"] == 0
    assert len(res["new_scope_cues"]) == 2


def test_run_local_structure_filters_unsafe_ops_and_applies_via_ai_structure(monkeypatch):
    from core.subtitles import SubtitleCue

    seen_contexts: list[int] = []
    monkeypatch.setattr(
        ai_local_model,
        "status",
        lambda u, m: {"available": True, "loaded": True, "context_length": 2048},
    )

    def fake_load(u, m, ctx):
        seen_contexts.append(ctx)
        return {"ok": True, "reloaded": True, "model": m, "context_length": ctx}

    monkeypatch.setattr(ai_local_model, "load", fake_load)

    def fake_post(url, payload, conf, **_kw):
        # 故意混入被禁用的 insert/retime，验证白名单会安全丢弃
        return 200, _envelope(
            {
                "ops": [
                    {"op": "merge", "from": 11, "to": 12, "text": "キルスレの音…", "reason": "零间隙碎片"},
                    {"op": "delete", "i": 14, "reason": "紧邻重复"},
                    {"op": "insert", "after": 12, "start": 3.0, "end": 3.5, "text": "禁止新增"},
                    {"op": "retime", "i": 13, "start": 0.0, "end": 1.0},
                ]
            }
        )

    monkeypatch.setattr(ai_client, "_post_cancelable", fake_post)
    cfg = ai_client.AiConfig(
        base_url="http://127.0.0.1:1234/v1",
        model="qwen3-27b",
        allow_no_key=True,
    )
    cues = [
        SubtitleCue(0.0, 1.5, "キルスレの"),
        SubtitleCue(1.5, 2.2, "音…"),
        SubtitleCue(4.0, 6.0, "気持ちいい…"),
        SubtitleCue(6.2, 7.5, "気持ちいい…"),
    ]
    res, warnings, stats = ai_local_batch.run_local_structure(
        cues, cfg, cue_span=(11, 14), ensure_context=True
    )
    # 默认至少切到 4096 档位
    assert seen_contexts == [4096]
    assert stats["context_length"] == 4096
    assert stats["dropped_unsafe_ops"] == 2
    assert stats["ops_count"] == 2
    assert stats["op_counts"] == {"merge": 1, "delete": 1, "replace_text": 0}
    assert [c.text for c in res["new_scope_cues"]] == ["キルスレの音…", "気持ちいい…"]
    assert res["new_scope_cues"][0].start == 0.0 and res["new_scope_cues"][0].end == 2.2


def test_local_batch_structure_route_zero_leak_single_undo_and_preserves_other_chapter_tr(
    tmp_path: Path, monkeypatch
):
    settings_file = tmp_path / "settings.json"
    settings_file.write_text(
        json.dumps(
            {
                "ai_arbitrate_base_url": "http://127.0.0.1:1234/v1",
                "ai_arbitrate_model": "qwen3-27b",
            }
        ),
        encoding="utf-8",
    )
    monkeypatch.setattr(
        ai_local_model,
        "status",
        lambda u, m: {"available": True, "loaded": True, "context_length": 4096},
    )
    app = create_app(
        ServerConfig(token=TOKEN, output_dir=tmp_path, settings_path=settings_file)
    )
    client = TestClient(app)
    media = tmp_path / "ep.mp4"
    media.write_bytes(b"v")
    mid = client.post("/api/media", headers=AUTH, json={"path": str(media)}).json()["id"]
    client.post("/api/session/bind", headers=AUTH, json={"media_id": mid})
    orig_cues = [
        {"start": 0.0, "end": 2.0, "text": "CH1_SECRET_LINE"},
        {"start": 10.0, "end": 11.5, "text": "CH2_SECRET_の"},
        {"start": 11.5, "end": 12.2, "text": "音"},
        {"start": 15.0, "end": 15.08, "text": "CH2_SLIVER_SECRET"},
    ]
    client.post("/api/cues", headers=AUTH, json={"cues": orig_cues})
    # 给第 1 条（第一章）挂上译文，第二章（#2–#4）留空：第二章结构合并不能破坏第一章译文
    session = next(iter(app.state.sessions._sessions.values()))
    from server.sessions import TranslationTrack

    session.translations["zh-Hans"] = TranslationTrack(
        lang="zh-Hans",
        texts=["第一章译文", "", "", ""],
        base=["CH1_SECRET_LINE", "CH2_SECRET_の", "音", "CH2_SLIVER_SECRET"],
    )
    client.post("/api/session/mode", headers=AUTH, json={"mode": "sensitive", "remember": False})

    monkeypatch.setattr(
        ai_client,
        "_post_cancelable",
        lambda u, p, c, **_kw: (
            200,
            _envelope(
                {
                    "ops": [
                        {"op": "merge", "from": 2, "to": 3, "text": "MERGED_SECRET_TEXT", "reason": "零间隙"},
                        {"op": "delete", "i": 4, "reason": "超短碎片"},
                    ]
                }
            ),
        ),
    )

    res = client.post(
        "/api/ai/local-batch",
        headers=AUTH,
        json={
            "kind": "structure",
            "from_index": 2,
            "to_index": 4,
            "context": 4096,
            "auto_apply": True,
        },
    )
    assert res.status_code == 200, res.text
    for secret in ("CH1_SECRET", "CH2_SECRET", "CH2_SLIVER", "MERGED_SECRET"):
        assert secret not in res.text
    data = res.json()
    assert data["sensitive"] is True
    assert data["redacted"] is True
    assert data["applied"] is True
    assert data["input_count"] == 3
    assert data["output_count"] == 1
    assert data["total_cues_after"] == 2
    assert Path(data["trace_html"]).exists()

    # 第一章原句与译文完好保留，第二章 3 条合并/清理为 1 条
    cues_now = client.get("/api/cues", headers=AUTH).json()["cues"]
    assert [c["text"] for c in cues_now] == ["CH1_SECRET_LINE", "MERGED_SECRET_TEXT"]
    tr_now = client.get("/api/translations", headers=AUTH).json()["items"][0]
    assert tr_now["texts"][0] == "第一章译文"
    assert len(tr_now["texts"]) == 2

    # 一步 undo 完整撤回
    undo_res = client.post("/api/cues/undo", headers=AUTH)
    assert undo_res.status_code == 200
    cues_restored = client.get("/api/cues", headers=AUTH).json()["cues"]
    assert [c["text"] for c in cues_restored] == [c["text"] for c in orig_cues]


def test_local_batch_arbitrate_polish_translate_each_push_single_history_entry(
    batch_app, monkeypatch
):
    """Step 5.2：local-llm arbitrate / polish / translate 应用时各只占 1 格历史栈，单次 undo 即干净回退。"""
    from core import ai_local_batch

    # 1) arbitrate
    batch_app.post(
        "/api/cues",
        headers=AUTH,
        json={
            "cues": [
                {"start": 0.0, "end": 2.0, "text": "元の台詞一"},
                {"start": 2.0, "end": 4.0, "text": "元の台詞二"},
            ],
            "label": "初始稿",
        },
    )
    monkeypatch.setattr(
        ai_local_batch,
        "ensure_local_context",
        lambda *_a, **_kw: {"checked": True, "reloaded": False, "context_length": 4096},
    )

    def fake_arb_post(_url, _payload, _cfg, **_kw):
        body = '{"text":"仲裁後の台詞一","note":"采信"}'
        return 200, json.dumps(
            {
                "choices": [{"message": {"content": body}, "finish_reason": "stop"}],
                "usage": {"prompt_tokens": 80, "completion_tokens": 15},
            }
        )

    monkeypatch.setattr(ai_client, "_post_cancelable", fake_arb_post)
    h0 = batch_app.get("/api/cues/history", headers=AUTH).json()
    arb_res = batch_app.post(
        "/api/ai/local-batch",
        headers=AUTH,
        json={"kind": "arbitrate", "indices": [1], "auto_apply": True},
    )
    assert arb_res.status_code == 200, arb_res.text
    assert arb_res.json()["applied"] is True
    h1 = batch_app.get("/api/cues/history", headers=AUTH).json()
    assert h1["cursor"] == h0["cursor"] + 1, "arbitrate 只应压入 1 步历史"
    assert len(h1["items"]) == h1["cursor"] + 1
    assert batch_app.post("/api/cues/undo", headers=AUTH).status_code == 200
    assert batch_app.get("/api/cues", headers=AUTH).json()["cues"][0]["text"] == "元の台詞一"

    # 2) polish
    def fake_polish_post(_url, _payload, _cfg, **_kw):
        body = '{"edits":[{"i":1,"t":"潤色後の台詞一","n":"修"}]}'
        return 200, json.dumps(
            {
                "choices": [{"message": {"content": body}, "finish_reason": "stop"}],
                "usage": {"prompt_tokens": 100, "completion_tokens": 20},
            }
        )

    monkeypatch.setattr(ai_client, "_post_cancelable", fake_polish_post)
    hp0 = batch_app.get("/api/cues/history", headers=AUTH).json()
    pol_res = batch_app.post(
        "/api/ai/local-batch",
        headers=AUTH,
        json={"kind": "polish", "auto_apply": True},
    )
    assert pol_res.status_code == 200, pol_res.text
    assert pol_res.json()["applied"] is True
    hp1 = batch_app.get("/api/cues/history", headers=AUTH).json()
    assert hp1["cursor"] == hp0["cursor"] + 1, "polish 只应压入 1 步历史"
    assert len(hp1["items"]) == hp1["cursor"] + 1
    assert batch_app.post("/api/cues/undo", headers=AUTH).status_code == 200
    assert batch_app.get("/api/cues", headers=AUTH).json()["cues"][0]["text"] == "元の台詞一"

    # 3) translate
    def fake_tr_post(_url, _payload, _cfg, **_kw):
        body = '{"items":[[1,"中文译文一"],[2,"中文译文二"]]}'
        return 200, json.dumps(
            {
                "choices": [{"message": {"content": body}, "finish_reason": "stop"}],
                "usage": {"prompt_tokens": 100, "completion_tokens": 20},
            }
        )

    monkeypatch.setattr(ai_client, "_post_cancelable", fake_tr_post)
    ht0 = batch_app.get("/api/cues/history", headers=AUTH).json()
    tr_res = batch_app.post(
        "/api/ai/local-batch",
        headers=AUTH,
        json={"kind": "translate", "dst_lang": "zh-Hans", "auto_apply": True},
    )
    assert tr_res.status_code == 200, tr_res.text
    assert tr_res.json()["applied"] is True
    ht1 = batch_app.get("/api/cues/history", headers=AUTH).json()
    assert ht1["cursor"] == ht0["cursor"] + 1, "translate 只应压入 1 步历史"
    assert len(ht1["items"]) == ht1["cursor"] + 1
    assert batch_app.post("/api/cues/undo", headers=AUTH).status_code == 200
    assert batch_app.get("/api/translations", headers=AUTH).json()["items"] == []


def test_local_arbitrate_keeps_original_when_model_echoes_romaji(monkeypatch):
    """模型只回吐罗马音时，批次车道保留原稿，绝不把拉丁串写进字幕。

    2026-12-09 用户报障：核对台里给罗马音线索，模型回
    `Hola, Kong Na Ji Su Lu No`，采纳后污染 A 版并拖垮下一轮。
    """
    calls = {"n": 0}

    def fake_post(url, payload, conf, **_kw):
        calls["n"] += 1
        return 200, _envelope({"text": "Hola, Kong Na Ji Su Lu No", "note": "回吐线索"})

    monkeypatch.setattr(ai_client, "_post_cancelable", fake_post)

    cfg = ai_client.AiConfig(
        base_url="http://127.0.0.1:1234/v1", model="qwen3-local", allow_no_key=True
    )
    items, warnings, stats = ai_local_batch.run_local_arbitrate(
        ["ほら、こんなに…するの"],
        [1],
        cfg,
        lang="ja",
        hint="hola kong na ji su lu no",
        ensure_context=False,
    )
    # 定向重问一次后仍回吐 → 保留原稿，标记未改动。
    assert calls["n"] == 2
    assert items[0]["after"] == "ほら、こんなに…するの"
    assert items[0]["changed"] is False
    assert "罗马音" in items[0]["note"]


def test_local_arbitrate_accepts_japanese_answer_for_romaji_hint(monkeypatch):
    """正常路径：给了罗马音线索，模型给出日语表记就照常采纳。"""

    def fake_post(url, payload, conf, **_kw):
        return 200, _envelope({"text": "ほら、こんなに…するの", "note": "空耳还原"})

    monkeypatch.setattr(ai_client, "_post_cancelable", fake_post)
    cfg = ai_client.AiConfig(
        base_url="http://127.0.0.1:1234/v1", model="qwen3-local", allow_no_key=True
    )
    items, _warnings, _stats = ai_local_batch.run_local_arbitrate(
        [""],
        [1],
        cfg,
        lang="ja",
        hint="hola kong na ji su lu no",
        ensure_context=False,
    )
    assert items[0]["after"] == "ほら、こんなに…するの"
    assert items[0]["changed"] is True


# --------------------------------------------------------------------------- 风格库接入（2026-12-13 / S-B1）


def test_local_translate_injects_style_and_bumps_used(monkeypatch, tmp_path: Path):
    """本地短批翻译必须真的带上风格示例，并把命中数写回库。

    用户 2026-12-13 的实测：52 条样本 `used_count` 全为 0——因为敏感片主力走的
    就是本地短批，而这条通道此前完全没有 `style_profile`。
    """
    style_path = tmp_path / "style.json"
    style_path.write_text(
        json.dumps(
            {
                "version": 1,
                "active_profile": "default",
                "profiles": [
                    {
                        "id": "default",
                        "name": "通用默认",
                        "description": "",
                        "max_inject": 12,
                        "max_pinned": 5,
                    }
                ],
                "examples": [
                    {
                        "id": "sty_pin",
                        "jp": "すっごい立ってるわ",
                        "bad_zh": "翘得好厉害呀",
                        "good_zh": "勃起得好厉害",
                        "pinned": True,
                    },
                    {
                        "id": "sty_plain",
                        "jp": "気持ちいい",
                        "bad_zh": "爽",
                        "good_zh": "舒服",
                    },
                ],
                "term_prefs": [
                    {
                        "id": "tp_1",
                        "profile": "default",
                        "jp": "我慢",
                        "prefer": "忍耐",
                        "avoid": ["憋"],
                    }
                ],
                "film_metrics": [],
            },
            ensure_ascii=False,
        ),
        encoding="utf-8",
    )
    monkeypatch.setenv("KIKUSUB_STYLE_MEMORY_PATH", str(style_path))

    monkeypatch.setattr(
        ai_local_model,
        "status",
        lambda u, m: {"available": True, "loaded": True, "context_length": 4096},
    )
    seen: list[dict] = []

    def fake_post(url, payload, conf, **_kw):
        seen.append(payload)
        user_raw = payload["messages"][1]["content"]
        req = json.loads(user_raw.split("\n\n")[0])
        items = [
            {"i": row["i"], "text": f"我慢する{row['i']}", "note": ""} for row in req["items"]
        ]
        return 200, _envelope({"items": items})

    monkeypatch.setattr(ai_client, "_post_cancelable", fake_post)

    cfg = ai_client.AiConfig(
        base_url="http://127.0.0.1:1234/v1", model="qwen3-14b", allow_no_key=True
    )
    # 台词里带上示例的词根，动态召回才命中（召回按本批文本打分，宁缺勿滥）
    proposal, _warnings, stats = ai_local_batch.run_local_translate(
        ["我慢する1 気持ちいい", "我慢する2 気持ちいい"],
        cfg,
        dst_lang="zh-Hans",
        batch_size=5,
        context=4096,
        style_profile="default",
    )

    # 1) 固定前缀（词偏好 + 黄金置顶）在 system 里，且两次请求字节级一致
    systems = {call["messages"][0]["content"] for call in seen}
    assert len(systems) == 1
    system = next(iter(systems))
    assert "我慢 → 忍耐" in system
    assert "すっごい立ってるわ" in system

    # 2) 动态示例进 user 消息（不在 system 里重复一遍）
    user_msgs = [call["messages"][1]["content"] for call in seen]
    assert any("気持ちいい" in msg for msg in user_msgs)
    assert all("気持ちいい" not in system for _ in [0])

    # 3) 命中数真的写回了库
    stored = json.loads(style_path.read_text(encoding="utf-8"))
    used = {row["id"]: row["used_count"] for row in stored["examples"]}
    assert used["sty_plain"] >= 1, "动态召回的示例必须计一次命中"
    assert stats.get("style_hits", 0) >= 1
    assert len(proposal["items"]) == 2


def test_local_translate_without_style_profile_stays_clean(monkeypatch):
    """不传 `style_profile` 时 system 与 user 都不得出现任何风格块（默认关闭）。"""
    monkeypatch.setattr(
        ai_local_model,
        "status",
        lambda u, m: {"available": True, "loaded": True, "context_length": 2048},
    )
    seen: list[dict] = []

    def fake_post(url, payload, conf, **_kw):
        seen.append(payload)
        req = json.loads(payload["messages"][1]["content"].split("\n\n")[0])
        items = [{"i": row["i"], "text": f"訳{row['i']}", "note": ""} for row in req["items"]]
        return 200, _envelope({"items": items})

    monkeypatch.setattr(ai_client, "_post_cancelable", fake_post)
    cfg = ai_client.AiConfig(
        base_url="http://127.0.0.1:1234/v1", model="qwen3-14b", allow_no_key=True
    )
    ai_local_batch.run_local_translate(["あ", "い"], cfg, dst_lang="zh-Hans", batch_size=5)
    for call in seen:
        assert "翻译风格" not in call["messages"][0]["content"]
        assert "翻译风格" not in call["messages"][1]["content"]
