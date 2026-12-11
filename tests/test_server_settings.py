"""设置 / 引擎配置 / 诊断日志接口。"""

from __future__ import annotations

import time
from pathlib import Path

import pytest

pytest.importorskip("fastapi")

from fastapi.testclient import TestClient  # noqa: E402

from core import engines  # noqa: E402
from server.app import create_app  # noqa: E402
from server.config import ServerConfig  # noqa: E402

TOKEN = "settings-token"
AUTH = {"Authorization": f"Bearer {TOKEN}"}


@pytest.fixture()
def client(tmp_path: Path) -> TestClient:
    config = ServerConfig(
        token=TOKEN,
        output_dir=tmp_path,
        settings_path=tmp_path / "settings.json",
    )
    return TestClient(create_app(config))


def test_settings_lists_engines_and_paths(client: TestClient, tmp_path: Path) -> None:
    data = client.get("/api/settings", headers=AUTH).json()
    assert {e["key"] for e in data["engines"]} == set(engines.KEYS)
    for engine in data["engines"]:
        # 日语两个默认引擎 + 两个可选装中文引擎；中文引擎必须真的声明中文，
        # 否则设置页的语种胶囊会骗人。
        assert engine["languages"], engine["key"]
        if engine["key"] in {"whisper", "qwen"}:
            assert engine["languages"] == ["日语"]
        elif engine["key"] == "parakeet":
            assert "英语" in engine["languages"]
        else:
            assert "中文" in engine["languages"]
        assert engine["approx_bytes"] > 0
        assert "installed" in engine and "enabled" in engine
    assert data["settings"]["enabled_engines"] == list(engines.DEFAULT_ENABLED)
    assert data["paths"]["settings_path"] == str(tmp_path / "settings.json")
    assert data["paths"]["log_dir"].endswith("logs")


def test_settings_exposes_whisperseg_asset_and_rejects_unknown(client: TestClient) -> None:
    data = client.get("/api/settings", headers=AUTH).json()
    assets = {item["key"]: item for item in data["vad_assets"]}
    assert "whisperseg" in assets
    assert "qwen3_aligner" in assets
    asset = assets["whisperseg"]
    assert asset["approx_bytes"] > 100 * 1024 * 1024
    assert isinstance(asset["installed"], bool)
    assert asset["model_dir"].endswith("whisperseg")

    aligner = assets["qwen3_aligner"]
    assert aligner["approx_bytes"] > 1024 * 1024 * 1024
    assert isinstance(aligner["installed"], bool)
    assert aligner["model_dir"].endswith("qwen3-forced-aligner-0.6b")

    resp = client.post("/api/vad/assets/not-a-real-asset/download", headers=AUTH)
    assert resp.status_code == 404


def test_patch_settings_persists_and_reaches_config(client: TestClient, tmp_path: Path) -> None:
    resp = client.patch(
        "/api/settings", headers=AUTH, json={"enabled_engines": ["qwen"]}
    )
    assert resp.status_code == 200, resp.text
    data = resp.json()
    assert data["settings"]["enabled_engines"] == ["qwen"]
    # 自动代理已移除：设置快照里不能再出现这个键（旧客户端多传会被忽略）
    assert "auto_proxy" not in data["settings"]
    assert (tmp_path / "settings.json").exists()

    config = client.get("/api/config", headers=AUTH).json()
    assert config["settings"]["enabled_engines"] == ["qwen"]
    flags = {e["key"]: e["enabled"] for e in config["engines"]}
    assert flags == {key: key == "qwen" for key in engines.KEYS}


def test_legacy_auto_proxy_key_is_dropped(client: TestClient, tmp_path: Path) -> None:
    """旧 settings.json 里残留的 auto_proxy 不影响启动，也不再出现在快照里。"""
    (tmp_path / "settings.json").write_text(
        '{"enabled_engines": ["whisper"], "auto_proxy": false}\n', encoding="utf-8"
    )
    data = client.get("/api/settings", headers=AUTH).json()
    assert data["settings"]["enabled_engines"] == ["whisper"]
    assert "auto_proxy" not in data["settings"]


def test_patch_settings_rejects_unknown_engine(client: TestClient) -> None:
    resp = client.patch(
        "/api/settings", headers=AUTH, json={"enabled_engines": ["whisper", "nope"]}
    )
    assert resp.status_code == 422
    assert "nope" in resp.json()["detail"]


def test_download_unknown_engine_is_404(client: TestClient) -> None:
    assert client.post("/api/engines/nope/download", headers=AUTH).status_code == 404


def test_download_job_installs_model(
    client: TestClient, tmp_path: Path, monkeypatch
) -> None:
    model_dir = tmp_path / "anime-whisper"
    monkeypatch.setenv("ANIME_WHISPER_MODEL", str(model_dir))
    engines._size_cache.clear()

    def fake_ensure(key: str, progress_cb=None, cancel_event=None) -> None:
        progress_cb and progress_cb(0.4, "正在下载模型")
        model_dir.mkdir(parents=True, exist_ok=True)
        (model_dir / "model.safetensors").write_bytes(b"x" * 16)

    monkeypatch.setattr(engines, "ensure_model", fake_ensure)

    created = client.post("/api/engines/whisper/download", headers=AUTH)
    assert created.status_code == 201, created.text
    job_id = created.json()["id"]

    deadline = time.time() + 10
    snapshot: dict = {}
    while time.time() < deadline:
        snapshot = client.get(f"/api/jobs/{job_id}", headers=AUTH).json()
        if snapshot["status"] in {"done", "error"}:
            break
        time.sleep(0.02)

    assert snapshot["status"] == "done", snapshot
    assert snapshot["result"]["installed"] is True
    assert (model_dir / "model.safetensors").exists()

    settings = client.get("/api/settings", headers=AUTH).json()
    whisper = next(e for e in settings["engines"] if e["key"] == "whisper")
    assert whisper["installed"] is True
    assert whisper["size_bytes"] > 0


def test_client_log_and_diagnostics(client: TestClient, tmp_path: Path, caplog) -> None:
    caplog.set_level("INFO", logger="kikusub.renderer")
    resp = client.post(
        "/api/log",
        headers=AUTH,
        json={"level": "error", "event": "uncaught", "message": "boom", "detail": "trace"},
    )
    assert resp.status_code == 200
    assert any("boom" in record.message for record in caplog.records)

    log_dir = tmp_path / "logs"
    log_dir.mkdir(parents=True)
    (log_dir / "kikusub.log").write_text(
        "2026-01-01 INFO ok\n2026-01-01 ERROR 出事了\n", encoding="utf-8"
    )

    data = client.get("/api/diagnostics", headers=AUTH).json()
    assert data["log_exists"] is True
    assert "出事了" in data["log_tail"]
    assert any("出事了" in line for line in data["recent_problems"])

    tail = client.get("/api/diagnostics/log", headers=AUTH, params={"lines": 1}).json()
    assert tail["text"].strip().endswith("出事了")

    config = client.get("/api/config", headers=AUTH).json()
    assert config["device"] in {"mps", "cuda", "cpu", "unknown", "unavailable"}


def test_clean_logs_endpoint_prunes_backups(client: TestClient, tmp_path: Path) -> None:
    import os

    log_dir = tmp_path / "logs"
    log_dir.mkdir(parents=True)
    active = log_dir / "kikusub.log"
    active.write_text("active", encoding="utf-8")
    old = log_dir / "kikusub.log.2"
    old.write_text("old", encoding="utf-8")
    stale = time.time() - 30 * 24 * 3600
    os.utime(old, (stale, stale))

    resp = client.post("/api/diagnostics/log/clean", headers=AUTH)
    assert resp.status_code == 200, resp.text
    payload = resp.json()
    assert payload["removed"] >= 1
    assert not old.exists()
    assert active.exists()


def test_clear_logs_endpoint_removes_recent_backups(client: TestClient, tmp_path: Path) -> None:
    log_dir = tmp_path / "logs"
    log_dir.mkdir(parents=True)
    active = log_dir / "kikusub.log"
    active.write_text("active", encoding="utf-8")
    fresh_backup = log_dir / "kikusub.log.1"
    fresh_backup.write_text("recent backup", encoding="utf-8")

    resp = client.post("/api/diagnostics/log/clear", headers=AUTH)
    assert resp.status_code == 200, resp.text
    payload = resp.json()
    assert payload["removed"] >= 1
    assert payload["freed"] >= len("recent backup")
    assert not fresh_backup.exists()
    assert active.exists()


def test_clear_logs_rotates_active_handler(tmp_path: Path) -> None:
    import logging
    import logging.handlers

    from core.logging_setup import clear_logs, setup_logging

    log_dir = tmp_path / "logs"
    setup_logging(log_dir, force=True, level=logging.INFO)
    logging.getLogger("kikusub.test-clear").info("before clear")
    active = log_dir / "kikusub.log"
    assert active.stat().st_size > 0

    result = clear_logs(log_dir)
    assert result["rotated"] >= 1
    assert active.stat().st_size == 0
    assert not list(log_dir.glob("kikusub.log.*"))

    # 清空后还能继续写，handler 的流没有被破坏
    logging.getLogger("kikusub.test-clear").info("after clear")
    assert "after clear" in active.read_text(encoding="utf-8")
    for handler in list(logging.getLogger().handlers):
        if getattr(handler, "_kikusub_handler", False):
            logging.getLogger().removeHandler(handler)
            try:
                handler.close()
            except Exception:
                pass


def test_export_dir_defaults_to_output_dir_and_can_be_changed(
    client: TestClient, tmp_path: Path
) -> None:
    data = client.get("/api/settings", headers=AUTH).json()
    assert data["paths"]["export_dir"] == str(tmp_path)
    assert data["settings"]["export_dir"] == ""

    target = tmp_path / "字幕导出"
    resp = client.patch(
        "/api/settings", headers=AUTH, json={"export_dir": str(target)}
    )
    assert resp.status_code == 200, resp.text
    body = resp.json()
    assert body["settings"]["export_dir"] == str(target.resolve())
    assert body["paths"]["export_dir"] == str(target.resolve())
    assert target.is_dir()

    config = client.get("/api/config", headers=AUTH).json()
    assert config["export_dir"] == str(target.resolve())


def test_video_export_dir_defaults_to_export_dir_and_can_be_changed(
    client: TestClient, tmp_path: Path
) -> None:
    data = client.get("/api/settings", headers=AUTH).json()
    assert data["settings"]["video_export_dir"] == ""
    assert data["paths"]["video_export_dir"] == str(tmp_path)
    assert data["paths"]["proxy_dir"] == str(tmp_path / "web_proxies")
    assert data["paths"]["tts_cache_dir"] == str(tmp_path / "tts_cache")

    target = tmp_path / "成片"
    resp = client.patch(
        "/api/settings", headers=AUTH, json={"video_export_dir": str(target)}
    )
    assert resp.status_code == 200, resp.text
    assert resp.json()["settings"]["video_export_dir"] == str(target.resolve())
    assert resp.json()["paths"]["video_export_dir"] == str(target.resolve())
    assert target.is_dir()

    config = client.get("/api/config", headers=AUTH).json()
    assert config["video_export_dir"] == str(target.resolve())


def test_chapter_name_template_defaults_and_normalizes(client: TestClient) -> None:
    """章节自动命名模板：默认「章节{num}」，没有占位符时自动补，空串恢复默认。"""
    data = client.get("/api/settings", headers=AUTH).json()
    assert data["settings"]["chapter_name_template"] == "章节{num}"

    resp = client.patch(
        "/api/settings", headers=AUTH, json={"chapter_name_template": "场景{num}"}
    )
    assert resp.status_code == 200, resp.text
    assert resp.json()["settings"]["chapter_name_template"] == "场景{num}"
    config = client.get("/api/config", headers=AUTH).json()
    assert config["settings"]["chapter_name_template"] == "场景{num}"

    # 没有占位符 → 补 {num}，否则每个章节都会叫同一个名字
    resp = client.patch("/api/settings", headers=AUTH, json={"chapter_name_template": " 第  "})
    assert resp.json()["settings"]["chapter_name_template"] == "第 {num}"

    # 空串 / 全空白 → 恢复默认
    resp = client.patch("/api/settings", headers=AUTH, json={"chapter_name_template": "   "})
    assert resp.json()["settings"]["chapter_name_template"] == "章节{num}"


def test_chapter_name_template_is_length_capped() -> None:
    from core.settings import MAX_CHAPTER_TEMPLATE, normalize_chapter_template

    long_name = "很长的章节前缀" * 20
    assert len(normalize_chapter_template(long_name)) <= MAX_CHAPTER_TEMPLATE
    assert normalize_chapter_template(long_name).endswith("{num}")


def test_export_dir_rejects_relative_and_file_paths(client: TestClient, tmp_path: Path) -> None:
    relative = client.patch("/api/settings", headers=AUTH, json={"export_dir": "relative/dir"})
    assert relative.status_code == 422
    assert "绝对路径" in relative.json()["detail"]

    file_path = tmp_path / "not-a-dir.txt"
    file_path.write_text("x", encoding="utf-8")
    bad = client.patch("/api/settings", headers=AUTH, json={"export_dir": str(file_path)})
    assert bad.status_code == 422
    assert "不是文件夹" in bad.json()["detail"]


def test_export_dir_can_be_reset_to_default(client: TestClient, tmp_path: Path) -> None:
    target = tmp_path / "custom"
    assert client.patch(
        "/api/settings", headers=AUTH, json={"export_dir": str(target)}
    ).status_code == 200
    reset = client.patch("/api/settings", headers=AUTH, json={"export_dir": ""})
    assert reset.status_code == 200, reset.text
    assert reset.json()["settings"]["export_dir"] == ""
    assert reset.json()["paths"]["export_dir"] == str(tmp_path)


def test_frontend_ai_defaults_match_backend() -> None:
    """前端硬编码的三个 AI 默认值必须与 `core/settings.py::DEFAULTS` 一致。

    `/api/ai/config` 只返回当前值、不返回 defaults，所以前端 `lib/settings/aiNumbers.ts`
    里那份 `AI_DEFAULTS` 只能硬编码。这里按 `test_error_codes.py` 的老办法做跨语言
    对账：后端改默认值、前端没跟上就红，而不是等用户「清空输入框」时才发现语义变了。
    """
    import re
    from pathlib import Path

    from core import settings as settings_store

    source = (
        Path(__file__).resolve().parents[1]
        / "desktop"
        / "renderer"
        / "src"
        / "lib"
        / "settings"
        / "aiNumbers.ts"
    ).read_text(encoding="utf-8")
    block = source.split("export const AI_DEFAULTS", 1)[1].split("}", 1)[0]
    frontend = {name: int(value) for name, value in re.findall(r"(\w+):\s*(\d+)", block)}

    assert frontend == {
        "maxChunkCues": settings_store.DEFAULTS["ai_max_chunk_cues"],
        "translateChunkCues": settings_store.DEFAULTS["ai_translate_chunk_cues"],
        "contextCues": settings_store.DEFAULTS["ai_context_cues"],
    }
