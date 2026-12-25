"""Phase 5 CLI 测试：云端 AI (`ai`)、导出扩展/音频切片 (`export`)、词库进阶 (`lexicon`) 与 Anki (`anki`)。"""

from __future__ import annotations

import json

from tools.kikusub import kikusub
from tests.cli_test_helpers import _Handler, _runtime


def test_ai_config_redacts_key_and_arbitrate_translate_cue(server, tmp_path, capsys):
    seen_arb = []
    _Handler.routes = {
        ("GET", "/api/health"): lambda h, b: (200, {"ok": True, "version": "9.9.9"}),
        ("GET", "/api/session"): lambda h, b: (200, {"mode": "standard", "sensitive": False}),
        ("GET", "/api/ai/config"): lambda h, b: (200, {"provider": "openai", "model": "gpt-4o", "api_key": "sk-secret-123"}),
        ("GET", "/api/cues"): lambda h, b: (
            200,
            {"cues": [{"text": "前句"}, {"text": "A文本"}, {"text": "后句"}]},
        ),
        ("GET", "/api/alt-review"): lambda h, b: (200, {"has": True, "rows": [{"a_indices": [1], "b_text": "B文本"}]}),
        ("POST", "/api/ai/arbitrate"): lambda h, b: (seen_arb.append(b), (200, {"recommendation": "A文本"}))[1],
        ("POST", "/api/ai/translate-cue"): lambda h, b: (200, {"text": "翻译结果", "index": b["index"]}),
    }
    rt = _runtime(tmp_path, server)
    assert kikusub.main(["ai", "config", "--json", "--runtime", str(rt)]) == 0
    raw = capsys.readouterr().out
    assert "sk-secret-123" not in raw
    assert json.loads(raw)["api_key"] == "***"

    assert kikusub.main(["ai", "arbitrate", "2", "--hint", "听清了", "--json", "--runtime", str(rt)]) == 0
    assert json.loads(capsys.readouterr().out)["recommendation"] == "A文本"
    assert seen_arb[0]["text_a"] == "A文本"
    assert seen_arb[0]["text_b"] == "B文本"
    assert seen_arb[0]["before"] == ["前句"]
    assert seen_arb[0]["after"] == ["后句"]

    assert kikusub.main(["ai", "translate-cue", "2", "--lang", "zh-Hans", "--json", "--runtime", str(rt)]) == 0
    assert json.loads(capsys.readouterr().out)["index"] == 1


def test_ai_run_translate_passes_dst_lang_range_and_env_key(server, tmp_path, capsys, monkeypatch):
    seen_jobs = []
    seen_keys = []

    def _handle_jobs(h, b):
        seen_jobs.append(b)
        seen_keys.append(h.get("X-Ai-Key"))
        return (200, {"id": "job-tr-1", "status": "running"})

    _Handler.routes = {
        ("GET", "/api/health"): lambda h, b: (200, {"ok": True, "version": "9.9.9"}),
        ("GET", "/api/session/mode"): lambda h, b: (200, {"mode": "standard", "sensitive": False}),
        ("POST", "/api/ai/jobs"): _handle_jobs,
    }
    rt = _runtime(tmp_path, server)
    monkeypatch.setenv("KIKUSUB_AI_KEY", "sk-env-test-key")

    # 缺目标语种直接报错（避免发到后端 422）
    assert kikusub.main(["ai", "run", "--kind", "translate", "--async", "--json", "--runtime", str(rt)]) != 0
    capsys.readouterr()

    assert (
        kikusub.main(
            [
                "ai",
                "run",
                "--kind",
                "translate",
                "--lang",
                "zh-Hans",
                "--from",
                "1",
                "--to",
                "120",
                "--chunk-cues",
                "120",
                "--async",
                "--json",
                "--runtime",
                str(rt),
            ]
        )
        == 0
    )
    out = json.loads(capsys.readouterr().out)
    assert out["job_id"] == "job-tr-1"
    assert seen_jobs[0]["kind"] == "translate"
    assert seen_jobs[0]["dst_lang"] == "zh-Hans"
    assert seen_jobs[0]["lang"] == "ja"
    assert seen_jobs[0]["from_index"] == 1
    assert seen_jobs[0]["to_index"] == 120
    assert seen_jobs[0]["chunk_cues"] == 120
    assert seen_keys[0] == "sk-env-test-key"


def test_export_presets_and_audio_clip(server, tmp_path, capsys):
    seen_clip = []
    _Handler.routes = {
        ("GET", "/api/health"): lambda h, b: (200, {"ok": True, "version": "9.9.9"}),
        ("GET", "/api/export/options"): lambda h, b: (200, {"codecs": ["h264", "hevc"]}),
        ("GET", "/api/export/presets"): lambda h, b: (200, {"presets": [{"id": "p1", "name": "B站"}]}),
        ("POST", "/api/audio-clip"): lambda h, b: (seen_clip.append(b), (200, {"path": b.get("path", "")}))[1],
    }
    rt = _runtime(tmp_path, server)
    assert kikusub.main(["export", "options", "--json", "--runtime", str(rt)]) == 0
    assert "h264" in json.loads(capsys.readouterr().out)["codecs"]

    assert kikusub.main(["export", "presets", "list", "--json", "--runtime", str(rt)]) == 0
    assert json.loads(capsys.readouterr().out)["presets"][0]["id"] == "p1"

    out_wav = tmp_path / "clip.wav"
    assert kikusub.main(["export", "audio-clip", "--from", "1.0", "--to", "3.5", "--pad", "0.5", "--out", str(out_wav), "--json", "--runtime", str(rt)]) == 0
    capsys.readouterr()
    assert seen_clip[0]["path"] == str(out_wav.resolve())
    assert "format" not in seen_clip[0]
    assert "channels" not in seen_clip[0]

    assert kikusub.main(["export", "audio-clip", "--from", "1.0", "--to", "3.5", "--channels", "side", "--vocals", "--format", "mp3", "--json", "--runtime", str(rt)]) == 0
    capsys.readouterr()
    assert seen_clip[1]["channels"] == "side"
    assert seen_clip[1]["vocals"] is True
    assert seen_clip[1]["format"] == "mp3"


def test_lexicon_merge_and_anki_push(server, tmp_path, capsys):
    merges = []
    _Handler.routes = {
        ("GET", "/api/health"): lambda h, b: (200, {"ok": True, "version": "9.9.9"}),
        ("GET", "/api/session"): lambda h, b: (200, {"mode": "standard", "sensitive": False}),
        ("POST", "/api/lexicon/merge"): lambda h, b: (merges.append(b), (200, {"ok": True}))[1],
        ("GET", "/api/anki/status"): lambda h, b: (200, {"connected": True, "url": "http://127.0.0.1:8765"}),
        ("POST", "/api/anki/push"): lambda h, b: (200, {"ok": True, "added": 2, "skipped": 0, "failed": []}),
    }
    rt = _runtime(tmp_path, server)
    assert kikusub.main(["lexicon", "merge", "c1", "c2", "c3", "--json", "--runtime", str(rt)]) == 0
    assert json.loads(capsys.readouterr().out)["merged"] == 2
    assert merges == [{"keep_id": "c1", "drop_id": "c2"}, {"keep_id": "c1", "drop_id": "c3"}]

    assert kikusub.main(["anki", "status", "--json", "--runtime", str(rt)]) == 0
    assert json.loads(capsys.readouterr().out)["connected"] is True

    assert kikusub.main(["anki", "push", "--deck", "Japanese", "--all", "--json", "--runtime", str(rt)]) == 0
    assert json.loads(capsys.readouterr().out)["added"] == 2


def test_ai_run_parses_indices_and_passes_style_profile(server, tmp_path, capsys, monkeypatch):
    seen_jobs = []

    def _handle_jobs(h, b):
        seen_jobs.append(b)
        return (200, {"id": "job-tr-2", "status": "running"})

    _Handler.routes = {
        ("GET", "/api/health"): lambda h, b: (200, {"ok": True, "version": "9.9.9"}),
        ("GET", "/api/session/mode"): lambda h, b: (200, {"mode": "standard", "sensitive": False}),
        ("POST", "/api/ai/jobs"): _handle_jobs,
    }
    rt = _runtime(tmp_path, server)
    monkeypatch.setenv("KIKUSUB_AI_KEY", "sk-env-test-key")

    assert (
        kikusub.main(
            [
                "ai",
                "run",
                "--kind",
                "translate",
                "--lang",
                "zh-Hans",
                "--indices",
                "1,3,5",
                "--style-profile",
                "auto",
                "--async",
                "--json",
                "--runtime",
                str(rt),
            ]
        )
        == 0
    )
    out = json.loads(capsys.readouterr().out)
    assert out["job_id"] == "job-tr-2"
    assert seen_jobs[0]["indices"] == [1, 3, 5]
    assert seen_jobs[0]["style_profile"] == "auto"


def test_job_wait_soft_timeout_and_prompts_render_max_cpl(server, tmp_path, capsys):
    job_state = {
        "id": "job-soft-1",
        "kind": "transcribe",
        "status": "running",
        "percent": 42,
        "stage": "decoding",
        "elapsed_s": 1.2,
        "eta_s": 3.4,
        "rate_label": "2.0x",
    }
    _Handler.routes = {
        ("GET", "/api/health"): lambda h, b: (200, {"ok": True, "version": "9.9.9"}),
        ("GET", "/api/session/mode"): lambda h, b: (200, {"mode": "standard", "sensitive": False}),
        ("GET", "/api/jobs/job-soft-1"): lambda h, b: (200, dict(job_state)),
        ("GET", "/api/ai/prompt"): lambda h, b: (
            200,
            {
                "prompt": "TRANSLATE",
                "count": 10,
                "total": 10,
                "lang": "zh-Hans",
                "max_cpl": 14,
            },
        ),
    }
    rt = _runtime(tmp_path, server)

    # 1) --soft-timeout returns exit 0 with timed_out: true
    rc1 = kikusub.main(
        [
            "job",
            "wait",
            "job-soft-1",
            "--timeout",
            "0.1",
            "--soft-timeout",
            "--quiet",
            "--json",
            "--runtime",
            str(rt),
        ]
    )
    assert rc1 == 0
    out1 = json.loads(capsys.readouterr().out)
    assert out1["timed_out"] is True
    assert out1["status"] == "running"
    assert out1["percent"] == 42

    # 2) Without --soft-timeout still fails with EXIT_JOB_FAILED (non-zero)
    rc2 = kikusub.main(
        [
            "job",
            "wait",
            "job-soft-1",
            "--timeout",
            "0.1",
            "--quiet",
            "--runtime",
            str(rt),
        ]
    )
    assert rc2 != 0
    capsys.readouterr()

    # 3) timeout=0 when already done does NOT falsely report timed_out
    job_state["status"] = "done"
    job_state["percent"] = 100
    job_state["result"] = {"cue_count": 10}
    rc3 = kikusub.main(
        [
            "job",
            "wait",
            "job-soft-1",
            "--timeout",
            "0",
            "--soft-timeout",
            "--quiet",
            "--json",
            "--runtime",
            str(rt),
        ]
    )
    assert rc3 == 0
    out3 = json.loads(capsys.readouterr().out)
    assert out3["status"] == "done"
    assert "timed_out" not in out3

    # 4) prompts render --kind translate --json exposes max_cpl == 14
    rc4 = kikusub.main(
        [
            "prompts",
            "render",
            "--kind",
            "translate",
            "--lang",
            "zh-Hans",
            "--json",
            "--runtime",
            str(rt),
        ]
    )
    assert rc4 == 0
    out4 = json.loads(capsys.readouterr().out)
    assert out4["max_cpl"] == 14

