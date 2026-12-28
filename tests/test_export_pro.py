"""成片导出专业能力回归：旋转竖屏、画幅与构图填充、HDR→Rec.709、现代码率/HEVC、CPU 档位。"""

from __future__ import annotations

import io
import json
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

from core import video_export
from core.subtitles import SubtitleCue

TOKEN = "export-pro-token"
AUTH = {"Authorization": f"Bearer {TOKEN}"}


def _ffmpeg_available() -> bool:
    return bool(shutil.which("ffmpeg") and shutil.which("ffprobe"))


def _cjk_font_available() -> bool:
    try:
        ok, _ = video_export.font_status()
        return ok
    except Exception:
        return False


def _probe_video(path: Path) -> dict:
    proc = subprocess.run(
        [
            "ffprobe",
            "-v",
            "error",
            "-select_streams",
            "v:0",
            "-show_entries",
            "stream=codec_name,codec_tag_string,width,height,pix_fmt,color_space,color_transfer,color_primaries:"
            "stream_side_data=rotation",
            "-of",
            "json",
            str(path),
        ],
        capture_output=True,
        text=True,
        check=True,
    )
    data = json.loads(proc.stdout or "{}")
    return (data.get("streams") or [{}])[0]


# --------------------------------------------------------------------------- 纯函数测试（无 ffmpeg 依赖）


def test_extract_rotation_and_display_dimensions() -> None:
    stream_dm = {
        "width": 3840,
        "height": 2160,
        "side_data_list": [{"side_data_type": "Display Matrix", "rotation": -90}],
    }
    rot = video_export.extract_rotation(stream_dm)
    assert rot == -90
    assert video_export.display_dimensions(3840, 2160, rot) == (2160, 3840)

    stream_tag = {"width": 1920, "height": 1080, "tags": {"rotate": "90"}}
    assert video_export.extract_rotation(stream_tag) == 90
    assert video_export.display_dimensions(1920, 1080, 90) == (1080, 1920)
    assert video_export.display_dimensions(1920, 1080, 180) == (1920, 1080)


def test_hdr_detection_and_labels() -> None:
    assert video_export.is_hdr_stream("arib-std-b67", "bt2020", "bt2020nc", "yuv420p10le")
    assert video_export.hdr_format_label("arib-std-b67", "bt2020", "bt2020nc") == "HLG"
    assert video_export.is_hdr_stream("smpte2084", "bt2020", "bt2020nc", "yuv420p10le")
    assert video_export.hdr_format_label("smpte2084", "bt2020", "bt2020nc") == "PQ / HDR10"
    assert not video_export.is_hdr_stream("bt709", "bt709", "bt709", "yuv420p")
    assert video_export.hdr_format_label("bt709", "bt709", "bt709") == ""


def test_target_dimensions_respects_portrait_and_aspect_ratios() -> None:
    # 4K 竖屏选 1080p 必须输出 1080x1920（短边定档，绝不是 1920x1080）
    w, h, changed, clamped = video_export.compute_target_dimensions(2160, 3840, "1080p", "source")
    assert (w, h) == (1080, 1920)
    assert not changed and not clamped

    # 4K 竖屏选 4K 保持 2160x3840
    w, h, changed, clamped = video_export.compute_target_dimensions(2160, 3840, "2160p", "source")
    assert (w, h) == (2160, 3840)

    # 横屏 1080p 转 9:16 竖屏
    w, h, changed, clamped = video_export.compute_target_dimensions(1920, 1080, "1080p", "9:16")
    assert (w, h) == (1080, 1920)
    assert changed and not clamped

    # 3:4 与 1:1
    assert video_export.compute_target_dimensions(2160, 3840, "1080p", "3:4")[:2] == (1080, 1440)
    assert video_export.compute_target_dimensions(2160, 3840, "1080p", "1:1")[:2] == (1080, 1080)


def test_modern_bitrate_is_orientation_invariant_and_fps_hevc_aware() -> None:
    land = video_export.compute_video_bitrate(1920, 1080, "balanced", codec="h264", fps=30.0)
    port = video_export.compute_video_bitrate(1080, 1920, "balanced", codec="h264", fps=30.0)
    assert land == port == 9_000_000

    fps60 = video_export.compute_video_bitrate(1080, 1920, "balanced", codec="h264", fps=60.0)
    assert fps60 > land

    hevc = video_export.compute_video_bitrate(1080, 1920, "balanced", codec="hevc", fps=30.0)
    assert hevc < land


def test_style_metrics_portrait_matches_landscape_short_side() -> None:
    style = video_export.default_style()
    m_land = video_export.style_metrics(style, 1080, width=1920)
    m_port = video_export.style_metrics(style, 1920, width=1080)
    assert m_land.font_px == m_port.font_px


def test_performance_budget_profiles() -> None:
    q_threads, q_nice = video_export.performance_budget("quiet")
    b_threads, b_nice = video_export.performance_budget("balanced")
    m_threads, m_nice = video_export.performance_budget("max")
    assert q_threads == 2 and q_nice == 10
    assert b_threads >= 2 and 0 < b_nice < q_nice
    assert m_threads == 0 and m_nice == 0


# --------------------------------------------------------------------------- 真实 FFmpeg 端到端验收


def _make_rotated_portrait(tmp_path: Path, name: str) -> Path:
    """构造与 iPhone 一致的「编码 640×360 + Display Matrix rotation=90」竖屏测试片。"""
    raw = tmp_path / f"raw_{name}.mp4"
    out = tmp_path / name
    subprocess.run(
        [
            "ffmpeg",
            "-hide_banner",
            "-loglevel",
            "error",
            "-y",
            "-f",
            "lavfi",
            "-i",
            "testsrc2=size=640x360:rate=24:duration=2",
            "-pix_fmt",
            "yuv420p",
            "-c:v",
            "libx264",
            str(raw),
        ],
        check=True,
    )
    subprocess.run(
        [
            "ffmpeg",
            "-hide_banner",
            "-loglevel",
            "error",
            "-y",
            "-display_rotation",
            "90",
            "-i",
            str(raw),
            "-c",
            "copy",
            str(out),
        ],
        check=True,
    )
    return out


@pytest.mark.needs_ffmpeg
@pytest.mark.skipif(not _ffmpeg_available(), reason="需要 ffmpeg/ffprobe")
def test_rotated_portrait_source_exports_as_portrait_not_landscape(tmp_path: Path) -> None:
    """复现并回归根治 iPhone 竖屏视频（coded 横屏 + rotation=90）被压成横屏的严重缺陷。"""
    src = _make_rotated_portrait(tmp_path, "iphone_portrait.mov")

    info = video_export.probe_source(src)
    assert abs(info.rotation) == 90
    assert (info.width, info.height) == (360, 640)

    cues = [SubtitleCue(start=0.2, end=1.6, text="竖屏测试字幕")]
    opts = video_export.ExportOptions(
        mode="soft",
        resolution="1080p",
        preset="balanced",
        aspect="source",
        performance="quiet",
        export_srt=False,
    )
    result = video_export.run_export(src, cues, info, opts, tmp_path / "out")
    out_path = Path(result["path"])
    assert out_path.exists()
    out_stream = _probe_video(out_path)
    # 必须是竖屏（高 > 宽），绝不能被拉成 640x360 横屏
    assert out_stream["width"] == 360
    assert out_stream["height"] == 640


@pytest.mark.needs_ffmpeg
@pytest.mark.skipif(not _ffmpeg_available(), reason="需要 ffmpeg/ffprobe")
def test_aspect_9_16_blur_background_and_hevc_export(tmp_path: Path) -> None:
    """横屏源转 9:16 竖屏 + 模糊背景 + H.265 (HEVC) 编码验证。"""
    src = tmp_path / "landscape.mp4"
    subprocess.run(
        [
            "ffmpeg",
            "-hide_banner",
            "-loglevel",
            "error",
            "-y",
            "-f",
            "lavfi",
            "-i",
            "testsrc2=size=640x360:rate=24:duration=2",
            "-pix_fmt",
            "yuv420p",
            "-c:v",
            "libx264",
            str(src),
        ],
        check=True,
    )
    info = video_export.probe_source(src)
    cues = [SubtitleCue(start=0.2, end=1.5, text="横转竖测试")]
    opts = video_export.ExportOptions(
        mode="soft",
        resolution="480p",
        preset="balanced",
        aspect="9:16",
        fit_mode="blur",
        codec="hevc",
        performance="balanced",
        export_srt=False,
    )
    result = video_export.run_export(src, cues, info, opts, tmp_path / "out")
    out_path = Path(result["path"])
    assert ".9x16." in out_path.name
    assert ".hevc." in out_path.name
    out_stream = _probe_video(out_path)
    assert out_stream["width"] == 360
    assert out_stream["height"] == 640
    assert out_stream["codec_name"] == "hevc"
    assert out_stream["codec_tag_string"] == "hvc1"


@pytest.mark.needs_ffmpeg
@pytest.mark.skipif(not _ffmpeg_available(), reason="需要 ffmpeg/ffprobe")
def test_hdr_hlg_auto_tonemaps_to_bt709(tmp_path: Path) -> None:
    """HLG HDR 视频在默认 auto 策略下自动映射并标定为标准 Rec.709 SDR。"""
    src = tmp_path / "hlg_sample.mov"
    subprocess.run(
        [
            "ffmpeg",
            "-hide_banner",
            "-loglevel",
            "error",
            "-y",
            "-f",
            "lavfi",
            "-i",
            "color=c=0x406080:size=320x180:rate=24:duration=2",
            "-pix_fmt",
            "yuv420p10le",
            "-color_primaries",
            "bt2020",
            "-color_trc",
            "arib-std-b67",
            "-colorspace",
            "bt2020nc",
            "-c:v",
            "libx265",
            "-x265-params",
            "colorprim=bt2020:transfer=arib-std-b67:colormatrix=bt2020nc",
            "-tag:v",
            "hvc1",
            str(src),
        ],
        check=True,
    )
    info = video_export.probe_source(src)
    assert info.is_hdr is True
    assert info.hdr_format == "HLG"

    cues = [SubtitleCue(start=0.2, end=1.5, text="HLG 转换")]
    opts = video_export.ExportOptions(
        mode="soft",
        resolution="source",
        preset="small",
        color_space="auto",
        export_srt=False,
    )
    plan = video_export.plan_export(info, opts)
    assert plan.tonemap_hdr is True

    result = video_export.run_export(src, cues, info, opts, tmp_path / "out")
    out_stream = _probe_video(Path(result["path"]))
    assert out_stream["pix_fmt"] == "yuv420p"
    assert out_stream["color_primaries"] == "bt709"
    assert out_stream["color_transfer"] == "bt709"
    assert out_stream["color_space"] == "bt709"


@pytest.mark.needs_ffmpeg
@pytest.mark.needs_macos
@pytest.mark.skipif(not _ffmpeg_available(), reason="需要 ffmpeg/ffprobe")
@pytest.mark.skipif(not _cjk_font_available(), reason="需要 macOS 中文字体")
def test_api_portrait_media_options_and_preview(tmp_path: Path) -> None:
    pytest.importorskip("fastapi")
    pytest.importorskip("PIL")
    from PIL import Image
    from fastapi.testclient import TestClient

    from server.app import create_app
    from server.config import ServerConfig

    src = _make_rotated_portrait(tmp_path, "portrait_api.mov")
    client = TestClient(
        create_app(
            ServerConfig(
                token=TOKEN,
                output_dir=tmp_path,
                settings_path=tmp_path / "settings.json",
            )
        )
    )
    opts_res = client.get("/api/export/options", headers=AUTH)
    assert opts_res.status_code == 200
    opts_body = opts_res.json()
    assert any(a["key"] == "9:16" for a in opts_body["aspects"])
    assert any(p["key"] == "quiet" for p in opts_body["performances"])
    assert any(c["key"] == "hevc" for c in opts_body["codecs"])

    media = client.post("/api/media", headers=AUTH, json={"path": str(src)}).json()
    assert media["video_width"] == 360
    assert media["video_height"] == 640
    assert abs(media["video_rotation"]) == 90

    client.post("/api/session/bind", headers=AUTH, json={"media_id": media["id"]})
    client.post(
        "/api/cues",
        headers=AUTH,
        json={"cues": [{"start": 0.2, "end": 1.6, "text": "竖屏预览测试"}]},
    )

    plan_res = client.post(
        "/api/export/plan",
        headers=AUTH,
        json={
            "media_id": media["id"],
            "mode": "burn",
            "aspect": "source",
            "resolution": "1080p",
            "preset": "balanced",
            "performance": "quiet",
        },
    )
    assert plan_res.status_code == 200, plan_res.text
    plan = plan_res.json()["plan"]
    assert plan["width"] == 360
    assert plan["height"] == 640
    assert plan["performance"] == "quiet"

    # 竖屏样式预览支持 540x960（突破旧版 height<=1080 限制也可测试 540x960/720x1280）
    prev = client.post(
        "/api/export/style-preview",
        headers=AUTH,
        json={
            "media_id": media["id"],
            "width": 360,
            "height": 640,
            "fit_mode": "blur",
            "at": 0.8,
        },
    )
    assert prev.status_code == 200, prev.text
    img = Image.open(io.BytesIO(prev.content))
    assert img.size == (360, 640)


@pytest.mark.needs_macos
@pytest.mark.skipif(sys.platform != "darwin", reason="VideoToolbox 回退日志只在 macOS 出现")
def test_hardware_fallback_leaves_a_warning(tmp_path: Path, caplog) -> None:
    """硬件管线失败回退时必须留下可读原因（清单 P-B2）。

    旧实现用 `-allow_sw 1`，VideoToolbox 参数不兼容时会**静默**切到极慢的软件
    编码器：用户只看到「怎么这么慢」，日志里什么都没有。现在改成 `-allow_sw 0`
    让失败显形，并在回退时记一条 warning，写明第几次尝试、哪条管线失败。
    """
    import logging

    from core import video_export
    from core.subtitles import SubtitleCue

    src = tmp_path / "tiny.mp4"
    subprocess.run(
        [
            "ffmpeg", "-hide_banner", "-loglevel", "error", "-y",
            "-f", "lavfi", "-i", "color=c=0x203040:size=320x240:rate=24:duration=2",
            "-pix_fmt", "yuv420p", "-c:v", "libx264", "-preset", "ultrafast", str(src),
        ],
        check=True,
    )
    info = video_export.probe_source(src)
    options = video_export.ExportOptions(
        mode="soft",
        track="source",
        resolution="480p",
        preset="small",
        codec="hevc",
        export_srt=False,
        write_chapters=False,
    )
    with caplog.at_level(logging.INFO, logger="kikusub.export"):
        video_export.run_export(
            src, [SubtitleCue(0.3, 1.2, "测试")], info, options, tmp_path / "out"
        )
    # 成功路径至少留下一条「管线」info；回退路径（若发生）必须带原因。
    messages = [record.getMessage() for record in caplog.records]
    assert any("导出管线" in m for m in messages), messages
    for m in messages:
        if "导出管线回退" in m:
            # 回退日志必须说清「第几次 / 共几次」与失败原因，不能只写一句「失败了」。
            assert "次尝试失败" in m
            assert len(m.split("|")[-1].strip()) > 0


def test_export_progress_payload_forwards_total_s_and_speed_x() -> None:
    pytest.importorskip("fastapi")
    from server import payloads

    ev = payloads.export_progress_payload(
        0.342,
        34,
        "正在烧录字幕并编码…",
        {"out_s": 256.123, "total_s": 948.167, "speed_x": 4.25, "speed": "4.25x"},
    )
    assert ev["total_s"] == pytest.approx(948.167)
    assert ev["speed_x"] == pytest.approx(4.25)
    assert ev["out_s"] == pytest.approx(256.12)


@pytest.mark.needs_ffmpeg
@pytest.mark.skipif(not _ffmpeg_available(), reason="需要 ffmpeg/ffprobe")
def test_api_export_plan_and_create_allow_no_subtitles_track(tmp_path: Path) -> None:
    """无字幕会话选择 track='none' 时，/api/export/plan 与 /api/export 均正常放行。"""
    pytest.importorskip("fastapi")
    import time
    from fastapi.testclient import TestClient

    from server.app import create_app
    from server.config import ServerConfig

    src = tmp_path / "plain.mp4"
    subprocess.run(
        [
            "ffmpeg", "-hide_banner", "-loglevel", "error", "-y",
            "-f", "lavfi", "-i", "color=c=0x203040:size=320x180:rate=24:duration=2",
            "-pix_fmt", "yuv420p", "-c:v", "libx264", "-preset", "ultrafast", str(src),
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
    media = client.post("/api/media", headers=AUTH, json={"path": str(src)}).json()
    client.post("/api/session/bind", headers=AUTH, json={"media_id": media["id"]})

    # 不导入任何字幕：track='none' 规划与导出均应成功
    plan_res = client.post(
        "/api/export/plan",
        headers=AUTH,
        json={"media_id": media["id"], "mode": "burn", "track": "none", "resolution": "source"},
    )
    assert plan_res.status_code == 200, plan_res.text
    assert plan_res.json()["plan"]["track"] == "none"

    created = client.post(
        "/api/export",
        headers=AUTH,
        json={
            "media_id": media["id"],
            "mode": "burn",
            "track": "none",
            "resolution": "source",
            "preset": "compact",
            "export_srt": True,
        },
    )
    assert created.status_code == 201, created.text
    job_id = created.json()["id"]
    deadline = time.time() + 30
    snap: dict = {}
    while time.time() < deadline:
        snap = client.get(f"/api/jobs/{job_id}", headers=AUTH).json()
        if snap["status"] in {"done", "error", "cancelled"}:
            break
        time.sleep(0.05)
    assert snap["status"] == "done", snap
    assert snap["result"]["track"] == "none"
    assert snap["result"]["subtitle_count"] == 0
    assert "srt_path" not in snap["result"]


@pytest.mark.skipif(not _cjk_font_available(), reason="需要 macOS 中文字体")
def test_render_cue_strip_handles_overlaps_and_quotes(tmp_path: Path) -> None:
    """重叠字幕不漂移且含单引号目录路径能正确转义 blank 与 cue 路径。"""
    import re

    out_dir = tmp_path / "it's_a_test"
    out_dir.mkdir(parents=True)
    cues = [
        SubtitleCue(start=1.0, end=4.0, text="第一句"),
        SubtitleCue(start=2.0, end=3.0, text="被完全覆盖"),
        SubtitleCue(start=2.5, end=5.0, text="部分重叠"),
    ]
    _, _, concat_path, _ = video_export._render_cue_strip(
        cues,
        out_w=640,
        out_h=360,
        lines_per_cue=2,
        style=video_export.default_style(),
        tmpdir=out_dir,
        total_duration=6.0,
    )
    content = concat_path.read_text(encoding="utf-8")
    # 单引号必须被转义为 '\''（blank 与 cue 两处路径）
    assert "it'\\''s_a_test" in content
    assert "cue_00001.png" not in content  # 被完全覆盖的条目被跳过
    durations = [float(x) for x in re.findall(r"^duration ([0-9.]+)$", content, re.M)]
    assert sum(durations) == pytest.approx(6.0, abs=0.05)


def test_zero_copy_fallback_variants_keep_pix_fmt_and_color_flags(tmp_path: Path, monkeypatch) -> None:
    """zero_copy 回退 Variant 1/2 必须保留 -pix_fmt yuv420p 与 BT.709 color flags。"""
    import platform as _platform

    media = tmp_path / "zc.mp4"
    media.write_bytes(b"0" * 2048)
    info = video_export.SourceInfo(
        width=1920,
        height=1080,
        duration=10.0,
        has_video=True,
        has_audio=True,
        video_codec="h264",
        audio_codec="aac",
        fps=30.0,
        is_hdr=False,
    )
    options = video_export.ExportOptions(
        mode="soft",
        track="source",
        resolution="1080p",
        aspect="source",
        codec="h264",
        encoder_engine="hardware",
        export_srt=False,
        write_chapters=False,
    )
    captured: list[list[str]] = []

    def fake_reader(cmd, duration, on_progress, cancel_event, *, nice_level=0):
        captured.append(list(cmd))
        return 1, "mock fail"

    monkeypatch.setattr(_platform, "system", lambda: "Darwin")
    monkeypatch.setattr(video_export, "_progress_reader", fake_reader)
    with pytest.raises(video_export.ExportError):
        video_export.run_export(
            media,
            [SubtitleCue(0.1, 1.0, "hi")],
            info,
            options,
            tmp_path / "out",
        )
    assert len(captured) >= 2, captured
    # Variant 1/2 都是软解回退变体，必须带 -pix_fmt yuv420p 与 bt709 color_primaries
    for fallback_cmd in captured[1:]:
        assert "-pix_fmt" in fallback_cmd
        assert "yuv420p" in fallback_cmd
        assert "-color_primaries" in fallback_cmd
        assert "bt709" in fallback_cmd

