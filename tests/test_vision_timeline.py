"""Apple Vision 时序切分内核（`core/vision_timeline.py`）与原生扫描器封装的回归测试。

这些算法是「动态实拍画面连续多段文字」的判据核心：不依赖背景是否静止，只看文字块
自身在相邻帧里是不是同一句。所以它们必须能在 Linux / CI 上全量跑（纯 Python，
不碰 Vision、不碰 ffmpeg）。
"""

from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path

import pytest

from core import evidence_frames, vision_ocr_mac, vision_timeline as vt

REPO_ROOT = Path(__file__).resolve().parent.parent


def _blk(text: str, *, y: float, h: float, x: float = 0.10, w: float = 0.80, conf: float = 0.9):
    return vt.VisionBlock(text=text, confidence=conf, x=x, y=y, w=w, h=h)


def _frames(specs: list[tuple[float, list[vt.VisionBlock]]]) -> list[vt.VisionFrame]:
    return [vt.VisionFrame(timestamp=ts, blocks=tuple(blocks)) for ts, blocks in specs]


def _card_series(
    start: float,
    end: float,
    *texts: str,
    step: float = 0.5,
    span: float = 6.0,
    y: float = 0.39,
    h: float = 0.10,
) -> list[tuple[float, list[vt.VisionBlock]]]:
    """按「每张卡持续 ``span`` 秒」生成一串帧，卡间留 0.5s 空档。"""
    out: list[tuple[float, list[vt.VisionBlock]]] = []
    t = start
    while t <= end + 1e-6:
        hit = None
        for idx, text in enumerate(texts):
            card_start = start + idx * (span + step)
            if card_start <= t <= card_start + span:
                hit = text
                break
        out.append((round(t, 3), [_blk(hit, y=y, h=h)] if hit else []))
        t += step
    return out


# --------------------------------------------------------------------------- 水印过滤


def test_filter_watermark_blocks_drops_corner_watermark_keeps_body_text():
    """持久右上角标（IPPA / 编号）整桶剔除；居中正文与底部硬字幕一条不少。"""
    specs: list[tuple[float, list[vt.VisionBlock]]] = []
    for i in range(20):
        ts = round(299.0 + i * 0.5, 3)
        specs.append(
            (
                ts,
                [
                    # 右上角标：字高 0.03、位于顶部角落带、每帧都在
                    _blk("IPPA", y=0.90, h=0.03, x=0.86, w=0.10, conf=0.7),
                    _blk("010054", y=0.86, h=0.03, x=0.86, w=0.10, conf=0.6),
                    # 居中正文（高 0.10）—— 必须保留
                    _blk(f"本文カード{i // 4}", y=0.39, h=0.10),
                    # 底部硬字幕（宽条 + 字高 0.06）—— 必须保留
                    _blk("字幕です", y=0.06, h=0.06, x=0.20, w=0.60),
                ],
            )
        )
    cleaned = vt.filter_watermark_blocks(_frames(specs))
    texts = {b.text for f in cleaned for b in f.blocks}
    assert "IPPA" not in texts
    assert "010054" not in texts
    assert "字幕です" in texts
    assert any(t.startswith("本文カード") for t in texts)


def test_filter_watermark_blocks_keeps_one_off_tiny_corner_text():
    """只出现 1 帧的角落小字不是水印（是真实一闪而过的标识），不该被整桶剔掉。"""
    specs = [
        (10.0, [_blk("広告", y=0.05, h=0.03, x=0.02, w=0.10)]),
        (10.5, [_blk("本文", y=0.40, h=0.10)]),
    ]
    cleaned = vt.filter_watermark_blocks(_frames(specs))
    assert any(b.text == "広告" for b in cleaned[0].blocks)


def test_filter_watermark_blocks_drops_tall_top_corner_logo_keeps_bottom_subtitle():
    """顶部左右两角高字水印剔除；顶部居中短标题、底部短字幕及 contrast 字段必须保留。"""
    frames = []
    for i in range(20):
        ts = round(i * 0.5, 3)
        blocks = [
            _blk("本文", y=0.40, h=0.10),
        ]
        if i < 10:
            blocks.extend(
                [
                    # 右上角 IPPA 水印（h=0.06 >= PROTECT_BLOCK_H，旧逻辑漏过滤）
                    _blk("IPPA", y=0.93, h=0.06, x=0.91, w=0.09, conf=0.7),
                    # 顶部居中短标题（必须保留）
                    _blk("第1章", y=0.85, h=0.07, x=0.42, w=0.16, conf=0.9),
                    # 底部居中短字幕（必须保留）
                    _blk("はい", y=0.05, h=0.06, x=0.44, w=0.12, conf=0.9),
                ]
            )
        frames.append(vt.VisionFrame(timestamp=ts, blocks=tuple(blocks), contrast=float(100 + i)))
    cleaned = vt.filter_watermark_blocks(frames)
    assert len(cleaned) == 20
    assert [f.contrast for f in cleaned] == [float(100 + i) for i in range(20)]
    texts = {b.text for f in cleaned for b in f.blocks}
    assert "IPPA" not in texts
    assert "第1章" in texts
    assert "はい" in texts
    assert "本文" in texts


# --------------------------------------------------------------------------- 渐显入点校准 & 行拼接


def test_adjust_fade_in_start_delays_gradual_fade_in_to_near_full_visibility():
    frames = [
        vt.VisionFrame(timestamp=t, blocks=(_blk("報幕", y=0.4, h=0.1),), contrast=c)
        for t, c in zip([10.0, 10.5, 11.0, 11.5, 12.0], [16.0, 40.0, 67.0, 90.0, 100.0])
    ]
    res = vt.adjust_fade_in_start(frames, list(range(len(frames))), 9.75, 12.25)
    assert res == pytest.approx(11.239, abs=0.002)
    runs = vt.cluster_vision_text_runs(frames, window_start=9.75, window_end=12.25)
    assert len(runs) == 1
    assert runs[0].start == pytest.approx(11.239, abs=0.002)
    assert runs[0].end == pytest.approx(12.25, abs=0.001)
    assert runs[0].start <= runs[0].sample_at <= runs[0].end


def test_adjust_fade_in_start_uses_max_plateau_not_interior_median():
    frames4 = [
        vt.VisionFrame(timestamp=t, blocks=(_blk("報幕", y=0.4, h=0.1),), contrast=c)
        for t, c in zip([10.0, 10.5, 11.0, 11.5], [20.0, 50.0, 80.0, 100.0])
    ]
    # plateau=100, target=78 -> between 10.5(50) and 11.0(80) -> 10.967
    res4 = vt.adjust_fade_in_start(frames4, [0, 1, 2, 3], 9.75, 12.0)
    assert res4 == pytest.approx(10.5 + (78.0 - 50.0) / (80.0 - 50.0) * 0.5, abs=0.002)

    # R11 回归：3 帧短淡入经 cluster_vision_text_runs 后 sample_at >= start
    frames3 = [
        vt.VisionFrame(timestamp=t, blocks=(_blk("短淡入", y=0.4, h=0.1),), contrast=c)
        for t, c in zip([10.0, 10.5, 11.0], [20.0, 50.0, 100.0])
    ]
    runs3 = vt.cluster_vision_text_runs(frames3, window_start=9.75, window_end=11.5)
    assert len(runs3) == 1
    assert runs3[0].start == pytest.approx(10.75, abs=0.002)
    assert runs3[0].start <= runs3[0].sample_at <= runs3[0].end


def test_adjust_fade_in_start_keeps_hard_cut_unchanged():
    frames = [
        vt.VisionFrame(timestamp=t, blocks=(_blk("硬切", y=0.4, h=0.1),), contrast=c)
        for t, c in zip([10.0, 10.5, 11.0, 11.5], [95.0, 100.0, 100.0, 100.0])
    ]
    assert vt.adjust_fade_in_start(frames, [0, 1, 2, 3], 9.75, 11.75) == 9.75


def test_adjust_fade_in_start_ignores_late_contrast_spike_on_hard_cut():
    timestamps = [10.0, 10.5, 11.0, 11.5, 12.0, 12.5, 13.0]
    contrasts = [120.0, 120.0, 120.0, 120.0, 120.0, 200.0, 200.0]
    frames = [
        vt.VisionFrame(timestamp=t, blocks=(_blk("硬切背景闪亮", y=0.4, h=0.1),), contrast=c)
        for t, c in zip(timestamps, contrasts)
    ]
    assert vt.adjust_fade_in_start(frames, list(range(len(frames))), 9.75, 13.25) == 9.75


def test_adjust_fade_in_start_respects_short_run_and_min_duration():
    frames2 = [
        vt.VisionFrame(timestamp=10.0, blocks=(_blk("短", y=0.4, h=0.1),), contrast=20.0),
        vt.VisionFrame(timestamp=10.5, blocks=(_blk("短", y=0.4, h=0.1),), contrast=100.0),
    ]
    assert vt.adjust_fade_in_start(frames2, [0, 1], 9.75, 10.75) == 9.75

    frames3_clamp = [
        vt.VisionFrame(timestamp=t, blocks=(_blk("钳位", y=0.4, h=0.1),), contrast=c)
        for t, c in zip([10.0, 10.5, 11.0], [10.0, 20.0, 100.0])
    ]
    assert vt.adjust_fade_in_start(frames3_clamp, [0, 1, 2], 9.75, 11.2, min_duration_s=0.5) == pytest.approx(10.7, abs=0.001)

    frames_none = [
        vt.VisionFrame(timestamp=t, blocks=(_blk("无对比", y=0.4, h=0.1),), contrast=c)
        for t, c in zip([10.0, 10.5, 11.0], [None, 50.0, 100.0])
    ]
    assert vt.adjust_fade_in_start(frames_none, [0, 1, 2], 9.75, 11.25) == 9.75


def test_blocks_to_lines_and_join_rules():
    cjk_blocks = (
        _blk("下の行", y=0.30, h=0.08, x=0.10, w=0.5),
        _blk("上の行", y=0.50, h=0.08, x=0.10, w=0.5),
        _blk("右", y=0.50, h=0.08, x=0.70, w=0.1),
    )
    assert vt.blocks_to_lines(cjk_blocks) == ("上の行右", "下の行")
    assert vt.blocks_to_text(cjk_blocks) == "上の行右下の行"

    latin_blocks = (
        _blk("Hello", y=0.50, h=0.08, x=0.10, w=0.4),
        _blk("World", y=0.30, h=0.08, x=0.10, w=0.4),
    )
    assert vt.blocks_to_lines(latin_blocks) == ("Hello", "World")
    assert vt.blocks_to_text(latin_blocks) == "Hello World"


def test_cluster_vision_text_runs_consensus_lines_from_stable_medoid():
    specs = [
        (10.0, [_blk("一行目誤", y=0.55, h=0.08, conf=0.4), _blk("二行目誤", y=0.35, h=0.08, conf=0.4)]),
        (10.5, [_blk("一行目正", y=0.55, h=0.08, conf=0.9), _blk("二行目正", y=0.35, h=0.08, conf=0.9)]),
        (11.0, [_blk("一行目正", y=0.55, h=0.08, conf=0.95), _blk("二行目正", y=0.35, h=0.08, conf=0.95)]),
        (11.5, [_blk("一行目正", y=0.55, h=0.08, conf=0.92), _blk("二行目正", y=0.35, h=0.08, conf=0.92)]),
        (12.0, [_blk("一行目正", y=0.55, h=0.08, conf=0.91), _blk("二行目正", y=0.35, h=0.08, conf=0.91)]),
        (12.5, [_blk("一行目末", y=0.55, h=0.08, conf=0.3), _blk("二行目末", y=0.35, h=0.08, conf=0.3)]),
    ]
    runs = vt.cluster_vision_text_runs(_frames(specs), window_start=10.0, window_end=12.5)
    assert len(runs) == 1
    assert runs[0].consensus_text == "一行目正二行目正"
    assert runs[0].consensus_lines == ("一行目正", "二行目正")

    specs3 = [
        (10.0, [_blk("三フレーム一致", y=0.5, h=0.08, conf=0.9)]),
        (10.5, [_blk("三フレーム一敵", y=0.5, h=0.08, conf=0.5)]),
        (11.0, [_blk("三フレーム一致", y=0.5, h=0.08, conf=0.9)]),
    ]
    runs3 = vt.cluster_vision_text_runs(_frames(specs3), window_start=10.0, window_end=11.0)
    assert len(runs3) == 1
    assert runs3[0].consensus_text == "三フレーム一致"
    assert runs3[0].consensus_lines == ("三フレーム一致",)


# --------------------------------------------------------------------------- 时序聚类


def test_cluster_vision_text_runs_splits_five_cards_with_midpoint_bounds():
    """30s 内 5 张卡：必须切出 5 段，边界取相邻帧中点（误差 ≤ 半帧）。"""
    specs = _card_series(
        299.0,
        329.0,
        "カード1 男を虜にする",
        "カード2 ムチムチボディ",
        "カード3 制限時間20分",
        "カード4 ゲームに失敗",
        "カード5 はたして彼女",
    )
    runs = vt.cluster_vision_text_runs(_frames(specs), window_start=299.0, window_end=329.0)
    assert len(runs) == 5
    # 生成器：每张卡从 299 + idx*6.5 起、持续 6s，卡间 0.5s 空档
    for idx, run in enumerate(runs):
        card_start = 299.0 + idx * 6.5
        card_end = card_start + 6.0
        assert run.start == pytest.approx(card_start, abs=0.26), f"卡{idx + 1} 入点"
        if idx < 4:
            assert run.end == pytest.approx(card_end, abs=0.26), f"卡{idx + 1} 出点"
        else:
            assert run.end == pytest.approx(329.0, abs=0.01)  # 末卡被窗口右界截断
        assert run.frame_count >= 9
    # 相邻段严格衔接、不重叠
    for prev, nxt in zip(runs, runs[1:]):
        assert nxt.start >= prev.end - 1e-6


def test_cluster_vision_text_runs_bridges_single_frame_dropout():
    """单帧瞬断（识别抖掉 1 帧）仍算同一段；断 2 帧则必须分段。"""
    specs = [
        (10.0, [_blk("はたして彼女の凄テク", y=0.4, h=0.1)]),
        (10.5, [_blk("はたして彼女の凄テク", y=0.4, h=0.1)]),
        (11.0, []),
        (11.5, [_blk("はたして彼女の凄テク", y=0.4, h=0.1)]),
        (12.0, [_blk("はたして彼女の凄テク", y=0.4, h=0.1)]),
    ]
    runs = vt.cluster_vision_text_runs(_frames(specs), window_start=10.0, window_end=12.0)
    assert len(runs) == 1
    assert runs[0].frame_count == 4

    specs2 = specs[:2] + [(11.0, []), (11.5, [])] + specs[3:]
    runs2 = vt.cluster_vision_text_runs(_frames(specs2), window_start=10.0, window_end=12.0)
    assert len(runs2) == 2


def test_cluster_vision_text_runs_uses_consensus_and_representative_frame():
    """共识文本取「最像其它帧」的那一版，代表帧避开首尾淡入淡出。"""
    specs = [
        (10.0, [_blk("凄テクに耐える", y=0.4, h=0.1, conf=0.4)]),
        (10.5, [_blk("濃テクに耐える", y=0.4, h=0.1, conf=0.5)]),
        (11.0, [_blk("凄テクに耐える", y=0.4, h=0.1, conf=0.9)]),
        (11.5, [_blk("凄テクに耐える", y=0.4, h=0.1, conf=0.95)]),
        (12.0, [_blk("凄テクに耐える", y=0.4, h=0.1, conf=0.4)]),
        (12.5, [_blk("凄テクに耐える", y=0.4, h=0.1, conf=0.3)]),
    ]
    runs = vt.cluster_vision_text_runs(_frames(specs), window_start=10.0, window_end=12.5)
    assert len(runs) == 1
    assert runs[0].consensus_text == "凄テクに耐える"
    # 首尾两帧被剔除，代表帧落在内部
    assert 10.5 <= runs[0].sample_at <= 12.0


def test_cluster_vision_text_runs_respects_min_duration():
    specs = [(10.0, [_blk("一瞬", y=0.4, h=0.1)])]
    assert vt.cluster_vision_text_runs(_frames(specs), window_start=10.0, window_end=10.0) == []


def test_cluster_vision_text_runs_joins_blocks_in_reading_order():
    """同一帧多行文字按 y 降序 / 行内 x 升序拼成一句。"""
    frame = vt.VisionFrame(
        timestamp=10.0,
        blocks=(
            _blk("下の行", y=0.30, h=0.08, x=0.10, w=0.5),
            _blk("上の行", y=0.50, h=0.08, x=0.10, w=0.5),
            _blk("右", y=0.50, h=0.08, x=0.70, w=0.1),
        ),
    )
    assert vt.frame_text(frame) == "上の行右下の行"


# --------------------------------------------------------------------------- 边界精修


def test_refine_run_boundaries_snaps_to_observed_presence():
    """±0.125s 内「最早/最晚看到该文本」的时刻被采纳，收窄到 0.125 网格。"""
    run = vt.TextRun(
        start=300.0,
        end=306.0,
        sample_at=303.0,
        consensus_text="カード1",
        frame_count=12,
        avg_confidence=0.9,
    )

    def probe(points):
        out = []
        for ts in points:
            # 真实存在区间 300.125–305.875
            present = 300.125 - 1e-6 <= ts <= 305.875 + 1e-6
            out.append(
                vt.VisionFrame(
                    timestamp=ts,
                    blocks=(_blk("カード1", y=0.4, h=0.1),) if present else (),
                )
            )
        return out

    refined = vt.refine_run_boundaries(
        [run], probe, window_start=299.0, window_end=329.0
    )
    assert len(refined) == 1
    assert refined[0].start == pytest.approx(300.125, abs=0.001)
    assert refined[0].end == pytest.approx(305.875, abs=0.001)


def test_refine_run_boundaries_keeps_original_when_nothing_matches():
    run = vt.TextRun(
        start=300.0, end=306.0, sample_at=303.0, consensus_text="カード1", frame_count=12, avg_confidence=0.9
    )
    refined = vt.refine_run_boundaries(
        [run],
        lambda pts: [vt.VisionFrame(timestamp=t, blocks=()) for t in pts],
        window_start=299.0,
        window_end=329.0,
    )
    assert refined[0].start == 300.0
    assert refined[0].end == 306.0


# --------------------------------------------------------------------------- 装配辅助


def test_frames_from_scan_pairs_by_filename_and_filters_low_confidence():
    scan = {
        "f_0001.jpg": [_blk("本文", y=0.4, h=0.1, conf=0.9), _blk("噪点", y=0.4, h=0.1, conf=0.05)],
        "f_0002.jpg": [],
    }
    frames = vt.frames_from_scan([10.0, 10.5], scan, ["f_0001.jpg", "f_0002.jpg"])
    assert [f.timestamp for f in frames] == [10.0, 10.5]
    assert [b.text for b in frames[0].blocks] == ["本文"]
    assert frames[1].blocks == ()


def test_dedupe_overlapping_runs_clamps_and_drops_contained():
    runs = [
        vt.TextRun(300.0, 306.0, 303.0, "A", 12, 0.9),
        vt.TextRun(305.0, 311.0, 308.0, "B", 12, 0.9),
        vt.TextRun(305.5, 306.0, 305.7, "C", 1, 0.9),
    ]
    out = vt.dedupe_overlapping_runs(runs)
    assert len(out) == 2
    assert out[1].start == 306.0


def test_text_similarity_tolerates_kanji_jitter():
    """Apple Vision 在运动背景上会把个别汉字认错，阈值必须容忍这种抖动。"""
    assert vt.text_similarity("凄テクに耐える", "濃テクに耐える") >= vt.DEFAULT_SIM_THRESHOLD
    assert vt.text_similarity("痴女テクニック", "新女テクニック") >= vt.DEFAULT_SIM_THRESHOLD
    # 换卡必须是明显断崖（实测 5 张卡的相邻相似度都 < 0.13）
    assert vt.text_similarity("男を虜にする豊満BODY AV女優", "ムチムチボディで犯す痴女テクニック") < 0.25
    assert vt.text_similarity("制限時間20分で旦那を2回射精させれば", "ゲームに失敗した夫婦は罰ゲームとして") < 0.25


# --------------------------------------------------------------------------- 原生扫描器封装


def test_vision_ocr_is_unavailable_without_binary(monkeypatch):
    monkeypatch.setattr(vision_ocr_mac.paths, "vision_ocr_bin", lambda: None)
    assert vision_ocr_mac.is_available() is False
    with pytest.raises(vision_ocr_mac.VisionOcrError):
        vision_ocr_mac.scan_frames_dir("/tmp")


def test_scan_frames_dir_parses_native_json(monkeypatch, tmp_path):
    fake_bin = tmp_path / "kikusub-vision-ocr"
    fake_bin.write_text("#!/bin/sh\n", encoding="utf-8")
    fake_bin.chmod(0o755)
    monkeypatch.setattr(vision_ocr_mac.paths, "vision_ocr_bin", lambda: str(fake_bin))
    frames_dir = tmp_path / "frames"
    frames_dir.mkdir()
    (frames_dir / "f_0001.jpg").write_bytes(b"x")

    payload = {
        "engine": "apple_vision",
        "frames": [
            {
                "file": "f_0001.jpg",
                "blocks": [
                    {"text": "本文", "confidence": 0.91, "x": 0.1, "y": 0.4, "w": 0.7, "h": 0.1},
                    {"text": "  ", "confidence": 0.9, "x": 0.0, "y": 0.0, "w": 0.1, "h": 0.1},
                ],
            }
        ],
    }

    def fake_run(cmd, *, timeout=None, cancel_event=None, poll_interval=0.1):
        assert "--dir" in cmd and str(frames_dir) in cmd
        return subprocess.CompletedProcess(cmd, 0, stdout=json.dumps(payload), stderr="")

    monkeypatch.setattr(vision_ocr_mac, "run_command", fake_run)
    out = vision_ocr_mac.scan_frames_dir(frames_dir)
    assert list(out) == ["f_0001.jpg"]
    block = out["f_0001.jpg"][0]
    assert (block.text, block.confidence, block.y, block.h) == ("本文", 0.91, 0.4, 0.1)


def test_scan_frames_dir_reports_nonzero_exit(monkeypatch, tmp_path):
    fake_bin = tmp_path / "kikusub-vision-ocr"
    fake_bin.write_text("#!/bin/sh\n", encoding="utf-8")
    fake_bin.chmod(0o755)
    monkeypatch.setattr(vision_ocr_mac.paths, "vision_ocr_bin", lambda: str(fake_bin))
    frames_dir = tmp_path / "frames"
    frames_dir.mkdir()
    monkeypatch.setattr(
        vision_ocr_mac,
        "run_command",
        lambda cmd, **kw: subprocess.CompletedProcess(cmd, 2, stdout="", stderr="boom"),
    )
    with pytest.raises(vision_ocr_mac.VisionOcrError, match="boom"):
        vision_ocr_mac.scan_frames_dir(frames_dir)


# --------------------------------------------------------------------------- 批量抽帧


def test_extract_scan_jpegs_uses_showinfo_pts(monkeypatch, tmp_path):
    """时间戳优先取 ffmpeg 真实 PTS，而不是「第几帧 × 步长」的估算。"""
    captured: dict[str, str] = {}

    def fake_run(cmd, *, timeout=None, cancel_event=None, poll_interval=0.1):
        pattern = Path(cmd[-1])
        captured["pattern"] = str(pattern)
        for i in range(1, 5):
            (pattern.parent / f"f_{i:04d}.jpg").write_bytes(b"\xff\xd8\xff\xd9")
        stderr = "\n".join(
            f"[Parsed_showinfo_1 @ 0x0] n:{i} pts:{i * 500} pts_time:{i * 0.5:.6f}"
            for i in range(4)
        )
        return subprocess.CompletedProcess(cmd, 0, stdout="", stderr=stderr)

    monkeypatch.setattr(evidence_frames, "run_command", fake_run)
    with evidence_frames.extract_scan_jpegs("dummy.mp4", 100.0, 102.0, step_s=0.5) as (ts, paths):
        assert len(ts) == 4
        assert ts == [100.0, 100.5, 101.0, 101.5]
        assert [p.name for p in paths] == [f"f_{i:04d}.jpg" for i in range(1, 5)]


def test_extract_scan_jpegs_empty_range_yields_nothing():
    with evidence_frames.extract_scan_jpegs("dummy.mp4", 10.0, 10.0) as (ts, paths):
        assert ts == [] and paths == []


def test_vision_timeline_core_boundary_clean_import():
    code = (
        "import sys, core.vision_timeline, core.vision_ocr_mac, core.visual_ocr\n"
        "leak = [m for m in ('torch', 'fastapi', 'starlette', 'uvicorn') if m in sys.modules]\n"
        "sys.exit(1 if leak else 0)\n"
    )
    proc = subprocess.run([sys.executable, "-c", code], cwd=str(REPO_ROOT), capture_output=True)
    assert proc.returncode == 0, proc.stderr.decode("utf-8", "replace")


# --------------------------------------------------------------------------- 原生扫描器的工程约束


def test_swift_scanner_never_links_appkit():
    """`main.swift` 不许 import AppKit。

    链上 AppKit 会被 macOS 当成 GUI app（抢焦点、进 Dock），直接违反「无窗口铁律」。
    这条以前只写在文档里；文档有体积预算，规则就该变成判据（见 `test_docs_health`）。
    """
    source = (REPO_ROOT / "tools/vision_ocr_mac/main.swift").read_text(encoding="utf-8")
    imports = {
        line.split()[1].split(".")[0]
        for line in source.splitlines()
        if line.strip().startswith("import ")
    }
    assert "AppKit" not in imports
    assert "SwiftUI" not in imports
    assert {"Vision", "ImageIO", "CoreGraphics"} <= imports


def test_build_script_is_wired_into_app_assembly():
    """编译产物必须真的被装配进 .app，否则「编了但没进包」静默降级到网格兜底。"""
    script = (REPO_ROOT / "tools/pack/build_vision_ocr.sh").read_text(encoding="utf-8")
    assert "kikusub-vision-ocr" in script
    assert "codesign" in script
    app = (REPO_ROOT / "tools/pack/build_app.sh").read_text(encoding="utf-8")
    assert "kikusub-vision-ocr" in app
    assert "Resources/bin" in app
    rebuild = (REPO_ROOT / "tools/pack/rebuild.sh").read_text(encoding="utf-8")
    assert "build_vision_ocr.sh" in rebuild


def test_vision_ocr_bin_resolution_order(monkeypatch, tmp_path):
    """解析顺序：环境变量 → 包内 bin → 开发态 build/pack/dist → None（不写裸命令名）。"""
    from core import paths

    fake = tmp_path / "kikusub-vision-ocr"
    fake.write_text("#!/bin/sh\n", encoding="utf-8")
    fake.chmod(0o755)

    monkeypatch.delenv(paths.VISION_OCR_ENV_FILE, raising=False)
    monkeypatch.setenv("KIKUSUB_BUNDLE_BIN", str(tmp_path / "nope"))
    monkeypatch.setattr(paths, "ROOT", tmp_path / "empty-root")
    assert paths.vision_ocr_bin() is None

    monkeypatch.setenv(paths.VISION_OCR_ENV_FILE, str(fake))
    assert paths.vision_ocr_bin() == str(fake)
