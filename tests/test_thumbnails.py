"""最近打开封面：首帧优先，纯黑首帧才挑代表帧。"""

from __future__ import annotations

import shutil
import subprocess
from pathlib import Path

import pytest

from core.thumbnails import _frame_has_signal, thumbnail_for

pytestmark = [
    pytest.mark.needs_ffmpeg,
    pytest.mark.skipif(not shutil.which("ffmpeg"), reason="需要 ffmpeg"),
]


def make_clip(path: Path) -> Path:
    """1 秒纯黑 + 2 秒彩条：模拟「黑场淡入视频内容」。"""
    subprocess.run(
        [
            "ffmpeg", "-hide_banner", "-nostdin", "-y",
            "-f", "lavfi", "-i", "color=c=black:s=320x180:d=1",
            "-f", "lavfi", "-i", "testsrc=s=320x180:d=2",
            "-filter_complex", "[0:v][1:v]concat=n=2:v=1:a=0",
            "-pix_fmt", "yuv420p",
            str(path),
        ],
        check=True,
        capture_output=True,
        timeout=30,
    )
    return path


def test_thumbnail_skips_black_first_frame(tmp_path: Path) -> None:
    clip = make_clip(tmp_path / "clip.mp4")
    thumb = thumbnail_for(clip, tmp_path / "thumbs", width=320)
    assert thumb.is_file() and thumb.stat().st_size > 0
    # 首帧是纯黑，必须挑到有画面的代表帧
    assert _frame_has_signal(thumb) is True


def test_thumbnail_is_cached(tmp_path: Path) -> None:
    clip = make_clip(tmp_path / "clip.mp4")
    cache = tmp_path / "thumbs"
    first = thumbnail_for(clip, cache, width=320)
    second = thumbnail_for(clip, cache, width=320)
    assert first == second
    assert len(list(cache.glob("*.jpg"))) == 1


# ---------------------------------------------------------------------------
# 封面图缩略图（2026-12-13 · D2 断点①）
# ---------------------------------------------------------------------------


def _make_cover(path: Path, size: tuple[int, int] = (1201, 801)) -> Path:
    from PIL import Image

    Image.new("RGBA", size, (12, 200, 96, 128)).save(path)
    return path


def test_probe_image_size_returns_display_size(tmp_path: Path) -> None:
    from core.thumbnails import probe_image_size

    cover = _make_cover(tmp_path / "cover.png")
    assert probe_image_size(cover) == (1201, 801)


def test_probe_image_size_respects_exif_orientation(tmp_path: Path) -> None:
    """手机竖拍的封面图：像素是横的，显示要竖过来。"""
    from PIL import Image

    from core.thumbnails import probe_image_size

    cover = tmp_path / "rotated.jpg"
    image = Image.new("RGB", (400, 300), (30, 30, 30))
    exif = image.getexif()
    exif[274] = 6  # Orientation = 顺时针旋转 90°
    image.save(cover, "JPEG", exif=exif)
    assert probe_image_size(cover) == (300, 400)


def test_image_thumbnail_flattens_alpha_and_scales(tmp_path: Path) -> None:
    from PIL import Image

    from core.thumbnails import image_thumbnail_for

    cover = _make_cover(tmp_path / "cover.png")
    thumb = image_thumbnail_for(cover, tmp_path / "thumbs", width=320)
    with Image.open(thumb) as image:
        assert image.mode == "RGB"
        assert image.width == 320
        # 1201×801 → 320×213（等比，不放大原图）
        assert image.height == 213


def test_image_thumbnail_does_not_upscale(tmp_path: Path) -> None:
    from PIL import Image

    from core.thumbnails import image_thumbnail_for

    cover = _make_cover(tmp_path / "small.png", (200, 100))
    thumb = image_thumbnail_for(cover, tmp_path / "thumbs", width=480)
    with Image.open(thumb) as image:
        assert image.size == (200, 100)


def test_image_thumbnail_cache_invalidates_on_overwrite(tmp_path: Path) -> None:
    from core.thumbnails import image_thumbnail_for

    cover = _make_cover(tmp_path / "cover.png")
    cache = tmp_path / "thumbs"
    first = image_thumbnail_for(cover, cache, width=320)
    second = image_thumbnail_for(cover, cache, width=320)
    assert first == second
    # 原地覆盖同一张图（换了一张封面）：mtime / size 变化后必须重建。
    _make_cover(cover, (640, 480))
    third = image_thumbnail_for(cover, cache, width=320)
    assert third != first
