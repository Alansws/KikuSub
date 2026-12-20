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


def test_short_kana_mismatch_clusters_detection_and_redaction():
    a_cues = [
        SubtitleCue(start=10.0, end=11.0, text="んちゅ"),
        SubtitleCue(start=13.0, end=14.0, text="あむ"),
        SubtitleCue(start=16.0, end=17.0, text="ぺろ"),
    ]
    b_cues = [
        SubtitleCue(start=10.0, end=11.0, text="すごい"),
        SubtitleCue(start=13.0, end=14.0, text="だめ"),
        SubtitleCue(start=16.0, end=17.0, text="ここ"),
    ]
    rep = qa_v2.build_triage_report(a_cues, alt_cues=b_cues)
    assert rep["ready_for_translate"] is True  # 仅作 advisory，不阻塞
    clusters = rep["advisories"]["short_kana_clusters"]
    assert len(clusters) == 1
    assert rep["advisories"]["counts"]["short_kana_clusters"] == 1
    assert clusters[0]["kind"] == "short_kana_mismatch_cluster"
    assert clusters[0]["cue_indices"] == [1, 2, 3]
    assert "んちゅ" in clusters[0]["a_sample"]
    assert "すごい" in clusters[0]["b_sample"]

    # 敏感模式彻底剥离 a_sample / b_sample
    rep_sens = qa_v2.build_triage_report(a_cues, alt_cues=b_cues, sensitive=True)
    c_sens = rep_sens["advisories"]["short_kana_clusters"][0]
    assert "a_sample" not in c_sens
    assert "b_sample" not in c_sens

    # 修复/救回/交接后立即消项
    rep_resolved = qa_v2.build_triage_report(a_cues, alt_cues=b_cues, rescued_ranges=[(12.5, 14.5)])
    assert rep_resolved["advisories"]["short_kana_clusters"] == []


def test_short_kana_mismatch_clusters_negatives():
    # 单轨无 B 轨 -> 空
    a_cues = [
        SubtitleCue(start=1.0, end=2.0, text="んちゅ"),
        SubtitleCue(start=3.0, end=4.0, text="あむ"),
        SubtitleCue(start=5.0, end=6.0, text="ぺろ"),
    ]
    assert qa_v2.detect_short_kana_mismatch_clusters(a_cues, None) == []

    # B 轨重叠文本为空 -> 豁免（非失配）
    assert qa_v2.detect_short_kana_mismatch_clusters(a_cues, [SubtitleCue(start=20.0, end=21.0, text="ちがう")]) == []

    # 子串包含（A 拆出「うん」，B 合并成「うんわかったよ」）-> 豁免
    sub_a = [
        SubtitleCue(start=1.0, end=2.0, text="うん"),
        SubtitleCue(start=3.0, end=4.0, text="そう"),
        SubtitleCue(start=5.0, end=6.0, text="ねえ"),
    ]
    sub_b = [
        SubtitleCue(start=1.0, end=2.0, text="うんわかったよ"),
        SubtitleCue(start=3.0, end=4.0, text="そうかもね"),
        SubtitleCue(start=5.0, end=6.0, text="ねえ聞いて"),
    ]
    assert qa_v2.detect_short_kana_mismatch_clusters(sub_a, sub_b) == []
