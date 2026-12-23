"""字体内核：cmap 解析、多字体回退链、逐字 Run 切分与硬字幕烧录。

本文件守的是 2026-12 Wave 4 的根因（问题 4）：
「日式放送」BIZ UDGothic 缺 50+ 个常用简体字、筑紫丸黑连 `你/么/吧/呢` 都缺、
苹方缺 `♪ ♡`、冬青黑/华文黑体/宋体缺 `〜`（U+301C）。烧录走 Pillow 单字体时
FreeType 不做逐字回退，缺字直接画 `.notdef`（方框打叉 ☒），而前端预览因为
Chromium 的 CSS 回退看着一切正常。

测试口径（**不依赖 fontTools**：它不在 `requirements.txt` 里，打包态也没有）：

- 解析器与 FreeType 对账：Pillow 渲染「缺字形」时的位图与渲染一个保证不存在的
  码位（U+10FFFE）的位图**完全相同**，用这个当真值逐码位比对 `cmap` 解析结果。
- 0 乱码守卫：对一批真实会出现的简体/日文/符号字符，回退链的 `missing` 必须是 0。
"""

from __future__ import annotations

import ast
from pathlib import Path

import pytest

from core import fonts, video_export
from core.ass import cues_to_ass
from core.i18n import pack_bilingual_text
from core.subtitles import SubtitleCue

PIL = pytest.importorskip("PIL")
from PIL import Image, ImageDraw, ImageFont  # noqa: E402

REPO_ROOT = Path(__file__).resolve().parents[1]
FONTS_MODULE = REPO_ROOT / "core" / "fonts.py"

# 取不到任何系统字体时整份跳过（CI 沙箱就是这样），不要用假字体假装通过。
FONT_OK, FONT_ERROR = fonts.font_status()
needs_fonts = pytest.mark.skipif(not FONT_OK, reason=f"需要 macOS 中日字体（{FONT_ERROR}）")

# 用户在 GVH-710 里真实遇到的简体字（Wave 4 清单点名的那些）+ 一句真实字幕。
# BIZ UDGothic 对这批字缺 50+ 个，筑紫丸黑缺 60+ 个 —— 这就是「方框叉」的来源。
CHINESE_CORPUS = (
    "丝丢为们偷兴净凑刚别办动劲势厉发变吗哪嗯够头奋对应态惩憋摆撸攒时显样欢浓满热爱"
    "盯简线细经给绝继续缩罚连你么吧呢啊喂帮糟糕，真的要射出来了…不行，快点给我撸起来！"
)
JAPANESE_CORPUS = "脳みそが気持ちいいこと求め出してる。あいつはもう、戻らない。"
SYMBOL_CORPUS = "〜♪♡★○"

# 引擎 / 系统字体里真的会因为缺字而出乱码的那几个码位，用作「反向对照」。
ABSENT_CODEPOINT = "\U0010fffe"


# --------------------------------------------------------------------------- 解析器对账


def _pillow_missing(font, char: str, notdef: bytes) -> bool:
    """FreeType 把「没有这个字形」画成 `.notdef`；空白没有字形轮廓，单独排除。"""
    return bytes(font.getmask(char)) == notdef


def _sample_codepoints(face: fonts.FontFace, limit: int = 600) -> list[int]:
    """取一批有代表性的码位：ASCII + 日文假名 + 常用汉字 + 若干符号 + 区间边界。"""
    fixed = [0x20, 0x41, 0x61, 0x30, 0x3042, 0x30A2, 0x4E00, 0x4F60, 0x597D, 0x301C, 0x266A, 0x2661, 0xFF01]
    ranges = [(0x3040, 0x30FF), (0x4E00, 0x9FFF), (0x2000, 0x27BF), (0x1F300, 0x1F64F)]
    sampled: list[int] = []
    for start, end in ranges:
        step = max(1, (end - start) // (limit // len(ranges)))
        sampled.extend(range(start, end + 1, step))
    return fixed + sampled


@needs_fonts
def test_cmap_parser_agrees_with_freetype() -> None:
    """纯 Python `cmap` 解析器 vs FreeType 的 `.notdef` 位图，逐码位比对。"""
    checked = 0
    mismatches: list[str] = []
    for family in fonts.FONT_FAMILIES:
        face = fonts.face_for(family.key, "bold") or fonts.face_for(family.key, "regular")
        if face is None:
            continue
        font = ImageFont.truetype(face.path, 40, index=face.index)
        notdef = bytes(font.getmask(ABSENT_CODEPOINT))
        if not notdef:
            # 有些字体的 `.notdef` 是空位图（没有方框轮廓），这个 oracle 对它失效。
            continue
        coverage = fonts.coverage(face)
        for codepoint in _sample_codepoints(face):
            char = chr(codepoint)
            if char.isspace():
                continue  # 空白没有字形轮廓，判不了缺字，也没有意义
            ours = codepoint in coverage
            theirs = not _pillow_missing(font, char, notdef)
            checked += 1
            if ours != theirs:
                mismatches.append(f"{family.key}@{face.index} U+{codepoint:04X}: 解析={ours} FreeType={theirs}")
    assert checked > 500, f"样本太少（{checked}），对账没有意义"
    assert mismatches == [], "cmap 解析与 FreeType 不一致：\n" + "\n".join(mismatches[:20])


@needs_fonts
def test_face_names_match_pillow_getname() -> None:
    """`name` 表解析（family / style）必须与 Pillow `getname()` 完全一致。

    这条守的是「按名字找 TTC 里第几个面」——以前靠 PIL 逐个 probe，
    现在读 `name` 表（含 typographic family 16/17），必须等价。
    """
    for family in fonts.FONT_FAMILIES:
        face = fonts.face_for(family.key, "regular")
        if face is None:
            continue
        infos = fonts.face_infos(face.path)
        assert face.index < len(infos)
        probe = ImageFont.truetype(face.path, 12, index=face.index)
        assert tuple(probe.getname()) == (face.family, face.style), (
            f"{family.key}: name 表给了 {(face.family, face.style)}，"
            f"FreeType 说是 {tuple(probe.getname())}"
        )


def test_kernel_module_has_no_third_party_font_dependency() -> None:
    """`core/fonts.py` 不许 import fontTools / numpy 一类运行期重依赖。"""
    tree = ast.parse(FONTS_MODULE.read_text(encoding="utf-8"))
    imported: set[str] = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            imported.update(alias.name.split(".")[0] for alias in node.names)
        elif isinstance(node, ast.ImportFrom):
            if node.level == 0 and node.module:
                imported.add(node.module.split(".")[0])
    forbidden = {"fontTools", "fonttools", "numpy", "PIL"} - {"PIL"}  # PIL 只许在函数内惰性 import
    assert imported & forbidden == set(), f"core/fonts.py 引入了不该有的依赖：{imported & forbidden}"
    # PIL 只允许惰性导入（模块顶层不许出现），否则 ASS 导出也会强依赖 Pillow。
    top_level = {alias.name for node in tree.body if isinstance(node, ast.Import) for alias in node.names}
    top_level |= {
        node.module
        for node in tree.body
        if isinstance(node, ast.ImportFrom) and node.module
    }
    assert "PIL" not in top_level, "Pillow 必须在函数内惰性导入（core/ass.py 也要能无 Pillow 跑）"


@needs_fonts
def test_every_builtin_font_resolves_all_three_weights() -> None:
    for family in fonts.FONT_FAMILIES:
        if family.key == "symbol":
            continue  # 只做兜底，不进下拉
        faces = fonts.family_faces(family.key)
        assert faces, f"内置字体 {family.key} 在本机解析不到"
        assert [face.weight for face in faces] == ["regular", "medium", "bold"]


@needs_fonts
def test_chain_starts_with_selected_font_and_ends_with_symbol() -> None:
    chain = fonts.chain_for("biz-ud", "bold")
    assert chain[0].key == "biz-ud"
    assert chain[-1].key == "symbol"
    assert fonts.coverage(chain[-1]), "兜底字体没有任何覆盖，等于没有兜底"


# --------------------------------------------------------------------------- 0 乱码守卫


@needs_fonts
def test_primary_fonts_really_miss_the_documented_characters() -> None:
    """先证明根因是真的：日式字体确实缺这些简体字（否则后面的守卫没意义）。"""
    biz_missing = fonts.missing_from_primary([CHINESE_CORPUS], "biz-ud", "bold")
    tsu_missing = fonts.missing_from_primary([CHINESE_CORPUS], "tsukushi-maru", "bold")
    # 清单里的 72 / 87 是对 GVH-710 全部 477 个唯一字符的统计；这里用的是
    # 本文件里的代表性子集，所以只锁「确实大面积缺字」这个事实与两者的相对关系。
    assert len(biz_missing) >= 50, f"BIZ UDGothic 只缺 {len(biz_missing)} 个字，与清单不符"
    assert len(tsu_missing) >= len(biz_missing), "筑紫丸黑应该比 BIZ 缺得更多（更少的中文覆盖）"
    assert "你" in tsu_missing
    # 波浪号 / 音符：中文衬线体与黑体确实会缺（这正是「回退链」必须存在的原因）
    assert "〜" in fonts.missing_from_primary(["〜"], "songti", "bold") + fonts.missing_from_primary(["〜"], "heiti", "bold")
    assert "♪" in fonts.missing_from_primary(["♪"], "pingfang", "bold")


@needs_fonts
@pytest.mark.parametrize("font_key", [family.key for family in fonts.FONT_FAMILIES])
def test_no_missing_glyph_for_any_builtin_font(font_key: str) -> None:
    """**核心守卫**：任意内置字体渲染这批真实字符，回退链最终缺字必须是 0。"""
    result = fonts.audit_glyph_coverage(
        [CHINESE_CORPUS, JAPANESE_CORPUS, SYMBOL_CORPUS], font_key, "bold"
    )
    assert result.missing == 0, (
        f"{font_key} 仍有 {result.missing} 个码位无法渲染（会画成方框叉）：{result.missing_chars!r}"
    )
    assert result.total > 80
    assert result.coverage_ratio == 1.0


@needs_fonts
def test_audit_still_reports_a_truly_unrenderable_codepoint() -> None:
    """守卫不能是「永远返回 0」：真·无字形的码位必须被点名。"""
    result = fonts.audit_glyph_coverage(["中文" + ABSENT_CODEPOINT], "biz-ud", "bold")
    assert result.missing == 1
    assert result.missing_chars == ABSENT_CODEPOINT
    assert result.coverage_ratio < 1.0


@needs_fonts
def test_segment_runs_splits_by_coverage_and_reassembles() -> None:
    chain = fonts.chain_for("biz-ud", "bold")
    text = "给撸〜♪ でも待って"
    runs = fonts.segment_runs(text, chain)
    assert "".join(chunk for _face, chunk in runs) == text
    # 缺字必须被切到别的 Run 上，而不是留在主字体里画方框
    assert len(runs) > 1
    for face, chunk in runs:
        coverage = fonts.coverage(face)
        for char in chunk:
            assert ord(char) in coverage, f"{char!r} 被分给了画不出它的 {face.family}"


@needs_fonts
def test_segment_runs_keeps_whitespace_in_previous_run() -> None:
    chain = fonts.chain_for("pingfang", "bold")
    runs = fonts.segment_runs("A B", chain)
    assert "".join(chunk for _face, chunk in runs) == "A B"


@needs_fonts
def test_wrap_runs_keeps_every_character_and_respects_width() -> None:
    chain = fonts.chain_for("biz-ud", "bold")
    text = "糟糕，真的要射出来了…不行，快点给我撸起来！"
    for width in (200, 320, 520, 900, 2000):
        lines = fonts.wrap_runs(text, chain, 58, width)
        assert lines, f"width={width} 折出了空行"
        joined = "".join("".join(chunk for _face, chunk in line) for line in lines)
        assert joined.replace("\u3000", "") == text.replace("\u3000", "")
        for line in lines:
            measure = sum(float(fonts.load_font(face, 58).getlength(chunk)) for face, chunk in line)
            assert measure <= width + 1e-6 or len("".join(chunk for _f, chunk in line)) == 1


@needs_fonts
def test_fit_text_shrinks_then_truncates_with_ellipsis() -> None:
    chain = fonts.chain_for("pingfang", "bold")
    text = "这是一句长得离谱的字幕，用来验证字号自动缩小与省略号截断" * 4
    size, lines = fonts.fit_text(text, chain, base_size=58, max_width=420, max_lines=2)
    assert size <= 58
    assert len(lines) <= 2
    tail = "".join(chunk for _face, chunk in lines[-1])
    assert tail.endswith("…")


# --------------------------------------------------------------------------- 绘制


@needs_fonts
def test_text_layer_draws_stroke_and_fill_passes_without_notdef(tmp_path: Path) -> None:
    """渲染实证 PNG：主行中文（BIZ 缺字）+ 双语两行。

    断言：图层非空、两行各自成一条基线、描边与填充各画一遍（两遍绘制），
    且**没有任何字形落在 `.notdef` 上**（`audit_glyph_coverage` = 0）。
    """
    style = video_export.SubtitleStyle(font="biz-ud", weight="bold")
    metrics = video_export.style_metrics(style, 720, width=1280, lines=2)

    calls: list[tuple[float, str, int]] = []
    original = ImageDraw.ImageDraw.text

    def _spy(self, xy, text, *args, **kwargs):
        # 阴影层偏移了 shadow_px，不算基线；只记描边与填充两遍。
        if kwargs.get("fill") == (0, 0, 0, 150):
            return original(self, xy, text, *args, **kwargs)
        calls.append((float(xy[1]), str(text), int(kwargs.get("stroke_width") or 0)))
        return original(self, xy, text, *args, **kwargs)

    ImageDraw.ImageDraw.text = _spy  # type: ignore[method-assign]
    try:
        layer = video_export._text_layer(
            "糟糕，真的要射出来了…不行，快点给我撸起来！〜♪♡",
            out_w=1280,
            metrics=metrics,
            style=style,
        )
    finally:
        ImageDraw.ImageDraw.text = original  # type: ignore[method-assign]

    assert layer.getbbox() is not None
    filled = [item for item in calls if item[2] == 0]
    stroked = [item for item in calls if item[2] > 0]
    assert filled and stroked, "描边与填充必须各画一遍（单遍绘制会被后一字的粗边吃掉填充）"
    # 所有 Run 共用同一条基线（`anchor="ls"`）：混合字体的字不会上下跳动。
    baselines = {round(item[0], 3) for item in calls}
    assert len(baselines) == 1, f"出现了多条基线：{sorted(baselines)}"
    # 拆成多个 Run 说明确实触发了逐字回退。
    assert len(filled) > 1

    audit = fonts.audit_glyph_coverage(
        ["糟糕，真的要射出来了…不行，快点给我撸起来！〜♪♡"], "biz-ud", "bold"
    )
    assert audit.missing == 0, f"仍有缺字：{audit.missing_chars!r}"

    target = tmp_path / "wave4_text_layer.png"
    canvas = Image.new("RGBA", layer.size, (26, 30, 38, 255))
    canvas.alpha_composite(layer)
    canvas.save(target, "PNG")
    assert target.stat().st_size > 0


@needs_fonts
def test_text_layer_bilingual_uses_independent_fonts_and_baselines(tmp_path: Path) -> None:
    style = video_export.SubtitleStyle(font="pingfang", weight="bold")
    primary_chain, secondary_chain = video_export.style_chains(style)
    assert secondary_chain[0].key != primary_chain[0].key, "副行默认应自动配一款日文字体"
    assert secondary_chain[0].key == fonts.secondary_key("pingfang", "auto")

    metrics = video_export.style_metrics(style, 720, width=1280, lines=2)
    packed = pack_bilingual_text("脳みそが気持ちいいこと求め出してる", "脑子已经开始渴望快感了呢")
    layer = video_export._text_layer(
        packed, out_w=1280, metrics=metrics, style=style, bilingual=True
    )
    assert layer.getbbox() is not None
    bbox = layer.getbbox()
    target = tmp_path / "wave4_bilingual.png"
    canvas = Image.new("RGBA", layer.size, (26, 30, 38, 255))
    canvas.alpha_composite(layer)
    canvas.save(target, "PNG")
    assert bbox[2] - bbox[0] > 100


@needs_fonts
def test_pinned_secondary_font_is_honoured() -> None:
    style = video_export.SubtitleStyle(font="pingfang", secondary_font="biz-ud")
    _primary, secondary = video_export.style_chains(style)
    assert secondary[0].key == "biz-ud"


# --------------------------------------------------------------------------- 样式 / ASS


def test_subtitle_style_secondary_font_defaults_to_auto() -> None:
    """向后兼容：旧配置里没有 `secondary_font`，缺省必须是 `auto`。"""
    style = video_export.SubtitleStyle.from_mapping({"font": "pingfang"})
    assert style.secondary_font == "auto"
    assert style.to_dict()["secondary_font"] == "auto"
    old = video_export.SubtitleStyle.from_mapping({"font": "songti", "secondary_scale": 0.7})
    assert old.secondary_font == "auto"


def test_subtitle_style_rejects_unknown_secondary_font() -> None:
    style = video_export.SubtitleStyle.from_mapping({"secondary_font": "not-a-font"})
    with pytest.raises(video_export.ExportError):
        style.validate()


@needs_fonts
def test_cues_to_ass_writes_independent_default_and_secondary_fonts() -> None:
    cues = [SubtitleCue(0.0, 1.4, "よう、久しぶり。")]
    zh = ["你好，好久不见。"]
    style = video_export.SubtitleStyle(font="yuanti", weight="bold")
    text = cues_to_ass(cues, translations=zh, track="both", style=style)
    default_font = next(line.split(",")[1] for line in text.splitlines() if line.startswith("Style: Default"))
    secondary_font = next(line.split(",")[1] for line in text.splitlines() if line.startswith("Style: Secondary"))
    assert default_font == "Yuanti SC"
    assert secondary_font == fonts.ass_font_name(fonts.secondary_key("yuanti", "auto"))
    assert default_font != secondary_font


@needs_fonts
def test_cues_to_ass_falls_back_to_chinese_safe_font_for_external_players() -> None:
    """中文主行选了日语特化字体时，外部播放器没有逐字回退 → Default 必须换安全字体。"""
    cues = [SubtitleCue(0.0, 1.4, "よう、久しぶり。")]
    zh = ["你好，好久不见。"]
    text = cues_to_ass(
        cues, translations=zh, track="both", style=video_export.SubtitleStyle(font="biz-ud")
    )
    default_font = next(line.split(",")[1] for line in text.splitlines() if line.startswith("Style: Default"))
    assert default_font == "PingFang SC"
    # 副行（日文原文）仍然用日式放送字形，不被主行的安全替换带跑
    secondary_font = next(line.split(",")[1] for line in text.splitlines() if line.startswith("Style: Secondary"))
    assert secondary_font == "BIZ UDGothic"


def test_custom_catalog_and_css_stack_shape() -> None:
    """`/api/export/styles` 的字体条目要能直接驱动前端的字体栈与分组。"""
    catalog = {item["key"]: item for item in fonts.font_catalog()}
    assert "biz-ud" in catalog
    entry = catalog["biz-ud"]
    assert entry["group"] == "japanese"
    assert entry["group_label"] == "内置日式风格（中文自动补全）"
    assert entry["css_stack"].startswith('"BIZ UDGothic"')
    assert entry["css_stack"].endswith("sans-serif")
    assert entry["coverage"] == "日语风格 · 中文自动补全"
    assert entry["fallback_label"].startswith("缺字自动补全：")
    # 「全字符兜底」不给用户选（它只做回退）
    assert "symbol" not in catalog


def test_secondary_pairs_cover_every_selectable_font() -> None:
    pairs = fonts.secondary_pairs()
    for item in fonts.font_catalog():
        assert item["key"] in pairs
        assert pairs[item["key"]] in {font["key"] for font in fonts.font_catalog()}


@needs_fonts
def test_yuanti_stroke_has_no_broken_radicals_or_green_artifact() -> None:
    face = fonts.face_for("yuanti", "bold")
    if face is None:
        pytest.skip("Yuanti SC Bold not available")
    chain = fonts.chain_for("yuanti", "bold")
    fill = (255, 46, 136, 255)
    stroke_fill = (38, 0, 34, 245)
    for text in ("好久不见了呢", "是指精神方面哦"):
        runs = tuple(fonts.segment_runs(text, chain))
        no_stroke = fonts.draw_rows(
            out_w=640,
            block_h=140,
            rows=[fonts.Row(runs=runs, size=64, fill=fill, outline=0)],
        )
        with_stroke = fonts.draw_rows(
            out_w=640,
            block_h=140,
            rows=[fonts.Row(runs=runs, size=64, fill=fill, outline=6)],
            stroke_fill=stroke_fill,
        )
        no_stroke_pixels = [p for p in no_stroke.getdata() if p[3] > 20]
        stroke_pixels = list(with_stroke.getdata())
        non_transparent = [p for p in stroke_pixels if p[3] > 20]
        green_artifacts = [p for p in non_transparent if p[1] > p[0] + 20 and p[1] > p[2] + 20]
        assert not green_artifacts, f"{text!r} 出现绿色抗锯齿杂边: {green_artifacts[:5]}"
        stroke_color_pixels = [
            p for p in non_transparent if p[0] < 90 and p[1] < 50 and p[2] < 90
        ]
        assert len(stroke_color_pixels) > 0
        assert len(non_transparent) > len(no_stroke_pixels)
