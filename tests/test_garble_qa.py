"""客观乱码哨兵 core/garble_qa.py 与 /api/qa/garble 路由测试。"""

from __future__ import annotations

from fastapi.testclient import TestClient

from core import garble_qa
from core.subtitles import SubtitleCue
from server import app as server_app
from server.config import ServerConfig


def test_kana_repeat_and_exemptions():
    cues = [
        SubtitleCue(0.0, 2.0, "さみみみみみ", id="c1"),
        SubtitleCue(2.0, 4.0, "あぁぁぁぁ", id="c2"),
        SubtitleCue(4.0, 6.0, "ふふふふふ", id="c3"),
        SubtitleCue(6.0, 8.0, "るるるる", id="c4"),
    ]
    res = garble_qa.scan_garble_cues(cues)
    assert [e["cue_id"] for e in res["errors"]] == ["c1"]
    assert res["errors"][0]["kind"] == "kana_repeat_4+"
    assert res["warnings"] == []


def test_corrupt_and_foreign_script():
    cues = [
        SubtitleCue(0.0, 1.0, "壊れ\ufffd文字", id="c1"),
        SubtitleCue(1.0, 2.0, "これはПриветです", id="c2"),
        SubtitleCue(2.0, 3.0, "OK、Good morning!", id="c3"),
    ]
    res = garble_qa.scan_garble_cues(cues)
    assert [e["cue_id"] for e in res["errors"]] == ["c1", "c2"]
    assert all(e["kind"] == "corrupt_or_foreign_script" for e in res["errors"])
    assert res["warnings"] == []


def test_ab_diff_and_short_cues_produce_no_garble_alerts():
    # A/B 断句错位、单字感叹句、纯假名短句均不再触发任何 garble 告警，warnings 恒为空。
    a_cues = [
        SubtitleCue(0.0, 1.0, "と…", id="a1"),
        SubtitleCue(1.0, 2.0, "コ", id="a2"),
        SubtitleCue(2.0, 4.0, "ぜんぜんちがうなぞのもじ", id="a3"),
        SubtitleCue(5.0, 7.0, "きょうはとてもいい天気", id="a4"),
    ]
    b_cues = [
        SubtitleCue(0.0, 2.0, "まったくべつのにほんごだ", id="b1"),
        SubtitleCue(3.0, 4.0, "挿入された別のセリフ", id="b2"),
        SubtitleCue(5.0, 7.0, "今日はとても良い天気", id="b3"),
    ]
    res = garble_qa.scan_garble_cues(a_cues, b_cues)
    assert res["errors"] == []
    assert res["warnings"] == []
    assert res["counts"]["total"] == 0


def test_lint_translation_hallucination_only_on_flagged():
    items = [
        {"i": 1, "before": "さみみみみ", "after": "今天天气真不错啊"},
        {"i": 2, "before": "普通台词", "after": "这是一句完全正常的意译句子"},
    ]
    warns = garble_qa.lint_translation_hallucination(items, {1})
    assert len(warns) == 1
    assert warns[0]["i"] == 1
    assert warns[0]["kind"] == "source_garble_fluent_target"


def test_split_sokuon_boundary_warning():
    cues = [
        SubtitleCue(0.0, 1.0, "じっ", id="s1"),
        SubtitleCue(1.0, 2.0, "くりと見てね", id="s2"),
        SubtitleCue(2.0, 3.0, "あっ", id="s3"),
        SubtitleCue(3.0, 4.0, "待って", id="s4"),
        SubtitleCue(4.0, 5.0, "もっと", id="s5"),
        SubtitleCue(5.2, 6.0, "待って", id="s6"),
    ]
    res = garble_qa.scan_garble_cues(cues, index_map=[11, 12, 13, 14, 15, 16])
    assert res["errors"] == []
    assert len(res["warnings"]) == 1
    w = res["warnings"][0]
    assert w["kind"] == "split_sokuon_boundary"
    assert w["cue_index"] == 11
    assert w["next_cue_index"] == 12
    assert w["severity"] == "warn"


def test_garble_routes_exemptions_and_sensitive_redaction(tmp_path):
    cfg = ServerConfig(
        output_dir=tmp_path,
        token="tok",
        settings_path=tmp_path / "settings.json",
    )
    app = server_app.create_app(cfg)
    client = TestClient(app)
    headers = {"Authorization": "Bearer tok"}

    session = app.state.sessions.get(None)
    headers["X-KikuSub-Session"] = session.id
    session.media_key = "k_garble"
    session.replace_review(
        [
            SubtitleCue(0.0, 2.0, "さみみみみみ", id="g1"),
            SubtitleCue(5.0, 7.0, "壊れ\ufffd文字", id="g2"),
        ],
        label="initial",
    )

    # 1) 两种客观乱码均正常报出 error，且 warnings 恒为空
    r0 = client.get("/api/qa/garble", headers=headers).json()
    assert r0["counts"]["error"] == 2
    assert r0["warnings"] == []

    # 2) clean-punct 不误豁免乱码
    r_cp = client.post("/api/cues/clean-punct", headers=headers, json={"tracks": "source"})
    assert r_cp.status_code == 200
    r1 = client.get("/api/qa/garble", headers=headers).json()
    assert r1["counts"]["error"] == 2

    # 3) dry_run / 被拒 retry 不误豁免
    session.record_attempt("retry", 0.0, 2.0, "dry", {"apply": "dry_run", "cue_count": 1})
    session.record_attempt("retry", 0.0, 2.0, "rej", {"apply": "replace_range", "cue_count": 1, "rejected_reason": "noisy_sfx"})
    r2 = client.get("/api/qa/garble", headers=headers).json()
    assert r2["counts"]["error"] == 2

    # 4) patch_cue 修正受损字符后 g2 清零，仅剩 g1
    client.patch("/api/cues/1", headers=headers, json={"text": "普通の日本語"})
    r3 = client.get("/api/qa/garble", headers=headers).json()
    assert [e["cue_id"] for e in r3["errors"]] == ["g1"]

    # 5) 敏感模式脱敏：绝不回传 text/detail
    session.mode = "sensitive"
    r_sens = client.get("/api/qa/garble", headers=headers).json()
    assert r_sens["sensitive"] is True
    assert r_sens["redacted"] is True
    assert "text" not in r_sens["errors"][0]
    assert "detail" not in r_sens["errors"][0]

    # 6) dismiss 按 1-based 条号放行后清零，且支持 reset
    d_res = client.post("/api/qa/garble/dismiss", headers=headers, json={"cue_indices": [1]})
    assert d_res.status_code == 200
    assert d_res.json()["dismissed_count"] == 1
    assert client.get("/api/qa/garble", headers=headers).json()["counts"]["error"] == 0

    client.post("/api/qa/garble/dismiss", headers=headers, json={"reset": True})
    assert client.get("/api/qa/garble", headers=headers).json()["counts"]["error"] == 1
