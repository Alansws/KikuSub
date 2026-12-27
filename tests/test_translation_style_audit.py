"""风格校准库体检、分组生效视图与批量原子更新内核（`core/translation_style_audit.py`）。"""

from __future__ import annotations

import copy
from pathlib import Path

import pytest

from core import translation_style as style
from core import translation_style_audit as audit
from core import translation_style_history as style_history


@pytest.fixture()
def store_path(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    path = tmp_path / "translation_style.json"
    monkeypatch.setenv("KIKUSUB_STYLE_MEMORY_PATH", str(path))
    return path


def _mk_profile(store_path: Path, name: str, **overrides) -> str:
    payload = {"name": name, **overrides}
    res = style.upsert_profile(payload)
    return res["profiles"][-1]["id"]


def test_audit_orphans_low_info_and_order(store_path: Path):
    s1 = style.upsert_example_with_item(
        {"jp": "一つ目", "bad_zh": "", "good_zh": "第一句", "terms": [], "reason": ""}
    )[1]["id"]
    s2 = style.upsert_example_with_item(
        {"jp": "二つ目", "bad_zh": "坏译", "good_zh": "好译", "terms": ["二"], "reason": ""}
    )[1]["id"]
    s3 = style.upsert_example_with_item(
        {"jp": "三つ目", "bad_zh": "坏", "good_zh": "好", "terms": [], "reason": "有原因"}
    )[1]["id"]
    s4 = style.upsert_example_with_item(
        {"jp": "四つ目", "bad_zh": "完全一样", "good_zh": "完全一样", "terms": ["四"], "reason": "同"}
    )[1]["id"]

    store = style.load_store(store_path)
    report = audit.audit_style_store(store)
    assert report["profile"] == "all"
    assert report["orphan_examples"]["missing_terms_ids"] == [s1, s3]
    assert report["orphan_examples"]["missing_reason_ids"] == [s1, s2]
    assert report["orphan_examples"]["orphan_ids"] == [s1, s2, s3]
    assert report["low_info_examples"]["missing_bad_zh_ids"] == [s1]
    assert report["low_info_examples"]["same_bad_good_ids"] == [s4]
    assert report["integrity"]["healthy"] is False
    assert "same_bad_good" in report["integrity"]["reasons"]
    assert report["effective_view"] is None


def test_audit_missing_bad_zh_alone_stays_healthy(store_path: Path):
    style.upsert_example_with_item(
        {"jp": "両列だけ", "bad_zh": "", "good_zh": "只有两列", "terms": ["両列"], "reason": "ok"}
    )
    report = audit.audit_style_store(style.load_store(store_path))
    assert report["summary"]["missing_bad_zh"] == 1
    assert report["integrity"]["healthy"] is True
    assert report["integrity"]["reasons"] == []


def test_audit_cross_profile_duplicates_not_clustered_and_same_profile_clustered(store_path: Path):
    pf_b = _mk_profile(store_path, "分组B")
    # 不同分组保留完全相同的样本 -> 不应聚成重复簇
    style.upsert_example_with_item(
        {"profile": "default", "jp": "やばい、すごい", "good_zh": "太厉害了", "terms": ["a"], "reason": "r"}
    )
    style.upsert_example_with_item(
        {"profile": pf_b, "jp": "やばい、すごい", "good_zh": "太厉害了", "terms": ["a"], "reason": "r"}
    )
    # 同分组近重复变体 -> 应该聚成重复簇
    style.upsert_example_with_item(
        {"profile": pf_b, "jp": "やばい すごい", "good_zh": "太厉害了", "terms": ["a"], "reason": "r"}
    )
    report = audit.audit_style_store(style.load_store(store_path))
    assert len(report["duplicate_clusters"]) == 1
    assert report["duplicate_clusters"][0]["profile"] == pf_b
    assert len(report["duplicate_clusters"][0]["remove_ids"]) == 1


def test_audit_dangling_and_duplicate_term_prefs(store_path: Path):
    store = style.load_store(store_path)
    store["term_prefs"] = [
        {"id": "tp_1", "profile": "default", "jp": "焦らす", "prefer": "吊胃口", "avoid": []},
        {"id": "tp_2", "profile": "default", "jp": "焦らす", "prefer": "忍耐", "avoid": []},
        {"id": "tp_3", "profile": "pf_ghost", "jp": "幽霊", "prefer": "幽灵", "avoid": []},
    ]
    report = audit.audit_style_store(store)
    assert report["dangling_profile_term_prefs"] == [{"id": "tp_3", "profile": "pf_ghost"}]
    assert report["duplicate_term_pref_groups"] == [
        {
            "profile": "default",
            "jp": "焦らす",
            "effective_pref_id": "tp_1",
            "shadowed_ids": ["tp_2"],
        }
    ]
    assert report["integrity"]["healthy"] is False
    assert "dangling_term_prefs" in report["integrity"]["reasons"]
    assert "duplicate_term_prefs" in report["integrity"]["reasons"]


def test_audit_pinned_quota_scope_and_max_pinned_zero(store_path: Path):
    pf_inh = _mk_profile(store_path, "继承组", inherit_default=True, max_pinned=2, max_inject=5)
    pf_zero = _mk_profile(store_path, "零置顶", inherit_default=False, max_pinned=0, max_inject=5)
    style.upsert_example_with_item(
        {"profile": "default", "jp": "默认1", "good_zh": "默1", "pinned": True, "terms": ["t"], "reason": "r"}
    )
    style.upsert_example_with_item(
        {"profile": pf_inh, "jp": "继承1", "good_zh": "继1", "pinned": True, "terms": ["t"], "reason": "r"}
    )
    style.upsert_example_with_item(
        {"profile": pf_inh, "jp": "继承2", "good_zh": "继2", "pinned": True, "terms": ["t"], "reason": "r"}
    )
    style.upsert_example_with_item(
        {"profile": pf_zero, "jp": "零组1", "good_zh": "零1", "pinned": True, "terms": ["t"], "reason": "r"}
    )
    report = audit.audit_style_store(style.load_store(store_path))
    by_pid = {r["profile"]: r for r in report["pinned_quota"]["profiles"]}
    assert by_pid[pf_inh]["own_pinned_count"] == 2
    assert by_pid[pf_inh]["pinned_count"] == 3
    assert by_pid[pf_inh]["effective_cap"] == 2
    assert by_pid[pf_inh]["over_limit"] is True

    assert by_pid[pf_zero]["own_pinned_count"] == 1
    assert by_pid[pf_zero]["effective_cap"] == 0
    assert by_pid[pf_zero]["over_limit"] is True
    assert pf_inh in report["pinned_quota"]["over_pinned_profiles"]
    assert pf_zero in report["pinned_quota"]["over_pinned_profiles"]


def test_audit_effective_view_inheritance_banned_order_cap_and_conflicts(store_path: Path):
    default_banned = [f"禁{i}" for i in range(55)]
    style.upsert_profile({"id": "default", "name": "通用默认", "banned_zh": default_banned})
    pf_sub = _mk_profile(
        store_path,
        "子组",
        inherit_default=True,
        banned_zh=[f"子禁{i}" for i in range(8)] + ["禁0"],
        forbid_mid_ellipsis=True,
    )
    style.upsert_term_pref({"profile": "default", "jp": "共通", "prefer": "默认译法"})
    style.upsert_term_pref({"profile": "default", "jp": "冲突词", "prefer": "包含禁0"})
    style.upsert_term_pref({"profile": pf_sub, "jp": "共通", "prefer": "子组覆写"})

    store = style.load_store(store_path)
    report = audit.audit_style_store(store, profile=pf_sub)
    view = report["effective_view"]
    assert view is not None
    assert view["profile"] == pf_sub
    assert view["inherit_default"] is True
    assert view["effective_forbid_mid_ellipsis"] is True
    # 按 store["profiles"] 原顺序：default 的 55 条在前，子组 8 条中仅前 5 条进入 60 上限，剩余 3 条溢出
    assert view["effective_banned_zh"][:55] == default_banned
    assert len(view["effective_banned_zh"]) == 60
    assert view["counts"]["banned_zh_overflow"] == 3
    assert view["counts"]["inherited_banned_zh"] == 55
    assert view["counts"]["own_banned_zh"] == 9  # 8 + 重复的 禁0

    prefs_by_jp = {p["jp"]: p for p in view["effective_term_prefs"]}
    assert prefs_by_jp["共通"]["prefer"] == "子组覆写"
    assert prefs_by_jp["共通"]["overrides_default"] is True
    assert prefs_by_jp["共通"]["inherited"] is False
    assert prefs_by_jp["冲突词"]["inherited"] is True
    assert prefs_by_jp["冲突词"]["overrides_default"] is False

    assert len(report["banned_pref_conflicts"]) == 1
    assert report["banned_pref_conflicts"][0]["banned_word"] == "禁0"
    assert report["integrity"]["healthy"] is False
    assert "banned_pref_conflicts" in report["integrity"]["reasons"]

    with pytest.raises(ValueError, match="未找到风格分组"):
        audit.audit_style_store(store, profile="pf_missing")


def test_batch_patch_dry_run_apply_single_undo_and_preserve_metadata(store_path: Path):
    e1 = style.upsert_example_with_item(
        {"jp": "一句", "bad_zh": "旧坏", "good_zh": "旧好", "terms": [], "reason": ""}
    )[1]
    e2 = style.upsert_example_with_item(
        {"jp": "二句", "bad_zh": "旧坏2", "good_zh": "旧好2", "terms": ["二"], "reason": "保持"}
    )[1]
    style.bump_used([e1["id"]])
    before_store = style.load_store(store_path)
    before_e1 = next(r for r in before_store["examples"] if r["id"] == e1["id"])
    before_e2 = next(r for r in before_store["examples"] if r["id"] == e2["id"])
    style_history.clear(store_path)

    items = [
        {"id": e1["id"], "terms": ["一"], "reason": "补全", "pinned": True},
        {"id": e2["id"], "reason": "保持"},  # 无变化
    ]
    dry = audit.patch_examples_batch(items, dry_run=True, path=store_path)
    assert dry["dry_run"] is True
    assert dry["updated"] == 1
    assert dry["unchanged"] == 1
    assert "store" not in dry
    assert dry["results"] == [
        {"id": e1["id"], "changed_fields": ["reason", "terms", "pinned"], "updated": True},
        {"id": e2["id"], "changed_fields": [], "updated": False},
    ]
    assert style_history.state(store_path)["can_undo"] is False
    assert style.load_store(store_path) == before_store

    real = audit.patch_examples_batch(items, dry_run=False, path=store_path)
    assert real["dry_run"] is False
    assert real["updated"] == dry["updated"]
    assert real["unchanged"] == dry["unchanged"]
    assert real["results"] == dry["results"]
    h_state = style_history.state(store_path)
    assert h_state["can_undo"] is True
    assert h_state["undo_label"] == "批量更新 1 条风格样本"
    assert style.undo_store(store_path) is not None
    assert style_history.state(store_path)["can_undo"] is False

    after_e1 = next(r for r in real["store"]["examples"] if r["id"] == e1["id"])
    after_e2 = next(r for r in real["store"]["examples"] if r["id"] == e2["id"])
    assert after_e1["created_at"] == before_e1["created_at"]
    assert after_e1["used_count"] == 1
    assert after_e1["pinned"] is True
    assert after_e2["updated_at"] == before_e2["updated_at"]


def test_batch_patch_validation_errors_no_side_effect_no_leak(store_path: Path):
    e1 = style.upsert_example_with_item(
        {"jp": "秘密原文A", "bad_zh": "秘密坏A", "good_zh": "秘密好A", "terms": ["a"], "reason": "r"}
    )[1]
    e2 = style.upsert_example_with_item(
        {"jp": "秘密原文B", "bad_zh": "秘密坏B", "good_zh": "秘密好B", "terms": ["b"], "reason": "r"}
    )[1]
    snapshot = copy.deepcopy(style.load_store(store_path))

    bad_cases = [
        ([], ValueError),
        ([{"reason": "no id"}], ValueError),
        ([{"id": e1["id"]}], ValueError),  # 空 patch
        ([{"id": e1["id"], "goodzh": "typo"}], ValueError),  # 未知字段
        ([{"id": e1["id"], "reason": None}], ValueError),  # None 值
        ([{"id": e1["id"], "terms": "not-list"}], ValueError),  # 类型错
        ([{"id": e1["id"], "pinned": 1}], ValueError),  # bool 类型错
        ([{"id": e1["id"], "reason": "1"}, {"id": e1["id"], "reason": "2"}], ValueError),  # 重复 id
        ([{"id": "sty_missing", "reason": "x"}], KeyError),  # 缺失 id -> 404
        ([{"id": e1["id"], "profile": "pf_nope"}], ValueError),  # 未知 profile
        ([{"id": e1["id"], "jp": "   "}], ValueError),  # 空 jp
        ([{"id": e1["id"], "good_zh": ""}], ValueError),  # 空 good_zh
        # 唯一键冲突（与 e2 冲突）
        ([{"id": e1["id"], "jp": "秘密原文B", "good_zh": "秘密好B"}], ValueError),
    ]
    for items, exc_type in bad_cases:
        with pytest.raises(exc_type) as exc_info:
            audit.patch_examples_batch(items, path=store_path)
        msg = str(exc_info.value)
        for sentinel in ("秘密原文A", "秘密坏A", "秘密好A", "秘密原文B", "秘密好B"):
            assert sentinel not in msg
        assert style.load_store(store_path) == snapshot
