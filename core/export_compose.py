"""FFmpeg 视频滤镜链的装配（缩放 / 画幅构图 / 色彩空间 / 探测能力）。

2026-12-13 从 `core/video_export.py` 整块搬出（红线 11：大文件只许变短）。
搬的动机是接下来要加「静态封面」管线，而那个功能需要往 `video_export` 里接线；
先把这一块与静态封面无关的纯装配逻辑搬走，接线后净行数仍然是下降的。

**行为零变化**：函数体逐字未改，`core/video_export.py` 只是把名字再导出，
`server/routes_export.py` 里 `video_export.compose_video_filter` 的调用照旧。
"""

from __future__ import annotations

import re
from functools import lru_cache

from .paths import ffmpeg_bin
from .procutil import run_command


def even(value: int) -> int:
    """向下取偶数（FFmpeg 的 yuv420p 要求宽高都能被 2 整除）。"""
    return max(2, int(value) // 2 * 2)


def ratios_close(w1: int, h1: int, w2: int, h2: int) -> bool:
    """两个宽高比是否「基本一致」（相对误差 < 1.5%）。"""
    if w1 <= 0 or h1 <= 0 or w2 <= 0 or h2 <= 0:
        return True
    r1 = w1 / h1
    r2 = w2 / h2
    return abs(r1 - r2) / max(r1, r2) < 0.015


@lru_cache(maxsize=8)
def _ffmpeg_filters_text(binary: str) -> str:
    try:
        proc = run_command([binary, "-hide_banner", "-filters"], timeout=10)
        return proc.stdout or ""
    except Exception:  # noqa: BLE001
        return ""


def ffmpeg_has_filter(name: str, binary: str | None = None) -> bool:
    """探测当前 ffmpeg 是否编入了指定滤镜（按可执行文件路径缓存）。"""
    exe = binary or ffmpeg_bin()
    text = _ffmpeg_filters_text(exe)
    return bool(re.search(rf"(?m)^\s*[A-Z.]+[\s]+{re.escape(name)}\s", text))


def hdr_tonemap_filter(binary: str | None = None) -> str:
    """返回把 HLG / PQ HDR 映射到标准 Rec.709 SDR 的滤镜链。"""
    if ffmpeg_has_filter("zscale", binary) and ffmpeg_has_filter("tonemap", binary):
        return (
            "zscale=t=linear:npl=100,format=gbrpf32le,"
            "zscale=p=bt709,tonemap=tonemap=hable:desat=0,"
            "zscale=t=bt709:m=bt709:r=tv,format=yuv420p"
        )
    if ffmpeg_has_filter("colorspace", binary):
        return "colorspace=all=bt709:iall=bt2020:fast=0,format=yuv420p"
    return "format=yuv420p"


def compose_video_filter(
    in_label: str,
    out_label: str,
    *,
    src_w: int,
    src_h: int,
    dst_w: int,
    dst_h: int,
    fit_mode: str = "cover",
    tonemap_hdr: bool = False,
    ensure_yuv420p: bool = True,
    binary: str | None = None,
) -> str:
    """生成视频缩放、画幅构图（裁切 / 模糊背景 / 黑边）与色彩空间转换的 filter_complex 段。"""
    color_tail = ""
    if tonemap_hdr:
        color_tail = "," + hdr_tonemap_filter(binary)
    elif ensure_yuv420p:
        color_tail = ",format=yuv420p"

    same_ratio = ratios_close(src_w, src_h, dst_w, dst_h)
    if same_ratio:
        # 同尺寸直通：**绝不插入 scale**。旧实现无条件 `scale=dst:dst:flags=lanczos`，
        # 即使源与目标完全一致也逼每帧做 GPU→CPU 拷贝 + 6-tap 重采样 + 回传，
        # 这正是软字幕 1080p 只有 ~7× 的主因（清单 F8 / P-B1）。
        if src_w == dst_w and src_h == dst_h:
            return f"[{in_label}]setpts=PTS-STARTPTS,setsar=1{color_tail}[{out_label}]"
        return (
            f"[{in_label}]setpts=PTS-STARTPTS,"
            f"scale={dst_w}:{dst_h}:flags=lanczos,setsar=1{color_tail}[{out_label}]"
        )
    if fit_mode == "pad":
        return (
            f"[{in_label}]setpts=PTS-STARTPTS,"
            f"scale={dst_w}:{dst_h}:force_original_aspect_ratio=decrease:flags=lanczos,"
            f"pad={dst_w}:{dst_h}:(ow-iw)/2:(oh-ih)/2:black,setsar=1{color_tail}[{out_label}]"
        )
    if fit_mode == "blur":
        # 背景先降采样到 1/4 分辨率再模糊压暗最后放大，画质更柔和且速度比全分辨率模糊快 ~10×
        bw = even(max(120, dst_w // 4))
        bh = even(max(120, dst_h // 4))
        fg_src = f"{out_label}_fgsrc"
        bg_src = f"{out_label}_bgsrc"
        fg_tag = f"{out_label}_fg"
        bg_tag = f"{out_label}_bg"
        return (
            f"[{in_label}]setpts=PTS-STARTPTS{color_tail},split=2[{fg_src}][{bg_src}];"
            f"[{bg_src}]scale={bw}:{bh}:force_original_aspect_ratio=increase:flags=bilinear,"
            f"crop={bw}:{bh},boxblur=10:2,eq=brightness=-0.12:saturation=0.92,"
            f"scale={dst_w}:{dst_h}:flags=bilinear,setsar=1[{bg_tag}];"
            f"[{fg_src}]scale={dst_w}:{dst_h}:force_original_aspect_ratio=decrease:flags=lanczos,setsar=1[{fg_tag}];"
            f"[{bg_tag}][{fg_tag}]overlay=(W-w)/2:(H-h)/2:shortest=1[{out_label}]"
        )
    # 默认 cover：居中裁切满屏
    return (
        f"[{in_label}]setpts=PTS-STARTPTS,"
        f"scale={dst_w}:{dst_h}:force_original_aspect_ratio=increase:flags=lanczos,"
        f"crop={dst_w}:{dst_h},setsar=1{color_tail}[{out_label}]"
    )
