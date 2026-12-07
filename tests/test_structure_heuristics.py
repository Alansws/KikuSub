"""Phase 3 Step 3.3：纯规则结构快速体检（core/structure_heuristics.py + GET /api/ai/structure/check）。"""

from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path

import pytest

from core import structure_heuristics as sh
from core.subtitles import SubtitleCue

REPO_ROOT = Path(__file__).resolve().parent.parent
C = SubtitleCue


def test_core_structure_heuristics_boundary_clean_import():
    code = (
        "import sys, core.structure_heuristics\n"
        "leak = [m for m in ('fastapi', 'starlette', 'uvicorn', 'gradio') if m in sys.modules]\n"
        "sys.exit(1 if leak else 0)\n"
    )
    proc = subprocess.run([sys.executable, "-c", code], cwd=str(REPO_ROOT), capture_output=True)
    assert proc.returncode == 0, proc.stderr.decode("utf-8", "replace")


def test_scan_detects_zero_gap_fragments_adjacent_dups_and_slivers_with_zero_text_leak():
    cues = [
        # #1-#2: 悬空属格 の 零间隙碎片
        C(0.0, 1.5, "このやらしいキルスレの"),
        C(1.5, 2.2, "音…"),
        # #3-#4: 悬空副词 もっと 零间隙碎片
        C(4.0, 5.2, "このパンツ、もっと"),
        C(5.2, 6.8, "パンパンになったね"),
        # #5-#6: 省略号后孤尾 今
        C(8.0, 9.5, "今すっごい気持ちいい…今"),
        C(9.5, 11.0, "すっごい射精したい"),
        # #7-#8: 紧邻尾缀重复（#340+#341）
        C(13.0, 15.0, "今日もすごい気持ちいい…"),
        C(15.21, 16.8, "気持ちいい…"),
        # #9: 超短碎片 <0.25s（#422 58ms）
        C(20.0, 20.058, "けどね…"),
        # #10: 正常独立句
        C(23.0, 25.0, "ちゃんと見ててね"),
    ]
    report = sh.scan_structure_issues(cues, base_index=101)
    dumped = json.dumps(report, ensure_ascii=False)
    # 物理零正文：任何字幕文本都绝不出现在体检结果中
    for cue in cues:
        assert cue.text not in dumped
    assert "キルスレ" not in dumped
    assert "気持ちいい" not in dumped

    assert report["total_cues"] == 10
    assert report["counts"]["zero_gap_fragment"] == 3
    assert report["counts"]["adjacent_dup"] == 1
    assert report["counts"]["sliver_cue"] == 1
    assert report["issue_count"] == 5

    by_indices = {tuple(it["indices"]): (it["kind"], it["reason_code"]) for it in report["issues"]}
    assert by_indices[(101, 102)] == ("zero_gap_fragment", "dangling_particle")
    assert by_indices[(103, 104)] == ("zero_gap_fragment", "dangling_adverb")
    assert by_indices[(105, 106)] == ("zero_gap_fragment", "orphan_tail")
    assert by_indices[(107, 108)] == ("adjacent_dup", "suffix_dup")
    assert by_indices[(109,)] == ("sliver_cue", "sliver")
    assert 110 not in report["suspect_indices"]
    assert report["windows"]


def test_scan_respects_gap_char_and_duration_bounds():
    cues = [
        # 间隙 0.5s > 0.15s，不判 zero_gap_fragment
        C(0.0, 1.0, "私の"),
        C(1.5, 2.5, "音…"),
        # 合并后超 24 字，不判 zero_gap_fragment
        C(5.0, 6.5, "これはすごくすごく長い日本語の文章の"),
        C(6.5, 8.0, "続きもすごく長い文章ですね"),
        # 合并后超 5.2s，不判 zero_gap_fragment
        C(10.0, 13.0, "私の"),
        C(13.0, 16.0, "音…"),
        # 重复但相隔 1.0s > 0.5s，不判 adjacent_dup
        C(20.0, 21.5, "シコシコ…"),
        C(22.5, 24.0, "しこしこ…"),
    ]
    report = sh.scan_structure_issues(cues)
    assert report["issue_count"] == 0
    assert report["suspect_indices"] == []
    assert report["windows"] == []


def test_scan_detects_kana_folded_exact_duplicate():
    cues = [
        C(1.0, 2.5, "シコシコ…"),
        C(2.7, 4.0, "しこしこ"),
    ]
    report = sh.scan_structure_issues(cues)
    assert report["counts"]["adjacent_dup"] == 1
    assert report["issues"][0]["reason_code"] == "exact_dup"


def test_build_structure_windows_merges_and_splits():
    windows = sh.build_structure_windows(
        [5, 6, 9, 40],
        first_i=1,
        last_i=60,
        batch_size=18,
        pad=2,
    )
    assert windows == [(3, 11), (38, 42)]

    # 超大密集区按 batch_size 切片
    dense = sh.build_structure_windows(
        list(range(1, 31)),
        first_i=1,
        last_i=30,
        batch_size=10,
        pad=2,
    )
    assert all((e - s + 1) <= 10 for s, e in dense)
    assert dense[0][0] == 1 and dense[-1][1] == 30


# --------------------------------------------------------------------------- /api/ai/structure/check 路由


pytest.importorskip("fastapi")
from fastapi.testclient import TestClient  # noqa: E402
from server.app import create_app  # noqa: E402
from server.config import ServerConfig  # noqa: E402

TOKEN = "struct-check-token"
AUTH = {"Authorization": f"Bearer {TOKEN}", "X-Kikusub-Actor": "cli"}


def test_route_structure_check_scoped_and_zero_text_leak(tmp_path: Path):
    app = create_app(ServerConfig(token=TOKEN, output_dir=tmp_path))
    client = TestClient(app)
    media = tmp_path / "ep.mp4"
    media.write_bytes(b"v")
    mid = client.post("/api/media", headers=AUTH, json={"path": str(media)}).json()["id"]
    client.post("/api/session/bind", headers=AUTH, json={"media_id": mid})
    client.post(
        "/api/cues",
        headers=AUTH,
        json={
            "cues": [
                {"start": 0.0, "end": 1.5, "text": "SECRET_CH1_OK"},
                {"start": 2.0, "end": 3.5, "text": "SECRET_CH2_の"},
                {"start": 3.5, "end": 4.2, "text": "音"},
                {"start": 6.0, "end": 6.1, "text": "SECRET_SLIVER"},
            ]
        },
    )
    client.post("/api/session/mode", headers=AUTH, json={"mode": "sensitive", "remember": False})

    res = client.get("/api/ai/structure/check?from_index=2&to_index=4", headers=AUTH)
    assert res.status_code == 200, res.text
    assert "SECRET_" not in res.text
    data = res.json()
    assert data["range"] == {"from": 2, "to": 4}
    assert data["total_cues"] == 3
    assert data["counts"]["zero_gap_fragment"] == 1
    assert data["counts"]["sliver_cue"] == 1
    assert data["suspect_indices"] == [2, 3, 4]


def test_cli_structure_check_and_local_llm_structure_parsers():
    from tools.kikusub import kikusub as cli

    parser = cli.build_parser()
    ns_check = parser.parse_args(["structure-check", "--chapter", "章节三", "--json"])
    assert ns_check.func is cli.cmd_structure_check
    assert ns_check.chapter == "章节三"
    assert ns_check.json is True

    ns_struct = parser.parse_args(
        ["local-llm", "structure", "--chapter", "章节三", "--context", "4096", "--apply", "--json"]
    )
    assert ns_struct.func is cli.cmd_local_llm
    assert ns_struct.local_llm_action == "structure"
    assert ns_struct.chapter == "章节三"
    assert ns_struct.context == 4096
    assert ns_struct.apply is True

    class _StubClient:
        def __init__(self):
            self.calls = []

        def get(self, path, timeout=30):
            self.calls.append(("GET", path))
            return {
                "range": {"from": 1, "to": 3},
                "total_cues": 3,
                "issue_count": 0,
                "counts": {"zero_gap_fragment": 0, "adjacent_dup": 0, "sliver_cue": 0},
                "issues": [],
                "suspect_indices": [],
                "windows": [],
            }

        def post(self, path, body, timeout=30):
            self.calls.append(("POST", path, body))
            return {
                "kind": "structure",
                "range": {"from": 1, "to": 3},
                "skipped": True,
                "reason": "no_structure_issues",
            }

    stub = _StubClient()
    res_check = cli.cmd_structure_check(stub, ns_check)
    assert res_check["issue_count"] == 0
    assert stub.calls[0][0] == "GET" and "/api/ai/structure/check?" in stub.calls[0][1]

    res_struct = cli.cmd_local_llm(stub, ns_struct)
    assert res_struct["skipped"] is True
    assert stub.calls[1][0] == "POST" and stub.calls[1][1] == "/api/ai/local-batch"
    assert stub.calls[1][2]["kind"] == "structure"
    assert stub.calls[1][2]["context"] == 4096
    assert stub.calls[1][2]["auto_apply"] is True
