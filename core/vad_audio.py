"""人声分离后的 VAD 参考音频解码（内存生命周期专项 Phase 1）。

**问题**：`vad_only` 分离模式下，一次整片转写在内存里同时挂着三份全片 float32 数组
——`audio`（送 ASR 的原声）、`vad_audio`（分离人声，只给 VAD 切分看）、
`vad_level_audio`（未归一化的真实电平，只给绝对能量门控用）。2 小时影片约
**1.38 GB**，而后两份在前 2 秒的 VAD 里就用完了，剩下的几十分钟解码循环一直
被 `transcribe_file` 的栈帧钉着。

**做法**：把这两份的解码收进本模块，由**运行解码循环的那一帧**调用
（`_transcribe_array` / `transcribe_array`），用完立刻置 `None`。这样：

- 解码函数返回时它自己的栈帧销毁，数组只被调用方持有；
- 调用方在 VAD 结束后显式 `vad_audio = vad_level_audio = None`，引用计数归零；
- `transcribe_file` 不再持有这两份数组（它只往下传路径），长片峰值直接少 ~900 MB。

数值行为必须与旧实现逐字节一致，所以这里只搬「怎么解」不改变任何参数：
VAD 检测仍用 `dynaudnorm` 档位（换档会移动切分边界，见红线 4），另解一份**不归一化**
的真实电平，并按峰值归一化增益还原。
"""

from __future__ import annotations

from pathlib import Path

import numpy as np


def decode_vad_reference(
    vad_audio_path: str | Path,
    *,
    enable_loudnorm: bool,
    cancel_event=None,
) -> tuple[np.ndarray, np.ndarray]:
    """解码 `(vad_audio, vad_level_audio)`；调用方负责用完立刻放手。

    两份都走 `core.audio_cache`，与 ASR 原声同参数时不会多一次 ffmpeg 解码。
    取消（`CommandCancelled`）由调用方处理：这里不吞异常，因为它决定任务是否
    立刻结束。
    """
    # 延迟 import：`core.transcribe` 顶层会拉起 torch / transformers，
    # 而本模块可能被纯 VAD 的调用链 import 到。
    from .transcribe import load_audio_for_transcription

    vad_audio = load_audio_for_transcription(
        Path(vad_audio_path),
        enable_loudnorm=enable_loudnorm,
        tmp_prefix="kikusub-vad-only-",
        cancel_event=cancel_event,
    )
    gains: list[float] = []
    level = load_audio_for_transcription(
        Path(vad_audio_path),
        enable_loudnorm=False,
        tmp_prefix="kikusub-vad-level-",
        cancel_event=cancel_event,
        peak_gain_out=gains,
    )
    gain = float(gains[0]) if gains else 1.0
    if gain not in (0.0, 1.0):
        level = level / gain
    return vad_audio, level
