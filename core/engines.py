"""引擎注册表（无 UI、无 torch 依赖）。

**新增引擎时只改这里 + `core/pipeline.py` 的引擎映射**，桌面端的「引擎配置页」
会自动多出一张卡片（语种、体积、启用开关、一键下载都由这张表驱动）。

为什么单独成文件：旧实现把引擎元信息散在 `server/app.py` 的 `/api/config`
里，只有 key/label/desc 三项，前端没法知道「装没装、多大、支持什么语种」。
现在安装检测只看文件名与目录，不 import torch，所以设置页可以秒开。
"""

from __future__ import annotations

import os
import threading
import time
from dataclasses import dataclass
from pathlib import Path

from .paths import MODELS_DIR

GiB = 1024**3


@dataclass(frozen=True, slots=True)
class EngineSpec:
    key: str
    label: str
    short_label: str
    description: str
    languages: tuple[str, ...]
    purpose: str
    hf_repo: str
    dir_name: str
    env_var: str
    approx_bytes: int
    min_ram_gb: float
    notes: str = ""
    downloadable: bool = True
    # 推理运行时族：whisper / qwen / sherpa。pipeline 与报告按它分派，
    # 新加同族引擎（例如再上一个 sherpa 模型）不用改分派代码。
    family: str = "whisper"
    # 判断“装好了没”的必需文件；全部存在才算 installed。
    required_files: tuple[str, ...] = ()
    # 产物文件名标签（原始转写与交付文件共用）：带空格/加号的展示名不适合进文件名，
    # 所以在这里单独登记一份。例：.AnimeWhisper.srt / .Qwen3-ASR.srt。
    # 新增引擎必须填；`core.export_naming` 与 `core.pipeline.output_suffix` 只读这里，
    # 不许在别处再维护第二份文件名白名单（红线 #12）。
    file_tag: str = ""
    # 历史标签：旧版本产物用过 .whisper / .qwen 等，导入与版本推断仍要认。
    legacy_tags: tuple[str, ...] = ()
    # 能否做「另一引擎复核」：把一段字幕窗口直接送模型、只回文本
    # （`transcribe_window`）。这是能力标记，不是引擎 key 白名单——复核接口与
    # 前端下拉都只读这里，新增引擎时不许在别处再写一份 key 判断（红线 #12）。
    reviewable: bool = False

    @property
    def approx_label(self) -> str:
        return f"约 {self.approx_bytes / GiB:.1f} GB"


ENGINES: tuple[EngineSpec, ...] = (
    EngineSpec(
        key="whisper",
        label="Anime Whisper",
        short_label="Whisper",
        description="针对动漫、影视与广播剧微调的 Whisper，口语识别自然连贯，内置幻觉过滤。",
        languages=("日语",),
        purpose="日语通稿 · 自然断句",
        hf_repo="litagin/anime-whisper",
        dir_name="anime-whisper",
        env_var="ANIME_WHISPER_MODEL",
        approx_bytes=int(2.8 * GiB),
        # 实测（tune/mem_probe.py，苹果 48 GB / M5）：fp32 权重常驻进程 RSS 4.6 GB，
        # MPS 上还有 fp16 副本 2.1 GB，合计峰值 6.7 GB。原来的 6 GB 是照权重大小猜的，
        # 比真实峰值还低——8 GB 机器会开始换页。
        min_ram_gb=12.0,
        notes="支持 WhisperSeg / Silero VAD 切分；无原生逐字对齐，可选借用 Qwen 对齐头提升时间轴精度。",
        family="whisper",
        required_files=("model.safetensors",),
        file_tag="AnimeWhisper",
        legacy_tags=("whisper", "anime-whisper"),
        reviewable=True,
    ),
    EngineSpec(
        key="qwen",
        label="Qwen3-ASR + CTC",
        short_label="Qwen3",
        description="日语微调模型配 CTC 对齐头，先出文本再按发声帧逐字对齐，速度快且时间轴最准。",
        languages=("日语",),
        purpose="日语精轴 · 逐字对齐",
        hf_repo="jaykwok/Qwen3-ASR-1.7B-JA-Anime-Galgame-hf",
        dir_name="qwen3-asr-ja-anime",
        env_var="QWEN3_ASR_MODEL",
        approx_bytes=int(3.8 * GiB),
        # 实测（tune/mem_probe.py）：bf16 权重直接进 MPS，进程 RSS 只有 0.8 GB，
        # 合计峰值 5.1 GB —— 比 Anime Whisper 的 6.7 GB 更低，而且快一倍。
        # 原来的 16 GB 是照 1.7B 模型的官方口径抄的，与实际不符。
        min_ram_gb=8.0,
        notes="bf16 权重运行于 Apple Silicon MPS，峰值内存低于 Anime Whisper，适合对时间轴要求高的长片。",
        family="qwen",
        required_files=("config.json", "ctc_aligner_jav_vocalisation_v3.pt"),
        file_tag="Qwen3-ASR",
        legacy_tags=("qwen", "qwen3", "qwen3-asr"),
        reviewable=True,
    ),
    # ---- 中文（可选装）----
    # 走 sherpa-onnx（ONNX Runtime / CPU），不引入 torch 之外的新运行时；
    # 权重不随包分发，默认停用，用户在设置页自己启用并点「下载 / 补齐」。
    EngineSpec(
        key="sensevoice",
        label="SenseVoice-Small",
        short_label="SenseVoice",
        description="阿里轻量多语模型，CPU 推理极快，自带标点与时间戳；适合中文口播与中英混排。",
        languages=("中文", "英语", "日语", "韩语", "粤语"),
        purpose="轻量极速 · 多语通用",
        hf_repo="csukuangfj/sherpa-onnx-sense-voice-zh-en-ja-ko-yue-2024-07-17",
        dir_name="sensevoice-small",
        env_var="KIKUSUB_SENSEVOICE_MODEL",
        approx_bytes=int(0.23 * GiB),
        min_ram_gb=4.0,
        notes="int8 权重约 230 MB，支持自动检测或手动锁定中/英/日/韩/粤五种语种；纯英文口语精度不如 Parakeet。",
        family="sherpa",
        required_files=("model.int8.onnx", "tokens.txt"),
        file_tag="SenseVoice-Small",
        legacy_tags=("sensevoice",),
    ),
    EngineSpec(
        key="firered",
        label="FireRedASR2-AED",
        short_label="FireRed",
        description="小红书高精度中文模型，覆盖普通话、中英混排及 20+ 种方言，中文准确率高于轻量模型。",
        languages=("中文", "方言", "中英混排"),
        purpose="中文高精度 · 方言兼容",
        hf_repo="csukuangfj2/sherpa-onnx-fire-red-asr2-zh_en-int8-2026-02-26",
        dir_name="fireredasr2-aed",
        env_var="KIKUSUB_FIRERED_MODEL",
        approx_bytes=int(1.34 * GiB),
        min_ram_gb=8.0,
        notes="含 1.2 GB 识别权重与 160 MB FireRedPunc 中文标点模型；无原生时间戳，默认按语音能量区间对齐。",
        family="sherpa",
        required_files=("encoder.int8.onnx", "decoder.int8.onnx", "tokens.txt"),
        file_tag="FireRedASR2-AED",
        legacy_tags=("firered", "fireredasr2"),
    ),
    # ---- 英语与欧洲多语（可选装）----
    EngineSpec(
        key="parakeet",
        label="Parakeet-TDT v3",
        short_label="Parakeet",
        description="NVIDIA FastConformer-TDT 多语模型，英文口语精度高、CPU 速度快，原生输出大小写、标点与词级时间戳。",
        languages=("英语", "欧洲多语（25种）"),
        purpose="英语主力 · 25 种欧洲语言",
        hf_repo="csukuangfj/sherpa-onnx-nemo-parakeet-tdt-0.6b-v3-int8",
        dir_name="parakeet-tdt-0.6b-v3",
        env_var="KIKUSUB_PARAKEET_MODEL",
        approx_bytes=int(0.67 * GiB),
        min_ram_gb=4.0,
        notes="int8 权重约 670 MB，覆盖英语及法、德、西、俄等 25 种欧洲语言（自动判别语种），无需外挂标点或对齐模型。",
        family="sherpa",
        required_files=("encoder.int8.onnx", "decoder.int8.onnx", "joiner.int8.onnx", "tokens.txt"),
        file_tag="Parakeet-v3",
        legacy_tags=("parakeet", "parakeet-tdt"),
    ),
)

KEYS: tuple[str, ...] = tuple(spec.key for spec in ENGINES)
# 默认只启用日语两个引擎：中文引擎是可选装件，避免新用户第一次打开就看到
# 四张「未下载」卡片。已经保存过 settings.json 的用户不受影响。
DEFAULT_ENABLED: tuple[str, ...] = ("whisper", "qwen")

_BY_KEY = {spec.key: spec for spec in ENGINES}


def get(key: str) -> EngineSpec:
    spec = _BY_KEY.get(key)
    if spec is None:
        raise KeyError(f"未知引擎：{key}")
    return spec


def spec_or_none(key: str) -> EngineSpec | None:
    return _BY_KEY.get(key)


def family_of(key: str) -> str:
    """引擎运行时的族名；未知 key 直接抛错（不要静默退回 whisper）。"""
    return get(key).family


def file_tag_of(key: str) -> str:
    """产物文件名标签；未知 key 返回空串（调用方自己决定退化文案）。

    这是文件名标签的**唯一登记处**：`pipeline.output_suffix()` 与
    `core.export_naming` 都读它，禁止在别处再维护一份引擎→后缀的映射。
    """
    spec = spec_or_none(str(key or "").strip().lower())
    return spec.file_tag if spec else ""


def filename_tags(spec: EngineSpec) -> tuple[str, ...]:
    """该引擎在文件名里可被识别的全部标签（新标签 + 历史标签）。"""
    tags = [spec.file_tag, *spec.legacy_tags]
    return tuple(tag for tag in tags if tag)


def model_dir(spec: EngineSpec) -> Path:
    env = (os.environ.get(spec.env_var) or "").strip()
    return Path(env).expanduser() if env else MODELS_DIR / spec.dir_name


def _qwen_weights_present(directory: Path) -> bool:
    index = directory / "model.safetensors.index.json"
    if index.exists():
        try:
            import json

            payload = json.loads(index.read_text(encoding="utf-8"))
            shards = {str(v) for v in (payload.get("weight_map") or {}).values()}
        except (OSError, ValueError):
            return False
        return bool(shards) and all((directory / shard).is_file() for shard in shards)
    return (directory / "model.safetensors").is_file() or any(
        directory.glob("*.safetensors")
    )


def is_installed(spec: EngineSpec) -> bool:
    directory = model_dir(spec)
    if not directory.is_dir():
        return False
    if not all((directory / name).is_file() for name in spec.required_files):
        return False
    if spec.key == "qwen":
        return _qwen_weights_present(directory)
    return True


_size_cache: dict[str, tuple[float, int]] = {}
_size_lock = threading.Lock()


def dir_size(directory: Path, *, ttl_s: float = 5.0) -> int:
    """目录占用（字节）。4 GB 模型有上千文件，做 5 秒缓存，设置页刷新不卡。"""
    key = str(directory)
    now = time.monotonic()
    with _size_lock:
        hit = _size_cache.get(key)
        if hit and now - hit[0] < ttl_s:
            return hit[1]
    total = 0
    if directory.is_dir():
        for path in directory.rglob("*"):
            try:
                if path.is_file():
                    total += path.stat().st_size
            except OSError:
                continue
    with _size_lock:
        _size_cache[key] = (now, total)
    return total


def status(spec: EngineSpec, *, enabled: bool | None = None, include_size: bool = True) -> dict:
    directory = model_dir(spec)
    installed = is_installed(spec)
    size = dir_size(directory) if (installed and include_size) else 0
    return {
        "key": spec.key,
        "label": spec.label,
        "short_label": spec.short_label,
        "description": spec.description,
        "languages": list(spec.languages),
        "purpose": spec.purpose,
        "hf_repo": spec.hf_repo,
        "model_dir": str(directory),
        "approx_bytes": spec.approx_bytes,
        "approx_label": spec.approx_label,
        "min_ram_gb": spec.min_ram_gb,
        "notes": spec.notes,
        "downloadable": spec.downloadable,
        "family": spec.family,
        "reviewable": spec.reviewable,
        "installed": installed,
        "size_bytes": size,
        "enabled": True if enabled is None else bool(enabled),
    }


def describe(
    *,
    enabled_keys: list[str] | tuple[str, ...] | None = None,
    include_size: bool = True,
) -> list[dict]:
    enabled = set(DEFAULT_ENABLED if enabled_keys is None else enabled_keys)
    return [
        status(spec, enabled=spec.key in enabled, include_size=include_size)
        for spec in ENGINES
    ]


def ensure_model(key: str, progress_cb=None, cancel_event=None) -> None:
    """下载（或补齐）某个引擎的权重。

    这里才 import `core.pipeline`——它会拉起 torch，设置页的普通状态查询
    不该付这 7 秒。`ensure_model` 对两个引擎都是幂等的。
    """
    from .pipeline import resolve_engine

    engine = resolve_engine(key)
    ensure = getattr(engine, "ensure_model", None)
    if ensure is None:
        raise RuntimeError(f"引擎 {key} 没有提供自动下载入口")
    ensure(progress_cb=progress_cb)
    if cancel_event is not None and cancel_event.is_set():
        raise RuntimeError("模型下载已取消")
