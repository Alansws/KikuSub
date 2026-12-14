"""任意时间窗多帧抽取与接触网格图（JPEG）拼图辅助。

纯内核模块，零 FastAPI / UI 依赖：
- 均匀采样区间内的 `count` 个时间点（起/中/止覆盖，避免贴死片尾 EOF）；
- 每帧按目标宽度走 `ffmpeg` 抽帧，叠加时间戳水印后，用 `ffmpeg` 的 `tile` 滤镜
  拼成接触网格图 JPEG，供多模态探查（Standard 模式给外部 Agent，Sensitive 模式
  留在 127.0.0.1 发本机 LM Studio）。
"""

from __future__ import annotations

import contextlib
import math
import re
import tempfile
from pathlib import Path

from .paths import ffmpeg_bin
from .procutil import CommandTimeout, run_command

_SHOWINFO_PTS_RE = re.compile(r"pts_time:(-?\d+(?:\.\d+)?)")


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


def extract_single_frame_jpeg(
    media: str | Path,
    at: float,
    *,
    max_edge: int = 1280,
    duration: float | None = None,
    timeout: float = 30.0,
) -> bytes:
    """在 ``at`` 时刻抽取单张无水印高清 JPEG，专供画面文字 OCR 使用。

    与 :func:`extract_range_frames` 不同，此函数**不叠加时间戳水印**且保留高分辨率
    （默认最长边 ≤1280px，`-q:v 2`），避免水印遮挡或低清糊字影响中日文识别。
    """
    media_str = str(media)
    ts = max(0.0, float(at))
    if duration is not None and duration > 0:
        ts = min(ts, max(0.0, float(duration) - 0.04))
    edge = max(320, min(1920, int(max_edge)))
    edge = (edge // 2) * 2
    scale_expr = (
        f"scale='if(gte(iw,ih),min(iw,{edge}),-2)':'if(gte(iw,ih),-2,min(ih,{edge}))'"
    )

    def _run_one(seek_at: float, out_path: Path) -> None:
        cmd = [
            ffmpeg_bin(),
            "-nostdin",
            "-hide_banner",
            "-loglevel",
            "error",
            "-ss",
            f"{max(0.0, seek_at):.3f}",
            "-i",
            media_str,
            "-frames:v",
            "1",
            "-vf",
            scale_expr,
            "-q:v",
            "2",
            "-y",
            str(out_path),
        ]
        try:
            res = run_command(cmd, timeout=timeout)
        except CommandTimeout as exc:
            raise FrameExtractTimeout("高清单帧抽取超时") from exc
        if res.returncode != 0 or not out_path.exists() or out_path.stat().st_size == 0:
            detail = (res.stderr or "").strip().splitlines()
            raise FrameExtractError(
                f"高清单帧抽取失败：{detail[-1] if detail else 'ffmpeg 没有产出 JPEG'}"
            )

    with tempfile.TemporaryDirectory(prefix="kikusub-ocr-frame-") as tmp:
        out = Path(tmp) / "frame.jpg"
        try:
            _run_one(ts, out)
        except FrameExtractError:
            _run_one(max(0.0, ts - 0.15), out)
        return out.read_bytes()


@contextlib.contextmanager
def extract_scan_jpegs(
    media: str | Path,
    start: float,
    end: float,
    *,
    step_s: float = 0.5,
    width: int = 960,
    max_frames: int = 400,
    duration: float | None = None,
    timeout: float = 90.0,
):
    """一次 ffmpeg 命令批量抽出 ``[start, end]`` 内的**彩色 JPEG** 帧序列。

    与 :func:`sample_thumbnails` 的区别：那边是给纯 CPU 帧差用的低清灰度 PGM；
    这边是喂给 Apple Vision 的彩色 JPEG（960px 足够识别小字，又比 1280px 快 2 倍）。

    刻意写成上下文管理器：帧是临时文件，调用方必须在 ``with`` 块内用完，
    块一结束目录即被删除——避免长选区（180s ≈ 360 帧）在磁盘上留垃圾。

    产出 ``(timestamps, paths)``：
    - ``timestamps`` 优先取 ffmpeg ``showinfo`` 的真实 PTS（``start + pts``），
      拿不到时退回 ``start + (idx + 0.5) * step_s``；
    - ``paths`` 与 ``timestamps`` 一一对应、按时间升序。
    """
    s0 = max(0.0, float(start))
    s1 = max(s0, float(end))
    if duration is not None and duration > 0:
        s1 = min(s1, float(duration))
    span = s1 - s0
    if span <= 0.05:
        yield [], []
        return

    eff_step = max(0.0625, float(step_s))
    cap = max(2, min(600, int(max_frames)))
    if span / eff_step > cap:
        eff_step = span / float(cap)
    fps = 1.0 / eff_step
    target_w = max(160, min(1920, (int(width) // 2) * 2))

    with tempfile.TemporaryDirectory(prefix="kikusub-scan-") as tmp:
        tmp_dir = Path(tmp)
        pattern = tmp_dir / "f_%04d.jpg"
        cmd = [
            ffmpeg_bin(),
            "-nostdin",
            "-hide_banner",
            "-loglevel",
            "info",
            "-ss",
            f"{s0:.3f}",
            "-t",
            f"{span:.3f}",
            "-i",
            str(media),
            "-an",
            "-sn",
            "-dn",
            "-vf",
            f"fps={fps:.6f},scale='min(iw,{target_w})':-2,showinfo",
            "-q:v",
            "4",
            "-frames:v",
            str(cap + 2),
            "-y",
            str(pattern),
        ]
        try:
            res = run_command(cmd, timeout=timeout)
        except CommandTimeout as exc:
            raise FrameExtractTimeout("批量抽帧（Apple Vision 扫描）超时") from exc

        files = sorted(tmp_dir.glob("f_*.jpg"))
        if res.returncode != 0 and not files:
            detail = (res.stderr or "").strip().splitlines()
            raise FrameExtractError(
                f"批量抽帧失败：{detail[-1] if detail else 'ffmpeg 未产出图片'}"
            )

        pts_matches = [float(m.group(1)) for m in _SHOWINFO_PTS_RE.finditer(res.stderr or "")]
        timestamps: list[float] = []
        paths: list[Path] = []
        for idx, path in enumerate(files):
            if not path.stat().st_size:
                continue
            if idx < len(pts_matches):
                ts = s0 + max(0.0, pts_matches[idx])
            else:
                ts = s0 + (idx + 0.5) * eff_step
            timestamps.append(round(min(s1, max(s0, ts)), 3))
            paths.append(path)
        yield timestamps, paths


def parse_pgm_frame(data: bytes) -> tuple[int, int, bytes]:
    """解析二进制灰度 PGM（P5）帧，返回 ``(width, height, luma_bytes)``。"""
    if not data or not data.startswith(b"P5"):
        raise ValueError("不是合法的二进制 P5 PGM 数据")
    idx = 2
    n = len(data)
    tokens: list[bytes] = []
    while len(tokens) < 3 and idx < n:
        ch = data[idx : idx + 1]
        if ch in b" \t\r\n":
            idx += 1
            continue
        if ch == b"#":
            nl = data.find(b"\n", idx)
            if nl < 0:
                break
            idx = nl + 1
            continue
        end = idx
        while end < n and data[end : end + 1] not in b" \t\r\n#":
            end += 1
        tokens.append(data[idx:end])
        idx = end
    if len(tokens) < 3:
        raise ValueError("PGM 头部字段不完整")
    width = int(tokens[0])
    height = int(tokens[1])
    maxval = int(tokens[2])
    if width <= 0 or height <= 0 or maxval <= 0 or maxval > 255:
        raise ValueError(f"不支持的 PGM 尺寸或位深：{width}x{height} maxval={maxval}")
    # P5 规范：maxval 后紧跟单个空白字符，随后即为原始字节
    if idx < n and data[idx : idx + 1] in b" \t\r\n":
        idx += 1
    expected = width * height
    payload = data[idx : idx + expected]
    if len(payload) < expected:
        raise ValueError(f"PGM 像素字节不足：{len(payload)} < {expected}")
    return width, height, payload


def sample_thumbnails(
    media: str | Path,
    start: float,
    end: float,
    *,
    step_s: float = 0.5,
    width: int = 160,
    max_frames: int = 60,
    duration: float | None = None,
    timeout: float = 30.0,
) -> tuple[list[float], list[bytes]]:
    """一次 ffmpeg 管道批量抽取 ``[start, end]`` 内的低清灰度缩略图（PGM P5）。

    长区间自动放宽步长以保证输出帧数 ≤ ``max_frames``（默认 60 帧，耗时通常 < 0.8s）。
    返回 ``(timestamps, pgm_bytes_list)``。
    """
    s0 = max(0.0, float(start))
    s1 = max(s0, float(end))
    if duration is not None and duration > 0:
        s1 = min(s1, float(duration))
    span = s1 - s0
    if span <= 0.05:
        return [], []

    cap_frames = max(2, min(240, int(max_frames)))
    eff_step = max(0.1, float(step_s))
    if span / eff_step > cap_frames:
        eff_step = span / float(cap_frames)
    fps = 1.0 / eff_step
    target_w = max(64, min(320, (int(width) // 2) * 2))

    with tempfile.TemporaryDirectory(prefix="kikusub-thumbs-") as tmp:
        tmp_dir = Path(tmp)
        pattern = tmp_dir / "thumb_%04d.pgm"
        cmd = [
            ffmpeg_bin(),
            "-nostdin",
            "-hide_banner",
            "-loglevel",
            "info",
            "-ss",
            f"{s0:.3f}",
            "-t",
            f"{span:.3f}",
            "-i",
            str(media),
            "-an",
            "-sn",
            "-dn",
            "-vf",
            f"fps={fps:.6f},scale={target_w}:-2,format=gray,showinfo",
            "-frames:v",
            str(cap_frames + 2),
            "-y",
            str(pattern),
        ]
        try:
            res = run_command(cmd, timeout=timeout)
        except CommandTimeout as exc:
            raise FrameExtractTimeout("批量缩略图采样超时") from exc

        files = sorted(tmp_dir.glob("thumb_*.pgm"))
        if res.returncode != 0 and not files:
            detail = (res.stderr or "").strip().splitlines()
            raise FrameExtractError(
                f"批量缩略图采样失败：{detail[-1] if detail else 'ffmpeg 未产出缩略图'}"
            )

        pts_matches = [float(m.group(1)) for m in _SHOWINFO_PTS_RE.finditer(res.stderr or "")]
        timestamps: list[float] = []
        frames: list[bytes] = []
        for idx, path in enumerate(files):
            raw = path.read_bytes()
            if not raw:
                continue
            if idx < len(pts_matches):
                ts = s0 + max(0.0, pts_matches[idx])
            else:
                ts = s0 + (idx + 0.5) * eff_step
            ts = round(min(s1, max(s0, ts)), 3)
            timestamps.append(ts)
            frames.append(raw)
        return timestamps, frames
