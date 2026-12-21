"""工程列表（GET /api/projects 与 kikusub project list）单测。"""

from __future__ import annotations

import json
import unicodedata
from pathlib import Path

from fastapi.testclient import TestClient

from core import sidecar
from core.subtitles import SubtitleCue
from core.workspace_snapshot import workspace_path
from server.app import create_app
from server.config import ServerConfig
from server.sessions import TranslationTrack


def _make_client(tmp_path: Path) -> tuple[TestClient, dict[str, str], Path]:
    out_dir = tmp_path / "outputs"
    out_dir.mkdir(parents=True, exist_ok=True)
    cfg = ServerConfig(
        output_dir=out_dir,
        token="test-token",
        host="127.0.0.1",
        port=0,
    )
    app = create_app(cfg)
    client = TestClient(app)
    headers = {"Authorization": "Bearer test-token", "X-Kikusub-Actor": "cli"}
    return client, headers, out_dir


def test_list_projects_returns_sorted_metadata_with_nfc_query_and_zero_leak(tmp_path: Path) -> None:
    client, headers, out_dir = _make_client(tmp_path)
    media_dir = tmp_path / "Succubus_Series"
    media_dir.mkdir()
    # 故意用 macOS 常见 NFD 文件名，检验 NFC 关键词查询能否命中
    nfd_name = unicodedata.normalize("NFD", "2.レベルドレイン.mp3")
    track1 = media_dir / "1.track1.mp3"
    track2 = media_dir / nfd_name
    missing_track = media_dir / "3.deleted.mp3"
    track1.write_bytes(b"ID3-track1")
    track2.write_bytes(b"ID3-track2")

    ws1 = workspace_path(out_dir, track1, sidecar.media_identity(track1))
    ws1.write_text(
        json.dumps(
            {
                "schema_version": 1,
                "media_path": str(track1),
                "saved_at": 1000.0,
                "mode": "standard",
                "cues": [
                    {"id": "c1", "start": 0.0, "end": 2.0, "text": "SECRET_TEXT_SHOULD_NOT_LEAK"},
                    {"id": "c2", "start": 2.0, "end": 4.0, "text": "ANOTHER_SECRET"},
                ],
                "translations": {
                    "zh-Hans": {
                        "lang": "zh-Hans",
                        "texts": ["译文1", ""],
                        "base": ["SECRET_TEXT_SHOULD_NOT_LEAK", "ANOTHER_SECRET"],
                    }
                },
                "chapters": [{"id": "ch1", "start": 0.0, "end": 4.0, "title": "Ch1"}],
            },
            ensure_ascii=False,
        ),
        encoding="utf-8",
    )

    ws2 = workspace_path(out_dir, track2, sidecar.media_identity(track2))
    ws2.write_text(
        json.dumps(
            {
                "schema_version": 1,
                "media_path": str(track2),
                "saved_at": 2000.0,
                "mode": "sensitive",
                "cues": [],
                "translations": {},
            },
            ensure_ascii=False,
        ),
        encoding="utf-8",
    )

    ws3 = workspace_path(out_dir, missing_track, "deadbeef12345678")
    ws3.write_text(
        json.dumps(
            {
                "schema_version": 1,
                "media_path": str(missing_track),
                "saved_at": 1500.0,
                "mode": "standard",
                "cues": [],
                "translations": {},
            },
            ensure_ascii=False,
        ),
        encoding="utf-8",
    )

    resp = client.get("/api/projects", headers=headers)
    assert resp.status_code == 200
    body = resp.json()
    assert body["total"] == 3
    assert body["count"] == 3
    # 按 saved_at 倒序：track2 (2000) -> missing_track (1500) -> track1 (1000)
    assert [it["name"] for it in body["items"]] == [nfd_name, "3.deleted.mp3", "1.track1.mp3"]
    # 物理零正文
    raw_dump = json.dumps(body, ensure_ascii=False)
    assert "SECRET_TEXT_SHOULD_NOT_LEAK" not in raw_dump
    assert "译文1" not in raw_dump

    t1_item = body["items"][2]
    assert t1_item["exists"] is True
    assert t1_item["is_audio"] is True
    assert t1_item["cue_count"] == 2
    assert t1_item["translations"] == {"zh-Hans": 1}
    assert t1_item["chapter_count"] == 1
    assert t1_item["mode"] == "standard"

    # NFC 关键词匹配 NFD 文件名
    q_resp = client.get("/api/projects", params={"query": "レベルドレイン"}, headers=headers)
    assert q_resp.status_code == 200
    q_body = q_resp.json()
    assert q_body["total"] == 1
    assert q_body["items"][0]["name"] == nfd_name
    assert q_body["items"][0]["mode"] == "sensitive"

    # only_existing 过滤已删除原片
    ex_resp = client.get("/api/projects", params={"only_existing": "true"}, headers=headers)
    assert ex_resp.status_code == 200
    ex_body = ex_resp.json()
    assert ex_body["total"] == 2
    assert all(it["exists"] for it in ex_body["items"])


def test_list_projects_overlays_live_session_and_marks_current(tmp_path: Path) -> None:
    client, headers, _out_dir = _make_client(tmp_path)
    media = tmp_path / "live_track.mp3"
    media.write_bytes(b"ID3-live")

    sess = client.app.state.sessions.get("cli-live-1")
    with sess.lock:
        sess.media_path = str(media)
        sess.review_cues = [SubtitleCue(id="1", start=0.0, end=1.0, text="hello")]
        sess.translations["zh-Hans"] = TranslationTrack(lang="zh-Hans", texts=["你好"], base=["hello"])
        sess.mode = "standard"

    resp = client.get("/api/projects", headers={**headers, "X-Kikusub-Session": "cli-live-1"})
    assert resp.status_code == 200
    body = resp.json()
    assert body["total"] == 1
    assert body["current_media_path"] == str(media)
    item = body["items"][0]
    assert item["is_current"] is True
    assert item["cue_count"] == 1
    assert item["translations"] == {"zh-Hans": 1}


def test_cli_project_list_parser_and_command(capsys) -> None:
    from tools.kikusub.cmd_cues import cmd_project
    from tools.kikusub.kikusub import build_parser

    parser = build_parser()
    args = parser.parse_args(["project", "list", "--query", "レベル", "--limit", "10", "--only-existing", "--json"])
    assert args.project_action == "list"
    assert args.query == "レベル"
    assert args.limit == 10
    assert args.only_existing is True
    assert args.json is True

    calls: list[tuple[str, dict | None]] = []

    class FakeClient:
        def get(self, path: str, params=None) -> dict:
            calls.append((path, params))
            return {
                "total": 1,
                "count": 1,
                "current_media_path": "/tmp/a.mp3",
                "items": [
                    {
                        "media_path": "/tmp/a.mp3",
                        "name": "a.mp3",
                        "dir": "/tmp",
                        "exists": True,
                        "is_audio": True,
                        "is_current": True,
                        "mode": "standard",
                        "cue_count": 261,
                        "translations": {"zh-Hans": 261},
                        "translation_langs": ["zh-Hans"],
                        "chapter_count": 0,
                        "saved_at": 1000.0,
                    }
                ],
            }

    res = cmd_project(FakeClient(), args)
    assert calls == [("/api/projects", {"limit": 10, "query": "レベル", "only_existing": "true"})]
    assert res["count"] == 1
    out = json.loads(capsys.readouterr().out)
    assert out["items"][0]["media_path"] == "/tmp/a.mp3"

    # 非 --json 时打印人类可读表格
    args_text = parser.parse_args(["project", "list"])
    cmd_project(FakeClient(), args_text)
    rendered = capsys.readouterr().out
    assert "a.mp3" in rendered
    assert "261" in rendered
    assert "zh-Hans:261" in rendered
