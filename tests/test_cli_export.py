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

def test_transcribe_dual_preset_progress_and_zero_leak(server, tmp_path, capsys):
    state = {"posted": [], "polls": 0}

    def get_preset(headers, body):
        _assert_auth(headers)
        return 200, {
            "name": "深夜动画",
            "engine": "qwen",
            "values": {"qwen.vad_threshold": 0.25},
        }

    def post_job(headers, body):
        _assert_auth(headers)
        state["posted"].append(body)
        return 201, {"id": "job-tr-1", "status": "running"}

    def get_job(headers, body):
        state["polls"] += 1
        if state["polls"] == 1:
            return 200, {"status": "running", "percent": 35, "stage": "[1/2] 主引擎 · 识别中"}
        return 200, {
            "status": "done",
            "result": {
                "dual": True,
                "engine": "qwen",
                "primary_engine": "qwen",
                "secondary_engine": "whisper",
                "cue_count": 18,
                "primary_cues": 18,
                "secondary_cues": 17,
                "ensemble_count": 3,
                "char_count": 210,
                "pending_qa": 4,
                "elapsed": 42.3,
                "out_path": str(tmp_path / "ep.Qwen3-ASR.srt"),
                "export_dir": str(tmp_path),
                "cues": [{"start": 1.0, "end": 2.5, "text": "敏感正文严禁泄露"}],
                "preview": "敏感正文严禁泄露",
                "report": {
                    "quality": {"missed": 1, "ensemble": 3},
                    "sections": [{"items": [{"text": "敏感正文严禁泄露"}]}],
                },
                "summary": "主稿 18 条 / 第二列 17 条 / 新增 3 条补漏建议",
            },
        }

    _Handler.routes = {
        ("GET", "/api/health"): lambda h, b: (200, {"ok": True}),
        ("GET", "/api/session"): lambda h, b: (
            200,
            {"media": {"id": "m1"}, "mode": "sensitive", "sensitive": True},
        ),
        ("GET", "/api/session/mode"): lambda h, b: (
            200,
            {"mode": "sensitive", "sensitive": True},
        ),
        ("GET", "/api/presets"): lambda h, b: (
            200,
            {"items": [{"name": "深夜动画", "engine": "qwen"}]},
        ),
        ("GET", "/api/presets/%E6%B7%B1%E5%A4%9C%E5%8A%A8%E7%94%BB"): get_preset,
        ("POST", "/api/jobs"): post_job,
        ("GET", "/api/jobs/job-tr-1"): get_job,
    }
    rt = _runtime(tmp_path, server)

    # 通过 --preset 自动反查绑定引擎 + --dual + --separate + 区间 replace_range
    code = kikusub.main(
        [
            "transcribe",
            "--preset",
            "深夜动画",
            "--dual",
            "whisper",
            "--separate",
            "vad_only",
            "--from",
            "10.0",
            "--to",
            "120.0",
            "--apply",
            "replace_range",
            "--json",
            "--runtime",
            str(rt),
        ]
    )
    assert code == 0
    captured = capsys.readouterr()
    assert "[35%] [1/2] 主引擎 · 识别中" in captured.err
    assert "敏感正文严禁泄露" not in captured.out
    assert "敏感正文严禁泄露" not in captured.err
    out = json.loads(captured.out)
    assert out["dual"] is True
    assert out["primary_engine"] == "qwen"
    assert out["secondary_engine"] == "whisper"
    assert out["primary_cues"] == 18
    assert out["secondary_cues"] == 17
    assert out["ensemble_count"] == 3
    assert out["quality"] == {"missed": 1, "ensemble": 3}
    assert out["redacted"] is True

    sent = state["posted"][0]
    assert sent["kind"] == "dual"
    assert sent["engine"] == "qwen"
    assert sent["secondary_engine"] == "whisper"
    assert sent["separate_vocals"] is True
    assert sent["separate_mode"] == "vad_only"
    assert sent["apply"] == "replace_range"
    assert sent["start"] == 10.0 and sent["end"] == 120.0
    assert sent["params"] == {"qwen.vad_threshold": 0.25}

    # replace_range 缺少 --from 必须拦截
    assert (
        kikusub.main(
            ["transcribe", "--engine", "qwen", "--apply", "replace_range", "--runtime", str(rt)]
        )
        == 2
    )
    assert "--from" in capsys.readouterr().err


def test_export_srt_and_video(server, tmp_path, capsys):
    seen: list[tuple[str, dict]] = []
    poll_state = {"polls": 0}

    def post_srt(headers, body):
        _assert_auth(headers)
        seen.append(("srt", body))
        return 200, {
            "path": str(tmp_path / "ep.reviewed.bilingual.srt"),
            "name": "ep.reviewed.bilingual.srt",
            "requested_name": "ep.reviewed.bilingual.srt",
            "renamed": False,
            "text": "1\n00:00:01,000 --> 00:00:02,000\n秘密台词绝不能打印\n",
            "format": body["format"],
            "count": 2,
            "track": body["track"],
            "lang": body["lang"],
            "clip": "00m10s-01m00s" if body["clip_end"] > 0 else None,
            "skipped": 0,
        }

    def post_plan(headers, body):
        _assert_auth(headers)
        seen.append(("plan", body))
        return 200, {
            "plan": {
                "width": 1920,
                "height": 1080,
                "estimated_mb": 42.5,
                "warnings": ["HEVC 编码耗时较长"],
            },
            "out_dir": str(tmp_path),
            "fonts_ok": True,
            "font_error": "",
        }

    def post_export(headers, body):
        _assert_auth(headers)
        seen.append(("video", body))
        return 201, {"id": "job-exp-1", "status": "running"}

    def get_export_job(headers, body):
        poll_state["polls"] += 1
        if poll_state["polls"] == 1:
            return 200, {"status": "running", "percent": 60, "stage": "编码中 60%"}
        return 200, {
            "status": "done",
            "result": {
                "path": str(tmp_path / "ep.subbed.mp4"),
                "name": "ep.subbed.mp4",
                "size": 15 * 1024 * 1024,
                "elapsed": 18.4,
                "srt_path": str(tmp_path / "ep.subbed.bilingual.srt"),
            },
        }

    _Handler.routes = {
        ("GET", "/api/health"): lambda h, b: (200, {"ok": True}),
        ("GET", "/api/session"): lambda h, b: (200, {"media": {"id": "m1"}}),
        ("GET", "/api/session/mode"): lambda h, b: (200, {"mode": "sensitive", "sensitive": True}),
        ("POST", "/api/cues/export"): post_srt,
        ("POST", "/api/export/plan"): post_plan,
        ("POST", "/api/export"): post_export,
        ("GET", "/api/jobs/job-exp-1"): get_export_job,
    }
    rt = _runtime(tmp_path, server)

    # 1) export srt（敏感模式零正文泄露 + 片段参数）
    assert (
        kikusub.main(
            [
                "export",
                "srt",
                "--format",
                "vtt",
                "--track",
                "both",
                "--lang",
                "zh-Hans",
                "--from",
                "10",
                "--to",
                "60",
                "--json",
                "--runtime",
                str(rt),
            ]
        )
        == 0
    )
    srt_raw = capsys.readouterr().out
    assert "秘密台词绝不能打印" not in srt_raw
    srt_out = json.loads(srt_raw)
    assert srt_out["format"] == "VTT"
    assert srt_out["track"] == "both" and srt_out["lang"] == "zh-Hans"
    assert srt_out["redacted"] is True
    assert "text" not in srt_out and srt_out["char_count"] > 0
    assert seen[0][1]["clip_start"] == 10.0 and seen[0][1]["clip_end"] == 60.0

    # 2) export video --plan-only
    assert (
        kikusub.main(
            [
                "export",
                "video",
                "--plan-only",
                "--track",
                "both",
                "--lang",
                "zh-Hans",
                "--preset",
                "high",
                "--codec",
                "hevc",
                "--json",
                "--runtime",
                str(rt),
            ]
        )
        == 0
    )
    plan_out = json.loads(capsys.readouterr().out)
    assert plan_out["plan_only"] is True
    assert plan_out["plan"]["estimated_mb"] == 42.5
    assert seen[1][0] == "plan"
    assert seen[1][1]["preset"] == "high" and seen[1][1]["codec"] == "hevc"

    # 3) export video 执行编码并轮询完成
    assert (
        kikusub.main(
            [
                "export",
                "video",
                "--track",
                "both",
                "--lang",
                "zh-Hans",
                "--preset",
                "balanced",
                "--out-dir",
                str(tmp_path),
                "--json",
                "--runtime",
                str(rt),
            ]
        )
        == 0
    )
    vid_cap = capsys.readouterr()
    assert "[60%] 编码中 60%" in vid_cap.err
    vid_out = json.loads(vid_cap.out)
    assert vid_out["plan_only"] is False
    assert vid_out["path"] == str(tmp_path / "ep.subbed.mp4")
    assert vid_out["srt_path"] == str(tmp_path / "ep.subbed.bilingual.srt")
    assert seen[2][0] == "video" and seen[2][1]["out_dir"] == str(tmp_path.resolve())

    # 4) track=both 缺 --lang 报错
    assert kikusub.main(["export", "srt", "--track", "both", "--runtime", str(rt)]) == 2
    assert "--lang" in capsys.readouterr().err


def test_transcribe_param_overrides(server, tmp_path: Path, capsys):
    """`kikusub transcribe --param KEY=VAL` 支持省略前缀并按类型解析覆盖参数。"""
    captured: list[dict] = []

    def post_job(_headers, body):
        captured.append(dict(body or {}))
        return 201, {"id": "job-param-1", "status": "done"}

    _Handler.routes = {
        ("GET", "/api/health"): lambda _h, _b: (200, {"ok": True}),
        ("GET", "/api/session"): lambda _h, _b: (
            200,
            {"media": {"id": "m1", "name": "demo.mp4"}, "mode": "standard", "sensitive": False},
        ),
        ("GET", "/api/session/mode"): lambda _h, _b: (
            200,
            {"mode": "standard", "sensitive": False},
        ),
        ("POST", "/api/jobs"): post_job,
        ("GET", "/api/jobs/job-param-1"): lambda _h, _b: (
            200,
            {"status": "done", "result": {"engine": "firered", "cue_count": 3, "char_count": 30}},
        ),
    }
    rt = _runtime(tmp_path, server)
    rc = kikusub.main(
        [
            "transcribe",
            "--engine",
            "firered",
            "--param",
            "strip_trailing_punc=true",
            "--param",
            "firered.max_cue_chars=18",
            "--param",
            "vad_threshold=0.25",
            "--quiet",
            "--json",
            "--runtime",
            str(rt),
        ]
    )
    assert rc == 0
    out = json.loads(capsys.readouterr().out)
    assert out["engine"] == "firered"
    assert captured[0]["params"] == {
        "firered.strip_trailing_punc": True,
        "firered.max_cue_chars": 18,
        "firered.vad_threshold": 0.25,
    }

    # 缺少 = 号直接拒退
    bad_rc = kikusub.main(
        ["transcribe", "--engine", "firered", "--param", "broken_arg", "--runtime", str(rt)]
    )
    assert bad_rc != 0
    assert "KEY=VAL" in capsys.readouterr().err


def test_export_cli_parity_no_sub_outdir_and_estimate(server, tmp_path: Path, capsys):
    """CLI 对齐 GUI：video 全参数（含无字幕）、srt --out-dir 与 estimate 默认 standard + media_id。"""
    seen: list[tuple[str, dict]] = []

    def post_plan(headers, body):
        _assert_auth(headers)
        seen.append(("plan", body))
        return 200, {
            "plan": {"width": 1920, "height": 1080, "warnings": []},
            "out_dir": str(tmp_path),
            "fonts_ok": True,
            "font_error": "",
        }

    def post_srt(headers, body):
        _assert_auth(headers)
        seen.append(("srt", body))
        return 200, {
            "path": str(Path(body["out_dir"]) / "demo.srt"),
            "name": "demo.srt",
            "requested_name": "demo.srt",
            "renamed": False,
            "text": "1\n00:00:01,000 --> 00:00:02,000\nhello\n",
            "format": body["format"],
            "count": 1,
            "track": body["track"],
            "lang": body["lang"],
            "clip": None,
            "skipped": 0,
        }

    def post_estimate(headers, body):
        _assert_auth(headers)
        seen.append(("estimate", body))
        return 200, {
            "estimate": {"bytes": 12_345_678, "sampled_seconds": 18.0, "method": "sample"},
            "duration": 60.0,
            "audio_bitrate": 192000,
            "rate_tag": "cq38",
        }

    _Handler.routes = {
        ("GET", "/api/health"): lambda h, b: (200, {"ok": True}),
        ("GET", "/api/session"): lambda h, b: (200, {"media": {"id": "m-hdr-1"}}),
        ("GET", "/api/session/mode"): lambda h, b: (200, {"mode": "standard", "sensitive": False}),
        ("POST", "/api/export/plan"): post_plan,
        ("POST", "/api/cues/export"): post_srt,
        ("POST", "/api/export/estimate"): post_estimate,
    }
    rt = _runtime(tmp_path, server)

    # 1) export video --track none + 全套新参数
    rc1 = kikusub.main(
        [
            "export",
            "video",
            "--plan-only",
            "--track",
            "none",
            "--preset",
            "standard",
            "--rate-control",
            "quality",
            "--quality",
            "42",
            "--encoder-engine",
            "hardware",
            "--container",
            "mkv",
            "--audio-track",
            "all",
            "--fps-mode",
            "cap_30",
            "--cfr",
            "--output-name",
            "demo",
            "--split-by-chapter",
            "--json",
            "--runtime",
            str(rt),
        ]
    )
    assert rc1 == 0
    capsys.readouterr()
    assert seen[0][0] == "plan"
    body_vid = seen[0][1]
    assert body_vid["track"] == "none"
    assert body_vid["lang"] == ""
    assert body_vid["export_srt"] is False
    assert body_vid["preset"] == "standard"
    assert body_vid["rate_control"] == "quality"
    assert body_vid["quality"] == 42.0
    assert body_vid["encoder_engine"] == "hardware"
    assert body_vid["container"] == "mkv"
    assert body_vid["audio_track"] == "all"
    assert body_vid["fps_mode"] == "cap_30"
    assert body_vid["cfr"] is True
    assert body_vid["output_name"] == "demo"
    assert body_vid["split_by_chapter"] is True

    # 2) export srt --out-dir 规范化透传
    custom_dir = tmp_path / "custom_out"
    rc2 = kikusub.main(
        [
            "export",
            "srt",
            "--out-dir",
            str(custom_dir),
            "--json",
            "--runtime",
            str(rt),
        ]
    )
    assert rc2 == 0
    capsys.readouterr()
    assert seen[1][0] == "srt"
    assert seen[1][1]["out_dir"] == str(custom_dir.resolve())

    # 3) export estimate 默认 preset=standard 且携带 media_id
    rc3 = kikusub.main(
        [
            "export",
            "estimate",
            "--json",
            "--runtime",
            str(rt),
        ]
    )
    assert rc3 == 0
    est_out = json.loads(capsys.readouterr().out)
    assert est_out["estimate"]["bytes"] == 12_345_678
    assert seen[2][0] == "estimate"
    assert seen[2][1]["media_id"] == "m-hdr-1"
    assert seen[2][1]["preset"] == "standard"
    assert seen[2][1]["rate_control"] == "quality"
    assert seen[2][1]["encoder_engine"] == "auto"

