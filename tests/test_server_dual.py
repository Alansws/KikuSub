"""双引擎顺序协同的 job 编排：主稿、第二列、ensemble 升级、B 取消保留 A。"""

from __future__ import annotations

import time
from pathlib import Path

import pytest

pytest.importorskip("fastapi")
pytest.importorskip("torch")

pytestmark = pytest.mark.integration

from fastapi.testclient import TestClient  # noqa: E402

from core import audit  # noqa: E402
from core.pipeline import TranscribeResult  # noqa: E402
from core.subtitles import SubtitleCue  # noqa: E402
from server.app import create_app  # noqa: E402
from server.config import ServerConfig  # noqa: E402
from server.jobs import JobManager  # noqa: E402

TOKEN = "dual-token"
AUTH = {"Authorization": f"Bearer {TOKEN}"}
MEDIA = "episode.mkv"


def _result(tmp_path: Path, cues: list[SubtitleCue], payload: str, *, interrupted=False):
    out = tmp_path / f"out-{time.time_ns()}.srt"
    out.write_text("1\n00:00:00,000 --> 00:00:01,000\nテスト\n", encoding="utf-8")
    return TranscribeResult(
        cues=cues,
        out_path=out,
        out_filename=out.name,
        elapsed=1.0,
        char_count=3,
        interrupted=interrupted,
        report_text="报告",
        audit_payload=payload,
        pending_qa=0,
        status_summary="ok",
        final_progress="ok",
        preview="",
        table=[],
    )


class _DualRunner:
    def __init__(
        self,
        tmp_path: Path,
        *,
        cancel_secondary: bool = False,
        fail_secondary: bool = False,
    ) -> None:
        self.tmp_path = tmp_path
        self.cancel_secondary = cancel_secondary
        self.fail_secondary = fail_secondary
        self.calls: list[str] = []
        self.requests: list[object] = []

    def __call__(self, request, *, on_progress, cancel_event, output_dir):
        self.calls.append(request.engine_key)
        self.requests.append(request)
        on_progress(0.5, "半程")
        if request.engine_key == "qwen":
            a_cue = SubtitleCue(0.0, 1.0, "主稿の台詞")
            items = audit.build_audit_items(
                [{"start": 2.0, "end": 3.0, "dur": 1.0, "reason": "empty-after-retry", "peak": 0.4}],
                {},
                [a_cue],
            )
            payload = audit.make_audit_payload(
                MEDIA, items, {}, 1, engine="qwen", phase="done"
            )
            return _result(self.tmp_path, [a_cue], payload)
        if self.fail_secondary:
            raise RuntimeError("副引擎加载失败")
        if self.cancel_secondary:
            cancel_event.cancel()
            return _result(
                self.tmp_path,
                [SubtitleCue(2.0, 3.2, "副稿だけの台詞")],
                "{}",
                interrupted=True,
            )
        return _result(
            self.tmp_path,
            [SubtitleCue(2.0, 3.2, "副稿だけの台詞")],
            "{}",
        )


@pytest.fixture()
def make_client(tmp_path: Path):
    def _factory(runner) -> TestClient:
        app = create_app(ServerConfig(token=TOKEN, output_dir=tmp_path))
        app.state.jobs = JobManager(tmp_path, runner=runner)
        return TestClient(app)

    return _factory


def _import_media(client: TestClient, tmp_path: Path) -> str:
    media = tmp_path / MEDIA
    media.write_bytes(b"x")
    resp = client.post("/api/media", headers=AUTH, json={"path": str(media)})
    assert resp.status_code == 200, resp.text
    return resp.json()["id"]


def _wait(client: TestClient, job_id: str, timeout: float = 10.0) -> dict:
    deadline = time.time() + timeout
    while time.time() < deadline:
        snapshot = client.get(f"/api/jobs/{job_id}", headers=AUTH).json()
        if snapshot["status"] in {"done", "error", "cancelled"}:
            return snapshot
        time.sleep(0.02)
    raise AssertionError("job did not finish")


def _start_dual(client: TestClient, media_id: str, **extra) -> dict:
    payload = {
        "media_id": media_id,
        "kind": "dual",
        "engine": "qwen",
        "secondary_engine": "whisper",
        "apply": "replace",
        **extra,
    }
    resp = client.post("/api/jobs", headers=AUTH, json=payload)
    assert resp.status_code == 201, resp.text
    return resp.json()


def test_dual_writes_main_alt_and_ensemble(make_client, tmp_path):
    runner = _DualRunner(tmp_path)
    client = make_client(runner)
    media_id = _import_media(client, tmp_path)

    job = _start_dual(client, media_id)
    snapshot = _wait(client, job["id"])
    assert snapshot["status"] == "done", snapshot
    assert runner.calls == ["qwen", "whisper"]
    result = snapshot["result"]
    assert result["dual"] is True
    assert result["primary_engine"] == "qwen"
    assert result["secondary_engine"] == "whisper"
    assert result["primary_cues"] == 1
    assert result["secondary_cues"] == 1
    assert result["ensemble_count"] == 1
    assert "新增 1 条补漏建议" in result["summary"]

    main = client.get("/api/cues", headers=AUTH).json()
    assert [cue["text"] for cue in main["cues"]] == ["主稿の台詞"]

    alt = client.get("/api/alt-review", headers=AUTH).json()
    assert alt["engine"] == "whisper"
    assert [cue["text"] for cue in alt["cues"]] == ["副稿だけの台詞"]

    report = client.get(f"/api/report?job_id={job['id']}", headers=AUTH).json()
    dual = next(section for section in report["sections"] if section["id"] == "dual")
    assert dual["headline"].startswith("主稿 1 条 / 第二列 1 条")
    assert [row["text"] for row in dual["items"]] == ["副稿だけの台詞"]
    assert report["quality"]["ensemble"] == 1

    qa = client.get("/api/qa", headers=AUTH).json()
    kinds = [item["kind"] for item in qa["items"]]
    assert kinds == ["ensemble"]
    assert qa["items"][0]["text"] == "副稿だけの台詞"
    assert qa["counts"]["by_kind"]["ensemble"] == 1
    assert "missed" not in kinds


def test_dual_secondary_cancel_keeps_main_and_skips_alt(make_client, tmp_path):
    runner = _DualRunner(tmp_path, cancel_secondary=True)
    client = make_client(runner)
    media_id = _import_media(client, tmp_path)

    job = _start_dual(client, media_id)
    snapshot = _wait(client, job["id"])
    assert snapshot["status"] == "done", snapshot
    assert snapshot["result"]["secondary_cancelled"] is True
    assert "主稿已完整保留" in snapshot["result"]["summary"]

    main = client.get("/api/cues", headers=AUTH).json()
    assert [cue["text"] for cue in main["cues"]] == ["主稿の台詞"]
    alt = client.get("/api/alt-review", headers=AUTH).json()
    assert alt.get("exists") is False or alt.get("cues") == []


def test_dual_rejects_low_memory(make_client, tmp_path, monkeypatch):
    from core import memory

    monkeypatch.setattr(memory, "dual_memory_error", lambda: "内存不足，请只跑主引擎")
    client = make_client(_DualRunner(tmp_path))
    media_id = _import_media(client, tmp_path)
    resp = client.post(
        "/api/jobs",
        headers=AUTH,
        json={
            "media_id": media_id,
            "kind": "dual",
            "engine": "qwen",
            "secondary_engine": "whisper",
        },
    )
    assert resp.status_code == 422
    assert "内存不足" in resp.text


def test_dual_rejects_same_engine_and_append(make_client, tmp_path):
    client = make_client(_DualRunner(tmp_path))
    media_id = _import_media(client, tmp_path)
    same = client.post(
        "/api/jobs",
        headers=AUTH,
        json={
            "media_id": media_id,
            "kind": "dual",
            "engine": "qwen",
            "secondary_engine": "qwen",
        },
    )
    assert same.status_code == 422
    appended = client.post(
        "/api/jobs",
        headers=AUTH,
        json={
            "media_id": media_id,
            "kind": "dual",
            "engine": "qwen",
            "secondary_engine": "whisper",
            "apply": "append",
        },
    )
    assert appended.status_code == 422


def test_dual_secondary_failure_keeps_main(make_client, tmp_path):
    runner = _DualRunner(tmp_path, fail_secondary=True)
    client = make_client(runner)
    media_id = _import_media(client, tmp_path)

    job = _start_dual(client, media_id)
    snapshot = _wait(client, job["id"])
    assert snapshot["status"] == "done", snapshot
    assert "副引擎加载失败" in snapshot["result"]["secondary_error"]
    assert snapshot["result"]["primary_cues"] == 1

    main = client.get("/api/cues", headers=AUTH).json()
    assert [cue["text"] for cue in main["cues"]] == ["主稿の台詞"]


def test_dual_releases_primary_between_passes(make_client, tmp_path, monkeypatch):
    """Pass A 之后必须真释放主引擎，再启动 Pass B（单槽不等于已让出显存）。"""
    from core import pipeline

    released: list[str] = []
    monkeypatch.setattr(
        pipeline, "release_engine", lambda key, *a, **k: released.append(key)
    )
    runner = _DualRunner(tmp_path)
    client = make_client(runner)
    media_id = _import_media(client, tmp_path)

    job = _start_dual(client, media_id)
    snapshot = _wait(client, job["id"])
    assert snapshot["status"] == "done", snapshot
    assert released == ["qwen"]
    assert runner.calls == ["qwen", "whisper"]


def test_dual_requests_share_range_and_vad_only_separation(make_client, tmp_path):
    """区间 + vad_only 分离的 dual：两个 pass 用同一区间/同一分离档，第二列局部更新。"""
    runner = _DualRunner(tmp_path)
    client = make_client(runner)
    media_id = _import_media(client, tmp_path)

    job = _start_dual(
        client,
        media_id,
        apply="replace_range",
        start=4.0,
        end=9.0,
        separate_vocals=True,
    )
    snapshot = _wait(client, job["id"])
    assert snapshot["status"] == "done", snapshot
    assert len(runner.requests) == 2
    primary, secondary = runner.requests
    for request in (primary, secondary):
        assert request.start_s == 4.0 and request.end_s == 9.0
        assert request.separate_vocals is True
        assert request.separate_mode == "vad_only"
        assert request.alt_review_range is False or request is secondary
    assert secondary.alt_review is True
    assert secondary.alt_review_range is True
    assert secondary.write_audit is False


def test_aligned_b_refs_blocks_grazing_neighbor_overlap():
    """#333 现场：上一句 B 轨仅擦边重叠 0.2s（覆盖率 <0.25 且中点在 A 外）不得渗入当前句参考。"""
    from server.routes_ai_local import _aligned_b_refs

    a_cues = [
        SubtitleCue(8507.0, 8509.192, "私の手まんこで気持ちいいの?"),
        SubtitleCue(8509.192, 8511.662, "気持ちいいの…"),
    ]
    b_cues = [
        # B1 覆盖 A1，且尾部擦进 A2 仅 0.20s（0.20/2.39=8.4% < 25%，中点 8508.2 在 A2 外）
        SubtitleCue(8507.0, 8509.392, "私の手まんこで気持ちいいの?"),
        # B2 中点 8510.5 落在 A2 内 → 正常映射给 A2
        SubtitleCue(8509.8, 8511.2, "気持ちいいの"),
    ]
    refs = _aligned_b_refs(a_cues, b_cues)
    assert refs[1] == "私の手まんこで気持ちいいの?"
    assert refs[2] == "気持ちいいの"
    assert "手まんこ" not in refs[2]

    # B 短句完全落在长 A 句内部（中点落入 A）→ 即使覆盖率相对 A 较小也应保留
    long_a = [SubtitleCue(10.0, 16.0, "長い台詞の前半と後半")]
    short_b = [SubtitleCue(11.0, 11.8, "前半")]
    assert _aligned_b_refs(long_a, short_b) == {1: "前半"}

    # B 覆盖率 >= 0.25（中点在 A 外，但覆盖 A 的 40%）→ 允许拼入
    short_a = [SubtitleCue(10.0, 11.0, "短い")]
    wide_b = [SubtitleCue(9.0, 10.4, "広い参考")]
    assert _aligned_b_refs(short_a, wide_b) == {1: "広い参考"}


def test_cli_diff_low_sim_skips_kana_only_by_default():
    """kikusub diff --low-sim 默认跳过 kana_only 行，--include-kana-only 时包含。"""
    import argparse
    from tools.kikusub import kikusub as cli

    review = {
        "exists": True,
        "engine": "whisper",
        "scope": None,
        "stats": {"diff": 2, "only_a": 0, "only_b": 0, "kana_only": 1},
        "rows": [
            {
                "kind": "diff",
                "a_indices": [0],
                "b_indices": [0],
                "a_text": "シコシコシコシコ…",
                "b_text": "しこしこ、しこしこ…",
                "start": 1.0,
                "end": 3.0,
                "ratio": 1.0,
                "kana_only": True,
            },
            {
                "kind": "diff",
                "a_indices": [1],
                "b_indices": [1],
                "a_text": "しかしか",
                "b_text": "しゅこしゅこ",
                "start": 4.0,
                "end": 6.0,
                "ratio": 0.4,
            },
        ],
    }

    class _StubClient:
        def is_sensitive(self):
            return False

        def get(self, path, timeout=60):
            return review

    def _make_args(**extra):
        defaults = {
            "strict_punct": False,
            "scope": "auto",
            "chapter": "",
            "from_time": None,
            "to_time": None,
            "all_scopes": False,
            "start": 1,
            "end": 0,
            "only_a": False,
            "only_b": False,
            "all": False,
            "low_sim": 0.7,
            "include_kana_only": False,
            "limit": 0,
            "json": True,
        }
        defaults.update(extra)
        return argparse.Namespace(**defaults)

    res_default = cli.cmd_diff(_StubClient(), _make_args(low_sim=0.7))
    assert [it["a_index"] for it in res_default["items"]] == [2]

    # 即使 --low-sim 1.0，默认依然跳过 kana_only
    res_one = cli.cmd_diff(_StubClient(), _make_args(low_sim=1.0))
    assert [it["a_index"] for it in res_one["items"]] == [2]

    # 传 --include-kana-only 时包含 kana_only 项
    res_inc = cli.cmd_diff(_StubClient(), _make_args(low_sim=0.7, include_kana_only=True))
    assert sorted(it["a_index"] for it in res_inc["items"]) == [1, 2]
    kana_item = next(it for it in res_inc["items"] if it["a_index"] == 1)
    assert kana_item["kana_only"] is True
