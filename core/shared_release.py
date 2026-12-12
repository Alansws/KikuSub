"""卸载「不归任何单个引擎」的共享模型缓存（内存生命周期专项 Phase 1）。

为什么单独成模块：`core/pipeline.py` 一 import 就会拉起 torch / transformers
（约 7 秒、350–600 MB）。而退出收尾和「一键释放内存」这两条路径**必须**能在一个
纯字幕核对的轻量会话里跑——那种会话里根本没有 torch，也就不该为了「释放」把它
加载起来（这正是 `core/mem_cleanup.py` 立下的规矩）。

所以这里只做一件事：**看 `sys.modules`**。模块没被 import 过，就说明对应模型
一定没加载，直接跳过。

覆盖的对象与它们的体量（本机实测）：

- `core.align_layer.LAYER`：Qwen CTC 对齐头，MPS 约 4.3 GB；
- `core.forced_aligner.LAYER`：Qwen3-ForcedAligner-0.6B，约 1.2 GB；
- `core.vad`：Silero（最多 4 份重复副本）+ WhisperSeg ONNX（约 200 MB）。
"""

from __future__ import annotations

import logging
import sys

log = logging.getLogger(__name__)

#: (日志里用的键, 模块名)。顺序 = 释放顺序：越大越先放。
SHARED_TARGETS: tuple[tuple[str, str], ...] = (
    ("aligner", "core.align_layer"),
    ("forced_aligner", "core.forced_aligner"),
    ("vad", "core.vad"),
)


def loaded_keys() -> list[str]:
    """当前进程里已 import 的共享模块（只读，供诊断接口用）。"""
    return [key for key, name in SHARED_TARGETS if name in sys.modules]


def release_shared_caches() -> list[str]:
    """卸载已加载的共享缓存，返回真正卸掉的键。"""
    released: list[str] = []
    for key, module_name in SHARED_TARGETS:
        module = sys.modules.get(module_name)
        if module is None:
            # 没 import 过 → 不可能有模型驻留。**不要**为了释放去 import。
            continue
        target = getattr(module, "LAYER", module)
        fn = getattr(target, "unload", None) or getattr(target, "release", None)
        if not callable(fn):
            continue
        try:
            if fn():
                released.append(key)
        except Exception:  # noqa: BLE001 - 一个失败不能连累其余
            log.warning("释放共享缓存失败 | %s", key, exc_info=True)
    return released
