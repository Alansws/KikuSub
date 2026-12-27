"""整表替换不能丢「疑难句标记」与「校对断点」（BUG-1 / BUG-2，2026-12-09）。

背景：`cue.id` 由（起止时间 + 文本）算出（`core.review_flags.make_cue_id`），所以
**改文本必然换 id**，而疑难句标记按 id 跟随。前端两条整表替换路径（清理标点 / 查找
替换）此前只发 `{start, end, text}`，于是在 `/api/cues/replace-all` 上「清一次标点 →
标记静默消失」。修复是让前端原样回传 `id`；这里守住三条验收断言（执行方案 §6 的 0.4）：

① 标一条疑难 → 整表替换（带 id）→ `uncertain` 仍为 1（**修之前这条会红**）；
② 打一个校对断点 → 整表替换 → 断点仍指向同一句（修 BUG-1 时不许把这条路弄坏）；
③ 同一场景下断点的 `text` 锚点已同步成新文本（此前显示的是清理前的旧文本）。
"""

from __future__ import annotations

from pathlib import Path

import pytest

pytest.importorskip("fastapi")

from fastapi.testclient import TestClient  # noqa: E402

from server.app import create_app  # noqa: E402
from server.config import ServerConfig  # noqa: E402

TOKEN = "cue-id-token"
AUTH = {"Authorization": f"Bearer {TOKEN}"}

BASE_CUES = [
    {"start": 0.0, "end": 1.0, "text": "あっ、すごい"},
    {"start": 1.0, "end": 2.0, "text": "そうだね"},
]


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


def _seed(client: TestClient) -> list[dict]:
    """导入两条字幕，返回服务端补号之后的表。"""
    client.post("/api/cues", headers=AUTH, json={"cues": BASE_CUES, "label": "导入字幕"})
    return _cues(client)


def _replace_all(client: TestClient, cues: list[dict], label: str = "清理标点") -> dict:
    res = client.post(
        "/api/cues/replace-all",
        headers=AUTH,
        json={
            "label": label,
            "cues": [
                {"start": c["start"], "end": c["end"], "text": c["text"], "id": c["id"]}
                for c in cues
            ],
        },
    )
    assert res.status_code == 200, res.text
    return res.json()


# --------------------------------------------------------------------------- ① 疑难标记


def test_uncertain_flag_survives_replace_all_with_id(client: TestClient) -> None:
    """① 带 id 的整表替换必须保住疑难标记（这是 BUG-1 的修复验收）。"""
    cues = _seed(client)
    client.post("/api/cues/uncertain", headers=AUTH, json={"index": 0, "on": True})
    assert len(client.get("/api/cues/uncertain", headers=AUTH).json()["uncertain"]) == 1

    cues[0]["text"] = "すごい"  # 模拟清理标点 / 句首语气词之后的文本
    data = _replace_all(client, cues)

    assert [cue["text"] for cue in data["cues"]] == ["すごい", "そうだね"]
    assert len(data["uncertain"]) == 1, "带上 id 之后标记不该丢"
    assert data["uncertain"][0]["text"] == "すごい", "锚点文本要跟着刷新"


def test_uncertain_flag_survives_without_id_when_time_is_same(client: TestClient) -> None:
    """2026-12-11 起，不带 id 但「时间没变」的整表回传按同下标继承 id。

    这是给旧客户端 / 波形调轴这类「只改文本或只改时间」的回传兜底：条数一致、
    同一句仍占同一个位置，就没有理由把它当成另一句话、顺手清掉人工标记。
    """
    cues = _seed(client)
    client.post("/api/cues/uncertain", headers=AUTH, json={"index": 0, "on": True})

    res = client.post(
        "/api/cues/replace-all",
        headers=AUTH,
        json={
            "label": "清理标点",
            "cues": [
                {"start": c["start"], "end": c["end"], "text": "すごい" if i == 0 else c["text"]}
                for i, c in enumerate(cues)
            ],
        },
    )
    assert res.status_code == 200
    data = res.json()
    assert [item["id"] for item in data["uncertain"]] == [cues[0]["id"]]
    assert data["uncertain"][0]["text"] == "すごい"
    assert "uncertain_dropped" not in data


def test_uncertain_flag_drops_without_id_when_whole_line_changed(client: TestClient) -> None:
    """边界：文本与时间**都**变了 = 另一句话，不能把旧标记贴上去。"""
    cues = _seed(client)
    client.post("/api/cues/uncertain", headers=AUTH, json={"index": 0, "on": True})
    res = client.post(
        "/api/cues/replace-all",
        headers=AUTH,
        json={
            "label": "换一版稿",
            "cues": [
                {"start": 10.0, "end": 11.0, "text": "全新的句子"},
                {"start": 11.0, "end": 12.0, "text": cues[1]["text"]},
            ],
        },
    )
    assert res.status_code == 200
    data = res.json()
    assert data["uncertain"] == []
    # BUG-2：丢掉的条数要如实回报，路由据此提示用户
    assert data.get("uncertain_dropped") == 1


def test_uncertain_dropped_absent_when_nothing_lost(client: TestClient) -> None:
    """没丢就不出现这个字段（避免每个响应都挂一个恒为 0 的键）。"""
    cues = _seed(client)
    client.post("/api/cues/uncertain", headers=AUTH, json={"index": 0, "on": True})
    data = _replace_all(client, cues)
    assert "uncertain_dropped" not in data


def test_unchanged_table_keeps_flags(client: TestClient) -> None:
    """原样提交（文本没变、id 也没变）不许动标记。"""
    cues = _seed(client)
    client.post("/api/cues/uncertain", headers=AUTH, json={"index": 1, "on": True})
    data = _replace_all(client, cues, label="原样提交")
    assert [item["id"] for item in data["uncertain"]] == [cues[1]["id"]]


# --------------------------------------------------------------------------- ② 校对断点


def test_bookmark_survives_replace_all(client: TestClient) -> None:
    """② 断点靠 `cue_start` 定位，改文本也必须仍指向同一句。"""
    cues = _seed(client)
    client.post(
        "/api/bookmark",
        headers=AUTH,
        json={
            "time": cues[0]["start"],
            "cue_index": 0,
            "cue_start": cues[0]["start"],
            "cue_end": cues[0]["end"],
            "text": cues[0]["text"],
            "label": "标记校对断点",
        },
    )

    cues[0]["text"] = "すごい"
    data = _replace_all(client, cues)

    bookmark = data["bookmark"]
    assert bookmark["cue_index"] == 0
    assert bookmark["cue_start"] == pytest.approx(cues[0]["start"])
    # ③ 锚点文本必须同步成新文本（此前会留旧文本）
    assert bookmark["text"] == "すごい"


def test_bookmark_text_not_touched_when_index_drifts(client: TestClient) -> None:
    """整表换了一版稿（起点全变）时不动断点：交给前端的就近兜底，别写坏锚点。"""
    _seed(client)
    client.post(
        "/api/bookmark",
        headers=AUTH,
        json={
            "time": 0.0,
            "cue_index": 0,
            "cue_start": 0.0,
            "cue_end": 1.0,
            "text": "あっ、すごい",
            "label": "标记校对断点",
        },
    )

    shifted = [
        {"start": 100.0, "end": 101.0, "text": "全然別の稿", "id": ""},
        {"start": 101.0, "end": 102.0, "text": "二行目", "id": ""},
    ]
    res = client.post("/api/cues/replace-all", headers=AUTH, json={"label": "换稿", "cues": shifted})
    assert res.status_code == 200
    bookmark = res.json()["bookmark"]
    assert bookmark["cue_index"] == 0
    assert bookmark["text"] == "あっ、すごい", "起点漂了就别硬改锚点文本"


# --------------------------------------------------------------------------- 历史


def test_replace_all_is_one_history_step_and_undo_restores_flags(client: TestClient) -> None:
    """带 id 的整表替换仍然只压一步历史，⌘Z 一次退回文本与标记锚点。"""
    cues = _seed(client)
    client.post("/api/cues/uncertain", headers=AUTH, json={"index": 0, "on": True})
    cues[0]["text"] = "すごい"
    _replace_all(client, cues)

    undo = client.post("/api/cues/undo", headers=AUTH)
    assert undo.status_code == 200, undo.text
    data = undo.json()
    assert data["cues"][0]["text"] == "あっ、すごい"
    assert len(data["uncertain"]) == 1


# --------------------------------------------------------------------------- 无变化不记历史


def _history_items(client: TestClient) -> list[dict]:
    return client.get("/api/cues/history", headers=AUTH).json()["items"]


def _seed_with_translation(client: TestClient) -> tuple[list[dict], list[str]]:
    cues = _seed(client)
    texts = ["译文一", "译文二"]
    res = client.post(
        "/api/translations",
        headers=AUTH,
        json={"lang": "zh-Hans", "texts": texts},
    )
    assert res.status_code == 201, res.text
    return cues, texts


def _replace_all_both(
    client: TestClient,
    cues: list[dict],
    texts: list[str],
    label: str = "查找替换（测试）",
    *,
    with_id: bool = True,
) -> dict:
    payload_cues = [
        {
            "start": c["start"],
            "end": c["end"],
            "text": c["text"],
            **({"id": c["id"]} if with_id else {}),
        }
        for c in cues
    ]
    res = client.post(
        "/api/cues/replace-all",
        headers=AUTH,
        json={"label": label, "cues": payload_cues, "lang": "zh-Hans", "texts": texts},
    )
    assert res.status_code == 200, res.text
    return res.json()


def test_replace_all_noop_does_not_record_history(client: TestClient) -> None:
    cues, texts = _seed_with_translation(client)
    before = _history_items(client)

    data = _replace_all_both(client, cues, texts, label="原样提交")

    assert len(_history_items(client)) == len(before), "内容完全一致时不得压入幽灵历史步"
    assert data["cues"] == cues
    assert client.get("/api/translations", headers=AUTH).json()["items"][0]["texts"] == texts


def test_replace_all_noop_without_ids_does_not_record_history(client: TestClient) -> None:
    cues, texts = _seed_with_translation(client)
    before = _history_items(client)

    data = _replace_all_both(client, cues, texts, with_id=False)

    assert len(_history_items(client)) == len(before)
    assert [c["id"] for c in data["cues"]] == [c["id"] for c in cues], "空 id 视为未指定，不应改旧 id"


def test_replace_all_only_cues_changed_records_one_step(client: TestClient) -> None:
    cues, texts = _seed_with_translation(client)
    before = _history_items(client)
    changed = [dict(c) for c in cues]
    changed[0]["text"] = "改过的原文"

    data = _replace_all_both(client, changed, texts, label="只改原文")

    after = _history_items(client)
    assert len(after) == len(before) + 1
    assert after[-1]["label"] == "只改原文"
    assert [c["text"] for c in data["cues"]] == ["改过的原文", cues[1]["text"]]
    assert client.get("/api/translations", headers=AUTH).json()["items"][0]["texts"] == texts


def test_replace_all_only_texts_changed_records_one_step(client: TestClient) -> None:
    cues, texts = _seed_with_translation(client)
    before = _history_items(client)
    changed_texts = ["译文一改", "译文二改"]

    data = _replace_all_both(client, cues, changed_texts, label="只改译文")

    after = _history_items(client)
    assert len(after) == len(before) + 1
    assert after[-1]["label"] == "只改译文"
    assert [c["id"] for c in data["cues"]] == [c["id"] for c in cues]
    assert (
        client.get("/api/translations", headers=AUTH).json()["items"][0]["texts"]
        == changed_texts
    )
