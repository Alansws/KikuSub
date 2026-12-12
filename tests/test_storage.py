"""存储盘点与分类清理（问题四 C5，2026-12-12）。

守五件事：

1. 7 类白名单：`outputs/eval` / `monitor/` / `chapters/` / `covers/` **永远不进清单**
   （用户资产与不可重建的记录，不是缓存）；
2. `audio_cache.prune()` 必须接受 `cache_dir`：裸调会打到模块全局 `CACHE_DIR`
   （开发者本机真实的 3.4 GB），跑测试就会误删真实数据；
3. 清理只删白名单目录里的文件，`.part` 临时文件与活动日志一概不动；
4. 路由在有相关任务运行时返回 **409**（不静默删正在被读/写的文件）；
5. 未知分类返回 422，不是 500。
"""

from __future__ import annotations

from pathlib import Path

import pytest

from core import audio_cache, storage


def _write(path: Path, size: int = 1024) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(b"0" * size)
    return path


@pytest.fixture()
def out(tmp_path: Path) -> Path:
    root = tmp_path / "outputs"
    root.mkdir()
    return root


# ---------------------------------------------------------------- 盘点


def test_usage_covers_seven_categories(out: Path):
    payload = storage.storage_usage(out)
    keys = [cat["key"] for cat in payload["categories"]]
    assert keys == list(storage.CATEGORY_KEYS)
    assert payload["total"] == 0


def test_usage_counts_bytes_and_files(out: Path):
    _write(out / ".cache" / "audio" / "a.wav", 2048)
    _write(out / "web_proxies" / "EP01_1_preview.mp4", 4096)
    _write(out / "preview_cache" / "frame.png", 512)
    _write(out / "thumbnails" / "a.jpg", 256)
    _write(out / "tts_cache" / "x.wav", 128)
    _write(out / "diagnostics" / "kikusub-diag-20260101-000000.zip", 1024)
    _write(out / "logs" / "kikusub.log.1", 64)

    by_key = {cat["key"]: cat for cat in storage.storage_usage(out)["categories"]}
    assert by_key["audio_cache"]["bytes"] == 2048
    assert by_key["audio_cache"]["files"] == 1
    assert by_key["proxies"]["bytes"] == 4096
    assert by_key["preview_cache"]["bytes"] == 512
    assert by_key["thumbnails"]["bytes"] == 256
    assert by_key["tts_cache"]["bytes"] == 128
    assert by_key["diagnostics"]["bytes"] == 1024
    assert by_key["logs"]["bytes"] == 64
    assert storage.storage_usage(out)["total"] == 2048 + 4096 + 512 + 256 + 128 + 1024 + 64


def test_user_assets_never_enter_the_list(out: Path):
    """eval / monitor / chapters / covers 是用户资产，绝不能出现在可清理清单里。"""
    for rel in ["eval/x.mp4", "monitor/ep.monitor.json", "chapters/ep.json", "covers/ep.jpg"]:
        _write(out / rel)
    keys = [cat["key"] for cat in storage.storage_usage(out)["categories"]]
    assert keys == list(storage.CATEGORY_KEYS)
    paths = [cat["path"] for cat in storage.storage_usage(out)["categories"]]
    for rel in ["eval", "monitor", "chapters", "covers"]:
        assert not any(rel in path for path in paths), f"{rel} 不该进清单"


def test_audio_cache_usage_skips_part_files(out: Path):
    _write(out / ".cache" / "audio" / "a.wav", 1024)
    _write(out / ".cache" / "audio" / "b.wav.part", 8192)
    by_key = {cat["key"]: cat for cat in storage.storage_usage(out)["categories"]}
    assert by_key["audio_cache"]["bytes"] == 1024, "正在写的 .part 不能算进去"


# ---------------------------------------------------------------- 清理


def test_prune_audio_cache_only_touches_given_dir(out: Path, monkeypatch, tmp_path):
    """`cache_dir` 必须生效：否则会打到开发者真实的 CACHE_DIR。"""
    decoy = tmp_path / "real_cache"
    _write(decoy / "keepme.wav", 4096)
    monkeypatch.setattr(audio_cache, "CACHE_DIR", decoy)

    _write(out / ".cache" / "audio" / "target.wav", 2048)
    result = storage.prune_category(out, "audio_cache")

    assert result["removed"] == 1
    assert result["freed"] == 2048
    assert not (out / ".cache" / "audio" / "target.wav").exists()
    assert (decoy / "keepme.wav").exists(), "真实缓存目录一个字节都不许动"


def test_prune_audio_cache_keeps_part_files(out: Path):
    _write(out / ".cache" / "audio" / "a.wav", 1024)
    _write(out / ".cache" / "audio" / "b.wav.part", 1024)
    storage.prune_category(out, "audio_cache")
    assert not (out / ".cache" / "audio" / "a.wav").exists()
    assert (out / ".cache" / "audio" / "b.wav.part").exists()


def test_prune_proxies_keeps_part_mp4(out: Path):
    _write(out / "web_proxies" / "done.mp4", 1024)
    _write(out / "web_proxies" / "running.part.mp4", 1024)
    result = storage.prune_category(out, "proxies")
    assert result["removed"] == 1
    assert not (out / "web_proxies" / "done.mp4").exists()
    assert (out / "web_proxies" / "running.part.mp4").exists(), "正在压制的半成品不能删"


def test_prune_preview_thumbnails_tts(out: Path):
    _write(out / "preview_cache" / "a.png", 10)
    _write(out / "thumbnails" / "a.jpg", 10)
    _write(out / "tts_cache" / "a.wav", 10)
    for key, rel in [
        ("preview_cache", "preview_cache/a.png"),
        ("thumbnails", "thumbnails/a.jpg"),
        ("tts_cache", "tts_cache/a.wav"),
    ]:
        assert storage.prune_category(out, key)["removed"] == 1
        assert not (out / rel).exists()


def test_prune_logs_never_deletes_active_log(out: Path):
    """活动日志被 handler 持有：删掉它 = 后续写入落到已删除的 inode。"""
    _write(out / "logs" / "kikusub.log", 4096)
    _write(out / "logs" / "main.log", 4096)
    _write(out / "logs" / "kikusub.log.1", 1024)
    storage.prune_category(out, "logs")
    assert (out / "logs" / "kikusub.log").exists()
    assert (out / "logs" / "main.log").exists()
    assert not (out / "logs" / "kikusub.log.1").exists()


def test_prune_diagnostics_removes_all_bundles(out: Path):
    name = "kikusub-diag-20260101-000000.zip"
    _write(out / "diagnostics" / name, 1024)
    result = storage.prune_category(out, "diagnostics")
    assert result["removed"] == 1
    assert result["freed"] == 1024
    assert not (out / "diagnostics" / name).exists()


def test_prune_regenerable_skips_diagnostics_and_logs(out: Path):
    _write(out / ".cache" / "audio" / "a.wav", 10)
    _write(out / "web_proxies" / "a.mp4", 10)
    _write(out / "diagnostics" / "kikusub-diag-20260101-000000.zip", 10)
    _write(out / "logs" / "kikusub.log.1", 10)
    result = storage.prune_regenerable(out)
    assert set(result["keys"]) >= {"audio_cache", "proxies"}
    assert (out / "diagnostics" / "kikusub-diag-20260101-000000.zip").exists()
    assert (out / "logs" / "kikusub.log.1").exists()


def test_unknown_key_is_rejected(out: Path):
    with pytest.raises(ValueError):
        storage.prune_category(out, "eval")
    with pytest.raises(ValueError):
        storage.prune_category(out, "../etc")


# ---------------------------------------------------------------- 路由


def _client(tmp_path: Path):
    from fastapi.testclient import TestClient

    from server.app import create_app
    from server.config import ServerConfig

    app = create_app(ServerConfig(token="storage-api", output_dir=tmp_path / "outputs"))
    return TestClient(app), {"Authorization": "Bearer storage-api"}


def test_api_usage(tmp_path: Path):
    out = tmp_path / "outputs"
    _write(out / ".cache" / "audio" / "a.wav", 2048)
    client, auth = _client(tmp_path)
    payload = client.get("/api/storage/usage", headers=auth).json()
    assert payload["total"] == 2048
    assert payload["output_dir"].endswith("outputs")
    assert isinstance(payload["disk_free"], int)


def test_api_prune_rejects_unknown_key(tmp_path: Path):
    client, auth = _client(tmp_path)
    resp = client.post("/api/storage/prune", headers=auth, json={"key": "eval"})
    assert resp.status_code == 422


def test_api_prune_returns_409_while_transcribing(tmp_path: Path):
    """转写正在读 `.cache/audio`：这时删文件会让任务失败在半路。"""
    client, auth = _client(tmp_path)
    app = client.app
    app.state.jobs.running_kinds = lambda: {"transcribe"}  # type: ignore[attr-defined]
    resp = client.post("/api/storage/prune", headers=auth, json={"key": "audio_cache"})
    assert resp.status_code == 409
    assert "转写" in resp.json()["message"]


def test_api_prune_returns_409_while_proxy_job_runs(tmp_path: Path):
    client, auth = _client(tmp_path)
    client.app.state.jobs.running_kinds = lambda: {"proxy"}  # type: ignore[attr-defined]
    resp = client.post("/api/storage/prune", headers=auth, json={"key": "proxies"})
    assert resp.status_code == 409


def test_api_prune_ok_and_reports_freed(tmp_path: Path):
    out = tmp_path / "outputs"
    _write(out / "web_proxies" / "a.mp4", 4096)
    client, auth = _client(tmp_path)
    resp = client.post("/api/storage/prune", headers=auth, json={"key": "proxies"})
    assert resp.status_code == 200, resp.text
    body = resp.json()
    assert body["removed"] == 1
    assert body["freed"] == 4096
    assert body["usage"]["total"] == 0


def test_prune_grace_zero_is_respected(tmp_path: Path):
    """刚写进去的文件在 grace 内不会被删；显式 grace_s=0 时必须删掉。"""
    cache = tmp_path / "cache"
    target = _write(cache / "fresh.wav", 1024)
    assert audio_cache.prune(0, cache_dir=cache) == (0, 0), "默认 600s 宽限内不删"
    removed, freed = audio_cache.prune(0, cache_dir=cache, grace_s=0)
    assert (removed, freed) == (1, 1024)
    assert not target.exists()
