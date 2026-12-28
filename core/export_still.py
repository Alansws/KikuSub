"""静态封面视频的专用管线（纯音频 + 封面图 → 带字幕的 MP4/MKV）。

## 为什么单独一个模块

「静止画面 + 字幕」和「动态视频」是两种完全不同的编码题。本机实测（M4 Pro，
1920×1080 纹理封面 + 20s AAC + 4 段硬字幕，详见
`docs/2026-12-13-导入右键-纯音频封面与静态导出-双语字幕导入-调研与待执行清单.md` §4.2.1）：

| 方案 | 帧率 | GOP | 视频码率 | 1 小时体积 |
| --- | :---: | :---: | ---: | ---: |
| `hevc_videotoolbox -q:v 71`（默认 30fps 无 `-g`） | 30 | ~1s | 1,585 kbps | 781 MB |
| 同编码器 + `-g 100` | 10 | 10s | **103 kbps** | **130 MB** |
| `libx264 -tune stillimage -crf 21.5 -g 100` | 10 | 10s | 313 kbps | 222 MB |

结论：**关键不在压码率，而在「10fps + 10 秒 GOP + CQ/CRF + `-tune stillimage`」**。
不设 `-g` 是头号陷阱——Apple VideoToolbox 默认每 1–2 秒刷一次关键帧，30fps 下白烧
15 倍码率。同时动态视频那套「bpp 防糊下限」（1080p30 H.264 = 3.4 Mbps）套在静止
画面上会把 300 kbps 的高清成片判成「明显糊块」，并给一个「修正为 3.4 Mbps」的按钮
把体积撑大 12 倍——所以静止画面必须有**自己的**码率阶梯与防呆区间。

## 边界

零 FastAPI / UI 依赖；`core/video_export.py` 只做接线。图片处理统一走 Pillow
（`core/thumbnails.py` 复用同一份尺寸探测），打不开的格式退回 FFmpeg 单帧。
"""

from __future__ import annotations

import logging
import math
from pathlib import Path

from . import export_codec
from .paths import ffmpeg_bin
from .procutil import run_command
from .thumbnails import ThumbnailError, probe_image_size

log = logging.getLogger(__name__)

# 默认 10fps：硬字幕起止误差 ≤ ±50ms，远低于人眼 ~80–100ms 的感知阈值；
# 相比 30fps 少编 2/3 帧，速度翻倍，且 QuickTime / IINA / VLC / mpv / iOS /
# Android / Safari / B 站全部流畅支持。
STILL_DEFAULT_FPS = 10.0
# 每 10 秒一个关键帧：兼顾拖动响应与压缩率（实测比默认 ~1s GOP 省 15 倍码率）。
STILL_GOP_SECONDS = 10
# 静止画面允许的 ABR 区间：下限 80 kbps（1080p10fps 也能看清），上限 20 Mbps（4K 高画质）。
STILL_BITRATE_RANGE_KBPS = (80, 20_000)
# 预估倍速基准（实测 libx264 -tune stillimage 10fps 为 18.4×，取保守值）。
STILL_SPEED_X = 15.0

# 1080p / standard 档的自动码率（实测值）。面积换算用 0.75 次方：静止画面的
# 码率主要由「关键帧的纹理量」决定，与像素数不是线性关系。
STILL_BASE_KBPS = {"h264": 350, "hevc": 220}
STILL_REF_PIXELS = 1920 * 1080
# 防呆下限的 bpp：1080p10fps 下 H.264 ≈ 150 kbps、H.265 ≈ 100 kbps。
STILL_BPP_FLOOR = {"h264": 0.0072, "hevc": 0.0048}
# 试算采样时长：静止画面编 6 秒就能反映真实码率（关键帧 + 若干 P 帧）。
STILL_ESTIMATE_SECONDS = 6.0

# 档位系数：与 `core/export_codec.QUALITY_TIERS` 的语义对齐（静止画面码率本就低，
# 高档位只需适度上浮）。
STILL_PRESET_FACTOR = {
    "compact": 0.7,
    "standard": 1.0,
    "high": 1.5,
    "near_lossless": 2.2,
    "archive": 3.0,
}


def even(value: int) -> int:
    """向下取偶数（yuv420p 要求宽高可被 2 整除）。"""
    return max(2, int(value) // 2 * 2)


def probe_cover_image(path: Path | str) -> tuple[int, int]:
    """封面图的**显示**尺寸（已按 EXIF 方向校正）。

    与 `core/thumbnails.probe_image_size` 同一实现：尺寸口径只允许有一份，
    否则核对台画框与导出规划会算出两种宽高比。
    """
    try:
        return probe_image_size(path)
    except ThumbnailError as exc:
        raise ValueError(str(exc)) from exc


def resolve_still_fps(fps_mode: str, fallback: float = STILL_DEFAULT_FPS) -> float:
    """`fps_mode` → 静止画面的目标帧率。

    `source` 与旧的 `cap_24 / cap_30` 一律按 10fps 处理（它们是为「动态视频降帧」
    设计的，对静止画面没有意义）；用户显式选 `5 / 10 / 15 / 24 / 30 / 60` 则照办。
    """
    mode = str(fps_mode or "source").strip().lower()
    if mode in ("", "source", "cap_24", "cap_30"):
        return fallback or STILL_DEFAULT_FPS
    try:
        target = float(mode)
    except ValueError:
        return fallback or STILL_DEFAULT_FPS
    return target if target > 0 else (fallback or STILL_DEFAULT_FPS)


def still_gop(fps: float) -> int:
    """10 秒一个关键帧（帧数随帧率走）。"""
    return max(10, int(round(max(1.0, float(fps)) * STILL_GOP_SECONDS)))


def still_bitrate(
    width: int,
    height: int,
    preset: str,
    codec: str = "h264",
) -> int:
    """静止画面的自动 ABR（bps）：1080p standard 下 H.264 ≈ 350 kbps、H.265 ≈ 220 kbps。"""
    key = "hevc" if str(codec).lower() == "hevc" else "h264"
    base = STILL_BASE_KBPS[key]
    pixels = max(1, int(width)) * max(1, int(height))
    scale = (pixels / STILL_REF_PIXELS) ** 0.75
    preset_key = export_codec.resolve_preset(str(preset or "standard"))
    factor = STILL_PRESET_FACTOR.get(preset_key.lower(), 1.0)
    kbps = int(round(base * scale * factor))
    return max(STILL_BITRATE_RANGE_KBPS[0], kbps) * 1000


def still_safe_bitrate_window(
    width: int,
    height: int,
    fps: float,
    codec: str = "h264",
) -> tuple[int, int]:
    """静止画面专属的 `(safe_min_kbps, safe_max_kbps)`。

    下限用静止画面的 bpp（1080p10fps H.264 ≈ 150 kbps / H.265 ≈ 100 kbps），
    **不用**动态视频那条 3.4 Mbps 的防糊线——否则 300 kbps 的高清成片会被判成
    「明显糊块」，还会给出一个把体积撑大 12 倍的「修正」建议。
    """
    key = "hevc" if str(codec).lower() == "hevc" else "h264"
    pixels = max(1, int(width)) * max(1, int(height))
    frames = max(1.0, float(fps or STILL_DEFAULT_FPS))
    floor_kbps = int(math.ceil(STILL_BPP_FLOOR[key] * pixels * frames / 1000.0))
    floor_kbps = max(STILL_BITRATE_RANGE_KBPS[0], floor_kbps)
    ceiling = int(round(still_bitrate(width, height, "near_lossless", codec) / 1000.0))
    return floor_kbps, max(floor_kbps, min(STILL_BITRATE_RANGE_KBPS[1], ceiling))


def _codec_of(encoder_args: list[str]) -> str:
    """从一条已装配的编码参数里取 `-c:v` 的取值。"""
    for index, token in enumerate(encoder_args):
        if token in ("-c:v", "-codec:v", "-vcodec") and index + 1 < len(encoder_args):
            return str(encoder_args[index + 1])
    return ""


def still_encoder_extra_args(encoder_name: str, fps: float) -> list[str]:
    """静止画面必须追加的编码参数。

    **所有编码器**都要 `-g <fps*10>`（不设 GOP 是码率暴涨 15 倍的根因）；
    `libx264 / libx265` 再追加 `-tune stillimage`（降低去块滤波，封面细节与
    字幕边缘最锐利，速度与硬编持平）。
    """
    args = ["-g", str(still_gop(fps))]
    if str(encoder_name or "").lower() in ("libx264", "libx265"):
        args += ["-tune", "stillimage"]
    return args


def apply_still_args(encoder_args: list[str], fps: float) -> list[str]:
    """给一条完整的编码参数补上静止画面的 `-g` / `-tune stillimage`。"""
    return list(encoder_args) + still_encoder_extra_args(_codec_of(encoder_args), fps)


def prepare_cover_frame(
    cover_path: Path | str,
    out_png: Path | str,
    *,
    dst_w: int,
    dst_h: int,
    fit_mode: str = "cover",
) -> Path:
    """把封面图一次性处理成最终尺寸的静态帧 PNG（sRGB、无 Alpha、偶数宽高）。

    在进入 FFmpeg **之前**做完这件事有三个实际收益：

    1. 根治 EXIF 旋转、CMYK / 灰度 / 调色板 PNG、奇数宽高（`1201×801` 会让
       ffmpeg 直接报 `not divisible by 2`）、WebP / AVIF 兼容问题；
    2. `blur` 模糊背景只算 **1 帧**，而不是让 FFmpeg 每帧重复算高斯模糊；
    3. 滤镜链退化成最轻量的 `format=yuv420p,setsar=1`，静止画面也能跑满 17×。
    """
    from PIL import Image, ImageFilter, ImageOps

    source = Path(cover_path).expanduser()
    target = Path(out_png)
    target.parent.mkdir(parents=True, exist_ok=True)
    width = even(dst_w)
    height = even(dst_h)
    try:
        image = Image.open(source)
        image.load()
    except Exception as exc:  # noqa: BLE001
        raise ValueError(f"无法读取封面图：{exc}") from exc
    try:
        image = ImageOps.exif_transpose(image)
        flat = _flatten(image)
        if fit_mode == "blur":
            frame = _compose_blur(flat, width, height, ImageFilter)
        elif fit_mode == "pad":
            frame = _compose_pad(flat, width, height, Image)
        else:
            frame = _compose_cover(flat, width, height, Image)
        frame.save(target, "PNG")
    except ValueError:
        raise
    except Exception as exc:  # noqa: BLE001
        raise ValueError(f"处理封面图失败：{exc}") from exc
    finally:
        try:
            image.close()
        except Exception:  # noqa: BLE001
            pass
    return target


def _flatten(image):
    """透明通道 / 调色板图合成到黑底并转 RGB（视频帧没有 alpha）。"""
    from PIL import Image

    if image.mode in ("RGBA", "LA") or (
        image.mode == "P" and "transparency" in image.info
    ):
        rgba = image.convert("RGBA")
        canvas = Image.new("RGB", rgba.size, (0, 0, 0))
        canvas.paste(rgba, mask=rgba.split()[-1])
        return canvas
    return image.convert("RGB")


def _scaled(image, size: tuple[int, int], Image, *, cover: bool):
    """等比缩放到「铺满」或「装下」目标框。"""
    target_w, target_h = size
    ratio_w = target_w / max(1, image.width)
    ratio_h = target_h / max(1, image.height)
    ratio = max(ratio_w, ratio_h) if cover else min(ratio_w, ratio_h)
    new_size = (
        max(1, int(round(image.width * ratio))),
        max(1, int(round(image.height * ratio))),
    )
    return image.resize(new_size, Image.LANCZOS)


def _compose_cover(image, width: int, height: int, Image):
    """铺满：等比放大到覆盖整框后居中裁切（零黑边，边缘被裁）。"""
    scaled = _scaled(image, (width, height), Image, cover=True)
    left = max(0, (scaled.width - width) // 2)
    top = max(0, (scaled.height - height) // 2)
    return scaled.crop((left, top, left + width, top + height))


def _compose_pad(image, width: int, height: int, Image):
    """装下：等比缩到整图可见，四周补黑边（零裁切）。"""
    canvas = Image.new("RGB", (width, height), (0, 0, 0))
    scaled = _scaled(image, (width, height), Image, cover=False)
    canvas.paste(scaled, ((width - scaled.width) // 2, (height - scaled.height) // 2))
    return canvas


def _compose_blur(image, width: int, height: int, ImageFilter):
    """模糊背景 + 居中前景：背景在 1/4 分辨率上模糊再放大，比全分辨率快约 10 倍。"""
    from PIL import Image

    background = _compose_cover(image, width, height, Image)
    small = background.resize(
        (max(1, width // 4), max(1, height // 4)), Image.BILINEAR
    )
    small = small.filter(ImageFilter.GaussianBlur(radius=10))
    canvas = small.resize((width, height), Image.BILINEAR)
    foreground = _scaled(image, (width, height), Image, cover=False)
    canvas.paste(foreground, ((width - foreground.width) // 2, (height - foreground.height) // 2))
    return canvas


def estimate_still_size(
    cover_frame: Path | str,
    *,
    timeline: float,
    audio_bitrate: int,
    encoder_variants: list[list[str]],
    fps: float,
    timeout: float = 120.0,
) -> dict:
    """静止封面的体积试算：编一段 6 秒再按全片时长外推。

    动态视频那套「按 15% / 50% / 85% 取三段」的做法对静止画面没有意义（每一帧
    都一样），所以只编一段。返回结构与 `video_export.estimate_output_size` 一致：
    ``{"bytes", "sampled_seconds", "method"}``。
    """
    if timeline <= 0 or not encoder_variants:
        return {"bytes": 0, "sampled_seconds": 0.0, "method": "failed"}
    sample = min(STILL_ESTIMATE_SECONDS, max(2.0, timeline / 4.0))
    target = Path(cover_frame).with_name("estimate.mp4")
    for encoder in encoder_variants:
        if target.exists():
            target.unlink()
        cmd = [
            ffmpeg_bin(), "-y", "-nostdin", "-hide_banner", "-loglevel", "error",
            "-loop", "1", "-framerate", f"{fps:g}",
            "-t", f"{sample:.3f}",
            "-i", str(cover_frame),
            "-vf", "format=yuv420p,setsar=1",
            "-map", "0:v", "-an",
            *encoder,
            str(target),
        ]
        try:
            proc = run_command(cmd, timeout=timeout)
        except Exception:  # noqa: BLE001 - 试编失败就换下一个编码器
            continue
        if proc.returncode == 0 and target.is_file() and target.stat().st_size > 1024:
            video_bytes = int(target.stat().st_size / sample * timeline)
            audio_bytes = int(audio_bitrate * timeline / 8) if audio_bitrate else 0
            return {
                "bytes": int((video_bytes + audio_bytes) * 1.01),
                "sampled_seconds": round(sample, 1),
                "method": "sample",
            }
    log.info("静止封面体积试算失败（所有编码器都编不出来）")
    return {"bytes": 0, "sampled_seconds": 0.0, "method": "failed"}
