"""人耳物理边界交接队列（handoff）：记录 Agent 多轮重识仍无法收敛的极少数片段。

当 Agent 在某个时间窗内用尽换引擎 / 调 VAD / 人声分离 / 轻声兜底（默认上限 3 轮）
仍无法确认台词（如极轻气声、耳语、被强噪声彻底掩盖的呢喃），通过本模块把该精确
时间段、原因、已尝试参数与电平证据落盘登记，整片结束后统一交由人耳兜底。

落盘路径：`{output_dir}/handoff/{stem}.{媒体指纹}.handoff.json`（原子写入）。
本模块属于 ``core/`` 纯内核，禁止引入 FastAPI / Gradio / UI 依赖。
"""

from __future__ import annotations

import json
import logging
import math
import time
import uuid
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from .dual_scope import format_clock
from . import sidecar
from .textio import write_text_atomic

log = logging.getLogger(__name__)


def format_clock_precise(seconds: float) -> str:
    """``588.614`` → ``09:48.614``；超过一小时用两位小时 ``01:02:03.450``。"""
    total = max(0.0, float(seconds or 0.0))
    whole = int(total)
    ms = int(round((total - whole) * 1000))
    if ms >= 1000:
        whole += 1
        ms = 0
    hours, rest = divmod(whole, 3600)
    minutes, secs = divmod(rest, 60)
    if hours:
        return f"{hours:02d}:{minutes:02d}:{secs:02d}.{ms:03d}"
    return f"{minutes:02d}:{secs:02d}.{ms:03d}"

HANDOFF_VERSION = 1
STATUS_PENDING = "pending"
STATUS_RESOLVED = "resolved"
VALID_STATUSES = (STATUS_PENDING, STATUS_RESOLVED)
MAX_ITEMS = 500
MAX_REASON = 300
MAX_RESOLUTION = 300
MAX_ATTEMPTS = 20


def store_path(
    output_dir: str | Path,
    media_path: str | Path,
    *,
    project_dir: str | Path | None = None,
) -> Path:
    """交接队列边车：`{project_dir}/handoff.json` 或 `{output_dir}/handoff/{stem}.{key}.handoff.json`。

    空路径的指纹退化成字面量 `default`（交接队列允许「还没有媒体」时先攒着）。
    """
    if project_dir:
        return Path(project_dir) / "handoff.json"
    return sidecar.sidecar_path(
        output_dir,
        media_path,
        subdir="handoff",
        suffix="handoff.json",
        empty_key="default",
        strip_whitespace=True,
    )


def _opt_float(value: Any) -> float | None:
    if value is None or value == "":
        return None
    try:
        num = float(value)
    except (TypeError, ValueError):
        return None
    if not math.isfinite(num):
        return None
    return round(num, 2)


def _normalize_attempts(raw: Any) -> list[dict[str, Any]]:
    if not isinstance(raw, list):
        return []
    out: list[dict[str, Any]] = []
    for entry in raw[:MAX_ATTEMPTS]:
        if isinstance(entry, dict):
            clean = {
                str(k)[:40]: (str(v)[:160] if isinstance(v, str) else v)
                for k, v in entry.items()
                if str(k).strip()
            }
            if clean:
                out.append(clean)
        elif isinstance(entry, str) and entry.strip():
            out.append({"summary": entry.strip()[:160]})
    return out


def normalize_status(value: str | None, *, strict: bool = False) -> str:
    raw = str(value or "").strip().lower()
    if raw in VALID_STATUSES:
        return raw
    if strict:
        raise ValueError(f"不支持的 handoff 状态：{value!r}（仅支持 pending / resolved）")
    return STATUS_PENDING


@dataclass
class HandoffItem:
    id: str
    start: float
    end: float
    reason: str = ""
    tried_attempts: list[dict[str, Any]] = field(default_factory=list)
    raw_dbfs: float | None = None
    vocals_dbfs: float | None = None
    status: str = STATUS_PENDING
    resolution: str = ""
    created_at: float = field(default_factory=lambda: round(time.time(), 3))
    updated_at: float = field(default_factory=lambda: round(time.time(), 3))

    def to_dict(self) -> dict[str, Any]:
        s0 = round(float(self.start), 3)
        s1 = round(float(self.end), 3)
        return {
            "id": self.id,
            "start": s0,
            "end": s1,
            "start_tc": format_clock_precise(s0),
            "end_tc": format_clock_precise(s1),
            "range_tc": f"{format_clock(s0)}–{format_clock(s1)}",
            "range_tc_precise": f"{format_clock_precise(s0)}–{format_clock_precise(s1)}",
            "dur": round(max(0.0, s1 - s0), 3),
            "reason": self.reason,
            "tried_attempts": list(self.tried_attempts),
            "raw_dbfs": self.raw_dbfs,
            "vocals_dbfs": self.vocals_dbfs,
            "status": self.status,
            "resolution": self.resolution,
            "created_at": self.created_at,
            "updated_at": self.updated_at,
        }

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> "HandoffItem | None":
        if not isinstance(data, dict):
            return None
        try:
            start = float(data["start"])
            end = float(data["end"])
        except (KeyError, TypeError, ValueError):
            return None
        if not (math.isfinite(start) and math.isfinite(end)) or start < 0 or end <= start:
            return None
        item_id = str(data.get("id") or "").strip()[:32] or uuid.uuid4().hex[:8]
        now = round(time.time(), 3)
        try:
            created_at = float(data.get("created_at") or now)
        except (TypeError, ValueError):
            created_at = now
        try:
            updated_at = float(data.get("updated_at") or created_at)
        except (TypeError, ValueError):
            updated_at = created_at
        return cls(
            id=item_id,
            start=round(start, 3),
            end=round(end, 3),
            reason=str(data.get("reason") or "").strip()[:MAX_REASON],
            tried_attempts=_normalize_attempts(data.get("tried_attempts")),
            raw_dbfs=_opt_float(data.get("raw_dbfs")),
            vocals_dbfs=_opt_float(data.get("vocals_dbfs")),
            status=normalize_status(data.get("status")),
            resolution=str(data.get("resolution") or "").strip()[:MAX_RESOLUTION],
            created_at=round(created_at, 3),
            updated_at=round(updated_at, 3),
        )


def _sort_items(items: list[HandoffItem]) -> list[HandoffItem]:
    return sorted(items, key=lambda item: (item.start, item.end, item.created_at, item.id))


def load_handoffs(
    output_dir: str | Path,
    media_path: str | Path,
    *,
    project_dir: str | Path | None = None,
) -> list[HandoffItem]:
    """读取当前媒体的人工交接队列；不存在或损坏时返回空列表。"""
    path = store_path(output_dir, media_path, project_dir=project_dir)
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return []
    if not isinstance(data, dict):
        return []
    raw_items = data.get("items")
    if not isinstance(raw_items, list):
        return []
    items: list[HandoffItem] = []
    seen_ids: set[str] = set()
    for raw in raw_items:
        item = HandoffItem.from_dict(raw)
        if item is None or item.id in seen_ids:
            continue
        seen_ids.add(item.id)
        items.append(item)
        if len(items) >= MAX_ITEMS:
            break
    return _sort_items(items)


def save_handoffs(
    output_dir: str | Path,
    media_path: str | Path,
    items: list[HandoffItem],
    *,
    project_dir: str | Path | None = None,
) -> Path | None:
    """原子落盘人工交接队列。"""
    path = store_path(output_dir, media_path, project_dir=project_dir)
    ordered = _sort_items(list(items))[:MAX_ITEMS]
    payload = {
        "version": HANDOFF_VERSION,
        "media_path": str(media_path or ""),
        "updated_at": round(time.time(), 3),
        "items": [item.to_dict() for item in ordered],
    }
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        write_text_atomic(path, json.dumps(payload, ensure_ascii=False, indent=2) + "\n")
        return path
    except OSError:
        log.warning("人工交接队列落盘失败 | %s", path, exc_info=True)
        return None


def add_handoff(
    output_dir: str | Path,
    media_path: str | Path,
    *,
    start: float,
    end: float,
    reason: str = "",
    tried_attempts: list[Any] | None = None,
    raw_dbfs: float | None = None,
    vocals_dbfs: float | None = None,
    project_dir: str | Path | None = None,
) -> tuple[HandoffItem, list[HandoffItem]]:
    """登记一条无法收敛的人耳兜底片段并立即持久化。"""
    s0 = float(start)
    s1 = float(end)
    if not (math.isfinite(s0) and math.isfinite(s1)):
        raise ValueError("起止时间必须为有限数值")
    if s0 < 0:
        raise ValueError("起始时间不能为负")
    if s1 <= s0:
        raise ValueError("结束时间必须大于起始时间")

    now = round(time.time(), 3)
    items = load_handoffs(output_dir, media_path, project_dir=project_dir)
    if len(items) >= MAX_ITEMS:
        raise ValueError(f"人工交接队列已达上限（{MAX_ITEMS} 条）")
    item = HandoffItem(
        id=uuid.uuid4().hex[:8],
        start=round(s0, 3),
        end=round(s1, 3),
        reason=str(reason or "").strip()[:MAX_REASON] or "多轮重识未收敛，需人耳确认",
        tried_attempts=_normalize_attempts(tried_attempts or []),
        raw_dbfs=_opt_float(raw_dbfs),
        vocals_dbfs=_opt_float(vocals_dbfs),
        status=STATUS_PENDING,
        resolution="",
        created_at=now,
        updated_at=now,
    )
    items.append(item)
    ordered = _sort_items(items)
    save_handoffs(output_dir, media_path, ordered, project_dir=project_dir)
    return item, ordered


def update_handoff(
    output_dir: str | Path,
    media_path: str | Path,
    item_id: str,
    *,
    status: str | None = None,
    resolution: str | None = None,
    reason: str | None = None,
    project_dir: str | Path | None = None,
) -> tuple[HandoffItem | None, list[HandoffItem]]:
    """更新指定交接条目状态（如标记 resolved / 重新打开 pending）并落盘。"""
    target_id = str(item_id or "").strip()
    if not target_id:
        return None, load_handoffs(output_dir, media_path, project_dir=project_dir)
    new_status = normalize_status(status, strict=True) if status is not None else None
    items = load_handoffs(output_dir, media_path, project_dir=project_dir)
    matched: HandoffItem | None = None
    for item in items:
        if item.id == target_id:
            if new_status is not None:
                item.status = new_status
            if resolution is not None:
                item.resolution = str(resolution).strip()[:MAX_RESOLUTION]
            if reason is not None:
                item.reason = str(reason).strip()[:MAX_REASON]
            item.updated_at = round(time.time(), 3)
            matched = item
            break
    if matched is not None:
        save_handoffs(output_dir, media_path, items, project_dir=project_dir)
    return matched, items


def delete_handoff(
    output_dir: str | Path,
    media_path: str | Path,
    item_id: str,
    *,
    project_dir: str | Path | None = None,
) -> tuple[bool, list[HandoffItem]]:
    """删除单条交接记录。"""
    target_id = str(item_id or "").strip()
    items = load_handoffs(output_dir, media_path, project_dir=project_dir)
    kept = [item for item in items if item.id != target_id]
    if len(kept) == len(items):
        return False, items
    save_handoffs(output_dir, media_path, kept, project_dir=project_dir)
    return True, kept


_VISUAL_OR_SILENT_HINTS = (
    "画面",
    "屏幕",
    "文字",
    "提示",
    "字幕卡",
    "标题",
    "告示",
    "onscreen",
    "has_onscreen_text",
    "视觉",
    "无开口",
    "未开口",
    "speech_likely=false",
    "speech_likely: false",
    "静音",
    "无声",
    "空白",
    "卡片",
)


def _is_visual_or_silent_handoff(item: HandoffItem) -> bool:
    blob = [item.reason.lower()]
    for att in item.tried_attempts:
        try:
            blob.append(json.dumps(att, ensure_ascii=False).lower())
        except Exception:
            blob.append(str(att).lower())
    text = " ".join(blob)
    return any(tok in text for tok in _VISUAL_OR_SILENT_HINTS)


def resolve_handoffs_in_range(
    output_dir: str | Path,
    media_path: str | Path,
    *,
    start: float,
    end: float,
    resolution: str,
    only_visual_or_silent: bool = True,
    target_id: str = "",
    pad_s: float = 0.5,
    project_dir: str | Path | None = None,
) -> tuple[list[HandoffItem], list[HandoffItem]]:
    """把区间内（或指定 ID）待核的人耳交接自动标记为已解决并原子落盘。"""
    s0 = max(0.0, float(start)) - max(0.0, float(pad_s))
    s1 = float(end) + max(0.0, float(pad_s))
    explicit = str(target_id or "").strip()
    note = str(resolution or "").strip()[:MAX_RESOLUTION]
    items = load_handoffs(output_dir, media_path, project_dir=project_dir)
    now = round(time.time(), 3)
    resolved_now: list[HandoffItem] = []
    for item in items:
        if item.status != STATUS_PENDING:
            continue
        is_target = bool(explicit and item.id == explicit)
        overlaps = float(item.end) > s0 and float(item.start) < s1
        if not is_target and not overlaps:
            continue
        if not is_target and only_visual_or_silent and not _is_visual_or_silent_handoff(item):
            continue
        item.status = STATUS_RESOLVED
        item.resolution = note
        item.updated_at = now
        resolved_now.append(item)
    if resolved_now:
        save_handoffs(output_dir, media_path, items, project_dir=project_dir)
    return resolved_now, items


def clear_handoffs(
    output_dir: str | Path,
    media_path: str | Path,
    *,
    only_resolved: bool = False,
    project_dir: str | Path | None = None,
) -> tuple[int, list[HandoffItem]]:
    """清空交接队列（或仅清已解决项）。"""
    items = load_handoffs(output_dir, media_path, project_dir=project_dir)
    if only_resolved:
        kept = [item for item in items if item.status != STATUS_RESOLVED]
    else:
        kept = []
    removed = len(items) - len(kept)
    if removed > 0 or not store_path(output_dir, media_path, project_dir=project_dir).exists():
        save_handoffs(output_dir, media_path, kept, project_dir=project_dir)
    return removed, kept
