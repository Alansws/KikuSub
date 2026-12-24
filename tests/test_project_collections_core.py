from __future__ import annotations

import json
import unicodedata
from pathlib import Path

from core import glossary as glossary_store
from core import translation_style as style_store
from core.project_collections import CollectionRegistry
from core.project_registry import ProjectRegistry


def test_collection_crud_and_single_ownership(tmp_path: Path) -> None:
    out_dir = tmp_path / "outputs"
    reg = CollectionRegistry(out_dir)

    col1 = reg.create(
        "作品A",
        root_dir=tmp_path / "作品A",
        project_ids=["prj_1", "prj_2", "prj_1"],
        style_profile_id="pf_a",
        notes="声优：某",
    )
    assert col1.collection_id.startswith("col_")
    assert col1.project_ids == ["prj_1", "prj_2"]
    assert col1.style_profile_id == "pf_a"
    assert col1.notes == "声优：某"
    assert unicodedata.is_normalized("NFC", col1.root_dir)

    # 单一归属迁移：把 prj_2 放入 col2，自动从 col1 移出
    col2 = reg.create("作品B", project_ids=["prj_2", "prj_3"])
    assert reg.get(col1.collection_id).project_ids == ["prj_1"]
    assert reg.get(col2.collection_id).project_ids == ["prj_2", "prj_3"]
    assert reg.find_by_project("prj_2").collection_id == col2.collection_id

    # add_projects 幂等与迁移
    reg.add_projects(col1.collection_id, ["prj_3", "prj_4", "prj_1"])
    assert reg.get(col1.collection_id).project_ids == ["prj_1", "prj_3", "prj_4"]
    assert reg.get(col2.collection_id).project_ids == ["prj_2"]

    # update 改名、重排、清 style_profile_id
    reg.update(
        col1.collection_id,
        name="作品A-改",
        style_profile_id="",
        project_ids=["prj_4", "prj_1"],
    )
    updated = reg.get(col1.collection_id)
    assert updated.name == "作品A-改"
    assert updated.style_profile_id == ""
    assert updated.project_ids == ["prj_4", "prj_1"]

    # remove_project 幂等
    assert reg.remove_project("prj_4") is True
    assert reg.remove_project("prj_4") is False
    assert reg.get(col1.collection_id).project_ids == ["prj_1"]

    # 解散不删外部文件
    removed = reg.remove(col1.collection_id)
    assert removed is not None
    assert reg.get(col1.collection_id) is None


def test_collection_bak_recovery(tmp_path: Path) -> None:
    out_dir = tmp_path / "outputs"
    reg = CollectionRegistry(out_dir)
    c1 = reg.create("第一版", project_ids=["prj_a"])
    reg.update(c1.collection_id, name="第二版")

    # 破坏主文件，验证自动从 .bak 恢复
    reg.index_path.write_text("{corrupt json", encoding="utf-8")
    reg2 = CollectionRegistry(out_dir)
    entries = reg2.list_entries()
    assert len(entries) == 1
    assert entries[0].name == "第一版"


def test_project_registry_collection_id_persistence(tmp_path: Path) -> None:
    out_dir = tmp_path / "outputs"
    media = tmp_path / "a.wav"
    media.write_bytes(b"RIFF0000")

    preg = ProjectRegistry(out_dir)
    entry = preg.resolve_or_create(media)
    assert entry.collection_id == ""

    preg.update_meta(entry.project_id, collection_id="col_1234567890ab")
    meta = json.loads(preg.project_meta_path(entry.project_id).read_text(encoding="utf-8"))
    assert meta["collection_id"] == "col_1234567890ab"
    assert [e.project_id for e in preg.list_by_collection("col_1234567890ab")] == [entry.project_id]

    preg2 = ProjectRegistry(out_dir)
    assert preg2.get(entry.project_id).collection_id == "col_1234567890ab"


def test_collection_glossary_sharing_and_fallback(tmp_path: Path) -> None:
    out_dir = tmp_path / "outputs"
    dir1 = tmp_path / "dir1"
    dir2 = tmp_path / "dir2"
    dir1.mkdir()
    dir2.mkdir()
    m1 = dir1 / "01.wav"
    m2 = dir2 / "02.wav"
    m1.write_bytes(b"1")
    m2.write_bytes(b"2")

    # 旧 series 词表在未写 collection 词表时可无损回退读取
    glossary_store.save_entities(
        out_dir,
        m1,
        [{"kind": "person", "canonical": "ルカ", "target": "露卡"}],
        scope="series",
    )
    fallback = glossary_store.load_entities(
        out_dir, m1, scope="series", collection_id="col_abc"
    )
    assert [e.canonical for e in fallback] == ["ルカ"]

    # 写入 collection 词表后，跨目录成员共享同一份词表
    saved_path = glossary_store.save_entities(
        out_dir,
        m1,
        [{"kind": "person", "canonical": "ミオ", "target": "澪"}],
        scope="series",
        collection_id="col_abc",
    )
    assert saved_path.name == "collection.col_abc.glossary.json"
    saved_doc = json.loads(saved_path.read_text(encoding="utf-8"))
    assert saved_doc["scope"] == "collection"
    assert saved_doc["group"] == "col_abc"

    loaded_m2 = glossary_store.load_entities(
        out_dir, m2, scope="series", collection_id="col_abc"
    )
    assert [e.canonical for e in loaded_m2] == ["ミオ"]

    # scope="media" 仍按单片隔离
    assert glossary_store.load_entities(
        out_dir, m2, scope="media", collection_id="col_abc"
    ) == []


def test_upsert_profile_preserves_inherit_default_and_forbids_mid_ellipsis(tmp_path: Path) -> None:
    style_path = tmp_path / "style.json"
    store = style_store.upsert_profile(
        {"name": "RJ01589730", "inherit_default": True},
        path=style_path,
    )
    created = next(p for p in store["profiles"] if p["name"] == "RJ01589730")
    assert created["inherit_default"] is True

    # 不传 inherit_default 更新名称/描述时保留既有 True
    store2 = style_store.upsert_profile(
        {"id": created["id"], "description": "备注"},
        path=style_path,
    )
    reloaded = next(p for p in store2["profiles"] if p["id"] == created["id"])
    assert reloaded["inherit_default"] is True

    # 默认关闭，打开 default 的 forbid_mid_ellipsis 后，inherit_default=True 的分组也应继承
    style_store.upsert_profile(
        {"id": "default", "forbid_mid_ellipsis": True},
        path=style_path,
    )
    assert style_store.active_profile_forbids_mid_ellipsis(style_path, profile=created["id"]) is True
    assert style_store.active_profile_forbids_mid_ellipsis(style_path, profile="") is False


def test_remove_project_prune_empty(tmp_path: Path) -> None:
    out_dir = tmp_path / "outputs"
    reg = CollectionRegistry(out_dir)

    assert reg.remove_project_prune_empty("") == []

    col_a = reg.create("多轨作品", project_ids=["prj_a1", "prj_a2"])
    col_b = reg.create("单轨作品", project_ids=["prj_b1"])

    assert reg.remove_project_prune_empty("prj_a1") == []
    entry_a = reg.get(col_a.collection_id)
    assert entry_a is not None
    assert entry_a.project_ids == ["prj_a2"]

    assert reg.remove_project_prune_empty("prj_b1") == [col_b.collection_id]
    assert reg.get(col_b.collection_id) is None

    reloaded = CollectionRegistry(out_dir)
    reloaded_a = reloaded.get(col_a.collection_id)
    assert reloaded_a is not None
    assert reloaded_a.project_ids == ["prj_a2"]
    assert reloaded.get(col_b.collection_id) is None
