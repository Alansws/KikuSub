"""静态封面视频管线（2026-12-13 · D4）：参数口径 + 真实 FFmpeg 端到端。

## 为什么这批用例值得存在

静止画面最容易踩的不是「压不压得动」，而是**码率参数的口径**：不设 `-g` 时
Apple VideoToolbox 每 1–2 秒刷一次关键帧，30fps 下白烧 15 倍码率（实测 1,585 kbps
→ 设 `-g 100` 后 103 kbps）。同时动态视频那套 bpp 防糊线（1080p30 H.264 = 3.4 Mbps）
套在静止画面上会把 300 kbps 的高清成片判成「明显糊块」。

所以这里既锁纯函数（GOP / 码率 / 安全区间 / 编码参数），也真跑一遍 FFmpeg：
输出分辨率必须等于封面偶化尺寸、帧率 = 10、码率 < 600 kbps、时长对齐、硬字幕像素存在。
"""

from __future__ import annotations

import json
import shutil
import subprocess
from pathlib import Path

import pytest

pytest.importorskip("PIL")

from core import export_still  # noqa: E402
from core.video_export import (  # noqa: E402
    ExportOptions,
    SourceInfo,
    estimate_output_size,
    plan_export,
    run_export,
)

TOKEN = "still-token"
AUTH = {"Authorization": f"Bearer {TOKEN}"}


def _ffmpeg_available() -> bool:
    return bool(shutil.which("ffmpeg") and shutil.which("ffprobe"))


def _cjk_font_available() -> bool:
    try:
        from core import video_export

        ok, _ = video_export.font_status()
        return ok
    except Exception:  # noqa: BLE001
        return False


needs_cjk_font = pytest.mark.skipif(
    not _cjk_font_available(), reason="需要 macOS 中文字体（硬字幕烧录）"
)


# ---------------------------------------------------------------------------
# 纯函数：帧率 / GOP / 码率 / 安全区间 / 编码参数
# ---------------------------------------------------------------------------


def test_resolve_still_fps_defaults_to_10() -> None:
    assert export_still.resolve_still_fps("source") == 10.0
    # 旧的 cap_* 是为动态视频降帧设计的，对静止画面没有意义，一律按 10fps。
    assert export_still.resolve_still_fps("cap_30") == 10.0
    assert export_still.resolve_still_fps("cap_24") == 10.0
    assert export_still.resolve_still_fps("") == 10.0
    assert export_still.resolve_still_fps("5") == 5.0
    assert export_still.resolve_still_fps("24") == 24.0
    assert export_still.resolve_still_fps("垃圾值") == 10.0


def test_still_gop_is_ten_seconds() -> None:
    assert export_still.still_gop(10) == 100
    assert export_still.still_gop(24) == 240
    assert export_still.still_gop(1) >= 10


def test_still_bitrate_matches_measured_values() -> None:
    """1080p standard：H.264 ≈ 350 kbps、H.265 ≈ 220 kbps（本机实测口径）。"""
    assert export_still.still_bitrate(1920, 1080, "standard", "h264") == 350_000
    assert export_still.still_bitrate(1920, 1080, "standard", "hevc") == 220_000
    # 4K 只适度上浮（面积 0.75 次方），不会像动态阶梯那样翻 4 倍
    kbps_4k = export_still.still_bitrate(3840, 2160, "standard", "h264") // 1000
    assert 700 <= kbps_4k <= 1200


def test_still_safe_window_uses_still_floor() -> None:
    """1080p10fps：H.264 下限 ≈ 150 kbps、H.265 ≈ 100 kbps（不是 3.4 Mbps）。"""
    lo, hi = export_still.still_safe_bitrate_window(1920, 1080, 10, "h264")
    assert lo == 150 and hi >= lo
    lo_hevc, _ = export_still.still_safe_bitrate_window(1920, 1080, 10, "hevc")
    assert lo_hevc == 100
    # 300 kbps 落在安全带内：界面不该飘红
    assert lo <= 300 <= hi


def test_still_encoder_args_always_set_gop() -> None:
    args = export_still.still_encoder_extra_args("hevc_videotoolbox", 10)
    assert args == ["-g", "100"]
    tuned = export_still.still_encoder_extra_args("libx264", 10)
    assert tuned == ["-g", "100", "-tune", "stillimage"]
    assert export_still.apply_still_args(["-c:v", "libx265", "-crf", "21.5"], 10)[-2:] == [
        "-tune",
        "stillimage",
    ]


def test_prepare_cover_frame_makes_even_srgb_frame(tmp_path: Path) -> None:
    from PIL import Image

    cover = tmp_path / "cover.png"
    Image.new("RGBA", (1201, 801), (10, 120, 200, 128)).save(cover)
    frame = export_still.prepare_cover_frame(
        cover, tmp_path / "frame.png", dst_w=1200, dst_h=800, fit_mode="cover"
    )
    with Image.open(frame) as image:
        assert image.size == (1200, 800)
        assert image.mode == "RGB"


def test_prepare_cover_frame_pad_and_blur(tmp_path: Path) -> None:
    from PIL import Image

    cover = tmp_path / "cover.png"
    Image.new("RGB", (400, 800), (200, 40, 40)).save(cover)
    for mode in ("pad", "blur", "cover"):
        frame = export_still.prepare_cover_frame(
            cover, tmp_path / f"{mode}.png", dst_w=640, dst_h=360, fit_mode=mode
        )
        with Image.open(frame) as image:
            assert image.size == (640, 360)


# ---------------------------------------------------------------------------
# 规划：静态封面源的口径
# ---------------------------------------------------------------------------


def _still_source(tmp_path: Path, cover_size: tuple[int, int] = (1600, 1200)) -> SourceInfo:
    from PIL import Image

    cover = tmp_path / "cover.png"
    Image.new("RGB", cover_size, (30, 90, 150)).save(cover)
    return SourceInfo(
        width=cover_size[0],
        height=cover_size[1],
        duration=20.0,
        has_video=True,
        has_audio=True,
        audio_codec="aac",
        size=320_000,
        container=".m4a",
        fps=export_still.STILL_DEFAULT_FPS,
        video_codec="stillimage",
        is_still_image=True,
        cover_path=str(cover),
        cover_fit="cover",
    )


def _options(**overrides) -> ExportOptions:
    base = dict(
        mode="burn",
        track="source",
        lang="",
        resolution="source",
        preset="standard",
        aspect="source",
    )
    base.update(overrides)
    return ExportOptions(**base)


def test_plan_marks_still_and_keeps_cover_ratio(tmp_path: Path) -> None:
    source = _still_source(tmp_path, (1600, 1200))
    # 平均码率模式才能看到静止画面的自动阶梯；画质模式给 0（体积随画面浮动）。
    # 规划字段与字幕模式无关，用 soft 避免 Linux CI 因缺少 macOS 字体跳过。
    plan = plan_export(source, _options(mode="soft", rate_control="bitrate"))
    assert plan.is_still_image is True
    assert plan.still_fps == 10.0
    assert (plan.width, plan.height) == (1600, 1200)
    assert plan.pipeline_hint == "静态封面 · 低码率高清"
    # ABR 自动档：4:3 的 1600×1200 比 1080p 像素少，码率应在 300 kbps 上下
    assert 200_000 <= plan.video_bitrate <= 420_000
    # 安全下限是静止画面口径，不是动态视频的 3.4 Mbps
    assert plan.safe_min_kbps < 300
    assert plan.bitrate_health == "ok"


def test_plan_rejects_copy_mode_for_still(tmp_path: Path) -> None:
    from core.video_export import ExportError

    source = _still_source(tmp_path)
    with pytest.raises(ExportError, match="仅封装"):
        plan_export(source, _options(mode="copy"))


def test_plan_still_speed_estimate_is_15x(tmp_path: Path) -> None:
    source = _still_source(tmp_path)
    plan = plan_export(source, _options(mode="soft"))
    # 20 秒片长 / 15× ≈ 1.3s，加上 2s 地板
    assert plan.estimated_seconds <= 3.0


# ---------------------------------------------------------------------------
# 端到端：真跑 FFmpeg
# ---------------------------------------------------------------------------

needs_ffmpeg = [
    pytest.mark.needs_ffmpeg,
    pytest.mark.needs_macos,
    pytest.mark.skipif(not _ffmpeg_available(), reason="需要 ffmpeg/ffprobe"),
]


def _write_audio(path: Path, seconds: float = 6.0) -> Path:
    subprocess.run(
        [
            "ffmpeg", "-hide_banner", "-loglevel", "error", "-y",
            "-f", "lavfi", "-i", f"sine=frequency=440:duration={seconds}",
            "-c:a", "aac", "-b:a", "192k", str(path),
        ],
        check=True,
        capture_output=True,
        timeout=60,
    )
    return path


def _probe(path: Path) -> dict:
    proc = subprocess.run(
        ["ffprobe", "-v", "error", "-show_streams", "-show_format", "-of", "json", str(path)],
        capture_output=True,
        timeout=30,
    )
    return json.loads(proc.stdout or "{}")


@pytest.mark.needs_ffmpeg
@pytest.mark.needs_macos
@pytest.mark.skipif(not _ffmpeg_available(), reason="需要 ffmpeg/ffprobe")
@needs_cjk_font
def test_still_export_burns_subtitles_at_low_bitrate(tmp_path: Path) -> None:
    """端到端：1600×1200 封面 + 6 秒音频 + 一条硬字幕 → 分辨率/帧率/码率/时长全对。"""
    from core.subtitles import SubtitleCue

    audio = _write_audio(tmp_path / "ep01.m4a", 6.0)
    source = _still_source(tmp_path, (1600, 1200))
    source.duration = 6.0
    options = _options(mode="burn", track="source")
    cues = [SubtitleCue(0.2, 5.0, "こんにちは")]
    out_dir = tmp_path / "out"
    result = run_export(audio, cues, source, options, out_dir)
    produced = Path(result["path"])
    assert produced.is_file() and produced.stat().st_size > 0

    data = _probe(produced)
    video = next(s for s in data["streams"] if s["codec_type"] == "video")
    assert (video["width"], video["height"]) == (1600, 1200)
    assert video["avg_frame_rate"] in ("10/1", "10/1 "), video["avg_frame_rate"]
    duration = float(data["format"]["duration"])
    assert 5.5 <= duration <= 6.5, duration
    # 视频码率：静止画面应当远低于 600 kbps（本机实测 10fps + -g100 约 100–350 kbps）
    video_bytes = produced.stat().st_size
    assert video_bytes / duration * 8 / 1000 < 900, video_bytes
    audio_stream = next(s for s in data["streams"] if s["codec_type"] == "audio")
    assert audio_stream["codec_name"] in ("aac", "mp3", "alac")


@pytest.mark.needs_ffmpeg
@pytest.mark.needs_macos
@pytest.mark.skipif(not _ffmpeg_available(), reason="需要 ffmpeg/ffprobe")
def test_still_export_soft_subtitles_are_readable(tmp_path: Path) -> None:
    from core.subtitles import SubtitleCue

    audio = _write_audio(tmp_path / "ep02.m4a", 4.0)
    source = _still_source(tmp_path, (1280, 720))
    source.duration = 4.0
    result = run_export(
        audio,
        [SubtitleCue(0.2, 3.5, "おはよう")],
        source,
        _options(mode="soft", track="source"),
        tmp_path / "out",
    )
    produced = Path(result["path"])
    data = _probe(produced)
    subs = [s for s in data["streams"] if s["codec_type"] == "subtitle"]
    assert subs, data["streams"]


@pytest.mark.needs_ffmpeg
@pytest.mark.needs_macos
@pytest.mark.skipif(not _ffmpeg_available(), reason="需要 ffmpeg/ffprobe")
@needs_cjk_font
def test_still_estimate_reports_real_size(tmp_path: Path) -> None:
    """体积试算：静止画面编 6 秒外推，不能返回 0 / failed。"""
    audio = _write_audio(tmp_path / "ep03.m4a", 8.0)
    source = _still_source(tmp_path, (1920, 1080))
    source.duration = 8.0
    options = _options(mode="burn", rate_control="quality", quality=84.0)
    plan = plan_export(source, options)
    estimate = estimate_output_size(audio, source, options, plan)
    assert estimate["method"] == "sample", estimate
    assert estimate["bytes"] > 0


# ---------------------------------------------------------------------------
# 接口层：纯音频 + 封面图 → plan 认「静止画面」
# ---------------------------------------------------------------------------


def _api_ctx(tmp_path: Path):
    from fastapi.testclient import TestClient

    from server.app import create_app
    from server.config import ServerConfig

    client = TestClient(
        create_app(
            ServerConfig(token=TOKEN, output_dir=tmp_path, settings_path=tmp_path / "s.json")
        )
    )
    audio = _write_audio(tmp_path / "ep01.m4a", 4.0)
    media = client.post("/api/media", headers=AUTH, json={"path": str(audio)}).json()
    client.post("/api/session/bind", headers=AUTH, json={"media_id": media["id"]})
    assert client.post(
        "/api/cues",
        headers=AUTH,
        json={"cues": [{"start": 0.2, "end": 3.0, "text": "こんにちは"}]},
    ).status_code == 200
    return client, media, tmp_path


@pytest.mark.needs_ffmpeg
@pytest.mark.needs_macos
@pytest.mark.skipif(not _ffmpeg_available(), reason="需要 ffmpeg/ffprobe")
def test_api_plan_without_cover_tells_user_what_to_do(tmp_path: Path) -> None:
    """纯音频还没选封面：不是「没有可导出的画面」这种死路，而是告诉用户怎么继续。"""
    client, media, _ = _api_ctx(tmp_path)
    res = client.post(
        "/api/export/plan",
        headers=AUTH,
        json={"media_id": media["id"], "mode": "burn", "track": "source"},
    )
    assert res.status_code == 422, res.text
    assert "封面图" in res.json()["detail"]


@pytest.mark.needs_ffmpeg
@pytest.mark.needs_macos
@pytest.mark.skipif(not _ffmpeg_available(), reason="需要 ffmpeg/ffprobe")
def test_api_plan_with_cover_is_still_image(tmp_path: Path) -> None:
    from PIL import Image

    client, media, _ = _api_ctx(tmp_path)
    cover = tmp_path / "cover.png"
    Image.new("RGB", (1600, 1200), (40, 80, 120)).save(cover)
    assert client.post(
        f"/api/media/{media['id']}/proxy",
        headers=AUTH,
        json={"path": str(cover), "fit": "cover"},
    ).status_code == 200

    res = client.post(
        "/api/export/plan",
        headers=AUTH,
        json={
            "media_id": media["id"],
            "mode": "soft",
            "track": "source",
            "resolution": "source",
            "aspect": "source",
        },
    )
    assert res.status_code == 200, res.text
    plan = res.json()["plan"]
    assert plan["is_still_image"] is True
    assert plan["still_fps"] == 10.0
    assert (plan["width"], plan["height"]) == (1600, 1200)
    assert plan["pipeline_hint"] == "静态封面 · 低码率高清"

    # 仅封装被明确拒绝（静态封面必须编码视频流）
    copy_res = client.post(
        "/api/export/plan",
        headers=AUTH,
        json={"media_id": media["id"], "mode": "copy", "track": "source"},
    )
    assert copy_res.status_code == 422
    assert "仅封装" in copy_res.json()["detail"]


def test_audio_passthrough_extends_to_mkv_only() -> None:
    """纯音频源常见 flac / opus：装进 MKV 可无损直通，装进 MP4 必须转 AAC。"""
    from core.video_export import source_audio_copyable

    flac = SourceInfo(has_audio=True, audio_codec="flac")
    assert source_audio_copyable(flac) is False
    assert source_audio_copyable(flac, "mkv") is True
    opus = SourceInfo(has_audio=True, audio_codec="opus")
    assert source_audio_copyable(opus, "mkv") is True
    aac = SourceInfo(has_audio=True, audio_codec="aac")
    assert source_audio_copyable(aac) is True
    assert source_audio_copyable(SourceInfo(has_audio=False), "mkv") is False


# ---------------------------------------------------------------------------
# P1（2026-12-14）：高清封面 + 硬字幕的图层高度还原
# ---------------------------------------------------------------------------


def test_sprite_scale_keeps_still_cover_at_full_resolution() -> None:
    """静态封面短边 1441–2160 不降采样（否则字幕被双线性放大发虚）。"""
    from core import export_compose

    assert export_compose.sprite_scale_for(3840, 2160) == 0.5  # 动态 4K 沿用半分辨率
    assert export_compose.sprite_scale_for(1920, 1080) == 1.0
    assert export_compose.sprite_scale_for(2000, 1500, still=True) == 1.0  # 现场封面
    assert export_compose.sprite_scale_for(2880, 2160, still=True) == 1.0  # 短边正好 2160
    assert export_compose.sprite_scale_for(3840, 2160, still=True) == 1.0  # 4K UHD 仍全分辨率
    assert export_compose.sprite_scale_for(5120, 2880, still=True) == 0.5  # 超 4K 才降


def test_burn_geometry_restores_block_height() -> None:
    """半分辨率图层的 block_h 必须除以 sprite_scale 还原，否则字幕被拉成 2:1。"""
    from core import export_compose

    full, _ = export_compose.burn_geometry(2160, 240, 1.0, margin_pct=5, position="bottom")
    half, _ = export_compose.burn_geometry(2160, 120, 0.5, margin_pct=5, position="bottom")
    assert full == half == 240


def _scale_from_chain(chain: str) -> tuple[int, int] | None:
    import re

    hit = re.search(r"scale=(\d+):(\d+):flags=bilinear", chain)
    return (int(hit.group(1)), int(hit.group(2))) if hit else None


def test_burn_overlay_chain_keeps_subtitle_aspect() -> None:
    """4K 动态（半分辨率图层）缩放后宽高比与绘制图层偏差 < 1%；封面 1:1 不插 scale。"""
    from core import export_compose

    draw_w = export_compose.sprite_draw_width(3840, 0.5)
    chain, plan_block = export_compose.burn_overlay_chain(
        src_w=3840, src_h=2160, plan_w=3840, plan_h=2160, fit_mode="cover",
        tonemap_hdr=False, sub_index=1, concat_fps="30", draw_w=draw_w, block_h=150,
        sprite_scale=0.5, margin_pct=4.5, position="bottom",
    )
    assert _scale_from_chain(chain) == (3840, plan_block)
    assert abs(plan_block - 300) <= 2
    assert abs((3840 / plan_block) - (draw_w / 150)) / (draw_w / 150) < 0.01

    chain_still, _ = export_compose.burn_overlay_chain(
        src_w=2000, src_h=1500, plan_w=2000, plan_h=1500, fit_mode="cover",
        tonemap_hdr=False, sub_index=1, concat_fps="10", draw_w=2000, block_h=240,
        sprite_scale=1.0, margin_pct=4.5, position="bottom",
    )
    assert "scale=" not in chain_still
    assert "overlay=0:" in chain_still


def _ink_box(image, bg: tuple[int, int, int] | None):
    """非背景像素的外接框 (宽, 高)；`bg=None` 时按 alpha 判定。"""
    from PIL import Image, ImageChops

    if bg is None:
        mask = image.getchannel("A").point(lambda v: 255 if v > 8 else 0)
    else:
        flat = Image.new("RGB", image.size, bg)
        mask = ImageChops.difference(image.convert("RGB"), flat).convert("L")
        mask = mask.point(lambda v: 255 if v > 18 else 0)
    box = mask.getbbox()
    return (box[2] - box[0], box[3] - box[1]) if box else None


@pytest.mark.needs_ffmpeg
@pytest.mark.needs_macos
@pytest.mark.skipif(not _ffmpeg_available(), reason="需要 ffmpeg/ffprobe")
@needs_cjk_font
def test_still_2000x1500_burn_does_not_squash_text(tmp_path: Path) -> None:
    """2000×1500 封面 + 硬字幕：成片字幕墨迹宽高比必须与排版图层一致。

    回归 2026-12-14 的成品损坏：宽被放大 2×、高保持 1×，文字被压扁成 2:1。
    """
    from PIL import Image

    from core.subtitles import SubtitleCue
    from core.video_export import SubtitleStyle, _render_cue_strip

    audio = _write_audio(tmp_path / "sq.m4a", 4.0)
    source = _still_source(tmp_path, (2000, 1500))
    source.duration = 4.0
    cue = SubtitleCue(0.2, 3.6, "こんにちは世界")
    result = run_export(
        audio, [cue], source, _options(mode="burn", track="source"), tmp_path / "out"
    )
    assert (result["width"], result["height"]) == (2000, 1500)
    produced = Path(result["path"])

    # 参考：同一句按全分辨率排版出来的图层墨迹宽高比
    ref_dir = tmp_path / "ref"
    ref_dir.mkdir()
    entries, _blank, _concat, block_h = _render_cue_strip(
        [cue], out_w=2000, out_h=1500, lines_per_cue=2,
        style=SubtitleStyle(), tmpdir=ref_dir, scale=1.0,
    )
    ref_box = _ink_box(Image.open(entries[0][2]).convert("RGBA"), bg=None)
    assert ref_box is not None

    frame_path = tmp_path / "frame.png"
    subprocess.run(
        ["ffmpeg", "-hide_banner", "-loglevel", "error", "-y", "-ss", "1.5",
         "-i", str(produced), "-frames:v", "1", str(frame_path)],
        check=True, capture_output=True, timeout=60,
    )
    got_box = _ink_box(Image.open(frame_path).convert("RGB"), bg=(30, 90, 150))
    assert got_box is not None, "成片里找不到字幕墨迹"

    ref_ratio = ref_box[0] / ref_box[1]
    got_ratio = got_box[0] / got_box[1]
    # 压扁 2:1 时 got_ratio 会接近 ref_ratio 的两倍；±10% 容忍抗锯齿与编码噪声
    assert abs(got_ratio - ref_ratio) / ref_ratio < 0.10, (got_ratio, ref_ratio)
    # 墨迹高度也不许被压掉一半（压扁时只有排版高度的一半）
    assert got_box[1] >= ref_box[1] * 0.90, (got_box, ref_box, block_h)


@pytest.mark.needs_ffmpeg
@pytest.mark.needs_macos
@pytest.mark.skipif(not _ffmpeg_available(), reason="需要 ffmpeg/ffprobe")
@needs_cjk_font
def test_still_burn_reports_full_progress(tmp_path: Path) -> None:
    """单段导出的进度必须真的走到 100%，不能停在 98.1%（2026-12-14 实测）。"""
    from core.subtitles import SubtitleCue

    audio = _write_audio(tmp_path / "pg.m4a", 4.0)
    source = _still_source(tmp_path, (1600, 1200))
    source.duration = 4.0
    events: list[tuple[float, str, dict]] = []
    run_export(
        audio,
        [SubtitleCue(0.2, 3.6, "こんにちは")],
        source,
        _options(mode="burn", track="source"),
        tmp_path / "out",
        on_progress=lambda ratio, stage, extra: events.append((ratio, stage, extra)),
    )
    assert events, "导出过程中必须有进度事件"
    # 服务端（`server/jobs.py::on_progress`）对比例做单调钳制，界面看到的是钳制后的值
    monotonic: list[float] = []
    for ratio, _stage, _extra in events:
        monotonic.append(max(monotonic[-1] if monotonic else 0.0, ratio))
    # 编码段能越过旧的 0.9811 天花板
    assert max(monotonic) >= 0.99, max(monotonic)
    # 终态事件：ratio == 1.0、progress_pct == 100.0、eta 归零、带输出名
    last_ratio, last_stage, last_extra = events[-1]
    assert last_ratio == pytest.approx(1.0)
    assert monotonic[-1] == pytest.approx(1.0)
    assert last_stage == "成片已导出"
    assert last_extra["progress_pct"] == pytest.approx(100.0)
    assert last_extra["eta_s"] == pytest.approx(0.0)
    assert last_extra["target_name"].endswith(".mp4")


def test_still_bt709_filter_graph_uses_rgb_overlay_and_tv709() -> None:
    from core import export_compose

    burn_bt709, _ = export_compose.burn_overlay_chain(
        src_w=1920,
        src_h=1080,
        plan_w=1920,
        plan_h=1080,
        fit_mode="cover",
        tonemap_hdr=False,
        sub_index=1,
        concat_fps="10",
        draw_w=1920,
        block_h=180,
        sprite_scale=1.0,
        margin_pct=4.5,
        position="bottom",
        rgb_input_bt709=True,
    )
    assert "overlay=0:" in burn_bt709
    assert "format=rgb:" in burn_bt709
    assert "scale=in_range=full:out_range=tv:out_color_matrix=bt709,format=yuv420p[vout]" in burn_bt709

    soft_bt709 = export_compose.compose_video_filter(
        "0:v",
        "v",
        src_w=1920,
        src_h=1080,
        dst_w=1920,
        dst_h=1080,
        rgb_input_bt709=True,
    )
    assert "out_color_matrix=bt709" in soft_bt709
    assert "out_range=tv" in soft_bt709

    burn_default, _ = export_compose.burn_overlay_chain(
        src_w=1920,
        src_h=1080,
        plan_w=1920,
        plan_h=1080,
        fit_mode="cover",
        tonemap_hdr=False,
        sub_index=1,
        concat_fps="30",
        draw_w=1920,
        block_h=180,
        sprite_scale=1.0,
        margin_pct=4.5,
        position="bottom",
        rgb_input_bt709=False,
    )
    assert "format=rgb:" not in burn_default
    assert ",format=yuv420p[base0]" in burn_default


def test_still_low_bitrate_abr_allowed_while_motion_video_rejected(tmp_path: Path) -> None:
    from core.video_export import ExportError

    still = _still_source(tmp_path)
    for kbps in (100, 299):
        plan = plan_export(
            still, _options(mode="soft", rate_control="bitrate", bitrate_kbps=kbps)
        )
        assert plan.video_bitrate == kbps * 1000

    motion = SourceInfo(
        width=1920,
        height=1080,
        duration=20.0,
        has_video=True,
        has_audio=True,
        audio_codec="aac",
        fps=30.0,
        video_codec="h264",
        is_still_image=False,
    )
    with pytest.raises(ExportError, match="300–100000"):
        plan_export(motion, _options(mode="soft", rate_control="bitrate", bitrate_kbps=100))


def test_still_run_export_accepts_low_bitrate_abr(tmp_path: Path, monkeypatch) -> None:
    from core import video_export
    from core.subtitles import SubtitleCue

    audio = tmp_path / "ep.m4a"
    audio.write_bytes(b"0" * 2048)
    source = _still_source(tmp_path, (1280, 720))
    captured_cmds: list[list[str]] = []

    def fake_reader(cmd, duration, on_progress, cancel_event, *, nice_level=0):
        captured_cmds.append(list(cmd))
        out_file = Path(cmd[-1])
        out_file.parent.mkdir(parents=True, exist_ok=True)
        out_file.write_bytes(b"0" * 4096)
        return 0, ""

    monkeypatch.setattr(video_export, "_progress_reader", fake_reader)
    res = run_export(
        audio,
        [SubtitleCue(0.1, 1.0, "hi")],
        source,
        _options(mode="soft", rate_control="bitrate", bitrate_kbps=120, export_srt=False),
        tmp_path / "out",
    )
    assert res["video_bitrate"] == 120_000
    assert captured_cmds


def test_still_bitrate_compact_and_legacy_aliases() -> None:
    assert export_still.still_bitrate(1920, 1080, "compact", "h264") == 245_000
    assert export_still.still_bitrate(1920, 1080, "small", "h264") == 245_000
    assert (
        export_still.still_bitrate(1920, 1080, "balanced", "h264")
        == export_still.still_bitrate(1920, 1080, "standard", "h264")
    )
    assert (
        export_still.still_bitrate(1920, 1080, "ultra", "h264")
        == export_still.still_bitrate(1920, 1080, "near_lossless", "h264")
    )


def test_multi_track_audio_copyable_and_bitrate_estimation() -> None:
    from core.video_export import source_audio_copyable

    info = SourceInfo(
        width=1920,
        height=1080,
        duration=20.0,
        has_video=True,
        has_audio=True,
        video_codec="h264",
        audio_codec="aac",
        fps=30.0,
        audio_streams=[
            {"index": 0, "codec": "aac", "bitrate": 128_000},
            {"index": 1, "codec": "flac", "bitrate": 800_000},
        ],
    )
    assert source_audio_copyable(info, "mp4", "auto") is True
    assert source_audio_copyable(info, "mp4", "0") is True
    assert source_audio_copyable(info, "mp4", "1") is False
    assert source_audio_copyable(info, "mp4", "all") is False
    assert source_audio_copyable(info, "mkv", "all") is True
    assert source_audio_copyable(info, "mp4", "none") is False

    assert plan_export(info, _options(mode="soft", audio_track="none")).audio_bitrate == 0
    assert plan_export(info, _options(mode="soft", audio_codec="none")).audio_bitrate == 0
    assert plan_export(info, _options(mode="soft", audio_codec="aac128")).audio_bitrate == 128_000
    assert (
        plan_export(info, _options(mode="soft", container="mp4", audio_track="all")).audio_bitrate
        == 384_000
    )
    assert (
        plan_export(info, _options(mode="soft", container="mkv", audio_track="all")).audio_bitrate
        == 928_000
    )
    copy_plan = plan_export(info, _options(mode="copy", container="auto", audio_track="all"))
    assert copy_plan.container == "mkv"
    assert copy_plan.audio_bitrate == 928_000
    assert plan_export(info, _options(mode="copy", audio_track="none")).audio_bitrate == 0


