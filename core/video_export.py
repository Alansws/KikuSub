"""成片导出：把当前时间轴烧进画面，或封装成软字幕。

为什么不是简单调用 ffmpeg 的 ``subtitles`` / ``ass`` 滤镜：Homebrew 的 ffmpeg
默认不带 libass/freetype，这两个滤镜经常直接不存在（本项目实测的 9.0.2 就没有）。
所以这里的硬字幕走一条**不依赖 libass** 的路线：

1. 用 Pillow 把每批字幕画成一张透明 PNG 长条（第 0 块是空白，后面每块一句）；
2. ffmpeg 只把这张 PNG 当输入，用 ``crop`` 的 ``y`` 表达式按时间切出当前这一块，
   再用 **一个** ``overlay`` 叠到画面上；
3. 每批最多几十到一百多句，避免单张精灵图过大；每批一个 overlay，滤镜图仍然很短。

这条路线在 macOS 自带的 Python/Pillow 上就能跑，不要求用户额外安装 ffmpeg 变体。
软字幕模式则直接封装 ``mov_text``（MP4）或 ``srt``（MKV），可以做到不重编码。
"""

from __future__ import annotations

import io
import logging
import math
import os
import platform
import queue
import re
import subprocess
import tempfile
import threading
import time
from dataclasses import dataclass, field, replace
from functools import lru_cache
from pathlib import Path

from . import obs
from .i18n import (
    BILINGUAL_SEP,
    bilingual_burn_cues,
    bilingual_cues,
    bilingual_entries,
    split_bilingual_text,
    target_cues,
)
from .punctuation_clean import flatten_newlines
from .paths import ffmpeg_bin, ffprobe_bin
from .procutil import (
    CommandCancelled,
    CommandTimeout,
    SPAWN_LOCK,
    is_shutting_down,
    register_process,
    run_command,
    tail,
    terminate_process,
    unregister_process,
)
from .chapters import ChapterMark, layout_chapters, write_ffmetadata
from .clip_range import (
    ClipSegment,
    ClipWindow,
    clip_tag,
    clip_window,
    clock_label,
    coalesce_adjacent_segments,
    normalize_segments,
    safe_label,
    segments_tag,
    select_and_shift_cues_for_segments,
    select_cues_in_range,
    shift_chapters_for_segments,
    shift_chapters_to_clip,
    shift_cues_to_clip,
)
from .subtitles import SubtitleCue, cues_to_srt
from .textio import next_available_path

# --------------------------------------------------------------------------- 预设

log = logging.getLogger("kikusub.export")

# `_run_export_one` 的哨兵：区分「按 options 自己算窗口」与「显式全片（None）」。
_UNSET = object()

RESOLUTIONS: dict[str, int] = {
    "source": 0,
    "2160p": 2160,
    "1440p": 1440,
    "1080p": 1080,
    "720p": 720,
    "480p": 480,
}

# 画幅比例：对标短视频平台与常规影视分发；ratio=None 表示保持原片方向与比例。
ASPECT_RATIOS: dict[str, dict] = {
    "source": {
        "label": "原比例",
        "ratio": None,
        "hint": "保持原片画幅比例与横竖方向",
    },
    "9:16": {
        "label": "9:16 竖屏",
        "ratio": (9, 16),
        "hint": "抖音 / 小红书 / Reels / Shorts 标准竖屏",
    },
    "16:9": {
        "label": "16:9 横屏",
        "ratio": (16, 9),
        "hint": "B站 / YouTube 标准横屏",
    },
    "3:4": {
        "label": "3:4 竖图",
        "ratio": (3, 4),
        "hint": "小红书常见 3:4 信息流竖屏",
    },
    "4:5": {
        "label": "4:5 竖屏",
        "ratio": (4, 5),
        "hint": "Instagram / 信息流竖屏",
    },
    "1:1": {
        "label": "1:1 方形",
        "ratio": (1, 1),
        "hint": "社交媒体方形画幅",
    },
}

FIT_MODES: dict[str, dict] = {
    "cover": {
        "label": "居中裁切",
        "hint": "等比放大并居中裁切，画面满屏无留边",
    },
    "blur": {
        "label": "模糊背景",
        "hint": "保留完整主画面，空隙用原画高斯模糊柔焦填充",
    },
    "pad": {
        "label": "黑边保留",
        "hint": "保留完整主画面，空隙填纯黑（影院信箱）",
    },
}

CODECS: dict[str, dict] = {
    "h264": {
        "label": "H.264",
        "hint": "全平台最高兼容（抖音 / 小红书 / B站 / 微信 / 剪辑软件通吃）",
    },
    "hevc": {
        "label": "H.265 (HEVC)",
        "hint": "同画质体积小约 30%，4K 导出推荐（Apple 与主流平台原生支持）",
    },
}

COLOR_SPACES: dict[str, dict] = {
    "auto": {
        "label": "自动（HDR 转 Rec.709）",
        "hint": "普通 SDR 原样保留；检测到 iPhone HLG / HDR 自动色调映射为 Rec.709 防偏色",
    },
    "bt709": {
        "label": "转 Rec.709 (SDR)",
        "hint": "统一输出标准 Rec.709 SDR，全平台与网页播放器色彩一致",
    },
    "keep": {
        "label": "保持原色彩",
        "hint": "不做 HDR 色调映射（保留原色域/曲线，HDR 源建议配合 H.265）",
    },
}

PERFORMANCE_PROFILES: dict[str, dict] = {
    "quiet": {
        "label": "后台流畅",
        "hint": "仅占约 15% CPU 并降低进程优先级，导出时照常办公 / 看视频不卡顿",
        "nice": 15,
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

PRESETS: dict[str, dict] = {
    "small": {
        "label": "轻量分享",
        "factor": 0.56,
        "quality": 78,
        "hint": "画质 78（≈ RF 24）：体积最小，适合发群 / 传网盘。",
    },
    "balanced": {
        "label": "平台推荐",
        "factor": 1.0,
        "quality": 84,
        "hint": "画质 84（≈ RF 22）：1080p 官方推荐区间中位，平台二压前最稳。",
    },
    "high": {
        "label": "高画质",
        "factor": 1.67,
        "quality": 90,
        "hint": "画质 90（≈ RF 20）：保留更多纹理与暗部细节。",
    },
    "ultra": {
        "label": "母版收藏",
        "factor": 2.67,
        "quality": 96,
        "hint": "画质 96（≈ RF 17）：接近源画质的收藏 / 二创档。",
    },
}

# --------------------------------------------------------------------------- 码控（对标 HandBrake）

# 两态码控：`quality` = 恒定质量（CQ，体积随画面复杂度浮动）；
# `bitrate` = 平均码率（ABR，用来卡体积；复杂画面仍可临时冲高，不是 CBR）。
RATE_CONTROLS = ("quality", "bitrate")
DEFAULT_RATE_CONTROL = "quality"
# 统一画质刻度：0–100，**高 = 好**。内部再换算成各编码器的原生刻度。
QUALITY_RANGE = (0.0, 100.0)
DEFAULT_QUALITY = 84.0
# 平均码率（kbps）；0 = 未指定 → 回退到档位阶梯（旧算法，向后兼容）。
DEFAULT_BITRATE_KBPS = 0
BITRATE_RANGE_KBPS = (300, 100_000)

MODES = {"burn", "soft", "copy"}

# 基准码率（H.264 30fps，按等价 16:9 像素高度连续插值；1080p 推荐 9 Mbps，4K 30 Mbps）。
_BITRATE_LADDER = (
    (480, 2_400_000),
    (720, 5_000_000),
    (1080, 9_000_000),
    (1440, 16_000_000),
    (2160, 30_000_000),
)

# --------------------------------------------------------------------------- 字幕样式

# 组标/汉化组常见的本机字体。macOS 把 PingFang / 兰亭黑 / 圆体这类字体放在
# `/System/Library/AssetsV2/com_apple_MobileAsset_Font*` 下，目录名是随机 hash，
# 所以只能按文件名搜索，不能写死路径。
FONT_SEARCH_DIRS = (
    Path("/System/Library/Fonts"),
    Path("/System/Library/Fonts/Supplemental"),
    Path("/Library/Fonts"),
    Path.home() / "Library/Fonts",
)

WEIGHTS: dict[str, str] = {
    "regular": "常规",
    "medium": "中等",
    "bold": "粗体",
}


@dataclass(frozen=True, slots=True)
class FontFamily:
    key: str
    label: str
    hint: str
    files: tuple[str, ...]
    # 权重 -> (TTC 里的 family 名, style 名)。用名字而不是固定 index：
    # 不同 macOS 版本里 TTC 内的面顺序不保证一致。
    faces: dict[str, tuple[str, str]]


FONT_FAMILIES: tuple[FontFamily, ...] = (
    FontFamily(
        "pingfang",
        "苹方",
        "macOS 中文黑体，笔画干净；组标最通用的选择",
        ("PingFang.ttc",),
        {
            "regular": ("PingFang SC", "Regular"),
            "medium": ("PingFang SC", "Medium"),
            "bold": ("PingFang SC", "Semibold"),
        },
    ),
    FontFamily(
        "lantinghei",
        "兰亭黑",
        "方正兰亭黑风格，粗重有力，电影/番剧组标常用",
        ("Lantinghei.ttc",),
        {
            "regular": ("Lantinghei SC", "Demibold"),
            "medium": ("Lantinghei SC", "Demibold"),
            "bold": ("Lantinghei SC", "Heavy"),
        },
    ),
    FontFamily(
        "hiragino",
        "冬青黑",
        "Hiragino Sans GB，日系排版感强，W6 适合硬字幕",
        ("Hiragino Sans GB.ttc",),
        {
            "regular": ("Hiragino Sans GB", "W3"),
            "medium": ("Hiragino Sans GB", "W6"),
            "bold": ("Hiragino Sans GB", "W6"),
        },
    ),
    FontFamily(
        "heiti",
        "华文黑体",
        "经典 STHeiti，字形偏方，老番组标常见",
        ("STHeiti Medium.ttc", "STHEITI.ttf"),
        {
            "regular": ("Heiti SC", "Medium"),
            "medium": ("Heiti SC", "Medium"),
            "bold": ("Heiti SC", "Medium"),
        },
    ),
    FontFamily(
        "yuanti",
        "圆体",
        "圆润字形，适合轻喜剧、恋爱番",
        ("Yuanti.ttc",),
        {
            "regular": ("Yuanti SC", "Regular"),
            "medium": ("Yuanti SC", "Regular"),
            "bold": ("Yuanti SC", "Bold"),
        },
    ),
    FontFamily(
        "songti",
        "宋体",
        "衬线宋体，电影、正剧、旁白字幕用得多",
        ("Songti.ttc",),
        {
            "regular": ("Songti SC", "Regular"),
            "medium": ("Songti SC", "Regular"),
            "bold": ("Songti SC", "Bold"),
        },
    ),
    FontFamily(
        "biz-ud",
        "日式放送",
        "BIZ UDGothic，日本电视放送/字幕组常用的 UD 黑体",
        ("BIZ_UDGothic.ttc",),
        {
            "regular": ("BIZ UDGothic", "Regular"),
            "medium": ("BIZ UDGothic", "Regular"),
            "bold": ("BIZ UDGothic", "Bold"),
        },
    ),
    FontFamily(
        "tsukushi-maru",
        "筑紫丸黑",
        "Tsukushi B Round Gothic，圆黑字形，日式轻快风格",
        ("TsukushiBMaruGothic.ttc",),
        {
            "regular": ("Tsukushi B Round Gothic", "Regular"),
            "medium": ("Tsukushi B Round Gothic", "Bold"),
            "bold": ("Tsukushi B Round Gothic", "Bold"),
        },
    ),
)

_FONT_BY_KEY = {family.key: family for family in FONT_FAMILIES}

# 字号默认值：1080p 下约 58px（旧版 49px，用户反馈太细）。
FONT_BASE_RATIO = 0.054
# 描边宽度相对字号；旧版 0.055，现在默认更粗，接近组标观感。
OUTLINE_RATIO = 0.085
SHADOW_RATIO = 0.05

STYLE_RANGES = {
    "size": (0.7, 1.6),
    "outline": (0.0, 2.4),
    "margin": (1.0, 14.0),
    "secondary_scale": (0.55, 1.10),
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
        return style

    def validate(self) -> None:
        if self.font not in _FONT_BY_KEY:
            raise ExportError(f"未知字幕字体：{self.font}")
        if self.weight not in WEIGHTS:
            raise ExportError(f"未知字重：{self.weight}")
        if self.position not in ("bottom", "top"):
            raise ExportError(f"未知字幕位置：{self.position}")
        low, high = STYLE_RANGES["size"]
        if not (low <= float(self.size) <= high):
            raise ExportError(f"字号倍率必须在 {low}–{high} 之间")
        low, high = STYLE_RANGES["outline"]
        if not (low <= float(self.outline) <= high):
            raise ExportError(f"描边倍率必须在 {low}–{high} 之间")
        low, high = STYLE_RANGES["margin"]
        if not (low <= float(self.margin) <= high):
            raise ExportError(f"底边距离必须在 {low}–{high}% 之间")
        low, high = STYLE_RANGES["secondary_scale"]
        if not (low <= float(self.secondary_scale) <= high):
            raise ExportError(f"副行字号比例必须在 {low}–{high} 之间")
        for key in ("fill", "outline_color", "secondary_fill"):
            if not re.fullmatch(r"#[0-9a-fA-F]{6}", getattr(self, key)):
                raise ExportError(f"{key} 必须是 #RRGGBB 颜色")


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





class ExportError(RuntimeError):
    """可以直接展示给用户的导出失败。"""


@dataclass(slots=True)
class SourceInfo:
    width: int = 0
    height: int = 0
    duration: float = 0.0
    video_bitrate: int = 0
    audio_bitrate: int = 0
    video_codec: str = ""
    audio_codec: str = ""
    has_video: bool = False
    has_audio: bool = False
    size: int = 0
    container: str = ""
    # 显示矩阵旋转角（例如 iPhone 竖屏为 -90 / 90）；width/height 已经是转正后的真实显示尺寸。
    rotation: int = 0
    fps: float = 0.0
    pix_fmt: str = ""
    color_space: str = ""
    color_transfer: str = ""
    color_primaries: str = ""
    is_hdr: bool = False
    hdr_format: str = ""

    def to_dict(self) -> dict:
        return {
            "width": self.width,
            "height": self.height,
            "duration": self.duration,
            "video_bitrate": self.video_bitrate,
            "audio_bitrate": self.audio_bitrate,
            "video_codec": self.video_codec,
            "audio_codec": self.audio_codec,
            "has_video": self.has_video,
            "has_audio": self.has_audio,
            "size": self.size,
            "container": self.container,
            "rotation": self.rotation,
            "fps": self.fps,
            "pix_fmt": self.pix_fmt,
            "color_space": self.color_space,
            "color_transfer": self.color_transfer,
            "color_primaries": self.color_primaries,
            "is_hdr": self.is_hdr,
            "hdr_format": self.hdr_format,
        }


@dataclass(slots=True)
class ExportOptions:
    mode: str = "burn"
    track: str = "source"
    lang: str = ""
    resolution: str = "1080p"
    preset: str = "balanced"
    # 画幅比例（source / 9:16 / 16:9 / 3:4 / 4:5 / 1:1）与构图填充（cover / blur / pad）
    aspect: str = "source"
    fit_mode: str = "cover"
    # 编码格式（h264 / hevc）
    codec: str = "h264"
    # 码控（对标 HandBrake）：quality = 恒定质量（体积随画面浮动）；
    # bitrate = 平均码率（用码率卡体积，复杂画面仍可临时冲高，不是 CBR）。
    rate_control: str = DEFAULT_RATE_CONTROL
    # 统一画质刻度 0–100（高 = 好）；内部换算成 -crf（软编）/ -q:v（VideoToolbox）。
    quality: float = DEFAULT_QUALITY
    # 平均码率（kbps）；0 = 未指定 → 回退到 preset 阶梯（旧算法，向后兼容）。
    bitrate_kbps: int = DEFAULT_BITRATE_KBPS
    # 色彩空间（auto = HDR 自动转 Rec.709；bt709 = 强制 Rec.709；keep = 保持原色彩）
    color_space: str = "auto"
    # CPU / 资源占用档位（quiet / balanced / max；默认 balanced）
    performance: str = "balanced"
    burn_subtitles: bool = True
    export_srt: bool = True
    # 有标记时默认写入章节（导出页的开关走 setExportChapters，进统一历史）
    write_chapters: bool = True
    # 片段导出（0 / 0 = 全片）：只输出 [clip_start, clip_end] 这一段，字幕、软字幕轨、
    # 硬字幕精灵与 ffmetadata 章节都平移到片段坐标（见 core/clip_range.py）。
    clip_start: float = 0.0
    clip_end: float = 0.0
    # 文件名里的安全标签（章节标题 + 时间范围），避免覆盖整片成片。
    clip_label: str = ""
    # 多段导出（多选章节）：有序的原片窗口。为空时退回 [clip_start, clip_end]。
    # 相邻 / 间隔 ≤ 0.5s 的段在规划阶段归并成单段直切（**仅合并导出**；
    # split_by_chapter=True 时不归并，首尾相接的两章各出一个文件）。
    segments: list[ClipSegment] = field(default_factory=list)
    # 按章拆分为多个文件（仅当段数 ≥ 2 时生效）：逐段输出独立成片与字幕。
    split_by_chapter: bool = False
    style: SubtitleStyle = field(default_factory=default_style)

    def window(self, duration: float = 0.0) -> ClipWindow | None:
        """片段窗口；`None` = 全片。非法范围抛 :class:`ExportError`。"""
        if self.segments:
            # 多段模式不返回单一窗口：单段退化成窗口，多段由 segments() 消费。
            # 归并口径与 plans_segments() 一致：分章时不能归并，否则会返回一个
            # 「合并窗口」的假象（首尾相接的两章被并成一段）。
            merged = normalize_segments(self.segments, duration)
            if not self.split_by_chapter:
                merged = coalesce_adjacent_segments(merged)
            if len(merged) == 1:
                return ClipWindow(start=merged[0].start, end=merged[0].end)
            return None
        try:
            return clip_window(self.clip_start, self.clip_end, duration)
        except ValueError as exc:
            raise ExportError(str(exc)) from exc

    def plans_segments(self, duration: float = 0.0) -> list[ClipSegment]:
        """规划阶段的多段窗口。为空表示「全片 / 单段旧口径」。

        **相邻归并只服务「合并导出」**：`split_by_chapter=True` 时，首尾相接的两章
        也必须各出一个文件，所以跳过 `coalesce_adjacent_segments`，只做
        `normalize_segments` 的重叠合并。
        """
        if not self.segments:
            return []
        base = normalize_segments(self.segments, duration)
        if not self.split_by_chapter:
            base = coalesce_adjacent_segments(base)
        if len(base) < 2:
            # 只有一段：退回单段直切（不生成「1 个文件的批量」）。
            return []
        return base

    def validate(self) -> None:
        if self.mode not in MODES:
            raise ExportError(f"未知导出模式：{self.mode}")
        if self.track not in ("source", "target", "both"):
            raise ExportError(f"未知字幕轨：{self.track}")
        if self.resolution not in RESOLUTIONS:
            raise ExportError(f"未知分辨率：{self.resolution}")
        if self.preset not in PRESETS:
            raise ExportError(f"未知码率档位：{self.preset}")
        if self.aspect not in ASPECT_RATIOS:
            raise ExportError(f"未知画幅比例：{self.aspect}")
        if self.fit_mode not in FIT_MODES:
            raise ExportError(f"未知构图填充方式：{self.fit_mode}")
        if self.codec not in CODECS:
            raise ExportError(f"未知视频编码：{self.codec}")
        if self.rate_control not in RATE_CONTROLS:
            raise ExportError(f"未知码控方式：{self.rate_control}")
        low, high = QUALITY_RANGE
        try:
            quality = float(self.quality)
        except (TypeError, ValueError) as exc:
            raise ExportError("画质必须是 0–100 的数值") from exc
        if not (low <= quality <= high):
            raise ExportError(f"画质必须在 {int(low)}–{int(high)} 之间")
        if self.bitrate_kbps:
            low_kbps, high_kbps = BITRATE_RANGE_KBPS
            if not (low_kbps <= int(self.bitrate_kbps) <= high_kbps):
                raise ExportError(
                    f"平均码率必须在 {low_kbps}–{high_kbps} kbps 之间（留空则按档位自动）"
                )
        if self.color_space not in COLOR_SPACES:
            raise ExportError(f"未知色彩空间策略：{self.color_space}")
        if self.performance not in PERFORMANCE_PROFILES:
            raise ExportError(f"未知性能档位：{self.performance}")
        if self.segments:
            # 多段模式下 window() 只做归并，真正的合法性由归一化后是否还有段决定。
            if not normalize_segments(self.segments):
                raise ExportError("所选章节范围都太短或超出片尾，没有可导出的片段")
        else:
            self.window()
        self.style.validate()
        if self.track != "source" and not self.lang.strip():
            raise ExportError("导出译文时必须指定语种")


@dataclass(slots=True)
class ExportPlan:
    mode: str
    track: str
    lang: str
    width: int
    height: int
    video_bitrate: int
    audio_bitrate: int
    duration: float
    estimated_bytes: int
    estimated_seconds: float
    container: str
    suffix: str
    warnings: list[str] = field(default_factory=list)
    source: SourceInfo = field(default_factory=SourceInfo)
    style: dict = field(default_factory=dict)
    # 实际会写进容器的章节区间（已排序、已衔接/防重叠）
    chapters: list[dict] = field(default_factory=list)
    # 片段导出信息；全片时是空 dict。
    clip: dict = field(default_factory=dict)
    # 多段导出：规划后的物理段（已归并）与预期产物数（合并 = 1，拆章 = 段数）。
    segments: list[dict] = field(default_factory=list)
    output_count: int = 1
    # 用户开了「按章拆分」但后端判定只能出 1 个成片（段被归一化成一段）。
    # 这是**后端自己的判断**，不让前端拿 `output_count == 1` 去猜——切开关的瞬间
    # plan 还是上一次的，猜出来的结果会闪一条假警告。
    split_downgraded: bool = False
    # 实际会走的编码管线（供界面显示「硬件零拷贝 / 硬件加速 / 无损直切 / 多核加速」）。
    pipeline_hint: str = ""
    aspect: str = "source"
    fit_mode: str = "cover"
    codec: str = "h264"
    color_space: str = "auto"
    tonemap_hdr: bool = False
    performance: str = "balanced"
    aspect_changed: bool = False
    # 码控回显（界面据此决定显示「CQ 84」还是「8 Mbps」，以及是否敢给体积数字）。
    rate_control: str = DEFAULT_RATE_CONTROL
    quality: float = DEFAULT_QUALITY
    # 画质模式下体积由画面复杂度决定，`estimated_bytes == 0` 表示「未知」，
    # 想要数字必须走采样试编（`POST /api/export/estimate`）。
    bitrate_estimated: bool = False
    # 实际会传给编码器的原生刻度，供界面显示「≈ RF 22 · 硬编 CQ 61」。
    crf: float = 0.0
    vt_quality: int = 0
    # 文件名里的码控标签（cq84 / 8M）。
    rate_tag: str = ""

    def to_dict(self) -> dict:
        return {
            "mode": self.mode,
            "track": self.track,
            "lang": self.lang,
            "width": self.width,
            "height": self.height,
            "video_bitrate": self.video_bitrate,
            "audio_bitrate": self.audio_bitrate,
            "duration": self.duration,
            "estimated_bytes": self.estimated_bytes,
            "estimated_seconds": self.estimated_seconds,
            "container": self.container,
            "suffix": self.suffix,
            "warnings": self.warnings,
            "source": self.source.to_dict(),
            "style": self.style,
            "chapters": self.chapters,
            "clip": self.clip,
            "segments": self.segments,
            "output_count": self.output_count,
            "split_downgraded": self.split_downgraded,
            "pipeline_hint": self.pipeline_hint,
            "aspect": self.aspect,
            "fit_mode": self.fit_mode,
            "codec": self.codec,
            "color_space": self.color_space,
            "tonemap_hdr": self.tonemap_hdr,
            "performance": self.performance,
            "aspect_changed": self.aspect_changed,
            "rate_control": self.rate_control,
            "quality": self.quality,
            "bitrate_estimated": self.bitrate_estimated,
            "crf": self.crf,
            "vt_quality": self.vt_quality,
            "rate_tag": self.rate_tag,
        }


# --------------------------------------------------------------------------- 探测 / 规划


def extract_rotation(stream: dict) -> int:
    """从 ffprobe 视频流读取旋转角度（Display Matrix side_data 优先，其次 tags.rotate）。"""
    for item in stream.get("side_data_list") or []:
        if not isinstance(item, dict):
            continue
        raw = item.get("rotation")
        if raw is not None and str(raw).strip() != "":
            try:
                return int(round(float(raw)))
            except (TypeError, ValueError):
                pass
    tags = stream.get("tags") or {}
    if isinstance(tags, dict):
        raw_tag = tags.get("rotate")
        if raw_tag is not None and str(raw_tag).strip() != "":
            try:
                return int(round(float(raw_tag)))
            except (TypeError, ValueError):
                pass
    return 0


def display_dimensions(coded_w: int, coded_h: int, rotation: int) -> tuple[int, int]:
    """根据旋转矩阵计算人类观看时的真实显示宽高（±90° / ±270° 时宽高互换）。"""
    w = max(0, int(coded_w or 0))
    h = max(0, int(coded_h or 0))
    if abs(int(rotation or 0)) % 180 == 90:
        return h, w
    return w, h


def is_hdr_stream(
    color_transfer: str = "",
    color_primaries: str = "",
    color_space: str = "",
    pix_fmt: str = "",
) -> bool:
    """识别 HLG / PQ / BT.2020 等 HDR 视频流（iPhone 杜比视界/HLG、HDR10 均命中）。"""
    trc = str(color_transfer or "").strip().lower()
    pri = str(color_primaries or "").strip().lower()
    spc = str(color_space or "").strip().lower()
    if trc in {"arib-std-b67", "smpte2084", "smpte428"}:
        return True
    if pri == "bt2020" or spc.startswith("bt2020"):
        return True
    _ = pix_fmt
    return False


def hdr_format_label(color_transfer: str = "", color_primaries: str = "", color_space: str = "") -> str:
    """面向界面提示的 HDR 类型简称；SDR 返回空串。"""
    trc = str(color_transfer or "").strip().lower()
    if trc == "arib-std-b67":
        return "HLG"
    if trc == "smpte2084":
        return "PQ / HDR10"
    if is_hdr_stream(color_transfer, color_primaries, color_space):
        return "BT.2020 HDR"
    return ""


def _parse_fps(raw: object) -> float:
    text = str(raw or "").strip()
    if not text:
        return 0.0
    try:
        if "/" in text:
            num, den = text.split("/", 1)
            val = float(num) / float(den) if float(den) else 0.0
        else:
            val = float(text)
    except (TypeError, ValueError, ZeroDivisionError):
        return 0.0
    if not (1.0 <= val <= 240.0):
        return 0.0
    return round(val, 4)


def probe_source(path: Path) -> SourceInfo:
    import json

    path = Path(path)
    try:
        proc = run_command(
            [
                ffprobe_bin(),
                "-v", "error",
                "-show_entries",
                "format=duration,bit_rate,size,format_name:"
                "stream=codec_type,codec_name,width,height,bit_rate,avg_frame_rate,r_frame_rate,"
                "pix_fmt,color_space,color_transfer,color_primaries:"
                "stream_tags=rotate:stream_side_data=rotation",
                "-of", "json",
                str(path),
            ],
            timeout=30,
        )
    except FileNotFoundError as exc:
        raise ExportError("找不到 ffprobe，请先安装 ffmpeg。") from exc
    except CommandTimeout as exc:
        raise ExportError("ffprobe 超时，文件可能损坏。") from exc
    except OSError as exc:
        raise ExportError(f"无法执行 ffprobe：{exc}") from exc
    try:
        data = json.loads(proc.stdout or "{}")
    except ValueError:
        data = {}
    fmt = data.get("format") or {}
    info = SourceInfo()
    info.container = str(fmt.get("format_name") or "")
    try:
        info.duration = max(0.0, float(fmt.get("duration") or 0.0))
        info.size = int(fmt.get("size") or path.stat().st_size)
        info.video_bitrate = int(fmt.get("bit_rate") or 0)
    except (TypeError, ValueError, OSError):
        pass
    for stream in data.get("streams") or []:
        kind = stream.get("codec_type")
        if kind == "video" and not info.has_video:
            info.has_video = True
            info.video_codec = str(stream.get("codec_name") or "")
            info.rotation = extract_rotation(stream)
            info.fps = _parse_fps(stream.get("avg_frame_rate")) or _parse_fps(stream.get("r_frame_rate"))
            info.pix_fmt = str(stream.get("pix_fmt") or "")
            info.color_space = str(stream.get("color_space") or "")
            info.color_transfer = str(stream.get("color_transfer") or "")
            info.color_primaries = str(stream.get("color_primaries") or "")
            info.is_hdr = is_hdr_stream(
                info.color_transfer, info.color_primaries, info.color_space, info.pix_fmt
            )
            info.hdr_format = hdr_format_label(
                info.color_transfer, info.color_primaries, info.color_space
            )
            try:
                raw_w = int(stream.get("width") or 0)
                raw_h = int(stream.get("height") or 0)
                info.width, info.height = display_dimensions(raw_w, raw_h, info.rotation)
                stream_rate = int(stream.get("bit_rate") or 0)
                if stream_rate > 0:
                    info.video_bitrate = stream_rate
            except (TypeError, ValueError):
                pass
        elif kind == "audio" and not info.has_audio:
            info.has_audio = True
            info.audio_codec = str(stream.get("codec_name") or "")
            try:
                info.audio_bitrate = int(stream.get("bit_rate") or 0)
            except (TypeError, ValueError):
                pass
    return info


def _even(value: int) -> int:
    return max(2, int(value) // 2 * 2)


def _ratios_close(w1: int, h1: int, w2: int, h2: int) -> bool:
    if w1 <= 0 or h1 <= 0 or w2 <= 0 or h2 <= 0:
        return True
    r1 = w1 / h1
    r2 = w2 / h2
    return abs(r1 - r2) / max(r1, r2) < 0.015


def compute_target_dimensions(
    src_w: int,
    src_h: int,
    resolution: str,
    aspect: str = "source",
) -> tuple[int, int, bool, bool]:
    """计算目标偶数宽高 `(width, height, aspect_changed, clamped_to_source)`。

    分辨率一律按**短边**定档（横屏 1080p = 1920×1080，竖屏 9:16 1080p = 1080×1920），
    且当源片短边低于目标档位时不作无意义放大。
    """
    src_w = max(2, int(src_w))
    src_h = max(2, int(src_h))
    src_short = min(src_w, src_h)
    target_short = RESOLUTIONS.get(resolution, 1080)
    clamped = resolution != "source" and target_short > src_short
    spec = ASPECT_RATIOS.get(aspect) or ASPECT_RATIOS["source"]
    ratio = spec["ratio"]

    if ratio is None:
        if resolution == "source" or target_short <= 0 or target_short >= src_short:
            return _even(src_w), _even(src_h), False, clamped
        eff_short = target_short
        if src_w >= src_h:
            height = _even(eff_short)
            width = _even(round(src_w * height / max(1, src_h)))
        else:
            width = _even(eff_short)
            height = _even(round(src_h * width / max(1, src_w)))
        return width, height, False, False

    rw, rh = ratio
    eff_short = src_short if (resolution == "source" or target_short <= 0) else min(target_short, src_short)
    if rw <= rh:
        width = _even(eff_short)
        height = _even(round(width * rh / rw))
    else:
        height = _even(eff_short)
        width = _even(round(height * rw / rh))
    aspect_changed = not _ratios_close(src_w, src_h, width, height)
    return width, height, aspect_changed, clamped


def _base_bitrate_for_pixels(width: int, height: int) -> int:
    """按等价 16:9 像素高度连续插值基准码率（竖屏 1080×1920 与横屏 1920×1080 同档）。"""
    eq_h = math.sqrt(max(1, int(width) * int(height)) * 9.0 / 16.0)
    if eq_h <= _BITRATE_LADDER[0][0]:
        return _BITRATE_LADDER[0][1]
    for idx in range(1, len(_BITRATE_LADDER)):
        h0, b0 = _BITRATE_LADDER[idx - 1]
        h1, b1 = _BITRATE_LADDER[idx]
        if eq_h <= h1:
            t = (eq_h - h0) / max(1.0, h1 - h0)
            return int(round(b0 + (b1 - b0) * t))
    return _BITRATE_LADDER[-1][1]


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
    factor = float(PRESETS[preset]["factor"])
    base = _base_bitrate_for_pixels(width, height)
    fps_mul = 1.65 if fps > 90.0 else (1.35 if fps > 45.0 else 1.0)
    codec_mul = 0.72 if codec == "hevc" else 1.0
    target = int(round(base * factor * fps_mul * codec_mul))
    if source_bitrate > 0:
        # 源片是高效 HEVC/AV1 转 H.264 时，同画质通常需要略高码率，放宽上限避免压糊
        transcode_boost = 1.35 if (codec == "h264" and source_codec in {"hevc", "av1", "vp9"}) else 1.0
        cap_factor = (1.35 if preset in ("high", "ultra") else 1.15) * transcode_boost
        target = min(target, int(source_bitrate * cap_factor))
    return max(300_000, target)


def quality_to_crf(quality: float) -> float:
    """统一画质刻度 0–100（高 = 好）→ x264 / x265 的 ``-crf``（0–51，低 = 好）。

    一条直线：``rf = 51 - 0.35 * q``。三个锚点来自官方推荐区间而不是拍脑袋：

    - ``q=84 → RF 21.6``：1080p 推荐 20–24 的中位（HandBrake 官方文档）；
    - ``q=78 → RF 23.7`` / ``q=90 → RF 19.5``：轻量与高画质；
    - ``q=96 → RF 17.4``：母版收藏；``q=100 → RF 16`` 已是「几乎无损」那侧。

    刻度是对数的（RF 每 ±6，码率约翻倍），所以直线映射在常用区间里足够均匀；
    真要看原始刻度，界面会把换算后的 RF 一起显示出来。
    """
    low, high = QUALITY_RANGE
    q = max(low, min(high, float(quality)))
    return round(max(0.0, min(51.0, 51.0 - 0.35 * q)), 1)


def quality_to_vt_q(codec: str, quality: float) -> int:
    """统一画质刻度 → Apple VideoToolbox 的 ``-q:v``（0–100，**高 = 好**，方向相反）。

    两套刻度**不可互换**（HandBrake 明确：x264 RF 25 ≠ x265 RF 25 ≠ VT 25），
    这里按本机 2026-12-10 实测点做线性换算，锚点（同素材 1080p59.94 / 12s）：

    - ``h264_videotoolbox``：q55 3.24 / **q60 4.33** / q65 5.74 / q70 9.61 Mbps
      —— q60 正好等于 ``libx264 -crf 22`` 的 4.30 Mbps；
    - ``hevc_videotoolbox``：q40 0.94 / q50 1.41 / **q60 2.67** / q70 6.23 Mbps
      —— q60 落在 ``libx265 -crf 22``（2.39）与 ``-crf 20``（3.57）之间。

    所以两条线的斜率分别是 2.6 / 2.9 个 q 点每 RF。换素材会偏一点，但方向与
    量级是对的；真要逐帧对拍就切回软编看 RF。
    """
    rf = quality_to_crf(quality)
    if codec == "hevc":
        value = 60.0 + (21.4 - rf) * 2.9
    else:
        value = 60.0 + (22.0 - rf) * 2.6
    return int(round(max(1.0, min(100.0, value))))


def rate_tag(options: "ExportOptions", bitrate: int = 0) -> str:
    """文件名里的码控标签：``cq84`` / ``8M``；仅封装沿用旧档位名（画质无意义）。"""
    if options.mode == "copy":
        return options.preset
    if options.rate_control == "quality":
        return f"cq{int(round(options.quality))}"
    kbps = options.bitrate_kbps or int(round(bitrate / 1000))
    if kbps <= 0:
        return options.preset
    # 8000 → 8M、8500 → 8.5M：文件名里带小数点是安全的（不参与扩展名解析）。
    text = f"{kbps / 1000:.1f}".rstrip("0").rstrip(".")
    return f"{text}M"


def performance_budget(profile: str) -> tuple[int, int]:
    """返回 `(threads, nice_level)`；`threads == 0` 表示 FFmpeg 自动全核。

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

    same_ratio = _ratios_close(src_w, src_h, dst_w, dst_h)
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
        bw = _even(max(120, dst_w // 4))
        bh = _even(max(120, dst_h // 4))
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


# 可以原样塞进 MP4 的音频编码：已经是这些就不必再解码重编一遍。
_COPYABLE_AUDIO = {"aac", "mp3", "ac3", "eac3", "alac"}


def source_audio_copyable(info: "SourceInfo") -> bool:
    """源音轨能否 `-c:a copy` 直通（AAC 等 MP4 兼容编码、且有音轨）。"""
    if not info.has_audio:
        return False
    codec = str(info.audio_codec or "").strip().lower()
    return codec in _COPYABLE_AUDIO


def _pipeline_hint(options: "ExportOptions", *, same_size: bool) -> str:
    """规划阶段能给出的管线提示：界面用它显示「硬件零拷贝 / 硬件加速 / 无损直切」。"""
    if options.mode == "copy":
        return "无损直切"
    if platform.system() == "Darwin" and options.mode == "soft" and same_size:
        # soft 同尺寸在 macOS 走 videotoolbox_vld 零拷贝（见 run_export）。
        return "硬件零拷贝"
    if platform.system() == "Darwin":
        return "硬件加速"
    return "软件编码"


def _copy_container(source: SourceInfo) -> tuple[str, str]:
    """不重编码时的容器：优先 MP4，编解码组合不兼容才退回 MKV。"""
    video_ok = source.video_codec in {"h264", "hevc", "av1"}
    audio_ok = (not source.has_audio) or source.audio_codec in {
        "aac", "mp3", "ac3", "eac3", "alac",
    }
    if video_ok and audio_ok:
        return "mp4", ".mp4"
    return "mkv", ".mkv"


def plan_export(
    source: SourceInfo,
    options: ExportOptions,
    chapter_marks: list[ChapterMark] | None = None,
) -> ExportPlan:
    options.validate()
    marks = list(chapter_marks or [])
    window = options.window(source.duration)
    # 多段（多选章节）：归并后的物理段。单段 / 全片时为空列表，走原有单段口径。
    seg_list = options.plans_segments(source.duration)
    # 片段导出：时间轴长度、章节、码率估算都按这一段的时长来算。
    timeline = (
        sum(seg.duration for seg in seg_list)
        if seg_list
        else (window.duration if window is not None else source.duration)
    )
    if seg_list:
        clip_marks = shift_chapters_for_segments(marks, seg_list)
    elif window is not None:
        clip_marks = shift_chapters_to_clip(marks, window.start, window.end)
    else:
        clip_marks = marks
    if seg_list:
        clip_info = {
            "start": round(seg_list[0].start, 3),
            "end": round(seg_list[-1].end, 3),
            "duration": round(timeline, 3),
            "label": options.clip_label or segments_tag(seg_list),
            "segments": len(seg_list),
        }
    else:
        clip_info = (
            {
                "start": round(window.start, 3),
                "end": round(window.end, 3),
                "duration": round(window.duration, 3),
                "label": options.clip_label or clip_tag(window.start, window.end),
            }
            if window is not None
            else {}
        )
    seg_payload = [seg.to_dict() for seg in seg_list]
    # 分章不归并（见 plans_segments），产物数 = 段数；合并导出恒为 1。
    output_count = len(seg_list) if (seg_list and options.split_by_chapter) else 1
    # 用户开了分章、也确实选了段，但归一化后只剩一段：产物只能 1 个。
    # 前端据此给一条明确提示，而不是照旧写「N 个文件」。
    split_downgraded = bool(options.split_by_chapter and options.segments and not seg_list)
    # 章节在规划里就要算好：导出页要显示「写入后是这几段」，编码阶段不再改口径。
    chapters = (
        [chapter.to_dict() for chapter in layout_chapters(clip_marks, timeline)]
        if (options.write_chapters and marks)
        else []
    )
    if not source.has_video or source.width <= 0 or source.height <= 0:
        raise ExportError("当前媒体没有可导出的视频画面（纯音频文件请直接导出字幕）")
    if options.mode == "burn":
        if not _pillow_available():
            raise ExportError(
                "当前内核缺少 Pillow，无法烧录硬字幕；请改用「软字幕 MP4 / 仅封装」，"
                "或重新安装 requirements.txt 依赖。"
            )
        _ensure_style_font(options.style)

    warnings: list[str] = []
    if seg_list:
        warnings.append(
            f"多章节导出：共 {len(seg_list)} 段 / {_clock_text(timeline)}，"
            "字幕与章节已按拼接后的时间轴重排到 0 起。"
        )
        if options.split_by_chapter:
            warnings.append(f"按章拆分：将输出 {len(seg_list)} 个独立成片，每章字幕单独归零。")
        elif options.mode == "copy":
            warnings.append(
                "跨章拼接且仅封装：逐段按关键帧切片后无损拼接，接缝处可能有几秒偏差；"
                "要精确到帧请改用「烧录硬字幕」或「软字幕 MP4」。"
            )
    elif window is not None:
        warnings.append(
            f"片段导出：只输出 {_clock_text(window.start)} → {_clock_text(window.end)}"
            f"（{window.duration:.1f}s），字幕与章节已平移到 0 起。"
        )
    if options.mode == "copy":
        container, ext = _copy_container(source)
        height = _even(source.height)
        width = _even(source.width)
        video_bitrate = source.video_bitrate or max(
            1, int(source.size * 8 / max(0.001, source.duration))
        )
        audio_bitrate = source.audio_bitrate or 0
        ratio = (timeline / source.duration) if source.duration > 0 else 1.0
        estimated = int(source.size * max(0.01, ratio) * 1.01)
        if container == "mkv":
            warnings.append("源编码组合不适合 MP4，输出 MKV；画质无损，但 QuickTime 可能打不开。")
        warnings.append("仅封装不重编码：视频/音频原样复制，几秒完成，体积与源接近。")
        if options.aspect != "source":
            warnings.append("仅封装不重编码：所选画幅比例不会生效，需更改画幅请选「烧录硬字幕」或「软字幕」。")
        if window is not None:
            warnings.append(
                "仅封装按关键帧切片：起点会对齐到最近的关键帧，首尾可能多出或短路几秒；"
                "要精确到帧请改用「烧录硬字幕」或「软字幕 MP4」重编码。"
            )
        return ExportPlan(
            mode=options.mode,
            track=options.track,
            lang=options.lang,
            width=width,
            height=height,
            video_bitrate=video_bitrate,
            audio_bitrate=audio_bitrate,
            duration=timeline,
            estimated_bytes=estimated,
            estimated_seconds=max(2.0, min(45.0, timeline * 0.01)),
            container=container,
            suffix=ext,
            warnings=warnings,
            source=source,
            chapters=chapters,
            clip=clip_info,
            segments=seg_payload,
            output_count=output_count,
            split_downgraded=split_downgraded,
            pipeline_hint="无损直切" if (window is not None or seg_list) else "无损复制",
            aspect="source",
            fit_mode=options.fit_mode,
            codec=source.video_codec or options.codec,
            color_space="keep",
            tonemap_hdr=False,
            performance=options.performance,
            aspect_changed=False,
            # 仅封装不重编码：画质 / 码率都无从谈起，标签沿用旧档位名以便识别历史产物。
            rate_control=options.rate_control,
            quality=options.quality,
            rate_tag=options.preset,
        )

    width, height, aspect_changed, clamped = compute_target_dimensions(
        source.width, source.height, options.resolution, options.aspect
    )
    tonemap_hdr = bool(source.is_hdr and options.color_space in {"auto", "bt709"})

    quality_mode = options.rate_control == "quality"
    if quality_mode:
        # CQ：码率不是输入，体积由画面复杂度决定。给 0 而不是编一个数 ——
        # 界面据此显示「体积随画面浮动」，想要数字就走采样试编（/api/export/estimate）。
        video_bitrate = 0
    else:
        video_bitrate = (
            int(options.bitrate_kbps) * 1000
            if options.bitrate_kbps > 0
            else compute_video_bitrate(
                width,
                height,
                options.preset,
                codec=options.codec,
                fps=source.fps,
                source_bitrate=source.video_bitrate,
                source_codec=source.video_codec,
            )
        )
    short_side = min(width, height)
    audio_bitrate = (192_000 if short_side >= 720 else 128_000) if source.has_audio else 0
    if not source.has_audio:
        warnings.append("源文件没有音轨，成片将没有声音。")
    if timeline > 0 and not quality_mode:
        estimated = int((video_bitrate + audio_bitrate) * timeline / 8 * 1.01)
    else:
        estimated = 0

    estimated_seconds = max(2.0, timeline / max(0.4, estimate_speed_x(source, options, plan_size=(width, height)))) if timeline else 0.0
    pipeline_hint = _pipeline_hint(options, same_size=not aspect_changed and not tonemap_hdr)

    if source.is_hdr and options.color_space == "keep" and options.codec == "h264":
        warnings.append("HDR 原片保持原色彩且使用 8-bit H.264 可能在部分平台偏色；建议开启「转 Rec.709 (SDR)」或改用 H.265。")
    if (
        not quality_mode
        and source.video_bitrate > 0
        and video_bitrate < source.video_bitrate * 0.55
        and options.codec == source.video_codec
    ):
        warnings.append("目标码率明显低于源文件，暗部/纹理会有可见损失；在意画质就调高码率或改用画质优先。")
    if clamped:
        warnings.append("源分辨率低于目标值，已按源短边尺寸输出，不做无意义放大。")

    container = "mp4"
    ext = ".mp4"
    return ExportPlan(
        mode=options.mode,
        track=options.track,
        lang=options.lang,
        width=width,
        height=height,
        video_bitrate=video_bitrate,
        audio_bitrate=audio_bitrate,
        duration=timeline,
        estimated_bytes=estimated,
        estimated_seconds=estimated_seconds,
        container=container,
        suffix=ext,
        warnings=warnings,
        source=source,
        chapters=chapters,
        clip=clip_info,
        segments=seg_payload,
        output_count=output_count,
        split_downgraded=split_downgraded,
        pipeline_hint=pipeline_hint,
        aspect=options.aspect,
        fit_mode=options.fit_mode,
        codec=options.codec,
        color_space=options.color_space,
        tonemap_hdr=tonemap_hdr,
        performance=options.performance,
        aspect_changed=aspect_changed,
        rate_control=options.rate_control,
        quality=options.quality,
        bitrate_estimated=quality_mode,
        crf=quality_to_crf(options.quality) if quality_mode else 0.0,
        vt_quality=quality_to_vt_q(options.codec, options.quality) if quality_mode else 0,
        rate_tag=rate_tag(options, video_bitrate),
    )


ESTIMATE_SAMPLES = 3
ESTIMATE_SAMPLE_SECONDS = 6.0


def estimate_output_size(
    media_path: Path,
    source: SourceInfo,
    options: ExportOptions,
    plan: ExportPlan,
    *,
    timeout: float = 240.0,
) -> dict:
    """采样试编外推成片体积（恒定质量下唯一诚实的估算方式）。

    恒定质量没有公式可算：同样长度，颗粒重的源可以是静态对话源的 1.6 倍。
    所以取 3 段各 6 秒（片长的 15% / 50% / 85% 处），用**最终编码参数**真编一遍，
    再按「样本字节 / 样本秒数 × 全片秒数」外推。1080p 大约 2–4 秒。

    返回 ``{"bytes", "sampled_seconds", "method"}``；`method` 为 ``sample``
    （采样）或 ``bitrate``（ABR 本来就能算准，直接给公式值）。
    """
    timeline = float(plan.duration or 0.0)
    if options.rate_control != "quality" or timeline <= 0:
        return {
            "bytes": int(plan.estimated_bytes),
            "sampled_seconds": 0.0,
            "method": "bitrate",
        }

    sample_len = max(2.0, min(ESTIMATE_SAMPLE_SECONDS, timeline / 4.0))
    # 片段导出时只在被导出的窗口里采样，别把没导的部分算进来。
    window = plan.clip if plan.clip and not plan.segments else {}
    span_start = float(window.get("start") or 0.0)
    span = float(window.get("duration") or timeline)
    source_limit = float(source.duration or 0.0) or span
    keep_10bit_hdr = bool(
        source.is_hdr and not plan.tonemap_hdr and options.codec == "hevc" and options.mode == "soft"
    )
    variants = _encoder_args(
        0,
        codec=options.codec,
        tag_bt709=bool(plan.tonemap_hdr or not source.is_hdr),
        keep_10bit_hdr=keep_10bit_hdr,
        performance=options.performance,
        rate_control="quality",
        quality=options.quality,
    )
    filter_complex = compose_video_filter(
        "0:v",
        "v",
        src_w=source.width,
        src_h=source.height,
        dst_w=plan.width,
        dst_h=plan.height,
        fit_mode=options.fit_mode,
        tonemap_hdr=plan.tonemap_hdr,
        ensure_yuv420p=not keep_10bit_hdr,
    )
    total_bytes = 0
    total_seconds = 0.0
    with tempfile.TemporaryDirectory(prefix="kikusub-estimate-") as tmp:
        for index in range(ESTIMATE_SAMPLES):
            fraction = (index + 0.5) / ESTIMATE_SAMPLES
            start = span_start + max(0.0, span * fraction - sample_len / 2.0)
            start = max(0.0, min(start, max(0.0, min(source_limit, span_start + span) - sample_len)))
            target = Path(tmp) / f"sample{index}.mp4"
            if target.exists():
                target.unlink()
            ok = False
            for encoder in variants:
                cmd = [
                    ffmpeg_bin(), "-y", "-nostdin", "-hide_banner", "-loglevel", "error",
                    "-ss", f"{start:.3f}", "-t", f"{sample_len:.3f}",
                    "-i", str(media_path),
                    "-filter_complex", filter_complex,
                    "-map", "[v]", "-an",
                    *encoder,
                    str(target),
                ]
                try:
                    proc = run_command(cmd, timeout=timeout)
                except Exception:  # noqa: BLE001 - 试编失败就换下一个编码器
                    continue
                if proc.returncode == 0 and target.is_file() and target.stat().st_size > 1024:
                    total_bytes += target.stat().st_size
                    total_seconds += sample_len
                    ok = True
                    break
            if not ok:
                # 一段都编不出来就别编了：让界面退回「未知」，不要给假数字。
                return {"bytes": 0, "sampled_seconds": 0.0, "method": "failed"}
    if total_seconds <= 0:
        return {"bytes": 0, "sampled_seconds": 0.0, "method": "failed"}
    video_bytes = int(total_bytes / total_seconds * timeline)
    audio_bytes = int(plan.audio_bitrate * timeline / 8) if plan.audio_bitrate else 0
    return {
        "bytes": int((video_bytes + audio_bytes) * 1.01),
        "sampled_seconds": round(total_seconds, 1),
        "method": "sample",
    }


def _baseline_speed_x(mode: str, codec: str, performance: str) -> float:
    """本机实测基准倍速（M4 Pro / FFmpeg 9.0.2，1080p 同尺寸 SDR）。

    这些数字来自 `tools/eval/bench_export.py` 的复跑结果，不是拍脑袋：改编码参数
    之后必须重新跑基准并同步这里的表，否则「预计 32 分钟、实测 7 分钟」会再回来。
    """
    # 键 = (mode, codec)；值 = [quiet, balanced, max]
    table = {
        ("soft", "h264"): (6.0, 7.4, 15.0),
        ("soft", "hevc"): (6.2, 6.9, 11.5),
        ("burn", "h264"): (7.3, 6.5, 13.3),
        ("burn", "hevc"): (6.9, 7.0, 11.5),
        ("copy", "h264"): (200.0, 200.0, 200.0),
        ("copy", "hevc"): (200.0, 200.0, 200.0),
    }
    row = table.get((mode, codec), (5.0, 5.0, 5.0))
    index = {"quiet": 0, "balanced": 1, "max": 2}.get(performance, 1)
    return row[index]


def estimate_speed_x(info: "SourceInfo", options: "ExportOptions", *, plan_size: tuple[int, int]) -> float:
    """估算实际倍速（× 片长），按模式 / 编码 / 分辨率 / HDR 逐层打折。"""
    speed = _baseline_speed_x(options.mode, options.codec, options.performance)
    width, height = plan_size
    short_side = min(width, height) if width > 0 else 1080
    if short_side >= 2000:
        speed *= 0.55
    elif short_side >= 1400:
        speed *= 0.78
    elif short_side <= 500:
        speed *= 1.35
    elif short_side <= 740:
        speed *= 1.15
    if info.is_hdr and options.color_space in {"auto", "bt709"} and options.mode != "copy":
        speed *= 0.8
    if options.mode == "copy":
        speed = 200.0
    return max(0.4, speed)


def _clock_text(seconds: float) -> str:
    total = max(0.0, float(seconds))
    return f"{int(total // 3600):d}:{int(total % 3600 // 60):02d}:{total % 60:05.2f}"


# --------------------------------------------------------------------------- 字体 / 字幕精灵


def _pillow_available() -> bool:
    try:
        import PIL  # noqa: F401

        return True
    except Exception:
        return False


_FONT_FILE_CACHE: dict[tuple[str, ...], str | None] = {}
_FONT_DIR_CACHE: list[Path] | None = None


def _font_dirs() -> list[Path]:
    """字体可能出现的目录：系统字体目录 + AssetsV2 的 Font* 资产目录。"""
    global _FONT_DIR_CACHE
    if _FONT_DIR_CACHE is None:
        dirs = [path for path in FONT_SEARCH_DIRS if path.is_dir()]
        assets = Path("/System/Library/AssetsV2")
        if assets.is_dir():
            try:
                dirs.extend(
                    sorted(path for path in assets.glob("com_apple_MobileAsset_Font*/*/AssetData") if path.is_dir())
                )
            except OSError:
                pass
        _FONT_DIR_CACHE = dirs
    return _FONT_DIR_CACHE


def _find_font_file(files: tuple[str, ...]) -> str | None:
    cached = _FONT_FILE_CACHE.get(files)
    if cached is not None or files in _FONT_FILE_CACHE:
        return cached
    found: str | None = None
    for folder in _font_dirs():
        for name in files:
            candidate = folder / name
            if candidate.is_file():
                found = str(candidate)
                break
        if found:
            break
    _FONT_FILE_CACHE[files] = found
    return found


@lru_cache(maxsize=64)
def _face_index(path: str, face_family: str, face_style: str) -> int:
    """在 TTC 里按名字找到对应字重；找不到就退回第 0 个面。"""
    from PIL import ImageFont

    for index in range(0, 24):
        try:
            probe = ImageFont.truetype(path, 12, index=index)
        except OSError:
            break
        if tuple(probe.getname()) == (face_family, face_style):
            return index
    return 0


@lru_cache(maxsize=256)
def _resolve_face(family_key: str, weight: str) -> tuple[str, str, int]:
    """返回 ``(文件路径, family 名, TTC index)``；任何不可用时抛可读错误。"""
    order = [family_key] + [f.key for f in FONT_FAMILIES if f.key != family_key]
    for key in order:
        family = _FONT_BY_KEY.get(key)
        if family is None:
            continue
        path = _find_font_file(family.files)
        if not path:
            continue
        wanted = weight if weight in family.faces else "regular"
        face_family, face_style = family.faces[wanted]
        return path, face_family, _face_index(path, face_family, face_style)
    tried = " / ".join(name for family in FONT_FAMILIES for name in family.files)
    raise ExportError(
        f"找不到可用的中文字体（已尝试 {tried}）。烧录硬字幕需要系统字体；"
        "可改用「软字幕封装」，或在预览里换一个字体。"
    )


def _load_font(family_key: str, weight: str, size: int):
    from PIL import ImageFont

    path, _, index = _resolve_face(family_key, weight)
    try:
        return ImageFont.truetype(path, size=size, index=index)
    except OSError:
        return ImageFont.truetype(path, size=size)


def _ensure_style_font(style: SubtitleStyle) -> None:
    style.validate()
    _resolve_face(style.font, style.weight)


def font_status() -> tuple[bool, str]:
    """给设置页/导出面板判断「这台机器能不能烧硬字幕」。"""
    if not _pillow_available():
        return False, "当前内核缺少 Pillow，无法烧录硬字幕"
    try:
        _resolve_face("pingfang", "bold")
    except ExportError as exc:
        return False, str(exc)
    return True, ""


def font_catalog() -> list[dict]:
    """可选的字体列表（含本机是否可用）。"""
    items: list[dict] = []
    for family in FONT_FAMILIES:
        available = _find_font_file(family.files) is not None
        items.append(
            {
                "key": family.key,
                "label": family.label,
                "hint": family.hint,
                "available": available,
                "weights": [{"key": key, "label": label} for key, label in WEIGHTS.items()],
            }
        )
    return items

def _wrap_line(text: str, font, max_width: float) -> list[str]:
    """按字符宽度折行；优先在空格/标点处断，找不到就硬断。

    **行首不留空白**（2026-11-27 修复）：译文里的「换气停顿」是双全角空格
    `\\u3000\\u3000`，而 `\\u3000` 本身也在断点集合里。折行点正好落在两个全角空格
    之间时，下一行的 `current` 会以空格开头；只 `rstrip()` 是去不掉行首空格的，
    于是第二行比第一行缩进两个全角（观众看到的是「上一行顶格、下一行缩进」的歪斜）。
    这里对每一行统一 `lstrip(" \\u3000")`：行首空白在字幕里没有任何语义。

    注意：只去**行首**空白。行内的双全角空格必须原样保留——它是用户要的视觉间隔，
    压成一个半角就等于「点了没效果」（`tests/test_subtitle_spacing.py` 守着）。
    """
    text = str(text or "").strip()
    if not text:
        return []
    if font.getlength(text) <= max_width:
        return [text]
    lines: list[str] = []
    current = ""
    break_chars = set("，。、！？；：,.!?;: 　）】」』")
    for char in text:
        candidate = current + char
        if current and font.getlength(candidate) > max_width:
            # 回退到最近的空格/标点，避免把句子切得太碎
            cut = -1
            for idx in range(len(current) - 1, max(0, len(current) - 8) - 1, -1):
                if current[idx] in break_chars:
                    cut = idx + 1
                    break
            if cut > 0:
                head = current[:cut].rstrip()
                if head:
                    lines.append(head)
                current = current[cut:].lstrip() + char
            else:
                head = current.rstrip()
                if head:
                    lines.append(head)
                current = char
        else:
            current = candidate
    if current:
        tail = current.rstrip()
        if tail:
            lines.append(tail)
    # 折行点落在空白上时，下一行可能以空串开头后又被后续字符填满 —— 统一收掉行首空白。
    return [line.lstrip(" \u3000") for line in lines if line.lstrip(" \u3000")]


def _fit_lines(
    text: str,
    base_size: int,
    max_width: float,
    max_lines: int,
    *,
    family: str,
    weight: str,
):
    """从基准字号往下试，直到折行数不超过 max_lines；返回 (font, lines)。"""
    size = base_size
    floor = max(12, int(base_size * 0.62))
    last = None
    while size >= floor:
        font = _load_font(family, weight, size)
        lines: list[str] = []
        for paragraph in str(text or "").split("\n"):
            lines.extend(_wrap_line(paragraph, font, max_width))
        if len(lines) <= max_lines:
            return font, lines
        last = (font, lines)
        size -= 1
    font, lines = last or (_load_font(family, weight, floor), [str(text or "")])
    if len(lines) > max_lines:
        lines = lines[:max_lines]
        lines[-1] = lines[-1].rstrip("，。、") + "…"
    return font, lines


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
    line_gap = max(2, int(round(font_px * 0.14)))
    # 行高按 1.16 倍字号估；再加描边和阴影的外扩，避免最下面一行被裁。
    text_h = int(round(font_px * 1.16)) * lines + line_gap * (lines - 1)
    padding = outline_px * 2 + shadow_px * 2 + int(round(font_px * 0.18))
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

    ``bilingual=True`` 时优先按 ``BILINGUAL_SEP``（兼容 ``\\n``）拆出上行原文与
    下行译文：原文按 ``secondary_scale`` / ``secondary_fill`` 绘制，译文按主样式绘制。
    """
    from PIL import Image, ImageDraw, ImageFilter

    text = str(text or "").strip()
    layer = Image.new("RGBA", (out_w, metrics.block_h), (0, 0, 0, 0))
    if not text:
        return layer

    if bilingual:
        resolved = resolve_bilingual_burn_lines(text)
        if resolved is not None:
            sec_text, pri_text = resolved
            sec_px = max(12, int(round(metrics.font_px * style.secondary_scale)))
            sec_outline = (
                max(1, int(round(metrics.outline_px * style.secondary_scale)))
                if metrics.outline_px
                else 0
            )
            sec_font, sec_lines = _fit_lines(
                sec_text, sec_px, out_w * 0.9, 1, family=style.font, weight=style.weight
            )
            pri_font, pri_lines = _fit_lines(
                pri_text, metrics.font_px, out_w * 0.9, 1, family=style.font, weight=style.weight
            )
            sec_line = sec_lines[0] if sec_lines else sec_text
            pri_line = pri_lines[0] if pri_lines else pri_text
            total_h = sec_px + metrics.line_gap + metrics.font_px
            top_y = max(metrics.outline_px + 2, (metrics.block_h - total_h) / 2.0)
            sec_cy = top_y + sec_px / 2.0
            pri_cy = top_y + sec_px + metrics.line_gap + metrics.font_px / 2.0
            cx = out_w / 2.0
            if metrics.shadow_px:
                shadow = Image.new("RGBA", (out_w, metrics.block_h), (0, 0, 0, 0))
                sd = ImageDraw.Draw(shadow)
                sd.text((cx, sec_cy + metrics.shadow_px), sec_line, font=sec_font, fill=(0, 0, 0, 150), anchor="mm")
                sd.text((cx, pri_cy + metrics.shadow_px), pri_line, font=pri_font, fill=(0, 0, 0, 150), anchor="mm")
                shadow = shadow.filter(ImageFilter.GaussianBlur(metrics.shadow_blur))
                layer.alpha_composite(shadow)
            draw = ImageDraw.Draw(layer)
            draw.text(
                (cx, sec_cy),
                sec_line,
                font=sec_font,
                fill=_hex_rgba(style.secondary_fill),
                anchor="mm",
                stroke_width=sec_outline,
                stroke_fill=_hex_rgba(style.outline_color, 245),
            )
            draw.text(
                (cx, pri_cy),
                pri_line,
                font=pri_font,
                fill=_hex_rgba(style.fill),
                anchor="mm",
                stroke_width=metrics.outline_px,
                stroke_fill=_hex_rgba(style.outline_color, 245),
            )
            return layer
        if BILINGUAL_SEP in text:
            # 双语轨中某条缺译文（或仅译文）：剥离控制符后按单语多行正常排版
            sec_only, pri_only = split_bilingual_text(text)
            text = sec_only or pri_only
            if not text:
                return layer

    font, lines = _fit_lines(
        text,
        metrics.font_px,
        out_w * 0.9,
        max_lines,
        family=style.font,
        weight=style.weight,
    )
    if not lines:
        return layer
    content = "\n".join(lines)
    anchor = (out_w / 2, metrics.block_h / 2)
    if metrics.shadow_px:
        shadow = Image.new("RGBA", (out_w, metrics.block_h), (0, 0, 0, 0))
        shadow_draw = ImageDraw.Draw(shadow)
        shadow_draw.multiline_text(
            (anchor[0], anchor[1] + metrics.shadow_px),
            content,
            font=font,
            fill=(0, 0, 0, 150),
            anchor="mm",
            align="center",
            spacing=metrics.line_gap,
        )
        shadow = shadow.filter(ImageFilter.GaussianBlur(metrics.shadow_blur))
        layer.alpha_composite(shadow)
    draw = ImageDraw.Draw(layer)
    draw.multiline_text(
        anchor,
        content,
        font=font,
        fill=_hex_rgba(style.fill),
        anchor="mm",
        align="center",
        spacing=metrics.line_gap,
        stroke_width=metrics.outline_px,
        stroke_fill=_hex_rgba(style.outline_color, 245),
    )
    return layer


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
    draw_w = max(2, int(round(out_w * scale)))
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


# --------------------------------------------------------------------------- ffmpeg


def _seconds_from_hhmmss(value: str) -> float:
    parts = value.strip().split(":")
    if len(parts) != 3:
        return 0.0
    try:
        return int(parts[0]) * 3600 + int(parts[1]) * 60 + float(parts[2])
    except ValueError:
        return 0.0


def _progress_reader(
    cmd: list[str],
    duration: float,
    on_progress,
    cancel_event,
    *,
    nice_level: int = 0,
):
    """跑一次 ffmpeg，解析 ``-progress pipe:1``；失败时返回 stderr。

    为什么用读线程 + 队列而不是直接 ``readline()``：进度流在 ffmpeg 输出前
    是阻塞的，取消令牌根本没有机会被检查。旧实现正是这样——进度永远停在 0%，
    点「取消」也要等 ffmpeg 自己跑完才生效。现在主循环每 150ms 醒一次，
    先看取消令牌，再取一行进度。
    """
    err_file = tempfile.TemporaryFile(mode="w+", encoding="utf-8", errors="replace")
    proc = None
    reader = None
    max_out = 0.0
    speed = ""
    last_emit = 0.0
    last_pct = -1
    lines: "queue.Queue[str | None]" = queue.Queue()
    preexec = None
    if nice_level > 0 and hasattr(os, "nice"):
        level = int(nice_level)

        def _lower_priority() -> None:
            try:
                os.nice(level)
            except OSError:
                pass

        preexec = _lower_priority
    try:
        with SPAWN_LOCK:
            if is_shutting_down():
                raise CommandCancelled(cmd)
            proc = subprocess.Popen(
                cmd,
                stdout=subprocess.PIPE,
                stderr=err_file,
                text=True,
                bufsize=1,
                preexec_fn=preexec,
            )
            register_process(proc)
        if is_shutting_down():
            # sidecar 正在退出：刚 spawn 的 ffmpeg 不能留下来继续编码
            terminate_process(proc)
            raise CommandCancelled(cmd)

        def _pump(pipe) -> None:
            try:
                for raw in iter(pipe.readline, ""):
                    lines.put(raw)
            except Exception as exc:  # noqa: BLE001 - 管道关闭时正常结束
                # 读失败会让 `last_error` 变空，导出失败时只剩「导出失败：」。
                log.debug("读取导出进度失败 | %s", exc)
            finally:
                try:
                    pipe.close()
                except Exception as exc:  # noqa: BLE001 - 关闭失败不影响已读内容
                    log.debug("关闭导出进度管道失败 | %s", exc)
                lines.put(None)

        reader = threading.Thread(
            target=_pump,
            args=(proc.stdout,),
            daemon=True,
            name="kikusub-ffmpeg-progress",
        )
        reader.start()

        # 实时 ETA：指数滑动平均的倍速，避免 `速度` 抖动导致剩余时间乱跳。
        ema_speed = 0.0
        started_at = time.time()
        while True:
            if cancel_event is not None and cancel_event.is_set():
                terminate_process(proc)
                raise CommandCancelled(cmd)
            try:
                line = lines.get(timeout=0.15)
            except queue.Empty:
                continue
            if line is None:
                break
            key, _, value = line.strip().partition("=")
            key, value = key.strip(), value.strip()
            updated = False
            if key in ("out_time_us", "out_time_ms"):
                # 注意 `out_time_ms` 在 ffmpeg 里实际也是微秒（历史命名）。
                try:
                    max_out = max(max_out, float(value) / 1_000_000.0)
                    updated = True
                except ValueError:
                    pass
            elif key == "out_time":
                max_out = max(max_out, _seconds_from_hhmmss(value))
                updated = True
            elif key == "speed":
                speed = value
            if not updated:
                continue
            now = time.time()
            if now - last_emit < 0.25:
                continue
            if duration > 0:
                pct = int(min(99, max(0, max_out / duration * 100)))
                if pct == last_pct and now - last_emit < 1.5:
                    continue
                last_pct = pct
            else:
                pct = None
            last_emit = now
            if on_progress is not None:
                extras: dict = {"speed": speed}
                elapsed = max(0.001, now - started_at)
                if max_out > 0.05:
                    instant = max_out / elapsed
                    ema_speed = instant if ema_speed <= 0 else ema_speed * 0.7 + instant * 0.3
                    if duration > 0 and ema_speed > 0:
                        extras["eta_s"] = max(0.0, (duration - max_out) / ema_speed)
                    extras["avg_speed"] = round(ema_speed, 3)
                on_progress(max_out, pct, extras)
        try:
            proc.wait(timeout=15)
        except subprocess.TimeoutExpired:
            terminate_process(proc)
        if cancel_event is not None and cancel_event.is_set():
            raise CommandCancelled(cmd)
        err_file.seek(0)
        stderr = err_file.read()
        return proc.returncode, stderr
    finally:
        if proc is not None and proc.poll() is None:
            terminate_process(proc)
        unregister_process(proc)
        if reader is not None:
            reader.join(timeout=1.5)
        try:
            proc.stdout.close()  # type: ignore[union-attr]
        except Exception:
            pass
        try:
            err_file.close()
        except Exception:
            pass


def _encoder_args(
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
) -> list[list[str]]:
    """返回依次尝试的编码参数：先硬件 VideoToolbox、后 CPU 软编。

    VideoToolbox 的 `Threading capabilities: none`——`-threads` 对硬件编码器无效，
    三档性能差异必须靠 `-prio_speed` / `-power_efficient` 与软编 `-preset` 拉开
    （清单 F7 / P-B2）。`-allow_sw 0` 强制真硬件：参数不兼容时显式失败并由外层
    `variants` 回退到 libx264/libx265，而不是静默降级到极慢的软件实现。

    码控两态（2026-12）：
    - ``rate_control="quality"``：软编 ``-crf``、硬编 ``-q:v``，**都不带 ``-b:v``**。
      这才是 HandBrake 的默认口径——复杂画面自动多给码率，不会像 VBV 那样硬削。
    - ``rate_control="bitrate"``：``-b:v`` + ``-maxrate 1.45×`` + ``-bufsize 2.5×``。
      这是**平均码率**（ABR）而不是恒定码率：峰值允许冲到 1.45 倍，简单画面把余量
      还回来，所以「按体积控制」和「复杂画面不崩」可以同时成立。
    """
    color_flags = (
        ["-color_primaries", "bt709", "-color_trc", "bt709", "-colorspace", "bt709", "-color_range", "tv"]
        if tag_bt709
        else []
    )
    profile = performance if performance in PERFORMANCE_PROFILES else "balanced"
    # 软编档位：quiet 走更快的 preset（占用更低），max 走更慢但更高的质量。
    sw_preset = {"quiet": "faster", "balanced": "medium", "max": "slow"}[profile]
    # 硬件编码器专属档位参数（仅在 VideoToolbox 上存在，软编不能带）。
    vt_tuning = {
        "quiet": ["-power_efficient", "1", "-realtime", "0"],
        "balanced": ["-realtime", "0"],
        "max": ["-prio_speed", "1", "-power_efficient", "0", "-realtime", "0"],
    }[profile]
    vt_threads = ["-threads", str(threads)] if threads > 0 else []
    # 零拷贝把帧留在 `videotoolbox_vld` 里：此时**绝不能**再传 `-pix_fmt`，
    # 否则 FFmpeg 会插入一个 auto_scale 想做格式转换 → 直接 "Impossible to convert"。
    hw_pix = [] if hardware_input else ["-pix_fmt"]
    if rate_control == "quality":
        # 硬编 0–100（高=好），软编 0–51（低=好）：方向相反，绝不能用同一个数字。
        rate_hw = ["-q:v", str(quality_to_vt_q(codec, quality))]
        rate_sw = ["-crf", f"{quality_to_crf(quality):.1f}"]
    else:
        maxrate = max(500_000, int(bitrate * 1.45))
        bufsize = max(1_000_000, int(bitrate * 2.5))
        rate_hw = ["-b:v", str(bitrate), "-maxrate", str(maxrate), "-bufsize", str(bufsize)]
        rate_sw = list(rate_hw)
    # H.264 的 VideoToolbox 编码器在 Apple Silicon 上吞吐恒为 ~7.4×，任何 VT 选项都
    # 拉不动；而 libx264 veryfast 实测 ~16×。所以 `max` 档的 h264 **优先软编**，
    # quiet/balanced 仍走硬编（功耗与发热优先）。hevc 相反：硬编 + prio_speed 最快。
    if codec == "h264" and profile == "max":
        return [
            [
                "-c:v", "libx264",
                "-profile:v", "high",
                "-preset", "veryfast",
                *rate_sw,
                "-pix_fmt", "yuv420p",
                *color_flags,
            ],
            [
                "-c:v", "h264_videotoolbox",
                "-profile:v", "high",
                *rate_hw,
                "-allow_sw", "0",
                *vt_tuning,
                *vt_threads,
                *hw_pix, *(["yuv420p"] if hw_pix else []),
                *color_flags,
            ],
        ]
    if codec == "hevc":
        pix_hw = "p010le" if keep_10bit_hdr else "yuv420p"
        pix_sw = "yuv420p10le" if keep_10bit_hdr else "yuv420p"
        hardware = [
            "-c:v", "hevc_videotoolbox",
            "-tag:v", "hvc1",
            *rate_hw,
            "-allow_sw", "0",
            *vt_tuning,
            *vt_threads,
            *hw_pix, *([pix_hw] if hw_pix else []),
            *color_flags,
        ]
        software = [
            "-c:v", "libx265",
            "-tag:v", "hvc1",
            "-preset", sw_preset,
            *rate_sw,
            "-pix_fmt", pix_sw,
            *color_flags,
        ]
        return [hardware, software]

    hardware = [
        "-c:v", "h264_videotoolbox",
        "-profile:v", "high",
        *rate_hw,
        "-allow_sw", "0",
        *vt_tuning,
        *vt_threads,
        *hw_pix, *(["yuv420p"] if hw_pix else []),
        *color_flags,
    ]
    software = [
        "-c:v", "libx264",
        "-profile:v", "high",
        "-preset", sw_preset,
        *rate_sw,
        "-pix_fmt", "yuv420p",
        *color_flags,
    ]
    return [hardware, software]


def _unique_path(path: Path) -> Path:
    """同一套编号规则在 `core.textio`；成片与字幕交付不许各自实现一份。"""
    return next_available_path(path)


def _clip_file_tag(options: ExportOptions, window: ClipWindow | None) -> str:
    """片段导出的文件名安全标签；全片返回空串（文件名保持原样）。"""
    if window is None:
        return ""
    label = safe_label(options.clip_label)
    return clip_tag(window.start, window.end, label)


def _suffix_for(track: str, lang: str) -> str:
    if track == "target":
        return f".{lang}"
    if track == "both":
        return ".bilingual"
    return ""


def _subtitle_cues(cues: list[SubtitleCue], track: str, texts: list[str] | None):
    if track == "target":
        result, skipped = target_cues(cues, texts or [])
        if not result:
            raise ExportError("译文轨全是空的，没有可导出的字幕")
        return result, skipped
    if track == "both":
        return bilingual_cues(cues, texts or []), 0
    return list(cues), 0


def run_export(
    media_path: Path,
    cues: list[SubtitleCue],
    info: SourceInfo,
    options: ExportOptions,
    out_dir: Path,
    *,
    translation_texts: list[str] | None = None,
    chapters: list[ChapterMark] | None = None,
    on_progress=None,
    cancel_event=None,
) -> dict:
    """阻塞执行导出；成功返回结果字典，失败抛 :class:`ExportError` / ``CommandCancelled``。

    ``chapters`` 是章节 / 时刻点标记；``options.write_chapters`` 为真且有内容时
    会生成 FFMETADATA 并通过 ``-map_chapters`` 注入输出容器。三种模式
    （burn / soft / copy）都支持——「仅封装」因此能在几秒内产出带章节的片子。

    多章节范围（``options.segments``）分三条路走：

    - 相邻 / 间隔 ≤ 0.5s 的多章 → 规划阶段已归并成单段，直接走单段直切；
    - 不相邻多章 + `split_by_chapter=False` → 逐段编码后**无损 concat**，字幕与章节
      按拼接后的时间轴重排（:func:`run_export_batch` 之外的合并路径）；
    - 不相邻多章 + `split_by_chapter=True` → :func:`run_export_batch` 逐章出独立文件。
    """
    options.validate()
    if not cues:
        raise ExportError("当前没有字幕，先转写或导入一份再导出")
    seg_list = options.plans_segments(info.duration)
    if seg_list and options.split_by_chapter:
        return run_export_batch(
            media_path,
            cues,
            info,
            options,
            out_dir,
            translation_texts=translation_texts,
            chapters=chapters,
            on_progress=on_progress,
            cancel_event=cancel_event,
        )
    if seg_list:
        return _run_export_merged(
            media_path,
            cues,
            info,
            options,
            out_dir,
            seg_list=seg_list,
            translation_texts=translation_texts,
            chapters=chapters,
            on_progress=on_progress,
            cancel_event=cancel_event,
        )
    return _run_export_one(
        media_path,
        cues,
        info,
        options,
        out_dir,
        translation_texts=translation_texts,
        chapters=chapters,
        on_progress=on_progress,
        cancel_event=cancel_event,
    )


def _run_export_one(
    media_path: Path,
    cues: list[SubtitleCue],
    info: SourceInfo,
    options: ExportOptions,
    out_dir: Path,
    *,
    translation_texts: list[str] | None = None,
    chapters: list[ChapterMark] | None = None,
    on_progress=None,
    cancel_event=None,
    window=_UNSET,
    out_path: Path | None = None,
    tag: str | None = None,
    embed_subtitles: bool = True,
) -> dict:
    """单段时间窗口的实际编码实现（多段合并 / 拆章都复用它）。

    ``window`` 传 :data:`_UNSET` 时按 ``options`` 自带的片段范围计算；显式传
    ``None`` 表示全片。``out_path`` / ``tag`` 由调用方指定时不再推导（逐段产物
    与按章拆分都要各自定名）。
    """
    options.validate()
    if not cues:
        raise ExportError("当前没有字幕，先转写或导入一份再导出")
    resolved_window = options.window(info.duration) if window is _UNSET else window
    window = resolved_window
    if window is not None:
        # 单段口径：把多段字段清空，避免 plan_export 又按多段算一遍时间轴。
        options = replace(
            options,
            segments=[],
            split_by_chapter=False,
            clip_start=window.start,
            clip_end=window.end,
        )
    # plan_export 自己会把章节搬到片段坐标（导出页预览与实际写盘同一口径）；
    # 这里只额外算一份给 ffmetadata 用，**不要**把平移结果再交给 plan_export。
    clip_chapters = (
        shift_chapters_to_clip(list(chapters or []), window.start, window.end)
        if window is not None
        else list(chapters or [])
    )
    # 片段导出：字幕 / 译文先搬到片段坐标，导出器只认 0 起的时间轴。
    if window is not None:
        # Apply the same 0.1s edge-overlap rule as the UI and subtitle export.
        # Keep translations aligned by selecting the original cue indices first.
        selection = select_cues_in_range(cues, window.start, window.end)
        source_texts = list(translation_texts or [])
        translation_texts = [
            source_texts[index] if index < len(source_texts) else ""
            for index in selection.indices
        ]
        cues, translation_texts = shift_cues_to_clip(
            selection.cues, translation_texts, window.start, window.end
        )
    plan = plan_export(info, options, list(chapters or []))
    if options.mode == "burn":
        # 提前确认字体可用，别等编码到一半才报错
        _ensure_style_font(options.style)

    media_path = Path(media_path)
    out_dir = Path(out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    stem = media_path.stem
    suffix = _suffix_for(options.track, options.lang)
    ext = ".mkv" if options.mode == "copy" and plan.container == "mkv" else ".mp4"
    # 文件名用**实际输出短边**：源片是 360p 时选 1080p 不会放大，竖屏 1080×1920 写 1080p，不骗人。
    actual_short = min(plan.width, plan.height)
    res_tag = options.resolution
    if options.resolution != "source" and actual_short != RESOLUTIONS.get(options.resolution):
        res_tag = f"{actual_short}p"
    aspect_part = f".{options.aspect.replace(':', 'x')}" if (options.mode != "copy" and options.aspect != "source") else ""
    codec_part = f".{options.codec}" if (options.mode != "copy" and options.codec != "h264") else ""
    file_tag = _clip_file_tag(options, window) if tag is None else tag
    tag_part = f".{file_tag}" if file_tag else ""
    if out_path is None:
        out_path = _unique_path(
            out_dir / f"{stem}{suffix}{tag_part}{aspect_part}.{res_tag}.{plan.rate_tag or options.preset}{codec_part}{ext}"
        )
    else:
        out_path = Path(out_path)

    track_cues, skipped = _subtitle_cues(cues, options.track, translation_texts)
    # 空字幕不烧进画面
    track_cues = [cue for cue in track_cues if str(cue.text or "").strip()]
    if not track_cues:
        raise ExportError("当前字幕轨没有文本可导出")
    # 硬字幕双语烧录改走 BILINGUAL_SEP 显式隔离，避免原文自带 \n 时串入底部中文主行；
    # 软字幕与随片 SRT 仍走纯文本（绝不把控制符写进任何字幕文件）。
    burn_cues = (
        [
            cue
            for cue in bilingual_burn_cues(cues, translation_texts or [])
            if str(cue.text or "").replace(BILINGUAL_SEP, "").strip()
        ]
        if (options.mode == "burn" and options.track == "both")
        else track_cues
    )

    tmpdir = Path(tempfile.mkdtemp(prefix="kikusub-export-"))
    started = time.time()
    chapter_intervals = plan.chapters
    threads, nice_level = performance_budget(options.performance)
    use_hw_decode = platform.system() == "Darwin" and options.mode != "copy"
    # macOS `soft` 同尺寸零拷贝：解出的帧全程留在 Apple Media Engine 显存里直入
    # VideoToolbox（清单 F8 / P-B1）。只有「不改分辨率、不改画幅、不做 HDR 映射、
    # 不用 blur/pad 构图」才成立——其余情况仍走 CPU 滤镜链，否则滤镜图根本对不上。
    zero_copy = bool(
        use_hw_decode
        and options.mode == "soft"
        and platform.system() == "Darwin"
        and not plan.tonemap_hdr
        and options.aspect == "source"
        and info.width == plan.width
        and info.height == plan.height
    )
    # 音频免重编：源已是 AAC 且不需要混音 / 改采样率时直接 `-c:a copy`（清单 P-B1 末条）。
    audio_copy = (
        source_audio_copyable(info)
        and options.mode in ("soft", "burn")
        and plan.audio_bitrate > 0
    )
    try:
        srt_path = tmpdir / "subtitles.srt"
        srt_path.write_text(cues_to_srt(track_cues), encoding="utf-8")

        def build_prefix(hw_decode: bool, *, output_format: str = "") -> list[str]:
            base_cmd = [
                ffmpeg_bin(), "-y", "-nostdin", "-hide_banner", "-loglevel", "error",
                # 没有 -progress 时 ffmpeg 的 stdout 是空的，读线程会一直阻塞：
                # 进度停在 0%、取消也收不到。这个参数是进度与取消能工作的前提。
                "-nostats", "-progress", "pipe:1",
            ]
            if threads > 0 and options.mode != "copy":
                # 只收敛滤镜线程：`-threads` 会把解码与软编的帧线程也钉死（实测慢一倍）。
                base_cmd += ["-filter_threads", str(threads)]
                if filter_complex:
                    base_cmd += ["-filter_complex_threads", str(threads)]
            if hw_decode:
                base_cmd += ["-hwaccel", "videotoolbox"]
                if output_format:
                    base_cmd += ["-hwaccel_output_format", output_format]
            if window is not None:
                # 输入前 seek：解码丢弃到精确起点（重编码 = 帧级精确），输出时间戳从 0 起，
                # 硬字幕精灵与软字幕轨的 0 起点因此与画面严格对齐。
                base_cmd += ["-ss", f"{window.start:.3f}"]
            base_cmd += ["-i", str(media_path)]
            return base_cmd

        extra_inputs: list[Path] = []
        concat_input: Path | None = None
        filter_complex = ""
        map_args: list[str] = []
        stage = "正在准备导出…"
        burn_base = 0.0
        sprite_scale = 1.0
        keep_10bit_hdr = bool(
            info.is_hdr and not plan.tonemap_hdr and options.codec == "hevc" and options.mode == "soft"
        )
        sprite_fps = f"{info.fps:.3f}".rstrip("0").rstrip(".") if info.fps > 1.0 else "30"

        if options.mode == "burn":
            # 双语也只按两行排版：源/译各一行，长句由 _fit_lines 自动缩字号。
            lines_per_cue = 2
            # 仅 4K（短边 > 1440）用半分辨率图层再放大以控内存；1080p 及以下直接按输出尺寸渲染。
            if min(plan.width, plan.height) > 1440:
                sprite_scale = 0.5
            # P-B3：单路 `ffconcat` 透明字幕流 + **一个** overlay，取代旧实现
            # 「17 路 -loop 1 PNG 常驻输入 + 60 层嵌套 if(between(...)) 的 crop + 17 级 overlay」。
            burn_base = 0.10
            _entries, _blank, concat_file, block_h = _render_cue_strip(
                burn_cues,
                out_w=plan.width,
                out_h=plan.height,
                lines_per_cue=lines_per_cue,
                style=options.style,
                tmpdir=tmpdir,
                scale=sprite_scale,
                bilingual=(options.track == "both"),
                cancel_event=cancel_event,
                performance=options.performance,
                on_progress=on_progress,
                total_duration=plan.duration,
            )
            concat_input = concat_file
            concat_fps = f"{info.fps:.3f}".rstrip("0").rstrip(".") if info.fps > 1.0 else "30"
            plan_block = max(2, int(round(block_h)))
            margin_px = max(0, int(round(plan.height * float(options.style.margin) / 100.0)))
            if options.style.position == "top":
                overlay_y = margin_px
            else:
                overlay_y = plan.height - plan_block - margin_px
            base_filter = compose_video_filter(
                "0:v",
                "base0",
                src_w=info.width,
                src_h=info.height,
                dst_w=plan.width,
                dst_h=plan.height,
                fit_mode=options.fit_mode,
                tonemap_hdr=plan.tonemap_hdr,
                ensure_yuv420p=True,
            )
            # concat 流是一串静止 PNG 按 duration 排开：先 fps 对齐再缩到输出尺寸，
            # 保证时间戳与主画面同一基准（实测逐帧误差 ≤ 1 帧）。
            sub_chain = f"[1:v]fps={concat_fps},scale={plan.width}:{plan_block}:flags=bilinear,format=rgba[sub0]"
            filter_parts = [
                base_filter,
                sub_chain,
                f"[base0][sub0]overlay=0:{max(0, overlay_y)}:shortest=1:eof_action=pass[vout]",
            ]
            filter_complex = ";".join(filter_parts)
            map_args = ["-map", "[vout]", "-map", "0:a:0?"]
            stage = "正在烧录字幕并编码…"
        elif options.mode == "soft":
            if zero_copy:
                # 帧本来就是 videotoolbox_vld，**不进 CPU 滤镜图**：不需要 setpts/format，
                # 硬编直接吃显存帧。这是 1080p 同尺寸软字幕最快的一条路。
                filter_complex = ""
                map_args = ["-map", "0:v:0", "-map", "0:a:0?"]
                if embed_subtitles:
                    map_args += ["-map", "1:s:0"]
                stage = "正在零拷贝封装软字幕…"
            else:
                filter_complex = compose_video_filter(
                    "0:v",
                    "v",
                    src_w=info.width,
                    src_h=info.height,
                    dst_w=plan.width,
                    dst_h=plan.height,
                    fit_mode=options.fit_mode,
                    tonemap_hdr=plan.tonemap_hdr,
                    ensure_yuv420p=not keep_10bit_hdr,
                )
                map_args = ["-map", "[v]", "-map", "0:a:0?"]
                if embed_subtitles:
                    map_args += ["-map", "1:s:0"]
                stage = "正在封装软字幕并编码…"
        else:  # copy
            map_args = ["-map", "0:v:0", "-map", "0:a:0?"]
            if embed_subtitles:
                map_args += ["-map", "1:s:0"]
            stage = "正在复制视频流并封装软字幕…"

        # 章节：burn 输出没有字幕流，可以在同一次封装里写；soft / copy 不行——
        # mov_text 字幕与 MP4 章节文本轨同一次封装会写坏章节头（ffmpeg 9.0.2 实测：
        # 标题重复成末章、首章 END 变成「片段时长 - 首章结束」），ffprobe / 播放器都会
        # 读到错的时间。所以那条路先出片、成功后用 `-c copy` 二次 remux 注入章节。
        chapter_meta: Path | None = None
        if chapter_intervals:
            chapter_meta = tmpdir / "chapters.ffmetadata"
            # 片段导出的章节已经是片段坐标；时长也必须用片段时长，否则末章会被拉到原片尾。
            write_ffmetadata(chapter_meta, clip_chapters, plan.duration)
            if options.mode == "burn":
                chapter_input = 1 + len(extra_inputs) + (1 if concat_input is not None else 0)
                map_args += ["-map_chapters", str(chapter_input)]
            else:
                stage = "正在编码（章节随后写入）…"

        def assemble_prefix(hw_decode: bool) -> list[str]:
            cmd_line = build_prefix(
                hw_decode,
                output_format="videotoolbox_vld" if (hw_decode and zero_copy) else "",
            )
            if options.mode in ("soft", "copy") and embed_subtitles:
                cmd_line += ["-i", str(srt_path)]
            for sprite in extra_inputs:
                cmd_line += ["-loop", "1", "-r", sprite_fps, "-i", str(sprite)]
            if concat_input is not None:
                cmd_line += ["-f", "concat", "-safe", "0", "-i", str(concat_input)]
            if chapter_meta is not None and options.mode == "burn":
                cmd_line += ["-i", str(chapter_meta)]
            if filter_complex:
                cmd_line += ["-filter_complex", filter_complex]
            return cmd_line + list(map_args)

        tail_args: list[str] = []
        if options.mode == "copy":
            tail_args += ["-c:v", "copy", "-c:a", "copy"]
            if embed_subtitles:
                tail_args += ["-c:s", "srt" if plan.container == "mkv" else "mov_text"]
                tail_args += ["-metadata:s:s:0", f"language={_lang_code(options.lang, options.track)}"]
        elif options.mode == "soft":
            tail_args += (
                ["-c:a", "copy"]
                if audio_copy
                else ["-c:a", "aac", "-b:a", str(plan.audio_bitrate or 128_000)]
            )
            if embed_subtitles:
                tail_args += ["-c:s", "mov_text"]
                tail_args += ["-metadata:s:s:0", f"language={_lang_code(options.lang, options.track)}"]
        else:  # burn：字幕已经画进画面，不再生成字幕流
            tail_args += (
                ["-c:a", "copy"]
                if audio_copy
                else ["-c:a", "aac", "-b:a", str(plan.audio_bitrate or 128_000)]
            )
        if plan.container == "mp4":
            tail_args += ["-movflags", "+faststart"]
        if window is not None and options.mode == "copy":
            # 仅封装按关键帧切片时时间戳可能从负值起算：归零让播放器能正常播。
            # 重编码（burn / soft）的输入 seek 本身就从 0 起算，加了这个反而会把
            # 字幕轨整体推后 3ms（AAC priming），没必要。
            tail_args += ["-avoid_negative_ts", "make_zero"]
        if plan.duration > 0:
            tail_args += ["-t", f"{plan.duration:.3f}"]
        partial = out_path.with_name(f".{out_path.stem}.part{out_path.suffix}")
        tail_args += [str(partial)]

        tag_bt709 = plan.tonemap_hdr or (not info.is_hdr)
        if options.mode == "copy":
            variants = [assemble_prefix(False) + tail_args]
        else:
            encoders = _encoder_args(
                plan.video_bitrate,
                codec=options.codec,
                tag_bt709=tag_bt709,
                keep_10bit_hdr=keep_10bit_hdr,
                performance=options.performance,
                threads=0,
                # 零拷贝变体里帧是 videotoolbox_vld：硬件编码器不能再被要求转 yuv420p。
                hardware_input=zero_copy,
                rate_control=plan.rate_control,
                quality=plan.quality,
            )
            variants = []
            if use_hw_decode:
                # 首选：硬解 + 硬编；若某格式不支持硬解，退回软解 + 硬编，最后软解 + 软编
                variants.append(assemble_prefix(True) + encoders[0] + tail_args)
            for enc in encoders:
                variants.append(assemble_prefix(False) + enc + tail_args)

        # 进度基线：烧录模式的前 10% 已经花在字幕图层上，编码从 10% 起算；
        # 软字幕/仅封装的准备阶段很短，从 2% 起算即可。
        progress_base = burn_base if options.mode == "burn" else 0.02
        if on_progress is not None:
            on_progress(0.0, stage, {})

        def progress(out_s: float, pct: int | None, extras: dict | None = None) -> None:
            if on_progress is None:
                return
            if pct is None:
                ratio = progress_base
            else:
                ratio = progress_base + (pct / 100.0) * (0.99 - progress_base)
            payload: dict = {"out_s": out_s}
            for key in ("speed", "fps", "eta_s", "avg_speed"):
                value = (extras or {}).get(key)
                if value:
                    payload[key] = value
            on_progress(ratio, stage, payload)

        def remux_chapters(source: Path, target: Path) -> tuple[int, str]:
            """二次 remux：把 ffmetadata 里的章节注入成片（-c copy，不重编码）。"""
            remux_cmd = [
                ffmpeg_bin(), "-y", "-nostdin", "-hide_banner", "-loglevel", "error",
                "-nostats", "-progress", "pipe:1",
                "-i", str(source), "-i", str(chapter_meta),
                "-map", "0", "-map_chapters", "1", "-c", "copy",
            ]
            if plan.container == "mp4":
                remux_cmd += ["-movflags", "+faststart"]
            remux_cmd += [str(target)]

            def chapter_progress(out_s: float, pct: int | None, extras: dict | None = None) -> None:
                if on_progress is None:
                    return
                on_progress(
                    0.99 + 0.01 * (pct or 0) / 100.0,
                    "正在写入章节…",
                    {"out_s": out_s},
                )

            return _progress_reader(
                remux_cmd, plan.duration, chapter_progress, cancel_event, nice_level=nice_level
            )

        last_error = ""
        # 硬件候选（零拷贝 / 硬解+硬编）失败时必须**留下原因**：旧 `-allow_sw 1`
        # 会静默切到极慢的软件编码器，用户只看到「怎么这么慢」而日志里什么都没有。
        # 这里在每次回退时记一条 warning，便于事后判断是哪一环不支持。
        for attempt, run_cmd in enumerate(variants):
            try:
                # 每次尝试单独计时：硬件管线回退时能直接看出「第二次慢多少」。
                with obs.stage(
                    "export.encode",
                    mode=options.mode,
                    codec=options.codec,
                    attempt=attempt + 1,
                ):
                    returncode, stderr = _progress_reader(
                        run_cmd, plan.duration, progress, cancel_event, nice_level=nice_level
                    )
            except CommandCancelled:
                for leftover in (partial,):
                    try:
                        leftover.unlink()
                    except OSError:
                        pass
                raise
            if returncode == 0 and partial.exists() and partial.stat().st_size > 1024:
                if chapter_meta is not None and options.mode != "burn":
                    remuxed = partial.with_name(f".{partial.stem}.chapters{partial.suffix}")
                    try:
                        remux_code, remux_err = remux_chapters(partial, remuxed)
                    except CommandCancelled:
                        for leftover in (partial, remuxed):
                            try:
                                leftover.unlink()
                            except OSError:
                                pass
                        raise
                    if (
                        remux_code == 0
                        and remuxed.exists()
                        and remuxed.stat().st_size > 1024
                    ):
                        remuxed.replace(out_path)
                        try:
                            partial.unlink()
                        except OSError:
                            pass
                        break
                    last_error = (
                        tail(remux_err, 1600) or f"写入章节失败（ffmpeg 退出码 {remux_code}）"
                    )
                    for leftover in (partial, remuxed):
                        try:
                            leftover.unlink()
                        except OSError:
                            pass
                    continue
                partial.replace(out_path)
                break
            last_error = tail(stderr, 1600) or f"ffmpeg 退出码 {returncode}"
            if use_hw_decode and attempt < len(variants) - 1:
                # 回退不是静默的：写明第几次尝试（硬解+硬编 / 软解+硬编）为什么失败，
                # 下一条 variant 会退到更保守的管线。`-allow_sw 0` 让失败在这里显形，
                # 而不是让 VideoToolbox 自己悄悄切到软件实现。
                log.warning(
                    "导出管线回退 | mode=%s codec=%s perf=%s | 第 %d/%d 次尝试失败：%s",
                    options.mode,
                    options.codec,
                    options.performance,
                    attempt + 1,
                    len(variants),
                    last_error.splitlines()[-1][:200] if last_error else "未知原因",
                )
            try:
                partial.unlink()
            except OSError:
                pass
        else:
            raise ExportError(f"导出失败：{last_error}")

        log.info(
            "导出管线 | mode=%s codec=%s perf=%s | 零拷贝=%s 音频直通=%s 拼接段数=%d",
            options.mode,
            options.codec,
            options.performance,
            zero_copy,
            audio_copy,
            0,
        )
        size = out_path.stat().st_size
        result = {
            "path": str(out_path),
            "name": out_path.name,
            "size": size,
            "elapsed": round(time.time() - started, 2),
            "width": plan.width,
            "height": plan.height,
            "video_bitrate": plan.video_bitrate,
            "audio_bitrate": plan.audio_bitrate,
            "duration": plan.duration,
            "mode": options.mode,
            "track": options.track,
            "lang": options.lang,
            "resolution": options.resolution,
            "actual_resolution": res_tag,
            "preset": options.preset,
            "rate_control": plan.rate_control,
            "quality": plan.quality,
            "crf": plan.crf,
            "vt_quality": plan.vt_quality,
            "aspect": plan.aspect,
            "fit_mode": plan.fit_mode,
            "codec": plan.codec,
            "color_space": plan.color_space,
            "tonemap_hdr": plan.tonemap_hdr,
            "performance": plan.performance,
            "container": plan.container,
            "subtitle_count": len(track_cues),
            "chapters": len(chapter_intervals),
            "clip": dict(plan.clip),
            "skipped": skipped,
            "style": options.style.to_dict() if options.mode == "burn" else {},
        }
        if options.export_srt:
            try:
                with obs.stage("export.srt", cues=len(track_cues)):
                    srt_out = _unique_path(out_dir / f"{stem}{suffix}{tag_part}.srt")
                    # 随片附带的字幕同样是交付文件：双语按「每语种一条 cue」写，
                    # 别写成一条两行——那会让用户重新导入核对台时挤成一行（D-4）。
                    srt_cues = (
                        bilingual_entries(cues, translation_texts or [])
                        if options.track == "both"
                        else track_cues
                    )
                    srt_out.write_text(cues_to_srt(srt_cues), encoding="utf-8")
                    result["srt_path"] = str(srt_out)
            except OSError as exc:
                # 成片已经成功，SRT 写失败不能让整个导出判失败；但**必须留痕**
                # 并把 srt_path 清掉——否则界面会显示一个并不存在的文件路径。
                log.warning("成片已导出，但附带 SRT 写入失败 | %s", exc)
                result.pop("srt_path", None)
                result["srt_error"] = str(exc)
        return result
    finally:
        try:
            import shutil

            shutil.rmtree(tmpdir, ignore_errors=True)
        except Exception as exc:  # noqa: BLE001 - 临时目录清不掉不影响交付物
            log.debug("清理导出临时目录失败 | %s", exc)


def _concat_segments(parts: list[Path], target: Path, cancel_event, nice_level: int = 0) -> tuple[int, str]:
    """把若干「同编码参数」的分段用 concat demuxer 无损拼成 `target`（`-c copy`）。"""
    list_file = target.with_name(f".{target.name}.concat.txt")
    lines = []
    for part in parts:
        # concat demuxer 的 file 指令按单引号包裹；路径里的单引号要转义。
        safe = str(part).replace("'", "'\\''")
        lines.append(f"file '{safe}'")
    list_file.write_text("\n".join(lines) + "\n", encoding="utf-8")
    cmd = [
        ffmpeg_bin(), "-y", "-nostdin", "-hide_banner", "-loglevel", "error",
        "-nostats", "-progress", "pipe:1",
        "-f", "concat", "-safe", "0", "-i", str(list_file),
        "-map", "0", "-c", "copy",
    ]
    if target.suffix.lower() == ".mp4":
        cmd += ["-movflags", "+faststart"]
    cmd += [str(target)]
    try:
        return _progress_reader(cmd, 0.0, None, cancel_event, nice_level=nice_level)
    finally:
        try:
            list_file.unlink()
        except OSError:
            pass


def _segment_out_path(
    media_path: Path,
    out_dir: Path,
    options: ExportOptions,
    plan: ExportPlan,
    tag: str,
) -> Path:
    """单段 / 单章产物的文件名：与 run_export 同一套规则，只换片段标签。"""
    stem = media_path.stem
    suffix = _suffix_for(options.track, options.lang)
    ext = ".mkv" if options.mode == "copy" and plan.container == "mkv" else ".mp4"
    actual_short = min(plan.width, plan.height)
    res_tag = options.resolution
    if options.resolution != "source" and actual_short != RESOLUTIONS.get(options.resolution):
        res_tag = f"{actual_short}p"
    aspect_part = (
        f".{options.aspect.replace(':', 'x')}"
        if (options.mode != "copy" and options.aspect != "source")
        else ""
    )
    codec_part = f".{options.codec}" if (options.mode != "copy" and options.codec != "h264") else ""
    tag_part = f".{tag}" if tag else ""
    return _unique_path(
        out_dir / f"{stem}{suffix}{tag_part}{aspect_part}.{res_tag}.{plan.rate_tag or options.preset}{codec_part}{ext}"
    )


def _run_export_merged(
    media_path: Path,
    cues: list[SubtitleCue],
    info: SourceInfo,
    options: ExportOptions,
    out_dir: Path,
    *,
    seg_list: list[ClipSegment],
    translation_texts: list[str] | None = None,
    chapters: list[ChapterMark] | None = None,
    on_progress=None,
    cancel_event=None,
) -> dict:
    """不相邻多章合并成 1 个成片：逐段编码 → 无损 concat → 注入重排后的字幕与章节。

    - 每段只编码自己窗口内的画面，`soft` 段内先嵌本段字幕（时间已归零），
      拼接后再统一注入「整片重排后」的完整字幕轨，保证跨段边界不会漏句；
    - `copy` 段用 `-c copy` 快速切，拼接后再 remux 注入字幕与章节；
    - 任一段失败 / 取消：立即清掉 `.part` 与临时目录，不留半成品。
    """
    if not cues:
        raise ExportError("当前没有字幕，先转写或导入一份再导出")
    options.validate()
    if options.mode == "burn" and not _pillow_available():
        raise ExportError(
            "当前内核缺少 Pillow，无法烧录硬字幕；请改用「软字幕 MP4 / 仅封装」，"
            "或重新安装 requirements.txt 依赖。"
        )
    if options.mode == "burn":
        _ensure_style_font(options.style)

    media_path = Path(media_path)
    out_dir = Path(out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    # 整片重排后的字幕与章节：拼接后的时间轴 = 各段时长之和。
    merged_cues, merged_texts, _indices = select_and_shift_cues_for_segments(
        cues, translation_texts or [], seg_list
    )
    merged_chapters = shift_chapters_for_segments(list(chapters or []), seg_list)
    total = sum(seg.duration for seg in seg_list)
    plan = plan_export(info, options, list(chapters or []))
    tag = segments_tag(seg_list)
    out_path = _segment_out_path(media_path, out_dir, options, plan, tag)
    started = time.time()
    tmpdir = Path(tempfile.mkdtemp(prefix="kikusub-export-merge-"))
    total_weight = max(0.001, total)

    def report(ratio: float, stage: str, extra: dict | None = None) -> None:
        if on_progress is not None:
            on_progress(max(0.0, min(0.99, ratio)), stage, extra or {})

    try:
        parts: list[Path] = []
        done = 0.0
        for index, seg in enumerate(seg_list):
            if is_shutting_down() or (cancel_event is not None and cancel_event.is_set()):
                raise CommandCancelled([ffmpeg_bin()])
            part = tmpdir / f"seg_{index:02d}.mp4"
            base = done / total_weight * 0.92

            def seg_progress(ratio: float, stage: str, extra: dict | None = None) -> None:
                span = seg.duration / total_weight * 0.92
                report(base + max(0.0, min(1.0, ratio)) * span, f"正在编码第 {index + 1}/{len(seg_list)} 段…", extra)

            one_options = replace(
                options,
                segments=[],
                split_by_chapter=False,
                clip_start=seg.start,
                clip_end=seg.end,
                clip_label=seg.label or "",
                export_srt=False,
                write_chapters=False,
            )
            _run_export_one(
                media_path,
                cues,
                info,
                one_options,
                tmpdir,
                translation_texts=translation_texts,
                chapters=[],
                on_progress=seg_progress,
                cancel_event=cancel_event,
                window=ClipWindow(start=seg.start, end=seg.end),
                out_path=part,
                tag="",
                # 段内不嵌字幕：软字幕 / 仅封装整片统一注入一次（避免 mov_text 覆盖与重复）。
                embed_subtitles=False,
            )
            parts.append(part)
            done += seg.duration

        report(0.94, "正在无损拼接并写入章节…")
        merged_part = tmpdir / "merged.mp4"
        code, err = _concat_segments(parts, merged_part, cancel_event)
        if code != 0 or not merged_part.exists() or merged_part.stat().st_size <= 1024:
            raise ExportError(f"多段拼接失败：{tail(err, 1600) or f'ffmpeg 退出码 {code}'}")

        # 拼接后统一 remux：注入重排字幕 + 章节，一次 `-c copy` 完成。
        final_part = out_path.with_name(f".{out_path.stem}.part{out_path.suffix}")
        remux_cmd = [
            ffmpeg_bin(), "-y", "-nostdin", "-hide_banner", "-loglevel", "error",
            "-nostats", "-progress", "pipe:1",
            "-i", str(merged_part),
        ]
        srt_path = tmpdir / "merged.srt"
        chapter_meta: Path | None = None
        embed = options.mode in ("soft", "copy")
        if embed:
            track_cues, skipped = _subtitle_cues(merged_cues, options.track, merged_texts)
            track_cues = [cue for cue in track_cues if str(cue.text or "").strip()]
            srt_path.write_text(cues_to_srt(track_cues), encoding="utf-8")
            remux_cmd += ["-i", str(srt_path)]
        if plan.chapters and merged_chapters:
            chapter_meta = tmpdir / "merged.ffmetadata"
            write_ffmetadata(chapter_meta, merged_chapters, total)
            remux_cmd += ["-i", str(chapter_meta)]
        remux_cmd += ["-map", "0"]
        if embed:
            remux_cmd += ["-map", "1:s:0", "-c:s", "srt" if plan.container == "mkv" else "mov_text",
                          "-metadata:s:s:0", f"language={_lang_code(options.lang, options.track)}"]
        if chapter_meta is not None:
            remux_cmd += ["-map_chapters", "2" if embed else "1"]
        remux_cmd += ["-c:v", "copy", "-c:a", "copy"]
        if plan.container == "mp4":
            remux_cmd += ["-movflags", "+faststart"]
        if total > 0:
            remux_cmd += ["-t", f"{total:.3f}"]
        remux_cmd += [str(final_part)]

        def remux_progress(out_s: float, pct: int | None, extras: dict | None = None) -> None:
            report(0.95 + 0.04 * ((pct or 0) / 100.0), "正在无损拼接并写入章节…", {"out_s": out_s})

        code, err = _progress_reader(remux_cmd, total, remux_progress, cancel_event)
        if code != 0 or not final_part.exists() or final_part.stat().st_size <= 1024:
            raise ExportError(f"多段拼接后写入字幕/章节失败：{tail(err, 1600) or f'ffmpeg 退出码 {code}'}")
        final_part.replace(out_path)

        if on_progress is not None:
            on_progress(1.0, "成片已导出", {})
        result = {
            "path": str(out_path),
            "name": out_path.name,
            "size": out_path.stat().st_size,
            "elapsed": round(time.time() - started, 2),
            "width": plan.width,
            "height": plan.height,
            "video_bitrate": plan.video_bitrate,
            "audio_bitrate": plan.audio_bitrate,
            "duration": round(total, 3),
            "mode": options.mode,
            "track": options.track,
            "lang": options.lang,
            "resolution": options.resolution,
            "actual_resolution": min(plan.width, plan.height),
            "preset": options.preset,
            "rate_control": plan.rate_control,
            "quality": plan.quality,
            "crf": plan.crf,
            "vt_quality": plan.vt_quality,
            "aspect": plan.aspect,
            "fit_mode": plan.fit_mode,
            "codec": plan.codec,
            "color_space": plan.color_space,
            "tonemap_hdr": plan.tonemap_hdr,
            "performance": plan.performance,
            "container": plan.container,
            "subtitle_count": len(merged_cues),
            "chapters": len(plan.chapters),
            "clip": dict(plan.clip),
            "segments": [seg.to_dict() for seg in seg_list],
            "output_count": 1,
            "skipped": 0,
            "style": options.style.to_dict() if options.mode == "burn" else {},
        }
        if options.export_srt:
            try:
                with obs.stage("export.srt", cues=len(merged_cues), mode="batch"):
                    srt_out = _unique_path(out_dir / f"{media_path.stem}{tag and '.' + tag or ''}.srt")
                    srt_cues = (
                        bilingual_entries(merged_cues, merged_texts)
                        if options.track == "both"
                        else merged_cues
                    )
                    srt_out.write_text(cues_to_srt(srt_cues), encoding="utf-8")
                    result["srt_path"] = str(srt_out)
            except OSError as exc:
                # 同单段导出：成片成功即算成功，但必须留痕并清掉路径。
                log.warning("成片已导出，但附带 SRT 写入失败（批量） | %s", exc)
                result.pop("srt_path", None)
                result["srt_error"] = str(exc)
        return result
    finally:
        try:
            import shutil

            shutil.rmtree(tmpdir, ignore_errors=True)
        except Exception as exc:  # noqa: BLE001 - 临时目录清不掉不影响交付物
            log.debug("清理导出临时目录失败 | %s", exc)


def run_export_batch(
    media_path: Path,
    cues: list[SubtitleCue],
    info: SourceInfo,
    options: ExportOptions,
    out_dir: Path,
    *,
    translation_texts: list[str] | None = None,
    chapters: list[ChapterMark] | None = None,
    on_progress=None,
    cancel_event=None,
) -> dict:
    """按章拆分为多个独立文件：逐段调用单段编码，按各章时长加权聚合总进度。

    严格遵守单槽任务纪律——所有子任务都在同一个导出任务内顺序执行；取消时
    **已完成的整章文件保留落盘**并在结果 `outputs` 里列出，未完成的那一章清掉半成品。
    """
    options.validate()
    if not cues:
        raise ExportError("当前没有字幕，先转写或导入一份再导出")
    seg_list = options.plans_segments(info.duration)
    if len(seg_list) < 2:
        # 只有一段时退化成普通单段导出（不做无意义的「1 个文件批量」）。
        return run_export(
            media_path,
            cues,
            info,
            options,
            out_dir,
            translation_texts=translation_texts,
            chapters=chapters,
            on_progress=on_progress,
            cancel_event=cancel_event,
        )
    media_path = Path(media_path)
    out_dir = Path(out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    plan = plan_export(info, options, list(chapters or []))
    total_weight = max(0.001, sum(seg.duration for seg in seg_list))
    started = time.time()
    outputs: list[dict] = []
    done_weight = 0.0

    for index, seg in enumerate(seg_list):
        if is_shutting_down() or (cancel_event is not None and cancel_event.is_set()):
            raise CommandCancelled([ffmpeg_bin()])
        label = seg.label or f"第 {index + 1} 章"
        base = done_weight / total_weight
        span = seg.duration / total_weight

        def seg_progress(ratio: float, stage: str, extra: dict | None = None) -> None:
            if on_progress is None:
                return
            overall = base + max(0.0, min(1.0, ratio)) * span
            payload = dict(extra or {})
            payload.update(
                batch_index=index + 1,
                batch_total=len(seg_list),
                current_label=label,
            )
            on_progress(
                overall,
                f"第 {index + 1}/{len(seg_list)} 章 · {label}（总进度 {int(overall * 100)}%）",
                payload,
            )

        one_options = replace(
            options,
            segments=[],
            split_by_chapter=False,
            clip_start=seg.start,
            clip_end=seg.end,
            clip_label=seg.label or "",
        )
        srt_out_dir = out_dir
        one = _run_export_one(
            media_path,
            cues,
            info,
            one_options,
            srt_out_dir,
            translation_texts=translation_texts,
            chapters=list(chapters or []),
            on_progress=seg_progress,
            cancel_event=cancel_event,
            window=ClipWindow(start=seg.start, end=seg.end),
            # 章序前缀让访达里天然按章排序（`01-` / `02-`），不再靠标题的字典序。
            tag=f"{index + 1:02d}-{clip_tag(seg.start, seg.end, seg.label or '') or clock_label(seg.start)}",
        )
        one["label"] = label
        one["batch_index"] = index + 1
        outputs.append(one)
        done_weight += seg.duration
        if on_progress is not None:
            on_progress(
                min(1.0, done_weight / total_weight),
                f"已完成第 {index + 1}/{len(seg_list)} 章",
                {"batch_index": index + 1, "batch_total": len(seg_list), "current_label": label},
            )

    first = outputs[0]
    result = dict(first)
    result.update(
        segments=[seg.to_dict() for seg in seg_list],
        outputs=outputs,
        output_count=len(outputs),
        elapsed=round(time.time() - started, 2),
        size=sum(int(item.get("size") or 0) for item in outputs),
        subtitle_count=sum(int(item.get("subtitle_count") or 0) for item in outputs),
        chapters=sum(int(item.get("chapters") or 0) for item in outputs),
        clip={**dict(first.get("clip") or {}), "split_by_chapter": True},
        performance=plan.performance,
    )
    if on_progress is not None:
        on_progress(1.0, f"已按章导出 {len(outputs)} 个文件", {})
    return result


def _lang_code(lang: str, track: str) -> str:
    if track == "source":
        return "jpn"
    value = (lang or "").lower()
    if value.startswith("zh-hant") or value.startswith("zh-tw"):
        return "chi"
    if value.startswith("zh"):
        return "zho"
    if value.startswith("en"):
        return "eng"
    if value.startswith("ko"):
        return "kor"
    if value.startswith("ja"):
        return "jpn"
    return "und"
