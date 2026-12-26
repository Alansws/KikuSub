"""Phase 4: 按条数均衡静音自动分章、重叠截断、LRU 防驱逐与并行拦截测试。"""

from __future__ import annotations

from pathlib import Path

from fastapi.testclient import TestClient

from core.chapters import ChapterMark, auto_split_chapters
from core.subtitles import SubtitleCue
from server.app import create_app
from server.config import ServerConfig


def _build(tmp_path: Path) -> tuple[TestClient, dict, object, object]:
    cfg = ServerConfig(
        token="secret",
        output_dir=tmp_path / "out",
        settings_path=tmp_path / "settings.json",
    )
    app = create_app(cfg)
    client = TestClient(app)
    headers = {"Authorization": "Bearer secret", "X-Kikusub-Session": "split-test"}
    session = app.state.sessions.get_or_create_ephemeral("split-test")
    return client, headers, session, app


def test_auto_split_balanced_counts_and_never_cuts_inside_cue():
    # 构造 2 小时非均匀密度字幕：前 30 分钟密集，后 90 分钟稀疏，带明显静音空档
    cues: list[SubtitleCue] = []
    t = 5.0
    for i in range(600):
        cues.append(SubtitleCue(start=t, end=t + 2.0, text=f"c-{i}"))
        if (i + 1) % 100 == 0:
            t += 20.0  # 18 秒静音空档
        else:
            t += 2.5 if i < 300 else 15.0

    marks, meta = auto_split_chapters(cues, duration=7200.0, parts=6, prefix="P")
    assert meta["parts"] == 6
    assert meta["degraded"] is False
    assert meta["max_duration_s"] == round(max(ch["duration_s"] for ch in meta["chapters"]), 3)
    assert meta["max_duration_s"] > 0
    counts = [ch["cue_count"] for ch in meta["chapters"]]
    assert sum(counts) == 600
    assert max(counts) - min(counts) <= 600 * 0.15

    # 确保任何切点都不落在某条 cue 内部
    for ch in meta["chapters"][:-1]:
        cut = ch["end"]
        for c in cues:
            assert not (c.start < cut < c.end), f"切点 {cut} 拦腰切断了 [{c.start}, {c.end}]"


def test_auto_split_truncates_existing_crossing_chapter_and_degrades_safely():
    # 无缝重叠字幕（gap <= 0）
    overlap_cues = [
        SubtitleCue(start=100.0 + i * 2.0, end=100.0 + i * 2.0 + 3.0, text=f"ov-{i}")
        for i in range(10)
    ]
    existing = [ChapterMark(id="old-1", start=0.0, end=150.0, title="旧章节")]
    marks, meta = auto_split_chapters(
        overlap_cues,
        duration=200.0,
        start_s=100.0,
        end_s=140.0,
        parts=2,
        existing_marks=existing,
    )
    old = next(m for m in marks if m.id == "old-1")
    assert old.end == 100.0  # 自动截断到 start_s，零重叠
    assert meta["parts"] == 2

    # len(cues) < parts 安全降级
    few = [SubtitleCue(start=1.0, end=2.0, text="only-one")]
    _, meta2 = auto_split_chapters(few, duration=100.0, parts=6)
    assert meta2["degraded"] is True
    assert meta2["parts"] == 1


def test_auto_split_route_and_blocked_in_parallel_and_lru_protection(tmp_path):
    client, headers, session, app = _build(tmp_path)
    session.review_cues = [
        SubtitleCue(start=i * 10.0, end=i * 10.0 + 2.0, text=f"line-{i}")
        for i in range(20)
    ]

    r = client.post(
        "/api/chapters/auto-split",
        headers=headers,
        json={"parts": 4, "prefix": "P", "dry_run": False},
    )
    assert r.status_code == 200
    body = r.json()
    assert body["parts"] == 4
    assert body["max_duration_s"] == round(max(ch["duration_s"] for ch in body["chapters"]), 3)
    assert len(body["prompts"]) == 4
    assert "--lease <lease_id>" in body["prompts"][0]

    # 认领 P1 后 auto-split 必须被前置守卫 409 拦截
    r_claim = client.post("/api/chapters/claim", headers=headers, json={"chapter": "P1"})
    assert r_claim.status_code == 200
    r_blocked = client.post(
        "/api/chapters/auto-split",
        headers=headers,
        json={"parts": 2, "dry_run": True},
    )
    assert r_blocked.status_code == 409
    assert r_blocked.json()["code"] == "PARALLEL_MODE_LOCKED"

    # LRU _busy_project_ids 保护
    from types import SimpleNamespace
    from server.routes_session import _busy_project_ids

    session.project_id = "proj-active-lease"
    fake_req = SimpleNamespace(
        app=SimpleNamespace(
            state=SimpleNamespace(
                jobs=SimpleNamespace(active_jobs=lambda: []),
                projects=SimpleNamespace(all=lambda: [session]),
            )
        )
    )
    assert "proj-active-lease" in _busy_project_ids(fake_req)
