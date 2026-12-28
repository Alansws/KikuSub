"""双引擎预检的内存口径：8GB 拒绝、16GB 放行、探测失败不误拦。"""

from __future__ import annotations

from core import memory


def test_low_memory_is_rejected(monkeypatch):
    monkeypatch.setattr(memory, "total_ram_gb", lambda: 8.0)
    assert "12GB" in memory.dual_memory_error()


def test_16gb_is_allowed(monkeypatch):
    monkeypatch.setattr(memory, "total_ram_gb", lambda: 16.0)
    assert memory.dual_memory_error() == ""


def test_unknown_memory_does_not_block(monkeypatch):
    monkeypatch.setattr(memory, "total_ram_gb", lambda: 0.0)
    assert memory.dual_memory_error() == ""


def test_vm_stat_available_mb_and_gb_share_single_parser(monkeypatch):
    import subprocess

    from core import mem_cleanup, procutil

    sample = (
        "Mach Virtual Memory Statistics: (page size of 16384 bytes)\n"
        "Pages free:                                1000.\n"
        "Pages inactive:                            2000.\n"
        "Pages speculative:                          500.\n"
        "Pages wired down:                        999999.\n"
    )
    monkeypatch.setattr(mem_cleanup.sys, "platform", "darwin")
    monkeypatch.setattr(memory.sys, "platform", "darwin")
    monkeypatch.setattr(
        procutil,
        "run_command",
        lambda argv, timeout=2.0: subprocess.CompletedProcess(argv, 0, sample, ""),
    )
    expected_mb = round(3500 * 16384 / (1024 * 1024), 1)
    assert mem_cleanup.vm_stat_available_mb() == expected_mb
    assert memory.available_ram_gb() == round(expected_mb / 1024.0, 1)


def test_vm_stat_failure_returns_none_and_zero(monkeypatch):
    import subprocess

    from core import mem_cleanup, procutil

    monkeypatch.setattr(mem_cleanup.sys, "platform", "darwin")
    monkeypatch.setattr(memory.sys, "platform", "darwin")
    monkeypatch.setattr(
        procutil,
        "run_command",
        lambda argv, timeout=2.0: subprocess.CompletedProcess(argv, 1, "", "boom"),
    )
    assert mem_cleanup.vm_stat_available_mb() is None
    assert memory.available_ram_gb() == 0.0

    def raise_err(argv, timeout=2.0):
        raise RuntimeError("vm_stat failed")

    monkeypatch.setattr(procutil, "run_command", raise_err)
    assert mem_cleanup.vm_stat_available_mb() is None
    assert memory.available_ram_gb() == 0.0
