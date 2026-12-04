"""任意时间窗多帧抽取与接触网格图（JPEG）拼图辅助。

纯内核模块，零 FastAPI / UI 依赖：
- 均匀采样区间内的 `count` 个时间点（起/中/止覆盖，避免贴死片尾 EOF）；
- 每帧按目标宽度走 `ffmpeg` 抽帧，叠加时间戳水印后，用 `ffmpeg` 的 `tile` 滤镜
  拼成接触网格图 JPEG，供多模态探查（Standard 模式给外部 Agent，Sensitive 模式
  留在 127.0.0.1 发本机 LM Studio）。
"""

from __future__ import annotations

import math
import tempfile
from pathlib import Path

from .paths import ffmpeg_bin
from .procutil import CommandTimeout, run_command


class FrameExtractError(RuntimeError):
    """抽帧或网格图拼接失败。"""


class FrameExtractTimeout(FrameExtractError):
    """抽帧或拼接超时。"""


def sample_timestamps(
    start: float,
    end: float,
    count: int,
    *,
    duration: float | None = None,
) -> list[float]:
    """在 `[start, end]` 内均匀取 `count` 个采样点，覆盖起/中/止。"""
    s0 = max(0.0, float(start))
    s1 = max(s0, float(end))
    n = max(1, min(16, int(count)))
    span = s1 - s0
    if n == 1 or span <= 1e-4:
        pts = [s0 + span * 0.5]
    else:
        pad = min(0.05, span * 0.05)
        lo = s0 + pad
        hi = max(lo, s1 - pad)
        pts = [lo + (hi - lo) * i / float(n - 1) for i in range(n)]
    if duration is not None and duration > 0:
        cap = max(0.0, float(duration) - 0.04)
        pts = [round(min(pt, cap), 3) for pt in pts]
    else:
        pts = [round(pt, 3) for pt in pts]
    return pts


def grid_layout(count: int) -> tuple[int, int]:
    """给定帧数返回紧凑的 `(cols, rows)` 网格布局。"""
    n = max(1, int(count))
    if n == 1:
        return (1, 1)
    if n == 2:
        return (2, 1)
    cols = math.ceil(math.sqrt(n))
    rows = math.ceil(n / cols)
    return (cols, rows)


def format_timestamp_badge(seconds: float) -> str:
    """格式化帧水印时间戳（`MM:SS.d` 或 `H:MM:SS.d`）。"""
    total = max(0.0, float(seconds))
    hours = int(total // 3600)
    rest = total - hours * 3600
    minutes = int(rest // 60)
    secs = rest - minutes * 60
    if hours > 0:
        return f"{hours}:{minutes:02d}:{secs:04.1f}"
    return f"{minutes:02d}:{secs:04.1f}"


def _stamp_frame_image(path: Path, label: str) -> None:
    """在单帧左上角叠加高对比时间戳水印；缺少 Pillow 时静默跳过。"""
    try:
        from PIL import Image, ImageDraw, ImageFont
    except Exception:  # pragma: no cover - 可选依赖
        return
    try:
        with Image.open(path) as img:
            rgba = img.convert("RGBA")
            overlay = Image.new("RGBA", rgba.size, (0, 0, 0, 0))
            draw = ImageDraw.Draw(overlay)
            font_size = max(12, min(22, rgba.width // 22))
            font = None
            for candidate in (
                "/System/Library/Fonts/Menlo.ttc",
                "/System/Library/Fonts/SFNSMono.ttf",
                "/System/Library/Fonts/Helvetica.ttc",
            ):
                if Path(candidate).exists():
                    try:
                        font = ImageFont.truetype(candidate, font_size)
                        break
                    except OSError:
                        font = None
            if font is None:
                font = ImageFont.load_default()
            bbox = draw.textbbox((0, 0), label, font=font)
            tw = max(1, bbox[2] - bbox[0])
            th = max(1, bbox[3] - bbox[1])
            pad_x, pad_y = 6, 3
            x0, y0 = 6, 6
            draw.rectangle(
                [x0, y0, x0 + tw + pad_x * 2, y0 + th + pad_y * 2],
                fill=(0, 0, 0, 175),
            )
            draw.text((x0 + pad_x, y0 + pad_y - bbox[1]), label, fill=(255, 255, 255, 245), font=font)
            merged = Image.alpha_composite(rgba, overlay).convert("RGB")
            merged.save(path)
    except Exception:
        return


def _extract_one_frame(
    media: str,
    at: float,
    out_path: Path,
    *,
    cell_width: int,
    timeout: float,
) -> None:
    scale_expr = f"scale='min(iw,{cell_width})':-2"
    cmd = [
        ffmpeg_bin(),
        "-nostdin",
        "-hide_banner",
        "-loglevel",
        "error",
        "-ss",
        f"{max(0.0, at):.3f}",
        "-i",
        media,
        "-frames:v",
        "1",
        "-vf",
        scale_expr,
        "-y",
        str(out_path),
    ]
    try:
        res = run_command(cmd, timeout=timeout)
    except CommandTimeout as exc:
        raise FrameExtractTimeout("抽帧超时") from exc
    if res.returncode != 0 or not out_path.exists() or out_path.stat().st_size == 0:
        detail = (res.stderr or "").strip().splitlines()
        raise FrameExtractError(
            f"抽帧失败：{detail[-1] if detail else 'ffmpeg 没有产出图片'}"
        )


def _encode_jpeg(src: Path, dst: Path, *, timeout: float) -> bytes:
    cmd = [
        ffmpeg_bin(),
        "-nostdin",
        "-hide_banner",
        "-loglevel",
        "error",
        "-i",
        str(src),
        "-frames:v",
        "1",
        "-q:v",
        "3",
        "-y",
        str(dst),
    ]
    try:
        res = run_command(cmd, timeout=timeout)
    except CommandTimeout as exc:
        raise FrameExtractTimeout("转码 JPEG 超时") from exc
    if res.returncode != 0 or not dst.exists() or dst.stat().st_size == 0:
        detail = (res.stderr or "").strip().splitlines()
        raise FrameExtractError(
            f"转码 JPEG 失败：{detail[-1] if detail else 'ffmpeg 未产出 JPEG'}"
        )
    return dst.read_bytes()


def extract_range_frames(
    media: str | Path,
    *,
    start: float,
    end: float,
    count: int = 4,
    grid: bool = True,
    max_width: int = 960,
    duration: float | None = None,
    timeout: float = 60.0,
) -> tuple[list[float], tuple[int, int], list[bytes]]:
    """从 `[start, end]` 均匀抽帧；`grid=True` 时用 ffmpeg `tile` 滤镜拼成一张网格 JPEG。

    返回 `(timestamps, (cols, rows), jpeg_bytes_list)`：
    - `grid=True`：`jpeg_bytes_list` 长度为 1（整张接触网格图）；
    - `grid=False`：`jpeg_bytes_list` 长度为 `len(timestamps)`（逐帧 JPEG）。
    """
    media_str = str(media)
    timestamps = sample_timestamps(start, end, count, duration=duration)
    cols, rows = grid_layout(len(timestamps))
    clamped_max_w = max(160, min(1920, int(max_width)))
    if grid:
        cell_width = max(80, ((clamped_max_w // cols) // 2) * 2)
    else:
        cell_width = max(80, (clamped_max_w // 2) * 2)

    with tempfile.TemporaryDirectory(prefix="kikusub-range-frames-") as tmp:
        tmp_dir = Path(tmp)
        frame_paths: list[Path] = []
        for idx, ts in enumerate(timestamps, start=1):
            out = tmp_dir / f"frame_{idx:02d}.png"
            try:
                _extract_one_frame(
                    media_str, ts, out, cell_width=cell_width, timeout=timeout
                )
            except FrameExtractError:
                # 偶尔片尾关键帧对齐偏移会导致最后一帧空输出，退回 0.15s 重试一次
                fallback_ts = max(0.0, ts - 0.15)
                _extract_one_frame(
                    media_str, fallback_ts, out, cell_width=cell_width, timeout=timeout
                )
            _stamp_frame_image(out, f"#{idx} {format_timestamp_badge(ts)}")
            frame_paths.append(out)

        if not grid:
            jpegs = [
                _encode_jpeg(p, tmp_dir / f"frame_{idx:02d}.jpg", timeout=timeout)
                for idx, p in enumerate(frame_paths, start=1)
            ]
            return timestamps, (cols, rows), jpegs

        if len(frame_paths) == 1:
            return (
                timestamps,
                (1, 1),
                [_encode_jpeg(frame_paths[0], tmp_dir / "grid.jpg", timeout=timeout)],
            )

        grid_out = tmp_dir / "grid.jpg"
        tile_cmd = [
            ffmpeg_bin(),
            "-nostdin",
            "-hide_banner",
            "-loglevel",
            "error",
            "-framerate",
            "1",
            "-i",
            str(tmp_dir / "frame_%02d.png"),
            "-vf",
            f"tile={cols}x{rows}:padding=4:margin=4:color=black",
            "-frames:v",
            "1",
            "-q:v",
            "3",
            "-y",
            str(grid_out),
        ]
        try:
            res = run_command(tile_cmd, timeout=timeout)
        except CommandTimeout as exc:
            raise FrameExtractTimeout("拼接网格图超时") from exc
        if res.returncode != 0 or not grid_out.exists() or grid_out.stat().st_size == 0:
            detail = (res.stderr or "").strip().splitlines()
            raise FrameExtractError(
                f"拼接网格图失败：{detail[-1] if detail else 'ffmpeg tile 未产出 JPEG'}"
            )
        return timestamps, (cols, rows), [grid_out.read_bytes()]
