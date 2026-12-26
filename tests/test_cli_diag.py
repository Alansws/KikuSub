"""`kikusub` CLI 拆分测试（自 test_kikusub_cli.py 按命令族无损迁出）。"""

from __future__ import annotations

import json
from pathlib import Path

from tools.kikusub import kikusub
from tests.cli_test_helpers import (
    _Handler,
    _assert_auth,
    _runtime,
)

def test_scan_gaps_cli_forwards_params_and_renders(server, tmp_path, capsys):
    seen: list[str] = []

    def gaps(headers, body):
        _assert_auth(headers)
        seen.append("called")
        return 200, {
            "from": 10.0,
            "to": 60.0,
            "duration": 120.0,
            "track": "vocals",
            "vocals_cached": True,
            "count": 1,
            "items": [
                {
                    "start": 24.0,
                    "end": 25.4,
                    "dur": 1.4,
                    "gap_start": 22.0,
                    "gap_end": 26.0,
                    "raw_dbfs": -25.1,
                    "vocals_dbfs": -27.3,
                    "vad_mean": 0.88,
                    "vad_max": 0.99,
                    "score": 1.76,
                }
            ],
        }

    _Handler.routes = {
        ("GET", "/api/health"): lambda h, b: (200, {"ok": True}),
        ("GET", "/api/evidence/gaps"): gaps,
    }
    path = _runtime(tmp_path, server)
    code = kikusub.main(
        [
            "scan-gaps",
            "--from",
            "10",
            "--to",
            "60",
            "--min-gap",
            "2.5",
            "--min-run",
            "0.6",
            "--json",
            "--runtime",
            str(path),
        ]
    )
    assert code == 0
    out = json.loads(capsys.readouterr().out)
    assert out["count"] == 1
    assert out["items"][0]["vad_mean"] == 0.88

    # 人类可读输出
    code2 = kikusub.main(["scan-gaps", "--runtime", str(path)])
    assert code2 == 0
    txt = capsys.readouterr().out
    assert "空洞扫描" in txt
    assert "00:24" in txt


def test_probe_exports_grid_and_audio_in_standard_mode(server, tmp_path, capsys):
    def range_metrics(headers, body):
        _assert_auth(headers)
        return 200, {
            "from": 10.0,
            "to": 14.0,
            "duration": 120.0,
            "step": 0.5,
            "vocals_cached": True,
            "raw_dbfs": -22.5,
            "vocals_dbfs": -25.0,
            "bins": [
                {"start": 10.0, "end": 10.5, "raw_dbfs": -24.0, "vocals_dbfs": -26.0},
                {"start": 10.5, "end": 11.0, "raw_dbfs": -21.0, "vocals_dbfs": -24.0},
            ],
            "peaks": {"bins": 16, "max": 0.72, "mean": 0.25, "values": [0.1, 0.72]},
            "cue_indices": [3],
            "cues": [{"i": 3, "start": 10.2, "end": 12.1, "text": "普通の台詞"}],
        }

    def range_frames(headers, body):
        _assert_auth(headers)
        return (
            200,
            b"\xff\xd8\xff\xe0fakegridjpg",
            {
                "Content-Type": "image/jpeg",
                "X-Kikusub-Grid": "2x2",
                "X-Kikusub-Timestamps": "10.050,11.350,12.650,13.950",
            },
        )

    def range_audio(headers, body):
        _assert_auth(headers)
        return 200, b"RIFFfakewavdata", {"Content-Type": "audio/wav"}

    _Handler.routes = {
        ("GET", "/api/health"): lambda h, b: (200, {"ok": True}),
        ("GET", "/api/session/mode"): lambda h, b: (200, {"mode": "standard", "sensitive": False}),
        ("GET", "/api/evidence/range/metrics"): range_metrics,
        ("GET", "/api/evidence/range/frames"): range_frames,
        ("GET", "/api/evidence/range/audio"): range_audio,
    }
    path = _runtime(tmp_path, server)
    out_dir = tmp_path / "probe_out"
    code = kikusub.main(
        [
            "probe",
            "--from",
            "10",
            "--to",
            "14",
            "--frames",
            "4",
            "--grid",
            "--out",
            str(out_dir),
            "--json",
            "--runtime",
            str(path),
        ]
    )
    assert code == 0
    out = json.loads(capsys.readouterr().out)
    assert out["cue_indices"] == [3]
    assert out["exports"]["grid_layout"] == "2x2"
    assert Path(out["exports"]["grid"]).read_bytes().startswith(b"\xff\xd8")


def test_probe_skips_frames_for_audio_only_media(server, tmp_path, capsys):
    frame_called = {"n": 0}

    def range_frames(headers, body):
        frame_called["n"] += 1
        return 200, b"\xff\xd8fake", {"Content-Type": "image/jpeg"}

    _Handler.routes = {
        ("GET", "/api/health"): lambda h, b: (200, {"ok": True}),
        ("GET", "/api/session/mode"): lambda h, b: (200, {"mode": "standard", "sensitive": False}),
        ("GET", "/api/session"): lambda h, b: (
            200,
            {"media": {"path": "/tmp/track3.wav", "name": "track3.wav"}},
        ),
        ("GET", "/api/evidence/range/metrics"): lambda h, b: (
            200,
            {
                "from": 0.0,
                "to": 5.0,
                "raw_dbfs": -30.0,
                "vocals_dbfs": None,
                "vocals_cached": False,
                "cues": [],
            },
        ),
        ("GET", "/api/evidence/range/frames"): range_frames,
    }
    path = _runtime(tmp_path, server)
    code = kikusub.main(
        ["probe", "--from", "0", "--to", "5", "--frames", "2", "--grid", "--json", "--runtime", str(path)]
    )
    assert code == 0
    out = json.loads(capsys.readouterr().out)
    assert frame_called["n"] == 0
    assert out.get("warnings")
    assert "纯音频" in out["warnings"][0]


def test_probe_blocks_frame_export_in_sensitive_mode(server, tmp_path, capsys):
    frame_called = {"n": 0}

    def range_frames(headers, body):
        frame_called["n"] += 1
        return 200, b"\xff\xd8fake", {"Content-Type": "image/jpeg"}

    _Handler.routes = {
        ("GET", "/api/health"): lambda h, b: (200, {"ok": True}),
        ("GET", "/api/session/mode"): lambda h, b: (200, {"mode": "sensitive", "sensitive": True}),
        ("GET", "/api/evidence/range/frames"): range_frames,
    }
    path = _runtime(tmp_path, server)
    out_dir = tmp_path / "blocked_out"
    code = kikusub.main(
        [
            "probe",
            "--from",
            "10",
            "--to",
            "14",
            "--frames",
            "4",
            "--grid",
            "--out",
            str(out_dir),
            "--runtime",
            str(path),
        ]
    )
    assert code == 2
    assert frame_called["n"] == 0
    assert not out_dir.exists()
    io = capsys.readouterr()
    assert io.out == ""
    assert "local-llm vision" in io.err


def test_sensitive_mode_redacts_all_readonly_commands_zero_leak(server, tmp_path, capsys):
    """Step 1.4 脱敏回归守卫：sensitive 模式下 stdout 零字节出现台词原文与帧图片路径。"""
    secret_a1 = "秘密台詞アルファ01"
    secret_a2 = "秘密台詞ベータ02"
    secret_b1 = "裏バージョン台詞ガンマ03"
    secret_qa = "検閲対象フレーズデルタ04"
    secret_listen = "再聴取シークレットイプシロン05"
    all_secrets = [secret_a1, secret_a2, secret_b1, secret_qa, secret_listen]

    frame_hits = {"cue_frame": 0, "range_frames": 0}

    def cue_frame(headers, body):
        frame_hits["cue_frame"] += 1
        return 200, b"\xff\xd8fake", {"Content-Type": "image/jpeg"}

    def range_frames(headers, body):
        frame_hits["range_frames"] += 1
        return 200, b"\xff\xd8fake", {"Content-Type": "image/jpeg"}

    _Handler.routes = {
        ("GET", "/api/health"): lambda h, b: (200, {"ok": True}),
        ("GET", "/api/session/mode"): lambda h, b: (200, {"mode": "sensitive", "sensitive": True}),
        ("GET", "/api/session"): lambda h, b: (
            200,
            {"media": {"id": "m1"}, "mode": "sensitive", "sensitive": True},
        ),
        ("GET", "/api/cues"): lambda h, b: (
            200,
            {
                "count": 2,
                "digest": "e" * 64,
                "cues": [
                    {"start": 0.0, "end": 1.5, "text": secret_a1},
                    {"start": 2.0, "end": 3.5, "text": secret_a2},
                ],
            },
        ),
        ("GET", "/api/evidence/cues"): lambda h, b: (
            200,
            {
                "vocals_cached": True,
                "items": [
                    {"i": 1, "start": 0.0, "end": 1.5, "text": secret_a1, "raw_dbfs": -28.0, "vocals_dbfs": -30.0},
                    {"i": 2, "start": 2.0, "end": 3.5, "text": secret_a2, "raw_dbfs": -31.0, "vocals_dbfs": -34.0},
                ],
            },
        ),
        ("GET", "/api/evidence/cues/1"): lambda h, b: (
            200,
            {
                "i": 1,
                "start": 0.0,
                "end": 1.5,
                "text": secret_a1,
                "raw_dbfs": -28.0,
                "vocals_dbfs": -30.0,
                "vocals_cached": False,
                "b": {"text": secret_b1, "kind": "diff", "ratio": 0.42},
            },
        ),
        ("GET", "/api/evidence/cues/1/frame"): cue_frame,
        ("GET", "/api/evidence/cues/1/audio"): lambda h, b: (
            200,
            b"RIFFwav",
            {"Content-Type": "audio/wav"},
        ),
        ("GET", "/api/evidence/range/metrics"): lambda h, b: (
            200,
            {
                "from": 0.0,
                "to": 3.5,
                "duration": 10.0,
                "step": 0.5,
                "vocals_cached": False,
                "raw_dbfs": -29.0,
                "vocals_dbfs": None,
                "bins": [{"start": 0.0, "end": 0.5, "raw_dbfs": -29.0, "vocals_dbfs": None}],
                "peaks": {"bins": 8, "max": 0.5, "mean": 0.2, "values": [0.2]},
                "cue_indices": [1, 2],
                "cues": [
                    {"i": 1, "start": 0.0, "end": 1.5, "text": secret_a1},
                    {"i": 2, "start": 2.0, "end": 3.5, "text": secret_a2},
                ],
            },
        ),
        ("GET", "/api/evidence/range/frames"): range_frames,
        ("GET", "/api/alt-review"): lambda h, b: (
            200,
            {
                "exists": True,
                "engine": "qwen",
                "stats": {"diff": 1, "only_a": 0, "only_b": 0},
                "rows": [
                    {
                        "kind": "diff",
                        "a_indices": [0],
                        "b_indices": [0],
                        "start": 0.0,
                        "end": 1.5,
                        "ratio": 0.42,
                        "a_text": secret_a1,
                        "b_text": secret_b1,
                        "char_ops": [{"op": "del", "text": secret_a1}],
                    }
                ],
            },
        ),
        ("GET", "/api/qa"): lambda h, b: (
            200,
            {
                "phase": "ready",
                "engine": "whisper",
                "detached": False,
                "items": [
                    {
                        "id": "qa-1",
                        "index": 1,
                        "start": 0.0,
                        "end": 1.5,
                        "kind": "suspect",
                        "text": secret_qa,
                        "orig_text": secret_a1,
                        "b_text": secret_b1,
                        "reason": f"可疑短句「{secret_qa}」",
                        "raw_dbfs": -28.0,
                        "vocals_dbfs": -30.0,
                    }
                ],
            },
        ),
        ("POST", "/api/jobs"): lambda h, b: (201, {"id": "job-s1", "status": "running"}),
        ("GET", "/api/jobs/job-s1"): lambda h, b: (
            200,
            {
                "status": "done",
                "result": {
                    "engine": "qwen",
                    "engine_name": "Qwen3-ASR",
                    "separate": False,
                    "elapsed": 1.2,
                    "texts": [{"index": 0, "text": secret_listen}],
                },
            },
        ),
    }

    path = _runtime(tmp_path, server)
    ev_dir = tmp_path / "ev_sensitive"

    def _assert_zero_leak(stdout: str) -> None:
        for secret in all_secrets:
            assert secret not in stdout, f"敏感正文泄露到 stdout: {secret}"
        assert "frame.jpg" not in stdout
        assert ".jpg" not in stdout

    # 1) cues（JSON 与 表格）
    assert kikusub.main(["cues", "--with-b", "--json", "--runtime", str(path)]) == 0
    out_cues_json = capsys.readouterr().out
    _assert_zero_leak(out_cues_json)
    parsed = json.loads(out_cues_json)
    assert parsed["redacted"] is True
    assert parsed["items"][0]["char_count"] == len(secret_a1)
    assert parsed["items"][0]["b_char_count"] == len(secret_b1)
    assert "text" not in parsed["items"][0]
    assert "b_text" not in parsed["items"][0]

    assert kikusub.main(["cues", "--with-b", "--runtime", str(path)]) == 0
    _assert_zero_leak(capsys.readouterr().out)

    # 2) cue --with-b（JSON 与 文本，绝不下载/写入 frame.jpg）
    assert kikusub.main(["cue", "1", "--with-b", "--json", "--runtime", str(path)]) == 0
    out_cue_json = capsys.readouterr().out
    _assert_zero_leak(out_cue_json)
    cue_data = json.loads(out_cue_json)
    assert cue_data["redacted"] is True
    assert cue_data["char_count"] == len(secret_a1)
    assert cue_data["b"]["char_count"] == len(secret_b1)
    assert "text" not in cue_data
    assert "text" not in cue_data["b"]
    assert not (ev_dir / "cue-0001" / "frame.jpg").exists()

    assert kikusub.main(["cue", "1", "--with-b", "--runtime", str(path)]) == 0
    _assert_zero_leak(capsys.readouterr().out)

    # 3) diff（JSON 与 表格）
    assert kikusub.main(["diff", "--json", "--runtime", str(path)]) == 0
    out_diff_json = capsys.readouterr().out
    _assert_zero_leak(out_diff_json)
    diff_data = json.loads(out_diff_json)
    assert diff_data["redacted"] is True
    assert diff_data["items"][0]["a_char_count"] == len(secret_a1)
    assert diff_data["items"][0]["b_char_count"] == len(secret_b1)
    assert "a_text" not in diff_data["items"][0]
    assert "b_text" not in diff_data["items"][0]

    assert kikusub.main(["diff", "--runtime", str(path)]) == 0
    _assert_zero_leak(capsys.readouterr().out)

    # 4) qa（JSON 与 表格，连 reason 内嵌敏感词也脱敏）
    assert kikusub.main(["qa", "--json", "--runtime", str(path)]) == 0
    out_qa_json = capsys.readouterr().out
    _assert_zero_leak(out_qa_json)
    qa_data = json.loads(out_qa_json)
    assert qa_data["redacted"] is True
    assert qa_data["items"][0]["char_count"] == len(secret_qa)
    assert "text" not in qa_data["items"][0]
    assert "orig_text" not in qa_data["items"][0]
    assert "b_text" not in qa_data["items"][0]

    assert kikusub.main(["qa", "--runtime", str(path)]) == 0
    _assert_zero_leak(capsys.readouterr().out)

    # 5) probe 仅音频能量允许，但重叠字幕脱敏；请求抽帧必被拒绝
    assert kikusub.main(["probe", "--from", "0", "--to", "3.5", "--json", "--runtime", str(path)]) == 0
    out_probe_json = capsys.readouterr().out
    _assert_zero_leak(out_probe_json)
    probe_data = json.loads(out_probe_json)
    assert probe_data["redacted"] is True
    assert "text" not in probe_data["cues"][0]

    assert kikusub.main(["probe", "--from", "0", "--to", "3.5", "--runtime", str(path)]) == 0
    _assert_zero_leak(capsys.readouterr().out)

    # 确认全程从未请求过服务端抽帧接口
    assert frame_hits["cue_frame"] == 0
    assert frame_hits["range_frames"] == 0


def test_project_exposes_audio_channels(server, tmp_path, capsys):
    _Handler.routes = {
        ("GET", "/api/health"): lambda h, b: (200, {"ok": True}),
        ("GET", "/api/config"): lambda h, b: (200, {"version": "0.9.0", "engines": []}),
        ("GET", "/api/session"): lambda h, b: (
            200,
            {
                "media": {
                    "id": "m1",
                    "path": "/tmp/asmr.wav",
                    "duration": 120.0,
                    "audio_streams": [{"index": 0, "channels": 2, "sample_rate": 48000}],
                },
                "mode": "standard",
            },
        ),
        ("GET", "/api/cues"): lambda h, b: (200, {"count": 10, "digest": "abc"}),
        ("GET", "/api/proposals/status"): lambda h, b: (200, {"items": []}),
    }
    path = _runtime(tmp_path, server)
    assert kikusub.main(["project", "--json", "--runtime", str(path)]) == 0
    out = json.loads(capsys.readouterr().out)
    assert out["media"]["audio_channels"] == 2

    assert kikusub.main(["project", "--runtime", str(path)]) == 0
    txt = capsys.readouterr().out
    assert "2ch 双声道" in txt


def test_retry_warns_whole_clip_over_limit_and_suggests_rescue_on_stereo(server, tmp_path, capsys):
    _Handler.routes = {
        ("GET", "/api/health"): lambda h, b: (200, {"ok": True}),
        ("GET", "/api/session/mode"): lambda h, b: (200, {"mode": "standard", "sensitive": False}),
        ("GET", "/api/session"): lambda h, b: (
            200,
            {
                "media": {
                    "id": "m1",
                    "path": "/tmp/asmr.wav",
                    "duration": 600.0,
                    "audio_streams": [{"index": 0, "channels": 2}],
                },
                "review_source": {"engine": "qwen"},
            },
        ),
        ("POST", "/api/jobs"): lambda h, b: (200, {"id": "j1"}),
        ("GET", "/api/jobs/j1"): lambda h, b: (
            200,
            {
                "status": "done",
                "result": {
                    "engine": "whisper",
                    "cues": [],
                    "char_count": 0,
                    "short_clip_fallback": False,
                },
            },
        ),
    }
    path = _runtime(tmp_path, server)
    # 超过 20s 传 --whole-clip，且为双声道空结果 -> 双重告警 + suggest_rescue
    assert (
        kikusub.main(
            [
                "retry",
                "--from",
                "100",
                "--to",
                "145",
                "--engine",
                "whisper",
                "--whole-clip",
                "--json",
                "--runtime",
                str(path),
            ]
        )
        == 0
    )
    out = json.loads(capsys.readouterr().out)
    assert out["audio_channels"] == 2
    assert out["suggest_rescue"] is True
    assert len(out["warnings"]) == 2
    assert "20s" in out["warnings"][0]
    assert "kikusub rescue" in out["warnings"][1]

    # 12s < dur <= 20s -> 命中 12s 告警
    assert (
        kikusub.main(
            [
                "retry",
                "--from",
                "100",
                "--to",
                "116",
                "--engine",
                "whisper",
                "--whole-clip",
                "--json",
                "--runtime",
                str(path),
            ]
        )
        == 0
    )
    out2 = json.loads(capsys.readouterr().out)
    assert "12s" in out2["warnings"][0]


def test_handoff_add_warns_when_stereo_without_rescue(server, tmp_path, capsys):
    _Handler.routes = {
        ("GET", "/api/health"): lambda h, b: (200, {"ok": True}),
        ("GET", "/api/session"): lambda h, b: (
            200,
            {
                "media": {
                    "id": "m1",
                    "audio_streams": [{"index": 0, "channels": 2}],
                }
            },
        ),
        ("POST", "/api/handoff"): lambda h, b: (
            200,
            {"item": {"id": "h1", "reason": b.get("reason")}, "pending": 1},
        ),
    }
    path = _runtime(tmp_path, server)
    assert (
        kikusub.main(
            [
                "handoff",
                "add",
                "--from",
                "350",
                "--to",
                "370",
                "--reason",
                "听不清",
                "--tried",
                "whisper whole-clip",
                "--skip-ear",
                "--json",
                "--runtime",
                str(path),
            ]
        )
        == 0
    )
    out = json.loads(capsys.readouterr().out)
    assert out["suggest_rescue"] is True
    assert "kikusub rescue" in out["warning"]

    # 若已尝试过 rescue，则不重复告警
    assert (
        kikusub.main(
            [
                "handoff",
                "add",
                "--from",
                "350",
                "--to",
                "370",
                "--reason",
                "听不清",
                "--tried",
                "rescue whisper L/R",
                "--skip-ear",
                "--json",
                "--runtime",
                str(path),
            ]
        )
        == 0
    )
    out2 = json.loads(capsys.readouterr().out)
    assert "suggest_rescue" not in out2
    assert "warning" not in out2


def test_qa_mark_ids_space_and_comma_mixed(server, tmp_path, capsys):
    seen: list[dict] = []

    def handle_qa_batch(headers, body):
        _assert_auth(headers)
        seen.append(body)
        return 200, {"ok": True, "updated": len(body.get("ids") or []), "action": body.get("action")}

    _Handler.routes = {
        ("GET", "/api/health"): lambda h, b: (200, {"ok": True}),
        ("GET", "/api/session/mode"): lambda h, b: (200, {"mode": "standard", "sensitive": False}),
        ("POST", "/api/qa/batch"): handle_qa_batch,
    }
    path = _runtime(tmp_path, server)

    # Space-separated --ids
    assert (
        kikusub.main(
            [
                "qa",
                "mark",
                "--ids",
                "id1",
                "id2",
                "--status",
                "skipped",
                "--resolution",
                "not-speech",
                "--json",
                "--runtime",
                str(path),
            ]
        )
        == 0
    )
    capsys.readouterr()
    assert seen[-1]["ids"] == ["id1", "id2"]
    assert seen[-1]["status"] == "skipped"
    assert seen[-1]["resolution"] == "not-speech"

    # Mixed comma + space-separated --ids
    assert (
        kikusub.main(
            [
                "qa",
                "mark",
                "--ids",
                "id1,id2",
                "id3",
                "--status",
                "skipped",
                "--resolution",
                "not-speech",
                "--json",
                "--runtime",
                str(path),
            ]
        )
        == 0
    )
    capsys.readouterr()
    assert seen[-1]["ids"] == ["id1", "id2", "id3"]


def test_qa_list_defaults_to_mode_v2_and_supports_raw_flag(server, tmp_path, capsys, monkeypatch):
    seen_paths: list[str] = []
    from tools.kikusub.cli_common import Client

    orig_get = Client.get

    def _spy_get(self, path: str, *args, **kwargs):
        seen_paths.append(path)
        return orig_get(self, path, *args, **kwargs)

    monkeypatch.setattr(Client, "get", _spy_get)
    _Handler.routes = {
        ("GET", "/api/health"): lambda h, b: (200, {"ok": True}),
        ("GET", "/api/session/mode"): lambda h, b: (200, {"mode": "standard", "sensitive": False}),
        ("GET", "/api/qa"): lambda h, b: (
            200,
            {"phase": "done", "engine": "whisper", "items": [], "statuses": {}, "counts": {"pending": 0}},
        ),
    }
    path = _runtime(tmp_path, server)

    assert kikusub.main(["qa", "--json", "--runtime", str(path)]) == 0
    capsys.readouterr()
    qa_paths = [p for p in seen_paths if p.startswith("/api/qa")]
    assert qa_paths[-1] == "/api/qa?mode=v2"

    assert kikusub.main(["qa", "--raw", "--json", "--runtime", str(path)]) == 0
    capsys.readouterr()
    qa_paths = [p for p in seen_paths if p.startswith("/api/qa")]
    assert qa_paths[-1] == "/api/qa?mode=raw"




