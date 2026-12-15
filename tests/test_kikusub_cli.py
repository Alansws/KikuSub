"""`kikusub` CLI：运行时发现、只读输出、提案提交与错误透传。

不起真实 sidecar：用 stdlib 的 ThreadingHTTPServer 演服务端，验证 CLI 的
HTTP 契约（Bearer / X-Kikusub-Session）与命令输出形状。
"""

from __future__ import annotations

import json
import os
import sys
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

import pytest

from tools.kikusub import kikusub

TOKEN = "cli-token"
SESSION = "cli-session"


class _Handler(BaseHTTPRequestHandler):
    routes: dict = {}

    def log_message(self, *args):  # noqa: D401 - 静音
        return

    def _reply(self, status: int, payload, extra_headers: dict | None = None) -> None:
        if isinstance(payload, (bytes, bytearray)):
            body = bytes(payload)
            content_type = (extra_headers or {}).get("Content-Type", "application/octet-stream")
        else:
            body = json.dumps(payload, ensure_ascii=False).encode("utf-8")
            content_type = "application/json"
        self.send_response(status)
        self.send_header("Content-Type", content_type)
        for key, value in (extra_headers or {}).items():
            if key.lower() != "content-type":
                self.send_header(key, str(value))
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def _dispatch(self, method: str) -> None:
        length = int(self.headers.get("Content-Length") or 0)
        body = json.loads(self.rfile.read(length).decode("utf-8")) if length else None
        key = (method, self.path.split("?")[0])
        handler = self.routes.get(key)
        if handler is None:
            self._reply(404, {"detail": "not found"})
            return
        self.last_query = self.path.split("?", 1)[1] if "?" in self.path else ""
        result = handler(self.headers, body)
        if isinstance(result, tuple) and len(result) == 3:
            status, payload, extra_headers = result
            self._reply(status, payload, extra_headers)
        else:
            status, payload = result
            self._reply(status, payload)

    def do_GET(self):
        self._dispatch("GET")

    def do_POST(self):
        self._dispatch("POST")

    def do_PATCH(self):
        self._dispatch("PATCH")

    def do_DELETE(self):
        self._dispatch("DELETE")


@pytest.fixture()
def server():
    httpd = ThreadingHTTPServer(("127.0.0.1", 0), _Handler)
    _Handler.routes = {}
    thread = threading.Thread(target=httpd.serve_forever, daemon=True)
    thread.start()
    try:
        yield httpd
    finally:
        httpd.shutdown()
        httpd.server_close()


def _runtime(tmp_path: Path, httpd: ThreadingHTTPServer, *, pid: int | None = None) -> Path:
    path = tmp_path / "runtime.json"
    path.write_text(
        json.dumps(
            {
                "app": "KikuSub",
                "port": httpd.server_address[1],
                "token": TOKEN,
                "pid": os.getpid() if pid is None else pid,
                "session_id": SESSION,
                "api_version": "9.9.9",
            }
        ),
        "utf-8",
    )
    return path


def _cues(count: int = 2):
    return {
        "count": count,
        "digest": "d" * 64,
        "cues": [
            {"start": 0.0, "end": 1.0, "text": "おはよう"},
            {"start": 2.0, "end": 3.0, "text": "今日は雨だ"},
        ],
        "review_source": {"engine": "AnimeWhisper", "name": "episode.AnimeWhisper.srt"},
    }


def _assert_auth(headers) -> None:
    assert headers.get("Authorization") == f"Bearer {TOKEN}"
    assert headers.get("X-Kikusub-Session") == SESSION
    assert headers.get("X-Kikusub-Actor") == "cli"


def test_project_json(server, tmp_path, capsys):
    _Handler.routes = {
        ("GET", "/api/health"): lambda h, b: (200, {"ok": True, "version": "9.9.9"}),
        ("GET", "/api/config"): lambda h, b: (
            200,
            {"version": "9.9.9", "output_dir": str(tmp_path), "export_dir": str(tmp_path)},
        ),
        ("GET", "/api/session"): lambda h, b: (
            200,
            {
                "media": {"id": "m1", "path": str(tmp_path / "episode.mkv"), "duration": 120.0},
                "review_source": {"engine": "AnimeWhisper"},
            },
        ),
        ("GET", "/api/cues"): lambda h, b: (200, _cues()),
        ("GET", "/api/proposals/status"): lambda h, b: (
            200,
            {"items": [{"kind": "polish", "lang": "", "path": "/x.ai-polish.json"}], "revision": "r1"},
        ),
    }
    path = _runtime(tmp_path, server)
    code = kikusub.main(["project", "--json", "--runtime", str(path)])
    assert code == 0
    out = json.loads(capsys.readouterr().out)
    assert out["cues"]["count"] == 2
    assert out["cues"]["digest"] == "d" * 64
    assert out["app"]["version"] == "9.9.9"
    assert out["proposals"][0]["kind"] == "polish"


def test_cues_merges_metrics_and_b(server, tmp_path, capsys):
    def evidence(headers, body):
        _assert_auth(headers)
        return (
            200,
            {
                "vocals_cached": True,
                "items": [
                    {"i": 1, "raw_dbfs": -31.0, "vocals_dbfs": -33.0},
                    {"i": 2, "raw_dbfs": -85.2, "vocals_dbfs": -85.2},
                ],
            },
        )

    _Handler.routes = {
        ("GET", "/api/health"): lambda h, b: (200, {"ok": True}),
        ("GET", "/api/cues"): lambda h, b: (200, _cues()),
        ("GET", "/api/evidence/cues"): evidence,
        ("GET", "/api/alt-review"): lambda h, b: (
            200,
            {
                "rows": [
                    {"a_indices": [0], "b_indices": [0], "kind": "diff", "b_text": "おはようございます"}
                ]
            },
        ),
    }
    path = _runtime(tmp_path, server)
    code = kikusub.main(["cues", "--json", "--with-b", "--runtime", str(path)])
    assert code == 0
    out = json.loads(capsys.readouterr().out)
    assert out["items"][0]["raw_dbfs"] == -31.0
    assert out["items"][1]["vocals_dbfs"] == -85.2
    assert out["items"][0]["b_text"] == "おはようございます"
    assert out["vocals_cached"] is True


def test_listen_prints_current_and_result(server, tmp_path, capsys):
    state = {"posted": None, "polls": 0}

    def post_job(headers, body):
        _assert_auth(headers)
        state["posted"] = body
        return 201, {"id": "job-1", "status": "running"}

    def get_job(headers, body):
        state["polls"] += 1
        if state["polls"] < 2:
            return 200, {"status": "running", "stage": "正在用 Qwen 复核…"}
        return (
            200,
            {
                "status": "done",
                "result": {
                    "engine": "qwen",
                    "engine_name": "Qwen3-ASR",
                    "separate": True,
                    "elapsed": 12.5,
                    "texts": [{"index": 0, "text": "おはようございます"}],
                },
            },
        )

    _Handler.routes = {
        ("GET", "/api/health"): lambda h, b: (200, {"ok": True}),
        ("GET", "/api/session"): lambda h, b: (
            200,
            {"media": {"id": "m1"}, "review_source": {"engine": "AnimeWhisper"}},
        ),
        ("GET", "/api/cues"): lambda h, b: (200, _cues()),
        ("POST", "/api/jobs"): post_job,
        ("GET", "/api/jobs/job-1"): get_job,
    }
    path = _runtime(tmp_path, server)
    code = kikusub.main(
        ["listen", "1", "--engine", "qwen", "--separate", "--json", "--runtime", str(path)]
    )
    assert code == 0
    out = json.loads(capsys.readouterr().out)
    assert out["cue"]["text"] == "おはよう"
    assert out["listen"]["text"] == "おはようございます"
    assert out["listen"]["separate"] is True
    assert state["posted"]["separate_vocals"] is True
    assert state["posted"]["ranges"][0]["index"] == 0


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


def test_connect_rejects_dead_pid(tmp_path, capsys, monkeypatch):
    from tools.kikusub import cli_common

    path = tmp_path / "runtime.json"
    path.write_text(json.dumps({"port": 1, "token": "t", "pid": 999999, "session_id": "x"}), "utf-8")
    # 只留显式候选：本机若真开着 KikuSub，connect 会按设计回退到运行中的实例，
    # 让这条「旧 pid」断言失效（测试不该依赖用户桌面上有没有开 App）。
    monkeypatch.setattr(kikusub, "runtime_candidates", lambda explicit=None: [path])
    monkeypatch.setattr(cli_common, "runtime_candidates", lambda explicit=None: [path])
    code = kikusub.main(["project", "--runtime", str(path)])
    assert code == 3
    assert "已退出" in capsys.readouterr().err


def test_runtime_candidates_put_explicit_first(tmp_path):
    candidates = kikusub.runtime_candidates(str(tmp_path / "x.json"))
    assert candidates[0] == tmp_path / "x.json"


def test_default_runtime_path_matches_packaged_app(monkeypatch):
    """打包态写入的 runtime.json 必须就是终端默认查找的第一个候选。

    主进程（desktop/main/main.cjs）打包后把 KIKUSUB_OUTPUT_DIR 设为
    `<appData>/KikuSub/outputs`；macOS 的 appData 是 `~/Library/Application Support`。
    这里锁死那条路径与排列顺序：用户直接敲 `kikusub` 时不需要再传 --runtime。
    """
    if sys.platform != "darwin":
        pytest.skip("runtime.json 的打包路径是 macOS 约定")
    monkeypatch.delenv("KIKUSUB_RUNTIME", raising=False)
    packed = (
        Path.home()
        / "Library"
        / "Application Support"
        / "KikuSub"
        / "outputs"
        / "runtime.json"
    )
    candidates = kikusub.runtime_candidates()
    assert packed in candidates
    assert candidates[0] == packed


def test_table_truncates_cjk_by_display_width():
    text = kikusub.table(["文本"], [["很长的中日文文本"]], max_widths=[8])
    assert "…" in text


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


def test_mode_get_and_set(server, tmp_path, capsys):
    seen = {}

    def get_mode(headers, body):
        _assert_auth(headers)
        return 200, {"mode": "standard", "sensitive": False, "remembered": False}

    def post_mode(headers, body):
        _assert_auth(headers)
        seen["body"] = body
        return 200, {
            "mode": body["mode"],
            "sensitive": body["mode"] == "sensitive",
            "remembered": bool(body.get("remember")),
            "workspace_revision": 4,
        }

    _Handler.routes = {
        ("GET", "/api/health"): lambda h, b: (200, {"ok": True}),
        ("GET", "/api/session/mode"): get_mode,
        ("POST", "/api/session/mode"): post_mode,
    }
    path = _runtime(tmp_path, server)
    assert kikusub.main(["mode", "--json", "--runtime", str(path)]) == 0
    assert json.loads(capsys.readouterr().out)["mode"] == "standard"

    assert kikusub.main(["mode", "sensitive", "--json", "--runtime", str(path)]) == 0
    out = json.loads(capsys.readouterr().out)
    assert out["mode"] == "sensitive"
    assert out["sensitive"] is True
    assert seen["body"] == {"mode": "sensitive", "remember": True}

    assert kikusub.main(["mode", "standard", "--no-remember", "--runtime", str(path)]) == 0
    assert seen["body"] == {"mode": "standard", "remember": False}
    assert "常规模式" in capsys.readouterr().out


def test_checkpoint_undo_redo_and_history(server, tmp_path, capsys):
    calls: list[tuple[str, dict | None]] = []

    def post_checkpoint(headers, body):
        _assert_auth(headers)
        calls.append(("checkpoint", body))
        return 200, {
            "count": 12,
            "can_undo": True,
            "can_redo": False,
            "undo_label": body["label"],
            "redo_label": "",
        }

    def post_undo(headers, body):
        _assert_auth(headers)
        calls.append(("undo", body))
        return 200, {
            "undone": "批改前备份",
            "count": 12,
            "can_undo": False,
            "can_redo": True,
            "undo_label": "",
            "redo_label": "批改前备份",
        }

    def post_redo(headers, body):
        _assert_auth(headers)
        calls.append(("redo", body))
        return 200, {
            "redone": "批改前备份",
            "count": 12,
            "can_undo": True,
            "can_redo": False,
            "undo_label": "批改前备份",
            "redo_label": "",
        }

    def get_history(headers, body):
        _assert_auth(headers)
        return 200, {
            "cursor": 1,
            "can_undo": True,
            "can_redo": False,
            "items": [
                {"id": 0, "label": "起始状态", "at": 1.0, "state": "past", "cue_count": 12},
                {"id": 1, "label": "批改前备份", "at": 2.0, "state": "current", "cue_count": 12},
            ],
        }

    def post_jump(headers, body):
        _assert_auth(headers)
        calls.append(("jump", body))
        return 200, {"index": body["index"], "label": "起始状态", "count": 12, "can_undo": False, "can_redo": True}

    _Handler.routes = {
        ("GET", "/api/health"): lambda h, b: (200, {"ok": True}),
        ("POST", "/api/history/checkpoint"): post_checkpoint,
        ("POST", "/api/cues/undo"): post_undo,
        ("POST", "/api/cues/redo"): post_redo,
        ("GET", "/api/cues/history"): get_history,
        ("POST", "/api/cues/history/jump"): post_jump,
    }
    path = _runtime(tmp_path, server)

    assert kikusub.main(["checkpoint", "批改前备份", "--json", "--runtime", str(path)]) == 0
    cp = json.loads(capsys.readouterr().out)
    assert cp["label"] == "批改前备份"
    assert cp["can_undo"] is True

    assert kikusub.main(["undo", "--json", "--runtime", str(path)]) == 0
    assert json.loads(capsys.readouterr().out)["undone"] == "批改前备份"

    assert kikusub.main(["redo", "--json", "--runtime", str(path)]) == 0
    assert json.loads(capsys.readouterr().out)["redone"] == "批改前备份"

    assert kikusub.main(["history", "--json", "--runtime", str(path)]) == 0
    hist = json.loads(capsys.readouterr().out)
    assert hist["total"] == 2
    assert hist["items"][1]["state"] == "current"

    assert kikusub.main(["history", "--jump", "0", "--json", "--runtime", str(path)]) == 0
    assert json.loads(capsys.readouterr().out)["jumped_to"] == 0
    assert ("jump", {"index": 0}) in calls


def test_auto_checkpoint_helper_respects_enabled_flag(server, tmp_path):
    hit = {"count": 0}

    def post_cp(headers, body):
        _assert_auth(headers)
        hit["count"] += 1
        return 200, {"count": 1, "can_undo": True, "can_redo": False}

    _Handler.routes = {
        ("GET", "/api/health"): lambda h, b: (200, {"ok": True}),
        ("POST", "/api/history/checkpoint"): post_cp,
    }
    client = kikusub.connect(str(_runtime(tmp_path, server)))
    assert kikusub.auto_checkpoint(client, "不记录", enabled=False) is None
    assert hit["count"] == 0
    snap = kikusub.auto_checkpoint(client, "前置保护", enabled=True)
    assert snap is not None and snap["can_undo"] is True
    assert hit["count"] == 1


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
            "--audio",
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
    assert Path(out["exports"]["audio"]).read_bytes() == b"RIFFfakewavdata"
    assert Path(out["exports"]["vocals"]).read_bytes() == b"RIFFfakewavdata"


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


def test_diff_filters_and_sorts_by_similarity(server, tmp_path, capsys):
    rows = [
        {"kind": "same", "a_indices": [0], "b_indices": [0], "start": 1.0, "end": 2.0, "ratio": 1.0, "a_text": "同じ", "b_text": "同じ"},
        {"kind": "diff", "a_indices": [1], "b_indices": [1], "start": 3.0, "end": 4.5, "ratio": 0.82, "a_text": "こんにちは", "b_text": "こんにちは！"},
        {"kind": "diff", "a_indices": [2], "b_indices": [2], "start": 5.0, "end": 6.5, "ratio": 0.25, "a_text": "黒崎さん", "b_text": "くろさきさん"},
        {"kind": "only_a", "a_indices": [3], "b_indices": [], "start": 7.0, "end": 8.0, "ratio": 0.0, "a_text": "Aだけ", "b_text": ""},
        {"kind": "only_b", "a_indices": [], "b_indices": [3], "start": 9.0, "end": 10.0, "ratio": 0.0, "a_text": "", "b_text": "Bだけ"},
    ]
    _Handler.routes = {
        ("GET", "/api/health"): lambda h, b: (200, {"ok": True}),
        ("GET", "/api/session/mode"): lambda h, b: (200, {"mode": "standard", "sensitive": False}),
        ("GET", "/api/alt-review"): lambda h, b: (
            200,
            {"exists": True, "engine": "qwen", "stats": {"diff": 2, "only_a": 1, "only_b": 1}, "rows": rows},
        ),
    }
    path = _runtime(tmp_path, server)

    # --low-sim 默认阈值 0.7，按相似度升序：only_a (0.0), only_b (0.0), diff (0.25)
    assert kikusub.main(["diff", "--low-sim", "--json", "--runtime", str(path)]) == 0
    out = json.loads(capsys.readouterr().out)
    assert [item["kind"] for item in out["items"]] == ["only_a", "only_b", "diff"]
    assert out["items"][2]["a_index"] == 3
    assert out["items"][2]["a_text"] == "黒崎さん"

    # --only-b
    assert kikusub.main(["diff", "--only-b", "--json", "--runtime", str(path)]) == 0
    only_b = json.loads(capsys.readouterr().out)
    assert len(only_b["items"]) == 1
    assert only_b["items"][0]["b_text"] == "Bだけ"

    # --from 2 --to 3 只取 A 区间 [2, 3]
    assert kikusub.main(["diff", "--from", "2", "--to", "3", "--json", "--runtime", str(path)]) == 0
    scoped = json.loads(capsys.readouterr().out)
    assert [item["a_index"] for item in scoped["items"]] == [3, 2]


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

    # 2) cue --with-b --evidence（JSON 与 文本，绝不下载/写入 frame.jpg）
    assert kikusub.main(["cue", "1", "--with-b", "--evidence", str(ev_dir), "--json", "--runtime", str(path)]) == 0
    out_cue_json = capsys.readouterr().out
    _assert_zero_leak(out_cue_json)
    cue_data = json.loads(out_cue_json)
    assert cue_data["redacted"] is True
    assert cue_data["char_count"] == len(secret_a1)
    assert cue_data["b"]["char_count"] == len(secret_b1)
    assert "text" not in cue_data
    assert "text" not in cue_data["b"]
    assert cue_data["evidence"]["frame_blocked"] is True
    assert not (ev_dir / "cue-0001" / "frame.jpg").exists()

    assert kikusub.main(["cue", "1", "--with-b", "--evidence", str(ev_dir), "--runtime", str(path)]) == 0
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

    # 6) listen 同样脱敏
    assert kikusub.main(["listen", "1", "--engine", "qwen", "--json", "--runtime", str(path)]) == 0
    out_listen_json = capsys.readouterr().out
    _assert_zero_leak(out_listen_json)
    listen_data = json.loads(out_listen_json)
    assert listen_data["redacted"] is True
    assert listen_data["listen"]["char_count"] == len(secret_listen)
    assert "text" not in listen_data["cue"]
    assert "text" not in listen_data["listen"]

    # 确认全程从未请求过服务端抽帧接口
    assert frame_hits["cue_frame"] == 0
    assert frame_hits["range_frames"] == 0


def test_retry_dry_run_and_apply(server, tmp_path, capsys):
    """retry 支持 --dry-run 试探与 --apply 原子替换，参数透传完整。"""
    posted: list[dict] = []
    polls = {"n": 0}

    def post_job(headers, body):
        _assert_auth(headers)
        posted.append(body)
        return 201, {"id": f"retry-{len(posted)}", "status": "running"}

    def get_job_1(headers, body):
        polls["n"] += 1
        if polls["n"] == 1:
            return 200, {"status": "running", "percent": 50, "stage": "正在识别…"}
        return (
            200,
            {
                "status": "done",
                "result": {
                    "applied": "dry_run",
                    "dry_run": True,
                    "engine": "whisper",
                    "cues": [{"start": 4.9, "end": 6.1, "text": "聞き直した台詞"}],
                    "cue_count": 1,
                    "char_count": 7,
                    "would_replace": 1,
                    "similarity": 0.42,
                    "short_clip_fallback": True,
                    "session_cue_count": 10,
                    "elapsed": 2.3,
                },
            },
        )

    def get_job_2(headers, body):
        return (
            200,
            {
                "status": "done",
                "result": {
                    "applied": "replace_range",
                    "engine": "qwen",
                    "cues": [{"start": 4.9, "end": 6.1, "text": "確定台詞"}],
                    "cue_count": 10,
                    "fresh_count": 1,
                    "char_count": 4,
                    "added": 0,
                    "removed": 1,
                    "target_index": 3,
                    "similarity": 0.75,
                    "short_clip_fallback": False,
                    "checkpoint_label": "Agent 补录 4.8–6.4s",
                    "elapsed": 1.8,
                },
            },
        )

    _Handler.routes = {
        ("GET", "/api/health"): lambda h, b: (200, {"ok": True}),
        ("GET", "/api/session"): lambda h, b: (
            200,
            {"media": {"id": "m1"}, "review_source": {"engine": "AnimeWhisper"}},
        ),
        ("GET", "/api/session/mode"): lambda h, b: (200, {"mode": "standard", "sensitive": False}),
        ("POST", "/api/jobs"): post_job,
        ("GET", "/api/jobs/retry-1"): get_job_1,
        ("GET", "/api/jobs/retry-2"): get_job_2,
    }
    path = _runtime(tmp_path, server)

    # 1) --dry-run + 调参 + --separate + --whole-clip
    code = kikusub.main(
        [
            "retry",
            "--from",
            "4.8",
            "--to",
            "6.4",
            "--engine",
            "whisper",
            "--vad",
            "silero",
            "--threshold",
            "0.05",
            "--separate",
            "to_asr",
            "--whole-clip",
            "--dry-run",
            "--json",
            "--runtime",
            str(path),
        ]
    )
    assert code == 0
    out1 = json.loads(capsys.readouterr().out)
    assert out1["applied"] is False
    assert out1["apply_mode"] == "dry_run"
    assert out1["cue_count"] == 1
    assert out1["char_count"] == 7
    assert out1["short_clip_fallback"] is True
    assert out1["similarity"] == 0.42
    assert out1["cues"][0]["text"] == "聞き直した台詞"
    assert posted[0]["apply"] == "dry_run"
    assert posted[0]["short_clip_fallback"] is True
    assert posted[0]["separate_vocals"] is True
    assert posted[0]["separate_mode"] == "to_asr"
    assert posted[0]["params"] == {"whisper.vad_backend": "silero", "whisper.vad_threshold": 0.05}

    # 2) --apply + --label
    code = kikusub.main(
        [
            "retry",
            "--from",
            "4.8",
            "--to",
            "6.4",
            "--engine",
            "qwen",
            "--apply",
            "--label",
            "Agent 补录 4.8–6.4s",
            "--json",
            "--runtime",
            str(path),
        ]
    )
    assert code == 0
    out2 = json.loads(capsys.readouterr().out)
    assert out2["applied"] is True
    assert out2["apply_mode"] == "replace_range"
    assert out2["session_cue_count"] == 10
    assert out2["checkpoint_label"] == "Agent 补录 4.8–6.4s"
    assert out2["cues"][0]["text"] == "確定台詞"
    assert posted[1]["apply"] == "replace_range"
    assert posted[1]["checkpoint_label"] == "Agent 补录 4.8–6.4s"


def test_retry_sensitive_mode_redacts_text(server, tmp_path, capsys):
    """sensitive 模式下 retry 绝不向 stdout 泄露识别正文。"""
    secret = "SECRET_RETRY_NSFW_LINE_777"
    _Handler.routes = {
        ("GET", "/api/health"): lambda h, b: (200, {"ok": True}),
        ("GET", "/api/session"): lambda h, b: (
            200,
            {"media": {"id": "m1"}, "review_source": {"engine": "AnimeWhisper"}},
        ),
        ("GET", "/api/session/mode"): lambda h, b: (200, {"mode": "sensitive", "sensitive": True}),
        ("POST", "/api/jobs"): lambda h, b: (201, {"id": "job-s", "status": "running"}),
        ("GET", "/api/jobs/job-s"): lambda h, b: (
            200,
            {
                "status": "done",
                "result": {
                    "applied": "dry_run",
                    "engine": "whisper",
                    "cues": [{"start": 10.0, "end": 12.0, "text": secret}],
                    "cue_count": 1,
                    "char_count": len(secret),
                    "would_replace": 0,
                    "similarity": 0.0,
                    "short_clip_fallback": True,
                    "elapsed": 1.1,
                },
            },
        ),
    }
    path = _runtime(tmp_path, server)

    assert (
        kikusub.main(
            ["retry", "--from", "10", "--to", "12", "--whole-clip", "--json", "--runtime", str(path)]
        )
        == 0
    )
    raw_json = capsys.readouterr().out
    assert secret not in raw_json
    parsed = json.loads(raw_json)
    assert parsed["redacted"] is True
    assert parsed["cue_count"] == 1
    assert parsed["char_count"] == len(secret)
    assert parsed["short_clip_fallback"] is True
    assert parsed["similarity"] == 0.0
    assert "text" not in parsed["cues"][0]
    assert parsed["cues"][0]["char_count"] == len(secret)

    # 文本输出也零泄露
    assert (
        kikusub.main(["retry", "--from", "10", "--to", "12", "--whole-clip", "--runtime", str(path)])
        == 0
    )
    raw_txt = capsys.readouterr().out
    assert secret not in raw_txt
    assert "已脱敏" in raw_txt


def test_edit_retime_merge_split_delete_insert_cli(server, tmp_path, capsys):
    """Step 2.3：验证 edit / retime / merge / split / delete / insert 的 HTTP 契约与 1 基转 0 基映射。"""
    calls: list[tuple[str, str, dict | None]] = []

    def rec(method: str, path: str, reply: dict):
        def _fn(headers, body):
            _assert_auth(headers)
            calls.append((method, path, body))
            return 200, reply

        return _fn

    _Handler.routes = {
        ("GET", "/api/health"): lambda h, b: (200, {"ok": True}),
        ("GET", "/api/session/mode"): lambda h, b: (200, {"mode": "standard", "sensitive": False}),
        ("GET", "/api/cues"): lambda h, b: (200, _cues()),
        ("PATCH", "/api/cues/1"): rec(
            "PATCH",
            "/api/cues/1",
            {
                "count": 2,
                "can_undo": True,
                "undo_label": "修改第 2 条文本",
                "cues": [
                    {"start": 0.0, "end": 1.0, "text": "おはよう"},
                    {"start": 2.1, "end": 3.2, "text": "今日は晴れだ"},
                ],
            },
        ),
        ("POST", "/api/cues/merge"): rec(
            "POST",
            "/api/cues/merge",
            {"count": 1, "index": 0, "can_undo": True, "undo_label": "合并 2 条字幕"},
        ),
        ("POST", "/api/cues/0/split"): rec(
            "POST",
            "/api/cues/0/split",
            {"count": 2, "index": 0, "new_index": 1, "can_undo": True, "undo_label": "切割第 1 条"},
        ),
        ("DELETE", "/api/cues/1"): rec(
            "DELETE",
            "/api/cues/1",
            {"count": 1, "removed": 1, "can_undo": True, "undo_label": "删除第 2 条"},
        ),
        ("POST", "/api/cues/delete"): rec(
            "POST",
            "/api/cues/delete",
            {"count": 0, "removed": 2, "can_undo": True, "undo_label": "删除 2 条字幕"},
        ),
        ("POST", "/api/cues/1/insert"): rec(
            "POST",
            "/api/cues/1/insert",
            {"count": 3, "index": 1, "can_undo": True, "undo_label": "插入第 2 条"},
        ),
    }
    path = _runtime(tmp_path, server)

    assert (
        kikusub.main(
            ["edit", "2", "--text", "今日は晴れだ", "--start", "2.1", "--end", "3.2", "--json", "--runtime", str(path)]
        )
        == 0
    )
    out = json.loads(capsys.readouterr().out)
    assert out["index"] == 2
    assert out["cue"]["text"] == "今日は晴れだ"
    assert calls[-1] == ("PATCH", "/api/cues/1", {"text": "今日は晴れだ", "start": 2.1, "end": 3.2})

    assert kikusub.main(["retime", "2", "--start", "2.2", "--json", "--runtime", str(path)]) == 0
    capsys.readouterr()
    assert calls[-1][0] == "PATCH"
    assert calls[-1][2]["start"] == 2.2

    assert kikusub.main(["merge", "1", "2", "--json", "--runtime", str(path)]) == 0
    out = json.loads(capsys.readouterr().out)
    assert out["index"] == 1
    assert calls[-1] == ("POST", "/api/cues/merge", {"indices": [0, 1]})

    assert kikusub.main(["split", "1", "--at", "0.5", "--json", "--runtime", str(path)]) == 0
    out = json.loads(capsys.readouterr().out)
    assert out["index"] == 1 and out["new_index"] == 2
    assert calls[-1] == ("POST", "/api/cues/0/split", {"at": 0.5})

    assert kikusub.main(["delete", "2", "--json", "--runtime", str(path)]) == 0
    capsys.readouterr()
    assert calls[-1] == ("DELETE", "/api/cues/1", None)

    assert kikusub.main(["delete", "1", "2", "--json", "--runtime", str(path)]) == 0
    capsys.readouterr()
    assert calls[-1] == ("POST", "/api/cues/delete", {"indices": [0, 1]})

    assert (
        kikusub.main(
            ["insert", "--after", "1", "--start", "1.2", "--end", "1.8", "--text", "追加", "--json", "--runtime", str(path)]
        )
        == 0
    )
    out = json.loads(capsys.readouterr().out)
    assert out["index"] == 2
    assert calls[-1] == ("POST", "/api/cues/1/insert", {"index": 1, "start": 1.2, "end": 1.8, "text": "追加"})


def test_sensitive_mode_blocks_plaintext_edit_and_insert(server, tmp_path, capsys):
    """sensitive 模式下禁止命令行明文 --text 写字幕，但允许时间/结构/删改且零回显正文。"""
    secret = "SENSITIVE_TEXT_SHOULD_NOT_ECHO"
    _Handler.routes = {
        ("GET", "/api/health"): lambda h, b: (200, {"ok": True}),
        ("GET", "/api/session/mode"): lambda h, b: (200, {"mode": "sensitive", "sensitive": True}),
        ("PATCH", "/api/cues/0"): lambda h, b: (
            200,
            {
                "count": 1,
                "can_undo": True,
                "undo_label": "调整第 1 条时间",
                "cues": [{"start": 0.2, "end": 1.2, "text": secret}],
            },
        ),
    }
    path = _runtime(tmp_path, server)

    # 明文 --text 必须被拦
    assert kikusub.main(["edit", "1", "--text", "forbidden", "--runtime", str(path)]) == 2
    assert "sensitive" in capsys.readouterr().err

    assert (
        kikusub.main(
            ["insert", "--after", "0", "--start", "0.1", "--end", "0.5", "--text", "forbidden", "--runtime", str(path)]
        )
        == 2
    )
    assert "sensitive" in capsys.readouterr().err

    # 仅调时间允许，且 stdout 零泄露原句正文
    assert kikusub.main(["edit", "1", "--start", "0.2", "--end", "1.2", "--json", "--runtime", str(path)]) == 0
    out = capsys.readouterr().out
    assert secret not in out
    parsed = json.loads(out)
    assert parsed["redacted"] is True
    assert "text" not in parsed["cue"]
    assert parsed["cue"]["char_count"] == len(secret)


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


def test_open_imports_binds_and_redacts_sensitive_bookmark(server, tmp_path, capsys):
    seen: list[tuple[str, dict]] = []
    media_file = tmp_path / "episode01.mp4"
    media_file.write_bytes(b"fake")

    def post_media(headers, body):
        _assert_auth(headers)
        seen.append(("media", body))
        return 200, {
            "id": "m-42",
            "name": "episode01.mp4",
            "path": body["path"],
            "duration": 1425.0,
        }

    def post_bind(headers, body):
        _assert_auth(headers)
        seen.append(("bind", body))
        return 200, {
            "id": SESSION,
            "media": {
                "id": "m-42",
                "name": "episode01.mp4",
                "path": str(media_file.resolve()),
                "duration": 1425.0,
            },
            "review_cleared": True,
            "alt_review": {"has": True, "count": 120, "engine": "qwen"},
            "bookmark": {"time": 32.5, "cue_index": 5, "text": "秘密台词不应该泄露"},
            "mode": "sensitive",
            "sensitive": True,
        }

    _Handler.routes = {
        ("GET", "/api/health"): lambda h, b: (200, {"ok": True}),
        ("POST", "/api/media"): post_media,
        ("POST", "/api/session/bind"): post_bind,
    }
    rt = _runtime(tmp_path, server)

    code = kikusub.main(["open", str(media_file), "--json", "--runtime", str(rt)])
    assert code == 0
    raw_out = capsys.readouterr().out
    assert "秘密台词不应该泄露" not in raw_out
    out = json.loads(raw_out)
    assert out["media"]["id"] == "m-42"
    assert out["review_cleared"] is True
    assert out["mode"] == "sensitive"
    assert out["redacted"] is True
    assert "text" not in out["bookmark"]
    assert out["bookmark"]["char_count"] == len("秘密台词不应该泄露")
    assert seen[0] == ("media", {"path": str(media_file.resolve())})
    assert seen[1] == ("bind", {"media_id": "m-42"})

    # 人类可读输出
    assert kikusub.main(["open", str(media_file), "--runtime", str(rt)]) == 0
    txt = capsys.readouterr().out
    assert "episode01.mp4" in txt
    assert "敏感零泄露隔离" in txt
    assert "秘密台词不应该泄露" not in txt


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


def test_chapters_list_and_set(server, tmp_path, capsys):
    store = {
        "marks": [
            {"id": "c1", "start": 0.0, "end": 90.0, "title": "OP"},
            {"id": "c2", "start": 90.0, "end": None, "title": "A Part"},
        ]
    }
    posted: list[dict] = []

    def get_chapters(headers, body):
        _assert_auth(headers)
        return 200, {
            "marks": store["marks"],
            "chapters": [
                {"start": 0.0, "end": 90.0, "start_ms": 0, "end_ms": 90000, "title": "OP"},
                {"start": 90.0, "end": 600.0, "start_ms": 90000, "end_ms": 600000, "title": "A Part"},
            ],
            "count": len(store["marks"]),
            "duration": 600.0,
            "media_path": "/tmp/ep.mp4",
        }

    def post_chapters(headers, body):
        _assert_auth(headers)
        posted.append(body)
        store["marks"] = body["marks"]
        return 200, {
            "marks": store["marks"],
            "chapters": [],
            "count": len(store["marks"]),
            "duration": 600.0,
            "media_path": "/tmp/ep.mp4",
            "can_undo": True,
            "can_redo": False,
        }

    _Handler.routes = {
        ("GET", "/api/health"): lambda h, b: (200, {"ok": True}),
        ("GET", "/api/chapters"): get_chapters,
        ("POST", "/api/chapters"): post_chapters,
    }
    rt = _runtime(tmp_path, server)

    out_file = tmp_path / "chapters_dump.json"
    assert kikusub.main(["chapters", "list", "--out", str(out_file), "--json", "--runtime", str(rt)]) == 0
    listed = json.loads(capsys.readouterr().out)
    assert listed["count"] == 2
    assert listed["marks"][0]["title"] == "OP"
    assert out_file.exists()
    dumped = json.loads(out_file.read_text("utf-8"))
    assert len(dumped["marks"]) == 2

    # 文本列表
    assert kikusub.main(["chapters", "list", "--runtime", str(rt)]) == 0
    txt = capsys.readouterr().out
    assert "OP" in txt and "时刻点" in txt

    # 从 JSON 文件整表保存
    new_file = tmp_path / "chapters_new.json"
    new_file.write_text(
        json.dumps([{"start": 0, "end": 120, "title": "第一章"}, {"start": 120, "title": "第二章"}]),
        "utf-8",
    )
    assert (
        kikusub.main(
            ["chapters", "set", "--file", str(new_file), "--label", "导入章节", "--json", "--runtime", str(rt)]
        )
        == 0
    )
    saved = json.loads(capsys.readouterr().out)
    assert saved["count"] == 2
    assert saved["can_undo"] is True
    assert posted[0]["label"] == "导入章节"
    assert posted[0]["marks"][1]["end"] is None


def test_glossary_standard_and_sensitive_file_isolation(server, tmp_path, capsys):
    state = {
        "sensitive": False,
        "entries": [{"src": "ミカサ", "dst": "三笠", "note": "人名"}],
    }

    def get_mode(headers, body):
        return 200, {
            "mode": "sensitive" if state["sensitive"] else "standard",
            "sensitive": state["sensitive"],
        }

    def get_glossary(headers, body):
        _assert_auth(headers)
        return 200, {
            "entries": list(state["entries"]),
            "count": len(state["entries"]),
            "media_path": "/tmp/ep.mp4",
        }

    def post_glossary(headers, body):
        _assert_auth(headers)
        state["entries"] = list(body.get("entries") or [])
        return 200, {
            "entries": list(state["entries"]),
            "count": len(state["entries"]),
            "media_path": "/tmp/ep.mp4",
        }

    _Handler.routes = {
        ("GET", "/api/health"): lambda h, b: (200, {"ok": True}),
        ("GET", "/api/session/mode"): get_mode,
        ("GET", "/api/glossary"): get_glossary,
        ("POST", "/api/glossary"): post_glossary,
    }
    rt = _runtime(tmp_path, server)

    # 常规模式：list & add
    assert kikusub.main(["glossary", "list", "--json", "--runtime", str(rt)]) == 0
    g1 = json.loads(capsys.readouterr().out)
    assert g1["count"] == 1 and g1["entries"][0]["dst"] == "三笠"

    assert kikusub.main(["glossary", "add", "エレン", "艾伦", "--note", "主角", "--json", "--runtime", str(rt)]) == 0
    g2 = json.loads(capsys.readouterr().out)
    assert g2["count"] == 2 and g2["added"] is True

    # 敏感模式：写入含敏感词的词表文件 → stdout 零回显；list --out 导出到文件且 stdout 零回显；add 被禁止
    state["sensitive"] = True
    secret_term = "極秘ワードXYZ"
    secret_dst = "绝密译词XYZ"
    in_file = tmp_path / "secret_glossary.json"
    in_file.write_text(
        json.dumps({"entries": [{"src": secret_term, "dst": secret_dst, "note": "内部"}]}, ensure_ascii=False),
        "utf-8",
    )
    assert kikusub.main(["glossary", "set", "--file", str(in_file), "--json", "--runtime", str(rt)]) == 0
    set_out = capsys.readouterr().out
    assert secret_term not in set_out and secret_dst not in set_out
    parsed_set = json.loads(set_out)
    assert parsed_set["count"] == 1 and parsed_set["redacted"] is True
    assert "entries" not in parsed_set

    export_file = tmp_path / "exported_glossary.json"
    assert (
        kikusub.main(["glossary", "list", "--out", str(export_file), "--json", "--runtime", str(rt)])
        == 0
    )
    list_out = capsys.readouterr().out
    assert secret_term not in list_out and secret_dst not in list_out
    parsed_list = json.loads(list_out)
    assert parsed_list["count"] == 1 and parsed_list["redacted"] is True
    assert parsed_list["out_file"] == str(export_file.resolve())
    # 本地文件里完整保存了词表供本机脚本使用
    file_data = json.loads(export_file.read_text("utf-8"))
    assert file_data["entries"][0]["src"] == secret_term

    # 敏感模式下禁止命令行明文 add
    assert kikusub.main(["glossary", "add", "a", "b", "--runtime", str(rt)]) == 2
    assert "敏感隔离模式" in capsys.readouterr().err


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









# ---------------------------------------------------------------------------
# 句首语气词清理（`clean-fillers`）与词表（`fillers`）：2026-12-09
# ---------------------------------------------------------------------------


def _filler_hits() -> list[dict]:
    return [
        {
            "index": 4,
            "before": "あー、そうそうそうそうそう",
            "after": "そうそうそうそうそう",
            "removed": ["あー"],
        },
        {
            "index": 6,
            "before": "あー、ダメダメ",
            "after": "ダメダメ",
            "removed": ["あー"],
        },
        {
            "index": 7,
            "before": "あー、ちょっと我慢して…",
            "after": "ちょっと我慢して…",
            "removed": ["あー"],
        },
    ]


def _filler_response(**overrides) -> dict:
    base = {
        "applied": False,
        "dry_run": True,
        "tier": "safe",
        "range": {"from": 1, "to": 291},
        "total_in_scope": 291,
        "count": 291,
        "changed": [4, 6, 7],
        "applied_indices": [],
        "removed": 3,
        "label": "",
        "can_undo": True,
        "undo_label": "导入字幕",
        "words": {"extra": 1, "muted": 1},
        "scope": None,
        "hits": _filler_hits(),
        "samples": [
            {
                "index": item["index"] + 1,
                "before": item["before"],
                "after": item["after"],
                "removed": item["removed"],
            }
            for item in _filler_hits()
        ],
        "sensitive": False,
        "redacted": False,
    }
    base.update(overrides)
    return base


def test_clean_fillers_preview_is_default_and_forwards_tier(server, tmp_path, capsys):
    calls: list[dict] = []

    def clean(headers, body):
        _assert_auth(headers)
        calls.append(body)
        return 200, _filler_response()

    _Handler.routes = {
        ("GET", "/api/health"): lambda h, b: (200, {"ok": True}),
        ("GET", "/api/session/mode"): lambda h, b: (200, {"mode": "standard", "sensitive": False}),
        ("POST", "/api/cues/clean-fillers"): clean,
    }
    rt = _runtime(tmp_path, server)

    assert kikusub.main(["clean-fillers", "--json", "--runtime", str(rt)]) == 0
    payload = json.loads(capsys.readouterr().out)
    # 未传 --apply = 预览；`indices` 不传 = 全量（不塞这个字段，别让后端以为「一条都不选」）
    assert calls[0]["dry_run"] is True
    assert calls[0]["tier"] == "safe"
    assert "indices" not in calls[0]
    assert payload["dry_run"] is True
    assert payload["hit_count"] == 3
    assert payload["removed_count"] == 3
    assert payload["hits"][0]["removed"] == ["あー"]
    assert payload["redacted"] is False
    assert payload["mode"] == "standard"

    # --tier all 原样透传
    assert kikusub.main(["clean-fillers", "--tier", "all", "--json", "--runtime", str(rt)]) == 0
    capsys.readouterr()
    assert calls[1]["tier"] == "all"

    # --apply 才写回
    assert kikusub.main(["clean-fillers", "--apply", "--json", "--runtime", str(rt)]) == 0
    capsys.readouterr()
    assert calls[2]["dry_run"] is False


def test_clean_fillers_indices_are_one_based_in_cli(server, tmp_path, capsys):
    """CLI 的条号是 1 基（用户看到的那一列），接口收 0 基下标。"""
    seen: list[dict] = []

    def clean(headers, body):
        _assert_auth(headers)
        seen.append(body)
        return 200, _filler_response(applied=True, dry_run=False, applied_indices=[11, 39, 40, 41])

    _Handler.routes = {
        ("GET", "/api/health"): lambda h, b: (200, {"ok": True}),
        ("GET", "/api/session/mode"): lambda h, b: (200, {"mode": "standard", "sensitive": False}),
        ("POST", "/api/cues/clean-fillers"): clean,
    }
    rt = _runtime(tmp_path, server)
    assert (
        kikusub.main(
            ["clean-fillers", "--indices", "12,40-44", "--apply", "--json", "--runtime", str(rt)]
        )
        == 0
    )
    payload = json.loads(capsys.readouterr().out)
    # 12 → 11；40-44 含端点 → 39,40,41,42,43
    assert seen[0]["indices"] == [11, 39, 40, 41, 42, 43]
    assert seen[0]["dry_run"] is False
    # 回给人看的还是 1 基
    assert payload["requested_indices"] == [12, 40, 41, 42, 43, 44]


def test_clean_fillers_dry_run_and_apply_are_mutually_exclusive(server, tmp_path, capsys):
    _Handler.routes = {("GET", "/api/health"): lambda h, b: (200, {"ok": True})}
    rt = _runtime(tmp_path, server)
    rc = kikusub.main(
        ["clean-fillers", "--dry-run", "--apply", "--runtime", str(rt)]
    )
    assert rc != 0
    assert "--dry-run 与 --apply" in capsys.readouterr().err


def test_clean_fillers_bad_indices_are_rejected_locally(server, tmp_path, capsys):
    """条号写错就本地拒掉，不发请求（少一次把整片清错的机会）。"""
    called: list[str] = []

    def clean(headers, body):
        called.append("hit")
        return 200, _filler_response()

    _Handler.routes = {
        ("GET", "/api/health"): lambda h, b: (200, {"ok": True}),
        ("POST", "/api/cues/clean-fillers"): clean,
    }
    rt = _runtime(tmp_path, server)
    rc = kikusub.main(["clean-fillers", "--indices", "0", "--runtime", str(rt)])
    assert rc != 0
    assert "条号必须 >= 1" in capsys.readouterr().err
    assert called == []


def test_clean_fillers_sensitive_only_returns_counts(server, tmp_path, capsys):
    """sensitive 模式：JSON 里连 hits / samples 都不给，只留结构与统计。"""
    _Handler.routes = {
        ("GET", "/api/health"): lambda h, b: (200, {"ok": True}),
        ("GET", "/api/session/mode"): lambda h, b: (200, {"mode": "sensitive", "sensitive": True}),
        ("POST", "/api/cues/clean-fillers"): lambda h, b: (
            200,
            _filler_response(
                sensitive=True,
                redacted=True,
                hits=[{"index": 4, "removed_count": 1}],
                samples=[],
            ),
        ),
    }
    rt = _runtime(tmp_path, server)
    assert kikusub.main(["clean-fillers", "--json", "--runtime", str(rt)]) == 0
    out = capsys.readouterr().out
    payload = json.loads(out)
    assert payload["redacted"] is True
    assert payload["mode"] == "sensitive"
    assert payload["hit_count"] == 3
    assert "hits" not in payload and "samples" not in payload
    for forbidden in ("あー", "ダメダメ", "そうそう", "気持ちいい"):
        assert forbidden not in out

    # 人眼路径也不能回显正文
    assert kikusub.main(["clean-fillers", "--runtime", str(rt)]) == 0
    cap = capsys.readouterr().out
    assert "敏感隔离" in cap
    for forbidden in ("あー", "ダメダメ", "そうそう"):
        assert forbidden not in cap


def test_fillers_list_standard_shows_words(server, tmp_path, capsys):
    _Handler.routes = {
        ("GET", "/api/health"): lambda h, b: (200, {"ok": True}),
        ("GET", "/api/session/mode"): lambda h, b: (200, {"mode": "standard", "sensitive": False}),
        ("GET", "/api/fillers"): lambda h, b: (
            200,
            {
                "extra": ["うぅ"],
                "muted": ["あー"],
                "extra_count": 1,
                "muted_count": 1,
                "builtin": {"safe_count": 32, "sensitive_count": 12},
                "redacted": False,
            },
        ),
    }
    rt = _runtime(tmp_path, server)
    assert kikusub.main(["fillers", "list", "--json", "--runtime", str(rt)]) == 0
    payload = json.loads(capsys.readouterr().out)
    assert payload["extra"] == ["うぅ"]
    assert payload["muted"] == ["あー"]
    assert payload["builtin"]["safe_count"] == 32
    assert payload["redacted"] is False

    assert kikusub.main(["fillers", "list", "--runtime", str(rt)]) == 0
    out = capsys.readouterr().out
    assert "自加 1 条" in out and "别删 1 条" in out
    assert "うぅ" in out and "あー" in out


def test_fillers_list_sensitive_hides_words(server, tmp_path, capsys):
    _Handler.routes = {
        ("GET", "/api/health"): lambda h, b: (200, {"ok": True}),
        ("GET", "/api/session/mode"): lambda h, b: (200, {"mode": "sensitive", "sensitive": True}),
        ("GET", "/api/fillers"): lambda h, b: (
            200,
            {
                "extra": [],
                "muted": [],
                "extra_count": 2,
                "muted_count": 3,
                "builtin": {"safe_count": 32, "sensitive_count": 12},
                "redacted": True,
            },
        ),
    }
    rt = _runtime(tmp_path, server)
    assert kikusub.main(["fillers", "list", "--json", "--runtime", str(rt)]) == 0
    payload = json.loads(capsys.readouterr().out)
    assert payload["extra"] == [] and payload["muted"] == []
    assert payload["extra_count"] == 2 and payload["muted_count"] == 3
    assert payload["mode"] == "sensitive"

    assert kikusub.main(["fillers", "list", "--runtime", str(rt)]) == 0
    out = capsys.readouterr().out
    assert "敏感脱敏" in out
    assert "自加 2 条" in out and "别删 3 条" in out


def test_fillers_add_has_no_tier_and_joins_safe_list(server, tmp_path, capsys):
    """`add` 没有 `--tier`：新加的词一律进 `extra`（= 安全档）。"""
    saved: list[dict] = []

    def post_fillers(headers, body):
        _assert_auth(headers)
        saved.append(body)
        return 200, {
            "extra": list(body.get("extra") or []),
            "muted": list(body.get("muted") or []),
            "extra_count": len(body.get("extra") or []),
            "muted_count": len(body.get("muted") or []),
            "builtin": {"safe_count": 32, "sensitive_count": 12},
            "redacted": False,
        }

    _Handler.routes = {
        ("GET", "/api/health"): lambda h, b: (200, {"ok": True}),
        ("GET", "/api/session/mode"): lambda h, b: (200, {"mode": "standard", "sensitive": False}),
        ("GET", "/api/fillers"): lambda h, b: (
            200,
            {
                "extra": ["うぅ"],
                "muted": [],
                "extra_count": 1,
                "muted_count": 0,
                "builtin": {"safe_count": 32, "sensitive_count": 12},
                "redacted": False,
            },
        ),
        ("POST", "/api/fillers"): post_fillers,
    }
    rt = _runtime(tmp_path, server)
    assert kikusub.main(["fillers", "add", "あむ", "--json", "--runtime", str(rt)]) == 0
    payload = json.loads(capsys.readouterr().out)
    assert payload["term"] == "あむ"
    assert payload["tier"] == "safe"
    assert payload["added"] is True
    # 新增的是追加，不是整段替换掉既有词
    assert saved[0] == {"extra": ["うぅ", "あむ"]}

    # `--tier` 在这个子命令上不存在（schema 里没有 tier 字段，命令行也不该有）
    with pytest.raises(SystemExit):
        kikusub.main(["fillers", "add", "え", "--tier", "safe", "--runtime", str(rt)])


def test_fillers_add_rejected_in_sensitive_mode(server, tmp_path, capsys):
    """sensitive 模式禁止明文传词条（照抄 `glossary add` 的既有守卫）。"""
    called: list[str] = []

    def post_fillers(headers, body):
        called.append("hit")
        return 200, {}

    _Handler.routes = {
        ("GET", "/api/health"): lambda h, b: (200, {"ok": True}),
        ("GET", "/api/session/mode"): lambda h, b: (200, {"mode": "sensitive", "sensitive": True}),
        ("POST", "/api/fillers"): post_fillers,
    }
    rt = _runtime(tmp_path, server)
    rc = kikusub.main(["fillers", "add", "うぅ", "--runtime", str(rt)])
    assert rc != 0
    assert "敏感隔离模式" in capsys.readouterr().err
    assert called == []


def test_fillers_mute_moves_word_out_of_extra(server, tmp_path, capsys):
    """`mute` 把词从 `extra` 挪进 `muted`：既留 extra 又留 muted 会让面板一直显示可删。"""
    saved: list[dict] = []

    def post_fillers(headers, body):
        _assert_auth(headers)
        saved.append(body)
        return 200, {
            "extra": list(body.get("extra") or []),
            "muted": list(body.get("muted") or []),
            "extra_count": len(body.get("extra") or []),
            "muted_count": len(body.get("muted") or []),
            "redacted": False,
        }

    _Handler.routes = {
        ("GET", "/api/health"): lambda h, b: (200, {"ok": True}),
        ("GET", "/api/session/mode"): lambda h, b: (200, {"mode": "standard", "sensitive": False}),
        ("GET", "/api/fillers"): lambda h, b: (
            200,
            {
                "extra": ["あー", "うぅ"],
                "muted": [],
                "extra_count": 2,
                "muted_count": 0,
                "builtin": {"safe_count": 32, "sensitive_count": 12},
                "redacted": False,
            },
        ),
        ("POST", "/api/fillers"): post_fillers,
    }
    rt = _runtime(tmp_path, server)
    assert kikusub.main(["fillers", "mute", "あー", "--json", "--runtime", str(rt)]) == 0
    payload = json.loads(capsys.readouterr().out)
    assert payload["action"] == "mute"
    assert saved[0] == {"muted": ["あー"], "extra": ["うぅ"]}
    assert payload["muted_count"] == 1

    # unmute 只动 muted，不碰 extra
    assert kikusub.main(["fillers", "unmute", "あー", "--json", "--runtime", str(rt)]) == 0
    capsys.readouterr()
    assert saved[1] == {"muted": []}

    # remove 两个列表都清
    assert kikusub.main(["fillers", "remove", "うぅ", "--json", "--runtime", str(rt)]) == 0
    capsys.readouterr()
    assert saved[2] == {"extra": ["あー"], "muted": []}


def test_clean_fillers_and_fillers_against_real_server(tmp_path, capsys, monkeypatch):
    """真 sidecar（TestClient 桥）跑一遍：预览 → 加词 → 命中减少 → 应用 → 一步撤回。

    打桩只能证明「CLI 发的字段对」，这条证明「字段对而且真的改变了工作区」。
    """
    import http.server
    import threading

    from fastapi.testclient import TestClient

    from server.app import create_app
    from server.config import ServerConfig

    monkeypatch.setenv("KIKUSUB_LEXICON_PATH", str(tmp_path / "lexicon.json"))
    token = "cli-filler-tok"
    app = create_app(
        ServerConfig(token=token, output_dir=tmp_path, settings_path=tmp_path / "settings.json")
    )
    media = tmp_path / "movie.mp4"
    media.write_bytes(b"fake-video")
    session = app.state.sessions.get("cli-filler-session")
    session.media_path = str(media)
    test_client = TestClient(app)
    # CLI 会带 X-Kikusub-Session，播种时必须用同一个 sessionId，否则种到另一个会话里去了。
    auth = {"Authorization": f"Bearer {token}", "X-Kikusub-Session": session.id}
    test_client.post(
        "/api/cues",
        headers=auth,
        json={
            "cues": [
                {"start": 0.0, "end": 1.2, "text": "あー、ダメダメ"},
                {"start": 1.5, "end": 2.7, "text": "あー、そうそう"},
                {"start": 3.0, "end": 4.2, "text": "はぁ、マゾせーし…"},
                {"start": 4.5, "end": 5.7, "text": "あーそうだよね"},
            ]
        },
    )

    class _Bridge(http.server.BaseHTTPRequestHandler):
        def _proxy(self, method: str) -> None:
            length = int(self.headers.get("Content-Length") or 0)
            body = self.rfile.read(length) if length > 0 else b""
            hdrs = {
                k: v for k, v in self.headers.items() if k.lower() not in {"host", "content-length"}
            }
            resp = test_client.request(method, self.path, content=body, headers=hdrs)
            self.send_response(resp.status_code)
            self.send_header("Content-Type", resp.headers.get("content-type", "application/json"))
            self.send_header("Content-Length", str(len(resp.content)))
            self.end_headers()
            self.wfile.write(resp.content)

        def do_GET(self):
            self._proxy("GET")

        def do_POST(self):
            self._proxy("POST")

        def log_message(self, *args):
            return

    srv = http.server.ThreadingHTTPServer(("127.0.0.1", 0), _Bridge)
    thread = threading.Thread(target=srv.serve_forever, daemon=True)
    thread.start()
    rt = tmp_path / "runtime-live.json"
    rt.write_text(
        json.dumps(
            {
                "app": "KikuSub",
                "port": srv.server_address[1],
                "token": token,
                "pid": os.getpid(),
                "session_id": session.id,
                "api_version": "9.9.9",
            }
        ),
        encoding="utf-8",
    )
    try:
        # 1. 预览：安全档命中 3 条（第 4 条 `あーそう` 无边界，不动）
        assert kikusub.main(["clean-fillers", "--json", "--runtime", str(rt)]) == 0
        preview = json.loads(capsys.readouterr().out)
        assert preview["hit_count"] == 3
        assert preview["changed"] == [0, 1, 2]
        assert preview["hits"][0]["after"] == "ダメダメ"

        # 2. 「以后别删 はぁ」→ 命中从 3 条掉到 2 条，且那条不再出现在 changed 里
        assert kikusub.main(["fillers", "mute", "はぁ", "--json", "--runtime", str(rt)]) == 0
        after_mute = json.loads(capsys.readouterr().out)
        assert after_mute["action"] == "mute"
        assert kikusub.main(["clean-fillers", "--json", "--runtime", str(rt)]) == 0
        narrowed = json.loads(capsys.readouterr().out)
        assert narrowed["changed"] == [0, 1]
        assert narrowed["hit_count"] == 2

        # 3. 应用（只应用第 2 条，模拟人审取消勾选其余命中）
        assert (
            kikusub.main(
                ["clean-fillers", "--indices", "2", "--apply", "--json", "--runtime", str(rt)]
            )
            == 0
        )
        applied = json.loads(capsys.readouterr().out)
        assert applied["applied"] is True
        assert applied["applied_indices"] == [1]
        cues = test_client.get("/api/cues", headers=auth).json()["cues"]
        assert cues[1]["text"] == "そうそう"
        assert cues[0]["text"] == "あー、ダメダメ"  # 没勾的那条原样
        assert cues[2]["text"] == "はぁ、マゾせーし…"  # muted 的一条原样
        # 时间码一条不动
        assert (cues[1]["start"], cues[1]["end"]) == (1.5, 2.7)

        # 4. 一步撤回
        assert kikusub.main(["undo", "--json", "--runtime", str(rt)]) == 0
        capsys.readouterr()
        cues = test_client.get("/api/cues", headers=auth).json()["cues"]
        assert cues[1]["text"] == "あー、そうそう"

        # 5. fillers list 读回来（本机 sidecar 是 standard 模式）
        assert kikusub.main(["fillers", "list", "--json", "--runtime", str(rt)]) == 0
        listed = json.loads(capsys.readouterr().out)
        assert listed["muted"] == ["はぁ"]
    finally:
        srv.shutdown()
        srv.server_close()


# ---------------------------------------------------------------------------
# 个人词库（`lexicon`）：2026-12-09
# ---------------------------------------------------------------------------


def _lexicon_card(**overrides) -> dict:
    card = {
        "id": "lex_3f9a1c02",
        "term": "ギンギン",
        "reading": "ぎんぎん",
        "romaji": "gingin",
        "meaning": "硬邦邦的",
        "preferred_zh": "涨得好硬",
        "wrong_forms": ["kingking", "キンキン"],
        "kind": "mishearing",
        "examples": [],
    }
    card.update(overrides)
    return card


def test_lexicon_search_standard_prints_table(server, tmp_path, capsys):
    calls: list[dict] = []

    def search(headers, body):
        _assert_auth(headers)
        calls.append(body)
        return 200, {"items": [_lexicon_card()], "total": 1}

    _Handler.routes = {
        ("GET", "/api/health"): lambda h, b: (200, {"ok": True}),
        ("GET", "/api/session/mode"): lambda h, b: (200, {"mode": "standard", "sensitive": False}),
        ("POST", "/api/lexicon/search"): search,
    }
    rt = _runtime(tmp_path, server)

    assert kikusub.main(["lexicon", "search", "ギンギン", "--json", "--runtime", str(rt)]) == 0
    payload = json.loads(capsys.readouterr().out)
    assert calls[0]["query"] == "ギンギン"
    assert payload["total"] == 1
    assert payload["items"][0]["term"] == "ギンギン"
    assert payload["items"][0]["wrong_forms"] == ["kingking", "キンキン"]

    assert kikusub.main(["lexicon", "search", "ギンギン", "--runtime", str(rt)]) == 0
    out = capsys.readouterr().out
    assert "ギンギン" in out and "kingking" in out
    assert "共 1 张命中" in out


def test_lexicon_search_sensitive_returns_counts_and_ids_only(server, tmp_path, capsys):
    _Handler.routes = {
        ("GET", "/api/health"): lambda h, b: (200, {"ok": True}),
        ("GET", "/api/session/mode"): lambda h, b: (200, {"mode": "sensitive", "sensitive": True}),
        ("POST", "/api/lexicon/search"): lambda h, b: (
            200,
            {"items": [_lexicon_card()], "total": 1},
        ),
    }
    rt = _runtime(tmp_path, server)

    assert kikusub.main(["lexicon", "search", "ギンギン", "--json", "--runtime", str(rt)]) == 0
    payload = json.loads(capsys.readouterr().out)
    assert payload["redacted"] is True
    assert payload["mode"] == "sensitive"
    assert payload["ids"] == ["lex_3f9a1c02"]
    assert payload["count"] == 1
    assert "items" not in payload

    assert kikusub.main(["lexicon", "search", "ギンギン", "--runtime", str(rt)]) == 0
    cap = capsys.readouterr()
    assert "敏感脱敏" in cap.out
    for forbidden in ("ギンギン", "kingking", "硬邦邦"):
        assert forbidden not in cap.out


def test_lexicon_search_out_writes_file_and_hides_body(server, tmp_path, capsys):
    _Handler.routes = {
        ("GET", "/api/health"): lambda h, b: (200, {"ok": True}),
        ("GET", "/api/session/mode"): lambda h, b: (200, {"mode": "sensitive", "sensitive": True}),
        ("POST", "/api/lexicon/search"): lambda h, b: (
            200,
            {"items": [_lexicon_card()], "total": 1},
        ),
    }
    rt = _runtime(tmp_path, server)
    out = tmp_path / "hits.json"
    assert (
        kikusub.main(
            ["lexicon", "search", "ギンギン", "--out", str(out), "--runtime", str(rt)]
        )
        == 0
    )
    cap = capsys.readouterr()
    assert "ギンギン" not in cap.out
    saved = json.loads(out.read_text(encoding="utf-8"))
    assert saved["items"][0]["term"] == "ギンギン"


def test_lexicon_add_posts_card(server, tmp_path, capsys):
    calls: list[dict] = []

    def add_card(headers, body):
        _assert_auth(headers)
        calls.append(body)
        card = {"id": "lex_1", **body["card"], "reading": "ぎんぎん"}
        return 200, {"ok": True, "card": card, "count": 3}

    _Handler.routes = {
        ("GET", "/api/health"): lambda h, b: (200, {"ok": True}),
        ("GET", "/api/session/mode"): lambda h, b: (200, {"mode": "standard", "sensitive": False}),
        ("POST", "/api/lexicon/cards"): add_card,
    }
    rt = _runtime(tmp_path, server)
    assert (
        kikusub.main(
            [
                "lexicon",
                "add",
                "--term",
                "ギンギン",
                "--romaji",
                "gingin",
                "--meaning",
                "硬邦邦的",
                "--wrong",
                "kingking,キンキン",
                "--example",
                "変態ちんぽ　ギンギンしてる",
                "--source",
                "DASS-657 01:23:41",
                "--json",
                "--runtime",
                str(rt),
            ]
        )
        == 0
    )
    payload = json.loads(capsys.readouterr().out)
    body = calls[0]["card"]
    assert body["term"] == "ギンギン"
    assert body["wrong_forms"] == ["kingking", "キンキン"]
    assert body["examples"][0]["source"] == "DASS-657 01:23:41"
    assert body["kind"] == "mishearing"
    assert payload["id"] == "lex_1"
    assert payload["reading"] == "ぎんぎん"
    assert payload["count"] == 3


def test_lexicon_add_rejected_in_sensitive_mode(server, tmp_path, capsys):
    called = {"n": 0}

    def add_card(headers, body):
        called["n"] += 1
        return 200, {"ok": True, "card": {}, "count": 0}

    _Handler.routes = {
        ("GET", "/api/health"): lambda h, b: (200, {"ok": True}),
        ("GET", "/api/session/mode"): lambda h, b: (200, {"mode": "sensitive", "sensitive": True}),
        ("POST", "/api/lexicon/cards"): add_card,
    }
    rt = _runtime(tmp_path, server)
    rc = kikusub.main(
        ["lexicon", "add", "--term", "ギンギン", "--meaning", "硬邦邦的", "--runtime", str(rt)]
    )
    assert rc == 2
    assert called["n"] == 0
    io = capsys.readouterr()
    assert io.out == ""
    assert "敏感隔离" in io.err
    assert "フィ" not in io.err


def test_lexicon_add_file_imports_cards(server, tmp_path, capsys):
    posts: list[dict] = []

    def import_cards(headers, body):
        _assert_auth(headers)
        posts.append(body)
        return 200, {"imported": 2, "skipped": 1, "count": 5}

    _Handler.routes = {
        ("GET", "/api/health"): lambda h, b: (200, {"ok": True}),
        ("GET", "/api/session/mode"): lambda h, b: (200, {"mode": "sensitive", "sensitive": True}),
        ("POST", "/api/lexicon/import"): import_cards,
    }
    rt = _runtime(tmp_path, server)
    src = tmp_path / "cards.json"
    src.write_text(
        json.dumps({"cards": [_lexicon_card(), {"term": "ぐちゅぐちゅ"}]}, ensure_ascii=False),
        encoding="utf-8",
    )
    assert (
        kikusub.main(["lexicon", "add", "--file", str(src), "--json", "--runtime", str(rt)]) == 0
    )
    payload = json.loads(capsys.readouterr().out)
    assert posts[0]["payload"]["cards"][0]["term"] == "ギンギン"
    assert payload["imported"] == 2
    assert payload["skipped"] == 1
    assert payload["count"] == 5
    assert payload["redacted"] is True


def test_lexicon_export_requires_out_and_reports_path(server, tmp_path, capsys):
    target = tmp_path / "lex.json"

    def export(headers, body):
        _assert_auth(headers)
        return 200, {
            "path": str(target),
            "format": "json",
            "count": 7,
            "bytes": 1234,
            "redacted": False,
        }

    _Handler.routes = {
        ("GET", "/api/health"): lambda h, b: (200, {"ok": True}),
        ("GET", "/api/session/mode"): lambda h, b: (200, {"mode": "standard", "sensitive": False}),
        ("GET", "/api/lexicon/export"): export,
    }
    rt = _runtime(tmp_path, server)

    # 不给 --out 是本地的用法错误：CLI 先拦，不发请求
    assert kikusub.main(["lexicon", "export", "--runtime", str(rt)]) == 2
    err = capsys.readouterr().err
    assert "--out" in err

    assert (
        kikusub.main(["lexicon", "export", "--out", str(target), "--json", "--runtime", str(rt)])
        == 0
    )
    payload = json.loads(capsys.readouterr().out)
    assert payload["path"] == str(target)
    assert payload["count"] == 7
    assert payload["bytes"] == 1234
    assert payload["redacted"] is False


def test_lexicon_export_sensitive_reports_no_body(server, tmp_path, capsys):
    target = tmp_path / "lex.csv"

    def export(headers, body):
        return 200, {
            "path": str(target),
            "format": "csv",
            "count": 2,
            "bytes": 99,
            "redacted": True,
        }

    _Handler.routes = {
        ("GET", "/api/health"): lambda h, b: (200, {"ok": True}),
        ("GET", "/api/session/mode"): lambda h, b: (200, {"mode": "sensitive", "sensitive": True}),
        ("GET", "/api/lexicon/export"): export,
    }
    rt = _runtime(tmp_path, server)
    assert (
        kikusub.main(
            [
                "lexicon",
                "export",
                "--out",
                str(target),
                "--format",
                "csv",
                "--runtime",
                str(rt),
            ]
        )
        == 0
    )
    out = capsys.readouterr().out
    assert "敏感脱敏" in out
    assert "未回显到终端" in out


def test_lexicon_match_reads_cues_in_span(server, tmp_path, capsys):
    calls: list[dict] = []

    def match(headers, body):
        _assert_auth(headers)
        calls.append(body)
        return 200, {
            "count": 1,
            "total": 1,
            "items": [
                {
                    "id": "lex_3f9a1c02",
                    "term": "ギンギン",
                    "matched": "kingking",
                    "kind": "mishearing",
                    "count": 2,
                    "preferred_zh": "涨得好硬",
                }
            ],
        }

    _Handler.routes = {
        ("GET", "/api/health"): lambda h, b: (200, {"ok": True}),
        ("GET", "/api/session/mode"): lambda h, b: (200, {"mode": "standard", "sensitive": False}),
        ("GET", "/api/cues"): lambda h, b: (
            200,
            {
                "count": 3,
                "cues": [
                    {"start": 0.0, "end": 1.0, "text": "一"},
                    {"start": 1.0, "end": 2.0, "text": "kingking してる"},
                    {"start": 2.0, "end": 3.0, "text": "三"},
                ],
            },
        ),
        ("POST", "/api/lexicon/match"): match,
    }
    rt = _runtime(tmp_path, server)
    assert (
        kikusub.main(
            ["lexicon", "match", "--from", "2", "--to", "3", "--json", "--runtime", str(rt)]
        )
        == 0
    )
    payload = json.loads(capsys.readouterr().out)
    assert calls[0]["texts"] == ["kingking してる", "三"]
    assert payload["count"] == 1
    assert payload["items"][0]["matched"] == "kingking"
    assert payload["items"][0]["preferred_zh"] == "涨得好硬"
    assert payload["redacted"] is False


def test_lexicon_match_file_bypasses_cues(server, tmp_path, capsys):
    calls: list[dict] = []

    def match(headers, body):
        calls.append(body)
        return 200, {"count": 0, "total": 0, "items": []}

    _Handler.routes = {
        ("GET", "/api/health"): lambda h, b: (200, {"ok": True}),
        ("GET", "/api/session/mode"): lambda h, b: (200, {"mode": "standard", "sensitive": False}),
        ("POST", "/api/lexicon/match"): match,
    }
    rt = _runtime(tmp_path, server)
    src = tmp_path / "lines.txt"
    src.write_text("行一\n\n行二\n", encoding="utf-8")
    assert (
        kikusub.main(["lexicon", "match", "--file", str(src), "--json", "--runtime", str(rt)]) == 0
    )
    assert calls[0]["texts"] == ["行一", "行二"]


def test_lexicon_match_sensitive_hides_terms(server, tmp_path, capsys):
    _Handler.routes = {
        ("GET", "/api/health"): lambda h, b: (200, {"ok": True}),
        ("GET", "/api/session/mode"): lambda h, b: (200, {"mode": "sensitive", "sensitive": True}),
        ("POST", "/api/lexicon/match"): lambda h, b: (
            200,
            {
                "count": 1,
                "total": 1,
                "items": [
                    {
                        "id": "lex_1",
                        "term": "ギンギン",
                        "matched": "kingking",
                        "kind": "mishearing",
                        "count": 2,
                    }
                ],
            },
        ),
    }
    rt = _runtime(tmp_path, server)
    src = tmp_path / "lines.txt"
    src.write_text("kingking してる\n", encoding="utf-8")
    assert (
        kikusub.main(["lexicon", "match", "--file", str(src), "--json", "--runtime", str(rt)]) == 0
    )
    payload = json.loads(capsys.readouterr().out)
    assert payload["redacted"] is True
    assert payload["items"][0]["term"] == ""
    assert payload["items"][0]["matched"] == ""
    assert payload["items"][0]["id"] == "lex_1"

    assert (
        kikusub.main(["lexicon", "match", "--file", str(src), "--runtime", str(rt)]) == 0
    )
    out = capsys.readouterr().out
    assert "ギンギン" not in out and "kingking" not in out
    assert "敏感脱敏" in out


def test_lexicon_against_real_server(tmp_path, capsys, monkeypatch):
    """真 sidecar（TestClient 桥）：收录 → 罗马音搜到 → match 命中 → 导出落文件。"""
    import http.server
    import threading

    from fastapi.testclient import TestClient

    from server.app import create_app
    from server.config import ServerConfig

    monkeypatch.setenv("KIKUSUB_LEXICON_PATH", str(tmp_path / "lexicon.json"))
    token = "cli-lexicon-tok"
    app = create_app(
        ServerConfig(token=token, output_dir=tmp_path, settings_path=tmp_path / "settings.json")
    )
    media = tmp_path / "movie.mp4"
    media.write_bytes(b"fake-video")
    session = app.state.sessions.get("cli-lexicon-session")
    session.media_path = str(media)
    test_client = TestClient(app)
    auth = {"Authorization": f"Bearer {token}", "X-Kikusub-Session": session.id}
    test_client.post(
        "/api/cues",
        headers=auth,
        json={
            "cues": [
                {"start": 0.0, "end": 1.2, "text": "変態ちんぽ　ギンギンしてる"},
                {"start": 1.5, "end": 2.7, "text": "あの kingking やばい"},
            ]
        },
    )

    class _Bridge(http.server.BaseHTTPRequestHandler):
        def _proxy(self, method: str) -> None:
            length = int(self.headers.get("Content-Length") or 0)
            body = self.rfile.read(length) if length > 0 else b""
            hdrs = {
                k: v for k, v in self.headers.items() if k.lower() not in {"host", "content-length"}
            }
            resp = test_client.request(method, self.path, content=body, headers=hdrs)
            self.send_response(resp.status_code)
            self.send_header("Content-Type", resp.headers.get("content-type", "application/json"))
            self.send_header("Content-Length", str(len(resp.content)))
            self.end_headers()
            self.wfile.write(resp.content)

        def do_GET(self):
            self._proxy("GET")

        def do_POST(self):
            self._proxy("POST")

        def log_message(self, *args):
            return

    srv = http.server.ThreadingHTTPServer(("127.0.0.1", 0), _Bridge)
    thread = threading.Thread(target=srv.serve_forever, daemon=True)
    thread.start()
    rt = tmp_path / "runtime-live.json"
    rt.write_text(
        json.dumps(
            {
                "app": "KikuSub",
                "port": srv.server_address[1],
                "token": token,
                "pid": os.getpid(),
                "session_id": session.id,
                "api_version": "9.9.9",
            }
        ),
        encoding="utf-8",
    )
    try:
        # 1. 收录：假名由罗马音自动补（前端不重复维护映射表）
        assert (
            kikusub.main(
                [
                    "lexicon",
                    "add",
                    "--term",
                    "ギンギン",
                    "--romaji",
                    "gingin",
                    "--meaning",
                    "硬邦邦的",
                    "--wrong",
                    "kingking,キンキン",
                    "--json",
                    "--runtime",
                    str(rt),
                ]
            )
            == 0
        )
        added = json.loads(capsys.readouterr().out)
        assert added["reading"] == "ぎんぎん"
        assert added["count"] == 1

        # 2. 罗马音能搜到同一张卡
        assert kikusub.main(["lexicon", "search", "gingin", "--json", "--runtime", str(rt)]) == 0
        found = json.loads(capsys.readouterr().out)
        assert found["total"] == 1
        assert found["items"][0]["term"] == "ギンギン"

        # 3. match 只按错写命中：本批次出现 1 次
        assert kikusub.main(["lexicon", "match", "--json", "--runtime", str(rt)]) == 0
        matched = json.loads(capsys.readouterr().out)
        assert matched["count"] == 1
        assert matched["items"][0]["matched"] == "kingking"
        # 第 1 条是 term 命中、第 2 条是错写命中：`count` 是本批次的总出现次数
        assert matched["items"][0]["count"] == 2
        assert matched["items"][0]["preferred_zh"] == ""

        # 4. 导出落在指定文件，响应里没有正文
        out_file = tmp_path / "export" / "lex.json"
        assert (
            kikusub.main(
                ["lexicon", "export", "--out", str(out_file), "--json", "--runtime", str(rt)]
            )
            == 0
        )
        exported = json.loads(capsys.readouterr().out)
        assert exported["count"] == 1
        assert "ギンギン" not in json.dumps(exported, ensure_ascii=False)
        saved = json.loads(out_file.read_text(encoding="utf-8"))
        assert saved["cards"][0]["term"] == "ギンギン"
    finally:
        srv.shutdown()
        srv.server_close()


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
