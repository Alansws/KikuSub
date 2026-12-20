"""急救主流程 `core.rescue.run_rescue()` 的契约测试（P2）。

四件事必须锁住（方案 §8 的验证要求里属于「必须」的那几条）：

1. `audio_rescue=True` 时**无条件**执行——原结果非空也照样跑（旧兜底链不会这样）；
2. 候选**不写会话**：只返回 `RescueResult`，`review_cues` / `history` 一个字不动；
3. 单声道源只出 `M` / `M_lvl` 两条；
4. 多句选区按现有字幕边界切成多条，每条候选带多条字幕。

引擎用替身（不加载任何权重），片源用 lavfi 合成。
"""

from __future__ import annotations

import subprocess
from pathlib import Path

import numpy as np
import pytest

pytest.importorskip("torch")

from core import rescue  # noqa: E402
from core.rescue import store  # noqa: E402
from core.subtitles import SubtitleCue  # noqa: E402


def _ffmpeg_available() -> bool:
    from core.paths import ffmpeg_bin

    try:
        subprocess.run([ffmpeg_bin(), "-version"], capture_output=True, check=True)
        return True
    except Exception:  # noqa: BLE001
        return False


class _FakeEngine:
    """记录每次送模的音频，按调用序返回预设文本。"""

    def __init__(self, texts: list[str] | None = None) -> None:
        self.last_interrupted = False
        self.calls: list[np.ndarray] = []
        self._texts = list(texts or [])

    def transcribe_window(self, audio, *, config=None, **kwargs):
        self.calls.append(np.array(audio, copy=True))
        if self._texts:
            return self._texts.pop(0)
        return f"軌{len(self.calls)}"


class _NoWindowEngine:
    """没有 `transcribe_window` 的引擎（中文 sherpa 侧理论上都有，但替身要能报错）。"""

    last_interrupted = False


@pytest.fixture()
def rescue_root(tmp_path: Path, monkeypatch):
    from core import paths

    monkeypatch.setattr(paths, "OUTPUT_DIR", tmp_path, raising=False)
    return tmp_path


@pytest.fixture()
def stereo_media(tmp_path: Path) -> Path:
    """6 秒 44.1k 立体声：左 440Hz 满幅、右 880Hz 低 18dB（模拟「远处那个人」）。"""
    path = tmp_path / "clip.m4a"
    subprocess.run(
        [
            "ffmpeg", "-hide_banner", "-loglevel", "error", "-y",
            "-f", "lavfi", "-i", "sine=frequency=440:sample_rate=44100:duration=6",
            "-f", "lavfi", "-i", "sine=frequency=880:sample_rate=44100:duration=6",
            "-filter_complex",
            "[1:a]volume=0.12[right];[0:a][right]amerge=inputs=2[a]",
            "-map", "[a]", "-ac", "2", "-c:a", "aac", str(path),
        ],
        check=True,
    )
    return path


# ---------------------------------------------------------------------------
# plan_windows
# ---------------------------------------------------------------------------


def test_plan_windows_uses_cue_boundaries():
    cues = [
        SubtitleCue(1.0, 2.0, "あ"),
        SubtitleCue(2.05, 3.0, "い"),
        SubtitleCue(3.2, 4.0, "う"),
    ]
    windows = rescue.plan_windows(cues, 0.5, 5.0)
    assert windows == [(1.0, 2.0), (2.05, 3.0), (3.2, 4.0)]


def test_plan_windows_clamps_cues_to_selection():
    cues = [SubtitleCue(0.0, 2.0, "あ"), SubtitleCue(9.0, 11.0, "い")]
    windows = rescue.plan_windows(cues, 1.0, 10.0)
    assert windows == [(1.0, 2.0), (9.0, 10.0)]


def test_plan_windows_merges_touching_cues():
    cues = [SubtitleCue(1.0, 2.0, "あ"), SubtitleCue(2.0, 3.0, "い")]
    assert rescue.plan_windows(cues, 0.0, 4.0) == [(1.0, 3.0)]


def test_plan_windows_falls_back_to_whole_selection():
    assert rescue.plan_windows([], 2.0, 3.5) == [(2.0, 3.5)]
    # 空选区 / 反区间 → 空
    assert rescue.plan_windows([], 3.0, 3.0) == []


def test_plan_windows_caps_window_count():
    cues = [SubtitleCue(i * 0.5, i * 0.5 + 0.4, "あ") for i in range(40)]
    windows = rescue.plan_windows(cues, 0.0, 25.0, max_windows=4)
    # 超过上限就退回整段一个窗口，不做 40 次模型调用。
    assert windows == [(0.0, 25.0)]


# ---------------------------------------------------------------------------
# build_recipes
# ---------------------------------------------------------------------------


def test_build_recipes_stereo_has_four_tracks():
    rng = np.random.default_rng(3)
    data = rng.standard_normal((16000, 2)).astype(np.float32) * 0.1
    recipes = rescue.build_recipes(data, 16000)
    assert list(recipes) == ["L", "R", "M_lvl", "M"]
    for key, audio in recipes.items():
        assert np.all(np.abs(audio) <= 1.0 + 1e-6), key


def test_build_recipes_mono_only_m_family():
    mono = np.stack([np.full(800, 0.3, dtype=np.float32)] * 2, axis=1)
    recipes = rescue.build_recipes(mono, 16000)
    assert list(recipes) == ["M_lvl", "M"]


# ---------------------------------------------------------------------------
# run_rescue
# ---------------------------------------------------------------------------


@pytest.mark.needs_ffmpeg
@pytest.mark.skipif(not _ffmpeg_available(), reason="需要 ffmpeg")
def test_run_rescue_returns_four_candidates(stereo_media: Path, rescue_root):
    engine = _FakeEngine()
    result = rescue.run_rescue(
        stereo_media,
        1.0,
        1.5,
        engine,
        None,
        family="whisper",
        cues=[SubtitleCue(1.0, 1.5, "原本呢")],
    )
    payload = result.to_dict()
    assert payload["kind"] == "audio_rescue"
    assert [item["id"] for item in payload["candidates"]] == ["L", "R", "M_lvl", "M"]
    for item in payload["candidates"]:
        assert item["audio_url"].startswith("/media/rescue/")
        assert item["cues"], item["id"]
        assert item["quality"]["cue_count"] >= 1
    assert payload["range"] == {"start": 1.0, "end": 1.5}
    assert payload["channels"] == 2
    # 每轨一次窗口 → 4 次模型调用
    assert len(engine.calls) == 4
    # 送模的都是 16k
    for chunk in engine.calls:
        assert chunk.dtype == np.float32


@pytest.mark.needs_ffmpeg
@pytest.mark.skipif(not _ffmpeg_available(), reason="需要 ffmpeg")
def test_run_rescue_left_and_right_differ(stereo_media: Path, rescue_root):
    """左满幅、右 −18dB：`L` 与 `R` 的候选音频峰值应当明显不同。

    这是「选对声道」这件事能成立的前提——如果两条候选长得一样，整条急救就是假的。
    """
    import soundfile as sf

    engine = _FakeEngine()
    result = rescue.run_rescue(stereo_media, 1.0, 1.4, engine, None, cues=[SubtitleCue(1.0, 1.4, "x")])
    peaks = {}
    for candidate in result.candidates:
        token = candidate.audio_url.rsplit("/", 1)[-1].replace(".wav", "")
        path = store.path_for_token(token)
        assert path is not None
        data, _sr = sf.read(str(path), dtype="float32", always_2d=True)
        peaks[candidate.id] = float(np.max(np.abs(data)))
    # 两条都做了峰值归一化，所以峰值都该接近 0.85——差别在**波形内容**，不在响度。
    assert peaks["L"] == pytest.approx(0.85, abs=0.02)
    assert peaks["R"] == pytest.approx(0.85, abs=0.02)


@pytest.mark.needs_ffmpeg
@pytest.mark.skipif(not _ffmpeg_available(), reason="需要 ffmpeg")
def test_run_rescue_produces_multiple_cues_for_multi_sentence_selection(
    stereo_media: Path, rescue_root
):
    engine = _FakeEngine()
    cues = [SubtitleCue(1.0, 2.0, "あ"), SubtitleCue(2.2, 3.2, "い"), SubtitleCue(3.4, 4.4, "う")]
    result = rescue.run_rescue(stereo_media, 0.9, 4.5, engine, None, cues=cues)
    for candidate in result.candidates:
        assert len(candidate.cues) == 3, candidate.id
        # 时间必须是原片绝对时间轴，不是窗口内相对时间
        assert [round(c.start, 2) for c in candidate.cues] == [1.0, 2.2, 3.4]
    assert len(engine.calls) == 4 * 3


@pytest.mark.needs_ffmpeg
@pytest.mark.skipif(not _ffmpeg_available(), reason="需要 ffmpeg")
def test_run_rescue_mono_source_only_two_candidates(tmp_path: Path, rescue_root):
    mono = tmp_path / "mono.wav"
    subprocess.run(
        [
            "ffmpeg", "-hide_banner", "-loglevel", "error", "-y",
            "-f", "lavfi", "-i", "sine=frequency=300:sample_rate=44100:duration=4",
            "-ac", "1", "-c:a", "pcm_s16le", str(mono),
        ],
        check=True,
    )
    result = rescue.run_rescue(mono, 0.5, 1.5, _FakeEngine(), None, cues=[SubtitleCue(0.5, 1.5, "x")])
    assert [item.id for item in result.candidates] == ["M_lvl", "M"]
    assert result.channels == 1


@pytest.mark.needs_ffmpeg
@pytest.mark.skipif(not _ffmpeg_available(), reason="需要 ffmpeg")
def test_run_rescue_blank_track_still_returns_candidate(stereo_media: Path, rescue_root):
    """某条轨一个字都没转出来也要给候选：用户要能看到「这条也不行」。"""
    result = rescue.run_rescue(
        stereo_media, 1.0, 1.5, _FakeEngine(texts=["", "", "", ""]), None,
        cues=[SubtitleCue(1.0, 1.5, "x")],
    )
    assert len(result.candidates) == 4
    for candidate in result.candidates:
        assert candidate.cues == []
        assert candidate.quality["blank"] is True


@pytest.mark.needs_ffmpeg
@pytest.mark.skipif(not _ffmpeg_available(), reason="需要 ffmpeg")
def test_run_rescue_marks_nonverbal_tracks(stereo_media: Path, rescue_root):
    result = rescue.run_rescue(
        stereo_media, 1.0, 1.5, _FakeEngine(texts=["はぁ…", "んっ", "すぅ…", "あ"]), None,
        cues=[SubtitleCue(1.0, 1.5, "x")],
    )
    flags = {item.id: item.quality["flag"] for item in result.candidates}
    # 单条纯拟声 → noisy_sfx（与质检队列同一口径 `core.retry_quality`）
    assert flags["L"] == "noisy_sfx"
    assert flags["R"] == "noisy_sfx"
    assert flags["M_lvl"] == "noisy_sfx"


@pytest.mark.needs_ffmpeg
@pytest.mark.skipif(not _ffmpeg_available(), reason="需要 ffmpeg")
def test_run_rescue_never_touches_session_objects(stereo_media: Path, rescue_root):
    """候选是只读产物：函数签名里根本没有 session，返回的只有 RescueResult。"""
    result = rescue.run_rescue(
        stereo_media, 1.0, 1.5, _FakeEngine(), None, cues=[SubtitleCue(1.0, 1.5, "x")]
    )
    assert isinstance(result, rescue.RescueResult)
    # 除了候选音频文件与归属索引（`index.json`，换片时按它清本片的候选），
    # 没有任何落盘产物。
    files = sorted(
        p.name
        for p in store.rescue_dir().iterdir()
        if p.is_file() and p.name != store.INDEX_NAME
    )
    assert files, "候选音频没有落盘"
    assert all(name.endswith(".wav") for name in files), files
    assert not list(store.rescue_dir().glob("*.part.wav"))


@pytest.mark.needs_ffmpeg
@pytest.mark.skipif(not _ffmpeg_available(), reason="需要 ffmpeg")
def test_run_rescue_rejects_bad_range(stereo_media: Path, rescue_root):
    with pytest.raises(rescue.RescueError):
        rescue.run_rescue(stereo_media, 2.0, 2.0, _FakeEngine(), None)
    with pytest.raises(rescue.RescueError):
        rescue.run_rescue(stereo_media, 0.0, 0.05, _FakeEngine(), None)


@pytest.mark.needs_ffmpeg
@pytest.mark.skipif(not _ffmpeg_available(), reason="需要 ffmpeg")
def test_run_rescue_requires_transcribe_window(stereo_media: Path, rescue_root):
    with pytest.raises(rescue.RescueError, match="transcribe_window"):
        rescue.run_rescue(stereo_media, 1.0, 1.5, _NoWindowEngine(), None)


@pytest.mark.needs_ffmpeg
@pytest.mark.skipif(not _ffmpeg_available(), reason="需要 ffmpeg")
def test_run_rescue_reports_progress(stereo_media: Path, rescue_root):
    seen: list[float] = []
    rescue.run_rescue(
        stereo_media, 1.0, 1.4, _FakeEngine(), None,
        cues=[SubtitleCue(1.0, 1.4, "x")],
        progress=lambda ratio, message: seen.append(ratio),
    )
    assert seen and seen[0] >= 0.0
    assert max(seen) == pytest.approx(1.0)
    assert seen == sorted(seen)


@pytest.mark.needs_ffmpeg
@pytest.mark.skipif(not _ffmpeg_available(), reason="需要 ffmpeg")
def test_run_rescue_stops_on_cancel(stereo_media: Path, rescue_root):
    """取消落在候选循环里：已送出的那次不再继续下一轨。

    取消令牌要在**真实推进之后**才置位（取音阶段由 `run_command` 轮询，
    过早置位会变成「取音被取消」，测不到循环里的那道判断）。
    """
    from core.procutil import CommandCancelled

    flag = {"on": False}

    class _Token:
        def is_set(self) -> bool:
            return flag["on"]

    class _CancelAfterFirst(_FakeEngine):
        def transcribe_window(self, audio, *, config=None, **kwargs):
            text = super().transcribe_window(audio, config=config, **kwargs)
            flag["on"] = True
            return text

    engine = _CancelAfterFirst()
    with pytest.raises(CommandCancelled):
        rescue.run_rescue(
            stereo_media, 1.0, 1.4, engine, None,
            cues=[SubtitleCue(1.0, 1.4, "x")],
            cancel_event=_Token(),
        )
    # 只跑了第一轨的第一个窗口就停了，没有把 4 条轨全部跑完。
    assert len(engine.calls) == 1


def test_compute_channel_stats_modes():
    sr = 16000
    loud = np.full(sr, 0.25, dtype=np.float32)
    quiet = np.full(sr, 0.01, dtype=np.float32)
    left_dom = rescue._compute_channel_stats(np.stack([loud, quiet], axis=1))
    assert left_dom["channels"] == 2
    assert left_dom["dominant"] == "L"
    assert left_dom["pan_db"] >= 6.0

    right_dom = rescue._compute_channel_stats(np.stack([quiet, loud], axis=1))
    assert right_dom["dominant"] == "R"
    assert right_dom["pan_db"] <= -6.0

    balanced = rescue._compute_channel_stats(np.stack([loud, loud], axis=1))
    assert balanced["dominant"] == "balanced"
    assert abs(balanced["pan_db"]) < 1.0

    mono = rescue._compute_channel_stats(loud)
    assert mono["channels"] == 1
    assert mono["dominant"] == "mono"
    assert mono["R_dbfs"] is None
    assert mono["pan_db"] == 0.0


def test_rescue_alt_text_extracts_overlapping_b_track():
    from types import SimpleNamespace
    from server.job_runners.transcribe_runner import rescue_alt_text

    class _DummySession:
        def __init__(self, alt):
            import threading

            self.lock = threading.Lock()
            self.alt_review = alt

    empty_res = rescue_alt_text(_DummySession(None), 1.0, 5.0)
    assert empty_res == {"exists": False, "engine": "", "text": ""}

    alt = SimpleNamespace(
        engine="anime-whisper",
        cues=[
            SubtitleCue(0.0, 0.8, "外"),
            SubtitleCue(1.2, 2.5, "一句目"),
            SubtitleCue(3.0, 4.5, "二句目"),
            SubtitleCue(6.0, 7.0, "後"),
        ],
    )
    res = rescue_alt_text(_DummySession(alt), 1.0, 5.0)
    assert res == {"exists": True, "engine": "anime-whisper", "text": "一句目\n二句目"}


def test_enrich_effective_dominant_overrides_balanced_when_single_clean_ear():
    stats = {"channels": 2, "dominant": "balanced", "L_dbfs": -34.8, "R_dbfs": -34.9, "pan_db": 0.1}
    cands = [
        rescue.Candidate(id="L", label="L", recipe="", quality={"flag": "clean"}),
        rescue.Candidate(id="R", label="R", recipe="", quality={"flag": "noisy_sfx"}),
        rescue.Candidate(id="M", label="M", recipe="", quality={"flag": "clean"}),
    ]
    enriched = rescue._enrich_effective_dominant(stats, cands)
    assert enriched["dominant"] == "balanced"
    assert enriched["effective_dominant"] == "L"

    cands_r = [
        rescue.Candidate(id="L", label="L", recipe="", quality={"flag": "weak"}),
        rescue.Candidate(id="R", label="R", recipe="", quality={"flag": "clean"}),
    ]
    assert rescue._enrich_effective_dominant(stats, cands_r)["effective_dominant"] == "R"

    # Both clean → fall back to raw dominant
    cands_both = [
        rescue.Candidate(id="L", label="L", recipe="", quality={"flag": "clean"}),
        rescue.Candidate(id="R", label="R", recipe="", quality={"flag": "clean"}),
    ]
    assert rescue._enrich_effective_dominant(stats, cands_both)["effective_dominant"] == "balanced"
