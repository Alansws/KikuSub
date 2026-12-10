"""急救候选音频的落盘与令牌解析（`OUTPUT_DIR/rescue/`）。

## 为什么需要一个令牌层

候选音频要能被 `<audio>` 直接播放，而浏览器内核发不了 `Authorization` 头——
所以和 `/media/{id}` 一样只能走 `?token=` 鉴权。但候选音频**不是媒体库里的文件**：
它是几秒钟的一次性产物，不该进 `MediaStore`，也不该让渲染层知道绝对路径。

于是把「路径」换成一个 **内容派生的令牌**（sha1 前 16 位）：

- `{token}` 只由「源指纹 + 区间 + 配方 + 配方版本」决定，所以同一段音频重复急救
  会命中同一份文件（省一次 ffmpeg 与一次落盘）；
- 令牌**不是路径**，路由侧只接受 `^[0-9a-f]{16}$`，从结构上杜绝目录穿越
  （`../../etc/passwd` 连正则都过不去）；
- 生命周期随会话：换媒体时整个目录清空，另有 24h 兜底清理兜住「进程被强杀」
  留下的孤儿文件。

## 原子写

`{token}.{pid}.part.wav` → `os.replace`，与 `core/audio_cache.py` / `core/audio_clip.py`
同一套语义。半成品永远不会被当成候选文件读到。
"""

from __future__ import annotations

import hashlib
import json
import logging
import os
import re
import shutil
import time
from pathlib import Path

from .. import paths

log = logging.getLogger(__name__)

# 候选音频的缓存版本：改了配方（块长 / 目标峰值 / 轨道集合）必须 +1，
# 否则旧文件会被当成新配方命中，用户听到的是上一版的音频。
RESCUE_VERSION = 1

# 令牌形态：16 位十六进制。路由侧的唯一判据，别放宽。
TOKEN_RE = re.compile(r"^[0-9a-f]{16}$")

# 兜底清理：24 小时后一律删。急救候选是一次性试听素材，没有长期价值。
MAX_AGE_S = 24 * 3600.0
# 目录体积上限：4 条 × 3 秒 × 44.1k 单声道 s16 ≈ 1 MB/次，1 GB 是几百次的上限。
MAX_BYTES = 1 << 30

DIR_NAME = "rescue"


def rescue_dir(base: Path | None = None) -> Path:
    """候选目录。

    每次调用都重新读 `paths.OUTPUT_DIR`（而不是在 import 时算一次）：测试与
    打包环境都会改这个模块属性，缓存下来的路径会写到别人的目录里。
    """
    root = Path(base) if base is not None else Path(paths.OUTPUT_DIR)
    return root / DIR_NAME


def media_fingerprint(media_path: str | Path) -> str:
    """源文件指纹：绝对路径 + 体积 + mtime_ns。

    与 `core.audio_cache.cache_key` 同口径——同名换版本、同名不同目录都不会串台。
    """
    path = Path(str(media_path)).expanduser()
    try:
        resolved = path.resolve()
        stat = resolved.stat()
        size, mtime_ns = stat.st_size, stat.st_mtime_ns
    except OSError:
        return "missing"
    raw = f"{resolved.as_posix()}|{size}|{mtime_ns}"
    return hashlib.sha1(raw.encode("utf-8")).hexdigest()[:12]


def token_for(
    media_path: str | Path,
    start_s: float,
    end_s: float,
    recipe: str,
    *,
    version: int = RESCUE_VERSION,
) -> str:
    """候选音频的令牌：源指纹 + 区间 + 配方 + 版本。

    区间取到毫秒：`0.001s` 的差异已经能被人耳听出来（尤其是句首假名），
    所以不做更粗的量化。
    """
    raw = (
        f"{media_fingerprint(media_path)}|{round(float(start_s) * 1000)}"
        f"|{round(float(end_s) * 1000)}|{recipe}|v{int(version)}"
    )
    return hashlib.sha1(raw.encode("utf-8")).hexdigest()[:16]


def path_for_token(token: str) -> Path | None:
    """令牌 → 文件路径；形态不合法或文件不存在都返回 None。

    这是路由侧的**唯一**入口：调用方永远不要自己拼路径。
    """
    name = str(token or "").strip().lower()
    if name.endswith(".wav"):
        name = name[:-4]
    if not TOKEN_RE.match(name):
        return None
    target = rescue_dir() / f"{name}.wav"
    return target if target.is_file() else None


def url_for_token(token: str) -> str:
    """给渲染层的播放地址（与 `/media/{id}` 一样带扩展名，便于浏览器推断容器）。"""
    return f"/media/rescue/{token}.wav"


def write_wav(media_path: str | Path, start_s: float, end_s: float, recipe: str, data, sr: int) -> str:
    """把一条候选写成 PCM_16 WAV 并返回令牌（已存在则直接复用）。

    `data` 是单声道 `np.ndarray`（float32，−1..1）。先写 `*.part.wav` 再
    `os.replace`，失败时删掉半成品。
    """
    import soundfile as sf

    token = token_for(media_path, start_s, end_s, recipe)
    target = rescue_dir() / f"{token}.wav"
    if target.is_file() and target.stat().st_size > 44:
        _remember(media_path, token)
        return token
    target.parent.mkdir(parents=True, exist_ok=True)
    partial = target.with_name(f"{token}.{os.getpid()}.part.wav")
    try:
        sf.write(str(partial), data, int(sr), subtype="PCM_16", format="WAV")
        if not partial.is_file() or partial.stat().st_size <= 44:
            raise RuntimeError(f"候选音频写出为空：{recipe}")
        os.replace(partial, target)
    finally:
        try:
            if partial.exists():
                partial.unlink()
        except OSError:
            pass
    _remember(media_path, token)
    return token


def copy_into(media_path: str | Path, start_s: float, end_s: float, recipe: str, source: Path) -> str:
    """把一份现成 WAV（如「原样解码」基线）复制成候选令牌文件。

    基线音频由 `audio_cache.ensure_wav` 产出，落在共享缓存目录；直接把它
    暴露给 `/media/rescue` 会让「令牌 = 路径」这道防线失效，所以复制一份。
    """
    token = token_for(media_path, start_s, end_s, recipe)
    target = rescue_dir() / f"{token}.wav"
    if target.is_file() and target.stat().st_size > 44:
        _remember(media_path, token)
        return token
    target.parent.mkdir(parents=True, exist_ok=True)
    partial = target.with_name(f"{token}.{os.getpid()}.part.wav")
    try:
        shutil.copyfile(source, partial)
        if not partial.is_file() or partial.stat().st_size <= 44:
            raise RuntimeError(f"候选音频复制为空：{recipe}")
        os.replace(partial, target)
    finally:
        try:
            if partial.exists():
                partial.unlink()
        except OSError:
            pass
    return token


INDEX_NAME = "index.json"


def _index_path() -> Path:
    return rescue_dir() / INDEX_NAME


def _load_index() -> dict[str, list[str]]:
    """`{源指纹: [令牌, …]}`。读不到 / 损坏一律当成空表（最坏结果是多留几个文件）。"""
    path = _index_path()
    try:
        raw = path.read_text(encoding="utf-8")
    except OSError:
        return {}
    try:
        data = json.loads(raw or "{}")
    except ValueError:
        return {}
    if not isinstance(data, dict):
        return {}
    out: dict[str, list[str]] = {}
    for key, value in data.items():
        if isinstance(value, list):
            tokens = [str(item) for item in value if TOKEN_RE.match(str(item))]
            if tokens:
                out[str(key)] = sorted(set(tokens))
    return out


def _save_index(index: dict[str, list[str]]) -> None:
    """原子写索引；失败只记日志，不挡候选生成。"""
    path = _index_path()
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        partial = path.with_name(f"{INDEX_NAME}.{os.getpid()}.part")
        partial.write_text(json.dumps(index, ensure_ascii=False, sort_keys=True), encoding="utf-8")
        os.replace(partial, path)
    except OSError:
        log.warning("急救候选索引写入失败（不影响候选）", exc_info=True)


def _remember(media_path: str | Path, token: str) -> None:
    fingerprint = media_fingerprint(media_path)
    index = _load_index()
    tokens = set(index.get(fingerprint, ()))
    if token in tokens:
        return
    tokens.add(token)
    index[fingerprint] = sorted(tokens)
    # 索引条目跟着文件走：不超过 24h 兜底清理所覆盖的量级即可，不额外做淘汰。
    _save_index(index)


def clear_for_media(media_path: str | Path) -> int:
    """清掉**属于这部片**的候选（换媒体时调用）；返回删除个数。

    为什么不直接 `clear_all()`：候选目录是进程级共享的，多窗口 / 复查窗口
    同时开着不同影片时，换片清空整个目录会把别人的候选一起删掉。方案 §2.6 的
    原话也是「清空属于该会话的文件」。归属关系由 :data:`INDEX_NAME` 记录。
    """
    fingerprint = media_fingerprint(media_path)
    index = _load_index()
    tokens = index.pop(fingerprint, [])
    removed = 0
    for token in tokens:
        target = rescue_dir() / f"{token}.wav"
        try:
            if target.exists():
                target.unlink()
                removed += 1
        except OSError:
            pass
    if tokens:
        _save_index(index)
    return removed


def prune(*, max_age_s: float = MAX_AGE_S, max_bytes: int = MAX_BYTES) -> int:
    """删掉过期的候选文件；返回删除个数。清理失败绝不抛给调用方。"""
    directory = rescue_dir()
    try:
        entries = [p for p in directory.iterdir() if p.is_file() and p.name != INDEX_NAME]
    except OSError:
        return 0
    now = time.time()
    removed = 0
    alive: list[tuple[float, int, Path]] = []
    for path in entries:
        try:
            stat = path.stat()
        except OSError:
            continue
        if now - stat.st_mtime > max_age_s:
            try:
                path.unlink()
                removed += 1
            except OSError:
                pass
            continue
        alive.append((stat.st_mtime, stat.st_size, path))
    total = sum(size for _, size, _ in alive)
    if total > max_bytes:
        alive.sort()  # 最旧的先删
        for _, size, path in alive:
            if total <= max_bytes:
                break
            try:
                path.unlink()
                removed += 1
                total -= size
            except OSError:
                pass
    return removed


def clear_all() -> int:
    """清空候选目录（换媒体 / 进程收尾时调用）。返回删除个数。"""
    directory = rescue_dir()
    if not directory.is_dir():
        return 0
    removed = 0
    try:
        for path in directory.iterdir():
            if not path.is_file():
                continue
            try:
                path.unlink()
                removed += 1
            except OSError:
                pass
    except OSError:
        return removed
    return removed


__all__ = [
    "INDEX_NAME",
    "MAX_AGE_S",
    "MAX_BYTES",
    "RESCUE_VERSION",
    "TOKEN_RE",
    "clear_all",
    "clear_for_media",
    "copy_into",
    "media_fingerprint",
    "path_for_token",
    "prune",
    "rescue_dir",
    "token_for",
    "url_for_token",
    "write_wav",
]
