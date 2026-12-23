"""字幕样式与字幕图层渲染（2026-12-14 从 video_export.py 抽离，红线 11）。

样式 dataclass / 预设、字号换算、双语拆分与 `_text_layer` / `_render_sprite` /
`_render_cue_strip` / `render_preview` 都在这里。`video_export.py` 通过模块别名
把这些名字重新挂回自己的命名空间，既有 `video_export.xxx` 调用与 import 不变。

零行为变化：函数体与常量逐字搬出；`ExportError` 仍由 video_export 定义，
本模块用延迟导入以避免循环依赖（回调执行时才需要，只在错误路径用）。
"""

from __future__ import annotations

import io
import os
import re
from dataclasses import dataclass
from pathlib import Path

from . import export_compose, fonts
from .i18n import BILINGUAL_SEP, split_bilingual_text
from .paths import ffmpeg_bin
from .procutil import CommandCancelled, is_shutting_down
from .punctuation_clean import flatten_newlines
from .subtitles import SubtitleCue


def _export_error(message: str) -> Exception:
    # ExportError 定义在 video_export（为了不形成 import 环）：出错时才延迟取。
    from .video_export import ExportError
    return ExportError(message)


# --------------------------------------------------------------------------- 字幕样式

# 字体目录、可用性与回退链的准一真源是 `core/fonts.py`（2026-12 Wave 4）。
# 这里只保留「字号 / 描边 / 阴影」三个排版比例：它们是 `style_metrics()` 的输入，
# 前端 `lib/exportStyleRender.ts` 逐数字对账（`exportStyleRender.test.mjs`）。
WEIGHTS = fonts.WEIGHTS

# 字号默认值：1080p 下约 58px（旧版 49px，用户反馈太细）。
FONT_BASE_RATIO = 0.054
# 描边宽度相对字号；旧版 0.055，现在默认更粗，接近组标观感。
OUTLINE_RATIO = 0.085
SHADOW_RATIO = 0.05
GLOW_SPREAD_RATIO = 0.11
GLOW_BLUR_RATIO = 0.115

STYLE_RANGES = {
    "size": (0.7, 1.6),
    "outline": (0.0, 2.4),
    "margin": (1.0, 14.0),
    "secondary_scale": (0.55, 1.10),
    "glow_radius": (0.0, 2.4),
}


@dataclass(slots=True)
class SubtitleStyle:
    """烧录硬字幕的样式。

    只影响 ``burn``：软字幕/仅封装把样式交给播放器，改了也没有效果。
    """

    preset: str = "fansub"
    font: str = "pingfang"
    weight: str = "bold"
    size: float = 1.0
    outline: float = 1.0
    shadow: bool = True
    position: str = "bottom"
    margin: float = 4.5
    fill: str = "#FFFFFF"
    outline_color: str = "#000000"
    secondary_scale: float = 0.78
    secondary_fill: str = "#E6E6E6"
    # 双语副行（日文原文）字体：`auto` = 按主字体风格自动配对日文字体（Wave 4 / W4-3）。
    # 旧配置没有这个字段，`from_mapping` 缺省成 `auto`，行为与以前一致。
    secondary_font: str = "auto"
    glow: bool = False
    glow_color: str = "#CC22C8"
    glow_radius: float = 1.0

    def to_dict(self) -> dict:
        return {
            "preset": self.preset,
            "font": self.font,
            "weight": self.weight,
            "size": round(float(self.size), 3),
            "outline": round(float(self.outline), 3),
            "shadow": bool(self.shadow),
            "position": self.position,
            "margin": round(float(self.margin), 2),
            "fill": self.fill.upper(),
            "outline_color": self.outline_color.upper(),
            "secondary_scale": round(float(self.secondary_scale), 3),
            "secondary_fill": self.secondary_fill.upper(),
            "secondary_font": self.secondary_font,
            "glow": bool(self.glow),
            "glow_color": self.glow_color.upper(),
            "glow_radius": round(float(self.glow_radius), 3),
        }

    @classmethod
    def from_mapping(cls, raw: dict | None) -> "SubtitleStyle":
        """从请求/预设构造样式；越界值夹紧而不是报错，避免前端滑块把导出卡死。"""
        data = dict(raw or {})
        style = cls()
        preset = str(data.get("preset") or "").strip()
        if preset:
            style.preset = preset
        font = str(data.get("font") or "").strip()
        if font:
            style.font = font
        weight = str(data.get("weight") or "").strip()
        if weight in WEIGHTS:
            style.weight = weight

        def number(key: str, default: float, low: float, high: float) -> float:
            try:
                value = float(data.get(key, default))
            except (TypeError, ValueError):
                return default
            return max(low, min(high, value))

        style.size = number("size", style.size, *STYLE_RANGES["size"])
        style.outline = number("outline", style.outline, *STYLE_RANGES["outline"])
        style.margin = number("margin", style.margin, *STYLE_RANGES["margin"])
        style.shadow = bool(data.get("shadow", style.shadow))
        position = str(data.get("position") or "").strip()
        if position in ("bottom", "top"):
            style.position = position
        fill = str(data.get("fill") or "").strip()
        if re.fullmatch(r"#[0-9a-fA-F]{6}", fill):
            style.fill = fill.upper()
        outline_color = str(data.get("outline_color") or "").strip()
        if re.fullmatch(r"#[0-9a-fA-F]{6}", outline_color):
            style.outline_color = outline_color.upper()
        style.secondary_scale = number(
            "secondary_scale", style.secondary_scale, *STYLE_RANGES["secondary_scale"]
        )
        sec_fill = str(data.get("secondary_fill") or "").strip()
        if re.fullmatch(r"#[0-9a-fA-F]{6}", sec_fill):
            style.secondary_fill = sec_fill.upper()
        sec_font = str(data.get("secondary_font") or "").strip()
        if sec_font and len(sec_font) <= 40:
            style.secondary_font = sec_font
        style.glow = bool(data.get("glow", style.glow))
        glow_color = str(data.get("glow_color") or "").strip()
        if re.fullmatch(r"#[0-9a-fA-F]{6}", glow_color):
            style.glow_color = glow_color.upper()
        style.glow_radius = number("glow_radius", style.glow_radius, *STYLE_RANGES["glow_radius"])
        return style

    def validate(self) -> None:
        if not fonts.has_family(self.font):
            raise _export_error(f"未知字幕字体：{self.font}")
        if self.secondary_font != "auto" and not fonts.has_family(self.secondary_font):
            raise _export_error(f"未知副行字体：{self.secondary_font}")
        if self.weight not in WEIGHTS:
            raise _export_error(f"未知字重：{self.weight}")
        if self.position not in ("bottom", "top"):
            raise _export_error(f"未知字幕位置：{self.position}")
        low, high = STYLE_RANGES["size"]
        if not (low <= float(self.size) <= high):
            raise _export_error(f"字号倍率必须在 {low}–{high} 之间")
        low, high = STYLE_RANGES["outline"]
        if not (low <= float(self.outline) <= high):
            raise _export_error(f"描边倍率必须在 {low}–{high} 之间")
        low, high = STYLE_RANGES["margin"]
        if not (low <= float(self.margin) <= high):
            raise _export_error(f"底边距离必须在 {low}–{high}% 之间")
        low, high = STYLE_RANGES["secondary_scale"]
        if not (low <= float(self.secondary_scale) <= high):
            raise _export_error(f"副行字号比例必须在 {low}–{high} 之间")
        low, high = STYLE_RANGES["glow_radius"]
        if not (low <= float(self.glow_radius) <= high):
            raise _export_error(f"外发光强度必须在 {low}–{high} 之间")
        for key in ("fill", "outline_color", "secondary_fill", "glow_color"):
            if not re.fullmatch(r"#[0-9a-fA-F]{6}", getattr(self, key)):
                raise _export_error(f"{key} 必须是 #RRGGBB 颜色")


# 内置样式：按「一看就知道该选哪个」命名，不堆砌参数。
STYLE_PRESETS: dict[str, dict] = {
    "fansub": {
        "label": "组标标准",
        "hint": "苹方粗体＋白字黑边，通用性最好；默认选它。",
        "font": "pingfang",
        "weight": "bold",
        "size": 1.0,
        "outline": 1.0,
        "shadow": True,
        "position": "bottom",
        "margin": 4.5,
        "fill": "#FFFFFF",
        "outline_color": "#000000",
    },
    "fansub-heavy": {
        "label": "粗黑重边",
        "hint": "兰亭黑重字重＋更粗描边，远景/动作片也压得住。",
        "font": "lantinghei",
        "weight": "bold",
        "size": 1.02,
        "outline": 1.25,
        "shadow": True,
        "position": "bottom",
        "margin": 4.2,
        "fill": "#FFFFFF",
        "outline_color": "#000000",
    },
    "anime-round": {
        "label": "番剧圆体",
        "hint": "圆体粗体，气质轻快，适合动画/恋爱番。",
        "font": "yuanti",
        "weight": "bold",
        "size": 1.02,
        "outline": 1.0,
        "shadow": True,
        "position": "bottom",
        "margin": 4.5,
        "fill": "#FFFFFF",
        "outline_color": "#000000",
    },
    "movie": {
        "label": "电影宋体",
        "hint": "宋体加粗＋细一点的描边，正剧/电影旁白更稳。",
        "font": "songti",
        "weight": "bold",
        "size": 1.0,
        "outline": 0.8,
        "shadow": True,
        "position": "bottom",
        "margin": 4.8,
        "fill": "#FFFFFF",
        "outline_color": "#000000",
    },
    "japanese": {
        "label": "日式放送",
        "hint": "BIZ UDGothic 粗体，日文字幕常见的放送字形。",
        "font": "biz-ud",
        "weight": "bold",
        "size": 1.0,
        "outline": 1.0,
        "shadow": True,
        "position": "bottom",
        "margin": 4.5,
        "fill": "#FFFFFF",
        "outline_color": "#000000",
    },
    "clean": {
        "label": "清爽细体",
        "hint": "冬青黑常规字重，描边很轻；接近旧版观感。",
        "font": "hiragino",
        "weight": "regular",
        "size": 0.96,
        "outline": 0.55,
        "shadow": False,
        "position": "bottom",
        "margin": 4.5,
        "fill": "#FFFFFF",
        "outline_color": "#000000",
    },
    "neon-glow": {
        "label": "霓虹柔光",
        "hint": "冬青黑粗体＋粉白字芯＋粉紫柔光外发光，适合音声封面与高饱和画面。",
        "font": "hiragino",
        "weight": "bold",
        "size": 1.08,
        "outline": 0.52,
        "shadow": False,
        "glow": True,
        "glow_color": "#CC22C8",
        "glow_radius": 1.0,
        "position": "bottom",
        "margin": 4.5,
        "fill": "#FFF5FC",
        "outline_color": "#B91AB5",
    },
}


def default_style() -> SubtitleStyle:
    return SubtitleStyle.from_mapping({"preset": "fansub", **STYLE_PRESETS["fansub"]})


def style_preset_list() -> list[dict]:
    items: list[dict] = []
    for key, preset in STYLE_PRESETS.items():
        style = SubtitleStyle.from_mapping({"preset": key, **preset})
        items.append(
            {
                "key": key,
                "label": preset["label"],
                "hint": preset["hint"],
                "style": style.to_dict(),
            }
        )
    return items







# --------------------------------------------------------------------------- 字体 / 字幕精灵
#
# 字体的解析、回退链、折行与绘制全在 `core/fonts.py`（2026-12 Wave 4 抽离）。
# 这里只留四个名字给旧调用方（路由与几个单测）以及样式换算用：


def _pillow_available() -> bool:
    return fonts.pillow_available()


def _ensure_style_font(style: SubtitleStyle) -> None:
    style.validate()
    try:
        fonts.resolve_face(style.font, style.weight)
    except fonts.FontError as exc:
        raise _export_error(str(exc)) from exc


def _wrap_line(text: str, font, max_width: float) -> list[str]:
    """薄转发，保留旧签名：`tests/test_subtitle_spacing.py` 用假字体直接测折行规则。"""
    return fonts.wrap_line(text, font, max_width)


def font_status() -> tuple[bool, str]:
    return fonts.font_status()


def font_catalog() -> list[dict]:
    return fonts.font_catalog()


def style_chains(style: SubtitleStyle) -> tuple[tuple, tuple]:
    """主行与副行的字体回退链；副行 `auto` 时按风格自动配日文字体。"""
    primary = fonts.chain_for(style.font, style.weight)
    secondary_key = fonts.secondary_key(style.font, style.secondary_font)
    secondary = fonts.chain_for(secondary_key, style.weight)
    return primary, secondary

@dataclass(slots=True)
class StyleMetrics:
    """样式换算成像素后的结果（精灵与预览共用，保证所见即所得）。"""

    font_px: int
    outline_px: int
    shadow_px: int
    shadow_blur: int
    line_gap: int
    block_h: int
    margin_px: int
    glow_spread_px: int = 0
    glow_blur_px: int = 0


def style_metrics(
    style: SubtitleStyle,
    height: int,
    *,
    width: int = 0,
    lines: int = 2,
    scale: float = 1.0,
) -> StyleMetrics:
    height = max(2, int(round(height * scale)))
    scaled_w = max(2, int(round(width * scale))) if width > 0 else 0
    # 竖屏（如 1080×1920）按短边算字号，避免按 1920 高度放大 1.8 倍导致字幕撑爆画面。
    ref_h = min(height, scaled_w) if (scaled_w > 0 and height > scaled_w) else height
    font_px = int(round(ref_h * FONT_BASE_RATIO * float(style.size)))
    font_px = max(12, min(240, font_px))
    outline_px = max(0, int(round(font_px * OUTLINE_RATIO * float(style.outline))))
    shadow_px = max(1, int(round(font_px * SHADOW_RATIO))) if style.shadow else 0
    shadow_blur = max(1, int(round(font_px * 0.045))) if style.shadow else 0
    if style.glow and float(style.glow_radius) > 0:
        glow_spread_px = max(1, int(round(font_px * GLOW_SPREAD_RATIO * float(style.glow_radius))))
        glow_blur_px = max(1, int(round(font_px * GLOW_BLUR_RATIO * float(style.glow_radius))))
    else:
        glow_spread_px = 0
        glow_blur_px = 0
    line_gap = max(2, int(round(font_px * 0.14)))
    # 行高按 1.16 倍字号估；再加描边和阴影的外扩，避免最下面一行被裁。
    text_h = int(round(font_px * 1.16)) * lines + line_gap * (lines - 1)
    padding = outline_px * 2 + shadow_px * 2 + int(round(font_px * 0.18))
    if glow_spread_px > 0 or glow_blur_px > 0:
        padding += (glow_spread_px + glow_blur_px * 2) * 2
    block_h = max(28, text_h + padding)
    margin_px = max(0, int(round(height * float(style.margin) / 100.0)))
    return StyleMetrics(
        font_px=font_px,
        outline_px=outline_px,
        shadow_px=shadow_px,
        shadow_blur=shadow_blur,
        line_gap=line_gap,
        block_h=block_h,
        margin_px=margin_px,
        glow_spread_px=glow_spread_px,
        glow_blur_px=glow_blur_px,
    )


def _hex_rgba(value: str, alpha: int = 255) -> tuple[int, int, int, int]:
    from PIL import ImageColor

    red, green, blue = ImageColor.getrgb(value)
    return (red, green, blue, max(0, min(255, int(alpha))))


def resolve_bilingual_burn_lines(text: str) -> tuple[str, str] | None:
    """将双语烧录文本拆分为 ``(上行原文, 下行译文)``，单语或缺失译文时返回 ``None``。

    使用 ``core.i18n.split_bilingual_text`` 隔离原文块与译文块，再对各自内部的
    ``\\n`` 做 CJK 友好展平：
    1. 原文带 ``\\n`` 时绝不会串入底部中文主行；
    2. ``_fit_lines(..., max_lines=1)`` 不会在内部 ``\\n`` 处把后半句截断成省略号。
    """
    sec_raw, pri_raw = split_bilingual_text(text)
    if not sec_raw or not pri_raw:
        return None
    sec_flat, _ = flatten_newlines(sec_raw)
    pri_flat, _ = flatten_newlines(pri_raw)
    if not sec_flat or not pri_flat:
        return None
    return sec_flat, pri_flat


def _text_layer(
    text: str,
    *,
    out_w: int,
    metrics: StyleMetrics,
    style: SubtitleStyle,
    max_lines: int = 2,
    bilingual: bool = False,
):
    """把一句字幕画成 width × block_h 的透明图层（含描边与阴影）。

    ``bilingual=True`` 时优先按 ``BILINGUAL_SEP``（兼容 ``\n``）拆出上行原文与
    下行译文：原文按 ``secondary_scale`` / ``secondary_fill`` / ``secondary_font``
    绘制，译文按主样式绘制。逐字缺字由 `core.fonts` 的回退链补掉（不再画 ☒）。
    """
    from PIL import Image

    text = str(text or "").strip()
    if not text:
        return Image.new("RGBA", (out_w, metrics.block_h), (0, 0, 0, 0))

    primary_chain, secondary_chain = style_chains(style)
    max_width = out_w * 0.9
    stroke = _hex_rgba(style.outline_color, 245)

    if bilingual:
        resolved = resolve_bilingual_burn_lines(text)
        if resolved is not None:
            sec_text, pri_text = resolved
            sec_px = max(12, int(round(metrics.font_px * style.secondary_scale)))
            sec_outline = max(1, int(round(metrics.outline_px * style.secondary_scale)))
            _, sec_lines = fonts.fit_text(
                sec_text, secondary_chain, base_size=sec_px, max_width=max_width, max_lines=1
            )
            _, pri_lines = fonts.fit_text(
                pri_text, primary_chain, base_size=metrics.font_px, max_width=max_width, max_lines=1
            )
            rows: list[fonts.Row] = []
            if sec_lines:
                rows.append(
                    fonts.Row(
                        runs=tuple(sec_lines[0]),
                        size=sec_px,
                        fill=_hex_rgba(style.secondary_fill),
                        outline=sec_outline if metrics.outline_px else 0,
                    )
                )
            rows.extend(
                fonts.Row(
                    runs=tuple(line),
                    size=metrics.font_px,
                    fill=_hex_rgba(style.fill),
                    outline=metrics.outline_px,
                )
                for line in pri_lines
            )
            return fonts.draw_rows(
                out_w=out_w,
                block_h=metrics.block_h,
                rows=rows,
                line_gap=metrics.line_gap,
                shadow_px=metrics.shadow_px,
                shadow_blur=metrics.shadow_blur,
                stroke_fill=stroke,
                glow_spread=metrics.glow_spread_px,
                glow_blur=metrics.glow_blur_px,
                glow_fill=_hex_rgba(style.glow_color, 235),
            )
        if BILINGUAL_SEP in text:
            # 双语轨中某条缺译文（或仅译文）：剥离控制符后按单语多行正常排版
            sec_only, pri_only = split_bilingual_text(text)
            text = sec_only or pri_only
            if not text:
                return Image.new("RGBA", (out_w, metrics.block_h), (0, 0, 0, 0))

    _, lines = fonts.fit_text(
        text, primary_chain, base_size=metrics.font_px, max_width=max_width, max_lines=max_lines
    )
    rows = [
        fonts.Row(runs=tuple(line), size=metrics.font_px, fill=_hex_rgba(style.fill), outline=metrics.outline_px)
        for line in lines
    ]
    return fonts.draw_rows(
        out_w=out_w,
        block_h=metrics.block_h,
        rows=rows,
        line_gap=metrics.line_gap,
        shadow_px=metrics.shadow_px,
        shadow_blur=metrics.shadow_blur,
        stroke_fill=stroke,
        glow_spread=metrics.glow_spread_px,
        glow_blur=metrics.glow_blur_px,
        glow_fill=_hex_rgba(style.glow_color, 235),
    )


def _render_sprite(
    cues: list[SubtitleCue],
    *,
    batch_start: int,
    batch_end: int,
    out_w: int,
    out_h: int,
    lines_per_cue: int,
    style: SubtitleStyle,
    path: Path,
    scale: float = 1.0,
    bilingual: bool = False,
    cancel_event=None,
) -> int:
    """画一批字幕精灵，返回单块高度。第 0 块是空白。

    ``scale`` < 1 时按比例缩小精灵，由 ffmpeg 放大回输出尺寸：4K 长片字幕
    不需要逐像素级精度，用一半分辨率可以把内存占用降到 1/4。
    """
    from PIL import Image

    scale = max(0.4, min(1.0, float(scale)))
    out_w = max(2, int(round(out_w * scale)))
    out_h = max(2, int(round(out_h * scale)))
    metrics = style_metrics(style, out_h, width=out_w, lines=lines_per_cue)
    block_h = metrics.block_h
    count = batch_end - batch_start
    sprite = Image.new("RGBA", (out_w, block_h * (count + 1)), (0, 0, 0, 0))
    for offset, cue in enumerate(cues[batch_start:batch_end]):
        if is_shutting_down() or (cancel_event is not None and cancel_event.is_set()):
            raise CommandCancelled([ffmpeg_bin()])
        layer = _text_layer(
            str(cue.text or "").strip(),
            out_w=out_w,
            metrics=metrics,
            style=style,
            max_lines=lines_per_cue,
            bilingual=bilingual,
        )
        sprite.alpha_composite(layer, (0, (offset + 1) * block_h))
    sprite.save(path, "PNG")
    return block_h


def _render_cue_strip(
    cues: list[SubtitleCue],
    *,
    out_w: int,
    out_h: int,
    lines_per_cue: int,
    style: SubtitleStyle,
    tmpdir: Path,
    scale: float = 1.0,
    bilingual: bool = False,
    cancel_event=None,
    performance: str = "balanced",
    on_progress=None,
    total_duration: float = 0.0,
) -> tuple[list[tuple[float, float, Path]], Path, Path, int]:
    """把每句字幕各画成一张透明 PNG（并行），再拼一段 `ffconcat` 描述文件。

    这是清单 P-B3 的**首选方案**：旧实现把整批字幕画进一张精灵图，再用
    17 路 `-loop 1` PNG 常驻输入 + 60 层嵌套 `if(between(...))` 的 `crop` 表达式
    去按时间切块——上游 17 路解码与表达式即便 `overlay` 带 `enable` 也一直在算。
    改成单路 `-f concat` 之后，FFmpeg 只多挂 1 个输入、只做 1 次 `overlay`。

    返回 `(cues, blank, ffconcat_path)`：调用方按需在 `ffconcat` 里插空白间隔。
    """
    from concurrent.futures import ThreadPoolExecutor

    from PIL import Image

    scale = max(0.4, min(1.0, float(scale)))
    draw_w = export_compose.sprite_draw_width(out_w, scale)
    draw_h = max(2, int(round(out_h * scale)))
    metrics = style_metrics(style, draw_h, width=draw_w, lines=lines_per_cue)
    block_h = metrics.block_h
    blank = tmpdir / "subs_blank.png"
    Image.new("RGBA", (draw_w, block_h), (0, 0, 0, 0)).save(blank, "PNG")
    workers = {"quiet": 2, "balanced": 4, "max": min(8, max(2, os.cpu_count() or 4))}.get(
        performance, 4
    )

    def render_one(item: tuple[int, SubtitleCue]) -> tuple[int, Path]:
        index, cue = item
        path = tmpdir / f"cue_{index:05d}.png"
        layer = _text_layer(
            str(cue.text or "").strip(),
            out_w=draw_w,
            metrics=metrics,
            style=style,
            max_lines=lines_per_cue,
            bilingual=bilingual,
        )
        layer.save(path, "PNG")
        return index, path

    entries: list[tuple[float, float, Path]] = []
    with ThreadPoolExecutor(max_workers=max(1, workers)) as pool:
        futures = [pool.submit(render_one, item) for item in enumerate(cues)]
        for done, future in enumerate(futures, start=1):
            if cancel_event is not None and cancel_event.is_set():
                for pending in futures:
                    pending.cancel()
                raise CommandCancelled([ffmpeg_bin()])
            if is_shutting_down():
                raise CommandCancelled([ffmpeg_bin()])
            index, path = future.result()
            cue = cues[index]
            entries.append((cue.start, cue.end, path))
            if on_progress is not None and (done % 8 == 0 or done == len(cues)):
                on_progress(
                    0.01 + 0.08 * done / max(1, len(cues)),
                    f"正在渲染字幕图层 {done}/{len(cues)}",
                    {},
                )
    entries.sort(key=lambda item: item[0])
    # ffconcat 必须显式给 version；末帧时长短于声明时长，所以末尾再补一张兜底帧，
    # 否则最后一条字幕会被截断（实测：不补时 10s 声明只出到 3.03s）。
    concat = tmpdir / "subs.ffconcat"
    lines = ["ffconcat version 1.0"]
    cursor = 0.0
    for start, end, path in entries:
        gap = max(0.0, start - cursor)
        if gap > 0.001:
            lines += [f"file '{blank}'", f"duration {gap:.3f}"]
        span = max(0.04, end - start)
        lines += [f"file '{path}'", f"duration {span:.3f}"]
        cursor = max(cursor, start) + span
    # 尾部必须补到**整片结束**（不是「最后一句之后 0.1 秒」）：overlay 带
    # `shortest=1`，concat 流先结束会把输出一起截断——实测 6 秒源片只出到 5.23 秒，
    # 最后一句被砍掉一截。`total_duration` 未知时退回原行为。
    end_target = max(float(entries[-1][1]) if entries else 0.0, float(total_duration or 0.0))
    tail = max(0.1, end_target - cursor)
    lines += [f"file '{blank}'", f"duration {tail:.3f}"]
    lines += [f"file '{blank}'"]
    concat.write_text("\n".join(lines) + "\n", encoding="utf-8")
    return entries, blank, concat, block_h


def _gradient_background(width: int, height: int):
    """预览用的中性深色背景，避免纯黑看不出描边细节。"""
    from PIL import Image, ImageDraw

    image = Image.new("RGB", (width, height), (26, 30, 38))
    draw = ImageDraw.Draw(image)
    for y in range(height):
        t = y / max(1, height - 1)
        color = (
            int(24 + 26 * t),
            int(28 + 24 * t),
            int(38 + 22 * t),
        )
        draw.line([(0, y), (width, y)], fill=color)
    return image.convert("RGBA")


def render_preview(
    style: SubtitleStyle,
    *,
    width: int = 1280,
    height: int = 720,
    text: str = "这句话用来预览字幕的字体、粗细与描边。",
    background: bytes | None = None,
    zoom: bool = False,
    bilingual: bool = False,
) -> bytes:
    """渲染一张样式预览 PNG；有真实视频帧就用它当背景。

    ``zoom=True`` 时裁出字幕周围的一条「特写」：界面里的预览面板只有三百多
    像素宽，整帧 16:9 缩进去后字号只剩十来像素，看不清字重与描边；特写把
    横向裁窄，按面板宽度显示时字号能放大近两倍。
    """
    from PIL import Image

    width = max(180, min(1920, int(width)))
    height = max(180, min(1920, int(height)))
    if background:
        try:
            image = Image.open(io.BytesIO(background)).convert("RGBA")
            image = image.resize((width, height), Image.Resampling.LANCZOS)
        except Exception:  # noqa: BLE001 - 背景坏了不能挡住预览
            image = _gradient_background(width, height)
    else:
        image = _gradient_background(width, height)

    metrics = style_metrics(style, height, width=width, lines=2)
    layer = _text_layer(
        text, out_w=width, metrics=metrics, style=style, max_lines=2, bilingual=bilingual
    )
    if style.position == "top":
        y = metrics.margin_px
    else:
        y = height - metrics.block_h - metrics.margin_px
    image.alpha_composite(layer, (0, max(0, min(height - 1, y))))

    if zoom:
        box = layer.getbbox()
        text_w = (box[2] - box[0]) if box else width * 0.7
        crop_w = int(min(width, max(380, min(640, text_w + 80))))
        band_h = int(min(height, metrics.block_h + 40))
        center_x = ((box[0] + box[2]) // 2) if box else width // 2
        left = max(0, min(width - crop_w, center_x - crop_w // 2))
        top = max(0, min(height - band_h, y - 20))
        image = image.crop((left, top, left + crop_w, top + band_h))

    buffer = io.BytesIO()
    image.convert("RGB").save(buffer, format="PNG", optimize=True)
    return buffer.getvalue()


def _batch_size(out_w: int, block_h: int) -> int:
    # 单张精灵控制在 ~110 MB 以内；4K 下自动变成二三十句一批。
    budget = 110 * 1024 * 1024
    per_block = max(1, out_w * block_h * 4)
    # 上限 60：crop 的时间表达式是一串嵌套 if，批越大表达式越长；FFmpeg 在
    # 240 句一批时已经报 "Failed to configure input pad"。60 句一批实测稳定。
    return max(16, min(60, budget // per_block))

