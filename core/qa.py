"""质检队列的动作语义（无 UI 依赖）。

从 `app.py` 的 `qa_apply_action` 原样搬出并去掉 UI 提示：`gr.Warning(...)` 改成结果里的
`warning` 字段，编辑框更新改成 `focus` 结构，撤回栈交给调用方维护（服务层用 `Session`）。

**行为约束（改之前先读 `docs/contracts/review-console.md` 的质检一节）**：

- 所有会改动字幕的动作都走撤回栈，且**只在真的找到对应字幕时**才改——用户在核对台
  尚未设为基线时误删/误插是最容易踩的坑；
- 「短句待确认」点保留时，若核对台缺这句要幂等补齐（`_audit_ensure_item_cues`）；
- `phase` / `engine` / `scanned` / `transcribed_at` 这些「这次运行是什么」的元数据
  必须原样带进新 payload，否则前端会把空闲/引擎能力误判成未知。
"""

from __future__ import annotations

import logging
from dataclasses import dataclass, field
from pathlib import Path

from .audit import _audit_ensure_item_cues, _audit_match_cues, _parse_audit_payload, empty_audit_payload, make_audit_payload, write_audit_payload
from .cues import _unique_sorted_cues
from .subtitles import SubtitleCue, format_srt_timestamp

log = logging.getLogger(__name__)

VALID_STATUSES = {"pending", "done", "skipped"}

RESOLUTION_MESSAGES = {
    "filled": "⚡ 已补录并插入核对台。",
    "restored": "↩ 已恢复原句。",
    "deleted": "🗑 已删除此句。",
    "kept": "✅ 已保留。",
    "confirmed": "✓ 已确认删除。",
    "not-speech": "✓ 已标记为不是台词。",
    "skipped": "⏭ 已跳过。",
    "handoff": "🎧 已转入人耳交接队列。",
}


@dataclass
class QaActionResult:
    ok: bool
    message: str
    cues: list[SubtitleCue]
    cues_changed: bool = False
    qa_payload: str = ""
    warning: str = ""
    # 变更前的状态：调用方据此压撤回栈（与旧实现 `_push_history(u_stack, existing)` 同义）
    previous_cues: list[SubtitleCue] = field(default_factory=list)
    # 「定位编辑」要填进单行精修框的四元组；其他动作是 None
    focus: dict | None = None
    # 即使字幕没变，也要求前端刷新表格（保留动作补齐字幕时用）
    force_table_sync: bool = False


def _result(
    cues: list[SubtitleCue],
    message: str,
    *,
    ok: bool = True,
    changed: bool = False,
    payload: str = "",
    warning: str = "",
    previous: list[SubtitleCue] | None = None,
    focus: dict | None = None,
    sync: bool = False,
) -> QaActionResult:
    return QaActionResult(
        ok=ok,
        message=message,
        cues=cues,
        cues_changed=changed,
        qa_payload=payload,
        warning=warning,
        previous_cues=previous if previous is not None else cues,
        focus=focus,
        force_table_sync=sync,
    )


def apply_action(
    cmd: dict | str | None,
    review_cues,
    media_file=None,
    qa_payload: str | None = None,
    *,
    project_dir: str | Path | None = None,
) -> QaActionResult:
    """处理质检队列里的一次点击：标记 / 删除 / 恢复原句 / 定位编辑。

    `cmd` 可以是 dict 或 JSON 字符串（旧界面传的是隐藏 Textbox 里的 JSON）。
    """
    existing = _unique_sorted_cues(review_cues, keep_empty=True)
    payload = _parse_audit_payload(qa_payload)
    items = [dict(item) for item in (payload.get("items") or []) if isinstance(item, dict)]

    if isinstance(cmd, str):
        import json

        try:
            cmd = json.loads(cmd or "{}")
        except (TypeError, ValueError):
            cmd = {}
    if not isinstance(cmd, dict):
        cmd = {}

    if not items:
        return _result(
            existing,
            "⚠️ 质检队列为空，请先转写。",
            ok=False,
            warning="⚠️ 质检队列为空或已失效，请先重新转写生成。",
            payload=qa_payload or empty_audit_payload(),
        )

    action = str(cmd.get("action") or "")
    item_id = str(cmd.get("id") or "")
    item = next((entry for entry in items if str(entry.get("id")) == item_id), None)
    if item is None:
        return _result(
            existing,
            "⚠️ 待核记录已失效。",
            ok=False,
            warning="⚠️ 没有找到这条待核记录，可能已重新转写，请刷新队列。",
            payload=qa_payload or empty_audit_payload(),
        )

    statuses = dict(payload.get("statuses") or {})
    media_name = str(payload.get("media") or (Path(media_file).name if media_file else ""))
    start = float(item.get("start", 0.0) or 0.0)
    end = float(item.get("end", 0.0) or 0.0)
    cues_changed = False
    force_table_sync = False
    focus: dict | None = None
    message = ""
    previous = existing

    def mark(status: str, resolution: str = "") -> None:
        if status == "pending":
            statuses.pop(item_id, None)
        else:
            statuses[item_id] = {"status": status, "resolution": resolution}

    if action == "mark":
        status = str(cmd.get("status") or "done")
        if status not in VALID_STATUSES:
            status = "done"
        resolution = str(cmd.get("resolution") or "")
        mark(status, resolution)
        if status == "pending":
            message = "↺ 已重新放回待核队列。"
        else:
            message = RESOLUTION_MESSAGES.get(resolution, "✅ 已标记为本条处理完成。")
            # 短句待确认点「保留」时，核对台可能因为「先设基线、后重转/删改」
            # 而缺少这句。这里幂等补齐，并强制刷新表格，避免状态与表格不同步。
            kind = str(item.get("kind") or "")
            if resolution == "kept" and kind in {"suspect", "nonverbal", "ensemble"}:
                ensured, added = _audit_ensure_item_cues(existing, item)
                if added:
                    previous = existing
                    existing = ensured
                    cues_changed = True
                    if kind == "ensemble":
                        message = (
                            f"🧩 已采纳补漏；核对台新增 {added} 条字幕"
                            "（可按 Cmd+Z 撤回）。"
                        )
                    else:
                        message = (
                            f"✅ 已保留；核对台原先缺少这句，已自动补回 {added} 条字幕"
                            "（可按 Cmd+Z 撤回）。"
                        )
                elif kind == "ensemble":
                    message = "🧩 这句已经在核对台里了，未重复插入。"
                else:
                    message = "✅ 已保留；核对台已包含这句，表格已刷新对齐。"
                force_table_sync = True

    elif action == "skip":
        mark("skipped", "skipped")
        message = "⏭ 已跳过这一条，可随时点「↺ 重新待核」找回。"

    elif action == "delete_cue":
        targets = [c for c in (item.get("cues") or []) if isinstance(c, dict)]
        remove_keys = {
            (
                int(round(float(c.get("start", 0.0)) * 1000)),
                int(round(float(c.get("end", 0.0)) * 1000)),
                str(c.get("text") or ""),
            )
            for c in targets
        }
        if not remove_keys:
            # 兜底：构建队列时没匹配到（例如用户刚改过字幕），按时间包含关系找
            remove_keys = {
                (int(round(cue.start * 1000)), int(round(cue.end * 1000)), cue.text)
                for cue in existing
                if cue.start >= start - 0.08 and cue.end <= end + 0.08
            }
        remaining = [
            cue
            for cue in existing
            if (int(round(cue.start * 1000)), int(round(cue.end * 1000)), cue.text) not in remove_keys
        ]
        if len(remaining) == len(existing):
            return _result(
                existing,
                "⚠️ 核对台未找到对应字幕，未做删除。",
                ok=False,
                warning="⚠️ 核对台里没有找到这句字幕。请先点「📌 本次设为基线」再试。",
                payload=qa_payload or empty_audit_payload(),
            )
        removed_count = len(existing) - len(remaining)
        previous = existing
        existing = remaining
        cues_changed = True
        mark("done", "deleted")
        message = f"🗑 已从核对台删除该段对应的 {removed_count} 条字幕（可按 Cmd+Z 撤回）。"

    elif action == "restore":
        text = " ".join(str(item.get("text") or "").split())
        if not text:
            return _result(
                existing,
                "⚠️ 没有可恢复的原文。",
                ok=False,
                warning="⚠️ 这条记录没有可恢复的原文，请改用「⚡ 重新识别」。",
                payload=qa_payload or empty_audit_payload(),
            )
        new_cue = SubtitleCue(round(start, 3), round(max(end, start + 0.1), 3), text)
        combined = _unique_sorted_cues([*existing, new_cue], keep_empty=True)
        if len(combined) == len(existing):
            mark("done", "restored")
            message = "ℹ️ 这句已经在核对台里了，未重复插入。"
        else:
            previous = existing
            existing = combined
            cues_changed = True
            mark("done", "restored")
            message = "↩ 已按原文恢复这句字幕（可按 Cmd+Z 撤回）。"

    elif action == "focus":
        targets = [c for c in (item.get("cues") or []) if isinstance(c, dict)]
        target = targets[0] if targets else None
        if target is None:
            overlapping = _audit_match_cues(existing, start, end)
            target = overlapping[0] if overlapping else None
        idx = 0
        if target is not None:
            for i, cue in enumerate(existing, start=1):
                if (
                    int(round(cue.start * 1000)) == int(round(float(target.get("start", 0.0)) * 1000))
                    and int(round(cue.end * 1000)) == int(round(float(target.get("end", 0.0)) * 1000))
                ):
                    idx = i
                    break
        text = str(target.get("text") if target else item.get("text") or "")
        focus = {
            "index": idx,
            "start": format_srt_timestamp(start),
            "end": format_srt_timestamp(end),
            "text": text,
        }
        message = "✏️ 已定位并填入上方单行精修框，改完点「✏️ 更新此行」。"

    else:
        return _result(
            existing,
            "⚠️ 未知操作。",
            ok=False,
            warning="⚠️ 未知的质检操作。",
            payload=qa_payload or empty_audit_payload(),
        )

    revision = int(payload.get("revision") or 0) + 1
    auto_advance = action in {"mark", "skip", "delete_cue", "restore"} and not (
        action == "mark" and str(cmd.get("status") or "") == "pending"
    )
    new_payload = make_audit_payload(
        media_name,
        items,
        statuses,
        payload.get("latest_cue_count") or len(existing),
        payload.get("hidden_missed") or 0,
        revision,
        {
            "id": item_id,
            "action": action,
            "seq": revision,
            "auto_advance": auto_advance,
            "message": message,
        },
        engine=payload.get("engine") or "",
        phase=payload.get("phase") or "done",
        scanned=payload.get("scanned") or {},
        transcribed_at=payload.get("transcribed_at") or 0.0,
    )
    write_audit_payload(media_file, new_payload, project_dir=project_dir)

    if cues_changed or force_table_sync:
        log.info(
            "质检动作 | action=%s | id=%s | cues=%s | media=%s | table_sync=%s",
            action,
            item_id,
            len(existing),
            media_name,
            force_table_sync,
        )

    return _result(
        existing,
        message,
        changed=cues_changed,
        payload=new_payload,
        previous=previous,
        focus=focus,
        sync=force_table_sync,
    )


def _clamp_cue_to_neighbors(
    existing: list[SubtitleCue],
    cue: SubtitleCue,
    *,
    min_dur: float = 0.08,
) -> SubtitleCue | None:
    """将单条待插入字幕的起止时间夹紧到前后已有字幕之间，避免碰撞重叠。"""
    s, e = float(cue.start), float(cue.end)
    for other in existing:
        # 已完全覆盖或高度重叠：不强插
        if other.start <= s + 0.05 and other.end >= e - 0.05:
            return None
        if other.end > s and other.start < s:
            s = max(s, float(other.end))
        if other.start < e and other.end > e:
            e = min(e, float(other.start))
    if e - s < min_dur:
        return None
    return SubtitleCue(round(s, 3), round(e, 3), cue.text)


def reconcile_qa_range(
    qa_payload: str | None,
    media_file,
    start: float,
    end: float,
    *,
    status: str = "done",
    resolution: str = "filled",
    kinds: set[str] | None = None,
    tol: float = 0.15,
    cue_count: int | None = None,
    project_dir: str | Path | None = None,
    owner_window: tuple[float, float] | None = None,
) -> tuple[str, int]:
    """将与 ``[start, end]`` 时间重叠的 ``pending`` 质检项自动标记为指定状态。

    用于 ``retry --apply`` 补录成功或 ``handoff add`` 转交人耳时联动消项，
    避免右侧质检面板长期悬挂已处理的过期 pending。
    传入 ``owner_window=(win_s, win_e)`` 时，仅处理 ``win_s <= item.start < win_e``
    的条目，防止 ``tol`` 越界误消相邻章的待核 QA。
    """
    payload = _parse_audit_payload(qa_payload)
    items = [dict(item) for item in (payload.get("items") or []) if isinstance(item, dict)]
    if not items:
        return qa_payload or empty_audit_payload(), 0

    statuses = dict(payload.get("statuses") or {})
    target_status = status if status in VALID_STATUSES else "done"
    lo = float(start) - tol
    hi = float(end) + tol
    win_s = float(owner_window[0]) if owner_window is not None else None
    win_e = float(owner_window[1]) if owner_window is not None else None
    updated = 0
    for item in items:
        item_id = str(item.get("id") or "")
        if not item_id:
            continue
        cur = statuses.get(item_id)
        if isinstance(cur, dict) and str(cur.get("status") or "pending") != "pending":
            continue
        if kinds is not None and str(item.get("kind") or "") not in kinds:
            continue
        it_s = float(item.get("start", 0.0) or 0.0)
        it_e = float(item.get("end", 0.0) or 0.0)
        if win_s is not None and win_e is not None and not (win_s <= it_s < win_e):
            continue
        if it_e > lo and it_s < hi:
            statuses[item_id] = {"status": target_status, "resolution": resolution}
            updated += 1

    if updated == 0:
        return qa_payload or empty_audit_payload(), 0

    media_name = str(payload.get("media") or (Path(media_file).name if media_file else ""))
    revision = int(payload.get("revision") or 0) + 1
    new_payload = make_audit_payload(
        media_name,
        items,
        statuses,
        cue_count if cue_count is not None else (payload.get("latest_cue_count") or 0),
        payload.get("hidden_missed") or 0,
        revision,
        {
            "id": "",
            "action": "reconcile",
            "seq": revision,
            "auto_advance": False,
            "message": RESOLUTION_MESSAGES.get(resolution, f"已自动联动标记 {updated} 条质检项"),
        },
        engine=payload.get("engine") or "",
        phase=payload.get("phase") or "done",
        scanned=payload.get("scanned") or {},
        transcribed_at=payload.get("transcribed_at") or 0.0,
    )
    if media_file:
        write_audit_payload(media_file, new_payload, project_dir=project_dir)
    return new_payload, updated


def batch_adopt_or_mark(
    *,
    action: str,
    review_cues,
    media_file,
    qa_payload: str | None,
    ids: list[str] | None = None,
    status: str = "done",
    resolution: str = "",
    clean_only: bool = True,
    skip_noisy: bool = False,
    start_s: float | None = None,
    end_s: float | None = None,
    project_dir: str | Path | None = None,
    owner_start_only: bool = False,
) -> tuple[QaActionResult, dict]:
    """批量操作质检队列（单步历史、零正文泄漏友好）：

    - ``action="adopt"``：针对 ``pending`` 的 ``ensemble``（双引擎补漏）项，按
      ``retry_quality.assess_retry_cues`` 逐条质检并做邻居边界夹紧后直接采纳进核对台；
      若 ``skip_noisy=True``，纯拟声/复读项同步标为 ``skipped (not-speech)``。
    - ``action="sync"``：把已被现有字幕时间覆盖的 ``pending`` 漏检项批量标为 ``done (filled)``。
    - ``action="mark"`` / ``"skip"``：按 ``ids`` 批量修改状态。
    - 传入 ``start_s`` / ``end_s`` 时，仅操作时间上落在该作用域区间内的条目，绝不越界触碰其他章节。
    - 传入 ``owner_start_only=True`` 时，严格按半开起止归属（``start_s <= item.start < end_s``）。
    """
    from .retry_quality import assess_retry_cues, is_auto_adoptable_ensemble

    existing = _unique_sorted_cues(review_cues, keep_empty=True)
    previous = list(existing)
    payload = _parse_audit_payload(qa_payload)
    items = [dict(item) for item in (payload.get("items") or []) if isinstance(item, dict)]
    if not items:
        return (
            _result(existing, "⚠️ 质检队列为空。", ok=False, payload=qa_payload or empty_audit_payload()),
            {"updated": 0, "adopted": 0, "skipped_noisy": 0, "skipped_overlap": 0},
        )

    def _in_scope(item: dict) -> bool:
        if start_s is None and end_s is None:
            return True
        it_s = float(item.get("start", 0.0) or 0.0)
        if owner_start_only:
            if start_s is not None and it_s < float(start_s):
                return False
            if end_s is not None and it_s >= float(end_s):
                return False
            return True
        it_e = float(item.get("end", it_s) or it_s)
        if start_s is not None and it_e <= float(start_s):
            return False
        if end_s is not None and it_s >= float(end_s):
            return False
        return True

    statuses = dict(payload.get("statuses") or {})
    id_filter = {str(x) for x in ids} if ids else None
    updated = 0
    adopted = 0
    skipped_noisy = 0
    skipped_overlap = 0
    touched_ids: list[str] = []
    cues_changed = False

    if action == "adopt":
        for item in items:
            item_id = str(item.get("id") or "")
            if not item_id:
                continue
            if id_filter is not None and item_id not in id_filter:
                continue
            if not _in_scope(item):
                continue
            if str(item.get("kind") or "") != "ensemble":
                continue
            cur = statuses.get(item_id)
            if isinstance(cur, dict) and str(cur.get("status") or "pending") != "pending":
                continue

            raw_cues = [c for c in (item.get("cues") or []) if isinstance(c, dict)]
            if not raw_cues:
                txt = str(item.get("text") or "").strip()
                if txt:
                    raw_cues = [{"start": float(item.get("start") or 0.0), "end": float(item.get("end") or 0.0), "text": txt}]
            qual = assess_retry_cues(raw_cues)
            q_flag = str(qual.get("quality_flag") or "empty")
            if clean_only and q_flag != "clean":
                if skip_noisy and q_flag in {"noisy_sfx", "repetitive", "empty"}:
                    statuses[item_id] = {"status": "skipped", "resolution": "not-speech"}
                    skipped_noisy += 1
                    updated += 1
                    touched_ids.append(item_id)
                continue
            if clean_only and not is_auto_adoptable_ensemble(raw_cues):
                continue

            # 逐条做邻居碰撞检测与边界夹紧，不再因为整簇边缘沾到一句而整簇丢弃
            added_here: list[SubtitleCue] = []
            for rc in raw_cues:
                txt = " ".join(str(rc.get("text") or "").split())
                if not txt:
                    continue
                s = float(rc.get("start") or 0.0)
                e = float(rc.get("end") or (s + 0.2))
                if e <= s:
                    e = s + 0.2
                clamped = _clamp_cue_to_neighbors(existing, SubtitleCue(s, e, txt))
                if clamped is not None:
                    added_here.append(clamped)
                    existing = _unique_sorted_cues([*existing, clamped], keep_empty=True)
            if added_here:
                statuses[item_id] = {"status": "done", "resolution": "kept"}
                adopted += len(added_here)
                updated += 1
                cues_changed = True
                touched_ids.append(item_id)
            else:
                # 已完全被现有字幕覆盖：直接消项为 filled，不再留在待核里
                statuses[item_id] = {"status": "done", "resolution": "filled"}
                skipped_overlap += 1
                updated += 1
                touched_ids.append(item_id)

    elif action == "sync":
        miss_kinds = {"coverage", "missed", "ensemble"}
        for item in items:
            item_id = str(item.get("id") or "")
            if not item_id:
                continue
            if id_filter is not None and item_id not in id_filter:
                continue
            if not _in_scope(item):
                continue
            if str(item.get("kind") or "") not in miss_kinds:
                continue
            cur = statuses.get(item_id)
            if isinstance(cur, dict) and str(cur.get("status") or "pending") != "pending":
                continue
            it_s = float(item.get("start", 0.0) or 0.0)
            it_e = float(item.get("end", 0.0) or 0.0)
            if any(c.end > it_s + 0.05 and c.start < it_e - 0.05 for c in existing):
                statuses[item_id] = {"status": "done", "resolution": "filled"}
                updated += 1
                touched_ids.append(item_id)

    elif action in {"mark", "skip"}:
        target_status = "skipped" if action == "skip" else (status if status in VALID_STATUSES else "done")
        target_res = "skipped" if action == "skip" else (resolution or ("checked" if target_status == "done" else ""))
        for item in items:
            item_id = str(item.get("id") or "")
            if not item_id:
                continue
            if id_filter is not None and item_id not in id_filter:
                continue
            if not _in_scope(item):
                continue
            if target_status == "pending":
                if item_id in statuses:
                    statuses.pop(item_id, None)
                    updated += 1
                    touched_ids.append(item_id)
            else:
                statuses[item_id] = {"status": target_status, "resolution": target_res}
                updated += 1
                touched_ids.append(item_id)
    else:
        return (
            _result(existing, f"⚠️ 不支持的批量质检动作：{action}", ok=False, payload=qa_payload or empty_audit_payload()),
            {"updated": 0, "adopted": 0, "skipped_noisy": 0, "skipped_overlap": 0},
        )

    if updated == 0:
        return (
            _result(existing, "没有需要更新的质检项。", ok=True, changed=False, payload=qa_payload or empty_audit_payload()),
            {"updated": 0, "adopted": 0, "skipped_noisy": 0, "skipped_overlap": 0, "ids": []},
        )

    media_name = str(payload.get("media") or (Path(media_file).name if media_file else ""))
    revision = int(payload.get("revision") or 0) + 1
    msg = (
        f"🧩 批量采纳 {adopted} 条补漏，共更新 {updated} 条质检项"
        if action == "adopt"
        else f"✅ 批量更新 {updated} 条质检项"
    )
    new_payload = make_audit_payload(
        media_name,
        items,
        statuses,
        len(existing),
        payload.get("hidden_missed") or 0,
        revision,
        {"id": "", "action": f"batch_{action}", "seq": revision, "auto_advance": False, "message": msg},
        engine=payload.get("engine") or "",
        phase=payload.get("phase") or "done",
        scanned=payload.get("scanned") or {},
        transcribed_at=payload.get("transcribed_at") or 0.0,
    )
    if media_file:
        write_audit_payload(media_file, new_payload, project_dir=project_dir)

    return (
        _result(existing, msg, ok=True, changed=cues_changed, payload=new_payload, previous=previous, sync=cues_changed),
        {
            "updated": updated,
            "adopted": adopted,
            "skipped_noisy": skipped_noisy,
            "skipped_overlap": skipped_overlap,
            "ids": touched_ids,
        },
    )
