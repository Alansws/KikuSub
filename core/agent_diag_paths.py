"""Agent 诊断运行目录命名、解析与按 run_id 锁定日期（纯标准库）。"""

from __future__ import annotations

import datetime
import os
import re
import threading
from pathlib import Path

RUNS_DIR_NAME = "agent_runs"

_SAFE_NAME_RE = re.compile(r"[^A-Za-z0-9\u4e00-\u9fff._-]+")
_RUN_FOLDER_SEG_RE = re.compile(
    r"^(\d{4}-\d{2}-\d{2})_(\d{6}-[0-9a-fA-F]{4}|\d{4,6})_(.+)$"
)
_RUN_FOLDER_DAY_RE = re.compile(r"^(\d{4}-\d{2}-\d{2})_(.+)$")
_DAY_PREFIX_RE = re.compile(r"^\d{4}-\d{2}-\d{2}$")

_DAY_CACHE_LOCK = threading.Lock()
# (os.path.abspath(str(runs_root)), safe_run_id, safe_stem) -> locked YYYY-MM-DD
_RUN_DAY_CACHE: dict[tuple[str, str, str], str] = {}
_MAX_RUN_DAY_CACHE = 512


def _today_str() -> str:
    return datetime.datetime.now().strftime("%Y-%m-%d")


def _safe_stem(media_stem: str) -> str:
    cleaned = _SAFE_NAME_RE.sub("_", str(media_stem or "").strip()).strip("._-")
    return (cleaned or "session")[:64]


def _safe_run_id(run_id: str) -> str:
    cleaned = re.sub(r"[^A-Za-z0-9-]+", "", str(run_id or "").strip())
    return cleaned[:24]


def _parse_run_folder_name(name: str) -> tuple[str, str, str]:
    """解析运行目录名，返回 ``(day, run_id, media_stem)``。"""
    text = str(name or "").strip()
    m = _RUN_FOLDER_SEG_RE.match(text)
    if m:
        return m.group(1), m.group(2), m.group(3)
    m2 = _RUN_FOLDER_DAY_RE.match(text)
    if m2:
        return m2.group(1), "", m2.group(2)
    return "", "", text


def runs_root(output_dir: str | Path) -> Path:
    return Path(output_dir) / RUNS_DIR_NAME


def _resolve_run_day(root: Path, safe_rid: str, safe_stem: str) -> str:
    """按 ``(runs_root, run_id, media_stem)`` 锁定跨零点运行的日期前缀。"""
    key = (os.path.abspath(str(root)), safe_rid, safe_stem)
    with _DAY_CACHE_LOCK:
        cached = _RUN_DAY_CACHE.get(key)
        if cached:
            return cached

        matched_days: list[str] = []
        if root.exists():
            suffix = f"_{safe_rid}_{safe_stem}"
            expected_len = 10 + len(suffix)
            try:
                for child in root.iterdir():
                    if not child.is_dir():
                        continue
                    day_p, rid, stem = _parse_run_folder_name(child.name)
                    if day_p and rid == safe_rid and stem == safe_stem:
                        matched_days.append(day_p)
                        continue
                    if (
                        len(child.name) == expected_len
                        and child.name.endswith(suffix)
                        and _DAY_PREFIX_RE.match(child.name[:10])
                    ):
                        matched_days.append(child.name[:10])
            except OSError:
                pass

        resolved_day = min(matched_days) if matched_days else _today_str()
        if len(_RUN_DAY_CACHE) >= _MAX_RUN_DAY_CACHE:
            _RUN_DAY_CACHE.clear()
        _RUN_DAY_CACHE[key] = resolved_day
        return resolved_day


def run_dir(
    output_dir: str | Path,
    media_stem: str,
    *,
    day: str | None = None,
    run_id: str | None = None,
) -> Path:
    root = runs_root(output_dir)
    safe_rid = _safe_run_id(run_id or "")
    safe_stem = _safe_stem(media_stem)
    if day:
        date_tag = day
    elif safe_rid:
        date_tag = _resolve_run_day(root, safe_rid, safe_stem)
    else:
        date_tag = _today_str()
    if safe_rid:
        return root / f"{date_tag}_{safe_rid}_{safe_stem}"
    return root / f"{date_tag}_{safe_stem}"
