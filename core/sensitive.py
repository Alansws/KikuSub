"""项目级安全模式（standard / sensitive）：纯数据结构、校验与按媒体指纹落盘。

针对敏感/成人影片提供物理级零泄露隔离开关（见 `docs/Agent全托管与CLI演进方案-2026-12.md` §2.1）：
- ``standard``：常规影片，CLI 与外部 Agent 可读取字幕正文与多帧证据；
- ``sensitive``：敏感影片，CLI 输出强脱敏且禁止向外暴露裸图路径，全部内容留在
  127.0.0.1 本机模型或人工外带中转通道内处理。

按媒体身份（路径 + 文件大小 + mtime 指纹）独立落盘到：
``{output_dir}/modes/{stem}.{指纹}.mode.json``，同一部影片下次打开自动保持
``sensitive``，绝不会因重启或切回而被误重置为 ``standard``。

本模块属于 ``core/`` 纯内核，禁止引入 FastAPI / Gradio / UI 依赖。
"""

from __future__ import annotations

import hashlib
import json
import logging
import time
from pathlib import Path

from .textio import write_text_atomic

log = logging.getLogger(__name__)

MODE_STANDARD = "standard"
MODE_SENSITIVE = "sensitive"
VALID_MODES = (MODE_STANDARD, MODE_SENSITIVE)
SENSITIVE_VERSION = 1


def normalize_mode(value: str | None, *, strict: bool = False) -> str:
    """规范化安全模式字符串。``strict=True`` 时遇到非法值抛 ``ValueError``。"""
    raw = str(value or "").strip().lower()
    if raw in VALID_MODES:
        return raw
    if strict:
        raise ValueError(f"不支持的安全模式：{value!r}（仅支持 standard / sensitive）")
    return MODE_STANDARD


def is_sensitive(mode: str | None) -> bool:
    return normalize_mode(mode) == MODE_SENSITIVE


def _identity(media_path: str | Path) -> str:
    """媒体指纹：绝对路径 + 文件大小 + mtime（文件不存在时退化为路径）。"""
    path = Path(str(media_path or "")).expanduser()
    try:
        resolved = path.resolve()
    except OSError:
        resolved = path
    try:
        stat = resolved.stat()
        fingerprint = f"{resolved}|{stat.st_size}|{int(stat.st_mtime_ns)}"
    except OSError:
        fingerprint = str(resolved)
    return hashlib.sha1(fingerprint.encode("utf-8")).hexdigest()[:16]


def store_path(output_dir: str | Path, media_path: str | Path) -> Path:
    """安全模式边车：`{output_dir}/modes/{stem}.{指纹}.mode.json`。"""
    stem = Path(str(media_path or "")).stem or "media"
    return Path(output_dir) / "modes" / f"{stem}.{_identity(media_path)}.mode.json"


def load_mode(output_dir: str | Path, media_path: str | Path) -> dict:
    """读取当前媒体的安全模式；不存在或损坏时退回 ``standard``（remembered=False）。"""
    if not str(media_path or "").strip():
        return {"mode": MODE_STANDARD, "remembered": False, "updated_at": 0.0}
    path = store_path(output_dir, media_path)
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {"mode": MODE_STANDARD, "remembered": False, "updated_at": 0.0}
    if not isinstance(data, dict):
        return {"mode": MODE_STANDARD, "remembered": False, "updated_at": 0.0}
    raw_mode = data.get("mode")
    if str(raw_mode or "").strip().lower() not in VALID_MODES:
        return {"mode": MODE_STANDARD, "remembered": False, "updated_at": 0.0}
    try:
        updated_at = float(data.get("updated_at") or 0.0)
    except (TypeError, ValueError):
        updated_at = 0.0
    return {
        "mode": normalize_mode(raw_mode),
        "remembered": True,
        "updated_at": updated_at,
    }


def save_mode(output_dir: str | Path, media_path: str | Path, mode: str) -> Path | None:
    """原子落盘当前媒体的安全模式。失败仅记日志不抛出（由内存状态继续生效）。"""
    normalized = normalize_mode(mode, strict=True)
    if not str(media_path or "").strip():
        return None
    path = store_path(output_dir, media_path)
    payload = {
        "version": SENSITIVE_VERSION,
        "mode": normalized,
        "updated_at": round(time.time(), 3),
    }
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        write_text_atomic(path, json.dumps(payload, ensure_ascii=False, indent=2) + "\n")
        return path
    except OSError:
        log.warning("安全模式落盘失败 | %s", path, exc_info=True)
        return None
