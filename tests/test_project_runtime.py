"""Step 2.1 单元测试：ProjectStore 运行时底座、LRU 淘汰与透明热加载。"""

from __future__ import annotations

from pathlib import Path

from core.project_registry import ProjectRegistry
from core.subtitles import SubtitleCue
from server.project_runtime import ProjectStore


def test_open_project_reuses_session_and_hot_loads_after_lru_evict(tmp_path: Path) -> None:
    out = tmp_path / "outputs"
    out.mkdir()
    reg = ProjectRegistry(out)
    store = ProjectStore(reg, output_dir=out, max_loaded=2)

    media_a = tmp_path / "a.wav"
    media_b = tmp_path / "b.wav"
    media_c = tmp_path / "c.wav"
    media_a.write_bytes(b"aaa")
    media_b.write_bytes(b"bbb")
    media_c.write_bytes(b"ccc")

    sess_a, _ = store.open_project(media_a)
    pid_a = sess_a.project_id
    sess_a.replace_review([SubtitleCue(start=0.0, end=1.0, text="first line")], label="edit")
    # 再次打开 A 必须返回同一实例，绝不重置
    sess_a2, rep_a2 = store.open_project(media_a)
    assert sess_a2 is sess_a
    assert rep_a2["reused"] is True

    # 打开 B（设为 active）和 C，触发 LRU 淘汰（max_loaded=2）
    sess_b, _ = store.open_project(media_b, active_project_id="")
    pid_b = sess_b.project_id
    sess_c, _ = store.open_project(media_c, active_project_id=pid_b, busy_project_ids={pid_b})
    pid_c = sess_c.project_id

    # A 应被淘汰且已同步刷盘；B 活跃、C 刚打开不应被淘汰
    assert store.peek(pid_a) is None
    assert store.peek(pid_b) is not None
    assert store.peek(pid_c) is not None
    assert (reg.project_dir(pid_a) / "workspace.json").is_file()

    # 通过 get(pid_a) 透明热加载，字幕完整恢复
    reloaded_a = store.get(pid_a)
    assert reloaded_a is not None
    assert len(reloaded_a.review_cues) == 1
    assert reloaded_a.review_cues[0].text == "first line"


def test_open_project_api_returns_complete_media_info_with_real_mediastore(
    tmp_path: Path, monkeypatch
) -> None:
    import server.media as media_mod
    from fastapi.testclient import TestClient
    from server.app import create_app
    from server.config import ServerConfig

    out = tmp_path / "outputs"
    out.mkdir()
    media = tmp_path / "ep01.wav"
    media.write_bytes(b"RIFF0000WAVE")

    monkeypatch.setattr(
        media_mod,
        "_ffprobe_json",
        lambda _p: {
            "format": {"duration": "42.5"},
            "streams": [{"codec_type": "audio", "codec_name": "pcm_s16le", "channels": 2}],
        },
    )

    app = create_app(
        ServerConfig(token="tok-rt", output_dir=out, settings_path=tmp_path / "settings.json")
    )
    headers = {"Authorization": "Bearer tok-rt"}
    with TestClient(app) as client:
        r1 = client.post("/api/projects/open", json={"path": str(media)}, headers=headers)
        assert r1.status_code == 200, r1.text
        body1 = r1.json()
        m1 = body1["media"]
        assert isinstance(m1["id"], str) and len(m1["id"]) > 0
        assert isinstance(m1["duration"], (int, float)) and m1["duration"] == 42.5
        assert m1["has_video"] is False
        assert m1["monitor_visual"] == "video"

        # 再次打开走内存复用分支，仍返回完整 media 字段
        r2 = client.post("/api/projects/open", json={"path": str(media)}, headers=headers)
        assert r2.status_code == 200, r2.text
        m2 = r2.json()["media"]
        assert m2["id"] == m1["id"]
        assert m2["duration"] == 42.5


def test_migrated_audio_project_cover_restored_and_proxy_written_to_project_dir(
    tmp_path: Path, monkeypatch
) -> None:
    import json
    import server.media as media_mod
    from core import proxy
    from fastapi.testclient import TestClient
    from server.app import create_app
    from server.config import ServerConfig

    out = tmp_path / "outputs"
    out.mkdir()
    work_dir = tmp_path / "drama"
    work_dir.mkdir()
    media = work_dir / "track01.wav"
    media.write_bytes(b"RIFF0000WAVE")
    cover1 = work_dir / "cover1.jpg"
    cover1.write_bytes(b"jpg-1")
    cover2 = work_dir / "cover2.png"
    cover2.write_bytes(b"png-2")

    # 迁移前旧版监看封面指针
    proxy.write_monitor_source(media, cover1, out)

    monkeypatch.setattr(
        media_mod,
        "_ffprobe_json",
        lambda _p: {
            "format": {"duration": "18.0"},
            "streams": [{"codec_type": "audio", "codec_name": "pcm_s16le", "channels": 2}],
        },
    )

    app = create_app(
        ServerConfig(token="tok-cov", output_dir=out, settings_path=tmp_path / "settings.json")
    )
    headers = {"Authorization": "Bearer tok-cov"}
    with TestClient(app) as client:
        opened = client.post("/api/projects/open", json={"path": str(media)}, headers=headers)
        assert opened.status_code == 200, opened.text
        body = opened.json()
        pid = body["project_id"]
        m = body["media"]
        assert m["monitor_visual"] == "image"
        assert m["proxy_ready"] is True
        assert Path(m["monitor_path"]).resolve() == cover1.resolve()

        pdir = out / "projects" / pid
        monitor_file = pdir / "monitor.json"
        assert monitor_file.is_file()

        # 通过 POST /api/media/{id}/proxy 写入新封面，必须落盘到 projects/<project_id>/monitor.json
        upd = client.post(
            f"/api/media/{m['id']}/proxy",
            json={"path": str(cover2), "fit": "cover"},
            headers=headers,
        )
        assert upd.status_code == 200, upd.text
        m_upd = upd.json()
        assert m_upd["monitor_visual"] == "image"
        assert m_upd["monitor_fit"] == "cover"
        assert m_upd["proxy_ready"] is True
        assert Path(m_upd["monitor_path"]).resolve() == cover2.resolve()

        persisted = json.loads(monitor_file.read_text(encoding="utf-8"))
        assert Path(persisted["source"]).resolve() == cover2.resolve()


def test_workspace_sync_job_progress_updates_background_capsule_on_import_page() -> None:
    repo_root = Path(__file__).resolve().parents[1]
    src = (repo_root / "desktop" / "renderer" / "src" / "lib" / "workspaceSync.svelte.ts").read_text(
        encoding="utf-8"
    )
    assert "if (ev.type === 'job_progress') {" in src
    assert "if (evPid && evPid !== activePid) {" in src
    assert "if (evPid && activePid && evPid !== activePid)" not in src


def test_drop_clears_matching_active_project_id(tmp_path: Path) -> None:
    out = tmp_path / "outputs"
    out.mkdir()
    reg = ProjectRegistry(out)
    store = ProjectStore(reg, output_dir=out, max_loaded=2)
    media = tmp_path / "a.wav"
    media.write_bytes(b"aaa")
    sess, _ = store.open_project(media)
    pid = sess.project_id
    store.active_project_id = pid
    store.drop(pid)
    assert store.active_project_id == ""
    assert store.peek(pid) is None


def test_evict_idle_protects_store_active_project_id_without_arg(tmp_path: Path) -> None:
    out = tmp_path / "outputs"
    out.mkdir()
    reg = ProjectRegistry(out)
    store = ProjectStore(reg, output_dir=out, max_loaded=1)
    media_a = tmp_path / "a.wav"
    media_b = tmp_path / "b.wav"
    media_a.write_bytes(b"aaa")
    media_b.write_bytes(b"bbb")

    sess_a, _ = store.open_project(media_a)
    pid_a = sess_a.project_id
    store.active_project_id = pid_a
    # 手动塞入第二个工程模拟超出 max_loaded
    sess_b, _ = store.open_project(media_b, active_project_id=pid_a)
    pid_b = sess_b.project_id
    assert store.peek(pid_a) is not None
    assert store.peek(pid_b) is not None

    # 不传 active_project_id 也绝不淘汰 store.active_project_id
    evicted = store.evict_idle_if_needed()
    assert pid_a not in evicted
    assert store.peek(pid_a) is not None


def test_open_project_with_max_loaded_1_protects_both_active_and_newly_opened(
    tmp_path: Path,
) -> None:
    out = tmp_path / "outputs"
    out.mkdir()
    reg = ProjectRegistry(out)
    store = ProjectStore(reg, output_dir=out, max_loaded=1)
    media_a = tmp_path / "a.wav"
    media_b = tmp_path / "b.wav"
    media_a.write_bytes(b"aaa")
    media_b.write_bytes(b"bbb")

    sess_a, _ = store.open_project(media_a)
    pid_a = sess_a.project_id
    store.active_project_id = pid_a

    sess_b, _ = store.open_project(media_b, active_project_id=pid_a)
    pid_b = sess_b.project_id

    assert store.peek(pid_a) is sess_a
    assert store.peek(pid_b) is sess_b
    assert not sess_a.persister._stopped
    assert not sess_b.persister._stopped


def test_evict_idle_aborts_if_session_edited_during_flush(
    tmp_path: Path, monkeypatch
) -> None:
    out = tmp_path / "outputs"
    out.mkdir()
    reg = ProjectRegistry(out)
    store = ProjectStore(reg, output_dir=out, max_loaded=1)
    media_a = tmp_path / "a.wav"
    media_b = tmp_path / "b.wav"
    media_a.write_bytes(b"aaa")
    media_b.write_bytes(b"bbb")

    sess_a, _ = store.open_project(media_a)
    pid_a = sess_a.project_id
    sess_b, _ = store.open_project(media_b, active_project_id=sess_a.project_id)
    pid_b = sess_b.project_id

    # 模拟在刷盘期间 sess_a 被并发编辑（推进 workspace_revision）
    persister_cls = type(sess_a.persister)
    orig_flush = persister_cls.flush

    def _concurrent_edit_flush(self_p):
        res = orig_flush(self_p)
        if self_p is sess_a.persister:
            sess_a.replace_review([SubtitleCue(start=0.0, end=1.0, text="concurrent edit")], label="edit")
        return res

    monkeypatch.setattr(persister_cls, "flush", _concurrent_edit_flush)
    evicted = store.evict_idle_if_needed(active_project_id=pid_b)
    assert pid_a not in evicted
    assert store.peek(pid_a) is sess_a
    assert not sess_a.persister._stopped
