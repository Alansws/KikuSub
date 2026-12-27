"""「选区按播放头重断为两句（N → 2）」服务端与标记继承回归测试。"""

from __future__ import annotations

from pathlib import Path

import pytest

pytest.importorskip("fastapi")

from fastapi.testclient import TestClient  # noqa: E402

from core.review_flags import resplit_flags  # noqa: E402
from core.subtitles import SubtitleCue  # noqa: E402
from server.app import create_app  # noqa: E402
from server.config import ServerConfig  # noqa: E402

TOKEN = "cue-resplit-token"
AUTH = {"Authorization": f"Bearer {TOKEN}"}


@pytest.fixture()
def client(tmp_path: Path) -> TestClient:
    config = ServerConfig(
        token=TOKEN,
        output_dir=tmp_path,
        settings_path=tmp_path / "settings.json",
    )
    return TestClient(create_app(config))


def _cues(client: TestClient) -> list[dict]:
    return client.get("/api/cues", headers=AUTH).json()["cues"]


def _track(client: TestClient, lang: str) -> dict:
    items = client.get("/api/translations", headers=AUTH).json()["items"]
    return next(item for item in items if item["lang"] == lang)


def _seed(client: TestClient, cues: list[dict]) -> list[dict]:
    res = client.post("/api/cues", headers=AUTH, json={"cues": cues, "label": "导入字幕"})
    assert res.status_code == 200, res.text
    return res.json()["cues"]


def test_resplit_gap_fast_path_3_4_5_and_undo_redo(client: TestClient) -> None:
    cues = [
        {"start": 0.0, "end": 1.0, "text": "あ"},
        {"start": 1.0, "end": 2.0, "text": "い"},
        {"start": 2.2, "end": 3.2, "text": "う"},
        {"start": 3.2, "end": 4.2, "text": "え"},
        {"start": 4.2, "end": 5.2, "text": "お"},
    ]
    _seed(client, cues)

    # 3 -> 2 (indices 0..2, gap at 2.1)
    res = client.post(
        "/api/cues/resplit",
        headers=AUTH,
        json={
            "indices": [0, 1, 2],
            "at": 2.1,
            "left_text": "あい",
            "right_text": "う",
        },
    )
    assert res.status_code == 200, res.text
    assert res.json()["index"] == 0
    got = _cues(client)
    assert [(c["start"], c["end"], c["text"]) for c in got] == [
        (0.0, 2.1, "あい"),
        (2.1, 3.2, "う"),
        (3.2, 4.2, "え"),
        (4.2, 5.2, "お"),
    ]

    # Single-step undo restores all 5 cues
    undo_res = client.post("/api/cues/undo", headers=AUTH)
    assert undo_res.status_code == 200, undo_res.text
    assert [c["text"] for c in _cues(client)] == ["あ", "い", "う", "え", "お"]

    # Redo restores 4 cues
    redo_res = client.post("/api/cues/redo", headers=AUTH)
    assert redo_res.status_code == 200, redo_res.text
    assert [c["text"] for c in _cues(client)] == ["あい", "う", "え", "お"]

    # 4 -> 2 across remaining 4 cues
    res4 = client.post(
        "/api/cues/resplit",
        headers=AUTH,
        json={
            "indices": [0, 1, 2, 3],
            "at": 3.2,
            "left_text": "あいう",
            "right_text": "えお",
        },
    )
    assert res4.status_code == 200, res4.text
    assert [(c["start"], c["end"], c["text"]) for c in _cues(client)] == [
        (0.0, 3.2, "あいう"),
        (3.2, 5.2, "えお"),
    ]

    # Undo back to 5 cues and test 5 -> 2
    client.post("/api/cues/undo", headers=AUTH)
    client.post("/api/cues/undo", headers=AUTH)
    res5 = client.post(
        "/api/cues/resplit",
        headers=AUTH,
        json={
            "indices": [0, 1, 2, 3, 4],
            "at": 2.1,
            "left_text": "あい",
            "right_text": "うえお",
        },
    )
    assert res5.status_code == 200, res5.text
    assert [(c["start"], c["end"], c["text"]) for c in _cues(client)] == [
        (0.0, 2.1, "あい"),
        (2.1, 5.2, "うえお"),
    ]


def test_resplit_mid_cue_translations_stale_and_short_track_padding(client: TestClient) -> None:
    _seed(
        client,
        [
            {"start": 0.0, "end": 1.0, "text": "前"},
            {"start": 1.0, "end": 3.0, "text": "今日は晴れ"},
            {"start": 3.0, "end": 4.0, "text": "後"},
        ],
    )
    # Active zh-Hans track (3 entries)
    client.post(
        "/api/translations",
        headers=AUTH,
        json={"lang": "zh-Hans", "texts": ["前译", "今天晴天", "后译"]},
    )
    # Background en track (3 entries, then truncated to 2 to verify safe padding)
    r_en = client.post(
        "/api/translations",
        headers=AUTH,
        json={"lang": "en", "texts": ["Prev", "Sunny today", "After"]},
    )
    assert r_en.status_code == 201, r_en.text
    sid = client.cookies.get("kikusub_sid")
    en_track = client.app.state.sessions.get(sid).translations["en"]
    en_track.texts.pop()
    en_track.base.pop()

    res = client.post(
        "/api/cues/resplit",
        headers=AUTH,
        json={
            "indices": [0, 1, 2],
            "at": 2.0,
            "left_text": "前今日は",
            "right_text": "晴れ後",
            "translations": {"zh-Hans": ["前译今天", "晴天后译"]},
        },
    )
    assert res.status_code == 200, res.text

    zh = _track(client, "zh-Hans")
    assert zh["texts"] == ["前译今天", "晴天后译"]
    assert zh["base"] == ["前今日は", "晴れ後"]
    assert zh["stale"] == []
    assert zh["ai_initial"] == ["", ""]

    en = _track(client, "en")
    assert en["texts"] == ["Prev Sunny today", ""]
    # Background track kept old joined bases, so mid-cue mismatch triggers stale!
    assert en["base"] == ["前今日は晴れ", ""]
    assert 0 in en["stale"]


def test_resplit_gap_preserves_existing_stale(client: TestClient) -> None:
    _seed(
        client,
        [
            {"start": 0.0, "end": 1.0, "text": "一"},
            {"start": 1.0, "end": 2.0, "text": "二"},
            {"start": 2.0, "end": 3.0, "text": "三"},
        ],
    )
    client.post(
        "/api/translations",
        headers=AUTH,
        json={"lang": "zh-Hans", "texts": ["一译", "二译", "三译"]},
    )
    # Modify cue 0 text so index 0 becomes stale
    r_patch = client.patch(
        "/api/cues/0",
        headers=AUTH,
        json={"text": "一改"},
    )
    assert r_patch.status_code == 200, r_patch.text
    assert 0 in _track(client, "zh-Hans")["stale"]

    # Gap resplit without explicit translations
    res = client.post(
        "/api/cues/resplit",
        headers=AUTH,
        json={
            "indices": [0, 1, 2],
            "at": 2.0,
            "left_text": "一改二",
            "right_text": "三",
        },
    )
    assert res.status_code == 200, res.text
    zh = _track(client, "zh-Hans")
    assert zh["texts"] == ["一译二译", "三译"]
    assert zh["base"] == ["一二", "三"]
    assert zh["stale"] == [0]


def test_resplit_overlapping_cues_envelope_and_flags(client: TestClient) -> None:
    seeded = _seed(
        client,
        [
            {"start": 0.0, "end": 2.5, "text": "重1"},
            {"start": 1.0, "end": 2.0, "text": "重2"},
            {"start": 2.0, "end": 3.0, "text": "尾"},
        ],
    )
    # Flag cue 1 (which spans 1.0..2.0 and will be split at 1.5)
    r_flag = client.post(
        "/api/cues/uncertain",
        headers=AUTH,
        json={"cue_id": seeded[1]["id"], "on": True},
    )
    assert r_flag.status_code == 200, r_flag.text

    res = client.post(
        "/api/cues/resplit",
        headers=AUTH,
        json={
            "indices": [0, 1, 2],
            "at": 1.5,
            "left_text": "左半",
            "right_text": "右半",
        },
    )
    assert res.status_code == 200, res.text
    cues = _cues(client)
    assert len(cues) == 2
    assert cues[0]["start"] == 0.0
    assert cues[0]["end"] == 1.5
    assert cues[1]["start"] == 1.5
    # Envelope max(end) across span is 3.0
    assert cues[1]["end"] == 3.0

    # Both new cues inherit uncertain flag because a split_member was flagged
    flagged_ids = {f["id"] for f in res.json()["uncertain"]}
    assert flagged_ids == {cues[0]["id"], cues[1]["id"]}

    # Undo restores original 3 cues and original 1 flag
    undo_res = client.post("/api/cues/undo", headers=AUTH)
    assert len(undo_res.json()["cues"]) == 3
    assert len(undo_res.json()["uncertain"]) == 1


def test_resplit_flags_pure_left_right_split_inheritance() -> None:
    c1 = SubtitleCue(start=0.0, end=1.0, text="a", id="c1")
    c2 = SubtitleCue(start=1.0, end=2.0, text="b", id="c2")
    c3 = SubtitleCue(start=2.0, end=3.0, text="c", id="c3")
    left_new = SubtitleCue(start=0.0, end=1.5, text="ab1", id="c1")
    right_new = SubtitleCue(start=1.5, end=3.0, text="b2c", id="c_new")

    # Only left_member flagged -> only left_new inherits
    flags_left = [{"id": "c1", "start": 0.0, "end": 1.0, "text": "a", "at": 0.5}]
    out_l = resplit_flags(flags_left, [c1], [c3], [c2], left_new, right_new, at=1.5)
    assert [f["id"] for f in out_l] == ["c1"]

    # Only right_member flagged -> only right_new inherits
    flags_right = [{"id": "c3", "start": 2.0, "end": 3.0, "text": "c", "at": 2.5}]
    out_r = resplit_flags(flags_right, [c1], [c3], [c2], left_new, right_new, at=1.5)
    assert [f["id"] for f in out_r] == ["c_new"]

    # Overlapping split_members -> both inherit
    flags_split = [{"id": "c2", "start": 1.0, "end": 2.0, "text": "b", "at": 1.5}]
    out_s = resplit_flags(flags_split, [c1], [c3], [c2], left_new, right_new, at=1.5)
    assert {f["id"] for f in out_s} == {"c1", "c_new"}


def test_resplit_validation_errors_422(client: TestClient) -> None:
    _seed(
        client,
        [
            {"start": 0.0, "end": 1.0, "text": "一"},
            {"start": 1.0, "end": 2.0, "text": "二"},
            {"start": 2.0, "end": 3.0, "text": "三"},
        ],
    )

    # Empty indices
    r0 = client.post(
        "/api/cues/resplit",
        headers=AUTH,
        json={"indices": [], "at": 0.5, "left_text": "a", "right_text": "b"},
    )
    assert r0.status_code == 422
    assert "至少选中 1 条" in r0.json()["detail"]

    # Single cue playhead too close to edge (< 50ms)
    r0_edge = client.post(
        "/api/cues/resplit",
        headers=AUTH,
        json={"indices": [0], "at": 0.02, "left_text": "a", "right_text": "b"},
    )
    assert r0_edge.status_code == 422

    # Non-contiguous indices
    r1 = client.post(
        "/api/cues/resplit",
        headers=AUTH,
        json={"indices": [0, 2], "at": 1.5, "left_text": "a", "right_text": "b"},
    )
    assert r1.status_code == 422
    assert "不连续" in r1.json()["detail"]

    # Playhead outside or < 50ms from edge
    r2 = client.post(
        "/api/cues/resplit",
        headers=AUTH,
        json={"indices": [0, 1], "at": 0.02, "left_text": "a", "right_text": "b"},
    )
    assert r2.status_code == 422

    r3 = client.post(
        "/api/cues/resplit",
        headers=AUTH,
        json={"indices": [0, 1], "at": 2.5, "left_text": "a", "right_text": "b"},
    )
    assert r3.status_code == 422

    # Both texts empty
    r4 = client.post(
        "/api/cues/resplit",
        headers=AUTH,
        json={"indices": [0, 1], "at": 1.0, "left_text": "  ", "right_text": ""},
    )
    assert r4.status_code == 422

    # Single-side empty is allowed
    r5 = client.post(
        "/api/cues/resplit",
        headers=AUTH,
        json={"indices": [0, 1], "at": 1.0, "left_text": "一二", "right_text": ""},
    )
    assert r5.status_code == 200


def test_resplit_rejects_same_range_block(client: TestClient) -> None:
    _seed(
        client,
        [
            {"start": 0.0, "end": 1.0, "text": "日本語"},
            {"start": 0.0, "end": 1.0, "text": "中文"},
        ],
    )
    r_block = client.post(
        "/api/cues/resplit",
        headers=AUTH,
        json={"indices": [0, 1], "at": 0.5, "left_text": "a", "right_text": "b"},
    )
    assert r_block.status_code == 422
    assert "同一时间区间" in r_block.json()["detail"]

    r_single = client.post(
        "/api/cues/resplit",
        headers=AUTH,
        json={"indices": [1], "at": 0.5, "left_text": "a", "right_text": "b"},
    )
    assert r_single.status_code == 422
    assert "同一时间区间" in r_single.json()["detail"]


def test_resplit_single_cue_1_to_2_translations_flags_and_undo(client: TestClient) -> None:
    seeded = _seed(
        client,
        [{"start": 685.0, "end": 689.65, "text": "しょうがないないいよ"}],
    )
    orig = seeded[0]

    r_zh = client.post(
        "/api/translations",
        headers=AUTH,
        json={"lang": "zh-Hans", "texts": ["真拿你没办法 好吧"]},
    )
    assert r_zh.status_code == 201, r_zh.text
    r_en = client.post(
        "/api/translations",
        headers=AUTH,
        json={"lang": "en", "texts": ["Can't help it, fine"]},
    )
    assert r_en.status_code == 201, r_en.text
    r_flag = client.post(
        "/api/cues/uncertain",
        headers=AUTH,
        json={"cue_id": orig["id"], "on": True},
    )
    assert r_flag.status_code == 200, r_flag.text

    res = client.post(
        "/api/cues/resplit",
        headers=AUTH,
        json={
            "indices": [0],
            "at": 686.739,
            "left_text": "しょうがないな",
            "right_text": "いいよ",
            "translations": {"zh-Hans": ["真拿你没办法", "好吧"]},
        },
    )
    assert res.status_code == 200, res.text
    body = res.json()
    assert body["index"] == 0

    cues = _cues(client)
    assert len(cues) == 2
    assert (cues[0]["start"], cues[0]["end"], cues[0]["text"]) == (
        685.0,
        686.739,
        "しょうがないな",
    )
    assert (cues[1]["start"], cues[1]["end"], cues[1]["text"]) == (
        686.739,
        689.65,
        "いいよ",
    )
    assert cues[0]["id"] == orig["id"]
    assert cues[1]["id"] != orig["id"]

    zh = _track(client, "zh-Hans")
    assert zh["texts"] == ["真拿你没办法", "好吧"]
    assert zh["base"] == ["しょうがないな", "いいよ"]
    assert zh["stale"] == []
    assert zh["ai_initial"] == ["", ""]

    en = _track(client, "en")
    assert en["texts"] == ["Can't help it, fine", ""]
    assert en["base"] == ["しょうがないないいよ", ""]
    assert 0 in en["stale"]

    assert {f["id"] for f in body["uncertain"]} == {cues[0]["id"], cues[1]["id"]}
    assert body["undo_label"] == "重断第 1 条字幕为 2 条"

    hist = client.get("/api/cues/history", headers=AUTH).json()["items"]
    assert hist[-1]["label"] == "重断第 1 条字幕为 2 条"
    assert hist[-1]["focus_index"] == 0
    assert hist[-1]["focus_time"] == 685.0

    undo_res = client.post("/api/cues/undo", headers=AUTH)
    assert undo_res.status_code == 200, undo_res.text
    restored = _cues(client)
    assert len(restored) == 1
    assert restored[0]["id"] == orig["id"]
    assert restored[0]["text"] == "しょうがないないいよ"
    assert _track(client, "zh-Hans")["texts"] == ["真拿你没办法 好吧"]
    assert _track(client, "en")["texts"] == ["Can't help it, fine"]
    assert len(undo_res.json()["uncertain"]) == 1

    redo_res = client.post("/api/cues/redo", headers=AUTH)
    assert redo_res.status_code == 200, redo_res.text
    assert len(_cues(client)) == 2
