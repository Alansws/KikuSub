"""进程内存诊断与加速器缓存回收（纯内核模块，零 UI / 零 FastAPI 依赖）。

为什么单独成模块（2026-12-12，内存生命周期专项 Phase 1）：

- **七处释放路径各写一遍，且都没排空异步队列**：`core/separate.py`、`core/transcribe.py`、
  `core/qwen_ctc.py`、`core/forced_aligner.py`、`core/tts/clone_engine.py`、
  `core/align_layer.py`、`server/app.py` 都各自写了 `gc.collect()` + `torch.mps.empty_cache()`，
  但**没有一处**先调 `torch.mps.synchronize()`。MPS 是异步队列：kernel 还在跑时
  `empty_cache()` 只能归还一部分，剩下的等 kernel 结束才释放——用户看到的就是
  「卸载了但内存没降」。
- **清理路径不许 import torch**：`release()` 里写 `import torch` 会让一个本来只想
  清 Python 堆的调用变成 7 秒冷加载（还会把 350–600 MB 常驻内存重新吃回来）。
  这里一律先看 `sys.modules`，**绝不为清理而加载**。
- **`ru_maxrss` 是历史峰值不是当前值**：活动监视器里看到的「内存」是实时驻留，
  用峰值判断「释放有没有生效」会永远得到「没降」。macOS 上这里走
  `task_info(MACH_TASK_BASIC_INFO)` 读实时 `resident_size`。

约束：本模块不 import `torch` / `onnxruntime` / `psutil`，也不 import 任何 `server.*`。
"""

from __future__ import annotations

import ctypes
import ctypes.util
import gc
import logging
import os
import sys

log = logging.getLogger(__name__)

#: `task_info()` 的 flavor：`MACH_TASK_BASIC_INFO`（mach/task_info.h）。
_MACH_TASK_BASIC_INFO = 20


class _TimeValue(ctypes.Structure):
    _fields_ = [("seconds", ctypes.c_int), ("microseconds", ctypes.c_int)]


class _MachTaskBasicInfo(ctypes.Structure):
    """`mach_task_basic_info_data_t`（64 位）。字段顺序不能改。"""

    _fields_ = [
        ("virtual_size", ctypes.c_uint64),
        ("resident_size", ctypes.c_uint64),
        ("resident_size_max", ctypes.c_uint64),
        ("user_time", _TimeValue),
        ("system_time", _TimeValue),
        ("policy", ctypes.c_int),
        ("suspend_count", ctypes.c_int),
    ]


_LIBSYSTEM = None


def _libsystem():
    """惰性加载 libSystem（失败返回 None，所有调用方都要能容忍）。"""
    global _LIBSYSTEM
    if _LIBSYSTEM is not None:
        return _LIBSYSTEM
    try:
        name = ctypes.util.find_library("System") or "/usr/lib/libSystem.B.dylib"
        _LIBSYSTEM = ctypes.CDLL(name)
    except Exception:  # noqa: BLE001 - 拿不到就退回 ru_maxrss
        log.debug("libSystem 不可用，内存读数退回 ru_maxrss", exc_info=True)
        _LIBSYSTEM = False
    return _LIBSYSTEM


def _darwin_resident_bytes() -> int | None:
    """实时驻留内存（字节）；非 macOS 或调用失败返回 None。"""
    if sys.platform != "darwin":
        return None
    lib = _libsystem()
    if not lib:
        return None
    try:
        task = ctypes.c_uint.in_dll(lib, "mach_task_self_").value
        info = _MachTaskBasicInfo()
        count = ctypes.c_int(ctypes.sizeof(info) // ctypes.sizeof(ctypes.c_int))
        ret = lib.task_info(
            ctypes.c_uint(task),
            ctypes.c_int(_MACH_TASK_BASIC_INFO),
            ctypes.byref(info),
            ctypes.byref(count),
        )
        if ret != 0:
            return None
        return int(info.resident_size)
    except Exception:  # noqa: BLE001 - 结构体/符号不匹配时退回 ru_maxrss
        log.debug("task_info 读取驻留内存失败", exc_info=True)
        return None


def process_rss_mb() -> float:
    """当前进程的物理驻留内存（MB）。

    macOS 用 `task_info` 读**实时** `resident_size`；其它平台退回
    `resource.getrusage().ru_maxrss`（Linux 是 KB、macOS 是字节，这里都按字节处理，
    并明确标注它是峰值——调用方不该拿它做「释放是否生效」的唯一判据）。
    """
    live = _darwin_resident_bytes()
    if live is not None:
        return round(live / (1024 * 1024), 1)
    try:
        import resource

        raw = float(resource.getrusage(resource.RUSAGE_SELF).ru_maxrss)
        # Linux 给 KB，macOS 给字节；用 sys.platform 区分，别猜。
        if sys.platform == "darwin":
            return round(raw / (1024 * 1024), 1)
        return round(raw / 1024, 1)
    except Exception:  # noqa: BLE001
        return 0.0


def _vm_stat_available_mb() -> float | None:
    """macOS 可用内存估算（free + inactive + speculative）。

    走 `core.procutil.run_command`（红线 3：不许裸 subprocess），只在用户打开
    设置页「本机总览」或点「释放内存」时被调，不在热路径上。
    """
    if sys.platform != "darwin":
        return None
    try:
        from .procutil import run_command

        proc = run_command(["vm_stat"], timeout=2.0)
        if proc.returncode != 0:
            return None
        page_size = 16384
        buckets: dict[str, int] = {}
        for line in (proc.stdout or "").splitlines():
            if "page size of" in line:
                digits = "".join(ch for ch in line.split("page size of")[-1] if ch.isdigit())
                if digits:
                    page_size = int(digits)
                continue
            key, _, rest = line.partition(":")
            digits = "".join(ch for ch in rest if ch.isdigit())
            if key.strip() and digits:
                buckets[key.strip()] = int(digits)
        free = (
            buckets.get("Pages free", 0)
            + buckets.get("Pages inactive", 0)
            + buckets.get("Pages speculative", 0)
        )
        if not free:
            return None
        return round(free * page_size / (1024 * 1024), 1)
    except Exception:  # noqa: BLE001 - 读数失败不该影响诊断接口
        log.debug("vm_stat 读取失败", exc_info=True)
        return None


def physical_memory_mb() -> dict:
    """物理内存总量与可用量（MB）；拿不到的分项给 None。"""
    total: float | None = None
    try:
        total = round(os.sysconf("SC_PHYS_PAGES") * os.sysconf("SC_PAGE_SIZE") / (1024 * 1024), 1)
    except (ValueError, OSError, AttributeError):
        total = None
    return {"total_mb": total, "available_mb": _vm_stat_available_mb()}


def _malloc_zone_pressure_relief() -> bool:
    """让 libmalloc 把空余页归还 OS（macOS 专用，失败静默）。

    CPython 的 pymalloc arena 与 PyTorch 的 malloc 块在 `free()` 之后仍被
    libmalloc 攥着；`malloc_zone_pressure_relief(NULL, 0)` 是官方提供的「把能还的
    都还给系统」入口。只在 macOS 调，且失败一律忽略——它只是锦上添花。
    """
    if sys.platform != "darwin":
        return False
    lib = _libsystem()
    if not lib:
        return False
    try:
        fn = lib.malloc_zone_pressure_relief
        fn.argtypes = [ctypes.c_void_p, ctypes.c_size_t]
        fn.restype = ctypes.c_size_t
        fn(None, 0)
        return True
    except Exception:  # noqa: BLE001
        log.debug("malloc_zone_pressure_relief 调用失败", exc_info=True)
        return False


def _flush_mps(torch) -> bool:
    """MPS：**先 synchronize 再 empty_cache**，顺序反了只能归还一部分。"""
    try:
        mps_backend = getattr(getattr(torch, "backends", None), "mps", None)
        if mps_backend is None or not mps_backend.is_available():
            return False
        try:
            torch.mps.synchronize()
        except Exception:  # noqa: BLE001 - 没有未完成 kernel 时个别版本会抛
            log.debug("torch.mps.synchronize 失败（继续 empty_cache）", exc_info=True)
        torch.mps.empty_cache()
        return True
    except Exception:  # noqa: BLE001
        log.debug("MPS 缓存回收失败", exc_info=True)
        return False


def _flush_cuda(torch) -> bool:
    try:
        cuda = getattr(torch, "cuda", None)
        if cuda is None or not cuda.is_available():
            return False
        try:
            cuda.synchronize()
        except Exception:  # noqa: BLE001
            log.debug("torch.cuda.synchronize 失败（继续 empty_cache）", exc_info=True)
        cuda.empty_cache()
        return True
    except Exception:  # noqa: BLE001
        return False


def release_accelerator_memory(*, force_malloc_trim: bool = True) -> dict:
    """回收 Python 堆 + 加速器缓存 + libmalloc 空余页，返回可写进日志的读数。

    **绝不 import torch**：只看 `sys.modules`。用户只做纯字幕核对时进程里没有
    torch，这个函数就该是「两次 gc.collect() 然后立刻返回」。
    """
    result: dict = {"gc_collected": 0, "mps": False, "cuda": False, "malloc_relief": False}
    # 两轮：第一轮触发 `__del__`，第二轮收掉第一轮析构时新产生的循环引用。
    for _ in range(2):
        try:
            result["gc_collected"] += int(gc.collect())
        except Exception:  # noqa: BLE001
            break
    torch = sys.modules.get("torch")
    if torch is not None:
        result["mps"] = _flush_mps(torch)
        result["cuda"] = _flush_cuda(torch)
    if force_malloc_trim:
        result["malloc_relief"] = _malloc_zone_pressure_relief()
    result["rss_mb"] = process_rss_mb()
    return result


def torch_loaded() -> bool:
    """torch 是否已经在进程里（诊断接口与测试都用它，避免各自判一遍）。"""
    return "torch" in sys.modules
