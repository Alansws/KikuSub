"""校对断点（进度书签）：落盘、统一历史、换片恢复。

断点不是章节（多点索引），而是全片唯一的一条水位线；它必须和字幕 / 译文 / 质检
共用 `Session.history` 那条时间线，所以这里既测纯函数，也测「一步 ⌘Z」与边车恢复。
"""

from __future__ import annotations

import json
from pathlib import Path

import pytest

pytest.importorskip("fastapi")

from fastapi.testclient import TestClient  # noqa: E402

from core import review_bookmark  # noqa: E402
from server.app import create_app  # noqa: E402
from server.config import ServerConfig  # noqa: E402

TOKEN = "bookmark-token"


def auth() -> dict[str, str]:
    return {"Authorization": f"Bearer {TOKEN}"}


def make_client(tmp_path: Path) -> TestClient:
    config = ServerConfig(
        token=TOKEN,
        output_dir=tmp_path,
        settings_path=tmp_path / "settings.json",
    )
    return TestClient(create_app(config))


def open_media(client: TestClient, tmp_path: Path, name: str = "ep.mkv") -> str:
    media = tmp_path / name
    if not media.exists():
        media.write_bytes(b"x" * 100)
    media_id = client.post("/api/media", headers=auth(), json={"path": str(media)}).json()["id"]
    resp = client.post("/api/session/bind", headers=auth(), json={"media_id": media_id})
    assert resp.status_code == 200, resp.text
    return media_id


def put_cues(client: TestClient, cues: list[dict]) -> None:
    resp = client.post("/api/cues", headers=auth(), json={"cues": cues, "label": "测试字幕"})
    assert resp.status_code == 200, resp.text


BOOKMARK = {
    "time": 2825.64,
    "cue_index": 519,
    "cue_start": 2825.64,
    "cue_end": 2827.0,
    "text": "上一句台词",
}


# ---------------------------------------------------------------------------
# 纯函数
# ---------------------------------------------------------------------------


def test_normalize_bookmark_rejects_invalid_time() -> None:
    assert review_bookmark.normalize_bookmark(None) == {}
    assert review_bookmark.normalize_bookmark({}) == {}
    assert review_bookmark.normalize_bookmark({"time": -1}) == {}
    assert review_bookmark.normalize_bookmark({"time": "NaN"}) == {}
    # 负下标归一成 -1（水位线落在句子之间是合法的）
    normalized = review_bookmark.normalize_bookmark(BOOKMARK | {"cue_index": -5})
    assert normalized["cue_index"] == -1
    assert normalized["time"] == 2825.64
    # 文本截断，避免历史快照里塞整段长文
    assert len(review_bookmark.normalize_bookmark({"time": 1, "text": "字" * 999})["text"]) == 200


def test_bookmark_roundtrip_and_identity(tmp_path: Path) -> None:
    media = tmp_path / "ep.mkv"
    media.write_bytes(b"v" * 100)
    path = review_bookmark.save_bookmark(tmp_path, media, BOOKMARK)
    assert path is not None and path.parent.name == "bookmarks"
    assert review_bookmark.load_bookmark(tmp_path, media)["time"] == 2825.64
    # 空断点写回空对象（撤销 / 清除都要能落回磁盘）
    review_bookmark.save_bookmark(tmp_path, media, {})
    assert review_bookmark.load_bookmark(tmp_path, media) == {}
    # 同名的另一部片（不同目录）不共享断点
    twin = tmp_path / "other" / "ep.mkv"
    twin.parent.mkdir(parents=True)
    twin.write_bytes(b"w" * 100)
    assert review_bookmark.load_bookmark(tmp_path, twin) == {}


# ---------------------------------------------------------------------------
# 接口 + 统一历史
# ---------------------------------------------------------------------------


def test_set_bookmark_is_one_history_step_and_undoable(tmp_path: Path) -> None:
    client = make_client(tmp_path)
    open_media(client, tmp_path)
    put_cues(client, [{"start": 2825.64, "end": 2827.0, "text": "上一句台词"}])

    created = client.post("/api/bookmark", headers=auth(), json=BOOKMARK)
    assert created.status_code == 200, created.text
    body = created.json()
    assert body["bookmark"]["time"] == 2825.64
    assert body["bookmark"]["cue_index"] == 519
    assert body["can_undo"] is True
    assert "校对断点" in body["undo_label"]

    assert client.get("/api/bookmark", headers=auth()).json()["bookmark"]["cue_index"] == 519

    undone = client.post("/api/cues/undo", headers=auth()).json()
    assert undone["bookmark"] == {}
    redone = client.post("/api/cues/redo", headers=auth()).json()
    assert redone["bookmark"]["time"] == 2825.64

    cleared = client.delete("/api/bookmark", headers=auth())
    assert cleared.status_code == 200
    assert cleared.json()["bookmark"] == {}
    # 清除也能 ⌘Z 回到上一个水位线
    assert client.post("/api/cues/undo", headers=auth()).json()["bookmark"]["time"] == 2825.64


def test_bookmark_persists_across_app_restart(tmp_path: Path) -> None:
    client = make_client(tmp_path)
    open_media(client, tmp_path)
    client.post("/api/bookmark", headers=auth(), json=BOOKMARK)

    # 新进程 = 新 app：绑定同一部片时按媒体身份从边车恢复
    again = make_client(tmp_path)
    open_media(again, tmp_path)
    restored = again.get("/api/bookmark", headers=auth()).json()["bookmark"]
    assert restored["time"] == 2825.64
    assert restored["text"] == "上一句台词"


def test_undo_restores_bookmark_snapshot(tmp_path: Path) -> None:
    """先标断点、再改字幕：撤销那次改动时断点必须还在（同一份快照）。"""
    client = make_client(tmp_path)
    open_media(client, tmp_path)
    put_cues(client, [{"start": 1, "end": 2, "text": "一"}, {"start": 3, "end": 4, "text": "二"}])
    client.post(
        "/api/bookmark",
        headers=auth(),
        json={"time": 3, "cue_index": 1, "cue_start": 3, "cue_end": 4, "text": "二"},
    )
    assert client.get("/api/bookmark", headers=auth()).json()["bookmark"]["cue_index"] == 1

    edited = client.patch("/api/cues/0", headers=auth(), json={"text": "改了"})
    assert edited.status_code == 200
    assert edited.json()["bookmark"]["cue_index"] == 1
    # 改字幕不该把断点冲掉
    assert client.get("/api/bookmark", headers=auth()).json()["bookmark"]["time"] == 3


def test_switching_media_clears_in_memory_bookmark(tmp_path: Path) -> None:
    client = make_client(tmp_path)
    open_media(client, tmp_path, "first.mkv")
    client.post("/api/bookmark", headers=auth(), json=BOOKMARK)
    open_media(client, tmp_path, "second.mkv")
    assert client.get("/api/bookmark", headers=auth()).json()["bookmark"] == {}


def test_undo_writes_bookmark_sidecar_back(tmp_path: Path) -> None:
    """撤销后重启仍要看到撤销后的状态：`_apply_state` 必须把断点写回磁盘。"""
    client = make_client(tmp_path)
    media_id = open_media(client, tmp_path)
    client.post("/api/bookmark", headers=auth(), json=BOOKMARK)
    client.post("/api/cues/undo", headers=auth())
    sidecars = list((tmp_path / "bookmarks").glob("*.bookmark.json"))
    assert sidecars, "断点边车应该存在"
    assert json.loads(sidecars[0].read_text(encoding="utf-8")) == {}
    # 重新绑定同一个媒体 id：内存里的空断点与磁盘一致
    client.post("/api/session/bind", headers=auth(), json={"media_id": media_id})
    assert client.get("/api/bookmark", headers=auth()).json()["bookmark"] == {}
