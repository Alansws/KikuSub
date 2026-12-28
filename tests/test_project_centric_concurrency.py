"""Phase 6 · Step 6.1: 工程中心化并发、迁移、隐私与冷启动集成回归测试。"""

from __future__ import annotations

import json
import time
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from core import audit as audit_store
from core import report_v2 as report_v2_store
from core import sidecar
from core.project_migration import migrate_legacy_project_if_needed
from core.project_registry import ProjectRegistry
from server.app import ServerConfig, create_app
from server.jobs import JobConflict
from tools.kikusub import cli_common

TOKEN = "tok-prj-conc"


def _make_client(tmp_path: Path) -> tuple[TestClient, object]:
    out = tmp_path / "outputs"
    out.mkdir(parents=True, exist_ok=True)
    app = create_app(
        ServerConfig(
            token=TOKEN,
            output_dir=out,
            settings_path=tmp_path / "settings.json",
        )
    )
    return TestClient(app), app


def _auth(project_id: str = "") -> dict[str, str]:
    h = {"Authorization": f"Bearer {TOKEN}"}
    if project_id:
        h["X-Kikusub-Project"] = project_id
    return h


def _make_media(path: Path, content: bytes) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(content)
    return path


def test_scenario_1_parallel_different_projects_and_same_filename_isolation(tmp_path: Path) -> None:
    """场景 1：异工程并行 + 两个不同目录下同名 TRACK1.wav 提案零碰撞。"""
    client, _app = _make_client(tmp_path)
    media_a = _make_media(tmp_path / "album1" / "TRACK1.wav", b"audio-album-1")
    media_b = _make_media(tmp_path / "album2" / "TRACK1.wav", b"audio-album-2")

    with client:
        res_a = client.post("/api/projects/open", json={"path": str(media_a), "focus_gui": False}, headers=_auth())
        assert res_a.status_code == 200
        pid_a = res_a.json()["project_id"]

        res_b = client.post("/api/projects/open", json={"path": str(media_b), "focus_gui": True}, headers=_auth())
        assert res_b.status_code == 200
        pid_b = res_b.json()["project_id"]
        assert pid_a != pid_b

        # CLI 锁定 prj_A 修改字幕与提案
        r_cues_a = client.post(
            "/api/cues",
            json={"cues": [{"start": 0.0, "end": 1.0, "text": "A 工程第一句"}], "label": "cli-a"},
            headers={**_auth(pid_a), "X-Kikusub-Actor": "cli"},
        )
        assert r_cues_a.status_code == 200

        # GUI 停留在 prj_B 修改字幕与提案
        r_cues_b = client.post(
            "/api/cues",
            json={"cues": [{"start": 0.0, "end": 1.5, "text": "B 工程第一句"}], "label": "gui-b"},
            headers=_auth(pid_b),
        )
        assert r_cues_b.status_code == 200

        # 各自读取，完全隔离
        got_a = client.get("/api/cues", headers=_auth(pid_a)).json()
        got_b = client.get("/api/cues", headers=_auth(pid_b)).json()
        assert [c["text"] for c in got_a["cues"]] == ["A 工程第一句"]
        assert [c["text"] for c in got_b["cues"]] == ["B 工程第一句"]

        # 验证两个同名 TRACK1.wav 提案目录相互独立
        prop_a = client.post(
            "/api/ai/proposal",
            json={
                "kind": "polish",
                "proposal": {
                    "version": 1,
                    "kind": "polish",
                    "src_lang": "ja",
                    "source": {"count": 1, "digest": got_a["digest"]},
                    "items": [{"i": 1, "before": "A 工程第一句", "after": "A 工程润色"}],
                },
            },
            headers=_auth(pid_a),
        )
        prop_b = client.post(
            "/api/ai/proposal",
            json={
                "kind": "polish",
                "proposal": {
                    "version": 1,
                    "kind": "polish",
                    "src_lang": "ja",
                    "source": {"count": 1, "digest": got_b["digest"]},
                    "items": [{"i": 1, "before": "B 工程第一句", "after": "B 工程润色"}],
                },
            },
            headers=_auth(pid_b),
        )
        assert prop_a.status_code == 201
        assert prop_b.status_code == 201
        assert prop_a.json()["path"] != prop_b.json()["path"]
        assert pid_a in prop_a.json()["path"]
        assert pid_b in prop_b.json()["path"]


def test_scenario_2_same_project_realtime_collaboration_and_ws_project_id(tmp_path: Path) -> None:
    """场景 2：同工程双端实时协同（共享唯一 Session、历史单调递增、WS 必带 project_id）。"""
    client, app = _make_client(tmp_path)
    media_a = _make_media(tmp_path / "collab_a.wav", b"collab-a")

    with client:
        res_a = client.post("/api/projects/open", json={"path": str(media_a), "focus_gui": False}, headers=_auth())
        pid_a = res_a.json()["project_id"]

        # CLI 写入 prj_A
        r1 = client.post(
            "/api/cues",
            json={"cues": [{"start": 0.0, "end": 1.0, "text": "第一版"}], "label": "cli-1"},
            headers={**_auth(pid_a), "X-Kikusub-Actor": "cli"},
        )
        assert r1.status_code == 200

        # GUI 切回 prj_A
        res_focus = client.post("/api/projects/open", json={"path": str(media_a), "focus_gui": True}, headers=_auth())
        assert res_focus.status_code == 200
        assert res_focus.json()["project_id"] == pid_a
        assert app.state.projects.active_project_id == pid_a

        sess_gui = app.state.projects.get(pid_a)
        sess_cli = app.state.projects.get(pid_a)
        assert sess_gui is sess_cli
        hist_before = len(sess_gui.history)

        # CLI 继续写入，历史栈单调递增
        r2 = client.post(
            "/api/cues",
            json={"cues": [{"start": 0.0, "end": 1.0, "text": "第二版"}], "label": "cli-2"},
            headers={**_auth(pid_a), "X-Kikusub-Actor": "cli"},
        )
        assert r2.status_code == 200
        assert len(sess_gui.history) > hist_before
        assert [c.text for c in sess_gui.review_cues] == ["第二版"]

        st = client.get("/api/workspace/status", headers=_auth(pid_a)).json()
        assert st["project_id"] == pid_a
        assert st["active_project_id"] == pid_a


def test_scenario_3_legacy_migration_backup_and_failure_safety(tmp_path: Path) -> None:
    """场景 3：旧工程懒迁移 + D2 校验归档 + 校验失败原地不动。"""
    out = tmp_path / "outputs"
    out.mkdir(parents=True, exist_ok=True)
    media = _make_media(tmp_path / "legacy.wav", b"legacy-media-bytes")
    stem = media.stem
    key = sidecar.media_identity(media)

    # 预置旧散落文件（含无 {key} 的 {stem}.qa.json）
    ws_old = out / f"{stem}.{key}.workspace.json"
    ws_old.write_text(json.dumps({"version": 1, "cues": [{"start": 0.0, "end": 1.0, "text": "旧工程台词"}]}), "utf-8")
    qa_old = out / f"{stem}.qa.json"
    qa_old.write_text(json.dumps({"version": 1, "media_identity": key, "items": [{"id": "q1", "status": "pending"}]}), "utf-8")
    (out / "modes").mkdir(parents=True, exist_ok=True)
    mode_old = out / "modes" / f"{stem}.{key}.mode.json"
    mode_old.write_text(json.dumps({"mode": "sensitive"}), "utf-8")

    reg = ProjectRegistry(out)
    entry = reg.resolve_or_create(media)
    pdir = reg.project_dir(entry.project_id)

    res = migrate_legacy_project_if_needed(out, media, entry.project_id, reg)
    assert res["migrated"] is True
    assert (pdir / "workspace.json").is_file()
    assert (pdir / "qa.json").is_file()
    assert (pdir / "mode.json").is_file()
    # 独占旧文件已移入 _legacy_migrated_backup/<project_id>/
    assert not ws_old.exists()
    assert not qa_old.exists()
    assert (out / "_legacy_migrated_backup" / entry.project_id / ws_old.name).is_file()

    # 二次调用幂等
    res2 = migrate_legacy_project_if_needed(out, media, entry.project_id, reg)
    assert res2["migrated"] is False

    # 模拟损坏 JSON 校验失败：原文件保持不动
    bad_media = _make_media(tmp_path / "bad_legacy.wav", b"bad-legacy")
    bad_key = sidecar.media_identity(bad_media)
    bad_ws = out / f"{bad_media.stem}.{bad_key}.workspace.json"
    bad_ws.write_text("{corrupt-json", "utf-8")
    bad_entry = reg.resolve_or_create(bad_media)
    migrate_legacy_project_if_needed(out, bad_media, bad_entry.project_id, reg)
    assert bad_ws.is_file()


def test_scenario_4_sensitive_cross_project_screenshot_blocked(tmp_path: Path) -> None:
    """场景 4：GUI 停留在敏感模式工程 B、CLI 指向标准模式工程 A 时，ui.screenshot 必须被拦截。"""
    client, _app = _make_client(tmp_path)
    media_a = _make_media(tmp_path / "std_a.wav", b"std-a")
    media_b = _make_media(tmp_path / "sens_b.wav", b"sens-b")

    with client:
        pid_a = client.post("/api/projects/open", json={"path": str(media_a), "focus_gui": False}, headers=_auth()).json()["project_id"]
        pid_b = client.post("/api/projects/open", json={"path": str(media_b), "focus_gui": True}, headers=_auth()).json()["project_id"]

        # 将工程 B 设为敏感模式（GUI 当前聚焦 B）
        r_mode = client.post("/api/session/mode", json={"mode": "sensitive"}, headers=_auth(pid_b))
        assert r_mode.status_code == 200

        # CLI 指向标准工程 A 调用 ui.screenshot，必须被拦截（403）
        r_shot = client.post(
            "/api/ui/command",
            json={"action": "ui.screenshot", "params": {}},
            headers={**_auth(pid_a), "X-Kikusub-Actor": "cli"},
        )
        assert r_shot.status_code in (403, 409)


def test_scenario_5_relink_purge_isolation_and_409_message(tmp_path: Path) -> None:
    """场景 5：O(1) Relink（含 QA/Report 读回）、跨工程 Purge 隔离与带工程名的 409 提示。"""
    client, app = _make_client(tmp_path)
    media_a = _make_media(tmp_path / "work_a.wav", b"work-a-bytes")
    media_b = _make_media(tmp_path / "work_b.wav", b"work-b-bytes")
    media_c = _make_media(tmp_path / "work_c.wav", b"work-c-bytes")

    with client:
        pid_a = client.post("/api/projects/open", json={"path": str(media_a), "focus_gui": False}, headers=_auth()).json()["project_id"]
        pid_b = client.post("/api/projects/open", json={"path": str(media_b), "focus_gui": False}, headers=_auth()).json()["project_id"]
        pid_c = client.post("/api/projects/open", json={"path": str(media_c), "focus_gui": True}, headers=_auth()).json()["project_id"]

        pdir_a = app.state.project_registry.project_dir(pid_a)
        audit_store.write_audit_payload(
            str(media_a),
            json.dumps({"items": [{"id": "qa1", "status": "pending"}]}),
            project_dir=pdir_a,
        )
        report_v2_store.save_run_receipt(
            app.state.config.output_dir,
            str(media_a),
            {"job_id": "j1", "summary": "ok"},
            project_dir=pdir_a,
        )

        # 重命名原片并 relink
        renamed_a = tmp_path / "work_a_renamed.wav"
        media_a.rename(renamed_a)
        r_relink = client.post(
            "/api/media/relink",
            json={"old_path": str(media_a), "new_path": str(renamed_a)},
            headers=_auth(),
        )
        assert r_relink.status_code == 200
        assert r_relink.json()["ok"] is True
        relinked_entry = app.state.project_registry.find_by_media_path(str(renamed_a))
        assert relinked_entry is not None and relinked_entry.project_id == pid_a

        # Relink 后 QA 与 Report 仍可无损读回
        qa_loaded = audit_store.load_audit_payload(str(renamed_a), project_dir=pdir_a)
        rep_loaded = report_v2_store.load_run_receipt(app.state.config.output_dir, str(renamed_a), project_dir=pdir_a)
        assert qa_loaded is not None and len(json.loads(qa_loaded).get("items") or []) == 1
        assert rep_loaded is not None and rep_loaded.get("summary") == "ok"

        # 模拟 prj_A 正在运行任务：purge prj_C 成功，purge prj_A 被 409 拦截，且 JobConflict 含 prj_A 工程名
        rec = app.state.jobs._launch(
            "transcribe",
            "work_a_renamed.wav",
            pid_a,
            None,
            project_id=pid_a,
            media_name="work_a_renamed.wav",
            media_path=str(renamed_a),
        )
        try:
            r_purge_c = client.post("/api/projects/purge", json={"project_id": pid_c, "mode": "reset"}, headers=_auth())
            assert r_purge_c.status_code == 200

            r_purge_a = client.post("/api/projects/purge", json={"project_id": pid_a, "mode": "reset"}, headers=_auth())
            assert r_purge_a.status_code == 409

            with pytest.raises(JobConflict) as exc_info:
                app.state.jobs._launch(
                    "transcribe",
                    "work_b.wav",
                    pid_b,
                    None,
                    project_id=pid_b,
                    media_name="work_b.wav",
                    media_path=str(media_b),
                )
            assert "work_a_renamed.wav" in str(exc_info.value)
        finally:
            rec.status = "done"
            rec.finished_at = time.time()


def test_scenario_6_lru_eviction_hot_load_and_cold_start_cli(tmp_path: Path) -> None:
    """场景 6：LRU 淘汰与热加载 + 冷启动 active_project_id 为空时 CLI 正常连接。"""
    client, app = _make_client(tmp_path)
    app.state.projects.max_loaded = 4

    with client:
        pids: list[str] = []
        for idx in range(10):
            m = _make_media(tmp_path / f"ep_{idx:02d}.wav", f"ep-{idx}".encode())
            res = client.post("/api/projects/open", json={"path": str(m), "focus_gui": (idx == 9)}, headers=_auth())
            assert res.status_code == 200
            pids.append(res.json()["project_id"])

        # 最早的工程已被淘汰出内存，但通过 X-Kikusub-Project 请求可透明热加载，不报 404
        assert app.state.projects.peek(pids[0]) is None
        r_hot = client.get("/api/cues", headers=_auth(pids[0]))
        assert r_hot.status_code == 200
        assert app.state.projects.peek(pids[0]) is not None

        # 验证冷启动 active_project_id 为空时 cli_common.connect(..., require_project=False) 不抛 EXIT_NOT_RUNNING
        app.state.projects.active_project_id = ""
        rt_file = tmp_path / "runtime.json"
        rt_file.write_text(
            json.dumps({"port": 19999, "token": TOKEN, "pid": 999999, "active_project_id": ""}),
            "utf-8",
        )
        with pytest.MonkeyPatch.context() as mp:
            mp.setattr(cli_common, "_pid_alive", lambda pid: True)
            mp.setattr(cli_common.Client, "get", lambda self, path, **kw: {"ok": True})
            cli = cli_common.connect(str(rt_file), require_project=False)
            assert cli.project_id == ""
            with pytest.raises(cli_common.CliError) as exc_info:
                cli_common.connect(str(rt_file), require_project=True)
            assert exc_info.value.code == cli_common.EXIT_NOT_RUNNING


def test_scenario_7_dual_slot_cross_project_parallel_and_guards(tmp_path: Path) -> None:
    """场景 7：compute + io 双槽跨工程/同工程并发、后台任务胶囊、LRU 保护与 Purge 409。"""
    client, app = _make_client(tmp_path)
    media_a = _make_media(tmp_path / "slot_a.wav", b"slot-a-bytes")
    media_b = _make_media(tmp_path / "slot_b.wav", b"slot-b-bytes")
    media_c = _make_media(tmp_path / "slot_c.wav", b"slot-c-bytes")

    with client:
        pid_a = client.post("/api/projects/open", json={"path": str(media_a), "focus_gui": False}, headers=_auth()).json()["project_id"]
        pid_b = client.post("/api/projects/open", json={"path": str(media_b), "focus_gui": False}, headers=_auth()).json()["project_id"]
        pid_c = client.post("/api/projects/open", json={"path": str(media_c), "focus_gui": True}, headers=_auth()).json()["project_id"]

        rec_a = app.state.jobs._launch(
            "transcribe",
            "slot_a.wav",
            pid_a,
            None,
            project_id=pid_a,
            media_name="slot_a.wav",
            media_path=str(media_a),
        )
        rec_b = app.state.jobs._launch(
            "ai-polish",
            "slot_b.wav",
            pid_b,
            None,
            project_id=pid_b,
            media_name="slot_b.wav",
            media_path=str(media_b),
        )
        rec_a2 = None
        try:
            # 切到工程 C 看 workspace/status：background_jobs 同时包含 A(compute) 与 B(io)
            ws_c = client.get("/api/workspace/status", headers=_auth(pid_c))
            assert ws_c.status_code == 200
            bg = ws_c.json()["background_jobs"]
            assert len(bg) == 2
            assert {item["project_id"]: item["slot"] for item in bg} == {
                pid_a: "compute",
                pid_b: "io",
            }

            # /api/projects 返回各自的 running_job_kind 与 running_jobs
            projs = client.get("/api/projects", headers=_auth()).json()["items"]
            by_pid = {it["project_id"]: it for it in projs if it.get("project_id")}
            assert by_pid[pid_a]["running_job_kind"] == "transcribe"
            assert by_pid[pid_a]["running_jobs"][0]["slot"] == "compute"
            assert by_pid[pid_b]["running_job_kind"] == "ai-polish"
            assert by_pid[pid_b]["running_jobs"][0]["slot"] == "io"

            # LRU 淘汰保护：即使 max_loaded=1，正在跑 compute 的 A 与跑 io 的 B 都不会被淘汰
            app.state.projects.max_loaded = 1
            evicted = app.state.projects.evict_idle_if_needed(
                active_project_id=pid_c,
                busy_project_ids={pid_a, pid_b},
            )
            assert pid_a not in evicted and pid_b not in evicted
            assert app.state.projects.peek(pid_a) is not None
            assert app.state.projects.peek(pid_b) is not None

            # Purge 保护：正在跑 ai-polish 的 B 返回 409，空闲的 C 返回 200
            assert client.post("/api/projects/purge", json={"project_id": pid_b, "mode": "reset"}, headers=_auth()).status_code == 409
            assert client.post("/api/projects/purge", json={"project_id": pid_c, "mode": "reset"}, headers=_auth()).status_code == 200

            # 同工程双槽并行：释放 B 后给 A 再起一个 io 任务，workspace_status.active_jobs 长度为 2 且主胶囊为 compute
            app.state.jobs._finish(rec_b, "done")
            rec_b = None
            rec_a2 = app.state.jobs._launch(
                "ai-polish",
                "slot_a.wav",
                pid_a,
                None,
                project_id=pid_a,
                media_name="slot_a.wav",
                media_path=str(media_a),
            )
            ws_a = client.get("/api/workspace/status", headers=_auth(pid_a)).json()
            assert len(ws_a["active_jobs"]) == 2
            assert ws_a["active_job"]["slot"] == "compute"
        finally:
            if rec_a is not None:
                app.state.jobs._finish(rec_a, "done")
            if rec_b is not None:
                app.state.jobs._finish(rec_b, "done")
            if rec_a2 is not None:
                app.state.jobs._finish(rec_a2, "done")


def test_workspace_persister_concurrent_flush_no_tear(tmp_path: Path) -> None:
    """并发修改 session.review_cues/translations 与 persister.flush()，零异常且 cues/translations 长度一致。"""
    import threading
    from core.subtitles import SubtitleCue
    from server.sessions import Session, TranslationTrack
    from server.workspace import WorkspacePersister

    out = tmp_path / "outputs"
    pdir = out / "projects" / "prj_conc"
    pdir.mkdir(parents=True, exist_ok=True)
    media = _make_media(tmp_path / "conc.wav", b"conc-bytes")

    sess = Session(id="prj_conc", project_id="prj_conc", project_dir=str(pdir), media_path=str(media), media_key="k1")
    persister = WorkspacePersister(sess, out)
    sess.persister = persister

    errors: list[Exception] = []
    stop_flag = threading.Event()

    def writer() -> None:
        try:
            for i in range(60):
                n = (i % 5) + 1
                cues = [SubtitleCue(start=float(j), end=float(j + 1), text=f"cue-{i}-{j}") for j in range(n)]
                with sess.lock:
                    sess.review_cues = cues
                    sess.translations["zh-CN"] = TranslationTrack(
                        lang="zh-CN",
                        texts=[f"tr-{i}-{j}" for j in range(n)],
                        base=[f"cue-{i}-{j}" for j in range(n)],
                    )
        except Exception as exc:  # noqa: BLE001
            errors.append(exc)
        finally:
            stop_flag.set()

    def flusher() -> None:
        try:
            while not stop_flag.is_set():
                persister.flush()
                ws_file = pdir / "workspace.json"
                if ws_file.is_file():
                    data = json.loads(ws_file.read_text(encoding="utf-8"))
                    cues_len = len(data.get("cues") or [])
                    for tr in (data.get("translations") or {}).values():
                        assert len(tr.get("texts") or []) == cues_len
        except Exception as exc:  # noqa: BLE001
            errors.append(exc)

    t1 = threading.Thread(target=writer)
    t2 = threading.Thread(target=flusher)
    t1.start()
    t2.start()
    t1.join(timeout=10.0)
    t2.join(timeout=10.0)
    assert not errors
    assert persister.last_error == ""
    persister.stop(flush=False)


def test_workspace_status_includes_local_batch_alongside_compute_job(tmp_path: Path) -> None:
    """同工程同时有 JobManager 任务与 local_batch 时，active_jobs 均可见且 local_batch 无伪造 slot。"""
    client, app = _make_client(tmp_path)
    media = _make_media(tmp_path / "lb_ep.wav", b"lb-ep-bytes")

    with client:
        pid = client.post(
            "/api/projects/open",
            json={"path": str(media), "focus_gui": True},
            headers=_auth(),
        ).json()["project_id"]
        lb_id = "lb-test-1"
        from server.routes_ai_local import _local_batch_runtime

        _lb_lock, lb_state = _local_batch_runtime(app)
        lb_state["active"] = {
            "id": lb_id,
            "kind": "local_polish",
            "status": "running",
            "percent": 40,
            "stage": "批 2/5",
            "done_batches": 2,
            "total_batches": 5,
            "project_id": pid,
            "session_id": pid,
            "media_name": "lb_ep.wav",
            "media_path": str(media),
        }

        try:
            # 仅 local_batch 时 active_job 与 active_jobs 都指向它，且不伪造 slot
            ws_only = client.get("/api/workspace/status", headers=_auth(pid))
            assert ws_only.status_code == 200
            body_only = ws_only.json()
            assert body_only["active_job"]["id"] == lb_id
            assert body_only["active_job"]["kind"] == "local_polish"
            assert "slot" not in body_only["active_job"]
            assert body_only["active_jobs"][0]["job_id"] == lb_id
            assert body_only["active_jobs"][0]["done_batches"] == 2

            # 再并发一条 JobManager compute 任务：两者均在 active_jobs，active_job 为 compute 任务
            rec = app.state.jobs._launch(
                "transcribe",
                "lb_ep.wav",
                pid,
                None,
                project_id=pid,
                media_name="lb_ep.wav",
                media_path=str(media),
            )
            try:
                ws_both = client.get("/api/workspace/status", headers=_auth(pid))
                assert ws_both.status_code == 200
                body_both = ws_both.json()
                assert body_both["active_job"]["id"] == rec.id
                ids = [j["id"] for j in body_both["active_jobs"]]
                assert rec.id in ids and lb_id in ids
                lb_entry = next(j for j in body_both["active_jobs"] if j["id"] == lb_id)
                assert lb_entry["job_id"] == lb_id
                assert "slot" not in lb_entry
            finally:
                app.state.jobs._finish(rec, "cancelled")
        finally:
            lb_state.pop("active", None)
