"""成片导出规划、源片探测与体积/耗时估算（2026-12-14 从 video_export.py 抽离，红线 11）。

包含常量表、`ExportError` / `SourceInfo` / `ExportOptions` / `ExportPlan`、
`probe_source` / `plan_export` / `estimate_output_size` / `estimate_speed_x`。
`core/video_export.py` 原样再导出所有符号，外部 import 路径与行为零变化。
"""

from __future__ import annotations

import platform
import tempfile
from dataclasses import dataclass, field
from pathlib import Path

from . import export_codec, export_compose, export_container, export_still
from .chapters import ChapterMark, layout_chapters
from .clip_range import (
    ClipSegment,
    ClipWindow,
    clip_tag,
    clip_window,
    coalesce_adjacent_segments,
    normalize_segments,
    segments_tag,
    shift_chapters_for_segments,
    shift_chapters_to_clip,
)
from .paths import ffmpeg_bin, ffprobe_bin
from .procutil import CommandTimeout, run_command
from .video_export_render import (
    SubtitleStyle,
    _ensure_style_font,
    _pillow_available,
    default_style,
)


def _clock_text(seconds: float) -> str:
    total = max(0.0, float(seconds))
    return f"{int(total // 3600):d}:{int(total % 3600 // 60):02d}:{total % 60:05.2f}"

compose_video_filter = export_compose.compose_video_filter
_even = export_compose.even
_ratios_close = export_compose.ratios_close
_base_bitrate_for_pixels = export_codec._base_bitrate_for_pixels
compute_video_bitrate = export_codec.compute_video_bitrate
quality_to_crf = export_codec.quality_to_crf
quality_to_vt_q = export_codec.quality_to_vt_q
performance_budget = export_codec.performance_budget
_encoder_args = export_codec.encoder_args
PERFORMANCE_PROFILES: dict[str, dict] = export_codec.PERFORMANCE_PROFILES
PRESETS: dict[str, dict] = export_codec.PRESETS
RATE_CONTROLS = export_codec.RATE_CONTROLS
DEFAULT_RATE_CONTROL = export_codec.DEFAULT_RATE_CONTROL
QUALITY_RANGE = export_codec.QUALITY_RANGE
DEFAULT_QUALITY = export_codec.DEFAULT_QUALITY
DEFAULT_BITRATE_KBPS = export_codec.DEFAULT_BITRATE_KBPS
BITRATE_RANGE_KBPS = export_codec.BITRATE_RANGE_KBPS
_BITRATE_LADDER = export_codec.BITRATE_LADDER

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


MODES = {"burn", "soft", "copy"}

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
    # 全部音轨（E9）：`[{index, codec, lang, title, channels, bitrate}]`，界面按需露出选轨。
    audio_streams: list[dict] = field(default_factory=list)
    # 静态封面（D4）：纯音频 + 封面图时由 `server/routes_export.py` 装配成
    # `has_video=True` 的「静止画面源」，走 `core/export_still.py` 的低码率高清管线。
    is_still_image: bool = False
    cover_path: str = ""
    cover_fit: str = "cover"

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
            "audio_streams": list(self.audio_streams),
            "is_still_image": self.is_still_image,
            "cover_path": self.cover_path,
            "cover_fit": self.cover_fit,
        }


@dataclass(slots=True)
class ExportOptions:
    mode: str = "burn"
    track: str = "source"
    lang: str = ""
    resolution: str = "1080p"
    # 感知画质档位（compact / standard / high / near_lossless / archive）；
    # 旧 key（small / balanced / high / ultra）由 `export_codec.resolve_preset()` 平滑映射。
    preset: str = "standard"
    # 画幅比例（source / 9:16 / 16:9 / 3:4 / 4:5 / 1:1）与构图填充（cover / blur / pad）
    aspect: str = "source"
    fit_mode: str = "cover"
    # 编码格式（h264 / hevc）
    codec: str = "h264"
    # 编码引擎（auto = 智能推荐；hardware = 强制 VideoToolbox；software = 强制软编）
    encoder_engine: str = export_codec.ENGINE_AUTO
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
    include_chapter_points: bool = True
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
    # 容器 / 音轨 / 音频编码（E9）：默认值全部等于旧行为。
    container: str = export_container.DEFAULT_CONTAINER
    audio_track: str = export_container.DEFAULT_AUDIO_TRACK
    audio_codec: str = export_container.DEFAULT_AUDIO_CODEC
    # 帧率（E8）：source = 不碰；cap_30 / cap_24 = 只降不升；30 / 60 = 强制。
    fps_mode: str = export_codec.DEFAULT_FPS_MODE
    cfr: bool = False
    # 文件名（E5）：`output_name` 是整名（单文件）；`name_template` 是带占位符的模板。
    # 都留空 = 历史默认模板（见 `core/export_filename.py`）。
    output_name: str = ""
    name_template: str = ""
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

    def validate(
        self,
        *,
        is_still_image: bool = False,
        bitrate_range: tuple[int, int] | None = None,
    ) -> None:
        if self.mode not in MODES:
            raise ExportError(f"未知导出模式：{self.mode}")
        if self.track not in ("source", "target", "both", "none"):
            raise ExportError(f"未知字幕轨：{self.track}")
        if self.resolution not in RESOLUTIONS:
            raise ExportError(f"未知分辨率：{self.resolution}")
        if not export_codec.is_quality_tier(self.preset):
            raise ExportError(f"未知画质档位：{self.preset}")
        if self.encoder_engine not in export_codec.ENCODER_ENGINES:
            raise ExportError(f"未知编码引擎：{self.encoder_engine}")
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
            low_kbps, high_kbps = (
                bitrate_range
                if bitrate_range is not None
                else (
                    export_still.STILL_BITRATE_RANGE_KBPS
                    if is_still_image
                    else BITRATE_RANGE_KBPS
                )
            )
            if not (low_kbps <= int(self.bitrate_kbps) <= high_kbps):
                raise ExportError(
                    f"平均码率必须在 {low_kbps}–{high_kbps} kbps 之间（留空则按档位自动）"
                )
        if self.color_space not in COLOR_SPACES:
            raise ExportError(f"未知色彩空间策略：{self.color_space}")
        if self.container not in export_container.CONTAINERS:
            raise ExportError(f"未知容器：{self.container}")
        if self.audio_track not in export_container.AUDIO_TRACKS and not str(self.audio_track).isdigit():
            raise ExportError(f"未知音轨选择：{self.audio_track}")
        if self.audio_codec not in export_container.AUDIO_CODECS:
            raise ExportError(f"未知音频编码：{self.audio_codec}")
        if self.fps_mode not in export_codec.FPS_MODES:
            raise ExportError(f"未知帧率策略：{self.fps_mode}")
        if self.performance not in PERFORMANCE_PROFILES:
            raise ExportError(f"未知性能档位：{self.performance}")
        if self.segments:
            # 多段模式下 window() 只做归并，真正的合法性由归一化后是否还有段决定。
            if not normalize_segments(self.segments):
                raise ExportError("所选章节范围都太短或超出片尾，没有可导出的片段")
        else:
            self.window()
        self.style.validate()
        if self.track not in ("source", "none") and not self.lang.strip():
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
    # 感知档位与编码引擎（Wave 5）：界面据此显示「H.265 硬编 · VT CQ 72 + 空间 AQ」。
    quality_tier: str = "standard"
    encoder_requested: str = export_codec.ENGINE_AUTO
    encoder_engine: str = export_codec.ENGINE_AUTO
    encoder_label: str = ""
    vt_spatial_aq: bool = False
    ten_bit: bool = False
    # ABR 防呆：原片真实码率、当前 bpp、安全区间与健康度（界面据此给警告 / 一键修正）。
    source_video_bitrate: int = 0
    bitrate_bpp: float = 0.0
    bitrate_health: str = "ok"
    safe_min_kbps: int = 0
    safe_max_kbps: int = 0
    bitrate_hint: str = ""
    # 静态封面（D4）：界面据此显示「静态封面模式 · 10fps / 10s GOP 低码率高清优化」，
    # 并把 ABR 输入框的下限从 300 kbps 放开到 80 kbps。
    is_still_image: bool = False
    still_fps: float = 0.0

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
            "quality_tier": self.quality_tier,
            "encoder_requested": self.encoder_requested,
            "encoder_engine": self.encoder_engine,
            "encoder_label": self.encoder_label,
            "vt_spatial_aq": self.vt_spatial_aq,
            "ten_bit": self.ten_bit,
            "source_video_bitrate": self.source_video_bitrate,
            "bitrate_bpp": self.bitrate_bpp,
            "bitrate_health": self.bitrate_health,
            "safe_min_kbps": self.safe_min_kbps,
            "safe_max_kbps": self.safe_max_kbps,
            "bitrate_hint": self.bitrate_hint,
            "is_still_image": self.is_still_image,
            "still_fps": self.still_fps,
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
    info.audio_streams = export_container.collect_audio_streams(data.get("streams") or [])
    return info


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



# 可以原样塞进 MP4 的音频编码：已经是这些就不必再解码重编一遍。
_COPYABLE_AUDIO = {"aac", "mp3", "ac3", "eac3", "alac"}
# MKV 能装的更多（D4 §4.2.5）：纯音频源常见 flac / opus，装进 MKV 时同样可以直通，
# 无损保留原声、零耗时——只在 MP4 里才必须转 AAC。
_COPYABLE_AUDIO_MKV = _COPYABLE_AUDIO | {"flac", "opus", "vorbis", "dts", "truehd"}


def selected_audio_streams(info: "SourceInfo", audio_track: str = "auto") -> list[dict]:
    """根据 `audio_track` 返回实际会导出的音轨列表。"""
    mode = str(audio_track or export_container.DEFAULT_AUDIO_TRACK).strip().lower()
    if mode in ("none", "no", "mute"):
        return []
    streams = list(info.audio_streams or [])
    if streams:
        if mode in ("all", "keep"):
            return streams
        if mode.isdigit():
            idx = int(mode)
            return [streams[idx]] if 0 <= idx < len(streams) else []
        return [streams[0]]
    if info.has_audio:
        return [{"index": 0, "codec": info.audio_codec, "bitrate": info.audio_bitrate}]
    return []


def source_audio_copyable(info: "SourceInfo", container: str = "", audio_track: str = "auto") -> bool:
    """所选源音轨能否全部 `-c:a copy` 直通（MP4 / MKV 各自白名单）。"""
    mode = str(audio_track or export_container.DEFAULT_AUDIO_TRACK).strip().lower()
    if mode in ("none", "no", "mute"):
        return False
    selected = selected_audio_streams(info, audio_track)
    if not selected:
        return False
    allowed = _COPYABLE_AUDIO_MKV if str(container or "").lower() == "mkv" else _COPYABLE_AUDIO
    return all(str(s.get("codec") or "").strip().lower() in allowed for s in selected)


def _estimate_audio_bitrate(
    source: SourceInfo,
    options: ExportOptions,
    container: str,
    *,
    short_side: int = 1080,
) -> int:
    """按选轨与音频编码策略估算目标音频总码率（bps）。"""
    mode = str(options.audio_track or export_container.DEFAULT_AUDIO_TRACK).strip().lower()
    if mode in ("none", "no", "mute") or options.audio_codec in ("none", "no"):
        return 0
    audio_tracks = selected_audio_streams(source, options.audio_track)
    if not audio_tracks:
        return 0
    if options.audio_codec in ("aac128", "aac192"):
        per_track = 128_000 if options.audio_codec == "aac128" else 192_000
        return per_track * len(audio_tracks)
    fallback_per_track = 192_000 if short_side >= 720 else 128_000
    if source_audio_copyable(source, container, options.audio_track):
        total = sum(int(s.get("bitrate") or 0) for s in audio_tracks)
        if total > 0:
            return total
    return fallback_per_track * len(audio_tracks)


def plan_export(
    source: SourceInfo,
    options: ExportOptions,
    chapter_marks: list[ChapterMark] | None = None,
) -> ExportPlan:
    options.validate(is_still_image=source.is_still_image)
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
    include_points = True if options.include_chapter_points else None
    point_prefix = "◆ " if options.include_chapter_points else ""
    chapters = (
        [
            chapter.to_dict()
            for chapter in layout_chapters(
                clip_marks, timeline, include_points=include_points, point_prefix=point_prefix
            )
        ]
        if (options.write_chapters and marks)
        else []
    )
    if not source.has_video or source.width <= 0 or source.height <= 0:
        raise ExportError(
            "纯音频文件请先在核对台（或导出页预览区）选择一张封面图，再导出视频；"
            "也可直接切到「导出字幕」导出 SRT / ASS。"
        )
    if source.is_still_image and options.mode == "copy":
        raise ExportError(
            "静态封面合成视频需要编码视频流，不支持「仅封装（不重编码）」；"
            "请改用「烧录硬字幕」或「软字幕」。"
        )
    if options.mode == "burn" and options.track != "none":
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
    track_mode = str(options.audio_track or export_container.DEFAULT_AUDIO_TRACK).strip().lower()
    if track_mode in ("none", "no", "mute") or options.audio_codec in ("none", "no"):
        copy_audio_codecs: list[str] = []
    elif options.audio_codec in ("aac128", "aac192"):
        copy_audio_codecs = ["aac"]
    else:
        chosen = selected_audio_streams(source, options.audio_track)
        copy_audio_codecs = (
            [str(s.get("codec") or "") for s in chosen]
            if chosen
            else ([source.audio_codec] if source.has_audio else [])
        )
    container, ext, container_warnings = export_container.resolve_container(
        options.mode,
        options.container,
        video_codec=source.video_codec,
        audio_codec=source.audio_codec,
        has_audio=bool(copy_audio_codecs),
        audio_codecs=copy_audio_codecs,
    )
    warnings.extend(container_warnings)
    if options.mode == "copy":
        height = _even(source.height)
        width = _even(source.width)
        video_bitrate = source.video_bitrate or max(
            1, int(source.size * 8 / max(0.001, source.duration))
        )
        audio_bitrate = _estimate_audio_bitrate(
            source, options, container, short_side=min(width, height)
        )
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
            quality_tier=export_codec.resolve_preset(options.preset),
            encoder_requested=options.encoder_engine,
            encoder_engine="copy",
            encoder_label="无损复制",
            source_video_bitrate=int(video_bitrate),
        )

    width, height, aspect_changed, clamped = compute_target_dimensions(
        source.width, source.height, options.resolution, options.aspect
    )
    tonemap_hdr = bool(source.is_hdr and options.color_space in {"auto", "bt709"})

    quality_mode = options.rate_control == "quality"
    # 画质模式下真正生效的是滑杆值，档位只是它的「最近锚点」；码率模式下档位参与阶梯。
    tier_key = (
        export_codec.nearest_tier(options.quality)
        if quality_mode
        else export_codec.resolve_preset(options.preset)
    )
    engine = export_codec.resolve_engine(
        options.codec, options.rate_control, options.performance, options.encoder_engine
    )
    caps = export_codec.video_toolbox_features()
    ten_bit = export_codec.use_10bit(
        options.codec,
        keep_10bit_hdr=bool(source.is_hdr and not tonemap_hdr and options.codec == "hevc"),
        rate_control=options.rate_control,
        quality=options.quality,
    )
    if quality_mode:
        # CQ：码率不是输入，体积由画面复杂度决定。给 0 而不是编一个数 ——
        # 界面据此显示「体积随画面浮动」，想要数字就走采样试编（/api/export/estimate）。
        video_bitrate = 0
    elif source.is_still_image:
        # 静止画面用独立阶梯（1080p standard ≈ 350 kbps），套动态视频的阶梯会大 10 倍。
        video_bitrate = int(options.bitrate_kbps) * 1000 or export_still.still_bitrate(
            width, height, options.preset, options.codec
        )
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
    audio_bitrate = _estimate_audio_bitrate(
        source, options, container, short_side=short_side
    )
    if not source.has_audio:
        warnings.append("源文件没有音轨，成片将没有声音。")
    if timeline > 0 and not quality_mode:
        estimated = int((video_bitrate + audio_bitrate) * timeline / 8 * 1.01)
    else:
        estimated = 0

    # ABR 防呆（Wave 5）：界面要显示「原片 1080p · 9.8 Mbps」「bpp 0.061 · 安全」，
    # 并在过低 / 过高时给出可执行建议。画质模式下没有目标码率，只给安全区间参考。
    if source.is_still_image:
        safe_min_kbps, safe_max_kbps = export_still.still_safe_bitrate_window(
            width, height, source.fps, codec=options.codec
        )
    else:
        safe_min_kbps, safe_max_kbps = export_codec.safe_bitrate_window(
            width, height, source.fps, codec=options.codec, source_bitrate=source.video_bitrate
        )
    effective_kbps = int(round(video_bitrate / 1000)) if video_bitrate else 0
    bpp = (
        export_codec.bitrate_bpp(effective_kbps, width, height, source.fps)
        if effective_kbps
        else 0.0
    )
    health = "ok"
    # 静止画面的 300 kbps 就是高清，别用动态视频的 bpp 防糊线误报（D4）。
    if not source.is_still_image and not quality_mode and effective_kbps:
        health = export_codec.bitrate_health(
            effective_kbps, width, height, source.fps,
            codec=options.codec, source_bitrate=source.video_bitrate,
        )
    hint = export_codec.bitrate_hint(health, safe_min_kbps, safe_max_kbps)
    if health == "low" and hint:
        warnings.append(hint)
    elif health == "high" and hint:
        warnings.append(hint)
    if ten_bit and options.codec == "hevc":
        warnings.append("H.265 10-bit 已启用：暗部色带更干净，编码体积约 +5%（Apple 生态原生支持）。")

    estimated_seconds = max(2.0, timeline / max(0.4, estimate_speed_x(source, options, plan_size=(width, height), engine=engine))) if timeline else 0.0
    pipeline_hint = (
        "静态封面 · 低码率高清"
        if source.is_still_image
        else export_codec.pipeline_hint(
            options.mode, same_size=not aspect_changed and not tonemap_hdr,
            engine=engine, darwin=platform.system() == "Darwin",
        )
    )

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
        crf=quality_to_crf(options.quality, options.codec) if quality_mode else 0.0,
        vt_quality=quality_to_vt_q(options.codec, options.quality) if quality_mode else 0,
        rate_tag=rate_tag(options, video_bitrate),
        quality_tier=tier_key,
        encoder_requested=options.encoder_engine,
        encoder_engine=engine,
        encoder_label=export_codec.encoder_label(
            options.codec,
            engine,
            options.rate_control,
            options.quality,
            bitrate_kbps=effective_kbps,
            spatial_aq=bool(caps.get("spatial_aq")),
        ),
        vt_spatial_aq=bool(caps.get("spatial_aq")) and engine == export_codec.ENGINE_HARDWARE,
        ten_bit=ten_bit,
        source_video_bitrate=int(source.video_bitrate or 0),
        bitrate_bpp=bpp,
        bitrate_health=health,
        safe_min_kbps=safe_min_kbps,
        safe_max_kbps=safe_max_kbps,
        bitrate_hint=hint,
        is_still_image=source.is_still_image,
        still_fps=export_still.resolve_still_fps(options.fps_mode, source.fps),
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
    samples: list[tuple[float, float]] = []
    if plan.segments:
        segs = [
            (float(s["start"]), float(s["end"]))
            for s in plan.segments
            if float(s.get("end", 0.0)) > float(s.get("start", 0.0))
        ]
        total_seg_dur = sum(end - start for start, end in segs)
        if segs and total_seg_dur > 0:
            for index in range(ESTIMATE_SAMPLES):
                target_pos = total_seg_dur * (index + 0.5) / ESTIMATE_SAMPLES
                acc = 0.0
                for seg_start, seg_end in segs:
                    seg_len = seg_end - seg_start
                    if target_pos <= acc + seg_len or seg_start == segs[-1][0]:
                        local = max(0.0, min(seg_len, target_pos - acc))
                        length = min(sample_len, seg_len)
                        start = seg_start + max(0.0, min(seg_len - length, local - length / 2.0))
                        samples.append((start, length))
                        break
                    acc += seg_len
    else:
        # 片段导出时只在被导出的窗口里采样，别把没导的部分算进来。
        window = plan.clip if plan.clip else {}
        span_start = float(window.get("start") or 0.0)
        span = float(window.get("duration") or timeline)
        source_limit = float(source.duration or 0.0) or span
        for index in range(ESTIMATE_SAMPLES):
            fraction = (index + 0.5) / ESTIMATE_SAMPLES
            start = span_start + max(0.0, span * fraction - sample_len / 2.0)
            start = max(0.0, min(start, max(0.0, min(source_limit, span_start + span) - sample_len)))
            samples.append((start, sample_len))
    if not samples:
        return {"bytes": 0, "sampled_seconds": 0.0, "method": "failed"}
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
        # 试算必须用**真正会跑的编码器**，否则「预计体积」与成片不是同一套参数。
        engine=plan.encoder_engine,
    )
    if source.is_still_image:
        # 静止画面每一帧都一样，按时间轴取三段没有意义：编一段 6 秒就够。
        with tempfile.TemporaryDirectory(prefix="kikusub-estimate-") as tmp:
            try:
                frame = export_still.prepare_cover_frame(
                    source.cover_path, Path(tmp) / "cover.png",
                    dst_w=plan.width, dst_h=plan.height, fit_mode=options.fit_mode,
                )
            except ValueError:
                return {"bytes": 0, "sampled_seconds": 0.0, "method": "failed"}
            return export_still.estimate_still_size(
                frame,
                timeline=timeline,
                audio_bitrate=plan.audio_bitrate,
                encoder_variants=[
                    export_still.apply_still_args(enc, plan.still_fps) for enc in variants
                ],
                fps=plan.still_fps or export_still.STILL_DEFAULT_FPS,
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
        for index, (start, length) in enumerate(samples):
            target = Path(tmp) / f"sample{index}.mp4"
            if target.exists():
                target.unlink()
            ok = False
            for encoder in variants:
                cmd = [
                    ffmpeg_bin(), "-y", "-nostdin", "-hide_banner", "-loglevel", "error",
                    "-ss", f"{start:.3f}", "-t", f"{length:.3f}",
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
                    total_seconds += length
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


def _baseline_speed_x(
    mode: str, codec: str, performance: str, engine: str = export_codec.ENGINE_AUTO
) -> float:
    """本机实测基准倍速（M4 Pro / FFmpeg 9.0.2，1080p 同尺寸 SDR）。

    **必须按「实际引擎」分表**：Wave 5 起 H.264 画质优先默认走软编（5.7×），
    而强制硬编是 8.3×；H.265 强制软编只有 1.8×（x265 medium），拿 8.2× 去估
    会把「预计 2 分钟」写成「预计 15 秒」。数字来自 `tools/eval/bench_export.py`
    与补充的强制引擎实测（`docs/export-benchmark-2026-12.md` §5.4），
    改编码参数之后必须重新跑基准并同步这里。
    """
    resolved = (
        engine
        if engine in (export_codec.ENGINE_HARDWARE, export_codec.ENGINE_SOFTWARE)
        else export_codec.resolve_engine(codec, "quality", performance, engine)
    )
    # 键 = (mode, codec, engine)；值 = [quiet, balanced, max]
    table = {
        ("soft", "h264", "hardware"): (8.3, 8.3, 8.3),
        ("soft", "h264", "software"): (9.6, 5.7, 5.7),
        ("soft", "hevc", "hardware"): (7.3, 8.2, 8.5),
        ("soft", "hevc", "software"): (2.0, 1.8, 1.6),
        ("burn", "h264", "hardware"): (8.4, 8.4, 8.4),
        ("burn", "h264", "software"): (9.6, 6.3, 6.2),
        ("burn", "hevc", "hardware"): (8.0, 8.1, 8.2),
        ("burn", "hevc", "software"): (2.0, 1.8, 1.6),
        ("copy", "h264", "hardware"): (200.0, 200.0, 200.0),
        ("copy", "hevc", "hardware"): (200.0, 200.0, 200.0),
    }
    row = table.get((mode, codec, resolved), (5.0, 5.0, 5.0))
    index = {"quiet": 0, "balanced": 1, "max": 2}.get(performance, 1)
    return row[index]


def estimate_speed_x(
    info: "SourceInfo",
    options: "ExportOptions",
    *,
    plan_size: tuple[int, int],
    engine: str = export_codec.ENGINE_AUTO,
) -> float:
    """估算实际倍速（× 片长），按模式 / 编码 / **引擎** / 分辨率 / HDR 逐层打折。"""
    if info.is_still_image:
        # 静止画面实测 17–18×（libx264 -tune stillimage 10fps），按 15× 保守估。
        return export_still.STILL_SPEED_X
    speed = _baseline_speed_x(options.mode, options.codec, options.performance, engine)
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

