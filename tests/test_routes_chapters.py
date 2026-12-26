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


def test_three_chapters_with_four_internal_points_keep_counts_and_no_point_coverage(chapters_env):
    """3 章 + 内部 4 时刻点：章节数仍为 3、导出仍 3 段，时刻点不算覆盖率。"""
    client, _app, session, headers, _tmp, _media = chapters_env
    session.set_chapters(
        [
            ChapterMark(id="c1", start=0.0, end=600.0, title="章节一"),
            ChapterMark(id="p1", start=100.0, end=None, title="时刻点A"),
            ChapterMark(id="c2", start=600.0, end=1200.0, title="章节二"),
            ChapterMark(id="p2", start=700.0, end=None, title="时刻点B"),
            ChapterMark(id="p3", start=900.0, end=None, title="时刻点C"),
            ChapterMark(id="c3", start=1200.0, end=1800.0, title="章节三"),
            ChapterMark(id="p4", start=1500.0, end=None, title="时刻点D"),
        ],
        label="3 章 + 4 时刻点",
        duration=3600.0,
    )
    resp = client.get("/api/chapters", headers=headers)
    assert resp.status_code == 200
    data = resp.json()
    assert data["chapter_count"] == 3
    assert data["point_count"] == 4
    # 兼容既有字段：count 仍是标记总条数
    assert data["count"] == 7
    assert [(c["start"], c["end"], c["title"]) for c in data["chapters"]] == [
        (0.0, 600.0, "章节一"),
        (600.0, 1200.0, "章节二"),
        (1200.0, 1800.0, "章节三"),
    ]
    by_id = {m["id"]: m for m in data["marks"]}
    for pid in ("p1", "p2", "p3", "p4"):
        assert by_id[pid]["end"] is None
        # 时刻点不再计算区间覆盖率，也不充作章节
        assert by_id[pid]["coverage"] == {}
    assert "cue_count" in by_id["c1"]["coverage"]
    # 空白段只按区间章节计算：1800→3600 是唯一 ≥30s 的未覆盖段
    assert [(g["start"], g["end"]) for g in data["uncovered_gaps"]] == [(1800.0, 3600.0)]


def test_cross_chapter_cue_and_qa_owner_start_only(chapters_env):
    """跨章字幕与跨章 QA 严格按起点归属前章，且空章 translation_summary 不回落全片。"""
    from core import qa as qa_core
    from core.audit import write_audit_payload
    from core.subtitles import SubtitleCue

    client, _app, session, headers, _tmp, media = chapters_env

    assert client.post(
        "/api/chapters",
        headers=headers,
        json={
            "marks": [
                {"id": "c1", "start": 0.0, "end": 100.0, "title": "P1"},
                {"id": "c2", "start": 100.0, "end": 200.0, "title": "P2"},
            ]
        },
    ).status_code == 200

    # 场景 A：仅一条跨界字幕 [99.5, 101.0)
    session.review_cues = [SubtitleCue(start=99.5, end=101.0, text="跨界台詞")]
    r_ch = client.get("/api/chapters", headers=headers)
    assert r_ch.status_code == 200
    by_title = {c["title"]: c for c in r_ch.json()["chapters"]}
    assert by_title["P1"]["coverage"]["cue_count"] == 1
    assert by_title["P1"]["coverage"]["missing_count"] == 1
    assert by_title["P2"]["coverage"]["cue_count"] == 0
    assert by_title["P2"]["coverage"]["missing_count"] == 0
    assert by_title["P2"]["coverage"]["stale_count"] == 0
    assert sum(c["coverage"]["cue_count"] for c in r_ch.json()["chapters"]) == 1

    r_qa_p1 = client.get("/api/qa?chapter=P1", headers=headers)
    assert r_qa_p1.status_code == 200
    assert r_qa_p1.json()["scope"]["cue_count"] == 1

    r_qa_p2 = client.get("/api/qa?chapter=P2", headers=headers)
    assert r_qa_p2.status_code == 200
    assert r_qa_p2.json()["scope"]["cue_count"] == 0
    assert r_qa_p2.json()["items"] == []

    r_final_p2 = client.get("/api/qa/final?chapter=P2", headers=headers)
    assert r_final_p2.status_code == 200
    final_p2 = r_final_p2.json()
    assert final_p2["checks"]["translation_and_style"]["translation_missing"] == 0
    assert final_p2["checks"]["timeline"]["error_count"] == 0
    assert final_p2["checks"]["pending_qa"]["total"] == 0

    # 场景 B：仅跨章 QA [99.5, 101.0)（移除字幕以免触发 >=30% 覆盖去重）
    session.review_cues = []
    session.review_source = {"kind": "transcribe", "name": "asr"}
    raw_qa = qa_core.make_audit_payload(
        media.name,
        [{"id": "qa-p1-edge", "kind": "coverage", "start": 99.5, "end": 101.0, "text": ""}],
        {},
        1,
        0,
        1,
        None,
        phase="done",
    )
    write_audit_payload(media, raw_qa, project_dir=session.project_dir or None)
    session.set_qa_payload(raw_qa, bump=False)

    r_ch_b = client.get("/api/chapters", headers=headers)
    assert r_ch_b.status_code == 200
    by_title_b = {c["title"]: c for c in r_ch_b.json()["chapters"]}
    assert by_title_b["P1"]["coverage"]["qa_pending"] == 1
    assert by_title_b["P2"]["coverage"]["qa_pending"] == 0

    r_qa_p2_b = client.get("/api/qa?chapter=P2", headers=headers)
    assert r_qa_p2_b.status_code == 200
    assert r_qa_p2_b.json()["items"] == []

    r_final_p2_b = client.get("/api/qa/final?chapter=P2", headers=headers)
    assert r_final_p2_b.status_code == 200
    assert r_final_p2_b.json()["checks"]["pending_qa"]["total"] == 0

