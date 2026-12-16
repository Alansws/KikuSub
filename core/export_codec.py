"""导出编码参数与码控体系（Wave 5 从 `core/video_export.py` 抽离）。

为什么单独成文件：

- `core/video_export.py` 贴着大文件预算（AGENTS.md 红线 11，只许变短）；
- 码率阶梯、画质换算、编码器参数、防呆校验全是**纯计算**，零 UI / FastAPI / Pillow
  依赖，抽出来才能被 `node` 一样的速度直接单测（`tests/test_export_codec.py`）。

## 本文件定下的四件事（2026-12 Wave 5）

1. **感知画质 5 档**（`QUALITY_TIERS`）：跨编码器对齐的 `compact / standard / high /
   near_lossless / archive`，每档同时给出 x264 / x265 的 CRF 与 VideoToolbox 的
   `-q:v`。旧的 `small / balanced / high / ultra` 由 `LEGACY_PRESET_ALIASES` 平滑映射，
   不破坏历史快照与 CLI。
2. **安全带滑杆**：0–100 不再从 `RF 51`（马赛克）起步，而是只映射 `RF 25.0 → 15.5`
   （H.264）/ `RF 27.0 → 16.5`（H.265）/ `VT q 58 → 84`。滑杆拉到最左也不会糊成块，
   拉到最右是真实的高画质而不是虚标。
3. **性能档位 ≠ 画质妥协**：`max` 档不再偷偷塞 `-prio_speed 1`（高画质档）或把
   H.264 降成 `veryfast`。速度由「编码引擎」决定（`auto / hardware / software`），
   性能档位只管线程、功耗与进程优先级。
4. **ABR 防崩**：`safe_bitrate_window()` 给出按 `bpp` 下限推导的安全区间，
   `bitrate_health()` 判定 `low / ok / high`，`plan_export()` 把原片码率、
   安全区间与健康度一起回给界面。

所有锚点都来自 `tools/eval/bench_export_quality.py` 的本机实测（VMAF 逐帧对拍），
改数字之前先复跑那一支，别拍脑袋。
"""

from __future__ import annotations

import math
import os
import platform
from functools import lru_cache

from .paths import ffmpeg_bin
from .procutil import run_command

# --------------------------------------------------------------------------- 码控与画质

# 两态码控：`quality` = 恒定质量（CQ，体积随画面复杂度浮动）；
# `bitrate` = 平均码率（ABR，用来卡体积；复杂画面仍可临时冲高，不是 CBR）。
RATE_CONTROLS = ("quality", "bitrate")
DEFAULT_RATE_CONTROL = "quality"

# 统一画质刻度：0–100，**高 = 好**。0 只为兼容旧客户端保留（等价于 1），
# 有效安全带是 1–100：`RF 25.0`（H.264）到 `RF 15.5`，VT `q 58` 到 `q 84`。
QUALITY_RANGE = (0.0, 100.0)
QUALITY_SAFE_RANGE = (1.0, 100.0)
# 默认档 = `standard`（标准均衡 · 推荐），见 QUALITY_TIERS。
DEFAULT_QUALITY = 38.0

# 平均码率（kbps）；0 = 未指定 → 回退到档位阶梯（旧算法，向后兼容）。
DEFAULT_BITRATE_KBPS = 0
BITRATE_RANGE_KBPS = (300, 100_000)

# 感知档位的最低「每像素每帧比特」：低于它一定糊块（H.265 编码效率更高，门槛更低）。
BPP_FLOORS = {"h264": 0.055, "hevc": 0.038}
# 高于原片 1.5 倍不会更清晰，只是文件更大。
BPP_SOURCE_CEILING = 1.5

# --------------------------------------------------------------------------- 编码引擎与性能


PERFORMANCE_PROFILES: dict[str, dict] = {
    "quiet": {
        "label": "后台流畅",
        "hint": "仅占少量 CPU 并降低进程优先级，导出时照常办公 / 看视频不卡顿",
        "nice": 10,
    },
    "balanced": {
        "label": "平衡",
        "hint": "约占 25–30% CPU，速度与系统流畅度兼顾（默认）",
        "nice": 5,
    },
    "max": {
        "label": "性能拉满",
        "hint": "不限线程全力冲刺，人不在电脑旁时最快出片",
        "nice": 0,
    },
}

ENCODER_ENGINES: dict[str, dict] = {
    "auto": {
        "label": "智能自动",
        "hint": "H.265 走硬件；H.264 画质优先在后台档走硬件、其余走软编精压；码率优先走硬件。",
    },
    "hardware": {
        "label": "硬件加速",
        "hint": "始终优先 Apple VideoToolbox，追求极致低功耗与高倍速。",
    },
    "software": {
        "label": "软件精压",
        "hint": "始终走 CPU libx264 / libx265 CRF，同体积下画质与暗部更纯净（较慢）。",
    },
}

ENGINE_AUTO = "auto"
ENGINE_HARDWARE = "hardware"
ENGINE_SOFTWARE = "software"


# --------------------------------------------------------------------------- 感知档位
#
# `crf` / `vt_q` 是**同档位跨编码器对齐**后的原生刻度，不是同一个数字换名字：
# 三套刻度不可互换（HandBrake 明确：x264 RF 25 ≠ x265 RF 25 ≠ VT 25）。
# 档位位置 `quality` 是滑杆上的锚点，quality_to_*() 在这些锚点之间线性插值。
QUALITY_TIERS: dict[str, dict] = {
    "compact": {
        "label": "紧凑分享",
        "hint": "保底清晰不糊，体积最小；适合发群 / 传网盘。",
        "quality": 12.0,
        "crf": {"h264": 24.0, "hevc": 26.0},
        "vt_q": 66,
        "factor": 0.56,
    },
    "standard": {
        "label": "标准均衡",
        "hint": "平台上传 / 日常留档的甜点档，推荐默认。",
        "quality": 38.0,
        "crf": {"h264": 21.5, "hevc": 23.0},
        "vt_q": 71,
        "factor": 1.0,
    },
    "high": {
        "label": "高清细节",
        "hint": "保留皮肤、纹理与暗部细节；本地收藏的主力档。",
        "quality": 58.0,
        "crf": {"h264": 19.5, "hevc": 21.0},
        "vt_q": 76,
        "factor": 1.67,
    },
    "near_lossless": {
        "label": "视觉无损",
        "hint": "近源收藏：肉眼几乎看不出压缩，体积适度增长。",
        "quality": 79.0,
        "crf": {"h264": 17.5, "hevc": 19.0},
        "vt_q": 80,
        "factor": 2.67,
    },
    "archive": {
        "label": "母版收藏",
        "hint": "极限留档：体积明显变大，适合二创与长期保存。",
        "quality": 95.0,
        "crf": {"h264": 16.0, "hevc": 17.0},
        "vt_q": 82,
        "factor": 4.0,
    },
}

# 旧 key → 新档位。四个旧档位的实测画质刚好落在四档上，所以不是「近似映射」：
#   small 78 → RF 23.7 ≈ compact 24；balanced 84 → RF 21.6 ≈ standard 21.5；
#   high 90 → RF 19.5 = high；ultra 96 → RF 17.4 ≈ near_lossless 17.5。
LEGACY_PRESET_ALIASES: dict[str, str] = {
    "small": "compact",
    "balanced": "standard",
    "high": "high",
    "ultra": "near_lossless",
}

# 对外（`/api/export/options` 与单测）仍然读 `PRESETS`：只含 5 个新档位，
# 旧 key 由 `resolve_preset()` 接受，不进下拉列表。
PRESETS: dict[str, dict] = {
    key: {
        "label": tier["label"],
        "hint": tier["hint"],
        "quality": tier["quality"],
        "factor": tier["factor"],
    }
    for key, tier in QUALITY_TIERS.items()
}

# 安全带两端（滑杆 1 → 最左，滑杆 100 → 最右）。两端都必须在「不糊 / 不虚标」区间内。
_CRF_ANCHORS: dict[str, tuple[tuple[float, float], ...]] = {
    "h264": (
        (1.0, 25.0),
        (12.0, 24.0),
        (38.0, 21.5),
        (58.0, 19.5),
        (79.0, 17.5),
        (95.0, 16.0),
        (100.0, 15.5),
    ),
    "hevc": (
        (1.0, 27.0),
        (12.0, 26.0),
        (38.0, 23.0),
        (58.0, 21.0),
        (79.0, 19.0),
        (95.0, 17.0),
        (100.0, 16.5),
    ),
}

# VT 的 `-q:v` 是 0–100（高 = 好），与 CRF 反向。
# 锚点由 W5-1 实测校准（`tools/eval/bench_export_quality.py`）：按**等 VMAF** 对齐，
# 而不是拿旧文档的 60/66/72/78/84 硬套。1080p 动画实测：
#   x264 RF24 (VMAF 96.05) ≈ VT q66；RF21.5 (97.5) ≈ q71；RF19.5 (98.6) ≈ q76；
#   RF17.5 (99.15) ≈ q80；RF16 (99.37) ≈ q82。h264_videotoolbox 与 hevc_videotoolbox
#   的等 VMAF 点几乎重合（q58/65/72/78 对 93.1/95.8/98.1/99.0），所以共用一条锚点线。
_VT_Q_ANCHORS: tuple[tuple[float, float], ...] = (
    (1.0, 58.0),
    (12.0, 66.0),
    (38.0, 71.0),
    (58.0, 76.0),
    (79.0, 80.0),
    (95.0, 82.0),
    (100.0, 84.0),
)


def resolve_preset(preset: str) -> str:
    """旧 key → 新档位；未知 key 原样返回（由 `validate()` 报错，别在这里吞掉）。"""
    key = str(preset or "").strip()
    return LEGACY_PRESET_ALIASES.get(key, key)


def is_quality_tier(preset: str) -> bool:
    return resolve_preset(preset) in QUALITY_TIERS


def tier_of(preset: str) -> dict:
    key = resolve_preset(preset)
    if key not in QUALITY_TIERS:
        raise KeyError(key)
    return QUALITY_TIERS[key]


def _interpolate(anchors: tuple[tuple[float, float], ...], quality: float) -> float:
    """在 `(滑杆位置, 原生刻度)` 锚点之间线性插值；两端外推夹到首尾锚点。"""
    q = max(QUALITY_SAFE_RANGE[0], min(QUALITY_SAFE_RANGE[1], float(quality or 0.0)))
    if q <= anchors[0][0]:
        return anchors[0][1]
    for index in range(1, len(anchors)):
        q0, v0 = anchors[index - 1]
        q1, v1 = anchors[index]
        if q <= q1:
            t = (q - q0) / max(1e-9, q1 - q0)
            return v0 + (v1 - v0) * t
    return anchors[-1][1]


def quality_to_crf(quality: float, codec: str = "h264") -> float:
    """统一画质刻度 → x264 / x265 的 ``-crf``（0–51，低 = 好）。

    锚点见 `_CRF_ANCHORS`：滑杆 1 → RF 25.0（H.264）/ 27.0（H.265），
    滑杆 100 → RF 15.5 / 16.5。**任何输入都不会得到 RF > 26 的「马赛克档」**，
    这是旧 0–100 曲线（`51 - 0.35q`，q=0 → RF 51）最大的认知陷阱。
    """
    anchors = _CRF_ANCHORS["hevc" if str(codec).lower() == "hevc" else "h264"]
    return round(max(0.0, min(51.0, _interpolate(anchors, quality))), 1)


def quality_to_vt_q(codec: str, quality: float) -> int:
    """统一画质刻度 → Apple VideoToolbox 的 ``-q:v``（0–100，高 = 好）。"""
    _ = codec  # 两套硬编刻度实测差异 < 1 个 q 点，共用一条锚点线
    return int(round(max(1.0, min(100.0, _interpolate(_VT_Q_ANCHORS, quality)))))


def nearest_tier(quality: float) -> str:
    """滑杆值命中的最近档位（界面据此点亮快捷胶囊）。"""
    target = float(quality or 0.0)
    return min(QUALITY_TIERS, key=lambda key: abs(float(QUALITY_TIERS[key]["quality"]) - target))


def preset_quality(preset: str) -> float:
    """档位对应的滑杆位置；未知档位退回默认画质。"""
    key = resolve_preset(preset)
    tier = QUALITY_TIERS.get(key)
    return float(tier["quality"]) if tier else DEFAULT_QUALITY


# --------------------------------------------------------------------------- 码率阶梯

# 基准码率（H.264 30fps，按等价 16:9 像素高度连续插值；1080p 推荐 9 Mbps，4K 30 Mbps）。
BITRATE_LADDER = (
    (480, 2_400_000),
    (720, 5_000_000),
    (1080, 9_000_000),
    (1440, 16_000_000),
    (2160, 30_000_000),
)


def _base_bitrate_for_pixels(width: int, height: int) -> int:
    """按等价 16:9 像素高度连续插值基准码率（竖屏 1080×1920 与横屏 1920×1080 同档）。"""
    eq_h = math.sqrt(max(1, int(width) * int(height)) * 9.0 / 16.0)
    if eq_h <= BITRATE_LADDER[0][0]:
        return BITRATE_LADDER[0][1]
    for idx in range(1, len(BITRATE_LADDER)):
        h0, b0 = BITRATE_LADDER[idx - 1]
        h1, b1 = BITRATE_LADDER[idx]
        if eq_h <= h1:
            t = (eq_h - h0) / max(1.0, h1 - h0)
            return int(round(b0 + (b1 - b0) * t))
    return BITRATE_LADDER[-1][1]


def compute_video_bitrate(
    width: int,
    height: int,
    preset: str,
    *,
    codec: str = "h264",
    fps: float = 0.0,
    source_bitrate: int = 0,
    source_codec: str = "",
) -> int:
    """计算目标视频码率（综合像素面积、质量档位、高帧率补偿、编码效率与源码率上限）。"""
    key = resolve_preset(preset)
    tier = QUALITY_TIERS.get(key) or QUALITY_TIERS["standard"]
    factor = float(tier["factor"])
    base = _base_bitrate_for_pixels(width, height)
    fps_mul = 1.65 if fps > 90.0 else (1.35 if fps > 45.0 else 1.0)
    codec_mul = 0.72 if codec == "hevc" else 1.0
    target = int(round(base * factor * fps_mul * codec_mul))
    if source_bitrate > 0:
        # 源片是高效 HEVC/AV1 转 H.264 时，同画质通常需要略高码率，放宽上限避免压糊
        transcode_boost = 1.35 if (codec == "h264" and source_codec in {"hevc", "av1", "vp9"}) else 1.0
        cap_factor = (1.35 if key in ("high", "near_lossless", "archive") else 1.15) * transcode_boost
        target = min(target, int(source_bitrate * cap_factor))
    return max(300_000, target)


# --------------------------------------------------------------------------- 防呆护栏


def bitrate_bpp(bitrate_kbps: float, width: int, height: int, fps: float) -> float:
    """每像素每帧比特：低码率防崩的唯一物理量。"""
    pixels = max(1, int(width)) * max(1, int(height)) * max(1.0, float(fps or 30.0))
    return round(max(0.0, float(bitrate_kbps) * 1000.0) / pixels, 4)


def bpp_floor(codec: str) -> float:
    return BPP_FLOORS["hevc" if str(codec).lower() == "hevc" else "h264"]


def safe_bitrate_window(
    width: int,
    height: int,
    fps: float,
    *,
    codec: str = "h264",
    source_bitrate: int = 0,
) -> tuple[int, int]:
    """返回 `(safe_min_kbps, safe_max_kbps)`。

    - 下限 = `bpp` 防糊线：1080p30 H.264 约 3.4 Mbps、H.265 约 2.4 Mbps；
    - 上限 = 原片 1.5 倍（再高只是变大），没有原片时取阶梯基准的 2.5 倍。
    """
    floor_kbps = math.ceil(bpp_floor(codec) * width * height * max(1.0, fps or 30.0) / 1000.0)
    if source_bitrate > 0:
        ceiling = int(source_bitrate * BPP_SOURCE_CEILING / 1000.0)
    else:
        ceiling = int(_base_bitrate_for_pixels(width, height) * 2.5 / 1000.0)
    return max(BITRATE_RANGE_KBPS[0], floor_kbps), max(floor_kbps, ceiling)


def bitrate_health(
    bitrate_kbps: float,
    width: int,
    height: int,
    fps: float,
    *,
    codec: str = "h264",
    source_bitrate: int = 0,
) -> str:
    """`low` = 会明显糊块；`high` = 高于原片码率，白占体积；`ok` = 安全带内。"""
    if bitrate_kbps <= 0:
        return "ok"
    bpp = bitrate_bpp(bitrate_kbps, width, height, fps)
    if bpp < bpp_floor(codec):
        return "low"
    if source_bitrate > 0 and bitrate_kbps * 1000 > source_bitrate * BPP_SOURCE_CEILING:
        return "high"
    return "ok"


def bitrate_hint(health: str, safe_min_kbps: int, safe_max_kbps: int) -> str:
    if health == "low":
        return f"码率过低，会明显糊块；建议 ≥ {safe_min_kbps / 1000:.1f} Mbps"
    if health == "high":
        return "高于原片码率，文件变大但不会提升清晰度"
    return ""


def safe_min_kbps(
    width: int, height: int, fps: float, *, codec: str = "h264"
) -> int:
    return safe_bitrate_window(width, height, fps, codec=codec)[0]


# --------------------------------------------------------------------------- 性能预算


def performance_budget(profile: str) -> tuple[int, int]:
    """返回 `(filter_threads, nice_level)`；`filter_threads == 0` 表示 FFmpeg 自动全核。

    **不要用 `-threads N` 去限速**：它同时钉死了解码线程、滤镜线程与（软编时）
    x264/x265 的帧线程。本机实测 1080p 60s：`libx264 -threads 2/4` 反而从 3.5s
    掉到 7.5s（线程被钉死，lookahead 拿不到并行度）。所以三档只在 **滤镜线程**
    上收敛，`-threads` 一律交给 FFmpeg 自己分配。
    """
    key = profile if profile in PERFORMANCE_PROFILES else "balanced"
    cores = max(2, os.cpu_count() or 4)
    return {
        "quiet": (2, int(PERFORMANCE_PROFILES["quiet"]["nice"])),
        "balanced": (max(2, min(4, cores // 3)), int(PERFORMANCE_PROFILES["balanced"]["nice"])),
        "max": (0, int(PERFORMANCE_PROFILES["max"]["nice"])),
    }[key]


# --------------------------------------------------------------------------- 硬件能力探测


def hardware_available() -> bool:
    """本机是否具备 Apple VideoToolbox 硬编（Linux / CI 一律走软编）。"""
    return platform.system() == "Darwin"


@lru_cache(maxsize=16)
def _encoder_help(encoder: str) -> str:
    try:
        proc = run_command(
            [ffmpeg_bin(), "-hide_banner", "-h", f"encoder={encoder}"], timeout=10
        )
        return (proc.stdout or "") + (proc.stderr or "")
    except Exception:  # noqa: BLE001 - 探测失败按「不支持」处理，绝不因此中断导出
        return ""


def video_toolbox_features() -> dict[str, bool]:
    """探测 VT 的增强选项：`spatial_aq`（空间自适应量化）与 H.264 的 `coder`。

    启动探测一次即可（`lru_cache`）。探测不到就省略参数——绝不因为机器不支持而报错。
    """
    hevc = _encoder_help("hevc_videotoolbox")
    h264 = _encoder_help("h264_videotoolbox")
    return {
        "spatial_aq": ("-spatial_aq" in hevc) and ("-spatial_aq" in h264),
        "cabac": "-coder" in h264,
        "main10": "main10" in hevc,
    }


# --------------------------------------------------------------------------- 引擎解析


def resolve_engine(
    codec: str,
    rate_control: str,
    performance: str,
    requested: str = ENGINE_AUTO,
    *,
    hw: bool | None = None,
) -> str:
    """把 `auto` 解析成实际编码引擎（`hardware` / `software`）。

    `auto` 的口径（W5-1 实测支撑）：

    - H.265：硬件（VT 快 2–4 倍，同档 VMAF 与 x265 差距最小）；
    - H.264 画质优先：`quiet` 走硬件省电，其余走 **libx264 CRF**——同体积下硬编
      CQ 的暗部与细纹理明显弱于 x264（旧 `max` 档用 `veryfast` 反而更差）；
    - H.264 码率优先：硬件 + CABAC + 空间 AQ（体积可控、速度快）。
    """
    if hw is None:
        hw = hardware_available()
    want = str(requested or ENGINE_AUTO)
    if want in (ENGINE_HARDWARE, ENGINE_SOFTWARE):
        return ENGINE_HARDWARE if (want == ENGINE_HARDWARE and hw) else ENGINE_SOFTWARE
    if not hw:
        return ENGINE_SOFTWARE
    if str(codec).lower() == "hevc":
        return ENGINE_HARDWARE
    if str(rate_control) == "bitrate":
        return ENGINE_HARDWARE
    if str(performance) == "quiet":
        return ENGINE_HARDWARE
    return ENGINE_SOFTWARE


def encoder_label(
    codec: str,
    engine: str,
    rate_control: str,
    quality: float,
    *,
    bitrate_kbps: int = 0,
    spatial_aq: bool = False,
) -> str:
    """界面胶囊文案：`H.265 硬编 · VT CQ 72 + 空间 AQ` / `H.264 软编 · CRF 20.0`。"""
    name = "H.265" if str(codec).lower() == "hevc" else "H.264"
    kind = "硬编" if engine == ENGINE_HARDWARE else "软编"
    if str(rate_control) == "bitrate":
        rate = f"ABR {bitrate_kbps / 1000:.1f} Mbps" if bitrate_kbps else "ABR"
        extra = " + 空间 AQ" if (engine == ENGINE_HARDWARE and spatial_aq) else ""
        return f"{name} {kind} · {rate}{extra}"
    if engine == ENGINE_HARDWARE:
        extra = " + 空间 AQ" if spatial_aq else ""
        return f"{name} {kind} · VT CQ {quality_to_vt_q(codec, quality)}{extra}"
    return f"{name} {kind} · CRF {quality_to_crf(quality, codec):.1f}"


# --------------------------------------------------------------------------- 编码参数


def _software_preset(performance: str, rate_control: str) -> str:
    """软编 preset：**不再用档位换画质**。

    `quiet` 用 `faster` 省电；其余固定 `medium`（x264/x265 的甜点档）。旧实现在
    `max` 档塞 `veryfast` 换速度，同体积画质明显更差，Wave 5 起不再这么做——
    要快就选「硬件加速」。
    """
    _ = rate_control
    return "faster" if performance == "quiet" else "medium"


def _vt_tuning(performance: str, *, quality: float, rate_control: str) -> list[str]:
    """VideoToolbox 的性能参数（只影响功耗/速度，**绝不暗中降画质**）。

    旧实现 `max` 档无条件 `-prio_speed 1`：它让 VT 跳过更多的帧级优化，实测同 q
    下暗部与细纹理更糊。Wave 5 起只在「低画质档 + 码率优先」这种本来就以速度为
    目标的组合里才允许 `-prio_speed`，高画质档（`high` 及以上）永不带它。
    """
    profile = performance if performance in PERFORMANCE_PROFILES else "balanced"
    if profile == "quiet":
        return ["-power_efficient", "1", "-realtime", "0"]
    tuning = ["-power_efficient", "0", "-realtime", "0"]
    if profile == "max" and rate_control == "bitrate" and float(quality) < 58.0:
        tuning += ["-prio_speed", "1"]
    return tuning


def use_10bit(
    codec: str,
    *,
    keep_10bit_hdr: bool = False,
    rate_control: str = "quality",
    quality: float = DEFAULT_QUALITY,
) -> bool:
    """是否输出 HEVC 10-bit（main10）。**默认只给 HDR 保持原色彩**。

    W5-1 实测（`tools/eval/bench_export_quality.py`，1080p 动画 20s）推翻了
    「10-bit 只多约 5% 体积」的假设：

    - 8-bit 与 10-bit 的 VT `q` **不是同一把尺子**：同 q 下 main10 体积
      +40%～75%（q55 3.06→5.48 Mbps、q62 4.38→8.70 Mbps）；
    - 按等 VMAF 比较，10-bit 约省 14% 体积且暗部色带更少——但它要求把 q 整体
      下移约 12 点，而这个偏移会随素材复杂度漂移，体积不再可预测；
    - 用户选的是「标准/高清」档，不是「更大但更难预测的文件」。

    所以 SDR 一律 8-bit（体积可预期、兼容性最好）；只有 HDR「保持原色彩」时
    **必须** 10-bit（否则高光与色带直接崩），这条路不参与体积承诺。
    `quality` / `rate_control` 保留在签名里是为了让旧调用方与单测不必改。
    """
    _ = (rate_control, quality)
    return str(codec).lower() == "hevc" and bool(keep_10bit_hdr)


def encoder_args(
    bitrate: int,
    *,
    codec: str = "h264",
    tag_bt709: bool = True,
    keep_10bit_hdr: bool = False,
    performance: str = "balanced",
    threads: int = 0,
    hardware_input: bool = False,
    rate_control: str = "bitrate",
    quality: float = DEFAULT_QUALITY,
    engine: str = ENGINE_AUTO,
    features: dict[str, bool] | None = None,
    hw: bool | None = None,
) -> list[list[str]]:
    """返回依次尝试的编码参数：先主引擎，失败再回退另一种。

    码控两态（2026-12）：
    - ``rate_control="quality"``：软编 ``-crf``、硬编 ``-q:v``，**都不带 ``-b:v``**。
      这才是 HandBrake 的默认口径——复杂画面自动多给码率，不会像 VBV 那样硬削。
    - ``rate_control="bitrate"``：``-b:v`` + ``-maxrate 1.45×`` + ``-bufsize 2.5×``。
      这是**平均码率**（ABR）而不是恒定码率：峰值允许冲到 1.45 倍，简单画面把余量
      还回来，所以「按体积控制」和「复杂画面不崩」可以同时成立。

    `engine` 是 `resolve_engine()` 解析后的结果（`hardware` / `software`）；
    传入 `auto` 时在这里再解析一次，方便单测直接调用。
    """
    caps = features if features is not None else video_toolbox_features()
    has_hw = hardware_available() if hw is None else bool(hw)
    profile = performance if performance in PERFORMANCE_PROFILES else "balanced"
    if engine in (ENGINE_HARDWARE, ENGINE_SOFTWARE):
        resolved = ENGINE_HARDWARE if (engine == ENGINE_HARDWARE and has_hw) else ENGINE_SOFTWARE
    else:
        resolved = resolve_engine(codec, rate_control, performance, engine, hw=has_hw)
    ten_bit = use_10bit(
        codec, keep_10bit_hdr=keep_10bit_hdr, rate_control=rate_control, quality=quality
    )
    # 零拷贝时帧以 8-bit 留在 videotoolbox_vld 里，再要 main10 会强制一次隐式转换
    # （等于失去零拷贝）。这条路径保持 8-bit，非零拷贝才升 10-bit。
    main10 = bool(ten_bit and caps.get("main10", False) and not hardware_input)

    color_flags = (
        ["-color_primaries", "bt709", "-color_trc", "bt709", "-colorspace", "bt709", "-color_range", "tv"]
        # 零拷贝时帧是 `videotoolbox_vld`：再传 `-color_*` 会被 FFmpeg 当成
        # 「要给帧改色彩属性」，插一个 auto_scale 做软硬格式转换 → 直接
        # "Impossible to convert between videotoolbox_vld and yuv420p"。
        # 走这条路时不写色彩标签（SDR 1080p 播放器本来按 bt709 解释）。
        if (tag_bt709 and not hardware_input)
        else []
    )
    if rate_control == "quality":
        # 硬编 0–100（高=好），软编 0–51（低=好）：方向相反，绝不能用同一个数字。
        rate_hw = ["-q:v", str(quality_to_vt_q(codec, quality))]
        rate_sw = ["-crf", f"{quality_to_crf(quality, codec):.1f}"]
    else:
        maxrate = max(500_000, int(bitrate * 1.45))
        bufsize = max(1_000_000, int(bitrate * 2.5))
        rate_hw = ["-b:v", str(bitrate), "-maxrate", str(maxrate), "-bufsize", str(bufsize)]
        rate_sw = list(rate_hw)

    # 零拷贝把帧留在 `videotoolbox_vld` 里：硬编时**绝不能**再传 `-pix_fmt`，
    # 否则 FFmpeg 会插入一个 auto_scale 想做格式转换 → 直接 "Impossible to convert"。
    hw_pix = [] if hardware_input else ["-pix_fmt"]
    vt_tuning = _vt_tuning(profile, quality=quality, rate_control=rate_control)
    vt_threads = ["-threads", str(threads)] if threads > 0 else []
    aq = ["-spatial_aq", "1"] if caps.get("spatial_aq") else []
    cabac = ["-coder", "cabac"] if caps.get("cabac") else []

    def hardware_h264() -> list[str]:
        return [
            "-c:v", "h264_videotoolbox",
            "-profile:v", "high",
            *rate_hw,
            "-allow_sw", "0",
            *cabac,
            *aq,
            *vt_tuning,
            *vt_threads,
            *hw_pix, *(["yuv420p"] if hw_pix else []),
            *color_flags,
        ]

    def hardware_hevc() -> list[str]:
        pix_hw = "p010le" if main10 else "yuv420p"
        profile_args = ["-profile:v", "main10"] if main10 else ["-profile:v", "main"]
        return [
            "-c:v", "hevc_videotoolbox",
            "-tag:v", "hvc1",
            *profile_args,
            *rate_hw,
            "-allow_sw", "0",
            *aq,
            *vt_tuning,
            *vt_threads,
            *hw_pix, *([pix_hw] if hw_pix else []),
            *color_flags,
        ]

    def software_h264() -> list[str]:
        return [
            "-c:v", "libx264",
            "-profile:v", "high",
            "-preset", _software_preset(profile, rate_control),
            *rate_sw,
            "-pix_fmt", "yuv420p",
            *color_flags,
        ]

    def software_hevc() -> list[str]:
        pix_sw = "yuv420p10le" if ten_bit else "yuv420p"
        return [
            "-c:v", "libx265",
            "-tag:v", "hvc1",
            "-preset", _software_preset(profile, rate_control),
            *rate_sw,
            "-pix_fmt", pix_sw,
            *color_flags,
        ]

    hardware = hardware_hevc() if str(codec).lower() == "hevc" else hardware_h264()
    software = software_hevc() if str(codec).lower() == "hevc" else software_h264()
    if resolved == ENGINE_HARDWARE:
        return [hardware, software] if has_hw else [software]
    return [software]


def encoder_name(cmd: list[str]) -> str:
    """从 ffmpeg 命令行里取出实际视频编码器（`-c:v` 的下一个 token）。

    导出完成后要告诉用户「这次到底走了硬编还是软编」——`plan.encoder_engine`
    只是**计划**，硬件候选失败会回退到 `libx264`/`libx265`，真实值只在这条命令里。
    """
    for index, token in enumerate(cmd):
        if token == "-c:v" and index + 1 < len(cmd):
            return str(cmd[index + 1])
    return ""


def pipeline_info(
    *,
    cmd: list[str],
    engine: str,
    zero_copy: bool = False,
    audio_copy: bool = False,
    fallbacks: int = 0,
) -> dict:
    """一次导出的真实管线快照（结果页 / 悬停气泡 / 日志共用一份口径）。

    `fallbacks > 0` 表示硬件候选失败过：用户看到的「怎么变慢了」应该能在
    结果里读到，而不是只有 `kikusub.log` 里的一行 warning。
    """
    actual = encoder_name(cmd)
    return {
        "actual_encoder": actual,
        "engine": engine,
        "hardware": "videotoolbox" in actual,
        "zero_copy": bool(zero_copy),
        "audio_copy": bool(audio_copy),
        "fallbacks": int(fallbacks),
    }


def pipeline_text(info: dict | None) -> str:
    """人话版管线：`hevc_videotoolbox · 零拷贝 · 音频直通`。"""
    if not info:
        return ""
    parts = [str(info.get("actual_encoder") or "—")]
    if info.get("zero_copy"):
        parts.append("零拷贝")
    if info.get("audio_copy"):
        parts.append("音频直通")
    if info.get("fallbacks"):
        parts.append(f"回退 {int(info['fallbacks'])} 次")
    return " · ".join(parts)


# ---- 帧率（E8）------------------------------------------------------------
# 为什么要显式给：59.94fps 素材配完字幕分享时多数不需要 60fps（降 30fps 省约 35%
# 体积与近一半编码耗时）；手机 VFR 录屏直接烧硬字幕，尾段容易出现音画微漂，
# 勾「固定帧率」可以让时间基对齐。默认 `source` = 完全不碰，行为与旧版一致。

FPS_MODES: dict[str, dict] = {
    "source": {"label": "与源相同", "hint": "不改帧率，最快也最安全。"},
    "cap_30": {"label": "最高 30", "hint": "源高于 30fps 时降到 30，低于则保持。"},
    "cap_24": {"label": "最高 24", "hint": "源高于 24fps 时降到 24，电影感。"},
    "30": {"label": "固定 30", "hint": "一律输出 30fps。"},
    "60": {"label": "固定 60", "hint": "一律输出 60fps（源不足会插帧复制）。"},
}

DEFAULT_FPS_MODE = "source"


def resolve_fps(fps_mode: str, source_fps: float) -> float:
    """`fps_mode` + 源帧率 → 目标帧率；`0` 表示「不动」。

    `cap_*` 只降不升：源本身 24fps 时选「最高 30」不该把它插到 30。
    """
    mode = str(fps_mode or DEFAULT_FPS_MODE).strip().lower()
    source = float(source_fps or 0.0)
    if mode in ("", "source"):
        return 0.0
    if mode in ("cap_30", "cap_24"):
        cap = 30.0 if mode == "cap_30" else 24.0
        if source <= 0:
            return 0.0
        return cap if source > cap + 0.01 else 0.0
    try:
        target = float(mode)
    except ValueError:
        return 0.0
    if target <= 0 or (source > 0 and abs(source - target) < 0.01):
        return 0.0
    return target


def fps_args(fps_mode: str, cfr: bool, source_fps: float) -> list[str]:
    """输出侧的帧率参数。

    用 `-r`（封装层重采样）而不是 `fps=` 滤镜：滤镜要进 CPU 滤镜链，会让
    VideoToolbox 零拷贝整条失效；`-r` 在合成（含字幕 overlay）之后统一重采样，
    时间戳仍由 ffmpeg 维护，音画不会脱。`cfr` 单独给 `-fps_mode cfr` 让时间基恒定。
    """
    args: list[str] = []
    target = resolve_fps(fps_mode, source_fps)
    if target > 0:
        args += ["-r", f"{target:g}"]
    if cfr:
        args += ["-fps_mode", "cfr"]
    return args


def fps_tag(fps_mode: str, source_fps: float) -> str:
    """文件名 / 摘要用的帧率标签：`30fps`；不动帧率时为空串。"""
    target = resolve_fps(fps_mode, source_fps)
    return f"{target:g}fps" if target > 0 else ""


def pipeline_hint(mode: str, *, same_size: bool, engine: str = "", darwin: bool = False) -> str:
    """规划阶段的管线提示：界面显示「硬件零拷贝 / 硬件加速 / 软件编码 / 无损直切」。"""
    if mode == "copy":
        return "无损直切"
    if engine == ENGINE_HARDWARE:
        if darwin and mode == "soft" and same_size:
            return "硬件零拷贝"
        return "硬件加速"
    return "软件编码"
