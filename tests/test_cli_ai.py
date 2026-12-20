"""`kikusub` CLI 拆分测试（自 test_kikusub_cli.py 按命令族无损迁出）。"""

from __future__ import annotations

import json
import os
import threading
from pathlib import Path

import pytest

from tools.kikusub import kikusub
from tests.cli_test_helpers import (
    SESSION,
    TOKEN,
    _Handler,
    _assert_auth,
    _runtime,
)

def test_propose_polish_posts_and_prints(server, tmp_path, capsys):
    seen = {}

    def save(headers, body):
        _assert_auth(headers)
        seen["body"] = body
        return 201, {"path": "/out/episode.ai-polish.json", "count": 2, "warnings": []}

    _Handler.routes = {
        ("GET", "/api/health"): lambda h, b: (200, {"ok": True}),
        ("POST", "/api/ai/proposal"): save,
    }
    proposal = tmp_path / "p.json"
    proposal.write_text('{"version":1,"items":[{"i":1,"after":"x"}]}', "utf-8")
    path = _runtime(tmp_path, server)
    code = kikusub.main(["propose", "polish", "--file", str(proposal), "--json", "--runtime", str(path)])
    assert code == 0
    out = json.loads(capsys.readouterr().out)
    assert out["count"] == 2
    assert seen["body"]["kind"] == "polish"
    assert seen["body"]["proposal"]["items"][0]["i"] == 1


def test_propose_rejection_surfaces_errors(server, tmp_path, capsys):
    _Handler.routes = {
        ("GET", "/api/health"): lambda h, b: (200, {"ok": True}),
        ("POST", "/api/ai/proposal"): lambda h, b: (
            409,
            {"detail": "源指纹不一致", "errors": ["digest 不匹配"], "warnings": []},
        ),
    }
    proposal = tmp_path / "p.json"
    proposal.write_text("{}", "utf-8")
    path = _runtime(tmp_path, server)
    code = kikusub.main(["propose", "polish", "--file", str(proposal), "--runtime", str(path)])
    assert code == 2
    err = capsys.readouterr().err
    assert "源指纹不一致" in err
    assert "digest 不匹配" in err


def test_propose_structure_sends_text(server, tmp_path, capsys):
    seen = {}

    def parse(headers, body):
        seen["text"] = body["text"]
        return 201, {"path": "/out/episode.ai-structure.json", "ops": [], "summary": "无改动"}

    _Handler.routes = {
        ("GET", "/api/health"): lambda h, b: (200, {"ok": True}),
        ("POST", "/api/ai/structure/from-json"): parse,
    }
    ops = tmp_path / "ops.json"
    ops.write_text('{"ops":[{"op":"delete","i":2}]}', "utf-8")
    path = _runtime(tmp_path, server)
    assert kikusub.main(["propose", "structure", "--file", str(ops), "--runtime", str(path)]) == 0
    assert json.loads(seen["text"])["ops"][0]["op"] == "delete"


def test_propose_apply_and_translate_gap_with_real_server_undo(tmp_path, capsys, monkeypatch):
    """用真实 FastAPI Session 验证：编辑/合并/拆分/propose --apply/translate-gap --apply 及一步 undo 回归。"""
    pytest.importorskip("fastapi")
    import uvicorn

    from core import ai_proposal as proposals
    from server import app as server_app
    from server.app import create_app
    from server.config import ServerConfig

    monkeypatch.setattr(server_app.warmup_mod, "warmup_async", lambda _app: False)
    app = create_app(ServerConfig(token=TOKEN, output_dir=tmp_path))
    session = app.state.sessions.get(SESSION)
    from core.subtitles import SubtitleCue

    session.replace_review(
        [
            SubtitleCue(0.0, 2.0, "おはよう"),
            SubtitleCue(2.5, 4.5, "今日は雨だ"),
            SubtitleCue(5.0, 7.0, "帰ろう"),
        ],
        label="初始字幕",
    )

    import socket

    sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    sock.bind(("127.0.0.1", 0))
    port = sock.getsockname()[1]
    sock.close()

    config = uvicorn.Config(app, host="127.0.0.1", port=port, log_config=None)
    srv = uvicorn.Server(config)
    thread = threading.Thread(target=srv.run, daemon=True)
    thread.start()
    try:
        import time as _time

        for _ in range(50):
            if srv.started:
                break
            _time.sleep(0.05)

        rt = tmp_path / "runtime.json"
        rt.write_text(
            json.dumps(
                {
                    "app": "KikuSub",
                    "port": port,
                    "token": TOKEN,
                    "pid": os.getpid(),
                    "session_id": SESSION,
                }
            ),
            "utf-8",
        )

        # 1) edit + undo
        assert kikusub.main(["edit", "1", "--text", "おはようございます", "--json", "--runtime", str(rt)]) == 0
        capsys.readouterr()
        assert session.review_cues[0].text == "おはようございます"
        assert kikusub.main(["undo", "--json", "--runtime", str(rt)]) == 0
        capsys.readouterr()
        assert session.review_cues[0].text == "おはよう"

        # 2) merge + undo
        assert kikusub.main(["merge", "1", "2", "--json", "--runtime", str(rt)]) == 0
        capsys.readouterr()
        assert len(session.review_cues) == 2
        assert kikusub.main(["undo", "--json", "--runtime", str(rt)]) == 0
        capsys.readouterr()
        assert len(session.review_cues) == 3

        # 3) split + undo
        assert kikusub.main(["split", "1", "--at", "1.0", "--json", "--runtime", str(rt)]) == 0
        capsys.readouterr()
        assert len(session.review_cues) == 4
        assert kikusub.main(["undo", "--json", "--runtime", str(rt)]) == 0
        capsys.readouterr()
        assert len(session.review_cues) == 3

        # 4) propose polish --apply + 一步 undo
        texts = [c.text for c in session.review_cues]
        polish_prop = proposals.build_proposal(
            kind="polish",
            src_lang="ja",
            texts=texts,
            items=[
                {"i": 1, "before": texts[0], "after": "おはよう。"},
                {"i": 2, "before": texts[1], "after": "今日は雨だ。"},
                {"i": 3, "before": texts[2], "after": "帰ろう。"},
            ],
            entry="cli",
        )
        p_file = tmp_path / "polish.json"
        p_file.write_text(json.dumps(polish_prop, ensure_ascii=False), "utf-8")
        assert kikusub.main(["propose", "polish", "--file", str(p_file), "--apply", "--json", "--runtime", str(rt)]) == 0
        out = json.loads(capsys.readouterr().out)
        assert out["applied"] is True
        assert out["changed"] == 3
        assert [c.text for c in session.review_cues] == ["おはよう。", "今日は雨だ。", "帰ろう。"]
        # 一步 undo 直接回到应用前状态
        assert kikusub.main(["undo", "--json", "--runtime", str(rt)]) == 0
        capsys.readouterr()
        assert [c.text for c in session.review_cues] == ["おはよう", "今日は雨だ", "帰ろう"]

        # 5) propose translate --apply + translate-gap --apply
        cur_texts = [c.text for c in session.review_cues]
        trans_prop = proposals.build_proposal(
            kind="translate",
            src_lang="ja",
            dst_lang="zh-Hans",
            texts=cur_texts,
            items=[
                {"i": 1, "before": cur_texts[0], "after": "早安"},
                {"i": 2, "before": cur_texts[1], "after": ""},
                {"i": 3, "before": cur_texts[2], "after": "回去吧"},
            ],
            entry="cli",
        )
        t_file = tmp_path / "trans.json"
        t_file.write_text(json.dumps(trans_prop, ensure_ascii=False), "utf-8")
        assert (
            kikusub.main(
                ["propose", "translate", "--lang", "zh-Hans", "--file", str(t_file), "--apply", "--json", "--runtime", str(rt)]
            )
            == 0
        )
        out = json.loads(capsys.readouterr().out)
        assert out["applied"] is True
        assert session.translations["zh-Hans"].texts == ["早安", "", "回去吧"]

        gap_file = tmp_path / "gap.json"
        gap_file.write_text(
            json.dumps({"items": [{"i": 2, "before": "今日は雨だ", "after": "今天下雨了"}]}, ensure_ascii=False),
            "utf-8",
        )
        assert (
            kikusub.main(
                ["translate-gap", "--lang", "zh-Hans", "--file", str(gap_file), "--apply", "--json", "--runtime", str(rt)]
            )
            == 0
        )
        out = json.loads(capsys.readouterr().out)
        assert out["applied"] is True
        assert out["changed"] == 1
        assert session.translations["zh-Hans"].texts == ["早安", "今天下雨了", "回去吧"]

        # 6) propose structure --apply（改文字 + 一步 undo）
        struct_file = tmp_path / "struct.json"
        struct_file.write_text(
            json.dumps({"ops": [{"op": "replace_text", "i": 3, "after": "帰ろう！", "reason": "语气"}]}, ensure_ascii=False),
            "utf-8",
        )
        assert (
            kikusub.main(["propose", "structure", "--file", str(struct_file), "--apply", "--json", "--runtime", str(rt)])
            == 0
        )
        out = json.loads(capsys.readouterr().out)
        assert out["applied"] is True
        assert session.review_cues[2].text == "帰ろう！"
        assert kikusub.main(["undo", "--json", "--runtime", str(rt)]) == 0
        capsys.readouterr()
        assert session.review_cues[2].text == "帰ろう"

        # 7) propose reshape --apply + 一步 undo
        reshape_file = tmp_path / "reshape.srt"
        reshape_file.write_text(
            "1\n00:00:00,000 --> 00:00:04,500\nおはよう今日は雨だ\n\n2\n00:00:05,000 --> 00:00:07,000\n帰ろう\n",
            "utf-8",
        )
        assert (
            kikusub.main(["propose", "reshape", "--file", str(reshape_file), "--apply", "--json", "--runtime", str(rt)])
            == 0
        )
        out = json.loads(capsys.readouterr().out)
        assert out["applied"] is True
        assert len(session.review_cues) == 2
        assert kikusub.main(["undo", "--json", "--runtime", str(rt)]) == 0
        capsys.readouterr()
        assert len(session.review_cues) == 3
    finally:
        srv.should_exit = True
        thread.join(timeout=5)


def test_local_llm_command_group(server, tmp_path, capsys):
    """Step 3.4：验证 kikusub local-llm 全部子命令载荷构造与输出（含敏感脱敏）。"""
    seen_posts = []

    def handle_load(headers, body):
        data = dict(body or {})
        seen_posts.append(("load", data))
        return 200, {
            "ok": True,
            "reloaded": True,
            "model": "qwen3-14b",
            "context_length": data["context"],
            "load_time_seconds": 3.2,
        }

    def handle_vision(headers, body):
        data = dict(body or {})
        seen_posts.append(("vision", data))
        return 200, {
            "mouth_moving": True,
            "speech_likely": True,
            "scene_changed": False,
            "has_onscreen_text": True,
            "onscreen_text": None,
            "speaker_switched": False,
            "confidence": 0.91,
            "question_kind": data["question_kind"],
            "start": data["start"],
            "end": data["end"],
            "frames": data["frames"],
            "sensitive": True,
            "model": "qwen2.5-vl-7b",
            "elapsed_ms": 420,
        }

    def handle_batch(headers, body):
        data = dict(body or {})
        seen_posts.append(("batch", data))
        kind = data["kind"]
        if kind == "arbitrate":
            return 200, {
                "kind": "arbitrate",
                "sensitive": True,
                "redacted": True,
                "model": "qwen3-14b",
                "applied": bool(data.get("auto_apply")),
                "context_length": data.get("context") or 2048,
                "reloaded": False,
                "total_items": len(data.get("indices") or []),
                "changed": 1,
                "items": [
                    {
                        "i": data["indices"][0],
                        "changed": True,
                        "char_count_before": 5,
                        "char_count_after": 6,
                    }
                ],
                "elapsed_ms": 180,
            }
        if kind == "anomaly_scan":
            return 200, {
                "kind": "anomaly_scan",
                "sensitive": True,
                "redacted": True,
                "model": "qwen3-14b",
                "range": {"from": data.get("from_index", 1), "to": data.get("to_index") or 20},
                "anomalies": [{"i": 7, "kind": "repetition", "severity": "high"}],
                "batch_count": 2,
                "context_length": data.get("context") or 4096,
                "reloaded": False,
                "elapsed_ms": 310,
            }
        return 200, {
            "kind": kind,
            "lang": data.get("dst_lang") if kind == "translate" else data.get("lang"),
            "sensitive": True,
            "redacted": True,
            "model": "qwen3-14b",
            "range": {"from": data.get("from_index", 1), "to": data.get("to_index") or 12},
            "proposal_path": "/tmp/fake.json",
            "applied": bool(data.get("auto_apply")),
            "applied_changed": 4 if data.get("auto_apply") else 0,
            "batch_count": 1,
            "total_items": 12,
            "changed": 4,
            "context_length": data.get("context") or 4096,
            "reloaded": True,
            "elapsed_ms": 950,
        }

    _Handler.routes = {
        ("GET", "/api/health"): lambda h, b: (200, {"ok": True}),
        ("GET", "/api/ai/local-model/status"): lambda h, b: (
            200,
            {
                "available": True,
                "loopback": True,
                "model": "qwen3-14b",
                "loaded": True,
                "context_length": 4096,
                "max_context_length": 32768,
            },
        ),
        ("POST", "/api/ai/local-model/load"): handle_load,
        ("POST", "/api/ai/local-vision"): handle_vision,
        ("POST", "/api/ai/local-batch"): handle_batch,
    }
    rt = _runtime(tmp_path, server)

    # 1) status（JSON & 文本）
    assert kikusub.main(["local-llm", "status", "--json", "--runtime", str(rt)]) == 0
    st = json.loads(capsys.readouterr().out)
    assert st["loaded"] is True and st["context_length"] == 4096
    assert kikusub.main(["local-llm", "status", "--runtime", str(rt)]) == 0
    assert "4096" in capsys.readouterr().out

    # 2) load
    assert kikusub.main(["local-llm", "load", "--context", "8192", "--json", "--runtime", str(rt)]) == 0
    ld = json.loads(capsys.readouterr().out)
    assert ld["context_length"] == 8192 and ld["reloaded"] is True

    # 3) vision
    assert (
        kikusub.main(
            [
                "local-llm",
                "vision",
                "--from",
                "12.0",
                "--to",
                "15.5",
                "--frames",
                "4",
                "--kind",
                "speech_check",
                "--json",
                "--runtime",
                str(rt),
            ]
        )
        == 0
    )
    vis = json.loads(capsys.readouterr().out)
    assert vis["mouth_moving"] is True and vis["onscreen_text"] is None
    assert kikusub.main(["local-llm", "vision", "--from", "12", "--to", "15", "--runtime", str(rt)]) == 0
    assert "敏感模式已脱敏" in capsys.readouterr().out

    # 4) arbitrate
    assert kikusub.main(["local-llm", "arbitrate", "5", "--apply", "--json", "--runtime", str(rt)]) == 0
    arb = json.loads(capsys.readouterr().out)
    assert arb["applied"] is True and arb["items"][0]["i"] == 5
    assert kikusub.main(["local-llm", "arbitrate", "5", "--runtime", str(rt)]) == 0
    assert "敏感模式已脱敏" in capsys.readouterr().out

    # 5) polish
    assert (
        kikusub.main(
            [
                "local-llm",
                "polish",
                "--from",
                "1",
                "--to",
                "12",
                "--batch-size",
                "12",
                "--context",
                "4096",
                "--apply",
                "--json",
                "--runtime",
                str(rt),
            ]
        )
        == 0
    )
    pol = json.loads(capsys.readouterr().out)
    assert pol["kind"] == "polish" and pol["applied"] is True

    # 6) translate
    assert (
        kikusub.main(
            [
                "local-llm",
                "translate",
                "--lang",
                "zh-Hans",
                "--from",
                "1",
                "--to",
                "12",
                "--batch-size",
                "12",
                "--context",
                "4096",
                "--apply",
                "--json",
                "--runtime",
                str(rt),
            ]
        )
        == 0
    )
    tr = json.loads(capsys.readouterr().out)
    assert tr["kind"] == "translate" and tr["lang"] == "zh-Hans" and tr["applied"] is True

    # 7) anomaly-scan
    assert (
        kikusub.main(["local-llm", "anomaly-scan", "--from", "1", "--to", "20", "--json", "--runtime", str(rt)])
        == 0
    )
    sc = json.loads(capsys.readouterr().out)
    assert sc["anomalies"] == [{"i": 7, "kind": "repetition", "severity": "high"}]

    # 验证每个子命令确实向服务端发送了正确参数
    batch_posts = [data for tag, data in seen_posts if tag == "batch"]
    assert [b["kind"] for b in batch_posts] == [
        "arbitrate",
        "arbitrate",
        "polish",
        "translate",
        "anomaly_scan",
    ]


def test_rescue_cli_standard_adopt_and_sensitive_redaction(tmp_path: Path, capsys, monkeypatch):
    """Q4-S3：`kikusub rescue` 实跑 standard 只读/采纳/撤回 与 sensitive 零正文脱敏+回环采纳。"""
    pytest.importorskip("fastapi")
    import socket
    import time
    import uvicorn

    from core.pipeline import TranscribeResult
    from core.rescue import Candidate, CandidateCue, RescueResult
    from core.subtitles import SubtitleCue
    from server import app as server_app
    from server.app import create_app
    from server.config import ServerConfig
    from server.jobs import JobManager

    monkeypatch.setattr(server_app.warmup_mod, "warmup_async", lambda _app: False)

    seen_requests: list[dict] = []

    class _RescueRunner:
        def __call__(self, request, *, on_progress, cancel_event, output_dir):
            seen_requests.append(
                {
                    "engine": request.engine_key,
                    "audio_rescue": bool(request.audio_rescue),
                    "dry_run": bool(request.dry_run),
                    "start": request.start_s,
                    "end": request.end_s,
                }
            )
            rescue = RescueResult(
                start=float(request.start_s or 0.0),
                end=float(request.end_s or 0.0),
                elapsed=0.42,
                channels=2,
                candidates=[
                    Candidate(
                        id="L",
                        label="只留左声道",
                        recipe="左声道 · 峰值归一化",
                        cues=[CandidateCue(1.0, 2.5, "左声道秘密台词")],
                        quality={"flag": "clean", "cue_count": 1},
                        audio_url="/media/rescue/1111111111111111.wav",
                    ),
                    Candidate(
                        id="R",
                        label="只留右声道",
                        recipe="右声道 · 峰值归一化",
                        cues=[CandidateCue(1.0, 2.5, "右声道清楚台词")],
                        quality={"flag": "clean", "cue_count": 1},
                        audio_url="/media/rescue/2222222222222222.wav",
                    ),
                    Candidate(
                        id="M_lvl",
                        label="单声道 + 局部电平归一化",
                        recipe="单声道 · 局部归一化",
                        cues=[CandidateCue(1.0, 2.5, "ちゅぷぷっ")],
                        quality={"flag": "noisy_sfx", "cue_count": 1},
                        audio_url="/media/rescue/3333333333333333.wav",
                    ),
                    Candidate(
                        id="M",
                        label="单声道",
                        recipe="单声道 · 峰值归一化",
                        cues=[],
                        quality={"flag": "empty", "blank": True, "cue_count": 0},
                        audio_url="/media/rescue/4444444444444444.wav",
                    ),
                ],
                baseline_audio_url="/media/rescue/5555555555555555.wav",
            )
            out = tmp_path / "rescue.srt"
            out.write_text("", encoding="utf-8")
            return TranscribeResult(
                cues=[SubtitleCue(1.0, 2.5, "原稿糊掉台词")],
                out_path=out,
                out_filename=out.name,
                elapsed=0.42,
                char_count=6,
                interrupted=False,
                report_text="",
                audit_payload="{}",
                pending_qa=0,
                status_summary="ok",
                final_progress="ok",
                preview="",
                table=[],
                rescue=rescue,
            )

    token = "rescue-cli-token"
    sid = "rescue-cli-session"
    app = create_app(
        ServerConfig(token=token, output_dir=tmp_path, settings_path=tmp_path / "settings.json")
    )
    app.state.jobs = JobManager(tmp_path, runner=_RescueRunner())
    media = tmp_path / "asmr.wav"
    media.write_bytes(b"RIFF0000WAVE")
    info = app.state.media.register(media)
    session = app.state.sessions.get(sid)
    session.media_id = info.id
    session.media_path = str(info.path)
    session.replace_review(
        [
            SubtitleCue(0.0, 0.8, "前一句"),
            SubtitleCue(1.0, 2.5, "原稿糊掉台词"),
            SubtitleCue(3.0, 4.0, "后一句"),
        ],
        label="初始",
    )

    sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    sock.bind(("127.0.0.1", 0))
    port = sock.getsockname()[1]
    sock.close()

    srv = uvicorn.Server(uvicorn.Config(app, host="127.0.0.1", port=port, log_config=None))
    thread = threading.Thread(target=srv.run, daemon=True)
    thread.start()
    try:
        for _ in range(50):
            if srv.started:
                break
            time.sleep(0.05)

        rt = tmp_path / "runtime.json"
        rt.write_text(
            json.dumps(
                {
                    "app": "KikuSub",
                    "port": port,
                    "token": token,
                    "pid": os.getpid(),
                    "session_id": sid,
                }
            ),
            encoding="utf-8",
        )

        # 1) standard 只读模式：返回 4 轨候选，会话一个字不动
        hist_before = len(session.history)
        assert (
            kikusub.main(
                ["rescue", "--from", "1.0", "--to", "2.5", "--engine", "whisper", "--json", "--runtime", str(rt)]
            )
            == 0
        )
        out1 = json.loads(capsys.readouterr().out)
        assert seen_requests[-1]["engine"] == "whisper"
        assert seen_requests[-1]["audio_rescue"] is True
        assert seen_requests[-1]["dry_run"] is True
        assert out1["applied"] is False
        assert [c["id"] for c in out1["candidates"]] == ["L", "R", "M_lvl", "M"]
        assert out1["candidates"][1]["text"] == "右声道清楚台词"
        assert out1["baseline"]["text"] == "原稿糊掉台词"
        assert len(session.history) == hist_before

        # 2) standard 采纳 R：走 /api/cues/apply-range 一步入历史，kikusub undo 完整还原
        assert (
            kikusub.main(
                [
                    "rescue",
                    "--from",
                    "1.0",
                    "--to",
                    "2.5",
                    "--engine",
                    "whisper",
                    "--adopt",
                    "r",
                    "--label",
                    "声道急救 R",
                    "--json",
                    "--runtime",
                    str(rt),
                ]
            )
            == 0
        )
        out2 = json.loads(capsys.readouterr().out)
        assert out2["applied"] is True
        assert out2["adopted"] == "R"
        assert out2["checkpoint_label"] == "声道急救 R"
        assert isinstance(out2.get("qa_synced"), bool)
        assert [c.text for c in session.review_cues] == ["前一句", "右声道清楚台词", "后一句"]
        assert len(session.history) == hist_before + 1

        assert kikusub.main(["undo", "--json", "--runtime", str(rt)]) == 0
        capsys.readouterr()
        assert [c.text for c in session.review_cues] == ["前一句", "原稿糊掉台词", "后一句"]

        # 3) 空轨或非法 ID 采纳被拒绝，不改会话
        assert (
            kikusub.main(
                ["rescue", "--from", "1.0", "--to", "2.5", "--adopt", "M", "--json", "--runtime", str(rt)]
            )
            != 0
        )
        capsys.readouterr()
        assert (
            kikusub.main(
                ["rescue", "--from", "1.0", "--to", "2.5", "--adopt", "Z", "--json", "--runtime", str(rt)]
            )
            != 0
        )
        capsys.readouterr()
        assert [c.text for c in session.review_cues] == ["前一句", "原稿糊掉台词", "后一句"]

        # 4) sensitive 模式：零正文、零 audio_url 泄露，且 --adopt 仍可回环写回
        session.mode = "sensitive"
        assert (
            kikusub.main(
                ["rescue", "--from", "1.0", "--to", "2.5", "--engine", "whisper", "--json", "--runtime", str(rt)]
            )
            == 0
        )
        raw_json = capsys.readouterr().out
        for secret in ("左声道秘密台词", "右声道清楚台词", "原稿糊掉台词", "ちゅぷぷっ", "/media/rescue/"):
            assert secret not in raw_json
        out_sens = json.loads(raw_json)
        assert out_sens["mode"] == "sensitive"
        assert out_sens["redacted"] is True
        for cand in out_sens["candidates"]:
            assert "text" not in cand
            assert "cues" not in cand
            assert "audio_url" not in cand
            assert set(cand.keys()) >= {"id", "label", "cue_count", "char_count", "quality"}
        assert "text" not in out_sens["baseline"]
        assert "audio_url" not in out_sens["baseline"]
        assert out_sens["baseline"]["char_count"] == len("原稿糊掉台词")

        # sensitive 人类输出也绝不泄露正文，且 --adopt L 在回环内成功写回
        assert (
            kikusub.main(
                ["rescue", "--from", "1.0", "--to", "2.5", "--engine", "whisper", "--adopt", "L", "--runtime", str(rt)]
            )
            == 0
        )
        raw_txt = capsys.readouterr().out
        for secret in ("左声道秘密台词", "右声道清楚台词", "原稿糊掉台词", "ちゅぷぷっ", "/media/rescue/"):
            assert secret not in raw_txt
        assert "[敏感脱敏]" in raw_txt
        assert [c.text for c in session.review_cues] == ["前一句", "左声道秘密台词", "后一句"]
    finally:
        srv.should_exit = True
        thread.join(timeout=5)

