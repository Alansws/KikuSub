"""Phase 1: 并行分章锁区引擎、章内 1..N 寻址与非并行兼容回归测试。"""

from __future__ import annotations

from fastapi.testclient import TestClient

from core.chapters import ChapterMark
from core.subtitles import SubtitleCue
from server.app import create_app
from server.config import ServerConfig


def _build_client(tmp_path) -> tuple[TestClient, dict, object]:
    cfg = ServerConfig(
        token="secret",
        output_dir=tmp_path / "out",
        settings_path=tmp_path / "settings.json",
    )
    app = create_app(cfg)
    client = TestClient(app)
    headers = {"Authorization": "Bearer secret", "X-Kikusub-Session": "par-test"}
    session = app.state.sessions.get_or_create_ephemeral("par-test")
    session.chapters = [
        ChapterMark(id="ch-p1", start=0.0, end=100.0, title="P1"),
        ChapterMark(id="ch-p2", start=100.0, end=200.0, title="P2"),
        ChapterMark(id="ch-p3", start=200.0, end=300.0, title="P3"),
    ]
    session.review_cues = [
        SubtitleCue(start=10.0, end=15.0, text="P1-1"),
        SubtitleCue(start=95.0, end=105.0, text="P1-cross"),  # 跨越 100.0 边界，只归属 P1
        SubtitleCue(start=102.0, end=108.0, text="あー、P2-1"),
        SubtitleCue(start=120.0, end=125.0, text="P2-2"),
        SubtitleCue(start=150.0, end=155.0, text="んー、P2-3"),
    ]
    return client, headers, session


def test_cross_boundary_cue_belongs_only_to_previous_chapter(tmp_path):
    client, headers, _ = _build_client(tmp_path)
    r1 = client.get("/api/cues", params={"chapter": "P1"}, headers=headers)
    r2 = client.get("/api/cues", params={"chapter": "P2"}, headers=headers)
    assert r1.status_code == 200 and r2.status_code == 200
    d1, d2 = r1.json(), r2.json()
    assert [c["text"] for c in d1["cues"]] == ["P1-1", "P1-cross"]
    assert [c["local_index"] for c in d1["cues"]] == [1, 2]
    assert [c["index"] for c in d1["cues"]] == [1, 2]
    assert d1["total_count"] == 5 and d1["chapter_count"] == 2

    assert [c["text"] for c in d2["cues"]] == ["あー、P2-1", "P2-2", "んー、P2-3"]
    assert [c["local_index"] for c in d2["cues"]] == [1, 2, 3]
    assert [c["index"] for c in d2["cues"]] == [3, 4, 5]
    assert d2["total_count"] == 5 and d2["chapter_count"] == 3


def test_p2_batch_ops_survive_p1_count_change(tmp_path):
    client, headers, session = _build_client(tmp_path)
    p2_snap = client.get("/api/cues", params={"chapter": "P2"}, headers=headers).json()
    p2_digest = p2_snap["chapter_digest"]

    # P1 先删除 1 条并插入 2 条，改变全局条数与 P2 的全局偏移
    r_p1 = client.post(
        "/api/cues/batch-ops",
        headers=headers,
        json={
            "chapter": "P1",
            "ops": [
                {"op": "delete", "indices": [1]},
                {"op": "insert", "start": 20.0, "end": 22.0, "text": "P1-new1", "after": 0},
                {"op": "insert", "start": 30.0, "end": 32.0, "text": "P1-new2", "after": 0},
            ],
        },
    )
    assert r_p1.status_code == 200
    assert r_p1.json()["count_after"] == 6

    # P2 使用变更前的章内 1..3 与 chapter_digest 提交合并与章首插入
    r_p2 = client.post(
        "/api/cues/batch-ops",
        headers=headers,
        json={
            "chapter": "P2",
            "expected_digest": p2_digest,
            "ops": [
                {"op": "merge", "indices": [2, 3], "text": "P2-merged"},
                {"op": "insert", "start": 100.5, "end": 101.5, "text": "P2-head", "after": 0},
            ],
        },
    )
    assert r_p2.status_code == 200
    body = r_p2.json()
    assert body["chapter"] == "P2"
    assert body["chapter_count_before"] == 3
    assert body["chapter_count_after"] == 3
    assert body["undo_label"].startswith("[P2]")

    p2_after = [c.text for c in session.review_cues if 100.0 <= c.start < 200.0]
    assert p2_after == ["P2-head", "あー、P2-1", "P2-merged"]


def test_insert_after_zero_with_delete_first_and_empty_chapter(tmp_path):
    client, headers, session = _build_client(tmp_path)

    # P2 同时删第 1 条并在 after=0 插章首
    r = client.post(
        "/api/cues/batch-ops",
        headers=headers,
        json={
            "chapter": "P2",
            "ops": [
                {"op": "delete", "indices": [1]},
                {"op": "insert", "start": 100.2, "end": 101.0, "text": "P2-replaced-head", "after": 0},
            ],
        },
    )
    assert r.status_code == 200
    assert [c.text for c in session.review_cues if 100.0 <= c.start < 200.0] == [
        "P2-replaced-head",
        "P2-2",
        "んー、P2-3",
    ]
    # P1 未受影响
    assert [c.text for c in session.review_cues if 0.0 <= c.start < 100.0] == ["P1-1", "P1-cross"]

    # P3 原为空章，insert.after=0 应按 start 有序插在 P3 位置
    r_p3 = client.post(
        "/api/cues/batch-ops",
        headers=headers,
        json={
            "chapter": "P3",
            "ops": [{"op": "insert", "start": 210.0, "end": 215.0, "text": "P3-first", "after": 0}],
        },
    )
    assert r_p3.status_code == 200
    assert session.review_cues[-1].text == "P3-first"


def test_batch_ops_rejects_out_of_bounds_index_and_time(tmp_path):
    client, headers, _ = _build_client(tmp_path)

    r_idx = client.post(
        "/api/cues/batch-ops",
        headers=headers,
        json={"chapter": "P2", "ops": [{"op": "delete", "indices": [4]}]},
    )
    assert r_idx.status_code == 422

    r_time = client.post(
        "/api/cues/batch-ops",
        headers=headers,
        json={
            "chapter": "P2",
            "ops": [{"op": "insert", "start": 50.0, "end": 55.0, "text": "bad", "after": 0}],
        },
    )
    assert r_time.status_code == 422


def test_clean_fillers_chapter_local_and_legacy_global_compat(tmp_path):
    client, headers, session = _build_client(tmp_path)
    # 给 P1 也加一条带语气词的，确保边界隔离
    session.review_cues[0] = SubtitleCue(start=10.0, end=15.0, text="あー、P1-1")

    # 1. 并行章内模式（chapter_local=True）：传章内 0 基下标 0、2，越界 3 应 422
    r_oob = client.post(
        "/api/cues/clean-fillers",
        headers=headers,
        json={"chapter": "P2", "chapter_local": True, "indices": [3], "dry_run": True},
    )
    assert r_oob.status_code == 422

    r_local = client.post(
        "/api/cues/clean-fillers",
        headers=headers,
        json={"chapter": "P2", "chapter_local": True, "indices": [0], "dry_run": False},
    )
    assert r_local.status_code == 200
    body = r_local.json()
    assert body["chapter_local"] is True
    assert body["range"] == {"from": 1, "to": 3}
    assert body["applied_indices"] == [0]
    assert body["undo_label"].startswith("[P2]")
    assert session.review_cues[0].text == "あー、P1-1"  # P1 未动
    assert session.review_cues[2].text == "P2-1"  # P2 第 1 条已清
    assert session.review_cues[4].text == "んー、P2-3"  # P2 第 3 条未选

    # 2. 非并行单章兼容回归（chapter_local=False 且无 lease）：传全局 0 基下标 4
    r_legacy = client.post(
        "/api/cues/clean-fillers",
        headers=headers,
        json={"chapter": "P2", "indices": [4], "dry_run": False},
    )
    assert r_legacy.status_code == 200
    legacy_body = r_legacy.json()
    assert legacy_body.get("chapter_local") is not True
    assert legacy_body["applied_indices"] == [4]
    assert session.review_cues[4].text == "P2-3"
