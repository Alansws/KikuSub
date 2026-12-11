#!/usr/bin/env python
"""渲染 Wave 4 的字体取证图（无窗口，纯 Pillow）。

产出 `wave4-shots/` 下的证据 PNG：

1. `wave4-burn-biz-ud.png`：用「日式放送」烧录一句**含缺字**的中文（BIZ UDGothic
   本身缺 `给/撸` 等），走 `core.fonts` 的回退链 → 不出方框叉；
2. `wave4-notdef-before.png`：同一句、同一个字体，但按**旧实现**（Pillow 单字体、
   无逐字回退）直接 `draw.text` → 满屏 `.notdef`（☒）。这张是为了对照复现，
   不是当前行为；
3. `wave4-burn-bilingual.png`：双语上下行用**各自独立**的字体（圆体主行 +
   筑紫丸黑副行）。

用法：
    python tools/shots/render_font_samples.py
"""

from __future__ import annotations

import os
import sys
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[2]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from PIL import Image, ImageDraw  # noqa: E402

from core import fonts, video_export  # noqa: E402
from core.i18n import pack_bilingual_text  # noqa: E402

# 取证图落在**仓库外**的工作区目录（与 `wave2-shots` 一致）：截图是交付物，
# 不该进 git。`KIKUSUB_SHOTS_DIR` 可覆盖。
OUT = Path(os.environ.get("KIKUSUB_SHOTS_DIR") or (REPO_ROOT.parent / "wave4-shots"))
SAMPLE = "给撸起来！〜♪♡ 真的要射出来了…不行，快点"


def _backdrop(width: int, height: int) -> Image.Image:
    """中性深色背景：与 `render_preview` 的渐变底一致，描边细节看得出来。"""
    return video_export._gradient_background(width, height)


def _shot_ok() -> bool:
    ok, error = video_export.font_status()
    if not ok:
        print(f"❌ 本机没有可用的中日字体，无法生成取证图：{error}")
    return ok


def render_legacy_notdef(path: Path) -> None:
    """复现旧行为：单字体直接画，缺字就是 `.notdef`（方框叉）。"""
    face = fonts.face_for("biz-ud", "bold")
    if face is None:
        print("⚠️ 跳过 notdef 对照图：本机没有 BIZ UDGothic")
        return
    metrics = video_export.style_metrics(
        video_export.SubtitleStyle(font="biz-ud", weight="bold"), 720, width=1280, lines=2
    )
    image = _backdrop(1280, 720)
    layer = Image.new("RGBA", (1280, metrics.block_h), (0, 0, 0, 0))
    font = fonts.load_font(face, metrics.font_px)
    draw = ImageDraw.Draw(layer)
    draw.text(
        (640, metrics.block_h / 2),
        SAMPLE,
        font=font,
        fill=(255, 255, 255, 255),
        anchor="mm",
        stroke_width=metrics.outline_px,
        stroke_fill=(0, 0, 0, 245),
    )
    image.alpha_composite(layer, (0, 720 - metrics.block_h - metrics.margin_px))
    image.convert("RGB").save(path, "PNG")
    print(f"📸 {path.relative_to(REPO_ROOT)}（旧实现复现：单字体、无回退 → ☒）")


def render_burn(path: Path, style: video_export.SubtitleStyle, text: str, *, bilingual: bool) -> None:
    width, height = 1280, 720
    metrics = video_export.style_metrics(style, height, width=width, lines=2)
    image = _backdrop(width, height)
    layer = video_export._text_layer(
        text, out_w=width, metrics=metrics, style=style, bilingual=bilingual
    )
    if style.position == "top":
        y = metrics.margin_px
    else:
        y = height - metrics.block_h - metrics.margin_px
    image.alpha_composite(layer, (0, y))
    image.convert("RGB").save(path, "PNG")

    audit = fonts.audit_glyph_coverage([text], style.font, style.weight)
    fallback = "、".join(f"{label}×{count}" for label, count in audit.fallback_sources) or "无"
    print(
        f"📸 {path.relative_to(REPO_ROOT)}  主字体命中 {audit.primary}/{audit.total}，"
        f"回退 {audit.fallback}（{fallback}），缺字 {audit.missing}"
    )


def main() -> int:
    if not _shot_ok():
        return 1
    OUT.mkdir(parents=True, exist_ok=True)

    render_legacy_notdef(OUT / "wave4-notdef-before.png")

    render_burn(
        OUT / "wave4-burn-biz-ud.png",
        video_export.SubtitleStyle(font="biz-ud", weight="bold"),
        SAMPLE,
        bilingual=False,
    )

    render_burn(
        OUT / "wave4-burn-bilingual.png",
        video_export.SubtitleStyle(font="yuanti", weight="bold", secondary_font="auto"),
        pack_bilingual_text("脳みそが気持ちいいこと求め出してる", SAMPLE),
        bilingual=True,
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
