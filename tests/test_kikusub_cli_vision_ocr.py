"""Step 2.2：CLI `kikusub local-llm vision-ocr` 与 `local-llm vision` 联动回归测试。"""

from __future__ import annotations

import http.server
import json
import os
import threading
from pathlib import Path

import pytest

from tools.kikusub import kikusub


class _MockHandler(http.server.BaseHTTPRequestHandler):
    routes: dict[tuple[str, str], object] = {}

    def _dispatch(self, method: str) -> None:
        length = int(self.headers.get("Content-Length") or 0)
        body = self.rfile.read(length).decode("utf-8") if length > 0 else ""
        path = self.path.split("?", 1)[0]
        fn = self.routes.get((method, path))
        if fn is None:
            self.send_response(404)
            self.end_headers()
            self.wfile.write(b'{"detail":"not found"}')
            return
        code, payload = fn(self.headers, body)
        raw = json.dumps(payload, ensure_ascii=False).encode("utf-8")
        self.send_response(code)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(raw)))
        self.end_headers()
        self.wfile.write(raw)

    def do_GET(self) -> None:
        self._dispatch("GET")

    def do_POST(self) -> None:
        self._dispatch("POST")

    def log_message(self, format: str, *args) -> None:  # noqa: A002
        return


@pytest.fixture()
def mock_runtime(tmp_path: Path):
    srv = http.server.ThreadingHTTPServer(("127.0.0.1", 0), _MockHandler)
    t = threading.Thread(target=srv.serve_forever, daemon=True)
    t.start()
    rt = tmp_path / "runtime.json"
    rt.write_text(
        json.dumps(
            {
                "app": "KikuSub",
                "port": srv.server_address[1],
                "token": "cli-ocr-tok",
                "pid": os.getpid(),
                "session_id": "test-ocr-session",
                "api_version": "9.9.9",
            }
        ),
        encoding="utf-8",
    )
    try:
        yield rt
    finally:
        srv.shutdown()
        srv.server_close()


def test_cli_vision_shows_text_frames_and_ocr_recommended(mock_runtime: Path, capsys):
    _MockHandler.routes = {
        ("GET", "/api/health"): lambda h, b: (200, {"ok": True}),
        ("POST", "/api/ai/local-vision"): lambda h, b: (
            200,
            {
                "mouth_moving": False,
                "speech_likely": False,
                "scene_changed": False,
                "has_onscreen_text": True,
                "onscreen_text": None,
                "text_frames": [2, 3],
                "ocr_recommended": True,
                "speaker_switched": False,
                "confidence": 0.91,
                "question_kind": "speech_check",
                "frames": 4,
                "sensitive": True,
                "model": "qwen3-vl",
                "elapsed_ms": 8400,
            },
        ),
    }

    rc = kikusub.main(
        [
            "local-llm",
            "vision",
            "--from",
            "00:28.89",
            "--to",
            "00:48.84",
            "--runtime",
            str(mock_runtime),
        ]
    )
    assert rc == 0
    out = capsys.readouterr().out
    assert "text_frames=[2, 3]" in out
    assert "ocr_recommended=True" in out
    assert "vision-ocr" in out


def test_cli_vision_ocr_standard_and_sensitive_zero_leak(mock_runtime: Path, capsys):
    captured: list[dict] = []

    def handle_ocr(headers, body):
        req = json.loads(body)
        captured.append(req)
        if req.get("prefix") == "SENSITIVE_CASE":
            return (
                200,
                {
                    "start": req["start"],
                    "end": req["end"],
                    "range_tc": "00:28–00:48",
                    "mode": "static_plateau",
                    "found": 1,
                    "inserted": 1,
                    "applied": True,
                    "vlm_calls": 1,
                    "handoff_resolved": 1,
                    "sensitive": True,
                    "redacted": True,
                    "elapsed_ms": 9200,
                    "segments": [
                        {
                            "start": 32.5,
                            "end": 46.4,
                            "range_tc": "00:32–00:46",
                            "text_kind": "notice",
                            "language": "ja",
                            "char_count": 56,
                            "line_count": 2,
                            "confidence": 0.95,
                            "cue_index": 2,
                            # 即使模拟响应意外带了 text，CLI 纵深防御也必须剥离
                            "text": "SHOULD_NEVER_PRINT_IN_SENSITIVE",
                        }
                    ],
                },
            )
        return (
            200,
            {
                "start": req["start"],
                "end": req["end"],
                "range_tc": "00:28–00:48",
                "mode": "static_plateau",
                "found": 1,
                "inserted": 1 if req.get("apply") else 0,
                "applied": bool(req.get("apply")),
                "vlm_calls": 1,
                "handoff_resolved": 1 if req.get("apply") else 0,
                "sensitive": False,
                "redacted": False,
                "elapsed_ms": 9100,
                "segments": [
                    {
                        "start": 32.5,
                        "end": 46.4,
                        "range_tc": "00:32–00:46",
                        "text_kind": "notice",
                        "language": "ja",
                        "text": f"{req.get('prefix', '')}ヘッドホン推奨",
                        "lines": ["ヘッドホン推奨"],
                        "char_count": 7,
                        "line_count": 1,
                        "confidence": 0.95,
                        "cue_index": 2 if req.get("apply") else None,
                    }
                ],
            },
        )

    _MockHandler.routes = {
        ("GET", "/api/health"): lambda h, b: (200, {"ok": True}),
        ("POST", "/api/ai/local-vision/ocr"): handle_ocr,
    }

    # 1) 标准模式 + --apply + --prefix + --json
    rc1 = kikusub.main(
        [
            "local-llm",
            "vision-ocr",
            "--from",
            "00:28.89",
            "--to",
            "00:48.84",
            "--apply",
            "--prefix",
            "【画面】",
            "--max-calls",
            "4",
            "--json",
            "--runtime",
            str(mock_runtime),
        ]
    )
    assert rc1 == 0
    j1 = json.loads(capsys.readouterr().out)
    assert j1["applied"] is True and j1["inserted"] == 1
    assert j1["segments"][0]["text"] == "【画面】ヘッドホン推奨"
    assert captured[-1]["start"] == pytest.approx(28.89, abs=0.01)
    assert captured[-1]["end"] == pytest.approx(48.84, abs=0.01)
    assert captured[-1]["max_vlm_calls"] == 4
    assert captured[-1]["resolve_handoff"] is True

    # 2) 敏感模式：终端和 JSON 输出都严格零正文泄露
    rc2 = kikusub.main(
        [
            "local-llm",
            "vision-ocr",
            "--from",
            "28.89",
            "--to",
            "48.84",
            "--apply",
            "--prefix",
            "SENSITIVE_CASE",
            "--runtime",
            str(mock_runtime),
        ]
    )
    assert rc2 == 0
    out_sens = capsys.readouterr().out
    assert "SHOULD_NEVER_PRINT_IN_SENSITIVE" not in out_sens
    assert "敏感模式已脱敏" in out_sens
    assert "已自动消化人耳交接：1 项" in out_sens

    rc3 = kikusub.main(
        [
            "local-llm",
            "vision-ocr",
            "--from",
            "28.89",
            "--to",
            "48.84",
            "--apply",
            "--prefix",
            "SENSITIVE_CASE",
            "--json",
            "--runtime",
            str(mock_runtime),
        ]
    )
    assert rc3 == 0
    raw_json = capsys.readouterr().out
    assert "SHOULD_NEVER_PRINT_IN_SENSITIVE" not in raw_json
    j3 = json.loads(raw_json)
    assert "text" not in j3["segments"][0]

    # 3) 非法时间范围返回非零退出码
    rc_bad = kikusub.main(
        [
            "local-llm",
            "vision-ocr",
            "--from",
            "50",
            "--to",
            "20",
            "--runtime",
            str(mock_runtime),
        ]
    )
    assert rc_bad != 0


def test_cli_vision_ocr_default_fast_vs_vlm_flag_and_messages(mock_runtime: Path, capsys):
    captured: list[dict] = []

    def handle_ocr(headers, body):
        req = json.loads(body)
        captured.append(req)
        if req.get("use_vlm"):
            return (
                200,
                {
                    "start": req["start"],
                    "end": req["end"],
                    "range_tc": "00:00–00:10",
                    "mode": "vision_timeline",
                    "found": 1,
                    "inserted": 0,
                    "applied": False,
                    "vlm_calls": 2,
                    "vlm_verified": False,
                    "sensitive": False,
                    "redacted": False,
                    "elapsed_ms": 1200,
                    "segments": [],
                },
            )
        return (
            200,
            {
                "start": req["start"],
                "end": req["end"],
                "range_tc": "00:00–00:10",
                "mode": "vision_timeline",
                "found": 1,
                "inserted": 0,
                "applied": False,
                "vlm_calls": 0,
                "vlm_verified": False,
                "sensitive": False,
                "redacted": False,
                "elapsed_ms": 900,
                "segments": [],
            },
        )

    _MockHandler.routes = {
        ("GET", "/api/health"): lambda h, b: (200, {"ok": True}),
        ("POST", "/api/ai/local-vision/ocr"): handle_ocr,
    }

    # 默认极速直出：use_vlm=False，输出提示不含告警图标
    rc1 = kikusub.main(
        ["local-llm", "vision-ocr", "--from", "0", "--to", "10", "--runtime", str(mock_runtime)]
    )
    assert rc1 == 0
    out1 = capsys.readouterr().out
    assert captured[-1]["use_vlm"] is False
    assert "Apple Vision 极速直出" in out1
    assert "⚠" not in out1

    # 显式 --vlm 且降级：use_vlm=True，仍输出 ⚠ 告警（R13）
    rc2 = kikusub.main(
        [
            "local-llm",
            "vision-ocr",
            "--from",
            "0",
            "--to",
            "10",
            "--vlm",
            "--runtime",
            str(mock_runtime),
        ]
    )
    assert rc2 == 0
    out2 = capsys.readouterr().out
    assert captured[-1]["use_vlm"] is True
    assert "⚠" in out2
