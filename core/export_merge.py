"""多段合并导出后的 remux 命令装配（零框架依赖，纯逻辑）。

将 `core/video_export.py::_run_export_merged` 中「拼接后写入字幕/章节」的
命令构造逻辑抽离成独立模块，兼顾 MP4 mov_text 与章节头冲突的两步 remux。
"""

from __future__ import annotations

from pathlib import Path

from . import export_container, export_filename
from .paths import ffmpeg_bin


def build_merged_remux_steps(
    merged_part: Path,
    final_part: Path,
    tmpdir: Path,
    *,
    container: str,
    total: float,
    lang: str,
    track: str,
    subtitle_sidecar: Path | None = None,
    chapter_meta: Path | None = None,
) -> list[tuple[list[str], Path | None, str]]:
    """返回顺序执行的 remux 步骤列表：`(cmd, check_output_path, err_label)`。

    - 当 `container == "mp4"` 且同时存在字幕侧车与章节 metadata 时，拆成两步：
      第一步写入 `mov_text` 字幕到 `tmpdir / "subbed.mp4"`；
      第二步二次 `-c copy` remux 注入章节到 `final_part`（规避 ffmpeg 写坏章节头）。
    - 其余情况（MKV 或只有字幕/章节之一或都没有）单步完成。
    """
    has_sub = subtitle_sidecar is not None
    has_chap = chapter_meta is not None
    base = [
        ffmpeg_bin(), "-y", "-nostdin", "-hide_banner", "-loglevel", "error",
        "-nostats", "-progress", "pipe:1",
    ]
    sub_codec = export_container.subtitle_codec(container)
    sub_lang = f"language={export_container.lang_code(lang, track)}"

    if container == "mp4" and has_sub and has_chap:
        subbed = tmpdir / "subbed.mp4"
        sub_cmd = [
            *base,
            "-i", str(merged_part), "-i", str(subtitle_sidecar),
            "-map", "0", "-map", "1:s:0",
            "-c:v", "copy", "-c:a", "copy",
            "-c:s", sub_codec,
            "-metadata:s:s:0", sub_lang,
            str(subbed),
        ]
        chap_cmd = [
            *base,
            "-i", str(subbed), "-i", str(chapter_meta),
            "-map", "0", "-map_chapters", "1", "-c", "copy",
            "-movflags", "+faststart",
        ]
        if total > 0:
            chap_cmd += ["-t", f"{total:.3f}"]
        chap_cmd += [str(final_part)]
        return [
            (sub_cmd, subbed, "多段拼接后写入字幕失败"),
            (chap_cmd, final_part, "多段拼接后写入字幕/章节失败"),
        ]

    cmd = [*base, "-i", str(merged_part)]
    if has_sub:
        cmd += ["-i", str(subtitle_sidecar)]
    if has_chap:
        cmd += ["-i", str(chapter_meta)]
    cmd += ["-map", "0"]
    if has_sub:
        cmd += ["-map", "1:s:0", "-c:s", sub_codec, "-metadata:s:s:0", sub_lang]
    if has_chap:
        cmd += ["-map_chapters", "2" if has_sub else "1"]
    cmd += ["-c:v", "copy", "-c:a", "copy"]
    if container == "mp4":
        cmd += ["-movflags", "+faststart"]
    if total > 0:
        cmd += ["-t", f"{total:.3f}"]
    cmd += [str(final_part)]
    return [(cmd, final_part, "多段拼接后写入字幕/章节失败")]


def concat_segments(
    parts: list[Path],
    target: Path,
    cancel_event,
    *,
    progress_reader,
    nice_level: int = 0,
) -> tuple[int, str]:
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
        return progress_reader(cmd, 0.0, None, cancel_event, nice_level=nice_level)
    finally:
        try:
            list_file.unlink()
        except OSError:
            pass


def segment_out_path(
    media_path: Path,
    out_dir: Path,
    options,
    plan,
    tag: str,
    *,
    resolutions: dict[str, int],
    next_available_path,
) -> Path:
    """单段 / 单章产物的文件名：与 run_export 同一套规则，只换片段标签。"""
    ext = plan.suffix
    parts = export_filename.export_parts(
        mode=options.mode,
        resolution=options.resolution,
        width=plan.width,
        height=plan.height,
        aspect=options.aspect,
        codec=options.codec,
        rate_tag=plan.rate_tag,
        preset=options.preset,
        resolutions=resolutions,
    )
    name = export_filename.compose_filename(
        **parts,
        stem=media_path.stem,
        track=export_filename.track_suffix(options.track, options.lang),
        chapter=f".{tag}" if tag else "",
        ext=ext,
        template=options.name_template,
        output_name=options.output_name,
    )
    return next_available_path(out_dir / name)


