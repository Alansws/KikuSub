"""字幕数据结构与格式转换（**不依赖 torch**）。

这些是纯函数：`SubtitleCue`、时间解析/格式化、SRT/VTT/TXT 互转。
单独成模块是为了让服务层能在 ~1 秒内启动——只要 import 了 `core.transcribe`
就会把 torch / transformers / torchaudio 一起拉起来（实测 8.3 s），
而 API 层根本不需要模型。

`core.transcribe` 会把这些名字原样再导出，所以旧的 `from core.transcribe import
SubtitleCue` 依然有效。
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from pathlib import Path

@dataclass
class SubtitleCue:
    start: float
    end: float
    text: str
    # 置信度特征（P0-3 诊断用；只有 Qwen 的对齐路径会填，其余引擎恒为 None）。
    # 挂在这条字幕上而不是平行列表里：`_dedupe` / `_heal_broken_cues` 会重建并合并
    # 字幕对象，平行列表一旦被删条/合并就永久错位（2026-11-14 实测 89 vs 88）。
    confidence: dict | None = None
    # 稳定身份（2026-12-08）：核对台的疑难句标记按它跟随字幕，切割 / 合并 / 编辑后
    # 标记不会整体错位。规则与补号见 `core/review_flags.py`；旧的转写 / 导入路径
    # 不传这个字段，服务层在写进会话前统一补号，所以这里保持空串默认值。
    id: str = ""


ELLIPSIS_ONLY_RE = re.compile(r"^[.…。]+$")
SRT_TIME_LINE_RE = re.compile(
    r"^\s*(?P<start>\d{1,}:\d{2}:\d{2}[,.]\d{1,3})\s*-->\s*"
    r"(?P<end>\d{1,}:\d{2}:\d{2}[,.]\d{1,3})(?:\s+.*)?\s*$"
)


def parse_time_str(val: str | None) -> float | None:
    if not val:
        return None
    s = val.strip().replace(",", ".")
    if not s:
        return None
    try:
        if ":" in s:
            parts = s.split(":")
            if len(parts) == 3:
                h, m, sec = parts
                return int(h) * 3600 + int(m) * 60 + float(sec)
            if len(parts) == 2:
                m, sec = parts
                return int(m) * 60 + float(sec)
        return float(s)
    except (ValueError, TypeError):
        return None


def format_time_tag(seconds: float) -> str:
    seconds = max(0.0, float(seconds))
    h = int(seconds // 3600)
    m = int((seconds % 3600) // 60)
    s = int(seconds % 60)
    if h > 0:
        return f"{h:02d}h{m:02d}m{s:02d}s"
    return f"{m:02d}m{s:02d}s"


def format_duration(seconds: float) -> str:
    if seconds < 60:
        return f"{seconds:.2f} 秒"
    minutes = int(seconds // 60)
    secs = seconds % 60
    return f"{minutes} 分 {secs:.2f} 秒 ({seconds:.2f} 秒)"


def is_ellipsis_only(text: str) -> bool:
    compact = re.sub(r"\s+", "", text)
    return bool(compact) and bool(ELLIPSIS_ONLY_RE.fullmatch(compact))


def remove_ellipsis_only_cues(cues: list[SubtitleCue]) -> list[SubtitleCue]:
    return [cue for cue in cues if not is_ellipsis_only(cue.text)]


def join_cue_texts(parts: list[str]) -> str:
    """合并字幕时拼文本：日文/中文直接相连，两侧都是西文单词时才补一个空格。

    结构建议的 `merge` 与核对台的手工合并共用这一条规则；改拼接口径只改这里，
    否则「手工合并」和「AI 结构建议合并」会产出两种文本。
    """
    out = ""
    for raw in parts:
        text = str(raw or "").strip()
        if not text:
            continue
        if not out:
            out = text
            continue
        prev, nxt = out[-1], text[0]
        if prev.isascii() and prev.isalnum() and nxt.isascii() and nxt.isalnum():
            out += " " + text
        else:
            out += text
    return out


def parse_srt_timestamp(value: str) -> float:
    time_part, millis_part = re.split(r"[,.]", value.strip(), maxsplit=1)
    hours, minutes, seconds = (int(part) for part in time_part.split(":"))
    millis = int((millis_part + "000")[:3])
    return hours * 3600 + minutes * 60 + seconds + millis / 1000


def parse_srt_entries(srt_text: str) -> list[tuple[int | None, SubtitleCue]]:
    """解析 SRT，保留**每条前面的序号**（没有序号时为 ``None``）。

    为什么需要序号：补译（gap fill）要按「全片条号」把回复落回原槽位，不能靠顺序
    或时间轴猜——模型把两条合并成一条时，顺序对齐会错位。普通导入仍然只取文本，
    走 :func:`srt_to_cues`（它的行为与本函数拆出来之前逐字节一致）。
    """
    normalized = srt_text.lstrip("\ufeff").replace("\r\n", "\n").replace("\r", "\n")
    # 过滤纯空白行，仅保留有内容的文本行
    lines = [line.strip() for line in normalized.split("\n") if line.strip()]

    entries: list[tuple[int | None, SubtitleCue]] = []
    curr_start: float | None = None
    curr_end: float | None = None
    curr_index: int | None = None
    pending_index: int | None = None
    curr_text_lines: list[str] = []

    total_lines = len(lines)
    for i, line in enumerate(lines):
        match = SRT_TIME_LINE_RE.match(line)
        if match:
            # 遇到新的时间轴行，先把上一条字幕保存入库
            if curr_start is not None and curr_end is not None:
                text_content = "\n".join(curr_text_lines).strip()
                if text_content:
                    entries.append((curr_index, SubtitleCue(curr_start, curr_end, text_content)))
            curr_start = parse_srt_timestamp(match.group("start"))
            curr_end = parse_srt_timestamp(match.group("end"))
            curr_index = pending_index
            pending_index = None
            curr_text_lines = []
            continue

        # 核心修复：当前行是纯数字，且下一行紧接着是时间轴时，才判定为序号行跳过
        if line.isdigit() and i + 1 < total_lines and SRT_TIME_LINE_RE.match(lines[i + 1]):
            pending_index = int(line)
            continue

        # 收集真正的字幕文本
        if curr_start is not None:
            curr_text_lines.append(line)

    # 收尾保存最后一条字幕
    if curr_start is not None and curr_end is not None:
        text_content = "\n".join(curr_text_lines).strip()
        if text_content:
            entries.append((curr_index, SubtitleCue(curr_start, curr_end, text_content)))

    return entries


def srt_to_cues(srt_text: str) -> list[SubtitleCue]:
    """健壮的 SRT 解析器：精准前瞻识别序号行，彻底杜绝序号渗入字幕正文。"""
    return [cue for _index, cue in parse_srt_entries(srt_text)]


def strip_webvtt(text: str) -> str:
    """去掉 WEBVTT 头与 NOTE / STYLE / REGION 块，只留 cue 正文。

    VTT 的时间戳格式与 SRT 兼容（解析器同时认 `.` 和 `,`），所以去掉元数据后
    可以直接复用 ``srt_to_cues()``。这些块都是「块头一行 + 可选正文 + 空行」，
    遇到空行就结束跳过，不能整段吞掉后面的字幕。
    """
    body: list[str] = []
    skipping = False
    for line in text.replace("\r\n", "\n").replace("\r", "\n").split("\n"):
        stripped = line.strip()
        if stripped.upper().startswith("WEBVTT"):
            continue
        if stripped.upper().startswith(("NOTE", "STYLE", "REGION")):
            skipping = True
            continue
        if skipping:
            if not stripped:
                skipping = False
            continue
        body.append(line)
    return "\n".join(body)


def cues_from_subtitle_file(path: str | Path) -> list[SubtitleCue]:
    """读取本地 .srt / .vtt / .ass / .ssa 并解析成 cue；文件读失败会抛 ``OSError``。

    原文轨与译文轨导入共用这一个解析入口，避免两个接口的格式处理悄悄分叉。
    """
    file = Path(path)
    text = file.read_text(encoding="utf-8-sig", errors="replace")
    suffix = file.suffix.lower()
    if suffix in {".ass", ".ssa"}:
        from .ass import ass_to_cues

        return ass_to_cues(text)
    if suffix == ".vtt":
        text = strip_webvtt(text)
    return srt_to_cues(text)


def align_translation_texts(
    base_cues: list[SubtitleCue],
    incoming: list[SubtitleCue],
) -> list[str] | None:
    """把译文 cue 逐条对到原文时间轴上，返回与原文等长的文本数组。

    - 条数相同时直接按顺序对齐（机器翻译常见：只换文本，时间轴不动）。
    - 条数不同时按时间重叠匹配：导出的「仅译文」SRT 会跳过空译文，
      条数天然少于原文；按区间挂回去，空条保留空串，不丢中间位置。
    - 有任何一条挂不上、或两条译文抢同一原文时返回 ``None``（整批拒绝）。
    """
    if len(base_cues) == len(incoming):
        return [cue.text.strip() for cue in incoming]
    if not incoming:
        return None

    out = [""] * len(base_cues)
    used: set[int] = set()
    for cue in incoming:
        best = -1
        best_key: tuple[float, float] | None = None
        for index, base in enumerate(base_cues):
            if index in used:
                continue
            overlap = min(cue.end, base.end) - max(cue.start, base.start)
            if overlap <= 0:
                continue
            key = (overlap, -abs(cue.start - base.start))
            if best_key is None or key > best_key:
                best = index
                best_key = key
        if best < 0:
            # 容差兜底：外部工具导出的时间戳四舍五入可能导致零重叠，按中点 ±0.25s 吸附
            mid_in = (cue.start + cue.end) / 2.0
            best_dist = 0.25
            for index, base in enumerate(base_cues):
                if index in used:
                    continue
                mid_base = (base.start + base.end) / 2.0
                dist = abs(mid_in - mid_base)
                if dist <= best_dist:
                    best = index
                    best_dist = dist
        if best < 0:
            return None
        used.add(best)
        out[best] = cue.text.strip()
    return out


def split_bilingual_cues(
    cues: list[SubtitleCue],
    *,
    allow_multiline: bool = True,
) -> tuple[list[SubtitleCue], list[str]] | None:
    """将双语字幕拆分为「原文 cue 列表 + 等长译文文本列表」。

    支持两种常见双语排法：
    1. 同时间轴成对两条（KikuSub 官方双语 SRT：先原文一条，紧接着同起止时间的译文一条）；
    2. 单条双行（旧版或外部双语 SRT：同一条 cue 内第一行为原文，第二行及以后为译文）。

    未识别为双语（或没有任何非空译文）时返回 ``None``。
    """
    if not cues:
        return None

    # 1. 同时间轴成对两条（要求绝大多数文本是单行，避免误伤普通多行字幕）
    paired_sources: list[SubtitleCue] = []
    paired_targets: list[str] = []
    paired_count = 0
    i = 0
    n = len(cues)
    while i < n:
        cur = cues[i]
        if i + 1 < n:
            nxt = cues[i + 1]
            if (
                abs(cur.start - nxt.start) <= 0.05
                and abs(cur.end - nxt.end) <= 0.05
                and "\n" not in cur.text
                and "\n" not in nxt.text
            ):
                paired_sources.append(SubtitleCue(cur.start, cur.end, cur.text.strip()))
                paired_targets.append(nxt.text.strip())
                paired_count += 1
                i += 2
                continue
        paired_sources.append(SubtitleCue(cur.start, cur.end, cur.text.strip()))
        paired_targets.append("")
        i += 1

    if paired_count >= 1 and (
        (paired_count == 1 and n == 2)
        or paired_count >= 2
        or paired_count * 2 >= n * 0.5
    ):
        if any(t for t in paired_targets):
            return paired_sources, paired_targets

    # 2. 单条多行（第一行原文，其余行合并为译文）
    if allow_multiline:
        multiline_count = 0
        ml_sources: list[SubtitleCue] = []
        ml_targets: list[str] = []
        for cue in cues:
            lines = [line.strip() for line in str(cue.text or "").splitlines() if line.strip()]
            if len(lines) >= 2:
                multiline_count += 1
                ml_sources.append(SubtitleCue(cue.start, cue.end, lines[0]))
                ml_targets.append(" ".join(lines[1:]))
            else:
                ml_sources.append(SubtitleCue(cue.start, cue.end, lines[0] if lines else ""))
                ml_targets.append("")
        if multiline_count >= 1 and any(t for t in ml_targets):
            return ml_sources, ml_targets

    return None


def split_multiline_cues(cues: list[SubtitleCue]) -> tuple[list[SubtitleCue], int]:
    """把「一条 cue 多行」拆成「每个非空行一条」，时间轴完全相同。

    用于导入**旧版双语交付文件**：旧导出把原文/译文塞进同一条 cue（两行），
    ``srt_to_cues()`` 读回来是一段带 ``\\n`` 的文本，核对台会把它挤成一行。
    拆开后每条都是单行，与官方双语 SRT（同时间轴日/中两条）的表现一致。

    返回 ``(cues, 被拆分的条数)``；单行 cue 原样保留（含首尾空白的清理）。
    """
    out: list[SubtitleCue] = []
    exploded = 0
    for cue in cues:
        lines = [line.strip() for line in str(cue.text or "").splitlines()]
        lines = [line for line in lines if line]
        if len(lines) <= 1:
            out.append(SubtitleCue(cue.start, cue.end, lines[0] if lines else ""))
            continue
        exploded += 1
        out.extend(SubtitleCue(cue.start, cue.end, line) for line in lines)
    return out, exploded


def format_srt_timestamp(seconds: float) -> str:
    """秒 → SRT 时间戳。

    先把整段换算成毫秒再分解，避免 `59.9996` 这类值被四舍五入成
    `00:00:60,000`（旧实现只给秒 +1，没有处理分/时进位）。
    """
    total_ms = int(round(max(0.0, float(seconds)) * 1000))
    hours, rem = divmod(total_ms, 3_600_000)
    minutes, rem = divmod(rem, 60_000)
    secs, millis = divmod(rem, 1000)
    return f"{hours:02d}:{minutes:02d}:{secs:02d},{millis:03d}"


def format_vtt_timestamp(seconds: float) -> str:
    return format_srt_timestamp(seconds).replace(",", ".")


def cues_to_srt(cues: list[SubtitleCue]) -> str:
    lines: list[str] = []
    for i, cue in enumerate(cues, start=1):
        lines.append(str(i))
        lines.append(f"{format_srt_timestamp(cue.start)} --> {format_srt_timestamp(cue.end)}")
        lines.append(cue.text.strip())
        lines.append("")
    return "\n".join(lines).strip() + "\n"


def cues_to_vtt(cues: list[SubtitleCue]) -> str:
    lines = ["WEBVTT", ""]
    for cue in cues:
        lines.append(f"{format_vtt_timestamp(cue.start)} --> {format_vtt_timestamp(cue.end)}")
        lines.append(cue.text.strip())
        lines.append("")
    return "\n".join(lines).strip() + "\n"


def cues_to_txt(cues: list[SubtitleCue]) -> str:
    return "\n".join(cue.text.strip() for cue in cues if cue.text.strip()) + "\n"
