"""Step 1.3 单元测试：按需懒迁移、读回校验、归档备份与 storage 片段覆盖判定。"""

from __future__ import annotations

import json
from pathlib import Path

from core import project_migration, proxy, sidecar, storage
from core.project_registry import ProjectRegistry


def test_migration_all_domains_and_idempotency(tmp_path: Path) -> None:
    out = tmp_path / "outputs"
    out.mkdir()
    media = tmp_path / "ep01" / "TRACK1.wav"
    media.parent.mkdir()
    media.write_bytes(b"audio-payload-123")
    cover = tmp_path / "ep01" / "cover.jpg"
    cover.write_bytes(b"jpg-bytes")

    key = sidecar.media_identity(media)
    stem = "TRACK1"

    # 构造全部旧散落文件
    (out / f"{stem}.{key}.workspace.json").write_text(
        json.dumps({"cues": [{"text": "hello"}]}), encoding="utf-8"
    )
    (out / f"{stem}.{key}.history.json").write_text(
        json.dumps({"items": [], "next_seq": 1}), encoding="utf-8"
    )
    (out / f"{stem}.{key}.milestones.json").write_text(
        json.dumps({"items": []}), encoding="utf-8"
    )
    (out / f"{stem}.{key}.autosave_draft.alt.json").write_text(
        json.dumps({"engine": "qwen"}), encoding="utf-8"
    )
    (out / f"{stem}.qa.json").write_text(
        json.dumps({"items": [{"id": "q1"}], "media_identity": key, "media": "TRACK1.wav"}),
        encoding="utf-8",
    )
    (out / f"{stem}.missed.json").write_text(
        json.dumps({"spans": [{"start": 1.0, "end": 2.0}]}), encoding="utf-8"
    )
    for subdir, fname, body in [
        ("chapters", f"{stem}.{key}.chapters.json", {"marks": []}),
        ("bookmarks", f"{stem}.{key}.bookmark.json", {"time": 12.0}),
        ("bookmarks", f"{stem}.{key}.uncertain.json", {"flags": []}),
        ("handoff", f"{stem}.{key}.handoff.json", {"items": []}),
        ("modes", f"{stem}.{key}.mode.json", {"mode": "sensitive"}),
        ("reports", f"{stem}.{key}.report.json", {"version": 2, "media_identity": key}),
        ("glossary", f"{stem}.{key}.glossary.json", {"version": 2, "entities": []}),
    ]:
        p = out / subdir / fname
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(json.dumps(body), encoding="utf-8")

    proxy.write_monitor_source(media, cover, out)

    # 4 类旧提案
    (out / f"{stem}.ai-polish.json").write_text(json.dumps({"ops": []}), encoding="utf-8")
    (out / f"{stem}.zh-Hans.ai-translate.json").write_text(json.dumps({"ops": []}), encoding="utf-8")
    (out / f"{stem}.ai-structure.json").write_text(json.dumps({"ops": []}), encoding="utf-8")
    (out / f"{stem}.ai-reshape.json").write_text(json.dumps({"ops": []}), encoding="utf-8")

    reg = ProjectRegistry(out)
    entry = reg.resolve_or_create(media)
    res = project_migration.migrate_legacy_project_if_needed(out, media, entry.project_id, reg)

    assert res["migrated"] is True
    pdir = reg.project_dir(entry.project_id)
    for expected in [
        "workspace.json",
        "history.json",
        "milestones.json",
        "alt.json",
        "qa.json",
        "missed.json",
        "chapters.json",
        "bookmark.json",
        "uncertain.json",
        "handoff.json",
        "mode.json",
        "report.json",
        "glossary.json",
        "monitor.json",
        "proposals/polish.json",
        "proposals/zh-Hans.translate.json",
        "proposals/structure.json",
        "proposals/reshape.json",
    ]:
        assert (pdir / expected).is_file(), f"missing {expected}"

    # 独占旧文件已移入 _legacy_migrated_backup/<project_id>/
    assert not (out / f"{stem}.{key}.workspace.json").exists()
    assert not (out / f"{stem}.qa.json").exists()
    assert (out / "_legacy_migrated_backup" / entry.project_id / f"{stem}.{key}.workspace.json").is_file()
    assert (out / "_legacy_migrated_backup" / entry.project_id / f"{stem}.qa.json").is_file()

    # 共享 stem 提案与 missed.json 仅复制、未移走原文件
    assert (out / f"{stem}.ai-polish.json").is_file()
    assert (out / f"{stem}.missed.json").is_file()

    # 二次调用幂等
    res2 = project_migration.migrate_legacy_project_if_needed(out, media, entry.project_id, reg)
    assert res2["migrated"] is False


def test_qa_wrong_media_identity_not_migrated_and_corrupt_kept_in_place(tmp_path: Path) -> None:
    out = tmp_path / "outputs"
    out.mkdir()
    media = tmp_path / "ep02" / "TRACK1.wav"
    media.parent.mkdir()
    media.write_bytes(b"ep02-audio")
    key = sidecar.media_identity(media)

    # 错误归属的 qa.json 不迁也不删
    qa_file = out / "TRACK1.qa.json"
    qa_file.write_text(
        json.dumps({"items": [{"id": "other"}], "media_identity": "other_hash"}),
        encoding="utf-8",
    )
    # 损坏的 bookmark.json 校验失败，原地保留不移走
    bm_file = out / "bookmarks" / f"TRACK1.{key}.bookmark.json"
    bm_file.parent.mkdir(parents=True, exist_ok=True)
    bm_file.write_text("{broken json", encoding="utf-8")

    reg = ProjectRegistry(out)
    entry = reg.resolve_or_create(media)
    project_migration.migrate_legacy_project_if_needed(out, media, entry.project_id, reg)

    pdir = reg.project_dir(entry.project_id)
    assert not (pdir / "qa.json").exists()
    assert qa_file.is_file()
    assert bm_file.is_file()


def test_storage_superseded_fragment_checks_project_registry(tmp_path: Path) -> None:
    out = tmp_path / "outputs"
    out.mkdir()
    media = tmp_path / "movie.mp4"
    media.write_bytes(b"video")
    frag = out / "movie_00m00s-00m30s.srt"
    frag.write_text("1\n00:00:00,000 --> 00:00:01,000\nhi\n", encoding="utf-8")

    assert storage._is_superseded_fragment(out, frag) is False

    reg = ProjectRegistry(out)
    entry = reg.resolve_or_create(media)
    reg.update_meta(entry.project_id, cue_count=5)
    assert storage._is_superseded_fragment(out, frag) is True
