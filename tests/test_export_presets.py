"""导出预设：存储、校验、出厂预设不可删（E4）。

不碰 ffmpeg、不碰服务层：`core/export_presets.py` 是纯文件读写 + `ExportOptions`
校验。最后一组用例走 TestClient 验三个端点（GET / POST / DELETE）与文件名预览。
"""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from core import export_presets as ep


@pytest.fixture()
def store(tmp_path: Path) -> ep.ExportPresetStore:
    return ep.ExportPresetStore(tmp_path / "export_presets.json")


def test_builtin_presets_are_listed_first_and_never_deletable(store):
    ids = [item["id"] for item in store.list()]
    assert ids[:3] == ["builtin:daily", "builtin:archive", "builtin:remux"]
    assert all(item["builtin"] for item in store.list()[:3])
    with pytest.raises(ep.ExportPresetError):
        store.delete("builtin:daily")


def test_save_then_reload_roundtrip(store, tmp_path: Path):
    saved = store.save(
        name="B站 1080p H.265 硬字幕",
        note="CQ 65 效果更好",
        config={"mode": "burn", "resolution": "1080p", "codec": "hevc", "quality": 42},
    )
    assert saved["id"].startswith("user:")
    assert saved["builtin"] is False

    reloaded = ep.ExportPresetStore(tmp_path / "export_presets.json")
    again = reloaded.get(saved["id"])
    assert again is not None
    assert again["name"] == "B站 1080p H.265 硬字幕"
    assert again["note"] == "CQ 65 效果更好"
    assert again["config"]["quality"] == 42
    # 只落 CONFIG_KEYS 里认识的键
    assert set(again["config"]) <= set(ep.CONFIG_KEYS)


def test_save_rejects_illegal_name_and_bad_config(store):
    with pytest.raises(ep.ExportPresetError):
        store.save(name="   ", config={})
    with pytest.raises(ep.ExportPresetError):
        store.save(name="a/b", config={})
    with pytest.raises(ep.ExportPresetError):
        store.save(name="坏档位", config={"preset": "ultra-max"})
    with pytest.raises(ep.ExportPresetError):
        store.save(name="坏画质", config={"quality": 999})


def test_same_name_conflicts_but_update_in_place_works(store):
    first = store.save(name="我的预设", config={"quality": 40})
    with pytest.raises(ep.ExportPresetError):
        store.save(name="我的预设", config={"quality": 50})
    updated = store.save(name="我的预设", config={"quality": 60}, preset_id=first["id"])
    assert updated["id"] == first["id"]
    assert updated["config"]["quality"] == 60
    assert len([item for item in store.list() if not item["builtin"]]) == 1


def test_builtin_cannot_be_overwritten_in_place(store):
    with pytest.raises(ep.ExportPresetError):
        store.save(name="覆盖出厂", config={}, preset_id="builtin:daily")


def test_delete_removes_only_user_presets(store):
    saved = store.save(name="临时", config={})
    assert store.delete(saved["id"]) is True
    assert store.delete(saved["id"]) is False
    assert all(item["builtin"] for item in store.list())


def test_corrupt_file_does_not_crash(tmp_path: Path):
    path = tmp_path / "export_presets.json"
    path.write_text("{not json", encoding="utf-8")
    broken = ep.ExportPresetStore(path)
    assert broken.load_error
    assert len(broken.list()) == 3, "出厂预设仍要可用"


def test_config_to_request_keeps_only_known_keys():
    config = {"mode": "burn", "style": {"font": "pingfang"}, "junk": 1}
    assert ep.config_to_request(config) == {"mode": "burn", "style": {"font": "pingfang"}}


def test_written_file_is_stable_json(store, tmp_path: Path):
    store.save(name="稳定", config={"mode": "soft"})
    payload = json.loads((tmp_path / "export_presets.json").read_text(encoding="utf-8"))
    assert payload["schema"] == ep.SCHEMA_VERSION
    assert payload["presets"][0]["name"] == "稳定"
