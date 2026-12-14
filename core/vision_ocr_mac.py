"""macOS 原生 Apple Vision 时序文字扫描器（`kikusub-vision-ocr`）的 Python 封装。

纯内核模块：零 torch / FastAPI 依赖，只做「找到二进制 → 调它 → 解析 JSON」。
真正的识别在 `tools/vision_ocr_mac/main.swift`（约 150 行 Swift，无 AppKit，
纯后台、零 Dock 图标，符合无窗口铁律）。

为什么用它：`VNRecognizeTextRequest` 在 `.accurate` 档对日文汉字 / 假名的召回
远高于帧差法能覆盖的场景，而且**逐帧独立识别**——不依赖背景是否静止，所以
「连续运动镜头 + 5 张叠加文字卡」也能按出现 / 隐藏切成 5 段（实测 60 帧 8.9s，
编译成原生二进制后 1.5–2.5s）。

不可用时（非 macOS / CI / 没编译）一律返回空，让上层平滑降级到纯 CPU 网格兜底。
"""

from __future__ import annotations

import json
import sys
from pathlib import Path
from typing import Sequence

from . import paths
from .procutil import CommandTimeout, run_command
from .vision_timeline import VisionBlock

DEFAULT_LANGS = ("ja-JP", "zh-Hans", "en-US")
DEFAULT_CONCURRENCY = 4
DEFAULT_MIN_CONFIDENCE = 0.25
DEFAULT_TIMEOUT_S = 60.0


class VisionOcrError(RuntimeError):
    """原生扫描器缺失、执行失败或输出不是合法 JSON。"""


def is_available() -> bool:
    """这台机器能不能跑原生 Apple Vision 扫描（macOS + 二进制存在且可执行）。"""
    if sys.platform != "darwin":
        return False
    return paths.vision_ocr_bin() is not None


def scan_frames_dir(
    frames_dir: str | Path,
    *,
    level: str = "accurate",
    langs: Sequence[str] = DEFAULT_LANGS,
    concurrency: int = DEFAULT_CONCURRENCY,
    min_confidence: float = DEFAULT_MIN_CONFIDENCE,
    timeout: float = DEFAULT_TIMEOUT_S,
    cancel_event=None,
) -> dict[str, list[VisionBlock]]:
    """对目录下全部 ``.jpg`` / ``.png`` 执行一次批量识别。

    返回 ``{文件名: [VisionBlock, ...]}``；文件名（不含目录）与
    :func:`core.evidence_frames.extract_scan_jpegs` 产出的 ``path.name`` 一致，
    调用方按同一顺序配对时间戳即可。

    坐标系与 Apple Vision 相同：归一化、左下原点、``y`` 向上。
    """
    binary = paths.vision_ocr_bin()
    if not binary:
        raise VisionOcrError("找不到 kikusub-vision-ocr（先跑 bash tools/pack/build_vision_ocr.sh）")
    directory = Path(frames_dir)
    if not directory.is_dir():
        raise VisionOcrError(f"帧目录不存在：{directory}")

    cmd = [
        binary,
        "--dir",
        str(directory),
        "--level",
        "fast" if str(level).lower() == "fast" else "accurate",
        "--langs",
        ",".join(str(x) for x in langs) or ",".join(DEFAULT_LANGS),
        "--concurrency",
        str(max(1, min(16, int(concurrency)))),
        "--min-confidence",
        f"{max(0.0, min(1.0, float(min_confidence))):.3f}",
    ]
    try:
        res = run_command(cmd, timeout=timeout, cancel_event=cancel_event)
    except CommandTimeout as exc:
        raise VisionOcrError("Apple Vision 扫描超时") from exc
    if res.returncode != 0:
        detail = (res.stderr or "").strip().splitlines()
        raise VisionOcrError(
            f"Apple Vision 扫描失败（exit {res.returncode}）：{detail[-1] if detail else '无输出'}"
        )

    try:
        payload = json.loads(res.stdout or "{}")
    except json.JSONDecodeError as exc:
        raise VisionOcrError(f"Apple Vision 输出不是合法 JSON：{exc}") from exc

    out: dict[str, list[VisionBlock]] = {}
    for frame in payload.get("frames") or []:
        name = str(frame.get("file") or "")
        if not name:
            continue
        blocks: list[VisionBlock] = []
        for raw in frame.get("blocks") or []:
            text = str(raw.get("text") or "").strip()
            if not text:
                continue
            blocks.append(
                VisionBlock(
                    text=text,
                    confidence=float(raw.get("confidence") or 0.0),
                    x=float(raw.get("x") or 0.0),
                    y=float(raw.get("y") or 0.0),
                    w=float(raw.get("w") or 0.0),
                    h=float(raw.get("h") or 0.0),
                )
            )
        out[name] = blocks
    return out
