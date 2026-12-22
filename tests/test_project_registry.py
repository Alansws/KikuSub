"""core/project_registry.py 单元测试。"""

from __future__ import annotations

import json
import unicodedata
from pathlib import Path

import pytest

from core.project_registry import (
    ProjectRegistry,
    compute_quick_fingerprint,
    normalize_media_path,
)


def test_nfc_nfd_paths_resolve_to_same_project_id(tmp_path: Path) -> None:
    media_dir = tmp_path / "media"
    media_dir.mkdir()
    nfc_name = unicodedata.normalize("NFC", "テストが.wav")
    nfd_name = unicodedata.normalize("NFD", "テストが.wav")
    media_file = media_dir / nfc_name
    media_file.write_bytes(b"RIFF" + b"\x00" * 1024)

    reg = ProjectRegistry(tmp_path / "out")
    e1 = reg.resolve_or_create(media_dir / nfc_name)
    e2 = reg.resolve_or_create(media_dir / nfd_name)

    assert e1.project_id.startswith("prj_")
    assert len(e1.project_id) == 16
    assert e1.project_id == e2.project_id
    assert normalize_media_path(media_dir / nfd_name) == e1.media_path_norm


def test_relink_keeps_project_id_and_updates_meta(tmp_path: Path) -> None:
    media_a = tmp_path / "a.mp4"
    media_b = tmp_path / "renamed" / "b.mp4"
    media_b.parent.mkdir()
    payload = b"video-bytes-" * 200
    media_a.write_bytes(payload)
    media_b.write_bytes(payload)

    reg = ProjectRegistry(tmp_path / "out")
    entry = reg.resolve_or_create(media_a)
    pid = entry.project_id

    updated = reg.relink(pid, media_b)
    assert updated is not None
    assert updated.project_id == pid
    assert updated.media_name == "b.mp4"
    assert updated.quick_fingerprint == entry.quick_fingerprint

    reg2 = ProjectRegistry(tmp_path / "out")
    assert reg2.find_by_media_path(media_b).project_id == pid
    assert reg2.find_by_media_path(media_a) is None


def test_index_corrupted_falls_back_to_bak(tmp_path: Path) -> None:
    m1 = tmp_path / "1.wav"
    m2 = tmp_path / "2.wav"
    m1.write_bytes(b"1111")
    m2.write_bytes(b"2222")

    out = tmp_path / "out"
    reg = ProjectRegistry(out)
    e1 = reg.resolve_or_create(m1)
    reg.resolve_or_create(m2)  # 触发第一次 .bak 生成（含 e1）

    reg.index_path.write_text("{broken json", encoding="utf-8")
    reg_reloaded = ProjectRegistry(out)
    entries = reg_reloaded.list_entries()
    assert any(e.project_id == e1.project_id for e in entries)


def test_update_meta_rejects_subtitle_fields(tmp_path: Path) -> None:
    m = tmp_path / "a.wav"
    m.write_bytes(b"abc")
    reg = ProjectRegistry(tmp_path / "out")
    entry = reg.resolve_or_create(m)

    with pytest.raises(ValueError):
        reg.update_meta(entry.project_id, cues=[{"text": "hi"}])

    reg.update_meta(
        entry.project_id,
        cue_count=42,
        translation_langs=["zh-Hans"],
        chapter_count=3,
    )
    loaded = ProjectRegistry(tmp_path / "out").get(entry.project_id)
    assert loaded is not None
    assert loaded.cue_count == 42
    assert loaded.translation_langs == ["zh-Hans"]
    assert loaded.chapter_count == 3


def test_quick_fingerprint_and_remove(tmp_path: Path) -> None:
    m = tmp_path / "big.bin"
    m.write_bytes(b"A" * 100_000 + b"B" * 100_000)
    size, fp = compute_quick_fingerprint(m)
    assert size == 200_000
    assert len(fp) == 16

    reg = ProjectRegistry(tmp_path / "out")
    entry = reg.resolve_or_create(m)
    assert len(reg.find_by_fingerprint(fp, file_size=size)) == 1
    assert reg.remove(entry.project_id) is True
    assert reg.get(entry.project_id) is None
    meta = json.loads(reg.project_meta_path(entry.project_id).read_text(encoding="utf-8"))
    assert meta["project_id"] == entry.project_id
