"""全局用户资产持久化快照核心引擎（`core.asset_snapshots`）单测。"""

from __future__ import annotations

import json
import stat
import time
from pathlib import Path

import pytest

from core import asset_snapshots as snaps
from core import glossary, prompts


def _mode(path: Path) -> int:
    return stat.S_IMODE(path.stat().st_mode)


def _write_json(path: Path, data: dict) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(data, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    return path


def test_crud_and_private_permissions(tmp_path: Path):
    root = tmp_path / "asset_snapshots"
    samples = {
        "lexicon": {"version": 1, "cards": [{"id": "c1", "term": "テスト"}], "fillers": {"extra": ["えー"], "muted": []}},
        "style": {"version": 1, "profiles": [{"id": "p1"}], "examples": [{"id": "e1"}], "term_prefs": []},
        "prompts": {"version": 1, "templates": [{"id": "t1", "name": "默认"}]},
        "glossary_global": {"version": 2, "scope": "global", "entities": [{"canonical": "高橋"}]},
    }
    created_ids = {}
    for domain, data in samples.items():
        src = _write_json(tmp_path / f"{domain}.json", data)
        entry = snaps.create_snapshot(domain, src, source="manual", label=f"测试-{domain}", root=root)
        assert entry is not None
        assert entry["domain"] == domain
        assert entry["pinned"] is True
        created_ids[domain] = entry["id"]

        idx_file = root / domain / "index.json"
        blob_file = root / domain / f"{entry['id']}.json.gz"
        assert _mode(idx_file) == 0o600
        assert _mode(blob_file) == 0o600

        # summary 不含正文
        summary_str = json.dumps(entry["summary"], ensure_ascii=False)
        assert "テスト" not in summary_str
        assert "高橋" not in summary_str

    all_items = snaps.list_snapshots("all", limit=10, root=root)
    assert len(all_items) == 4
    # 同秒内最新创建的在最前
    assert all_items[0]["domain"] == "glossary_global"

    assert snaps.delete_snapshot("prompts", created_ids["prompts"], root=root) is True
    assert snaps.delete_snapshot("prompts", created_ids["prompts"], root=root) is False
    assert len(snaps.list_snapshots("prompts", root=root)) == 0


def test_sha256_dedup_including_after_manual(tmp_path: Path):
    root = tmp_path / "asset_snapshots"
    src = _write_json(tmp_path / "lexicon.json", {"cards": [{"id": "c1"}]})
    manual = snaps.create_snapshot("lexicon", src, source="manual", label="手动基线", root=root)
    assert manual is not None

    # 内容未变时，manual 后紧跟 auto 应跳过
    auto_dup = snaps.capture_before_write("lexicon", src, label="未改", root=root)
    assert auto_dup is None
    assert len(snaps.list_snapshots("lexicon", root=root)) == 1


def test_burst_coalescing_and_manual_resets_window(tmp_path: Path):
    root = tmp_path / "asset_snapshots"
    src = _write_json(tmp_path / "lexicon.json", {"cards": [{"id": "c0"}]})

    # 连续写 5 次，300s 突发窗口只保留第 1 份写前基线
    for i in range(1, 6):
        snaps.capture_before_write("lexicon", src, label=f"step-{i}", root=root, coalesce_seconds=300.0)
        _write_json(src, {"cards": [{"id": f"c{j}"} for j in range(i + 1)]})

    items = snaps.list_snapshots("lexicon", root=root)
    assert len(items) == 1
    assert items[0]["label"] == "step-1"
    assert items[0]["summary"]["cards"] == 1

    # 中间插入 manual 快照后开启新的突发窗口
    manual = snaps.create_snapshot("lexicon", src, source="manual", label="手动打点", root=root)
    assert manual is not None
    _write_json(src, {"cards": [{"id": f"c{j}"} for j in range(10)]})
    auto_after = snaps.capture_before_write("lexicon", src, label="after-manual", root=root, coalesce_seconds=300.0)
    assert auto_after is not None
    assert auto_after["source"] == "auto"
    assert auto_after["label"] == "after-manual"


def test_quota_eviction_independent_for_auto_and_pinned(tmp_path: Path):
    root = tmp_path / "asset_snapshots"
    src = _write_json(tmp_path / "prompts.json", {"templates": [{"id": "t0"}]})

    for i in range(snaps.MAX_AUTO_PER_DOMAIN + 5):
        _write_json(src, {"templates": [{"id": f"t{j}"} for j in range(i + 1)]})
        snaps.create_snapshot("prompts", src, source="auto", label=f"a-{i}", root=root)

    for i in range(snaps.MAX_PINNED_PER_DOMAIN + 3):
        _write_json(src, {"templates": [{"id": f"m{j}"} for j in range(i + 1)]})
        snaps.create_snapshot("prompts", src, source="manual", label=f"m-{i}", root=root)

    items = snaps.list_snapshots("prompts", limit=200, root=root)
    auto_items = [e for e in items if e["source"] == "auto"]
    pinned_items = [e for e in items if e["source"] != "auto"]
    assert len(auto_items) == snaps.MAX_AUTO_PER_DOMAIN
    assert len(pinned_items) == snaps.MAX_PINNED_PER_DOMAIN


def test_restore_is_reversible_and_creates_pre_restore(tmp_path: Path):
    root = tmp_path / "asset_snapshots"
    src = _write_json(tmp_path / "prompts.json", {"templates": [{"id": "v1"}]})
    snap_v1 = snaps.create_snapshot("prompts", src, source="manual", label="v1", root=root)
    assert snap_v1 is not None

    _write_json(src, {"templates": [{"id": "v1"}, {"id": "v2"}]})
    result = snaps.restore_snapshot("prompts", snap_v1["id"], src, root=root)
    assert result["ok"] is True
    assert result["restored_id"] == snap_v1["id"]
    assert result["pre_restore_id"] is not None
    assert json.loads(src.read_text(encoding="utf-8"))["templates"] == [{"id": "v1"}]

    # 再恢复回 pre_restore，可回到 v2
    back = snaps.restore_snapshot("prompts", result["pre_restore_id"], src, root=root)
    assert back["ok"] is True
    assert len(json.loads(src.read_text(encoding="utf-8"))["templates"]) == 2


def test_high_precision_ordering_within_same_second(tmp_path: Path):
    root = tmp_path / "asset_snapshots"
    src = _write_json(tmp_path / "glossary_global.json", {"entities": [{"canonical": "A"}]})
    t0 = time.time()
    ids = []
    for i in range(5):
        _write_json(src, {"entities": [{"canonical": f"E{j}"} for j in range(i + 1)]})
        entry = snaps.create_snapshot("glossary_global", src, source="manual", label=f"s{i}", root=root)
        assert entry is not None
        ids.append(entry["id"])
    assert time.time() - t0 < 2.0
    latest_raw = snaps.read_snapshot_raw("glossary_global", "latest", root=root)
    assert len(json.loads(latest_raw)["entities"]) == 5
    listed = snaps.list_snapshots("glossary_global", root=root)
    assert [e["id"] for e in listed] == list(reversed(ids))


def test_prompts_and_glossary_write_create_bak_and_isolated_snapshot(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    monkeypatch.delenv(snaps.ENV_SNAPSHOTS_DIR, raising=False)
    # tier.sh 会把 TMPDIR 设在 repo/build/tmp 下；隔离 data_dir/output_dir 避免 tmp_path 被判定为生产目录
    fake_data = tmp_path / "app_data"
    monkeypatch.setattr(snaps.paths, "SETTINGS_PATH", fake_data / "settings.json")
    monkeypatch.setattr(snaps.paths, "OUTPUT_DIR", fake_data / "outputs")

    # prompts.json
    p_path = tmp_path / "prompts.json"
    prompts.save_library({"templates": [{"id": "p1", "name": "一", "content": "{{SRT}}", "category": "translate"}]}, path=p_path)
    prompts.save_library(
        {
            "templates": [
                {"id": "p1", "name": "一", "content": "{{SRT}}", "category": "translate"},
                {"id": "p2", "name": "二", "content": "{{SRT}}", "category": "translate"},
            ]
        },
        path=p_path,
    )
    p_bak = p_path.with_name("prompts.json.bak")
    assert p_bak.exists()
    assert _mode(p_bak) == 0o600
    assert _mode(p_path) == 0o600
    isolated_root = tmp_path / "asset_snapshots"
    p_snaps = snaps.list_snapshots("prompts", root=isolated_root)
    assert len(p_snaps) == 1
    assert p_snaps[0]["source"] == "auto"

    # outputs/glossary/global.glossary.json
    out_dir = tmp_path / "outputs"
    glossary.save_global_glossary(out_dir, [{"canonical": "高橋", "target": "高桥"}])
    glossary.save_global_glossary(
        out_dir,
        [{"canonical": "高橋", "target": "高桥"}, {"canonical": "雪乃", "target": "雪乃"}],
    )
    g_path = glossary.global_store_path(out_dir)
    g_bak = g_path.with_name(f"{g_path.name}.bak")
    assert g_bak.exists()
    assert _mode(g_bak) == 0o600
    assert _mode(g_path) == 0o600
    # 写入 tmp_path/outputs/glossary 时自动快照落到 tmp_path/outputs/asset_snapshots
    g_snaps = snaps.list_snapshots("glossary_global", root=out_dir / "asset_snapshots")
    assert len(g_snaps) == 1
    assert g_snaps[0]["summary"]["entities"] == 1


def test_restore_succeeds_when_live_file_is_corrupted(tmp_path: Path):
    root = tmp_path / "asset_snapshots"
    src = _write_json(tmp_path / "prompts.json", {"templates": [{"id": "good", "name": "ok"}]})
    snap = snaps.create_snapshot("prompts", src, source="manual", label="好基线", root=root)
    assert snap is not None

    src.write_text("{broken json", encoding="utf-8")
    result = snaps.restore_snapshot("prompts", snap["id"], src, root=root)
    assert result["ok"] is True
    assert result["restored_id"] == snap["id"]
    assert result["pre_restore_id"] is None
    assert json.loads(src.read_text(encoding="utf-8"))["templates"] == [{"id": "good", "name": "ok"}]


def test_asset_io_read_json_with_bak_recovers_corrupted_primary(tmp_path: Path):
    from core import asset_io

    validator = lambda d: isinstance(d, dict) and isinstance(d.get("cards"), list)  # noqa: E731
    p = tmp_path / "lexicon.json"
    bak = p.with_name("lexicon.json.bak")

    # 主/备都不存在
    assert asset_io.read_json_with_bak(p, validator=validator) == (None, False)

    # 仅 .bak 存在（用户已删除主文件重置）：不得复活旧数据
    _write_json(bak, {"cards": [{"id": "old"}]})
    assert asset_io.read_json_with_bak(p, validator=validator) == (None, False)

    # 主文件 JSON 损坏 + 有效 .bak → 自动回退
    p.write_text("{broken", encoding="utf-8")
    data, recovered = asset_io.read_json_with_bak(p, validator=validator)
    assert recovered is True
    assert data == {"cards": [{"id": "old"}]}

    # 主文件是合法 JSON 但结构不通过 validator + 有效 .bak → 自动回退
    _write_json(p, {})
    data, recovered = asset_io.read_json_with_bak(p, validator=validator)
    assert recovered is True
    assert data == {"cards": [{"id": "old"}]}

    # 主/备都损坏 → 返回 (None, False)
    bak.write_text("{also broken", encoding="utf-8")
    assert asset_io.read_json_with_bak(p, validator=validator) == (None, False)


def test_asset_history_stacks_are_isolated_between_lexicon_and_style(tmp_path: Path):
    from core import lexicon_history, translation_style_history

    shared = tmp_path / "shared.json"
    lexicon_history.clear(shared)
    translation_style_history.clear(shared)

    for i in range(lexicon_history.MAX_STEPS + 5):
        lexicon_history.push(shared, {"step": i}, f"lex-{i}")
    translation_style_history.push(shared, {"step": 999}, "style-0")

    assert lexicon_history.state(shared)["undo_label"] == f"lex-{lexicon_history.MAX_STEPS + 4}"
    assert translation_style_history.state(shared)["undo_label"] == "style-0"

    # 风格栈清空不影响词库栈
    translation_style_history.clear(shared)
    assert translation_style_history.state(shared)["can_undo"] is False
    assert lexicon_history.state(shared)["can_undo"] is True

    # 步数上限校验
    popped = 0
    while lexicon_history.undo(shared, {"step": -1}) is not None:
        popped += 1
    assert popped == lexicon_history.MAX_STEPS
    assert lexicon_history.state(shared)["can_redo"] is True
    lexicon_history.clear(shared)
