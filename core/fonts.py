"""字体内核：TTC/TTF 的 `cmap`/`name` 解析、字体目录、多字体回退排版与绘制。

为什么单独成模块（2026-12，Wave 4 / 问题 4）：

1. **硬字幕乱码的真正根因**：烧录走 Pillow `ImageDraw.text(..., font=单个字体)`，
   FreeType 对单字体**不做逐字回退**，`cmap` 里没有的码位直接渲染 `.notdef`（方框打叉）。
   实测「日式放送」BIZ UDGothic 缺 50+ 个常用简体字、筑紫丸黑连 `你/么/吧/呢/啊` 都缺；
   苹方缺 `♪ ♡`；冬青黑 / 华文黑体 / 宋体缺波折号 `〜`（U+301C）。前端预览靠 Chromium
   的 CSS 回退看着正常，于是「预览没乱码、成片全是 ☒」。这里用**纯二进制 cmap 解析 +
   逐字 Run 切分**把每个字交给风格匹配的回退链，做到 0 个 `.notdef`。
2. **字体清单以前分散在 3 个文件手抄**（`core/video_export.py`、`core/ass.py`、
   `desktop/renderer/src/lib/exportStyleRender.ts`），实际已经漂移。现在只有这里一份：
   ASS 字体名、CSS 字体栈、回退链、分组全部由 `FontFamily` 派生。
3. `core/video_export.py` 已贴死大文件预算（`tests/test_big_file_budget.py`），
   把字体与排版搬出来同时给它减重。

**零新增第三方依赖**：`fontTools` 不在 `requirements.txt` 里，PyInstaller 打包态也不该
为读几个系统字体多带一个包。这里用 `struct` 直接读 `ttcf` 头、表目录、`name` 表与
`cmap`（Format 4 BMP / Format 12 全 Unicode），Pillow 只在真正要「量宽度 / 画字」时才导入。

绘制约定（2026-12 新增，改之前先读）：

- **整行统一基线**：混合 Run 时禁止各自用 `anchor="mm"`（主字体与回退字体
  ascent/descent 不同，会上下错位跳动），改成一整行一个 `y_baseline`，每个 Run 用
  `anchor="ls"`（Left-Baseline）顺序推进 `x += font.getlength(seg)`。
- **两遍绘制**：先给所有 Run 画外描边，再给所有 Run 画正文填充。单遍逐 Run 绘制时，
  后一个字的粗描边会把前一个字已经画好的填充吃掉，出现锯齿缺口。
"""

from __future__ import annotations

import struct
from bisect import bisect_right
from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path
from typing import Iterable, Sequence

__all__ = [
    "FONT_FAMILIES",
    "FONT_SEARCH_DIRS",
    "WEIGHTS",
    "FontCoverage",
    "FontError",
    "FontFace",
    "FontFamily",
    "GlyphAuditResult",
    "Row",
    "all_families",
    "ass_font_name",
    "audit_glyph_coverage",
    "available",
    "chain_for",
    "coverage_label",
    "css_stack",
    "draw_rows",
    "face_for",
    "fallback_label",
    "family_for",
    "find_font_file",
    "fit_text",
    "font_catalog",
    "font_dirs",
    "font_status",
    "layout_paragraphs",
    "load_font",
    "missing_from_primary",
    "pillow_available",
    "resolve_face",
    "secondary_key",
    "secondary_pairs",
    "segment_runs",
    "wrap_line",
]

WEIGHT_ORDER = ("regular", "medium", "bold")
WEIGHTS: dict[str, str] = {
    "regular": "常规",
    "medium": "中等",
    "bold": "粗体",
}

# 字体可能出现的目录：系统字体目录 + AssetsV2 的 Font* 资产目录 + 用户自己的字体目录。
FONT_SEARCH_DIRS: tuple[Path, ...] = (
    Path("/System/Library/Fonts"),
    Path("/System/Library/Fonts/Supplemental"),
    Path("/Library/Fonts"),
    Path.home() / "Library/Fonts",
)

# 用户可自行安装字体的目录（真正跨机器存在、可写的那两个）。
USER_FONT_DIRS: tuple[Path, ...] = (
    Path("/Library/Fonts"),
    Path.home() / "Library/Fonts",
)

# 前端下拉的分组口径（`ExportStyleInline.svelte` 用 `group` 直接分组，不再猜）。
GROUP_FULL = "full"
GROUP_JAPANESE = "japanese"
GROUP_USER = "user"
GROUP_ORDER = (GROUP_FULL, GROUP_JAPANESE, GROUP_USER)


class FontError(RuntimeError):
    """找不到可用字体 / 字体文件损坏。上层（`core.video_export.ExportError`）会转译。"""


def pillow_available() -> bool:
    try:
        import PIL  # noqa: F401

        return True
    except Exception:  # noqa: BLE001 - Pillow 装没装只看能不能 import
        return False


# --------------------------------------------------------------------------- 数据模型


@dataclass(frozen=True, slots=True)
class FontFamily:
    """一款可选的字体（内置或用户自带）。

    `faces` 用 (TTC 内 family 名, style 名) 而不是固定 index 指字重：
    不同 macOS 版本的 TTC 里面顺序不保证一致。
    """

    key: str
    label: str
    hint: str
    files: tuple[str, ...]
    faces: dict[str, tuple[str, str]]
    css_family: str
    script_tags: tuple[str, ...] = ("zh-Hans",)
    fallback_keys: tuple[str, ...] = ()
    group: str = GROUP_FULL
    source: str = "builtin"
    selectable: bool = True
    # 用户自带字体常常一款一个字重一个文件；内置字体全在同一个 TTC 里。
    weight_files: dict[str, str] | None = None
    ass_name: str = ""
    stroke_safe: bool = True


@dataclass(frozen=True, slots=True)
class FontFace:
    """已解析到具体文件 + 具体 TTC 面的一个字重。"""

    key: str
    path: str
    index: int
    family: str
    style: str
    weight: str

    @property
    def label(self) -> str:
        family = family_for(self.key)
        return family.label if family else self.family


@dataclass(frozen=True, slots=True)
class FontCoverage:
    """一个 TTC 面的码位覆盖，用合并后的区间表存（CJK 段动辄两万个码位）。

    `in` 判定走二分，逐字查询实测 ~1µs；区间表比 `frozenset[int]` 省一个数量级内存。
    """

    ranges: tuple[tuple[int, int], ...] = ()
    starts: tuple[int, ...] = ()

    def __post_init__(self) -> None:
        object.__setattr__(self, "starts", tuple(start for start, _end in self.ranges))

    def __contains__(self, codepoint: object) -> bool:
        if not isinstance(codepoint, int):
            return False
        position = bisect_right(self.starts, codepoint) - 1
        return position >= 0 and codepoint <= self.ranges[position][1]

    def __len__(self) -> int:
        return sum(end - start + 1 for start, end in self.ranges)

    def __bool__(self) -> bool:
        return bool(self.ranges)


# --------------------------------------------------------------------------- 二进制解析
#
# 只读需要的表（不把整个字体读进内存）：PingFang.ttc 有 40MB+，为了拿一个
# `cmap` 把整份文件读进来会让每次冷启动多花几十毫秒。

# name 表里的四个关键 nameID：
#   1/2 = family / subfamily（老口径，Noto 这类字体把它们拆成了「家族 + 字重」）
#   16/17 = typographic family / subfamily（新口径，多字重家族的真正家族名）
# 取家族名时 16 优先于 1，否则 `NotoSansCJKsc-Bold.otf` 会自成一款「…SC Bold」字体。
_NAME_FAMILY_IDS = (16, 1)
_NAME_STYLE_IDS = (17, 2)
_MAX_SUBTABLE = 64 * 1024 * 1024

# 英文名（lang 0x409）优先：老实现走 Pillow `getname()` 拿到的就是英文名，
# `faces` 里写的是 `("Lantinghei SC", "Demibold")`，不是「蘭亭黑-簡/中黑」。
_ENGLISH_LANG = 0x409


def _read_at(handle, offset: int, length: int) -> bytes:
    handle.seek(offset)
    return handle.read(length)


def _face_offsets(handle) -> tuple[int, ...]:
    """TTC 里每个面的 sfnt 偏移；单字体文件返回 `(0,)`。"""
    head = _read_at(handle, 0, 12)
    if len(head) < 12:
        return (0,)
    if head[:4] != b"ttcf":
        return (0,)
    count = struct.unpack(">I", head[8:12])[0]
    count = max(1, min(int(count), 512))
    raw = _read_at(handle, 12, 4 * count)
    usable = len(raw) // 4
    if usable <= 0:
        return (0,)
    return tuple(struct.unpack(f">{usable}I", raw[: 4 * usable]))


def _table_directory(handle, face_offset: int) -> dict[bytes, tuple[int, int]]:
    head = _read_at(handle, face_offset, 12)
    if len(head) < 12:
        return {}
    count = struct.unpack(">H", head[4:6])[0]
    raw = _read_at(handle, face_offset + 12, 16 * count)
    tables: dict[bytes, tuple[int, int]] = {}
    for position in range(min(count, len(raw) // 16)):
        record = raw[16 * position : 16 * position + 16]
        offset, length = struct.unpack(">II", record[8:16])
        tables[record[:4]] = (offset, length)
    return tables


def _decode_name(raw: bytes, platform: int, encoding: int) -> str:
    if platform in (0, 3):
        try:
            return raw.decode("utf-16-be")
        except UnicodeDecodeError:
            return ""
    if platform == 1:
        return raw.decode("mac_roman", "replace")
    return raw.decode("latin-1", "replace")


def _name_score(platform: int, encoding: int, language: int) -> int:
    """名字记录的优先级：英文 UTF-16 > 其它 UTF-16 > Mac Roman。"""
    if platform == 3 and encoding in (1, 10):
        return 5 if language == _ENGLISH_LANG else 4
    if platform == 0:
        return 3
    if platform == 1:
        return 2
    return 1


def _name_fields(handle, face_offset: int) -> dict[str, dict[int, str]]:
    """返回 ``{"family": {nameID: 文本}, "style": {...}}``，每个槽取优先级最高的记录。"""
    spec = _table_directory(handle, face_offset).get(b"name")
    if spec is None:
        return {"family": {}, "style": {}}
    base, _length = spec
    head = _read_at(handle, base, 6)
    if len(head) < 6:
        return {"family": {}, "style": {}}
    _fmt, count, string_offset = struct.unpack(">HHH", head)
    records = _read_at(handle, base + 6, 12 * count)
    slots: dict[str, dict[int, str]] = {"family": {}, "style": {}}
    best: dict[str, dict[int, tuple[int, str]]] = {"family": {}, "style": {}}
    for position in range(min(count, len(records) // 12)):
        platform, encoding, language, name_id, name_len, name_off = struct.unpack(
            ">HHHHHH", records[12 * position : 12 * position + 12]
        )
        if name_id in _NAME_FAMILY_IDS:
            slot = "family"
        elif name_id in _NAME_STYLE_IDS:
            slot = "style"
        else:
            continue
        raw = _read_at(handle, base + string_offset + name_off, name_len)
        if not raw:
            continue
        text = _decode_name(raw, platform, encoding).strip("\x00 ")
        if not text:
            continue
        score = _name_score(platform, encoding, language)
        current = best[slot].get(name_id)
        if current is None or score > current[0]:
            best[slot][name_id] = (score, text)
    for slot, wanted_ids in (("family", _NAME_FAMILY_IDS), ("style", _NAME_STYLE_IDS)):
        for name_id in wanted_ids:
            entry = best[slot].get(name_id)
            if entry is not None:
                slots[slot][name_id] = entry[1]
                break
    return slots


def _merge_ranges(ranges: Iterable[tuple[int, int]]) -> tuple[tuple[int, int], ...]:
    items = sorted((int(start), int(end)) for start, end in ranges if end >= start)
    if not items:
        return ()
    merged: list[list[int]] = [list(items[0])]
    for start, end in items[1:]:
        last = merged[-1]
        if start <= last[1] + 1:
            if end > last[1]:
                last[1] = end
        else:
            merged.append([start, end])
    return tuple((start, end) for start, end in merged)


def _ranges_format4(buf: bytes) -> list[tuple[int, int]]:
    if len(buf) < 16:
        return []
    seg_count = struct.unpack(">H", buf[6:8])[0] // 2
    if seg_count <= 0:
        return []
    end_pos = 14
    start_pos = end_pos + 2 * seg_count + 2  # +2 跳过 reservedPad
    delta_pos = start_pos + 2 * seg_count
    offset_pos = delta_pos + 2 * seg_count
    if offset_pos + 2 * seg_count > len(buf):
        return []
    ends = struct.unpack(f">{seg_count}H", buf[end_pos : end_pos + 2 * seg_count])
    starts = struct.unpack(f">{seg_count}H", buf[start_pos : start_pos + 2 * seg_count])
    deltas = struct.unpack(f">{seg_count}h", buf[delta_pos : delta_pos + 2 * seg_count])
    offsets = struct.unpack(f">{seg_count}H", buf[offset_pos : offset_pos + 2 * seg_count])
    out: list[tuple[int, int]] = []
    for index in range(seg_count):
        start, end = starts[index], ends[index]
        if start == 0xFFFF or end < start:
            continue
        if offsets[index] == 0:
            # 整段连续：gid = (cp + delta) & 0xFFFF，除个别退化字外都非 0。
            out.append((start, end))
            continue
        run_start = -1
        for codepoint in range(start, end + 1):
            address = offset_pos + 2 * index + offsets[index] + 2 * (codepoint - start)
            if address + 2 > len(buf):
                break
            glyph = struct.unpack(">H", buf[address : address + 2])[0]
            if glyph:
                glyph = (glyph + deltas[index]) & 0xFFFF
            if glyph:
                if run_start < 0:
                    run_start = codepoint
            elif run_start >= 0:
                out.append((run_start, codepoint - 1))
                run_start = -1
        if run_start >= 0:
            out.append((run_start, end))
    return out


def _ranges_format12(buf: bytes) -> list[tuple[int, int]]:
    if len(buf) < 16:
        return []
    groups = struct.unpack(">I", buf[12:16])[0]
    usable = (len(buf) - 16) // 12
    out: list[tuple[int, int]] = []
    for index in range(min(groups, usable)):
        start, end, _glyph = struct.unpack(">III", buf[16 + 12 * index : 28 + 12 * index])
        if end >= start:
            out.append((start, end))
    return out


def _cmap_ranges(handle, face_offset: int) -> tuple[tuple[int, int], ...]:
    spec = _table_directory(handle, face_offset).get(b"cmap")
    if spec is None:
        return ()
    base, _length = spec
    head = _read_at(handle, base, 4)
    if len(head) < 4:
        return ()
    _version, count = struct.unpack(">HH", head)
    records = _read_at(handle, base + 4, 8 * count)
    best: tuple[int, int, int] | None = None
    for position in range(min(count, len(records) // 8)):
        platform, encoding, sub_offset = struct.unpack(">HHI", records[8 * position : 8 * position + 8])
        absolute = base + sub_offset
        raw = _read_at(handle, absolute, 2)
        if len(raw) < 2:
            continue
        fmt = struct.unpack(">H", raw)[0]
        pair = (platform, encoding)
        if fmt == 12 and pair in ((3, 10), (0, 4), (0, 6)):
            score = 4
        elif fmt == 4 and pair in ((3, 1), (0, 3), (3, 0)):
            score = 3
        elif fmt == 12:
            score = 2
        elif fmt == 4:
            score = 1
        else:
            continue
        if best is None or score > best[0]:
            best = (score, absolute, fmt)
    if best is None:
        return ()
    _score, absolute, fmt = best
    if fmt == 12:
        raw = _read_at(handle, absolute, 8)
        if len(raw) < 8:
            return ()
        length = min(struct.unpack(">I", raw[4:8])[0], _MAX_SUBTABLE)
        return _merge_ranges(_ranges_format12(_read_at(handle, absolute, max(16, length))))
    raw = _read_at(handle, absolute, 4)
    if len(raw) < 4:
        return ()
    length = min(struct.unpack(">H", raw[2:4])[0], _MAX_SUBTABLE)
    return _merge_ranges(_ranges_format4(_read_at(handle, absolute, max(16, length))))


@dataclass(frozen=True, slots=True)
class FaceInfo:
    index: int
    family: str
    style: str


@lru_cache(maxsize=64)
def face_infos(path: str) -> tuple[FaceInfo, ...]:
    try:
        with open(path, "rb") as handle:
            offsets = _face_offsets(handle)
            items = []
            for index, offset in enumerate(offsets):
                names = _name_fields(handle, offset)
                family = next(iter(names["family"].values()), "")
                style = next(iter(names["style"].values()), "")
                items.append(FaceInfo(index=index, family=family, style=style))
    except (OSError, struct.error, ValueError):
        return ()
    return tuple(items)


@lru_cache(maxsize=512)
def _coverage(path: str, index: int) -> FontCoverage:
    try:
        with open(path, "rb") as handle:
            offsets = _face_offsets(handle)
            if not offsets:
                raise OSError(f"没有可用字面：{path}")
            offset = offsets[min(max(0, int(index)), len(offsets) - 1)]
            return FontCoverage(_cmap_ranges(handle, offset))
    except (OSError, struct.error, ValueError):
        return FontCoverage(())


def coverage(face: FontFace) -> FontCoverage:
    return _coverage(face.path, face.index)


# --------------------------------------------------------------------------- 字体目录


@lru_cache(maxsize=1)
def font_dirs() -> tuple[Path, ...]:
    """系统字体目录 + AssetsV2 的 Font* 资产目录（macOS 把很多字体塞在 hash 目录里）。"""
    dirs = [path for path in FONT_SEARCH_DIRS if path.is_dir()]
    assets = Path("/System/Library/AssetsV2")
    if assets.is_dir():
        try:
            dirs.extend(
                sorted(
                    path
                    for path in assets.glob("com_apple_MobileAsset_Font*/*/AssetData")
                    if path.is_dir()
                )
            )
        except OSError:
            pass
    return tuple(dirs)


@lru_cache(maxsize=256)
def find_font_file(files: tuple[str, ...]) -> str | None:
    """按 `files` 的先后顺序找第一个存在的文件（名字优先，不是目录优先）。

    目录优先会让 `("Arial Unicode.ttf", "Apple Symbols.ttf")` 永远拿到
    `/System/Library/Fonts/Apple Symbols.ttf`——它在第一个目录里，符号覆盖却远不如前者。
    """
    folders = font_dirs()
    for name in files:
        for folder in folders:
            candidate = folder / name
            if candidate.is_file():
                return str(candidate)
    return None


FONT_FAMILIES: tuple[FontFamily, ...] = (
    # ---- 内置中文字体（缺的符号由 symbol 兜底；日文异体字由 hiragino-jp 兜底）
    FontFamily(
        key="pingfang",
        label="苹方",
        hint="macOS 中文黑体，笔画干净；组标最通用的选择",
        files=("PingFang.ttc",),
        faces={
            "regular": ("PingFang SC", "Regular"),
            "medium": ("PingFang SC", "Medium"),
            "bold": ("PingFang SC", "Semibold"),
        },
        css_family="PingFang SC",
        script_tags=("zh-Hans", "zh-Hant", "ja"),
        fallback_keys=("pingfang", "hiragino-jp", "symbol"),
    ),
    FontFamily(
        key="lantinghei",
        label="兰亭黑",
        hint="方正兰亭黑风格，粗重有力，电影/番剧组标常用",
        files=("Lantinghei.ttc",),
        faces={
            "regular": ("Lantinghei SC", "Demibold"),
            "medium": ("Lantinghei SC", "Demibold"),
            "bold": ("Lantinghei SC", "Heavy"),
        },
        css_family="Lantinghei SC",
        script_tags=("zh-Hans",),
        fallback_keys=("pingfang", "hiragino-jp", "symbol"),
    ),
    FontFamily(
        key="hiragino",
        label="冬青黑",
        hint="Hiragino Sans GB，日系排版感强，W6 适合硬字幕",
        files=("Hiragino Sans GB.ttc",),
        faces={
            "regular": ("Hiragino Sans GB", "W3"),
            "medium": ("Hiragino Sans GB", "W6"),
            "bold": ("Hiragino Sans GB", "W6"),
        },
        css_family="Hiragino Sans GB",
        script_tags=("zh-Hans", "ja"),
        fallback_keys=("pingfang", "hiragino-jp", "symbol"),
    ),
    FontFamily(
        key="heiti",
        label="华文黑体",
        hint="经典 STHeiti，字形偏方，老番组标常见",
        files=("STHeiti Medium.ttc", "STHEITI.ttf"),
        faces={
            "regular": ("Heiti SC", "Medium"),
            "medium": ("Heiti SC", "Medium"),
            "bold": ("Heiti SC", "Medium"),
        },
        css_family="Heiti SC",
        script_tags=("zh-Hans",),
        fallback_keys=("pingfang", "hiragino-jp", "symbol"),
    ),
    FontFamily(
        key="yuanti",
        label="圆体",
        hint="圆润字形，适合轻喜剧、恋爱番",
        files=("Yuanti.ttc",),
        faces={
            "regular": ("Yuanti SC", "Regular"),
            "medium": ("Yuanti SC", "Regular"),
            "bold": ("Yuanti SC", "Bold"),
        },
        css_family="Yuanti SC",
        script_tags=("zh-Hans",),
        fallback_keys=("pingfang", "hiragino-jp", "symbol"),
        stroke_safe=False,
    ),
    FontFamily(
        key="songti",
        label="宋体",
        hint="衬线宋体，电影、正剧、旁白字幕用得多",
        files=("Songti.ttc",),
        faces={
            "regular": ("Songti SC", "Regular"),
            "medium": ("Songti SC", "Regular"),
            "bold": ("Songti SC", "Bold"),
        },
        css_family="Songti SC",
        script_tags=("zh-Hans",),
        # 圆黑配圆体、衬线配明朝体：回退也要风格一致，不能拿黑体补宋体的字。
        fallback_keys=("hiragino-mincho", "yumincho", "pingfang", "symbol"),
    ),
    # ---- 内置日式风格字体（中文靠回退链自动补全）
    FontFamily(
        key="biz-ud",
        label="日式放送",
        hint="BIZ UDGothic，日本电视放送/字幕组常用的 UD 黑体",
        files=("BIZ_UDGothic.ttc",),
        faces={
            "regular": ("BIZ UDGothic", "Regular"),
            "medium": ("BIZ UDGothic", "Regular"),
            "bold": ("BIZ UDGothic", "Bold"),
        },
        css_family="BIZ UDGothic",
        script_tags=("ja",),
        group=GROUP_JAPANESE,
        fallback_keys=("pingfang", "hiragino", "heiti", "symbol"),
    ),
    FontFamily(
        key="tsukushi-maru",
        label="筑紫丸黑",
        hint="Tsukushi B Round Gothic，圆黑字形，日式轻快风格",
        files=("TsukushiBMaruGothic.ttc",),
        faces={
            "regular": ("Tsukushi B Round Gothic", "Regular"),
            "medium": ("Tsukushi B Round Gothic", "Bold"),
            "bold": ("Tsukushi B Round Gothic", "Bold"),
        },
        css_family="Tsukushi B Round Gothic",
        script_tags=("ja",),
        group=GROUP_JAPANESE,
        fallback_keys=("yuanti", "pingfang", "symbol"),
    ),
    # ---- 日文衬线 / 黑体（部分 macOS 没装；装了就有更地道的日文排版）
    FontFamily(
        key="hiragino-jp",
        label="日文冬青黑",
        hint="Hiragino Sans，日文原文行最地道的无衬线选择",
        files=("Hiragino Sans.ttc", "ヒラギノ角ゴシック W3.ttc", "ヒラギノ角ゴシック W6.ttc"),
        faces={
            "regular": ("Hiragino Sans", "W3"),
            "medium": ("Hiragino Sans", "W6"),
            "bold": ("Hiragino Sans", "W6"),
        },
        css_family="Hiragino Sans",
        script_tags=("ja",),
        group=GROUP_JAPANESE,
        fallback_keys=("pingfang", "biz-ud", "symbol"),
    ),
    FontFamily(
        key="hiragino-mincho",
        label="日文明朝",
        hint="Hiragino Mincho ProN，日文衬线，配宋体主行最统一",
        files=(
            "Hiragino Mincho ProN.ttc",
            "ヒラギノ明朝 ProN.ttc",
            "ヒラギノ明朝 ProN W3.otf",
        ),
        faces={
            "regular": ("Hiragino Mincho ProN", "W3"),
            "medium": ("Hiragino Mincho ProN", "W6"),
            "bold": ("Hiragino Mincho ProN", "W6"),
        },
        css_family="Hiragino Mincho ProN",
        script_tags=("ja",),
        group=GROUP_JAPANESE,
        fallback_keys=("yumincho", "songti", "symbol"),
    ),
    FontFamily(
        key="yumincho",
        label="游明朝",
        hint="YuMincho，日文衬线（Hiragino Mincho 不可用时的同类替代）",
        files=("YuMincho.ttc",),
        faces={
            "regular": ("YuMincho", "Regular"),
            "medium": ("YuMincho", "Medium"),
            "bold": ("YuMincho", "Bold"),
        },
        css_family="YuMincho",
        script_tags=("ja",),
        group=GROUP_JAPANESE,
        fallback_keys=("hiragino-mincho", "songti", "symbol"),
    ),
    # ---- 全字符兜底：♪ ♡ 〜 与极端码位。不进下拉（`selectable=False`）。
    FontFamily(
        key="symbol",
        label="全字符兜底",
        hint="Arial Unicode / Apple Symbols，专门补 ♪ ♡ 〜 这类中日字体互相缺的符号",
        files=("Arial Unicode.ttf", "Arial Unicode MS.ttf", "Apple Symbols.ttf", "LastResort.otf"),
        faces={
            "regular": ("Arial Unicode MS", "Regular"),
            "medium": ("Arial Unicode MS", "Regular"),
            "bold": ("Arial Unicode MS", "Regular"),
        },
        css_family="Arial Unicode MS",
        script_tags=("symbol",),
        fallback_keys=(),
        group=GROUP_USER,
        selectable=False,
    ),
)

_BUILTIN_BY_KEY = {family.key: family for family in FONT_FAMILIES}

# 日式风格字体没有粗体面时用常规面顶：BIZ UDGothic 有 Bold，但 Arial Unicode 没有。
_WEIGHT_HINTS = {
    "regular": ("regular", "book", "normal", "roman", "text", "w3", "r"),
    "medium": ("medium", "demibold", "semibold", "w6", "demilight"),
    "bold": ("bold", "heavy", "black", "w7", "w8", "w9"),
}


def _pick_weight_style(styles: Sequence[str], weight: str) -> str | None:
    """在一组 style 名里挑最接近 `weight` 的那个（用户字体的多文件字重靠它归并）。"""
    hints = _WEIGHT_HINTS.get(weight, ())
    lowered = [(style, style.lower()) for style in styles]
    for hint in hints:
        for style, low in lowered:
            if hint in low:
                return style
    return None


@lru_cache(maxsize=1)
def _user_families() -> tuple[FontFamily, ...]:
    """扫描用户自己装的字体（`~/Library/Fonts`、`/Library/Fonts`），按 family 名去重。"""
    grouped: dict[str, dict[str, str]] = {}  # family -> {style: file name}
    for folder in USER_FONT_DIRS:
        if not folder.is_dir():
            continue
        try:
            candidates = sorted(
                path for path in folder.iterdir() if path.suffix.lower() in (".ttf", ".otf", ".ttc")
            )
        except OSError:
            continue
        for path in candidates:
            # `~/Library/Fonts` 里常有指向系统字体的软链接（例如 Arial Unicode），
            # 那不算「用户自带字体」，否则下拉里会出现一条和内置兜底重复的条目。
            try:
                if str(path.resolve()).startswith("/System/"):
                    continue
            except OSError:
                continue
            for info in face_infos(str(path)):
                if not info.family:
                    continue
                grouped.setdefault(info.family, {}).setdefault(info.style or "Regular", path.name)
    families: list[FontFamily] = []
    for family_name in sorted(grouped):
        styles = grouped[family_name]
        faces: dict[str, tuple[str, str]] = {}
        weight_files: dict[str, str] = {}
        for weight in WEIGHT_ORDER:
            style = _pick_weight_style(sorted(styles), weight)
            if style is None:
                if weight != "regular":
                    continue
                style = sorted(styles)[0]
            faces[weight] = (family_name, style)
            weight_files[weight] = styles[style]
        if not faces:
            continue
        files = tuple(dict.fromkeys(weight_files.values()))
        families.append(
            FontFamily(
                key=f"user:{family_name}",
                label=family_name,
                hint="本机已安装字体（缺字仍会自动以中日字体 + 符号兜底补全）",
                files=files,
                faces=faces,
                css_family=family_name,
                script_tags=("user",),
                fallback_keys=("pingfang", "hiragino-jp", "symbol"),
                group=GROUP_USER,
                source="user",
                weight_files=weight_files,
            )
        )
    return tuple(families)


def user_families() -> tuple[FontFamily, ...]:
    return _user_families()


def all_families() -> tuple[FontFamily, ...]:
    return FONT_FAMILIES + user_families()


@lru_cache(maxsize=1)
def _family_map() -> dict[str, FontFamily]:
    return {family.key: family for family in all_families()}


def family_for(key: str) -> FontFamily | None:
    text = str(key or "").strip()
    if not text:
        return None
    return _family_map().get(text)


def has_family(key: str) -> bool:
    return family_for(key) is not None


def _match_index(infos: Sequence[FaceInfo], family: str, style: str) -> int | None:
    for info in infos:
        if info.family == family and info.style == style:
            return info.index
    for info in infos:
        if info.family == family and info.style.lower() == str(style).lower():
            return info.index
    for info in infos:
        if info.family == family:
            return info.index
    return None


@lru_cache(maxsize=256)
def family_faces(key: str) -> tuple[FontFace, ...]:
    """这款字体在本机实际可用的字重面（不可用返回空元组）。"""
    family = family_for(key)
    if family is None:
        return ()
    faces: list[FontFace] = []
    for weight in WEIGHT_ORDER:
        where = family.weight_files or {}
        names = (where[weight],) if where.get(weight) else family.files
        path = find_font_file(names)
        if not path:
            continue
        infos = face_infos(path)
        if not infos:
            continue
        spec = family.faces.get(weight) or family.faces.get("regular")
        if spec is None:
            continue
        index = _match_index(infos, spec[0], spec[1])
        if index is None:
            continue
        faces.append(
            FontFace(
                key=key,
                path=path,
                index=index,
                family=infos[index].family,
                style=infos[index].style,
                weight=weight,
            )
        )
    return tuple(faces)


def available(key: str) -> bool:
    return bool(family_faces(str(key or "").strip()))


def face_for(key: str, weight: str = "regular") -> FontFace | None:
    faces = family_faces(str(key or "").strip())
    if not faces:
        return None
    wanted = weight if weight in WEIGHT_ORDER else "regular"
    for face in faces:
        if face.weight == wanted:
            return face
    for fallback in ("regular", "medium", "bold"):
        for face in faces:
            if face.weight == fallback:
                return face
    return faces[0]


def resolve_face(key: str, weight: str = "regular") -> FontFace:
    """取一款字体的一个字重；不可用时抛可读错误（供校验路径用）。"""
    face = face_for(key, weight)
    if face is not None:
        return face
    family = family_for(key)
    if family is None:
        raise FontError(f"未知道字幕字体：{key}")
    tried = " / ".join(name for fam in FONT_FAMILIES for name in fam.files)
    raise FontError(
        f"找不到可用的中文字体（已尝试 {tried}）。烧录硬字幕需要系统字体；"
        "可改用「软字幕封装」，或在预览里换一个字体。"
    )


@lru_cache(maxsize=512)
def chain_for(key: str, weight: str = "regular") -> tuple[FontFace, ...]:
    """`主字体 → 风格匹配回退 → 全字符兜底` 的逐字回退链。"""
    family = family_for(key)
    order: list[str] = [str(key or "").strip()]
    if family is not None:
        order.extend(family.fallback_keys)
    order.append("symbol")
    faces: list[FontFace] = []
    for candidate in order:
        if not candidate:
            continue
        face = face_for(candidate, weight)
        if face is not None and face not in faces:
            faces.append(face)
    return tuple(faces)


# --------------------------------------------------------------------------- 逐字回退


@lru_cache(maxsize=8192)
def _face_for_char(char: str, chain: tuple[FontFace, ...]) -> FontFace:
    codepoint = ord(char)
    for face in chain:
        if codepoint in coverage(face):
            return face
    # 谁都缺：交给最后一档（最宽的兜底字体）画，至少风格统一，`audit_glyph_coverage` 会点名。
    return chain[-1]


def segment_runs(text: str, chain: Sequence[FontFace]) -> list[tuple[FontFace, str]]:
    """把一段文本切成 `(字体, 连续文本)` 的 Run 列表（同字体相邻字符合并）。

    空白字符跟随前一个 Run：让它去挑字体只会把 `ABC 中文` 这种正常文本切碎，
    而空白的字形宽度各字体差别可以忽略（折行时仍按真实宽度累计）。
    """
    text = str(text or "")
    if not text:
        return []
    if not chain:
        raise FontError("没有可用字体：无法排版字幕（烧录硬字幕需要系统字体）")
    chain = tuple(chain)
    runs: list[list] = []
    for char in text:
        if runs and char.isspace():
            face = runs[-1][0]
        else:
            face = _face_for_char(char, chain)
        if runs and runs[-1][0] == face:
            runs[-1][1] += char
        else:
            runs.append([face, char])
    return [(face, chunk) for face, chunk in runs]


def load_font(face: FontFace, size: int):
    """按 (文件, TTC 面, 字号) 取 Pillow 字体对象（带缓存；Pillow 只在这里导入）。"""
    return _load_cached(face.path, int(face.index), max(4, int(size)))


@lru_cache(maxsize=512)
def _load_cached(path: str, index: int, size: int):
    from PIL import ImageFont

    try:
        return ImageFont.truetype(path, size=size, index=index)
    except OSError:
        try:
            return ImageFont.truetype(path, size=size)
        except OSError as exc:
            raise FontError(f"字体文件无法加载：{path}（{exc}）") from exc


# --------------------------------------------------------------------------- 折行


class _RunMeasurer:
    """把「字体链 + 字号」适配成 `wrap_line` 需要的 `getlength(str)`。

    宽度按**同字体连续段**累计（保留段内 kerning），不是逐字相加——逐字相加会让
    拉丁词比真实宽度略窄，折出来的行到绘制时轻微溢出画框。
    """

    __slots__ = ("_chain", "_size")

    def __init__(self, chain: Sequence[FontFace], size: int) -> None:
        self._chain = tuple(chain)
        self._size = max(4, int(size))

    def getlength(self, text: str) -> float:
        text = str(text or "")
        if not text:
            return 0.0
        total = 0.0
        position = 0
        length = len(text)
        while position < length:
            face = _face_for_char(text[position], self._chain)
            end = position + 1
            while end < length and _face_for_char(text[end], self._chain) == face:
                end += 1
            total += float(load_font(face, self._size).getlength(text[position:end]))
            position = end
        return total


def wrap_line(text: str, measure, max_width: float) -> list[str]:
    """按字符宽度折行；优先在空格/标点处断，找不到就硬断。

    **行首不留空白**（2026-11-27 修复）：译文里的「换气停顿」是双全角空格
    `\\u3000\\u3000`，而 `\\u3000` 本身也在断点集合里。折行点正好落在两个全角空格
    之间时，下一行的 `current` 会以空格开头；只 `rstrip()` 是去不掉行首空格的，
    于是第二行比第一行缩进两个全角（观众看到的是「上一行顶格、下一行缩进」的歪斜）。
    这里对每一行统一 `lstrip(" \\u3000")`：行首空白在字幕里没有任何语义。

    注意：只去**行首**空白。行内的双全角空格必须原样保留——它是用户要的视觉间隔，
    压成一个半角就等于「点了没效果」（`tests/test_subtitle_spacing.py` 守着）。

    `measure` 只要有 `getlength(str) -> float`（真字体、`_RunMeasurer`、测试里的假字体都行）。
    """
    text = str(text or "").strip()
    if not text:
        return []
    if measure.getlength(text) <= max_width:
        return [text]
    lines: list[str] = []
    current = ""
    break_chars = set("，。、！？；：,.!?;: 　）】」』")
    for char in text:
        candidate = current + char
        if current and measure.getlength(candidate) > max_width:
            # 回退到最近的空格/标点，避免把句子切得太碎
            cut = -1
            for idx in range(len(current) - 1, max(0, len(current) - 8) - 1, -1):
                if current[idx] in break_chars:
                    cut = idx + 1
                    break
            if cut > 0:
                head = current[:cut].rstrip()
                if head:
                    lines.append(head)
                current = current[cut:].lstrip() + char
            else:
                head = current.rstrip()
                if head:
                    lines.append(head)
                current = char
        else:
            current = candidate
    if current:
        tail = current.rstrip()
        if tail:
            lines.append(tail)
    # 折行点落在空白上时，下一行可能以空串开头后又被后续字符填满 —— 统一收掉行首空白。
    return [line.lstrip(" \u3000") for line in lines if line.lstrip(" \u3000")]


def wrap_runs(text: str, chain: Sequence[FontFace], size: int, max_width: float) -> list[list[tuple[FontFace, str]]]:
    """折行并按行切成 Run（先按宽度折字符串，再把每行重新切 Run）。"""
    lines = wrap_line(text, _RunMeasurer(chain, size), max_width)
    return [segment_runs(line, chain) for line in lines]


def layout_paragraphs(
    text: str,
    chain: Sequence[FontFace],
    size: int,
    max_width: float,
) -> list[list[tuple[FontFace, str]]]:
    """多行文本按段落折行，返回每行的 Run 列表。"""
    lines: list[list[tuple[FontFace, str]]] = []
    for paragraph in str(text or "").split("\n"):
        lines.extend(wrap_runs(paragraph, chain, size, max_width))
    return lines


def _append_ellipsis(runs: list[tuple[FontFace, str]]) -> list[tuple[FontFace, str]]:
    if not runs:
        return runs
    out = list(runs)
    face, chunk = out[-1]
    trimmed = chunk.rstrip("，。、")
    out[-1] = (face, (trimmed or chunk) + "…")
    return out


def fit_text(
    text: str,
    chain: Sequence[FontFace],
    *,
    base_size: int,
    max_width: float,
    max_lines: int = 1,
    floor_ratio: float = 0.62,
) -> tuple[int, list[list[tuple[FontFace, str]]]]:
    """从基准字号往下试，直到折行数不超过 `max_lines`；返回 `(最终字号, 每行 Run)`。"""
    base_size = max(4, int(base_size))
    floor = max(12, int(base_size * floor_ratio))
    last: tuple[int, list[list[tuple[FontFace, str]]]] | None = None
    size = base_size
    while size >= floor:
        lines = layout_paragraphs(text, chain, size, max_width)
        if len(lines) <= max_lines:
            return size, lines
        last = (size, lines)
        size -= 1
    if last is None:
        last = (floor, layout_paragraphs(text, chain, floor, max_width))
    size, lines = last
    if len(lines) > max_lines:
        lines = lines[:max_lines]
        lines[-1] = _append_ellipsis(lines[-1])
    return size, lines


# --------------------------------------------------------------------------- 绘制


@dataclass(frozen=True, slots=True)
class Row:
    """一行要画的字：Run 列表 + 本行字号 + 填充色 + 描边宽度。"""

    runs: tuple[tuple[FontFace, str], ...]
    size: int
    fill: tuple[int, int, int, int]
    outline: int = 0


def draw_rows(
    *,
    out_w: int,
    block_h: int,
    rows: Sequence[Row],
    line_gap: int = 0,
    shadow_px: int = 0,
    shadow_blur: int = 0,
    shadow_fill: tuple[int, int, int, int] = (0, 0, 0, 150),
    stroke_fill: tuple[int, int, int, int] = (0, 0, 0, 245),
    glow_spread: int = 0,
    glow_blur: int = 0,
    glow_fill: tuple[int, int, int, int] = (204, 34, 200, 235),
):
    """把若干行画成 `out_w × block_h` 的透明图层（整行统一基线 + 两遍绘制）。"""
    from PIL import Image, ImageDraw, ImageFilter

    width = max(2, int(out_w))
    height = max(2, int(block_h))
    layer = Image.new("RGBA", (width, height), (0, 0, 0, 0))

    prepared: list[tuple[Row, list[tuple[object, str]], int, int, float]] = []
    for row in rows:
        items: list[tuple[object, str]] = []
        for face, chunk in row.runs:
            if not chunk:
                continue
            items.append((load_font(face, row.size), chunk))
        if not items:
            continue
        ascent = 0
        descent = 0
        for font, _chunk in items:
            font_ascent, font_descent = font.getmetrics()
            ascent = max(ascent, int(font_ascent))
            descent = max(descent, int(font_descent))
        line_width = sum(float(font.getlength(chunk)) for font, chunk in items)
        prepared.append((row, items, ascent, descent, line_width))
    if not prepared:
        return layer

    total_h = sum(ascent + descent for _row, _items, ascent, descent, _w in prepared)
    total_h += max(0, line_gap) * max(0, len(prepared) - 1)
    cursor = (height - total_h) / 2.0
    placed: list[tuple[Row, list[tuple[object, str]], float, float]] = []
    for row, items, ascent, _descent, line_width in prepared:
        baseline = cursor + ascent
        placed.append((row, items, baseline, line_width))
        cursor += ascent + _descent + line_gap

    if glow_spread > 0 or glow_blur > 0:
        glow_layer = Image.new("RGBA", (width, height), (0, 0, 0, 0))
        glow_draw = ImageDraw.Draw(glow_layer)
        for row, items, baseline, line_width in placed:
            if glow_spread > 0 and _row_uses_unsafe_stroke(row):
                _paint_alpha_stroke(glow_layer, items, width, height, baseline, line_width, glow_spread, glow_fill)
            else:
                _paint_row(glow_draw, items, width, baseline, line_width, glow_fill, glow_spread, glow_fill)
        if glow_blur > 0:
            glow_layer = glow_layer.filter(ImageFilter.GaussianBlur(glow_blur))
        layer.alpha_composite(glow_layer)

    if shadow_px > 0:
        shadow = Image.new("RGBA", (width, height), (0, 0, 0, 0))
        shadow_draw = ImageDraw.Draw(shadow)
        for _row, items, baseline, line_width in placed:
            _paint_row(shadow_draw, items, width, baseline + shadow_px, line_width, shadow_fill, 0, stroke_fill)
        if shadow_blur > 0:
            shadow = shadow.filter(ImageFilter.GaussianBlur(shadow_blur))
        layer.alpha_composite(shadow)

    draw = ImageDraw.Draw(layer)
    # 第一遍：所有 Run 的外描边；第二遍：所有 Run 的正文填充。
    # 分两遍是为了让前一字的填充不被后一字的粗描边吃掉（单遍逐 Run 绘制会留缺口）。
    for row, items, baseline, line_width in placed:
        if row.outline > 0:
            if _row_uses_unsafe_stroke(row):
                _paint_alpha_stroke(layer, items, width, height, baseline, line_width, row.outline, stroke_fill)
            else:
                _paint_row(draw, items, width, baseline, line_width, stroke_fill, row.outline, stroke_fill)
    for row, items, baseline, line_width in placed:
        _paint_row(draw, items, width, baseline, line_width, row.fill, 0, stroke_fill)
    return layer


def _row_uses_unsafe_stroke(row: Row) -> bool:
    for face, _chunk in row.runs:
        family = family_for(face.key)
        if family is not None and not family.stroke_safe:
            return True
    return False


def _paint_alpha_stroke(
    layer,
    items: Sequence[tuple[object, str]],
    out_w: int,
    out_h: int,
    baseline: float,
    line_width: float,
    radius: int,
    stroke_fill: tuple[int, int, int, int],
) -> None:
    """用纯 Pillow 圆形 Alpha 膨胀代替 FreeType stroke_width，规避 AAT 复合轮廓破损。"""
    import math
    from PIL import Image, ImageChops, ImageDraw, ImageFilter

    if radius <= 0:
        return
    mask = Image.new("L", (out_w, out_h), 0)
    mask_draw = ImageDraw.Draw(mask)
    x = (out_w - line_width) / 2.0
    for font, chunk in items:
        mask_draw.text((x, baseline), chunk, font=font, fill=255, anchor="ls", stroke_width=0)
        x += float(font.getlength(chunk))
    bbox = mask.getbbox()
    if bbox is None:
        return

    r = float(radius)
    r_int = int(math.ceil(r))
    pad = r_int + 3
    x0 = max(0, bbox[0] - pad)
    y0 = max(0, bbox[1] - pad)
    x1 = min(out_w, bbox[2] + pad)
    y1 = min(out_h, bbox[3] + pad)
    sub = mask.crop((x0, y0, x1, y1))

    dilated = sub.copy()
    r2 = r * r
    step = 1 if r_int <= 12 else 2
    for dy in range(-r_int, r_int + 1, step):
        dy2 = dy * dy
        for dx in range(-r_int, r_int + 1, step):
            if (dx == 0 and dy == 0) or dx * dx + dy2 > r2:
                continue
            shifted = Image.new("L", sub.size, 0)
            shifted.paste(sub, (dx, dy))
            dilated = ImageChops.lighter(dilated, shifted)

    dilated = dilated.filter(ImageFilter.GaussianBlur(0.6))
    sa = stroke_fill[3]
    dilated = dilated.point(lambda p, a=sa: (min(255, int(round(p * 1.15))) * a) // 255)
    colored = Image.new("RGBA", sub.size, (stroke_fill[0], stroke_fill[1], stroke_fill[2], 0))
    colored.putalpha(dilated)
    layer.alpha_composite(colored, dest=(x0, y0))


def _paint_row(
    draw,
    items: Sequence[tuple[object, str]],
    out_w: int,
    baseline: float,
    line_width: float,
    fill: tuple[int, int, int, int],
    outline: int,
    stroke_fill: tuple[int, int, int, int],
) -> None:
    x = (out_w - line_width) / 2.0
    for font, chunk in items:
        draw.text(
            (x, baseline),
            chunk,
            font=font,
            fill=fill,
            anchor="ls",
            stroke_width=max(0, int(outline)),
            stroke_fill=stroke_fill,
        )
        x += float(font.getlength(chunk))


# --------------------------------------------------------------------------- 覆盖审计


@dataclass(frozen=True, slots=True)
class GlyphAuditResult:
    """一款字体 + 它的回退链，对一组文本的逐字覆盖结论。"""

    font_key: str
    weight: str
    total: int
    primary: int
    fallback: int
    missing: int
    fallback_sources: tuple[tuple[str, int], ...] = ()
    missing_chars: str = ""

    @property
    def coverage_ratio(self) -> float:
        return 1.0 if self.total <= 0 else (self.total - self.missing) / self.total

    def to_dict(self) -> dict:
        return {
            "font_key": self.font_key,
            "weight": self.weight,
            "total": self.total,
            "primary": self.primary,
            "fallback": self.fallback,
            "missing": self.missing,
            "coverage_ratio": round(self.coverage_ratio, 4),
            "fallback_sources": [{"label": label, "count": count} for label, count in self.fallback_sources],
            "missing_chars": self.missing_chars,
        }


def audit_glyph_coverage(
    texts: Iterable[str],
    font_key: str,
    weight: str = "regular",
) -> GlyphAuditResult:
    """统计一组文本的逐字覆盖：主字体命中多少、回退多少、最终还缺多少（0 才是合格）。"""
    chain = chain_for(font_key, weight)
    if not chain:
        raise FontError(f"字体不可用：{font_key}")
    primary = chain[0]
    unique: list[str] = []
    seen: set[str] = set()
    for text in texts:
        for char in str(text or ""):
            if char in seen or char in ("\n", "\r", "\t"):
                continue
            if ord(char) < 0x20:
                continue
            seen.add(char)
            unique.append(char)
    primary_hits = 0
    fallback_hits: dict[str, int] = {}
    missing: list[str] = []
    for char in unique:
        codepoint = ord(char)
        if codepoint in coverage(primary):
            primary_hits += 1
            continue
        face = next((item for item in chain[1:] if codepoint in coverage(item)), None)
        if face is None:
            missing.append(char)
            continue
        label = face.family or face.key
        fallback_hits[label] = fallback_hits.get(label, 0) + 1
    return GlyphAuditResult(
        font_key=str(font_key),
        weight=str(weight),
        total=len(unique),
        primary=primary_hits,
        fallback=sum(fallback_hits.values()),
        missing=len(missing),
        fallback_sources=tuple(sorted(fallback_hits.items(), key=lambda item: (-item[1], item[0]))),
        missing_chars="".join(missing),
    )


def missing_from_primary(texts: Iterable[str], font_key: str, weight: str = "regular") -> str:
    """只校验**主字体自己**能不能画全（不含回退链）。

    硬字幕烧录有逐字回退，缺字不是问题；但导出给外部播放器的 ASS 没有回退，
    所以那条路要看这个函数的结果决定要不要换字体。
    """
    face = face_for(font_key, weight)
    if face is None:
        raise FontError(f"字体不可用：{font_key}")
    cov = coverage(face)
    seen: set[str] = set()
    missing: list[str] = []
    for text in texts:
        for char in str(text or ""):
            if char in seen or char.isspace() or ord(char) < 0x20:
                continue
            seen.add(char)
            if ord(char) not in cov:
                missing.append(char)
    return "".join(missing)


# --------------------------------------------------------------------------- 对外描述


def _dedupe(names: Iterable[str]) -> list[str]:
    out: list[str] = []
    for name in names:
        if name and name not in out:
            out.append(name)
    return out


def css_stack(key: str) -> str:
    """与后端回退链完全一致的 CSS 字体栈（前端监看靠它做到 1:1）。"""
    family = family_for(key)
    names: list[str] = []
    if family is not None:
        names.append(family.css_family)
        for fallback_key in family.fallback_keys:
            other = family_for(fallback_key)
            if other is not None:
                names.append(other.css_family)
    if not names:
        names.append("PingFang SC")
    quoted = [f'"{name}"' for name in _dedupe(names)]
    quoted.append("sans-serif")
    return ", ".join(quoted)


def css_family(key: str) -> str:
    family = family_for(key)
    return family.css_family if family is not None else "PingFang SC"


def ass_font_name(key: str) -> str:
    family = family_for(key)
    if family is None:
        return "PingFang SC"
    return family.ass_name or family.css_family


def coverage_label(key: str) -> str:
    family = family_for(key)
    if family is None:
        return "未知字体"
    if family.source == "user":
        return "本机字体"
    tags = set(family.script_tags)
    if "zh-Hans" in tags and "ja" in tags:
        return "中日全覆盖"
    if "ja" in tags:
        return "日语风格 · 中文自动补全"
    if "symbol" in tags:
        return "符号兜底"
    return "中文覆盖"


def fallback_label(key: str) -> str:
    family = family_for(key)
    if family is None:
        return ""
    labels = []
    for fallback_key in family.fallback_keys:
        other = family_for(fallback_key)
        if other is not None and other.key != family.key:
            labels.append(other.label)
    if not labels:
        return ""
    return "缺字自动补全：" + " → ".join(_dedupe(labels))


def secondary_key(primary_key: str, requested: str = "auto") -> str:
    """双语副行（日文原文）该用哪款字体。

    `auto` 的语义是「配一款风格一致、且中文缺字不影响副行的日文字体」：
    圆体配圆黑、宋体配明朝、其余配日文黑体。
    """
    wanted = str(requested or "").strip()
    if wanted and wanted != "auto" and has_family(wanted):
        return wanted
    primary = str(primary_key or "").strip()
    if primary == "yuanti":
        preferences = ("tsukushi-maru", "hiragino-jp", "biz-ud", "pingfang")
    elif primary == "songti":
        preferences = ("hiragino-mincho", "yumincho", "biz-ud", "pingfang")
    elif primary in ("hiragino-mincho", "yumincho"):
        preferences = (primary, "biz-ud", "hiragino-jp", "pingfang")
    elif primary in ("biz-ud", "tsukushi-maru", "hiragino-jp"):
        preferences = (primary, "pingfang")
    else:
        preferences = ("hiragino-jp", "biz-ud", "tsukushi-maru", "pingfang")
    for candidate in preferences:
        if available(candidate):
            return candidate
    return "pingfang"


GROUP_LABELS: dict[str, str] = {
    GROUP_FULL: "内置中日全覆盖",
    GROUP_JAPANESE: "内置日式风格（中文自动补全）",
    GROUP_USER: "本机已安装字体",
}


def secondary_pairs() -> dict[str, str]:
    """`主字体 → auto 配对到的副行字体`，给前端做「监看与成片 1:1」用。"""
    return {family.key: secondary_key(family.key, "auto") for family in all_families() if family.selectable}


def font_catalog() -> list[dict]:
    """可选的字体列表（含本机是否可用、CSS 栈、覆盖标签、分组）。"""
    items: list[dict] = []
    for family in all_families():
        if not family.selectable:
            continue
        items.append(
            {
                "key": family.key,
                "label": family.label,
                "hint": family.hint,
                "available": available(family.key),
                "group": family.group,
                "group_label": GROUP_LABELS.get(family.group, "字体"),
                "source": family.source,
                "css_stack": css_stack(family.key),
                "coverage": coverage_label(family.key),
                "fallback_label": fallback_label(family.key),
                "script_tags": list(family.script_tags),
                "weights": [{"key": key, "label": label} for key, label in WEIGHTS.items()],
            }
        )
    return items


def font_status() -> tuple[bool, str]:
    """给设置页/导出面板判断「这台机器能不能烧硬字幕」。"""
    if not pillow_available():
        return False, "当前内核缺少 Pillow，无法烧录硬字幕"
    try:
        resolve_face("pingfang", "bold")
    except FontError as exc:
        return False, str(exc)
    return True, ""
