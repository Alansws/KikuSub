"""Phase 5（Step 5.1）：CLI 长任务 --async、job wait/status/cancel、stderr 速率/ETA 与 *_tc 时间码回归。"""

from __future__ import annotations

import json
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
CLI_DIR = ROOT / "tools" / "kikusub"
if str(CLI_DIR) not in sys.path:
    sys.path.insert(0, str(CLI_DIR))

import kikusub as cli  # noqa: E402


class FakeClient:
    def __init__(self, *, sensitive: bool = False) -> None:
        self.sensitive = sensitive
        self.command = ""
        self.gets: list[str] = []
        self.posts: list[tuple[str, dict]] = []
        self.deletes: list[str] = []
        self._job_polls = 0

    def is_sensitive(self) -> bool:
        return self.sensitive

    def get(self, path: str, *, raw: bool = False, timeout: float = 30.0):
        self.gets.append(path)
        if path == "/api/session":
            return {"media": {"id": "m-1", "name": "DASS-657-U.mp4"}}
        if path == "/api/settings":
            return {"settings": {"engine": "qwen"}}
        if path == "/api/chapters":
            return {
                "marks": [
                    {
                        "id": "ch-2",
                        "title": "章节二",
                        "start": 6652.162,
                        "end": 8322.069,
                        "start_tc": "1:50:52",
                        "end_tc": "2:18:42",
                        "range_tc": "1:50:52–2:18:42",
                    }
                ],
                "chapters": [
                    {
                        "id": "ch-2",
                        "title": "章节二",
                        "start": 6652.162,
                        "end": 8322.069,
                        "start_tc": "1:50:52",
                        "end_tc": "2:18:42",
                        "range_tc": "1:50:52–2:18:42",
                    }
                ],
            }
        if path == "/api/jobs":
            return {
                "active": {
                    "id": "job-abc",
                    "kind": "dual",
                    "status": "running",
                    "percent": 24,
                    "stage": "[1/2] 主引擎 · 正在识别第 57/239 段",
                    "elapsed_s": 72.0,
                    "eta_s": 220.0,
                    "rate_label": "1.8 段/秒",
                }
            }
        if path == "/api/workspace/status":
            return {
                "active_local_batch": None,
                "active_scope": {"label": "章节二", "range_tc": "1:50:52–2:18:42"},
            }
        if path == "/api/jobs/job-abc":
            self._job_polls += 1
            if self._job_polls == 1:
                return {
                    "id": "job-abc",
                    "kind": "dual",
                    "status": "running",
                    "percent": 24,
                    "stage": "[1/2] 主引擎 · 正在识别第 57/239 段",
                    "elapsed_s": 72.0,
                    "eta_s": 220.0,
                    "rate_label": "1.8 段/秒",
                }
            return {
                "id": "job-abc",
                "kind": "dual",
                "status": "done",
                "percent": 100,
                "stage": "双引擎转写完成",
                "elapsed_s": 285.0,
                "eta_s": 0.0,
                "result": {
                    "cue_count": 385,
                    "primary_engine": "qwen",
                    "secondary_engine": "whisper",
                    "primary_cues": 385,
                    "secondary_cues": 391,
                    "ensemble_count": 7,
                    "cues": [{"start": 6653.0, "end": 6656.0, "text": "秘密台词"}],
                },
            }
        raise AssertionError(f"unexpected GET {path}")

    def post(self, path: str, body: dict, *, timeout: float = 60.0, actor_label: str = ""):
        self.posts.append((path, body))
        if path == "/api/jobs":
            return {"id": "job-abc", "status": "queued", "kind": body.get("kind", "transcribe")}
        if path == "/api/cues/export":
            return {
                "path": "/tmp/ch2.srt",
                "name": "ch2.srt",
                "format": "SRT",
                "count": 385,
                "track": body.get("track"),
                "lang": body.get("lang"),
                "text": "1\n00:00:01,000 --> 00:00:02,000\nhello\n",
            }
        raise AssertionError(f"unexpected POST {path}")

    def delete(self, path: str, *, timeout: float = 30.0):
        self.deletes.append(path)
        return {"cancelled": True}


def test_transcribe_async_returns_job_id_and_tc(capsys) -> None:
    parser = cli.build_parser()
    args = parser.parse_args(
        [
            "transcribe",
            "--engine",
            "qwen",
            "--dual",
            "whisper",
            "--chapter",
            "章节二",
            "--apply",
            "replace_range",
            "--async",
            "--json",
        ]
    )
    client = FakeClient()
    payload = cli.cmd_transcribe(client, args)
    out = json.loads(capsys.readouterr().out)
    assert payload["job_id"] == "job-abc"
    assert out["job_id"] == "job-abc"
    assert out["start_tc"] == "01:50:52"
    assert out["end_tc"] == "02:18:42"
    assert out["range_tc"] == "01:50:52–02:18:42"
    assert out["range"]["start_tc"] == "01:50:52"
    assert out["next_cmd"] == "kikusub job wait job-abc --json"


def test_job_wait_streams_rate_and_eta_to_stderr_and_redacts_cues(capsys) -> None:
    parser = cli.build_parser()
    args = parser.parse_args(["job", "wait", "job-abc", "--interval", "0.01", "--json"])
    client = FakeClient(sensitive=True)
    payload = cli.cmd_job(client, args)
    captured = capsys.readouterr()

    # stderr 必须输出百分比、段进度、速率、已用时间与预计剩余 ETA
    assert "[24%]" in captured.err
    assert "57/239 段" in captured.err
    assert "1.8 段/秒" in captured.err
    assert "已用 1m12s" in captured.err
    assert "预计还剩 3m40s" in captured.err

    # stdout JSON 绝不泄露正文（剔除 cues）
    out = json.loads(captured.out)
    assert out["job_id"] == "job-abc"
    assert out["status"] == "done"
    assert out["cue_count"] == 385
    assert "秘密台词" not in captured.out
    assert out["redacted"] is True
    assert payload["status"] == "done"


def test_job_status_and_cancel_and_export_chapter_tc(capsys) -> None:
    parser = cli.build_parser()
    client = FakeClient()

    st_args = parser.parse_args(["job", "status", "--json"])
    cli.cmd_job(client, st_args)
    st_out = json.loads(capsys.readouterr().out)
    assert st_out["active_job"]["id"] == "job-abc"
    assert st_out["active_job"]["rate_label"] == "1.8 段/秒"
    assert st_out["active_job"]["eta_s"] == 220.0

    cancel_args = parser.parse_args(["job", "cancel", "job-abc", "--json"])
    cli.cmd_job(client, cancel_args)
    c_out = json.loads(capsys.readouterr().out)
    assert c_out == {"job_id": "job-abc", "cancelled": True}
    assert "/api/jobs/job-abc" in client.deletes

    exp_args = parser.parse_args(
        ["export", "srt", "--chapter", "章节二", "--track", "both", "--lang", "zh-Hans", "--json"]
    )
    cli.cmd_export(client, exp_args)
    e_out = json.loads(capsys.readouterr().out)
    assert e_out["start_tc"] == "01:50:52"
    assert e_out["end_tc"] == "02:18:42"
    assert e_out["range_tc"] == "01:50:52–02:18:42"
    assert e_out["timeline"] == "clip_relative"
    # 默认不带 --keep-absolute 时 keep_absolute_timeline=False
    export_post = [b for p, b in client.posts if p == "/api/cues/export"][-1]
    assert export_post["keep_absolute_timeline"] is False

    # 显式 --keep-absolute：传 keep_absolute_timeline=True 且 timeline="absolute"
    exp_abs_args = parser.parse_args(
        [
            "export",
            "srt",
            "--chapter",
            "章节二",
            "--track",
            "source",
            "--keep-absolute",
            "--json",
        ]
    )
    cli.cmd_export(client, exp_abs_args)
    e_abs_out = json.loads(capsys.readouterr().out)
    export_abs_post = [b for p, b in client.posts if p == "/api/cues/export"][-1]
    assert export_abs_post["keep_absolute_timeline"] is True
    assert e_abs_out["timeline"] == "absolute"


def test_retry_default_checkpoint_label_uses_hh_mm_ss(capsys) -> None:
    """Step 5.1：cmd_retry 默认 checkpoint_label 使用 HH:MM:SS 而非裸秒数。"""
    parser = cli.build_parser()
    args = parser.parse_args(
        [
            "retry",
            "--from",
            "02:21:48",
            "--to",
            "02:22:00",
            "--engine",
            "whisper",
            "--apply",
            "--json",
        ]
    )
    client = FakeClient()
    cli.cmd_retry(client, args)
    capsys.readouterr()
    job_post = [b for p, b in client.posts if p == "/api/jobs"][-1]
    assert job_post["checkpoint_label"] == "CLI 局部重识 02:21:48–02:22:00 (whisper)"


def test_export_cues_api_clip_relative_vs_keep_absolute(tmp_path: Path) -> None:
    """Step 5.1：/api/cues/export 默认片段归零 (clip_relative)，传 keep_absolute_timeline 保留原片绝对时间轴。"""
    pytest.importorskip("fastapi")
    from fastapi.testclient import TestClient

    from server.app import create_app
    from server.config import ServerConfig

    token = "exp-tl-token"
    headers = {"Authorization": f"Bearer {token}"}
    app = create_app(ServerConfig(token=token, output_dir=tmp_path, settings_path=tmp_path / "settings.json"))
    client = TestClient(app)

    cues = [
        {"start": 60.0, "end": 65.0, "text": "第一章"},
        {"start": 8332.0, "end": 8336.5, "text": "第三章首句"},
        {"start": 9370.0, "end": 9374.0, "text": "第三章尾句"},
    ]
    assert client.post("/api/cues", headers=headers, json={"cues": cues}).status_code == 200

    # 1) 默认片段导出：归零为 clip_relative（8332 - 8325 = 7s -> 00:07）
    rel = client.post(
        "/api/cues/export",
        headers=headers,
        json={"format": "SRT", "clip_start": 8325.0, "clip_end": 9375.0, "clip_label": "章节三"},
    )
    assert rel.status_code == 200, rel.text
    rel_data = rel.json()
    assert rel_data["timeline"] == "clip_relative"
    assert rel_data["first_cue_tc"] == "00:07"
    assert rel_data["last_cue_tc"] == "17:29"
    assert rel_data["count"] == 2
    assert "00:00:07,000 --> 00:00:11,500" in rel_data["text"]

    # 2) keep_absolute_timeline=True：保留原片绝对时间轴 (02:18:52–02:36:14)
    abs_resp = client.post(
        "/api/cues/export",
        headers=headers,
        json={
            "format": "SRT",
            "clip_start": 8325.0,
            "clip_end": 9375.0,
            "clip_label": "章节三",
            "keep_absolute_timeline": True,
        },
    )
    assert abs_resp.status_code == 200, abs_resp.text
    abs_data = abs_resp.json()
    assert abs_data["timeline"] == "absolute"
    assert abs_data["first_cue_tc"] == "02:18:52"
    assert abs_data["last_cue_tc"] == "02:36:14"
    assert abs_data["count"] == 2
    assert "02:18:52,000 --> 02:18:56,500" in abs_data["text"]
