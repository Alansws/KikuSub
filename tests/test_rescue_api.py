"""音频急救的**接口契约**测试（P4）：`dry_run + audio_rescue` 与「采纳」写入。

三条是方案 §8 里标「必须」的：

1. **候选不写会话**：`dry_run + audio_rescue` 之后 `review_cues` 与 `history` 长度不变；
2. **勾了必然执行**：原结果非空时急救仍然被调用（旧兜底链不会这样）；
3. **采纳写入一步历史**：采纳后 `history` +1，且撤销能完整复原。

多句选区与单声道源也在这一份里（它们都是「接口给的形状」问题）。
"""

from __future__ import annotations

import shutil
import subprocess
from pathlib import Path

import pytest

pytest.importorskip("fastapi")
pytest.importorskip("torch")

pytestmark = pytest.mark.integration

from fastapi.testclient import TestClient  # noqa: E402

from core import rescue as rescue_mod  # noqa: E402
from core.rescue import store  # noqa: E402
from core.subtitles import SubtitleCue  # noqa: E402
from server.app import create_app  # noqa: E402
from server.config import ServerConfig  # noqa: E402
from server.jobs import JobManager  # noqa: E402

TOKEN = "rescue-token"
AUTH = {"Authorization": f"Bearer {TOKEN}"}
# 依次给三条候选轨的文本：L 抓到新句、R 差不多、M_lvl 更差、M 最差。
TRACK_TEXTS = ["イッたばっかりなのに", "イッたばかりなのに", "いったばかりなのに", "はぁ"]


def _ffmpeg_available() -> bool:
    from core.paths import ffmpeg_bin

    try:
        subprocess.run([ffmpeg_bin(), "-version"], capture_output=True, check=True)
        return True
    except Exception:  # noqa: BLE001
        return False


class _Runner:
    """替身：真的走 `core.rescue.run_rescue`（只是把引擎换成不加载权重的替身）。

    为什么不让替身直接返回一个假 rescue：那样测不到「pipeline 分支真的被走到」，
    而这正是「勾了必然执行」这条要求的本体。
    """

    def __init__(self) -> None:
        self.calls = 0
        self.rescue_calls = 0
        self.last_request = None

    def __call__(self, request, *, on_progress, cancel_event, output_dir, engine=None):
        from core.pipeline import TranscribeResult

        self.calls += 1
        self.last_request = request
        on_progress(0.1, "正在识别…")
        original = [SubtitleCue(1.0, 2.0, "御影なのに、まとまらに")]
        rescue = None
        if getattr(request, "audio_rescue", False):
            self.rescue_calls += 1
            fake = _FakeWindowEngine(list(TRACK_TEXTS))
            rescue = rescue_mod.run_rescue(
                request.media_path,
                float(request.start_s),
                float(request.end_s or request.start_s + 1.0),
                fake,
                None,
                cues=list(request.rescue_cues or []) or [SubtitleCue(1.0, 2.0, "御影なのに…")],
            )
        out = Path(output_dir) / "episode.srt"
        out.parent.mkdir(parents=True, exist_ok=True)
        from core.subtitles import cues_to_srt

        out.write_text(cues_to_srt(original), encoding="utf-8")
        return TranscribeResult(
            cues=list(original),
            out_path=out,
            out_filename=out.name,
            elapsed=0.2,
            char_count=sum(len(c.text) for c in original),
            interrupted=False,
            report_text="报告",
            audit_payload="{}",
            pending_qa=0,
            status_summary="✅ 转写完成",
            final_progress="✅ 转录完成！",
            preview="",
            table=[[i + 1, "", "", c.text] for i, c in enumerate(original)],
            rescue=rescue,
        )


class _FakeWindowEngine:
    def __init__(self, texts: list[str]) -> None:
        self.last_interrupted = False
        self._texts = list(texts)

    def transcribe_window(self, audio, *, config=None, **kwargs):
        return self._texts.pop(0) if self._texts else "候補"


@pytest.fixture()
def rescue_root(tmp_path: Path, monkeypatch):
    from core import paths

    monkeypatch.setattr(paths, "OUTPUT_DIR", tmp_path, raising=False)
    return tmp_path


@pytest.fixture()
def media(tmp_path: Path) -> Path:
    """2.5 秒 44.1k 立体声：左 440Hz、右 880Hz 低 18dB。"""
    path = tmp_path / "clip.m4a"
    subprocess.run(
        [
            "ffmpeg", "-hide_banner", "-loglevel", "error", "-y",
            "-f", "lavfi", "-i", "sine=frequency=440:sample_rate=44100:duration=3",
            "-f", "lavfi", "-i", "sine=frequency=880:sample_rate=44100:duration=3",
            "-filter_complex",
            "[1:a]volume=0.12[right];[0:a][right]amerge=inputs=2[a]",
            "-map", "[a]", "-ac", "2", "-c:a", "aac", str(path),
        ],
        check=True,
    )
    return path


@pytest.fixture()
def client(tmp_path: Path, rescue_root):
    config = ServerConfig(
        token=TOKEN,
        output_dir=tmp_path,
        settings_path=tmp_path / "settings.json",
        tts_model_dir=tmp_path / "tts",
    )
    app = create_app(config)
    app.state.jobs = JobManager(tmp_path, runner=_Runner())
    with TestClient(app) as test_client:
        yield test_client


def _bind(client: TestClient, media: Path) -> str:
    res = client.post("/api/media", headers=AUTH, json={"path": str(media)})
    assert res.status_code == 200, res.text
    media_id = res.json()["id"]
    res = client.post("/api/session/bind", headers=AUTH, json={"media_id": media_id})
    assert res.status_code == 200, res.text
    return media_id


def _seed_cues(client: TestClient) -> None:
    """灌三条现有稿：选区会覆盖中间那句。"""
    res = client.post(
        "/api/cues",
        headers=AUTH,
        json={
            "cues": [
                {"start": 0.0, "end": 0.8, "text": "前一句"},
                {"start": 1.0, "end": 2.0, "text": "御影なのに、まとまらに"},
                {"start": 2.2, "end": 2.9, "text": "後一句"},
            ],
            "label": "种子",
        },
    )
    assert res.status_code == 200, res.text


def _wait(client: TestClient, job_id: str) -> dict:
    import time

    for _ in range(200):
        res = client.get(f"/api/jobs/{job_id}", headers=AUTH)
        assert res.status_code == 200, res.text
        snapshot = res.json()
        if snapshot["status"] in {"done", "error", "cancelled"}:
            return snapshot
        time.sleep(0.02)
    raise AssertionError("任务没有在 4 秒内结束")


def _run_rescue_job(client: TestClient, media_id: str, start=1.0, end=2.0) -> dict:
    res = client.post(
        "/api/jobs",
        headers=AUTH,
        json={
            "media_id": media_id,
            "engine": "whisper",
            "apply": "dry_run",
            "audio_rescue": True,
            "start": start,
            "end": end,
        },
    )
    assert res.status_code == 201, res.text
    return _wait(client, res.json()["id"])


# ---------------------------------------------------------------------------
# 请求层校验
# ---------------------------------------------------------------------------


def test_rescue_requires_dry_run(client, media):
    media_id = _bind(client, media)
    res = client.post(
        "/api/jobs",
        headers=AUTH,
        json={
            "media_id": media_id,
            "engine": "whisper",
            "apply": "replace_range",
            "audio_rescue": True,
            "start": 1.0,
            "end": 2.0,
        },
    )
    assert res.status_code == 422
    assert "只生成候选" in res.json()["detail"]


def test_rescue_rejects_full_media(client, media):
    """整片没有起点：急救不生效，但也不该报错——请求本身是合法的 dry_run？不。

    方案 §2.1：整片即使误传也「直接忽略」。但 `apply=dry_run` 本身要求起点
    （见 create_job 的既有校验），所以这里应当 422 且报的是「需要填写起始时间」。
    """
    media_id = _bind(client, media)
    res = client.post(
        "/api/jobs",
        headers=AUTH,
        json={"media_id": media_id, "engine": "whisper", "apply": "dry_run", "audio_rescue": True},
    )
    assert res.status_code == 422


# ---------------------------------------------------------------------------
# 阶段 A：候选生成，会话零改动
# ---------------------------------------------------------------------------


@pytest.mark.needs_ffmpeg
@pytest.mark.skipif(not _ffmpeg_available(), reason="需要 ffmpeg")
def test_rescue_returns_candidates_and_never_touches_session(client, media):
    media_id = _bind(client, media)
    _seed_cues(client)
    before = client.get("/api/cues", headers=AUTH).json()
    before_history = client.get("/api/cues/history", headers=AUTH).json()

    snapshot = _run_rescue_job(client, media_id)
    assert snapshot["status"] == "done", snapshot

    result = snapshot["result"]
    rescue = result["rescue"]
    assert rescue["kind"] == "audio_rescue"
    assert [c["id"] for c in rescue["candidates"]] == ["L", "R", "M_lvl", "M"]
    for candidate in rescue["candidates"]:
        assert candidate["audio_url"].startswith("/media/rescue/")
        assert candidate["recipe"]
    assert rescue["baseline"]["audio_url"].startswith("/media/rescue/")
    assert rescue["baseline"]["text"] == "御影なのに、まとまらに"

    after = client.get("/api/cues", headers=AUTH).json()
    after_history = client.get("/api/cues/history", headers=AUTH).json()
    assert after["cues"] == before["cues"]
    assert len(after_history["items"]) == len(before_history["items"])


@pytest.mark.needs_ffmpeg
@pytest.mark.skipif(not _ffmpeg_available(), reason="需要 ffmpeg")
def test_rescue_runs_even_when_original_result_is_non_empty(client, media):
    """勾了必然执行：原结果非空也照样进急救分支（旧兜底链不会这样）。"""
    media_id = _bind(client, media)
    snapshot = _run_rescue_job(client, media_id)
    result = snapshot["result"]
    # 替身原声轨确实转出了字
    assert result["cue_count"] >= 1
    assert result["cues"][0]["text"]
    # 但急救仍然跑过（rescue 段存在，且四条候选都有）
    assert "rescue" in result
    assert len(result["rescue"]["candidates"]) == 4


@pytest.mark.needs_ffmpeg
@pytest.mark.skipif(not _ffmpeg_available(), reason="需要 ffmpeg")
def test_candidate_audio_is_playable(client, media):
    media_id = _bind(client, media)
    snapshot = _run_rescue_job(client, media_id)
    url = snapshot["result"]["rescue"]["candidates"][0]["audio_url"]
    res = client.get(f"{url}?token={TOKEN}")
    assert res.status_code == 200
    assert res.content[:4] == b"RIFF"
    assert len(res.content) > 44


# ---------------------------------------------------------------------------
# 阶段 B：采纳写入，一步历史
# ---------------------------------------------------------------------------


@pytest.mark.needs_ffmpeg
@pytest.mark.skipif(not _ffmpeg_available(), reason="需要 ffmpeg")
def test_adopt_writes_one_history_step_and_is_undoable(client, media):
    media_id = _bind(client, media)
    _seed_cues(client)
    before = client.get("/api/cues", headers=AUTH).json()
    before_history = len(client.get("/api/cues/history", headers=AUTH).json()["items"])

    snapshot = _run_rescue_job(client, media_id)
    best = snapshot["result"]["rescue"]["candidates"][0]

    res = client.post(
        "/api/cues/apply-range",
        headers=AUTH,
        json={"start": 1.0, "end": 2.0, "cues": best["cues"], "label": "音频急救：采纳 A"},
    )
    assert res.status_code == 200, res.text
    payload = res.json()
    assert payload["applied"] == "apply_range"
    assert payload["label"] == "音频急救：采纳 A"
    assert payload["inserted"] == len(best["cues"])

    # 一步历史
    history = client.get("/api/cues/history", headers=AUTH).json()
    assert len(history["items"]) == before_history + 1
    assert history["items"][-1]["label"] == "音频急救：采纳 A"

    cues_after = client.get("/api/cues", headers=AUTH).json()
    assert any("イッたばっかり" in cue["text"] for cue in cues_after["cues"])
    # 区间外两条原样保留
    texts = [cue["text"] for cue in cues_after["cues"]]
    assert "前一句" in texts and "後一句" in texts

    undo = client.post("/api/cues/undo", headers=AUTH)
    assert undo.status_code == 200
    restored = client.get("/api/cues", headers=AUTH).json()
    assert restored["cues"] == before["cues"]


@pytest.mark.needs_ffmpeg
@pytest.mark.skipif(not _ffmpeg_available(), reason="需要 ffmpeg")
def test_adopt_rejects_empty_candidate(client, media):
    _bind(client, media)
    _seed_cues(client)
    res = client.post(
        "/api/cues/apply-range",
        headers=AUTH,
        json={"start": 1.0, "end": 2.0, "cues": [{"start": 1.0, "end": 2.0, "text": "  "}]},
    )
    assert res.status_code == 422
    assert "空字幕" in res.json()["detail"]


def test_adopt_rejects_bad_range(client, media):
    _bind(client, media)
    _seed_cues(client)
    res = client.post(
        "/api/cues/apply-range",
        headers=AUTH,
        json={"start": 2.0, "end": 1.0, "cues": [{"start": 1.0, "end": 2.0, "text": "x"}]},
    )
    assert res.status_code == 422


def test_adopt_requires_existing_cues(client, media):
    _bind(client, media)
    res = client.post(
        "/api/cues/apply-range",
        headers=AUTH,
        json={"start": 1.0, "end": 2.0, "cues": [{"start": 1.0, "end": 2.0, "text": "x"}]},
    )
    assert res.status_code == 409


@pytest.mark.needs_ffmpeg
@pytest.mark.skipif(not _ffmpeg_available(), reason="需要 ffmpeg")
def test_multi_sentence_selection_adopts_all_and_stays_in_bounds(client, media):
    """选区覆盖 3 句时，候选给 3 条、采纳写入 3 条且不越界。"""
    media_id = _bind(client, media)
    _seed_cues(client)
    snapshot = _run_rescue_job(client, media_id, start=0.0, end=3.0)
    best = snapshot["result"]["rescue"]["candidates"][0]
    assert len(best["cues"]) == 3, best

    res = client.post(
        "/api/cues/apply-range",
        headers=AUTH,
        json={"start": 0.0, "end": 3.0, "cues": best["cues"]},
    )
    assert res.status_code == 200, res.text
    rows = client.get("/api/cues", headers=AUTH).json()["cues"]
    assert len(rows) == 3
    # 时间不得越出选区
    for row in rows:
        assert row["start"] >= 0.0
        assert row["end"] <= 3.0 + 1e-6


@pytest.mark.needs_ffmpeg
@pytest.mark.skipif(not _ffmpeg_available(), reason="需要 ffmpeg")
def test_mono_source_yields_two_candidates(tmp_path, client):
    mono = tmp_path / "mono.wav"
    subprocess.run(
        [
            "ffmpeg", "-hide_banner", "-loglevel", "error", "-y",
            "-f", "lavfi", "-i", "sine=frequency=300:sample_rate=44100:duration=3",
            "-ac", "1", "-c:a", "pcm_s16le", str(mono),
        ],
        check=True,
    )
    media_id = _bind(client, mono)
    _seed_cues(client)
    snapshot = _run_rescue_job(client, media_id)
    ids = [c["id"] for c in snapshot["result"]["rescue"]["candidates"]]
    assert ids == ["M_lvl", "M"]


def test_rescue_files_preserved_on_media_change(client, media, tmp_path: Path):
    """工程中心化模式下切换媒体不再误清全局 rescue/ 切片。"""
    _bind(client, media)
    store.write_wav(media, 0.0, 1.0, "L", __import__("numpy").zeros(1600, dtype="float32"), 16000)
    assert any(store.rescue_dir().iterdir())
    other = tmp_path / "other.m4a"
    shutil.copyfile(media, other)
    res = client.post("/api/media", headers=AUTH, json={"path": str(other)})
    assert res.status_code == 200
    res = client.post("/api/session/bind", headers=AUTH, json={"media_id": res.json()["id"]})
    assert res.status_code == 200
    assert list(store.rescue_dir().glob("*.wav"))


# ---------------------------------------------------------------------------
# 并行分章期只读探测路由（/api/rescue/probe & /api/retry/probe）
# ---------------------------------------------------------------------------


def _seed_two_chapters(client: TestClient) -> None:
    r = client.post(
        "/api/chapters",
        headers=AUTH,
        json={
            "marks": [
                {"id": "ch-p1", "start": 0.0, "end": 1.5, "title": "P1"},
                {"id": "ch-p2", "start": 1.5, "end": 3.0, "title": "P2"},
            ]
        },
    )
    assert r.status_code == 200, r.text


@pytest.mark.needs_ffmpeg
@pytest.mark.skipif(not _ffmpeg_available(), reason="需要 ffmpeg")
def test_parallel_readonly_probes_do_not_touch_session_or_block_claim(client, media):
    media_id = _bind(client, media)
    _seed_cues(client)
    _seed_two_chapters(client)

    r_claim = client.post("/api/chapters/claim", headers=AUTH, json={"chapter": "P1"})
    assert r_claim.status_code == 200, r_claim.text
    lease_p1 = r_claim.json()["lease_id"]

    before_cues = client.get("/api/cues", headers={**AUTH, "X-KikuSub-Lease": lease_p1}).json()["cues"]
    session = client.app.state.sessions.get("default")
    before_media_id = session.media_id
    before_history = len(session.history)

    # 1. /api/rescue/probe 在并行期返回 202 且不改会话
    r_rp = client.post(
        "/api/rescue/probe",
        headers={**AUTH, "X-KikuSub-Lease": lease_p1},
        json={"media_id": media_id, "engine": "whisper", "start": 1.0, "end": 2.0},
    )
    assert r_rp.status_code == 202, r_rp.text
    snap_rp = _wait(client, r_rp.json()["id"])
    assert snap_rp["status"] == "done", snap_rp
    assert len(snap_rp["result"]["rescue"]["candidates"]) >= 2

    # 2. /api/retry/probe（含 separate_vocals + short_clip_fallback）在并行期返回 202 且不改会话
    r_tp = client.post(
        "/api/retry/probe",
        headers={**AUTH, "X-KikuSub-Lease": lease_p1},
        json={
            "media_id": media_id,
            "engine": "whisper",
            "start": 1.0,
            "end": 2.0,
            "separate_vocals": True,
            "separate_mode": "to_asr",
            "short_clip_fallback": True,
        },
    )
    assert r_tp.status_code == 202, r_tp.text
    snap_tp = _wait(client, r_tp.json()["id"])
    assert snap_tp["status"] == "done", snap_tp

    assert session.media_id == before_media_id
    assert len(session.history) == before_history
    after_cues = client.get("/api/cues", headers={**AUTH, "X-KikuSub-Lease": lease_p1}).json()["cues"]
    assert after_cues == before_cues

    # 3. 模拟一个活跃的 read_only 探测任务，不应阻塞 P2 认领租约
    class _FakeActiveJob:
        project_id = session.project_id
        read_only = True

    orig_active = client.app.state.jobs.active_jobs
    client.app.state.jobs.active_jobs = lambda: [_FakeActiveJob()]
    try:
        r_claim_p2 = client.post("/api/chapters/claim", headers=AUTH, json={"chapter": "P2"})
        assert r_claim_p2.status_code == 200, r_claim_p2.text
    finally:
        client.app.state.jobs.active_jobs = orig_active


def test_parallel_readonly_probes_reject_invalid_inputs_with_422(client, media):
    media_id = _bind(client, media)
    # end <= start
    assert (
        client.post(
            "/api/rescue/probe",
            headers=AUTH,
            json={"media_id": media_id, "engine": "whisper", "start": 2.0, "end": 1.0},
        ).status_code
        == 422
    )
    # 未知 engine
    assert (
        client.post(
            "/api/rescue/probe",
            headers=AUTH,
            json={"media_id": media_id, "engine": "no_such_engine", "start": 0.0, "end": 1.0},
        ).status_code
        == 422
    )
    assert (
        client.post(
            "/api/retry/probe",
            headers=AUTH,
            json={"media_id": media_id, "engine": "no_such_engine", "start": 0.0, "end": 1.0},
        ).status_code
        == 422
    )
    # 非法 separate_mode
    assert (
        client.post(
            "/api/retry/probe",
            headers=AUTH,
            json={
                "media_id": media_id,
                "engine": "whisper",
                "start": 0.0,
                "end": 1.0,
                "separate_mode": "invalid_mode",
            },
        ).status_code
        == 422
    )
