"""已有台本解析与规则清洗（纯 Python，不 import torch / fastapi）。

「已有台本强制对齐」的第一步：把用户给的 `.txt` / `.docx` / 粘贴文本整理成
**只含台词**的干净行，并保留原始行号（异常项要能回指台本第几行）。

规则刻意保守、可解释（不做 LLM 深度清洗）：

1. **文本读取**：`.txt` 自动尝试 UTF-8（含 BOM）/ UTF-16 / CP932 / GB18030；
   `.docx` 只用标准库 `zipfile` + `xml.etree.ElementTree` 读 `word/document.xml`
   里的 `w:p` 段落，零新增依赖；
2. **剔除项**（各自可关）：
   - 括号动作指示 `（...）` / `(...)` / `【...】`：整行都是括号且不含句末标点
     （`。！？!?`）或引号时视为舞台指示整行剔除；夹在台词中间的括号只摘掉括号段
     （保留外面的台词）；括号里带句末标点 / 引号的视为**真实括号台词**保留；
   - `SE:` / `BGM:` / `※` 等音效与注释行；
   - 纯装饰分隔线（`-----` / `=====` / `♪♪♪` 等）；
   - 独立角色名行（`太郎：` / `太郎:`）；
3. **行号映射**：被剔除的行在清洗后文本里保留为空行，`split_script_lines()`
   按非空行给出 `ScriptLine(line_no, text)`，`line_no` 是原始 1 基行号。
"""

from __future__ import annotations

import re
import zipfile
import xml.etree.ElementTree as ET
from dataclasses import dataclass, field
from pathlib import Path

_W_NS = "{http://schemas.openxmlformats.org/wordprocessingml/2006/main}"

#: 依次尝试的文本编码（UTF-8 带/不带 BOM → UTF-16 → 日文 CP932 → 简中 GB18030）。
TEXT_ENCODINGS: tuple[str, ...] = (
    "utf-8-sig",
    "utf-8",
    "utf-16",
    "cp932",
    "shift_jis",
    "gb18030",
)


@dataclass(slots=True)
class ScriptLine:
    """一行清洗后的台词；`line_no` 是原始台本的 1 基行号。"""

    line_no: int
    text: str

    def to_dict(self) -> dict:
        return {"line_no": self.line_no, "text": self.text}


@dataclass(slots=True)
class ScriptCleanOptions:
    """规则清洗开关（全部默认开启，与前端三个开关一一对应）。"""

    strip_brackets: bool = True
    strip_sfx: bool = True
    strip_speakers: bool = True
    strip_separators: bool = True

    @classmethod
    def from_mapping(cls, data: dict | None) -> "ScriptCleanOptions":
        if not isinstance(data, dict):
            return cls()
        return cls(
            strip_brackets=bool(data.get("strip_brackets", True)),
            strip_sfx=bool(data.get("strip_sfx", True)),
            strip_speakers=bool(data.get("strip_speakers", True)),
            strip_separators=bool(data.get("strip_separators", True)),
        )


@dataclass
class CleanStats:
    total_lines: int = 0
    kept_lines: int = 0
    removed_lines: int = 0
    stripped_brackets: int = 0
    removed_annotations: int = 0
    removed_sfx: int = 0
    removed_separators: int = 0
    removed_speakers: int = 0

    def to_dict(self) -> dict:
        return {
            "total_lines": self.total_lines,
            "kept_lines": self.kept_lines,
            "removed_lines": self.removed_lines,
            "stripped_brackets": self.stripped_brackets,
            "removed_annotations": self.removed_annotations,
            "removed_sfx": self.removed_sfx,
            "removed_separators": self.removed_separators,
            "removed_speakers": self.removed_speakers,
        }


@dataclass
class CleanedScript:
    """清洗结果：`text` 保留空行占位，`lines` 是带原始行号的非空台词。"""

    text: str
    lines: list[ScriptLine] = field(default_factory=list)
    stats: CleanStats = field(default_factory=CleanStats)


# --------------------------------------------------------------------------- 读取


def _decode_score(text: str) -> float:
    """给候选解码结果打分：正常假名/汉字/ASCII 加分，半角片假名/私用区/控制符扣分。

    CP932 与 GB18030 都是多字节编码，把中文 GB18030 字节按 CP932 也能「成功」
    解出一堆半角片假名/私用区字符；靠得分而不是「先到先得」来选。
    """
    score = 0.0
    for ch in text:
        code = ord(ch)
        if ch in "\n\r\t" or " " <= ch <= "~":
            score += 0.5
        elif 0x3040 <= code <= 0x309F:  # 平假名
            score += 2.0
        elif 0x30A0 <= code <= 0x30FF:  # 片假名
            score += 2.0
        elif 0x4E00 <= code <= 0x9FFF:  # 汉字
            score += 1.0
        elif 0xFF61 <= code <= 0xFF9F:  # 半角片假名：错解的典型信号
            score -= 3.0
        elif 0xE000 <= code <= 0xF8FF:  # 私用区
            score -= 6.0
        elif code < 0x20 or code == 0x7F:
            score -= 6.0
        elif ch == "\uFFFD":
            score -= 8.0
        else:
            score += 0.0
    return score


def _decode_text_bytes(raw: bytes) -> str:
    """按常见编码尝试解码并挑得分最高者；全失败时退回 UTF-8 替换解码。"""
    if raw.startswith(b"\xff\xfe") or raw.startswith(b"\xfe\xff"):
        try:
            return raw.decode("utf-16")
        except UnicodeDecodeError:
            pass
    # UTF-16 无 BOM：ASCII 字符占两字节，前若干字节里会出现大量 0x00。
    sample = raw[:200]
    if len(sample) >= 4 and sample.count(0) >= len(sample) // 4:
        try:
            return raw.decode("utf-16")
        except UnicodeDecodeError:
            pass
    # UTF-8 能严格解开就优先用它（绝大多数现代台本）。
    for enc in ("utf-8-sig", "utf-8"):
        try:
            return raw.decode(enc)
        except UnicodeDecodeError:
            continue
    best_text: str | None = None
    best_score = float("-inf")
    for enc in ("cp932", "gb18030"):
        try:
            candidate = raw.decode(enc)
        except (UnicodeDecodeError, LookupError):
            continue
        score = _decode_score(candidate)
        if score > best_score:
            best_score = score
            best_text = candidate
    if best_text is not None:
        return best_text
    return raw.decode("utf-8", errors="replace")


def _read_docx_text(path: Path) -> str:
    """零依赖读取 `.docx`：`word/document.xml` 里每个 `w:p` 段落拼成一行。"""
    try:
        with zipfile.ZipFile(path) as zf:
            try:
                xml_bytes = zf.read("word/document.xml")
            except KeyError as exc:
                raise ValueError(f"docx 缺少 word/document.xml：{path.name}") from exc
    except zipfile.BadZipFile as exc:
        raise ValueError(f"docx 文件损坏或不是合法 zip：{path.name}") from exc
    root = ET.fromstring(xml_bytes)
    paragraphs: list[str] = []
    for para in root.iter(f"{_W_NS}p"):
        parts: list[str] = []
        for node in para.iter():
            tag = node.tag
            if tag == f"{_W_NS}t" and node.text:
                parts.append(node.text)
            elif tag == f"{_W_NS}tab":
                parts.append("\t")
            elif tag in {f"{_W_NS}br", f"{_W_NS}cr"}:
                parts.append("\n")
        paragraphs.append("".join(parts))
    return "\n".join(paragraphs)


def read_script_file(path: str | Path) -> str:
    """读取 `.txt` 或 `.docx` 台本原文（统一换行符为 `\\n`）。"""
    target = Path(path).expanduser()
    if not target.is_file():
        raise FileNotFoundError(f"台本文件不存在：{target}")
    suffix = target.suffix.lower()
    if suffix == ".docx":
        raw = _read_docx_text(target)
    elif suffix == ".txt" or suffix == "":
        raw = _decode_text_bytes(target.read_bytes())
    else:
        raise ValueError(f"不支持的台本格式：{suffix or '(无扩展名)'}（仅支持 .txt / .docx）")
    return raw.replace("\r\n", "\n").replace("\r", "\n")


# --------------------------------------------------------------------------- 清洗

# 括号段：全角圆括号 / 半角圆括号 / 方头括号。不做嵌套匹配（台本里极少嵌套）。
_BRACKET_RE = re.compile(r"（[^（）]*）|\([^()]*\)|【[^【】]*】")
_WHOLE_BRACKET_RE = re.compile(r"^(?:（[^（）]*）|\([^()]*\)|【[^【】]*】)$")
# 括号内容带这些标点/引号 → 视为真实台词而不是舞台指示。
_DIALOGUE_PUNCT_RE = re.compile(r"[。！？!?]|[「」『』]")
_SFX_PREFIX_RE = re.compile(
    r"^(?:SE|BGM|SFX|効果音|環境音|効果|音楽|ジングル|チャイム)\s*[:：]|^※",
    re.IGNORECASE,
)
# 装饰分隔线：整行只有重复符号，没有任何文字/假名/数字。
_SEPARATOR_CHARS = set(" \t\u3000-=＝―—─━═＿_~～*＊※#＃♪♫☆★◇◆○●◎■□▲△▼▽・.。,，、…‥")
_SPEAKER_RE = re.compile(
    r"^(?:[■◆●★☆▶▷▼▽・\-]\s*)?[\u3040-\u30ff\u4e00-\u9fffA-Za-z0-9_ー]{1,16}\s*[：:]$"
)
_INLINE_SPEAKER_RE = re.compile(
    r"^(?:[■◆●★☆▶▷▼▽・\-]\s*)?([\u3040-\u30ff\u4e00-\u9fffA-Za-z_ー][\u3040-\u30ff\u4e00-\u9fffA-Za-z0-9_ー]{0,15})\s*[：:](?!//)\s*(?=\S)"
)
_INLINE_SPEAKER_DENY = frozenset({"http", "https", "ftp", "mailto", "file"})


def _is_separator(line: str) -> bool:
    stripped = line.strip()
    if len(stripped) < 3:
        return False
    return all(ch in _SEPARATOR_CHARS for ch in stripped)


def _is_sfx_line(line: str) -> bool:
    stripped = line.strip()
    if not stripped:
        return False
    if _SFX_PREFIX_RE.match(stripped):
        return True
    # 整行只有音符（♪♪♪ / ♪～）或纯波浪/破折号
    return all(ch in "♪♫～~ー" for ch in stripped) and any(ch in "♪♫" for ch in stripped)


def _strip_brackets_from_line(line: str, stats: CleanStats) -> str | None:
    """摘除动作指示括号；整行都是括号指示时返回 None（整行剔除）。"""
    stripped = line.strip()
    if _WHOLE_BRACKET_RE.match(stripped):
        inner = stripped[1:-1]
        if _DIALOGUE_PUNCT_RE.search(inner):
            return stripped  # 真实括号台词：保留
        stats.removed_annotations += 1
        return None

    def repl(match: re.Match) -> str:
        inner = match.group(0)[1:-1]
        if _DIALOGUE_PUNCT_RE.search(inner):
            return match.group(0)
        stats.stripped_brackets += 1
        return ""

    cleaned = _BRACKET_RE.sub(repl, line)
    cleaned = re.sub(r"[ \t\u3000]{2,}", " ", cleaned).strip()
    return cleaned


def clean_script_text(
    raw: str,
    opts: ScriptCleanOptions | None = None,
) -> CleanedScript:
    """规则清洗台本：返回清洗后文本（被剔除行留空占位）、带行号台词与剔除统计。"""
    options = opts or ScriptCleanOptions()
    text = str(raw or "").replace("\r\n", "\n").replace("\r", "\n")
    raw_lines = text.split("\n")
    stats = CleanStats(total_lines=len(raw_lines))
    out_lines: list[str] = []
    cleaned_lines: list[ScriptLine] = []

    for index, raw_line in enumerate(raw_lines):
        line_no = index + 1
        line = raw_line.strip()
        if not line:
            out_lines.append("")
            continue
        if options.strip_separators and _is_separator(line):
            stats.removed_separators += 1
            out_lines.append("")
            continue
        if options.strip_sfx and _is_sfx_line(line):
            stats.removed_sfx += 1
            out_lines.append("")
            continue
        if options.strip_speakers and _SPEAKER_RE.match(line):
            stats.removed_speakers += 1
            out_lines.append("")
            continue
        if options.strip_speakers and not _SFX_PREFIX_RE.match(line):
            m_inline = _INLINE_SPEAKER_RE.match(line)
            if m_inline and m_inline.group(1).lower() not in _INLINE_SPEAKER_DENY:
                line = line[m_inline.end() :].strip()
                stats.removed_speakers += 1
        if options.strip_brackets:
            stripped = _strip_brackets_from_line(line, stats)
            if stripped is None:
                out_lines.append("")
                continue
            line = stripped
        line = line.strip()
        if not line:
            out_lines.append("")
            continue
        out_lines.append(line)
        cleaned_lines.append(ScriptLine(line_no=line_no, text=line))

    stats.kept_lines = len(cleaned_lines)
    stats.removed_lines = stats.total_lines - stats.kept_lines
    return CleanedScript(
        text="\n".join(out_lines),
        lines=cleaned_lines,
        stats=stats,
    )


def split_script_lines(cleaned: str | CleanedScript) -> list[ScriptLine]:
    """把清洗后的文本切成带原始行号的台词行（空行跳过）。"""
    if isinstance(cleaned, CleanedScript):
        return list(cleaned.lines)
    text = str(cleaned or "").replace("\r\n", "\n").replace("\r", "\n")
    out: list[ScriptLine] = []
    for index, raw_line in enumerate(text.split("\n")):
        line = raw_line.strip()
        if line:
            out.append(ScriptLine(line_no=index + 1, text=line))
    return out
