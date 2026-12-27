"""翻译风格校准库的只读体检、分组生效视图与批量原子更新。

从 `core/translation_style.py` 拆出（后者已贴近大文件预算上限）。
本模块只读复用 `translation_style` 的归一化、作用域与持久化入口，
不修改既有行为；`audit_style_store` / `resolve_effective_profile_view` 均为纯只读。
"""

from __future__ import annotations

import copy
import time
from pathlib import Path
from typing import Any

from . import translation_style as style_store
from . import translation_style_mine as style_mine

PATCHABLE_FIELDS: tuple[str, ...] = (
    "profile",
    "jp",
    "bad_zh",
    "good_zh",
    "reason",
    "terms",
    "source",
    "pinned",
)
_PATCHABLE_SET = frozenset(PATCHABLE_FIELDS)
_BANNED_ZH_CAP = 60


def _profile_row(store: dict, pid: str) -> dict | None:
    return next(
        (
            row
            for row in (store.get("profiles") or [])
            if isinstance(row, dict) and row.get("id") == pid
        ),
        None,
    )


def resolve_effective_profile_view(store: dict, profile_id: str) -> dict:
    """计算指定分组在运行时的完整生效视图（与 `select_for_batch` 同口径）。"""
    pid = style_store._clip(profile_id, 40) or "default"
    prof = _profile_row(store, pid)
    if prof is None:
        raise ValueError(f"未找到风格分组：{pid}")

    scopes = style_store.profiles_in_scope(store, pid)
    default_jp_keys = {
        style_store.fold(row.get("jp"))
        for row in (store.get("term_prefs") or [])
        if isinstance(row, dict) and row.get("profile") == "default"
    }
    default_jp_keys.discard("")

    resolved_prefs = style_store.resolve_scoped_term_prefs(store, pid)
    annotated: list[dict] = []
    own_term_prefs = 0
    inherited_term_prefs = 0
    overridden_default_term_prefs = 0
    for row in resolved_prefs:
        item = dict(row)
        is_inherited = pid != "default" and item.get("profile") == "default"
        is_override = (
            pid != "default"
            and item.get("profile") == pid
            and style_store.fold(item.get("jp")) in default_jp_keys
        )
        item["inherited"] = is_inherited
        item["overrides_default"] = is_override
        annotated.append(item)
        if item.get("profile") == pid:
            own_term_prefs += 1
        if is_inherited:
            inherited_term_prefs += 1
        if is_override:
            overridden_default_term_prefs += 1

    # 生效禁词：复刻 select_for_batch 口径——按 store["profiles"] 原顺序遍历 scopes，
    # 精确字符串去重追加，最多 60 条；超出部分计入 banned_zh_overflow。
    merged_banned: list[str] = []
    seen_banned: set[str] = set()
    inherited_banned_count = 0
    banned_overflow = 0
    for row in store.get("profiles") or []:
        if not isinstance(row, dict) or row.get("id") not in scopes:
            continue
        row_pid = row.get("id")
        for word in style_store._clean_banned_zh(row.get("banned_zh")):
            if word in seen_banned:
                continue
            seen_banned.add(word)
            if len(merged_banned) < _BANNED_ZH_CAP:
                merged_banned.append(word)
                if pid != "default" and row_pid == "default":
                    inherited_banned_count += 1
            else:
                banned_overflow += 1

    own_banned_zh = len(style_store._clean_banned_zh(prof.get("banned_zh")))
    effective_forbid_mid_ellipsis = any(
        bool(row.get("forbid_mid_ellipsis"))
        for row in (store.get("profiles") or [])
        if isinstance(row, dict) and row.get("id") in scopes
    )

    return {
        "profile": pid,
        "inherit_default": bool(prof.get("inherit_default", False)),
        "effective_term_prefs": annotated,
        "effective_banned_zh": merged_banned,
        "effective_forbid_mid_ellipsis": effective_forbid_mid_ellipsis,
        "counts": {
            "own_term_prefs": own_term_prefs,
            "inherited_term_prefs": inherited_term_prefs,
            "overridden_default_term_prefs": overridden_default_term_prefs,
            "own_banned_zh": own_banned_zh,
            "inherited_banned_zh": inherited_banned_count,
            "effective_banned_zh": len(merged_banned),
            "banned_zh_overflow": banned_overflow,
        },
    }


def _int_or_default(value: Any, default: int) -> int:
    return int(value) if value is not None else default


def audit_style_store(store: dict, *, profile: str = "") -> dict:
    """对风格库执行纯只读、确定性顺序的结构与一致性体检。"""
    pid = str(profile or "").strip()
    profiles = [row for row in (store.get("profiles") or []) if isinstance(row, dict)]
    known_profiles = {str(row.get("id") or "") for row in profiles if row.get("id")}
    if pid and pid not in known_profiles:
        raise ValueError(f"未找到风格分组：{pid}")

    all_examples = [row for row in (store.get("examples") or []) if isinstance(row, dict)]
    all_prefs = [row for row in (store.get("term_prefs") or []) if isinstance(row, dict)]

    # 作用域精确按 profile == pid 筛选（不走 profiles_in_scope，避免继承条目重复报错）
    scoped_examples = (
        [row for row in all_examples if row.get("profile") == pid]
        if pid
        else list(all_examples)
    )
    scoped_prefs = (
        [row for row in all_prefs if row.get("profile") == pid]
        if pid
        else list(all_prefs)
    )
    target_profiles = (
        [row for row in profiles if row.get("id") == pid] if pid else list(profiles)
    )

    missing_terms_ids: list[str] = []
    missing_reason_ids: list[str] = []
    orphan_ids: list[str] = []
    missing_bad_zh_ids: list[str] = []
    same_bad_good_ids: list[str] = []
    seen_orphans: set[str] = set()
    for row in scoped_examples:
        eid = str(row.get("id") or "")
        no_terms = not (row.get("terms") or [])
        no_reason = not str(row.get("reason") or "").strip()
        if no_terms:
            missing_terms_ids.append(eid)
        if no_reason:
            missing_reason_ids.append(eid)
        if (no_terms or no_reason) and eid not in seen_orphans:
            seen_orphans.add(eid)
            orphan_ids.append(eid)
        bad_zh = str(row.get("bad_zh") or "").strip()
        good_zh = str(row.get("good_zh") or "").strip()
        if not bad_zh:
            missing_bad_zh_ids.append(eid)
        elif style_store.fold(bad_zh) == style_store.fold(good_zh) and style_store.fold(good_zh):
            same_bad_good_ids.append(eid)

    # pinned_quota：与 select_for_batch 运行时同口径
    pinned_rows: list[dict] = []
    over_pinned_profiles: list[str] = []
    for prof in target_profiles:
        cur_pid = str(prof.get("id") or "")
        scopes = style_store.profiles_in_scope(store, cur_pid)
        own_pinned = sum(
            1 for row in all_examples if row.get("profile") == cur_pid and row.get("pinned")
        )
        scoped_pinned = sum(
            1 for row in all_examples if row.get("profile") in scopes and row.get("pinned")
        )
        max_inject = max(1, _int_or_default(prof.get("max_inject"), style_store.DEFAULT_MAX_TOTAL))
        max_pinned = max(
            0, min(10, _int_or_default(prof.get("max_pinned"), style_store.DEFAULT_MAX_PINNED))
        )
        effective_cap = min(max_inject, max_pinned)
        over_limit = scoped_pinned > effective_cap
        if over_limit:
            over_pinned_profiles.append(cur_pid)
        pinned_rows.append(
            {
                "profile": cur_pid,
                "own_pinned_count": own_pinned,
                "pinned_count": scoped_pinned,
                "max_pinned": max_pinned,
                "max_inject": max_inject,
                "effective_cap": effective_cap,
                "over_limit": over_limit,
            }
        )

    # duplicate_clusters：按分组分别聚类后扁平合并（禁止跨分组聚类）
    duplicate_clusters: list[dict] = []
    for prof in target_profiles:
        cur_pid = str(prof.get("id") or "")
        group_examples = [row for row in all_examples if row.get("profile") == cur_pid]
        if len(group_examples) < 2:
            continue
        for cluster in style_mine.cluster_duplicates(group_examples):
            duplicate_clusters.append(
                {
                    "profile": cur_pid,
                    "keep_id": cluster.get("keep_id", ""),
                    "remove_ids": list(cluster.get("remove_ids") or []),
                    "similarity": float(cluster.get("similarity") or 0.0),
                    "key": cluster.get("key", ""),
                    "terms": list(cluster.get("terms") or []),
                }
            )

    # dangling_profile_term_prefs（仅非空 profile 筛选时 scoped_prefs 全属于该分组）
    dangling_term_prefs: list[dict] = []
    for row in scoped_prefs:
        row_pid = str(row.get("profile") or "")
        if row_pid not in known_profiles:
            dangling_term_prefs.append(
                {"id": str(row.get("id") or ""), "profile": row_pid}
            )

    # duplicate_term_pref_groups：同分组同 fold(jp) 多条（首条生效，其余被遮蔽）
    duplicate_term_pref_groups: list[dict] = []
    for prof in target_profiles:
        cur_pid = str(prof.get("id") or "")
        by_jp: dict[str, list[dict]] = {}
        for row in all_prefs:
            if row.get("profile") != cur_pid:
                continue
            key = style_store.fold(row.get("jp"))
            if not key:
                continue
            by_jp.setdefault(key, []).append(row)
        for rows in by_jp.values():
            if len(rows) > 1:
                duplicate_term_pref_groups.append(
                    {
                        "profile": cur_pid,
                        "jp": str(rows[0].get("jp") or ""),
                        "effective_pref_id": str(rows[0].get("id") or ""),
                        "shadowed_ids": [str(r.get("id") or "") for r in rows[1:]],
                    }
                )

    # cross_profile_term_overrides：非 default 分组与 default 同 fold(jp) 的覆写对
    default_pref_by_jp: dict[str, dict] = {}
    for row in all_prefs:
        if row.get("profile") != "default":
            continue
        key = style_store.fold(row.get("jp"))
        if key and key not in default_pref_by_jp:
            default_pref_by_jp[key] = row
    cross_profile_term_overrides: list[dict] = []
    for prof in target_profiles:
        cur_pid = str(prof.get("id") or "")
        if cur_pid == "default":
            continue
        inherit_default = bool(prof.get("inherit_default", False))
        for row in all_prefs:
            if row.get("profile") != cur_pid:
                continue
            key = style_store.fold(row.get("jp"))
            default_row = default_pref_by_jp.get(key)
            if default_row is not None:
                cross_profile_term_overrides.append(
                    {
                        "profile": cur_pid,
                        "pref_id": str(row.get("id") or ""),
                        "default_pref_id": str(default_row.get("id") or ""),
                        "inherit_default": inherit_default,
                        "jp": str(row.get("jp") or ""),
                        "prefer": str(row.get("prefer") or ""),
                    }
                )

    # banned_pref_conflicts：生效禁词是某条生效词偏好 prefer 的子串
    banned_pref_conflicts: list[dict] = []
    seen_conflicts: set[tuple[str, str, str]] = set()
    effective_view_for_pid: dict | None = None
    for prof in target_profiles:
        cur_pid = str(prof.get("id") or "")
        view = resolve_effective_profile_view(store, cur_pid)
        if pid and cur_pid == pid:
            effective_view_for_pid = view
        banned_words = [w for w in view["effective_banned_zh"] if w]
        if not banned_words:
            continue
        for pref in view["effective_term_prefs"]:
            prefer_text = str(pref.get("prefer") or "")
            pref_id = str(pref.get("id") or "")
            if not prefer_text:
                continue
            for word in banned_words:
                if word in prefer_text:
                    ckey = (cur_pid, pref_id, word)
                    if ckey in seen_conflicts:
                        continue
                    seen_conflicts.add(ckey)
                    banned_pref_conflicts.append(
                        {
                            "profile": cur_pid,
                            "pref_id": pref_id,
                            "jp": str(pref.get("jp") or ""),
                            "prefer": prefer_text,
                            "banned_word": word,
                        }
                    )

    reasons: list[str] = []
    if dangling_term_prefs:
        reasons.append("dangling_term_prefs")
    if same_bad_good_ids:
        reasons.append("same_bad_good")
    if duplicate_term_pref_groups:
        reasons.append("duplicate_term_prefs")
    if banned_pref_conflicts:
        reasons.append("banned_pref_conflicts")

    return {
        "profile": pid or "all",
        "summary": {
            "total_examples": len(all_examples),
            "scoped_examples": len(scoped_examples),
            "total_term_prefs": len(all_prefs),
            "scoped_term_prefs": len(scoped_prefs),
            "profiles": len(profiles),
            "orphan_examples": len(orphan_ids),
            "missing_terms": len(missing_terms_ids),
            "missing_reason": len(missing_reason_ids),
            "missing_bad_zh": len(missing_bad_zh_ids),
            "same_bad_good": len(same_bad_good_ids),
            "duplicate_cluster_count": len(duplicate_clusters),
            "banned_pref_conflict_count": len(banned_pref_conflicts),
            "dangling_term_pref_count": len(dangling_term_prefs),
            "duplicate_term_pref_group_count": len(duplicate_term_pref_groups),
            "over_pinned_profile_count": len(over_pinned_profiles),
        },
        "orphan_examples": {
            "missing_terms_ids": missing_terms_ids,
            "missing_reason_ids": missing_reason_ids,
            "orphan_ids": orphan_ids,
        },
        "low_info_examples": {
            "missing_bad_zh_ids": missing_bad_zh_ids,
            "same_bad_good_ids": same_bad_good_ids,
        },
        "pinned_quota": {
            "profiles": pinned_rows,
            "over_pinned_profiles": over_pinned_profiles,
        },
        "duplicate_clusters": duplicate_clusters,
        "banned_pref_conflicts": banned_pref_conflicts,
        "dangling_profile_term_prefs": dangling_term_prefs,
        "duplicate_term_pref_groups": duplicate_term_pref_groups,
        "cross_profile_term_overrides": cross_profile_term_overrides,
        "integrity": {
            "healthy": not reasons,
            "reasons": reasons,
        },
        "effective_view": effective_view_for_pid,
    }


def _apply_batch_patch(store: dict, items: list[dict], outcome: dict) -> None:
    """两阶段原子校验与合并：失败零副作用，禁止在错误消息里回显正文。"""
    if not isinstance(items, list) or not items:
        raise ValueError("items 必须是非空数组")

    # 阶段 1：结构 / 类型 / 未知键 / 空 patch / None / 批内重复 ID
    parsed: list[tuple[int, str, dict[str, Any]]] = []
    seen_ids: set[str] = set()
    dup_ids: list[str] = []
    for idx, raw in enumerate(items, start=1):
        if not isinstance(raw, dict):
            raise ValueError(f"第 {idx} 项：必须是对象")
        eid = str(raw.get("id") or "").strip() if isinstance(raw.get("id"), str) else ""
        if not eid:
            raise ValueError(f"第 {idx} 项：缺少非空 id")
        if eid in seen_ids:
            dup_ids.append(eid)
        seen_ids.add(eid)

        unknown_keys = sorted(k for k in raw.keys() if k != "id" and k not in _PATCHABLE_SET)
        if unknown_keys:
            raise ValueError(f"第 {idx} 项：包含不支持的字段：{', '.join(unknown_keys)}")

        fields = {k: v for k, v in raw.items() if k != "id"}
        if not fields:
            raise ValueError(f"第 {idx} 项：至少需要提供一个待修改字段")

        for k, v in fields.items():
            if v is None:
                raise ValueError(f"第 {idx} 项：字段 {k} 不允许为 null")
            if k == "terms":
                if not isinstance(v, list) or not all(isinstance(el, str) for el in v):
                    raise ValueError(f"第 {idx} 项：字段 terms 必须是字符串数组")
            elif k == "pinned":
                if not isinstance(v, bool):
                    raise ValueError(f"第 {idx} 项：字段 pinned 必须是布尔值")
            else:
                if not isinstance(v, str):
                    raise ValueError(f"第 {idx} 项：字段 {k} 必须是字符串")
        parsed.append((idx, eid, fields))

    if dup_ids:
        unique_dups = list(dict.fromkeys(dup_ids))
        raise ValueError(f"items 中存在重复 id：{', '.join(unique_dups)}")

    # 阶段 2：存在性校验（缺失 ID 统一抛 KeyError -> 404）
    working = copy.deepcopy(store)
    examples = working.get("examples") or []
    index_by_id = {
        str(row.get("id") or ""): pos
        for pos, row in enumerate(examples)
        if isinstance(row, dict) and row.get("id")
    }
    missing = [eid for _, eid, _ in parsed if eid not in index_by_id]
    if missing:
        raise KeyError(",".join(missing))

    # 阶段 3：在副本上合并并校验业务约束
    known_profiles = {
        str(row.get("id") or "")
        for row in (working.get("profiles") or [])
        if isinstance(row, dict) and row.get("id")
    }
    now = time.time()
    results: list[dict] = []
    updated_count = 0
    unchanged_count = 0
    ids: list[str] = []
    idx_by_id: dict[str, int] = {}

    for idx, eid, fields in parsed:
        idx_by_id[eid] = idx
        pos = index_by_id[eid]
        orig = examples[pos]
        orig_norm = style_store.StyleExample.from_mapping(orig).to_dict()

        if "profile" in fields:
            target_profile = style_store._clip(fields["profile"], 40)
            if not target_profile or target_profile not in known_profiles:
                raise ValueError(f"第 {idx} 项：未找到目标风格分组")

        merged = dict(orig)
        for k, v in fields.items():
            merged[k] = list(v) if k == "terms" else v
        merged["id"] = orig.get("id", eid)
        merged["created_at"] = orig.get("created_at", 0.0)
        merged["used_count"] = orig.get("used_count", 0)

        norm = style_store.StyleExample.from_mapping(merged)
        if not norm.jp:
            raise ValueError(f"第 {idx} 项：原文 jp 不能为空")
        if not norm.good_zh:
            raise ValueError(f"第 {idx} 项：理想译文 good_zh 不能为空")
        norm_dict = norm.to_dict()

        changed_fields = [k for k in PATCHABLE_FIELDS if norm_dict[k] != orig_norm[k]]
        if changed_fields:
            norm_dict["updated_at"] = now
            examples[pos] = norm_dict
            updated_count += 1
            results.append({"id": eid, "changed_fields": changed_fields, "updated": True})
        else:
            examples[pos] = orig
            unchanged_count += 1
            results.append({"id": eid, "changed_fields": [], "updated": False})
        ids.append(eid)

    # 阶段 4：基于整份最终 examples 检查唯一键冲突
    patched_ids = set(ids)
    seen_pairs: dict[tuple[str, str, str], str] = {}
    for row in examples:
        if not isinstance(row, dict):
            continue
        rid = str(row.get("id") or "")
        key = (
            str(row.get("profile") or "default"),
            style_store.fold(row.get("jp")),
            style_store.fold(row.get("good_zh")),
        )
        prev = seen_pairs.get(key)
        if prev is not None:
            if rid in patched_ids or prev in patched_ids:
                blame = rid if rid in patched_ids else prev
                raise ValueError(
                    f"第 {idx_by_id[blame]} 项：该分组下已存在相同原文与理想译文的风格样本"
                )
        else:
            seen_pairs[key] = rid

    # 阶段 5：sanitize_store 确认没有样本被静默丢弃
    working["examples"] = examples
    sanitized = style_store.sanitize_store(working)
    sanitized_ids = {
        str(row.get("id") or "")
        for row in (sanitized.get("examples") or [])
        if isinstance(row, dict)
    }
    if len(sanitized.get("examples") or []) != len(examples) or not patched_ids.issubset(
        sanitized_ids
    ):
        raise ValueError("批量更新后校验失败：存在被丢弃的风格样本")

    store["examples"] = sanitized["examples"]
    outcome.update(
        {
            "updated": updated_count,
            "unchanged": unchanged_count,
            "ids": ids,
            "results": results,
        }
    )


def patch_examples_batch(
    items: list[dict],
    *,
    dry_run: bool = False,
    label: str = "",
    path: str | Path | None = None,
) -> dict:
    """批量原子更新风格样本（支持 `dry_run` 预检，单次提交仅 1 步撤销）。"""
    outcome: dict[str, Any] = {
        "updated": 0,
        "unchanged": 0,
        "ids": [],
        "results": [],
    }
    if dry_run:
        snapshot = copy.deepcopy(style_store.load_store(path))
        _apply_batch_patch(snapshot, items, outcome)
        return {
            "ok": True,
            "dry_run": True,
            **outcome,
        }

    store = style_store._mutate(
        path,
        lambda s: _apply_batch_patch(s, items, outcome),
        label=lambda: label or f"批量更新 {outcome['updated']} 条风格样本",
    )
    return {
        "ok": True,
        "dry_run": False,
        **outcome,
        "store": store,
    }


__all__ = [
    "PATCHABLE_FIELDS",
    "resolve_effective_profile_view",
    "audit_style_store",
    "patch_examples_batch",
]
