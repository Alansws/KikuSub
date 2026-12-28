"""Phase 1: 后端核心并发控制、Undo 原子性、Actor 隔离、持久化锁与租约防驱逐测试。"""

from __future__ import annotations

import threading
import time
from pathlib import Path

import pytest

pytest.importorskip("fastapi")

from fastapi.testclient import TestClient  # noqa: E402

from core.chapters import ChapterMark  # noqa: E402
from core.subtitles import SubtitleCue  # noqa: E402
from server import workspace as workspace_mod  # noqa: E402
from server.app import create_app  # noqa: E402
from server.config import ServerConfig  # noqa: E402
from server.project_runtime import ProjectStore  # noqa: E402
from server.sessions import Session  # noqa: E402
from server.uncertain_ops import set_uncertain, toggle_uncertain  # noqa: E402
from server.workspace import WorkspacePersister  # noqa: E402

TOKEN = "concurrency-token"


def _build(tmp_path: Path) -> tuple[TestClient, dict[str, str], Session, object]:
    cfg = ServerConfig(
        token=TOKEN,
        output_dir=tmp_path / "out",
        settings_path=tmp_path / "settings.json",
    )
    app = create_app(cfg)
    client = TestClient(app)
    headers = {"Authorization": f"Bearer {TOKEN}", "X-Kikusub-Session": "conc-test"}
    session = app.state.sessions.get_or_create_ephemeral("conc-test")
    session.chapters = [ChapterMark(id="ch-p1", start=0.0, end=100.0, title="P1")]
    session.review_cues = [
        SubtitleCue(start=1.0, end=2.0, text="一"),
        SubtitleCue(start=2.0, end=3.0, text="二"),
    ]
    return client, headers, session, app


def test_undo_redo_jump_blocked_atomically_under_active_lease(tmp_path: Path) -> None:
    """并行分章租约激活时，undo/redo/jump 抛 409 且不修改游标、字幕或留下空基线。"""
    client, headers, session, _ = _build(tmp_path)
    # 历史为空时，undo 被拒绝也不得留下「起始状态」基线
    assert session.history == []
    assert session.history_cursor == -1
    session.chapter_leases.claim("ch-p1", "P1", start=0.0, end=100.0, owner="agent-a")

    r_empty = client.post("/api/cues/undo", headers=headers)
    assert r_empty.status_code == 409
    assert r_empty.json()["code"] == "PARALLEL_MODE_LOCKED"
    assert session.history == []
    assert session.history_cursor == -1

    # 释放租约，建立两步历史后再加租约验证 undo / redo / jump 都不改游标与字幕
    session.chapter_leases.release(all_leases=True)
    session.update_cue(0, 1.0, 2.0, "改1", label="修改1")
    session.update_cue(0, 1.0, 2.0, "改2", label="修改2")
    assert session.undo() == "修改2"
    cursor_before = session.history_cursor
    texts_before = [c.text for c in session.review_cues]

    session.chapter_leases.claim("ch-p1", "P1", start=0.0, end=100.0, owner="agent-a")

    for path, body in (
        ("/api/cues/undo", {}),
        ("/api/cues/redo", {}),
        ("/api/cues/history/jump", {"index": 0}),
    ):
        resp = client.post(path, headers=headers, json=body)
        assert resp.status_code == 409, path
        assert resp.json()["code"] == "PARALLEL_MODE_LOCKED", path
        assert session.history_cursor == cursor_before
        assert [c.text for c in session.review_cues] == texts_before


def test_coalesce_does_not_merge_across_different_actors(tmp_path: Path) -> None:
    """不同 actor 在 3s 窗口内改同一条字幕不合并；同 actor 连续改仍会合并。"""
    client, headers, session, _ = _build(tmp_path)
    user_h = {**headers}
    agent_h = {**headers, "X-Kikusub-Actor": "cli"}

    assert client.patch("/api/cues/0", headers=user_h, json={"text": "u1"}).status_code == 200
    assert client.patch("/api/cues/0", headers=user_h, json={"text": "u2"}).status_code == 200
    after_same = [item["seq"] for item in session.history_items() if item["seq"] > 0]
    assert len(after_same) == 2  # 起始状态 + 合并后的 user 编辑

    assert client.patch("/api/cues/0", headers=agent_h, json={"text": "a1"}).status_code == 200
    after_agent = [item["seq"] for item in session.history_items() if item["seq"] > 0]
    assert len(after_agent) == 3  # 必须新增独立 seq，不得吞并 user 步骤
    assert session.history[-1].actor == "agent"
    assert session.history[-2].actor == "user"


def test_persister_flush_serializes_concurrent_writes(tmp_path: Path, monkeypatch) -> None:
    """两个线程并发 flush 时，旧快照不得在后写阶段覆盖新快照。"""
    out = tmp_path / "out"
    media = tmp_path / "demo.mp4"
    media.write_bytes(b"mp4")
    session = Session(id="s-flush")
    session.media_path = str(media)
    session.media_key = "k1"
    session.review_cues = [SubtitleCue(start=0.0, end=1.0, text="OLD")]
    persister = WorkspacePersister(session, out)

    real_save = workspace_mod.save_workspace
    first_entered = threading.Event()
    release_first = threading.Event()
    write_order: list[str] = []

    def tracked_save(path, payload):
        first_text = payload["cues"][0]["text"]
        write_order.append(first_text)
        if first_text == "OLD" and not first_entered.is_set():
            first_entered.set()
            release_first.wait(timeout=2.0)
        return real_save(path, payload)

    monkeypatch.setattr(workspace_mod, "save_workspace", tracked_save)

    t1 = threading.Thread(target=persister.flush)
    t1.start()
    assert first_entered.wait(timeout=2.0)

    session.review_cues = [SubtitleCue(start=0.0, end=1.0, text="NEW")]
    t2 = threading.Thread(target=persister.flush)
    t2.start()
    time.sleep(0.05)
    # _io_lock 串行化后，t2 在 t1 结束前不得进入 save_workspace
    assert write_order == ["OLD"]
    release_first.set()
    t1.join(timeout=2.0)
    t2.join(timeout=2.0)
    assert write_order == ["OLD", "NEW"]
    loaded = workspace_mod.load_workspace(persister.path())
    assert loaded["cues"][0]["text"] == "NEW"


def test_set_track_pref_schedules_instead_of_sync_flush(tmp_path: Path, monkeypatch) -> None:
    """set_track_pref 并发写入不撕裂，只调用 schedule() 而不同步 flush()。"""
    client, headers, session, _ = _build(tmp_path)
    media = tmp_path / "m.mp4"
    media.write_bytes(b"m")
    session.media_path = str(media)
    session.media_key = "mk"
    persister = WorkspacePersister(session, tmp_path / "out")
    session.persister = persister

    calls: list[str] = []
    orig_schedule = WorkspacePersister.schedule
    orig_flush = WorkspacePersister.flush

    def spy_schedule(self):
        calls.append("schedule")
        return orig_schedule(self)

    def spy_flush(self):
        calls.append("flush")
        return orig_flush(self)

    monkeypatch.setattr(WorkspacePersister, "schedule", spy_schedule)
    monkeypatch.setattr(WorkspacePersister, "flush", spy_flush)
    try:
        r = client.post(
            "/api/session/track-pref",
            headers=headers,
            json={"track_pref": {"track": "zh", "lang": "zh-Hans"}, "playhead": 12.5},
        )
        assert r.status_code == 200
        assert r.json() == {"track_pref": {"track": "zh", "lang": "zh-Hans"}, "playhead": 12.5}
        assert calls == ["schedule"]
        assert orig_flush(persister) is True
        persister.stop(flush=False)
        saved = workspace_mod.load_workspace(persister.path())
        assert saved["playhead"] == 12.5
        assert saved["track_pref"] == {"track": "zh", "lang": "zh-Hans"}
    finally:
        persister.stop(flush=False)


def test_uncertain_ops_enforce_parallel_lease_lock(tmp_path: Path) -> None:
    """并行分章锁定下 set_uncertain / toggle_uncertain 均抛 PARALLEL_MODE_LOCKED。"""
    _, _, session, _ = _build(tmp_path)
    cue_id = session.review_cues[0].id
    session.chapter_leases.claim("ch-p1", "P1", start=0.0, end=100.0, owner="agent-a")

    for fn in (
        lambda: set_uncertain(session, [cue_id]),
        lambda: toggle_uncertain(session, 0, on=True),
    ):
        with pytest.raises(Exception) as exc_info:
            fn()
        assert getattr(exc_info.value, "code", "") == "PARALLEL_MODE_LOCKED"


def test_evict_idle_skips_sessions_with_active_chapter_leases(tmp_path: Path) -> None:
    """LRU 驱逐不得淘汰持有活跃章节租约的工程；租约过期后可正常淘汰。"""
    from core.project_registry import ProjectRegistry

    registry = ProjectRegistry(tmp_path / "out")
    store = ProjectStore(registry, output_dir=tmp_path / "out", max_loaded=1)
    s1 = Session(id="p1", project_id="p1")
    s1.updated_at = 1.0
    s1.chapters = [ChapterMark(id="ch-p1", start=0.0, end=10.0, title="P1")]
    s2 = Session(id="p2", project_id="p2")
    s2.updated_at = 2.0
    with store._lock:
        store._projects["p1"] = s1
        store._projects["p2"] = s2

    s1.chapter_leases.claim("ch-p1", "P1", start=0.0, end=10.0, owner="agent-a", ttl_s=0.08)
    assert store.evict_idle_if_needed(active_project_id="p2", busy_project_ids=set()) == []
    assert "p1" in store._projects

    time.sleep(0.1)
    evicted = store.evict_idle_if_needed(active_project_id="p2", busy_project_ids=set())
    assert evicted == ["p1"]
    assert "p1" not in store._projects
