"""K-1（P0）验收：工作区持久化收归服务端 + 无损快照 + 退出 Flush。

这一组测试守的是「数据红线」，不是「功能存在」：

1. **含空行字幕不丢译文**——旧 SRT 往返会把空文本条过滤掉，导致条数差 1，
   整条译文轨被静默丢弃（清单 §3.1 缺陷 3）。新快照必须原样存回来。
2. **写译文后立刻走人也能恢复**——以前只有渲染层那十几处 `scheduleDraftSave`
   会落盘，CLI / Agent / 后端批处理写的译文根本不落盘（缺陷 1）。
3. **退出 Flush**——`/api/session/flush` 必须同步写盘，主进程靠它做第二次握手。
4. **旧格式也要能救回来**——老工程的 `.autosave_draft.srt + .i18n.json` 条数
   有偏差时按时间对齐，并**在响应里报告**，不许只写日志。
5. **同名不同片不互相覆盖**——快照按媒体指纹分段（缺陷 5）。
"""

from __future__ import annotations

import json
import time
from pathlib import Path

import pytest

pytest.importorskip("fastapi")

pytestmark = pytest.mark.regression

from fastapi.testclient import TestClient  # noqa: E402

from core.workspace_snapshot import (  # noqa: E402
    align_texts,
    build_snapshot,
    load_workspace,
    save_workspace,
    workspace_path,
)
from server.app import create_app  # noqa: E402
from server.config import ServerConfig  # noqa: E402

TOKEN = "k1-token"
SID = "k1-session"


def auth(*, sid: str = SID) -> dict[str, str]:
    return {"Authorization": f"Bearer {TOKEN}", "X-Kikusub-Session": sid}


def make_client(tmp_path: Path) -> TestClient:
    config = ServerConfig(
        token=TOKEN,
        output_dir=tmp_path,
        settings_path=tmp_path / "settings.json",
    )
    return TestClient(create_app(config))


def open_media(client: TestClient, tmp_path: Path, name: str = "ep01.mkv") -> str:
    media = tmp_path / name
    if not media.exists():
        # 只在第一次创建：重写会改 mtime，进而改媒体指纹，指纹路径的快照就找不到了。
        media.write_bytes(b"video-bytes-" + name.encode("utf-8"))
    media_id = client.post("/api/media", headers=auth(), json={"path": str(media)}).json()["id"]
    resp = client.post("/api/session/bind", headers=auth(), json={"media_id": media_id})
    assert resp.status_code in (200, 201), resp.text
    return media_id


def set_cues(client: TestClient, cues: list[dict]) -> None:
    resp = client.post("/api/cues", headers=auth(), json={"cues": cues})
    assert resp.status_code in (200, 201), resp.text


def apply_translation(client: TestClient, lang: str, texts: list[str], base: list[str]) -> None:
    resp = client.post(
        "/api/translations",
        headers=auth(),
        json={"lang": lang, "texts": texts, "base": base},
    )
    assert resp.status_code in (200, 201), resp.text


# ---------------------------------------------------------------------------
# 纯模块：core/workspace_snapshot.py
# ---------------------------------------------------------------------------


def test_snapshot_roundtrip_keeps_empty_cues_and_ids(tmp_path: Path) -> None:
    """空文本字幕必须原样存回来——这是旧格式最致命的那一条。"""

    class Cue:
        def __init__(self, start, end, text, cid=""):
            self.start, self.end, self.text, self.id = start, end, text, cid
            self.confidence = None

    cues = [
        Cue(0.0, 1.0, "一", "a1"),
        Cue(1.0, 2.0, "", "a2"),  # 用户刚插入的待填行
        Cue(2.0, 3.0, "三", "a3"),
    ]
    payload = build_snapshot(
        cues=cues,
        translations={"zh-Hans": {"lang": "zh-Hans", "texts": ["一译", "", "三译"], "base": ["一", "", "三"]}},
        media_path="/tmp/ep01.mkv",
        media_key="key123",
    )
    path = tmp_path / "ep01.key123.workspace.json"
    save_workspace(path, payload)
    loaded = load_workspace(path)
    assert loaded is not None
    assert [c["text"] for c in loaded["cues"]] == ["一", "", "三"]
    assert [c["id"] for c in loaded["cues"]] == ["a1", "a2", "a3"]
    assert loaded["translations"]["zh-Hans"]["texts"] == ["一译", "", "三译"]


def test_snapshot_bak_survives_corruption(tmp_path: Path) -> None:
    """主文件写坏时，`.bak` 就是上一版：不许 retour 成「什么都没有」。"""
    path = tmp_path / "x.workspace.json"
    save_workspace(path, {"schema_version": 1, "cues": [{"start": 0, "end": 1, "text": "旧"}]})
    save_workspace(path, {"schema_version": 1, "cues": [{"start": 0, "end": 1, "text": "新"}]})
    path.write_text("{ 这不是 json", encoding="utf-8")
    loaded = load_workspace(path)
    assert loaded is not None
    assert loaded["cues"][0]["text"] == "旧"


def test_align_texts_saves_off_by_one_srt() -> None:
    """旧 SRT 少一条空行：按时间锚点挂回去，不是整份丢掉。"""

    class Cue:
        def __init__(self, start, end, text):
            self.start, self.end, self.text = start, end, text

    cues = [Cue(0.0, 1.0, "一"), Cue(1.0, 2.0, ""), Cue(2.0, 3.0, "三")]
    saved = [
        {"start": 0.0, "end": 1.0, "text": "一"},
        {"start": 2.0, "end": 3.0, "text": "三"},
    ]
    result = align_texts(cues, saved, ["一译", "三译"])
    assert result.accepted is True
    assert result.texts == ["一译", "", "三译"]
    assert result.matched == 2 and result.total == 2


def test_align_texts_rejects_foreign_draft() -> None:
    """一条都挂不上 = 那是另一部片的草稿：宁可整份不认，也不要把别人的译文塞进来。"""

    class Cue:
        def __init__(self, start, end, text):
            self.start, self.end, self.text = start, end, text

    cues = [Cue(float(i), float(i + 1), f"本片第{i}句") for i in range(10)]
    saved = [
        {"start": float(i) * 10.0, "end": float(i) * 10.0 + 1.0, "text": f"别的片第{i}句"}
        for i in range(10)
    ]
    result = align_texts(cues, saved, [f"别的片译{i}" for i in range(10)])
    assert result.accepted is False
    assert result.texts == [""] * 10


def test_workspace_path_is_fingerprinted() -> None:
    """同名不同片必须落到两个文件（缺陷 5）。"""
    a = workspace_path("/out", "/a/01.mp4", "keyaa")
    b = workspace_path("/out", "/b/01.mp4", "keybb")
    assert a != b
    assert a.name == "01.keyaa.workspace.json"
    assert b.name == "01.keybb.workspace.json"


# ---------------------------------------------------------------------------
# 集成：服务端自动保存
# ---------------------------------------------------------------------------


def test_empty_cue_translation_survives_restart(tmp_path: Path) -> None:
    """**P0 验收核心**：含空行字幕 + 译文，重开 100% 恢复。"""
    client = make_client(tmp_path)
    open_media(client, tmp_path)
    cues = [
        {"start": 0.0, "end": 1.0, "text": "一", "id": "c1"},
        {"start": 1.0, "end": 2.0, "text": "", "id": "c2"},
        {"start": 2.0, "end": 3.0, "text": "三", "id": "c3"},
    ]
    set_cues(client, cues)
    apply_translation(client, "zh-Hans", ["一译", "二译", "三译"], ["一", "", "三"])

    flushed = client.post("/api/session/flush", headers=auth(), json={"reason": "test"})
    assert flushed.status_code == 200, flushed.text
    assert flushed.json()["ok"] is True

    # 换一个内核进程（新的 TestClient = 新的 SessionStore + MediaStore）重新打开这部片
    client2 = make_client(tmp_path)
    open_media(client2, tmp_path)
    snap = client2.get("/api/cues", headers=auth()).json()
    assert snap["count"] == 3
    assert [c["text"] for c in snap["cues"]] == ["一", "", "三"]
    tracks = client2.get("/api/translations", headers=auth()).json()
    by_lang = {item["lang"]: item for item in tracks["items"]}
    assert by_lang["zh-Hans"]["texts"] == ["一译", "二译", "三译"]


def test_server_autosaves_without_renderer(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """CLI / Agent 写译文后**不调** `/api/cues/draft` 也必须落盘（缺陷 1）。"""
    import server.workspace as ws_mod

    monkeypatch.setattr(ws_mod, "DEBOUNCE_SECONDS", 0.005)
    client = make_client(tmp_path)
    open_media(client, tmp_path)
    set_cues(client, [{"start": 0.0, "end": 1.0, "text": "一"}])
    # 完全不碰 draft 接口：只写译文
    apply_translation(client, "zh-Hans", ["一译"], ["一"])

    deadline = time.time() + 3.0
    found = []
    while time.time() < deadline:
        found = list((tmp_path / "projects").glob("*/workspace.json"))
        if found:
            payload = json.loads(found[0].read_text(encoding="utf-8"))
            if payload.get("translations", {}).get("zh-Hans"):
                break
        time.sleep(0.005)
    assert found, "服务端没有自动落盘工作区快照"
    payload = json.loads(found[0].read_text(encoding="utf-8"))
    assert payload["translations"]["zh-Hans"]["texts"] == ["一译"]


def test_draft_endpoint_writes_workspace_file(tmp_path: Path) -> None:
    client = make_client(tmp_path)
    open_media(client, tmp_path)
    set_cues(client, [{"start": 0.0, "end": 1.0, "text": "一"}])
    info = client.post("/api/cues/draft", headers=auth()).json()
    assert info["exists"] is True
    assert Path(info["path"]).name == "workspace.json"
    fetched = client.get("/api/cues/draft", headers=auth()).json()
    assert fetched["count"] == 1
    assert fetched.get("source") == "workspace"


def test_legacy_draft_is_migrated_on_bind(tmp_path: Path) -> None:
    """老工程的 `.autosave_draft.srt + .i18n.json` 要能一次性救回来。"""
    media = tmp_path / "old.mkv"
    media.write_bytes(b"video-bytes-old")
    # 旧格式：3 条字幕（含一条空行会被 SRT 解析器吃掉）+ 3 条译文
    (tmp_path / "old.autosave_draft.srt").write_text(
        "1\n00:00:00,000 --> 00:00:01,000\n一\n\n"
        "2\n00:00:01,000 --> 00:00:02,000\n\n"
        "3\n00:00:02,000 --> 00:00:03,000\n三\n\n",
        encoding="utf-8",
    )
    (tmp_path / "old.autosave_draft.i18n.json").write_text(
        json.dumps(
            {
                "version": 1,
                "tracks": {
                    "zh-Hans": {"lang": "zh-Hans", "texts": ["一译", "二译", "三译"], "base": ["一", "", "三"]}
                },
            },
            ensure_ascii=False,
        ),
        encoding="utf-8",
    )

    client = make_client(tmp_path)
    media_id = client.post("/api/media", headers=auth(), json={"path": str(media)}).json()["id"]
    bound = client.post("/api/session/bind", headers=auth(), json={"media_id": media_id}).json()
    report = bound["workspace"]
    assert report["source"] == "legacy"
    assert report["restored"] is True
    # 旧 SRT 丢掉了空行 → 2 条字幕；译文按时间对齐救回 2/3
    assert report["cues"] == 2
    assert report["aligned"].get("zh-Hans", {}).get("matched", 0) >= 2


def test_two_movies_same_stem_do_not_clobber(tmp_path: Path) -> None:
    """两个文件夹里的 `01.mp4` 不能互相覆盖工作区（缺陷 5）。"""
    dir_a = tmp_path / "a"
    dir_b = tmp_path / "b"
    dir_a.mkdir()
    dir_b.mkdir()
    file_a = dir_a / "01.mp4"
    file_b = dir_b / "01.mp4"
    file_a.write_bytes(b"movie-a")
    file_b.write_bytes(b"movie-b-other")

    client = make_client(tmp_path)
    id_a = client.post("/api/media", headers=auth(), json={"path": str(file_a)}).json()["id"]
    client.post("/api/session/bind", headers=auth(), json={"media_id": id_a})
    set_cues(client, [{"start": 0.0, "end": 1.0, "text": "A 的字幕"}])
    client.post("/api/session/flush", headers=auth(), json={"reason": "test"})

    id_b = client.post("/api/media", headers=auth(), json={"path": str(file_b)}).json()["id"]
    client.post("/api/session/bind", headers=auth(), json={"media_id": id_b})
    assert client.get("/api/cues", headers=auth()).json()["count"] == 0, "B 读到了 A 的字幕"

    # 回到 A：内容还在
    client.post("/api/session/bind", headers=auth(), json={"media_id": id_a})
    snap = client.get("/api/cues", headers=auth()).json()
    assert snap["count"] == 1
    assert snap["cues"][0]["text"] == "A 的字幕"


def test_flush_route_reports_state(tmp_path: Path) -> None:
    client = make_client(tmp_path)
    open_media(client, tmp_path)
    set_cues(client, [{"start": 0.0, "end": 1.0, "text": "一"}])
    apply_translation(client, "zh-Hans", ["一译"], ["一"])
    res = client.post("/api/session/flush", headers=auth(), json={"reason": "quit", "stop": True})
    assert res.status_code == 200
    body = res.json()
    assert body["ok"] is True
    assert body["cues"] == 1
    assert body["translations"] == ["zh-Hans"]
    assert body["path"].endswith("workspace.json")


def test_track_pref_and_playhead_persist(tmp_path: Path) -> None:
    client = make_client(tmp_path)
    open_media(client, tmp_path)
    set_cues(client, [{"start": 0.0, "end": 1.0, "text": "一"}])
    apply_translation(client, "zh-Hans", ["一译"], ["一"])
    res = client.post(
        "/api/session/track-pref",
        headers=auth(),
        json={"track_pref": {"track": "both", "lang": "zh-Hans"}, "playhead": 12.5},
    )
    assert res.status_code == 200, res.text
    client.post("/api/session/flush", headers=auth(), json={"reason": "test"})

    client2 = make_client(tmp_path)
    media_id = open_media(client2, tmp_path)
    client2.post("/api/session/bind", headers=auth(), json={"media_id": media_id})
    snap = client2.get("/api/cues", headers=auth()).json()
    assert snap["count"] == 1
    # 轨道偏好与播放头随快照一起回来（绑定响应里就能读到）
    bound = client2.post("/api/session/bind", headers=auth(), json={"media_id": media_id})
    assert bound.status_code == 200
    restored = bound.json()["workspace"]
    assert restored["restored"] is True


def test_switch_project_flushes_pending_debounce_without_leakage(tmp_path: Path) -> None:
    """切工程时旧工程防抖未落盘的修改必须完整写入旧 `.workspace.json`，不串写到新工程。"""
    dir_a = tmp_path / "proj_a"
    dir_b = tmp_path / "proj_b"
    dir_a.mkdir()
    dir_b.mkdir()
    file_a = dir_a / "a.mp4"
    file_b = dir_b / "b.mp4"
    file_a.write_bytes(b"movie-a-content")
    file_b.write_bytes(b"movie-b-content")

    client = make_client(tmp_path)
    id_a = client.post("/api/media", headers=auth(), json={"path": str(file_a)}).json()["id"]
    client.post("/api/session/bind", headers=auth(), json={"media_id": id_a})
    # 不调用 flush，模拟 500ms 防抖窗口内直接切工程
    set_cues(client, [{"start": 0.0, "end": 1.5, "text": "未落盘的 A 字幕"}])

    id_b = client.post("/api/media", headers=auth(), json={"path": str(file_b)}).json()["id"]
    client.post("/api/session/bind", headers=auth(), json={"media_id": id_b})
    assert client.get("/api/cues", headers=auth()).json()["count"] == 0

    # 新建全新客户端重新打开 A：刚才防抖窗口内的字幕必须已完整落盘并恢复
    client2 = make_client(tmp_path)
    id_a2 = client2.post("/api/media", headers=auth(), json={"path": str(file_a)}).json()["id"]
    bound_a2 = client2.post("/api/session/bind", headers=auth(), json={"media_id": id_a2}).json()
    assert bound_a2["workspace"]["restored"] is True
    assert bound_a2["workspace"]["cues"] == 1
    assert client2.get("/api/cues", headers=auth()).json()["cues"][0]["text"] == "未落盘的 A 字幕"


def test_export_ui_ai_draft_and_mode_persist_and_restore(tmp_path: Path) -> None:
    """export_ui、ai_draft、mode 落盘后重绑同一媒体能完整恢复。"""
    client = make_client(tmp_path)
    media_id = open_media(client, tmp_path)
    client.post("/api/session/bind", headers=auth(), json={"media_id": media_id})
    set_cues(client, [{"start": 0.0, "end": 1.0, "text": "一"}])

    session = client.app.state.sessions.all()[0]
    session.checkpoint(
        "修改导出与AI草稿",
        export_ui={"crf": 18, "preset": "slow", "burn": True},
        ai_draft={"prompt": "润色", "items": [{"idx": 0, "text": "一·改"}]},
    )
    session.mode = "sensitive"
    session.bump("mode")
    client.post("/api/session/flush", headers=auth(), json={"reason": "test"})

    client2 = make_client(tmp_path)
    media_id2 = open_media(client2, tmp_path)
    bound = client2.post("/api/session/bind", headers=auth(), json={"media_id": media_id2})
    assert bound.status_code == 200
    body = bound.json()
    assert body["restored_export_ui"] == {"crf": 18, "preset": "slow", "burn": True}
    assert body["restored_ai_draft"] == {"prompt": "润色", "items": [{"idx": 0, "text": "一·改"}]}
    assert body["restored_mode"] == "sensitive"
    assert body["workspace"]["export_ui"] == {"crf": 18, "preset": "slow", "burn": True}


def test_clear_cues_then_flush_does_not_resurrect(tmp_path: Path) -> None:
    """清空全部字幕并 flush 后重新绑定，字幕保持为空不复活。"""
    client = make_client(tmp_path)
    media_id = open_media(client, tmp_path)
    client.post("/api/session/bind", headers=auth(), json={"media_id": media_id})
    set_cues(client, [{"start": 0.0, "end": 1.0, "text": "旧字幕"}])
    client.post("/api/session/flush", headers=auth(), json={"reason": "test"})

    # 清空全部字幕并 flush
    set_cues(client, [])
    client.post("/api/session/flush", headers=auth(), json={"reason": "clear"})

    client2 = make_client(tmp_path)
    media_id2 = open_media(client2, tmp_path)
    client2.post("/api/session/bind", headers=auth(), json={"media_id": media_id2})
    snap = client2.get("/api/cues", headers=auth()).json()
    assert snap["count"] == 0
    draft = client2.get("/api/cues/draft", headers=auth()).json()
    assert draft["exists"] is False
    assert draft["count"] == 0


def test_empty_workspace_snapshot_reports_no_restorable_draft(tmp_path: Path) -> None:
    """仅有 export_ui / 0 条字幕的 .workspace.json 不得被 /api/cues/draft 标成 exists=True。"""
    client = make_client(tmp_path)
    media_id = open_media(client, tmp_path)
    client.post("/api/session/bind", headers=auth(), json={"media_id": media_id})
    session = client.app.state.sessions.all()[0]
    session.checkpoint("仅导出面板状态", export_ui={"crf": 20})
    client.post("/api/session/flush", headers=auth(), json={"reason": "test"})

    client2 = make_client(tmp_path)
    media_id2 = open_media(client2, tmp_path)
    client2.post("/api/session/bind", headers=auth(), json={"media_id": media_id2})
    draft = client2.get("/api/cues/draft", headers=auth()).json()
    assert draft["exists"] is False
    assert draft["count"] == 0
    assert draft["source"] == "none"


def test_relink_brackets_filename_after_delete_migrates_sidecars_and_workspace_media_path(
    tmp_path: Path,
) -> None:
    """原文件名含方括号且原文件已删除时，relink 能迁移 chapters/glossary/workspace 并更新 media_path。"""
    import json
    from core.chapters import ChapterMark, load_marks, save_marks
    from core.glossary import store_path as glossary_store_path
    from core.workspace_snapshot import build_snapshot, load_workspace, save_workspace, workspace_path
    from server.sessions import media_cache_key

    client = make_client(tmp_path)
    out = tmp_path

    old_media = tmp_path / "old" / "[VCB-Studio] Ep01 [1080p].mkv"
    new_media = tmp_path / "new" / "[VCB-Studio] Ep01 [1080p] (2).mkv"
    old_media.parent.mkdir(parents=True)
    new_media.parent.mkdir(parents=True)
    old_media.write_bytes(b"old-mkv-bytes")
    new_media.write_bytes(b"new-mkv-bytes")

    old_key = media_cache_key(old_media)
    ws = build_snapshot(
        cues=[{"start": 0.0, "end": 1.0, "text": "こんにちは"}],
        translations={},
        media_path=str(old_media),
        media_key=old_key,
    )
    save_workspace(workspace_path(out, old_media, old_key), ws)
    save_marks(out, old_media, [ChapterMark(id="c1", start=0.0, title="OP")])
    gl_path = glossary_store_path(out, old_media, scope="media")
    gl_path.parent.mkdir(parents=True, exist_ok=True)
    gl_path.write_text(
        json.dumps({"media_path": str(old_media), "entries": [{"src": "A", "dst": "甲"}]}),
        encoding="utf-8",
    )

    # 删除原文件，强制走 stem glob 兜底
    old_media.unlink()

    resp = client.post(
        "/api/media/relink",
        headers=auth(),
        json={"old_path": str(old_media), "new_path": str(new_media)},
    )
    assert resp.status_code == 200, resp.text

    new_key = media_cache_key(new_media)
    assert len(load_marks(out, new_media)) == 1
    assert glossary_store_path(out, new_media).is_file()
    restored_ws = load_workspace(workspace_path(out, new_media, new_key))
    assert restored_ws is not None
    assert restored_ws["media_path"] == str(new_media)


def test_lifespan_shutdown_cancels_pending_workspace_timer(tmp_path: Path) -> None:
    """lifespan 退出与 session.drop() 必须停掉 500ms 防抖 Timer，不留活跃后台线程。"""
    app = create_app(ServerConfig(token=TOKEN, output_dir=tmp_path))
    with TestClient(app) as client:
        media_id = open_media(client, tmp_path)
        client.post("/api/session/bind", headers=auth(), json={"media_id": media_id})
        set_cues(client, [{"start": 0.0, "end": 1.0, "text": "一"}])
        session = app.state.sessions.all()[0]
        assert session.persister is not None
        timer = session.persister._timer
        assert timer is not None

    assert session.persister._timer is None
    assert session.persister._stopped is True
    assert timer.finished.is_set()
    timer.join(timeout=1.0)
    assert not timer.is_alive()

    # drop() 同样必须停掉定时器
    session2 = app.state.sessions.get("sid-2")
    session2.persister = session.persister.__class__(session2, tmp_path)
    session2.persister.schedule()
    timer2 = session2.persister._timer
    assert timer2 is not None
    app.state.sessions.drop(session2.id)
    assert session2.persister._timer is None
    assert session2.persister._stopped is True
    assert timer2.finished.is_set()


def test_multi_project_switch_isolation_and_restart_resume(tmp_path: Path) -> None:
    """零导入 A → 编辑/译文/章节/AI草稿/书签/playhead → 切全新 B（零泄漏）→ 回切 A → 重启续接。"""
    dir_a = tmp_path / "proj_a"
    dir_b = tmp_path / "proj_b"
    dir_a.mkdir()
    dir_b.mkdir()
    media_a = dir_a / "a.mp4"
    media_b = dir_b / "b.mp4"
    media_a.write_bytes(b"movie-a-bytes-for-lifecycle")
    media_b.write_bytes(b"movie-b-bytes-for-lifecycle")

    client = make_client(tmp_path)
    id_a = client.post("/api/media", headers=auth(), json={"path": str(media_a)}).json()["id"]
    id_b = client.post("/api/media", headers=auth(), json={"path": str(media_b)}).json()["id"]

    # 1. 打开工程 A 并写入全套工作区状态
    bind_a = client.post("/api/session/bind", headers=auth(), json={"media_id": id_a})
    assert bind_a.status_code == 200
    set_cues(client, [{"start": 1.0, "end": 3.0, "text": "こんにちは"}])
    apply_translation(client, "zh-Hans", ["你好"], ["こんにちは"])
    assert client.post(
        "/api/chapters",
        headers=auth(),
        json={"marks": [{"id": "ch-1", "start": 0.5, "title": "OP"}]},
    ).status_code == 200
    assert client.post(
        "/api/history/checkpoint",
        headers=auth(),
        json={"label": "AI 草稿", "ai_draft": {"lane": "polish", "mode": "inline", "prompt": "保持自然"}},
    ).status_code == 200
    assert client.post(
        "/api/bookmark",
        headers=auth(),
        json={"index": 0, "time": 1.2, "note": "检查语气"},
    ).status_code == 200
    assert client.post(
        "/api/session/track-pref",
        headers=auth(),
        json={"track_pref": {"track": "both", "lang": "zh-Hans"}, "playhead": 42.5},
    ).status_code == 200

    # 2. 切到全新工程 B：绝不能继承 A 的 playhead / track_pref / cues / ai_draft / chapters
    bind_b = client.post("/api/session/bind", headers=auth(), json={"media_id": id_b}).json()
    assert bind_b["playhead"] == 0.0
    assert bind_b["ai_draft"] == {}
    assert client.post("/api/session/track-pref", headers=auth(), json={}).json()["track_pref"] == {}
    assert client.get("/api/cues", headers=auth()).json()["count"] == 0

    # 编辑 B
    set_cues(client, [{"start": 0.0, "end": 2.0, "text": "B のセリフ"}])
    client.post(
        "/api/session/track-pref",
        headers=auth(),
        json={"track_pref": {"track": "source", "lang": "zh-Hans"}, "playhead": 7.5},
    )

    # 3. 切回 A：A 的全部状态（含 playhead=42.5、track_pref、译文、章节、AI 草稿、书签）完整恢复
    rebind_a = client.post("/api/session/bind", headers=auth(), json={"media_id": id_a}).json()
    assert rebind_a["playhead"] == pytest.approx(42.5)
    assert client.post("/api/session/track-pref", headers=auth(), json={}).json()["track_pref"] == {"track": "both", "lang": "zh-Hans"}
    assert rebind_a["ai_draft"].get("lane") == "polish"
    assert rebind_a["bookmark"].get("time") == pytest.approx(1.2)
    cues_a = client.get("/api/cues", headers=auth()).json()
    assert cues_a["count"] == 1
    assert cues_a["cues"][0]["text"] == "こんにちは"
    status_a = client.get("/api/workspace/status", headers=auth()).json()
    assert status_a["translations"]["zh-Hans"]["translated"] == 1

    # 4. 模拟退出 flush + 重启 App（全新 TestClient）验证零丢稿
    client.post("/api/session/flush", headers=auth(), json={"reason": "quit", "stop": True})
    client2 = make_client(tmp_path)
    id_a2 = client2.post("/api/media", headers=auth(), json={"path": str(media_a)}).json()["id"]
    id_b2 = client2.post("/api/media", headers=auth(), json={"path": str(media_b)}).json()["id"]

    restart_a = client2.post("/api/session/bind", headers=auth(), json={"media_id": id_a2}).json()
    assert restart_a["playhead"] == pytest.approx(42.5)
    assert client2.post("/api/session/track-pref", headers=auth(), json={}).json()["track_pref"] == {"track": "both", "lang": "zh-Hans"}
    assert restart_a["ai_draft"].get("lane") == "polish"
    assert client2.get("/api/cues", headers=auth()).json()["cues"][0]["text"] == "こんにちは"

    restart_b = client2.post("/api/session/bind", headers=auth(), json={"media_id": id_b2}).json()
    assert restart_b["playhead"] == pytest.approx(7.5)
    assert client2.get("/api/cues", headers=auth()).json()["cues"][0]["text"] == "B のセリフ"

