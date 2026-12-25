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
        chain = (
            "zscale=t=linear:npl=100,format=gbrpf32le,"
            "zscale=p=bt709,tonemap=tonemap=hable:desat=0,"
            "zscale=t=bt709:m=bt709:r=tv,format=yuv420p"
        )
    elif ffmpeg_has_filter("colorspace", binary):
        chain = "colorspace=all=bt709:iall=bt2020:fast=0,format=yuv420p"
    else:
        return "format=yuv420p"
    if ffmpeg_has_filter("sidedata", binary):
        chain += ",sidedata=mode=delete"
    return chain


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
    rgb_input_bt709: bool = False,
    binary: str | None = None,
) -> str:
    """生成视频缩放、画幅构图（裁切 / 模糊背景 / 黑边）与色彩空间转换的 filter_complex 段。"""
    color_tail = ""
    if tonemap_hdr:
        color_tail = "," + hdr_tonemap_filter(binary)
    elif ensure_yuv420p:
        color_tail = (
            ",scale=in_range=full:out_range=tv:out_color_matrix=bt709,format=yuv420p"
            if rgb_input_bt709
            else ",format=yuv420p"
        )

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


def sprite_scale_for(plan_w: int, plan_h: int, *, still: bool = False) -> float:
    """字幕图层按几成分辨率绘制（再放大到输出尺寸以控内存）。

    动态视频在短边 > 1440（4K 源）时用半分辨率图层；**静态封面不跟这条走**：
    封面图常常是 2000×1500 / 3000×2250 这类高清图，短边一旦超过 1440 就半分辨率
    渲染再双线性放大，字幕边缘会明显发虚，而 10fps 静止画面的编码开销本来就极低。
    封面只有短边 > 2160 才降采样。
    """
    short = min(int(plan_w), int(plan_h))
    return 0.5 if short > (2160 if still else 1440) else 1.0


def sprite_draw_width(plan_w: int, scale: float) -> int:
    """字幕图层实际绘制的像素宽度（与 `_render_cue_strip` 的取整口径必须一致）。"""
    return max(2, int(round(int(plan_w) * max(0.4, min(1.0, float(scale))))))


def burn_geometry(
    plan_h: int, block_h: int, sprite_scale: float, *, margin_pct: float, position: str
) -> tuple[int, int]:
    """字幕图层在成片上的像素高度与纵坐标，返回 ``(plan_block, overlay_y)``。

    关键：``block_h`` 是**绘制分辨率**下的高度（半分辨率图层时就是半分辨率高度），
    必须除以 ``sprite_scale`` 还原到输出分辨率，否则宽按 ``plan.width`` 放大、高却
    保持原值，字幕会被横向拉伸成 2:1（2026-12-14 实测的成品损坏就是这个）。
    """
    scale = max(0.01, float(sprite_scale))
    plan_block = even(max(2, int(round(int(block_h) / scale))))
    margin_px = max(0, int(round(int(plan_h) * float(margin_pct) / 100.0)))
    y = margin_px if position == "top" else int(plan_h) - plan_block - margin_px
    return plan_block, max(0, y)


def burn_overlay_chain(
    *,
    src_w: int,
    src_h: int,
    plan_w: int,
    plan_h: int,
    fit_mode: str,
    tonemap_hdr: bool,
    sub_index: int,
    concat_fps: str,
    draw_w: int,
    block_h: int,
    sprite_scale: float,
    margin_pct: float,
    position: str,
    rgb_input_bt709: bool = False,
) -> tuple[str, int]:
    """硬字幕的完整 ``filter_complex``：主画面 → 字幕流 fps 对齐/缩放 → 单次 overlay。

    返回 ``(filter_complex, plan_block)``。字幕层只在尺寸真的不同时才插 ``scale``：
    1:1 时多这一跳纯属白烧一次全帧重采样。
    """
    rgb_bt709 = rgb_input_bt709 and not tonemap_hdr
    base = compose_video_filter(
        "0:v", "base0", src_w=src_w, src_h=src_h, dst_w=plan_w, dst_h=plan_h,
        fit_mode=fit_mode, tonemap_hdr=tonemap_hdr, ensure_yuv420p=not rgb_bt709,
    )
    plan_block, overlay_y = burn_geometry(
        plan_h, block_h, sprite_scale, margin_pct=margin_pct, position=position
    )
    sub = f"[{sub_index}:v]fps={concat_fps}"
    if draw_w != int(plan_w) or int(block_h) != plan_block:
        sub += f",scale={plan_w}:{plan_block}:flags=bilinear"
    sub += ",format=rgba[sub0]"
    overlay = (
        f"[base0][sub0]overlay=0:{overlay_y}:format=rgb:shortest=1:eof_action=pass,"
        "scale=in_range=full:out_range=tv:out_color_matrix=bt709,format=yuv420p[vout]"
        if rgb_bt709
        else f"[base0][sub0]overlay=0:{overlay_y}:shortest=1:eof_action=pass[vout]"
    )
    return ";".join([base, sub, overlay]), plan_block
