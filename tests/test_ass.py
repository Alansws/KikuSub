"""ASS 双语字幕导入导出与硬字幕双语主副行样式测试。"""

from __future__ import annotations

from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from core.ass import ass_to_bilingual, ass_to_cues, cues_to_ass, format_ass_timestamp, hex_to_ass_color
from core.subtitles import SubtitleCue
from core.video_export import SubtitleStyle, render_preview
from server.app import create_app
from server.config import ServerConfig

TOKEN = "test-ass-token"
AUTH = {"Authorization": f"Bearer {TOKEN}"}

CUES = [
    SubtitleCue(0.0, 1.4, "よう、久しぶり。"),
    SubtitleCue(1.5, 2.9, "今日は雨だね。"),
    SubtitleCue(3.0, 4.5, "また明日。"),
]
ZH = ["你好，好久不见。", "今天下雨了呢。", "明天见。"]


def test_ass_helpers_and_bilingual_roundtrip() -> None:
    assert format_ass_timestamp(59.996) == "0:01:00.00"
    assert hex_to_ass_color("#295CE6") == "&H00E65C29"

    style = SubtitleStyle(
        font="hiragino",
        size=1.1,
        fill="#FFFFFF",
        secondary_scale=0.72,
        secondary_fill="#FFE89E",
    )
    ass_text = cues_to_ass(
        CUES,
        translations=ZH,
        track="both",
        style=style,
        play_res=(1920, 1080),
    )
    assert "Style: Default,Hiragino Sans GB" in ass_text
    # 2026-12（Wave 4 / W4-3）：双语副行默认 `secondary_font="auto"`，会配一款
    # 风格匹配的日文字体，不再被强行绑成和中文主行同一款。
    secondary_font = next(
        line.split(",")[1] for line in ass_text.splitlines() if line.startswith("Style: Secondary")
    )
    assert secondary_font != "Hiragino Sans GB"
    # 手动指定副行字体时，两者可以重新一致（用户要求时不许自作主张）。
    pinned = cues_to_ass(
        CUES,
        translations=ZH,
        track="both",
        style=SubtitleStyle(font="hiragino", secondary_font="hiragino"),
    )
    assert "Style: Secondary,Hiragino Sans GB" in pinned
    assert "&H009EE8FF" in ass_text

    parsed = ass_to_bilingual(ass_text)
    assert parsed is not None
    src, tr = parsed
    assert [c.text for c in src] == [c.text for c in CUES]
    assert tr == ZH

    single = cues_to_ass(CUES, track="source")
    assert "Style: Secondary" not in single
    assert ass_to_bilingual(single) is None
    assert [c.text for c in ass_to_cues(single)] == [c.text for c in CUES]


def test_export_and_reimport_bilingual_ass_via_api(tmp_path: Path) -> None:
    app = create_app(ServerConfig(output_dir=tmp_path, token=TOKEN))
    client = TestClient(app)
    client.post(
        "/api/cues",
        headers=AUTH,
        json={"cues": [{"start": c.start, "end": c.end, "text": c.text} for c in CUES]},
    )
    client.post("/api/translations", headers=AUTH, json={"lang": "zh-Hans", "texts": ZH})

    exported = client.post(
        "/api/cues/export",
        headers=AUTH,
        json={
            "format": "ASS",
            "track": "both",
            "lang": "zh-Hans",
            "style": {"font": "pingfang", "secondary_scale": 0.75, "secondary_fill": "#FFD700"},
        },
    )
    assert exported.status_code == 200, exported.text
    out_path = Path(exported.json()["path"])
    assert out_path.name.endswith(".bilingual.ass")
    assert "Style: Secondary" in out_path.read_text(encoding="utf-8")

    # 清空会话后从 .bilingual.ass 重新导入，直接还原双语两轨
    client.post("/api/cues/clear", headers=AUTH)
    reimported = client.post("/api/cues/import", headers=AUTH, json={"path": str(out_path)})
    assert reimported.status_code == 200, reimported.text
    body = reimported.json()
    assert body.get("bilingual_imported") is True
    assert [c["text"] for c in body["cues"]] == [c.text for c in CUES]
    tracks = client.get("/api/translations", headers=AUTH).json()["items"]
    assert len(tracks) == 1 and tracks[0]["texts"] == ZH

    # 「导入译文」选中 .bilingual.ass 也能直接提取译文轨
    client.delete("/api/translations/zh-Hans", headers=AUTH)
    tr_imp = client.post(
        "/api/translations/import",
        headers=AUTH,
        json={"path": str(out_path), "lang": "zh-Hans"},
    )
    assert tr_imp.status_code == 201, tr_imp.text
    assert tr_imp.json()["texts"] == ZH


def test_bilingual_burn_preview_renders_with_secondary_style() -> None:
    try:
        from PIL import Image  # noqa: F401
    except ImportError:
        pytest.skip("Pillow not installed")
    from core import video_export

    ok, _ = video_export.font_status()
    if not ok:
        pytest.skip("需要 macOS 中文字体（硬字幕预览）")
    style = SubtitleStyle(secondary_scale=0.72, secondary_fill="#FFE89E")
    png = render_preview(
        style,
        width=640,
        height=360,
        text="よう、久しぶり。\n你好，好久不见。",
        bilingual=True,
    )
    assert png.startswith(b"\x89PNG")


def test_glow_ass_export_and_roundtrip_dedupes_glow_layer() -> None:
    from core.ass import ass_to_bilingual, ass_to_cues, cues_to_ass

    style = SubtitleStyle.from_mapping(
        {
            "glow": True,
            "glow_color": "#CC22C8",
            "glow_radius": 1.0,
            "fill": "#FFF5FC",
            "outline_color": "#B91AB5",
        }
    )
    ass_text = cues_to_ass(CUES, translations=ZH, track="both", style=style)
    assert "YCbCr Matrix: TV.709" in ass_text
    assert "Style: DefaultGlow," in ass_text
    assert "Style: SecondaryGlow," in ass_text
    assert "{\\blur" in ass_text

    roundtrip_cues = ass_to_cues(ass_text)
    assert len(roundtrip_cues) == len(CUES) * 2
    bilingual = ass_to_bilingual(ass_text)
    assert bilingual is not None
    src_cues, tr_texts = bilingual
    assert len(src_cues) == len(CUES)
    assert tr_texts == ZH
