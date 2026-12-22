"""单工程重置（reset）与彻底删除（delete）核心、路由与 CLI 单测。"""

from __future__ import annotations

import json
from pathlib import Path
from types import SimpleNamespace

import pytest
from fastapi.testclient import TestClient

from core import project_purge, proxy, sidecar
from core.chapters import store_path as chapters_store_path
from core.handoff import store_path as handoff_store_path
from core.review_bookmark import store_path as bookmark_store_path
from core.review_flags import store_path as flags_store_path
from core.sensitive import store_path as sensitive_store_path
from core.subtitles import SubtitleCue
from core.workspace_snapshot import workspace_path
from server.app import create_app
from server.config import ServerConfig
from server.sessions import TranslationTrack
from tools.kikusub.kikusub import build_parser
from tools.kikusub.cli_common import CliError
from tools.kikusub.cmd_cues import cmd_project


def _seed_project_files(output_dir: Path, media_path: Path) -> dict[str, Path]:
    key = sidecar.media_identity(media_path)
    stem = media_path.stem
    files: dict[str, Path] = {}

    def _write(name: str, path: Path, content: str) -> None:
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(content, encoding="utf-8")
        files[name] = path

    ws = workspace_path(output_dir, media_path, key)
    _write("ws", ws, json.dumps({"schema_version": 1, "media_path": str(media_path), "cues": []}))
    _write("ws_bak", ws.with_name(f"{ws.name}.bak"), "{}")
    _write(
        "alt",
        output_dir / f"{stem}.{key}.autosave_draft.alt.json",
        json.dumps({"version": 1, "media_path": str(media_path), "cues": []}),
    )
    _write("chapters", chapters_store_path(output_dir, media_path), json.dumps({"marks": []}))
    _write(
        "bookmark",
        bookmark_store_path(output_dir, media_path),
        json.dumps({"media_path": str(media_path), "time": 12.0}),
    )
    _write(
        "uncertain",
        flags_store_path(output_dir, media_path),
        json.dumps({"media_path": str(media_path), "items": []}),
    )
    _write(
        "handoff",
        handoff_store_path(output_dir, media_path),
        json.dumps({"media_path": str(media_path), "items": []}),
    )
    _write(
        "mode",
        sensitive_store_path(output_dir, media_path),
        json.dumps({"media_path": str(media_path), "mode": "sensitive"}),
    )
    _write(
        "glossary",
        output_dir / "glossary" / f"{stem}.{key}.glossary.json",
        json.dumps({"media_path": str(media_path), "entries": []}),
    )
    _write("legacy_srt", output_dir / f"{stem}.autosave_draft.srt", "1\n00:00:00,000 --> 00:00:01,000\nhi\n")
    _write("legacy_qa", output_dir / f"{stem}.qa.json", "{}")
    _write(
        "monitor",
        proxy.monitor_path(media_path, output_dir),
        json.dumps({"media_path": str(media_path), "visual": "image"}),
    )
    _write("proxy", output_dir / "web_proxies" / f"{stem}_720_preview.mp4", "mp4")
    _write("fragment", output_dir / f"{stem}_0m10s-0m30s.Qwen3-ASR.srt", "frag")
    _write("export_srt", output_dir / f"{stem}.Qwen3-ASR.reviewed.bilingual.srt", "export")
    _write("export_vtt", output_dir / f"{stem}.vtt", "WEBVTT\n")
    return files


def test_purge_reset_preserves_original_cover_proxy_exports_and_others(tmp_path: Path) -> None:
    media = tmp_path / "media" / "TRACK5.wav"
    other = tmp_path / "media" / "TRACK6.wav"
    media.parent.mkdir(parents=True)
    media.write_bytes(b"RIFF-track5")
    other.write_bytes(b"RIFF-track6")

    out_dir = tmp_path / "outputs"
    out_dir.mkdir()
    seeded = _seed_project_files(out_dir, media)
    other_seeded = _seed_project_files(out_dir, other)
    series_glossary = out_dir / "glossary" / "series.abcdef1234567890.glossary.json"
    series_glossary.write_text(json.dumps({"scope": "series", "entries": []}), encoding="utf-8")

    res = project_purge.purge_project(out_dir, media, mode="reset", delete_exports=True)

    assert res["mode"] == "reset"
    assert res["delete_exports"] is False
    # 进度快照、边车、旧草稿全部清掉
    for k in ("ws", "ws_bak", "alt", "chapters", "bookmark", "uncertain", "handoff", "mode", "glossary", "legacy_srt", "legacy_qa"):
        assert not seeded[k].exists(), f"{k} should be removed on reset"
    # 原媒体、音频封面、代理、碎片、已导出字幕、系列词表与其他工程均原封不动
    assert media.is_file()
    for k in ("monitor", "proxy", "fragment", "export_srt", "export_vtt"):
        assert seeded[k].is_file(), f"{k} must stay on reset"
    assert series_glossary.is_file()
    assert other_seeded["ws"].is_file()


def test_purge_delete_default_keeps_exports_and_optional_removes_them(tmp_path: Path) -> None:
    media = tmp_path / "media" / "TRACK5.wav"
    media.parent.mkdir(parents=True)
    media.write_bytes(b"RIFF-track5")
    out_dir = tmp_path / "outputs"
    out_dir.mkdir()
    seeded = _seed_project_files(out_dir, media)

    # 默认 delete_exports=False：清掉封面/代理/碎片，保留导出字幕和原媒体
    res1 = project_purge.purge_project(out_dir, media, mode="delete", delete_exports=False)
    assert res1["mode"] == "delete"
    assert res1["delete_exports"] is False
    assert not seeded["monitor"].exists()
    assert not seeded["proxy"].exists()
    assert not seeded["fragment"].exists()
    assert seeded["export_srt"].is_file()
    assert seeded["export_vtt"].is_file()
    assert media.is_file()

    # 显式 delete_exports=True：把已导出字幕也清掉，但仍绝不碰原媒体
    res2 = project_purge.purge_project(out_dir, media, mode="delete", delete_exports=True)
    assert res2["delete_exports"] is True
    assert not seeded["export_srt"].exists()
    assert not seeded["export_vtt"].exists()
    assert media.is_file()


def test_http_purge_route_resets_and_unbinds_live_session(tmp_path: Path) -> None:
    media = tmp_path / "media" / "demo.wav"
    media.parent.mkdir(parents=True)
    media.write_bytes(b"RIFF-demo")
    out_dir = tmp_path / "outputs"
    out_dir.mkdir()
    seeded = _seed_project_files(out_dir, media)

    app = create_app(ServerConfig(output_dir=out_dir, token="secret"))
    client = TestClient(app)
    headers = {"Authorization": "Bearer secret"}

    sess = app.state.sessions.get("s1")
    sess.media_id = "m1"
    sess.media_path = str(media)
    sess.media_key = sidecar.media_identity(media)
    sess.review_cues = [SubtitleCue(start=0.0, end=1.0, text="こんにちは")]
    sess.translations["zh-Hans"] = TranslationTrack(lang="zh-Hans", texts=["你好"], base=["こんにちは"])

    # 1. reset：内存清空，磁盘进度清空，但仍保持当前媒体绑定
    r_reset = client.post(
        "/api/projects/purge",
        headers=headers,
        json={"mode": "reset", "session_id": "s1"},
    )
    assert r_reset.status_code == 200
    body = r_reset.json()
    assert body["ok"] is True
    assert body["affected_sessions"] == 1
    assert not seeded["ws"].exists()
    assert seeded["monitor"].is_file()
    assert sess.review_cues == []
    assert sess.translations == {}
    assert sess.media_path == str(media)

    # 2. delete：解绑当前媒体并清掉 monitor
    r_del = client.post(
        "/api/projects/purge",
        headers=headers,
        json={"media_path": str(media), "mode": "delete", "delete_exports": False},
    )
    assert r_del.status_code == 200
    assert not seeded["monitor"].exists()
    assert seeded["export_srt"].is_file()
    assert sess.media_id is None
    assert sess.media_path == ""


def test_cli_project_reset_and_delete_require_yes(tmp_path: Path) -> None:
    parser = build_parser()

    # 不带 --yes 必须被拦住
    args_no_yes = parser.parse_args(["project", "reset"])
    with pytest.raises(CliError):
        cmd_project(SimpleNamespace(), args_no_yes)

    # 带 --yes 正确调用 /api/projects/purge
    posted: list[tuple[str, dict]] = []

    class _FakeClient:
        def post(self, path: str, body: dict) -> dict:
            posted.append((path, body))
            return {"ok": True, "mode": body["mode"], "removed": 3, "freed": 2048, "media_path": "/tmp/a.wav"}

    args_del = parser.parse_args(["--json", "project", "delete", "--yes", "--delete-exports"])
    res = cmd_project(_FakeClient(), args_del)
    assert res["ok"] is True
    assert posted == [
        ("/api/projects/purge", {"media_path": "", "mode": "delete", "delete_exports": True})
    ]


def test_purge_blocked_when_local_batch_running(tmp_path: Path) -> None:
    """本机 AI 批处理运行中：purge 返回 JOB_BUSY 且 active-summary 报告 active=True。"""
    app = create_app(ServerConfig(token="tok-busy", output_dir=tmp_path, settings_path=tmp_path / "settings.json"))
    media = tmp_path / "busy.mp4"
    media.write_bytes(b"busy-media")
    seeded = _seed_project_files(tmp_path, media)
    client = TestClient(app)
    headers = {"Authorization": "Bearer tok-busy"}

    # 空闲态
    idle = client.get("/api/jobs/active-summary", headers=headers)
    assert idle.status_code == 200
    assert idle.json() == {"active": False, "kinds": [], "labels": []}

    # 模拟本机批处理正在运行
    app.state._local_batch_state = {"active": {"id": "lb-1", "status": "running", "kind": "translate"}}
    busy = client.get("/api/jobs/active-summary", headers=headers)
    assert busy.status_code == 200
    assert busy.json()["active"] is True
    assert "local_batch" in busy.json()["kinds"]

    r_purge = client.post(
        "/api/projects/purge",
        headers=headers,
        json={"media_path": str(media), "mode": "delete"},
    )
    assert r_purge.status_code == 409
    assert r_purge.json()["code"] == "JOB_BUSY"
    assert seeded["ws"].is_file()


def test_purge_then_reimport_clean_slate(tmp_path: Path) -> None:
    """彻底删除工程后再重新导入同一文件，所有快照/播放头/AI草稿从零干净开始。"""
    app = create_app(ServerConfig(token="tok-clean", output_dir=tmp_path, settings_path=tmp_path / "settings.json"))
    media = tmp_path / "reimport.mp4"
    media.write_bytes(b"reimport-media-bytes")
    client = TestClient(app)
    headers = {"Authorization": "Bearer tok-clean", "X-Kikusub-Session": "s-clean"}

    mid = client.post("/api/media", headers=headers, json={"path": str(media)}).json()["id"]
    client.post("/api/session/bind", headers=headers, json={"media_id": mid})
    client.post(
        "/api/cues",
        headers=headers,
        json={"cues": [{"start": 0.0, "end": 1.0, "text": "旧字幕"}], "label": "edit"},
    )
    client.post(
        "/api/session/track-pref",
        headers=headers,
        json={"track_pref": {"track": "both", "lang": "zh-Hans"}, "playhead": 19.0},
    )

    r_del = client.post(
        "/api/projects/purge",
        headers=headers,
        json={"media_path": str(media), "mode": "delete", "delete_exports": True},
    )
    assert r_del.status_code == 200

    # 重新导入同一媒体：原媒体文件完好，工作区从零开始
    assert media.is_file()
    mid2 = client.post("/api/media", headers=headers, json={"path": str(media)}).json()["id"]
    rebound = client.post("/api/session/bind", headers=headers, json={"media_id": mid2}).json()
    assert rebound["playhead"] == 0.0
    assert rebound["workspace"]["restored"] is False
    assert client.get("/api/cues", headers=headers).json()["count"] == 0


def test_purge_removes_single_dot_ai_sidecars_and_keeps_series_glossary(tmp_path: Path):
    media = tmp_path / "demo.mp4"
    media.write_bytes(b"video")
    out_dir = tmp_path / "outputs"
    out_dir.mkdir()

    ai_polish = out_dir / "demo.ai-polish.json"
    ai_structure = out_dir / "demo.ai-structure.json"
    ai_reshape = out_dir / "demo.ai-reshape.json"
    ai_translate = out_dir / "demo.zh-Hans.ai-translate.json"
    series_glossary = out_dir / "series.myseries.glossary.json"
    for p in (ai_polish, ai_structure, ai_reshape, ai_translate, series_glossary):
        p.write_text("{}", encoding="utf-8")

    for mode in ("reset", "delete"):
        for p in (ai_polish, ai_structure, ai_reshape, ai_translate):
            p.write_text("{}", encoding="utf-8")
        project_purge.purge_project(out_dir, media, mode=mode, delete_exports=True)
        for p in (ai_polish, ai_structure, ai_reshape, ai_translate):
            assert not p.exists(), f"{mode} 应删除 {p.name}"
        assert series_glossary.exists(), "不应误删系列共享词表"




def test_purge_project_dir_reset_and_delete(tmp_path: Path) -> None:
    from core.project_purge import purge_project

    out = tmp_path / "outputs"
    pdir = out / "projects" / "prj_112233445566"
    (pdir / "proposals").mkdir(parents=True)
    media = tmp_path / "movie.mp4"
    media.write_bytes(b"video-content")
    export_srt = out / "movie.srt"
    export_srt.parent.mkdir(parents=True, exist_ok=True)
    export_srt.write_text("1\n00:00:00,000 --> 00:00:01,000\nhi\n", encoding="utf-8")

    # 全局 rescue/ 文件不应被 project_dir 模式删掉
    from core import sidecar
    key = sidecar.media_identity(media)
    rescue_file = out / "rescue" / f"{key}_tok.wav"
    rescue_file.parent.mkdir(parents=True, exist_ok=True)
    rescue_file.write_bytes(b"wav")

    for name in ("project.json", "monitor.json", "mode.json", "workspace.json", "qa.json"):
        (pdir / name).write_text("{}", encoding="utf-8")
    (pdir / "proposals" / "polish.json").write_text("{}", encoding="utf-8")

    res_reset = purge_project(out, media, mode="reset", project_dir=pdir)
    assert res_reset["removed"] >= 3
    assert (pdir / "project.json").is_file()
    assert (pdir / "monitor.json").is_file()
    assert (pdir / "mode.json").is_file()
    assert not (pdir / "workspace.json").exists()
    assert not (pdir / "qa.json").exists()
    assert not (pdir / "proposals" / "polish.json").exists()
    assert rescue_file.is_file()
    assert export_srt.is_file()
    assert media.is_file()

    res_delete = purge_project(out, media, mode="delete", delete_exports=False, project_dir=pdir)
    assert res_delete["errors"] == []
    assert not pdir.exists()
    assert rescue_file.is_file()
    assert export_srt.is_file()
    assert media.is_file()
