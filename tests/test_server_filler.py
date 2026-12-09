"""`POST /api/cues/clean-fillers` 与 `GET/POST /api/fillers` 的服务端契约。

用户场景（执行方案 §3）：转写出来的句首爱带「あっ」「あー」「んっ」。这层是**可审查**
的清理——先看命中，再决定删；删完必须守住三件事：

1. **一步历史**：一次 `replace_review(record=True)`，⌘Z 一次全退；
2. **标记不丢**：`cue.id` 由（时间 + 文本）算出，改文本必然换号，所以提交时必须原样
   回传旧 id，否则疑难句标记 / 校对断点会静默消失（§5 BUG-1）；
3. **时间码不动**：V1 只改文本（§3.5 的产品取舍，不是技术限制）。

外加一条本仓库的既有红线：sensitive 模式零正文回显（`core/sensitive.py`），
命中列表里装的就是字幕正文，敏感片源下一个字都不能出现在响应里。
"""

from __future__ import annotations

from pathlib import Path

import pytest

pytest.importorskip("fastapi")
from fastapi.testclient import TestClient  # noqa: E402

from core import filler_clean  # noqa: E402
from server.app import create_app  # noqa: E402
from server.config import ServerConfig  # noqa: E402

TOKEN = "filler-token"
AUTH = {"Authorization": f"Bearer {TOKEN}", "X-Kikusub-Actor": "cli"}

#: 11 条真实语料（执行方案 §7.2 的 ch01 安全档命中断言就是这 11 条）+ 4 条护栏反例。
SAFE_CUES = [
    "ちゅ…ん…くる…",
    "ちゅ…んんっ",
    "ちゅ…どんどん",
    "はぁ、マゾせーし…",
    "あー、そうそうそうそうそう",
    "あー…すごい出て",
    "あー、ダメダメ",
    "あー、ちょっと我慢して…",
    "ぺろっ、気持ちいいね…",
    "じゅるっ、じゅるるっ…",
    "すぅ…きんたんから…",
]

#: 只有勾了敏感档才会命中的 5 条（§7.2 全档 16 - 安全档 11）。
SENSITIVE_CUES = [
    "ん、あむぅ…",
    "ん、ふぅ…はぁ…ん、だす",
    "ん、出したら…",
    "ん、ちゅ…",
    "その、全身から…",
]

#: 护栏反例：安全档下必须一条都不动（规则 2 / 3 / 5 / 6 / 7 各挡一类）。
GUARD_CUES = [
    "あーそうだよね、早く動かしたい",  # `ー` 不在 BOUNDARY
    "いっぱいしたいでしょ?",  # `いっ` 后面不是边界
    "はぁ？何それ",  # 规则 4 问号护航
    "ぺろっ、ぺろぺろ…",  # 规则 7 连续拟声串
]

ALL_TEXT = SAFE_CUES + SENSITIVE_CUES + GUARD_CUES


def _cues_payload(texts: list[str], *, tail_start: float | None = None) -> list[dict]:
    """按固定节奏铺时间码；`tail_start` 给最后一条单独摆位置（测「新加的句子」）。"""
    out = []
    for index, text in enumerate(texts):
        start = (
            float(tail_start)
            if tail_start is not None and index == len(texts) - 1
            else round(index * 1.5, 3)
        )
        out.append({"start": start, "end": round(start + 1.2, 3), "text": text})
    return out


@pytest.fixture()
def client(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> TestClient:
    # 词表落在 tmp，绝不碰仓库根的 lexicon.json。
    monkeypatch.setenv("KIKUSUB_LEXICON_PATH", str(tmp_path / "lexicon.json"))
    config = ServerConfig(
        token=TOKEN,
        output_dir=tmp_path,
        settings_path=tmp_path / "settings.json",
    )
    app = create_app(config)
    test_client = TestClient(app)
    media = tmp_path / "ep.mp4"
    media.write_bytes(b"v")
    mid = test_client.post("/api/media", headers=AUTH, json={"path": str(media)}).json()["id"]
    test_client.post("/api/session/bind", headers=AUTH, json={"media_id": mid})
    cues = _cues_payload(ALL_TEXT)
    res = test_client.post("/api/cues", headers=AUTH, json={"cues": cues, "label": "导入字幕"})
    assert res.status_code == 200, res.text
    return test_client


def _texts(client: TestClient) -> list[str]:
    return [cue["text"] for cue in client.get("/api/cues", headers=AUTH).json()["cues"]]


def _times(client: TestClient) -> list[tuple[float, float]]:
    cues = client.get("/api/cues", headers=AUTH).json()["cues"]
    return [(cue["start"], cue["end"]) for cue in cues]


def _history(client: TestClient) -> dict:
    return client.get("/api/cues/history", headers=AUTH).json()


# --------------------------------------------------------------------------- 预览


def test_dry_run_matches_core_plan(client: TestClient) -> None:
    """预览必须逐条等于内核 `plan_clean()` 的结果（预览看到的 = 跑出来的）。"""
    plan = filler_clean.plan_clean(ALL_TEXT)
    res = client.post(
        "/api/cues/clean-fillers",
        headers=AUTH,
        json={"dry_run": True, "tier": "safe"},
    )
    assert res.status_code == 200, res.text
    data = res.json()

    assert data["dry_run"] is True
    assert data["applied"] is False
    assert data["tier"] == "safe"
    assert data["total"] == len(ALL_TEXT)
    assert data["total_in_scope"] == len(ALL_TEXT)
    # §7.2 的数字：安全档 11 条命中
    assert data["changed"] == plan.changed
    assert len(data["changed"]) == 11
    assert [hit["index"] for hit in data["hits"]] == plan.changed
    assert data["removed"] == len(plan.changed)  # 每条都只剥 1 个词
    # 字幕表一个字段都没动
    assert _texts(client) == ALL_TEXT
    assert data["can_undo"] is True  # 导入字幕那一步本身可撤销


def test_dry_run_all_tier_adds_sensitive_hits(client: TestClient) -> None:
    """`tier=all` 多出 5 条（§7.2：全档 16 条）。"""
    safe = client.post(
        "/api/cues/clean-fillers", headers=AUTH, json={"dry_run": True}
    ).json()
    every = client.post(
        "/api/cues/clean-fillers", headers=AUTH, json={"dry_run": True, "tier": "all"}
    ).json()
    assert len(safe["changed"]) == 11
    assert len(every["changed"]) == 16
    assert set(safe["changed"]) < set(every["changed"])


def test_guard_cues_never_change(client: TestClient) -> None:
    """规则 2 / 3 / 4 / 7 的护栏反例在全档下也一个字不动（§3.4 第 2/3/4/20 条）。"""
    res = client.post(
        "/api/cues/clean-fillers",
        headers=AUTH,
        json={"dry_run": True, "tier": "all"},
    ).json()
    hit_indices = set(res["changed"])
    guard_base = len(SAFE_CUES) + len(SENSITIVE_CUES)
    for offset in range(len(GUARD_CUES)):
        assert guard_base + offset not in hit_indices, GUARD_CUES[offset]


def test_hits_carry_before_after_and_removed(client: TestClient) -> None:
    res = client.post(
        "/api/cues/clean-fillers", headers=AUTH, json={"dry_run": True}
    ).json()
    hit = next(item for item in res["hits"] if item["index"] == 4)  # あー、そうそうそうそうそう
    assert hit["before"] == "あー、そうそうそうそうそう"
    assert hit["after"] == "そうそうそうそうそう"
    assert hit["removed"] == ["あー"]
    # samples 只给前 5 条，字段名与 clean-punct 同款
    assert len(res["samples"]) == 5
    assert {"index", "before", "after", "removed"} <= set(res["samples"][0])


def test_bad_tier_is_422(client: TestClient) -> None:
    res = client.post(
        "/api/cues/clean-fillers", headers=AUTH, json={"dry_run": True, "tier": "loud"}
    )
    assert res.status_code == 422
    assert "tier" in res.json()["detail"]


def test_no_cues_is_409(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("KIKUSUB_LEXICON_PATH", str(tmp_path / "lexicon.json"))
    app = create_app(ServerConfig(token=TOKEN, output_dir=tmp_path))
    empty = TestClient(app)
    res = empty.post("/api/cues/clean-fillers", headers=AUTH, json={"dry_run": True})
    assert res.status_code == 409


# --------------------------------------------------------------------------- 提交


def test_apply_is_one_history_step_and_times_untouched(client: TestClient) -> None:
    """提交：一步历史、时间码一条不动、正文按内核结果落盘。"""
    before_times = _times(client)
    cursor_before = _history(client)["cursor"]

    res = client.post(
        "/api/cues/clean-fillers",
        headers=AUTH,
        json={"tier": "safe"},
    )
    assert res.status_code == 200, res.text
    data = res.json()

    assert data["applied"] is True
    assert data["dry_run"] is False
    assert sorted(data["applied_indices"]) == list(range(11))
    assert data["label"].startswith("清理句首语气词（11 条")
    assert data["count"] == len(ALL_TEXT)

    expected = filler_clean.plan_clean(ALL_TEXT).texts
    assert _texts(client) == expected
    # 时间码一条不动（V1 的产品取舍）
    assert _times(client) == before_times

    # 一步历史
    after = _history(client)
    assert after["cursor"] == cursor_before + 1
    assert after["undo_label"] == data["label"]


def test_apply_indices_subset_only_touches_selected(client: TestClient) -> None:
    """面板取消勾选 3 条之后提交：只有选中的那几条改，其余保留原文。"""
    selected = [4, 6, 7]  # あー、そうそう… / あー、ダメダメ / あー、ちょっと我慢して…
    res = client.post(
        "/api/cues/clean-fillers",
        headers=AUTH,
        json={"indices": selected},
    )
    assert res.status_code == 200, res.text
    data = res.json()
    assert data["applied"] is True
    assert data["applied_indices"] == selected
    # changed 仍是作用域内全部命中（供「命中 N 条 / 已选 M 条」两个数字）
    assert len(data["changed"]) == 11

    texts = _texts(client)
    assert texts[4] == "そうそうそうそうそう"
    assert texts[6] == "ダメダメ"
    assert texts[7] == "ちょっと我慢して…"
    # 没被选中的命中保持原样
    assert texts[0] == "ちゅ…ん…くる…"
    assert texts[3] == "はぁ、マゾせーし…"


def test_apply_empty_indices_is_noop(client: TestClient) -> None:
    """空数组 = 「一条都不选」，不是「全量」（全量靠不传这个字段）。"""
    cursor_before = _history(client)["cursor"]
    res = client.post("/api/cues/clean-fillers", headers=AUTH, json={"indices": []})
    assert res.status_code == 200, res.text
    data = res.json()
    assert data["applied"] is False
    assert data["applied_indices"] == []
    assert _texts(client) == ALL_TEXT
    assert _history(client)["cursor"] == cursor_before


def test_indices_outside_scope_are_ignored(client: TestClient) -> None:
    """越界与作用域外的下标静默丢弃（CLI 拼错条号不该清错句子）。"""
    target = len(ALL_TEXT) + 7  # 不存在的下标
    res = client.post(
        "/api/cues/clean-fillers",
        headers=AUTH,
        json={"indices": [target, 4]},
    )
    data = res.json()
    assert data["applied_indices"] == [4]
    assert _texts(client)[0] == ALL_TEXT[0]


def test_from_to_index_narrows_scope(client: TestClient) -> None:
    """条号区间 1-based 含端点：只清这个窗口内的命中。"""
    res = client.post(
        "/api/cues/clean-fillers",
        headers=AUTH,
        json={"from_index": 5, "to_index": 8, "dry_run": True},
    )
    data = res.json()
    assert data["range"] == {"from": 5, "to": 8}
    assert data["total_in_scope"] == 4
    assert data["changed"] == [4, 5, 6, 7]


# --------------------------------------------------------------------------- 标记 / 断点


def test_uncertain_flag_survives_clean(client: TestClient) -> None:
    """BUG-1 的服务端回归：清理掉句首词后，疑难句标记必须仍在原句上。"""
    flag_idx = 4  # あー、そうそうそうそうそう
    flagged = client.post(
        "/api/cues/uncertain", headers=AUTH, json={"index": flag_idx}
    )
    assert flagged.status_code == 200, flagged.text
    assert flagged.json()["flagged"] is True
    cues_before = client.get("/api/cues", headers=AUTH).json()
    assert len(cues_before["uncertain"]) == 1
    flagged_id = cues_before["cues"][flag_idx]["id"]

    res = client.post("/api/cues/clean-fillers", headers=AUTH, json={"indices": [flag_idx]})
    assert res.status_code == 200, res.text
    data = res.json()

    # 那条的文本变了（老 id 已失效），但标记按**回传的 id**跟了过来
    assert data["cues"][flag_idx]["text"] == "そうそうそうそうそう"
    assert data["cues"][flag_idx]["id"] == flagged_id
    assert [item["id"] for item in data["uncertain"]] == [flagged_id]
    assert "uncertain_dropped" not in data


def test_bookmark_text_anchor_is_refreshed(client: TestClient) -> None:
    """校对断点不会丢（按 `cue_start` 定位），且缓存文本锚点同步成清理后的句子。

    §5 的实测结论：断点「不丢」是既有行为，真正的瑕疵是 `text` 里存的还是清理前的句子，
    `resumeHint()` 会展示上一版文本。这里断言「仍在 + text 已同步」两条。
    """
    index = 6  # あー、ダメダメ
    cues = client.get("/api/cues", headers=AUTH).json()["cues"]
    cue = cues[index]
    res = client.post(
        "/api/bookmark",
        headers=AUTH,
        json={
            "time": cue["start"],
            "cue_index": index,
            "cue_start": cue["start"],
            "cue_end": cue["end"],
            "text": cue["text"],
            "label": "标记校对断点",
        },
    )
    assert res.status_code == 200, res.text
    assert res.json()["bookmark"]["text"] == "あー、ダメダメ"

    cleaned = client.post(
        "/api/cues/clean-fillers", headers=AUTH, json={"indices": [index]}
    )
    assert cleaned.status_code == 200, cleaned.text
    bookmark = cleaned.json()["bookmark"]
    assert bookmark["cue_index"] == index
    assert bookmark["cue_start"] == pytest.approx(cue["start"], abs=1e-3)
    assert bookmark["text"] == "ダメダメ"


def test_undo_restores_everything_including_flags(client: TestClient) -> None:
    """⌘Z 一步全退：正文复原，疑难句标记仍在（用户手工验收的同一件事）。"""
    flag_idx = 4
    client.post("/api/cues/uncertain", headers=AUTH, json={"index": flag_idx})
    client.post("/api/cues/clean-fillers", headers=AUTH, json={"tier": "safe"})
    assert _texts(client) != ALL_TEXT

    res = client.post("/api/cues/undo", headers=AUTH)
    assert res.status_code == 200, res.text
    data = res.json()
    assert [cue["text"] for cue in data["cues"]] == ALL_TEXT
    assert len(data["uncertain"]) == 1
    assert data["uncertain"][0]["id"] == data["cues"][flag_idx]["id"]


# --------------------------------------------------------------------------- sensitive


def test_sensitive_redacted_zero_text(client: TestClient) -> None:
    """sensitive 模式零正文回显：预览与提交两条路径都不能漏出一个字。"""
    client.post("/api/session/mode", headers=AUTH, json={"mode": "sensitive", "remember": False})

    preview = client.post(
        "/api/cues/clean-fillers", headers=AUTH, json={"dry_run": True, "tier": "all"}
    )
    assert preview.status_code == 200, preview.text
    preview_text = preview.text
    for forbidden in (
        "あー",
        "ちゅ",
        "そうそう",
        "ダメダメ",
        "マゾ",
        "ん、",
        "はぁ",
        "ぺろ",
        "すぅ",
        "きんたん",
    ):
        assert forbidden not in preview_text, forbidden
    data = preview.json()
    assert data["sensitive"] is True
    assert data["redacted"] is True
    assert data["cues_omitted"] is True
    assert "cues" not in data
    # 结构信息仍然完整：哪几条会改、各剥了几个词
    assert len(data["changed"]) == 16
    # `ん、ふぅ…はぁ…ん、だす` 连剥 4 个词，`ちゅ…ん…くる…` 连剥 2 个，其余各 1 个
    assert data["removed"] == 20
    assert sorted(item["removed_count"] for item in data["hits"]) == [1] * 14 + [2, 4]
    assert "samples" not in data
    for hit in data["hits"]:
        assert set(hit) == {"index", "removed_count"}

    apply_res = client.post(
        "/api/cues/clean-fillers", headers=AUTH, json={"tier": "safe"}
    )
    assert apply_res.status_code == 200, apply_res.text
    apply_text = apply_res.text
    for forbidden in ("そうそう", "ダメダメ", "マゾ", "気持ちいい", "きんたん"):
        assert forbidden not in apply_text, forbidden
    applied = apply_res.json()
    assert applied["applied"] is True
    assert applied["redacted"] is True
    assert applied["cues_omitted"] is True
    assert "cues" not in applied
    assert applied["applied_indices"] == list(range(11))
    # 落盘确实发生了（正文只在磁盘上，不在响应里）
    assert _texts(client)[4] == "そうそうそうそうそう"


# --------------------------------------------------------------------------- 词表


def test_fillers_roundtrip_and_muted_takes_effect(client: TestClient) -> None:
    """`muted` 生效：加进「以后别删」之后，同一条不再命中（面板按钮就是这次请求）。"""
    before = client.post(
        "/api/cues/clean-fillers", headers=AUTH, json={"dry_run": True}
    ).json()
    assert 6 in before["changed"]  # あー、ダメダメ

    saved = client.post(
        "/api/fillers", headers=AUTH, json={"muted": ["あー"], "extra": []}
    )
    assert saved.status_code == 200, saved.text
    assert saved.json()["muted"] == ["あー"]
    assert saved.json()["muted_count"] == 1

    after = client.post(
        "/api/cues/clean-fillers", headers=AUTH, json={"dry_run": True}
    ).json()
    # `あー` 打头的四条（4/5/6/7）全部不再命中，其余命中一条不少
    assert set(after["changed"]) == set(before["changed"]) - {4, 5, 6, 7}
    assert 4 not in after["changed"] and 6 not in after["changed"]
    # 原文一个字都没动（dry_run 不落盘）
    assert _texts(client) == ALL_TEXT


def test_fillers_extra_joins_safe_tier(client: TestClient) -> None:
    """用户自加的词一律进安全档（`extra` 是纯字符串数组，没有 tier 字段）。"""
    client.post(
        "/api/cues",
        headers=AUTH,
        json={
            "cues": _cues_payload(ALL_TEXT + ["うぅ、気持ちいい"], tail_start=90.0)
        },
    )
    res = client.post(
        "/api/cues/clean-fillers", headers=AUTH, json={"dry_run": True}
    ).json()
    assert (len(ALL_TEXT)) not in res["changed"]  # `うぅ` 内置表里没有

    client.post("/api/fillers", headers=AUTH, json={"extra": ["うぅ"]})
    res2 = client.post(
        "/api/cues/clean-fillers", headers=AUTH, json={"dry_run": True}
    ).json()
    hit = next(item for item in res2["hits"] if item["index"] == len(ALL_TEXT))
    assert hit["removed"] == ["うぅ"]
    assert hit["after"] == "気持ちいい"


def test_fillers_partial_update_keeps_other_segment(client: TestClient) -> None:
    """只传 `muted` 时 `extra` 原样保留（前端只改一边不该清掉另一边）。"""
    client.post("/api/fillers", headers=AUTH, json={"extra": ["うぅ"], "muted": ["あー"]})
    res = client.post("/api/fillers", headers=AUTH, json={"muted": ["あー", "ん"]})
    data = res.json()
    assert data["extra"] == ["うぅ"]
    assert data["muted"] == ["あー", "ん"]


def test_fillers_empty_payload_is_422(client: TestClient) -> None:
    res = client.post("/api/fillers", headers=AUTH, json={})
    assert res.status_code == 422


def test_fillers_sensitive_returns_counts_only(client: TestClient) -> None:
    """sensitive 模式下词表响应只回条数：词条本身就是内容。"""
    client.post("/api/fillers", headers=AUTH, json={"extra": ["うぅ"], "muted": ["あー"]})
    client.post("/api/session/mode", headers=AUTH, json={"mode": "sensitive", "remember": False})

    res = client.get("/api/fillers", headers=AUTH)
    assert res.status_code == 200, res.text
    raw = res.text
    assert "うぅ" not in raw and "あー" not in raw
    data = res.json()
    assert data["redacted"] is True
    assert data["extra"] == [] and data["muted"] == []
    assert data["extra_count"] == 1 and data["muted_count"] == 1

    saved = client.post("/api/fillers", headers=AUTH, json={"muted": ["あー", "ん"]})
    assert saved.status_code == 200, saved.text
    assert saved.json()["redacted"] is True
    assert saved.json()["muted"] == []
    assert saved.json()["muted_count"] == 2


def test_fillers_builtin_counts_exposed(client: TestClient) -> None:
    """内置两档只回条数（前端静态渲染，不必每次塞 44 个词条）。"""
    data = client.get("/api/fillers", headers=AUTH).json()
    assert data["builtin"]["safe_count"] == len(filler_clean.SAFE_TERMS)
    assert data["builtin"]["sensitive_count"] == len(filler_clean.SENSITIVE_TERMS)
