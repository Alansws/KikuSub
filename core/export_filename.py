"""成片文件名：模板、净化与预览（纯逻辑，零 I/O）。

背景（2026-12-13 E5）：文件名以前在 `core/video_export.py` 里一行 f-string 拼死，
界面看不到也改不了。现在：

* **预览与落盘用同一份实现**（`compose_filename`）——预览说叫什么，磁盘上就是什么；
* 用户可传 `output_name`（单文件整名）或 `name_template`（带占位符的模板）；
* 非法字符（`/` `:` 换行等）自动净化；重名仍走 `next_available_path` 防覆盖，
  这一层不在本模块（它要读磁盘）。

占位符（`{name}` 形式，大小写不敏感）：

| 占位符 | 含义 | 例 |
| --- | --- | --- |
| `{stem}` | 源文件名（不含扩展名） | `DJI_0010` |
| `{track}` | 字幕轨后缀 | `.zh-Hans` / `.bilingual` / 空 |
| `{chapter}` | 章序 / 时间范围标签 | `.01-开场` |
| `{res}` | 实际输出短边 | `1080p` |
| `{rate}` | 码控标签 | `cq38` / `8M` |
| `{codec}` | 编码标签 | `.hevc`（H.264 为空） |
| `{aspect}` | 画幅标签 | `.9x16`（原比例为空） |
| `{ext}` | 扩展名（含点） | `.mp4` |

未知占位符原样保留：用户能立刻看出自己写错了哪个词，而不是得到一个静默空串。
"""

from __future__ import annotations

import re

# Windows / macOS 都不接受的控制字符与路径分隔符；冒号在访达里会被换成 `/`。
_INVALID = re.compile(r'[\x00-\x1f\x7f/\\:*?"<>|]')
MAX_STEM_LENGTH = 180

PLACEHOLDERS = ("stem", "track", "chapter", "res", "rate", "codec", "aspect", "ext")

# 默认模板 = 历史行为的逐字符等价（`{stem}{track}{chapter}.{res}.{rate}{codec}{aspect}{ext}`）。
DEFAULT_TEMPLATE = "{stem}{track}{chapter}.{res}.{rate}{codec}{aspect}{ext}"


def sanitize(text: str, *, fallback: str = "") -> str:
    """净化成安全文件名：去非法字符、去首尾空白与点、限长。"""
    raw = _INVALID.sub("", str(text or "")).strip()
    raw = raw.strip(". ")
    if not raw:
        return fallback
    return raw[:MAX_STEM_LENGTH]


def sanitize_filename(name: str, *, default_ext: str = "") -> str:
    """用户给的「整名」：净化主体、保住合法扩展名。"""
    text = str(name or "").strip()
    if not text:
        return ""
    stem, dot, ext = text.rpartition(".")
    if not dot or not stem:
        return sanitize(text)
    safe_ext = re.sub(r"[^A-Za-z0-9]", "", ext)[:8]
    body = sanitize(stem)
    if not body:
        return ""
    return f"{body}.{safe_ext.lower() or default_ext.lstrip('.')}"


def render_template(template: str, values: dict[str, str]) -> str:
    """把 `{stem}` 之类换成值；未知占位符原样保留。"""
    text = str(template or "").strip() or DEFAULT_TEMPLATE

    def _sub(match: re.Match[str]) -> str:
        key = match.group(1).strip().lower()
        if key in values:
            return str(values[key] or "")
        return match.group(0)

    return re.sub(r"\{([A-Za-z_]+)\}", _sub, text)


def compose_filename(
    *,
    stem: str,
    track: str = "",
    chapter: str = "",
    res: str = "",
    rate: str = "",
    codec: str = "",
    aspect: str = "",
    ext: str = ".mp4",
    template: str = "",
    output_name: str = "",
) -> str:
    """算出最终文件名（不含目录）。

    `output_name` 优先：用户显式写的整名就是整名，只做净化与补扩展名；
    否则按 `template`（默认 :data:`DEFAULT_TEMPLATE`）渲染。
    """
    safe_ext = ext if ext.startswith(".") else f".{ext}"
    if output_name:
        named = sanitize_filename(output_name, default_ext=safe_ext)
        if named:
            return named if named.lower().endswith(safe_ext.lower()) else f"{named}{safe_ext}"
    values = {
        "stem": sanitize(stem, fallback="output"),
        "track": track or "",
        "chapter": chapter or "",
        "res": res or "",
        "rate": rate or "",
        "codec": codec or "",
        "aspect": aspect or "",
        "ext": safe_ext,
    }
    rendered = sanitize(render_template(template, values), fallback="")
    if not rendered:
        rendered = f"{values['stem']}{safe_ext}"
    if not rendered.lower().endswith(safe_ext.lower()):
        rendered = f"{rendered}{safe_ext}"
    return rendered


def preview_label(name: str, count: int = 1) -> str:
    """导出页的预览文案：单文件给名字，多文件给「首章名 等 N 个文件」。"""
    if count > 1:
        return f"{name} 等 {count} 个文件"
    return name


def track_suffix(track: str, lang: str) -> str:
    """字幕轨文件名后缀：`.zh-Hans` / `.bilingual` / 空。"""
    if track == "target":
        return f".{lang}" if lang else ""
    if track == "both":
        return ".bilingual"
    return ""


def export_parts(
    *,
    mode: str,
    resolution: str,
    width: int,
    height: int,
    aspect: str,
    codec: str,
    rate_tag: str,
    preset: str,
    resolutions: dict[str, int],
) -> dict[str, str]:
    """文件名里的规格标签（短边 / 画幅 / 编码 / 码控）。

    **短边口径**：源片 360p 选 1080p 不会放大，文件名按实际输出短边落字，
    竖屏 1080×1920 写 `1080p`——不骗人。仅封装不改画面，画幅与编码标签留空。
    """
    actual_short = min(width, height) if width and height else 0
    res = resolution
    if resolution != "source" and actual_short != resolutions.get(resolution):
        res = f"{actual_short}p"
    reencode = mode != "copy"
    return {
        "res": res,
        "rate": rate_tag or preset,
        "aspect": f".{aspect.replace(':', 'x')}" if (reencode and aspect != "source") else "",
        "codec": f".{codec}" if (reencode and codec != "h264") else "",
    }


def clip_tag_part(label: str, window) -> str:
    """片段 / 分章的标签段（含前导点）；全片返回空串。

    从 `core/video_export.py::_clip_file_tag` 搬来（那里顶在行数预算上）：
    规则不变——章节标题优先，没有标题时按时间范围生成。
    """
    if window is None:
        return ""
    from .clip_range import clip_tag, safe_label

    tag = clip_tag(window.start, window.end, safe_label(label))
    return f".{tag}" if tag else ""
