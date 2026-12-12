"""通用多语强制对齐模块（Qwen3-ForcedAligner-0.6B，非自回归前向推理）。

为什么选它做中文（及中英混排）精轴主力：
- FireRedASR2-AED 准确率高但无原生时间戳；SenseVoice 虽有 token 时间戳但同音错词较多。
- Qwen3-ForcedAligner-0.6B 支持 11 语种（中文、英文、粤语、日语、韩语等），
  通过单次非自回归前向推理输出 80ms 精度级词/字起止时间（中文 AAS ~33ms、英文 ~37ms），
  在 Apple Silicon MPS 上速度极快，且直接原生支持当前环境里的 `transformers>=5.13`。

硬约束：
- 模块顶层**禁止 import torch / transformers**，只在 `load()` 时延迟导入；
- 资产管理与下载口径对齐 `core/vad.py::whisperseg_asset()`。
"""

from __future__ import annotations

import logging
import os
import threading
from pathlib import Path

from . import model_fetch
from .paths import MODELS_DIR
from .text_cues_zh import TimedChar

log = logging.getLogger(__name__)

ALIGNER_KEY = "qwen3_aligner"
ALIGNER_LABEL = "Qwen3-ForcedAligner-0.6B"
ALIGNER_REPO = "Qwen/Qwen3-ForcedAligner-0.6B-hf"
ALIGNER_DIR_NAME = "qwen3-forced-aligner-0.6b"
ALIGNER_ENV = "KIKUSUB_ALIGNER_DIR"
ALIGNER_REQUIRED_FILES: tuple[str, ...] = (
    "config.json",
    "model.safetensors",
    "processor_config.json",
    "tokenizer.json",
    "tokenizer_config.json",
)
ALIGNER_ALLOW_PATTERNS: tuple[str, ...] = (
    "config.json",
    "model.safetensors",
    "processor_config.json",
    "tokenizer.json",
    "tokenizer_config.json",
    "chat_template.jinja",
    "README.md",
)
ALIGNER_APPROX_BYTES = 1_850_000_000

_DOWNLOAD_LOCK = threading.Lock()
_LOAD_LOCK = threading.Lock()


class ForcedAlignerError(RuntimeError):
    """强制对齐模型下载或推理失败。调用方应捕获并优雅回退到能量对齐。"""


def aligner_dir() -> Path:
    raw = (os.environ.get(ALIGNER_ENV) or "").strip()
    return Path(raw).expanduser() if raw else Path(MODELS_DIR) / ALIGNER_DIR_NAME


def _dir_bytes(directory: Path) -> int:
    total = 0
    try:
        for item in directory.rglob("*"):
            if item.is_file():
                try:
                    total += item.stat().st_size
                except OSError:
                    continue
    except OSError:
        return total
    return total


def aligner_ready(directory: Path | None = None) -> bool:
    target = Path(directory) if directory is not None else aligner_dir()
    return all((target / name).is_file() for name in ALIGNER_REQUIRED_FILES)


def aligner_asset() -> dict:
    """设置页「引擎与模型」用的只读状态；不加载模型、不联网。"""
    directory = aligner_dir()
    ready = aligner_ready(directory)
    size = _dir_bytes(directory)
    return {
        "key": ALIGNER_KEY,
        "label": ALIGNER_LABEL,
        "description": "多语（中英混排/日/粤/韩）逐字毫秒级强制对齐，FireRedASR2 精轴主力（约 1.85 GB，MPS 加速）。",
        "installed": ready,
        "model_dir": str(directory),
        "required_files": list(ALIGNER_REQUIRED_FILES),
        "approx_bytes": ALIGNER_APPROX_BYTES,
        "size_bytes": size,
    }


def _report_progress(progress_cb, ratio: float, message: str) -> None:
    if progress_cb is None:
        return
    try:
        progress_cb(max(0.0, min(1.0, float(ratio))), message)
    except Exception:  # noqa: BLE001
        log.debug("Qwen3-ForcedAligner 进度回调失败", exc_info=True)


def _download_aligner(progress_cb=None) -> None:
    directory = aligner_dir()
    directory.mkdir(parents=True, exist_ok=True)
    _report_progress(progress_cb, 0.01, "正在准备 Qwen3-ForcedAligner-0.6B 权重（约 1.85 GB）…")
    stop = threading.Event()

    def monitor() -> None:
        while not stop.wait(0.8):
            cur = _dir_bytes(directory)
            ratio = min(0.96, 0.02 + cur / ALIGNER_APPROX_BYTES * 0.94)
            _report_progress(
                progress_cb,
                ratio,
                f"正在下载 Qwen3-ForcedAligner {cur / 1024**3:.2f} / "
                f"{ALIGNER_APPROX_BYTES / 1024**3:.2f} GB…",
            )

    watcher = threading.Thread(target=monitor, daemon=True, name="kikusub-aligner-dl")
    watcher.start()
    try:
        model_fetch.snapshot_download_files(
            repo_id=ALIGNER_REPO,
            dest=directory,
            allow_patterns=ALIGNER_ALLOW_PATTERNS,
            progress_cb=progress_cb,
            label=ALIGNER_LABEL,
        )
    except Exception as exc:  # noqa: BLE001
        raise ForcedAlignerError(
            f"Qwen3-ForcedAligner 权重下载失败：{exc}；请在「设置 → 引擎与模型」重试下载，"
            f"或手动将模型放到 {directory}（环境变量 {ALIGNER_ENV} 可指定目录）。"
        ) from exc
    finally:
        stop.set()
        watcher.join(timeout=1.0)

    if not aligner_ready(directory):
        raise ForcedAlignerError(
            f"Qwen3-ForcedAligner 权重不完整：{directory}；缺少必需文件。"
        )
    _report_progress(progress_cb, 1.0, "Qwen3-ForcedAligner-0.6B 已就绪")


def ensure_aligner(progress_cb=None) -> dict:
    """确保对齐权重就绪；已就绪时立即返回，不联网。"""
    with _DOWNLOAD_LOCK:
        if not aligner_ready():
            _download_aligner(progress_cb=progress_cb)
    return aligner_asset()


def _clamp(val: float, low: float, high: float) -> float:
    return max(low, min(high, val))


def map_aligned_words_to_chars(
    text: str,
    items: list[dict],
    seg_start: float,
    seg_end: float,
) -> list[TimedChar]:
    """将 ForcedAligner 输出的词级时间戳回填到保留标点、空格和大小写的原文本字符上。

    关键设计：
    - 词之间的空格、标点、未对齐符号（如 `%`、`:`）**不吞占静音空隙**，
      紧跟在词后的标点/符号以零时长 `(prev_end, prev_end)` 附着，前置标点以 `(first_start, first_start)` 附着，
      让 `split_cues()` 能精准识别真实停顿空隙。
    - 英文多字符词（如 `CURRENT`、`9%`、`11:39`）内部按字符数均分 `[w_start, w_end]`。
    - 若完全匹配不到词（异常情况），返回空列表以便调用方回退到能量对齐。
    """
    raw = text or ""
    if not raw or not items or seg_end <= seg_start:
        return []

    n = len(raw)
    low_raw = raw.lower()
    char_times: list[tuple[float, float] | None] = [None] * n

    cursor = 0
    matched_count = 0
    prev_start = seg_start

    for item in items:
        word = str(item.get("text") or "").strip()
        if not word:
            continue
        low_word = word.lower()
        pos = low_raw.find(low_word, cursor)
        if pos < 0:
            # 局部回退窗口容错（防止极端标点/规范化导致轻微错位）
            pos = low_raw.find(low_word, max(0, cursor - 4))
            if pos < 0:
                continue

        w_start = _clamp(seg_start + float(item.get("start_time", 0.0)), seg_start, seg_end)
        w_end = _clamp(seg_start + float(item.get("end_time", 0.0)), w_start, seg_end)
        w_start = max(w_start, prev_start)
        w_end = max(w_end, w_start)
        prev_start = w_start

        w_len = len(word)
        step = (w_end - w_start) / max(1, w_len)
        for offset in range(w_len):
            idx = pos + offset
            if 0 <= idx < n:
                cs = w_start + step * offset
                ce = w_end if offset == w_len - 1 else w_start + step * (offset + 1)
                char_times[idx] = (cs, ce)

        cursor = max(cursor, pos + w_len)
        matched_count += 1

    if matched_count == 0:
        return []

    # 找第一个有时间戳的字符起点，用于前置未匹配字符（如开引号）
    first_start = seg_start
    for ct in char_times:
        if ct is not None:
            first_start = ct[0]
            break

    out: list[TimedChar] = []
    last_end = first_start
    for idx, ch in enumerate(raw):
        ct = char_times[idx]
        if ct is not None:
            cs, ce = ct
            out.append(TimedChar(ch, cs, ce))
            last_end = ce
        else:
            # 标点、空格、未对齐符号零时长附着在当前位置，不侵占词间停顿空隙
            out.append(TimedChar(ch, last_end, last_end))
    return out


class Qwen3ForcedAlignerLayer:
    """惰性加载的 Qwen3-ForcedAligner-0.6B 封装。"""

    def __init__(self, model_dir: str | Path | None = None) -> None:
        self._custom_dir = Path(model_dir).expanduser() if model_dir else None
        self._model = None
        self._processor = None
        self._device: str = "cpu"
        self._dtype = None

    @property
    def ready(self) -> bool:
        return self._model is not None and self._processor is not None

    def _resolve_dir(self) -> Path:
        return self._custom_dir if self._custom_dir is not None else aligner_dir()

    def load(self, progress_cb=None) -> None:
        if self.ready:
            return
        with _LOAD_LOCK:
            if self.ready:
                return
            directory = self._resolve_dir()
            if not aligner_ready(directory):
                ensure_aligner(progress_cb=progress_cb)
            if progress_cb:
                progress_cb(0.05, "正在加载 Qwen3-ForcedAligner-0.6B…")

            import torch
            from transformers.models.qwen3_asr import (
                Qwen3ASRForTokenClassification,
                Qwen3ASRProcessor,
            )

            if torch.backends.mps.is_available():
                device = "mps"
                dtype = torch.bfloat16
            elif torch.cuda.is_available():
                device = "cuda"
                dtype = torch.bfloat16
            else:
                device = "cpu"
                dtype = torch.float32

            processor = Qwen3ASRProcessor.from_pretrained(str(directory))
            try:
                model = Qwen3ASRForTokenClassification.from_pretrained(
                    str(directory), dtype=dtype
                )
                model.to(device)
            except Exception:
                if device == "mps" and dtype == torch.bfloat16:
                    log.warning("MPS bfloat16 加载失败，降级 float16 重试", exc_info=True)
                    dtype = torch.float16
                    model = Qwen3ASRForTokenClassification.from_pretrained(
                        str(directory), dtype=dtype
                    )
                    model.to(device)
                else:
                    raise
            model.eval()
            self._processor = processor
            self._model = model
            self._device = device
            self._dtype = dtype
            log.info(
                "Qwen3-ForcedAligner-0.6B 已加载 | dir=%s | device=%s | dtype=%s",
                directory,
                device,
                dtype,
            )

    def unload(self) -> bool:
        """卸载权重（漏口 #6：原先缺 `mps.synchronize()`，缓存回收不全）。

        统一走 `core.mem_cleanup.release_accelerator_memory()`：两次 `gc.collect()`
        + `mps.synchronize()` + `empty_cache()` + malloc 归还。返回是否真的卸了东西，
        好让 `shared_release` 报出「这次释放生效了吗」。
        """
        with _LOAD_LOCK:
            had = self._model is not None or self._processor is not None
            self._model = None
            self._processor = None
        if had:
            try:
                from .mem_cleanup import release_accelerator_memory

                release_accelerator_memory()
            except Exception:
                log.debug("释放 MPS 缓存失败", exc_info=True)
            log.info("Qwen3-ForcedAligner 已卸载")
        return had

    def align_segment(
        self,
        audio,
        text: str,
        seg_start: float,
        seg_end: float,
        *,
        language: str | None = "Chinese",
    ) -> list[TimedChar]:
        """对齐单个语音段，返回保留原文本格式的字符级时间轴。"""
        if not text or not text.strip():
            return []
        self.load()
        import numpy as np
        import torch

        wav = np.asarray(audio, dtype=np.float32)
        if wav.size == 0 or seg_end <= seg_start:
            return []

        inputs, word_lists = self._processor.prepare_forced_aligner_inputs(
            audio=wav,
            transcript=text,
            language=language,
        )
        if not word_lists or not word_lists[0]:
            return []

        moved = {}
        for k, v in inputs.items():
            if hasattr(v, "to"):
                if v.is_floating_point() and self._dtype is not None:
                    moved[k] = v.to(device=self._device, dtype=self._dtype)
                else:
                    moved[k] = v.to(device=self._device)
            else:
                moved[k] = v

        with torch.inference_mode():
            outputs = self._model(**moved)
            logits = outputs.logits

        decoded = self._processor.decode_forced_alignment(
            logits,
            moved["input_ids"],
            word_lists,
            timestamp_token_id=self._model.config.timestamp_token_id,
        )
        items = decoded[0] if decoded else []
        return map_aligned_words_to_chars(text, items, seg_start, seg_end)


LAYER = Qwen3ForcedAlignerLayer()
