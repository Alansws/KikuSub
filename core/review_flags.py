"""核对台**疑难句标记**（人工「待回听 / 低把握」）与字幕稳定身份（2026-12-08）。

## 为什么标记挂在字幕身份上，而不是挂在数组下标上

用户标「这句先放近似文本，之后再回听」之后，还会继续编辑：改错字、微调时间、
把一句切成两句、把几句合并。标记若按**下标**存，中间删掉一句就会整体错位，
标错到别的句子上——那是比「标记丢了」更坏的结果。所以：

- 每条字幕有一个**稳定 id**（``SubtitleCue.id``）。旧数据没有 id 时由
  :func:`assign_missing_ids` 按内容确定性补号，所以同一份 SRT 读两次得到同一组 id；
- 标记以 ``{id, start, end, text}`` 的形式存在会话里（见 ``Session.uncertain``），
  ``id`` 是主身份，后三项只在「整表被外部替换、id 全换掉」时做一次兜底匹配；
- 历史快照里标记与 cues 在**同一份** ``WorkspaceState`` 里，所以标记的增删
  与字幕编辑共用一条 50 步时间线（一次 ⌘Z 不会只退其中一半）。

## 切割 / 合并 / 删除的继承规则

| 编辑 | 标记怎么走 |
| --- | --- |
| 改文字 / 改时间（id 不变） | 原样保留；锚点文本与时间跟着刷新 |
| 切成两句 | **两句都继承**标记（疑点静默丢失比多标一句更糟） |
| 合并多句（任一有标记） | 合并后的句子保留标记 |
| 删除标记句 | 标记随之消失（它指向的那句话已经没了） |
| 整表替换（导入 / 重转） | 只在 ``id`` 能匹配时保留；匹配不上就清除，并返回被清除的条数供界面提示 |
| 撤销 / 重做 / 历史跳转 | 随历史快照一起回滚 |

## 纯函数边界

本模块不 import fastapi / 任何会话对象，服务层与渲染层都只调这里的函数；
``node --test`` 不覆盖它，对应 pytest 在 ``tests/test_review_flags.py``。
"""

from __future__ import annotations

import hashlib
import json
import logging
import re
from dataclasses import dataclass
from pathlib import Path
from typing import Iterable, Sequence

from . import sidecar
from .textio import write_text_atomic

log = logging.getLogger(__name__)

# 一条字幕在历史快照 / 边车里最多带多少字的锚点文本（与断点同一口径）。
MAX_ANCHOR_TEXT = 200
MAX_NOTE_LEN = 300
MAX_AGENT_NOTE_LEN = 500
FLAG_STATUSES = ("open", "reviewed", "needs_human")
_STATUS_PRIORITY = {"needs_human": 2, "open": 1, "reviewed": 0}
_DIFF_KEYS = ("ja_before", "ja_after", "zh_before", "zh_after", "time_before", "time_after")
_UNSET = object()

# 视觉上取「区分大小写」的稳定口径：同一句原文在两台机器上补出的 id 必须一致。
_ID_PREFIX = "c"
_ID_LEN = 10


def _norm_text(text: object) -> str:
    """归一化原文：多行合成一行、压掉多余空白（与渲染层 ``normText`` 同口径）。"""
    return re.sub(r"\s+", " ", str(text or "")).strip()


def make_cue_id(start: float, end: float, text: str, salt: int = 0) -> str:
    """按内容算一个确定性 id：同一句字幕（同一毫秒区间 + 同一文本）永远得到同一个号。

    ``salt`` 只用于「内容完全相同的重复条目」：同一份 SRT 里若有两行起止与文本
    一模一样，第二行用 ``salt=2`` 补出不同的号，避免两条字幕共用一个身份。
    """
    raw = f"{round(float(start) * 1000)}|{round(float(end) * 1000)}|{_norm_text(text)}"
    if salt:
        raw = f"{raw}|{salt}"
    return _ID_PREFIX + hashlib.sha1(raw.encode("utf-8")).hexdigest()[:_ID_LEN]


def assign_missing_ids(cues: Sequence[object]) -> list[object]:
    """给没有 ``id`` 的字幕补一个确定性 id（原地写回并返回同一个列表）。

    这是**旧数据兼容**的唯一入口：``SubtitleCue`` 从磁盘 / API 重建时带上旧文件里
    的 id；老工程没有 id 时在这里补，不改变任何时间与文本。
    """
    seen: dict[str, int] = {}
    for cue in cues:
        current = str(getattr(cue, "id", "") or "").strip()
        if current:
            continue
        salt = 0
        while True:
            candidate = make_cue_id(
                float(getattr(cue, "start", 0.0) or 0.0),
                float(getattr(cue, "end", 0.0) or 0.0),
                str(getattr(cue, "text", "") or ""),
                salt,
            )
            if candidate not in seen:
                break
            salt += 1
        seen[candidate] = 1
        try:
            setattr(cue, "id", candidate)
        except AttributeError:  # pragma: no cover - 冻结对象不该走到这里
            pass
    return list(cues)


def next_fresh_id(cues: Iterable[object]) -> str:
    """给「新插入的一条」算一个不会与现有 id 冲突的号（时间 + 文本仍可能撞，所以带序号）。"""
    existing = {str(getattr(cue, "id", "") or "") for cue in cues}
    for salt in range(0, 1000):
        candidate = make_cue_id(0.0, 0.0, f"new-cue-{salt}")
        if candidate not in existing:
            return candidate
    # 极端情况（1000 条同内容的空句）退化成随机尾巴，宁可不确定也不要撞号。
    return _ID_PREFIX + hashlib.sha1(f"{id(cues)}-{len(existing)}".encode()).hexdigest()[:_ID_LEN]


def fresh_id_for(start: float, end: float, text: str, cues: Iterable[object] = ()) -> str:
    """新字幕的 id：先按内容算，撞号再加盐（同一句原文插两次也能区分）。"""
    existing = {str(getattr(cue, "id", "") or "") for cue in cues}
    for salt in range(0, 1000):
        candidate = make_cue_id(start, end, text, salt)
        if candidate not in existing:
            return candidate
    return next_fresh_id(cues)


# ---------------------------------------------------------------------------
# 标记状态
# ---------------------------------------------------------------------------


def _norm_status(raw: object) -> str:
    val = str(raw or "").strip()
    return val if val in FLAG_STATUSES else "open"


def _norm_note(raw: object, limit: int = MAX_NOTE_LEN) -> str:
    return str(raw or "").strip()[:limit]


def _norm_diff(raw: object) -> dict | None:
    if not isinstance(raw, dict):
        return None
    cleaned = {k: str(raw[k]) for k in _DIFF_KEYS if raw.get(k) is not None}
    return cleaned or None


def _meta_from_item(item: dict | None) -> dict:
    if not isinstance(item, dict):
        return {"note": "", "status": "open", "agent_note": "", "diff": None}
    return {
        "note": _norm_note(item.get("note"), MAX_NOTE_LEN),
        "status": _norm_status(item.get("status")),
        "agent_note": _norm_note(item.get("agent_note"), MAX_AGENT_NOTE_LEN),
        "diff": _norm_diff(item.get("diff")),
    }


def _join_unique_notes(values: Sequence[str], limit: int) -> str:
    seen: set[str] = set()
    parts: list[str] = []
    for raw in values:
        text = str(raw or "").strip()
        if not text or text in seen:
            continue
        seen.add(text)
        parts.append(text)
    return "；".join(parts)[:limit]


def _merge_meta(items: Sequence[dict]) -> dict:
    if not items:
        return {"note": "", "status": "open", "agent_note": "", "diff": None}
    metas = [_meta_from_item(item) for item in items]
    status = max((m["status"] for m in metas), key=lambda s: _STATUS_PRIORITY.get(s, 1))
    note = _join_unique_notes([m["note"] for m in metas], MAX_NOTE_LEN)
    agent_note = _join_unique_notes([m["agent_note"] for m in metas], MAX_AGENT_NOTE_LEN)
    diffs = [m["diff"] for m in metas if m["diff"]]
    diff = diffs[0] if diffs else None
    return {
        "note": note,
        "status": status,
        "agent_note": agent_note,
        "diff": diff,
    }


@dataclass
class UncertainFlag:
    """一条「待回听」标记。``id`` 是主身份，其余是兜底锚点与 v2 协同元数据。"""

    id: str
    start: float = 0.0
    end: float = 0.0
    text: str = ""
    at: float = 0.0
    note: str = ""
    status: str = "open"
    agent_note: str = ""
    diff: dict | None = None

    def to_dict(self) -> dict:
        return {
            "id": self.id,
            "start": round(float(self.start), 3),
            "end": round(float(self.end), 3),
            "text": _norm_text(self.text)[:MAX_ANCHOR_TEXT],
            "at": float(self.at or 0.0),
            "note": _norm_note(self.note, MAX_NOTE_LEN),
            "status": _norm_status(self.status),
            "agent_note": _norm_note(self.agent_note, MAX_AGENT_NOTE_LEN),
            "diff": _norm_diff(self.diff),
        }

    @classmethod
    def from_dict(cls, raw: dict | None) -> "UncertainFlag | None":
        if not isinstance(raw, dict):
            return None
        cue_id = str(raw.get("id") or "").strip()
        if not cue_id:
            return None
        try:
            start = max(0.0, float(raw.get("start") or 0.0))
            end = max(start, float(raw.get("end") or start))
        except (TypeError, ValueError):
            start, end = 0.0, 0.0
        try:
            at = float(raw.get("at") or 0.0)
        except (TypeError, ValueError):
            at = 0.0
        return cls(
            id=cue_id,
            start=start,
            end=end,
            text=_norm_text(raw.get("text"))[:MAX_ANCHOR_TEXT],
            at=at,
            note=_norm_note(raw.get("note"), MAX_NOTE_LEN),
            status=_norm_status(raw.get("status")),
            agent_note=_norm_note(raw.get("agent_note"), MAX_AGENT_NOTE_LEN),
            diff=_norm_diff(raw.get("diff")),
        )


def normalize_flags(raw: object) -> list[dict]:
    """把任意来源（前端 / 边车文件）收敛成稳定形状：去重、排序、丢掉坏项。"""
    items: list[UncertainFlag] = []
    seen: set[str] = set()
    if isinstance(raw, dict):
        raw = raw.get("flags")
    for item in raw if isinstance(raw, (list, tuple)) else []:
        flag = UncertainFlag.from_dict(item if isinstance(item, dict) else None)
        if flag is None or flag.id in seen:
            continue
        seen.add(flag.id)
        items.append(flag)
    items.sort(key=lambda f: (f.start, f.id))
    return [flag.to_dict() for flag in items]


def flag_ids(flags: Sequence[dict]) -> set[str]:
    return {str(item.get("id") or "") for item in flags if item.get("id")}


def is_flagged(flags: Sequence[dict], cue_id: str) -> bool:
    return bool(cue_id) and cue_id in flag_ids(flags)


def _anchor(flag: dict) -> tuple[str, float, float]:
    return (
        _norm_text(flag.get("text")),
        float(flag.get("start") or 0.0),
        float(flag.get("end") or 0.0),
    )


def rebuild_flags(
    flags: Sequence[dict],
    cues: Sequence[object],
    *,
    dropped: int = 0,
) -> list[dict]:
    """整表替换之后重算标记列表。

    - ``id`` 还在新表里：保留，并把锚点文本 / 时间刷新成新表的值；
    - ``id`` 不在，但新表里**恰好只有一条**字幕的（文本 + 起止）与锚点完全一致：
      认它（这是「外部重排但内容没变」的常见情形）；
    - 其余一律丢弃（返回的列表里不再包含它）；调用方用 ``dropped`` 的差值
      决定是否提示用户「整表替换后 N 条疑难标记已清除」。
    """
    if not flags:
        return []
    by_id = {str(getattr(cue, "id", "") or ""): cue for cue in cues}
    by_anchor: dict[tuple[str, float, float], list[object]] = {}
    for cue in cues:
        key = (
            _norm_text(getattr(cue, "text", "")),
            round(float(getattr(cue, "start", 0.0) or 0.0), 3),
            round(float(getattr(cue, "end", 0.0) or 0.0), 3),
        )
        by_anchor.setdefault(key, []).append(cue)

    out: list[UncertainFlag] = []
    for item in flags:
        cue = by_id.get(str(item.get("id") or ""))
        if cue is None:
            text, start, end = _anchor(item)
            matches = by_anchor.get((text, round(start, 3), round(end, 3)), [])
            if len(matches) == 1:
                cue = matches[0]
        if cue is None:
            continue
        meta = _meta_from_item(item)
        out.append(
            UncertainFlag(
                id=str(getattr(cue, "id", "") or item.get("id") or ""),
                start=float(getattr(cue, "start", 0.0) or 0.0),
                end=float(getattr(cue, "end", 0.0) or 0.0),
                text=str(getattr(cue, "text", "") or ""),
                at=float(item.get("at") or 0.0),
                **meta,
            )
        )
    return normalize_flags([flag.to_dict() for flag in out])


def toggle_flag(
    flags: Sequence[dict],
    cue: object,
    *,
    on: bool | None = None,
    at: float = 0.0,
    note: object = _UNSET,
    status: object = _UNSET,
) -> list[dict]:
    """给一条字幕加 / 去标记（``on=None`` = 切换）。返回新列表，不改入参。

    标记**不改字幕文本**、也不冒充模型置信度：它只是人写下的一句「这句要回听」。
    """
    cue_id = str(getattr(cue, "id", "") or "")
    if not cue_id:
        return list(flags)
    current = list(flags)
    exists = is_flagged(current, cue_id)
    want = (not exists) if on is None else bool(on)
    if want and not exists:
        current.append(
            UncertainFlag(
                id=cue_id,
                start=float(getattr(cue, "start", 0.0) or 0.0),
                end=float(getattr(cue, "end", 0.0) or 0.0),
                text=str(getattr(cue, "text", "") or ""),
                at=at,
                note="" if note is _UNSET or note is None else _norm_note(note, MAX_NOTE_LEN),
                status="open" if status is _UNSET or status is None else _norm_status(status),
            ).to_dict()
        )
        return normalize_flags(current)
    if not want and exists:
        return normalize_flags([item for item in current if item.get("id") != cue_id])
    # 状态没变也要把锚点刷新一次：用户可能改了时间又点了同一枚按钮。
    if exists:
        refreshed: list[dict] = []
        for item in current:
            if item.get("id") != cue_id:
                refreshed.append(item)
                continue
            meta = _meta_from_item(item)
            if note is not _UNSET and note is not None:
                meta["note"] = _norm_note(note, MAX_NOTE_LEN)
            if status is not _UNSET and status is not None:
                meta["status"] = _norm_status(status)
            refreshed.append(
                UncertainFlag(
                    id=cue_id,
                    start=float(getattr(cue, "start", 0.0) or 0.0),
                    end=float(getattr(cue, "end", 0.0) or 0.0),
                    text=str(getattr(cue, "text", "") or ""),
                    at=float(item.get("at") or 0.0),
                    **meta,
                ).to_dict()
            )
        return normalize_flags(refreshed)
    return normalize_flags(current)


def split_flag(
    flags: Sequence[dict],
    cue: object,
    new_cue: object,
    at: float = 0.0,
) -> list[dict]:
    """切割字幕之后：原句保留标记，**后半段也继承一份**。

    疑点静默丢失比多标一句更糟（用户没法知道刚才标记的到底是哪一半）。
    ``cue`` 是切割前的那一句（前半段沿用了它的 id），``new_cue`` 是新产生的后半段。
    """
    cue_id = str(getattr(cue, "id", "") or "")
    new_id = str(getattr(new_cue, "id", "") or "")
    if not cue_id or not is_flagged(flags, cue_id) or not new_id:
        return list(flags)
    orig = next((item for item in flags if item.get("id") == cue_id), None)
    meta = _meta_from_item(orig)
    out = [item for item in flags]
    out.append(
        UncertainFlag(
            id=new_id,
            start=float(getattr(new_cue, "start", 0.0) or 0.0),
            end=float(getattr(new_cue, "end", 0.0) or 0.0),
            text=str(getattr(new_cue, "text", "") or ""),
            at=at,
            **meta,
        ).to_dict()
    )
    return normalize_flags(out)


def merge_flags(
    flags: Sequence[dict],
    members: Sequence[object],
    merged: object,
    at: float = 0.0,
) -> list[dict]:
    """合并字幕之后：只要任一成员有标记，合并后的句子保留标记（只留一条）。"""
    merged_id = str(getattr(merged, "id", "") or "")
    if not merged_id:
        return list(flags)
    member_ids = {str(getattr(cue, "id", "") or "") for cue in members}
    member_ids.discard("")
    if not (member_ids & flag_ids(flags)):
        return list(flags)
    old_items = [item for item in flags if item.get("id") in member_ids]
    meta = _merge_meta(old_items)
    kept = [item for item in flags if item.get("id") not in member_ids]
    kept.append(
        UncertainFlag(
            id=merged_id,
            start=float(getattr(merged, "start", 0.0) or 0.0),
            end=float(getattr(merged, "end", 0.0) or 0.0),
            text=str(getattr(merged, "text", "") or ""),
            at=at,
            **meta,
        ).to_dict()
    )
    return normalize_flags(kept)


def resplit_flags(
    flags: Sequence[dict],
    left_members: Sequence[object],
    right_members: Sequence[object],
    split_members: Sequence[object],
    left_cue: object,
    right_cue: object,
    at: float = 0.0,
) -> list[dict]:
    """选区按播放头重断为两句后的疑难标记继承规则。

    移除原选区所有成员的旧标记；凡归入前半句或被切分的成员有标记则 ``left_cue``
    继承，凡归入后半句或被切分的成员有标记则 ``right_cue`` 继承。
    """
    left_ids = {str(getattr(cue, "id", "") or "") for cue in left_members} - {""}
    right_ids = {str(getattr(cue, "id", "") or "") for cue in right_members} - {""}
    split_ids = {str(getattr(cue, "id", "") or "") for cue in split_members} - {""}
    all_ids = left_ids | right_ids | split_ids
    existing = flag_ids(flags)
    if not (all_ids & existing):
        return list(flags)
    kept = [item for item in flags if item.get("id") not in all_ids]
    left_src = [item for item in flags if item.get("id") in (left_ids | split_ids)]
    right_src = [item for item in flags if item.get("id") in (right_ids | split_ids)]
    for src_items, cue in ((left_src, left_cue), (right_src, right_cue)):
        if not src_items:
            continue
        cid = str(getattr(cue, "id", "") or "")
        if not cid:
            continue
        meta = _merge_meta(src_items)
        kept.append(
            UncertainFlag(
                id=cid,
                start=float(getattr(cue, "start", 0.0) or 0.0),
                end=float(getattr(cue, "end", 0.0) or 0.0),
                text=str(getattr(cue, "text", "") or ""),
                at=at,
                **meta,
            ).to_dict()
        )
    return normalize_flags(kept)


def update_flag_meta(
    flags: Sequence[dict],
    cue_id: str,
    *,
    note: object = _UNSET,
    status: object = _UNSET,
    agent_note: object = _UNSET,
    diff: object = _UNSET,
) -> list[dict]:
    """局部更新已打旗标的元数据（``_UNSET`` 表示保持不变）。"""
    target_id = str(cue_id or "").strip()
    if not target_id:
        return list(flags)
    out: list[dict] = []
    for item in flags:
        if item.get("id") != target_id:
            out.append(item)
            continue
        updated = dict(item)
        if note is not _UNSET:
            updated["note"] = _norm_note(note, MAX_NOTE_LEN)
        if status is not _UNSET:
            updated["status"] = _norm_status(status)
        if agent_note is not _UNSET:
            updated["agent_note"] = _norm_note(agent_note, MAX_AGENT_NOTE_LEN)
        if diff is not _UNSET:
            updated["diff"] = _norm_diff(diff)
        out.append(updated)
    return normalize_flags(out)


def cluster_flag_windows(
    items: Sequence[dict],
    *,
    pad: float = 0.5,
    merge_gap: float = 2.0,
    max_window: float = 15.0,
    duration: float | None = None,
) -> list[dict]:
    """把疑难句按时间排序、两侧扩展 ``pad`` 并合并近邻窗口，用于批量切音。"""
    if not items:
        return []
    pad_s = max(0.0, float(pad))
    gap_s = max(0.0, float(merge_gap))
    max_w = max(0.1, float(max_window))
    dur = float(duration) if duration is not None and float(duration) > 0 else None

    expanded: list[dict] = []
    for item in items:
        s = max(0.0, float(item.get("start") or 0.0) - pad_s)
        e = max(s, float(item.get("end") or s) + pad_s)
        if dur is not None:
            e = min(dur, e)
            if s > e:
                s = e
        cid = str(item.get("id") or item.get("cue_id") or "").strip()
        idx = item.get("i") if item.get("i") is not None else item.get("index")
        expanded.append({
            "start": s,
            "end": e,
            "cue_ids": [cid] if cid else [],
            "indices": [int(idx)] if idx is not None else [],
        })
    expanded.sort(key=lambda w: (w["start"], w["end"]))

    windows: list[dict] = []
    for win in expanded:
        if not windows:
            windows.append(win)
            continue
        cur = windows[-1]
        merged_end = max(cur["end"], win["end"])
        if (win["start"] - cur["end"] <= gap_s) and (merged_end - cur["start"] <= max_w):
            cur["end"] = merged_end
            for cid in win["cue_ids"]:
                if cid not in cur["cue_ids"]:
                    cur["cue_ids"].append(cid)
            for idx in win["indices"]:
                if idx not in cur["indices"]:
                    cur["indices"].append(idx)
        else:
            windows.append(win)

    for win in windows:
        win["start"] = round(win["start"], 3)
        win["end"] = round(win["end"], 3)
    return windows


def build_context_windows(
    flagged_indices: Sequence[int],
    total_cues: int,
    *,
    radius: int = 0,
) -> list[dict]:
    """将 1-based 标旗行号向两侧扩展 ``radius`` 并合并重叠或紧邻的连续窗口。"""
    if radius <= 0 or total_cues <= 0 or not flagged_indices:
        return []
    valid = sorted({int(i) for i in flagged_indices if 1 <= int(i) <= total_cues})
    if not valid:
        return []
    windows: list[dict] = []
    for idx in valid:
        win_from = max(1, idx - radius)
        win_to = min(total_cues, idx + radius)
        if windows and win_from <= windows[-1]["to"] + 1:
            cur = windows[-1]
            cur["to"] = max(cur["to"], win_to)
            cur["flagged_indices"].append(idx)
        else:
            windows.append({
                "window_index": len(windows) + 1,
                "from": win_from,
                "to": win_to,
                "flagged_indices": [idx],
            })
    return windows


def drop_flags(flags: Sequence[dict], cue_ids: Iterable[str]) -> list[dict]:
    """删除字幕之后：指向这些 id 的标记随句一起消失。"""
    gone = {str(cue_id or "") for cue_id in cue_ids}
    gone.discard("")
    if not gone:
        return list(flags)
    return normalize_flags([item for item in flags if item.get("id") not in gone])


def resolve_flag_rows(flags: Sequence[dict], cues: Sequence[object]) -> list[int]:
    """标记 → 当前表里的行号（按时间升序）；对不上任何一句的标记返回 ``-1`` 之外的下标。

    返回的列表与 ``flags`` 一一对应且**保持时间顺序**，渲染层的「上一条 / 下一条」
    直接按它走，不自己再算一遍匹配规则。
    """
    by_id = {str(getattr(cue, "id", "") or ""): index for index, cue in enumerate(cues)}
    rows: list[int] = []
    for item in normalized_order(flags, cues):
        rows.append(by_id.get(str(item.get("id") or ""), -1))
    return rows


def normalized_order(flags: Sequence[dict], cues: Sequence[object]) -> list[dict]:
    """按「当前表里的行序」重排标记；对不上任何一句的标记排在最后（仍返回，供清理）。"""
    by_id = {str(getattr(cue, "id", "") or ""): index for index, cue in enumerate(cues)}
    items = list(flags)

    def key(item: dict) -> tuple[int, float]:
        row = by_id.get(str(item.get("id") or ""))
        return (row if row is not None else 10**9, float(item.get("start") or 0.0))

    items.sort(key=key)
    return items


# ---------------------------------------------------------------------------
# 落盘（与校对断点同一套指纹与原子写）
# ---------------------------------------------------------------------------

UNCERTAIN_VERSION = 1


def store_path(
    output_dir: str | Path,
    media_path: str | Path,
    *,
    project_dir: str | Path | None = None,
) -> Path:
    """标记边车：`{project_dir}/uncertain.json` 或 `{output_dir}/bookmarks/{stem}.{指纹}.uncertain.json`。

    与断点同一个目录、同一套「路径 + 大小 + mtime」指纹：同名换版本的片源不会
    套上旧的疑难列表，同名不同目录也不会互相覆盖。
    """
    if project_dir:
        return Path(project_dir) / "uncertain.json"
    return sidecar.sidecar_path(
        output_dir, media_path, subdir="bookmarks", suffix="uncertain.json"
    )


def load_uncertain(
    output_dir: str | Path,
    media_path: str | Path,
    *,
    project_dir: str | Path | None = None,
) -> list[dict]:
    """读标记；不存在 / 损坏 / 空文件都返回空列表（可选状态，不能挡导入）。"""
    path = store_path(output_dir, media_path, project_dir=project_dir)
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return []
    if isinstance(data, dict):
        data = data.get("flags")
    return normalize_flags(data)


def save_uncertain(
    output_dir: str | Path,
    media_path: str | Path,
    flags: Sequence[dict] | None,
    *,
    project_dir: str | Path | None = None,
) -> Path | None:
    """原子写标记列表；清空时写一个空数组而不是删文件（撤销要能写回来）。

    失败不抛给调用方——标记写不进去不能挡住字幕编辑，只记一条 warning。
    """
    path = store_path(output_dir, media_path, project_dir=project_dir)
    payload = {
        "version": UNCERTAIN_VERSION,
        "flags": normalize_flags(flags),
    }
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        write_text_atomic(path, json.dumps(payload, ensure_ascii=False))
        return path
    except OSError:
        log.warning("疑难句标记落盘失败 | %s", path, exc_info=True)
        return None
