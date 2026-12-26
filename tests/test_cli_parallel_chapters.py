"""Phase 5A: CLI 全局 --lease 解析、会话租约文件隔离与章节/字幕命令回归测试。"""

from __future__ import annotations

import json
from pathlib import Path
from types import SimpleNamespace

import pytest

from tools.kikusub import cli_common, cmd_cues
from tools.kikusub.cli_common import CliError
from tools.kikusub.kikusub import build_parser


class _FakeClient:
    def __init__(self, lease: str = "") -> None:
        self.lease = lease
        self.port = 9999
        self.project_id = "proj-1"
        self.calls: list[tuple[str, str, dict | None]] = []

    def is_sensitive(self) -> bool:
        return False

    def get(self, path: str, **kwargs):
        self.calls.append(("GET", path, None))
        if path.startswith("/api/cues?chapter="):
            return {
                "chapter": "P2",
                "chapter_id": "ch-p2",
                "chapter_start": 100.0,
                "chapter_end": 200.0,
                "cues": [
                    {"start": 102.0, "end": 105.0, "text": "P2-1", "index": 11, "local_index": 1},
                    {"start": 110.0, "end": 115.0, "text": "P2-2", "index": 12, "local_index": 2},
                ],
            }
        if path == "/api/cues":
            return {
                "cues": [
                    {"start": float(i), "end": float(i) + 1.0, "text": f"G-{i + 1}"}
                    for i in range(12)
                ]
            }
        if path == "/api/chapters":
            return {
                "marks": [{"id": "ch-p2", "start": 5.0, "end": 12.0, "title": "P2", "start_tc": "00:05", "end_tc": "00:12"}],
                "chapters": [{"start": 5.0, "end": 12.0, "title": "P2"}],
            }
        if path == "/api/chapters/leases":
            return {"items": [{"lease_id": "L-1", "chapter_title": "P2"}], "count": 1}
        return {}

    def post(self, path: str, body: dict | None = None, **kwargs):
        self.calls.append(("POST", path, body))
        if path == "/api/chapters/claim":
            return {"lease_id": "L-abc123", "title": body["chapter"], "chapter_id": "ch-p2"}
        if path == "/api/chapters/release":
            return {"released": 1, "active_leases": []}
        if path == "/api/chapters/auto-split":
            return {"parts": 2, "dry_run": False, "chapters": [], "prompts": ["p1", "p2"]}
        if path == "/api/cues/batch-ops":
            return {"count_before": 12, "count_after": 12, "merged": 0, "deleted": 0, "inserted": 0}
        if path == "/api/cues/clean-fillers":
            return {"range": {"from": 1, "to": 2}, "changed": [], "applied_indices": [], "removed": 0}
        return {}


def test_lease_flag_before_and_after_subcommand_no_argparse_conflict():
    parser = build_parser()
    a1 = parser.parse_args(["--lease", "L-111", "cues", "--chapter", "P2"])
    a2 = parser.parse_args(["cues", "--chapter", "P2", "--lease", "L-222"])
    a3 = parser.parse_args(["chapters", "release", "--lease", "L-333", "--json"])
    assert a1.lease == "L-111"
    assert a2.lease == "L-222"
    assert a3.lease == "L-333"
    assert a3.chapters_action == "release"


def test_session_lease_file_isolation_no_shared_fallback(tmp_path, monkeypatch):
    monkeypatch.delenv("KIKUSUB_LEASE_FILE", raising=False)
    monkeypatch.delenv("GEMINI_WORKSPACE_DIR", raising=False)
    assert cli_common.session_lease_path() is None

    # 未设置环境变量时 claim 不落任何磁盘文件
    c = _FakeClient()
    res = cmd_cues.cmd_chapters(c, SimpleNamespace(chapters_action="claim", target="P2", owner="", json=True))
    assert res["lease_persisted"] is False
    assert res["usage_hint"] == "--lease L-abc123"

    # 设置独立 KIKUSUB_LEASE_FILE 后 claim 写入、release 清理
    lf = tmp_path / "agent_a.lease"
    monkeypatch.setenv("KIKUSUB_LEASE_FILE", str(lf))
    res2 = cmd_cues.cmd_chapters(c, SimpleNamespace(chapters_action="claim", target="P2", owner="a", json=True))
    assert res2["lease_persisted"] is True
    assert lf.read_text(encoding="utf-8").strip() == "L-abc123"

    cmd_cues.cmd_chapters(
        _FakeClient(lease="L-abc123"),
        SimpleNamespace(chapters_action="release", lease="L-abc123", chapter="", all=False, json=True),
    )
    assert not lf.exists()


def test_cues_parallel_local_vs_legacy_global(tmp_path):
    # 并行模式（带 --lease）：走 /api/cues?chapter=... 并返回章内 1..N + global_index
    c_par = _FakeClient(lease="L-abc123")
    out_par = cmd_cues.cmd_cues(
        c_par,
        SimpleNamespace(
            chapter="P2", from_time=None, to_time=None, start=None, end=None,
            all_scopes=False, with_b=False, with_translation="", no_metrics=True, json=True,
        ),
    )
    assert out_par["items"][0]["i"] == 1
    assert out_par["items"][0]["global_index"] == 11
    assert out_par["items"][1]["i"] == 2
    assert out_par["items"][1]["global_index"] == 12
    assert any(p.startswith("/api/cues?chapter=P2") for _, p, _ in c_par.calls)

    # 非并行单会话（无 --lease）：保持全局条号口径
    c_leg = _FakeClient(lease="")
    out_leg = cmd_cues.cmd_cues(
        c_leg,
        SimpleNamespace(
            chapter="P2", from_time=None, to_time=None, start=None, end=None,
            all_scopes=False, with_b=False, with_translation="", no_metrics=True, json=True,
        ),
    )
    assert all(not p.startswith("/api/cues?chapter=") for _, p, _ in c_leg.calls)
    assert out_leg["items"][0]["i"] == 6


def test_cues_patch_requires_lease_with_chapter_and_clean_fillers_forwards_lease(tmp_path):
    patch_file = tmp_path / "ops.json"
    patch_file.write_text(json.dumps({"ops": [{"op": "delete", "indices": [1]}]}), encoding="utf-8")

    with pytest.raises(CliError):
        cmd_cues.cmd_cues_patch(
            _FakeClient(lease=""),
            SimpleNamespace(file=str(patch_file), chapter="P2", dry_run=True, label="", json=True),
        )

    c_par = _FakeClient(lease="L-xyz")
    cmd_cues.cmd_cues_patch(
        c_par,
        SimpleNamespace(file=str(patch_file), chapter="P2", dry_run=True, label="", json=True),
    )
    assert c_par.calls[-1][2]["chapter"] == "P2"
    assert c_par.calls[-1][2]["lease"] == "L-xyz"

    cmd_cues.cmd_clean_fillers(
        c_par,
        SimpleNamespace(
            chapter="P2", from_time=None, to_time=None, start=None, end=None,
            all_scopes=False, tier="safe", indices="", dry_run=True, apply=False, label="", json=True,
        ),
    )
    assert c_par.calls[-1][2]["lease"] == "L-xyz"

    c_leg = _FakeClient(lease="")
    cmd_cues.cmd_clean_fillers(
        c_leg,
        SimpleNamespace(
            chapter="P2", from_time=None, to_time=None, start=None, end=None,
            all_scopes=False, tier="safe", indices="", dry_run=True, apply=False, label="", json=True,
        ),
    )
    assert "lease" not in c_leg.calls[-1][2]
