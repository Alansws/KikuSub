"""章节 / 时刻点标记：数据结构、归一化、持久化与 FFMETADATA 生成。

## 两种形态（互不切分、互不充数，2026-12-15 解耦）

- **章节**（`end` 有值）：`00:00 → 23:30 场景1`，会写入导出容器、参与覆盖率与章节检索；
- **时刻点**（`end` 为 None）：`23:30 倒计时开始`、`25:10 发射点`，只是独立的书签。

时刻点**不是章节**：它不会把章节切碎、不会虚增章节数、不会进入导出容器，
也不会被 `find_chapter()` / `chapter_for_interval()` 命中。唯一例外是「全表只有
时刻点、没有任何区间章节」的兼容场景（旧文件 / 只打了点的影片）：`layout_chapters()`
在区间数为 0 时回退为把时刻点按其起点衔接到下一标记或片尾，避免播放器里一个章节都读不到。

## 归一化规则

1. 按 `start` 升序（稳定排序，同一时刻保留输入顺序）；
2. `start` 夹进 `[0, duration]`，`end` 夹进 `[start, duration]`；
3. 区间不超过下一个**区间章节**的起点（防重叠：后一个章节一旦开始，前一个必须结束；
   章节内部或章节之间的时刻点不会截断章节）；
4. 归一化后长度 < 1ms 的区间丢弃（重复起点 / 片尾之后的标记），
   `FFMETADATA1` 不允许空章节；
5. 最后一个章节的终点 = 片尾（`duration`），没有片长信息时用起点 + 1 秒兜底。

**这里不写「必须从 0 开始」**：用户把第一个标记放在 23:30 是合法的，0–23:30
本来就没有章节。播放器会把它显示成第一个可跳转点。

## FFMETADATA

`;FFMETADATA1` + 每个章节一段 `[CHAPTER]` / `TIMEBASE=1/1000` / `START` / `END`
（整数毫秒）/ `title=…`。值里的 `\\`、`;`、`#`、`=` 与换行必须转义（换行写成
反斜杠 + 真实换行，ffmetadata 解析器会把它并回一行）。
"""

from __future__ import annotations

import json
import re
import uuid
from dataclasses import dataclass
from pathlib import Path
from typing import Iterable

from .dual_scope import format_clock
from . import sidecar
from .settings import DEFAULT_CHAPTER_TEMPLATE, normalize_chapter_template

CHAPTERS_VERSION = 1
# 一次最多多少条标记：够长片分场景，也不至于把 ffmetadata 撑爆。
MAX_MARKS = 500
MAX_TITLE = 120
# 章节最短长度（秒）：更短的区间在播放器里点不中，直接丢弃。
MIN_CHAPTER_S = 0.001
# 拆分 / 创建区间章节的最小可用时长（秒），与前端 `chapterDraft.ts` 同口径。
MIN_CHAPTER_SPAN_S = 0.2

_CHINESE_DIGITS = ("零", "一", "二", "三", "四", "五", "六", "七", "八", "九")
_AUTO_POINT_RE = re.compile(r"^时刻点 \d{1,2}:\d{2}(?::\d{2})?$")
_AUTO_SCENE_RE = re.compile(
    r"^场景 \d{1,2}:\d{2}(?::\d{2})?[–-]\d{1,2}:\d{2}(?::\d{2})?$"
)

FFMETADATA_HEADER = ";FFMETADATA1"
# 与 ffmpeg 的 ffmetaenc 一致：这些字符出现在值里必须反斜杠转义
_ESCAPE_CHARS = set("\\;=#")


@dataclass
class ChapterMark:
    """一条标记。`end is None` = 时刻点。"""

    id: str
    start: float
    end: float | None = None
    title: str = ""

    def to_dict(self) -> dict:
        start_tc = format_clock(self.start)
        end_tc = format_clock(self.end) if self.end is not None else None
        return {
            "id": self.id,
            "start": self.start,
            "end": self.end,
            "title": self.title,
            "start_tc": start_tc,
            "end_tc": end_tc,
            "range_tc": f"{start_tc}–{end_tc}" if end_tc is not None else start_tc,
        }

    def to_storage_dict(self) -> dict:
        return {"id": self.id, "start": self.start, "end": self.end, "title": self.title}

    @classmethod
    def from_mapping(cls, raw: dict) -> "ChapterMark":
        """宽松读取（前端 / 旧文件 / 手改的 JSON 都可能缺字段）。"""
        raw = raw or {}
        end_value = raw.get("end")
        try:
            end = None if end_value is None or end_value == "" else float(end_value)
        except (TypeError, ValueError):
            end = None
        return cls(
            id=str(raw.get("id") or "").strip(),
            start=_safe_float(raw.get("start")),
            end=end,
            title=str(raw.get("title") or "").strip()[:MAX_TITLE],
        )


@dataclass
class Chapter:
    """写进容器的最终区间（秒）。"""

    start: float
    end: float
    title: str

    @property
    def start_ms(self) -> int:
        return int(round(self.start * 1000))

    @property
    def end_ms(self) -> int:
        return int(round(self.end * 1000))

    def to_dict(self) -> dict:
        start_tc = format_clock(self.start)
        end_tc = format_clock(self.end)
        return {
            "start": round(self.start, 3),
            "end": round(self.end, 3),
            "start_ms": self.start_ms,
            "end_ms": self.end_ms,
            "title": self.title,
            "start_tc": start_tc,
            "end_tc": end_tc,
            "range_tc": f"{start_tc}–{end_tc}",
        }


def _safe_float(value) -> float:
    try:
        number = float(value)
    except (TypeError, ValueError):
        return 0.0
    return number if number == number else 0.0  # NaN → 0


def store_path(
    output_dir: str | Path,
    media_path: str | Path,
    *,
    project_dir: str | Path | None = None,
) -> Path:
    """标记边车文件：`{project_dir}/chapters.json` 或 `{output_dir}/chapters/{stem}.{key}.chapters.json`。

    按「路径 + 大小 + mtime」分段：同一部片换版本（重新压制）时不会把旧章节
    套到新片上，也不会因为另一个同名文件而互相覆盖。指纹实现在 `core/sidecar.py`。
    """
    if project_dir:
        return Path(project_dir) / "chapters.json"
    return sidecar.sidecar_path(
        output_dir, media_path, subdir="chapters", suffix="chapters.json"
    )


def load_marks(
    output_dir: str | Path,
    media_path: str | Path,
    *,
    project_dir: str | Path | None = None,
) -> list[ChapterMark]:
    """读标记；文件不存在 / 损坏都返回空列表（章节是可选增强）。"""
    path = store_path(output_dir, media_path, project_dir=project_dir)
    try:
        raw = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return []
    items = raw.get("marks") if isinstance(raw, dict) else raw
    if not isinstance(items, list):
        return []
    marks: list[ChapterMark] = []
    for item in items:
        if not isinstance(item, dict):
            continue
        mark = ChapterMark.from_mapping(item)
        if not mark.id:
            mark.id = f"m{len(marks) + 1}"
        marks.append(mark)
    return normalize_marks(marks)


def save_marks(
    output_dir: str | Path,
    media_path: str | Path,
    marks: Iterable[ChapterMark],
    *,
    project_dir: str | Path | None = None,
) -> Path:
    """原子写入标记文件（先写临时文件再 rename）。返回落盘路径。"""
    path = store_path(output_dir, media_path, project_dir=project_dir)
    path.parent.mkdir(parents=True, exist_ok=True)
    payload = {
        "version": CHAPTERS_VERSION,
        "marks": [mark.to_storage_dict() for mark in normalize_marks(list(marks))],
    }
    text = json.dumps(payload, ensure_ascii=False, indent=2)
    tmp = path.with_name(f".{path.name}.{id(payload)}.part")
    tmp.write_text(text, encoding="utf-8")
    tmp.replace(path)
    return path


def normalize_marks(
    marks: Iterable[ChapterMark], duration: float = 0.0
) -> list[ChapterMark]:
    """按起点排序、夹紧、去重（id）、截断标题。不处理衔接（`layout_chapters` 做）。"""
    d = max(0.0, _safe_float(duration))
    result: list[ChapterMark] = []
    seen_ids: set[str] = set()
    for raw in marks:
        mark = ChapterMark.from_mapping(raw.to_dict() if isinstance(raw, ChapterMark) else raw)
        start = max(0.0, mark.start)
        if d > 0:
            start = min(start, d)
        end = mark.end
        if end is not None:
            end = max(start, end)
            if d > 0:
                end = min(end, d)
            if end - start < MIN_CHAPTER_S:
                end = None  # 退化成时刻点，交给衔接规则
        # id 必须唯一且可寻址：前端按 id 做重命名 / 删除
        base = mark.id or "mark"
        mark_id = base
        n = 2
        while mark_id in seen_ids:
            mark_id = f"{base}-{n}"
            n += 1
        seen_ids.add(mark_id)
        result.append(
            ChapterMark(id=mark_id, start=round(start, 3), end=None if end is None else round(end, 3), title=mark.title)
        )
        if len(result) >= MAX_MARKS:
            break
    result.sort(key=lambda item: item.start)
    return result


def layout_chapters(
    marks: Iterable[ChapterMark],
    duration: float = 0.0,
    *,
    pad_start: bool = True,
    include_points: bool | None = None,
    point_prefix: str = "",
) -> list[Chapter]:
    """归一化 + 布局：**只布局区间章节（`end is not None`）**，时刻点不参与切分。

    返回的列表已经满足 ffmetadata 的要求：按时间升序、每段
    `0 <= start < end`、段与段不重叠。

    ``include_points``：
    - ``None``（默认）：仅当全表**没有任何区间章节**时，回退为把时刻点按
      「起点 → 下一个标记起点 / 片尾」布局，兼容旧文件 / 只打点的影片；
    - ``True``：显式把时刻点也按旧规则布局（调用方明确要兼容时用）；
    - ``False``：只布局区间章节，没有区间章节就返回空表。

    ``pad_start``（默认开）在第一个章节晚于 0 时补一个「开场」章节。原因不是
    审美：**MP4 的章节是一条文本轨，ffmpeg 会把首章强制拉回 0**——不补的话
    「12s 的章节」在 MP4 里会变成从 0s 开始的章节，用户点它跳到片头而不是
    12s。补一段 0→首个起点既保住真实起点，也让 MKV / MP4 的章节表一致。
    传 ``pad_start=False`` 可得到「忠实于标记」的布局（测试与 API 预览各取所需）。
    """
    d = max(0.0, _safe_float(duration))
    normalized = normalize_marks(marks, d)
    ranges = [mark for mark in normalized if mark.end is not None]
    if include_points is True:
        if ranges:
            # 区间章节与时刻点同毫秒重合时，区间章节优先（不让时刻点占掉区间起点）
            ordered = [
                mark
                for mark in normalized
                if mark.end is not None
                or not any(abs(r.start - mark.start) < MIN_CHAPTER_S for r in ranges)
            ]
            ordered.sort(
                key=lambda m: (round(m.start, 3), 0 if m.end is not None else 1)
            )
        else:
            ordered = normalized
    elif ranges:
        ordered = ranges
    elif include_points is False:
        return []
    else:
        # 没有区间章节时的兼容回退：仅当 include_points 为 None 才走到这里
        ordered = normalized
    chapters: list[Chapter] = []
    last_end = 0.0
    for index, mark in enumerate(ordered):
        start = max(mark.start, last_end)
        if d > 0 and start >= d - MIN_CHAPTER_S:
            # 起点已经贴到片尾：再生成就是 0 长度章节，播放器会数错章节
            break
        next_start = None
        for later in ordered[index + 1 :]:
            if later.start > start:
                next_start = later.start
                break
        if next_start is None:
            next_start = d if d > 0 else start + 1.0
        end = mark.end if mark.end is not None else next_start
        # 防重叠：后一个章节开始之前必须结束
        end = min(end, next_start)
        # 结束时间在最后一条之后：跟片尾对齐（没有片长也不越过下一个起点）
        if index == len(ordered) - 1 and d > 0:
            end = min(max(end, start), d)
        if end - start < MIN_CHAPTER_S:
            if next_start - start >= MIN_CHAPTER_S:
                end = next_start
            else:
                continue
        title = (mark.title or f"章节 {len(chapters) + 1}").strip()[:MAX_TITLE]
        if (
            point_prefix
            and ranges
            and mark.end is None
            and not title.startswith(point_prefix.strip())
        ):
            title = f"{point_prefix}{title}"[:MAX_TITLE]
        chapters.append(Chapter(start=round(start, 3), end=round(end, 3), title=title))
        last_end = end
    if pad_start and chapters and chapters[0].start > MIN_CHAPTER_S:
        chapters.insert(0, Chapter(start=0.0, end=chapters[0].start, title="开场"))
    return chapters


def escape_ffmetadata(value: str) -> str:
    """按 ffmetadata 的转义规则处理值。

    `\\`、`;`、`#`、`=` 前缀反斜杠；换行写成反斜杠 + 真实换行（行继续）。
    """
    text = str(value or "")
    escaped: list[str] = []
    for char in text:
        if char in _ESCAPE_CHARS:
            escaped.append("\\")
            escaped.append(char)
        elif char == "\n":
            escaped.append("\\\n")
        elif char == "\r":
            continue
        else:
            escaped.append(char)
    return "".join(escaped)


def ffmetadata_text(
    marks: Iterable[ChapterMark],
    duration: float = 0.0,
    *,
    include_points: bool | None = None,
    point_prefix: str = "",
) -> str:
    """生成 `-map_chapters` 用的 FFMETADATA 文件内容（TIMEBASE=1/1000）。"""
    chapters = layout_chapters(
        marks, duration, include_points=include_points, point_prefix=point_prefix
    )
    lines = [FFMETADATA_HEADER]
    for chapter in chapters:
        lines.append("[CHAPTER]")
        lines.append("TIMEBASE=1/1000")
        lines.append(f"START={chapter.start_ms}")
        lines.append(f"END={chapter.end_ms}")
        lines.append(f"title={escape_ffmetadata(chapter.title)}")
    lines.append("")
    return "\n".join(lines)


def write_ffmetadata(
    path: str | Path,
    marks: Iterable[ChapterMark],
    duration: float = 0.0,
    *,
    include_points: bool | None = None,
    point_prefix: str = "",
) -> Path:
    """把 FFMETADATA 写到 `path`（UTF-8，无 BOM）。返回路径。"""
    target = Path(path)
    target.write_text(
        ffmetadata_text(
            marks, duration, include_points=include_points, point_prefix=point_prefix
        ),
        encoding="utf-8",
    )
    return target


def effective_mark_end(
    ordered: list[ChapterMark], index: int, duration: float = 0.0
) -> float:
    """解析第 index 条标记的有效终点（时刻点取下一条起点或片尾）。"""
    mark = ordered[index]
    d = max(0.0, _safe_float(duration))
    if mark.end is not None:
        end = max(float(mark.start), float(mark.end))
        return round(min(end, d) if d > 0 else end, 3)
    for later in ordered[index + 1 :]:
        if later.start > mark.start:
            end = float(later.start)
            return round(min(end, d) if d > 0 else end, 3)
    if d > 0 and d > mark.start:
        return round(d, 3)
    return round(float(mark.start) + 1.0, 3)


def find_chapter(
    marks: Iterable[ChapterMark], query: str, duration: float = 0.0
) -> dict:
    """按章节 ID 或标题解析**区间章节**的区间，附带可读时间码。

    时刻点（`end is None`）不是章节，不参与匹配。
    """
    raw = str(query or "").strip()
    if raw.startswith("ch:"):
        raw = raw[3:].strip()
    if not raw:
        raise ValueError("章节名或 ID 不能为空")
    ordered = [mark for mark in normalize_marks(marks, duration) if mark.end is not None]
    if not ordered:
        raise ValueError("当前影片还没有区间章节（时刻点不是章节）")

    q_low = raw.casefold()
    matched_idx: int | None = None

    # 1. 精确 ID 匹配
    for idx, mark in enumerate(ordered):
        if mark.id == raw:
            matched_idx = idx
            break

    # 2. 精确标题匹配
    if matched_idx is None:
        exact_title = [
            idx for idx, mark in enumerate(ordered) if mark.title.strip().casefold() == q_low
        ]
        if len(exact_title) == 1:
            matched_idx = exact_title[0]
        elif len(exact_title) > 1:
            raise ValueError(f"存在多个同名章节「{raw}」，请改用章节 ID：{', '.join(ordered[i].id for i in exact_title)}")

    # 3. 唯一子串匹配
    if matched_idx is None:
        sub = [
            idx for idx, mark in enumerate(ordered) if q_low in mark.title.strip().casefold()
        ]
        if len(sub) == 1:
            matched_idx = sub[0]
        elif len(sub) > 1:
            names = ", ".join(f"{ordered[i].title or ordered[i].id}({ordered[i].id})" for i in sub[:6])
            raise ValueError(f"章节关键字「{raw}」匹配到多个章节：{names}")

    if matched_idx is None:
        avail = ", ".join(
            f"{m.title or m.id}({m.id})" for m in ordered[:8]
        )
        raise ValueError(f"找不到章节「{query}」（当前可用：{avail}）")

    mark = ordered[matched_idx]
    s0 = round(float(mark.start), 3)
    s1 = effective_mark_end(ordered, matched_idx, duration)
    start_tc = format_clock(s0)
    end_tc = format_clock(s1)
    return {
        "id": mark.id,
        "title": mark.title or mark.id,
        "start": s0,
        "end": s1,
        "start_tc": start_tc,
        "end_tc": end_tc,
        "range_tc": f"{start_tc}–{end_tc}",
    }


def chapter_for_interval(
    marks: Iterable[ChapterMark],
    start: float,
    end: float,
    duration: float = 0.0,
) -> dict | None:
    """找出与给定时间区间最匹配的**区间章节**（优先中点命中，其次最大重叠）。

    时刻点不是章节，不参与匹配，也不会被当作「到片尾的区间」。
    """
    ordered = [mark for mark in normalize_marks(marks, duration) if mark.end is not None]
    if not ordered:
        return None
    s0 = float(start)
    s1 = max(s0, float(end))
    mid = (s0 + s1) / 2.0
    best: tuple[float, dict] | None = None
    for idx, mark in enumerate(ordered):
        c0 = float(mark.start)
        c1 = effective_mark_end(ordered, idx, duration)
        if c1 <= c0:
            continue
        if c0 <= mid <= c1:
            return {
                "id": mark.id,
                "title": mark.title or mark.id,
                "start": round(c0, 3),
                "end": round(c1, 3),
            }
        overlap = min(s1, c1) - max(s0, c0)
        if overlap > 0:
            if best is None or overlap > best[0]:
                best = (
                    overlap,
                    {
                        "id": mark.id,
                        "title": mark.title or mark.id,
                        "start": round(c0, 3),
                        "end": round(c1, 3),
                    },
                )
    return best[1] if best else None


# --------------------------------------------------------------------------- 模板命名、重排、拆分与空档


def chinese_number(n: int) -> str:
    """1 → 一、10 → 十、11 → 十一、20 → 二十、105 → 一百零五；超出 999 用阿拉伯数字。

    与前端 `desktop/renderer/src/lib/chapterNaming.ts` 保持逐字一致。
    """
    v = abs(int(n))
    if v < 10:
        return _CHINESE_DIGITS[v]
    if v < 20:
        return "十" if v == 10 else f"十{_CHINESE_DIGITS[v - 10]}"
    if v < 100:
        tens, ones = divmod(v, 10)
        return f"{_CHINESE_DIGITS[tens]}十{_CHINESE_DIGITS[ones] if ones else ''}"
    if v < 1000:
        hundreds, rest = divmod(v, 100)
        if rest == 0:
            return f"{_CHINESE_DIGITS[hundreds]}百"
        if rest < 10:
            return f"{_CHINESE_DIGITS[hundreds]}百零{_CHINESE_DIGITS[rest]}"
        middle = "一" if rest // 10 == 1 else ""
        return f"{_CHINESE_DIGITS[hundreds]}百{middle}{chinese_number(rest)}"
    return str(v)


_CHINESE_TO_INT: dict[str, int] = {chinese_number(i): i for i in range(1, 1000)}


def _parse_chinese_ordinal(token: str) -> int | None:
    if token in _CHINESE_TO_INT:
        return _CHINESE_TO_INT[token]
    if token.isdigit():
        val = int(token)
        return val if val >= 1000 else None
    return None


def format_chapter_name(template: str | None, ordinal: int) -> str:
    """将模板占位符替换为章节序号（`{num}` 中文数字 / `{n}` 阿拉伯数字）。"""
    safe = normalize_chapter_template(template)
    safe_ord = max(1, int(ordinal))
    return safe.replace("{num}", chinese_number(safe_ord)).replace("{n}", str(safe_ord))


def parse_chapter_template_ordinal(title: str | None, template: str | None = None) -> int | None:
    """若标题严格命中给定模板，返回其 1-based 序号；否则返回 None。"""
    text = str(title or "").strip()
    if not text:
        return None
    safe = normalize_chapter_template(template)
    tokens: list[str] = []
    parts: list[str] = []
    i = 0
    while i < len(safe):
        if safe.startswith("{num}", i):
            tokens.append("num")
            parts.append(r"([一二三四五六七八九十百零]+|\d+)")
            i += 5
        elif safe.startswith("{n}", i):
            tokens.append("n")
            parts.append(r"(\d+)")
            i += 3
        else:
            parts.append(re.escape(safe[i]))
            i += 1
    if not tokens:
        return None
    match = re.fullmatch("".join(parts), text)
    if not match:
        return None
    resolved: int | None = None
    for kind, raw_val in zip(tokens, match.groups()):
        val = _parse_chinese_ordinal(raw_val) if kind == "num" else (int(raw_val) if raw_val.isdigit() else None)
        if val is None or val < 1:
            return None
        if resolved is None:
            resolved = val
        elif resolved != val:
            return None
    if resolved is None or format_chapter_name(safe, resolved) != text:
        return None
    return resolved


def matches_chapter_template(title: str | None, template: str | None = None) -> bool:
    """判断标题是否属于按当前模板生成的序号名（如 `章节四`、`Scene 3`）。"""
    return parse_chapter_template_ordinal(title, template) is not None


def is_auto_chapter_title(title: str | None, template: str | None = None) -> bool:
    """判断是否属于系统自动生成的标题（空 / 时刻点 / 场景 / 命中当前模板序号名）。"""
    text = str(title or "").strip()
    if not text:
        return True
    if _AUTO_POINT_RE.match(text) or _AUTO_SCENE_RE.match(text):
        return True
    return matches_chapter_template(text, template)


def auto_chapter_name(
    template: str | None,
    marks: Iterable[ChapterMark],
    candidate: ChapterMark,
) -> str:
    """按候选章节的时间顺位生成不与已有标题撞名的模板名。"""
    safe = normalize_chapter_template(template)
    items = list(marks)
    taken = {
        (m.title or "").strip()
        for m in items
        if m.id != candidate.id
    }
    ordinal = (
        sum(
            1
            for m in items
            if m.id != candidate.id and m.end is not None and m.start <= candidate.start
        )
        + 1
    )
    name = format_chapter_name(safe, ordinal)
    while name in taken and ordinal < 999:
        ordinal += 1
        name = format_chapter_name(safe, ordinal)
    return name


def has_out_of_order_auto_numbers(
    marks: Iterable[ChapterMark],
    template: str | None = None,
) -> bool:
    """检测时间顺序排列的区间章节中，命中模板的编号是否出现倒挂（如 章节四 排在 章节一 之前）。"""
    safe = normalize_chapter_template(template)
    ordered = sorted(
        (m for m in marks if m.end is not None),
        key=lambda item: float(item.start),
    )
    ordinals: list[int] = []
    for mark in ordered:
        ord_val = parse_chapter_template_ordinal(mark.title, safe)
        if ord_val is not None:
            ordinals.append(ord_val)
    for idx in range(1, len(ordinals)):
        if ordinals[idx] <= ordinals[idx - 1]:
            return True
    return False


def renumber_marks_by_time(
    marks: Iterable[ChapterMark],
    template: str | None = None,
    *,
    only_auto: bool = True,
) -> list[ChapterMark]:
    """按 `start` 升序为区间章节重新编号，保留各自 id / start / end。

    - `only_auto=True`（默认）：只重排命中自动标题（空/时刻点/场景/模板序号名）的区间章节，
      用户自定义名（如 `开场访谈`、`高潮段`）原样保留；
    - `only_auto=False`：对全部区间章节按时间顺序重排编号；
    - 时刻点（`end is None`）始终原样保留。
    """
    safe = normalize_chapter_template(template)
    ordered = sorted(
        (
            ChapterMark(id=m.id, start=m.start, end=m.end, title=m.title)
            for m in marks
        ),
        key=lambda item: float(item.start),
    )

    def should_renumber(mark: ChapterMark) -> bool:
        if mark.end is None:
            return False
        if not only_auto:
            return True
        return is_auto_chapter_title(mark.title, safe)

    taken = {
        (m.title or "").strip()
        for m in ordered
        if not should_renumber(m) and (m.title or "").strip()
    }
    ordinal = 1
    result: list[ChapterMark] = []
    for mark in ordered:
        if not should_renumber(mark):
            result.append(mark)
            continue
        name = format_chapter_name(safe, ordinal)
        while name in taken and ordinal < 999:
            ordinal += 1
            name = format_chapter_name(safe, ordinal)
        taken.add(name)
        ordinal += 1
        result.append(ChapterMark(id=mark.id, start=mark.start, end=mark.end, title=name))
    return result


def split_mark(
    marks: Iterable[ChapterMark],
    target_id: str,
    at: float,
    duration: float = 0.0,
    *,
    template: str | None = None,
    auto_renumber: bool = False,
) -> list[ChapterMark]:
    """在 `at` 秒处将指定区间章节一分为二；左右两段均不得短于 0.2s。"""
    ordered = normalize_marks(marks, duration)
    target_idx: int | None = None
    for idx, mark in enumerate(ordered):
        if mark.id == target_id:
            target_idx = idx
            break
    if target_idx is None:
        raise ValueError(f"找不到要拆分的章节：{target_id}")
    target = ordered[target_idx]
    if target.end is None:
        raise ValueError("只能拆分区间章节（当前目标是时刻点）")

    split_at = round(float(at), 3)
    if split_at - target.start < MIN_CHAPTER_SPAN_S or target.end - split_at < MIN_CHAPTER_SPAN_S:
        raise ValueError(
            f"拆分位置 {format_clock(split_at)} 离章节起止太近（每段至少保留 {MIN_CHAPTER_SPAN_S:.1f} 秒）"
        )

    existing_ids = {m.id for m in ordered}
    new_id = f"ch-{uuid.uuid4().hex[:8]}"
    while new_id in existing_ids:
        new_id = f"ch-{uuid.uuid4().hex[:8]}"

    safe_tpl = normalize_chapter_template(template or DEFAULT_CHAPTER_TEMPLATE)
    left = ChapterMark(id=target.id, start=target.start, end=split_at, title=target.title)
    right = ChapterMark(id=new_id, start=split_at, end=target.end, title="")

    next_marks = ordered[:target_idx] + [left, right] + ordered[target_idx + 1 :]
    if is_auto_chapter_title(target.title, safe_tpl):
        right.title = auto_chapter_name(safe_tpl, next_marks, right)
    else:
        base_title = target.title.strip()
        suffix = "（续）"
        right.title = (base_title[: MAX_TITLE - len(suffix)] + suffix) if base_title else auto_chapter_name(safe_tpl, next_marks, right)

    normalized = normalize_marks(next_marks, duration)
    if auto_renumber:
        normalized = renumber_marks_by_time(normalized, safe_tpl, only_auto=True)
    return normalized


def find_uncovered_gaps(
    marks: Iterable[ChapterMark],
    duration: float,
    min_gap_s: float = 30.0,
) -> list[dict]:
    """找出影片时长内尚未被任何区间章节覆盖的空白段（长度 ≥ min_gap_s）。"""
    d = max(0.0, _safe_float(duration))
    min_g = max(MIN_CHAPTER_SPAN_S, _safe_float(min_gap_s))
    if d < min_g:
        return []

    intervals: list[tuple[float, float]] = []
    for mark in marks:
        if mark.end is None:
            continue
        s = max(0.0, min(d, float(mark.start)))
        e = max(s, min(d, float(mark.end)))
        if e - s >= MIN_CHAPTER_S:
            intervals.append((s, e))
    intervals.sort(key=lambda pair: pair[0])

    merged: list[tuple[float, float]] = []
    for s, e in intervals:
        if not merged or s > merged[-1][1] + 0.05:
            merged.append((s, e))
        else:
            merged[-1] = (merged[-1][0], max(merged[-1][1], e))

    gaps: list[dict] = []
    cursor = 0.0
    for s, e in merged:
        if s - cursor >= min_g:
            g0, g1 = round(cursor, 3), round(s, 3)
            s_tc, e_tc = format_clock(g0), format_clock(g1)
            gaps.append(
                {
                    "start": g0,
                    "end": g1,
                    "duration": round(g1 - g0, 3),
                    "start_tc": s_tc,
                    "end_tc": e_tc,
                    "range_tc": f"{s_tc}–{e_tc}",
                }
            )
        cursor = max(cursor, e)
    if d - cursor >= min_g:
        g0, g1 = round(cursor, 3), round(d, 3)
        s_tc, e_tc = format_clock(g0), format_clock(g1)
        gaps.append(
            {
                "start": g0,
                "end": g1,
                "duration": round(g1 - g0, 3),
                "start_tc": s_tc,
                "end_tc": e_tc,
                "range_tc": f"{s_tc}–{e_tc}",
            }
        )
    return gaps


def auto_split_chapters(
    cues,
    duration: float,
    *,
    start_s: float = 0.0,
    end_s: float | None = None,
    parts: int | None = None,
    chunk_min: float = 15.0,
    prefix: str = "P",
    existing_marks: list[ChapterMark] | None = None,
) -> tuple[list[ChapterMark], dict]:
    """按**条数均衡 + 最大静音空档中点**自动切分章节（零拦腰切断单条字幕）。"""
    s0 = max(0.0, float(start_s or 0.0))
    cue_end_max = max((float(c.end) for c in cues), default=0.0)
    eff_end = float(end_s) if end_s is not None else (float(duration) if duration > 0 else cue_end_max)
    if eff_end <= s0:
        raise ValueError(f"自动分章时间范围非法：[{s0}, {eff_end}]")

    scoped_cues = sorted(
        [c for c in cues if s0 <= float(c.start) < eff_end],
        key=lambda c: (float(c.start), float(c.end)),
    )
    if parts is None:
        span_min = max(1.0, (eff_end - s0) / 60.0)
        eff_parts = max(2, int(round(span_min / max(1.0, float(chunk_min or 15.0)))))
    else:
        eff_parts = int(parts)
        if eff_parts < 2:
            raise ValueError("parts 必须 >= 2")

    degraded = False
    if len(scoped_cues) < eff_parts:
        eff_parts = max(1, len(scoped_cues))
        degraded = True

    cut_times: list[float] = []
    if eff_parts > 1 and scoped_cues:
        n = len(scoped_cues)
        for k in range(1, eff_parts):
            target_idx = int(round(n * k / eff_parts))
            target_idx = max(1, min(n - 1, target_idx))
            target_t = float(scoped_cues[target_idx].start)

            def _best_gap_in(half_win: float) -> tuple[float, float] | None:
                best_gap = -1e18
                best_dist = 1e18
                best_cut: float | None = None
                lo_cut = (cut_times[-1] if cut_times else s0) + MIN_CHAPTER_SPAN_S
                for i in range(1, n):
                    prev_end = float(scoped_cues[i - 1].end)
                    next_start = float(scoped_cues[i].start)
                    mid = (prev_end + next_start) / 2.0
                    if mid <= lo_cut or mid >= eff_end - MIN_CHAPTER_SPAN_S:
                        continue
                    dist = abs(mid - target_t)
                    if dist > half_win:
                        continue
                    gap = next_start - prev_end
                    if gap > best_gap + 1e-6 or (abs(gap - best_gap) <= 1e-6 and dist < best_dist):
                        best_gap = gap
                        best_dist = dist
                        best_cut = mid
                if best_cut is None:
                    return None
                return best_gap, best_cut

            cand = _best_gap_in(120.0)
            if cand is None or cand[0] < 1.0:
                cand2 = _best_gap_in(240.0)
                if cand2 is not None and (cand is None or cand2[0] > cand[0]):
                    cand = cand2

            if cand is not None and cand[0] > 0.0:
                cut_t = cand[1]
            else:
                # 全部重叠或无缝相接：退回目标条数处的相邻交界，不截断 cue 内部
                cut_t = float(scoped_cues[target_idx].start)
                if cut_t <= (cut_times[-1] if cut_times else s0) + MIN_CHAPTER_SPAN_S:
                    cut_t = max(float(scoped_cues[target_idx - 1].end), (cut_times[-1] if cut_times else s0) + MIN_CHAPTER_SPAN_S)
            if cut_t <= s0 or cut_t >= eff_end:
                continue
            if cut_times and cut_t <= cut_times[-1] + MIN_CHAPTER_SPAN_S:
                continue
            cut_times.append(round(cut_t, 3))

    boundaries = [round(s0, 3), *cut_times, round(eff_end, 3)]
    new_marks: list[ChapterMark] = []
    summaries: list[dict] = []
    for idx in range(len(boundaries) - 1):
        b0, b1 = boundaries[idx], boundaries[idx + 1]
        if b1 - b0 < MIN_CHAPTER_SPAN_S:
            continue
        title = f"{prefix}{idx + 1}"
        new_marks.append(ChapterMark(id=f"ch_{uuid.uuid4().hex[:8]}", start=b0, end=b1, title=title))
        cnt = sum(1 for c in scoped_cues if b0 <= float(c.start) < b1)
        summaries.append(
            {
                "title": title,
                "start": b0,
                "end": b1,
                "range_tc": f"{format_clock(b0)}–{format_clock(b1)}",
                "cue_count": cnt,
                "duration_s": round(b1 - b0, 3),
            }
        )

    kept_existing: list[ChapterMark] = []
    for m in existing_marks or []:
        if m.end is None:
            kept_existing.append(m)
            continue
        ms, me = float(m.start), float(m.end)
        if ms < s0 < me:
            if s0 - ms >= MIN_CHAPTER_SPAN_S:
                kept_existing.append(ChapterMark(id=m.id, start=ms, end=round(s0, 3), title=m.title))
        elif me <= s0 or ms >= eff_end:
            kept_existing.append(m)

    combined = normalize_marks([*kept_existing, *new_marks], max(float(duration or 0.0), eff_end))
    return combined, {
        "parts": len(summaries),
        "degraded": degraded,
        "max_duration_s": round(max((ch["duration_s"] for ch in summaries), default=0.0), 3),
        "chapters": summaries,
    }
