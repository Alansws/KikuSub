"""ASS / SSA 字幕导入与双语独立样式导出（无 torch / UI / FastAPI 依赖）。"""

from __future__ import annotations

import re
from typing import Iterable

from . import fonts
from .subtitles import SubtitleCue

# 字体名的准一真源在 `core/fonts.py`（2026-12 Wave 4 之前这里手抄了一份，
# 已经和 `video_export.FONT_FAMILIES` 漂移）。保留这个名字给旧调用方。
ass_font_name = fonts.ass_font_name

_HEX_RE = re.compile(r"^#?([0-9a-fA-F]{6})$")
_OVERRIDE_TAG_RE = re.compile(r"\{[^}]*\}")
_TIME_RE = re.compile(r"^\s*(\d+):(\d{1,2}):(\d{1,2})[.:](\d{1,3})\s*$")


def hex_to_ass_color(hex_rgb: str, alpha: int = 0) -> str:
    """将 `#RRGGBB` 转为 ASS BGR 颜色 `&HAABBGGRR`（alpha 0 = 不透明）。"""
    m = _HEX_RE.match(str(hex_rgb or "").strip())
    if not m:
        return f"&H{max(0, min(255, alpha)):02X}FFFFFF"
    raw = m.group(1).upper()
    rr, gg, bb = raw[0:2], raw[2:4], raw[4:6]
    return f"&H{max(0, min(255, alpha)):02X}{bb}{gg}{rr}"


def format_ass_timestamp(seconds: float) -> str:
    """秒 → ASS 时间戳 `H:MM:SS.cc`（厘秒，带正确进位）。"""
    total_cs = int(round(max(0.0, float(seconds)) * 100))
    hours, rem = divmod(total_cs, 360_000)
    minutes, rem = divmod(rem, 6_000)
    secs, cs = divmod(rem, 100)
    return f"{hours}:{minutes:02d}:{secs:02d}.{cs:02d}"


def parse_ass_timestamp(value: str) -> float | None:
    m = _TIME_RE.match(str(value or ""))
    if not m:
        return None
    hours, minutes, secs, frac = m.groups()
    scale = 1000.0 if len(frac) == 3 else (100.0 if len(frac) == 2 else 10.0)
    return int(hours) * 3600 + int(minutes) * 60 + int(secs) + int(frac) / scale


def _escape_ass_text(text: str) -> str:
    return str(text or "").strip().replace("\r\n", "\n").replace("\r", "\n").replace("\n", r"\N")


def _clean_ass_text(raw: str) -> str:
    text = _OVERRIDE_TAG_RE.sub("", str(raw or ""))
    text = text.replace(r"\N", "\n").replace(r"\n", "\n").replace(r"\h", " ")
    lines = [line.strip() for line in text.splitlines() if line.strip()]
    return "\n".join(lines)


def _style_attr(style: object | None, name: str, default):
    if style is None:
        return default
    if isinstance(style, dict):
        return style.get(name, default)
    return getattr(style, name, default)


def _primary_ass_font(font_key: str, weight: str, translations: list[str] | None, fallback: str) -> str:
    """中文主行（Default）在外部播放器里能不能被这款字体画全；不能就换中文安全字体。"""
    family = fonts.family_for(font_key)
    if family is None:
        return fallback
    if not set(family.script_tags) <= {"ja"}:
        return fallback
    texts = [text for text in (translations or []) if text]
    if not texts:
        return fallback
    try:
        missing = fonts.missing_from_primary(texts, font_key, weight)
    except fonts.FontError:
        return fallback
    if not missing:
        return fallback
    return fonts.ass_font_name("pingfang")


def cues_to_ass(
    cues: Iterable[SubtitleCue],
    *,
    translations: list[str] | None = None,
    track: str = "source",
    style: object | None = None,
    play_res: tuple[int, int] = (1920, 1080),
) -> str:
    """导出 ASS，支持单轨或双语独立主/副行样式（Default + Secondary）。

    ``style.secondary_font`` 缺省 ``auto``：按主字体风格自动配一款日文字体
    （圆体配圆黑、宋体配明朝、其余配日文黑体），也可以手动指定任意字体。
    """
    cue_list = list(cues)
    res_w = max(320, int(play_res[0] or 1920))
    res_h = max(180, int(play_res[1] or 1080))

    primary_key = str(_style_attr(style, "font", "pingfang"))
    weight = str(_style_attr(style, "weight", "bold"))
    font = ass_font_name(primary_key)
    if track == "both":
        # 外部播放器（尤其老 libass）没有逐字回退：中文主行挑了日语特化字体
        # （BIZ UDGothic / 筑紫丸黑）时，Default 会被画成一排方框。这里按实际译文
        # 的覆盖审计决定要不要换成中文安全字体——宁可字体不如意，不能出乱码。
        font = _primary_ass_font(primary_key, weight, translations, font)
    bold_flag = -1 if weight in ("bold", "medium") else 0
    size_mult = float(_style_attr(style, "size", 1.0))
    outline_mult = float(_style_attr(style, "outline", 1.0))
    shadow_on = bool(_style_attr(style, "shadow", True))
    position = str(_style_attr(style, "position", "bottom"))
    margin_pct = float(_style_attr(style, "margin", 4.5))
    fill_hex = str(_style_attr(style, "fill", "#FFFFFF"))
    outline_hex = str(_style_attr(style, "outline_color", "#000000"))
    sec_scale = float(_style_attr(style, "secondary_scale", 0.78))
    sec_fill_hex = str(_style_attr(style, "secondary_fill", "#E6E6E6"))
    glow_enabled = bool(_style_attr(style, "glow", False))
    glow_color_hex = str(_style_attr(style, "glow_color", "#CC22C8"))
    glow_radius = float(_style_attr(style, "glow_radius", 1.0))
    glow_on = glow_enabled and glow_radius > 0.0

    font_px = max(16, int(round(res_h * 0.054 * size_mult)))
    outline_px = round(font_px * 0.085 * outline_mult, 1)
    shadow_px = round(font_px * 0.05, 1) if shadow_on else 0.0
    glow_spread = round(font_px * 0.11 * glow_radius, 1) if glow_on else 0.0
    glow_blur = round(font_px * 0.115 * glow_radius, 1) if glow_on else 0.0
    margin_v = max(8, int(round(res_h * margin_pct / 100.0)))
    margin_lr = max(20, int(round(res_w * 0.025)))
    alignment = 8 if position == "top" else 2

    primary_color = hex_to_ass_color(fill_hex)
    outline_color = hex_to_ass_color(outline_hex)
    back_color = "&H64000000"

    lines = [
        "[Script Info]",
        "ScriptType: v4.00+",
        f"PlayResX: {res_w}",
        f"PlayResY: {res_h}",
        "WrapStyle: 0",
        "ScaledBorderAndShadow: yes",
        "YCbCr Matrix: TV.709",
        "",
        "[V4+ Styles]",
        "Format: Name, Fontname, Fontsize, PrimaryColour, SecondaryColour, OutlineColour, BackColour, "
        "Bold, Italic, Underline, StrikeOut, ScaleX, ScaleY, Spacing, Angle, BorderStyle, Outline, Shadow, "
        "Alignment, MarginL, MarginR, MarginV, Encoding",
        f"Style: Default,{font},{font_px},{primary_color},{primary_color},{outline_color},{back_color},"
        f"{bold_flag},0,0,0,100,100,0,0,1,{outline_px},{shadow_px},{alignment},{margin_lr},{margin_lr},{margin_v},1",
    ]
    if glow_on:
        glow_ass_color = hex_to_ass_color(glow_color_hex)
        lines.append(
            f"Style: DefaultGlow,{font},{font_px},{glow_ass_color},{glow_ass_color},{glow_ass_color},&H00000000,"
            f"{bold_flag},0,0,0,100,100,0,0,1,{glow_spread},0,{alignment},{margin_lr},{margin_lr},{margin_v},1"
        )

    if track == "both":
        sec_key = fonts.secondary_key(primary_key, str(_style_attr(style, "secondary_font", "auto")))
        sec_font = ass_font_name(sec_key)
        sec_px = max(14, int(round(font_px * sec_scale)))
        sec_outline = round(sec_px * 0.085 * outline_mult, 1)
        sec_shadow = round(sec_px * 0.05, 1) if shadow_on else 0.0
        sec_color = hex_to_ass_color(sec_fill_hex)
        lines.append(
            f"Style: Secondary,{sec_font},{sec_px},{sec_color},{sec_color},{outline_color},{back_color},"
            f"{bold_flag},0,0,0,100,100,0,0,1,{sec_outline},{sec_shadow},{alignment},{margin_lr},{margin_lr},{margin_v},1"
        )
        if glow_on:
            sec_glow_spread = round(sec_px * 0.11 * glow_radius, 1)
            glow_ass_color = hex_to_ass_color(glow_color_hex)
            lines.append(
                f"Style: SecondaryGlow,{sec_font},{sec_px},{glow_ass_color},{glow_ass_color},{glow_ass_color},&H00000000,"
                f"{bold_flag},0,0,0,100,100,0,0,1,{sec_glow_spread},0,{alignment},{margin_lr},{margin_lr},{margin_v},1"
            )

    lines.extend(["", "[Events]", "Format: Layer, Start, End, Style, Name, MarginL, MarginR, MarginV, Effect, Text"])

    def _emit_dialogue(start_s: str, end_s: str, style_name: str, body: str) -> None:
        if glow_on:
            glow_style = "SecondaryGlow" if style_name == "Secondary" else "DefaultGlow"
            lines.append(f"Dialogue: 0,{start_s},{end_s},{glow_style},,0,0,0,,{{\\blur{glow_blur}}}{body}")
            lines.append(f"Dialogue: 1,{start_s},{end_s},{style_name},,0,0,0,,{body}")
        else:
            lines.append(f"Dialogue: 0,{start_s},{end_s},{style_name},,0,0,0,,{body}")

    tr_list = translations or []
    for idx, cue in enumerate(cue_list):
        start_s = format_ass_timestamp(cue.start)
        end_s = format_ass_timestamp(cue.end)
        src_text = _escape_ass_text(cue.text)
        tr_text = _escape_ass_text(tr_list[idx]) if idx < len(tr_list) else ""

        if track == "target":
            if tr_text:
                _emit_dialogue(start_s, end_s, "Default", tr_text)
        elif track == "both":
            if tr_text:
                # 底部为主译文 Default，上方为副原文 Secondary（libass 按同时间戳自动叠加不重叠）
                _emit_dialogue(start_s, end_s, "Default", tr_text)
                if src_text:
                    _emit_dialogue(start_s, end_s, "Secondary", src_text)
            elif src_text:
                _emit_dialogue(start_s, end_s, "Default", src_text)
        else:
            if src_text:
                _emit_dialogue(start_s, end_s, "Default", src_text)

    return "\n".join(lines) + "\n"


def _parse_ass_events(ass_text: str) -> list[tuple[SubtitleCue, str]]:
    """解析 `[Events]` 中的 Dialogue 行，返回 `(SubtitleCue, style_name)` 列表。"""
    normalized = str(ass_text or "").lstrip("\ufeff").replace("\r\n", "\n").replace("\r", "\n")
    in_events = False
    columns: list[str] = []
    events: list[tuple[SubtitleCue, str]] = []

    for raw_line in normalized.splitlines():
        line = raw_line.strip()
        if not line:
            continue
        if line.startswith("[") and line.endswith("]"):
            in_events = line.lower() == "[events]"
            columns = []
            continue
        if not in_events:
            continue
        if line.lower().startswith("format:"):
            raw_cols = line.split(":", 1)[1]
            columns = [c.strip().lower() for c in raw_cols.split(",")]
            continue
        if line.lower().startswith("dialogue:"):
            payload = line.split(":", 1)[1].lstrip()
            if not columns:
                columns = ["layer", "start", "end", "style", "name", "marginl", "marginr", "marginv", "effect", "text"]
            parts = payload.split(",", len(columns) - 1)
            if len(parts) < len(columns):
                continue
            row = dict(zip(columns, parts))
            start = parse_ass_timestamp(row.get("start", ""))
            end = parse_ass_timestamp(row.get("end", ""))
            text = _clean_ass_text(row.get("text", ""))
            if start is None or end is None or not text:
                continue
            style_name = row.get("style", "Default").strip()
            if style_name in ("DefaultGlow", "SecondaryGlow"):
                continue
            events.append((SubtitleCue(start=start, end=end, text=text), style_name))

    return events


def parse_ass_events(ass_text: str) -> list[tuple[SubtitleCue, str]]:
    """公开入口：`(cue, 样式名)` 列表。双语判定要靠样式名，所以这个必须对外可见。"""
    return _parse_ass_events(ass_text)


def ass_to_cues(ass_text: str) -> list[SubtitleCue]:
    return [cue for cue, _style in _parse_ass_events(ass_text)]


def ass_to_bilingual(ass_text: str) -> tuple[list[SubtitleCue], list[str]] | None:
    """从双语 ASS 中提取 `(原文 cue 列表, 等长译文列表)`；非双语则返回 ``None``。

    判定逻辑与 SRT/VTT 共用 `core/bilingual_detect.py`：样式名（`Secondary` / `CHS`
    / `JP`）只是**提示**，真正的证据是跨文字体系——纯日文 ASS 里几条 `\\N` 折行、
    两处双人重叠对白都不再被误判成双语。
    """
    from .bilingual_detect import split_bilingual

    events = _parse_ass_events(ass_text)
    if not events:
        return None
    return split_bilingual(
        [cue for cue, _style in events],
        styles=[style for _cue, style in events],
    )
