"""480p 监看代理压制（无 UI 依赖）。

Chromium 解不开 MKV / HEVC，所以导入后要么让用户看原片（黑屏），要么压一份 480p
H.264 代理。这份代理是「拖动进度条流畅秒开」的前提。

从 `app.py` 的 `manual_transcode_proxy_generator` 抽出编排，保留全部工程约束：

- **标准路径失败要回退**：默认多核 CPU（软解 + libx264）→ VideoToolbox 全硬解 →
  软解 + VideoToolbox 编码 → libx264 CPU；实时压制失败后再走一次非实时的 `create_proxy`。
  默认不是硬件，原因见 `build_streaming_cmd()` 的实测记录。
- **写 `*.part.mp4` 再原子 rename**：半成品绝不能被下一次「历史代理」当成成品复用。
- **进度只认单调值**：ffmpeg 偶发回退 `out_time_us` 时进度条不许倒走；探不到时长
  就用 `percent=None` 的不确定进度态，不凭空造百分比。
"""

from __future__ import annotations

import hashlib
import json
import logging
import os
import re
import subprocess
import sys
import tempfile
import time
import unicodedata
from dataclasses import dataclass
from pathlib import Path
from typing import Sequence

from .export_progress import ProgressTracker
from .glossary import GENERIC_ROOTS
from .paths import OUTPUT_DIR, ffmpeg_bin, ffprobe_bin
from .procutil import (
    SPAWN_LOCK,
    CommandCancelled,
    CommandTimeout,
    is_shutting_down,
    register_process,
    run_command,
    tail,
    terminate_process,
    unregister_process,
)
from .textio import write_text_atomic

log = logging.getLogger(__name__)

PROXIES_DIR = OUTPUT_DIR / "web_proxies"
# 用户指定的监看文件**只写指针**，不复制、不链接；指针放在与缓存代理不同的目录，
# 这样「web_proxies/ 里只有软件自己压出来的缓存」永远成立（退出清理也只看那里）。
MONITOR_DIR = "monitor"
MIN_PROXY_BYTES = 50 * 1024
PROXY_MAX_BYTES = 8 * 1024**3
ORPHAN_PART_AGE_S = 3600.0
PROGRESS_INTERVAL_S = 0.3


def _proxy_max_bytes() -> int:
    raw = os.environ.get("KIKUSUB_PROXY_MAX_BYTES", "").strip()
    if raw:
        try:
            val = int(raw)
            if val > 0:
                return val
        except ValueError:
            pass
    return PROXY_MAX_BYTES


def prune_proxy_cache(
    proxy_dir: Path | None = None,
    *,
    keep_paths: Sequence[Path | str] = (),
    max_bytes: int | None = None,
) -> tuple[int, int]:
    """按 mtime 从旧到新淘汰超出上限的非活跃 `*_preview.mp4`，并清理超过 1 小时的孤儿 `*.part.mp4`。"""
    folder = Path(proxy_dir) if proxy_dir is not None else proxies_dir()
    if not folder.is_dir():
        return (0, 0)

    keep_resolved: set[Path] = set()
    for kp in keep_paths:
        try:
            keep_resolved.add(Path(kp).resolve())
        except OSError:
            keep_resolved.add(Path(kp).absolute())

    removed = 0
    freed = 0
    now = time.time()

    # 1. 清理超过 1 小时的孤儿 *.part.mp4
    for part in folder.glob("*.part.mp4"):
        if not part.is_file():
            continue
        try:
            if part.resolve() in keep_resolved:
                continue
            st = part.stat()
            if now - st.st_mtime >= ORPHAN_PART_AGE_S:
                part.unlink()
                removed += 1
                freed += st.st_size
        except OSError:
            continue

    # 2. 按 mtime LRU 淘汰 *_preview.mp4
    limit = _proxy_max_bytes() if max_bytes is None else max(0, int(max_bytes))
    entries: list[tuple[float, int, Path, bool]] = []
    total_bytes = 0
    for item in folder.glob("*_preview.mp4"):
        if not item.is_file():
            continue
        try:
            st = item.stat()
            is_kept = item.resolve() in keep_resolved
        except OSError:
            continue
        total_bytes += st.st_size
        entries.append((st.st_mtime, st.st_size, item, is_kept))

    if total_bytes <= limit:
        return (removed, freed)

    entries.sort(key=lambda row: row[0])  # 最旧的在前
    for _mtime, size, item, is_kept in entries:
        if total_bytes <= limit:
            break
        if is_kept:
            continue
        try:
            item.unlink()
            total_bytes -= size
            removed += 1
            freed += size
        except OSError:
            continue

    if removed:
        log.info("代理缓存 LRU 清理 | removed=%d freed=%d", removed, freed)
    return (removed, freed)

ProgressCb = "callable"


@dataclass(slots=True)
class ProxyResult:
    path: Path
    reused: bool = False
    fallback: bool = False
    duration: float = 0.0
    elapsed: float = 0.0
    size: int = 0

    def to_dict(self) -> dict:
        return {
            "path": str(self.path),
            "name": self.path.name,
            "reused": self.reused,
            "fallback": self.fallback,
            "duration": self.duration,
            "elapsed": self.elapsed,
            "size": self.size,
        }


def proxies_dir(output_dir: Path | None = None) -> Path:
    base = Path(output_dir) if output_dir else OUTPUT_DIR
    return base / "web_proxies"


def proxy_paths(media_path: Path, output_dir: Path | None = None) -> tuple[Path, Path]:
    """返回 `(正式代理, 半成品)`。文件名带片源体积，片源被替换后旧代理自动失效。"""
    media_path = Path(media_path)
    size = media_path.stat().st_size if media_path.exists() else 0
    folder = proxies_dir(output_dir)
    stem = f"{media_path.stem}_{size}_preview"
    return folder / f"{stem}.mp4", folder / f"{stem}.part.mp4"


def drop_broken_proxy(path: Path) -> None:
    """压制失败时删掉半成品，否则下一次点击会把它当成「历史代理」秒级复用。"""
    try:
        if path.exists():
            path.unlink()
    except Exception:
        pass


def get_existing_proxy(media_path: Path, output_dir: Path | None = None) -> Path | None:
    """检查是否已经存在压制好的轻量监看代理成片。"""
    media_path = Path(media_path)
    folder = proxies_dir(output_dir)
    standard, _ = proxy_paths(media_path, output_dir)

    if standard.exists() and standard.stat().st_size > MIN_PROXY_BYTES:
        return standard

    # 历史命名（旧版本没有体积字段）不能无条件复用：同名片源被替换后，
    # 旧代理的画面和当前字幕会错位。只接受文件名中体积与当前片源一致的后缀。
    file_size = media_path.stat().st_size if media_path.exists() else 0
    legacy: list[Path] = []
    for cand in folder.glob("*_preview.mp4"):
        if not cand.name.startswith(f"{media_path.stem}_"):
            continue
        match = re.search(r"_(\d+)_preview\.mp4$", cand.name)
        if match is None or int(match.group(1)) != file_size:
            continue
        try:
            if cand.stat().st_size > MIN_PROXY_BYTES:
                legacy.append(cand)
        except OSError:
            continue
    legacy.sort(key=lambda p: p.stat().st_mtime, reverse=True)
    return legacy[0] if legacy else None


def _normalize_path_str(raw: str, form: str = "NFC") -> str:
    return unicodedata.normalize(form, raw)


def _resolved_media_key(media_path: Path, *, form: str = "NFC") -> str:
    path = Path(media_path)
    try:
        resolved = path.resolve()
    except OSError:
        resolved = path.absolute()
    return _normalize_path_str(resolved.as_posix(), form)


def normalized_media_key(media_path: Path) -> str:
    """返回 NFC 归一化后的绝对路径键，供跨模块去重与同轨比对。"""
    return _resolved_media_key(media_path, form="NFC")


def monitor_path(
    media_path: Path,
    output_dir: Path | None = None,
    *,
    _norm: str = "NFC",
    project_dir: str | Path | None = None,
) -> Path:
    """用户指定监看文件的指针路径。

    文件名带片源路径指纹 + 体积：同名的 `EP01.mkv` 放在两个目录里不会互相覆盖，
    片源被替换后旧指针也不会被当成同一部片（与 `proxy_paths` 的体积字段同口径）。
    """
    if project_dir:
        return Path(project_dir) / "monitor.json"
    media_path = Path(media_path)
    key = _resolved_media_key(media_path, form=_norm)
    digest = hashlib.sha1(key.encode("utf-8")).hexdigest()[:10]
    stem = _normalize_path_str(media_path.stem, _norm)
    base = Path(output_dir) if output_dir else OUTPUT_DIR
    return base / MONITOR_DIR / f"{stem}.{digest}.monitor.json"


# 能当「监看画面」的图片后缀。**只记指针、不解码校验**：浏览器会兜底，
# 服务端多做一次 PIL 解码只会把「选一张 20 MB 的 PNG」变成几秒的卡顿。
IMAGE_SUFFIXES = {".jpg", ".jpeg", ".png", ".webp", ".bmp", ".avif", ".gif"}

# 封面图在舞台上的两种摆放方式：contain 不裁切（默认，封面常有文字）、cover 铺满。
MONITOR_FITS = ("contain", "cover")


def _visual_for(source: Path) -> str:
    """按后缀猜「这一份监看画面是视频还是图片」（v1 指针没有 visual 字段时用它）。"""
    return "image" if source.suffix.lower() in IMAGE_SUFFIXES else "video"


def write_monitor_source(
    media_path: Path,
    source_path: Path,
    output_dir: Path | None = None,
    *,
    visual: str | None = None,
    fit: str | None = None,
    project_dir: str | Path | None = None,
) -> Path:
    """记下「核对台监看画面放哪个文件」，返回指针文件路径。

    **只写一个 JSON 指针**：源文件一个字节都不碰、不复制、不硬链接。用户选原片、
    选代理、选任意本地视频、选一张封面图都是合法选择（2026-11-27 用户要求
    「画面放什么完全由用户决定」），所以这里不做「不许选原片」之类的拦截。

    指针里带 `media_path`：读取时要求与当前媒体完全一致，避免同名片源串台。

    指针升到 v2：多出 `visual`（video / image）与 `fit`（contain / cover）。
    v1 指针继续可读（`read_monitor_meta` 按后缀推断 visual、fit 缺省 contain），
    所以老用户升级后不会丢已经选好的监看画面。
    """
    media_path = Path(media_path)
    source = Path(source_path).expanduser()
    try:
        source = source.resolve(strict=True)
    except OSError as exc:
        raise ValueError(f"监看视频不存在：{source_path}") from exc
    if not source.is_file():
        raise ValueError(f"不是普通文件：{source}")

    resolved_visual = visual or _visual_for(source)
    if resolved_visual not in ("video", "image"):
        raise ValueError(f"未知的画面类型：{resolved_visual}")
    resolved_fit = fit or "contain"
    if resolved_fit not in MONITOR_FITS:
        raise ValueError(f"未知的画面摆放方式：{resolved_fit}")

    marker = monitor_path(media_path, output_dir, project_dir=project_dir)
    marker.parent.mkdir(parents=True, exist_ok=True)
    payload = json.dumps(
        {
            "version": 2,
            "media_path": _resolved_media_key(media_path),
            "source": source.as_posix(),
            "visual": resolved_visual,
            "fit": resolved_fit,
            "at": time.time(),
        },
        ensure_ascii=False,
    )
    write_text_atomic(marker, payload)
    if not project_dir:
        legacy_nfd = monitor_path(media_path, output_dir, _norm="NFD")
        if legacy_nfd != marker and legacy_nfd.exists():
            try:
                legacy_nfd.unlink()
            except OSError:
                pass
    return marker


def _read_monitor_meta_entry(
    media_path: Path,
    output_dir: Path | None = None,
    *,
    project_dir: str | Path | None = None,
) -> tuple[dict, Path, float] | None:
    """读取监看指针及元信息 `(meta_dict, marker_path, stamp)`。"""
    if project_dir:
        candidates = [monitor_path(media_path, output_dir, project_dir=project_dir)]
    else:
        nfc_marker = monitor_path(media_path, output_dir, _norm="NFC")
        nfd_marker = monitor_path(media_path, output_dir, _norm="NFD")
        candidates = [nfc_marker] if nfd_marker == nfc_marker else [nfc_marker, nfd_marker]
    expected_key = _resolved_media_key(media_path, form="NFC")

    for marker in candidates:
        try:
            data = json.loads(marker.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            continue
        if not isinstance(data, dict):
            continue
        if not project_dir:
            stored_key = _normalize_path_str(str(data.get("media_path") or ""), "NFC")
            if stored_key != expected_key:
                continue
        raw = str(data.get("source") or "")
        if not raw:
            continue
        source = Path(raw)
        try:
            if not source.is_file():
                nfc_source = Path(_normalize_path_str(raw, "NFC"))
                if not nfc_source.is_file():
                    continue
                source = nfc_source
        except OSError:
            continue
        # v1 指针没有这两个字段：按后缀推断 / 用默认值，升级后不丢用户的选择。
        visual = str(data.get("visual") or "")
        if visual not in ("video", "image"):
            visual = _visual_for(source)
        fit = str(data.get("fit") or "")
        if fit not in MONITOR_FITS:
            fit = "contain"
        try:
            stamp = float(data.get("at") or 0.0)
        except (TypeError, ValueError):
            stamp = 0.0
        if stamp <= 0.0:
            try:
                stamp = marker.stat().st_mtime
            except OSError:
                stamp = 0.0
        return ({"source": source, "visual": visual, "fit": fit}, marker, stamp)
    return None


def read_monitor_meta(
    media_path: Path,
    output_dir: Path | None = None,
    *,
    project_dir: str | Path | None = None,
) -> dict | None:
    """读回监看指针的完整信息：``{"source": Path, "visual": str, "fit": str}``。

    没有 / 损坏 / 不是这部片 / 源文件已被移走都返回 None。

    失效时**不删除任何东西**：用户的文件本来就不归我们管，清掉指针也只会让
    「文件临时在移动硬盘上」这种情况永久丢失选择。
    """
    entry = _read_monitor_meta_entry(media_path, output_dir, project_dir=project_dir)
    return entry[0] if entry is not None else None


def read_monitor_source(
    media_path: Path,
    output_dir: Path | None = None,
    *,
    project_dir: str | Path | None = None,
) -> Path | None:
    """读回用户指定的监看文件（只要路径，供 `?proxy=1` 直接读盘）。

    返回值契约**不变**（`Path | None`）：`tests/test_proxy.py` 与
    `server/media.py::proxy_path` 都依赖它，内部转调 `read_monitor_meta`。
    """
    meta = read_monitor_meta(media_path, output_dir, project_dir=project_dir)
    return meta["source"] if meta else None


def clear_monitor_source(
    media_path: Path,
    output_dir: Path | None = None,
    *,
    project_dir: str | Path | None = None,
) -> bool:
    """丢掉「监看覆盖」指针；返回是否真的删掉了东西。

    只删这个 JSON：`web_proxies/` 的缓存与用户的原片 / 外部视频都不动。
    """
    if project_dir:
        markers = [monitor_path(media_path, output_dir, project_dir=project_dir)]
    else:
        markers = list(
            dict.fromkeys(
                [
                    monitor_path(media_path, output_dir, _norm="NFC"),
                    monitor_path(media_path, output_dir, _norm="NFD"),
                ]
            )
        )
    removed = False
    for marker in markers:
        try:
            marker.unlink()
            removed = True
        except FileNotFoundError:
            continue
        except OSError:
            log.warning("监看指针删除失败 | %s", marker, exc_info=True)
    return removed


def is_generic_media_dir(folder: Path) -> bool:
    """判断父目录是否为通用大根目录（Downloads / Desktop 等），避免跨作品串图。"""
    name = _normalize_path_str(folder.name, "NFC").lower()
    return (not name) or (name in GENERIC_ROOTS)


def find_sibling_cover_meta(
    media_path: Path,
    output_dir: Path | None = None,
    *,
    audio_suffixes: Sequence[str] | set[str],
) -> dict | None:
    """在非通用目录中查找同目录最新绑定的纯音频封面指针。"""
    path = Path(media_path)
    try:
        resolved = path.resolve()
    except OSError:
        resolved = path.absolute()
    if is_generic_media_dir(resolved.parent):
        return None
    self_key = _resolved_media_key(resolved, form="NFC")
    try:
        items = list(resolved.parent.iterdir())
    except OSError:
        return None

    candidates: list[tuple[int, float, dict]] = []
    for item in items:
        if not item.is_file():
            continue
        if _resolved_media_key(item, form="NFC") == self_key:
            continue
        if item.suffix.lower() not in audio_suffixes:
            continue
        entry = _read_monitor_meta_entry(item, output_dir)
        if entry is None:
            continue
        meta, marker_path, stamp = entry
        if meta["visual"] != "image":
            continue
        try:
            mtime_ns = marker_path.stat().st_mtime_ns
        except OSError:
            mtime_ns = 0
        candidates.append((mtime_ns, stamp, meta))

    if not candidates:
        return None
    candidates.sort(key=lambda row: (row[0], row[1]), reverse=True)
    return candidates[0][2]


def build_streaming_cmd(media_path: Path, dest: Path) -> tuple[list[str], str, str]:
    """实时压制命令：返回 `(命令, 阶段文案, 备注)`。

    **默认走多核 CPU（软解 + libx264 ultrafast）**，这不是「退回旧方案」：

    2026-11-25 在 M4 Pro 上用同一段 1080p H.264 片源实测 120 秒：

    - `-hwaccel videotoolbox` 硬解 + `h264_videotoolbox` 编码：14.8×（约 9.9 s CPU /
      8.1 s 墙钟），CPU/GPU 利用率都很低；
    - 软解 + `h264_videotoolbox` 编码：29.9×（约 18.6 s CPU / 4.0 s 墙钟）；
    - 软解 + `libx264 -preset ultrafast -crf 28`：51×，但 480p 只有 ~0.9 Mbps，
      画面偏软；
    - 软解 + `libx264 -preset ultrafast -crf 20`：约 48×（60 秒样本 11.6 s CPU /
      1.26 s 墙钟），约 2.1 Mbps，和旧 VideoToolbox 2200k 的画面 / 体积同档。

    VideoToolbox 的固定功能硬件在「1080p 解码 → 480p 缩放」这一档反而不如 CPU：
    硬解帧还要下载回系统内存再做 scale，而 M4 Pro 的软解 + x264 可以并行吃满多核。
    因此这里先走 CPU；硬件方案仍保留在 `create_proxy()` 的回退链里，遇到 x264 不可用
    或特殊片源时仍会自动尝试。**不要为了「用上硬件」改回 `-hwaccel videotoolbox`**。
    """
    return (
        [
            ffmpeg_bin(), "-y", "-nostdin", "-threads", "0",
            "-i", str(media_path),
            "-vf", "scale=-2:480,format=yuv420p",
            "-c:v", "libx264", "-preset", "veryfast", "-crf", "24",
            "-maxrate", "1800k", "-bufsize", "3600k",
            "-c:a", "aac", "-b:a", "128k",
            "-movflags", "+faststart",
            "-progress", "pipe:1",
            str(dest),
        ],
        "正在启动多核 CPU 压制…",
        "libx264 CPU 多核编码中",
    )


def create_proxy(media_path: Path, dest: Path | None = None, cancel_event=None) -> Path | None:
    """非实时回退压制（三条命令依次尝试）。失败会删除半成品。"""
    media_path = Path(media_path)
    if dest is None:
        dest, _ = proxy_paths(media_path)
    dest = Path(dest)
    dest.parent.mkdir(parents=True, exist_ok=True)

    base = [ffmpeg_bin(), "-y", "-nostdin", "-threads", "0", "-i", str(media_path)]
    video_filter = "scale=-2:480,format=yuv420p"
    audio_args = ["-c:a", "aac", "-b:a", "128k", "-movflags", "+faststart"]
    attempts: list[tuple[str, list[str], float]] = []

    if sys.platform == "darwin":
        attempts.append((
            "VideoToolbox 全硬件",
            [ffmpeg_bin(), "-y", "-nostdin", "-hwaccel", "videotoolbox", "-i", str(media_path),
             "-vf", video_filter, "-c:v", "h264_videotoolbox", "-b:v", "2200k",
             *audio_args, str(dest)],
            1200.0,
        ))
        attempts.append((
            "软解 + VideoToolbox 编码",
            [*base, "-vf", video_filter, "-c:v", "h264_videotoolbox", "-b:v", "2200k",
             *audio_args, str(dest)],
            1200.0,
        ))

    attempts.append((
        "libx264 CPU",
        [*base, "-vf", "scale=-2:480", "-c:v", "libx264", "-pix_fmt", "yuv420p",
         "-preset", "ultrafast", "-crf", "28", *audio_args, str(dest)],
        1800.0,
    ))

    for label, cmd, timeout in attempts:
        log.info("代理压制方案 | %s | dest=%s", label, dest.name)
        try:
            result = run_command(cmd, timeout=timeout, cancel_event=cancel_event)
        except CommandCancelled:
            drop_broken_proxy(dest)
            raise
        except CommandTimeout as exc:
            log.warning("代理压制超时 | %s | %s", label, tail(exc.stderr, 800))
            drop_broken_proxy(dest)
            continue
        except Exception as exc:
            log.warning("代理压制启动失败 | %s | %s", label, exc)
            drop_broken_proxy(dest)
            continue

        if result.returncode == 0 and dest.exists() and dest.stat().st_size > 1024:
            log.info("代理压制成功 | %s | %s", label, dest.name)
            return dest
        log.warning(
            "代理压制失败 | %s | rc=%s | %s", label, result.returncode, tail(result.stderr, 800)
        )
        drop_broken_proxy(dest)

    return None


def probe_duration(media_path: Path) -> float:
    """探不到时长就返回 0（前端据此走不确定进度，不要瞎猜）。"""
    try:
        proc = run_command(
            [ffprobe_bin(), "-v", "error", "-show_entries", "format=duration",
             "-of", "default=nw=1:nk=1", str(media_path)],
            timeout=20,
        )
        return max(0.0, float(proc.stdout.strip()))
    except Exception:
        return 0.0


def run_proxy_job(
    media_path: Path,
    *,
    on_progress=None,
    cancel_event=None,
    output_dir: Path | None = None,
) -> ProxyResult:
    """压制 480p 监看代理。阻塞调用；进度通过 `on_progress(event)` 抛出。

    `event` 形如::

        {"percent": 42, "out_s": 123.4, "duration": 293.0,
         "speed": "3.2x", "stage": "正在压制 480p 流畅监看代理…", "note": "…"}

    `percent` 可能是 `None`：时长未知或回退压制时走「不确定进度」。
    """
    media_path = Path(media_path)
    started = time.perf_counter()

    existing = get_existing_proxy(media_path, output_dir)
    if existing is not None:
        return ProxyResult(
            path=existing,
            reused=True,
            duration=probe_duration(media_path),
            elapsed=time.perf_counter() - started,
            size=existing.stat().st_size,
        )

    standard, partial = proxy_paths(media_path, output_dir)
    partial.parent.mkdir(parents=True, exist_ok=True)
    drop_broken_proxy(partial)

    duration = probe_duration(media_path)
    tracker = ProgressTracker(duration) if duration and duration > 0 else None
    cmd, stage_text, note = build_streaming_cmd(media_path, partial)

    def emit(percent, out_s, speed, stage=None, note_text=None, snap=None):
        if on_progress is None:
            return
        event = {
            "percent": percent,
            "out_s": round(out_s, 2),
            "duration": round(duration, 2),
            "speed": speed,
            "stage": stage or "正在压制 480p 流畅监看代理…",
            "note": note_text or note,
        }
        if snap is not None:
            event.update(
                {
                    "progress_pct": round(snap.percent, 2),
                    "eta_s": round(snap.eta_s, 2) if snap.eta_s is not None else None,
                    "avg_speed": round(snap.avg_speed_x, 3),
                    "elapsed_s": round(snap.elapsed_s, 2),
                }
            )
        on_progress(event)

    emit(None, 0.0, "1.0x", stage_text, "初始化编码器")

    proc = None
    ok = False
    max_out_s = 0.0
    speed = "1.0x"
    err_tail = ""
    err_file = tempfile.TemporaryFile(mode="w+", encoding="utf-8", errors="replace")
    try:
        # 与「开始关机」互斥：check + Popen + register 必须在 SPAWN_LOCK 里，
        # 否则 sidecar 收到 SIGTERM 后刚出生的 ffmpeg 会成为注册表之外的孤儿
        # （用户报过「应用退出了，代理还在压」）。红线 3。
        with SPAWN_LOCK:
            if is_shutting_down():
                raise CommandCancelled("正在退出，不再启动代理压制")
            proc = subprocess.Popen(
                cmd, stdout=subprocess.PIPE, stderr=err_file, text=True, bufsize=1
            )
            register_process(proc)
        last_emit = time.time()
        last_pct: int | None = -1
        cancelled = False

        while True:
            if cancel_event is not None and cancel_event.is_set():
                cancelled = True
                terminate_process(proc)
                break

            line = proc.stdout.readline() if proc.stdout else ""
            if not line and proc.poll() is not None:
                break
            line_str = line.strip()
            if "=" in line_str:
                key, value = line_str.split("=", 1)
                key, value = key.strip(), value.strip()
                if key == "out_time_us":
                    try:
                        # 只认单调值：ffmpeg 偶发回退/重置时进度条绝不倒走
                        max_out_s = max(max_out_s, float(value) / 1_000_000.0)
                    except ValueError:
                        pass
                    if tracker is not None:
                        tracker.feed("out_time_us", value)
                elif key == "speed" and value.endswith("x"):
                    speed = value
                    if tracker is not None:
                        tracker.feed("speed", value)

            now = time.time()
            if now - last_emit < PROGRESS_INTERVAL_S:
                continue
            snap = None
            if tracker is not None:
                tracker.sample()
                snap = tracker.snapshot()
                percent = int(snap.percent)
            else:
                percent = None
            # 百分比没变就不刷新（只偶尔补一次速度），避免无意义重绘造成闪烁
            if percent == last_pct and now - last_emit < 1.5:
                continue
            last_pct = percent
            last_emit = now
            emit(percent, max_out_s, speed, snap=snap)

        if cancelled:
            raise CommandCancelled("代理压制已取消")

        proc.wait(timeout=10)
        ok = proc.returncode == 0
    except CommandCancelled:
        raise
    except Exception:
        log.exception("代理实时压制异常 | media=%s", media_path.name)
    finally:
        if proc is not None and proc.poll() is None:
            log.warning("终止代理 ffmpeg | pid=%s", proc.pid)
            terminate_process(proc)
        unregister_process(proc)
        try:
            err_file.seek(0)
            err_tail = tail(err_file.read(), 1500)
        except Exception:
            err_tail = ""
        try:
            err_file.close()
        except Exception:
            pass

    if ok:
        try:
            if partial.exists() and partial.stat().st_size > MIN_PROXY_BYTES:
                os.replace(partial, standard)
            else:
                ok = False
        except OSError:
            log.exception("代理成片 rename 失败 | %s", partial.name)
            ok = False

    if ok:
        prune_proxy_cache(standard.parent, keep_paths=(standard,))
        emit(100 if duration > 0 else None, duration or max_out_s, speed,
             "压制完成，正在载入监看画面…", "收尾：生成波形峰值")
        log.info("代理压制完成 | %s", standard.name)
        return ProxyResult(
            path=standard,
            duration=duration,
            elapsed=time.perf_counter() - started,
            size=standard.stat().st_size,
        )

    drop_broken_proxy(partial)
    log.warning("标准代理压制失败 | stderr=%s", err_tail)
    emit(None, 0.0, "回退模式", "标准压制失败，正在切换回退压制…", "软解编码（不确定进度）")

    try:
        fallback = create_proxy(media_path, dest=partial, cancel_event=cancel_event)
    except CommandCancelled:
        raise

    if fallback and fallback.exists() and fallback.stat().st_size > MIN_PROXY_BYTES:
        try:
            os.replace(partial, standard)
        except OSError:
            log.exception("回退代理 rename 失败 | %s", partial.name)
            drop_broken_proxy(partial)
            raise RuntimeError("代理压制未能成功（回退方案 rename 失败）")
        prune_proxy_cache(standard.parent, keep_paths=(standard,))
        log.info("代理回退压制完成 | %s", standard.name)
        return ProxyResult(
            path=standard,
            fallback=True,
            duration=duration,
            elapsed=time.perf_counter() - started,
            size=standard.stat().st_size,
        )

    drop_broken_proxy(partial)
    raise RuntimeError("代理压制未能成功")
