"""Phase 2 回归测试：纯拟声词表单一真源（core/nonverbal.py）与分级过滤全链路验收。"""

from __future__ import annotations

import numpy as np
import pytest

from core import ensemble, nonverbal, prompts, qwen_ctc, retry_quality, transcribe
from core.subtitles import SubtitleCue


# ---------------------------------------------------------------------------
# 1. 单一真源一致性
# ---------------------------------------------------------------------------


def test_single_source_of_truth_exports():
    """transcribe / qwen_ctc / retry_quality / ensemble 必须共用 core.nonverbal 真源。"""
    assert transcribe.strip_edge_nonverbal is nonverbal.strip_edge_nonverbal
    assert transcribe.strip_edge_nonverbal_ex is nonverbal.strip_edge_nonverbal_ex
    assert transcribe.is_nonverbal_only is nonverbal.is_nonverbal_only
    assert qwen_ctc.strip_edge_nonverbal_ex is nonverbal.strip_edge_nonverbal_ex
    assert qwen_ctc.is_nonverbal_only is nonverbal.is_nonverbal_only
    assert retry_quality.is_sfx_text is nonverbal.is_sfx_text
    assert ensemble.is_sfx_text is nonverbal.is_sfx_text


# ---------------------------------------------------------------------------
# 2. Tier A：独立整条口腔/舔舐/吮吸/水声拟声拦截
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    "raw",
    [
        "れろっ",          # DASS-657-U 章节二 #167 实测原句
        "れろ",
        "れろぉ…",
        "れろれろ…",
        "レロッ",
        "レロレロ…",
        "ぺろ",
        "ぺろっ",
        "ペロッ",
        "ペロペロ…",
        "じゅる",
        "じゅるっ",
        "じゅるる",
        "じゅるるっ",
        "ジュルルッ",
        "ぢゅぷ",
        "ぢゅぷっ",
        "ぢゅぷぷっ",
        "ヂュププッ",
        "ぢゅる",
        "ぢゅるっ",
        "ぢゅるるっ",
        "ちゅっ",
        "ちゅぅ…",
        "ちゅっちゅっ",
        "チュッ",
        "ちゅぱ",
        "ちゅぱっ",
        "ちゅぷ",
        "ちゅぷっ",
        "ちゅぷぷ",
        "ちゅぷぷっ",
        "チュププッ",
        "ちゅるっ",
        "ちゅるるっ",
        "ぷちゅっ",
        "ぬちゅっ",
        "くちゅ",
        "くちゅっ",
        "くちゅるっ",
        "ぐちゅ",
        "ぐちゅっ",
        "ぐちゅぐちゅ…",
        "ぴちゃ",
        "ぴちゃっ",
        "びちゃ",
        "びちゃっ",
        "ずぷっ",
        "れろっ♡",
        "「れろっ」",
        "ふふっ、れろっ",
        "れろっ…ぺろっ",
    ],
)
def test_tier_a_standalone_oral_sfx_intercepted(raw: str):
    assert nonverbal.is_nonverbal_only(raw) is True
    # 去掉外层引号后再经端点剥离必为空
    cleaned, head_rm, tail_rm = nonverbal.strip_edge_nonverbal_ex(raw.strip("「」"))
    assert cleaned == ""
    assert head_rm or tail_rm


# ---------------------------------------------------------------------------
# 3. Tier A：句首尾标点边界附着口腔拟声剥离（不动正文）
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("raw", "expected", "exp_head", "exp_tail"),
    [
        # DASS-657-U AnimeWhisper 实测 #26 / #27
        ("脳みそが…ぺろっ", "脳みそが…", False, True),
        ("気持ちいいことも止め出してる…れろっ", "気持ちいいことも止め出してる…", False, True),
        ("れろっ、気持ちいい？", "気持ちいい？", True, False),
        ("ぺろっ、ふふっ、すごい", "すごい", True, False),
        ("れろっ、すごい…じゅるっ", "すごい…", True, True),
        ("すごい、くちゅっ", "すごい", False, True),
        ("レロレロ、ほら見て", "ほら見て", True, False),
    ],
)
def test_tier_a_strips_edge_attached_oral_sfx(
    raw: str, expected: str, exp_head: bool, exp_tail: bool
):
    cleaned, head_rm, tail_rm = nonverbal.strip_edge_nonverbal_ex(raw)
    assert cleaned == expected
    assert head_rm is exp_head
    assert tail_rm is exp_tail
    assert nonverbal.is_nonverbal_only(raw) is False


# ---------------------------------------------------------------------------
# 4. Tier A 安全护栏：绝不误伤真台词、句中拟声、单字感叹与疑问词
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    "text",
    [
        # 计划书明确点名不得误伤的真实台词
        "あなたも自分の乳首をカリッてするの",
        "カリカリしよっか？",
        "はぁ？何それ",
        "はぁ！？何それ",
        "んー？どうしたの",
        # 句首紧接助词/实词（非标点边界）绝不误切
        "ぺろっと食べちゃった",
        "ぺろぺろキャンディ",
        "れろれろしてる",
        "ちゅっちゅしないで",
        "ぐちゅぐちゅになってる",
        "ぴちゃぴちゃ音がする",
        # 裸「ちゅ / ちゅう / チュー」不纳入 Tier A
        "チューしよう",
        "ちゅうおう",
        # 句中拟声绝不动
        "気持ちいい、れろっ、すごい",
        # 带问号的拟声/感叹受问号护栏保护
        "れろっ？",
        "れろぉ？",
        "ぺろっ！？",
        # 单字感叹与仅 Tier B 气声不纳入 Tier A 主转写静默删除
        "あっ",
        "んっ",
        "えっ",
        "くぅん…",
        "ふぅん…",
        "あー…すっごい…",
        # 既有正常词回归
        "ははが来た",
        "ほほを染める",
        "ひふが痛い",
        "ほほえむ",
    ],
)
def test_tier_a_preserves_dialogue_and_mid_sentence_sfx(text: str):
    cleaned, head_rm, tail_rm = nonverbal.strip_edge_nonverbal_ex(text)
    assert cleaned == text
    assert head_rm is False
    assert tail_rm is False
    assert nonverbal.is_nonverbal_only(text, dur_s=0.8) is False


# ---------------------------------------------------------------------------
# 5. Tier B：补漏质量门控（retry_quality）与副稿补漏筛选（ensemble）
# ---------------------------------------------------------------------------


def test_tier_b_ensemble_blocks_oral_sfx_and_scratching_loops_keeps_dialogue():
    primary = [SubtitleCue(1000.0, 1002.0, "おはよう")]
    secondary = [
        SubtitleCue(1000.0, 1002.0, "おはよう"),
        SubtitleCue(1032.294, 1034.744, "れろっ"),                      # #167 口腔拟声 -> 拦截
        SubtitleCue(1043.438, 1045.691, "ほら、"),                      # 真实漏句 -> 保留
        SubtitleCue(1198.354, 1201.060, "がり、がり、かり、"),          # 刮擦拟声 -> 拦截
        SubtitleCue(1228.760, 1232.494, "りんかりんかりかりかり…"),      # 全假名复读循环 -> 拦截
        SubtitleCue(1545.414, 1548.574, "かりかえり、かえりかえり…"),    # 全假名复读循环 -> 拦截
        SubtitleCue(1600.000, 1602.500, "カリカリしよっか？"),          # 真实台词 -> 保留
    ]
    items = ensemble.build_ensemble_suggestions(primary, secondary, engine="whisper")
    assert [item["text"] for item in items] == ["ほら、", "カリカリしよっか？"]


def test_tier_b_retry_quality_flags_oral_and_loop_sfx_as_noisy():
    for sfx in ("れろっ", "ぺろっ", "じゅるるっ", "がり、がり、かり、", "りんかりんかりかりかり…"):
        assert retry_quality.is_sfx_text(sfx) is True, sfx
        res = retry_quality.assess_retry_cues([{"start": 10.0, "end": 12.0, "text": sfx}])
        assert res["quality_flag"] == "noisy_sfx", (sfx, res)

    for line in ("ほら、", "カリカリしよっか？", "あなたも自分の乳首をカリッてするの"):
        assert retry_quality.is_sfx_text(line) is False, line
        res = retry_quality.assess_retry_cues([{"start": 10.0, "end": 12.0, "text": line}])
        assert res["quality_flag"] == "clean", (line, res)


# ---------------------------------------------------------------------------
# 6. 主转写管线联动 nonverbal_qa（Whisper 与 Qwen 均记入 nonverbal_spans，不落 missed）
# ---------------------------------------------------------------------------


def _run_whisper_stub(monkeypatch, decoded_texts: list[str], *, nonverbal_qa: bool):
    engine = transcribe.AnimeWhisperEngine()
    engine._pipe = object()
    engine._vad = object()
    audio = np.ones(transcribe.SAMPLE_RATE * 4, dtype=np.float32) * 0.05
    monkeypatch.setattr(engine, "load", lambda progress_cb=None: None)
    monkeypatch.setattr(transcribe, "load_audio_for_transcription", lambda *a, **k: audio)
    monkeypatch.setattr(
        transcribe,
        "detect_speech_stamps",
        lambda *a, **k: [{"start": 0, "end": transcribe.SAMPLE_RATE * 2}],
    )
    monkeypatch.setattr(transcribe, "resolve_backend", lambda *a, **k: "whisperseg")
    monkeypatch.setattr(transcribe, "find_coverage_spans", lambda *a, **k: [])
    calls = iter(decoded_texts)
    monkeypatch.setattr(
        engine,
        "_decode_chunk",
        lambda buf, kwargs, **extra: next(calls, ""),
    )
    cfg = transcribe.WhisperVadConfig(
        strip_nonverbal_edges=True,
        nonverbal_qa=nonverbal_qa,
        vad_backend="whisperseg",
    )
    cues = engine.transcribe_file("dummy.wav", config=cfg)
    return cues, engine.last_segment_stats, engine.last_missed_spans


def test_whisper_pipeline_routes_oral_sfx_to_nonverbal_spans_not_missed(monkeypatch):
    # 默认 nonverbal_qa=False：静默剔除，不占字幕也不进 missed
    cues, stats, missed = _run_whisper_stub(
        monkeypatch, ["れろっ", "れろっ"], nonverbal_qa=False
    )
    assert cues == []
    assert missed == []
    assert stats["nonverbal_skips"] == 1
    assert stats["nonverbal_spans"] == []

    # 开启 nonverbal_qa=True：记入 nonverbal_spans 保留原文供人工复核
    cues2, stats2, missed2 = _run_whisper_stub(
        monkeypatch, ["れろっ", "れろっ"], nonverbal_qa=True
    )
    assert cues2 == []
    assert missed2 == []
    assert stats2["nonverbal_skips"] == 1
    assert len(stats2["nonverbal_spans"]) == 1
    assert stats2["nonverbal_spans"][0]["text"] == "れろっ"


def test_qwen_pipeline_routes_oral_sfx_to_nonverbal_spans_not_missed(monkeypatch):
    engine = qwen_ctc.QwenCtcEngine()
    audio = np.ones(qwen_ctc.SAMPLE_RATE * 4, dtype=np.float32) * 0.05
    monkeypatch.setattr(engine, "load", lambda progress_cb=None: None)
    monkeypatch.setattr(qwen_ctc, "load_audio_for_transcription", lambda *a, **k: audio)
    monkeypatch.setattr(
        qwen_ctc,
        "detect_speech_stamps",
        lambda *a, **k: [{"start": 0, "end": qwen_ctc.SAMPLE_RATE * 2}],
    )
    monkeypatch.setattr(qwen_ctc, "resolve_backend", lambda *a, **k: "whisperseg")
    monkeypatch.setattr(qwen_ctc, "find_coverage_spans", lambda *a, **k: [])

    # 模拟首趟转出「れろっ」、增益重试返回空串：仍必须保留原始 candidate「れろっ」
    outputs = iter([("れろっ", None), ("", None)])
    monkeypatch.setattr(
        engine,
        "_transcribe",
        lambda chunk, cfg, **kwargs: next(outputs, ("", None)),
    )
    cfg = qwen_ctc.QwenCtcConfig(
        strip_nonverbal_edges=True,
        nonverbal_qa=True,
        vad_backend="whisperseg",
    )
    cues = engine.transcribe_file("dummy.wav", use_alignment=False, config=cfg)
    assert cues == []
    assert engine.last_missed_spans == []
    assert engine.last_segment_stats["nonverbal_skips"] == 1
    assert len(engine.last_segment_stats["nonverbal_spans"]) == 1
    assert engine.last_segment_stats["nonverbal_spans"][0]["text"] == "れろっ"


# ---------------------------------------------------------------------------
# 7. RESHAPE 提示词模板明确区分口语语气词与纯口腔拟声独立条
# ---------------------------------------------------------------------------


def test_reshape_prompts_distinguish_interjections_from_oral_sfx():
    for content in (prompts.RESHAPE_SINGLE_CONTENT, prompts.RESHAPE_DUAL_CONTENT):
        assert "纯口腔/舔舐/吮吸拟声独立条" in content
        assert "れろっ" in content
        assert "保留角色的口语语气词" in content


def test_tier_b_chained_oral_sfx_intercepted_without_false_positives():
    """Tier B 黏连口腔拟声串拦截，且绝不误伤正常短词/实词（如 クリア / ごくう / おまえの耳）。"""
    for sfx in (
        "んじゅるっじゅるるるるるっぐぷっぐぽっぐっぽぐっぽぐぽぐぽっ!",
        "ぺろっじゅるっ",
        "れろれろぐっぽぐぽっ",
    ):
        assert nonverbal.is_sfx_text(sfx) is True, sfx

    for real_word in (
        "ああいう",
        "なにこれ",
        "ほらみて",
        "いいよ",
        "おまえの耳",
        "クリア",
        "くりあ",
        "ごくう",
    ):
        assert nonverbal.is_sfx_text(real_word) is False, real_word
