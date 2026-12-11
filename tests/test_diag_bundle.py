"""诊断包（`.zip`）的脱敏与结构契约。

诊断包是**唯一一个会被用户原样发给外人的产物**，所以这里的断言比功能测试更硬：

1. 脱敏是逐字节的：解开 zip，在所有成员里搜 `sk-…` / `/Users/<真名>` / 指定 mask，
   一个都不许出现——不是"检查 manifest 说脱敏了"；
2. 结构稳定：成员清单与 `manifest.schema_version` 被钉死，改目录结构必须同步改这里；
3. 体积上限真的生效：20MB 日志的产物 ≤ 8MB，且 `manifest.truncated` 有话说；
4. **白名单是 fail-closed 的**：把带正文的 Session 交给路由层的摘要构造器，
   产出的 JSON 里不能出现任何一句字幕（这条比前三条更重要，因为它是唯一
   能防住"以后有人往 Session 上加了个敏感字段"的测试）。
"""

from __future__ import annotations

import hashlib
import json
import zipfile
from pathlib import Path
from types import SimpleNamespace

import pytest

from core import diag_bundle
from core.diag_bundle import (
    BUNDLE_PREFIX,
    MAX_BUNDLE_BYTES,
    SCHEMA_VERSION,
    build_bundle,
    is_bundle_name,
    list_bundles,
    redact_text,
)

SECRET = "sk-abcdef1234567890"
BEARER = "Bearer abcdefgh12345678"
CUE_TEXT = "这是一句绝对不能出现在诊断包里的字幕正文"


# ---------------------------------------------------------------- 纯函数


def test_redact_text_covers_paths_and_secrets():
    home = Path("/Users/sws")
    text = f"home=/Users/sws/a.mp4 key={SECRET} auth={BEARER} token=zzz9"
    clean, counts = redact_text(text, home=home)
    assert "/Users/sws" not in clean
    assert SECRET not in clean
    assert "abcdefgh12345678" not in clean
    assert counts["paths"] >= 1
    assert counts["secrets"] >= 2


def test_redact_text_masks_explicit_values():
    clean, counts = redact_text("导入 /tmp/某部片子.mkv 完成", mask=["某部片子"])
    assert "某部片子" not in clean
    assert "<redacted>" in clean
    assert counts["values"] == 1


def test_is_bundle_name_rejects_traversal():
    assert is_bundle_name(f"{BUNDLE_PREFIX}20261211-145300.zip")
    for bad in ("../../etc/passwd", "kikusub-diag-x.zip", "kikusub-diag-2026.zip", ""):
        assert not is_bundle_name(bad), bad


# ---------------------------------------------------------------- 打包内核


def _read_members(path: Path) -> dict[str, bytes]:
    with zipfile.ZipFile(path) as zf:
        return {name: zf.read(name) for name in zf.namelist()}


def test_bundle_structure_and_manifest(tmp_path: Path):
    out = tmp_path / "out"
    logs = out / "logs"
    logs.mkdir(parents=True)
    (logs / "kikusub.log").write_text("2026-12-11 INFO stage=transcribe.asr ok=true\n", encoding="utf-8")
    (logs / "main.log").write_text("2026-12-11 INFO window created\n", encoding="utf-8")

    result = build_bundle(
        out,
        settings={"ai_enabled": True},
        engines=[{"key": "whisper", "ready": True}],
        runtime={"version": "9.9.9"},
        ffmpeg={"path": "/opt/homebrew/bin/ffmpeg", "ok": True},
        paths={"output_dir": str(out)},
        session_summary={"cue_count": 3},
        workspace_summary={"chapters_count": 1},
        diag_summary="# 摘要\n",
        diag_runs=[{"name": "run-1"}],
        problems=["2026-12-11 ERROR 坏了"],
        home=tmp_path,
    )
    target = Path(result["path"])
    assert target.is_file()
    assert target.parent == out / "diagnostics"
    assert result["entries"] >= 10

    members = _read_members(target)
    expected = {
        "README.txt",
        "manifest.json",
        "env/system.json",
        "env/ffmpeg.json",
        "env/engines.json",
        "env/paths.json",
        "project/session.json",
        "project/workspace.json",
        "settings/settings.redacted.json",
        "diag/summary.md",
        "diag/runs.json",
        "diag/problems.txt",
        "logs/kikusub.log",
        "logs/main.log",
    }
    assert expected <= set(members)

    manifest = json.loads(members["manifest.json"])
    assert manifest["schema_version"] == SCHEMA_VERSION
    assert manifest["app"] == "9.9.9"
    # 每个条目的 sha256 必须与真实字节一致（否则清单只是装饰）
    for entry in manifest["entries"]:
        assert hashlib.sha256(members[entry["name"]]).hexdigest() == entry["sha256"], entry["name"]
    assert manifest["limits"]["max_bundle_bytes"] == MAX_BUNDLE_BYTES


def test_bundle_scrubs_secrets_and_paths_bytewise(tmp_path: Path):
    """解开 zip 逐成员搜——不信任 manifest 的自述。"""
    out = tmp_path / "out"
    logs = out / "logs"
    logs.mkdir(parents=True)
    (logs / "kikusub.log").write_text(
        f"call ai | auth={BEARER} | file=/Users/sws/secret/a.mp4\n"
        f"config dumped {{'api_key': '{SECRET}'}}\n",
        encoding="utf-8",
    )
    # 故意把"不该进来"的东西塞进 settings：这一层是第二道闸（值级正则）
    result = build_bundle(
        out,
        settings={"api_key": SECRET, "ai_base_url": "https://x.example/v1"},
        paths={"output_dir": "/Users/sws/secret"},
        session_summary={"cue_count": 1},
        home=Path("/Users/sws"),
    )
    members = _read_members(Path(result["path"]))
    for name, data in members.items():
        text = data.decode("utf-8", "replace")
        assert SECRET not in text, name
        assert "abcdefgh12345678" not in text, name
        assert "/Users/sws" not in text, name
    assert result["redactions"]["secrets"] >= 2
    assert result["redactions"]["paths"] >= 1


def test_bundle_caps_oversize_logs(tmp_path: Path):
    out = tmp_path / "out"
    logs = out / "logs"
    logs.mkdir(parents=True)
    # 20MB 日志：先按 2MB 从头部截断，再按 2000 行收窄
    line = "2026-12-11 14:53:00 INFO stage=export.encode ok=true duration_ms=42\n"
    (logs / "kikusub.log").write_text(line * (20 * 1024 * 1024 // len(line)), encoding="utf-8")
    (logs / "kikusub.log.1").write_text(line * 5000, encoding="utf-8")

    result = build_bundle(out, home=tmp_path)
    assert result["bytes"] <= MAX_BUNDLE_BYTES
    assert any("head" in item for item in result["truncated"]), result["truncated"]

    members = _read_members(Path(result["path"]))
    kept = members["logs/kikusub.log"].decode("utf-8")
    # 保留最近的：末尾那行必须在，行数不超过上限
    assert line.strip() in kept
    assert len(kept.splitlines()) <= diag_bundle.LOG_LINE_LIMIT


def test_bundle_sensitive_mode_masks_media_stem(tmp_path: Path):
    out = tmp_path / "out"
    logs = out / "logs"
    logs.mkdir(parents=True)
    (logs / "kikusub.log").write_text("导入 片名甲乙丙.mkv 完成\n", encoding="utf-8")

    result = build_bundle(
        out,
        session_summary={"media": {"name": "<media:deadbeef>.mkv"}},
        sensitive=True,
        mask=["片名甲乙丙"],
        home=tmp_path,
    )
    members = _read_members(Path(result["path"]))
    for name, data in members.items():
        assert "片名甲乙丙" not in data.decode("utf-8", "replace"), name
    assert result["redactions"]["values"] >= 1


def test_bundle_without_logs(tmp_path: Path):
    out = tmp_path / "out"
    logs = out / "logs"
    logs.mkdir(parents=True)
    (logs / "kikusub.log").write_text("片名丁戊己.mkv\n", encoding="utf-8")
    result = build_bundle(out, include_logs=False, mask=["片名丁戊己"], home=tmp_path)
    members = _read_members(Path(result["path"]))
    assert not [name for name in members if name.startswith("logs/")]
    assert any("disabled" in item for item in result["truncated"])


def test_list_bundles_newest_first(tmp_path: Path):
    root = tmp_path / "diagnostics"
    root.mkdir()
    for stamp in ("20261211-100000", "20261211-120000"):
        (root / f"{BUNDLE_PREFIX}{stamp}.zip").write_bytes(b"PK")
    items = list_bundles(root)
    assert [item["name"] for item in items] == [
        f"{BUNDLE_PREFIX}20261211-120000.zip",
        f"{BUNDLE_PREFIX}20261211-100000.zip",
    ]


# ---------------------------------------------------------------- 路由层白名单


pytest.importorskip("fastapi")


def _fake_session(**overrides):
    from server.sessions import Session, TranslationTrack
    from core.subtitles import SubtitleCue

    cues = [SubtitleCue(start=0.0, end=1.0, text=CUE_TEXT)]
    session = Session(
        id="s1",
        review_cues=cues,
        latest_cues=cues,
        translations={
            "en": TranslationTrack(lang="en", texts=[CUE_TEXT], base=[CUE_TEXT]),
        },
        qa_payload=json.dumps({"phase": "done", "items": [{"status": "pending"}, {"status": "done"}]}),
        chapters=[],
        bookmark={"time": 1.0, "text": CUE_TEXT},
        uncertain=[{"id": "c1", "text": CUE_TEXT}],
    )
    for key, value in overrides.items():
        setattr(session, key, value)
    return session


def test_session_summary_never_carries_cue_text():
    """白名单是 fail-closed：Session 上有正文，摘要里不能有。"""
    from server import routes_settings

    session = _fake_session()
    request = SimpleNamespace(app=SimpleNamespace(state=SimpleNamespace(media=None)))
    session_summary, workspace_summary, mask = routes_settings._diag_session_summary(
        request, session, sensitive=False
    )
    dumped = json.dumps([session_summary, workspace_summary], ensure_ascii=False)
    assert CUE_TEXT not in dumped
    assert session_summary["cue_count"] == 1
    assert session_summary["qa_total"] == 2
    assert session_summary["qa_pending"] == 1
    assert session_summary["translation_langs"] == ["en"]
    assert session_summary["translations_filled"] == 1
    assert workspace_summary["bookmarks_count"] == 1
    assert workspace_summary["uncertain_count"] == 1
    assert mask == []


def test_settings_whitelist_drops_base_url_and_keys():
    from server import routes_settings

    picked = routes_settings._diag_settings(
        {
            "ai_enabled": True,
            "ai_base_url": "https://internal.corp/v1",
            "ai_model": "m",
            "api_key": SECRET,
            "token": "t",
        }
    )
    assert "api_key" not in picked and "token" not in picked
    assert "ai_base_url" not in picked
    assert picked["ai_custom_base_url"] is True
    assert SECRET not in json.dumps(picked, ensure_ascii=False)


def test_bundle_endpoints_roundtrip(tmp_path: Path):
    from fastapi.testclient import TestClient

    from server.app import create_app
    from server.config import ServerConfig

    token = "diag-token"
    app = create_app(
        ServerConfig(token=token, output_dir=tmp_path, settings_path=tmp_path / "settings.json")
    )
    client = TestClient(app)
    auth = {"Authorization": f"Bearer {token}"}

    created = client.post("/api/diagnostics/bundle", headers=auth)
    assert created.status_code == 201, created.text
    body = created.json()
    assert body["ok"] is True
    target = Path(body["path"])
    assert target.is_file()
    assert target.parent == tmp_path / "diagnostics"
    assert is_bundle_name(target.name)

    listed = client.get("/api/diagnostics/bundle", headers=auth)
    assert listed.status_code == 200
    assert any(item["name"] == target.name for item in listed.json()["bundles"])

    bad = client.delete("/api/diagnostics/bundle/..%2Fsettings.json", headers=auth)
    assert bad.status_code in (404, 422)

    removed = client.delete(f"/api/diagnostics/bundle/{target.name}", headers=auth)
    assert removed.status_code == 200
    assert not target.exists()
