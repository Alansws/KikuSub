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

import logging
import os
import platform
import queue
import subprocess
import tempfile
import threading
import time
from dataclasses import replace
from pathlib import Path

from . import (
    ass, export_codec, export_container, export_filename, export_progress, export_still, obs,
)
from .i18n import (
    BILINGUAL_SEP,
    bilingual_burn_cues,
    bilingual_cues,
    bilingual_entries,
    target_cues,
)
from .paths import ffmpeg_bin
from .procutil import (
    CommandCancelled,
    SPAWN_LOCK,
    is_shutting_down,
    pause_process,
    register_process,
    resume_process,
    tail,
    terminate_process,
    unregister_process,
)
from .chapters import ChapterMark, write_ffmetadata
from .clip_range import (
    ClipSegment,
    ClipWindow,
    clip_tag,
    clock_label,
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

# 字幕样式 / 图层渲染整块在 `core/video_export_render.py`（2026-12-14 T6 抽离）；
# 这里用模块别名挂回原命名空间，`video_export.SubtitleStyle` / `style_metrics` /
# `render_preview` / `_text_layer` 等既有调用与 import 路径完全不变。
from . import video_export_render as _render_mod  # noqa: E402

WEIGHTS = _render_mod.WEIGHTS
STYLE_RANGES = _render_mod.STYLE_RANGES
STYLE_PRESETS = _render_mod.STYLE_PRESETS
SubtitleStyle = _render_mod.SubtitleStyle
default_style = _render_mod.default_style
style_preset_list = _render_mod.style_preset_list
_pillow_available = _render_mod._pillow_available
_ensure_style_font = _render_mod._ensure_style_font
_wrap_line = _render_mod._wrap_line
font_status = _render_mod.font_status
font_catalog = _render_mod.font_catalog
style_chains = _render_mod.style_chains
StyleMetrics = _render_mod.StyleMetrics
style_metrics = _render_mod.style_metrics
_hex_rgba = _render_mod._hex_rgba
resolve_bilingual_burn_lines = _render_mod.resolve_bilingual_burn_lines
_text_layer = _render_mod._text_layer
_render_sprite = _render_mod._render_sprite
_render_cue_strip = _render_mod._render_cue_strip
_gradient_background = _render_mod._gradient_background
render_preview = _render_mod.render_preview
_batch_size = _render_mod._batch_size

# `_run_export_one` 的哨兵：区分「按 options 自己算窗口」与「显式全片（None）」。
_UNSET = object()


# 导出规划、源片探测与体积/耗时估算在 `core/video_export_plan.py`（2026-12-14 T6 抽离）；
# 这里保留原名再导出，路由 / 单测 / CLI 的既有调用与 import 路径不变。
from . import video_export_plan as _plan_mod  # noqa: E402

RESOLUTIONS = _plan_mod.RESOLUTIONS
ASPECT_RATIOS = _plan_mod.ASPECT_RATIOS
FIT_MODES = _plan_mod.FIT_MODES
CODECS = _plan_mod.CODECS
COLOR_SPACES = _plan_mod.COLOR_SPACES
PERFORMANCE_PROFILES = _plan_mod.PERFORMANCE_PROFILES
PRESETS = _plan_mod.PRESETS
RATE_CONTROLS = _plan_mod.RATE_CONTROLS
DEFAULT_RATE_CONTROL = _plan_mod.DEFAULT_RATE_CONTROL
QUALITY_RANGE = _plan_mod.QUALITY_RANGE
DEFAULT_QUALITY = _plan_mod.DEFAULT_QUALITY
DEFAULT_BITRATE_KBPS = _plan_mod.DEFAULT_BITRATE_KBPS
BITRATE_RANGE_KBPS = _plan_mod.BITRATE_RANGE_KBPS
MODES = _plan_mod.MODES
_BITRATE_LADDER = _plan_mod._BITRATE_LADDER
ExportError = _plan_mod.ExportError
SourceInfo = _plan_mod.SourceInfo
ExportOptions = _plan_mod.ExportOptions
ExportPlan = _plan_mod.ExportPlan
extract_rotation = _plan_mod.extract_rotation
display_dimensions = _plan_mod.display_dimensions
is_hdr_stream = _plan_mod.is_hdr_stream
hdr_format_label = _plan_mod.hdr_format_label
_parse_fps = _plan_mod._parse_fps
probe_source = _plan_mod.probe_source
compute_target_dimensions = _plan_mod.compute_target_dimensions
rate_tag = _plan_mod.rate_tag
_COPYABLE_AUDIO = _plan_mod._COPYABLE_AUDIO
_COPYABLE_AUDIO_MKV = _plan_mod._COPYABLE_AUDIO_MKV
source_audio_copyable = _plan_mod.source_audio_copyable
plan_export = _plan_mod.plan_export
ESTIMATE_SAMPLES = _plan_mod.ESTIMATE_SAMPLES
ESTIMATE_SAMPLE_SECONDS = _plan_mod.ESTIMATE_SAMPLE_SECONDS
estimate_output_size = _plan_mod.estimate_output_size
_baseline_speed_x = _plan_mod._baseline_speed_x
estimate_speed_x = _plan_mod.estimate_speed_x
_clock_text = _plan_mod._clock_text
ffprobe_bin = _plan_mod.ffprobe_bin

# 滤镜装配（缩放 / 画幅构图 / 色彩空间 / 能力探测）在 `core/export_compose.py`
# （2026-12-13 抽出，为静态封面管线腾行数）。名字保留给旧调用方，行为不变。
from . import export_compose  # noqa: E402

compose_video_filter = export_compose.compose_video_filter
ffmpeg_has_filter = export_compose.ffmpeg_has_filter
hdr_tonemap_filter = export_compose.hdr_tonemap_filter
_even = export_compose.even
_ratios_close = export_compose.ratios_close


# 码率阶梯 / 画质换算 / 编码器参数的实现在 `core/export_codec.py`（Wave 5 抽离）。
# 这些名字保留给旧调用方（路由 / 单测 / CLI），行为与签名不变。
_base_bitrate_for_pixels = export_codec._base_bitrate_for_pixels
compute_video_bitrate = export_codec.compute_video_bitrate
quality_to_crf = export_codec.quality_to_crf
quality_to_vt_q = export_codec.quality_to_vt_q
performance_budget = export_codec.performance_budget



# --------------------------------------------------------------------------- ffmpeg


def _progress_reader(
    cmd: list[str],
    duration: float,
    on_progress,
    cancel_event,
    *,
    nice_level: int = 0,
    pause_event=None,
):
    """跑一次 ffmpeg，解析 ``-progress pipe:1``；失败时返回 stderr。

    为什么用读线程 + 队列而不是直接 ``readline()``：进度流在 ffmpeg 输出前
    是阻塞的，取消令牌根本没有机会被检查。旧实现正是这样——进度永远停在 0%，
    点「取消」也要等 ffmpeg 自己跑完才生效。现在主循环每 150ms 醒一次，
    先看取消令牌，再取一行进度。

    读数解析与 ETA 计算全在 :mod:`core.export_progress`（纯逻辑、可单测）：
    这里只负责起进程、读队列、看取消 / 暂停令牌。``pause_event`` 是
    :class:`threading.Event`——置位时对 ffmpeg 发 ``SIGSTOP``，清除时发
    ``SIGCONT``，暂停时长从均帧与 ETA 的分母里扣掉。
    """
    err_file = tempfile.TemporaryFile(mode="w+", encoding="utf-8", errors="replace")
    proc = None
    reader = None
    tracker = export_progress.ProgressTracker(duration)
    paused = False
    # 令牌自带暂停闸门（`core/jobs.py::CancelToken.pause`）；裸 Event 调用方没有也能跑。
    if pause_event is None:
        pause_event = getattr(cancel_event, "_pause", None)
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

        while True:
            if cancel_event is not None and cancel_event.is_set():
                if paused and proc.poll() is None:
                    # 被 SIGSTOP 的进程收不到 SIGTERM，必须先 SIGCONT 再杀。
                    resume_process(proc)
                terminate_process(proc)
                raise CommandCancelled(cmd)
            # 暂停 / 恢复：SIGSTOP 冻结 ffmpeg（VideoToolbox 会话也一起冻结），
            # SIGCONT 续跑。暂停时长记进 tracker，均帧与 ETA 的分母不会因此崩掉。
            if pause_event is not None and proc.poll() is None:
                want = bool(pause_event.is_set())
                if want != paused:
                    (tracker.note_pause if want else tracker.note_resume)()
                    paused = want
                    (pause_process if want else resume_process)(proc)
            try:
                line = lines.get(timeout=0.15)
            except queue.Empty:
                continue
            if line is None:
                break
            key, _, value = line.strip().partition("=")
            key, value = key.strip(), value.strip()
            if not tracker.feed(key, value):
                continue
            export_progress.pump(tracker, on_progress, duration)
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
            if paused:
                # 被 SIGSTOP 的进程收不到 SIGTERM：先 SIGCONT 再终止，
                # 否则退出时留一个冻结的 ffmpeg 孤儿进程。
                resume_process(proc)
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


def _encoder_args(*args, **kwargs):
    """薄转发到 `export_codec.encoder_args()`（Wave 5 抽离，签名向后兼容）。"""
    return export_codec.encoder_args(*args, **kwargs)


def _subtitle_cues(cues: list[SubtitleCue], track: str, texts: list[str] | None):
    if track == "none":
        return [], 0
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
    if not cues and options.track != "none":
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
    no_sub = options.track == "none"
    embed_subtitles = embed_subtitles and not no_sub
    if not cues and not no_sub:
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
    if options.mode == "burn" and not no_sub:
        # 提前确认字体可用，别等编码到一半才报错
        _ensure_style_font(options.style)

    media_path = Path(media_path)
    out_dir = Path(out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    stem = media_path.stem
    suffix = export_filename.track_suffix(options.track, options.lang)
    ext = plan.suffix
    tag_part = export_filename.clip_tag_part(options.clip_label, window) if tag is None else f".{tag}"
    # 文件名只有一个实现（`core/export_filename.py`）：预览与落盘逐字符一致。
    parts = export_filename.export_parts(
        mode=options.mode, resolution=options.resolution, width=plan.width,
        height=plan.height, aspect=options.aspect, codec=options.codec,
        rate_tag=plan.rate_tag, preset=options.preset, resolutions=RESOLUTIONS,
    )
    res_tag = parts["res"]
    if out_path is None:
        out_path = next_available_path(
            out_dir
            / export_filename.compose_filename(
                **parts, stem=stem, track=suffix, chapter=tag_part, ext=ext,
                template=options.name_template, output_name=options.output_name,
            )
        )
    else:
        out_path = Path(out_path)

    track_cues, skipped = _subtitle_cues(cues, options.track, translation_texts)
    # 空字幕不烧进画面
    track_cues = [cue for cue in track_cues if str(cue.text or "").strip()]
    if not track_cues and not no_sub:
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
    # 静态封面（D4）：封面图在进 FFmpeg 前一次性做成最终尺寸的静态帧，
    # 于是 EXIF 旋转 / 奇数宽高 / 透明通道 / blur 背景都只算一次。
    still = bool(info.is_still_image)
    still_fps = export_still.resolve_still_fps(options.fps_mode, info.fps) if still else 0.0
    # 音频所在的输入序号：静止封面时封面图占 0 号，音频顺延到 1 号（坑 2）。
    media_index = 1 if still else 0
    cover_frame: Path | None = None
    if still:
        try:
            cover_frame = export_still.prepare_cover_frame(
                info.cover_path, tmpdir / "cover.png",
                dst_w=plan.width, dst_h=plan.height, fit_mode=options.fit_mode,
            )
        except ValueError as exc:
            raise ExportError(f"封面图无法用于导出：{exc}") from exc
    chapter_intervals = plan.chapters
    threads, nice_level = performance_budget(options.performance)
    # 静止封面没有可硬解的码流：`-hwaccel videotoolbox` 对 `-loop 1` 的 PNG 只会报错。
    use_hw_decode = platform.system() == "Darwin" and options.mode != "copy" and not still
    # macOS `soft` 同尺寸零拷贝：解出的帧全程留在 Apple Media Engine 显存里直入
    # VideoToolbox（清单 F8 / P-B1）。只有「不改分辨率、不改画幅、不做 HDR 映射、
    # 不用 blur/pad 构图」才成立——其余情况仍走 CPU 滤镜链，否则滤镜图根本对不上。
    zero_copy = bool(
        use_hw_decode
        and plan.encoder_engine == export_codec.ENGINE_HARDWARE
        and options.mode == "soft"
        and platform.system() == "Darwin"
        and not plan.tonemap_hdr
        # HDR 保持原色彩要 10-bit：零拷贝路径里帧是 8-bit videotoolbox_vld，
        # 走这条路会把 10-bit 悄悄压成 8-bit（色带），所以有 10-bit 需求时退出零拷贝。
        and not (info.is_hdr and options.codec == "hevc")
        # 带旋转元数据的竖屏（coded 横屏 + rotation=90）需要一次变换；
        # 零拷贝不进滤镜图，会把画面按编码尺寸输出成横屏。
        and abs(int(info.rotation or 0)) % 180 != 90
        and options.aspect == "source"
        # 改帧率要在封装层重采样，零拷贝的显存帧过不去（E8）
        and not export_codec.resolve_fps(options.fps_mode, info.fps)
        and info.width == plan.width
        and info.height == plan.height
    )
    # 音频免重编：源已是 AAC 且不需要混音 / 改采样率时直接 `-c:a copy`（清单 P-B1 末条）。
    audio_copy = (
        source_audio_copyable(info, plan.container)
        and options.mode in ("soft", "burn")
        and plan.audio_bitrate > 0
    )
    try:
        # 内嵌字幕的中间文件：MKV 用 ASS（保住字体/描边/双语主副行样式），MP4 只能 SRT。
        ass_text = (
            ass.cues_to_ass(
                cues, translations=translation_texts, track=options.track,
                style=options.style, play_res=(plan.width, plan.height),
            )
            if (not no_sub and plan.container == "mkv" and options.mode != "burn")
            else ""
        )
        srt_path = (
            export_container.write_subtitle_sidecar(
                tmpdir, "subtitles", container=plan.container,
                srt_text=cues_to_srt(track_cues), ass_text=ass_text,
            )
            if not no_sub
            else None
        )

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
            if still and cover_frame is not None:
                # 封面图必须是 0 号输入：`-ss` 只能作用于后面的音频输入，
                # 放在 `-loop 1` 前面会把静态画面本身也 seek 掉（坑 1）。
                base_cmd += ["-loop", "1", "-framerate", f"{still_fps:g}", "-i", str(cover_frame)]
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
        keep_10bit_hdr = bool(
            info.is_hdr and not plan.tonemap_hdr and options.codec == "hevc" and options.mode == "soft"
        )
        sprite_fps = f"{info.fps:.3f}".rstrip("0").rstrip(".") if info.fps > 1.0 else "30"

        # 音轨选择（E9）：默认主音轨（旧行为）；可选全部 / 指定流序号 / 无音轨。
        audio_maps = export_container.audio_map_args(
            options.audio_track, input_index=media_index
        )
        if options.mode == "burn" and not no_sub:
            # 双语也只按两行排版：源/译各一行，长句由 _fit_lines 自动缩字号。
            lines_per_cue = 2
            # 静态封面在进 FFmpeg 前已被 `export_still.prepare_cover_frame` 做成最终
            # 尺寸的静态帧，所以滤镜链要按「源 == 目标」喂（否则会二次缩放/二次模糊）。
            sprite_scale = export_compose.sprite_scale_for(plan.width, plan.height, still=still)
            burn_base = 0.10
            # P-B3：单路 `ffconcat` 透明字幕流 + **一个** overlay，取代旧实现
            # 「17 路 -loop 1 PNG 常驻输入 + 60 层嵌套 if(between(...)) 的 crop + 17 级 overlay」。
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
            concat_fps = f"{still_fps:g}" if still else (
                f"{info.fps:.3f}".rstrip("0").rstrip(".") if info.fps > 1.0 else "30"
            )
            # concat 流是一串静止 PNG 按 duration 排开：先 fps 对齐再缩到输出尺寸，
            # 保证时间戳与主画面同一基准（实测逐帧误差 ≤ 1 帧）。
            rgb_bt709 = still and not plan.tonemap_hdr
            filter_complex, _plan_block = export_compose.burn_overlay_chain(
                src_w=plan.width if still else info.width, src_h=plan.height if still else info.height,
                plan_w=plan.width, plan_h=plan.height,
                fit_mode=options.fit_mode, tonemap_hdr=plan.tonemap_hdr,
                sub_index=media_index + 1, concat_fps=concat_fps,
                draw_w=export_compose.sprite_draw_width(plan.width, sprite_scale),
                block_h=block_h, sprite_scale=sprite_scale,
                margin_pct=options.style.margin, position=options.style.position,
                rgb_input_bt709=rgb_bt709,
            )
            map_args = ["-map", "[vout]", *audio_maps]
            stage = "正在烧录字幕并编码…"
        elif options.mode == "soft" and zero_copy:
            # 帧本来就是 videotoolbox_vld，**不进 CPU 滤镜图**：不需要 setpts/format，
            # 硬编直接吃显存帧。这是 1080p 同尺寸软字幕最快的一条路。
            filter_complex = ""
            map_args = ["-map", "0:v:0", *audio_maps]
            if embed_subtitles:
                map_args += ["-map", f"{media_index + 1}:s:0"]
            stage = "正在零拷贝转码…" if no_sub else "正在零拷贝封装软字幕…"
        elif options.mode in ("burn", "soft"):
            v_lbl = "vout" if options.mode == "burn" else "v"
            filter_complex = compose_video_filter(
                "0:v", v_lbl,
                src_w=plan.width if still else info.width, src_h=plan.height if still else info.height,
                dst_w=plan.width, dst_h=plan.height,
                fit_mode=options.fit_mode, tonemap_hdr=plan.tonemap_hdr,
                ensure_yuv420p=not keep_10bit_hdr, rgb_input_bt709=(still and not plan.tonemap_hdr),
            )
            map_args = ["-map", f"[{v_lbl}]", *audio_maps]
            if embed_subtitles:
                map_args += ["-map", f"{media_index + 1}:s:0"]
            stage = "正在转码导出…" if no_sub else "正在封装软字幕并编码…"
        else:  # copy
            map_args = ["-map", "0:v:0", *audio_maps]
            if embed_subtitles:
                map_args += ["-map", f"{media_index + 1}:s:0"]
            stage = "正在复制视频流并封装软字幕…"

        # 章节：burn 输出没有字幕流，可以在同一次封装里写；soft / copy 不行——
        # mov_text 字幕与 MP4 章节文本轨同一次封装会写坏章节头（ffmpeg 9.0.2 实测：
        # 标题重复成末章、首章 END 变成「片段时长 - 首章结束」），ffprobe / 播放器都会
        # 读到错的时间。所以那条路先出片、成功后用 `-c copy` 二次 remux 注入章节。
        chapter_meta: Path | None = None
        if chapter_intervals:
            chapter_meta = tmpdir / "chapters.ffmetadata"
            # 片段导出的章节已经是片段坐标；时长也必须用片段时长，否则末章会被拉到原片尾。
            write_ffmetadata(chapter_meta, clip_chapters, plan.duration, include_points=True if options.include_chapter_points else None, point_prefix="◆ " if options.include_chapter_points else "")
            if options.mode == "burn":
                chapter_input = (
                    media_index + 1 + len(extra_inputs) + (1 if concat_input is not None else 0)
                )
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
            tail_args += ["-c:v", "copy", *export_container.audio_codec_args(
                options.audio_codec, copy_ok=True, bitrate=plan.audio_bitrate
            )]
            if embed_subtitles:
                tail_args += ["-c:s", export_container.subtitle_codec(plan.container)]
                tail_args += ["-metadata:s:s:0", f"language={export_container.lang_code(options.lang, options.track)}"]
        elif options.mode == "soft":
            tail_args += export_container.audio_codec_args(
                options.audio_codec, copy_ok=audio_copy, bitrate=plan.audio_bitrate
            )
            if embed_subtitles:
                tail_args += ["-c:s", export_container.subtitle_codec(plan.container)]
                tail_args += ["-metadata:s:s:0", f"language={export_container.lang_code(options.lang, options.track)}"]
        else:  # burn：字幕已经画进画面，不再生成字幕流
            tail_args += export_container.audio_codec_args(
                options.audio_codec, copy_ok=audio_copy, bitrate=plan.audio_bitrate
            )
        if plan.container == "mp4":
            tail_args += ["-movflags", "+faststart"]
        if window is not None and options.mode == "copy":
            # 仅封装按关键帧切片时时间戳可能从负值起算：归零让播放器能正常播。
            # 重编码（burn / soft）的输入 seek 本身就从 0 起算，加了这个反而会把
            # 字幕轨整体推后 3ms（AAC priming），没必要。
            tail_args += ["-avoid_negative_ts", "make_zero"]
        if options.mode != "copy":
            # 仅封装是 `-c:v copy`：带 `-r` 会逼 ffmpeg 重采样，与「无损直切」矛盾。
            tail_args += export_codec.fps_args(
                options.fps_mode, options.cfr, still_fps if still else info.fps
            )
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
                engine=plan.encoder_engine,
            )
            variants = []
            if use_hw_decode and plan.encoder_engine == export_codec.ENGINE_HARDWARE:
                # 首选：硬解 + 硬编；若某格式不支持硬解，退回软解 + 硬编，最后软解 + 软编
                variants.append(assemble_prefix(True) + encoders[0] + tail_args)
            if still:
                # `-g` / `-tune stillimage` 必须落在输出文件名之前，所以补在编码参数上。
                encoders = [export_still.apply_still_args(enc, still_fps) for enc in encoders]
            for enc in encoders:
                variants.append(assemble_prefix(False) + enc + tail_args)

        # 进度基线：烧录模式的前 10% 已经花在字幕图层上，编码从 10% 起算；
        # 软字幕/仅封装的准备阶段很短，从 2% 起算即可。
        progress_base = burn_base if options.mode == "burn" else 0.02
        if on_progress is not None:
            on_progress(0.0, stage, {})

        # 阶段计数（对齐 HandBrake 的「阶段 N，共 M 个阶段」）：烧录多一段字幕图层，
        # 软字幕 / 仅封装在带章节时多一段章节注入。判定在 export_progress.phase_for。
        has_chapter_phase = chapter_meta is not None and options.mode != "burn"

        def progress(out_s: float, pct: int | None, extras: dict | None = None) -> None:
            if on_progress is None:
                return
            # 百分比优先用浮点读数：`pct` 是 int，99.99% 被截断成 99，硬字幕模式算出来
            # 就是 0.10 + 0.99×0.89 = 98.11% —— 用户看到进度永远停在 98.1%。
            # 编码段封顶 0.995（要二次写章节时 0.985），余量留给章节 remux 与收尾。
            exact = (extras or {}).get("progress_pct")
            frac = (float(exact) if exact is not None else float(pct or 0)) / 100.0
            cap = 0.985 if has_chapter_phase else 0.995
            ratio = progress_base + max(0.0, min(1.0, frac)) * (cap - progress_base)
            payload: dict = {"out_s": out_s, "total_s": round(plan.duration, 3), "progress_pct": round(ratio * 100.0, 2)}
            for key in ("speed", "speed_x", "fps", "eta_s", "avg_speed", "avg_fps",
                        "total_size", "bitrate_kbps", "frame", "elapsed_s"):
                value = (extras or {}).get(key)
                # `eta_s == 0.0` 是「就剩最后一帧」，不能被当成空值丢掉。
                if value is not None:
                    payload[key] = value
            index, total, label = export_progress.phase_for(
                options.mode, ratio, progress_base, stage, has_chapter_phase=has_chapter_phase
            )
            payload.update(
                target_name=out_path.name, phase_index=index, phase_total=total, phase_label=label
            )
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
                ratio = 0.99 + 0.01 * (pct or 0) / 100.0
                payload = dict(extras or {})
                payload.update(
                    out_s=out_s,
                    progress_pct=round(ratio * 100.0, 2),
                    target_name=out_path.name,
                    phase_index=2,
                    phase_total=2,
                    phase_label="写入章节",
                )
                on_progress(ratio, "正在写入章节…", payload)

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

        # 编码段只封顶到 0.995：落盘后必须补一次 100%，否则界面与 Dock 永远停在 99.x%
        # 等一个不会来的事件（多段拼接那条路自己会发）。
        if on_progress is not None:
            done_extra = {"out_s": round(plan.duration, 3), "total_s": round(plan.duration, 3),
                          "progress_pct": 100.0, "eta_s": 0.0, "target_name": out_path.name}
            on_progress(1.0, "成片已导出", done_extra)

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
            "fps": export_codec.resolve_fps(options.fps_mode, info.fps) or info.fps,
            "subtitle_count": len(track_cues),
            "chapters": len(chapter_intervals),
            "clip": dict(plan.clip),
            "skipped": skipped,
            "style": options.style.to_dict() if options.mode == "burn" and not no_sub else {},
            # 真实管线（E6）：计划是硬编不代表真跑了硬编，回退次数要能被用户看到。
            "pipeline": export_codec.pipeline_info(
                cmd=run_cmd, engine=plan.encoder_engine, zero_copy=zero_copy,
                audio_copy=audio_copy, fallbacks=attempt,
            ),
        }
        if options.export_srt and not no_sub:
            try:
                with obs.stage("export.srt", cues=len(track_cues)):
                    srt_out = next_available_path(out_dir / f"{stem}{suffix}{tag_part}.srt")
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
    ext = plan.suffix
    parts = export_filename.export_parts(
        mode=options.mode, resolution=options.resolution, width=plan.width,
        height=plan.height, aspect=options.aspect, codec=options.codec,
        rate_tag=plan.rate_tag, preset=options.preset, resolutions=RESOLUTIONS,
    )
    name = export_filename.compose_filename(
        **parts,
        stem=media_path.stem,
        track=export_filename.track_suffix(options.track, options.lang),
        chapter=f".{tag}" if tag else "",
        ext=ext,
        template=options.name_template,
    )
    return next_available_path(out_dir / name)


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
    no_sub = options.track == "none"
    if not cues and not no_sub:
        raise ExportError("当前没有字幕，先转写或导入一份再导出")
    options.validate()
    if options.mode == "burn" and not no_sub and not _pillow_available():
        raise ExportError(
            "当前内核缺少 Pillow，无法烧录硬字幕；请改用「软字幕 MP4 / 仅封装」，"
            "或重新安装 requirements.txt 依赖。"
        )
    if options.mode == "burn" and not no_sub:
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
        embed = options.mode in ("soft", "copy") and not no_sub
        if embed:
            track_cues, skipped = _subtitle_cues(merged_cues, options.track, merged_texts)
            track_cues = [cue for cue in track_cues if str(cue.text or "").strip()]
            srt_path.write_text(cues_to_srt(track_cues), encoding="utf-8")
            remux_cmd += ["-i", str(srt_path)]
        if plan.chapters and merged_chapters:
            chapter_meta = tmpdir / "merged.ffmetadata"
            write_ffmetadata(chapter_meta, merged_chapters, total, include_points=True if options.include_chapter_points else None, point_prefix="◆ " if options.include_chapter_points else "")
            remux_cmd += ["-i", str(chapter_meta)]
        remux_cmd += ["-map", "0"]
        if embed:
            remux_cmd += ["-map", "1:s:0", "-c:s", "srt" if plan.container == "mkv" else "mov_text",
                          "-metadata:s:s:0", f"language={export_container.lang_code(options.lang, options.track)}"]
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
            "subtitle_count": 0 if no_sub else len(merged_cues),
            "chapters": len(plan.chapters),
            "clip": dict(plan.clip),
            "segments": [seg.to_dict() for seg in seg_list],
            "output_count": 1,
            "skipped": 0,
            "style": options.style.to_dict() if options.mode == "burn" and not no_sub else {},
        }
        if options.export_srt and not no_sub:
            try:
                with obs.stage("export.srt", cues=len(merged_cues), mode="batch"):
                    srt_out = next_available_path(out_dir / f"{media_path.stem}{tag and '.' + tag or ''}.srt")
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
    if not cues and options.track != "none":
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
            # 整批总剩余时间：用「全批次已编秒数 / 总时长」与跨章倍速统一算。
            # 旧实现原样透传单章 eta_s，切到下一章剩余时间会突然暴涨。
            done_s = done_weight + float((extra or {}).get("out_s") or 0.0)
            export_progress.apply_batch_eta(payload, done_s, total_weight)
            payload.update(
                batch_index=index + 1,
                batch_total=len(seg_list),
                current_label=label,
                batch_done_s=round(done_weight, 2),
                batch_total_s=round(total_weight, 2),
                progress_pct=round(overall * 100.0, 2),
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
