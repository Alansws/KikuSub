"""成片导出：规划、任务与硬字幕/软字幕产物。"""

from __future__ import annotations

import io
import shutil
import subprocess
import threading
import time
from pathlib import Path

import pytest

pytest.importorskip("fastapi")
pytest.importorskip("PIL")

from fastapi.testclient import TestClient  # noqa: E402

from server.app import create_app  # noqa: E402
from server.config import ServerConfig  # noqa: E402

TOKEN = "export-token"
AUTH = {"Authorization": f"Bearer {TOKEN}"}


def _ffmpeg_available() -> bool:
    return bool(shutil.which("ffmpeg") and shutil.which("ffprobe"))


def _cjk_font_available() -> bool:
    """硬字幕要真的烧字形：字体表里全是 macOS 系统字体（PingFang / 苹方等）。

    Linux CI 上没有这些字体，7 个用例会以「找不到可用的中文字体」失败——不是代码坏了，
    是这台机器烧不了硬字幕。跟 ffmpeg 一样按环境 skip，本地 macOS 仍然全跑。
    """
    try:
        from core import video_export

        ok, _ = video_export.font_status()
        return ok
    except Exception:
        return False


pytestmark = [
    pytest.mark.needs_ffmpeg,
    pytest.mark.needs_macos,
    pytest.mark.skipif(not _ffmpeg_available(), reason="需要 ffmpeg/ffprobe"),
    pytest.mark.skipif(not _cjk_font_available(), reason="需要 macOS 中文字体（硬字幕烧录）"),
]


@pytest.fixture()
def ctx(tmp_path: Path):
    video = tmp_path / "clip.mp4"
    subprocess.run(
        [
            "ffmpeg", "-hide_banner", "-loglevel", "error", "-y",
            "-f", "lavfi", "-i", "color=c=0x203040:size=640x360:rate=24:duration=3",
            "-pix_fmt", "yuv420p", "-c:v", "libx264", str(video),
        ],
        check=True,
    )
    client = TestClient(
        create_app(
            ServerConfig(
                token=TOKEN,
                output_dir=tmp_path,
                settings_path=tmp_path / "settings.json",
            )
        )
    )
    media = client.post("/api/media", headers=AUTH, json={"path": str(video)}).json()
    client.post("/api/session/bind", headers=AUTH, json={"media_id": media["id"]})
    cues = [
        {"start": 0.4, "end": 1.6, "text": "你好，世界！"},
        {"start": 1.8, "end": 2.8, "text": "第二句字幕"},
    ]
    assert client.post("/api/cues", headers=AUTH, json={"cues": cues}).status_code == 200
    return client, media, tmp_path


def _wait(client: TestClient, job_id: str) -> dict:
    deadline = time.time() + 30
    snap: dict = {}
    while time.time() < deadline:
        snap = client.get(f"/api/jobs/{job_id}", headers=AUTH).json()
        if snap["status"] in {"done", "error", "cancelled"}:
            return snap
        time.sleep(0.05)
    raise AssertionError(f"导出任务超时：{snap}")


def test_plan_reports_dimensions_and_warnings(ctx) -> None:
    client, media, _ = ctx
    res = client.post(
        "/api/export/plan",
        headers=AUTH,
        json={
            "media_id": media["id"],
            "mode": "burn",
            "track": "source",
            "resolution": "1080p",
            "preset": "balanced",
        },
    )
    assert res.status_code == 200, res.text
    body = res.json()
    plan = body["plan"]
    assert plan["height"] == 360
    assert plan["width"] == 640
    # 默认是「画质优先」：码率不是输入，plan 明确标记「体积未知」而不是编一个数字。
    assert plan["rate_control"] == "quality"
    assert plan["bitrate_estimated"] is True
    assert plan["video_bitrate"] == 0
    assert plan["crf"] > 0
    assert plan["rate_tag"] == "cq38"
    assert any("没有音轨" in w for w in plan["warnings"])


def test_plan_bitrate_mode_keeps_estimated_bytes(ctx) -> None:
    """码率优先：填了平均码率就按它算体积（这是「卡体积」那条路）。"""
    client, media, _ = ctx
    res = client.post(
        "/api/export/plan",
        headers=AUTH,
        json={
            "media_id": media["id"],
            "mode": "burn",
            "track": "source",
            "resolution": "1080p",
            "rate_control": "bitrate",
            "bitrate_kbps": 8000,
        },
    )
    assert res.status_code == 200, res.text
    plan = res.json()["plan"]
    assert plan["rate_control"] == "bitrate"
    assert plan["video_bitrate"] == 8_000_000
    assert plan["bitrate_estimated"] is False
    assert plan["estimated_bytes"] > 0
    assert plan["rate_tag"] == "8M"


def test_estimate_endpoint_samples_in_quality_mode(ctx) -> None:
    """画质优先没有公式：试算接口必须真的编几段样片，而不是查表糊一个数。"""
    client, media, _ = ctx
    res = client.post(
        "/api/export/estimate",
        headers=AUTH,
        json={
            "media_id": media["id"],
            "mode": "soft",
            "track": "source",
            "resolution": "source",
            "rate_control": "quality",
            "quality": 58,
        },
    )
    assert res.status_code == 200, res.text
    body = res.json()
    assert body["estimate"]["method"] == "sample"
    assert body["estimate"]["bytes"] > 0
    assert body["estimate"]["sampled_seconds"] > 0
    assert body["rate_tag"] == "cq58"


def test_estimate_endpoint_reuses_formula_in_bitrate_mode(ctx) -> None:
    """码率优先本来就准：不再试编，直接回规划里的公式值。"""
    client, media, _ = ctx
    payload = {
        "media_id": media["id"],
        "mode": "soft",
        "track": "source",
        "resolution": "source",
        "rate_control": "bitrate",
        "bitrate_kbps": 4000,
    }
    plan = client.post("/api/export/plan", headers=AUTH, json=payload).json()["plan"]
    res = client.post("/api/export/estimate", headers=AUTH, json=payload)
    assert res.status_code == 200, res.text
    body = res.json()
    assert body["estimate"]["method"] == "bitrate"
    assert body["estimate"]["bytes"] == plan["estimated_bytes"]


def test_burn_export_writes_bright_subtitle_pixels(ctx) -> None:
    from PIL import Image

    client, media, tmp_path = ctx
    created = client.post(
        "/api/export",
        headers=AUTH,
        json={
            "media_id": media["id"],
            "mode": "burn",
            "track": "source",
            "resolution": "480p",
            "preset": "small",
            "export_srt": True,
        },
    )
    assert created.status_code == 201, created.text
    snap = _wait(client, created.json()["id"])
    assert snap["status"] == "done", snap
    result = snap["result"]
    out = Path(result["path"])
    assert out.exists() and out.stat().st_size > 1024
    assert Path(result["srt_path"]).exists()

    frame = tmp_path / "frame.png"
    subprocess.run(
        ["ffmpeg", "-hide_banner", "-loglevel", "error", "-y", "-ss", "1.0", "-i", str(out), "-frames:v", "1", str(frame)],
        check=True,
    )
    image = Image.open(frame).convert("RGB")
    w, h = image.size
    bright = 0
    for y in range(int(h * 0.7), h):
        for x in range(w):
            r, g, b = image.getpixel((x, y))
            if r > 225 and g > 225 and b > 225:
                bright += 1
    assert bright > 80, f"底部的字幕像素太少：{bright}"


def test_soft_export_has_subtitle_stream(ctx) -> None:
    client, media, _ = ctx
    created = client.post(
        "/api/export",
        headers=AUTH,
        json={
            "media_id": media["id"],
            "mode": "soft",
            "track": "source",
            "resolution": "480p",
            "preset": "small",
            "export_srt": False,
        },
    )
    assert created.status_code == 201, created.text
    snap = _wait(client, created.json()["id"])
    assert snap["status"] == "done", snap
    result = snap["result"]
    probe = subprocess.run(
        [
            "ffprobe", "-v", "error", "-show_entries", "stream=codec_type",
            "-of", "json", result["path"],
        ],
        capture_output=True,
        text=True,
        check=True,
    )
    assert "subtitle" in probe.stdout


def test_copy_export_does_not_reencode(ctx) -> None:
    client, media, _ = ctx
    created = client.post(
        "/api/export",
        headers=AUTH,
        json={
            "media_id": media["id"],
            "mode": "copy",
            "track": "source",
            "resolution": "1080p",
            "preset": "balanced",
            "export_srt": False,
        },
    )
    assert created.status_code == 201, created.text
    snap = _wait(client, created.json()["id"])
    assert snap["status"] == "done", snap
    result = snap["result"]
    assert result["mode"] == "copy"
    assert result["width"] == 640
    assert result["height"] == 360


def test_export_target_track_uses_translation(ctx) -> None:
    client, media, _ = ctx
    texts = ["你好，世界！", "第二句字幕"]
    res = client.post(
        "/api/translations",
        headers=AUTH,
        json={"lang": "zh-Hans", "texts": texts},
    )
    assert res.status_code in (200, 201), res.text

    created = client.post(
        "/api/export",
        headers=AUTH,
        json={
            "media_id": media["id"],
            "mode": "burn",
            "track": "target",
            "lang": "zh-Hans",
            "resolution": "480p",
            "preset": "small",
            "export_srt": False,
        },
    )
    assert created.status_code == 201, created.text
    snap = _wait(client, created.json()["id"])
    assert snap["status"] == "done", snap
    assert snap["result"]["track"] == "target"
    assert snap["result"]["lang"] == "zh-Hans"
    assert "." + "zh-Hans" in Path(snap["result"]["path"]).name


def test_bilingual_copied_srt_has_one_cue_per_language(ctx) -> None:
    """成片附带的 .bilingual.srt 也必须是「每语种一条」，否则重新导入会挤成一行。"""
    from core.subtitles import srt_to_cues

    client, media, _ = ctx
    client.post(
        "/api/translations",
        headers=AUTH,
        json={"lang": "zh-Hans", "texts": ["第一行译文", "第二行译文"]},
    )
    created = client.post(
        "/api/export",
        headers=AUTH,
        json={
            "media_id": media["id"],
            "mode": "copy",
            "track": "both",
            "lang": "zh-Hans",
            "export_srt": True,
        },
    )
    assert created.status_code == 201, created.text
    snap = _wait(client, created.json()["id"])
    assert snap["status"] == "done", snap
    srt_path = Path(snap["result"]["srt_path"])
    assert srt_path.name.endswith(".bilingual.srt")
    cues = srt_to_cues(srt_path.read_text(encoding="utf-8"))
    assert [c.text for c in cues] == [
        "你好，世界！",
        "第一行译文",
        "第二句字幕",
        "第二行译文",
    ]
    assert all("\n" not in c.text for c in cues)
    # 源与译文交替出现，时间轴逐对相同
    assert cues[0].start == cues[1].start and cues[0].end == cues[1].end


def test_copy_export_requires_translation_track(ctx) -> None:
    client, media, _ = ctx
    res = client.post(
        "/api/export",
        headers=AUTH,
        json={
            "media_id": media["id"],
            "mode": "burn",
            "track": "target",
            "lang": "zh-Hans",
            "resolution": "480p",
            "preset": "balanced",
        },
    )
    assert res.status_code == 409


# --------------------------------------------------------------------------- 进度 / 取消


def _realtime_cmd(seconds: float = 4.0) -> list[str]:
    # -re 让 ffmpeg 按真实时间产出，才能在秒级测试里观察到中间进度与取消响应
    return [
        "ffmpeg", "-hide_banner", "-loglevel", "error", "-nostdin", "-nostats",
        "-progress", "pipe:1", "-re",
        "-f", "lavfi", "-i", "testsrc=size=320x180:rate=12",
        "-t", str(seconds), "-f", "null", "-",
    ]


def test_progress_reader_reports_intermediate_progress() -> None:
    from core import video_export

    events: list[tuple[float, int | None]] = []
    started = time.monotonic()
    returncode, _ = video_export._progress_reader(
        _realtime_cmd(4.0), 4.0, lambda out_s, pct, extra: events.append((out_s, pct)), None
    )
    assert returncode == 0
    assert time.monotonic() - started < 8.0
    # 这正是旧实现的 bug：没有 -progress 时事件数为 0，界面永远停在 0%
    assert events, "进度回调一次都没有触发"
    assert any(pct is not None and 0 < pct < 100 for _, pct in events)


def test_progress_reader_cancels_without_waiting_for_ffmpeg() -> None:
    from core import video_export
    from core.procutil import CommandCancelled, active_processes

    cancel = threading.Event()
    threading.Timer(0.6, cancel.set).start()
    started = time.monotonic()
    with pytest.raises(CommandCancelled):
        video_export._progress_reader(_realtime_cmd(4.0), 4.0, lambda *a: None, cancel)
    # 旧实现要等 ffmpeg 自己跑完 4 秒；新实现应该在一个轮询周期内退出
    assert time.monotonic() - started < 3.0
    assert active_processes() == []


# --------------------------------------------------------------------------- 样式


def test_export_styles_lists_presets_and_fonts(ctx) -> None:
    client, _, _ = ctx
    res = client.get("/api/export/styles", headers=AUTH)
    assert res.status_code == 200, res.text
    body = res.json()
    keys = [preset["key"] for preset in body["presets"]]
    assert "fansub" in keys and "fansub-heavy" in keys
    assert isinstance(body["fonts"], list) and body["fonts"]
    assert body["default"]["font"] and body["default"]["weight"] == "bold"
    assert set(body["ranges"]) == {"size", "outline", "margin", "secondary_scale", "glow_radius"}


def test_style_preview_returns_png(ctx) -> None:
    from PIL import Image

    client, media, _ = ctx
    res = client.post(
        "/api/export/style-preview",
        headers=AUTH,
        json={
            "media_id": media["id"],
            "text": "预览：粗黑描边字幕",
            "width": 640,
            "height": 360,
            "style": {"font": "pingfang", "weight": "bold", "outline": 1.2, "shadow": True},
        },
    )
    assert res.status_code == 200, res.text
    assert res.headers["content-type"].startswith("image/png")
    assert res.content.startswith(b"\x89PNG")
    image = Image.open(io.BytesIO(res.content))
    assert image.size == (640, 360)


def test_plan_rejects_unknown_font(ctx) -> None:
    client, media, _ = ctx
    res = client.post(
        "/api/export/plan",
        headers=AUTH,
        json={
            "media_id": media["id"],
            "mode": "burn",
            "resolution": "480p",
            "style": {"font": "definitely-not-a-font"},
        },
    )
    assert res.status_code == 422


def test_burn_export_honours_style_font_and_position(ctx) -> None:
    from PIL import Image

    client, media, tmp_path = ctx
    created = client.post(
        "/api/export",
        headers=AUTH,
        json={
            "media_id": media["id"],
            "mode": "burn",
            "track": "source",
            "resolution": "480p",
            "preset": "small",
            "export_srt": False,
            "style": {
                "font": "lantinghei",
                "weight": "bold",
                "size": 1.3,
                "outline": 1.5,
                "shadow": True,
                "position": "top",
                "margin": 6,
            },
        },
    )
    assert created.status_code == 201, created.text
    snap = _wait(client, created.json()["id"])
    assert snap["status"] == "done", snap
    result = snap["result"]
    assert result["style"]["font"] == "lantinghei"
    assert result["style"]["position"] == "top"

    out = Path(result["path"])
    frame = tmp_path / "styled-frame.png"
    subprocess.run(
        ["ffmpeg", "-hide_banner", "-loglevel", "error", "-y", "-ss", "1.0", "-i", str(out),
         "-frames:v", "1", str(frame)],
        check=True,
    )
    image = Image.open(frame).convert("RGB")
    width, height = image.size

    def bright_pixels(box) -> int:
        gray = image.crop(box).convert("L")
        return sum(count for value, count in enumerate(gray.histogram()) if value > 235)

    # 字幕在顶部时，上半部分要出现明显更多的近白像素
    top_bright = bright_pixels((0, 0, width, int(height * 0.35)))
    bottom_bright = bright_pixels((0, int(height * 0.7), width, height))
    assert top_bright > 40, f"顶部字幕像素太少：{top_bright}"
    assert bottom_bright < top_bright, f"字幕不应同时出现在底部：{bottom_bright}"


def test_style_preview_bilingual_and_zoom(ctx) -> None:
    from PIL import Image

    client, media, _ = ctx
    texts = ["你好，世界！", "第二句字幕"]
    applied = client.post(
        "/api/translations", headers=AUTH, json={"lang": "zh-Hans", "texts": texts}
    )
    assert applied.status_code in (200, 201), applied.text

    full = client.post(
        "/api/export/style-preview",
        headers=AUTH,
        json={
            "media_id": media["id"],
            "track": "both",
            "lang": "zh-Hans",
            "width": 640,
            "height": 360,
        },
    )
    assert full.status_code == 200, full.text
    assert Image.open(io.BytesIO(full.content)).size == (640, 360)

    zoom = client.post(
        "/api/export/style-preview",
        headers=AUTH,
        json={"media_id": media["id"], "zoom": True, "width": 640, "height": 360},
    )
    assert zoom.status_code == 200, zoom.text
    cropped = Image.open(io.BytesIO(zoom.content))
    assert cropped.width <= 640
    assert cropped.height < 360


@pytest.mark.skipif(not _cjk_font_available(), reason="需要 macOS 中文字体（硬字幕烧录）")
def test_burn_subtitle_timing_and_full_duration(tmp_path: Path) -> None:
    """硬字幕改成单路 ffconcat 后，逐帧时间精度与成片总时长都必须对。

    这三个坑都是实测踩过的：
    1. **产物被截短**：`overlay` 带 `shortest=1`，concat 流若在最后一句就结束，
       6 秒源片只出到 5.23 秒，最后一个镜头被砍掉。concat 必须补到整片结束。
    2. **紧挨的两句**：0.5–1.2 与 1.2–1.9 首尾相接，不能丢第二句。
    3. **超短字幕**：0.1 秒的字幕也要出现，且之后立刻消失。
    """
    from PIL import Image

    from core import video_export
    from core.subtitles import SubtitleCue

    src = tmp_path / "tiny.mp4"
    subprocess.run(
        [
            "ffmpeg", "-hide_banner", "-loglevel", "error", "-y",
            "-f", "lavfi", "-i", "color=c=0x101010:size=640x360:rate=30:duration=6",
            "-pix_fmt", "yuv420p", "-c:v", "libx264", "-preset", "ultrafast", str(src),
        ],
        check=True,
    )
    info = video_export.probe_source(src)
    cues = [
        SubtitleCue(0.5, 1.2, "AAA"),
        SubtitleCue(1.2, 1.9, "BBB"),
        SubtitleCue(3.0, 3.1, "C"),
        SubtitleCue(4.0, 5.0, "DDD"),
    ]
    options = video_export.ExportOptions(
        mode="burn",
        track="source",
        resolution="480p",
        preset="small",
        export_srt=False,
        write_chapters=False,
    )
    result = video_export.run_export(src, cues, info, options, tmp_path / "out")

    duration = float(
        subprocess.run(
            ["ffprobe", "-v", "error", "-show_entries", "format=duration", "-of", "csv=p=0",
             result["path"]],
            capture_output=True,
            text=True,
            check=True,
        ).stdout.strip()
    )
    assert duration == pytest.approx(6.0, abs=0.25), f"成片被截短：{duration}"

    def white_pixels(at: float) -> int:
        frame = tmp_path / f"f-{at}.png"
        subprocess.run(
            ["ffmpeg", "-hide_banner", "-loglevel", "error", "-y",
             "-ss", f"{at:.3f}", "-i", result["path"], "-frames:v", "1", str(frame)],
            check=True,
        )
        gray = Image.open(frame).convert("L")
        return sum(1 for pixel in gray.tobytes() if pixel > 200)

    # 有字：至少 20 个亮像素（单个汉字约 40+，多字 140+）。
    assert white_pixels(0.3) < 20, "AAA 之前不该有字"
    assert white_pixels(0.8) > 20, "AAA 应显示"
    assert white_pixels(1.5) > 20, "紧挨着的 BBB 应显示"
    assert white_pixels(2.5) < 20, "BBB 之后应空白"
    assert white_pixels(3.05) > 20, "0.1 秒的超短字幕也要出现"
    assert white_pixels(3.6) < 20, "超短字幕之后应立刻消失"
    assert white_pixels(4.5) > 20, "DDD 应显示"
    assert white_pixels(5.6) < 20, "最后一句之后应空白"


def test_plan_accepts_legacy_preset_and_quality_fields(ctx) -> None:
    """Wave 5：旧 preset key 与旧 quality 数值仍能规划（历史快照 / CLI 不破）。"""
    client, media, _ = ctx
    for preset in ("small", "balanced", "high", "ultra"):
        res = client.post(
            "/api/export/plan",
            headers=AUTH,
            json={
                "media_id": media["id"],
                "mode": "soft",
                "track": "source",
                "resolution": "source",
                "preset": preset,
                "quality": 84,
            },
        )
        assert res.status_code == 200, (preset, res.text)
        plan = res.json()["plan"]
        assert plan["quality_tier"] in {
            "compact", "standard", "high", "near_lossless", "archive",
        }
        assert plan["encoder_engine"] in {"hardware", "software"}
        assert plan["safe_min_kbps"] > 0
        assert plan["encoder_label"]


def test_export_options_expose_five_tiers_and_engines(ctx) -> None:
    """界面能力表：5 档感知档位 + 3 态编码引擎 + 安全带两端的真实刻度。"""
    client, _, _ = ctx
    res = client.get("/api/export/options", headers=AUTH)
    assert res.status_code == 200, res.text
    body = res.json()
    assert [item["key"] for item in body["presets"]] == [
        "compact", "standard", "high", "near_lossless", "archive",
    ]
    assert body["legacy_presets"]["balanced"] == "standard"
    assert [item["key"] for item in body["encoder_engines"]] == [
        "auto", "hardware", "software",
    ]
    band = body["quality"]["native_band"]
    assert band["h264"]["min"] == 25.0 and band["h264"]["max"] == 15.5
    assert band["videotoolbox"]["min"] == 58 and band["videotoolbox"]["max"] == 84
    assert body["quality"]["safe_min"] == 1


def test_neon_glow_preset_validation_and_preview(ctx) -> None:
    client, _, _ = ctx
    res = client.get("/api/export/styles", headers=AUTH)
    assert res.status_code == 200
    presets = {item["key"]: item for item in res.json()["presets"]}
    assert "neon-glow" in presets
    neon_style = presets["neon-glow"]["style"]
    assert neon_style["glow"] is True
    assert neon_style["glow_color"] == "#CC22C8"

    from core import video_export

    bad_radius = video_export.SubtitleStyle(glow=True, glow_radius=9.9)
    with pytest.raises(video_export.ExportError):
        bad_radius.validate()
    bad_color = video_export.SubtitleStyle(glow=True, glow_color="pink")
    with pytest.raises(video_export.ExportError):
        bad_color.validate()

    ok, _ = video_export.font_status()
    if not ok:
        pytest.skip("需要 macOS 中文字体（硬字幕预览）")
    neon = video_export.SubtitleStyle.from_mapping(neon_style)
    single_png = video_export.render_preview(neon, width=640, height=360, text="柔光测试字幕")
    bilingual_png = video_export.render_preview(
        neon, width=640, height=360, text="テスト\n柔光双语测试", bilingual=True
    )
    assert single_png.startswith(b"\x89PNG")
    assert bilingual_png.startswith(b"\x89PNG")


@pytest.mark.parametrize("mode", ["burn", "soft"])
@pytest.mark.parametrize("with_cues", [False, True])
def test_no_subtitle_track_export_skips_burn_strip_and_sidecar(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, mode: str, with_cues: bool
) -> None:
    """track='none' 允许无字幕纯视频转码，且有字幕工程选无字幕时不渲染/不嵌字幕/不写 SRT。"""
    import io as _io

    from core import video_export
    from core.subtitles import SubtitleCue

    src = tmp_path / "hdr.mp4"
    src.write_bytes(b"0" * 4096)
    info = video_export.SourceInfo(
        width=1280, height=720, duration=12.5, has_video=True, has_audio=False,
        video_codec="hevc", fps=30.0, size=4096, is_hdr=True, hdr_format="HLG",
    )
    options = video_export.ExportOptions(
        mode=mode, track="none", lang="", resolution="720p", preset="standard",
        export_srt=True, write_chapters=False,
    )
    plan = video_export.plan_export(info, options)
    assert plan.track == "none"
    assert plan.tonemap_hdr is True

    seen_cmds: list[list[str]] = []

    class FakePopen:
        def __init__(self, cmd, **_kwargs):
            seen_cmds.append(list(cmd))
            out_arg = Path(cmd[-1])
            if out_arg.suffix.lower() in {".mp4", ".mkv"} and out_arg.is_absolute():
                out_arg.write_bytes(b"x" * 2048)
            self.stdout = _io.StringIO("out_time_us=5000000\nspeed=2.50x\nprogress=end\n")
            self.returncode = 0

        def poll(self):
            return self.returncode

        def wait(self, timeout=None):
            return self.returncode

    monkeypatch.setattr("subprocess.Popen", FakePopen)
    cues = [SubtitleCue(0.5, 2.0, "不应被烧录")] if with_cues else []
    out_dir = tmp_path / "out"
    result = video_export.run_export(src, cues, info, options, out_dir)

    assert seen_cmds, "应调用 ffmpeg 执行转码"
    cmd = seen_cmds[0]
    assert "-f" not in cmd or "concat" not in cmd
    assert "-c:s" not in cmd
    assert result["track"] == "none"
    assert result["subtitle_count"] == 0
    assert result["style"] == {}
    assert "srt_path" not in result
    assert list(out_dir.glob("*.srt")) == []
