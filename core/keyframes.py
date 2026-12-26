"""视频关键帧（I-frame）PTS 索引提取与磁盘缓存。

核对台监看区支持触控板双指横滑 IINA 风格关键帧预览：
- 对 MP4/MOV/M4V 直接解析 `moov` 内的 `mvhd`/`mdhd`/`edts/elst`/`stts`/`ctts`/`stss`
  （支持 64-bit box 与 v1 时间戳），毫秒级返回精确关键帧 PTS，不启动子进程。
- 对分段 MP4（`mvex`）、空 `stss`、复杂编辑列表或非 MP4 容器（MKV/WebM/AVI 等），
  退回零解码 `ffprobe -show_entries packet=pts_time,dts_time,flags -of csv=p=0`，
  仅保留 `flags` 含 `K` 的包（绝不使用对 packet 无效的 `-skip_frame nokey`）。
"""

from __future__ import annotations

import hashlib
import json
import logging
import math
import struct
from pathlib import Path
from typing import BinaryIO

from core.paths import ffprobe_bin
from core.procutil import CommandCancelled, CommandTimeout, run_command
from core.textio import write_text_atomic

log = logging.getLogger(__name__)

_MP4_SUFFIXES = {".mp4", ".m4v", ".mov"}
_CACHE_VERSION = 1
_MAX_MOOV_BYTES = 128 * 1024 * 1024  # 防止异常损坏文件把巨大垃圾块读入内存


def _iter_boxes(data: bytes, start: int = 0, end: int | None = None):
    """遍历内存字节区间内的 ISO BMFF box：yield `(box_type, payload_start, box_end)`。"""
    limit = len(data) if end is None else min(end, len(data))
    pos = start
    while pos + 8 <= limit:
        size = struct.unpack_from(">I", data, pos)[0]
        box_type = data[pos + 4 : pos + 8]
        header = 8
        if size == 1:
            if pos + 16 > limit:
                break
            size = struct.unpack_from(">Q", data, pos + 8)[0]
            header = 16
        elif size == 0:
            size = limit - pos
        if size < header or pos + size > limit:
            break
        yield box_type, pos + header, pos + size
        pos += size


def _find_child(data: bytes, start: int, end: int, target: bytes) -> tuple[int, int] | None:
    for btype, pstart, bend in _iter_boxes(data, start, end):
        if btype == target:
            return pstart, bend
    return None


def _read_moov_bytes(fh: BinaryIO, file_size: int) -> bytes | None:
    """只扫描顶层 box 头，跳过 mdat 等大块，仅将 `moov` 读入内存。"""
    pos = 0
    while pos + 8 <= file_size:
        fh.seek(pos)
        header = fh.read(8)
        if len(header) < 8:
            return None
        size = struct.unpack_from(">I", header, 0)[0]
        box_type = header[4:8]
        hdr_len = 8
        if size == 1:
            ext = fh.read(8)
            if len(ext) < 8:
                return None
            size = struct.unpack_from(">Q", ext, 0)[0]
            hdr_len = 16
        elif size == 0:
            size = file_size - pos
        if size < hdr_len or pos + size > file_size:
            return None
        if box_type == b"moov":
            payload_size = size - hdr_len
            if payload_size <= 0 or payload_size > _MAX_MOOV_BYTES:
                return None
            data = fh.read(payload_size)
            return data if len(data) == payload_size else None
        pos += size
    return None


def _parse_timescale_box(data: bytes, start: int, end: int) -> int:
    """解析 `mvhd` 或 `mdhd` 的 timescale（支持 v0 / v1）。"""
    if start + 4 > end:
        return 0
    version = data[start]
    if version == 0:
        if start + 16 > end:
            return 0
        return struct.unpack_from(">I", data, start + 12)[0]
    if version == 1:
        if start + 24 > end:
            return 0
        return struct.unpack_from(">I", data, start + 20)[0]
    return 0


def _parse_elst_offset(
    data: bytes,
    start: int,
    end: int,
    mvhd_timescale: int,
    mdhd_timescale: int,
) -> float | None:
    """解析可选 `elst` 的时间偏移（秒）。

    - 仅支持标准 1~2 条编辑项：可选前导空编辑（`media_time == -1`）+ 正常倍速（rate=1.0）播放。
    - 复杂多段剪辑或变速返回 None，交给 `ffprobe` 兜底。
    """
    if start + 8 > end:
        return 0.0
    version = data[start]
    count = struct.unpack_from(">I", data, start + 4)[0]
    if count == 0:
        return 0.0
    if count > 2 or mvhd_timescale <= 0 or mdhd_timescale <= 0:
        return None
    pos = start + 8
    entries: list[tuple[int, int, int]] = []
    for _ in range(count):
        if version == 0:
            if pos + 12 > end:
                return None
            seg_dur, media_time, rate_int = struct.unpack_from(">IiH", data, pos)
            pos += 12
        elif version == 1:
            if pos + 20 > end:
                return None
            seg_dur, media_time, rate_int = struct.unpack_from(">QqH", data, pos)
            pos += 20
        else:
            return None
        entries.append((seg_dur, media_time, rate_int))

    empty_dur = 0
    media_time: int | None = None
    for idx, (seg_dur, mt, rate_int) in enumerate(entries):
        if mt == -1:
            if idx != 0:
                return None
            empty_dur += seg_dur
        else:
            if media_time is not None or rate_int != 1:
                return None
            media_time = mt
    if media_time is None:
        return 0.0
    return (empty_dur / mvhd_timescale) - (media_time / mdhd_timescale)


def _parse_stts(data: bytes, start: int, end: int) -> list[tuple[int, int]] | None:
    if start + 8 > end:
        return None
    count = struct.unpack_from(">I", data, start + 4)[0]
    if start + 8 + count * 8 > end:
        return None
    out: list[tuple[int, int]] = []
    pos = start + 8
    for _ in range(count):
        sc, sd = struct.unpack_from(">II", data, pos)
        out.append((sc, sd))
        pos += 8
    return out


def _parse_ctts(data: bytes, start: int, end: int) -> list[tuple[int, int]] | None:
    if start + 8 > end:
        return None
    version = data[start]
    count = struct.unpack_from(">I", data, start + 4)[0]
    if start + 8 + count * 8 > end:
        return None
    fmt = ">Ii" if version == 1 else ">II"
    out: list[tuple[int, int]] = []
    pos = start + 8
    for _ in range(count):
        sc, so = struct.unpack_from(fmt, data, pos)
        out.append((sc, so))
        pos += 8
    return out


def _parse_stss(data: bytes, start: int, end: int) -> list[int] | None:
    if start + 8 > end:
        return None
    count = struct.unpack_from(">I", data, start + 4)[0]
    if count == 0 or start + 8 + count * 4 > end:
        return None
    pos = start + 8
    return list(struct.unpack_from(f">{count}I", data, pos))


def _parse_mp4_keyframes(path: Path) -> list[float] | None:
    """从 MP4/MOV/M4V 的 `moov` 中零子进程解析关键帧 PTS 列表。

    无法精确解析（分段 MP4、无 stss、复杂编辑列表、损坏头）时返回 None，交由 ffprobe 兜底。
    """
    try:
        file_size = path.stat().st_size
        with path.open("rb") as fh:
            moov = _read_moov_bytes(fh, file_size)
    except OSError:
        return None
    if not moov:
        return None

    moov_end = len(moov)
    # 分段 MP4（fMP4）的关键帧在 moof 内，stss 通常为空
    if _find_child(moov, 0, moov_end, b"mvex") is not None:
        return None

    mvhd_box = _find_child(moov, 0, moov_end, b"mvhd")
    mvhd_timescale = _parse_timescale_box(moov, *mvhd_box) if mvhd_box else 0

    for btype, trak_s, trak_e in _iter_boxes(moov, 0, moov_end):
        if btype != b"trak":
            continue
        mdia = _find_child(moov, trak_s, trak_e, b"mdia")
        if mdia is None:
            continue
        hdlr = _find_child(moov, *mdia, b"hdlr")
        if hdlr is None or hdlr[0] + 12 > hdlr[1]:
            continue
        handler_type = moov[hdlr[0] + 8 : hdlr[0] + 12]
        if handler_type != b"vide":
            continue

        mdhd = _find_child(moov, *mdia, b"mdhd")
        mdhd_timescale = _parse_timescale_box(moov, *mdhd) if mdhd else 0
        if mdhd_timescale <= 0:
            return None

        edit_offset_s = 0.0
        edts = _find_child(moov, trak_s, trak_e, b"edts")
        if edts is not None:
            elst = _find_child(moov, *edts, b"elst")
            if elst is not None:
                parsed_offset = _parse_elst_offset(
                    moov, *elst, mvhd_timescale, mdhd_timescale
                )
                if parsed_offset is None:
                    return None
                edit_offset_s = parsed_offset

        minf = _find_child(moov, *mdia, b"minf")
        stbl = _find_child(moov, *minf, b"stbl") if minf else None
        if stbl is None:
            return None

        stts_box = _find_child(moov, *stbl, b"stts")
        stss_box = _find_child(moov, *stbl, b"stss")
        if stts_box is None or stss_box is None:
            return None

        stts = _parse_stts(moov, *stts_box)
        stss = _parse_stss(moov, *stss_box)
        if not stts or not stss:
            return None

        ctts_box = _find_child(moov, *stbl, b"ctts")
        ctts = _parse_ctts(moov, *ctts_box) if ctts_box else None

        targets = sorted(set(s for s in stss if s >= 1))
        if not targets:
            return None

        # 单次线性游程扫描：O(runs + keyframes)
        stts_idx = 0
        stts_rem = stts[0][0]
        stts_dur = stts[0][1]

        ctts_idx = 0
        ctts_rem = ctts[0][0] if ctts else 0
        ctts_off = ctts[0][1] if ctts else 0

        cur_sample = 1
        cur_dts = 0
        pts_set: set[float] = set()

        for target in targets:
            while cur_sample < target:
                step = target - cur_sample
                adv = min(step, stts_rem) if stts_rem > 0 else step
                if ctts and ctts_rem > 0:
                    adv = min(adv, ctts_rem)
                if stts_rem == 0:
                    break
                cur_dts += adv * stts_dur
                cur_sample += adv
                stts_rem -= adv
                while stts_rem == 0 and stts_idx + 1 < len(stts):
                    stts_idx += 1
                    stts_rem, stts_dur = stts[stts_idx]
                if ctts:
                    ctts_rem -= adv
                    while ctts_rem == 0 and ctts_idx + 1 < len(ctts):
                        ctts_idx += 1
                        ctts_rem, ctts_off = ctts[ctts_idx]

            if cur_sample != target:
                continue
            comp_off = ctts_off if (ctts and ctts_rem > 0) else 0
            t = (cur_dts + comp_off) / mdhd_timescale + edit_offset_s
            if not math.isfinite(t) or t < -0.5:
                continue
            if t < 0.0:
                t = 0.0
            pts_set.add(round(t, 6))

        if not pts_set:
            return None
        return sorted(pts_set)

    return None


def _probe_ffprobe_keyframes(path: Path, timeout: float = 30.0) -> list[float]:
    """零解码读取包级标志，仅保留 `flags` 含 `K` 的关键帧时间。"""
    cmd = [
        ffprobe_bin(),
        "-v",
        "error",
        "-select_streams",
        "v:0",
        "-show_entries",
        "packet=pts_time,dts_time,flags",
        "-of",
        "csv=p=0",
        str(path),
    ]
    proc = run_command(cmd, timeout=timeout)
    if proc.returncode != 0:
        raise RuntimeError(proc.stderr.strip() or f"ffprobe exit {proc.returncode}")

    pts_set: set[float] = set()
    for line in (proc.stdout or "").splitlines():
        line = line.strip()
        if not line:
            continue
        parts = line.split(",")
        if len(parts) < 3:
            continue
        pts_raw, dts_raw, flags = parts[0].strip(), parts[1].strip(), parts[2].strip()
        if "K" not in flags:
            continue
        raw = pts_raw if (pts_raw and pts_raw != "N/A") else dts_raw
        if not raw or raw == "N/A":
            continue
        try:
            t = float(raw)
        except ValueError:
            continue
        if not math.isfinite(t) or t < 0.0:
            continue
        pts_set.add(round(t, 6))
    return sorted(pts_set)


def extract_keyframes(path: Path, *, timeout: float = 30.0) -> tuple[list[float], str]:
    """提取关键帧 PTS 列表，返回 `(keyframes, source)`。"""
    if path.suffix.lower() in _MP4_SUFFIXES:
        parsed = _parse_mp4_keyframes(path)
        if parsed is not None:
            return parsed, "mp4"
    return _probe_ffprobe_keyframes(path, timeout=timeout), "ffprobe"


def _cache_file(cache_dir: Path, resolved_path: str) -> Path:
    digest = hashlib.sha1(resolved_path.encode("utf-8")).hexdigest()[:20]
    return cache_dir / f"{digest}.kf.json"


def load_or_extract_keyframes(
    path: Path,
    cache_dir: Path | None = None,
    *,
    timeout: float = 30.0,
) -> tuple[list[float], str]:
    """带磁盘缓存的关键帧提取入口。

    缓存按 `(resolved_path, st_size, st_mtime_ns)` 校验；仅非空成功结果才落盘，
    避免临时超时或损坏状态被永久固化。
    """
    try:
        resolved = str(path.resolve(strict=True))
        st = path.stat()
    except OSError as exc:
        log.warning("关键帧提取前读取文件失败 | %s | %s", path, exc)
        return [], "error"

    cfile = _cache_file(cache_dir, resolved) if cache_dir is not None else None
    if cfile is not None and cfile.is_file():
        try:
            payload = json.loads(cfile.read_text(encoding="utf-8"))
            if (
                isinstance(payload, dict)
                and payload.get("v") == _CACHE_VERSION
                and payload.get("size") == st.st_size
                and payload.get("mtime_ns") == st.st_mtime_ns
                and isinstance(payload.get("keyframes"), list)
            ):
                return payload["keyframes"], "cache"
        except (OSError, json.JSONDecodeError, ValueError):
            pass

    try:
        values, source = extract_keyframes(path, timeout=timeout)
    except (CommandTimeout, CommandCancelled, RuntimeError, OSError) as exc:
        log.warning("关键帧提取失败，前端将降级擦洗 | %s | %s", path.name, exc)
        return [], "error"

    if cfile is not None and values:
        try:
            write_text_atomic(
                cfile,
                json.dumps(
                    {
                        "v": _CACHE_VERSION,
                        "size": st.st_size,
                        "mtime_ns": st.st_mtime_ns,
                        "source": source,
                        "keyframes": values,
                    },
                    separators=(",", ":"),
                ),
            )
        except OSError as exc:
            log.debug("写入关键帧缓存失败 | %s | %s", cfile, exc)

    return values, source
