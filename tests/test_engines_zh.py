"""两个中文引擎的接入契约（不加载模型）。

锁住的是「可选装」这件事本身：默认停用、权重不随包、注册表/参数表/报告口径三者对齐。
真实推理不在这里跑（需要 1.4 GB 权重，用 ``-m needs_model`` 的用例单独覆盖）。
"""

from __future__ import annotations

import pytest

from core import audit, engines, params, report
from core.sherpa_asr import FireRedAsrEngine, ParakeetEngine, SherpaAsrConfig

ZH_KEYS = ("firered",)
SHERPA_KEYS = ("firered", "parakeet")


def test_chinese_engines_are_registered_and_optional(monkeypatch, tmp_path):
    monkeypatch.setattr(engines, "MODELS_DIR", tmp_path)

    for key in ZH_KEYS:
        spec = engines.get(key)
        assert spec.family == "sherpa", key
        assert "中文" in spec.languages, key
        assert spec.downloadable is True, key
        assert key not in engines.DEFAULT_ENABLED, f"{key} 不该默认启用（可选装件）"
        assert engines.is_installed(spec) is False

        directory = tmp_path / spec.dir_name
        directory.mkdir()
        for name in spec.required_files:
            (directory / name).write_bytes(b"x")
        assert engines.is_installed(spec) is True

        status = engines.status(spec, include_size=False)
        assert status["family"] == "sherpa"
        assert status["installed"] is True
        assert status["approx_bytes"] > 0


def test_whisper_and_qwen_stay_default_enabled():
    assert set(engines.DEFAULT_ENABLED) == {"whisper", "qwen"}
    assert set(engines.KEYS) == {"whisper", "qwen", *SHERPA_KEYS}


def test_window_review_capability_lives_in_the_registry():
    """「另一引擎复核」只认注册表能力，不在接口里另写引擎白名单。

    复核要把一条字幕窗口直接送模型（`transcribe_window`）：两个日语引擎有，
    sherpa 两个中文引擎没有。新增引擎时改这里的能力位，路由与前端下拉自动跟进。
    """

    assert engines.get("whisper").reviewable is True
    assert engines.get("qwen").reviewable is True
    for key in ZH_KEYS:
        assert engines.get(key).reviewable is False, key

    reviewable = [spec.key for spec in engines.ENGINES if spec.reviewable]
    assert reviewable == ["whisper", "qwen"]

    for key in engines.KEYS:
        status = engines.status(engines.get(key), include_size=False)
        assert status["reviewable"] is engines.get(key).reviewable


def test_family_of_rejects_unknown_engine():
    assert engines.family_of("firered") == "sherpa"
    assert engines.family_of("whisper") == "whisper"
    with pytest.raises(KeyError):
        engines.family_of("nope")


def test_sherpa_params_map_onto_one_config_dataclass():
    kwargs = params.config_kwargs(
        "firered",
        {"firered.max_cue_chars": 22, "firered.use_itn": False, "firered.num_threads": 2},
    )
    config = SherpaAsrConfig(**kwargs)
    assert config.max_cue_chars == 22
    assert config.use_itn is False
    assert config.num_threads == 2

    # 跨引擎的键与拼错的键都必须被丢掉，不能把 422 变成 TypeError。
    firered = SherpaAsrConfig(
        **params.config_kwargs(
            "firered",
            {"whisper.vad_threshold": 0.9, "firered.number_of_threads": 8},
        )
    )
    assert firered.vad_threshold == 0.30
    assert firered.num_threads == 4


def test_sherpa_params_are_clamped():
    values = params.normalize("firered", {"firered.max_cue_chars": 999, "firered.vad_threshold": -1})
    assert values["firered.max_cue_chars"] == 35
    assert values["firered.vad_threshold"] == 0.05


def test_engine_classes_point_at_their_own_weights(tmp_path):
    fired = FireRedAsrEngine(model_dir=tmp_path / "fr")
    parakeet = ParakeetEngine(model_dir=tmp_path / "pk")

    assert fired.key == "firered" and parakeet.key == "parakeet"
    assert fired.model_dir.name == "fr"
    assert "encoder.int8.onnx" in fired.required_files
    assert "joiner.int8.onnx" in parakeet.required_files


def test_audit_marks_timestamp_review_as_unavailable_for_chinese_engines():
    for key in ZH_KEYS:
        coverage = audit._audit_coverage(key)
        assert coverage["missed"] is True
        assert coverage["dropped"] is False
        assert coverage["suspect"] is False

    assert audit._audit_coverage("whisper")["dropped"] is True
    # idle 态（还没有引擎跑过）沿用旧口径，避免空队列被解释成「本引擎不启用」
    assert audit._audit_coverage("")["dropped"] is True


def _sherpa_report():
    align_stats = {
        "enabled": True,
        "segments": 3,
        "aligned": 2,
        "noop": 0,
        "degraded": 1,
        "empty": 0,
        "align_chars": 40,
        "interp_chars": 0,
        "truncated": 0,
        "capped_repeat": 0,
        "spans": [
            {"start": 10.0, "end": 14.0, "dur": 4.0, "reason": "no-token-timestamps", "chars": 12}
        ],
        "family": "sherpa",
    }
    return report.build_report_data(
        media_name="episode.mkv",
        out_filename="episode.FireRedASR2-AED.srt",
        out_path="/tmp/episode.FireRedASR2-AED.srt",
        engine_name="FireRedASR2-AED",
        output_format="SRT",
        elapsed_time=12.0,
        cue_count=2,
        char_count=20,
        is_qwen=False,
        engine_family="sherpa",
        engine_key="firered",
        config=SherpaAsrConfig(),
        align_stats=align_stats,
    )


def test_report_uses_sherpa_wording():
    data = _sherpa_report()

    assert data["quality"]["engine_family"] == "sherpa"
    # 没有 Whisper 的时间戳复核，就不能把 0 条读成「复查过且干净」
    assert data["quality"]["qwen_limited"] is True
    assert "token 时间戳" in data["raw_text"]
    assert "幻觉门控】未触发" not in data["raw_text"]
    assert "FireRedASR2-AED（sherpa-onnx · ONNX · CPU）" in data["raw_text"]
    sections = {section["id"]: section for section in data["sections"]}
    assert sections["hallucination"].get("disabled") is True
    assert sections["alignment"]["headline"].startswith("共 3 个语音段")


def test_load_rebuilds_recognizer_with_the_per_call_config(monkeypatch, tmp_path):
    """参数面板改了线程数 / ITN 之后，下一次转写必须按新配置重建识别器。"""
    from core import sherpa_asr

    calls: list[tuple[int, bool]] = []

    class _Dummy(FireRedAsrEngine):
        def _create_recognizer(self, sherpa_onnx, cfg):
            calls.append((cfg.num_threads, cfg.use_itn))
            return object()

    engine = _Dummy(model_dir=tmp_path / "fr")
    monkeypatch.setattr(engine, "ensure_model", lambda progress_cb=None: None)
    monkeypatch.setattr(sherpa_asr, "_import_sherpa", lambda: object())
    monkeypatch.setattr(sherpa_asr, "_load_vad", lambda: object())

    engine.load(config=SherpaAsrConfig(num_threads=2, use_itn=True))
    engine.load(config=SherpaAsrConfig(num_threads=2, use_itn=True))
    engine.load(config=SherpaAsrConfig(num_threads=4, use_itn=False))

    assert calls == [(2, True), (4, False)]


def test_parakeet_engine_contract_and_transducer_load(monkeypatch, tmp_path):
    """Parakeet-TDT v3 走 sherpa-onnx nemo_transducer，默认停用且不参与复核。"""
    monkeypatch.setattr(engines, "MODELS_DIR", tmp_path)
    spec = engines.get("parakeet")
    assert spec.family == "sherpa"
    assert "英语" in spec.languages
    assert spec.downloadable is True
    assert spec.reviewable is False
    assert "parakeet" not in engines.DEFAULT_ENABLED

    kwargs = params.config_kwargs("parakeet", {})
    config = SherpaAsrConfig(**kwargs)
    assert config.max_cue_chars == 48
    assert config.num_threads == 4

    recorded: list[dict] = []

    class _FakeOfflineRecognizer:
        @staticmethod
        def from_transducer(**kw):
            recorded.append(kw)
            return object()

    class _FakeSherpa:
        OfflineRecognizer = _FakeOfflineRecognizer

    from core import sherpa_asr

    engine = ParakeetEngine(model_dir=tmp_path / "pk")
    monkeypatch.setattr(engine, "ensure_model", lambda progress_cb=None: None)
    monkeypatch.setattr(sherpa_asr, "_import_sherpa", lambda: _FakeSherpa)
    monkeypatch.setattr(sherpa_asr, "_load_vad", lambda: object())

    engine.load(config=config)
    assert len(recorded) == 1
    assert recorded[0]["model_type"] == "nemo_transducer"
    assert recorded[0]["num_threads"] == 4
    assert recorded[0]["joiner"].endswith("joiner.int8.onnx")

    rep = report.build_report_data(
        media_name="talk.mp4",
        out_filename="talk.TranscribePsy2.srt",
        out_path="/tmp/talk.TranscribePsy2.srt",
        engine_name="TranscribePsy2-0.6B",
        output_format="SRT",
        elapsed_time=8.0,
        cue_count=3,
        char_count=120,
        is_qwen=False,
        engine_family="sherpa",
        engine_key="parakeet",
        config=config,
    )
    assert "TranscribePsy2-0.6B" in rep["raw_text"]
    assert "120" in rep["raw_text"] or "48 字符" in rep["raw_text"]
