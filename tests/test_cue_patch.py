"""批量结构修订（POST /api/cues/batch-ops）与 max_cpl 透出回归测试。"""

from __future__ import annotations

from pathlib import Path

import pytest

pytest.importorskip("fastapi")

from fastapi.testclient import TestClient  # noqa: E402

from core.ai_proposal import source_digest  # noqa: E402
from server.app import create_app  # noqa: E402
from server.config import ServerConfig  # noqa: E402

TOKEN = "cue-patch-token"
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


def test_batch_ops_mixed_merge_delete_insert_and_undo(client: TestClient) -> None:
    seeded = _seed(
        client,
        [
            {"start": 0.0, "end": 1.0, "text": "あ"},
            {"start": 1.0, "end": 2.0, "text": "い"},  # deleted (non-contiguous across merge)
            {"start": 2.0, "end": 3.0, "text": "う"},
            {"start": 3.0, "end": 4.0, "text": "え"},
            {"start": 4.0, "end": 5.0, "text": "お"},
            {"start": 5.0, "end": 6.0, "text": "か"},  # deleted
            {"start": 6.0, "end": 7.0, "text": "き"},
            {"start": 7.0, "end": 8.0, "text": "く"},
        ],
    )
    r_zh = client.post(
        "/api/translations",
        headers=AUTH,
        json={"lang": "zh-Hans", "texts": ["t1", "t2", "t3", "t4", "t5", "t6", "t7", "t8"]},
    )
    assert r_zh.status_code == 201, r_zh.text

    sid = client.cookies.get("kikusub_sid")
    session = client.app.state.sessions.get(sid)
    assert session is not None
    # Mark cue 4 (index 3) and cue 6 (index 5) as uncertain
    client.post(
        "/api/cues/uncertain",
        headers=AUTH,
        json={"cue_id": seeded[3]["id"], "on": True, "note": "unc-merge"},
    )
    client.post(
        "/api/cues/uncertain",
        headers=AUTH,
        json={"cue_id": seeded[5]["id"], "on": True, "note": "unc-del"},
    )

    before_digest = source_digest([c["text"] for c in seeded])

    res = client.post(
        "/api/cues/batch-ops",
        headers=AUTH,
        json={
            "expected_digest": before_digest,
            "ops": [
                # merge 3..4 with custom text
                {"op": "merge", "indices": [3, 4], "text": "うえ_merged"},
                # merge 7..8 with whitespace text -> fallback to join_cue_texts
                {"op": "merge", "indices": [7, 8], "text": "   "},
                # non-contiguous delete spanning across merge [3,4]
                {"op": "delete", "indices": [2, 6]},
                # insert with explicit after=4 (last_1 of merge [3,4]), twice to check order preservation
                {"op": "insert", "start": 4.05, "end": 4.45, "text": "ins_a", "after": 4},
                {"op": "insert", "start": 4.5, "end": 4.9, "text": "ins_b", "after": 4},
                # insert without after -> sorted by start (0.5 < 1.0, between cue 1 (0..1) and ...)
                # Actually start=0.05 < 0.0? No, start=0.5 > 0.0 so after cue 1 (start=0.0)!
                {"op": "insert", "start": 0.5, "end": 0.9, "text": "ins_time"},
            ],
        },
    )
    assert res.status_code == 200, res.text
    data = res.json()
    assert data["count_before"] == 8
    assert data["count_after"] == 7  # 8 - 1 (merge 3..4) - 1 (merge 7..8) - 2 (del) + 3 (ins) = 7
    assert data["applied_ops"] == 6
    assert data["merged"] == 2
    assert data["deleted"] == 2
    assert data["inserted"] == 3
    assert data["dry_run"] is False
    assert data["can_undo"] is True
    assert "qa_synced" in data
    assert "edited_cue_ids" not in data

    got = _cues(client)
    assert [c["text"] for c in got] == [
        "あ",
        "ins_time",
        "うえ_merged",
        "ins_a",
        "ins_b",
        "お",
        "きく",
    ]
    assert got[2]["start"] == 2.0 and got[2]["end"] == 4.0
    assert got[6]["start"] == 6.0 and got[6]["end"] == 8.0
    assert data["cues_digest"] == source_digest([c["text"] for c in got])

    # Translations 4-arrays stay in sync
    zh = _track(client, "zh-Hans")
    assert zh["texts"] == ["t1", "", "t3 t4", "", "", "t5", "t7 t8"]

    # Uncertain flags: merged cue keeps flag, deleted cue's flag is dropped
    assert [u["id"] for u in session.uncertain] == [got[2]["id"]]

    # Single-step undo restores all 8 original cues and translations
    undo_res = client.post("/api/cues/undo", headers=AUTH)
    assert undo_res.status_code == 200, undo_res.text
    assert [c["text"] for c in _cues(client)] == [c["text"] for c in seeded]
    assert _track(client, "zh-Hans")["texts"] == [
        "t1", "t2", "t3", "t4", "t5", "t6", "t7", "t8"
    ]


def test_batch_ops_dry_run_no_mutation_or_undo(client: TestClient) -> None:
    seeded = _seed(
        client,
        [
            {"start": 0.0, "end": 1.0, "text": "あ"},
            {"start": 1.0, "end": 2.0, "text": "い"},
        ],
    )
    before_digest = source_digest([c["text"] for c in seeded])
    res = client.post(
        "/api/cues/batch-ops",
        headers=AUTH,
        json={
            "dry_run": True,
            "ops": [{"op": "merge", "indices": [1, 2]}],
        },
    )
    assert res.status_code == 200, res.text
    data = res.json()
    assert data["dry_run"] is True
    assert data["count_before"] == 2
    assert data["count_after"] == 1
    assert data["cues_digest"] == before_digest
    assert data["qa_synced"] is False
    # Review cues untouched
    assert [c["text"] for c in _cues(client)] == ["あ", "い"]


@pytest.mark.parametrize(
    "payload",
    [
        # Conflict: same index in merge and delete
        {"ops": [{"op": "merge", "indices": [1, 2]}, {"op": "delete", "indices": [2]}]},
        # insert.after inside merge [1, 2] (after=1)
        {"ops": [{"op": "merge", "indices": [1, 2]}, {"op": "insert", "start": 0.5, "end": 0.8, "text": "x", "after": 1}]},
        # Non-contiguous merge
        {"ops": [{"op": "merge", "indices": [1, 3]}]},
        # Out-of-bounds index
        {"ops": [{"op": "delete", "indices": [4]}]},
        # Invalid insert timing (end <= start)
        {"ops": [{"op": "insert", "start": 2.0, "end": 2.0, "text": "x"}]},
        # extra="forbid" on op
        {"ops": [{"op": "merge", "indices": [1, 2], "start": 0.0}]},
        # extra="forbid" on request (from/to)
        {"ops": [{"op": "delete", "indices": [1]}], "from": 1},
        # StrictInt rejects JSON bool in indices
        {"ops": [{"op": "delete", "indices": [True]}]},
        # StrictInt rejects JSON bool in after
        {"ops": [{"op": "insert", "start": 0.1, "end": 0.5, "text": "x", "after": False}]},
    ],
)
def test_batch_ops_validation_422_zero_write(client: TestClient, payload: dict) -> None:
    _seed(
        client,
        [
            {"start": 0.0, "end": 1.0, "text": "あ"},
            {"start": 1.0, "end": 2.0, "text": "い"},
            {"start": 2.0, "end": 3.0, "text": "う"},
        ],
    )
    res = client.post("/api/cues/batch-ops", headers=AUTH, json=payload)
    assert res.status_code == 422, res.text
    assert [c["text"] for c in _cues(client)] == ["あ", "い", "う"]


def test_batch_ops_expected_digest_mismatch_409(client: TestClient) -> None:
    _seed(client, [{"start": 0.0, "end": 1.0, "text": "あ"}])
    res = client.post(
        "/api/cues/batch-ops",
        headers=AUTH,
        json={
            "expected_digest": "deadbeef",
            "ops": [{"op": "delete", "indices": [1]}],
        },
    )
    assert res.status_code == 409, res.text
    assert [c["text"] for c in _cues(client)] == ["あ"]


def test_batch_ops_sensitive_mode_redacted(client: TestClient) -> None:
    _seed(
        client,
        [
            {"start": 0.0, "end": 1.0, "text": "秘密A"},
            {"start": 1.0, "end": 2.0, "text": "秘密B"},
        ],
    )
    client.post("/api/session/mode", headers=AUTH, json={"mode": "sensitive", "remember": False})
    res = client.post(
        "/api/cues/batch-ops",
        headers=AUTH,
        json={"ops": [{"op": "merge", "indices": [1, 2], "text": "秘密AB"}]},
    )
    assert res.status_code == 200, res.text
    body = res.json()
    assert body["mode"] == "sensitive"
    assert body["redacted"] is True
    assert "秘密" not in res.text


def test_ai_prompt_translate_exposes_max_cpl(client: TestClient) -> None:
    _seed(
        client,
        [
            {"start": 0.0, "end": 1.0, "text": "あ"},
            {"start": 1.0, "end": 2.0, "text": "い"},
            {"start": 2.0, "end": 3.0, "text": "う"},
        ],
    )
    # Regular translate branch
    r1 = client.get(
        "/api/ai/prompt",
        headers=AUTH,
        params={"kind": "translate", "lang": "zh-Hans"},
    )
    assert r1.status_code == 200, r1.text
    assert r1.json()["max_cpl"] == 14

    # Sparse indices translate branch
    r2 = client.get(
        "/api/ai/prompt",
        headers=AUTH,
        params={"kind": "translate", "lang": "zh-Hans", "indices": "1,3"},
    )
    assert r2.status_code == 200, r2.text
    assert r2.json()["max_cpl"] == 14
