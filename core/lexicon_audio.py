"""个人词库例句的**原片原声切片**（P4，2026-12-15）。

只做「给媒体路径 + 起止时间 → 一小段可离线播放的 Opus/Ogg」这一件事：

- 落盘目录：``{user_data_dir}/lexicon_audio/``（文件 0600，目录 0700），
  可用 ``KIKUSUB_LEXICON_AUDIO_DIR`` 覆盖（单测与截图隔离）；
- 裁剪：ffmpeg 走 ``core.paths.ffmpeg_bin()`` + ``core.procutil.run_command``
  （红线 3，不许裸命令名），前后各留 0.15s，单句硬上限 8s，32kbps 单声道；
- 孤儿回收：删卡 / 删例句后不立刻删文件，而是在 ``.orphans.json`` 记时刻，
  过了宽限期仍无人引用才删；撤销把卡片恢复后引用还在，清理会自动跳过；
- 文件名由内容决定（``lex_<卡片哈希8>_<范围哈希6>.ogg``），不是用户输入，
  服务端读取时只认正则白名单并校验 resolve 后仍在音频目录内（防路径穿越）。
"""

from __future__ import annotations

import hashlib
import json
import os
import re
import tempfile
import threading
import time
from pathlib import Path
from typing import Any, Iterable

from .audio_clip import probe_audio_stream
from .paths import ffmpeg_bin
from .procutil import CommandCancelled, CommandTimeout, run_command
from .textio import write_text_atomic

AUDIO_DIR_ENV = "KIKUSUB_LEXICON_AUDIO_DIR"
GRACE_ENV = "KIKUSUB_LEXICON_ORPHAN_GRACE_S"

PAD_S = 0.15
MAX_CLIP_S = 8.0
MIN_CLIP_S = 0.05
BITRATE = "32k"
SAMPLE_RATE = 24000
#: 单句 Opus 切片的大小守卫：正常 8 秒也只有 30–40KB，超过这个数说明参数跑偏。
MAX_CLIP_BYTES = 512 * 1024
#: 孤儿切片默认宽限期：撤销栈在会话内有效，7 天给足反悔与跨天整理时间。
DEFAULT_GRACE_S = 7 * 24 * 3600
TIMEOUT_S = 30.0

CLIP_NAME_RE = re.compile(r"^lex_[a-f0-9]{8}_[a-f0-9]{6}\.ogg$")
# 锁顺序不变式：全局唯一方向为 lexicon._LOCK → lexicon_audio._ORPHAN_LOCK，
# 禁止在持有 _ORPHAN_LOCK 时反向获取 lexicon._LOCK。
_ORPHAN_LOCK = threading.RLock()


class LexiconAudioError(ValueError):
    """可读的切片失败（服务层转成 422 文案）。"""


def audio_dir() -> Path:
    """切片目录：环境变量优先，否则与 lexicon.json 同级（用户数据目录）。"""
    raw = (os.environ.get(AUDIO_DIR_ENV) or "").strip()
    if raw:
        return Path(raw).expanduser().resolve()
    from . import lexicon

    return lexicon.default_path().expanduser().resolve().parent / "lexicon_audio"


def _grace_seconds() -> float:
    raw = (os.environ.get(GRACE_ENV) or "").strip()
    try:
        value = float(raw)
    except ValueError:
        return float(DEFAULT_GRACE_S)
    return max(0.0, value)


def plan_range(start: float, end: float, *, pad: float = PAD_S) -> tuple[float, float]:
    """字幕起止 → 实际裁剪范围：前后留白、夹到 0、长度硬上限 8 秒。"""
    try:
        s = float(start)
        e = float(end)
    except (TypeError, ValueError) as exc:
        raise LexiconAudioError("起止时间不是数字") from exc
    if s != s or e != e:
        raise LexiconAudioError("起止时间不是有效数字")
    if e <= s:
        raise LexiconAudioError("片段终点必须大于起点")
    lo = max(0.0, s - max(0.0, float(pad)))
    hi = max(0.0, e + max(0.0, float(pad)))
    if hi - lo > MAX_CLIP_S:
        hi = lo + MAX_CLIP_S
    if hi - lo < MIN_CLIP_S:
        raise LexiconAudioError("片段太短，裁不出有效音频")
    return round(lo, 3), round(hi, 3)


def clip_name(card_id: str, media_path: str | Path, start: float, end: float) -> str:
    """确定性文件名：同一张卡 + 同一媒体 + 同一范围重复收录得到同一个切片。"""
    try:
        path = Path(str(media_path))
        stat = path.stat()
        identity = f"{path.resolve()}|{stat.st_size}|{stat.st_mtime_ns}"
    except OSError:
        identity = str(media_path)
    card_hash = hashlib.sha1(str(card_id or "lexicon_capture").encode("utf-8")).hexdigest()[:8]
    range_hash = hashlib.sha1(f"{identity}|{start:.3f}|{end:.3f}".encode("utf-8")).hexdigest()[:6]
    return f"lex_{card_hash}_{range_hash}.ogg"


def resolve_clip(filename: str, *, root: Path | None = None) -> Path | None:
    """把 URL 里的文件名解析成目录内的真实文件；任何可疑输入返回 None。"""
    name = str(filename or "").strip()
    if not CLIP_NAME_RE.fullmatch(name):
        return None
    base = (root or audio_dir()).resolve()
    candidate = (base / name).resolve()
    try:
        if candidate.parent != base:
            return None
    except OSError:  # pragma: no cover
        return None
    return candidate if candidate.is_file() else None


def clip_duration(path: Path) -> float:
    """用 ffprobe 读容器时长；只给测试 / 元信息用，失败返回 0。"""
    from .paths import ffprobe_bin

    try:
        proc = run_command(
            [
                ffprobe_bin(), "-v", "error", "-show_entries", "format=duration",
                "-of", "default=noprint_wrappers=1:nokey=1", str(path),
            ],
            timeout=10.0,
        )
        return max(0.0, float((proc.stdout or "").strip()))
    except (OSError, ValueError, CommandTimeout, CommandCancelled):
        return 0.0


def clip_audio(
    media_path: str | Path,
    start: float,
    end: float,
    *,
    card_id: str = "",
    root: Path | None = None,
) -> dict:
    """从媒体裁一段 Opus/Ogg 并原子落盘；返回 ``{audio_clip, start, end, duration, bytes}``。"""
    media = Path(str(media_path)).expanduser()
    if not media.is_file():
        raise LexiconAudioError("当前媒体文件不存在，无法裁剪原声")
    lo, hi = plan_range(start, end)
    if not probe_audio_stream(media):
        raise LexiconAudioError("这部片没有可用音轨，裁不出原声切片")
    target_dir = (root or audio_dir()).resolve()
    try:
        target_dir.mkdir(parents=True, exist_ok=True, mode=0o700)
        try:
            os.chmod(target_dir, 0o700)
        except OSError:
            pass
    except OSError as exc:
        raise LexiconAudioError(f"无法创建原声目录：{exc}") from exc
    target = target_dir / clip_name(card_id, media, lo, hi)
    if target.is_file() and target.stat().st_size > 0:
        try:
            os.chmod(target, 0o600)
        except OSError:
            pass
        return {
            "audio_clip": target.name,
            "start": lo,
            "end": hi,
            "duration": round(hi - lo, 3),
            "bytes": target.stat().st_size,
        }

    handle, tmp_name = tempfile.mkstemp(dir=str(target_dir), prefix=".lexclip-", suffix=".part.ogg")
    os.close(handle)
    tmp = Path(tmp_name)
    cmd = [
        ffmpeg_bin(), "-y", "-nostdin", "-hide_banner", "-loglevel", "error",
        "-ss", f"{lo:.3f}", "-t", f"{hi - lo:.3f}", "-i", str(media),
        "-vn", "-sn", "-dn", "-map", "0:a:0",
        "-ac", "1", "-ar", str(SAMPLE_RATE),
        "-c:a", "libopus", "-b:a", BITRATE, "-vbr", "on",
        "-f", "ogg", str(tmp),
    ]
    try:
        try:
            result = run_command(cmd, timeout=TIMEOUT_S)
        except (FileNotFoundError, OSError) as exc:
            raise LexiconAudioError(f"找不到 ffmpeg，无法裁剪原声：{exc}") from exc
        except CommandTimeout as exc:
            raise LexiconAudioError("裁剪原声超时") from exc
        except CommandCancelled as exc:
            raise LexiconAudioError("裁剪原声已取消") from exc
        if result.returncode != 0 or not tmp.is_file() or tmp.stat().st_size < 64:
            detail = (result.stderr or "").strip().splitlines()
            raise LexiconAudioError(
                f"裁剪原声失败：{detail[-1] if detail else 'ffmpeg 没有产出音频'}"
            )
        if tmp.stat().st_size > MAX_CLIP_BYTES:
            raise LexiconAudioError("原声切片异常过大，已放弃保存")
        os.chmod(tmp, 0o600)
        os.replace(tmp, target)
    finally:
        try:
            if tmp.exists():
                tmp.unlink()
        except OSError:
            pass
    return {
        "audio_clip": target.name,
        "start": lo,
        "end": hi,
        "duration": round(hi - lo, 3),
        "bytes": target.stat().st_size,
    }


# --------------------------------------------------------------------------- 孤儿回收


def referenced_clips(cards: Iterable[Any]) -> set[str]:
    """当前卡片引用到的全部切片文件名（非白名单 / 非法值一律忽略）。"""
    out: set[str] = set()
    for card in cards or ():
        for example in getattr(card, "examples", None) or ():
            if not isinstance(example, dict):
                continue
            name = str(example.get("audio_clip") or "").strip()
            if CLIP_NAME_RE.fullmatch(name):
                out.add(name)
    return out


def _manifest_path(base: Path) -> Path:
    return base / ".orphans.json"


def _read_manifest(base: Path) -> dict[str, float]:
    try:
        raw = json.loads(_manifest_path(base).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    if not isinstance(raw, dict):
        return {}
    out: dict[str, float] = {}
    for key, value in raw.items():
        if CLIP_NAME_RE.fullmatch(str(key)):
            try:
                out[str(key)] = float(value)
            except (TypeError, ValueError):
                continue
    return out


def sweep_orphans(
    cards: Iterable[Any],
    *,
    now: float | None = None,
    grace_s: float | None = None,
    root: Path | None = None,
) -> dict:
    """回收不再被引用的切片：先登记再等宽限期，撤销恢复引用后自动解除。"""
    base = (root or audio_dir()).resolve()
    if not base.is_dir():
        return {"marked": 0, "removed": 0, "kept": 0}
    stamp = time.time() if now is None else float(now)
    grace = _grace_seconds() if grace_s is None else max(0.0, float(grace_s))
    referenced = referenced_clips(cards)
    with _ORPHAN_LOCK:
        manifest = _read_manifest(base)
        changed = False
        # 引用还在 / 文件已经不在了 → 从孤儿名单移除
        for name in list(manifest):
            if name in referenced or not (base / name).is_file():
                manifest.pop(name, None)
                changed = True
        marked = 0
        removed = 0
        kept = 0
        for item in base.iterdir():
            name = item.name
            if not item.is_file() or not CLIP_NAME_RE.fullmatch(name):
                continue
            if name in referenced:
                continue
            if name not in manifest:
                manifest[name] = stamp
                marked += 1
                changed = True
            if stamp - manifest[name] >= grace:
                try:
                    item.unlink()
                    removed += 1
                except OSError:
                    kept += 1
                manifest.pop(name, None)
                changed = True
            else:
                kept += 1
        if changed:
            try:
                write_text_atomic(
                    _manifest_path(base),
                    json.dumps(manifest, ensure_ascii=False, indent=2, sort_keys=True) + "\n",
                )
                from .lexicon import chmod_private

                chmod_private(_manifest_path(base))
            except OSError:
                pass
    return {"marked": marked, "removed": removed, "kept": kept}


def audio_stats(cards: Iterable[Any], *, root: Path | None = None) -> dict:
    """统计本地原声切片占用：文件数、总字节、当前引用数与待回收孤儿数。"""
    base = (root or audio_dir()).resolve()
    if not base.is_dir():
        return {"clips": 0, "total_bytes": 0, "referenced": 0, "orphans": 0}
    referenced = referenced_clips(cards)
    clips = 0
    total_bytes = 0
    orphans = 0
    for item in base.iterdir():
        if not item.is_file() or not CLIP_NAME_RE.fullmatch(item.name):
            continue
        clips += 1
        try:
            total_bytes += item.stat().st_size
        except OSError:
            pass
        if item.name not in referenced:
            orphans += 1
    return {
        "clips": clips,
        "total_bytes": total_bytes,
        "referenced": len(referenced),
        "orphans": orphans,
    }


__all__ = [
    "AUDIO_DIR_ENV", "GRACE_ENV", "DEFAULT_GRACE_S", "MAX_CLIP_S", "PAD_S",
    "LexiconAudioError", "audio_dir", "plan_range", "clip_name", "resolve_clip",
    "clip_duration", "clip_audio", "referenced_clips", "sweep_orphans", "audio_stats",
]
