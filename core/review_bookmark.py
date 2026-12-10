"""校对断点（进度书签）：全片唯一的一条「我精校到哪了」的水位线。

## 为什么不是章节

章节 / 时刻点是**多点索引**（一个片子里有很多个，用来跳场景）；校对断点是
**单值进度**：一部片只有一条，表示「上次真正精校到这里」。两者语义不同，
所以它不挂在 `core/chapters.py` 上，也不进章节列表。

## 存什么，为什么存三份冗余

只存一个时间码就够跳回去，但「字幕表还在、句子被删改过」时，用户希望断点
落在**对应的那一句**上，而不是一条对不上的行。所以同时存：

- ``time``：水位线时间码（真正用于 seek，最稳）；
- ``cue_index`` / ``cue_start`` / ``cue_end``：当时那一句的身份；
- ``text``：当时的原文快照，供前端在时间、下标都对不上时做最后兜底。

读的时候前端按「下标 → 时间 → 文本」的顺序就近解析（`lib/reviewBookmark.ts`），
断点不会因为中间切了 / 删了一句就莫名消失。

## 落盘

`{output_dir}/bookmarks/{stem}.{路径+大小+mtime 指纹}.bookmark.json`，原子写。
与章节同一套指纹：重新压制的同名片不会套上旧断点，同名不同目录的两部片也
不会互相覆盖。空断点（用户清掉）写成 ``{}``，读取时归一化成空。
"""

from __future__ import annotations

import hashlib
import json
import logging
from pathlib import Path

from .textio import write_text_atomic

log = logging.getLogger(__name__)

BOOKMARK_VERSION = 1
# 原文快照只做「兜底匹配」，不需要整句；截断避免给历史快照塞大对象。
MAX_TEXT = 200
#: 下标仍然可信的容差（与 `desktop/renderer/src/lib/reviewBookmark.ts` 的
#: `SAME_CUE_SLOP` 同口径）：编辑 / 局部重转会轻微挪动起止，超过它就不再认下标。
SAME_CUE_SLOP = 0.6


def _safe_float(value, default: float = 0.0) -> float:
    try:
        number = float(value)
    except (TypeError, ValueError):
        return default
    if number != number:  # NaN
        return default
    return number


def _identity(media_path: str | Path) -> str:
    path = Path(str(media_path or "")).expanduser()
    try:
        resolved = path.resolve()
    except OSError:
        resolved = path
    try:
        stat = resolved.stat()
        fingerprint = f"{resolved}|{stat.st_size}|{int(stat.st_mtime_ns)}"
    except OSError:
        fingerprint = str(resolved)
    return hashlib.sha1(fingerprint.encode("utf-8")).hexdigest()[:16]


def store_path(output_dir: str | Path, media_path: str | Path) -> Path:
    """断点边车：`{output_dir}/bookmarks/{stem}.{指纹}.bookmark.json`。"""
    stem = Path(str(media_path or "")).stem or "media"
    return (
        Path(output_dir) / "bookmarks" / f"{stem}.{_identity(media_path)}.bookmark.json"
    )


def normalize_bookmark(raw: dict | None) -> dict:
    """把任意来源（前端 / 旧文件 / 手改 JSON）收敛成稳定形状。

    时间必须有限且非负，否则视为「没有断点」——一个 NaN 的断点会让每次打开
    影片都 seek 失败。``cue_index`` 允许 -1（断点落在句子之间，例如用户手动
    把播放头放在片头）。
    """
    if not isinstance(raw, dict) or not raw:
        return {}
    time_value = _safe_float(raw.get("time"), -1.0)
    if time_value < 0:
        return {}
    try:
        cue_index = int(raw.get("cue_index", -1))
    except (TypeError, ValueError):
        cue_index = -1
    if cue_index < 0:
        cue_index = -1
    cue_start = max(0.0, _safe_float(raw.get("cue_start"), time_value))
    cue_end = max(cue_start, _safe_float(raw.get("cue_end"), cue_start))
    return {
        "version": BOOKMARK_VERSION,
        "time": round(max(0.0, time_value), 3),
        "cue_index": cue_index,
        "cue_start": round(cue_start, 3),
        "cue_end": round(cue_end, 3),
        "text": str(raw.get("text") or "").strip()[:MAX_TEXT],
        "at": _safe_float(raw.get("at"), 0.0),
    }


def load_bookmark(output_dir: str | Path, media_path: str | Path) -> dict:
    """读断点；不存在 / 损坏 / 空文件都返回 ``{}``（断点是可选状态，不能挡导入）。"""
    path = store_path(output_dir, media_path)
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    return normalize_bookmark(data if isinstance(data, dict) else None)


def save_bookmark(output_dir: str | Path, media_path: str | Path, data: dict | None) -> Path | None:
    """原子写断点；没有断点时把空对象写回去（而不是删文件）。

    「清除断点」也要能 ⌘Z 撤回：撤销会把它写回来，所以落盘必须保留一个可读的
    空态。失败不抛给调用方——断点写不进去不能挡住字幕编辑。
    """
    path = store_path(output_dir, media_path)
    payload = normalize_bookmark(data)
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        write_text_atomic(path, json.dumps(payload, ensure_ascii=False))
        return path
    except OSError:
        log.warning("校对断点落盘失败 | %s", path, exc_info=True)
        return None
