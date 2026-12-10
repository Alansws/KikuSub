"""章节路由回归：out_of_order_numbers、uncovered_gaps、renumber 单步历史与 active_scope 联动。"""

from __future__ import annotations

import json
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from core import chapters as chapter_store
from core.chapters import ChapterMark
from server.app import create_app
from server.config import ServerConfig

AUTH = {"Authorization": "Bearer test-token"}


@pytest.fixture
def chapters_env(tmp_path: Path):
    settings_path = tmp_path / "settings.json"
    settings_path.write_text(
        json.dumps({"chapter_name_template": "章节{num}", "chapter_auto_renumber": True}),
        encoding="utf-8",
    )
    app = create_app(
        ServerConfig(
            token="test-token",
            output_dir=tmp_path,
            settings_path=settings_path,
        )
    )
    media = tmp_path / "sample.mp4"
    media.write_bytes(b"fake-media")
    # 注入 MediaInfo 以便 _duration() 能取到片长 3600s
    from server.media import MediaInfo

    info = MediaInfo(id="m1", path=media, name=media.name, size=10, duration=3600.0)
    app.state.media._items["m1"] = info

    client = TestClient(app)
    session = app.state.sessions.get(None)
    session.media_path = str(media)
    session.media_id = "m1"
    session.sync_chapters(media_path=str(media), output_dir=tmp_path, duration=3600.0)
    headers = {**AUTH, "X-Kikusub-Session": session.id}
    return client, app, session, headers, tmp_path, media


def test_get_chapters_reports_out_of_order_and_uncovered_gaps(chapters_env):
    client, _app, session, headers, _tmp, _media = chapters_env
    session.set_chapters(
        [
            ChapterMark(id="m-head", start=200.0, end=600.0, title="章节四"),
            ChapterMark(id="m-1", start=1200.0, end=2000.0, title="章节一"),
            ChapterMark(id="m-2", start=2000.0, end=2800.0, title="章节二"),
        ],
        label="初始乱序章节",
        duration=3600.0,
    )
    resp = client.get("/api/chapters", headers=headers)
    assert resp.status_code == 200
    data = resp.json()
    assert data["out_of_order_numbers"] is True
    gaps = data["uncovered_gaps"]
    assert [(g["start"], g["end"]) for g in gaps] == [
        (0.0, 200.0),
        (600.0, 1200.0),
        (2800.0, 3600.0),
    ]


def test_renumber_endpoint_updates_titles_active_scope_and_is_single_undo(chapters_env):
    client, _app, session, headers, tmp_path, media = chapters_env
    session.set_chapters(
        [
            ChapterMark(id="m-head", start=23.0, end=854.0, title="章节四"),
            ChapterMark(id="m-custom", start=900.0, end=1200.0, title="开场访谈"),
            ChapterMark(id="m-1", start=1400.0, end=2000.0, title="章节一"),
            ChapterMark(id="m-2", start=2000.0, end=2600.0, title="章节二"),
        ],
        label="建立乱序章节",
        duration=3600.0,
    )

    # 先把 active_scope 锁在 m-head（此时叫「章节四」）
    r_scope = client.put("/api/workspace/scope", headers=headers, json={"chapter": "章节四"})
    assert r_scope.status_code == 200
    assert r_scope.json()["active_scope"]["label"] == "章节四"
    assert r_scope.json()["active_scope"]["chapter_id"] == "m-head"

    # 一键按时间重排（默认 only_auto=True，保留自定义名）
    r_renum = client.post("/api/chapters/renumber", headers=headers, json={"only_auto": True})
    assert r_renum.status_code == 200
    data = r_renum.json()
    assert data["changed"] == 3
    assert data["out_of_order_numbers"] is False
    assert data["scope_refreshed"] is True
    assert [(m["id"], m["title"]) for m in data["marks"]] == [
        ("m-head", "章节一"),
        ("m-custom", "开场访谈"),
        ("m-1", "章节二"),
        ("m-2", "章节三"),
    ]
    assert data["active_scope"]["label"] == "章节一"
    assert session.get_active_scope()["label"] == "章节一"
    assert data["undo_label"] == "按时间重排章节编号（共 4 章）"

    # 磁盘边车同步落盘
    assert [m.title for m in chapter_store.load_marks(tmp_path, media)] == [
        "章节一",
        "开场访谈",
        "章节二",
        "章节三",
    ]

    # 单步撤销恢复原名及 active_scope.label
    session.undo()
    assert [m.title for m in session.chapters] == ["章节四", "开场访谈", "章节一", "章节二"]
    assert session.get_active_scope()["label"] == "章节四"


def test_save_chapters_refreshes_active_scope_by_id_or_bounds(chapters_env):
    client, _app, session, headers, _tmp, _media = chapters_env
    session.set_chapters(
        [ChapterMark(id="c1", start=100.0, end=500.0, title="章节一")],
        label="建章",
        duration=3600.0,
    )
    # 锁定 range 形态作用域（无 chapter_id，仅起止时间吻合）
    session.set_active_scope(
        {
            "kind": "chapter",
            "chapter_id": "",
            "label": "章节一",
            "start": 100.0,
            "end": 500.0,
            "start_tc": "01:40",
            "end_tc": "08:20",
            "range_tc": "01:40–08:20",
        }
    )

    resp = client.post(
        "/api/chapters",
        headers=headers,
        json={
            "marks": [{"id": "c1", "start": 100.0, "end": 500.0, "title": "高潮对话"}],
            "label": "重命名章节",
        },
    )
    assert resp.status_code == 200
    body = resp.json()
    assert body["scope_refreshed"] is True
    assert body["active_scope"]["label"] == "高潮对话"
    assert body["active_scope"]["chapter_id"] == "c1"
