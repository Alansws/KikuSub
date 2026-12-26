"""Phase 4: 词表并发幂等 upsert、conflict_candidates 透传与 GUI 整表保存不丢失测试。"""

from __future__ import annotations

import threading
from pathlib import Path

from fastapi.testclient import TestClient

from core.subtitles import SubtitleCue
from server.app import create_app
from server.config import ServerConfig


def _build(tmp_path: Path) -> tuple[TestClient, dict, object]:
    cfg = ServerConfig(
        token="secret",
        output_dir=tmp_path / "out",
        settings_path=tmp_path / "settings.json",
    )
    app = create_app(cfg)
    client = TestClient(app)
    headers = {"Authorization": "Bearer secret", "X-Kikusub-Session": "gloss-par"}
    session = app.state.sessions.get_or_create_ephemeral("gloss-par")
    session.media_path = str(tmp_path / "show" / "ep01.mp4")
    session.review_cues = [SubtitleCue(start=1.0, end=2.0, text="カンナ")]
    return client, headers, session


def test_glossary_upsert_idempotent_conflict_and_full_save_preserves_conflicts(tmp_path):
    client, headers, _ = _build(tmp_path)

    # 1. 首次追加
    r1 = client.post(
        "/api/glossary/upsert",
        headers=headers,
        json={"canonical": "カンナ", "target": "环奈", "aliases": ["甘夏"]},
    )
    assert r1.status_code == 200
    assert r1.json()["status"] == "added"

    # 2. 同名同译 + 新别名 -> merged_aliases，不重复
    r2 = client.post(
        "/api/glossary/upsert",
        headers=headers,
        json={"canonical": "カンナ", "target": "环奈", "aliases": ["栞菜"]},
    )
    assert r2.status_code == 200
    assert r2.json()["status"] == "merged_aliases"
    assert r2.json()["count"] == 1
    assert set(r2.json()["entity"]["aliases"]) == {"甘夏", "栞菜"}

    # 3. 同名异译 -> 不覆盖原译，记录 conflict_candidates 并给 warning
    r3 = client.post(
        "/api/glossary/upsert",
        headers=headers,
        json={"canonical": "カンナ", "target": "神奈"},
    )
    assert r3.status_code == 200
    b3 = r3.json()
    assert b3["status"] == "conflict"
    assert "环奈" in b3["warning"] and "神奈" in b3["warning"]
    assert b3["entity"]["target"] == "环奈"
    assert b3["entity"]["conflict_candidates"] == ["神奈"]
    assert b3["conflict_count"] == 1

    # 4. GUI 整表保存 POST /api/glossary 不剥离 conflict_candidates
    cur = client.get("/api/glossary", headers=headers).json()["entities"]
    r_save = client.post("/api/glossary", headers=headers, json={"entities": cur})
    assert r_save.status_code == 200
    reloaded = client.get("/api/glossary", headers=headers).json()["entities"]
    assert reloaded[0]["conflict_candidates"] == ["神奈"]

    # 5. match_dst_as_canonical 兼容 existing_dst_target
    r_dst = client.post(
        "/api/glossary/upsert",
        headers=headers,
        json={"canonical": "神菜", "target": "カンナ", "match_dst_as_canonical": True},
    )
    assert r_dst.status_code == 200
    assert r_dst.json()["status"] == "merged_aliases"
    assert "神菜" in r_dst.json()["entity"]["aliases"]

    # 6. src == dst / target="" 保留原译名
    r_same = client.post(
        "/api/glossary/upsert",
        headers=headers,
        json={"canonical": "カンナ", "target": ""},
    )
    assert r_same.status_code == 200
    assert r_same.json()["entity"]["target"] == "环奈"


def test_glossary_upsert_concurrent_threads_no_lost_entries(tmp_path):
    client, headers, _ = _build(tmp_path)
    errors: list[str] = []

    def worker(i: int) -> None:
        try:
            for j in range(5):
                r = client.post(
                    "/api/glossary/upsert",
                    headers=headers,
                    json={"canonical": f"キャラ{i}_{j}", "target": f"角色{i}_{j}"},
                )
                assert r.status_code == 200, r.text
        except Exception as exc:  # noqa: BLE001
            errors.append(str(exc))

    threads = [threading.Thread(target=worker, args=(i,)) for i in range(6)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    assert not errors
    entities = client.get("/api/glossary", headers=headers).json()["entities"]
    assert len(entities) == 30
