"""`kikusub rescue` `--from-job` / `--export-track` / `--token` 与互斥校验单测。"""

from __future__ import annotations

import argparse
from pathlib import Path

import pytest

from tools.kikusub import cmd_rescue


class _FakeError(RuntimeError):
    pass


class _StubClient:
    def __init__(self, *, sensitive: bool = False, job_state: dict | None = None):
        self.sensitive = sensitive
        self.job_state = job_state or {}
        self.gets: list[str] = []
        self.posts: list[tuple[str, dict]] = []

    def is_sensitive(self) -> bool:
        return self.sensitive

    def get(self, path: str):
        self.gets.append(path)
        if path.startswith("/api/jobs/"):
            return dict(self.job_state)
        raise AssertionError(f"unexpected GET {path}")

    def post(self, path: str, body: dict, **_kw):
        self.posts.append((path, dict(body)))
        if path == "/api/cues/apply-range":
            return {
                "inserted": len(body.get("cues") or []),
                "removed": 0,
                "target_index": 1,
                "cue_count": 10,
                "label": body.get("label") or "",
                "qa_synced": True,
            }
        if path == "/api/rescue/export":
            return {
                "path": body.get("path") or "/tmp/default_clip.wav",
                "filename": Path(body.get("path") or "default_clip.wav").name,
                "size": 4096,
                "token": body.get("token"),
            }
        raise AssertionError(f"unexpected POST {path}")


def _ns(**overrides) -> argparse.Namespace:
    base = {
        "start": None,
        "end": None,
        "from_job": "",
        "engine": "",
        "adopt": "",
        "export_track": "",
        "token": "",
        "out": "",
        "label": "",
        "timeout": 60.0,
        "json": True,
    }
    base.update(overrides)
    return argparse.Namespace(**base)


def _run(client: _StubClient, args: argparse.Namespace) -> dict:
    captured: list[dict] = []
    return cmd_rescue.run_rescue(
        client,
        args,
        cli_error=_FakeError,
        current_engine_key=lambda _s: "whisper",
        poll_job=lambda *_a, **_kw: (_ for _ in ()).throw(AssertionError("should not poll")),
        redact_text_meta=lambda s: len(str(s or "")),
        tc=lambda sec: f"{sec:.2f}s",
        range_with_tc=lambda s0, s1: {
            "start": s0,
            "end": s1,
            "start_tc": f"{s0:.2f}s",
            "end_tc": f"{s1:.2f}s",
            "range_tc": f"{s0:.2f}s–{s1:.2f}s",
        },
        json_out=lambda obj: captured.append(obj),
    )


def _done_job(*, start: float = 0.0, end: float = 4.5, trimmed: list[str] | None = None) -> dict:
    return {
        "id": "job-123",
        "status": "done",
        "result": {
            "engine": "whisper",
            "trimmed": trimmed or [],
            "rescue": {
                "range": {"start": start, "end": end},
                "channels": 2,
                "channel_stats": {"dominant": "L", "effective_dominant": "L"},
                "elapsed": 1.2,
                "baseline": {"text": "原稿"},
                "b_track": {"exists": False},
                "candidates": [
                    {
                        "id": "L",
                        "label": "左声道",
                        "recipe": "left",
                        "text": "左耳台词",
                        "cues": [{"start": start, "end": end, "text": "左耳台词"}],
                        "quality": {"flag": "clean"},
                        "audio_url": "/media/rescue/0123456789abcdef.wav?token=secret",
                    }
                ],
            },
        },
    }


def test_rescue_from_job_adopt_zero_rerun_and_sensitive_redaction():
    # Standard: 零 POST /api/jobs，正确恢复 start=0.0 并采纳
    c_std = _StubClient(sensitive=False, job_state=_done_job(start=0.0, end=3.2))
    out_std = _run(c_std, _ns(from_job="job-123", adopt="L"))
    assert c_std.gets == ["/api/jobs/job-123"]
    assert [p[0] for p in c_std.posts] == ["/api/cues/apply-range"]
    assert out_std["job_id"] == "job-123"
    assert out_std["reused_job"] is True
    assert out_std["applied"] is True
    assert out_std["range"]["start"] == 0.0
    assert out_std["candidates"][0]["audio_token"] == "0123456789abcdef"

    # Sensitive: 零正文/零 audio_token 脱敏，且仍可回环 --adopt
    c_sens = _StubClient(sensitive=True, job_state=_done_job(start=1.5, end=4.0))
    out_sens = _run(c_sens, _ns(from_job="job-123", adopt="L"))
    assert out_sens["redacted"] is True
    assert "audio_url" not in out_sens["candidates"][0]
    assert "audio_token" not in out_sens["candidates"][0]
    assert "text" not in out_sens["candidates"][0]
    assert out_sens["applied"] is True


def test_rescue_from_job_errors_on_non_done_or_trimmed():
    c_running = _StubClient(job_state={"status": "running"})
    with pytest.raises(_FakeError, match="running"):
        _run(c_running, _ns(from_job="job-run"))

    c_trimmed = _StubClient(job_state=_done_job(trimmed=["rescue"]))
    with pytest.raises(_FakeError, match="--token"):
        _run(c_trimmed, _ns(from_job="job-trim"))


def test_rescue_export_track_and_token_standard_vs_sensitive(tmp_path: Path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    # Standard: --from-job --export-track 并将相对路径转为绝对路径
    c_std = _StubClient(sensitive=False, job_state=_done_job())
    out = _run(c_std, _ns(from_job="job-123", export_track="L", out="rel/clip.wav"))
    post_path, post_body = c_std.posts[0]
    assert post_path == "/api/rescue/export"
    assert post_body["token"] == "0123456789abcdef"
    assert post_body["path"] == str((tmp_path / "rel/clip.wav").resolve())
    assert out["export"]["exported_size"] == 4096

    # Standard: 纯 --token 导出
    c_tok = _StubClient(sensitive=False)
    out_tok = _run(c_tok, _ns(token="0123456789abcdef.wav", out="tok.wav"))
    assert out_tok["ok"] is True
    assert out_tok["token"] == "0123456789abcdef"
    assert c_tok.posts[0][1]["path"] == str((tmp_path / "tok.wav").resolve())

    # Sensitive: --export-track 与 --token 均硬拒
    c_sens = _StubClient(sensitive=True, job_state=_done_job())
    with pytest.raises(_FakeError, match="sensitive"):
        _run(c_sens, _ns(from_job="job-123", export_track="L"))
    with pytest.raises(_FakeError, match="sensitive"):
        _run(c_sens, _ns(token="0123456789abcdef"))


def test_rescue_parameter_mutual_exclusion():
    c = _StubClient()
    for bad in (
        _ns(token="0123456789abcdef", from_job="job-1"),
        _ns(token="0123456789abcdef", start=1.0, end=2.0),
        _ns(token="0123456789abcdef", adopt="L"),
        _ns(token="0123456789abcdef", export_track="L"),
        _ns(from_job="job-1", start=1.0, end=2.0),
        _ns(from_job="job-1", engine="whisper"),
        _ns(start=1.0, end=2.0, out="clip.wav"),
        _ns(start=1.0),
    ):
        with pytest.raises(_FakeError):
            _run(c, bad)


def _cand(cid: str, flag: str, char_count: int = 0) -> dict:
    return {
        "id": cid,
        "label": cid,
        "recipe": cid,
        "cue_count": 1 if char_count > 0 else 0,
        "char_count": char_count,
        "quality": {"flag": flag},
    }


def test_recommend_rescue_action_all_branches():
    rec = cmd_rescue._recommend_rescue_action

    # 1. 立体声唯一干净单声道（即使 dominant == balanced 仍推 adopt 该单声道）
    r1 = rec(
        [_cand("L", "clean", 5), _cand("R", "noisy_sfx", 4), _cand("M_lvl", "clean", 6), _cand("M", "clean", 6)],
        {"dominant": "balanced", "effective_dominant": "balanced"},
        sensitive=False,
        job_id="j1",
    )
    assert r1["next_action"] == "adopt"
    assert r1["recommended_track"] == "L"
    assert "export_hint" not in r1

    # 2. 立体声双耳均 clean → review
    r2 = rec(
        [_cand("L", "clean", 5), _cand("R", "clean", 5), _cand("M_lvl", "clean", 5)],
        {"dominant": "L", "effective_dominant": "R"},
        sensitive=False,
        job_id="j2",
    )
    assert r2["next_action"] == "review"
    assert r2["recommended_track"] == "R"
    assert "export_hint" not in r2

    # 3. 立体声 L/R 均 weak/empty 但 M_lvl 为 clean → adopt M_lvl
    r3 = rec(
        [_cand("L", "weak", 2), _cand("R", "empty", 0), _cand("M_lvl", "clean", 6), _cand("M", "weak", 2)],
        {"dominant": "L", "L_dbfs": -30.0, "R_dbfs": -42.0},
        sensitive=False,
        job_id="j3",
    )
    assert r3["next_action"] == "adopt"
    assert r3["recommended_track"] == "M_lvl"
    assert "export_hint" not in r3

    # 4. 单声道源 M_lvl / M 为 clean → adopt
    r4 = rec(
        [_cand("M", "clean", 8)],
        {"dominant": "M"},
        sensitive=False,
        job_id="j4",
    )
    assert r4["next_action"] == "adopt"
    assert r4["recommended_track"] == "M"
    assert "export_hint" not in r4


def test_recommend_rescue_action_divergent_clean_and_garble_weak():
    rec = cmd_rescue._recommend_rescue_action

    l_cand = {**_cand("L", "clean", 10), "text": "おはようございます"}
    r_cand = {**_cand("R", "clean", 10), "text": "まったく違う内容です"}
    m_cand = {**_cand("M_lvl", "clean", 10), "text": "まったく違う内容です"}

    # Standard 模式且立体声双耳均 clean 但分歧较大 → export_hint 推 L,R 双耳独立导出
    r_std = rec(
        [l_cand, r_cand, m_cand],
        {"dominant": "balanced", "effective_dominant": "balanced"},
        sensitive=False,
        job_id="j-div",
    )
    assert r_std["next_action"] == "review"
    assert "--export-track L,R" in r_std["export_hint"]

    # Sensitive 模式绝不附带 export_hint
    r_sens = rec(
        [l_cand, r_cand, m_cand],
        {"dominant": "balanced", "effective_dominant": "balanced"},
        sensitive=True,
        job_id="j-div",
    )
    assert r_sens["next_action"] == "review"
    assert "export_hint" not in r_sens

    # 全候选因乱码降级 weak（立体声）→ tier3_ear + export_hint 推 L,R
    r_weak = rec(
        [_cand("L", "weak", 6), _cand("R", "weak", 6), _cand("M_lvl", "weak", 6)],
        {"dominant": "L", "effective_dominant": "L"},
        sensitive=False,
        job_id="j-weak",
    )
    assert r_weak["next_action"] == "tier3_ear"
    assert r_weak["recommended_track"] == "L"
    assert "--export-track L,R" in r_weak["export_hint"]

    # 单声道（仅 M_lvl / M）未达 clean → export_hint 仍回退单轨
    r_mono = rec(
        [_cand("M_lvl", "weak", 6), _cand("M", "empty", 0)],
        {"dominant": "M"},
        sensitive=False,
        job_id="j-mono",
    )
    assert r_mono["next_action"] == "tier3_ear"
    assert r_mono["recommended_track"] == "M_lvl"
    assert "--from-job j-mono --export-track M_lvl" in r_mono["export_hint"]

    # 5. 全轨 empty 且 max(L_dbfs, R_dbfs) < -45.0 → skip_empty
    r5 = rec(
        [_cand("L", "empty", 0), _cand("R", "empty", 0), _cand("M_lvl", "empty", 0), _cand("M", "empty", 0)],
        {"L_dbfs": -52.0, "R_dbfs": -48.5},
        sensitive=False,
        job_id="j5",
    )
    assert r5["next_action"] == "skip_empty"
    assert r5["recommended_track"] == ""
    assert "export_hint" not in r5

    # 6. 全轨 empty 但缺失 L_dbfs/R_dbfs（或为 None）→ 安全回退不抛异常
    r6_std = rec(
        [_cand("L", "empty", 0), _cand("R", "empty", 0)],
        {"L_dbfs": None, "R_dbfs": None, "effective_dominant": "L"},
        sensitive=False,
        job_id="j6",
    )
    assert r6_std["next_action"] == "tier3_ear"
    assert r6_std["recommended_track"] == "L"
    assert "export_hint" in r6_std

    r6_sens = rec(
        [_cand("L", "empty", 0), _cand("R", "empty", 0)],
        {},
        sensitive=True,
        job_id="j6s",
    )
    assert r6_sens["next_action"] == "review"
    assert "export_hint" not in r6_sens

    # 7. 全轨 weak/noisy_sfx：Standard 推 tier3_ear + L,R export_hint；Sensitive 推 review 且无 export_hint
    r7_std = rec(
        [_cand("L", "weak", 2), _cand("R", "noisy_sfx", 3), _cand("M_lvl", "weak", 2)],
        {"dominant": "balanced", "effective_dominant": "L", "L_dbfs": -28.0, "R_dbfs": -30.0},
        sensitive=False,
        job_id="j7",
    )
    assert r7_std["next_action"] == "tier3_ear"
    assert r7_std["recommended_track"] == "L"
    assert "--from-job j7 --export-track L,R" in r7_std["export_hint"]

    r7_sens = rec(
        [_cand("L", "weak", 2), _cand("R", "noisy_sfx", 3)],
        {"dominant": "L", "L_dbfs": -28.0, "R_dbfs": -30.0},
        sensitive=True,
        job_id="j7s",
    )
    assert r7_sens["next_action"] == "review"
    assert r7_sens["recommended_track"] == "L"
    assert "export_hint" not in r7_sens

    # 8. 已 --adopt → adopted 无 export_hint；已 --export-track → listen_exported 无 export_hint
    r8_adopt = rec(
        [_cand("L", "weak", 2)],
        {"dominant": "L"},
        sensitive=False,
        job_id="j8",
        adopted_id="L",
    )
    assert r8_adopt["next_action"] == "adopted"
    assert r8_adopt["recommended_track"] == "L"
    assert "export_hint" not in r8_adopt

    r8_exp = rec(
        [_cand("L", "weak", 2)],
        {"dominant": "L"},
        sensitive=False,
        job_id="j8",
        exported_track="L",
    )
    assert r8_exp["next_action"] == "listen_exported"
    assert r8_exp["recommended_track"] == "L"
    assert "export_hint" not in r8_exp


def test_rescue_export_dual_tracks_lr_derives_distinct_paths(tmp_path: Path, monkeypatch):
    monkeypatch.chdir(tmp_path)

    def _dual_job() -> dict:
        job = _done_job(start=10.0, end=13.5)
        job["result"]["rescue"]["candidates"].append(
            {
                "id": "R",
                "label": "右声道",
                "recipe": "right",
                "text": "右耳台词",
                "cues": [{"start": 10.0, "end": 13.5, "text": "右耳台词"}],
                "quality": {"flag": "empty"},
                "audio_url": "/media/rescue/fedcba9876543210.wav?token=secret",
            }
        )
        return job

    c_dual = _StubClient(sensitive=False, job_state=_dual_job())
    out = _run(c_dual, _ns(from_job="job-123", export_track="L,R", out="rel/clip.wav"))
    assert len(c_dual.posts) == 2
    assert c_dual.posts[0][1]["path"] == str((tmp_path / "rel/clip_L.wav").resolve())
    assert c_dual.posts[1][1]["path"] == str((tmp_path / "rel/clip_R.wav").resolve())
    assert len(out["exports"]) == 2
    assert [e["track"] for e in out["exports"]] == ["L", "R"]
    assert out["export"] == out["exports"][0]
    assert out["next_action"] == "listen_exported"
    assert out["recommended_track"] == "L,R"
    assert "exports[].exported_path" in out["decision_reason"]

    # 大小写去重 L,l 只导出一次
    c_dedup = _StubClient(sensitive=False, job_state=_dual_job())
    out_dedup = _run(c_dedup, _ns(from_job="job-123", export_track="L,l", out="rel/one.wav"))
    assert len(c_dedup.posts) == 1
    assert out_dedup["recommended_track"] == "L"
    assert c_dedup.posts[0][1]["path"] == str((tmp_path / "rel/one.wav").resolve())

    # Fail-Fast：L,BAD 原子报错零落盘
    c_bad = _StubClient(sensitive=False, job_state=_dual_job())
    with pytest.raises(_FakeError, match="BAD"):
        _run(c_bad, _ns(from_job="job-123", export_track="L,BAD", out="rel/fail.wav"))
    assert c_bad.posts == []

    # 无效逗号参数与 sensitive 硬拒
    c_empty = _StubClient(sensitive=False, job_state=_dual_job())
    with pytest.raises(_FakeError, match="无效"):
        _run(c_empty, _ns(from_job="job-123", export_track=","))
    c_sens = _StubClient(sensitive=True, job_state=_dual_job())
    with pytest.raises(_FakeError, match="sensitive"):
        _run(c_sens, _ns(from_job="job-123", export_track="L,R"))


def test_recommend_rescue_action_sparse_text_downgrades_adopt_to_review():
    rec = cmd_rescue._recommend_rescue_action

    # 3.32s 窗口但有效字数仅 3（…ちんぽ…）→ 降级 review + export_hint L,R
    l_sparse = {**_cand("L", "clean", 5), "text": "…ちんぽ…"}
    r_empty = _cand("R", "empty", 0)
    res_std = rec(
        [l_sparse, r_empty],
        {"dominant": "L"},
        sensitive=False,
        job_id="j-sparse",
        window_dur=3.32,
    )
    assert res_std["next_action"] == "review"
    assert res_std["recommended_track"] == "L"
    assert "--export-track L,R" in res_std["export_hint"]

    # Sensitive 模式依赖 effective_char_count 同样降级且不附 export_hint
    l_sparse_sens = {
        "id": "L",
        "label": "L",
        "recipe": "L",
        "cue_count": 1,
        "char_count": 5,
        "quality": {"flag": "clean", "effective_char_count": 3},
    }
    res_sens = rec(
        [l_sparse_sens, r_empty],
        {"dominant": "L"},
        sensitive=True,
        job_id="j-sparse-s",
        window_dur=3.32,
    )
    assert res_sens["next_action"] == "review"
    assert res_sens["recommended_track"] == "L"
    assert "export_hint" not in res_sens

    # 3.32s 窗口但有效字数 11 → 保持 adopt
    l_full = {**_cand("L", "clean", 13), "text": "熱い精液…どぷどぷ出てる…"}
    res_full = rec(
        [l_full, r_empty],
        {"dominant": "L"},
        sensitive=False,
        job_id="j-full",
        window_dur=3.32,
    )
    assert res_full["next_action"] == "adopt"
    assert res_full["recommended_track"] == "L"


def test_rescue_export_format_defaults_to_mp3_and_supports_wav_override(tmp_path: Path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    c_mp3 = _StubClient(sensitive=False, job_state=_done_job())
    _run(c_mp3, _ns(from_job="job-123", export_track="L", out="rel/clip.mp3"))
    assert c_mp3.posts[0][1]["format"] == "mp3"

    c_wav = _StubClient(sensitive=False, job_state=_done_job())
    _run(c_wav, _ns(from_job="job-123", export_track="L", out="rel/clip.wav", format="wav"))
    assert c_wav.posts[0][1]["format"] == "wav"


def test_rescue_probe_retries_job_busy_and_blocks_adopt_under_lease(monkeypatch):
    from tools.kikusub import cli_common, cmd_diag

    monkeypatch.setattr(cmd_rescue.time, "sleep", lambda _s: None)
    monkeypatch.setattr(cmd_diag.time, "sleep", lambda _s: None)

    class _BusyOnceRescueError(RuntimeError):
        def __init__(self, msg: str, *, error_code: str = ""):
            super().__init__(msg)
            self.error_code = error_code

    class _LeaseRescueClient:
        def __init__(self, *, lease: str = "L-p1", busy_first: int = 0):
            self.lease = lease
            self.busy_left = busy_first
            self.posts: list[tuple[str, dict]] = []

        def is_sensitive(self) -> bool:
            return False

        def get(self, path: str):
            if path == "/api/session":
                return {"media_id": "m1", "engine": "whisper"}
            raise AssertionError(f"unexpected GET {path}")

        def post(self, path: str, body: dict, **_kw):
            self.posts.append((path, dict(body)))
            if path == "/api/rescue/probe" and self.busy_left > 0:
                self.busy_left -= 1
                raise _BusyOnceRescueError("busy", error_code="JOB_BUSY")
            if path == "/api/rescue/probe":
                return {"id": "job-probe-1"}
            raise AssertionError(f"unexpected POST {path}")

    # 1. 持 lease 传 --adopt：在发起任何 HTTP 请求前直接失败
    c_adopt = _LeaseRescueClient(lease="L-p1")
    with pytest.raises(_BusyOnceRescueError, match="cues-patch"):
        cmd_rescue.run_rescue(
            c_adopt,
            _ns(start=1.0, end=3.0, adopt="L"),
            cli_error=_BusyOnceRescueError,
            current_engine_key=lambda _s: "whisper",
            poll_job=lambda *_a, **_kw: _done_job(start=1.0, end=3.0),
            redact_text_meta=lambda s: len(str(s or "")),
            tc=lambda sec: f"{sec:.2f}s",
            range_with_tc=lambda s0, s1: {"start": s0, "end": s1},
            json_out=lambda _obj: None,
        )
    assert c_adopt.posts == []

    # 2. 只读探测走 /api/rescue/probe，首次 JOB_BUSY 退避重试成功
    c_ok = _LeaseRescueClient(lease="L-p1", busy_first=1)
    out = cmd_rescue.run_rescue(
        c_ok,
        _ns(start=1.0, end=3.0),
        cli_error=_BusyOnceRescueError,
        current_engine_key=lambda _s: "whisper",
        poll_job=lambda *_a, **_kw: _done_job(start=1.0, end=3.0),
        redact_text_meta=lambda s: len(str(s or "")),
        tc=lambda sec: f"{sec:.2f}s",
        range_with_tc=lambda s0, s1: {
            "start": s0,
            "end": s1,
            "start_tc": f"{s0:.2f}s",
            "end_tc": f"{s1:.2f}s",
            "range_tc": f"{s0:.2f}s–{s1:.2f}s",
        },
        json_out=lambda _obj: None,
    )
    assert [p[0] for p in c_ok.posts] == ["/api/rescue/probe", "/api/rescue/probe"]
    assert out["job_id"] == "job-probe-1"

    # 3. cmd_retry：持 lease 传 --apply 在发请求前即报错并提示 cues-patch
    class _RetryClient:
        def __init__(self, *, lease: str = "", busy_probe: int = 0, lock_jobs: bool = False):
            self.lease = lease
            self.busy_probe = busy_probe
            self.lock_jobs = lock_jobs
            self.posts: list[tuple[str, dict]] = []

        def is_sensitive(self) -> bool:
            return False

        def get(self, path: str):
            if path == "/api/session":
                return {"media_id": "m1", "engine": "whisper"}
            raise AssertionError(f"unexpected GET {path}")

        def post(self, path: str, body: dict, **_kw):
            self.posts.append((path, dict(body)))
            if path == "/api/jobs" and self.lock_jobs:
                raise cli_common.CliError("locked", error_code="PARALLEL_MODE_LOCKED")
            if path == "/api/retry/probe" and self.busy_probe > 0:
                self.busy_probe -= 1
                raise cli_common.CliError("busy", error_code="JOB_BUSY")
            return {"id": "job-retry-1"}

    monkeypatch.setattr(
        cmd_diag,
        "_poll_job",
        lambda *_a, **_kw: {"status": "done", "result": {"cues": [], "char_count": 0}},
    )
    monkeypatch.setattr(cmd_diag, "_json_out", lambda _o: None)

    def _retry_ns(**kw):
        base = {
            "start": 1.0,
            "end": 5.0,
            "engine": "whisper",
            "apply": False,
            "separate": "to_asr",
            "whole_clip": True,
            "vad": "",
            "threshold": 0.35,
            "reject_noisy": False,
            "reject_weak": False,
            "drop_noisy": True,
            "save_file": False,
            "label": "",
            "timeout": 60.0,
            "json": True,
        }
        base.update(kw)
        return argparse.Namespace(**base)

    c_r_apply = _RetryClient(lease="L-p1")
    with pytest.raises(cli_common.CliError, match="cues-patch"):
        cmd_diag.cmd_retry(c_r_apply, _retry_ns(apply=True))
    assert c_r_apply.posts == []

    # 4. cmd_retry：持 lease 只读重识直走 /api/retry/probe 并透传参数 + JOB_BUSY 重试
    c_r_lease = _RetryClient(lease="L-p1", busy_probe=1)
    cmd_diag.cmd_retry(c_r_lease, _retry_ns())
    assert [p[0] for p in c_r_lease.posts] == ["/api/retry/probe", "/api/retry/probe"]
    sent = c_r_lease.posts[-1][1]
    assert sent["separate_vocals"] is True
    assert sent["separate_mode"] == "to_asr"
    assert sent["short_clip_fallback"] is True
    assert sent["drop_noisy_cues"] is True
    assert sent["params"] == {"whisper.vad_threshold": 0.35}

    # 5. cmd_retry：无 lease 遇 PARALLEL_MODE_LOCKED 自动回退 /api/retry/probe
    c_r_fb = _RetryClient(lease="", lock_jobs=True)
    cmd_diag.cmd_retry(c_r_fb, _retry_ns())
    assert [p[0] for p in c_r_fb.posts] == ["/api/jobs", "/api/retry/probe"]
