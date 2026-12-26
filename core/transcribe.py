"""日语影视音频提取、Silero VAD 语音切分与 Anime Whisper 转录流水线。

包含：
- 电影/动漫音轨提取、时间切片与单声道动态响度归一化 (dynaudnorm)
- Silero VAD 语音活动检测与智能片段合并
- Anime Whisper 模型推理与重复抑制 (no_repeat_ngram_size, repetition_penalty)
- 智能分句与时间轴生成 (SRT / VTT / TXT)
- 支持中途打断取消、现场保护并保存已完成的部分字幕
"""

from __future__ import annotations

import logging
import os
import threading
import warnings
from dataclasses import dataclass
from pathlib import Path

warnings.filterwarnings("ignore", message=".*torch.jit.load is deprecated.*")
warnings.filterwarnings("ignore", category=FutureWarning, module="torch.*")
warnings.filterwarnings("ignore", message=".*clean_up_tokenization_spaces.*")
warnings.filterwarnings("ignore", message=".*generation_config.*")
warnings.filterwarnings("ignore", message=".*Passing `generation_config` together with.*")


class _TransformersLogFilter(logging.Filter):
    _SUPPRESSED = (
        "processor_kwargs",
        "Kwargs passed to `processor.__call__`",
        "Passing `generation_config`",
        "WhisperTimeStampLogitsProcessor",
        "Whisper did not predict an ending timestamp",
    )

    def filter(self, record: logging.LogRecord) -> bool:
        msg = record.getMessage()
        return not any(token in msg for token in self._SUPPRESSED)


_TRANSFORMERS_FILTER = _TransformersLogFilter()


def _install_transformers_log_filter() -> None:
    """把过滤器挂到 transformers 及其子 logger 与 handler 上。

    Python logging 的 logger filter 不拦截从子 logger 冒泡上来的记录，必须挂到
    具体子 logger 或 handler 上才能真正拦住 transformers 5.x 的已知噪声告警。
    """
    for name in (
        "transformers",
        "transformers.generation.utils",
        "transformers.models.whisper.tokenization_whisper",
        "transformers.models.whisper.generation_whisper",
    ):
        logger = logging.getLogger(name)
        if _TRANSFORMERS_FILTER not in logger.filters:
            logger.addFilter(_TRANSFORMERS_FILTER)
        for handler in logger.handlers:
            if _TRANSFORMERS_FILTER not in handler.filters:
                handler.addFilter(_TRANSFORMERS_FILTER)


_install_transformers_log_filter()

import numpy as np
import torch

from .vad import get_silero
from .vad_audio import decode_vad_reference
from . import timing_repair
from .nonverbal import (  # noqa: F401 - single source of truth, re-exported for callers/tests
    is_nonverbal_only,
    strip_edge_nonverbal,
    strip_edge_nonverbal_ex,
)
from .vad import (  # noqa: F401 - re-export for sherpa_asr
    VOCAL_GATE_DBFS,
    detect_speech_stamps,
    gate_stamps_by_energy,
    resolve_backend,
    vad_neg_threshold,
)
from .coverage import find_coverage_spans
from .stereo_routing import open_stereo_reader, route_segment_audio
from .paths import APP_ROOT, MODELS_DIR as PATHS_MODELS_DIR
from .procutil import CommandCancelled

log = logging.getLogger(__name__)

# 模型加载/下载是进程级单例操作；并发首次调用不能各自 from_pretrained 一份权重。
_MODEL_LOAD_LOCK = threading.Lock()

os.environ.setdefault("PYTORCH_ENABLE_MPS_FALLBACK", "1")


from .transcribe_audio import (  # noqa: F401
    CUT_MIN_CHUNK_S as CUT_MIN_CHUNK_S,
    CUT_SNAP_FRAME_MS as CUT_SNAP_FRAME_MS,
    CUT_SNAP_S as CUT_SNAP_S,
    FFMPEG_DECODE_TIMEOUT_S as FFMPEG_DECODE_TIMEOUT_S,
    MAX_SEGMENT_S as MAX_SEGMENT_S,
    MAX_SEGMENT_S_LIMIT as MAX_SEGMENT_S_LIMIT,
    MERGE_GAP_S as MERGE_GAP_S,
    MIN_SPEECH_S as MIN_SPEECH_S,
    ONSET_CAP_DB as ONSET_CAP_DB,
    ONSET_FRAME as ONSET_FRAME,
    ONSET_GATE_NONE as ONSET_GATE_NONE,
    ONSET_GATE_SNR as ONSET_GATE_SNR,
    ONSET_GATE_SNR_CAP as ONSET_GATE_SNR_CAP,
    ONSET_HOP as ONSET_HOP,
    ONSET_NOISE_QUANTILE as ONSET_NOISE_QUANTILE,
    ONSET_PAD_MAX_MS as ONSET_PAD_MAX_MS,
    ONSET_PREV_GAP_MS as ONSET_PREV_GAP_MS,
    ONSET_RELATIVE_PEAK as ONSET_RELATIVE_PEAK,
    ONSET_SNR_DB as ONSET_SNR_DB,
    RETRY_GAIN_RANGE as RETRY_GAIN_RANGE,
    RETRY_MAX_CHARS_PER_S as RETRY_MAX_CHARS_PER_S,
    RETRY_REPEAT_MIN_CHARS as RETRY_REPEAT_MIN_CHARS,
    RETRY_TARGET_PEAK as RETRY_TARGET_PEAK,
    SAMPLE_RATE as SAMPLE_RATE,
    VAD_MIN_SILENCE_MS as VAD_MIN_SILENCE_MS,
    VAD_MIN_SPEECH_MS as VAD_MIN_SPEECH_MS,
    VAD_NEG_THRESHOLD_FLOOR as VAD_NEG_THRESHOLD_FLOOR,
    VAD_SPEECH_PAD_MS as VAD_SPEECH_PAD_MS,
    VAD_THRESHOLD as VAD_THRESHOLD,
    VAD_WINDOW_OVERLAP_S as VAD_WINDOW_OVERLAP_S,
    VAD_WINDOW_S as VAD_WINDOW_S,
    _cut_keeps_segment_count as _cut_keeps_segment_count,
    _db_to_gain as _db_to_gain,
    _energy_valley_cut as _energy_valley_cut,
    _frame_rms as _frame_rms,
    _gate_threshold as _gate_threshold,
    _low_prob_runs as _low_prob_runs,
    _refine_bounds_by_pauses as _refine_bounds_by_pauses,
    _retry_gain as _retry_gain,
    chunk_level_stats as chunk_level_stats,
    clamp_stamps_to_audio as clamp_stamps_to_audio,
    decode_wav_16k as decode_wav_16k,
    extend_segment_onsets as extend_segment_onsets,
    extract_audio_16k as extract_audio_16k,
    load_audio_for_transcription as load_audio_for_transcription,
    load_wav_mono as load_wav_mono,
    merge_vad_segments as merge_vad_segments,
    refine_bounds_enabled as refine_bounds_enabled,
)
from .transcribe_cues import (  # noqa: F401
    BLANK_TEXT_RE as BLANK_TEXT_RE,
    CENSOR_MARKS as CENSOR_MARKS,
    FORBIDDEN_WORDS as FORBIDDEN_WORDS,
    HALLUCINATION_LOW_DENSITY as HALLUCINATION_LOW_DENSITY,
    HALLUCINATION_REPEAT as HALLUCINATION_REPEAT,
    HALLUCINATION_SHORT as HALLUCINATION_SHORT,
    HONORIFIC_PREFIXES as HONORIFIC_PREFIXES,
    JAPANESE_PARTICLES as JAPANESE_PARTICLES,
    JP_COMMA_SPLIT_RE as JP_COMMA_SPLIT_RE,
    JP_SENTENCE_SPLIT_RE as JP_SENTENCE_SPLIT_RE,
    PROLONGED_SOUNDS as PROLONGED_SOUNDS,
    PROMPT_MAX_CHARS as PROMPT_MAX_CHARS,
    PROMPT_MAX_GAP_S as PROMPT_MAX_GAP_S,
    REPEATED_CHUNK_RE as REPEATED_CHUNK_RE,
    SMALL_KANA as SMALL_KANA,
    _CUE_SPLIT_PARTICLES as _CUE_SPLIT_PARTICLES,
    _HARD_SPLIT_PARTICLES as _HARD_SPLIT_PARTICLES,
    _HARD_SPLIT_PUNCT as _HARD_SPLIT_PUNCT,
    _PROMPT_DECOR_RE as _PROMPT_DECOR_RE,
    _TERMINAL_PUNCT as _TERMINAL_PUNCT,
    _cap_cue_durations as _cap_cue_durations,
    _hard_split_text as _hard_split_text,
    _is_blank as _is_blank,
    _is_kana as _is_kana,
    _is_kanji as _is_kanji,
    _retry_suspicious as _retry_suspicious,
    _split_overlong_single as _split_overlong_single,
    apply_cue_padding as apply_cue_padding,
    forbidden_cut_positions as forbidden_cut_positions,
    hallucination_risk as hallucination_risk,
    hallucination_risk_reason as hallucination_risk_reason,
    merge_fragmented_cues as merge_fragmented_cues,
    nearest_text_cut as nearest_text_cut,
    prev_text_prompt_enabled as prev_text_prompt_enabled,
    prompt_text_for as prompt_text_for,
    sanitize_pathological_repeats as sanitize_pathological_repeats,
    split_text_into_cues as split_text_into_cues,
    start_repair_enabled as start_repair_enabled,
)

ROOT = APP_ROOT
MODELS_DIR = PATHS_MODELS_DIR


def resolve_model_dir() -> Path:
    env = os.environ.get("ANIME_WHISPER_MODEL")
    return Path(env).expanduser() if env else MODELS_DIR / "anime-whisper"


MODEL_DIR = resolve_model_dir()
ANIME_WHISPER_REPO = "litagin/anime-whisper"
_WEIGHTS_FILE = "model.safetensors"


def model_ready(directory: Path) -> bool:
    return (Path(directory) / _WEIGHTS_FILE).exists()


def download_anime_whisper(dest: Path, progress_cb=None) -> Path:
    os.environ.setdefault("HF_ENDPOINT", "https://hf-mirror.com")
    from huggingface_hub import snapshot_download

    dest = Path(dest)
    if model_ready(dest):
        return dest
    
    if progress_cb:
        progress_cb(0.005, f"首次运行：正在从国内镜像高速下载 {ANIME_WHISPER_REPO}（支持断点续传）…")
    
    log.info("模型下载开始 repo=%s dest=%s endpoint=%s", ANIME_WHISPER_REPO, dest, os.environ.get("HF_ENDPOINT", ""))
    dest.mkdir(parents=True, exist_ok=True)
    
    snapshot_download(
        repo_id=ANIME_WHISPER_REPO,
        local_dir=str(dest),
        ignore_patterns=["figs/*", "*.png", ".gitattributes"],
        max_workers=2,
    )
    log.info("模型下载完成 repo=%s dest=%s", ANIME_WHISPER_REPO, dest)
    return dest

@dataclass
class WhisperVadConfig:
    threshold: float = VAD_THRESHOLD
    min_speech_ms: int = VAD_MIN_SPEECH_MS
    min_silence_ms: int = VAD_MIN_SILENCE_MS
    speech_pad_ms: int = VAD_SPEECH_PAD_MS
    merge_gap_s: float = MERGE_GAP_S
    max_segment_s: float = MAX_SEGMENT_S
    min_speech_s: float = MIN_SPEECH_S
    cue_pad_s: float = 0.0
    enable_sentence_split: bool = True
    max_cue_dur: float = 4.2
    max_cue_chars: int = 20
    enable_loudnorm: bool = True
    # 句首尾的喘气/笑声是否自动剔除（整条只剩发声的碎片一并丢弃）
    strip_nonverbal_edges: bool = True
    # 借用 Qwen 的 CTC 对齐头拿逐字时间（core/align_layer.py）。
    # 默认关：要多常驻一份 Qwen 权重（MPS 4.3 GB），而且要先装 Qwen 引擎。
    use_ctc_alignment: bool = False
    # VAD 切分器：silero（20s 窗，无额外权重）/ whisperseg（推荐，114MB）。
    # 默认用 WhisperSeg：同区间 A/B 中 CER 更低、插入更少、端到端更快，
    # 且对 BGM/环境音几乎不误检。缺权重时会在 VAD 阶段下载并报进度。
    vad_backend: str = "whisperseg"
    # 句首补回：把 VAD 块起点向左扩多少毫秒（0 = 关闭，与旧行为逐字节一致）。
    # 见 `extend_segment_onsets()` 与路线文档 P0-1。
    onset_pad_ms: int = 0
    # 闸门只在 A/B 里切换（不入参数面板）：none / snr / snr_cap。
    onset_gate: str = ONSET_GATE_NONE
    # P0：音频感知的句首静音拉回（保留 end，只把段首静音拉掉）。
    # 仅对 Silero 生效；WhisperSeg 下实测 0 条变动，执行层直接跳过不再全片空算 RMS。
    enable_start_repair: bool = True
    # P0：纯喘息/笑声/拟声进质检队列（`nonverbal` kind）。默认关闭，与 Qwen 统一。
    nonverbal_qa: bool = False
    stereo_dominant_routing: bool = True
    # 反幻觉：把上一条已定稿字幕的文本作为 `prompt_ids` 送给下一条。
    # 只补语义上下文，不改音频边界（对比「多截一段音频再裁回」那条路：没有对齐头
    # 就裁不回来，会串句）。默认关：它改变解码结果，需要按素材 A/B 后再开。
    use_prev_text_prompt: bool = False
    # 分离人声作为 VAD 参考时的绝对能量门控（RMS dBFS）。只在该次转写真的
    # 带 `vad_audio` 时生效；原声路径逐字节不变。`None` = 关闭门控。
    vocal_gate_dbfs: float | None = VOCAL_GATE_DBFS


def build_whisper_config(**overrides) -> WhisperVadConfig:
    values = {k: v for k, v in overrides.items() if v is not None}
    cfg = WhisperVadConfig(**values)
    cfg.max_segment_s = min(max(cfg.max_segment_s, 1.0), MAX_SEGMENT_S_LIMIT)
    cfg.speech_pad_ms = max(0, int(cfg.speech_pad_ms))
    cfg.min_speech_ms = max(0, int(cfg.min_speech_ms))
    cfg.min_silence_ms = max(0, int(cfg.min_silence_ms))
    cfg.min_speech_s = max(0.0, float(cfg.min_speech_s))
    cfg.onset_pad_ms = max(0, min(int(cfg.onset_pad_ms), ONSET_PAD_MAX_MS))
    return cfg


@dataclass
class VadStats:
    audio_s: float = 0.0
    speech_s: float = 0.0
    covered_s: float = 0.0
    segments: int = 0
    cues: int = 0
    chars: int = 0
    cut_s: float = 0.0
    cut_driver: str = ""
    hallucinations: int = 0
    suspect_cues: int = 0

    @property
    def speech_ratio(self) -> float:
        return self.speech_s / self.audio_s if self.audio_s else 0.0

    @property
    def covered_ratio(self) -> float:
        return self.covered_s / self.audio_s if self.audio_s else 0.0

    def describe(self) -> str:
        cut = f"｜实际切分边界 {self.cut_s * 1000:.0f}ms（由{self.cut_driver}决定）" if self.cut_s else ""
        hallucination = f"｜丢弃疑似幻觉 {self.hallucinations} 段" if self.hallucinations else ""
        suspect = f"｜疑似幻觉待复核 {self.suspect_cues} 段" if self.suspect_cues else ""
        return (
            f"VAD 语音占比 {self.speech_ratio * 100:.1f}%"
            f"（送模音频占比 {self.covered_ratio * 100:.1f}%）"
            f"｜{self.segments} 个切片 → 产出 {self.cues} 条字幕 / {self.chars} 字"
            f"｜音频总长 {self.audio_s:.1f}s"
            f"{cut}"
            f"{hallucination}"
            f"{suspect}"
        )


# 字幕数据结构与格式转换在 core.subtitles 里（不依赖 torch），这里原样再导出，
# 保证 `from core.transcribe import SubtitleCue` 等旧写法继续有效。
from .subtitles import (  # noqa: F401
    ELLIPSIS_ONLY_RE,
    SRT_TIME_LINE_RE,
    SubtitleCue,
    cues_to_srt,
    cues_to_txt,
    cues_to_vtt,
    format_duration,
    format_srt_timestamp,
    format_time_tag,
    format_vtt_timestamp,
    is_ellipsis_only,
    parse_srt_timestamp,
    parse_time_str,
    remove_ellipsis_only_cues,
    srt_to_cues,
)


def detect_device() -> str:
    if torch.backends.mps.is_available():
        return "mps"
    if torch.cuda.is_available():
        return "cuda"
    return "cpu"


def detect_dtype(device: str) -> torch.dtype:
    if device in {"mps", "cuda"}:
        return torch.float16
    return torch.float32



class AnimeWhisperEngine:
    def __init__(self, config: WhisperVadConfig | None = None) -> None:
        self.device = detect_device()
        self.dtype = detect_dtype(self.device)
        self.config = config or WhisperVadConfig()
        self.last_stats = VadStats()
        self.last_interrupted = False
        self.last_missed_spans: list[dict] = []
        self.last_coverage_spans: list[dict] = []
        self.last_segment_stats: dict = {}
        self._pipe = None
        self._vad = None
        # `prompt_ids` 的**遥测**，不是开关：`enabled` 由每次整片转写重置（失败时
        # 当轮置 False 作为熔断），上下文本身一律由调用方显式传参——引擎是模块级
        # 单例，把「上一句是什么」留在实例上会让整片任务的尾巴污染下一次单句重转。
        self.last_prompt_ids_stats: dict = {"enabled": False, "applied": 0, "failed": 0}

    @property
    def ready(self) -> bool:
        return self._pipe is not None

    def ensure_model(self, progress_cb=None) -> None:
        if not model_ready(MODEL_DIR):
            download_anime_whisper(MODEL_DIR, progress_cb=progress_cb)

    def load(self, progress_cb=None) -> None:
        if self._pipe is not None:
            return

        with _MODEL_LOAD_LOCK:
            # 双检：等锁期间另一个线程可能已经加载完成。
            if self._pipe is not None:
                return

            self.ensure_model(progress_cb=progress_cb)

            if not model_ready(MODEL_DIR):
                raise FileNotFoundError(
                    f"未能成功获取 litagin/anime-whisper 权重（{MODEL_DIR}）。\n"
                    "请检查网络连接或代理，也可手动指定 ANIME_WHISPER_MODEL。"
                )

            if progress_cb:
                progress_cb(0.015, "模型权重就绪，正在加载至加速设备…")

            from transformers import pipeline

            _install_transformers_log_filter()
            self._vad = get_silero()
            pipe_kwargs = dict(
                model=str(MODEL_DIR),
                device=self.device,
                chunk_length_s=None,
            )
            try:
                pipe = pipeline("automatic-speech-recognition", dtype=self.dtype, **pipe_kwargs)
            except TypeError:
                pipe = pipeline("automatic-speech-recognition", torch_dtype=self.dtype, **pipe_kwargs)

            if hasattr(pipe, "tokenizer") and pipe.tokenizer is not None:
                pipe.tokenizer.clean_up_tokenization_spaces = False

            if hasattr(pipe.model, "generation_config") and pipe.model.generation_config is not None:
                pipe.model.generation_config.forced_decoder_ids = None
            # 最后再赋值：加载中途失败时 _pipe 保持 None，下一次还能重试。
            self._pipe = pipe

    def _aligned_pass(
        self,
        pending: list[tuple[int, int, str, float, float]],
        audio: np.ndarray,
        cfg: "WhisperVadConfig",
        stats: dict,
        progress_cb=None,
    ) -> list[SubtitleCue]:
        """第二遍：**先卸掉 Whisper**，再借 Qwen 的 CTC 对齐头切条。

        顺序是硬要求：release() 必须在 ensure_loaded() 之前，否则 6.7GB（Whisper）
        + 5.1GB（对齐器）会同时常驻。对齐器是纯推理借用，用完立刻 unload()；
        任何一段对齐失败都回退到原来的按字数分配，绝不丢已识别的文本。
        """
        from .align_layer import LAYER
        from .qwen_ctc import QwenCtcConfig

        # 对齐层给的是「真实发声边界」，字幕还要按人工核验版的观影惯例补留白：
        # 提前 0.18s、句尾多停 0.43s，剩下的 0.02 由 apply_cue_padding 用用户自己的
        # cue_pad_s 补上（默认 0.02 → 合计 0.20 / 0.45）。
        cue_cfg = QwenCtcConfig(
            max_cue_dur=cfg.max_cue_dur,
            max_cue_chars=cfg.max_cue_chars,
            strip_nonverbal_edges=cfg.strip_nonverbal_edges,
            cue_pad_start_s=0.18,
            cue_pad_end_s=0.43,
        )
        self.release()
        ready = LAYER.ensure_loaded(progress_cb)
        out: list[SubtitleCue] = []
        total = len(pending)
        try:
            for i, (start, end, text, seg_start_s, seg_end_s) in enumerate(pending, start=1):
                if progress_cb and i % 20 == 1:
                    progress_cb(
                        0.9 + 0.05 * (i - 1) / max(total, 1),
                        f"正在对齐第 {i}/{total} 段…",
                    )
                chunk = audio[start:end]
                if ready:
                    outcome = LAYER.split(chunk, text, offset=seg_start_s, cue=cue_cfg)
                    if outcome.ok and outcome.cues:
                        stats["segments"] += 1
                        stats["chars"] += len(text)
                        out.extend(outcome.cues)
                        continue
                stats["degraded"] += 1
                out.extend(
                    split_text_into_cues(
                        text,
                        seg_start_s,
                        seg_end_s,
                        max_cue_dur=cfg.max_cue_dur,
                        max_cue_chars=cfg.max_cue_chars,
                        audio=chunk,
                        sample_rate=SAMPLE_RATE,
                    )
                )
        finally:
            # 无论成功、失败还是被取消，都不能把 5GB 的对齐器留在显存里。
            LAYER.unload()
        return out

    def _generation_kwargs(self, ngram_val: int | None, penalty_val: float) -> dict:
        """本次解码的生成参数（含对 generation_config 的修正）。

        抽出来是为了让「窗口直送」（`transcribe_window`）与整片转写走**同一条**解码路径：
        P0-2 那次 probe 只做了 qwen，就是因为 Whisper 的这层参数藏在闭包里，
        另拷一份等于第二份真相。

        repetition_penalty / no_repeat_ngram_size 已直接写入 model.generation_config，
        不再在 generate_kwargs 中重复传参，避免触发 transformers 的弃用告警。
        """
        has_gen_cfg = False
        for target in (
            getattr(self._pipe, "generation_config", None),
            getattr(getattr(self._pipe, "model", None), "generation_config", None),
        ):
            if target is not None:
                has_gen_cfg = True
                target.no_repeat_ngram_size = int(ngram_val) if ngram_val is not None else 0
                target.repetition_penalty = penalty_val
                target.forced_decoder_ids = None
        kwargs: dict = {"language": "Japanese", "task": "transcribe"}
        if not has_gen_cfg:
            if ngram_val is not None:
                kwargs["no_repeat_ngram_size"] = ngram_val
            if penalty_val > 1.0:
                kwargs["repetition_penalty"] = penalty_val
        return kwargs

    def _decode_chunk(
        self,
        buf: np.ndarray,
        generate_kwargs: dict,
        *,
        timestamps: bool = False,
        prompt_text: str = "",
    ) -> str:
        """解一段音频。

        `prompt_text`（上一条已定稿字幕、已过 :func:`prompt_text_for` 的闸门）作为
        Whisper 的 `prompt_ids` 一起送进去：只补语义上下文，**不改音频边界**，因此
        不会像「多截 0.3–0.5s 音频再裁回」那样污染起止时间。

        **上下文一律显式传参，不读实例状态**：`ENGINE` 是模块级单例，整片转写、
        核对台单句重转（`core.short_clip`）与「另一引擎听一遍」（`transcribe_window`）
        共用同一个实例；把「上一句是什么」存在实例上，上一次整片任务的尾巴会污染
        下一次单句重转，取消/异常退出时还会把旧上下文留在里面。

        失败熔断：`last_prompt_ids_stats["enabled"]` 由每次整片转写重置为本次开关，
        这里一旦抛错就把它置 False，本轮后续段落不再重复踩同一个坑（例如权重与设备
        不匹配），但**不影响**别的调用方——它们本来就不会传 `prompt_text`。
        """
        stats = dict(getattr(self, "last_prompt_ids_stats", {}) or {})
        # 兜底自愈：权重可能被外部卸载（空闲巡检 / 换引擎让路 / 对齐层让显存）。
        # 2026-11-26 真机事故就是 `self._pipe is None` 时直接调用，报
        # `TypeError: 'NoneType' object is not callable`，整片任务判死。服务端现在
        # 用 `EngineIdleReleaser.hold()` 租约保证转写期间不会被卸；真走到这里就
        # 重新加载一次，让任务继续，而不是把已完成的部分全丢掉。
        if self._pipe is None:
            log.warning("Anime Whisper 权重被意外卸载，重新加载后继续解码")
            self.load()
        pipe = self._pipe
        if pipe is None:
            raise RuntimeError("Anime Whisper 权重未能加载，无法继续转写")
        kwargs = generate_kwargs
        if prompt_text and not timestamps and stats.get("enabled"):
            try:
                tokenizer = getattr(pipe, "tokenizer", None)
                if tokenizer is None:
                    raise RuntimeError("pipeline 没有 tokenizer")
                ids = tokenizer.get_prompt_ids(
                    prompt_text[-PROMPT_MAX_CHARS:], return_tensors="pt"
                )
                device = getattr(pipe, "device", None)
                if device is not None:
                    ids = ids.to(device)
                kwargs = {**generate_kwargs, "prompt_ids": ids}
            except Exception as exc:  # noqa: BLE001 - 上下文只是增益，失败要能继续
                log.warning("prompt_ids 不可用，本轮关闭该开关：%s", exc)
                stats["enabled"] = False
                stats["failed"] = int(stats.get("failed", 0)) + 1
                self.last_prompt_ids_stats = stats
                kwargs = generate_kwargs
        res = pipe(
            {"array": buf, "sampling_rate": SAMPLE_RATE},
            generate_kwargs=kwargs,
            return_timestamps=bool(timestamps),
        )
        if kwargs is not generate_kwargs:
            stats = dict(getattr(self, "last_prompt_ids_stats", {}) or {})
            stats["applied"] = int(stats.get("applied", 0)) + 1
            self.last_prompt_ids_stats = stats
        return (res.get("text") or "").strip()

    def transcribe_window(
        self,
        audio: np.ndarray,
        *,
        config: "WhisperVadConfig | None" = None,
        no_repeat_ngram_size: int = 5,
        repetition_penalty: float = 1.15,
    ) -> str:
        """把**一段窗口音频**直接送模，返回文本（P1-1「另一引擎听一遍」用）。

        与整片转写的区别只有两处：不跑 VAD（窗口是调用方给的）、不做幻觉门控
        （没有相邻段可比）。句首尾的非台词发声照样剔——产品里这条字幕也会被剔，
        不剔的话「另一引擎」会凭空多出气声，看起来像它更差。
        """
        self.load()
        cfg = config or self.config
        ngram = int(no_repeat_ngram_size) if int(no_repeat_ngram_size) > 0 else None
        penalty = float(repetition_penalty) if float(repetition_penalty) > 1.0 else 1.0
        kwargs = self._generation_kwargs(ngram, penalty)
        buf = np.ascontiguousarray(audio, dtype=np.float32)
        text = self._decode_chunk(buf, kwargs)
        if cfg.strip_nonverbal_edges:
            text = strip_edge_nonverbal_ex(text)[0]
        if _is_blank(text):
            text = self._decode_chunk(_retry_gain(buf), kwargs)
            if cfg.strip_nonverbal_edges:
                text = strip_edge_nonverbal_ex(text)[0]
        return text.strip()

    def release(self) -> None:
        """卸掉权重，把内存让给别的模型。

        `whisper.use_ctc_alignment` 打开时，对齐层要再装一份 Qwen（实测 MPS 4.3GB）。
        6.7GB + 5.1GB 同时常驻会在 16GB 机器上把系统挤到换页，所以对齐这一遍
        **必须先卸掉 Whisper 再加载对齐器**（`_aligned_pass` 里按这个顺序调）。
        """
        if self._pipe is None:
            return
        with _MODEL_LOAD_LOCK:
            self._pipe = None
            # 漏口 #3：Silero 现在是 `core.vad` 的共享实例，但引擎自己这份引用不清，
            # `core.vad.release()` 之后它仍然活着——「卸载了但内存没降」。
            self._vad = None
            # 漏口 #6：MPS 异步队列，不先 synchronize() 就 empty_cache() 只能归还一部分。
            from .mem_cleanup import release_accelerator_memory

            release_accelerator_memory()
            log.info("Anime Whisper 权重已卸载（让位给对齐层）")

    def transcribe_file(
        self,
        media_path: str | Path,
        *,
        config: WhisperVadConfig | None = None,
        no_repeat_ngram_size: int = 5,
        repetition_penalty: float = 1.15,
        progress_cb=None,
        cancel_event: threading.Event | None = None,
        start_time_s: float | None = None,
        end_time_s: float | None = None,
        time_offset: float = 0.0,
        vad_audio_path: str | Path | None = None,
    ) -> list[SubtitleCue]:
        self.load(progress_cb=progress_cb)
        self.last_interrupted = False
        self.last_coverage_spans = []
        cfg = config or self.config
        media_path = Path(media_path)
        if progress_cb:
            slice_desc = f"（片段：{start_time_s or 0.0:.1f}s ~ {end_time_s:.1f}s）" if end_time_s else ""
            progress_cb(0.02, f"正在提取 16kHz 音频并进行动态响度优化{slice_desc}…")
        audio = None
        try:
            audio = load_audio_for_transcription(
                media_path,
                enable_loudnorm=cfg.enable_loudnorm,
                start_time_s=start_time_s,
                end_time_s=end_time_s,
                tmp_prefix="anime-whisper-",
                cancel_event=cancel_event,
            )
        except CommandCancelled:
            self.last_interrupted = True
            if progress_cb:
                progress_cb(0.99, "🛑 已取消音频解码…")
            return []
        # 人声分离的 VAD 参考音频**不在这里解**：两份全片数组要一直活到 VAD 结束，
        # 放在这一帧就会钉住整条解码循环（2h 影片 ≈ 920 MB）。路径直接往下传，
        # 由真正跑循环的 `_transcribe_array` 在自己的帧里解码并立刻放手。
        return self._transcribe_array(
            audio,
            config=cfg,
            no_repeat_ngram_size=no_repeat_ngram_size,
            repetition_penalty=repetition_penalty,
            progress_cb=progress_cb,
            cancel_event=cancel_event,
            time_offset=time_offset,
            vad_audio_path=vad_audio_path,
            media_path=media_path,
            stereo_range=(start_time_s, end_time_s),
        )

    def _transcribe_array(
        self,
        audio: np.ndarray,
        *,
        config: WhisperVadConfig | None = None,
        no_repeat_ngram_size: int = 5,
        repetition_penalty: float = 1.15,
        progress_cb=None,
        cancel_event: threading.Event | None = None,
        time_offset: float = 0.0,
        vad_audio: np.ndarray | None = None,
        vad_level_audio: np.ndarray | None = None,
        vad_audio_path: str | Path | None = None,
        media_path: str | Path | None = None,
        stereo_range: tuple[float | None, float | None] = (None, None),
    ) -> list[SubtitleCue]:
        if vad_audio_path is not None and vad_audio is None:
            # 在**这一帧**里解码：本函数就是跑解码循环的那一帧，所以 VAD 用完
            # 立刻置 None 就能真正释放（外层 `transcribe_file` 只传路径，不持有）。
            if progress_cb:
                progress_cb(0.06, "正在准备人声分离后的 VAD 参考音频（识别仍用原声）…")
            try:
                vad_audio, vad_level_audio = decode_vad_reference(
                    vad_audio_path,
                    enable_loudnorm=(config or self.config).enable_loudnorm,
                    cancel_event=cancel_event,
                )
            except CommandCancelled:
                self.last_interrupted = True
                if progress_cb:
                    progress_cb(0.99, "🛑 已取消音频解码…")
                return []
        if progress_cb:
            progress_cb(0.08, "正在用 VAD 精确定位语音边界…")

        cfg = config or self.config
        self.last_missed_spans = []
        self.last_coverage_spans = []
        self.last_segment_stats = {}
        backend = resolve_backend(getattr(cfg, "vad_backend", None))
        vad_meta: dict = {}
        # vad_only 人声分离：切分看干净人声，吐字听原声。两份音频是同一段时间，
        # 样本下标可直接复用（只夹紧越界）；不传时与原实现逐字节一致。
        vad_ref = audio
        if vad_audio is not None:
            candidate = np.asarray(vad_audio, dtype=np.float32)
            if candidate.size:
                vad_ref = candidate
        stamps = detect_speech_stamps(
            vad_ref,
            self._vad,
            threshold=float(cfg.threshold),
            min_speech_ms=int(cfg.min_speech_ms),
            min_silence_ms=int(cfg.min_silence_ms),
            speech_pad_ms=int(cfg.speech_pad_ms),
            backend=backend,
            fallback_backend="silero",
            backend_stats=vad_meta,
            progress_cb=(
                (lambda ratio, message: progress_cb(0.02 + 0.06 * ratio, message))
                if progress_cb
                else None
            ),
        )
        self.last_segment_stats["vad_backend"] = vad_meta
        # 只有分离人声做 VAD 参考时才做能量门控；原声路径不传 level 音频，
        # 行为与旧版逐字节一致。门控看的是**未归一化**的真实电平，
        # 所以 dynaudnorm 放大出来的近静音段会被丢掉，正常对白不受影响。
        if vad_ref is not audio and vad_level_audio is not None:
            gate_dbfs = getattr(cfg, "vocal_gate_dbfs", VOCAL_GATE_DBFS)
            if gate_dbfs is not None:
                gate_stats: dict = {}
                stamps = gate_stamps_by_energy(
                    stamps,
                    vad_level_audio,
                    floor_dbfs=float(gate_dbfs),
                    stats=gate_stats,
                )
                self.last_segment_stats["vocal_gate"] = gate_stats
        if vad_ref is not audio:
            stamps = clamp_stamps_to_audio(stamps, len(audio))
            mismatch = abs(len(vad_ref) - len(audio)) / SAMPLE_RATE
            if mismatch > 0.5:
                log.warning(
                    "VAD 参考音频与识别音频长度不一致（%.2fs），已按识别音频夹紧边界",
                    mismatch,
                )
        self.last_segment_stats["vad_audio"] = (
            "vocals" if vad_ref is not audio else "original"
        )
        # VAD / 门控 / 夹紧到此全部用完：两份全片数组（2h ≈ 920 MB）当场放手，
        # 别让它们在下面几十分钟的解码循环里继续挂着。
        vad_audio = None
        vad_level_audio = None
        vad_ref = None
        raw_speech_s = sum((s["end"] - s["start"]) for s in stamps) / SAMPLE_RATE
        segments = merge_vad_segments(
            stamps,
            max_segment_s=min(float(cfg.max_segment_s), MAX_SEGMENT_S_LIMIT),
            merge_gap_s=float(cfg.merge_gap_s),
            min_speech_s=float(cfg.min_speech_s),
            audio=audio,
            snap_stats=self.last_segment_stats,
        )
        # 句首补回在合并之后：先扩再合并会把 0.3–0.5s 的句间空隙填掉，
        # 两句话被并成一个送模块。`0` 时原样返回，不改变任何旧行为。
        # 它补偿的是 Silero 的起点系统性偏晚（P0-1 标定）；WhisperSeg 的帧级
        # 概率已贴合真实发声，对它有值也不会生效——参数面板按同一口径置灰。
        onset_pad_ms = int(cfg.onset_pad_ms)
        used_backend = str(vad_meta.get("used") or backend)
        if onset_pad_ms and used_backend != "silero":
            self.last_segment_stats["onset_pad_ignored_backend"] = used_backend
            onset_pad_ms = 0
        segments = extend_segment_onsets(
            segments,
            audio,
            pad_ms=onset_pad_ms,
            gate=str(getattr(cfg, "onset_gate", ONSET_GATE_NONE) or ONSET_GATE_NONE),
            stats=self.last_segment_stats,
        )
        if not segments:
            # VAD 没命中任何语音时**不要**把整段音频兜底送模。
            # 旧行为 segments = [(0, len(audio))] 会把静音/雨声/纯音乐整段交给
            # Whisper，模型在这类非语音输入上会稳定地产出「すぅう…」这类幻觉字幕，
            # 而且能突破 max_segment_s（实测 30s 静音段直接送模）。
            # 这里返回空结果，由上层统一提示「未检测到有效语音」。
            if progress_cb:
                progress_cb(0.95, "未检测到有效语音（VAD 未命中任何语音段）…")
            self.last_stats = VadStats(audio_s=len(audio) / SAMPLE_RATE)
            return []

        # P0：句首静音拉回（仅 Silero 生效）。WhisperSeg 下跳过全片 RMS 估计与拉回。
        start_repair_on = start_repair_enabled(bool(cfg.enable_start_repair), used_backend)
        if cfg.enable_start_repair and not start_repair_on:
            self.last_segment_stats["start_repair_ignored_backend"] = used_backend
        start_repair_stats = timing_repair.empty_stats(
            enabled=start_repair_on
        )
        noise_floor = (
            timing_repair.estimate_noise_floor(audio, SAMPLE_RATE)
            if start_repair_on
            else 0.0
        )

        ngram_val = int(no_repeat_ngram_size) if int(no_repeat_ngram_size) > 0 else None
        penalty_val = float(repetition_penalty) if float(repetition_penalty) > 1.0 else 1.0

        generate_kwargs = self._generation_kwargs(ngram_val, penalty_val)

        cues: list[SubtitleCue] = []
        total = len(segments)
        prev_text = ""
        # 上一句的收尾时间与「是否可疑」，只用于 `use_prev_text_prompt` 的两道闸门；
        # 上下文本身通过 `prompt_now` 显式传给 `_decode_chunk`，不落实例属性。
        prompt_on = prev_text_prompt_enabled(
            bool(getattr(cfg, "use_prev_text_prompt", False)), used_backend
        )
        if getattr(cfg, "use_prev_text_prompt", False) and not prompt_on:
            # 显式留痕：用户勾了但后端不生效，统计里能查到原因（不影响字幕）。
            self.last_segment_stats["prev_text_prompt_ignored_backend"] = used_backend
        prev_seg_end_s: float | None = None
        prev_suspicious = False
        prompt_now = [""]

        def _decode(buf: np.ndarray, *, timestamps: bool = False) -> str:
            # 「上一段文本」原本只给幻觉复核用，现在同时当 prompt_ids 的上下文。
            return self._decode_chunk(
                buf,
                generate_kwargs,
                timestamps=timestamps,
                prompt_text=prompt_now[0],
            )

        # 引擎是模块级单例（`ENGINE = AnimeWhisperEngine()`），self.config 是一份
        # 默认值快照；本次运行的 cfg 走参数传进来，所以开关从这里落到遥测上，
        # 再由 `prompt_now` 逐段显式下发。
        self.last_prompt_ids_stats = {
            "enabled": prompt_on,
            "applied": 0,
            "failed": 0,
        }

        hallucination_drops = 0
        suspect_cues = 0
        nonverbal_skips = 0
        # 纯发声待核：只留前 50 条（audit 还会再截到 20 条），避免长片刷爆 payload。
        nonverbal_spans: list[dict] = []
        aligned_stats = {"segments": 0, "chars": 0, "degraded": 0}
        # 走对齐层时段落先排队，循环结束后统一处理（前后两遍不共用显存）
        pending: list[tuple[int, int, str, float, float]] = []
        # 逐段留档：报告里的【幻觉门控】/【幻觉复核】直接列这些记录，
        # 不再只把明细打到终端。字段与漏句记录保持同一形状，便于对照。
        hallucination_spans: list[dict] = []
        with open_stereo_reader(media_path, enabled=cfg.stereo_dominant_routing, enable_loudnorm=cfg.enable_loudnorm, start_time_s=stereo_range[0], end_time_s=stereo_range[1], cancel_event=cancel_event) as _st:
            for i, (start, end) in enumerate(segments, start=1):
                if cancel_event and cancel_event.is_set():
                    self.last_interrupted = True
                    if progress_cb:
                        progress_cb(0.99, f"🛑 用户已中途取消，正在保存前 {len(cues)} 条字幕…")
                    break

                if progress_cb:
                    ratio = 0.1 + 0.85 * (i - 1) / max(total, 1)
                    progress_cb(ratio, f"正在识别第 {i}/{total} 段… (可随时点击取消)")

                chunk = route_segment_audio(audio[start:end], _st, start, end, self._vad, self.last_segment_stats, enable_loudnorm=cfg.enable_loudnorm)
                if chunk.size == 0:
                    continue

                seg_start_s = (start / SAMPLE_RATE) + time_offset
                seg_end_s = (end / SAMPLE_RATE) + time_offset
                seg_dur_s = (end - start) / SAMPLE_RATE

                # 上一句能不能当上下文：长停顿 / 可疑幻觉 / 纯装饰一律不传
                # （`prompt_text_for` 是唯一判断处，单测在 tests/test_params.py）。
                prompt_now[0] = (
                    prompt_text_for(
                        prev_text,
                        gap_s=(
                            None if prev_seg_end_s is None else seg_start_s - prev_seg_end_s
                        ),
                        suspicious=prev_suspicious,
                    )
                    if prompt_on
                    else ""
                )

                text = _decode(chunk)
                raw_text = text
                head_removed = tail_removed = False
                stripped_to_empty = False
                if cfg.strip_nonverbal_edges and not _is_blank(text):
                    cleaned, head_removed, tail_removed = strip_edge_nonverbal_ex(text)
                    stripped_to_empty = _is_blank(cleaned)
                    text = cleaned
                reason = ""
                if _is_blank(text):
                    if cancel_event and cancel_event.is_set():
                        self.last_interrupted = True
                        if progress_cb:
                            progress_cb(0.99, f"🛑 用户已中途取消，正在保存前 {len(cues)} 条字幕…")
                        break
                    retry_text = _decode(_retry_gain(chunk))
                    if not _is_blank(retry_text):
                        raw_text = retry_text
                    text = retry_text
                    head_removed = tail_removed = False
                    if cfg.strip_nonverbal_edges and not _is_blank(text):
                        cleaned, head_removed, tail_removed = strip_edge_nonverbal_ex(text)
                        stripped_to_empty = _is_blank(cleaned)
                        text = cleaned
                    if not _is_blank(text) and _retry_suspicious(text, seg_dur_s, prev_text):
                        text, reason = "", "retry-suspicious"
                        stripped_to_empty = False
                    elif _is_blank(text) and not stripped_to_empty:
                        reason = "empty-after-retry"

                # 删掉了句首/句尾的发声，仅在 Silero 下尝试按停顿收边界：
                # WhisperSeg 自身已是帧级边界，再用 Silero 逐帧推边界只会把句中停顿误推数秒。
                if refine_bounds_enabled(used_backend) and (head_removed or tail_removed) and not _is_blank(text):
                    head_off, tail_off = _refine_bounds_by_pauses(
                        chunk,
                        self._vad,
                        head_removed=head_removed,
                        tail_removed=tail_removed,
                    )
                    seg_start_s = (start / SAMPLE_RATE) + head_off + time_offset
                    seg_end_s = (start / SAMPLE_RATE) + tail_off + time_offset
                    seg_dur_s = max(0.05, tail_off - head_off)

                # 纯喘气/笑声/口腔拟声：不论「剔除句首尾发声」开关是否打开，都先判定一次。
                # 开关关闭时它仍作为字幕保留（用户要笑声），但下面的句首拉回会跳过它，
                # 避免把笑声的起音当成静音拉掉。
                nonverbal_only = stripped_to_empty or (
                    (not _is_blank(text)) and is_nonverbal_only(text, seg_dur_s)
                )
                if cfg.strip_nonverbal_edges and nonverbal_only:
                    # 纯喘气/笑声/口腔拟声：删掉端点的发声后什么都不剩，不该占一条字幕，
                    # 也不该进漏句清单（它本来就不是台词）。开启 nonverbal_qa 时记入质检队列。
                    nonverbal_skips += 1
                    candidate = (raw_text if stripped_to_empty else text).strip()
                    if (
                        cfg.nonverbal_qa
                        and len(candidate) >= 2
                        and seg_dur_s >= 0.6
                        and len(nonverbal_spans) < 50
                    ):
                        nonverbal_spans.append({
                            "start": round(seg_start_s, 3),
                            "end": round(seg_end_s, 3),
                            "dur": round(seg_dur_s, 2),
                            "text": candidate[:120],
                            "rule": "sound-only",
                            **chunk_level_stats(chunk),
                        })
                    log.debug("跳过非台词发声段 | %.2fs | %r", seg_dur_s, candidate[:40])
                    continue

                rule = hallucination_risk_reason(text, seg_dur_s) if not _is_blank(text) else ""
                if rule:
                    try:
                        verified = _decode(chunk, timestamps=True)
                    except Exception:
                        log.debug("时间戳复核失败，保留原结果", exc_info=True)
                        verified = text
                    record = {
                        "start": round(seg_start_s, 3),
                        "end": round(seg_end_s, 3),
                        "dur": round(seg_dur_s, 2),
                        "text": text.strip()[:80],
                        "rule": rule,
                        **chunk_level_stats(chunk),
                    }
                    if _is_blank(verified):
                        hallucination_drops += 1
                        hallucination_spans.append({**record, "verdict": "dropped"})
                        # 明细进报告（【幻觉门控】），终端只在 debug 留底
                        log.debug(
                            "丢弃疑似幻觉段 | %.2fs | rule=%s | %r",
                            seg_dur_s,
                            rule,
                            text[:60],
                        )
                        continue
                    suspect_cues += 1
                    hallucination_spans.append({**record, "verdict": "suspect"})
                    log.debug(
                        "疑似幻觉（保留待复核） | %.2fs | rule=%s | %r",
                        seg_dur_s,
                        rule,
                        text[:60],
                    )

                if _is_blank(text):
                    self.last_missed_spans.append({
                        "start": round(seg_start_s, 3),
                        "end": round(seg_end_s, 3),
                        "dur": round(seg_end_s - seg_start_s, 2),
                        "reason": reason or "empty-after-retry",
                        **chunk_level_stats(chunk),
                    })
                    continue
                prev_text = text
                prev_seg_end_s = seg_end_s
                # 可疑但保留待复核的句子不当下一句的上下文：那等于把幻觉坐实成提示。
                prev_suspicious = bool(rule)

                # P0：保留 end，只把段首静音拉掉（仅 Silero 生效）。CTC 对齐路径不做——
                # 对齐层会自己给出逐字时间，改 offset 反而会破坏对齐。
                if start_repair_on and not cfg.use_ctc_alignment:
                    lead_s = timing_repair.leading_silence_seconds(
                        chunk, SAMPLE_RATE, noise_floor=noise_floor
                    )
                    pull = timing_repair.plan_start_pull(
                        start=seg_start_s,
                        end=seg_end_s,
                        lead_s=lead_s,
                        text=text,
                        prev_end=(cues[-1].end if cues else None),
                        head_removed=bool(head_removed),
                        nonverbal=bool(nonverbal_only),
                    )
                    timing_repair.record(start_repair_stats, pull)
                    if pull.pulled:
                        seg_start_s = pull.start
                        seg_dur_s = max(0.05, seg_end_s - seg_start_s)

                if cfg.use_ctc_alignment:
                    # 只排队，不对齐：对齐器要多占 5GB，必须等 Whisper 卸掉再加载，
                    # 否则两份大模型会同时常驻（见 release()）。
                    pending.append((start, end, text, seg_start_s, seg_end_s))
                    continue
                if cfg.enable_sentence_split:
                    sub_cues = split_text_into_cues(
                        text,
                        seg_start_s,
                        seg_end_s,
                        max_cue_dur=cfg.max_cue_dur,
                        max_cue_chars=cfg.max_cue_chars,
                        audio=chunk,
                        sample_rate=SAMPLE_RATE,
                    )
                    cues.extend(sub_cues)
                else:
                    cues.append(
                        SubtitleCue(
                            start=seg_start_s,
                            end=seg_end_s,
                            text=text,
                        )
                    )

        if pending:
            if progress_cb and not self.last_interrupted:
                progress_cb(0.9, f"正在对齐第 1/{len(pending)} 段（卸下 Whisper 后借用 Qwen 对齐头）…")
            cues.extend(self._aligned_pass(pending, audio, cfg, aligned_stats, progress_cb))
            self.last_segment_stats["ctc_alignment"] = dict(aligned_stats)

        cues = merge_fragmented_cues(
            cues,
            max_cue_chars=cfg.max_cue_chars,
            max_cue_dur=cfg.max_cue_dur,
        )
        cues = apply_cue_padding(cues, cfg.cue_pad_s, (len(audio) / SAMPLE_RATE) + time_offset)

        # 覆盖审计：只读旁路，不影响上面任何一条字幕。主 VAD 没切到的空白
        # 在这里才有可能被看见；局部归一化后再跑一次 Silero 只用于打分。
        if not self.last_interrupted and cues:
            try:
                self.last_coverage_spans = find_coverage_spans(
                    audio, cues, self._vad, time_offset=time_offset, media_path=media_path
                )
            except Exception:
                log.debug("覆盖审计失败（不影响转写）", exc_info=True)

        silence_cut = int(cfg.min_silence_ms) / 1000.0
        merge_cut = float(cfg.merge_gap_s)
        cut_s = max(silence_cut, merge_cut)
        cut_driver = "停顿阈值" if silence_cut >= merge_cut else "合并间隔"

        self.last_stats = VadStats(
            audio_s=len(audio) / SAMPLE_RATE,
            speech_s=raw_speech_s,
            covered_s=sum((e - s) for s, e in segments) / SAMPLE_RATE,
            segments=len(segments),
            cues=len(cues),
            chars=sum(len(c.text) for c in cues),
            cut_s=cut_s,
            cut_driver=cut_driver,
            hallucinations=hallucination_drops,
            suspect_cues=suspect_cues,
        )
        self.last_segment_stats["nonverbal_skips"] = nonverbal_skips
        self.last_segment_stats["nonverbal_spans"] = nonverbal_spans
        self.last_segment_stats["start_repair"] = start_repair_stats
        self.last_segment_stats["hallucination_drops"] = hallucination_drops
        self.last_segment_stats["suspect_cues"] = suspect_cues
        self.last_segment_stats["hallucination_spans"] = hallucination_spans

        if progress_cb and not self.last_interrupted:
            progress_cb(0.98, "正在整理字幕…")
        return cues


ENGINE = AnimeWhisperEngine()
