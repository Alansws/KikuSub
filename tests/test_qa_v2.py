"""QA v2 纯函数核心引擎与 `.qa.json` 跨重启指纹持久化单测。"""

from __future__ import annotations

import json
from pathlib import Path

from core import audit, dual_review, qa_v2
from core.subtitles import SubtitleCue


def test_triage_single_build_review_and_scoped_index_map(monkeypatch):
    calls = 0
    orig = dual_review.build_review

    def _counting_build_review(*args, **kwargs):
        nonlocal calls
        calls += 1
        return orig(*args, **kwargs)

    monkeypatch.setattr(dual_review, "build_review", _counting_build_review)

    cues = [
        SubtitleCue(start=10.0, end=12.0, text="今日はいい天気ですね"),
        SubtitleCue(start=13.0, end=15.0, text="さみみみみみ"),
    ]
    alt = [
        SubtitleCue(start=10.0, end=12.0, text="今日はいい天気ですね"),
        SubtitleCue(start=13.0, end=15.0, text="明日は雪が降るって聞いたんだ"),
    ]
    report = qa_v2.build_triage_report(
        cues,
        alt,
        None,
        index_map=[11, 12],
    )
    assert calls == 0
    assert report["version"] == 2
    assert report["ready_for_translate"] is False
    assert "low_sim_diffs" not in report["advisories"]
    assert "low_sim_diffs" not in report["advisories"]["counts"]
    assert "short_kana_clusters" not in report["advisories"]
    assert "short_kana_clusters" not in report["advisories"]["counts"]
    assert report["advisories"]["garble_warnings"] == []
    assert [it["cue_index"] for it in report["blockers"]["garble_errors"]] == [12]


def test_triage_single_engine_detached_and_legacy_statuses():
    cues = [SubtitleCue(start=1.0, end=2.0, text="こんにちは")]
    # 单引擎 + detached
    rep = qa_v2.build_triage_report(cues, None, None, detached=True)
    assert rep["detached"] is True
    assert rep["ready_for_translate"] is True
    assert "low_sim_diffs" not in rep["advisories"]
    assert rep["advisories"]["acoustic_gaps"] == []

    # 兼容 str 与 dict 两种 statuses 形态
    qa_dict = {
        "items": [
            {"id": "missed:5000:8000", "kind": "missed", "start": 5.0, "end": 8.0, "dur": 3.0, "rms": 0.1},
            {"id": "missed:10000:13000", "kind": "missed", "start": 10.0, "end": 13.0, "dur": 3.0, "rms": 0.1},
            {"id": "missed:15000:18000", "kind": "missed", "start": 15.0, "end": 18.0, "dur": 3.0, "rms": 0.1},
        ],
        "statuses": {
            "missed:5000:8000": "done",
            "missed:10000:13000": {"status": "skipped", "resolution": "not-speech"},
        },
    }
    rep2 = qa_v2.build_triage_report(cues, None, qa_dict)
    assert rep2["ready_for_translate"] is True
    assert rep2["advisories"]["acoustic_gaps_total"] == 1
    assert rep2["advisories"]["acoustic_gaps"][0]["id"] == "missed:15000:18000"


def test_triage_blockers_next_action_and_sensitive_redaction():
    cues = [SubtitleCue(start=1.0, end=2.0, text="さみみみみ")]
    rep = qa_v2.build_triage_report(
        cues,
        None,
        None,
        glossary_missing_target_count=1,
        glossary_missing_target_canonicals=["アリス"],
        sensitive=True,
    )
    assert rep["ready_for_translate"] is False
    assert rep["next_action"] == "fix_garble_errors"
    assert rep["sensitive"] is True
    assert rep["redacted"] is True
    assert "glossary_missing_target_canonicals" not in rep["blockers"]
    for err in rep["blockers"]["garble_errors"]:
        assert "text" not in err

    # 无乱码但有术语缺译名
    rep_gl = qa_v2.build_triage_report(
        [SubtitleCue(start=1.0, end=2.0, text="こんにちは")],
        None,
        None,
        glossary_missing_target_count=2,
        glossary_missing_target_canonicals=["アリス", "ボブ"],
        sensitive=False,
    )
    assert rep_gl["ready_for_translate"] is False
    assert rep_gl["next_action"] == "fix_glossary_targets"
    assert rep_gl["blockers"]["glossary_missing_target_canonicals"] == ["アリス", "ボブ"]

    # final 脱敏
    final_rep = qa_v2.build_final_report(
        rep_gl,
        {"errors": 0, "warnings": 0},
        {"missing_target_count": 2, "missing_target_canonicals": ["アリス", "ボブ"]},
        {"lang": "zh-Hans", "track_exists": True, "missing_count": 0, "stale_count": 0},
        {"warning_count": 1, "warnings": [{"i": 1, "kind": "banned_zh", "after": "秘密文本"}]},
        sensitive=True,
    )
    assert final_rep["passed"] is False
    assert "missing_target_canonicals" not in final_rep["checks"]["glossary"]
    assert final_rep["checks"]["translation_and_style"]["style_warnings"] == [{"i": 1, "kind": "banned_zh"}]


def test_ensemble_offset_text_dedup_prevents_false_positives_and_short_cue_overkill():
    cues = [
        SubtitleCue(start=53.0, end=54.6, text="もっと奥まで来て！"),
        SubtitleCue(start=73.0, end=73.8, text="そうか"),
        SubtitleCue(start=90.0, end=91.5, text="ただいま帰ったよ"),
    ]
    raw_items = [
        # 1. 偏移 <= 2.0s 且文本高度吻合 -> 应滤除
        {
            "id": "ens-offset-dup",
            "kind": "ensemble",
            "start": 55.0,
            "end": 56.5,
            "text": "もっと奥まで来て",
            "cues": [{"start": 55.0, "end": 56.5, "text": "もっと奥まで来て"}],
        },
        # 2. 偏移 <= 2.0s 但内容完全不同 -> 绝不误滤
        {
            "id": "ens-diff-content",
            "kind": "ensemble",
            "start": 55.0,
            "end": 56.5,
            "text": "おいしい、大好き",
            "cues": [{"start": 55.0, "end": 56.5, "text": "おいしい、大好き"}],
        },
        # 3. 短句包含反例：主轨 3 字「そうか」绝不能误杀副引擎长漏句（覆盖比 < 0.6）
        {
            "id": "ens-short-sub-counterexample",
            "kind": "ensemble",
            "start": 74.5,
            "end": 76.5,
            "text": "そうか、それなら今すぐ行こう",
            "cues": [{"start": 74.5, "end": 76.5, "text": "そうか、それなら今すぐ行こう"}],
        },
        # 4. 偏移 > 2.0s（如 5s 后的重复台词）-> 绝不误滤
        {
            "id": "ens-far-repeat",
            "kind": "ensemble",
            "start": 96.5,
            "end": 98.0,
            "text": "ただいま帰ったよ",
            "cues": [{"start": 96.5, "end": 98.0, "text": "ただいま帰ったよ"}],
        },
    ]

    filtered = qa_v2.filter_actionable_qa_items(raw_items, {}, cues, include_done=False)
    kept_ids = {it["id"] for it in filtered}
    assert kept_ids == {"ens-diff-content", "ens-short-sub-counterexample", "ens-far-repeat"}

    rep = qa_v2.build_triage_report(cues, None, {"items": raw_items, "statuses": {}})
    triaged_ids = {
        it["id"]
        for it in (rep["advisories"]["ensemble_clean"] + rep["advisories"]["ensemble_pending"])
    }
    assert triaged_ids == {"ens-diff-content", "ens-short-sub-counterexample", "ens-far-repeat"}


def test_audit_persists_across_session_id_change_and_isolates_same_stem(tmp_path: Path, monkeypatch):
    monkeypatch.setattr(audit, "OUTPUT_DIR", tmp_path)
    media_a = tmp_path / "dir_a" / "TRACK1.wav"
    media_b = tmp_path / "dir_b" / "TRACK1.wav"
    # 即使文件尚不存在，write_audit_payload 也应注入路径指纹
    raw = audit.make_audit_payload(
        "TRACK1.wav",
        [{"id": "missed:1000:2000", "kind": "missed", "group": "miss", "start": 1.0, "end": 2.0, "status": "pending"}],
        {},
        1,
    )
    written = audit.write_audit_payload(media_a, raw)
    assert written is not None and written.exists()
    data = json.loads(written.read_text(encoding="utf-8"))
    assert data.get("media_identity")

    # 模拟 Sidecar 重启（AUDIT_SESSION_ID 变化）
    monkeypatch.setattr(audit, "AUDIT_SESSION_ID", "999999:123456")
    loaded_a = json.loads(audit.load_audit_payload(media_a))
    assert len(loaded_a["items"]) == 1

    # 同名异片（dir_b/TRACK1.wav）必须隔离返回空队列
    loaded_b = json.loads(audit.load_audit_payload(media_b))
    assert loaded_b["items"] == []


def test_triage_auto_adopt_gate_excludes_two_char_kana_fragment():
    cues = [SubtitleCue(start=1.0, end=2.0, text="こんにちは")]
    qa_payload = {
        "items": [
            {
                "id": "ens-short",
                "kind": "ensemble",
                "start": 5.0,
                "end": 6.0,
                "text": "どう",
                "cues": [{"start": 5.0, "end": 6.0, "text": "どう"}],
            },
            {
                "id": "ens-real",
                "kind": "ensemble",
                "start": 10.0,
                "end": 12.0,
                "text": "もっと見せて…",
                "cues": [{"start": 10.0, "end": 12.0, "text": "もっと見せて…"}],
            },
        ],
        "statuses": {},
    }
    rep = qa_v2.build_triage_report(cues, None, qa_payload)
    assert [it["id"] for it in rep["advisories"]["ensemble_clean"]] == ["ens-real"]
    assert rep["advisories"]["ensemble_noisy_count"] == 1
    assert [it["id"] for it in rep["advisories"]["ensemble_pending"]] == ["ens-short"]


def test_qa_v2_pending_qa_priority_ensemble_and_final_gate():
    cues = [
        SubtitleCue(start=1.0, end=2.0, text="こんにちは"),
        SubtitleCue(start=50.0, end=52.0, text="すでにある台詞"),
    ]
    qa_payload = {
        "items": [
            # (a) coverage 无论时长均为 high
            {"id": "cov-short", "kind": "coverage", "start": 5.0, "end": 5.9, "dur": 0.9, "rms": 0.08},
            # (b) missed 1.2s 为 low（不阻塞）
            {"id": "miss-low", "kind": "missed", "start": 10.0, "end": 11.2, "dur": 1.2, "rms": 0.10, "peak": 0.20},
            # (b) missed 1.6s + peak 0.30 为 high（阻塞）
            {"id": "miss-peak", "kind": "missed", "start": 15.0, "end": 16.6, "dur": 1.6, "rms": 0.10, "peak": 0.30},
            # (b) missed 2.5s 为 high（阻塞）
            {"id": "miss-long", "kind": "missed", "start": 20.0, "end": 22.5, "dur": 2.5, "rms": 0.05},
            # (c) 短纯假名 ensemble -> ensemble_pending（阻塞）
            {"id": "ens-weak", "kind": "ensemble", "start": 30.0, "end": 31.5, "text": "どう", "cues": [{"start": 30.0, "end": 31.5, "text": "どう"}]},
            # (d) 纯 noisy_sfx ensemble -> 仅计入 ensemble_noisy_count，不进 ensemble_pending，不阻塞
            {"id": "ens-sfx", "kind": "ensemble", "start": 35.0, "end": 36.5, "text": "はぁ…んっ…", "cues": [{"start": 35.0, "end": 36.5, "text": "はぁ…んっ…"}]},
            # (e) 被现有字幕重叠 >= 0.3 / rescued / handoff 覆盖的 ensemble -> 自动过滤
            {"id": "ens-ov", "kind": "ensemble", "start": 50.0, "end": 52.0, "text": "どう", "cues": [{"start": 50.0, "end": 52.0, "text": "どう"}]},
            {"id": "ens-rescued", "kind": "ensemble", "start": 60.0, "end": 61.5, "text": "どう", "cues": [{"start": 60.0, "end": 61.5, "text": "どう"}]},
            {"id": "ens-handoff", "kind": "ensemble", "start": 70.0, "end": 71.5, "text": "どう", "cues": [{"start": 70.0, "end": 71.5, "text": "どう"}]},
        ],
        "statuses": {},
    }
    # (f) top_gaps=3 截断时 high-priority gap 必须排在 low-priority gap 之前
    rep = qa_v2.build_triage_report(
        cues,
        None,
        qa_payload,
        rescued_ranges=[(60.0, 61.5)],
        handoff_ranges=[(70.0, 71.5)],
        top_gaps=3,
        sensitive=True,
    )
    assert rep["advisories"]["high_priority_gaps_count"] == 3
    assert rep["advisories"]["counts"]["high_priority_gaps"] == 3
    assert rep["advisories"]["acoustic_gaps_total"] == 3
    assert len(rep["advisories"]["acoustic_gaps"]) == 3
    assert all(g["priority"] == "high" for g in rep["advisories"]["acoustic_gaps"])
    assert [it["id"] for it in rep["advisories"]["ensemble_pending"]] == ["ens-weak"]
    assert rep["advisories"]["ensemble_noisy_count"] == 2  # ens-weak + ens-sfx（已过滤 ov/rescued/handoff）
    assert "text" not in rep["advisories"]["ensemble_pending"][0]
    assert rep["advisories"]["ensemble_pending"][0]["char_count"] == 2
    assert rep["next_action"] == "resolve_pending_qa"

    final_blk = qa_v2.build_final_report(
        rep, {"errors": 0, "warnings": 0}, {}, {}, {}, source_only=True, sensitive=True
    )
    assert final_blk["passed"] is False
    assert "pending_qa" in final_blk["blocking_reasons"]
    assert final_blk["checks"]["pending_qa"]["passed"] is False
    assert final_blk["checks"]["pending_qa"]["high_priority_gaps"] == 3
    assert final_blk["checks"]["pending_qa"]["ensemble_pending"] == 1
    assert final_blk["checks"]["pending_qa"]["total"] == 4

    # (g) detached=True 时不阻塞 qa final
    rep_det = qa_v2.build_triage_report(cues, None, qa_payload, detached=True)
    final_det = qa_v2.build_final_report(
        rep_det, {"errors": 0, "warnings": 0}, {}, {}, {}, source_only=True
    )
    assert final_det["passed"] is True
    assert final_det["checks"]["pending_qa"]["total"] == 0
