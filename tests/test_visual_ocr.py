"""Step 1.2：视觉画面文字分段定位与高清代表帧 OCR 纯内核回归测试。"""

from __future__ import annotations

import subprocess
import sys
from pathlib import Path

import pytest

from core import ai_client, ai_vision, evidence_frames, visual_ocr
from core.transcribe import SubtitleCue

REPO_ROOT = Path(__file__).resolve().parent.parent


def _make_pgm(width: int, height: int, pixels: bytes) -> bytes:
    header = f"P5\n{width} {height}\n255\n".encode("ascii")
    return header + pixels


def _blank_pgm(width: int = 80, height: int = 45, level: int = 0) -> bytes:
    return _make_pgm(width, height, bytes([level]) * (width * height))


def _card_pgm(
    width: int = 80,
    height: int = 45,
    *,
    band_row: int = 20,
    brightness: int = 230,
    bg: int = 0,
) -> bytes:
    """在纯黑背景的指定行画一条白字模拟块，用于模拟黑底白字提示卡 / 标题卡。"""
    buf = bytearray([bg] * (width * height))
    for r in range(max(0, band_row), min(height, band_row + 4)):
        for c in range(10, width - 10):
            if (c + r) % 2 == 0:
                buf[r * width + c] = brightness
    return _make_pgm(width, height, bytes(buf))


def _moving_pgm(frame_idx: int, width: int = 80, height: int = 45) -> bytes:
    """生成每帧大面积平移的动态画面，用于验证动态场景不会误判为静态文字卡。"""
    buf = bytearray(width * height)
    shift = (frame_idx * 17) % width
    for r in range(height):
        for c in range(width):
            val = ((c + shift) * 5 + r * 3) % 240
            buf[r * width + c] = val
    return _make_pgm(width, height, bytes(buf))


# --------------------------------------------------------------------------- PGM 解析


def test_parse_pgm_frame_with_comments_and_errors():
    raw = b"P5\n# created by test\n4 2\n255\n\x00\x10\x20\x30\x40\x50\x60\x70"
    w, h, data = evidence_frames.parse_pgm_frame(raw)
    assert (w, h) == (4, 2)
    assert data == b"\x00\x10\x20\x30\x40\x50\x60\x70"

    with pytest.raises(ValueError):
        evidence_frames.parse_pgm_frame(b"P2\n4 2\n255\n")
    with pytest.raises(ValueError):
        evidence_frames.parse_pgm_frame(b"P5\n4 2\n255\n\x00\x01")


# --------------------------------------------------------------------------- Stage 1：静态段切分


def test_detect_static_segments_single_notice_card_with_fades():
    # 模拟 29.0s - 48.5s（步长 0.5s）：
    # 29.0-32.0 黑屏；32.5 淡入；33.0-45.5 静态提示卡；46.0 淡出；46.5-48.5 黑屏
    timestamps = [round(29.0 + i * 0.5, 2) for i in range(40)]
    thumbs: list[bytes] = []
    for t in timestamps:
        if t < 32.5 or t > 46.0:
            thumbs.append(_blank_pgm(level=2))
        elif t == 32.5 or t == 46.0:
            thumbs.append(_card_pgm(band_row=20, brightness=110))
        else:
            thumbs.append(_card_pgm(band_row=20, brightness=230))

    segs = visual_ocr.detect_static_segments(
        thumbs,
        timestamps,
        window_start=28.89,
        window_end=48.84,
    )
    assert len(segs) == 1
    seg = segs[0]
    # 左侧淡入帧 110/230 = 47.8% < 75%，停在 t=33.0 → 中点 32.75；右侧淡出帧仍吸收到 46.25
    assert seg.start == pytest.approx(32.75, abs=0.01)
    assert seg.end == pytest.approx(46.25, abs=0.01)
    # 采样点必须落在稳定平台中点
    assert 37.0 <= seg.sample_at <= 41.0


def test_detect_static_segments_three_consecutive_title_cards():
    # 模拟片头 0.0-23.5s 连续三张不同位置的白字黑底标题卡（中间直接切卡或短黑帧）
    timestamps = [round(i * 0.5, 2) for i in range(48)]
    thumbs: list[bytes] = []
    for t in timestamps:
        if t < 1.0 or t >= 22.5:
            thumbs.append(_blank_pgm())
        elif t < 7.5:
            thumbs.append(_card_pgm(band_row=10, brightness=235))
        elif t < 8.0:
            thumbs.append(_blank_pgm())
        elif t < 15.0:
            thumbs.append(_card_pgm(band_row=22, brightness=235))
        else:
            # 直接硬切到第三张卡（无黑帧）
            thumbs.append(_card_pgm(band_row=34, brightness=235))

    segs = visual_ocr.detect_static_segments(thumbs, timestamps, window_start=0.0, window_end=23.6)
    assert len(segs) == 3
    assert segs[0].start < 1.5 and segs[0].end <= 8.0
    assert segs[1].start >= 7.5 and segs[1].end <= 15.2
    assert segs[2].start >= 14.5 and segs[2].end >= 22.0


def test_detect_static_segments_returns_empty_on_continuous_motion():
    timestamps = [round(i * 0.5, 2) for i in range(20)]
    thumbs = [_moving_pgm(i) for i in range(20)]
    segs = visual_ocr.detect_static_segments(thumbs, timestamps)
    assert segs == []


# --------------------------------------------------------------------------- Stage 2 & 3：合并与防碰撞


def test_merge_adjacent_ocr_segments_merges_same_text_and_filters_none():
    segs = [
        visual_ocr.OcrSegment(
            start=1.0,
            end=4.0,
            text="この作品はバイノーラル録音です。",
            lines=("この作品はバイノーラル録音です。",),
            text_kind="notice",
            language="ja",
            confidence=0.88,
            sample_at=2.5,
        ),
        visual_ocr.OcrSegment(
            start=4.4,
            end=8.2,
            text="この作品はバイノーラル録音です",
            lines=("この作品はバイノーラル録音です",),
            text_kind="notice",
            language="ja",
            confidence=0.95,
            sample_at=6.3,
        ),
        visual_ocr.OcrSegment(
            start=9.0,
            end=11.0,
            text="WATERMARK",
            lines=("WATERMARK",),
            text_kind="none",
            language="en",
            confidence=0.9,
            sample_at=10.0,
        ),
        visual_ocr.OcrSegment(
            start=11.5,
            end=15.0,
            text="制作 〇〇スタジオ",
            lines=("制作 〇〇スタジオ",),
            text_kind="title_card",
            language="ja",
            confidence=0.92,
            sample_at=13.2,
        ),
    ]
    merged = visual_ocr.merge_adjacent_ocr_segments(segs)
    assert len(merged) == 2
    assert merged[0].start == 1.0 and merged[0].end == 8.2
    assert merged[0].confidence == 0.95
    assert merged[1].text == "制作 〇〇スタジオ"


def test_build_non_overlapping_cues_respects_existing_audio_and_prefix():
    existing = [
        SubtitleCue(start=10.0, end=12.5, text="こんにちは"),
        SubtitleCue(start=20.0, end=28.0, text="長いセリフ"),
    ]
    segs = [
        # 边界轻微重叠（12.4 < 12.5），应向空档内缩到 12.55，不覆盖口语
        visual_ocr.OcrSegment(
            start=12.4,
            end=16.0,
            text="双声道提示",
            lines=("双声道提示",),
            text_kind="notice",
            language="zh",
            confidence=0.94,
            sample_at=14.2,
        ),
        # 完全被已有口语 20.0–28.0 覆盖，应安全跳过
        visual_ocr.OcrSegment(
            start=21.0,
            end=26.0,
            text="背景招牌",
            lines=("背景招牌",),
            text_kind="sign",
            language="ja",
            confidence=0.8,
            sample_at=23.5,
        ),
    ]
    # 默认不加前缀（已确认默认值 #1）
    entries, skipped = visual_ocr.build_non_overlapping_cues(segs, existing)
    assert skipped == 1
    assert len(entries) == 1
    assert entries[0]["start"] == pytest.approx(12.55, abs=0.01)
    assert entries[0]["end"] == pytest.approx(16.0, abs=0.01)
    assert entries[0]["text"] == "双声道提示"

    # 可选前缀
    prefixed, skipped2 = visual_ocr.build_non_overlapping_cues(segs, existing, prefix="【画面】")
    assert skipped2 == 1
    assert prefixed[0]["text"] == "【画面】双声道提示"


# --------------------------------------------------------------------------- 空占位块与原地替换（T1）


def test_build_non_overlapping_cues_ignores_empty_placeholder_cues():
    """空占位块不能拦住画面文字（2026-12-14 实测：整段被扣空，inserted=0）。"""
    existing = [
        SubtitleCue(start=10.0, end=12.0, text="おはよう"),
        SubtitleCue(start=299.0, end=329.0, text="   "),
        SubtitleCue(start=330.0, end=333.0, text="ありがとう"),
    ]
    segs = [
        visual_ocr.OcrSegment(
            start=300.0,
            end=304.5,
            text="カード1",
            lines=("カード1",),
            text_kind="notice",
            language="ja",
            confidence=0.9,
            sample_at=302.0,
        ),
        visual_ocr.OcrSegment(
            start=305.0,
            end=310.5,
            text="カード2",
            lines=("カード2",),
            text_kind="notice",
            language="ja",
            confidence=0.9,
            sample_at=307.0,
        ),
    ]
    entries, skipped = visual_ocr.build_non_overlapping_cues(segs, existing)
    assert skipped == 0
    assert [e["text"] for e in entries] == ["カード1", "カード2"]
    # 空块不再把整段扣空：起止时间原样保留
    assert entries[0]["start"] == pytest.approx(300.0)
    assert entries[1]["end"] == pytest.approx(310.5)


def test_build_non_overlapping_cues_still_avoids_non_empty_speech():
    """空块放行，但非空口语仍严格避让（铁律不变）。"""
    existing = [
        SubtitleCue(start=299.0, end=329.0, text=""),  # 空占位
        SubtitleCue(start=305.0, end=310.0, text="長いセリフ"),  # 非空口语
    ]
    segs = [
        visual_ocr.OcrSegment(
            start=306.0,
            end=309.0,
            text="背景招牌",
            lines=("背景招牌",),
            text_kind="sign",
            language="ja",
            confidence=0.8,
            sample_at=307.5,
        )
    ]
    entries, skipped = visual_ocr.build_non_overlapping_cues(segs, existing)
    assert entries == []
    assert skipped == 1


def test_merge_ocr_segments_into_cues_replaces_empty_placeholder():
    existing = [
        SubtitleCue(start=10.0, end=12.0, text="おはよう"),
        SubtitleCue(start=299.0, end=329.0, text=""),
        SubtitleCue(start=330.0, end=333.0, text="ありがとう"),
    ]
    raw = [
        {"start": 299.75 + i * 6.0, "end": 304.75 + i * 6.0, "text": f"カード{i + 1}"}
        for i in range(5)
    ]
    merged, inserted, replaced = visual_ocr.merge_ocr_segments_into_cues(
        existing, raw, range_start=299.0, range_end=329.0
    )
    assert replaced == 1
    assert len(merged) == 7
    assert [c.text for c in merged] == [
        "おはよう",
        "カード1",
        "カード2",
        "カード3",
        "カード4",
        "カード5",
        "ありがとう",
    ]
    assert inserted == {0: 2, 1: 3, 2: 4, 3: 5, 4: 6}


def test_merge_ocr_segments_into_cues_keeps_empty_when_nothing_found():
    """识别 0 条时不许删用户的空占位块。"""
    existing = [SubtitleCue(start=299.0, end=329.0, text="")]
    merged, inserted, replaced = visual_ocr.merge_ocr_segments_into_cues(
        existing, [], range_start=299.0, range_end=329.0
    )
    assert replaced == 0
    assert inserted == {}
    assert len(merged) == 1


def test_merge_ocr_segments_into_cues_respects_opt_out():
    existing = [SubtitleCue(start=299.0, end=329.0, text="")]
    raw = [{"start": 300.0, "end": 304.0, "text": "カード"}]
    merged, _inserted, replaced = visual_ocr.merge_ocr_segments_into_cues(
        existing, raw, range_start=299.0, range_end=329.0, replace_empty_cues=False
    )
    assert replaced == 0
    assert len(merged) == 2


def test_merge_ocr_segments_into_cues_ignores_empty_out_of_range():
    existing = [SubtitleCue(start=100.0, end=110.0, text="")]
    raw = [{"start": 300.0, "end": 304.0, "text": "カード"}]
    merged, _inserted, replaced = visual_ocr.merge_ocr_segments_into_cues(
        existing, raw, range_start=299.0, range_end=329.0
    )
    assert replaced == 0
    assert len(merged) == 2


# --------------------------------------------------------------------------- 全链路编排 Mock


def test_extract_onscreen_text_segments_static_and_dynamic_paths(monkeypatch):
    cfg = ai_client.AiConfig(
        base_url="http://127.0.0.1:1234/v1",
        model="qwen3-vl",
        allow_no_key=True,
    )
    # 这条用例覆盖的是**没有 Apple Vision 时的纯 CPU 兜底**（Linux / CI 形态）。
    # 开发机上 `build_vision_ocr.sh` 已经把二进制编出来了，必须显式钉成「不可用」，
    # 否则 Stage 1 会走 vision_timeline，测的就不是网格路径了。
    monkeypatch.setattr(visual_ocr.vision_ocr_mac, "is_available", lambda: False)

    # 1) 静态卡路径：不走动态网格，仅调用 1 次高清单帧 OCR
    ts_static = [round(30.0 + i * 0.5, 2) for i in range(16)]
    thumbs_static = [
        _blank_pgm() if (t < 32.0 or t > 36.0) else _card_pgm(band_row=18, brightness=230)
        for t in ts_static
    ]
    monkeypatch.setattr(
        evidence_frames,
        "sample_thumbnails",
        lambda *a, **kw: (ts_static, thumbs_static),
    )
    monkeypatch.setattr(
        evidence_frames,
        "extract_single_frame_jpeg",
        lambda *a, **kw: b"\xff\xd8\xff\xd9",
    )
    monkeypatch.setattr(
        ai_vision,
        "extract_frame_text",
        lambda *a, **kw: {
            "has_meaningful_text": True,
            "text_kind": "notice",
            "lines": ["ヘッドホン推奨"],
            "text": "ヘッドホン推奨",
            "language": "ja",
            "confidence": 0.95,
        },
    )

    out_static = visual_ocr.extract_onscreen_text_segments(
        cfg,
        "dummy.mp4",
        start=30.0,
        end=38.0,
    )
    assert out_static["mode"] == "static_plateau"
    assert out_static["vlm_calls"] == 1
    assert len(out_static["segments"]) == 1
    assert out_static["segments"][0]["text"] == "ヘッドホン推奨"

    # 2) 动态画面兜底路径：缩略图持续运动 -> 走 6 帧网格掩码定位 -> 单帧 OCR 过滤水印
    ts_dyn = [round(100.0 + i * 0.5, 2) for i in range(16)]
    thumbs_dyn = [_moving_pgm(i) for i in range(16)]
    monkeypatch.setattr(
        evidence_frames,
        "sample_thumbnails",
        lambda *a, **kw: (ts_dyn, thumbs_dyn),
    )
    monkeypatch.setattr(
        evidence_frames,
        "extract_range_frames",
        lambda *a, **kw: ([101.0, 102.5, 104.0, 105.5, 107.0, 108.5], (3, 2), [b"\xff\xd8\xff\xd9"]),
    )
    monkeypatch.setattr(
        ai_vision,
        "analyze_frames",
        lambda *a, **kw: {
            "mouth_moving": False,
            "speech_likely": False,
            "scene_changed": False,
            "has_onscreen_text": True,
            "onscreen_text": None,
            "text_frames": [3, 4],
            "speaker_switched": False,
            "confidence": 0.88,
        },
    )
    monkeypatch.setattr(
        ai_vision,
        "extract_frame_text",
        lambda *a, **kw: {
            "has_meaningful_text": False,
            "text_kind": "none",
            "lines": [],
            "text": "",
            "language": "unknown",
            "confidence": 0.91,
        },
    )

    out_dyn = visual_ocr.extract_onscreen_text_segments(
        cfg,
        "dummy.mp4",
        start=100.0,
        end=110.0,
    )
    assert out_dyn["mode"] == "dynamic_grid"
    assert out_dyn["vlm_calls"] == 2  # 1 次网格定位 + 1 次高清单帧确认
    assert out_dyn["segments"] == []

    # 3) 重复像素静态段去重缓存（例如卡片前后相同暗水印底图只需调用 1 次 VLM）
    vlm_hit_times: list[float] = []
    ts_dup = [round(20.0 + i * 0.5, 2) for i in range(24)]
    # 20.0-22.5 暗水印底图 A；23.5-27.5 提示卡 B；28.5-31.5 暗水印底图 A（与前段像素一致）
    dark_watermark = _card_pgm(band_row=2, brightness=50, bg=0)
    notice_card = _card_pgm(band_row=20, brightness=230, bg=0)
    thumbs_dup = []
    for t in ts_dup:
        if t <= 22.5 or t >= 28.5:
            thumbs_dup.append(dark_watermark)
        elif 23.5 <= t <= 27.5:
            thumbs_dup.append(notice_card)
        else:
            thumbs_dup.append(_blank_pgm())
    monkeypatch.setattr(evidence_frames, "sample_thumbnails", lambda *a, **kw: (ts_dup, thumbs_dup))

    def _fake_ocr(_cfg, _jpeg, *, at=0.0, **kw):
        vlm_hit_times.append(at)
        if 23.0 <= at <= 28.0:
            return {
                "has_meaningful_text": True,
                "text_kind": "notice",
                "lines": ["ヒント"],
                "text": "ヒント",
                "language": "ja",
                "confidence": 0.94,
            }
        return {
            "has_meaningful_text": False,
            "text_kind": "none",
            "lines": [],
            "text": "",
            "language": "unknown",
            "confidence": 0.9,
        }

    monkeypatch.setattr(ai_vision, "extract_frame_text", _fake_ocr)
    out_dup = visual_ocr.extract_onscreen_text_segments(cfg, "dummy.mp4", start=20.0, end=31.5)
    assert out_dup["candidates_detected"] == 3
    assert out_dup["vlm_calls"] == 2  # 第三段命中像素缓存，跳过重复 VLM
    assert len(out_dup["segments"]) == 1
    assert out_dup["segments"][0]["text"] == "ヒント"

    # 4) 超长区间保护（>180s 拒绝）
    with pytest.raises(ValueError):
        visual_ocr.extract_onscreen_text_segments(cfg, "dummy.mp4", start=0.0, end=200.0)


def test_extract_onscreen_text_segments_vision_only_skips_vlm_completely(monkeypatch, tmp_path):
    from contextlib import contextmanager
    from PIL import Image, ImageDraw
    from core.vision_timeline import VisionBlock

    cfg = ai_client.AiConfig(
        base_url="http://127.0.0.1:1234/v1",
        model="unused",
        allow_no_key=True,
    )
    levels = [50, 128, 230, 255]  # ~20%, 50%, 90%, 100%
    timestamps = [10.0, 10.5, 11.0, 11.5]
    jpg_paths: list[Path] = []
    for i, lv in enumerate(levels):
        p = tmp_path / f"f_{i + 1:04d}.jpg"
        img = Image.new("L", (200, 100), color=0)
        draw = ImageDraw.Draw(img)
        # 在两行 block 内部画亮条（留出黑色背景，模拟真实文字边缘的 p99-p5 对比度）
        draw.rectangle([40, 30, 160, 40], fill=lv)
        draw.rectangle([40, 60, 160, 70], fill=lv)
        img.save(p, format="JPEG", quality=98)
        jpg_paths.append(p)

    @contextmanager
    def _fake_extract_scan(*a, **kw):
        yield timestamps, jpg_paths

    monkeypatch.setattr(visual_ocr.vision_ocr_mac, "is_available", lambda: True)
    monkeypatch.setattr(evidence_frames, "extract_scan_jpegs", _fake_extract_scan)
    monkeypatch.setattr(
        visual_ocr.vision_ocr_mac,
        "scan_frames_dir",
        lambda *a, **kw: {
            p.name: [
                VisionBlock(text="一行目", confidence=0.95, x=0.1, y=0.55, w=0.8, h=0.2),
                VisionBlock(text="二行目", confidence=0.92, x=0.1, y=0.25, w=0.8, h=0.2),
            ]
            for p in jpg_paths
        },
    )

    def _forbid(*a, **kw):
        raise AssertionError("use_vlm=False 绝不允许调用 VLM")

    monkeypatch.setattr(ai_vision, "extract_frame_text", _forbid)
    monkeypatch.setattr(ai_vision, "analyze_frames", _forbid)

    out = visual_ocr.extract_onscreen_text_segments(
        cfg, "dummy.mp4", start=9.75, end=12.0, use_vlm=False
    )
    assert out["mode"] == "vision_timeline"
    assert out["vlm_calls"] == 0
    assert out["vlm_verified"] is False
    assert out["candidates_checked"] == 0
    assert len(out["segments"]) == 1
    seg = out["segments"][0]
    assert seg["source"] == "apple_vision_only"
    assert seg["lines"] == ["一行目", "二行目"]
    # 78% 位于 10.5 (~50%) 与 11.0 (~90%) 之间，应明显晚于 9.75
    assert 10.75 <= seg["start"] <= 10.95


def test_extract_onscreen_text_segments_vision_only_empty_runs_never_calls_grid(monkeypatch):
    from contextlib import contextmanager

    cfg = ai_client.AiConfig(base_url="http://127.0.0.1:1234/v1", model="unused", allow_no_key=True)

    @contextmanager
    def _fake_extract_scan(*a, **kw):
        yield [10.0, 10.5], [Path("/tmp/f1.jpg"), Path("/tmp/f2.jpg")]

    monkeypatch.setattr(visual_ocr.vision_ocr_mac, "is_available", lambda: True)
    monkeypatch.setattr(evidence_frames, "extract_scan_jpegs", _fake_extract_scan)
    monkeypatch.setattr(visual_ocr.vision_ocr_mac, "scan_frames_dir", lambda *a, **kw: {"f1.jpg": [], "f2.jpg": []})

    def _forbid(*a, **kw):
        raise AssertionError("runs 为空也不允许落入 dynamic_grid")

    monkeypatch.setattr(ai_vision, "analyze_frames", _forbid)
    monkeypatch.setattr(ai_vision, "extract_frame_text", _forbid)

    out = visual_ocr.extract_onscreen_text_segments(
        cfg, "dummy.mp4", start=10.0, end=11.0, use_vlm=False
    )
    assert out["mode"] == "vision_timeline"
    assert out["vlm_calls"] == 0
    assert out["vlm_verified"] is False
    assert out["segments"] == []


def test_extract_onscreen_text_segments_use_vlm_false_requires_apple_vision(monkeypatch):
    cfg = ai_client.AiConfig(base_url="http://127.0.0.1:1234/v1", model="unused", allow_no_key=True)
    monkeypatch.setattr(visual_ocr.vision_ocr_mac, "is_available", lambda: False)
    with pytest.raises(ValueError, match="Apple Vision"):
        visual_ocr.extract_onscreen_text_segments(
            cfg, "dummy.mp4", start=0.0, end=5.0, use_vlm=False
        )


def test_extract_onscreen_text_segments_use_vlm_fallback_passes_consensus_lines(monkeypatch):
    from contextlib import contextmanager
    from core.vision_timeline import VisionBlock

    cfg = ai_client.AiConfig(base_url="http://127.0.0.1:1234/v1", model="qwen3-vl", allow_no_key=True)
    ts = [10.0, 10.5, 11.0, 11.5]
    paths = [Path(f"/tmp/fb_{i}.jpg") for i in range(4)]

    @contextmanager
    def _fake_extract_scan(*a, **kw):
        yield ts, paths

    monkeypatch.setattr(visual_ocr.vision_ocr_mac, "is_available", lambda: True)
    monkeypatch.setattr(evidence_frames, "sample_thumbnails", lambda *a, **kw: (ts, [_moving_pgm(i) for i in range(4)]))
    monkeypatch.setattr(evidence_frames, "extract_scan_jpegs", _fake_extract_scan)
    monkeypatch.setattr(evidence_frames, "extract_single_frame_jpeg", lambda *a, **kw: b"\xff\xd8\xff\xd9")
    monkeypatch.setattr(
        visual_ocr.vision_ocr_mac,
        "scan_frames_dir",
        lambda *a, **kw: {
            p.name: [
                VisionBlock(text="第一行", confidence=0.9, x=0.1, y=0.55, w=0.8, h=0.15),
                VisionBlock(text="第二行", confidence=0.9, x=0.1, y=0.30, w=0.8, h=0.15),
            ]
            for p in paths
        },
    )

    def _boom(*a, **kw):
        raise ai_client.AiError("offline")

    monkeypatch.setattr(ai_vision, "extract_frame_text", _boom)

    out = visual_ocr.extract_onscreen_text_segments(
        cfg, "dummy.mp4", start=9.75, end=12.0, use_vlm=True, allow_vision_only_fallback=True
    )
    assert out["vlm_verified"] is False
    assert len(out["segments"]) == 1
    assert out["segments"][0]["lines"] == ["第一行", "第二行"]


def test_visual_ocr_core_boundary_clean_import():
    code = (
        "import sys, core.visual_ocr\n"
        "leak = [m for m in ('fastapi', 'starlette', 'uvicorn', 'gradio') if m in sys.modules]\n"
        "sys.exit(1 if leak else 0)\n"
    )
    proc = subprocess.run([sys.executable, "-c", code], cwd=str(REPO_ROOT), capture_output=True)
    assert proc.returncode == 0, proc.stderr.decode("utf-8", "replace")
