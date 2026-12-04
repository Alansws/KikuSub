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
    path = tmp_path / "runtime.json"
    path.write_text(json.dumps({"port": 1, "token": "t", "pid": 999999, "session_id": "x"}), "utf-8")
    # 只留显式候选：本机若真开着 KikuSub，connect 会按设计回退到运行中的实例，
    # 让这条「旧 pid」断言失效（测试不该依赖用户桌面上有没有开 App）。
    monkeypatch.setattr(kikusub, "runtime_candidates", lambda explicit=None: [path])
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
