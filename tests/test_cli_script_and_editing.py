"""Phase 4 CLI 测试：台本对齐 (`script`)、译文轨 (`translate`)、B 轨 (`alt`)、书签 (`bookmark`) 与字幕编辑扩展。"""

from __future__ import annotations

import json

from tools.kikusub import kikusub
from tests.cli_test_helpers import _Handler, _runtime


def test_script_parse_and_align(server, tmp_path, capsys):
    script_file = tmp_path / "script.txt"
    script_file.write_text("（ため息）\nユイ：おはよう\n【SE：ドア】\n---\nさようなら\n", encoding="utf-8")
    out_clean = tmp_path / "cleaned.txt"
    seen_parse = []
    seen_align = []

    _Handler.routes = {
        ("GET", "/api/health"): lambda h, b: (200, {"ok": True, "version": "9.9.9"}),
        ("GET", "/api/session"): lambda h, b: (200, {"mode": "standard", "sensitive": False}),
        ("GET", "/api/state"): lambda h, b: (200, {"media": {"id": "m42", "name": "ep.wav"}}),
        ("POST", "/api/script/parse"): lambda h, b: (
            seen_parse.append(b),
            (
                200,
                {
                    "lines": [
                        {"line_no": 1, "text": "おはよう"},
                        {"line_no": 2, "text": "さようなら"},
                    ],
                    "text": "おはよう\nさようなら",
                    "line_count": 2,
                },
            ),
        )[1],
        ("POST", "/api/script/align"): lambda h, b: (seen_align.append(b), (201, {"job_id": "j-align"}))[1],
        ("GET", "/api/jobs/j-align"): lambda h, b: (
            200,
            {
                "id": "j-align",
                "kind": "script_align",
                "status": "done",
                "percent": 100,
                "result": {
                    "cue_count": 2,
                    "matched_lines": 2,
                    "unmatched": 0,
                    "extra_speech": 1,
                    "qa_pending": 1,
                    "elapsed": 1.2,
                },
            },
        ),
    }
    rt = _runtime(tmp_path, server)
    assert kikusub.main(["script", "parse", "--file", str(script_file), "--out", str(out_clean), "--json", "--runtime", str(rt)]) == 0
    assert json.loads(capsys.readouterr().out)["lines"] == ["おはよう", "さようなら"]
    assert out_clean.read_text(encoding="utf-8") == "おはよう\nさようなら\n"

    assert kikusub.main([
        "script", "align",
        "--file", str(script_file),
        "--preset", "dlsite",
        "--keep-speakers",
        "--keep-separators",
        "--reuse-existing-cues",
        "--separate-vocals",
        "--max-chunk-s", "18",
        "--quiet",
        "--json",
        "--runtime", str(rt),
    ]) == 0
    out = json.loads(capsys.readouterr().out)
    assert out["cue_count"] == 2
    assert out["matched_lines"] == 2
    assert out["extra_speech"] == 1
    assert out["qa_pending"] == 1
    assert out["next_step"] == "kikusub qa timeline --json"
    assert seen_parse[-1]["options"] == {
        "strip_brackets": True,
        "strip_sfx": True,
        "strip_speakers": False,
        "strip_separators": False,
    }
    assert seen_align[0]["media_id"] == "m42"
    assert seen_align[0]["preset"] == "dlsite"
    assert seen_align[0]["reuse_existing_cues"] is True
    assert seen_align[0]["separate_vocals"] is True
    assert seen_align[0]["max_chunk_s"] == 18.0
    assert seen_align[0]["lines"] == ["おはよう", "さようなら"]


def test_translate_edit_replace_and_sensitive_guard(server, tmp_path, capsys):
    seen_replace = []
    _Handler.routes = {
        ("GET", "/api/health"): lambda h, b: (200, {"ok": True, "version": "9.9.9"}),
        ("GET", "/api/session"): lambda h, b: (200, {"mode": "standard", "sensitive": False}),
        ("PATCH", "/api/translations/zh-Hans/1"): lambda h, b: (200, {"ok": True, "text": b["text"]}),
        ("GET", "/api/translations"): lambda h, b: (200, {"items": [{"lang": "zh-Hans", "texts": ["你好呀", "再见呀"]}], "count": 1, "cue_count": 2}),
        ("POST", "/api/translations/zh-Hans/replace"): lambda h, b: (seen_replace.append(b), (200, {"count": 2}))[1],
    }
    rt = _runtime(tmp_path, server)
    assert kikusub.main(["translate", "edit", "2", "--lang", "zh-Hans", "--text", "明天见", "--json", "--runtime", str(rt)]) == 0
    assert json.loads(capsys.readouterr().out)["text"] == "明天见"

    assert kikusub.main(["translate", "replace", "--lang", "zh-Hans", "--find", "呀", "--replace", "！", "--json", "--runtime", str(rt)]) == 0
    assert json.loads(capsys.readouterr().out)["dry_run"] is True
    assert seen_replace == []

    assert kikusub.main(["translate", "replace", "--lang", "zh-Hans", "--find", "呀", "--replace", "！", "--apply", "--json", "--runtime", str(rt)]) == 0
    capsys.readouterr()
    assert seen_replace[0]["texts"] == ["你好！", "再见！"]


def test_cues_replace_all_uncertain_alt_bookmark(server, tmp_path, capsys):
    _Handler.routes = {
        ("GET", "/api/health"): lambda h, b: (200, {"ok": True, "version": "9.9.9"}),
        ("GET", "/api/session"): lambda h, b: (200, {"mode": "standard", "sensitive": False}),
        ("GET", "/api/cues"): lambda h, b: (200, {"cues": [{"start": 0.0, "end": 1.0, "text": "foo bar"}]}),
        ("POST", "/api/cues/milestones"): lambda h, b: (200, {"item": {"id": "ms_1"}, "count": 1}),
        ("POST", "/api/cues/replace-all"): lambda h, b: (200, {"count": len(b["cues"])}),
        ("POST", "/api/cues/uncertain"): lambda h, b: (200, {"index": b["index"], "on": b["on"]}),
        ("POST", "/api/alt-review/replace-primary"): lambda h, b: (200, {"count": 1, "clear_alt": b["clear_alt"]}),
        ("POST", "/api/bookmark"): lambda h, b: (200, {"bookmark": {"cue_index": b["cue_index"], "label": b["label"]}}),
    }
    rt = _runtime(tmp_path, server)
    assert kikusub.main(["replace-all", "--find", "foo", "--replace", "baz", "--apply", "--json", "--runtime", str(rt)]) == 0
    assert json.loads(capsys.readouterr().out)["matched_cues"] == 1

    assert kikusub.main(["uncertain", "mark", "1", "--on", "--json", "--runtime", str(rt)]) == 0
    assert json.loads(capsys.readouterr().out)["index"] == 0

    assert kikusub.main(["alt", "promote", "--keep-alt", "--json", "--runtime", str(rt)]) == 0
    assert json.loads(capsys.readouterr().out)["count"] == 1

    assert kikusub.main(["bookmark", "set", "--cue-index", "3", "--label", "校对点", "--json", "--runtime", str(rt)]) == 0
    assert json.loads(capsys.readouterr().out)["bookmark"]["cue_index"] == 2
