"""JobRegistry / CancelToken 的并发语义测试（无第三方依赖）。"""

from __future__ import annotations

import threading
import time

import pytest

from core.jobs import SLOT_COMPUTE, SLOT_IO, JobBusy, JobRegistry, resolve_slot


def test_start_and_finish_release_slot():
    registry = JobRegistry()
    token = registry.start("session-a", "转写 A")
    assert registry.active() is token
    assert token.is_set() is False

    assert registry.finish(token) is True
    assert registry.active() is None
    assert token.finished is True


def test_second_start_is_rejected_while_active():
    registry = JobRegistry()
    first = registry.start("session-a", "转写 A")
    with pytest.raises(JobBusy) as info:
        registry.start("session-b", "转写 B")
    assert info.value.active is first


def test_stale_finish_cannot_release_new_job():
    registry = JobRegistry()
    first = registry.start("session-a", "第一个")
    registry.finish(first)
    second = registry.start("session-b", "第二个")

    assert registry.finish(first) is False
    assert registry.active() is second


def test_cancel_event_can_wake_waiters():
    registry = JobRegistry()
    token = registry.start("s", "等待")
    woke = threading.Event()

    def waiter():
        token.wait(2.0)
        woke.set()

    thread = threading.Thread(target=waiter)
    thread.start()
    time.sleep(0.05)
    token.cancel()
    assert woke.wait(1.0)
    thread.join(timeout=1.0)


def test_reset_clears_slot():
    registry = JobRegistry()
    token = registry.start("s", "x")
    registry.reset()
    assert registry.active() is None
    assert token.finished is True
    # reset 后可以重新占用
    registry.start("s2", "y")


def test_compute_and_io_slots_run_concurrently():
    registry = JobRegistry()
    compute_tok = registry.start("s-compute", "转写 A", slot=SLOT_COMPUTE)
    io_tok = registry.start("s-io", "AI 润色 B", slot=SLOT_IO)

    assert compute_tok.slot == SLOT_COMPUTE
    assert io_tok.slot == SLOT_IO
    assert registry.active(SLOT_COMPUTE) is compute_tok
    assert registry.active(SLOT_IO) is io_tok
    # 无参数 active() 优先返回 compute
    assert registry.active() is compute_tok
    assert registry.active_all() == {SLOT_COMPUTE: compute_tok, SLOT_IO: io_tok}

    # 释放 io 不影响 compute
    assert registry.finish(io_tok) is True
    assert registry.active(SLOT_IO) is None
    assert registry.active(SLOT_COMPUTE) is compute_tok

    # 释放 compute
    assert registry.finish(compute_tok) is True
    assert registry.active() is None


def test_same_slot_conflict_reports_slot_and_active_token():
    registry = JobRegistry()
    io_tok = registry.start("s1", "AI 润色", slot=SLOT_IO)
    with pytest.raises(JobBusy) as exc:
        registry.start("s2", "AI 翻译", slot=SLOT_IO)
    assert exc.value.slot == SLOT_IO
    assert exc.value.active is io_tok
    assert "网络 I/O 槽" in str(exc.value)


def test_invalid_slot_raises_value_error():
    registry = JobRegistry()
    with pytest.raises(ValueError, match="unknown job slot"):
        registry.start("s1", "未知", slot="gpu")


def test_kill_switch_forces_compute_slot(monkeypatch: pytest.MonkeyPatch):
    assert resolve_slot("ai-polish") == SLOT_IO
    assert resolve_slot("transcribe") == SLOT_COMPUTE
    assert resolve_slot("unknown-kind") == SLOT_COMPUTE

    monkeypatch.setenv("KIKUSUB_JOB_SLOTS", "0")
    assert resolve_slot("ai-polish") == SLOT_COMPUTE
    assert resolve_slot("ai-translate") == SLOT_COMPUTE
    assert resolve_slot("download") == SLOT_COMPUTE
