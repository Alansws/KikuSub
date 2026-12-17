"""受管媒体资源库与导入策略测试。"""

from __future__ import annotations

from pathlib import Path

import pytest

from core import media_library, settings as settings_store

pytestmark = pytest.mark.regression


def test_library_dir_resolves_default_and_custom(tmp_path: Path) -> None:
    out = tmp_path / "outputs"
    assert media_library.library_dir(out) == (out / "library").resolve()
    custom = tmp_path / "custom_lib"
    assert media_library.library_dir(out, str(custom)) == custom.resolve()


def test_copy_to_library_idempotent_and_survives_source_delete(tmp_path: Path) -> None:
    out = tmp_path / "outputs"
    lib = media_library.library_dir(out)
    src = tmp_path / "downloads" / "movie.mp4"
    src.parent.mkdir(parents=True)
    src.write_bytes(b"movie-payload-12345")

    copied = media_library.copy_to_library(src, lib)
    assert media_library.is_managed_media(copied, lib) is True
    assert copied.read_bytes() == b"movie-payload-12345"

    # 幂等去重：再次拷贝返回同一路径
    copied_again = media_library.copy_to_library(src, lib)
    assert copied_again == copied

    # 删除原文件后库内副本仍然完整可读
    src.unlink()
    assert copied.is_file()
    assert copied.read_bytes() == b"movie-payload-12345"

    stats = media_library.library_stats(lib)
    assert stats["files"] == 1
    assert stats["bytes"] == len(b"movie-payload-12345")


def test_copy_to_library_same_filename_different_dirs_do_not_clobber(tmp_path: Path) -> None:
    lib = tmp_path / "outputs" / "library"
    src_a = tmp_path / "dir_a" / "01.mp4"
    src_b = tmp_path / "dir_b" / "01.mp4"
    src_a.parent.mkdir()
    src_b.parent.mkdir()
    src_a.write_bytes(b"content-A")
    src_b.write_bytes(b"content-B-longer")

    dst_a = media_library.copy_to_library(src_a, lib)
    dst_b = media_library.copy_to_library(src_b, lib)
    assert dst_a != dst_b
    assert dst_a.read_bytes() == b"content-A"
    assert dst_b.read_bytes() == b"content-B-longer"


def test_settings_normalizes_invalid_media_import_mode(tmp_path: Path) -> None:
    cfg = tmp_path / "settings.json"
    saved = settings_store.save_settings({"media_import_mode": "invalid_value"}, path=cfg)
    assert saved["media_import_mode"] == "leave"

    saved_copy = settings_store.save_settings({"media_import_mode": "copy"}, path=cfg)
    assert saved_copy["media_import_mode"] == "copy"

    saved_ask = settings_store.save_settings({"media_import_mode": "ask"}, path=cfg)
    assert saved_ask["media_import_mode"] == "ask"


def _client(tmp_path: Path):
    from fastapi.testclient import TestClient

    from server.app import create_app
    from server.config import ServerConfig

    app = create_app(ServerConfig(token="media-lib-test", output_dir=tmp_path / "outputs"))
    return TestClient(app), {"Authorization": "Bearer media-lib-test"}


def test_api_import_copy_survives_source_delete(tmp_path: Path) -> None:
    src = tmp_path / "downloads" / "sample.mp3"
    src.parent.mkdir(parents=True)
    src.write_bytes(b"ID3" + b"\x00" * 256)

    client, auth = _client(tmp_path)
    resp = client.post(
        "/api/media",
        headers=auth,
        json={"path": str(src), "import_mode": "copy"},
    )
    assert resp.status_code == 200, resp.text
    data = resp.json()
    assert data["managed"] is True
    assert data["source_path"] == str(src)
    lib_path = Path(data["path"])
    assert lib_path.is_file()
    assert lib_path != src.resolve()

    # 删除原文件后重新打开库内路径依然正常
    src.unlink()
    resp2 = client.post("/api/media", headers=auth, json={"path": str(lib_path)})
    assert resp2.status_code == 200, resp2.text
    assert resp2.json()["managed"] is True


def test_api_consolidate_migrates_workspace_and_sidecars(tmp_path: Path) -> None:
    import json
    from core.chapters import ChapterMark, save_marks, load_marks
    from core.review_flags import store_path as flags_store_path
    from core.workspace_snapshot import build_snapshot, load_workspace, save_workspace, workspace_path
    from server.sessions import media_cache_key

    out = tmp_path / "outputs"
    src = tmp_path / "external" / "ep01.mp3"
    src.parent.mkdir(parents=True)
    src.write_bytes(b"ID3" + b"\x00" * 256)

    # 造出旧工程的 workspace 快照、章节与 flags 边车
    old_key = media_cache_key(src)
    ws = build_snapshot(
        cues=[{"start": 0.0, "end": 1.0, "text": "こんにちは"}],
        translations={"zh-Hans": {"lang": "zh-Hans", "texts": ["你好"], "base": ["こんにちは"]}},
        media_path=str(src),
        media_key=old_key,
    )
    save_workspace(workspace_path(out, src, old_key), ws)
    save_marks(out, src, [ChapterMark(id="c1", start=0.0, title="开场")])
    fl = flags_store_path(out, src)
    fl.parent.mkdir(parents=True, exist_ok=True)
    fl.write_text(json.dumps({"media_path": str(src), "uncertain": ["u1"]}), encoding="utf-8")

    client, auth = _client(tmp_path)
    resp = client.post("/api/media/consolidate", headers=auth, json={"path": str(src)})
    assert resp.status_code == 200, resp.text
    body = resp.json()
    assert body["managed"] is True
    new_p = Path(body["new_path"])
    assert new_p.is_file()

    # 新路径下的快照、章节、flags 全部保留
    new_key = media_cache_key(new_p)
    restored_ws = load_workspace(workspace_path(out, new_p, new_key))
    assert restored_ws is not None
    assert len(restored_ws["cues"]) == 1
    assert "zh-Hans" in restored_ws["translations"]
    assert len(load_marks(out, new_p)) == 1
    assert flags_store_path(out, new_p).is_file()

    # recent-status 返回 managed 标记
    st = client.post("/api/media/recent-status", headers=auth, json={"paths": [str(new_p)]})
    assert st.status_code == 200
    assert st.json()["items"][str(new_p)]["managed"] is True


def test_copy_to_library_same_size_updated_mtime_recopies(tmp_path: Path) -> None:
    import os

    lib = tmp_path / "outputs" / "library"
    src = tmp_path / "downloads" / "ep01.mp4"
    src.parent.mkdir(parents=True)
    src.write_bytes(b"payload-version-1")

    first = media_library.copy_to_library(src, lib)
    assert first.read_bytes() == b"payload-version-1"
    old_st = src.stat()

    # 原地覆写等字节数新内容，并确保 mtime 推进超过 1ms 容差
    src.write_bytes(b"payload-version-2")
    os.utime(src, ns=(old_st.st_atime_ns, old_st.st_mtime_ns + 2_000_000_000))

    second = media_library.copy_to_library(src, lib)
    assert second == first
    assert second.read_bytes() == b"payload-version-2"


def test_copy_to_library_concurrent_same_source_no_part_leftover(tmp_path: Path) -> None:
    from concurrent.futures import ThreadPoolExecutor

    lib = tmp_path / "outputs" / "library"
    src = tmp_path / "downloads" / "concurrent.mp4"
    src.parent.mkdir(parents=True)
    payload = b"concurrent-media-bytes-" * 4096
    src.write_bytes(payload)

    with ThreadPoolExecutor(max_workers=2) as pool:
        f1 = pool.submit(media_library.copy_to_library, src, lib)
        f2 = pool.submit(media_library.copy_to_library, src, lib)
        p1 = f1.result(timeout=30)
        p2 = f2.result(timeout=30)

    assert p1 == p2
    assert p1.is_file()
    assert p1.read_bytes() == payload
    assert list(lib.glob("*.part")) == []
