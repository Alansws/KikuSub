"""疑难句标记与字幕稳定身份（2026-12-08）。

分两层：
1. `core.review_flags` 的纯函数（补号、切换、切割/合并继承、整表替换迁移）；
2. HTTP 层（`/api/cues/uncertain`、快照回传、一次 ⌘Z、换片清空、边车恢复）。

标记是**人工回顾状态**，不是模型置信度，也不改字幕文本——这条语义在断言里固定。
"""

from __future__ import annotations

from pathlib import Path

import pytest

pytest.importorskip("fastapi")

from fastapi.testclient import TestClient  # noqa: E402

from core import review_flags  # noqa: E402
from core.review_flags import (  # noqa: E402
    assign_missing_ids,
    drop_flags,
    fresh_id_for,
    make_cue_id,
    merge_flags,
    normalize_flags,
    rebuild_flags,
    resolve_flag_rows,
    split_flag,
    toggle_flag,
)
from core.subtitles import SubtitleCue  # noqa: E402
from server.app import create_app  # noqa: E402
from server.config import ServerConfig  # noqa: E402

TOKEN = "flags-token"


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


def put_cues(client: TestClient, cues: list[dict], label: str = "测试字幕") -> dict:
    resp = client.post("/api/cues", headers=auth(), json={"cues": cues, "label": label})
    assert resp.status_code == 200, resp.text
    return resp.json()


def cue(start: float, end: float, text: str) -> SubtitleCue:
    return SubtitleCue(start=start, end=end, text=text)


# ---------------------------------------------------------------------------
# 纯函数：身份
# ---------------------------------------------------------------------------


def test_make_cue_id_is_deterministic_and_content_sensitive():
    a = make_cue_id(1.0, 2.5, "こんにちは")
    assert a == make_cue_id(1.0, 2.5, "こんにちは")
    assert a != make_cue_id(1.0, 2.6, "こんにちは")
    assert a != make_cue_id(1.0, 2.5, "こんばんは")
    # 空白差异（换行 vs 空格）不算不同的一句
    assert make_cue_id(1.0, 2.5, "こんに\nちは") == make_cue_id(1.0, 2.5, "こんに ちは")
    assert a.startswith("c") and len(a) <= 16


def test_assign_missing_ids_fills_only_empty_and_stays_stable():
    cues = [cue(0, 1, "a"), cue(1, 2, "b")]
    cues[0].id = "keep-me"
    assign_missing_ids(cues)
    assert cues[0].id == "keep-me"
    assert cues[1].id
    first = cues[1].id
    # 再跑一次不会改号
    assign_missing_ids(cues)
    assert cues[1].id == first


def test_duplicate_cues_get_distinct_ids():
    cues = [cue(0, 1, "same"), cue(0, 1, "same")]
    assign_missing_ids(cues)
    assert cues[0].id and cues[1].id and cues[0].id != cues[1].id


def test_fresh_id_for_avoids_collisions_with_existing():
    existing = [cue(1, 2, "x")]
    assign_missing_ids(existing)
    new_id = fresh_id_for(1, 2, "x", existing)
    assert new_id and new_id != existing[0].id


# ---------------------------------------------------------------------------
# 纯函数：标记状态
# ---------------------------------------------------------------------------


def test_toggle_flag_on_off_and_refresh():
    c = cue(1, 2, "这句不确定")
    assign_missing_ids([c])
    flags = toggle_flag([], c, at=10.0)
    assert len(flags) == 1 and flags[0]["id"] == c.id
    assert flags[0]["text"] == "这句不确定"
    assert flags[0]["at"] == 10.0
    # 再切一次 = 取消
    assert toggle_flag(flags, c) == []
    # on=True / on=False 是幂等的
    assert len(toggle_flag(flags, c, on=True)) == 1
    assert toggle_flag([], c, on=False) == []


def test_toggle_flag_refreshes_anchor_after_edit():
    c = cue(1, 2, "旧文本")
    assign_missing_ids([c])
    flags = toggle_flag([], c, at=1.0)
    c.text = "新文本"
    c.start, c.end = 3.0, 4.0
    refreshed = toggle_flag(flags, c, on=True)
    assert refreshed[0]["text"] == "新文本"
    assert refreshed[0]["start"] == 3.0


def test_split_flag_copies_to_both_halves():
    c = cue(0, 4, "一句话")
    assign_missing_ids([c])
    flags = toggle_flag([], c, at=1.0)
    right = cue(2, 4, "一句话")
    right.id = fresh_id_for(2, 4, "一句话", [c])
    out = split_flag(flags, c, right, at=2.0)
    assert len(out) == 2
    assert {item["id"] for item in out} == {c.id, right.id}
    # 没标记的句子切割后仍然是空的
    assert split_flag([], c, right) == []


def test_merge_flags_keeps_one_flag_from_any_member():
    a, b = cue(0, 2, "A"), cue(2, 4, "B")
    assign_missing_ids([a, b])
    flags = toggle_flag([], b, at=1.0)  # 只有第二条有标记
    merged = cue(0, 4, "A B")
    merged.id = a.id
    out = merge_flags(flags, [a, b], merged, at=3.0)
    assert len(out) == 1
    assert out[0]["id"] == merged.id
    assert out[0]["text"] == "A B"


def test_merge_flags_leaves_unrelated_flags_alone():
    a, b, other = cue(0, 2, "A"), cue(2, 4, "B"), cue(10, 12, "C")
    assign_missing_ids([a, b, other])
    flags = toggle_flag([], other, at=1.0)
    merged = cue(0, 4, "AB")
    merged.id = a.id
    assert merge_flags(flags, [a, b], merged) == flags


def test_drop_flags_removes_orphans():
    a, b = cue(0, 2, "A"), cue(2, 4, "B")
    assign_missing_ids([a, b])
    flags = toggle_flag(toggle_flag([], a), b)
    out = drop_flags(flags, [a.id])
    assert [item["id"] for item in out] == [b.id]
    assert drop_flags(flags, []) == flags


def test_rebuild_flags_drops_unmatched_and_follows_id():
    a = cue(0, 2, "A")
    assign_missing_ids([a])
    flags = toggle_flag([], a, at=1.0)
    # 时间挪了但 id 不变 → 保留并刷新锚点
    moved = SubtitleCue(start=5, end=7, text="A", id=a.id)
    out = rebuild_flags(flags, [moved])
    assert len(out) == 1 and out[0]["start"] == 5.0
    # 整表换成完全无关的新内容 → 标记被清除
    assert rebuild_flags(flags, [cue(0, 2, "别的句子")]) == []


def test_rebuild_flags_falls_back_to_unique_anchor_match():
    a = cue(0, 2, "同一句")
    assign_missing_ids([a])
    flags = toggle_flag([], a, at=1.0)
    # 外部重新生成了 id，但内容与起止完全一致且只出现一次 → 认它
    fresh = SubtitleCue(start=0, end=2, text="同一句", id="c-different")
    out = rebuild_flags(flags, [fresh])
    assert len(out) == 1 and out[0]["id"] == "c-different"
    # 出现两次就不再猜（宁可清掉也不错标）
    dup_a = SubtitleCue(start=0, end=2, text="同一句", id="c-a")
    dup_b = SubtitleCue(start=0, end=2, text="同一句", id="c-b")
    assert rebuild_flags(flags, [dup_a, dup_b]) == []


def test_normalize_flags_dedupes_sorts_and_drops_bad_items():
    raw = [
        {"id": "b", "start": 5, "end": 6},
        {"id": "a", "start": 1, "end": 2},
        {"id": "b", "start": 5, "end": 6},  # 重复
        {"start": 9, "end": 10},  # 没有 id
        "garbage",
    ]
    out = normalize_flags(raw)
    assert [item["id"] for item in out] == ["a", "b"]


def test_resolve_flag_rows_maps_ids_to_current_rows():
    a, b = cue(0, 2, "A"), cue(2, 4, "B")
    assign_missing_ids([a, b])
    flags = toggle_flag(toggle_flag([], b), a)
    assert resolve_flag_rows(flags, [a, b]) == [0, 1]
    assert resolve_flag_rows(flags, [b]) == [0, -1]


def test_flags_persist_round_trip(tmp_path):
    a = cue(0, 2, "A")
    assign_missing_ids([a])
    flags = toggle_flag([], a, at=1.0)
    path = review_flags.save_uncertain(tmp_path, "/media/ep.mkv", flags)
    assert path and path.is_file()
    loaded = review_flags.load_uncertain(tmp_path, "/media/ep.mkv")
    assert loaded == flags
    # 清空写空数组，撤销回来仍能读到
    review_flags.save_uncertain(tmp_path, "/media/ep.mkv", [])
    assert review_flags.load_uncertain(tmp_path, "/media/ep.mkv") == []


# ---------------------------------------------------------------------------
# HTTP 层
# ---------------------------------------------------------------------------


def test_snapshot_carries_ids_and_empty_uncertain(tmp_path):
    client = make_client(tmp_path)
    open_media(client, tmp_path)
    data = put_cues(
        client,
        [{"start": 0, "end": 1, "text": "一"}, {"start": 1, "end": 2, "text": "二"}],
    )
    assert all(item["id"] for item in data["cues"])
    assert data["uncertain"] == []
    assert len({item["id"] for item in data["cues"]}) == 2


def test_toggle_uncertain_via_api_and_snapshot(tmp_path):
    client = make_client(tmp_path)
    open_media(client, tmp_path)
    data = put_cues(client, [{"start": 0, "end": 1, "text": "一"}, {"start": 1, "end": 2, "text": "二"}])
    cue_id = data["cues"][1]["id"]

    resp = client.post("/api/cues/uncertain", headers=auth(), json={"index": 1})
    assert resp.status_code == 200, resp.text
    body = resp.json()
    assert body["flagged"] is True
    assert [item["id"] for item in body["uncertain"]] == [cue_id]
    # 文本没被改（标记只是人工状态）
    assert body["cues"][1]["text"] == "二"

    # 取消
    resp = client.post("/api/cues/uncertain", headers=auth(), json={"cue_id": cue_id, "on": False})
    assert resp.status_code == 200
    assert resp.json()["uncertain"] == []

    # 越界 / 不存在的 id
    assert client.post("/api/cues/uncertain", headers=auth(), json={"index": 99}).status_code == 404
    assert client.post("/api/cues/uncertain", headers=auth(), json={"cue_id": "nope"}).status_code == 404


def test_uncertain_toggle_is_one_undo_step(tmp_path):
    client = make_client(tmp_path)
    open_media(client, tmp_path)
    put_cues(client, [{"start": 0, "end": 1, "text": "一"}, {"start": 1, "end": 2, "text": "二"}])
    assert client.post("/api/cues/uncertain", headers=auth(), json={"index": 0}).status_code == 200
    # 标一次 + 撤销一次 = 回到没有标记的状态，且字幕原样
    undone = client.post("/api/cues/undo", headers=auth()).json()
    assert undone["uncertain"] == []
    assert [item["text"] for item in undone["cues"]] == ["一", "二"]
    # 再重做回来
    redone = client.post("/api/cues/redo", headers=auth()).json()
    assert len(redone["uncertain"]) == 1


def test_set_uncertain_replaces_whole_set(tmp_path):
    client = make_client(tmp_path)
    open_media(client, tmp_path)
    data = put_cues(
        client,
        [
            {"start": 0, "end": 1, "text": "一"},
            {"start": 1, "end": 2, "text": "二"},
            {"start": 2, "end": 3, "text": "三"},
        ],
    )
    ids = [item["id"] for item in data["cues"]]
    resp = client.put(
        "/api/cues/uncertain",
        headers=auth(),
        json={"cue_ids": [ids[0], ids[2], "missing"], "label": "批量标记"},
    )
    assert resp.status_code == 200
    body = resp.json()
    assert body["count"] == 2
    assert {item["id"] for item in body["uncertain"]} == {ids[0], ids[2]}
    # 整组替换成空 = 全部取消
    empty = client.put("/api/cues/uncertain", headers=auth(), json={"cue_ids": []}).json()
    assert empty["uncertain"] == []


def test_flag_follows_edit_and_split_and_merge(tmp_path):
    client = make_client(tmp_path)
    open_media(client, tmp_path)
    data = put_cues(
        client,
        [{"start": 0, "end": 4, "text": "一句长台词"}, {"start": 4, "end": 6, "text": "下一句"}],
    )
    first_id = data["cues"][0]["id"]
    client.post("/api/cues/uncertain", headers=auth(), json={"index": 0})

    # 1) 改文本：标记跟着同一句（id 不变）
    edited = client.patch(
        "/api/cues/0", headers=auth(), json={"text": "改过的台词"}
    ).json()
    assert edited["cues"][0]["id"] == first_id
    assert [item["id"] for item in edited["uncertain"]] == [first_id]

    # 2) 切割：两段都继承
    split = client.post("/api/cues/0/split", headers=auth(), json={"at": 2.0}).json()
    flagged_ids = {item["id"] for item in split["uncertain"]}
    assert len(split["cues"]) == 3
    assert flagged_ids == {split["cues"][0]["id"], split["cues"][1]["id"]}

    # 3) 合并：合并后的句子保留标记（只留一条）
    merged = client.post("/api/cues/merge", headers=auth(), json={"indices": [0, 1]}).json()
    assert len(merged["cues"]) == 2
    assert [item["id"] for item in merged["uncertain"]] == [merged["cues"][0]["id"]]


def test_delete_removes_its_flag(tmp_path):
    client = make_client(tmp_path)
    open_media(client, tmp_path)
    put_cues(
        client,
        [{"start": 0, "end": 1, "text": "一"}, {"start": 1, "end": 2, "text": "二"}],
    )
    client.post("/api/cues/uncertain", headers=auth(), json={"index": 0})
    after = client.delete("/api/cues/0", headers=auth()).json()
    assert after["uncertain"] == []


def test_whole_table_replace_keeps_only_matching_ids(tmp_path):
    client = make_client(tmp_path)
    open_media(client, tmp_path)
    data = put_cues(client, [{"start": 0, "end": 1, "text": "一"}, {"start": 1, "end": 2, "text": "二"}])
    keep = data["cues"][1]["id"]
    client.post("/api/cues/uncertain", headers=auth(), json={"index": 1})

    # 同一张表原样写回（带 id）→ 标记保留
    same = client.post(
        "/api/cues",
        headers=auth(),
        json={
            "cues": [
                {"start": 0, "end": 1, "text": "一", "id": data["cues"][0]["id"]},
                {"start": 1, "end": 2, "text": "二", "id": keep},
            ],
            "label": "原样写回",
        },
    ).json()
    assert [item["id"] for item in same["uncertain"]] == [keep]

    # 完全换了一版稿（不带 id、内容也不同）→ 标记被清除
    replaced = client.post(
        "/api/cues",
        headers=auth(),
        json={"cues": [{"start": 10, "end": 12, "text": "全新的稿"}], "label": "整表替换"},
    ).json()
    assert replaced["uncertain"] == []


def test_flags_survive_media_rebind(tmp_path):
    client = make_client(tmp_path)
    media_id = open_media(client, tmp_path)
    data = put_cues(client, [{"start": 0, "end": 1, "text": "一"}])
    client.post("/api/cues/uncertain", headers=auth(), json={"index": 0})
    flagged_id = data["cues"][0]["id"]

    # 重新绑定同一部片：快照里的标记从边车恢复
    client.post("/api/session/bind", headers=auth(), json={"media_id": media_id})
    again = client.get("/api/cues/uncertain", headers=auth()).json()
    assert [item["id"] for item in again["uncertain"]] == [flagged_id]


def test_flags_cleared_when_switching_media(tmp_path):
    client = make_client(tmp_path)
    open_media(client, tmp_path, "one.mkv")
    put_cues(client, [{"start": 0, "end": 1, "text": "一"}])
    client.post("/api/cues/uncertain", headers=auth(), json={"index": 0})

    other = open_media(client, tmp_path, "two.mkv")
    client.post("/api/session/bind", headers=auth(), json={"media_id": other})
    assert client.get("/api/cues/uncertain", headers=auth()).json()["uncertain"] == []


def test_edit_keeps_flag_but_undo_restores_both(tmp_path):
    """标记与字幕同一条时间线：⌘Z 后字幕与标记一起回到上一步。"""
    client = make_client(tmp_path)
    open_media(client, tmp_path)
    put_cues(client, [{"start": 0, "end": 2, "text": "原文"}])
    client.post("/api/cues/uncertain", headers=auth(), json={"index": 0})
    client.patch("/api/cues/0", headers=auth(), json={"text": "改过的原文"})

    undo1 = client.post("/api/cues/undo", headers=auth()).json()
    assert undo1["cues"][0]["text"] == "原文"
    assert len(undo1["uncertain"]) == 1
    undo2 = client.post("/api/cues/undo", headers=auth()).json()
    assert undo2["uncertain"] == []


# ---------------------------------------------------------------------------
# 2026-12-11 报障回归：调轴 / 清标点 / 润色应用都不能丢标记
# ---------------------------------------------------------------------------


def test_apply_cue_times_without_ids_inherits_ids_and_keeps_flags(tmp_path):
    """波形拖动调轴（`applyCueTimes`）的请求体曾把 id 全部剥掉。

    服务端现在做防御兜底：条数一致、来稿整表没带 id、且同一句「文本或时间之一未变」
    时按同下标继承旧 id——标记不该因为一次拖动而消失。
    """
    client = make_client(tmp_path)
    open_media(client, tmp_path)
    data = put_cues(client, [{"start": 0, "end": 1, "text": "一"}, {"start": 1, "end": 2, "text": "二"}])
    keep = data["cues"][0]["id"]
    assert client.post("/api/cues/uncertain", headers=auth(), json={"index": 0}).status_code == 200

    # 模拟旧客户端：整表回传，时间是新的，id 全空
    moved = client.post(
        "/api/cues",
        headers=auth(),
        json={
            "cues": [
                {"start": 0.25, "end": 1.25, "text": "一"},
                {"start": 1.25, "end": 2.25, "text": "二"},
            ],
            "label": "调整 2 条字幕时间",
        },
    ).json()
    assert moved["cues"][0]["id"] == keep
    assert [item["id"] for item in moved["uncertain"]] == [keep]
    # 锚点跟着新时间刷新，而不是保留旧时间
    assert moved["uncertain"][0]["start"] == pytest.approx(0.25)


def test_replace_review_does_not_inherit_ids_for_different_sentences(tmp_path):
    """防御兜底必须有边界：整表换了稿（文本与时间都变）时不能把标记贴到新句子上。"""
    client = make_client(tmp_path)
    open_media(client, tmp_path)
    put_cues(client, [{"start": 0, "end": 1, "text": "一"}, {"start": 1, "end": 2, "text": "二"}])
    client.post("/api/cues/uncertain", headers=auth(), json={"index": 0})
    replaced = client.post(
        "/api/cues",
        headers=auth(),
        json={
            "cues": [{"start": 10, "end": 11, "text": "甲"}, {"start": 11, "end": 12, "text": "乙"}],
            "label": "换一版稿",
        },
    ).json()
    assert replaced["uncertain"] == []


def test_clean_punct_keeps_flag_and_refreshes_anchor(tmp_path):
    """清理标点（`clean_punctuation`）重建 `SubtitleCue` 曾丢 id → 标记静默消失。"""
    client = make_client(tmp_path)
    open_media(client, tmp_path)
    data = put_cues(
        client,
        [{"start": 0, "end": 1, "text": "あっ、すごい、ね"}, {"start": 1, "end": 2, "text": "そうだね"}],
    )
    keep = data["cues"][0]["id"]
    assert client.post("/api/cues/uncertain", headers=auth(), json={"index": 0}).status_code == 200

    cleaned = client.post(
        "/api/cues/clean-punct",
        headers=auth(),
        json={"tracks": "source", "mid": "delete", "ellipsis": "trailing"},
    )
    assert cleaned.status_code == 200, cleaned.text
    body = cleaned.json()
    assert body["changed_source"], body
    snap = client.get("/api/cues", headers=auth()).json()
    assert snap["cues"][0]["text"] != "あっ、すごい、ね"
    assert snap["cues"][0]["id"] == keep
    assert [item["id"] for item in snap["uncertain"]] == [keep]
    assert snap["uncertain"][0]["text"] == snap["cues"][0]["text"]
    # 边车同步（重启后重新绑定媒体不会看到旧锚点）
    saved = review_flags.load_uncertain(tmp_path, str(tmp_path / "ep.mkv"), project_dir=tmp_path / "projects" / client.app.state.projects.active_project_id)
    assert saved[0]["text"] == snap["cues"][0]["text"]


def test_update_cue_persists_uncertain_sidecar(tmp_path):
    """改一条原文后，磁盘边车必须与内存同步（重启后不能看到旧锚点 / 丢标记）。"""
    client = make_client(tmp_path)
    open_media(client, tmp_path)
    data = put_cues(client, [{"start": 0, "end": 1, "text": "一"}, {"start": 1, "end": 2, "text": "二"}])
    keep = data["cues"][0]["id"]
    client.post("/api/cues/uncertain", headers=auth(), json={"index": 0})

    patched = client.patch("/api/cues/0", headers=auth(), json={"text": "一。"})
    assert patched.status_code == 200, patched.text
    assert patched.json()["uncertain"][0]["id"] == keep

    saved = review_flags.load_uncertain(tmp_path, str(tmp_path / "ep.mkv"), project_dir=tmp_path / "projects" / client.app.state.projects.active_project_id)
    assert [item["id"] for item in saved] == [keep]
    assert saved[0]["text"] == "一。"


def test_delete_and_merge_persist_uncertain_sidecar(tmp_path):
    """删除 / 合并同样要落盘：否则边车滞后，下次绑定媒体时旧标记会「诈尸」。"""
    client = make_client(tmp_path)
    open_media(client, tmp_path)
    put_cues(
        client,
        [
            {"start": 0, "end": 1, "text": "一"},
            {"start": 1, "end": 2, "text": "二"},
            {"start": 2, "end": 3, "text": "三"},
        ],
    )
    client.post("/api/cues/uncertain", headers=auth(), json={"index": 2})
    merged = client.post("/api/cues/merge", headers=auth(), json={"indices": [1, 2]})
    assert merged.status_code == 200, merged.text
    saved = review_flags.load_uncertain(tmp_path, str(tmp_path / "ep.mkv"), project_dir=tmp_path / "projects" / client.app.state.projects.active_project_id)
    assert len(saved) == 1
    assert saved[0]["text"] == merged.json()["cues"][1]["text"]


def test_set_uncertain_clear_as_first_action_is_undoable(tmp_path):
    """刚打开影片（history 为空）直接清空全部标记，一次 undo 必须完整恢复内存与磁盘边车。"""
    from server.sessions import Session

    media_path = str(tmp_path / "ep.mkv")
    cues = [
        SubtitleCue(start=0.0, end=1.0, text="一", id="c1"),
        SubtitleCue(start=1.0, end=2.0, text="二", id="c2"),
        SubtitleCue(start=2.0, end=3.0, text="三", id="c3"),
        SubtitleCue(start=3.0, end=4.0, text="四", id="c4"),
    ]
    flags = [
        review_flags.UncertainFlag(id=c.id, start=c.start, end=c.end, text=c.text, at=1.0).to_dict()
        for c in cues[:3]
    ]
    review_flags.save_uncertain(tmp_path, media_path, flags)

    session = Session(id="s1")
    session.review_cues = cues
    session.sync_uncertain(media_path=media_path, output_dir=tmp_path, restore=True)
    assert session.history == []
    assert [item["id"] for item in session.uncertain] == ["c1", "c2", "c3"]

    cleared = session.set_uncertain([], label="清除全部疑难句标记")
    assert cleared == []
    assert session.uncertain == []
    assert session.can_undo is True
    assert review_flags.load_uncertain(tmp_path, media_path) == []

    assert session.undo() == "清除全部疑难句标记"
    assert [item["id"] for item in session.uncertain] == ["c1", "c2", "c3"]
    saved = review_flags.load_uncertain(tmp_path, media_path)
    assert [item["id"] for item in saved] == ["c1", "c2", "c3"]


# ---------------------------------------------------------------------------
# v2 元数据、全路径保活与聚窗（2026-12-20）
# ---------------------------------------------------------------------------


def test_v2_flag_roundtrip_and_legacy_compat():
    legacy = [{"id": "c1", "start": 1.0, "end": 2.0, "text": "旧句", "at": 5.0}]
    norm = normalize_flags(legacy)
    assert norm == [
        {
            "id": "c1",
            "start": 1.0,
            "end": 2.0,
            "text": "旧句",
            "at": 5.0,
            "note": "",
            "status": "open",
            "agent_note": "",
            "diff": None,
        }
    ]
    rich = [
        {
            "id": "c2",
            "start": 2.0,
            "end": 3.0,
            "text": "新句",
            "at": 6.0,
            "note": "  帮看漏词  ",
            "status": "reviewed",
            "agent_note": "已补全",
            "diff": {"ja_before": "a", "ja_after": "ab"},
        },
        {
            "id": "c3",
            "start": 4.0,
            "end": 5.0,
            "text": "非法状态",
            "status": "bogus",
            "diff": {},
        },
    ]
    out = normalize_flags(rich)
    assert out[0]["note"] == "帮看漏词"
    assert out[0]["status"] == "reviewed"
    assert out[0]["agent_note"] == "已补全"
    assert out[0]["diff"] == {"ja_before": "a", "ja_after": "ab"}
    assert out[1]["status"] == "open"
    assert out[1]["diff"] is None


def test_v2_meta_preserved_across_toggle_split_merge_resplit_rebuild():
    a = SubtitleCue(start=0.0, end=2.0, text="A", id="ca")
    b = SubtitleCue(start=2.0, end=4.0, text="B", id="cb")
    flags = toggle_flag([], a, at=1.0, note="人工备注", status="needs_human")
    flags = review_flags.update_flag_meta(
        flags,
        "ca",
        agent_note="复核说明",
        diff={"ja_before": "A0", "ja_after": "A"},
    )
    # toggle_flag 刷新锚点时不丢元数据
    a.text = "A2"
    refreshed = toggle_flag(flags, a, on=True)
    assert refreshed[0]["note"] == "人工备注"
    assert refreshed[0]["status"] == "needs_human"
    assert refreshed[0]["agent_note"] == "复核说明"
    assert refreshed[0]["diff"] == {"ja_before": "A0", "ja_after": "A"}

    # split_flag 两半继承
    right = SubtitleCue(start=1.0, end=2.0, text="A2右", id="ca_r")
    split_out = split_flag(refreshed, a, right, at=2.0)
    assert len(split_out) == 2
    assert all(item["note"] == "人工备注" and item["status"] == "needs_human" for item in split_out)

    # merge_flags 按优先级继承并拼接去重备注
    flags_b = toggle_flag(refreshed, b, at=2.0, note="第二条备注", status="reviewed")
    merged = SubtitleCue(start=0.0, end=4.0, text="A2B", id="cm")
    merged_out = merge_flags(flags_b, [a, b], merged, at=3.0)
    assert len(merged_out) == 1
    assert merged_out[0]["status"] == "needs_human"
    assert merged_out[0]["note"] == "人工备注；第二条备注"

    # resplit_flags 继承
    left_c = SubtitleCue(start=0.0, end=2.0, text="L", id="cl")
    right_c = SubtitleCue(start=2.0, end=4.0, text="R", id="cr")
    resplit_out = review_flags.resplit_flags(flags_b, [a], [b], [], left_c, right_c, at=4.0)
    by_id = {item["id"]: item for item in resplit_out}
    assert by_id["cl"]["status"] == "needs_human" and by_id["cl"]["note"] == "人工备注"
    assert by_id["cr"]["status"] == "reviewed" and by_id["cr"]["note"] == "第二条备注"

    # rebuild_flags 保留元数据
    rebuilt = rebuild_flags(refreshed, [SubtitleCue(start=10.0, end=12.0, text="A2", id="ca")])
    assert len(rebuilt) == 1
    assert rebuilt[0]["note"] == "人工备注"
    assert rebuilt[0]["status"] == "needs_human"
    assert rebuilt[0]["agent_note"] == "复核说明"


def test_cluster_flag_windows_pads_clamps_and_merges():
    items = [
        {"id": "c1", "i": 1, "start": 0.2, "end": 1.0},
        {"id": "c2", "i": 2, "start": 2.0, "end": 3.0},
        {"id": "c3", "i": 3, "start": 20.0, "end": 21.0},
    ]
    windows = review_flags.cluster_flag_windows(items, pad=0.5, merge_gap=2.0, max_window=15.0, duration=21.2)
    assert len(windows) == 2
    assert windows[0] == {"start": 0.0, "end": 3.5, "cue_ids": ["c1", "c2"], "indices": [1, 2]}
    assert windows[1] == {"start": 19.5, "end": 21.2, "cue_ids": ["c3"], "indices": [3]}


def test_build_context_windows_sparse_dense_contiguous_and_edges():
    # 1. 稀疏不重叠
    sparse = review_flags.build_context_windows([15, 280], 300, radius=10)
    assert sparse == [
        {"window_index": 1, "from": 5, "to": 25, "flagged_indices": [15]},
        {"window_index": 2, "from": 270, "to": 290, "flagged_indices": [280]},
    ]

    # 2. 密集重叠合并为单窗
    dense = review_flags.build_context_windows([152, 153, 160, 169], 330, radius=10)
    assert dense == [
        {"window_index": 1, "from": 142, "to": 179, "flagged_indices": [152, 153, 160, 169]},
    ]

    # 3. 紧邻无缝（[1, 10] 与 [11, 21] 相接）合并
    contiguous = review_flags.build_context_windows([5, 16], 30, radius=5)
    assert contiguous == [
        {"window_index": 1, "from": 1, "to": 21, "flagged_indices": [5, 16]},
    ]

    # 4. 混合分布（密集块 + 远端孤立点）
    mixed = review_flags.build_context_windows([3, 6, 25], 30, radius=2)
    assert mixed == [
        {"window_index": 1, "from": 1, "to": 8, "flagged_indices": [3, 6]},
        {"window_index": 2, "from": 23, "to": 27, "flagged_indices": [25]},
    ]

    # 5. 边界与异常输入
    assert review_flags.build_context_windows([5], 30, radius=0) == []
    assert review_flags.build_context_windows([], 30, radius=5) == []
    assert review_flags.build_context_windows([5], 0, radius=5) == []
    assert review_flags.build_context_windows([0, 31], 30, radius=5) == []

    # 重复、乱序、越界混入 + 首尾夹取
    clamped = review_flags.build_context_windows([30, 1, 1, 0, 99, 29], 30, radius=3)
    assert clamped == [
        {"window_index": 1, "from": 1, "to": 4, "flagged_indices": [1]},
        {"window_index": 2, "from": 26, "to": 30, "flagged_indices": [29, 30]},
    ]
