"""批量结构修订（合并 / 删除 / 插入）的原子编排模块。

独立成模块以遵守 ``server/sessions.py`` 与 ``server/routes_cues.py`` 的行数预算；
全部校验与改写均在 ``with session.lock:`` 内一次完成，保证零 TOCTOU 竞态与单步撤销。
"""

from __future__ import annotations

import math
import time
from typing import TYPE_CHECKING

from core.ai_proposal import source_digest
from core.review_flags import drop_flags, fresh_id_for, merge_flags
from core.subtitles import SubtitleCue, join_cue_texts

if TYPE_CHECKING:
    from .sessions import Session


class DigestMismatchError(ValueError):
    """客户端传入的 expected_digest 与当前会话字幕指纹不一致。"""


def _is_strict_int(value: object) -> bool:
    return isinstance(value, int) and not isinstance(value, bool)


def _parse_time(value: object, name: str) -> float:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise ValueError(f"insert.{name} 必须为数字")
    num = float(value)
    if not math.isfinite(num):
        raise ValueError(f"insert.{name} 必须为有限数字")
    return num


def patch_session_cues(
    session: "Session",
    *,
    ops: list[dict],
    label: str = "",
    dry_run: bool = False,
    expected_digest: str = "",
) -> dict:
    """在单把锁内对 ``session.review_cues`` 执行批量合并、删除与插入。

    所有入参条号均为相对本次 patch 前快照的 **1-based** 编号；
    ``insert.after`` 允许 ``0``（插在最前）或 ``1..total``（禁止落入 ``merge`` 内部）。
    """
    with session.lock:
        total = len(session.review_cues)
        current_digest = source_digest([c.text for c in session.review_cues])
        if expected_digest and expected_digest != current_digest:
            raise DigestMismatchError("源字幕已变化，请先刷新条号再提交批量修订")
        if not ops:
            raise ValueError("ops 不能为空")

        claimed_indices: set[int] = set()
        merge_specs: list[tuple[int, int, str]] = []
        delete_indices: list[int] = []
        insert_specs: list[tuple[float, float, str, int | None]] = []

        for op in ops:
            kind = op.get("op")
            if kind == "merge":
                raw_indices = op.get("indices")
                if not isinstance(raw_indices, list) or not all(
                    _is_strict_int(i) for i in raw_indices
                ):
                    raise ValueError("merge.indices 必须为整数列表")
                ordered = sorted(set(raw_indices))
                if len(ordered) < 2:
                    raise ValueError("merge.indices 至少需要 2 条字幕")
                first_1, last_1 = ordered[0], ordered[-1]
                if ordered != list(range(first_1, last_1 + 1)):
                    raise ValueError(f"merge.indices 必须严格连续：{ordered}")
                if first_1 < 1 or last_1 > total:
                    raise ValueError(f"merge.indices 超出范围 1..{total}：{ordered}")
                overlap = sorted(set(ordered) & claimed_indices)
                if overlap:
                    raise ValueError(f"操作条号存在重叠冲突：{overlap}")
                claimed_indices.update(ordered)
                text_override = str(op.get("text") or "").strip()
                merge_specs.append((first_1, last_1, text_override))
            elif kind == "delete":
                raw_indices = op.get("indices")
                if not isinstance(raw_indices, list) or not all(
                    _is_strict_int(i) for i in raw_indices
                ):
                    raise ValueError("delete.indices 必须为整数列表")
                ordered = sorted(set(raw_indices))
                if not ordered:
                    raise ValueError("delete.indices 不能为空")
                if ordered[0] < 1 or ordered[-1] > total:
                    raise ValueError(f"delete.indices 超出范围 1..{total}：{ordered}")
                overlap = sorted(set(ordered) & claimed_indices)
                if overlap:
                    raise ValueError(f"操作条号存在重叠冲突：{overlap}")
                claimed_indices.update(ordered)
                delete_indices.extend(ordered)
            elif kind == "insert":
                start = _parse_time(op.get("start"), "start")
                end = _parse_time(op.get("end"), "end")
                if start < 0 or end <= start:
                    raise ValueError(f"insert 时间范围非法：start={start}, end={end}")
                raw_after = op.get("after")
                after: int | None
                if raw_after is None:
                    after = None
                else:
                    if not _is_strict_int(raw_after):
                        raise ValueError("insert.after 必须为整数")
                    if raw_after < 0 or raw_after > total:
                        raise ValueError(
                            f"insert.after 超出范围 0..{total}：{raw_after}"
                        )
                    after = raw_after
                text = str(op.get("text") or "")
                insert_specs.append((start, end, text, after))
            else:
                raise ValueError(f"未知操作类型：{kind}")

        for _, _, _, after in insert_specs:
            if after is None:
                continue
            for first_1, last_1, _ in merge_specs:
                if first_1 <= after < last_1:
                    raise ValueError(
                        f"新增位置落在合并区间内部：after={after} 位于 [{first_1}, {last_1}]"
                    )

        merged_count = len(merge_specs)
        deleted_count = len(delete_indices)
        inserted_count = len(insert_specs)
        count_before = total
        count_after = (
            count_before
            - sum(last_1 - first_1 for first_1, last_1, _ in merge_specs)
            - deleted_count
            + inserted_count
        )

        if dry_run:
            return {
                "count_before": count_before,
                "count_after": count_after,
                "applied_ops": len(ops),
                "merged": merged_count,
                "deleted": deleted_count,
                "inserted": inserted_count,
                "dry_run": True,
                "cues_digest": current_digest,
                "can_undo": session.can_undo,
                "undo_label": session.undo_label(),
                "edited_cue_ids": [],
            }

        session._ensure_baseline()
        for track in session.translations.values():
            while len(track.texts) < count_before:
                track.texts.append("")
            while len(track.base) < count_before:
                track.base.append("")
            while len(track.ai_initial) < count_before:
                track.ai_initial.append("")
            while len(track.ai_initial_base) < count_before:
                track.ai_initial_base.append("")

        orig_tags: list[int | None] = list(range(1, count_before + 1))
        edited_cue_ids: list[str] = []

        # 第一步：将 merge 与单点 delete 按 0-based 起始下标降序原子执行，避免下标偏移。
        units: list[tuple[int, int, str, tuple[int, int, str] | None]] = []
        for first_1, last_1, text_override in merge_specs:
            units.append((first_1 - 1, last_1 - 1, "merge", (first_1, last_1, text_override)))
        for idx_1 in delete_indices:
            units.append((idx_1 - 1, idx_1 - 1, "delete", None))
        units.sort(key=lambda item: item[0], reverse=True)

        now = time.time()
        for first_0, last_0, unit_type, extra in units:
            if unit_type == "merge" and extra is not None:
                _, last_1, text_override = extra
                span = session.review_cues[first_0 : last_0 + 1]
                final_text = (
                    text_override
                    if text_override
                    else join_cue_texts([c.text for c in span])
                )
                merged_cue = SubtitleCue(
                    start=min(c.start for c in span),
                    end=max(c.end for c in span),
                    text=final_text,
                    id=span[0].id,
                )
                session.review_cues[first_0 : last_0 + 1] = [merged_cue]
                orig_tags[first_0 : last_0 + 1] = [last_1]
                if text_override:
                    edited_cue_ids.append(merged_cue.id)
                session.uncertain = merge_flags(
                    session.uncertain, span, merged_cue, at=now
                )
                for track in session.translations.values():
                    track.texts[first_0 : last_0 + 1] = [
                        join_cue_texts(track.texts[first_0 : last_0 + 1])
                    ]
                    track.base[first_0 : last_0 + 1] = [
                        join_cue_texts(track.base[first_0 : last_0 + 1])
                    ]
                    track.ai_initial[first_0 : last_0 + 1] = [""]
                    track.ai_initial_base[first_0 : last_0 + 1] = [""]
            elif unit_type == "delete":
                cue = session.review_cues[first_0]
                session.uncertain = drop_flags(session.uncertain, [cue.id])
                del session.review_cues[first_0]
                del orig_tags[first_0]
                for track in session.translations.values():
                    del track.texts[first_0]
                    del track.base[first_0]
                    del track.ai_initial[first_0]
                    del track.ai_initial_base[first_0]

        # 第二步：按 ops 输入顺序执行全部 insert。
        for start, end, text, after in insert_specs:
            if after is None:
                pos = len(session.review_cues)
                for idx, cue in enumerate(session.review_cues):
                    if cue.start > start:
                        pos = idx
                        break
                new_tag: int | None = None
            else:
                pos = 0
                for idx, tag in enumerate(orig_tags):
                    if tag is not None and tag <= after:
                        pos = idx + 1
                new_tag = after

            new_id = fresh_id_for(start, end, text, session.review_cues)
            new_cue = SubtitleCue(start=start, end=end, text=text, id=new_id)
            session.review_cues.insert(pos, new_cue)
            orig_tags.insert(pos, new_tag)
            for track in session.translations.values():
                track.texts.insert(pos, "")
                track.base.insert(pos, "")
                track.ai_initial.insert(pos, "")
                track.ai_initial_base.insert(pos, "")

        # 第三步：持久化与单步历史记录。
        session._persist_uncertain()
        session._drop_translation_undo()
        resolved_label = (label or "").strip()[:120] or (
            f"批量结构修订（合并 {merged_count} · 删除 {deleted_count} · 插入 {inserted_count}）"
        )
        session._record(resolved_label)
        if session.translations:
            session.bump("cues", "translations")
        else:
            session.bump("cues")

        new_digest = source_digest([c.text for c in session.review_cues])
        return {
            "count_before": count_before,
            "count_after": len(session.review_cues),
            "applied_ops": len(ops),
            "merged": merged_count,
            "deleted": deleted_count,
            "inserted": inserted_count,
            "dry_run": False,
            "cues_digest": new_digest,
            "can_undo": session.can_undo,
            "undo_label": session.undo_label(),
            "edited_cue_ids": edited_cue_ids,
        }
