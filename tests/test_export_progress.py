"""导出进度解析与 ETA 估计（纯逻辑，无 ffmpeg / 无服务层）。

守四件事：
1. ``-progress pipe:1`` 的全量字段都要被吃到（``frame`` / ``fps`` / ``total_size`` /
   ``bitrate`` / ``out_time_*`` / ``speed``）——旧实现只认 ``out_time`` 与 ``speed``，
   这是「进度条只有整数百分比」的根因；
2. 片头不给 ETA（不报离谱大数），稳定后给出可收敛的剩余时间；
3. 暂停时长必须从均帧与 ETA 的分母里扣掉（暂停 10 分钟不能把读数带崩）；
4. 按章拆分的总 ETA 按整批算，不能是「当前这一章还剩多久」。
"""

from __future__ import annotations

import pytest

from core import export_progress as ep


class FakeClock:
    """可手动推进的时钟（``time.monotonic`` 替身）。"""

    def __init__(self, start: float = 1000.0) -> None:
        self.value = start

    def __call__(self) -> float:
        return self.value

    def tick(self, seconds: float) -> float:
        self.value += seconds
        return self.value


def _tracker(duration: float = 120.0, clock: FakeClock | None = None) -> ep.ProgressTracker:
    return ep.ProgressTracker(duration, clock=clock or FakeClock())


def test_parse_speed_and_seconds_tolerate_garbage():
    assert ep.parse_speed("4.78x") == pytest.approx(4.78)
    assert ep.parse_speed("N/A") == 0.0
    assert ep.parse_speed("") == 0.0
    assert ep.parse_speed("0.0x") == 0.0
    assert ep.parse_seconds("00:01:02.500") == pytest.approx(62.5)
    assert ep.parse_seconds("bad") == 0.0


def test_feed_reads_every_field_ffmpeg_emits():
    tracker = _tracker()
    for key, value in (
        ("frame", "12480"),
        ("fps", "114.66"),
        ("total_size", "142819320"),
        ("bitrate", "6842.3kbits/s"),
        ("out_time_us", "30000000"),
        ("speed", "4.78x"),
    ):
        assert tracker.feed(key, value), key
    snap = tracker.snapshot()
    assert snap.frame == 12480
    assert snap.fps == pytest.approx(114.66)
    assert snap.written_bytes == 142819320
    assert snap.bitrate_kbps == pytest.approx(6842.3)
    assert snap.out_s == pytest.approx(30.0)
    assert snap.speed_x == pytest.approx(4.78)


def test_out_time_never_goes_backwards():
    tracker = _tracker()
    tracker.feed("out_time_us", "50000000")
    tracker.feed("out_time_us", "40000000")
    assert tracker.out_s == pytest.approx(50.0)


def test_percent_keeps_two_decimals_and_caps_below_hundred():
    tracker = _tracker(duration=100.0)
    tracker.feed("out_time", "00:00:90.970")
    assert tracker.percent() == pytest.approx(90.97)
    tracker.feed("out_time", "00:01:40.000")
    assert tracker.percent() <= 99.99


def test_no_eta_during_warmup_or_tiny_progress():
    clock = FakeClock()
    tracker = _tracker(duration=600.0, clock=clock)
    tracker.feed("out_time_us", "200000")  # 0.2s：还没到 MIN_OUT_S
    clock.tick(2.0)
    assert tracker.snapshot().eta_s is None

    tracker2 = _tracker(duration=600.0, clock=clock)
    tracker2.feed("out_time_us", "30000000")  # 30s，但时钟还没走
    assert tracker2.snapshot().eta_s is None


def test_eta_converges_and_is_positive():
    clock = FakeClock()
    tracker = _tracker(duration=120.0, clock=clock)
    # 每 2 秒推进 10 秒内容 → 5× 倍速；剩 90 秒内容 ≈ 18 秒。
    for step in range(1, 7):
        clock.tick(2.0)
        tracker.feed("out_time_us", str(int(step * 10 * 1_000_000)))
        tracker.sample()
    snap = tracker.snapshot()
    assert snap.avg_speed_x == pytest.approx(5.0, rel=0.15)
    assert snap.eta_s is not None
    # 剩 60s 内容 / 5× ≈ 12s（窗口与累计都收敛到 5×）
    assert 10.0 < snap.eta_s < 16.0


def test_pause_is_excluded_from_average_fps_and_eta():
    clock = FakeClock()
    tracker = _tracker(duration=600.0, clock=clock)
    clock.tick(10.0)
    tracker.feed("frame", "1000")
    tracker.feed("out_time_us", "10000000")  # 10s 内容 / 10s 墙钟 = 1×
    tracker.sample()

    tracker.note_pause()
    clock.tick(600.0)  # 暂停 10 分钟
    tracker.note_resume()
    snap = tracker.snapshot()
    # 有效耗时仍是 10s：均帧 100fps，倍速 1×，ETA 不会因为暂停而暴涨。
    assert snap.avg_fps == pytest.approx(100.0, rel=0.05)
    assert snap.avg_speed_x == pytest.approx(1.0, rel=0.05)
    assert snap.eta_s is not None and snap.eta_s < 700.0


def test_batch_eta_uses_whole_batch_not_single_chapter():
    # 5 章共 600s，已完成 300s，2× 倍速 → 还剩 150s（而不是「本章还剩 30s」）。
    assert ep.batch_eta_s(300.0, 600.0, 2.0) == pytest.approx(150.0)
    assert ep.batch_eta_s(600.0, 600.0, 2.0) == 0.0
    assert ep.batch_eta_s(0.0, 600.0, 0.0) is None


def test_apply_batch_eta_overwrites_single_chapter_value():
    payload = {"avg_speed": 2.0, "eta_s": 30.0}
    ep.apply_batch_eta(payload, 300.0, 600.0)
    assert payload["eta_s"] == pytest.approx(150.0)


def test_phase_for_matches_pipeline_shape():
    assert ep.phase_for("burn", 0.05, 0.10, "正在烧录字幕并编码…") == (1, 2, ep.PHASE_BURN_LAYER)
    assert ep.phase_for("burn", 0.50, 0.10, "正在烧录字幕并编码…") == (2, 2, ep.PHASE_ENCODE)
    assert ep.phase_for("soft", 0.5, 0.02, "正在编码（章节随后写入）…", has_chapter_phase=True) == (
        1,
        2,
        ep.PHASE_ENCODE,
    )
    assert ep.phase_for("soft", 0.995, 0.02, "正在写入章节…", has_chapter_phase=True) == (
        2,
        2,
        ep.PHASE_CHAPTERS,
    )
    assert ep.phase_for("copy", 0.4, 0.02, "正在复制视频流并封装软字幕…") == (
        1,
        1,
        ep.PHASE_ENCODE,
    )


def test_format_eta_short_is_dock_readable():
    assert ep.format_eta_short(22) == "0:22"
    assert ep.format_eta_short(725) == "12:05"
    assert ep.format_eta_short(5100) == "1:25"
    assert ep.format_eta_short(None) == "--:--"


def test_snapshot_extras_only_carry_meaningful_keys():
    tracker = _tracker(duration=100.0)
    tracker.feed("out_time_us", "5000000")
    extras = tracker.snapshot().to_extras()
    assert extras["progress_pct"] == pytest.approx(5.0)
    assert extras["out_s"] == pytest.approx(5.0)
    # 没有 frame / fps / total_size 时不占键（前端按缺省处理）。
    assert "frame" not in extras and "fps" not in extras and "total_size" not in extras


def test_should_emit_throttles_but_never_stalls_on_flat_percent():
    clock = FakeClock()
    tracker = _tracker(duration=1000.0, clock=clock)
    tracker.feed("out_time_us", "100000000")  # 100s / 1000s = 10%
    assert tracker.should_emit() is True
    clock.tick(0.1)
    assert tracker.should_emit() is False
    clock.tick(2.0)  # 百分比没动，但已经超过 SAME_PCT_REFRESH_S
    assert tracker.should_emit() is True


# ---------------------------------------------------------------------------
# P2（2026-12-14）：编码段进度必须能走到 100%，不能停在 98.1%
# ---------------------------------------------------------------------------


def test_pump_keeps_float_percent_instead_of_truncating_to_int():
    """`pump` 交给 `on_progress` 的整型 pct 最高只有 99，浮点读数必须单独透传。"""
    clock = FakeClock()
    tracker = _tracker(duration=100.0, clock=clock)
    tracker.feed("out_time_us", "99990000")  # 99.99s / 100s
    seen: list[dict] = []
    ep.pump(tracker, lambda out_s, pct, extras: seen.append({"pct": pct, "extras": extras}), 100.0)
    assert seen, "pump 必须上报一次"
    assert seen[-1]["pct"] == 99, "整型口径仍是 99（旧客户端/CLI 读它）"
    # 浮点读数保留了真实进度，`video_export.progress` 靠它算比例
    assert seen[-1]["extras"]["progress_pct"] == pytest.approx(99.99)


def test_phase_for_burn_without_subtitles_is_single_phase():
    assert ep.phase_for("burn", 0.5, 0.0, "正在转码导出…") == (1, 1, ep.PHASE_ENCODE)


def test_video_export_progress_emits_total_s_and_speed_x(tmp_path, monkeypatch):
    """进度回调必须透出 total_s（等于 plan.duration）与数值倍速 speed_x。"""
    import io
    from pathlib import Path

    from core import video_export

    src = tmp_path / "sample.mp4"
    src.write_bytes(b"0" * 4096)
    info = video_export.SourceInfo(
        width=640, height=360, duration=948.167, has_video=True, has_audio=False,
        video_codec="h264", fps=30.0, size=4096,
    )
    options = video_export.ExportOptions(
        mode="burn", track="none", resolution="source", preset="standard",
        export_srt=False, write_chapters=False,
    )

    class FakePopen:
        def __init__(self, cmd, **_kwargs):
            out_arg = Path(cmd[-1])
            if out_arg.suffix.lower() in {".mp4", ".mkv"} and out_arg.is_absolute():
                out_arg.write_bytes(b"x" * 2048)
            self.stdout = io.StringIO(
                "speed=3.45x\nframe=120\nfps=64.0\nout_time_us=256000000\nprogress=continue\n"
            )
            self.returncode = 0

        def poll(self):
            return self.returncode

        def wait(self, timeout=None):
            return self.returncode

    monkeypatch.setattr("subprocess.Popen", FakePopen)
    events: list[dict] = []
    video_export.run_export(
        src, [], info, options, tmp_path / "out",
        on_progress=lambda ratio, stage, extra: events.append(dict(extra or {})),
    )
    with_speed = [ev for ev in events if "speed_x" in ev]
    assert with_speed, f"缺少 speed_x 遥测：{events}"
    assert with_speed[0]["speed_x"] == pytest.approx(3.45)
    assert with_speed[0]["total_s"] == pytest.approx(948.167)
    assert with_speed[0]["phase_index"] == 1 and with_speed[0]["phase_total"] == 1

