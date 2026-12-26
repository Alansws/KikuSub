"""会话章节、断点、疑难句与 B 轨双源协作者（Package 3）。"""

from __future__ import annotations
from dataclasses import dataclass, field
from core.dual_scope import format_clock
from .session_cues import _copy

import copy
import json
import logging
import time
from pathlib import Path

from core import sidecar
from core.chapters import (
    ChapterMark,
    effective_mark_end,
    load_marks,
    normalize_marks,
    save_marks,
)
from core.review_bookmark import (
    SAME_CUE_SLOP,
    load_bookmark,
    normalize_bookmark,
    save_bookmark,
)
from core.review_flags import (
    load_uncertain,
    rebuild_flags,
    save_uncertain,
)
from core.subtitles import SubtitleCue
from core.textio import write_text_atomic

log = logging.getLogger("kikusub.workspace")

ALT_CACHE_DIR_NAME = "alt_review"
ALT_CACHE_VERSION = 1
ALT_REVIEW_VERSION = 1

def _copy_chapters(marks: list[ChapterMark]) -> list[ChapterMark]:
    """章节标记的浅拷贝：历史快照必须与当前列表脱钩（否则一条改名会改到旧快照上）。"""
    return [
        ChapterMark(id=mark.id, start=mark.start, end=mark.end, title=mark.title)
        for mark in marks
    ]

def media_cache_key(media_path: str | Path) -> str:
    """媒体身份：绝对路径 + 文件大小 + mtime（文件不存在时只按路径）。

    实现在 `core/sidecar.py`（第 7 份副本收口到那里）；这里保留公开名字，
    因为 `routes_media` / `routes_session` 都在用。
    """
    return sidecar.media_identity(media_path)

def alt_cache_path(
    output_dir: str | Path,
    media_path: str | Path,
    *,
    project_dir: str | Path | None = None,
) -> Path:
    """第二版边车文件：放在工程目录或工作草稿缓存目录（output_dir），按媒体身份分段。"""
    if project_dir:
        return Path(project_dir) / "alt.json"
    return sidecar.sidecar_path(
        output_dir,
        media_path,
        subdir="",
        suffix="autosave_draft.alt.json",
        stem_fallback="subtitles",
    )

@dataclass
class AltReview:
    """一份第二引擎整片稿。``source`` 与 ``review_source`` 同构。"""

    engine: str
    cues: list[SubtitleCue]
    source: dict = field(default_factory=dict)
    created_at: float = field(default_factory=time.time)
    params: dict = field(default_factory=dict)
    media_path: str = ""

    def copy(self) -> "AltReview":
        return AltReview(
            engine=self.engine,
            cues=_copy(self.cues),
            source=dict(self.source),
            created_at=self.created_at,
            params=copy.deepcopy(self.params),
            media_path=self.media_path,
        )

    def to_dict(self) -> dict:
        return {
            "version": ALT_REVIEW_VERSION,
            "engine": self.engine,
            "cues": [
                {"start": cue.start, "end": cue.end, "text": cue.text} for cue in self.cues
            ],
            "source": dict(self.source),
            "created_at": self.created_at,
            "params": copy.deepcopy(self.params),
            "media_path": self.media_path,
        }

    @classmethod
    def from_dict(cls, data: dict) -> "AltReview | None":
        if not isinstance(data, dict):
            return None
        raw_cues = data.get("cues")
        if not isinstance(raw_cues, list):
            return None
        cues: list[SubtitleCue] = []
        for item in raw_cues:
            if not isinstance(item, dict):
                return None
            try:
                cues.append(
                    SubtitleCue(
                        start=float(item.get("start") or 0.0),
                        end=float(item.get("end") or 0.0),
                        text=str(item.get("text") or ""),
                    )
                )
            except (TypeError, ValueError):
                return None
        return cls(
            engine=str(data.get("engine") or ""),
            cues=cues,
            source=dict(data.get("source") or {}),
            created_at=float(data.get("created_at") or time.time()),
            params=dict(data.get("params") or {}),
            media_path=str(data.get("media_path") or ""),
        )

def _load_alt_file(path: Path) -> dict | None:
    try:
        raw = path.read_text(encoding="utf-8")
    except OSError:
        return None
    try:
        data = json.loads(raw)
    except ValueError:
        return None
    return data if isinstance(data, dict) else None

def sync_chapters(
    self,
    *,
    media_path: str,
    output_dir: str | Path,
    restore: bool = True,
    duration: float = 0.0,
) -> list[ChapterMark]:
    """绑定媒体时同步章节：清内存后从边车恢复（与第二版稿同一套语义）。

    `restore=False` 用于「换到一部新片」：新片没有边车，内存必须先清空，
    否则会把上一部的章节带到新片上。
    """
    with self.lock:
        self.chapters_dir = str(output_dir or "")
        self.media_path = str(media_path or self.media_path)
        marks = (
            load_marks(output_dir, media_path, project_dir=self.project_dir or None)
            if (restore and media_path and output_dir)
            else []
        )
        self.chapters = normalize_marks(marks, duration)
        self.updated_at = time.time()
        return _copy_chapters(self.chapters)

def set_chapters(
    self,
    marks: list[dict] | list[ChapterMark],
    *,
    label: str,
    duration: float = 0.0,
) -> list[ChapterMark]:
    """整表替换章节并记一步历史（新建 / 改名 / 改时间 / 删除都走这里）。

    为什么接受整表：四个操作在前端都很容易表达成「新列表」，而逐个动作
    接口会让「改名 + 微调时间」变成两步历史。整表 + 一个有意义的 label
    才是「一次操作 = 一步 ⌘Z」。
    """
    with self.lock:
        # 在写入新章节前固定起始状态：否则首次编辑时基线会记成新值，⌘Z 退不回原状。
        self._ensure_baseline()

        def as_mark(item):
            if isinstance(item, ChapterMark):
                return item
            return ChapterMark.from_mapping(dict(item))

        incoming = [as_mark(item) for item in marks]
        self.chapters = normalize_marks(incoming, duration)
        text = (label or "编辑章节标记").strip()[:120] or "编辑章节标记"
        self._record(text)
        self._persist_chapters()
        self._sync_active_scope_with_chapters(duration=duration)
        self.bump("chapters")
        return _copy_chapters(self.chapters)

def _sync_active_scope_with_chapters(self, duration: float = 0.0) -> bool:
    """章节改名 / 重排 / 改时后，自动刷新绑定的 `active_scope.label` 与起止区间。"""
    scope = self.active_scope
    if not isinstance(scope, dict) or not self.chapters:
        return False
    cid = str(scope.get("chapter_id") or "").strip()
    s_start = float(scope.get("start") or 0.0)
    s_end = float(scope.get("end") or 0.0)

    matched_idx: int | None = None
    if cid:
        for idx, mark in enumerate(self.chapters):
            if mark.id == cid:
                matched_idx = idx
                break
    if matched_idx is None:
        for idx, mark in enumerate(self.chapters):
            if mark.end is None:
                continue
            eff_e = effective_mark_end(self.chapters, idx, duration)
            if abs(float(mark.start) - s_start) <= 0.05 and abs(eff_e - s_end) <= 0.05:
                matched_idx = idx
                break
    if matched_idx is None:
        return False

    mark = self.chapters[matched_idx]
    next_start = round(float(mark.start), 3)
    next_end = effective_mark_end(self.chapters, matched_idx, duration) if mark.end is not None else round(s_end, 3)
    next_label = (mark.title or mark.id).strip()
    start_tc = format_clock(next_start)
    end_tc = format_clock(next_end)
    next_range = f"{start_tc}–{end_tc}"

    changed = (
        scope.get("label") != next_label
        or scope.get("chapter_id") != mark.id
        or abs(float(scope.get("start") or 0.0) - next_start) > 1e-3
        or abs(float(scope.get("end") or 0.0) - next_end) > 1e-3
    )
    if not changed:
        return False
    scope["chapter_id"] = mark.id
    scope["label"] = next_label
    scope["start"] = next_start
    scope["end"] = next_end
    scope["start_tc"] = start_tc
    scope["end_tc"] = end_tc
    scope["range_tc"] = next_range
    return True

def _persist_chapters(self) -> None:
    """把当前章节写到边车文件；没有绑定媒体 / 目录时静默跳过。"""
    if not (self.chapters_dir and self.media_path):
        return
    try:
        save_marks(self.chapters_dir, self.media_path, self.chapters, project_dir=self.project_dir or None)
    except OSError as exc:
        # 章节是可选增强：写不进去不能挡住字幕编辑 / 导出，但用户会以为
        # 「章节改了却没保存」，所以留一条 debug 供事后解释。
        log.debug("章节边车落盘失败 | %s", exc)

def chapter_count(self) -> int:
    return len(self.chapters)

def sync_bookmark(
    self,
    *,
    media_path: str,
    output_dir: str | Path,
    restore: bool = True,
) -> dict:
    """绑定媒体时同步断点：清内存后从边车恢复（与章节同一套语义）。

    `restore=False` 用于换到一部新片：新片没有边车，内存必须先清空，
    否则会把上一部片的进度水位线带到新片上。
    """
    with self.lock:
        self.bookmark_dir = str(output_dir or "")
        self.media_path = str(media_path or self.media_path)
        self.bookmark = (
            load_bookmark(output_dir, media_path, project_dir=self.project_dir or None)
            if (restore and media_path and output_dir)
            else {}
        )
        self.updated_at = time.time()
        return copy.deepcopy(self.bookmark)

def set_bookmark(self, data: dict | None, *, label: str = "") -> dict:
    """设置 / 推进 / 清除校对断点，并记一步统一历史。

    ``data`` 为空对象 = 清除断点（空态也进历史，⌘Z 能把上一个水位线退回来）。
    """
    with self.lock:
        # 先建基线再改：第一次标记断点时 ⌘Z 要能退回「没有断点」。
        self.ensure_baseline()
        self.bookmark = normalize_bookmark(data or {})
        text = (label or "设置校对断点").strip()[:120] or "设置校对断点"
        self._record(text, coalesce="bookmark" if self.bookmark else "")
        self._persist_bookmark()
        self.bump("cues")
        return copy.deepcopy(self.bookmark)

def _persist_bookmark(self) -> None:
    """把当前断点写到边车；没有绑定媒体 / 目录时静默跳过。"""
    if not (self.bookmark_dir and self.media_path):
        return
    save_bookmark(self.bookmark_dir, self.media_path, self.bookmark, project_dir=self.project_dir or None)

def bookmark_state(self) -> dict:
    return copy.deepcopy(self.bookmark)

def sync_uncertain(
    self,
    *,
    media_path: str,
    output_dir: str | Path,
    restore: bool = True,
) -> list[dict]:
    """绑定媒体时同步疑难标记：清内存后从边车恢复（与断点同一套语义）。"""
    with self.lock:
        self.uncertain_dir = str(output_dir or "")
        self.media_path = str(media_path or self.media_path)
        self.uncertain = (
            load_uncertain(output_dir, media_path, project_dir=self.project_dir or None)
            if (restore and media_path and output_dir)
            else []
        )
        self.updated_at = time.time()
        return copy.deepcopy(self.uncertain)

def _persist_uncertain(self) -> None:
    """把标记列表写到边车；没有绑定媒体 / 目录时静默跳过。"""
    if not (self.uncertain_dir and self.media_path):
        return
    save_uncertain(self.uncertain_dir, self.media_path, self.uncertain, project_dir=self.project_dir or None)

def _rebuild_uncertain(self) -> None:
    """整表变化之后，把标记按 id / 锚点重新对齐到当前表。

    调用方必须已持有锁。对不上的标记会被丢掉——它们指向的句子已经不存在，
    留着只会在筛选列表里出现一条跳不动的空行。

    ``last_uncertain_dropped`` 是「本次操作丢了 N 条」的说明，默认清零；
    只有 :meth:`replace_review` 会在调用后再填上差值（它才有「整表替换」
    这个需要提示用户的语义）。
    """
    self.last_uncertain_dropped = 0
    self.uncertain = rebuild_flags(self.uncertain, self.review_cues)
    self._persist_uncertain()

def _refresh_bookmark_text(self) -> None:
    """整表替换后刷新断点缓存的原文锚点。

    断点靠 `cue_start` 定位，**文本变了也不会丢**；但 `text` 里存的是落点那一刻
    的原文快照，`resumeHint()` 会拿它显示「上次停在这里：<旧文本>」。清理标点 /
    句首语气词之后若不刷新，用户看到的就是已经清理前的句子。

    只在 `cue_index` 仍指向同一句（起点在容差内）时同步；表被整批换掉时不动它，
    那种情形交给 `resolveBookmarkIndex()` 的就近兜底。
    """
    if not isinstance(self.bookmark, dict) or not self.bookmark:
        return
    try:
        index = int(self.bookmark.get("cue_index", -1))
    except (TypeError, ValueError):
        return
    if not (0 <= index < len(self.review_cues)):
        return
    cue = self.review_cues[index]
    try:
        anchor_start = float(self.bookmark.get("cue_start", self.bookmark.get("time", -1.0)))
    except (TypeError, ValueError):
        return
    if abs(float(cue.start) - anchor_start) > SAME_CUE_SLOP:
        return
    self.bookmark["text"] = str(cue.text or "").strip()[:200]
    self.bookmark["cue_start"] = round(float(cue.start), 3)
    self.bookmark["cue_end"] = round(float(cue.end), 3)
    self._persist_bookmark()

def set_uncertain(
    self,
    cue_ids: list[str],
    *,
    label: str = "",
    record: bool = True,
) -> list[dict]:
    """按 id 列表整组替换疑难标记（主体在 ``server/uncertain_ops.py``）。"""
    from . import uncertain_ops

    return uncertain_ops.set_uncertain(self, cue_ids, label=label, record=record)

def toggle_uncertain(
    self,
    index: int,
    *,
    on: bool | None = None,
    label: str = "",
    note: str | None = None,
    status: str | None = None,
) -> list[dict] | None:
    """切换某一句的疑难标记（主体在 ``server/uncertain_ops.py``）。"""
    from . import uncertain_ops

    return uncertain_ops.toggle_uncertain(
        self, index, on=on, label=label, note=note, status=status
    )

def uncertain_state(self) -> list[dict]:
    with self.lock:
        return copy.deepcopy(self.uncertain)

def _reset_alt_memory(self) -> None:
    self.alt_review = None
    self.alt_review_key = ""

def sync_alt_review(
    self,
    *,
    media_path: str,
    output_dir: str | Path,
    restore: bool = True,
) -> bool:
    """切媒体时的第二版同步：先清内存，再尝试恢复新城媒体的边车。

    返回是否发生了「媒体身份变化」（调用方据此决定要不要刷新界面）。
    同一个媒体重复调用是幂等的，不会把刚写进内存的第二版冲掉。
    """
    path = str(media_path or "")
    key = media_cache_key(path)
    with self.lock:
        if key == self.alt_review_key:
            return False
        self._reset_alt_memory()
        self.alt_review_key = key
        if not restore:
            return True
        cache = alt_cache_path(output_dir, path, project_dir=self.project_dir or None) if path else None
        if cache is not None and cache.exists():
            data = _load_alt_file(cache)
            alt = AltReview.from_dict(data) if data else None
            if alt is not None:
                alt.media_path = path
                self.alt_review = alt
        return True

def set_alt_review(
    self,
    *,
    engine: str,
    cues: list[SubtitleCue],
    source: dict | None = None,
    params: dict | None = None,
    media_path: str = "",
    output_dir: str | Path,
    replace_range: tuple[float, float | None] | None = None,
) -> AltReview:
    """写入第二版并立刻落盘（边车文件），核对台一个字都不动。

    ``replace_range`` 只在区间 dual 时传：只替换该范围内的旧对照，
    范围外条目原样保留；整片模式传 None 才整列覆盖。
    """
    from core.cues import _unique_sorted_cues

    with self.lock:
        merged = _copy(cues)
        if replace_range is not None and self.alt_review is not None:
            start, end = replace_range
            limit = end if end is not None else float("inf")
            kept = [
                cue
                for cue in self.alt_review.cues
                if not (float(cue.end) > float(start) and float(cue.start) < limit)
            ]
            merged = _unique_sorted_cues([*kept, *merged])
        alt = AltReview(
            engine=str(engine or ""),
            cues=merged,
            source=dict(source or {}),
            created_at=time.time(),
            params=copy.deepcopy(params or {}),
            media_path=str(media_path or ""),
        )
        self.alt_review = alt
        self.alt_review_key = media_cache_key(media_path) if media_path else ""
        if media_path:
            target = alt_cache_path(output_dir, media_path, project_dir=self.project_dir or None)
            try:
                target.parent.mkdir(parents=True, exist_ok=True)
                write_text_atomic(
                    target, json.dumps(alt.to_dict(), ensure_ascii=False, indent=2) + "\n"
                )
            except OSError as exc:
                # 落盘失败不能影响本次转写结果：内存里仍然可用，下次转写会再写。
                log.debug("第二版稿边车落盘失败 | %s", exc)
        self.bump("alt")
        return alt

def clear_alt_review(
    self,
    *,
    media_path: str = "",
    output_dir: str | Path = "",
    remove_cache: bool = True,
) -> bool:
    """丢弃第二版：内存必清，磁盘边车默认一起删（下次切回不再出现）。"""
    with self.lock:
        existed = self.alt_review is not None
        self._reset_alt_memory()
        if remove_cache and media_path and output_dir:
            target = alt_cache_path(output_dir, media_path, project_dir=self.project_dir or None)
            try:
                if target.exists():
                    target.unlink()
            except OSError as exc:
                # 删不掉只会让旧第二版下次又出现，不影响本次丢弃。
                log.debug("第二版稿边车删除失败 | %s", exc)
        if existed:
            self.bump("alt")
        else:
            self.updated_at = time.time()
        return existed

def alt_review_summary(self) -> dict:
    with self.lock:
        alt = self.alt_review
        if alt is None:
            return {"exists": False, "count": 0, "engine": "", "source": {}, "created_at": 0}
        return {
            "exists": True,
            "engine": alt.engine,
            "count": len(alt.cues),
            "source": dict(alt.source),
            "created_at": alt.created_at,
        }
