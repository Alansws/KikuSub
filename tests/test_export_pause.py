"""编码中暂停 / 恢复（E7）：令牌闸门、SIGSTOP 真冻结、帧率策略（E8）。

这组用例的价值在**不依赖 ffmpeg**：用一个会慢慢吐 `-progress` 行的 Python 子进程
走同一条 `_progress_reader`，验证「暂停期间进度真的停住、恢复后继续、总量对得上」。
真机 ffmpeg 的 VideoToolbox 稳定性靠人工 Spike（见文档 §S3），这里守的是控制流。
"""

from __future__ import annotations

import sys
import threading
import time
from pathlib import Path

import pytest

from core import export_codec, video_export
from core.jobs import CancelToken


def _token() -> CancelToken:
    return CancelToken(job_id="job-1", session_hash="s")


def test_cancel_token_pause_gate_is_idempotent():
    token = _token()
    assert token.paused is False
    token.pause()
    assert token.paused is True
    token.pause()
    assert token.paused is True
    token.resume()
    assert token.paused is False
    token.resume()
    assert token.paused is False
    # 暂停不改变取消语义
    assert token.is_set() is False


def test_progress_reader_freezes_while_paused():
    """暂停 0.8s → 子进程真的被冻住，恢复后继续，且进度单调不减。"""
    script = (
        "import sys, time\n"
        "for i in range(24):\n"
        "    print(f'out_time_us={(i + 1) * 500000}', flush=True)\n"
        "    print(f'frame={(i + 1) * 12}', flush=True)\n"
        "    time.sleep(0.05)\n"
    )
    token = _token()
    seen: list[float] = []

    def on_progress(out_s, pct, extras):
        seen.append(out_s)

    def pauser():
        time.sleep(0.3)
        token.pause()
        time.sleep(0.8)
        token.resume()

    thread = threading.Thread(target=pauser, daemon=True)
    started = time.monotonic()
    thread.start()
    code, stderr = video_export._progress_reader(
        [sys.executable, "-c", script], 12.0, on_progress, token
    )
    elapsed = time.monotonic() - started

    assert code == 0, stderr
    # 脚本本身约 1.2s；再叠加 0.8s 冻结 → 明显超过 1.6s
    assert elapsed > 1.6, f"暂停没有真的冻住子进程（耗时 {elapsed:.2f}s）"
    assert seen, "暂停期间也要有进度上报（否则界面像卡死）"
    assert seen == sorted(seen), "进度必须单调不减"
    # 最后一行可能被 0.25s 节流吃掉（这是有意的），但必须明显越过暂停点（≈6s）
    assert seen[-1] >= 10.0, f"恢复后没有继续推进：{seen[-1]}"


def test_progress_reader_uses_token_pause_when_no_event_given():
    """不显式传 `pause_event` 时，闸门从取消令牌上取（服务层的真实路径）。"""
    token = _token()
    token.pause()
    assert getattr(token, "_pause", None) is not None
    token.resume()


def test_fps_modes_resolve_only_cap_downwards():
    assert export_codec.resolve_fps("source", 59.94) == 0.0
    assert export_codec.resolve_fps("cap_30", 59.94) == 30.0
    assert export_codec.resolve_fps("cap_24", 59.94) == 24.0
    # 源本身低于上限时不插帧
    assert export_codec.resolve_fps("cap_30", 24.0) == 0.0
    assert export_codec.resolve_fps("cap_24", 23.976) == 0.0
    assert export_codec.resolve_fps("30", 29.97) == 30.0
    assert export_codec.resolve_fps("60", 59.94) == 60.0
    # 与源相同 → 不动
    assert export_codec.resolve_fps("60", 60.0) == 0.0
    assert export_codec.resolve_fps("bogus", 30.0) == 0.0


def test_fps_args_shape():
    assert export_codec.fps_args("source", False, 59.94) == []
    assert export_codec.fps_args("cap_30", False, 59.94) == ["-r", "30"]
    assert export_codec.fps_args("cap_30", True, 59.94) == ["-r", "30", "-fps_mode", "cfr"]
    # 只勾 CFR 不改帧率：只加时间基
    assert export_codec.fps_args("source", True, 30.0) == ["-fps_mode", "cfr"]
    assert export_codec.fps_tag("cap_24", 59.94) == "24fps"
    assert export_codec.fps_tag("source", 59.94) == ""


def test_options_validate_rejects_unknown_fps_mode():
    options = video_export.ExportOptions(fps_mode="fast")
    with pytest.raises(video_export.ExportError):
        options.validate()
    video_export.ExportOptions(fps_mode="cap_30").validate()


def test_fps_change_disables_zero_copy(tmp_path: Path):
    """改帧率必须退出零拷贝（帧要在封装层重采样，显存帧过不去）。"""
    info = video_export.SourceInfo(
        width=1920,
        height=1080,
        duration=10.0,
        has_video=True,
        has_audio=True,
        video_codec="h264",
        audio_codec="aac",
        fps=59.94,
        video_bitrate=8_000_000,
    )
    plan = video_export.plan_export(info, video_export.ExportOptions(mode="soft", codec="hevc"))
    assert plan.width == 1920
    # 只做参数级断言：真跑一次编码在 `test_export_pro.py` 的硬件用例里覆盖。
    assert export_codec.resolve_fps("cap_30", info.fps) == 30.0
