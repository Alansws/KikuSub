"""Phase 3（双日语 ASR 引擎架构精简与参数校准）回归测试。

覆盖 Step 3.1 – 3.4 的核心契约，全部使用纯函数或轻量替身，不加载真实模型权重：
- Step 3.1：Qwen3-ASR 接入 `qwen.vad_backend`（默认 whisperseg / 0.45）、旧预设兼容、
  执行层按实际 `used_backend` 门控 `vad_onset_pad_ms` 并记录 `vad_backend` 回退统计；
- Step 3.2：`strip_edge_nonverbal` 正则防误伤正常日语词与疑问感叹；
  `_refine_bounds_by_pauses` 在 WhisperSeg 下跳过、Silero 下包 `torch.no_grad()` 且限幅 <=1.2s；
- Step 3.3：`whisper.enable_start_repair` 标为 `backend_only="silero"` 并在 WhisperSeg 下
  跳过全片 RMS；`whisper.nonverbal_qa` 默认 False；双日语引擎 `basic` 层精简对称；
- Step 3.4：Whisper `_generation_kwargs` 去重复传参、`_TransformersLogFilter` 过滤已知告警、
  `SKILL.md` 默认转写命令移除 `--separate vad_only`。
"""

from __future__ import annotations

import logging
from pathlib import Path
from types import SimpleNamespace

import numpy as np
import pytest
import torch

from core import params, report, timing_repair, transcribe
from core.presets import PresetStore
from core.qwen_ctc import QwenCtcConfig, QwenCtcEngine


# --------------------------------------------------------------------------- Step 3.1


def test_qwen_vad_backend_params_and_defaults():
    defaults = params.defaults_for("qwen")
    assert defaults["qwen.vad_backend"] == "whisperseg"
    assert defaults["qwen.vad_threshold"] == 0.45
    assert defaults["qwen.vad_onset_pad_ms"] == 400

    backend_spec = params.BY_KEY["qwen.vad_backend"]
    whisper_backend_spec = params.BY_KEY["whisper.vad_backend"]
    assert backend_spec.tier == "basic"
    assert backend_spec.choices == ("whisperseg", "silero")
    assert backend_spec.choice_labels == whisper_backend_spec.choice_labels

    thresh_spec = params.BY_KEY["qwen.vad_threshold"]
    assert thresh_spec.tier == "basic"
    assert thresh_spec.backend_recommended == {"whisperseg": 0.45, "silero": 0.30}
    assert thresh_spec.backend_notes and "0.45" in thresh_spec.backend_notes["whisperseg"]
    assert "0.30" in thresh_spec.backend_notes["silero"]

    onset_spec = params.BY_KEY["qwen.vad_onset_pad_ms"]
    assert onset_spec.backend_only == "silero"

    cfg = QwenCtcConfig()
    assert cfg.vad_backend == "whisperseg"
    assert cfg.vad_threshold == 0.45
    assert cfg.vad_onset_pad_ms == 400


def test_legacy_qwen_preset_without_vad_backend_loads_cleanly(tmp_path):
    preset_file = tmp_path / "presets.json"
    preset_file.write_text(
        '{"版本": 1, "预设": {"旧版Qwen": {"引擎": "qwen", "参数": '
        '{"qwen.vad_threshold": 0.3, "qwen.vad_onset_pad_ms": 400}}}}',
        encoding="utf-8",
    )
    store = PresetStore(preset_file)
    assert not store.load_error
    entry = store.resolve("旧版Qwen", "qwen")
    # 缺失的 qwen.vad_backend 补当前默认；显式存过的阈值保留（前端凭 backend_recommended 提示一键校准）
    assert entry["参数"]["qwen.vad_backend"] == "whisperseg"
    assert entry["参数"]["qwen.vad_threshold"] == 0.30
    assert entry["参数"]["qwen.vad_onset_pad_ms"] == 400


def test_qwen_transcribe_array_gates_onset_pad_by_used_backend(monkeypatch):
    from core import qwen_ctc

    engine = QwenCtcEngine.__new__(QwenCtcEngine)
    engine.config = QwenCtcConfig()
    engine._model = object()
    engine._vad = None
    engine.last_interrupted = False
    engine.last_missed_spans = []
    engine.last_coverage_spans = []
    engine.last_segment_stats = {}
    engine.last_align_stats = {}
    engine.last_cue_confidence = []
    monkeypatch.setattr(engine, "load", lambda progress_cb=None: None)

    seen_detect: list[dict] = []
    seen_onset: list[int] = []

    def fake_detect(audio, vad, **kwargs):
        seen_detect.append(dict(kwargs))
        stats = kwargs.get("backend_stats")
        if stats is not None:
            used = kwargs.get("backend")
            # 模拟指定 fallback 时回退 silero
            if kwargs.get("threshold") == 0.31:
                used = "silero"
                stats.update({"requested": "whisperseg", "used": "silero", "fallback": True, "reason": "offline"})
            else:
                stats.update({"requested": used, "used": used, "fallback": False, "reason": ""})
        return [{"start": 16000, "end": 32000}]

    def fake_onset(segments, audio, **kwargs):
        seen_onset.append(int(kwargs["pad_ms"]))
        return []  # 提前结束，不触发模型前向

    monkeypatch.setattr(qwen_ctc, "detect_speech_stamps", fake_detect)
    monkeypatch.setattr(qwen_ctc, "extend_segment_onsets", fake_onset)

    audio = np.zeros(48000, dtype=np.float32)

    # 1) 默认 whisperseg：强制 onset_pad_ms = 0 并留痕
    engine.transcribe_array(audio, config=QwenCtcConfig())
    assert seen_detect[-1]["backend"] == "whisperseg"
    assert seen_detect[-1]["fallback_backend"] == "silero"
    assert seen_onset[-1] == 0
    assert engine.last_segment_stats["onset_pad_ignored_backend"] == "whisperseg"
    assert engine.last_segment_stats["vad_backend"]["used"] == "whisperseg"

    # 2) 显式切 silero：400ms 自动生效
    engine.transcribe_array(audio, config=QwenCtcConfig(vad_backend="silero", vad_threshold=0.30))
    assert seen_detect[-1]["backend"] == "silero"
    assert seen_onset[-1] == 400
    assert "onset_pad_ignored_backend" not in engine.last_segment_stats

    # 3) 请求 whisperseg 但实际回退 silero：按实际 used_backend 放行 400ms
    engine.transcribe_array(audio, config=QwenCtcConfig(vad_backend="whisperseg", vad_threshold=0.31))
    assert seen_onset[-1] == 400
    assert engine.last_segment_stats["vad_backend"]["fallback"] is True


# --------------------------------------------------------------------------- Step 3.2


@pytest.mark.parametrize(
    "text",
    [
        "ははが来た",
        "ほほを染める",
        "ひふが痛い",
        "ほほえむ",
        "ははは元気だよ",
        "ははの日に",
        "はぁ？何それ",
        "はぁ? 何それ",
        "はぁ！？何それ",
        "はぁ？",
        "んー？どうしたの",
        "私のほほ",
        "私のはは",
    ],
)
def test_strip_edge_nonverbal_preserves_normal_words_and_questions(text):
    cleaned, head_rm, tail_rm = transcribe.strip_edge_nonverbal_ex(text)
    assert cleaned == text
    assert head_rm is False
    assert tail_rm is False
    assert transcribe.is_nonverbal_only(text) is False


@pytest.mark.parametrize(
    ("raw", "expected"),
    [
        ("んふふ、そうだね", "そうだね"),
        ("えへへ、ごめん", "ごめん"),
        ("ふふっ、かわいい", "かわいい"),
        ("あはは！すごい", "すごい"),
        ("はぁ…疲れた", "疲れた"),
        ("ふふ…ははが来た", "ははが来た"),
        ("ふふっ、はぁ？何それ", "はぁ？何それ"),
        ("ねぇ…ふふ", "ねぇ…"),
        ("あー…すっごい…えへへ", "あー…すっごい…"),
        ("ふふっ、えへへ、ごめん", "ごめん"),
    ],
)
def test_strip_edge_nonverbal_strips_genuine_edge_laughter(raw, expected):
    assert transcribe.strip_edge_nonverbal(raw) == expected


def test_refine_bounds_no_grad_and_caps_shift_at_1_2s():
    grad_flags: list[bool] = []

    class _GradProbeVad:
        def __init__(self, probs):
            self.probs = probs
            self.i = 0

        def reset_states(self):
            self.i = 0

        def __call__(self, chunk, sr):
            grad_flags.append(torch.is_grad_enabled())
            val = self.probs[min(self.i, len(self.probs) - 1)]
            self.i += 1
            return torch.tensor(val, dtype=torch.float32)

    # 8.7s 段落，句中 4.6s 处有停顿：必须拒绝 4.6s 误推，且全程处于 no_grad
    probs = [0.9] * 130 + [0.01] * 14 + [0.9] * 128
    chunk = np.zeros(16000 * 8 + 11200, dtype=np.float32)
    head, tail = transcribe._refine_bounds_by_pauses(
        chunk, _GradProbeVad(probs), head_removed=True, tail_removed=False
    )
    assert grad_flags and all(flag is False for flag in grad_flags)
    assert head == 0.0
    assert tail == pytest.approx(chunk.size / 16000, abs=1e-4)

    # 句尾超过 1.2s 的停顿同样拒绝回推
    probs_tail = [0.9] * 180 + [0.01] * 20 + [0.9] * 72
    head2, tail2 = transcribe._refine_bounds_by_pauses(
        chunk, _GradProbeVad(probs_tail), head_removed=False, tail_removed=True
    )
    assert tail2 == pytest.approx(chunk.size / 16000, abs=1e-4)


def test_whisper_skips_refine_bounds_and_start_repair_under_whisperseg(monkeypatch):
    engine = transcribe.AnimeWhisperEngine.__new__(transcribe.AnimeWhisperEngine)
    engine.config = transcribe.WhisperVadConfig()
    engine._pipe = SimpleNamespace(model=SimpleNamespace(generation_config=SimpleNamespace()))
    engine._vad = object()
    engine.last_interrupted = False
    engine.last_missed_spans = []
    engine.last_coverage_spans = []
    engine.last_segment_stats = {}
    engine.last_prompt_ids_stats = {"enabled": False, "applied": 0, "failed": 0}

    def fake_detect(audio, vad, **kwargs):
        stats = kwargs.get("backend_stats")
        if stats is not None:
            stats.update({"requested": "whisperseg", "used": "whisperseg", "fallback": False, "reason": ""})
        return [{"start": 0, "end": 32000}]

    def forbid_refine(*args, **kwargs):
        raise AssertionError("_refine_bounds_by_pauses 不应在 WhisperSeg 下被调用")

    def forbid_noise_floor(*args, **kwargs):
        raise AssertionError("estimate_noise_floor 不应在 WhisperSeg 下空算 RMS")

    monkeypatch.setattr(transcribe, "detect_speech_stamps", fake_detect)
    monkeypatch.setattr(transcribe, "_refine_bounds_by_pauses", forbid_refine)
    monkeypatch.setattr(timing_repair, "estimate_noise_floor", forbid_noise_floor)
    monkeypatch.setattr(transcribe, "find_coverage_spans", lambda *a, **k: [])
    monkeypatch.setattr(engine, "_decode_chunk", lambda *a, **k: "んふふ、こんにちは")

    cues = engine._transcribe_array(np.zeros(32000, dtype=np.float32), config=transcribe.WhisperVadConfig())
    assert [c.text for c in cues] == ["こんにちは"]
    assert engine.last_segment_stats["start_repair_ignored_backend"] == "whisperseg"
    assert engine.last_segment_stats["start_repair"]["enabled"] is False
    assert "仅 Silero 生效" in report._start_repair_summary(engine.last_segment_stats)


# --------------------------------------------------------------------------- Step 3.3


def test_step33_defaults_and_basic_tier_symmetry():
    assert params.BY_KEY["whisper.enable_start_repair"].backend_only == "silero"
    assert transcribe.start_repair_enabled(True, "silero") is True
    assert transcribe.start_repair_enabled(True, "whisperseg") is False
    assert transcribe.start_repair_enabled(False, "silero") is False

    assert params.defaults_for("whisper")["whisper.nonverbal_qa"] is False
    assert transcribe.WhisperVadConfig().nonverbal_qa is False
    assert params.BY_KEY["whisper.use_ctc_alignment"].tier == "advanced"

    whisper_basics = {s.key for s in params.specs_for("whisper") if s.tier == "basic"}
    qwen_basics = {s.key for s in params.specs_for("qwen") if s.tier == "basic"}
    assert whisper_basics == {
        "whisper.enable_loudnorm",
        "whisper.vad_backend",
        "whisper.vad_threshold",
        "whisper.strip_nonverbal_edges",
    }
    assert qwen_basics == {
        "qwen.enable_loudnorm",
        "qwen.use_alignment",
        "qwen.vad_backend",
        "qwen.vad_threshold",
        "qwen.max_cue_chars",
        "qwen.strip_nonverbal_edges",
    }


# --------------------------------------------------------------------------- Step 3.4


def test_whisper_generation_kwargs_avoids_duplicate_generation_config_args():
    gc = SimpleNamespace(no_repeat_ngram_size=0, repetition_penalty=1.0, forced_decoder_ids=[(1, 2)])
    engine = transcribe.AnimeWhisperEngine.__new__(transcribe.AnimeWhisperEngine)
    engine._pipe = SimpleNamespace(model=SimpleNamespace(generation_config=gc))

    kwargs = engine._generation_kwargs(5, 1.15)
    assert kwargs == {"language": "Japanese", "task": "transcribe"}
    assert gc.no_repeat_ngram_size == 5
    assert gc.repetition_penalty == 1.15
    assert gc.forced_decoder_ids is None

    # 切回 ngram=None 时必须把单例 generation_config 清 0
    engine._generation_kwargs(None, 1.0)
    assert gc.no_repeat_ngram_size == 0
    assert gc.repetition_penalty == 1.0


def test_transformers_log_filter_suppresses_known_whisper_noise():
    flt = transcribe._TransformersLogFilter()
    def make_rec(msg):
        return logging.LogRecord("transformers", logging.WARNING, "", 0, msg, (), None)
    assert flt.filter(make_rec("Passing `generation_config` together with generation-related arguments")) is False
    assert flt.filter(make_rec("Whisper did not predict an ending timestamp. Also make sure WhisperTimeStampLogitsProcessor was used")) is False
    assert flt.filter(make_rec("Real unexpected warning")) is True


def test_skill_default_transcribe_omits_separate_vad_only():
    skill_md = (
        Path(__file__).resolve().parent.parent
        / "desktop"
        / "resources"
        / "skill"
        / "kikusub-subtitle"
        / "SKILL.md"
    ).read_text(encoding="utf-8")
    assert "kikusub transcribe --engine qwen --dual whisper --separate vad_only" not in skill_md
    assert "kikusub transcribe --engine qwen --dual whisper --json" in skill_md
