"""本地模型留痕、视觉能力拦截、ASR 错峰卸载、防并发锁与 MM:SS 时间码回归测试。"""

from __future__ import annotations

import json
import os
import threading
from pathlib import Path

import pytest

from core import ai_client, ai_local_batch, ai_local_model, ai_trace, handoff
from core.subtitles import SubtitleCue


def test_ai_local_model_reports_vision_capability(monkeypatch):
    def fake_models(_base_url, timeout=4.0):
        return [
            {
                "key": "text-only-27b",
                "loaded_instances": [{"id": "t1", "config": {"context_length": 4096}}],
                "max_context_length": 262144,
                "capabilities": {"vision": False},
            },
            {
                "key": "vlm-27b",
                "loaded_instances": [],
                "max_context_length": 131072,
                "capabilities": {"vision": True},
            },
        ]

    monkeypatch.setattr(ai_local_model, "_models", fake_models)
    st_text = ai_local_model.status("http://127.0.0.1:1234/v1", "text-only-27b")
    assert st_text["available"] is True
    assert st_text["vision"] is False

    st_vlm = ai_local_model.status("http://127.0.0.1:1234/v1", "vlm-27b")
    assert st_vlm["available"] is True
    assert st_vlm["vision"] is True


def test_local_polish_dual_system_prompt_mentions_b_reference():
    sys_single = ai_local_batch.build_batch_system("polish", lang="ja", dual=False)
    sys_dual = ai_local_batch.build_batch_system("polish", lang="ja", dual=True)
    assert '"b"' not in sys_single
    assert '"b"' in sys_dual
    assert "第二引擎" in sys_dual


def test_ai_trace_records_full_context_images_and_html(tmp_path: Path, monkeypatch):
    recorder = ai_trace.LocalTraceRecorder(tmp_path, media_stem="ep01", actor="cli", day="2026-12-04")
    cfg = ai_client.AiConfig(
        base_url="http://127.0.0.1:1234/v1",
        model="qwen-vlm",
        api_key="super-secret-should-never-appear",
        allow_no_key=True,
    )

    def fake_post(_url, _payload, _cfg, **_kw):
        return (
            200,
            json.dumps(
                {
                    "choices": [
                        {
                            "message": {
                                "content": '{"items":[{"i":1,"text":"おはよう","note":""}]}',
                                "reasoning_content": "checking kana",
                            }
                        }
                    ],
                    "usage": {"prompt_tokens": 120, "completion_tokens": 30},
                },
                ensure_ascii=False,
            ),
        )

    monkeypatch.setattr(ai_client, "_post_cancelable", fake_post)
    out = ai_client.chat_json(
        cfg,
        "固定系统提示词",
        '{"items":[{"i":1,"text":"おはよー"}]}',
        on_exchange=recorder.make_hook(kind="polish", extra={"batch_label": "批 1/1"}),
    )
    assert out["items"][0]["text"] == "おはよう"

    # 视觉调用也落图并生成 HTML
    def fake_vision_post(_url, _payload, _cfg, **_kw):
        return (
            200,
            json.dumps(
                {
                    "choices": [
                        {
                            "message": {
                                "content": '{"mouth_moving":true,"speech_likely":true,"scene_changed":false,"has_onscreen_text":false,"onscreen_text":null,"speaker_switched":false,"confidence":0.9}'
                            }
                        }
                    ]
                }
            ),
        )

    monkeypatch.setattr(ai_client, "_post_cancelable", fake_vision_post)
    ai_client.chat_vision_json(
        cfg,
        "视觉系统提示词",
        "区间 09:48–09:52",
        [b"\xff\xd8\xff\xe0fake-jpeg"],
        on_exchange=recorder.make_hook(kind="vision", extra={"range_tc": "09:48–09:52"}),
    )

    assert recorder.jsonl_path.is_file()
    assert recorder.html_path.is_file()
    assert recorder.root_html_path.is_file()
    if os.name == "posix":
        assert (recorder.jsonl_path.stat().st_mode & 0o777) == 0o600

    raw_jsonl = recorder.jsonl_path.read_text(encoding="utf-8")
    assert "super-secret-should-never-appear" not in raw_jsonl
    rows = [json.loads(line) for line in raw_jsonl.splitlines() if line.strip()]
    assert len(rows) == 2
    assert rows[0]["kind"] == "polish"
    assert rows[0]["reasoning_content"] == "checking kana"
    assert rows[0]["usage"]["prompt_tokens"] == 120
    assert rows[1]["kind"] == "vision"
    assert len(rows[1]["images"]) == 1
    assert (recorder.folder / rows[1]["images"][0]).is_file()

    html_text = recorder.html_path.read_text(encoding="utf-8")
    assert "固定系统提示词" in html_text
    assert "09:48–09:52" in html_text

    listing = ai_trace.list_trace_sessions(tmp_path)
    assert listing["total_sessions"] == 1
    assert listing["sessions"][0]["count"] == 2
    assert "おはよう" not in json.dumps(listing, ensure_ascii=False)


def test_handoff_timecodes_and_cli_parse_timecode():
    from tools.kikusub import kikusub

    item = handoff.HandoffItem(id="abc12345", start=588.614, end=592.494, reason="轻声")
    d = item.to_dict()
    assert d["start_tc"] == "09:48.614"
    assert d["end_tc"] == "09:52.494"
    assert d["range_tc"] == "09:48–09:52"
    assert d["range_tc_precise"] == "09:48.614–09:52.494"

    item_hr = handoff.HandoffItem(id="hr1", start=3661.25, end=3665.0)
    d_hr = item_hr.to_dict()
    assert d_hr["start_tc"] == "01:01:01.250"
    assert d_hr["range_tc"] == "01:01:01–01:01:05"

    assert kikusub.parse_timecode("588.614") == pytest.approx(588.614)
    assert kikusub.parse_timecode("09:48") == pytest.approx(588.0)
    assert kikusub.parse_timecode("09:48.614") == pytest.approx(588.614)
    assert kikusub.parse_timecode("14:05,930") == pytest.approx(845.93)
    assert kikusub.parse_timecode("1:02:03.5") == pytest.approx(3723.5)
    assert kikusub.parse_timecode("02:21:48") == pytest.approx(8508.0)
    with pytest.raises(Exception):
        kikusub.parse_timecode("-5")
    with pytest.raises(Exception):
        kikusub.parse_timecode("12:75")


def test_server_vision_precheck_concurrency_lock_asr_release_and_neighbor_cues(tmp_path: Path, monkeypatch):
    pytest.importorskip("fastapi")
    from fastapi.testclient import TestClient

    from server import app as server_app
    from server.app import create_app
    from server.config import ServerConfig

    monkeypatch.setattr(server_app.warmup_mod, "warmup_async", lambda _app: False)
    token = "hardening-token"
    app = create_app(ServerConfig(token=token, output_dir=tmp_path))
    media = tmp_path / "demo.mp4"
    media.write_bytes(b"video")
    info = app.state.media.register(media)

    released_reasons: list[str] = []
    monkeypatch.setattr(
        app.state.jobs.idle,
        "release_now",
        lambda reason="": (released_reasons.append(reason) or ["qwen"]),
    )

    client = TestClient(app)
    headers = {"Authorization": f"Bearer {token}", "X-Kikusub-Session": "s1", "X-Kikusub-Actor": "cli"}
    assert client.post("/api/session/bind", json={"media_id": info.id}, headers=headers).status_code == 200

    session = app.state.sessions.get("s1")
    session.replace_review(
        [
            SubtitleCue(start=585.0, end=588.614, text="前のセリフ"),
            SubtitleCue(start=592.494, end=595.0, text="次のセリフ"),
        ],
        label="seed",
    )

    # 1. Handoff 返回 MM:SS 与相邻字幕条号
    ho = client.post(
        "/api/handoff",
        json={"start": 588.614, "end": 592.494, "reason": "疑为气声"},
        headers=headers,
    )
    assert ho.status_code == 201
    item = ho.json()["item"]
    assert item["range_tc"] == "09:48–09:52"
    assert item["between_cues"]["label"] == "位于 #1 与 #2 之间"

    # 2. 纯文本本地模型调用 local-vision 前置返回 422
    monkeypatch.setattr(
        ai_local_model,
        "status",
        lambda base_url, model: {
            "available": True,
            "loopback": True,
            "model": model,
            "loaded": True,
            "context_length": 4096,
            "vision": False,
        },
    )
    vis = client.post(
        "/api/ai/local-vision",
        json={"start": 1.0, "end": 3.0, "base_url": "http://127.0.0.1:1234/v1", "model": "text-27b"},
        headers=headers,
    )
    assert vis.status_code == 422
    assert "mmproj" in vis.json()["detail"]

    # 3. local-batch 单槽互斥锁 + active_local_batch 进度可见 + 错峰卸载 ASR + 留痕路径
    entered = threading.Event()
    proceed = threading.Event()

    def slow_polish(texts, cfg, **kwargs):
        if kwargs.get("on_progress"):
            kwargs["on_progress"](0, 1, "本地短批润色第 1/1 批（#1–#2）")
        if kwargs.get("on_exchange"):
            kwargs["on_exchange"](
                {
                    "host": "127.0.0.1:1234",
                    "model": cfg.model,
                    "messages": [{"role": "system", "content": "sys"}, {"role": "user", "content": "usr"}],
                    "ok": True,
                    "http_status": 200,
                    "raw_content": '{"items":[]}',
                    "parsed": {"items": []},
                    "elapsed_ms": 10,
                }
            )
        entered.set()
        proceed.wait(timeout=5.0)
        from core import ai_proposal

        items = [{"i": i + 1, "before": t, "after": t, "note": ""} for i, t in enumerate(texts)]
        prop = ai_proposal.build_proposal(kind="polish", src_lang="ja", texts=texts, items=items, model=cfg.model)
        return prop, [], {
            "context_length": 4096,
            "reloaded": False,
            "estimated_max_tokens": 200,
            "batch_count": 1,
            "batch_size": 12,
            "total_items": len(texts),
            "changed": 0,
            "changed_indices": [],
            "batch_stats": [],
        }

    monkeypatch.setattr(ai_local_batch, "run_local_polish", slow_polish)

    res_holder: dict = {}

    def _run_first():
        res_holder["r1"] = client.post(
            "/api/ai/local-batch",
            json={
                "kind": "polish",
                "base_url": "http://127.0.0.1:1234/v1",
                "model": "qwen-27b",
                "save_proposal": False,
            },
            headers=headers,
        )

    t = threading.Thread(target=_run_first)
    t.start()
    assert entered.wait(timeout=3.0)

    # 运行中：workspace/status 可见 active_local_batch，且并发第二个请求直接报 409
    ws = client.get("/api/workspace/status", headers=headers).json()
    assert ws["active_local_batch"] is not None
    assert ws["active_job"]["kind"] == "local_polish"

    r2 = client.post(
        "/api/ai/local-batch",
        json={
            "kind": "polish",
            "base_url": "http://127.0.0.1:1234/v1",
            "model": "qwen-27b",
            "save_proposal": False,
        },
        headers=headers,
    )
    assert r2.status_code == 409
    assert "已有本地批处理任务正在进行中" in r2.json()["detail"]

    proceed.set()
    t.join(timeout=5.0)
    r1 = res_holder["r1"]
    assert r1.status_code == 200
    assert Path(r1.json()["trace_html"]).is_file()
    assert any("让出显存" in reason for reason in released_reasons)

    traces_resp = client.get("/api/ai/local-traces", headers=headers)
    assert traces_resp.status_code == 200
    assert traces_resp.json()["total_sessions"] == 1
