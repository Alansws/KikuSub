"""`kikusub` CLI 拆分测试（自 test_kikusub_cli.py 按命令族无损迁出）。"""

from __future__ import annotations

import json
import os

import pytest

from tools.kikusub import kikusub
from tests.cli_test_helpers import (
    _Handler,
    _assert_auth,
    _cues,
    _runtime,
)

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


def test_retry_dry_run_and_apply(server, tmp_path, capsys):
    """retry 支持 --dry-run 试探与 --apply 原子替换，参数透传完整。"""
    posted: list[dict] = []
    polls = {"n": 0}

    def post_job(headers, body):
        _assert_auth(headers)
        posted.append(body)
        return 201, {"id": f"retry-{len(posted)}", "status": "running"}

    def get_job_1(headers, body):
        polls["n"] += 1
        if polls["n"] == 1:
            return 200, {"status": "running", "percent": 50, "stage": "正在识别…"}
        return (
            200,
            {
                "status": "done",
                "result": {
                    "applied": "dry_run",
                    "dry_run": True,
                    "engine": "whisper",
                    "cues": [{"start": 4.9, "end": 6.1, "text": "聞き直した台詞"}],
                    "cue_count": 1,
                    "char_count": 7,
                    "would_replace": 1,
                    "similarity": 0.42,
                    "short_clip_fallback": True,
                    "session_cue_count": 10,
                    "elapsed": 2.3,
                },
            },
        )

    def get_job_2(headers, body):
        return (
            200,
            {
                "status": "done",
                "result": {
                    "applied": "replace_range",
                    "engine": "qwen",
                    "cues": [{"start": 4.9, "end": 6.1, "text": "確定台詞"}],
                    "cue_count": 10,
                    "fresh_count": 1,
                    "char_count": 4,
                    "added": 0,
                    "removed": 1,
                    "target_index": 3,
                    "similarity": 0.75,
                    "short_clip_fallback": False,
                    "checkpoint_label": "Agent 补录 4.8–6.4s",
                    "elapsed": 1.8,
                },
            },
        )

    _Handler.routes = {
        ("GET", "/api/health"): lambda h, b: (200, {"ok": True}),
        ("GET", "/api/session"): lambda h, b: (
            200,
            {"media": {"id": "m1"}, "review_source": {"engine": "AnimeWhisper"}},
        ),
        ("GET", "/api/session/mode"): lambda h, b: (200, {"mode": "standard", "sensitive": False}),
        ("POST", "/api/jobs"): post_job,
        ("GET", "/api/jobs/retry-1"): get_job_1,
        ("GET", "/api/jobs/retry-2"): get_job_2,
    }
    path = _runtime(tmp_path, server)

    # 1) --dry-run + 调参 + --separate + --whole-clip
    code = kikusub.main(
        [
            "retry",
            "--from",
            "4.8",
            "--to",
            "6.4",
            "--engine",
            "whisper",
            "--vad",
            "silero",
            "--threshold",
            "0.05",
            "--separate",
            "to_asr",
            "--whole-clip",
            "--dry-run",
            "--json",
            "--runtime",
            str(path),
        ]
    )
    assert code == 0
    out1 = json.loads(capsys.readouterr().out)
    assert out1["applied"] is False
    assert out1["apply_mode"] == "dry_run"
    assert out1["cue_count"] == 1
    assert out1["char_count"] == 7
    assert out1["short_clip_fallback"] is True
    assert out1["similarity"] == 0.42
    assert out1["cues"][0]["text"] == "聞き直した台詞"
    assert posted[0]["apply"] == "dry_run"
    assert posted[0]["short_clip_fallback"] is True
    assert posted[0]["separate_vocals"] is True
    assert posted[0]["separate_mode"] == "to_asr"
    assert posted[0]["params"] == {"whisper.vad_backend": "silero", "whisper.vad_threshold": 0.05}

    # 2) --apply + --label
    code = kikusub.main(
        [
            "retry",
            "--from",
            "4.8",
            "--to",
            "6.4",
            "--engine",
            "qwen",
            "--apply",
            "--label",
            "Agent 补录 4.8–6.4s",
            "--json",
            "--runtime",
            str(path),
        ]
    )
    assert code == 0
    out2 = json.loads(capsys.readouterr().out)
    assert out2["applied"] is True
    assert out2["apply_mode"] == "replace_range"
    assert out2["session_cue_count"] == 10
    assert out2["checkpoint_label"] == "Agent 补录 4.8–6.4s"
    assert out2["cues"][0]["text"] == "確定台詞"
    assert posted[1]["apply"] == "replace_range"
    assert posted[1]["checkpoint_label"] == "Agent 补录 4.8–6.4s"


def test_retry_sensitive_mode_redacts_text(server, tmp_path, capsys):
    """sensitive 模式下 retry 绝不向 stdout 泄露识别正文。"""
    secret = "SECRET_RETRY_NSFW_LINE_777"
    _Handler.routes = {
        ("GET", "/api/health"): lambda h, b: (200, {"ok": True}),
        ("GET", "/api/session"): lambda h, b: (
            200,
            {"media": {"id": "m1"}, "review_source": {"engine": "AnimeWhisper"}},
        ),
        ("GET", "/api/session/mode"): lambda h, b: (200, {"mode": "sensitive", "sensitive": True}),
        ("POST", "/api/jobs"): lambda h, b: (201, {"id": "job-s", "status": "running"}),
        ("GET", "/api/jobs/job-s"): lambda h, b: (
            200,
            {
                "status": "done",
                "result": {
                    "applied": "dry_run",
                    "engine": "whisper",
                    "cues": [{"start": 10.0, "end": 12.0, "text": secret}],
                    "cue_count": 1,
                    "char_count": len(secret),
                    "would_replace": 0,
                    "similarity": 0.0,
                    "short_clip_fallback": True,
                    "elapsed": 1.1,
                },
            },
        ),
    }
    path = _runtime(tmp_path, server)

    assert (
        kikusub.main(
            ["retry", "--from", "10", "--to", "12", "--whole-clip", "--json", "--runtime", str(path)]
        )
        == 0
    )
    raw_json = capsys.readouterr().out
    assert secret not in raw_json
    parsed = json.loads(raw_json)
    assert parsed["redacted"] is True
    assert parsed["cue_count"] == 1
    assert parsed["char_count"] == len(secret)
    assert parsed["short_clip_fallback"] is True
    assert parsed["similarity"] == 0.0
    assert "text" not in parsed["cues"][0]
    assert parsed["cues"][0]["char_count"] == len(secret)

    # 文本输出也零泄露
    assert (
        kikusub.main(["retry", "--from", "10", "--to", "12", "--whole-clip", "--runtime", str(path)])
        == 0
    )
    raw_txt = capsys.readouterr().out
    assert secret not in raw_txt
    assert "已脱敏" in raw_txt


def test_edit_retime_merge_split_delete_insert_cli(server, tmp_path, capsys):
    """Step 2.3：验证 edit / retime / merge / split / delete / insert 的 HTTP 契约与 1 基转 0 基映射。"""
    calls: list[tuple[str, str, dict | None]] = []

    def rec(method: str, path: str, reply: dict):
        def _fn(headers, body):
            _assert_auth(headers)
            calls.append((method, path, body))
            return 200, reply

        return _fn

    _Handler.routes = {
        ("GET", "/api/health"): lambda h, b: (200, {"ok": True}),
        ("GET", "/api/session/mode"): lambda h, b: (200, {"mode": "standard", "sensitive": False}),
        ("GET", "/api/cues"): lambda h, b: (200, _cues()),
        ("PATCH", "/api/cues/1"): rec(
            "PATCH",
            "/api/cues/1",
            {
                "count": 2,
                "can_undo": True,
                "undo_label": "修改第 2 条文本",
                "cues": [
                    {"start": 0.0, "end": 1.0, "text": "おはよう"},
                    {"start": 2.1, "end": 3.2, "text": "今日は晴れだ"},
                ],
            },
        ),
        ("POST", "/api/cues/merge"): rec(
            "POST",
            "/api/cues/merge",
            {"count": 1, "index": 0, "can_undo": True, "undo_label": "合并 2 条字幕"},
        ),
        ("POST", "/api/cues/0/split"): rec(
            "POST",
            "/api/cues/0/split",
            {"count": 2, "index": 0, "new_index": 1, "can_undo": True, "undo_label": "切割第 1 条"},
        ),
        ("DELETE", "/api/cues/1"): rec(
            "DELETE",
            "/api/cues/1",
            {"count": 1, "removed": 1, "can_undo": True, "undo_label": "删除第 2 条"},
        ),
        ("POST", "/api/cues/delete"): rec(
            "POST",
            "/api/cues/delete",
            {"count": 0, "removed": 2, "can_undo": True, "undo_label": "删除 2 条字幕"},
        ),
        ("POST", "/api/cues/1/insert"): rec(
            "POST",
            "/api/cues/1/insert",
            {"count": 3, "index": 1, "can_undo": True, "undo_label": "插入第 2 条"},
        ),
    }
    path = _runtime(tmp_path, server)

    assert (
        kikusub.main(
            ["edit", "2", "--text", "今日は晴れだ", "--start", "2.1", "--end", "3.2", "--json", "--runtime", str(path)]
        )
        == 0
    )
    out = json.loads(capsys.readouterr().out)
    assert out["index"] == 2
    assert out["cue"]["text"] == "今日は晴れだ"
    assert calls[-1] == ("PATCH", "/api/cues/1", {"text": "今日は晴れだ", "start": 2.1, "end": 3.2})

    assert kikusub.main(["merge", "1", "2", "--json", "--runtime", str(path)]) == 0
    out = json.loads(capsys.readouterr().out)
    assert out["index"] == 1
    assert calls[-1] == ("POST", "/api/cues/merge", {"indices": [0, 1]})

    assert kikusub.main(["split", "1", "--at", "0.5", "--json", "--runtime", str(path)]) == 0
    out = json.loads(capsys.readouterr().out)
    assert out["index"] == 1 and out["new_index"] == 2
    assert calls[-1] == ("POST", "/api/cues/0/split", {"at": 0.5})

    assert kikusub.main(["delete", "2", "--json", "--runtime", str(path)]) == 0
    capsys.readouterr()
    assert calls[-1] == ("DELETE", "/api/cues/1", None)

    assert kikusub.main(["delete", "1", "2", "--json", "--runtime", str(path)]) == 0
    capsys.readouterr()
    assert calls[-1] == ("POST", "/api/cues/delete", {"indices": [0, 1]})

    assert (
        kikusub.main(
            ["insert", "--after", "1", "--start", "1.2", "--end", "1.8", "--text", "追加", "--json", "--runtime", str(path)]
        )
        == 0
    )
    out = json.loads(capsys.readouterr().out)
    assert out["index"] == 2
    assert calls[-1] == ("POST", "/api/cues/1/insert", {"index": 1, "start": 1.2, "end": 1.8, "text": "追加"})


def test_sensitive_mode_blocks_plaintext_edit_and_insert(server, tmp_path, capsys):
    """sensitive 模式下禁止命令行明文 --text 写字幕，但允许时间/结构/删改且零回显正文。"""
    secret = "SENSITIVE_TEXT_SHOULD_NOT_ECHO"
    _Handler.routes = {
        ("GET", "/api/health"): lambda h, b: (200, {"ok": True}),
        ("GET", "/api/session/mode"): lambda h, b: (200, {"mode": "sensitive", "sensitive": True}),
        ("PATCH", "/api/cues/0"): lambda h, b: (
            200,
            {
                "count": 1,
                "can_undo": True,
                "undo_label": "调整第 1 条时间",
                "cues": [{"start": 0.2, "end": 1.2, "text": secret}],
            },
        ),
    }
    path = _runtime(tmp_path, server)

    # 明文 --text 必须被拦
    assert kikusub.main(["edit", "1", "--text", "forbidden", "--runtime", str(path)]) == 2
    assert "sensitive" in capsys.readouterr().err

    assert (
        kikusub.main(
            ["insert", "--after", "0", "--start", "0.1", "--end", "0.5", "--text", "forbidden", "--runtime", str(path)]
        )
        == 2
    )
    assert "sensitive" in capsys.readouterr().err

    # 仅调时间允许，且 stdout 零泄露原句正文
    assert kikusub.main(["edit", "1", "--start", "0.2", "--end", "1.2", "--json", "--runtime", str(path)]) == 0
    out = capsys.readouterr().out
    assert secret not in out
    parsed = json.loads(out)
    assert parsed["redacted"] is True
    assert "text" not in parsed["cue"]
    assert parsed["cue"]["char_count"] == len(secret)


def _filler_hits() -> list[dict]:
    return [
        {
            "index": 4,
            "before": "あー、そうそうそうそうそう",
            "after": "そうそうそうそうそう",
            "removed": ["あー"],
        },
        {
            "index": 6,
            "before": "あー、ダメダメ",
            "after": "ダメダメ",
            "removed": ["あー"],
        },
        {
            "index": 7,
            "before": "あー、ちょっと我慢して…",
            "after": "ちょっと我慢して…",
            "removed": ["あー"],
        },
    ]


def _filler_response(**overrides) -> dict:
    base = {
        "applied": False,
        "dry_run": True,
        "tier": "safe",
        "range": {"from": 1, "to": 291},
        "total_in_scope": 291,
        "count": 291,
        "changed": [4, 6, 7],
        "applied_indices": [],
        "removed": 3,
        "label": "",
        "can_undo": True,
        "undo_label": "导入字幕",
        "words": {"extra": 1, "muted": 1},
        "scope": None,
        "hits": _filler_hits(),
        "samples": [
            {
                "index": item["index"] + 1,
                "before": item["before"],
                "after": item["after"],
                "removed": item["removed"],
            }
            for item in _filler_hits()
        ],
        "sensitive": False,
        "redacted": False,
    }
    base.update(overrides)
    return base


def test_clean_fillers_preview_is_default_and_forwards_tier(server, tmp_path, capsys):
    calls: list[dict] = []

    def clean(headers, body):
        _assert_auth(headers)
        calls.append(body)
        return 200, _filler_response()

    _Handler.routes = {
        ("GET", "/api/health"): lambda h, b: (200, {"ok": True}),
        ("GET", "/api/session/mode"): lambda h, b: (200, {"mode": "standard", "sensitive": False}),
        ("POST", "/api/cues/clean-fillers"): clean,
    }
    rt = _runtime(tmp_path, server)

    assert kikusub.main(["clean-fillers", "--json", "--runtime", str(rt)]) == 0
    payload = json.loads(capsys.readouterr().out)
    # 未传 --apply = 预览；`indices` 不传 = 全量（不塞这个字段，别让后端以为「一条都不选」）
    assert calls[0]["dry_run"] is True
    assert calls[0]["tier"] == "safe"
    assert "indices" not in calls[0]
    assert payload["dry_run"] is True
    assert payload["hit_count"] == 3
    assert payload["removed_count"] == 3
    assert payload["hits"][0]["removed"] == ["あー"]
    assert payload["redacted"] is False
    assert payload["mode"] == "standard"

    # --tier all 原样透传
    assert kikusub.main(["clean-fillers", "--tier", "all", "--json", "--runtime", str(rt)]) == 0
    capsys.readouterr()
    assert calls[1]["tier"] == "all"

    # --apply 才写回
    assert kikusub.main(["clean-fillers", "--apply", "--json", "--runtime", str(rt)]) == 0
    capsys.readouterr()
    assert calls[2]["dry_run"] is False


def test_clean_fillers_indices_are_one_based_in_cli(server, tmp_path, capsys):
    """CLI 的条号是 1 基（用户看到的那一列），接口收 0 基下标。"""
    seen: list[dict] = []

    def clean(headers, body):
        _assert_auth(headers)
        seen.append(body)
        return 200, _filler_response(applied=True, dry_run=False, applied_indices=[11, 39, 40, 41])

    _Handler.routes = {
        ("GET", "/api/health"): lambda h, b: (200, {"ok": True}),
        ("GET", "/api/session/mode"): lambda h, b: (200, {"mode": "standard", "sensitive": False}),
        ("POST", "/api/cues/clean-fillers"): clean,
    }
    rt = _runtime(tmp_path, server)
    assert (
        kikusub.main(
            ["clean-fillers", "--indices", "12,40-44", "--apply", "--json", "--runtime", str(rt)]
        )
        == 0
    )
    payload = json.loads(capsys.readouterr().out)
    # 12 → 11；40-44 含端点 → 39,40,41,42,43
    assert seen[0]["indices"] == [11, 39, 40, 41, 42, 43]
    assert seen[0]["dry_run"] is False
    # 回给人看的还是 1 基
    assert payload["requested_indices"] == [12, 40, 41, 42, 43, 44]


def test_clean_fillers_dry_run_and_apply_are_mutually_exclusive(server, tmp_path, capsys):
    _Handler.routes = {("GET", "/api/health"): lambda h, b: (200, {"ok": True})}
    rt = _runtime(tmp_path, server)
    rc = kikusub.main(
        ["clean-fillers", "--dry-run", "--apply", "--runtime", str(rt)]
    )
    assert rc != 0
    assert "--dry-run 与 --apply" in capsys.readouterr().err


def test_clean_fillers_bad_indices_are_rejected_locally(server, tmp_path, capsys):
    """条号写错就本地拒掉，不发请求（少一次把整片清错的机会）。"""
    called: list[str] = []

    def clean(headers, body):
        called.append("hit")
        return 200, _filler_response()

    _Handler.routes = {
        ("GET", "/api/health"): lambda h, b: (200, {"ok": True}),
        ("POST", "/api/cues/clean-fillers"): clean,
    }
    rt = _runtime(tmp_path, server)
    rc = kikusub.main(["clean-fillers", "--indices", "0", "--runtime", str(rt)])
    assert rc != 0
    assert "条号必须 >= 1" in capsys.readouterr().err
    assert called == []


def test_clean_fillers_sensitive_only_returns_counts(server, tmp_path, capsys):
    """sensitive 模式：JSON 里连 hits / samples 都不给，只留结构与统计。"""
    _Handler.routes = {
        ("GET", "/api/health"): lambda h, b: (200, {"ok": True}),
        ("GET", "/api/session/mode"): lambda h, b: (200, {"mode": "sensitive", "sensitive": True}),
        ("POST", "/api/cues/clean-fillers"): lambda h, b: (
            200,
            _filler_response(
                sensitive=True,
                redacted=True,
                hits=[{"index": 4, "removed_count": 1}],
                samples=[],
            ),
        ),
    }
    rt = _runtime(tmp_path, server)
    assert kikusub.main(["clean-fillers", "--json", "--runtime", str(rt)]) == 0
    out = capsys.readouterr().out
    payload = json.loads(out)
    assert payload["redacted"] is True
    assert payload["mode"] == "sensitive"
    assert payload["hit_count"] == 3
    assert "hits" not in payload and "samples" not in payload
    for forbidden in ("あー", "ダメダメ", "そうそう", "気持ちいい"):
        assert forbidden not in out

    # 人眼路径也不能回显正文
    assert kikusub.main(["clean-fillers", "--runtime", str(rt)]) == 0
    cap = capsys.readouterr().out
    assert "敏感隔离" in cap
    for forbidden in ("あー", "ダメダメ", "そうそう"):
        assert forbidden not in cap


def test_fillers_list_standard_shows_words(server, tmp_path, capsys):
    _Handler.routes = {
        ("GET", "/api/health"): lambda h, b: (200, {"ok": True}),
        ("GET", "/api/session/mode"): lambda h, b: (200, {"mode": "standard", "sensitive": False}),
        ("GET", "/api/fillers"): lambda h, b: (
            200,
            {
                "extra": ["うぅ"],
                "muted": ["あー"],
                "extra_count": 1,
                "muted_count": 1,
                "builtin": {"safe_count": 32, "sensitive_count": 12},
                "redacted": False,
            },
        ),
    }
    rt = _runtime(tmp_path, server)
    assert kikusub.main(["fillers", "list", "--json", "--runtime", str(rt)]) == 0
    payload = json.loads(capsys.readouterr().out)
    assert payload["extra"] == ["うぅ"]
    assert payload["muted"] == ["あー"]
    assert payload["builtin"]["safe_count"] == 32
    assert payload["redacted"] is False

    assert kikusub.main(["fillers", "list", "--runtime", str(rt)]) == 0
    out = capsys.readouterr().out
    assert "自加 1 条" in out and "别删 1 条" in out
    assert "うぅ" in out and "あー" in out


def test_fillers_list_sensitive_hides_words(server, tmp_path, capsys):
    _Handler.routes = {
        ("GET", "/api/health"): lambda h, b: (200, {"ok": True}),
        ("GET", "/api/session/mode"): lambda h, b: (200, {"mode": "sensitive", "sensitive": True}),
        ("GET", "/api/fillers"): lambda h, b: (
            200,
            {
                "extra": [],
                "muted": [],
                "extra_count": 2,
                "muted_count": 3,
                "builtin": {"safe_count": 32, "sensitive_count": 12},
                "redacted": True,
            },
        ),
    }
    rt = _runtime(tmp_path, server)
    assert kikusub.main(["fillers", "list", "--json", "--runtime", str(rt)]) == 0
    payload = json.loads(capsys.readouterr().out)
    assert payload["extra"] == [] and payload["muted"] == []
    assert payload["extra_count"] == 2 and payload["muted_count"] == 3
    assert payload["mode"] == "sensitive"

    assert kikusub.main(["fillers", "list", "--runtime", str(rt)]) == 0
    out = capsys.readouterr().out
    assert "敏感脱敏" in out
    assert "自加 2 条" in out and "别删 3 条" in out


def test_fillers_add_has_no_tier_and_joins_safe_list(server, tmp_path, capsys):
    """`add` 没有 `--tier`：新加的词一律进 `extra`（= 安全档）。"""
    saved: list[dict] = []

    def post_fillers(headers, body):
        _assert_auth(headers)
        saved.append(body)
        return 200, {
            "extra": list(body.get("extra") or []),
            "muted": list(body.get("muted") or []),
            "extra_count": len(body.get("extra") or []),
            "muted_count": len(body.get("muted") or []),
            "builtin": {"safe_count": 32, "sensitive_count": 12},
            "redacted": False,
        }

    _Handler.routes = {
        ("GET", "/api/health"): lambda h, b: (200, {"ok": True}),
        ("GET", "/api/session/mode"): lambda h, b: (200, {"mode": "standard", "sensitive": False}),
        ("GET", "/api/fillers"): lambda h, b: (
            200,
            {
                "extra": ["うぅ"],
                "muted": [],
                "extra_count": 1,
                "muted_count": 0,
                "builtin": {"safe_count": 32, "sensitive_count": 12},
                "redacted": False,
            },
        ),
        ("POST", "/api/fillers"): post_fillers,
    }
    rt = _runtime(tmp_path, server)
    assert kikusub.main(["fillers", "add", "あむ", "--json", "--runtime", str(rt)]) == 0
    payload = json.loads(capsys.readouterr().out)
    assert payload["term"] == "あむ"
    assert payload["tier"] == "safe"
    assert payload["added"] is True
    # 新增的是追加，不是整段替换掉既有词
    assert saved[0] == {"extra": ["うぅ", "あむ"]}

    # `--tier` 在这个子命令上不存在（schema 里没有 tier 字段，命令行也不该有）
    with pytest.raises(SystemExit):
        kikusub.main(["fillers", "add", "え", "--tier", "safe", "--runtime", str(rt)])


def test_fillers_add_rejected_in_sensitive_mode(server, tmp_path, capsys):
    """sensitive 模式禁止明文传词条（照抄 `glossary add` 的既有守卫）。"""
    called: list[str] = []

    def post_fillers(headers, body):
        called.append("hit")
        return 200, {}

    _Handler.routes = {
        ("GET", "/api/health"): lambda h, b: (200, {"ok": True}),
        ("GET", "/api/session/mode"): lambda h, b: (200, {"mode": "sensitive", "sensitive": True}),
        ("POST", "/api/fillers"): post_fillers,
    }
    rt = _runtime(tmp_path, server)
    rc = kikusub.main(["fillers", "add", "うぅ", "--runtime", str(rt)])
    assert rc != 0
    assert "敏感隔离模式" in capsys.readouterr().err
    assert called == []


def test_fillers_mute_moves_word_out_of_extra(server, tmp_path, capsys):
    """`mute` 把词从 `extra` 挪进 `muted`：既留 extra 又留 muted 会让面板一直显示可删。"""
    saved: list[dict] = []

    def post_fillers(headers, body):
        _assert_auth(headers)
        saved.append(body)
        return 200, {
            "extra": list(body.get("extra") or []),
            "muted": list(body.get("muted") or []),
            "extra_count": len(body.get("extra") or []),
            "muted_count": len(body.get("muted") or []),
            "redacted": False,
        }

    _Handler.routes = {
        ("GET", "/api/health"): lambda h, b: (200, {"ok": True}),
        ("GET", "/api/session/mode"): lambda h, b: (200, {"mode": "standard", "sensitive": False}),
        ("GET", "/api/fillers"): lambda h, b: (
            200,
            {
                "extra": ["あー", "うぅ"],
                "muted": [],
                "extra_count": 2,
                "muted_count": 0,
                "builtin": {"safe_count": 32, "sensitive_count": 12},
                "redacted": False,
            },
        ),
        ("POST", "/api/fillers"): post_fillers,
    }
    rt = _runtime(tmp_path, server)
    assert kikusub.main(["fillers", "mute", "あー", "--json", "--runtime", str(rt)]) == 0
    payload = json.loads(capsys.readouterr().out)
    assert payload["action"] == "mute"
    assert saved[0] == {"muted": ["あー"], "extra": ["うぅ"]}
    assert payload["muted_count"] == 1

    # unmute 只动 muted，不碰 extra
    assert kikusub.main(["fillers", "unmute", "あー", "--json", "--runtime", str(rt)]) == 0
    capsys.readouterr()
    assert saved[1] == {"muted": []}

    # remove 两个列表都清
    assert kikusub.main(["fillers", "remove", "うぅ", "--json", "--runtime", str(rt)]) == 0
    capsys.readouterr()
    assert saved[2] == {"extra": ["あー"], "muted": []}


def test_clean_fillers_and_fillers_against_real_server(tmp_path, capsys, monkeypatch):
    """真 sidecar（TestClient 桥）跑一遍：预览 → 加词 → 命中减少 → 应用 → 一步撤回。

    打桩只能证明「CLI 发的字段对」，这条证明「字段对而且真的改变了工作区」。
    """
    import http.server
    import threading

    from fastapi.testclient import TestClient

    from server.app import create_app
    from server.config import ServerConfig

    monkeypatch.setenv("KIKUSUB_LEXICON_PATH", str(tmp_path / "lexicon.json"))
    token = "cli-filler-tok"
    app = create_app(
        ServerConfig(token=token, output_dir=tmp_path, settings_path=tmp_path / "settings.json")
    )
    media = tmp_path / "movie.mp4"
    media.write_bytes(b"fake-video")
    session = app.state.sessions.get("cli-filler-session")
    session.media_path = str(media)
    test_client = TestClient(app)
    # CLI 会带 X-Kikusub-Session，播种时必须用同一个 sessionId，否则种到另一个会话里去了。
    auth = {"Authorization": f"Bearer {token}", "X-Kikusub-Session": session.id}
    test_client.post(
        "/api/cues",
        headers=auth,
        json={
            "cues": [
                {"start": 0.0, "end": 1.2, "text": "あー、ダメダメ"},
                {"start": 1.5, "end": 2.7, "text": "あー、そうそう"},
                {"start": 3.0, "end": 4.2, "text": "はぁ、マゾせーし…"},
                {"start": 4.5, "end": 5.7, "text": "あーそうだよね"},
            ]
        },
    )

    class _Bridge(http.server.BaseHTTPRequestHandler):
        def _proxy(self, method: str) -> None:
            length = int(self.headers.get("Content-Length") or 0)
            body = self.rfile.read(length) if length > 0 else b""
            hdrs = {
                k: v for k, v in self.headers.items() if k.lower() not in {"host", "content-length"}
            }
            resp = test_client.request(method, self.path, content=body, headers=hdrs)
            self.send_response(resp.status_code)
            self.send_header("Content-Type", resp.headers.get("content-type", "application/json"))
            self.send_header("Content-Length", str(len(resp.content)))
            self.end_headers()
            self.wfile.write(resp.content)

        def do_GET(self):
            self._proxy("GET")

        def do_POST(self):
            self._proxy("POST")

        def log_message(self, *args):
            return

    srv = http.server.ThreadingHTTPServer(("127.0.0.1", 0), _Bridge)
    thread = threading.Thread(target=srv.serve_forever, daemon=True)
    thread.start()
    rt = tmp_path / "runtime-live.json"
    rt.write_text(
        json.dumps(
            {
                "app": "KikuSub",
                "port": srv.server_address[1],
                "token": token,
                "pid": os.getpid(),
                "session_id": session.id,
                "api_version": "9.9.9",
            }
        ),
        encoding="utf-8",
    )
    try:
        # 1. 预览：安全档命中 3 条（第 4 条 `あーそう` 无边界，不动）
        assert kikusub.main(["clean-fillers", "--json", "--runtime", str(rt)]) == 0
        preview = json.loads(capsys.readouterr().out)
        assert preview["hit_count"] == 3
        assert preview["changed"] == [0, 1, 2]
        assert preview["hits"][0]["after"] == "ダメダメ"
        assert preview["hits"][0]["index_1based"] == preview["hits"][0]["index"] + 1

        # 2. 「以后别删 はぁ」→ 命中从 3 条掉到 2 条，且那条不再出现在 changed 里
        assert kikusub.main(["fillers", "mute", "はぁ", "--json", "--runtime", str(rt)]) == 0
        after_mute = json.loads(capsys.readouterr().out)
        assert after_mute["action"] == "mute"
        assert kikusub.main(["clean-fillers", "--json", "--runtime", str(rt)]) == 0
        narrowed = json.loads(capsys.readouterr().out)
        assert narrowed["changed"] == [0, 1]
        assert narrowed["hit_count"] == 2

        # 3. 应用（只应用第 2 条，模拟人审取消勾选其余命中）
        assert (
            kikusub.main(
                ["clean-fillers", "--indices", "2", "--apply", "--json", "--runtime", str(rt)]
            )
            == 0
        )
        applied = json.loads(capsys.readouterr().out)
        assert applied["applied"] is True
        assert applied["applied_indices"] == [1]
        cues = test_client.get("/api/cues", headers=auth).json()["cues"]
        assert cues[1]["text"] == "そうそう"
        assert cues[0]["text"] == "あー、ダメダメ"  # 没勾的那条原样
        assert cues[2]["text"] == "はぁ、マゾせーし…"  # muted 的一条原样
        # 时间码一条不动
        assert (cues[1]["start"], cues[1]["end"]) == (1.5, 2.7)

        # 4. 一步撤回
        assert kikusub.main(["undo", "--json", "--runtime", str(rt)]) == 0
        capsys.readouterr()
        cues = test_client.get("/api/cues", headers=auth).json()["cues"]
        assert cues[1]["text"] == "あー、そうそう"

        # 5. fillers list 读回来（本机 sidecar 是 standard 模式）
        assert kikusub.main(["fillers", "list", "--json", "--runtime", str(rt)]) == 0
        listed = json.loads(capsys.readouterr().out)
        assert listed["muted"] == ["はぁ"]
    finally:
        srv.shutdown()
        srv.server_close()


def _lexicon_card(**overrides) -> dict:
    card = {
        "id": "lex_3f9a1c02",
        "term": "ギンギン",
        "reading": "ぎんぎん",
        "romaji": "gingin",
        "meaning": "硬邦邦的",
        "preferred_zh": "涨得好硬",
        "wrong_forms": ["kingking", "キンキン"],
        "kind": "mishearing",
        "examples": [],
    }
    card.update(overrides)
    return card


def test_lexicon_search_standard_prints_table(server, tmp_path, capsys):
    calls: list[dict] = []

    def search(headers, body):
        _assert_auth(headers)
        calls.append(body)
        return 200, {"items": [_lexicon_card()], "total": 1}

    _Handler.routes = {
        ("GET", "/api/health"): lambda h, b: (200, {"ok": True}),
        ("GET", "/api/session/mode"): lambda h, b: (200, {"mode": "standard", "sensitive": False}),
        ("POST", "/api/lexicon/search"): search,
    }
    rt = _runtime(tmp_path, server)

    assert kikusub.main(["lexicon", "search", "ギンギン", "--json", "--runtime", str(rt)]) == 0
    payload = json.loads(capsys.readouterr().out)
    assert calls[0]["query"] == "ギンギン"
    assert payload["total"] == 1
    assert payload["items"][0]["term"] == "ギンギン"
    assert payload["items"][0]["wrong_forms"] == ["kingking", "キンキン"]

    assert kikusub.main(["lexicon", "search", "ギンギン", "--runtime", str(rt)]) == 0
    out = capsys.readouterr().out
    assert "ギンギン" in out and "kingking" in out
    assert "共 1 张命中" in out


def test_lexicon_search_sensitive_returns_counts_and_ids_only(server, tmp_path, capsys):
    _Handler.routes = {
        ("GET", "/api/health"): lambda h, b: (200, {"ok": True}),
        ("GET", "/api/session/mode"): lambda h, b: (200, {"mode": "sensitive", "sensitive": True}),
        ("POST", "/api/lexicon/search"): lambda h, b: (
            200,
            {"items": [_lexicon_card()], "total": 1},
        ),
    }
    rt = _runtime(tmp_path, server)

    assert kikusub.main(["lexicon", "search", "ギンギン", "--json", "--runtime", str(rt)]) == 0
    payload = json.loads(capsys.readouterr().out)
    assert payload["redacted"] is True
    assert payload["mode"] == "sensitive"
    assert payload["ids"] == ["lex_3f9a1c02"]
    assert payload["count"] == 1
    assert "items" not in payload

    assert kikusub.main(["lexicon", "search", "ギンギン", "--runtime", str(rt)]) == 0
    cap = capsys.readouterr()
    assert "敏感脱敏" in cap.out
    for forbidden in ("ギンギン", "kingking", "硬邦邦"):
        assert forbidden not in cap.out


def test_lexicon_search_out_writes_file_and_hides_body(server, tmp_path, capsys):
    _Handler.routes = {
        ("GET", "/api/health"): lambda h, b: (200, {"ok": True}),
        ("GET", "/api/session/mode"): lambda h, b: (200, {"mode": "sensitive", "sensitive": True}),
        ("POST", "/api/lexicon/search"): lambda h, b: (
            200,
            {"items": [_lexicon_card()], "total": 1},
        ),
    }
    rt = _runtime(tmp_path, server)
    out = tmp_path / "hits.json"
    assert (
        kikusub.main(
            ["lexicon", "search", "ギンギン", "--out", str(out), "--runtime", str(rt)]
        )
        == 0
    )
    cap = capsys.readouterr()
    assert "ギンギン" not in cap.out
    saved = json.loads(out.read_text(encoding="utf-8"))
    assert saved["items"][0]["term"] == "ギンギン"


def test_lexicon_add_posts_card(server, tmp_path, capsys):
    calls: list[dict] = []

    def add_card(headers, body):
        _assert_auth(headers)
        calls.append(body)
        card = {"id": "lex_1", **body["card"], "reading": "ぎんぎん"}
        return 200, {"ok": True, "card": card, "count": 3}

    _Handler.routes = {
        ("GET", "/api/health"): lambda h, b: (200, {"ok": True}),
        ("GET", "/api/session/mode"): lambda h, b: (200, {"mode": "standard", "sensitive": False}),
        ("POST", "/api/lexicon/cards"): add_card,
    }
    rt = _runtime(tmp_path, server)
    assert (
        kikusub.main(
            [
                "lexicon",
                "add",
                "--term",
                "ギンギン",
                "--romaji",
                "gingin",
                "--meaning",
                "硬邦邦的",
                "--wrong",
                "kingking,キンキン",
                "--example",
                "変態ちんぽ　ギンギンしてる",
                "--source",
                "DASS-657 01:23:41",
                "--json",
                "--runtime",
                str(rt),
            ]
        )
        == 0
    )
    payload = json.loads(capsys.readouterr().out)
    body = calls[0]["card"]
    assert body["term"] == "ギンギン"
    assert body["wrong_forms"] == ["kingking", "キンキン"]
    assert body["examples"][0]["source"] == "DASS-657 01:23:41"
    assert body["kind"] == "mishearing"
    assert payload["id"] == "lex_1"
    assert payload["reading"] == "ぎんぎん"
    assert payload["count"] == 3


def test_lexicon_add_rejected_in_sensitive_mode(server, tmp_path, capsys):
    called = {"n": 0}

    def add_card(headers, body):
        called["n"] += 1
        return 200, {"ok": True, "card": {}, "count": 0}

    _Handler.routes = {
        ("GET", "/api/health"): lambda h, b: (200, {"ok": True}),
        ("GET", "/api/session/mode"): lambda h, b: (200, {"mode": "sensitive", "sensitive": True}),
        ("POST", "/api/lexicon/cards"): add_card,
    }
    rt = _runtime(tmp_path, server)
    rc = kikusub.main(
        ["lexicon", "add", "--term", "ギンギン", "--meaning", "硬邦邦的", "--runtime", str(rt)]
    )
    assert rc == 2
    assert called["n"] == 0
    io = capsys.readouterr()
    assert io.out == ""
    assert "敏感隔离" in io.err
    assert "フィ" not in io.err


def test_lexicon_add_file_imports_cards(server, tmp_path, capsys):
    posts: list[dict] = []

    def import_cards(headers, body):
        _assert_auth(headers)
        posts.append(body)
        return 200, {"imported": 2, "skipped": 1, "count": 5}

    _Handler.routes = {
        ("GET", "/api/health"): lambda h, b: (200, {"ok": True}),
        ("GET", "/api/session/mode"): lambda h, b: (200, {"mode": "sensitive", "sensitive": True}),
        ("POST", "/api/lexicon/import"): import_cards,
    }
    rt = _runtime(tmp_path, server)
    src = tmp_path / "cards.json"
    src.write_text(
        json.dumps({"cards": [_lexicon_card(), {"term": "ぐちゅぐちゅ"}]}, ensure_ascii=False),
        encoding="utf-8",
    )
    assert (
        kikusub.main(["lexicon", "add", "--file", str(src), "--json", "--runtime", str(rt)]) == 0
    )
    payload = json.loads(capsys.readouterr().out)
    assert posts[0]["payload"]["cards"][0]["term"] == "ギンギン"
    assert payload["imported"] == 2
    assert payload["skipped"] == 1
    assert payload["count"] == 5
    assert payload["redacted"] is True


def test_lexicon_export_requires_out_and_reports_path(server, tmp_path, capsys):
    target = tmp_path / "lex.json"

    def export(headers, body):
        _assert_auth(headers)
        return 200, {
            "path": str(target),
            "format": "json",
            "count": 7,
            "bytes": 1234,
            "redacted": False,
        }

    _Handler.routes = {
        ("GET", "/api/health"): lambda h, b: (200, {"ok": True}),
        ("GET", "/api/session/mode"): lambda h, b: (200, {"mode": "standard", "sensitive": False}),
        ("GET", "/api/lexicon/export"): export,
    }
    rt = _runtime(tmp_path, server)

    # 不给 --out 是本地的用法错误：CLI 先拦，不发请求
    assert kikusub.main(["lexicon", "export", "--runtime", str(rt)]) == 2
    err = capsys.readouterr().err
    assert "--out" in err

    assert (
        kikusub.main(["lexicon", "export", "--out", str(target), "--json", "--runtime", str(rt)])
        == 0
    )
    payload = json.loads(capsys.readouterr().out)
    assert payload["path"] == str(target)
    assert payload["count"] == 7
    assert payload["bytes"] == 1234
    assert payload["redacted"] is False


def test_lexicon_export_sensitive_reports_no_body(server, tmp_path, capsys):
    target = tmp_path / "lex.csv"

    def export(headers, body):
        return 200, {
            "path": str(target),
            "format": "csv",
            "count": 2,
            "bytes": 99,
            "redacted": True,
        }

    _Handler.routes = {
        ("GET", "/api/health"): lambda h, b: (200, {"ok": True}),
        ("GET", "/api/session/mode"): lambda h, b: (200, {"mode": "sensitive", "sensitive": True}),
        ("GET", "/api/lexicon/export"): export,
    }
    rt = _runtime(tmp_path, server)
    assert (
        kikusub.main(
            [
                "lexicon",
                "export",
                "--out",
                str(target),
                "--format",
                "csv",
                "--runtime",
                str(rt),
            ]
        )
        == 0
    )
    out = capsys.readouterr().out
    assert "敏感脱敏" in out
    assert "未回显到终端" in out


def test_lexicon_match_reads_cues_in_span(server, tmp_path, capsys):
    calls: list[dict] = []

    def match(headers, body):
        _assert_auth(headers)
        calls.append(body)
        return 200, {
            "count": 1,
            "total": 1,
            "items": [
                {
                    "id": "lex_3f9a1c02",
                    "term": "ギンギン",
                    "matched": "kingking",
                    "kind": "mishearing",
                    "count": 2,
                    "preferred_zh": "涨得好硬",
                }
            ],
        }

    _Handler.routes = {
        ("GET", "/api/health"): lambda h, b: (200, {"ok": True}),
        ("GET", "/api/session/mode"): lambda h, b: (200, {"mode": "standard", "sensitive": False}),
        ("GET", "/api/cues"): lambda h, b: (
            200,
            {
                "count": 3,
                "cues": [
                    {"start": 0.0, "end": 1.0, "text": "一"},
                    {"start": 1.0, "end": 2.0, "text": "kingking してる"},
                    {"start": 2.0, "end": 3.0, "text": "三"},
                ],
            },
        ),
        ("POST", "/api/lexicon/match"): match,
    }
    rt = _runtime(tmp_path, server)
    assert (
        kikusub.main(
            ["lexicon", "match", "--from", "2", "--to", "3", "--json", "--runtime", str(rt)]
        )
        == 0
    )
    payload = json.loads(capsys.readouterr().out)
    assert calls[0]["texts"] == ["kingking してる", "三"]
    assert payload["count"] == 1
    assert payload["items"][0]["matched"] == "kingking"
    assert payload["items"][0]["preferred_zh"] == "涨得好硬"
    assert payload["redacted"] is False


def test_lexicon_match_file_bypasses_cues(server, tmp_path, capsys):
    calls: list[dict] = []

    def match(headers, body):
        calls.append(body)
        return 200, {"count": 0, "total": 0, "items": []}

    _Handler.routes = {
        ("GET", "/api/health"): lambda h, b: (200, {"ok": True}),
        ("GET", "/api/session/mode"): lambda h, b: (200, {"mode": "standard", "sensitive": False}),
        ("POST", "/api/lexicon/match"): match,
    }
    rt = _runtime(tmp_path, server)
    src = tmp_path / "lines.txt"
    src.write_text("行一\n\n行二\n", encoding="utf-8")
    assert (
        kikusub.main(["lexicon", "match", "--file", str(src), "--json", "--runtime", str(rt)]) == 0
    )
    assert calls[0]["texts"] == ["行一", "行二"]


def test_lexicon_match_sensitive_hides_terms(server, tmp_path, capsys):
    _Handler.routes = {
        ("GET", "/api/health"): lambda h, b: (200, {"ok": True}),
        ("GET", "/api/session/mode"): lambda h, b: (200, {"mode": "sensitive", "sensitive": True}),
        ("POST", "/api/lexicon/match"): lambda h, b: (
            200,
            {
                "count": 1,
                "total": 1,
                "items": [
                    {
                        "id": "lex_1",
                        "term": "ギンギン",
                        "matched": "kingking",
                        "kind": "mishearing",
                        "count": 2,
                    }
                ],
            },
        ),
    }
    rt = _runtime(tmp_path, server)
    src = tmp_path / "lines.txt"
    src.write_text("kingking してる\n", encoding="utf-8")
    assert (
        kikusub.main(["lexicon", "match", "--file", str(src), "--json", "--runtime", str(rt)]) == 0
    )
    payload = json.loads(capsys.readouterr().out)
    assert payload["redacted"] is True
    assert payload["items"][0]["term"] == ""
    assert payload["items"][0]["matched"] == ""
    assert payload["items"][0]["id"] == "lex_1"

    assert (
        kikusub.main(["lexicon", "match", "--file", str(src), "--runtime", str(rt)]) == 0
    )
    out = capsys.readouterr().out
    assert "ギンギン" not in out and "kingking" not in out
    assert "敏感脱敏" in out


def test_lexicon_against_real_server(tmp_path, capsys, monkeypatch):
    """真 sidecar（TestClient 桥）：收录 → 罗马音搜到 → match 命中 → 导出落文件。"""
    import http.server
    import threading

    from fastapi.testclient import TestClient

    from server.app import create_app
    from server.config import ServerConfig

    monkeypatch.setenv("KIKUSUB_LEXICON_PATH", str(tmp_path / "lexicon.json"))
    token = "cli-lexicon-tok"
    app = create_app(
        ServerConfig(token=token, output_dir=tmp_path, settings_path=tmp_path / "settings.json")
    )
    media = tmp_path / "movie.mp4"
    media.write_bytes(b"fake-video")
    session = app.state.sessions.get("cli-lexicon-session")
    session.media_path = str(media)
    test_client = TestClient(app)
    auth = {"Authorization": f"Bearer {token}", "X-Kikusub-Session": session.id}
    test_client.post(
        "/api/cues",
        headers=auth,
        json={
            "cues": [
                {"start": 0.0, "end": 1.2, "text": "変態ちんぽ　ギンギンしてる"},
                {"start": 1.5, "end": 2.7, "text": "あの kingking やばい"},
            ]
        },
    )

    class _Bridge(http.server.BaseHTTPRequestHandler):
        def _proxy(self, method: str) -> None:
            length = int(self.headers.get("Content-Length") or 0)
            body = self.rfile.read(length) if length > 0 else b""
            hdrs = {
                k: v for k, v in self.headers.items() if k.lower() not in {"host", "content-length"}
            }
            resp = test_client.request(method, self.path, content=body, headers=hdrs)
            self.send_response(resp.status_code)
            self.send_header("Content-Type", resp.headers.get("content-type", "application/json"))
            self.send_header("Content-Length", str(len(resp.content)))
            self.end_headers()
            self.wfile.write(resp.content)

        def do_GET(self):
            self._proxy("GET")

        def do_POST(self):
            self._proxy("POST")

        def log_message(self, *args):
            return

    srv = http.server.ThreadingHTTPServer(("127.0.0.1", 0), _Bridge)
    thread = threading.Thread(target=srv.serve_forever, daemon=True)
    thread.start()
    rt = tmp_path / "runtime-live.json"
    rt.write_text(
        json.dumps(
            {
                "app": "KikuSub",
                "port": srv.server_address[1],
                "token": token,
                "pid": os.getpid(),
                "session_id": session.id,
                "api_version": "9.9.9",
            }
        ),
        encoding="utf-8",
    )
    try:
        # 1. 收录：假名由罗马音自动补（前端不重复维护映射表）
        assert (
            kikusub.main(
                [
                    "lexicon",
                    "add",
                    "--term",
                    "ギンギン",
                    "--romaji",
                    "gingin",
                    "--meaning",
                    "硬邦邦的",
                    "--wrong",
                    "kingking,キンキン",
                    "--json",
                    "--runtime",
                    str(rt),
                ]
            )
            == 0
        )
        added = json.loads(capsys.readouterr().out)
        assert added["reading"] == "ぎんぎん"
        assert added["count"] == 1

        # 2. 罗马音能搜到同一张卡
        assert kikusub.main(["lexicon", "search", "gingin", "--json", "--runtime", str(rt)]) == 0
        found = json.loads(capsys.readouterr().out)
        assert found["total"] == 1
        assert found["items"][0]["term"] == "ギンギン"

        # 3. match 只按错写命中：本批次出现 1 次
        assert kikusub.main(["lexicon", "match", "--json", "--runtime", str(rt)]) == 0
        matched = json.loads(capsys.readouterr().out)
        assert matched["count"] == 1
        assert matched["items"][0]["matched"] == "kingking"
        # 第 1 条是 term 命中、第 2 条是错写命中：`count` 是本批次的总出现次数
        assert matched["items"][0]["count"] == 2
        assert matched["items"][0]["preferred_zh"] == ""

        # 4. 导出落在指定文件，响应里没有正文
        out_file = tmp_path / "export" / "lex.json"
        assert (
            kikusub.main(
                ["lexicon", "export", "--out", str(out_file), "--json", "--runtime", str(rt)]
            )
            == 0
        )
        exported = json.loads(capsys.readouterr().out)
        assert exported["count"] == 1
        assert "ギンギン" not in json.dumps(exported, ensure_ascii=False)
        saved = json.loads(out_file.read_text(encoding="utf-8"))
        assert saved["cards"][0]["term"] == "ギンギン"
    finally:
        srv.shutdown()
        srv.server_close()


def test_cues_with_b_chunks_50_and_attaches_window_gaps(server, tmp_path, capsys):
    """`cues --with-b` 硬卡 50 条分片、精确分页，并同屏附带本窗未处理 gaps（含敏感脱敏与边界保护）。"""
    many_cues = [
        {"start": float(i * 2), "end": float(i * 2 + 1.5), "text": f"台詞{i + 1}"}
        for i in range(65)
    ]
    qa_state = {
        "detached": False,
        "items": [
            {"id": "missed:1000:2000", "kind": "missed", "start": 1.0, "end": 2.0, "dur": 1.0, "status": "pending", "text": "片头空档"},
            {"id": "ensemble:10000:12000", "kind": "ensemble", "start": 10.0, "end": 12.0, "dur": 2.0, "status": "pending", "text": "副轨秘密补漏"},
            {"id": "coverage:20000:22000", "kind": "coverage", "start": 20.0, "end": 22.0, "dur": 2.0, "status": "done", "text": "已消项"},
            {"id": "dropped:15000:16000", "kind": "dropped", "start": 15.0, "end": 16.0, "dur": 1.0, "status": "pending", "text": "非空档"},
            {"id": "missed:110000:112000", "kind": "missed", "start": 110.0, "end": 112.0, "dur": 2.0, "status": "pending", "text": "窗外空档"},
        ],
        "statuses": {
            "coverage:20000:22000": {"status": "done"},
        },
    }
    mode_state = {"mode": "standard", "sensitive": False}

    _Handler.routes = {
        ("GET", "/api/health"): lambda h, b: (200, {"ok": True}),
        ("GET", "/api/session/mode"): lambda h, b: (200, dict(mode_state)),
        ("GET", "/api/cues"): lambda h, b: (200, {"count": len(many_cues), "cues": list(many_cues)}),
        ("GET", "/api/alt-review"): lambda h, b: (200, {"rows": []}),
        ("GET", "/api/qa"): lambda h, b: (200, dict(qa_state)),
    }
    path = _runtime(tmp_path, server)

    # 1) 全片 --with-b：强制截断为 50 条，且仅挂本窗 pending 的 missed/ensemble
    assert kikusub.main(["cues", "--with-b", "--no-metrics", "--json", "--runtime", str(path)]) == 0
    out1 = json.loads(capsys.readouterr().out)
    assert len(out1["items"]) == 50
    assert out1["with_b_limit"] == 50
    assert out1["truncated"] is True
    assert out1["has_more"] is True
    assert out1["next_from"] == 51
    assert out1["remaining"] == 15
    assert "advisories" not in out1
    assert [g["id"] for g in out1["gaps"]] == ["missed:1000:2000", "ensemble:10000:12000"]

    # 2) 指定 --to 60 时 remaining 按 orig_end=60 计算（=10，非 15）
    assert kikusub.main(["cues", "--with-b", "--from", "1", "--to", "60", "--no-metrics", "--json", "--runtime", str(path)]) == 0
    out2 = json.loads(capsys.readouterr().out)
    assert out2["remaining"] == 10
    assert out2["next_from"] == 51

    # 3) 只传 --from-time 不传 --to-time 时 scope_meta["end"] 为 None，不崩且包含尾部窗内空档
    assert kikusub.main(["cues", "--with-b", "--from-time", "105", "--no-metrics", "--json", "--runtime", str(path)]) == 0
    out3 = json.loads(capsys.readouterr().out)
    assert out3["truncated"] is False
    assert [g["id"] for g in out3["gaps"]] == ["missed:110000:112000"]

    # 4) 不带 --with-b：不截断，返回全部 65 条
    assert kikusub.main(["cues", "--no-metrics", "--json", "--runtime", str(path)]) == 0
    out4 = json.loads(capsys.readouterr().out)
    assert len(out4["items"]) == 65
    assert "gaps" not in out4

    # 5) detached=True 时 gaps 返回空列表
    qa_state["detached"] = True
    assert kikusub.main(["cues", "--with-b", "--no-metrics", "--json", "--runtime", str(path)]) == 0
    out5 = json.loads(capsys.readouterr().out)
    assert out5["gaps"] == []
    qa_state["detached"] = False

    # 6) sensitive 模式下 gaps 隐藏 text 并返回 char_count
    mode_state["mode"] = "sensitive"
    mode_state["sensitive"] = True
    assert kikusub.main(["cues", "--with-b", "--no-metrics", "--json", "--runtime", str(path)]) == 0
    raw6 = capsys.readouterr().out
    assert "副轨秘密补漏" not in raw6
    out6 = json.loads(raw6)
    assert len(out6["gaps"]) == 2
    assert all("text" not in g and isinstance(g.get("char_count"), int) for g in out6["gaps"])

    # 7) b_flag == "asymmetric_diff" 在常规与敏感模式下均透传且不泄正文，表格加 [!] 前缀
    _Handler.routes[("GET", "/api/alt-review")] = lambda h, b: (
        200,
        {
            "rows": [
                {
                    "kind": "diff",
                    "a_indices": [0],
                    "b_text": "そのお嬢様さまがすぐ抜けちゃう、",
                    "ratio": 0.1,
                    "b_flag": "asymmetric_diff",
                }
            ]
        },
    )
    mode_state["mode"] = "standard"
    mode_state["sensitive"] = False
    assert kikusub.main(["cues", "--with-b", "--from", "1", "--to", "2", "--no-metrics", "--json", "--runtime", str(path)]) == 0
    out_std = json.loads(capsys.readouterr().out)
    assert out_std["items"][0]["b_flag"] == "asymmetric_diff"

    assert kikusub.main(["cues", "--with-b", "--from", "1", "--to", "2", "--no-metrics", "--runtime", str(path)]) == 0
    tbl_std = capsys.readouterr().out
    assert "[!] そのお嬢様さまがすぐ抜けちゃう、" in tbl_std

    mode_state["mode"] = "sensitive"
    mode_state["sensitive"] = True
    assert kikusub.main(["cues", "--with-b", "--from", "1", "--to", "2", "--no-metrics", "--json", "--runtime", str(path)]) == 0
    raw_sens = capsys.readouterr().out
    assert "そのお嬢様" not in raw_sens
    out_sens = json.loads(raw_sens)
    assert out_sens["items"][0]["b_flag"] == "asymmetric_diff"

    assert kikusub.main(["cues", "--with-b", "--from", "1", "--to", "2", "--no-metrics", "--runtime", str(path)]) == 0
    tbl_sens = capsys.readouterr().out
    assert "そのお嬢様" not in tbl_sens
    assert "[!] [已脱敏 ·" in tbl_sens


def test_cues_with_b_passes_through_burst_cluster_reason_and_sub_spans(server, tmp_path, capsys):
    """QA 队列存在带 reason=burst-cluster 与 sub_spans 的 coverage 项时，常规与敏感模式均透传且不泄正文。"""
    mode_state = {"mode": "standard", "sensitive": False}
    qa_items = [
        {
            "id": "coverage:5000:12200",
            "kind": "coverage",
            "start": 5.0,
            "end": 12.2,
            "dur": 7.2,
            "text": "空白 18.0s 中检测到 7.2s 语音",
            "reason": "burst-cluster",
            "sub_spans": [
                {"start": 5.0, "end": 5.4, "dur": 0.4, "channel": "L"},
                {"start": 8.4, "end": 8.8, "dur": 0.4, "channel": "L"},
            ],
            "status": "pending",
        }
    ]
    _Handler.routes = {
        ("GET", "/api/health"): lambda h, b: (200, {"ok": True}),
        ("GET", "/api/session/mode"): lambda h, b: (200, dict(mode_state)),
        ("GET", "/api/cues"): lambda h, b: (
            200,
            {"cues": [{"start": 0.0, "end": 2.0, "text": "冒頭"}, {"start": 15.0, "end": 17.0, "text": "続き"}]},
        ),
        ("GET", "/api/alt-review"): lambda h, b: (200, {"rows": []}),
        ("GET", "/api/qa"): lambda h, b: (200, {"items": qa_items, "statuses": {}}),
    }
    path = _runtime(tmp_path, server)

    assert kikusub.main(["cues", "--with-b", "--no-metrics", "--json", "--runtime", str(path)]) == 0
    out_std = json.loads(capsys.readouterr().out)
    assert len(out_std["gaps"]) == 1
    g_std = out_std["gaps"][0]
    assert g_std["reason"] == "burst-cluster"
    assert len(g_std["sub_spans"]) == 2
    assert g_std["sub_spans"][0]["channel"] == "L"
    assert "start_tc" in g_std["sub_spans"][0] and "end_tc" in g_std["sub_spans"][0]

    mode_state["mode"] = "sensitive"
    mode_state["sensitive"] = True
    assert kikusub.main(["cues", "--with-b", "--no-metrics", "--json", "--runtime", str(path)]) == 0
    raw_sens = capsys.readouterr().out
    assert "空白 18.0s" not in raw_sens
    out_sens = json.loads(raw_sens)
    assert len(out_sens["gaps"]) == 1
    g_sens = out_sens["gaps"][0]
    assert "text" not in g_sens and isinstance(g_sens.get("char_count"), int)
    assert g_sens["reason"] == "burst-cluster"
    assert g_sens["sub_spans"] == g_std["sub_spans"]


def test_cues_with_b_detects_divergence_clusters_and_filters_resegmented(server, tmp_path, capsys):
    """覆盖：① 末尾需 flush 的连续 3+ 条真实听崩簇命中；② 纯断句错位过滤；③ 纯 only_a 不误报；④ sensitive 零正文且缺正文回退。"""
    mode_state = {"mode": "standard", "sensitive": False}
    cues = [
        # 1..3: 纯断句错位（单条 ratio 低，但拼接相似度 >= 0.40）→ 不应误报
        {"start": 0.0, "end": 2.0, "text": "今日はとても"},
        {"start": 2.0, "end": 4.0, "text": "いい天気なので"},
        {"start": 4.0, "end": 6.0, "text": "散歩に行こう"},
        # 4: 正常分隔
        {"start": 6.0, "end": 8.0, "text": "わかったよ"},
        # 5..7: 纯 only_a（无 diff）→ 不应误报
        {"start": 8.0, "end": 10.0, "text": "えっ本当かな"},
        {"start": 10.0, "end": 12.0, "text": "そうかもしれない"},
        {"start": 12.0, "end": 14.0, "text": "ちょっと待って"},
        # 8: 正常分隔
        {"start": 14.0, "end": 16.0, "text": "はい"},
        # 9..11: 窗口末尾真实听崩（必须依赖尾部 flush）→ 应命中
        {"start": 832.6, "end": 836.0, "text": "我慢できれいな妹が"},
        {"start": 836.0, "end": 841.0, "text": "ジャパンが鳴っている"},
        {"start": 841.0, "end": 846.6, "text": "ぜんぜん関係ない誤認識"},
    ]
    alt_rows = [
        {"a_indices": [0], "kind": "diff", "ratio": 0.25, "a_text": "今日はとても", "b_text": "いい天気なので"},
        {"a_indices": [1], "kind": "diff", "ratio": 0.25, "a_text": "いい天気なので", "b_text": "散歩に行こう"},
        {"a_indices": [2], "kind": "diff", "ratio": 0.25, "a_text": "散歩に行こう", "b_text": "今日はとても"},
        {"a_indices": [3], "kind": "same", "ratio": 1.0, "a_text": "わかったよ", "b_text": "わかったよ"},
        {"a_indices": [4], "kind": "only_a", "ratio": 0.0, "a_text": "えっ本当かな", "b_text": ""},
        {"a_indices": [5], "kind": "only_a", "ratio": 0.0, "a_text": "そうかもしれない", "b_text": ""},
        {"a_indices": [6], "kind": "only_a", "ratio": 0.0, "a_text": "ちょっと待って", "b_text": ""},
        {"a_indices": [7], "kind": "same", "ratio": 1.0, "a_text": "はい", "b_text": "はい"},
        {"a_indices": [8], "kind": "diff", "ratio": 0.12, "a_text": "我慢できれいな妹が", "b_text": "早く出してよお願い"},
        {"a_indices": [9], "kind": "diff", "ratio": 0.10, "a_text": "ジャパンが鳴っている", "b_text": "もう限界になっちゃう"},
        {"a_indices": [10], "kind": "diff", "ratio": 0.08, "a_text": "ぜんぜん関係ない誤認識", "b_text": "そのまま全部受け止めて"},
    ]
    _Handler.routes = {
        ("GET", "/api/health"): lambda h, b: (200, {"ok": True}),
        ("GET", "/api/session/mode"): lambda h, b: (200, dict(mode_state)),
        ("GET", "/api/cues"): lambda h, b: (200, {"cues": cues}),
        ("GET", "/api/alt-review"): lambda h, b: (200, {"rows": alt_rows}),
        ("GET", "/api/qa"): lambda h, b: (200, {"items": [], "statuses": {}}),
    }
    path = _runtime(tmp_path, server)

    # Standard JSON
    assert kikusub.main(["cues", "--with-b", "--no-metrics", "--json", "--runtime", str(path)]) == 0
    out_std = json.loads(capsys.readouterr().out)
    clusters = out_std["divergence_clusters"]
    assert len(clusters) == 1
    cl = clusters[0]
    assert cl["from_i"] == 9 and cl["to_i"] == 11 and cl["count"] == 3
    assert cl["start_tc"] == "13:52" and cl["end_tc"] == "14:06"
    assert cl["window_similarity"] < 0.40

    # Standard text table prints summary line
    assert kikusub.main(["cues", "--with-b", "--no-metrics", "--runtime", str(path)]) == 0
    tbl_std = capsys.readouterr().out
    assert "本窗双引擎分歧簇（1）：#9–#11 (13:52–14:06, 3条, sim=" in tbl_std

    # Sensitive mode: zero text leakage in JSON and text output
    mode_state["mode"] = "sensitive"
    mode_state["sensitive"] = True
    assert kikusub.main(["cues", "--with-b", "--no-metrics", "--json", "--runtime", str(path)]) == 0
    raw_sens = capsys.readouterr().out
    assert "我慢できれい" not in raw_sens
    assert "ジャパン" not in raw_sens
    assert "早く出してよ" not in raw_sens
    out_sens = json.loads(raw_sens)
    assert out_sens["divergence_clusters"] == clusters

    assert kikusub.main(["cues", "--with-b", "--no-metrics", "--runtime", str(path)]) == 0
    tbl_sens = capsys.readouterr().out
    assert "我慢できれい" not in tbl_sens
    assert "本窗双引擎分歧簇（1）：#9–#11" in tbl_sens

    # Fallback avg_ratio < 0.35 when texts are absent (stub data)
    stub_rows = [
        {"a_index": 8, "kind": "diff", "ratio": 0.20},
        {"a_index": 9, "kind": "diff", "ratio": 0.25},
        {"a_index": 10, "kind": "diff", "ratio": 0.30},
    ]
    stub_cues = [
        {"start": 100.0, "end": 102.0, "text": ""},
        {"start": 102.0, "end": 104.0, "text": ""},
        {"start": 104.0, "end": 106.0, "text": ""},
    ]
    for offset, c in enumerate(stub_cues, start=9):
        c["i"] = offset
    alt_map = {r["a_index"] + 1: r for r in stub_rows}
    from tools.kikusub import cmd_cues as cmd_cues_mod

    fb = cmd_cues_mod._detect_divergence_clusters(stub_cues, alt_map, sensitive=True)
    assert len(fb) == 1 and fb[0]["window_similarity"] == 0.25


def test_cues_with_translation_translate_lang_and_bookmark_1based(server, tmp_path, capsys):
    mode_state = {"mode": "standard", "sensitive": False}
    bm_state: dict = {}

    def _get_bm(h, b):
        return (200, {"bookmark": dict(bm_state)})

    def _post_bm(h, b):
        bm_state.clear()
        bm_state.update({"cue_index": b.get("cue_index", -1), "label": b.get("label", ""), "text": "秘密台词"})
        return (200, {"ok": True, "bookmark": dict(bm_state)})

    _Handler.routes = {
        ("GET", "/api/health"): lambda h, b: (200, {"ok": True}),
        ("GET", "/api/session/mode"): lambda h, b: (200, dict(mode_state)),
        ("GET", "/api/cues"): lambda h, b: (
            200,
            {
                "cues": [
                    {"start": 0.0, "end": 1.0, "text": "おはよう"},
                    {"start": 1.0, "end": 2.0, "text": "おやすみ"},
                ]
            },
        ),
        ("GET", "/api/translations"): lambda h, b: (
            200,
            {
                "count": 2,
                "cue_count": 2,
                "items": [
                    {"lang": "en", "texts": ["Good morning", "Good night"], "base": ["", ""], "stale_count": 0},
                    {"lang": "zh-Hans", "texts": ["早安", "晚安"], "base": ["", ""], "stale_count": 1},
                ],
            },
        ),
        ("GET", "/api/bookmark"): _get_bm,
        ("POST", "/api/bookmark"): _post_bm,
    }
    rt = _runtime(tmp_path, server)

    # 1) cues --with-translation (auto picks zh-Hans) & explicit en
    assert kikusub.main(["cues", "--from", "1", "--to", "2", "--with-translation", "--no-metrics", "--json", "--runtime", str(rt)]) == 0
    out_auto = json.loads(capsys.readouterr().out)
    assert out_auto["translation_lang"] == "zh-Hans"
    assert [it["translation"] for it in out_auto["items"]] == ["早安", "晚安"]

    assert kikusub.main(["cues", "--from", "1", "--to", "2", "--with-translation", "en", "--no-metrics", "--json", "--runtime", str(rt)]) == 0
    out_en = json.loads(capsys.readouterr().out)
    assert out_en["translation_lang"] == "en"
    assert [it["translation"] for it in out_en["items"]] == ["Good morning", "Good night"]

    assert kikusub.main(["cues", "--from", "1", "--to", "2", "--with-translation", "fr", "--no-metrics", "--json", "--runtime", str(rt)]) == 0
    out_missing = json.loads(capsys.readouterr().out)
    assert out_missing["translation_lang"] == ""
    assert [it["translation"] for it in out_missing["items"]] == ["", ""]

    # 2) translate list --lang
    assert kikusub.main(["translate", "list", "--lang", "zh-Hans", "--from", "1", "--to", "1", "--json", "--runtime", str(rt)]) == 0
    tr_zh = json.loads(capsys.readouterr().out)
    assert tr_zh["count"] == 1
    assert [it["lang"] for it in tr_zh["items"]] == ["zh-Hans"]
    assert tr_zh["items"][0]["texts"] == ["早安"]

    # 3) empty bookmark has no i; set/get returns cue_index: 9 & i: 10
    assert kikusub.main(["bookmark", "get", "--json", "--runtime", str(rt)]) == 0
    bm_empty = json.loads(capsys.readouterr().out)
    assert bm_empty["bookmark"] == {}
    assert "i" not in bm_empty["bookmark"]

    assert kikusub.main(["bookmark", "set", "--cue-index", "10", "--label", "chk", "--json", "--runtime", str(rt)]) == 0
    bm_set = json.loads(capsys.readouterr().out)
    assert bm_set["bookmark"]["cue_index"] == 9
    assert bm_set["bookmark"]["i"] == 10

    assert kikusub.main(["bookmark", "get", "--json", "--runtime", str(rt)]) == 0
    bm_get = json.loads(capsys.readouterr().out)
    assert bm_get["bookmark"]["cue_index"] == 9
    assert bm_get["bookmark"]["i"] == 10

    # 4) Sensitive mode redaction
    mode_state.update({"mode": "sensitive", "sensitive": True})
    assert kikusub.main(["cues", "--from", "1", "--to", "2", "--with-translation", "--no-metrics", "--json", "--runtime", str(rt)]) == 0
    raw_cues = capsys.readouterr().out
    assert "早安" not in raw_cues
    sens_cues = json.loads(raw_cues)
    assert [it["translation_char_count"] for it in sens_cues["items"]] == [2, 2]
    assert all("translation" not in it for it in sens_cues["items"])

    assert kikusub.main(["translate", "list", "--lang", "zh-Hans", "--json", "--runtime", str(rt)]) == 0
    sens_tr = json.loads(capsys.readouterr().out)
    assert sens_tr["count"] == 1
    assert sens_tr["redacted"] is True

    assert kikusub.main(["bookmark", "set", "--cue-index", "10", "--label", "chk", "--json", "--runtime", str(rt)]) == 0
    raw_bm = capsys.readouterr().out
    assert "秘密台词" not in raw_bm
    sens_bm = json.loads(raw_bm)
    assert sens_bm["bookmark"]["cue_index"] == 9
    assert sens_bm["bookmark"]["i"] == 10
    assert sens_bm["bookmark"]["char_count"] == 4
    assert "text" not in sens_bm["bookmark"]


def test_cues_patch_cli_dry_run_apply_errors_and_sensitive(server, tmp_path, capsys):
    seen: list[dict] = []
    mode_state = {"mode": "standard", "sensitive": False}

    def handle_patch(headers, body):
        _assert_auth(headers)
        seen.append(body)
        is_dry = bool(body.get("dry_run"))
        res = {
            "count_before": 5,
            "count_after": 4,
            "applied_ops": len(body["ops"]),
            "merged": 1,
            "deleted": 0,
            "inserted": 0,
            "dry_run": is_dry,
            "cues_digest": "d1",
            "can_undo": not is_dry,
            "undo_label": "" if is_dry else "批量结构修订",
            "qa_synced": False,
        }
        if mode_state["sensitive"]:
            res["mode"] = "sensitive"
            res["redacted"] = True
        return 200, res

    _Handler.routes = {
        ("GET", "/api/health"): lambda h, b: (200, {"ok": True}),
        ("GET", "/api/session/mode"): lambda h, b: (200, dict(mode_state)),
        ("POST", "/api/cues/batch-ops"): handle_patch,
    }
    rt = _runtime(tmp_path, server)

    patch_file = tmp_path / "patch.json"
    patch_file.write_text(
        json.dumps(
            {
                "expected_digest": "abc123",
                "ops": [{"op": "merge", "indices": [1, 2], "text": "秘密台詞"}],
            },
            ensure_ascii=False,
        ),
        encoding="utf-8",
    )

    # 1) --dry-run
    assert (
        kikusub.main(
            ["cues-patch", "--file", str(patch_file), "--dry-run", "--json", "--runtime", str(rt)]
        )
        == 0
    )
    out1 = json.loads(capsys.readouterr().out)
    assert out1["dry_run"] is True
    assert seen[-1]["dry_run"] is True
    assert seen[-1]["expected_digest"] == "abc123"

    # 2) apply
    assert (
        kikusub.main(["cues-patch", "--file", str(patch_file), "--json", "--runtime", str(rt)])
        == 0
    )
    out2 = json.loads(capsys.readouterr().out)
    assert out2["dry_run"] is False
    assert out2["count_after"] == 4

    # 3) sensitive mode allowed from --file and zero text echoed
    mode_state.update({"mode": "sensitive", "sensitive": True})
    assert (
        kikusub.main(["cues-patch", "--file", str(patch_file), "--json", "--runtime", str(rt)])
        == 0
    )
    raw3 = capsys.readouterr().out
    assert "秘密台詞" not in raw3
    out3 = json.loads(raw3)
    assert out3["redacted"] is True

    # 4) missing file & invalid JSON -> non-zero exit
    assert (
        kikusub.main(["cues-patch", "--file", str(tmp_path / "missing.json"), "--runtime", str(rt)])
        != 0
    )
    capsys.readouterr()
    bad_file = tmp_path / "bad.json"
    bad_file.write_text("{not-json", encoding="utf-8")
    assert kikusub.main(["cues-patch", "--file", str(bad_file), "--runtime", str(rt)]) != 0
    capsys.readouterr()


def test_cues_with_translation_and_lang_alias_and_conflict(server, tmp_path, capsys):
    """cues 兼容 --lang 指定译文语种；与显式不同语种 --with-translation 冲突时报错。"""
    _Handler.routes = {
        ("GET", "/api/health"): lambda h, b: (200, {"ok": True}),
        ("GET", "/api/cues"): lambda h, b: (200, _cues()),
        ("GET", "/api/evidence/cues"): lambda h, b: (200, {"vocals_cached": False, "items": []}),
        ("GET", "/api/translations"): lambda h, b: (
            200,
            {
                "count": 2,
                "cue_count": 2,
                "items": [
                    {"lang": "zh-Hans", "texts": ["早安", "你好"], "base": ["", ""], "stale_count": 0},
                    {"lang": "en", "texts": ["Morning", "Hello"], "base": ["", ""], "stale_count": 0},
                ],
            },
        ),
    }
    rt = _runtime(tmp_path, server)

    # 1. --with-translation --lang zh-Hans
    assert (
        kikusub.main(
            ["cues", "--with-translation", "--lang", "zh-Hans", "--no-metrics", "--json", "--runtime", str(rt)]
        )
        == 0
    )
    out1 = json.loads(capsys.readouterr().out)
    assert out1["translation_lang"] == "zh-Hans"
    assert out1["items"][0]["translation"] == "早安"

    # 2. 单独 --lang zh-Hans
    assert (
        kikusub.main(
            ["cues", "--lang", "zh-Hans", "--no-metrics", "--json", "--runtime", str(rt)]
        )
        == 0
    )
    out2 = json.loads(capsys.readouterr().out)
    assert out2["translation_lang"] == "zh-Hans"
    assert out2["items"][1]["translation"] == "你好"

    # 3. 语种冲突 -> 非零退出
    rc = kikusub.main(
        ["cues", "--with-translation", "zh-Hans", "--lang", "en", "--no-metrics", "--json", "--runtime", str(rt)]
    )
    assert rc != 0
    err_out = capsys.readouterr()
    assert "冲突" in (err_out.err + err_out.out)




