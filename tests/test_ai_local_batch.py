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

    def fake_post(url, payload, conf):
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

    monkeypatch.setattr(ai_client, "_post", fake_post)

    cfg = ai_client.AiConfig(
        base_url="http://127.0.0.1:1234/v1",
        model="qwen3-14b",
        allow_no_key=True,
    )
    glossary = [{"src": "千尋", "dst": "千寻"}]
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
    assert "千尋 => 千寻" in next(iter(systems))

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
    def fake_post(url, payload, conf):
        req = json.loads(payload["messages"][1]["content"].split("\n\n")[0])
        return 200, _envelope(
            {
                "items": [
                    {"i": row["i"], "text": f"FIXED_SECRET_{row['i']}", "note": "修"}
                    for row in req["items"]
                ]
            }
        )

    monkeypatch.setattr(ai_client, "_post", fake_post)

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
    def fake_post(url, payload, conf):
        req = json.loads(payload["messages"][1]["content"].split("\n\n")[0])
        return 200, _envelope(
            {
                "items": [
                    {"i": row["i"], "text": f"SENSITIVE_ZH_{row['i']}", "note": ""}
                    for row in req["items"]
                ]
            }
        )

    monkeypatch.setattr(ai_client, "_post", fake_post)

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
        "_post",
        lambda u, p, c: (200, _envelope({"text": "ARBITRATED_SECRET", "note": "SECRET_NOTE"})),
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
        "_post",
        lambda u, p, c: (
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
