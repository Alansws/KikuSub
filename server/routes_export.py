"""成片导出路由：规划与任务创建。

真正干活的是 ``core.video_export``；这里只做参数校验、取当前会话的字幕/译文，
以及把单槽任务交给 ``JobManager``。
"""

from __future__ import annotations

import asyncio
import hashlib
import logging
from dataclasses import replace
from pathlib import Path

from fastapi import APIRouter, Depends, HTTPException, Request, Response
from pydantic import BaseModel, Field

from core import (
    export_codec, export_container, export_filename, export_presets, export_still, fonts, proxy,
    video_export,
)
from core import settings as settings_store
from core.i18n import pack_bilingual_text
from core.paths import ffmpeg_bin
from core.procutil import run_command

from .deps import get_session, peek_request_project, request_actor, settings_path
from .errors import ApiError
from .jobs import JobConflict, JobManager
from .media import MediaError
from .security import require_token
from .sessions import Session

router = APIRouter(tags=["export"], dependencies=[Depends(require_token)])
log = logging.getLogger("kikusub.server")


class SubtitleStylePayload(BaseModel):
    """烧录样式。字段范围由核心的``from_mapping``再夹紧一次。"""

    preset: str = "fansub"
    font: str = Field(default="pingfang", max_length=40)
    weight: str = Field(default="bold", pattern="^(regular|medium|bold)$")
    size: float = Field(default=1.0, ge=0.7, le=1.6)
    outline: float = Field(default=1.0, ge=0.0, le=2.4)
    shadow: bool = True
    position: str = Field(default="bottom", pattern="^(bottom|top)$")
    margin: float = Field(default=4.5, ge=1.0, le=14.0)
    fill: str = Field(default="#FFFFFF", pattern="^#[0-9a-fA-F]{6}$")
    outline_color: str = Field(default="#000000", pattern="^#[0-9a-fA-F]{6}$")
    secondary_scale: float = Field(default=0.78, ge=0.55, le=1.10)
    secondary_fill: str = Field(default="#E6E6E6", pattern="^#[0-9a-fA-F]{6}$")
    # 双语副行（日文原文）字体：`auto` = 按主字体风格自动配对（Wave 4 / W4-3）。
    secondary_font: str = Field(default="auto", max_length=40)
    glow: bool = False
    glow_color: str = Field(default="#CC22C8", pattern="^#[0-9a-fA-F]{6}$")
    glow_radius: float = Field(default=1.0, ge=0.0, le=2.4)


class SegmentPayload(BaseModel):
    """多章节导出的一段原片窗口（秒）。`chapter_id` 只用于回显与文件名标签。"""

    start: float = 0.0
    end: float = 0.0
    label: str = ""
    chapter_id: str = ""


class ExportRequest(BaseModel):
    media_id: str
    mode: str = Field(default="burn", pattern="^(burn|soft|copy)$")
    track: str = Field(default="source", pattern="^(source|target|both|none)$")
    lang: str = ""
    resolution: str = Field(default="1080p", pattern="^(source|2160p|1440p|1080p|720p|480p)$")
    preset: str = Field(
        default="standard",
        pattern="^(compact|standard|high|near_lossless|archive|small|balanced|ultra)$",
    )
    aspect: str = Field(default="source", pattern="^(source|9:16|16:9|3:4|4:5|1:1)$")
    fit_mode: str = Field(default="cover", pattern="^(cover|blur|pad)$")
    codec: str = Field(default="h264", pattern="^(h264|hevc)$")
    # 编码引擎策略（Wave 5）：auto = 智能推荐；hardware = 强制 VideoToolbox；software = 强制软编。
    encoder_engine: str = Field(default="auto", pattern="^(auto|hardware|software)$")
    # 码控两态：quality = 恒定质量（默认，体积随画面浮动）；bitrate = 平均码率。
    rate_control: str = Field(default="quality", pattern="^(quality|bitrate)$")
    # 统一画质刻度 0–100（高 = 好）；安全区间 1–100 只映射 RF 25.0→15.5 / VT q 58→84。
    quality: float = Field(default=38.0, ge=0.0, le=100.0)
    # 平均码率（kbps）；0 = 按档位阶梯自动（旧算法，向后兼容）。
    bitrate_kbps: int = Field(default=0, ge=0, le=100_000)
    color_space: str = Field(default="auto", pattern="^(auto|bt709|keep)$")
    performance: str = Field(default="balanced", pattern="^(quiet|balanced|max)$")
    export_srt: bool = True
    # 有章节 / 时刻点标记时写入容器（ffmetadata + -map_chapters）。
    write_chapters: bool = True
    include_chapter_points: bool = True
    # 片段范围（0 / 0 = 全片）：只导出这一段，字幕与章节平移到 0 起。
    clip_start: float = 0.0
    clip_end: float = 0.0
    # 文件名里的范围标签（章节标题）；留空时按时间范围生成。
    clip_label: str = ""
    # 多选章节：有序的多段原片窗口。为空时回退读 clip_start / clip_end（100% 向后兼容）。
    segments: list[SegmentPayload] = Field(default_factory=list)
    # 按章拆分为多个文件（仅当规划出 ≥ 2 段时生效）。
    split_by_chapter: bool = False
    # 用户可在导出面板里临时换目录；空值跟随设置里的成片目录。
    out_dir: str = ""
    # 容器 / 音轨 / 音频编码（E9）：默认值等于旧行为（自动 / 主音轨 / 可直通则直通）。
    container: str = Field(default="auto", pattern="^(auto|mp4|mkv)$")
    audio_track: str = Field(default="auto", pattern="^(auto|all|none|[0-9]{1,2})$")
    audio_codec: str = Field(default="auto", pattern="^(auto|aac192|aac128|none)$")
    # 帧率（E8）：source = 不碰；cap_30 / cap_24 只降不升；30 / 60 强制。
    fps_mode: str = Field(default="source", pattern="^(source|cap_30|cap_24|30|60)$")
    cfr: bool = False
    # 输出文件名（E5）：整名优先，其次模板（`{stem}` / `{res}` / `{codec}` …）。
    output_name: str = Field(default="", max_length=180)
    name_template: str = Field(default="", max_length=180)
    style: SubtitleStylePayload = Field(default_factory=SubtitleStylePayload)


class PlanRequest(ExportRequest):
    pass


class StylePreviewRequest(BaseModel):
    media_id: str = ""
    at: float | None = None
    text: str = Field(default="", max_length=120)
    width: int = Field(default=1280, ge=180, le=1920)
    height: int = Field(default=720, ge=180, le=1920)
    fit_mode: str = Field(default="cover", pattern="^(cover|blur|pad)$")
    color_space: str = Field(default="auto", pattern="^(auto|bt709|keep)$")
    # True 时裁出字幕附近的一条特写，方便看清字重与描边细节。
    zoom: bool = False
    # 预览样本文案跟随导出轨：双语时渲染两行，和成片一致。
    track: str = Field(default="source", pattern="^(source|target|both)$")
    lang: str = ""
    style: SubtitleStylePayload = Field(default_factory=SubtitleStylePayload)



def _out_dir(request: Request, raw: str = "") -> Path:
    text = (raw or "").strip()
    if text:
        target = Path(text).expanduser()
        if not target.is_absolute():
            raise HTTPException(status_code=422, detail="导出位置必须使用绝对路径")
        return target.resolve()
    current = settings_store.load_settings(settings_path(request))
    return settings_store.resolve_video_export_dir(
        current, Path(request.app.state.config.output_dir)
    )


def _media_info(request: Request, media_id: str):
    try:
        return request.app.state.media.get(media_id)
    except MediaError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc


def _project_dir_for_export(info, request: Request) -> Path | None:
    session = peek_request_project(request)
    if session is not None and getattr(session, "project_dir", ""):
        return Path(session.project_dir)
    registry = getattr(request.app.state, "project_registry", None)
    if registry is not None:
        entry = registry.find_by_media_path(info.path)
        if entry is not None:
            return registry.project_dir(entry.project_id)
    return None


def _source(info, request: Request) -> video_export.SourceInfo:
    base = _plain_source(info)
    if base.has_video:
        return base
    # 纯音频 + 已绑定封面图（D4）：装配成「静止画面源」，走 export_still 的低码率
    # 高清管线。没有封面图时保持 has_video=False，由 plan_export 给出可执行的提示。
    meta = proxy.read_monitor_meta(
        info.path,
        Path(request.app.state.config.output_dir),
        project_dir=_project_dir_for_export(info, request),
    )
    if meta is None or meta["visual"] != "image":
        return base
    try:
        cover_w, cover_h = export_still.probe_cover_image(meta["source"])
    except ValueError:
        return base
    return replace(
        base,
        has_video=True,
        is_still_image=True,
        cover_path=str(meta["source"]),
        cover_fit=meta["fit"],
        width=export_still.even(cover_w),
        height=export_still.even(cover_h),
        fps=export_still.STILL_DEFAULT_FPS,
        video_codec="stillimage",
        video_bitrate=0,
    )


def _plain_source(info) -> video_export.SourceInfo:
    return video_export.SourceInfo(
        width=int(info.video_width or 0),
        height=int(info.video_height or 0),
        duration=float(info.duration or 0.0),
        video_bitrate=int(info.video_bitrate or 0),
        audio_bitrate=0,
        video_codec=str(info.video_codec or ""),
        audio_codec=str(info.audio_codec or ""),
        has_video=bool(info.has_video),
        has_audio=bool(info.audio_codec),
        size=int(info.size or 0),
        container=info.suffix,
        rotation=int(getattr(info, "video_rotation", 0) or 0),
        fps=float(getattr(info, "video_fps", 0.0) or 0.0),
        pix_fmt=str(getattr(info, "pix_fmt", "") or ""),
        color_space=str(getattr(info, "color_space", "") or ""),
        color_transfer=str(getattr(info, "color_transfer", "") or ""),
        color_primaries=str(getattr(info, "color_primaries", "") or ""),
        is_hdr=bool(getattr(info, "is_hdr", False)),
        hdr_format=str(getattr(info, "hdr_format", "") or ""),
        audio_streams=list(getattr(info, "audio_streams", []) or []),
    )


def _style(payload: SubtitleStylePayload) -> video_export.SubtitleStyle:
    style = video_export.SubtitleStyle.from_mapping(payload.model_dump())
    try:
        style.validate()
    except video_export.ExportError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    return style


def _options(payload: ExportRequest) -> video_export.ExportOptions:
    return video_export.ExportOptions(
        mode=payload.mode,
        track=payload.track,
        lang=payload.lang.strip(),
        resolution=payload.resolution,
        preset=payload.preset,
        aspect=payload.aspect,
        fit_mode=payload.fit_mode,
        codec=payload.codec,
        encoder_engine=payload.encoder_engine,
        rate_control=payload.rate_control,
        quality=float(payload.quality),
        bitrate_kbps=int(payload.bitrate_kbps),
        color_space=payload.color_space,
        performance=payload.performance,
        export_srt=payload.export_srt,
        write_chapters=payload.write_chapters,
        include_chapter_points=payload.include_chapter_points,
        clip_start=payload.clip_start,
        clip_end=payload.clip_end,
        clip_label=payload.clip_label.strip(),
        segments=[
            video_export.ClipSegment(
                start=float(seg.start),
                end=float(seg.end),
                label=str(seg.label or "").strip(),
                chapter_id=str(seg.chapter_id or "").strip(),
            )
            for seg in payload.segments
        ],
        split_by_chapter=bool(payload.split_by_chapter),
        container=payload.container,
        audio_track=payload.audio_track,
        audio_codec=payload.audio_codec,
        fps_mode=payload.fps_mode,
        cfr=bool(payload.cfr),
        output_name=payload.output_name.strip(),
        name_template=payload.name_template.strip(),
        style=_style(payload.style),
    )


def _translation_texts(session: Session, track: str, lang: str) -> list[str] | None:
    if track in ("source", "none"):
        return None
    if not lang:
        raise HTTPException(status_code=422, detail="导出译文时必须指定语种")
    track_data = session.translations.get(lang)
    if track_data is None:
        raise HTTPException(status_code=409, detail=f"还没有 {lang} 的译文可用")
    return list(track_data.texts)


def _planned_filename(info, source, options, plan) -> str:
    """预览即将生成的最终文件名（多章拆分时是首章示例）。

    与落盘共用 `core/export_filename.py`：预览说叫什么，磁盘上就是什么。
    """
    stem = Path(str(getattr(info, "path", "") or "")).stem or "output"
    parts = export_filename.export_parts(
        mode=options.mode,
        resolution=options.resolution,
        width=plan.width,
        height=plan.height,
        aspect=options.aspect,
        codec=options.codec,
        rate_tag=plan.rate_tag,
        preset=options.preset,
        resolutions=video_export.RESOLUTIONS,
    )
    chapter = ""
    if options.split_by_chapter and plan.segments:
        chapter = ".01"
    return export_filename.compose_filename(
        **parts,
        stem=stem,
        track=export_filename.track_suffix(options.track, options.lang),
        chapter=chapter,
        ext=".mkv" if plan.container == "mkv" else ".mp4",
        template=options.name_template,
        output_name=options.output_name,
    )


class PresetSaveRequest(BaseModel):
    """保存 / 更新一条导出预设。`id` 为空 = 新建。"""

    id: str = Field(default="", max_length=64)
    name: str = Field(default="", max_length=80)
    note: str = Field(default="", max_length=200)
    config: dict = Field(default_factory=dict)


def _preset_store() -> export_presets.ExportPresetStore:
    return export_presets.ExportPresetStore()


@router.get("/api/export/presets")
def export_presets_list() -> dict:
    """出厂预设 + 用户预设（与转写 `presets.json` 完全隔离）。"""
    store = _preset_store()
    return {"presets": store.list(), "load_error": store.load_error}


@router.post("/api/export/presets", status_code=201)
def export_presets_save(payload: PresetSaveRequest) -> dict:
    try:
        preset = _preset_store().save(
            name=payload.name, note=payload.note, config=payload.config, preset_id=payload.id
        )
    except export_presets.ExportPresetError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    return {"preset": preset, "presets": _preset_store().list()}


@router.delete("/api/export/presets/{preset_id}")
def export_presets_delete(preset_id: str) -> dict:
    try:
        removed = _preset_store().delete(preset_id)
    except export_presets.ExportPresetError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    if not removed:
        raise HTTPException(status_code=404, detail="找不到这条导出预设")
    return {"presets": _preset_store().list()}


@router.get("/api/export/options")
def export_options() -> dict:
    return {
        "modes": [
            {"key": "burn", "label": "烧录硬字幕", "hint": "字幕画进画面，任何播放器都能看；需要重新编码。"},
            {"key": "soft", "label": "软字幕 MP4", "hint": "字幕作为独立轨封装，可开关；同样按所选分辨率/码率编码。"},
            {"key": "copy", "label": "仅封装（不重编码）", "hint": "视频/音频原样复制，几秒完成；画质无损，体积接近源文件。"},
        ],
        "presets": [
            {"key": key, **value} for key, value in video_export.PRESETS.items()
        ],
        # 旧档位 key → 新档位（Wave 5 换成 5 档感知档位；历史快照 / CLI 仍能照常发旧 key）。
        "legacy_presets": dict(video_export.export_codec.LEGACY_PRESET_ALIASES),
        # 码控能力表（前端不再硬编码刻度）：两态 + 各编码器的原生刻度名与方向。
        "rate_controls": [
            {
                "key": "quality",
                "label": "画质优先",
                "hint": "恒定质量：复杂画面自动多给码率，体积随内容浮动。",
            },
            {
                "key": "bitrate",
                "label": "码率优先",
                "hint": "平均码率：按码率卡住体积，峰值仍可临时冲高（不是恒定码率）。",
            },
        ],
        "quality": {
            "min": int(video_export.QUALITY_RANGE[0]),
            "max": int(video_export.QUALITY_RANGE[1]),
            "safe_min": int(video_export.export_codec.QUALITY_SAFE_RANGE[0]),
            "safe_max": int(video_export.export_codec.QUALITY_SAFE_RANGE[1]),
            "default": video_export.DEFAULT_QUALITY,
            "high_is_better": True,
            "label": "画质",
            # 安全带两端的真实原生刻度（界面在滑杆两端显示，不再让 0–100 误导人）。
            "native_band": {
                "h264": {
                    "min": video_export.quality_to_crf(1.0, "h264"),
                    "max": video_export.quality_to_crf(100.0, "h264"),
                    "name": "RF",
                },
                "hevc": {
                    "min": video_export.quality_to_crf(1.0, "hevc"),
                    "max": video_export.quality_to_crf(100.0, "hevc"),
                    "name": "RF",
                },
                "videotoolbox": {
                    "min": video_export.quality_to_vt_q("h264", 1.0),
                    "max": video_export.quality_to_vt_q("h264", 100.0),
                    "name": "CQ",
                },
            },
            # 原生刻度只用于展示换算结果，界面滑杆永远用 0–100。
            "natives": [
                {
                    "key": "x264",
                    "codec": "h264",
                    "encoder": "libx264",
                    "name": "RF",
                    "range": [0, 51],
                    "high_is_better": False,
                },
                {
                    "key": "x265",
                    "codec": "hevc",
                    "encoder": "libx265",
                    "name": "RF",
                    "range": [0, 51],
                    "high_is_better": False,
                },
                {
                    "key": "videotoolbox",
                    "codec": "both",
                    "encoder": "videotoolbox",
                    "name": "CQ",
                    "range": [0, 100],
                    "high_is_better": True,
                },
            ],
        },
        "bitrate": {
            "min_kbps": video_export.BITRATE_RANGE_KBPS[0],
            "max_kbps": video_export.BITRATE_RANGE_KBPS[1],
            "default_kbps": video_export.DEFAULT_BITRATE_KBPS,
        },
        "resolutions": [
            {"key": "source", "label": "原始"},
            {"key": "2160p", "label": "4K"},
            {"key": "1440p", "label": "2K"},
            {"key": "1080p", "label": "1080p"},
            {"key": "720p", "label": "720p"},
            {"key": "480p", "label": "480p"},
        ],
        "aspects": [
            {"key": key, "label": value["label"], "hint": value["hint"]}
            for key, value in video_export.ASPECT_RATIOS.items()
        ],
        "fit_modes": [
            {"key": key, "label": value["label"], "hint": value["hint"]}
            for key, value in video_export.FIT_MODES.items()
        ],
        "codecs": [
            {"key": key, "label": value["label"], "hint": value["hint"]}
            for key, value in video_export.CODECS.items()
        ],
        "color_spaces": [
            {"key": key, "label": value["label"], "hint": value["hint"]}
            for key, value in video_export.COLOR_SPACES.items()
        ],
        "performances": [
            {"key": key, "label": value["label"], "hint": value["hint"]}
            for key, value in video_export.PERFORMANCE_PROFILES.items()
        ],
        "containers": [
            {"key": key, "label": value["label"], "hint": value["hint"]}
            for key, value in export_container.CONTAINERS.items()
        ],
        "audio_tracks": [
            {"key": key, "label": value["label"], "hint": value["hint"]}
            for key, value in export_container.AUDIO_TRACKS.items()
        ],
        "audio_codecs": [
            {"key": key, "label": value["label"], "hint": value["hint"]}
            for key, value in export_container.AUDIO_CODECS.items()
        ],
        "fps_modes": [
            {"key": key, "label": value["label"], "hint": value["hint"]}
            for key, value in export_codec.FPS_MODES.items()
        ],
        "encoder_engines": [
            {"key": key, "label": value["label"], "hint": value["hint"]}
            for key, value in video_export.export_codec.ENCODER_ENGINES.items()
        ],
    }


@router.post("/api/export/plan")
def export_plan(
    payload: PlanRequest,
    request: Request,
    session: Session = Depends(get_session),
) -> dict:
    info = _media_info(request, payload.media_id)
    source = _source(info, request)
    options = _options(payload)
    try:
        plan = video_export.plan_export(
            source, options, session.chapters if payload.write_chapters else []
        )
    except video_export.ExportError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    out_dir = _out_dir(request, payload.out_dir)
    fonts_ok, font_error = video_export.font_status()
    plan_payload = plan.to_dict()
    # 文件名预览随 plan 一起下发：前端只读 `plan.planned_filename`，不必再存一份状态。
    plan_payload["planned_filename"] = _planned_filename(info, source, options, plan)
    plan_payload["fps"] = export_codec.resolve_fps(options.fps_mode, source.fps) or source.fps
    plan_payload["fps_mode"] = options.fps_mode
    plan_payload["cfr"] = options.cfr
    return {
        "plan": plan_payload,
        "out_dir": str(out_dir),
        "fonts_ok": fonts_ok,
        "font_error": font_error,
    }


@router.post("/api/export/estimate")
async def export_estimate(
    payload: PlanRequest,
    request: Request,
) -> dict:
    """采样试编估算成片体积（画质优先下唯一诚实的口径）。

    恒定质量没有公式：同长度两个源可以差 60%。所以真编 3 段各 6 秒再外推，
    1080p 约 2–4 秒。不占单槽任务位（`JobManager` 只管长任务），但走 `procutil`，
    超时/取消与其它子进程一致。
    """
    info = _media_info(request, payload.media_id)
    source = _source(info, request)
    options = _options(payload)
    try:
        plan = video_export.plan_export(source, options, [])
    except video_export.ExportError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    estimate = await asyncio.to_thread(
        video_export.estimate_output_size, info.path, source, options, plan
    )
    log.info(
        "体积试算 | media=%s | %s | %s | %.1fs → %s 字节（%s）",
        info.name,
        plan.rate_tag,
        options.codec,
        plan.duration,
        estimate["bytes"],
        estimate["method"],
    )
    return {
        "estimate": estimate,
        "duration": plan.duration,
        "audio_bitrate": plan.audio_bitrate,
        "rate_tag": plan.rate_tag,
    }


_PREVIEW_CACHE_KEEP = 24

def _prune_preview_cache(directory: Path) -> None:
    try:
        files = sorted(
            (path for path in directory.glob("*.png") if path.is_file()),
            key=lambda path: path.stat().st_mtime,
            reverse=True,
        )
    except OSError:
        return
    for stale in files[_PREVIEW_CACHE_KEEP:]:
        try:
            stale.unlink()
        except OSError:
            pass


def _preview_frame(
    request: Request,
    media_path: Path,
    at_s: float,
    width: int,
    height: int,
    *,
    src_w: int = 0,
    src_h: int = 0,
    fit_mode: str = "cover",
    tonemap_hdr: bool = False,
) -> bytes | None:
    """取真实画面当预览背景；按「媒体 + mtime + 时间点 + 构图/色彩」缓存成 PNG。

    预览必须让人一眼看出字在真实画面上够不够清楚，同时与成片保持同一画幅构图与色彩映射。
    """
    try:
        stat = media_path.stat()
    except OSError:
        return None
    cache_dir = Path(request.app.state.config.output_dir) / "preview_cache"
    try:
        cache_dir.mkdir(parents=True, exist_ok=True)
    except OSError:
        return None
    key = hashlib.sha1(
        f"{media_path}|{stat.st_mtime_ns}|{stat.st_size}|{at_s:.2f}|{width}x{height}|{fit_mode}|{int(tonemap_hdr)}".encode("utf-8")
    ).hexdigest()[:20]
    cached = cache_dir / f"{key}.png"
    if cached.is_file() and cached.stat().st_size > 1024:
        try:
            return cached.read_bytes()
        except OSError:
            return None
    part = cache_dir / f".{key}.part.png"
    fc = video_export.compose_video_filter(
        "0:v",
        "v",
        src_w=src_w or width,
        src_h=src_h or height,
        dst_w=width,
        dst_h=height,
        fit_mode=fit_mode,
        tonemap_hdr=tonemap_hdr,
        ensure_yuv420p=False,
    )
    try:
        result = run_command(
            [
                ffmpeg_bin(), "-y", "-nostdin", "-hide_banner", "-loglevel", "error",
                "-ss", f"{max(0.0, at_s):.3f}",
                "-i", str(media_path),
                "-filter_complex", fc,
                "-map", "[v]",
                "-frames:v", "1",
                "-f", "image2", str(part),
            ],
            timeout=25,
        )
    except Exception:  # noqa: BLE001 - 背景取不到就退回纯色
        return None
    if result.returncode != 0 or not part.is_file() or part.stat().st_size < 1024:
        try:
            part.unlink()
        except OSError as exc:
            log.debug("清理样式预览临时帧失败 | %s", exc)
        return None
    try:
        part.replace(cached)
    except OSError as exc:
        # 落缓存失败不影响本次返回（下面仍读 part 的上一版 cached）；
        # 但下一次还会重新抽帧，记一条便于解释「预览怎么每次都慢」。
        log.debug("样式预览缓存写入失败 | %s", exc)
    _prune_preview_cache(cache_dir)
    try:
        return cached.read_bytes()
    except OSError:
        return None


def _sample_text(session: Session, requested: str, track: str = "source", lang: str = "") -> str:
    """预览文案优先用用户输入，否则取当前字幕轨的第一条。

    双语轨要渲染成两行，否则预览和成片对不上（双语是「一条 cue 两行」）。
    """
    text = (requested or "").strip()
    if text:
        return text[:120]
    translations = session.translations.get(lang) if track != "source" and lang else None
    best = ""
    for index, cue in enumerate(session.review_cues):
        source = str(cue.text or "").strip()
        target = ""
        if translations is not None and index < len(translations.texts):
            target = str(translations.texts[index] or "").strip()
        if track == "target":
            candidate = target.replace("\n", " ")[:120]
        elif track == "both":
            candidate = (
                pack_bilingual_text(source[:58], target[:58])
                if target
                else source.replace("\n", " ")[:120]
            )
        else:
            candidate = source.replace("\n", " ")[:120]
        if not candidate:
            continue
        best = best or candidate
        if len(candidate) >= 8:
            return candidate
    return best or "这是一句示例字幕，用来预览字体效果。"


@router.get("/api/export/styles")
def export_styles() -> dict:
    """样式预设 + 本机可用字体。

    字体可用性由后端探测：渲染层不能假设 `PingFang.ttc` 一定存在（macOS 把
    字体放在 AssetsV2 的 hash 目录里，不同机器差异很大）。
    """
    fonts_ok, font_error = video_export.font_status()
    return {
        "presets": video_export.style_preset_list(),
        "fonts": video_export.font_catalog(),
        "secondary_auto": fonts.secondary_pairs(),
        "default": video_export.default_style().to_dict(),
        "weights": [{"key": key, "label": label} for key, label in video_export.WEIGHTS.items()],
        "ranges": {key: list(value) for key, value in video_export.STYLE_RANGES.items()},
        "fonts_ok": fonts_ok,
        "font_error": font_error,
    }


@router.post("/api/export/style-preview")
def export_style_preview(
    payload: StylePreviewRequest,
    request: Request,
    session: Session = Depends(get_session),
) -> Response:
    style = _style(payload.style)
    if not video_export._pillow_available():
        raise HTTPException(status_code=422, detail="当前内核缺少 Pillow，无法生成样式预览")
    background = None
    if payload.media_id:
        try:
            info = _media_info(request, payload.media_id)
        except HTTPException:
            info = None
        if info is not None:
            at = payload.at
            if at is None:
                at = 1.5
                for cue in session.review_cues:
                    if str(cue.text or "").strip():
                        at = max(0.0, cue.start + min(0.6, max(0.0, cue.end - cue.start) / 2))
                        break
            tonemap = bool(
                getattr(info, "is_hdr", False) and payload.color_space in {"auto", "bt709"}
            )
            background = _preview_frame(
                request,
                info.path,
                float(at),
                payload.width,
                payload.height,
                src_w=int(info.video_width or 0),
                src_h=int(info.video_height or 0),
                fit_mode=payload.fit_mode,
                tonemap_hdr=tonemap,
            )
    try:
        png = video_export.render_preview(
            style,
            width=payload.width,
            height=payload.height,
            text=_sample_text(session, payload.text, payload.track, payload.lang.strip()),
            background=background,
            zoom=payload.zoom,
            bilingual=(payload.track == "both"),
        )
    except video_export.ExportError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    except Exception as exc:  # noqa: BLE001 - 预览失败不能把导出页打挂
        log.warning("样式预览渲染失败 | %s", exc)
        raise HTTPException(status_code=500, detail="预览渲染失败") from exc
    return Response(
        content=png,
        media_type="image/png",
        headers={"Cache-Control": "no-store"},
    )



@router.post("/api/export", status_code=201)
async def create_export(
    payload: ExportRequest,
    request: Request,
    session: Session = Depends(get_session),
) -> dict:
    info = _media_info(request, payload.media_id)
    if session.media_id != payload.media_id:
        # 字幕来自当前会话，不能把 A 片的字幕烧到 B 片上。
        raise HTTPException(status_code=409, detail="当前会话与导出媒体不一致，请重新导入媒体")
    cues = list(session.review_cues)
    if not cues and payload.track != "none":
        raise ApiError("SESSION_NO_CUES", message="当前没有字幕，先转写或导入一份再导出")
    source = _source(info, request)
    options = _options(payload)
    try:
        plan = video_export.plan_export(
            source, options, session.chapters if payload.write_chapters else []
        )
    except video_export.ExportError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    texts = _translation_texts(session, payload.track, payload.lang.strip())
    out_dir = _out_dir(request, payload.out_dir)
    manager: JobManager = request.app.state.jobs
    loop = asyncio.get_running_loop()
    active_scope = session.get_active_scope() or {}
    try:
        job = manager.start_export(
            media_path=info.path,
            info=source,
            options=options,
            cues=cues,
            translation_texts=texts,
            chapters=list(session.chapters) if payload.write_chapters else [],
            out_dir=out_dir,
            session=session,
            actor=request_actor(request),
            scope_label=str(active_scope.get("label") or ""),
            session_id=session.id,
            loop=loop,
        )
    except JobConflict as exc:
        raise ApiError("JOB_BUSY", message=str(exc)) from exc
    if plan.clip:
        log.info(
            "成片片段导出 | job=%s | %.3f–%.3f（%.1fs） | %s",
            job.id,
            plan.clip["start"],
            plan.clip["end"],
            plan.clip["duration"],
            plan.clip["label"],
        )
    log.info(
        "成片导出任务 | job=%s | media=%s | mode=%s | track=%s | %s | %s | %s | %s | cpu=%s | out=%s",
        job.id,
        info.name,
        payload.mode,
        payload.track,
        payload.aspect,
        payload.resolution,
        f"{payload.rate_control}/{payload.quality:g}" if payload.rate_control == "quality" else f"bitrate/{payload.bitrate_kbps or 'auto'}k",
        payload.codec,
        payload.performance,
        out_dir,
    )
    if plan.chapters:
        log.info("成片将写入 %s 个章节", len(plan.chapters))
    return job.snapshot()
