"""个人词库接口（`/api/lexicon*`）的服务端契约。

用户场景（执行方案 §2）：跨片积累听写纠错与语块。这个接口组最容易做坏的两处：

1. **`search` 与 `match` 是两个口径**。前者给人翻找（多字段、长尾、子串），
   后者给提示词注入（**只认 `term` 与 `wrong_forms`**、宁缺勿滥）。合成一套实现
   就会让「我隐约记得那个音」搜不到，或让注入把整句释义当命中。
2. **读出口只有磁盘**。导出接口的响应里只许出现「写到哪、几条」，任何一张卡的
   `term` / `meaning` / 例句都不能经 HTTP 回到调用方（敏感片源下这是硬要求，
   与 `routes_glossary.py` 的 `list --out` 同一条隔离口径）。

`match` 的三条硬规则（方案 §2.7）也各有一条用例：最短长度门槛、ASCII 词边界、
截断排序固定。
"""

from __future__ import annotations

import csv
import io
import json
from pathlib import Path

import pytest

pytest.importorskip("fastapi")
from fastapi.testclient import TestClient  # noqa: E402

from core import lexicon  # noqa: E402
from server.app import create_app  # noqa: E402
from server.config import ServerConfig  # noqa: E402

TOKEN = "lexicon-token"
AUTH = {"Authorization": f"Bearer {TOKEN}", "X-Kikusub-Actor": "cli"}

#: 一张真实形态的卡（`kingking → ギンギン` 那个例子）。
GINGIN = {
    "term": "ギンギン",
    "romaji": "gingin",
    "meaning": "硬邦邦的；勃起得很厉害",
    "preferred_zh": "涨得好硬",
    "wrong_forms": ["kingking", "キンキン", "きんきん"],
    "kind": "mishearing",
    "tags": ["拟声"],
    "examples": [
        {"jp": "変態ちんぽ　ギンギンしてる", "zh": "变态鸡巴 涨得好硬", "source": "DASS-657 01:23:41"}
    ],
}


@pytest.fixture()
def client(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> TestClient:
    """词库落在 tmp，绝不碰仓库根的 `lexicon.json`。"""
    monkeypatch.setenv("KIKUSUB_LEXICON_PATH", str(tmp_path / "lexicon.json"))
    lexicon._HIT_DELTAS.clear()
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
    return test_client


def _add(client: TestClient, **overrides) -> dict:
    card = {**GINGIN, **overrides}
    res = client.post("/api/lexicon/cards", headers=AUTH, json={"card": card})
    assert res.status_code == 200, res.text
    return res.json()["card"]


# --------------------------------------------------------------------------- 读全量


def test_get_empty_store_has_shape(client: TestClient) -> None:
    data = client.get("/api/lexicon", headers=AUTH).json()
    assert data["cards"] == []
    assert data["count"] == 0
    assert data["fillers"] == {"extra": [], "muted": []}
    assert data["limits"]["max_cards"] == lexicon.MAX_CARDS
    assert data["limits"]["min_match_len"] == 2
    assert data["redacted"] is False


def test_get_returns_cards_and_fillers(client: TestClient) -> None:
    _add(client)
    lexicon.update_fillers(add_extra="うぅ", add_muted="あー")
    data = client.get("/api/lexicon", headers=AUTH).json()
    assert data["count"] == 1
    assert data["cards"][0]["term"] == "ギンギン"
    # 两个区段同存一个文件：读卡片时不能把词表弄丢
    assert data["fillers"]["extra"] == ["うぅ"]
    assert data["fillers"]["muted"] == ["あー"]


# --------------------------------------------------------------------------- 写入


def test_upsert_fills_reading_from_romaji(client: TestClient) -> None:
    card = _add(client)
    assert card["reading"] == "ぎんぎん"
    assert card["id"].startswith("lex_")
    assert card["wrong_forms"] == ["kingking", "キンキン", "きんきん"]


def test_upsert_same_term_keeps_one_card_and_hits(client: TestClient) -> None:
    first = _add(client)
    # 模拟「这张卡被命中过几次」（hits 只在真实写盘时合并）
    lexicon._HIT_DELTAS[first["id"]] = 3
    second = _add(client, meaning="改了释义")
    assert second["id"] == first["id"]
    assert second["hits"] == 3, "编辑不该清零命中次数"
    # 2026-12-13：不带 id 的同 term 写入是「再次遇见」，释义非破坏性合并
    # （`旧；新`），旧释义不再被静默覆盖。要整段替换请带上 id（编辑口径）。
    assert second["meaning"] == "硬邦邦的；勃起得很厉害；改了释义"
    assert len(client.get("/api/lexicon", headers=AUTH).json()["cards"]) == 1


def test_upsert_without_term_is_422(client: TestClient) -> None:
    res = client.post("/api/lexicon/cards", headers=AUTH, json={"card": {"meaning": "只有释义"}})
    assert res.status_code == 422
    assert "term" in res.json()["detail"]


def test_batch_upsert_writes_all(client: TestClient) -> None:
    cards = [
        {"term": "ギンギン", "romaji": "gingin"},
        {"term": "ぐちゅぐちゅ", "romaji": "guchuguchu", "kind": "chunk"},
        {"term": "気持ちよくしてあげる", "kind": "chunk"},
    ]
    res = client.post("/api/lexicon/cards", headers=AUTH, json={"cards": cards})
    assert res.status_code == 200, res.text
    data = res.json()
    assert data["written"] == 3
    assert data["count"] == 3
    stored = client.get("/api/lexicon", headers=AUTH).json()["cards"]
    assert [card["reading"] for card in stored] == ["ぎんぎん", "ぐちゅぐちゅ", ""]


def test_batch_upsert_rejects_missing_term(client: TestClient) -> None:
    res = client.post(
        "/api/lexicon/cards",
        headers=AUTH,
        json={"cards": [{"term": "ok"}, {"term": "  "}]},
    )
    assert res.status_code == 422
    assert "第 2 张" in res.json()["detail"]


def test_delete_is_idempotent(client: TestClient) -> None:
    card = _add(client)
    first = client.delete(f"/api/lexicon/cards/{card['id']}", headers=AUTH).json()
    assert first["count"] == 0
    second = client.delete(f"/api/lexicon/cards/{card['id']}", headers=AUTH).json()
    assert second["count"] == 0
    assert second["ok"] is True


# --------------------------------------------------------------------------- 导入


def test_import_json_array(client: TestClient) -> None:
    res = client.post(
        "/api/lexicon/import",
        headers=AUTH,
        json={"payload": [GINGIN, {"term": "ぐちゅぐちゅ", "kind": "chunk"}]},
    )
    assert res.status_code == 200, res.text
    assert res.json()["count"] == 2


def test_import_wrapped_payload_and_text(client: TestClient) -> None:
    wrapped = client.post(
        "/api/lexicon/import",
        headers=AUTH,
        json={"payload": {"cards": [GINGIN]}},
    )
    assert wrapped.json()["count"] == 1
    text = client.post(
        "/api/lexicon/import",
        headers=AUTH,
        json={"text": "ぐちゅぐちゅ\tguchuguchu\t咕啾咕啾\n# 注释行\n坏行\n"},
    )
    assert text.status_code == 200, text.text
    stored = client.get("/api/lexicon", headers=AUTH).json()["cards"]
    by_term = {card["term"]: card for card in stored}
    assert "ぐちゅぐちゅ" in by_term
    assert by_term["ぐちゅぐちゅ"]["romaji"] == "guchuguchu"
    assert by_term["ぐちゅぐちゅ"]["meaning"] == "咕啾咕啾"


def test_import_requires_payload_or_text(client: TestClient) -> None:
    res = client.post("/api/lexicon/import", headers=AUTH, json={})
    assert res.status_code == 422


# --------------------------------------------------------------------------- 导出


def test_export_json_writes_file_and_never_echoes_body(
    client: TestClient, tmp_path: Path
) -> None:
    _add(client)
    target = tmp_path / "out" / "cards.json"
    res = client.get(
        "/api/lexicon/export",
        headers=AUTH,
        params={"format": "json", "out": str(target)},
    )
    assert res.status_code == 200, res.text
    data = res.json()
    assert data["count"] == 1
    assert data["path"] == str(target)
    assert data["bytes"] > 0
    # 响应里一个正文片段都不许出现
    raw = res.text
    for forbidden in ("ギンギン", "kingking", "硬邦邦", "涨得好硬", "変態"):
        assert forbidden not in raw
    saved = json.loads(target.read_text(encoding="utf-8"))
    assert saved["cards"][0]["term"] == "ギンギン"
    assert saved["version"] == lexicon.LEXICON_VERSION


def test_export_csv_has_header_and_quote_safety(client: TestClient, tmp_path: Path) -> None:
    _add(client, meaning="带逗号, 的释义")
    target = tmp_path / "cards.csv"
    res = client.get(
        "/api/lexicon/export", headers=AUTH, params={"format": "csv", "out": str(target)}
    )
    assert res.status_code == 200, res.text
    rows = list(csv.reader(io.StringIO(target.read_text(encoding="utf-8"))))
    assert rows[0][:3] == ["term", "romaji", "meaning"]
    assert rows[1][:3] == ["ギンギン", "gingin", "带逗号, 的释义"]


def test_export_default_path_lands_in_output_dir(client: TestClient, tmp_path: Path) -> None:
    _add(client)
    data = client.get("/api/lexicon/export", headers=AUTH).json()
    path = Path(data["path"])
    assert path.parent == tmp_path / "exports"
    assert path.suffix == ".json"
    assert path.exists()


def test_export_rejects_bad_format_and_relative_out(client: TestClient) -> None:
    bad = client.get("/api/lexicon/export", headers=AUTH, params={"format": "xlsx"})
    assert bad.status_code == 422
    rel = client.get("/api/lexicon/export", headers=AUTH, params={"out": "cards.json"})
    assert rel.status_code == 422
    assert "绝对路径" in rel.json()["detail"]


def test_export_file_is_private_0600(client: TestClient, tmp_path: Path) -> None:
    _add(client)
    target = tmp_path / "cards.json"
    client.get("/api/lexicon/export", headers=AUTH, params={"out": str(target)})
    assert target.stat().st_mode & 0o777 == 0o600


# --------------------------------------------------------------------------- 搜索（人用）


def test_search_by_kana_and_romaji(client: TestClient) -> None:
    _add(client)
    for query in ("きんきん", "キンキン", " gingin ", "ギンギン"):
        res = client.post("/api/lexicon/search", headers=AUTH, json={"query": query})
        assert res.status_code == 200, res.text
        assert [item["term"] for item in res.json()["items"]] == ["ギンギン"], query


def test_search_by_meaning_and_example(client: TestClient) -> None:
    _add(client)
    for query in ("勃起", "涨得好硬", "変態"):
        data = client.post("/api/lexicon/search", headers=AUTH, json={"query": query}).json()
        assert [item["term"] for item in data["items"]] == ["ギンギン"], query


def test_search_empty_query_returns_recent_first(client: TestClient) -> None:
    _add(client, term="旧的")
    _add(client, term="新的")
    data = client.post("/api/lexicon/search", headers=AUTH, json={"query": ""}).json()
    assert [item["term"] for item in data["items"]] == ["新的", "旧的"]
    assert data["total"] == 2


def test_search_filters_by_kind_and_tags(client: TestClient) -> None:
    _add(client)
    _add(client, term="気持ちよくしてあげる", kind="chunk", tags=["语块"], wrong_forms=[])
    chunk = client.post(
        "/api/lexicon/search", headers=AUTH, json={"query": "", "kind": "chunk"}
    ).json()
    assert [item["term"] for item in chunk["items"]] == ["気持ちよくしてあげる"]
    tagged = client.post(
        "/api/lexicon/search", headers=AUTH, json={"query": "", "tags": ["拟声"]}
    ).json()
    assert [item["term"] for item in tagged["items"]] == ["ギンギン"]


# --------------------------------------------------------------------------- 匹配（给提示词）


def test_match_only_uses_term_and_wrong_forms(client: TestClient) -> None:
    """释义 / 例句 / 惯用译法里的字**不参与** match（宁缺勿滥）。

    刻意避开会命中 `term` 或 `wrong_forms` 的字：这里的候选文本只含释义与例句的
    其余部分，一条都不该命中。若哪天有人「顺手」把 examples 也加进 match，
    这条会立刻变红（那正是「注入错一条就是污染」的现场）。
    """
    _add(client)
    miss = client.post(
        "/api/lexicon/match",
        headers=AUTH,
        json={"texts": ["硬邦邦的硬邦邦的", "変態ちんぽ　してる", "涨得好硬"]},
    ).json()
    assert miss["count"] == 0
    # 但 term 本身是允许命中的（这是 match 的口径，不是漏扫）
    direct = client.post(
        "/api/lexicon/match", headers=AUTH, json={"texts": ["ギンギンしてる"]}
    ).json()
    assert direct["count"] == 1
    assert direct["items"][0]["matched"] == "ギンギン"


def test_match_finds_wrong_form_and_counts(client: TestClient) -> None:
    _add(client)
    data = client.post(
        "/api/lexicon/match",
        headers=AUTH,
        json={"texts": ["kingking してる", "あの kingking やばい", "関係ない"]},
    ).json()
    assert data["count"] == 1
    item = data["items"][0]
    assert item["term"] == "ギンギン"
    assert item["matched"] == "kingking"
    assert item["count"] == 2, "本批次出现几次要报出来"
    assert item["kind"] == "mishearing"
    assert item["preferred_zh"] == "涨得好硬"


def test_match_min_length_gate(client: TestClient) -> None:
    """单假名错写（`ん`）不参与 match，否则满屏命中。"""
    _add(client, term="んっ", wrong_forms=["ん", "ン"], romaji="")
    data = client.post(
        "/api/lexicon/match", headers=AUTH, json={"texts": ["ん、出したら…"]}
    ).json()
    assert data["count"] == 0
    # search 不受这条限制：人翻找时「ん」照样能搜到
    found = client.post("/api/lexicon/search", headers=AUTH, json={"query": "ん"}).json()
    assert found["total"] >= 1


def test_match_ascii_word_boundary(client: TestClient) -> None:
    """`kingking` 不许命中 `askingking` 里的子串，也不许命中拉丁串中段。"""
    _add(client)
    data = client.post(
        "/api/lexicon/match",
        headers=AUTH,
        json={"texts": ["askingking", "kingkingx", "xkingking", "kingking"]},
    ).json()
    assert data["count"] == 1
    assert data["items"][0]["count"] == 1


def test_match_ascii_is_case_insensitive(client: TestClient) -> None:
    _add(client)
    data = client.post(
        "/api/lexicon/match", headers=AUTH, json={"texts": ["KingKing してる"]}
    ).json()
    assert data["count"] == 1


def test_match_truncation_order_is_fixed(client: TestClient) -> None:
    """超过上限时按「wrong_forms 命中 > term 命中 → 命中长度降序 → 频次 → hits → term」。"""
    # 一张 term 命中（bucket 1）
    _add(client, term="あああ", wrong_forms=[], romaji="", meaning="", examples=[])
    # 一张 wrong_forms 命中，短（bucket 0，长度 3）
    _add(client, term="短い", wrong_forms=["abc"], romaji="", meaning="", examples=[])
    # 一张 wrong_forms 命中，长（bucket 0，长度 6）
    _add(client, term="長い", wrong_forms=["abcdef"], romaji="", meaning="", examples=[])
    data = client.post(
        "/api/lexicon/match",
        headers=AUTH,
        json={"texts": ["あああ abc abcdef"], "limit": 2},
    ).json()
    assert data["total"] == 3
    assert data["count"] == 2
    # 长错写在前；term 命中被挤掉
    assert [item["term"] for item in data["items"]] == ["長い", "短い"]


def test_match_default_limit_is_30(client: TestClient) -> None:
    for index in range(35):
        _add(client, term=f"語{index:02d}", wrong_forms=[f"word{index:02d}"], romaji="")
    texts = [f"word{index:02d}" for index in range(35)]
    data = client.post("/api/lexicon/match", headers=AUTH, json={"texts": texts}).json()
    assert data["count"] == lexicon.MAX_PROMPT_HITS
    assert data["total"] == 35


def test_match_rejects_oversized_batch(client: TestClient) -> None:
    res = client.post(
        "/api/lexicon/match",
        headers=AUTH,
        json={"texts": ["x"] * 5001},
    )
    assert res.status_code == 422


# --------------------------------------------------------------------------- sensitive


def test_sensitive_match_drops_semantic_fields(client: TestClient) -> None:
    """sensitive 模式：`match` 只回错写对照，不回声义字段（`preferred_zh`）。"""
    _add(client)
    client.post("/api/session/mode", headers=AUTH, json={"mode": "sensitive", "remember": False})
    res = client.post(
        "/api/lexicon/match", headers=AUTH, json={"texts": ["kingking してる"]}
    )
    assert res.status_code == 200, res.text
    data = res.json()
    assert data["count"] == 1
    item = data["items"][0]
    assert "preferred_zh" not in item
    assert item["term"] == "ギンギン"
    assert item["matched"] == "kingking"
    assert data["sensitive"] is True


def test_sensitive_export_response_and_file_only(client: TestClient, tmp_path: Path) -> None:
    """sensitive 模式下导出仍然落文件，响应里只有路径与计数。"""
    _add(client)
    client.post("/api/session/mode", headers=AUTH, json={"mode": "sensitive", "remember": False})
    target = tmp_path / "cards.json"
    res = client.get("/api/lexicon/export", headers=AUTH, params={"out": str(target)})
    assert res.status_code == 200, res.text
    data = res.json()
    assert data["redacted"] is True
    assert data["sensitive"] is True
    for forbidden in ("ギンギン", "kingking", "硬邦邦", "変態"):
        assert forbidden not in res.text
    assert "ギンギン" in target.read_text(encoding="utf-8")


def test_sensitive_get_returns_full_cards_for_local_gui(client: TestClient) -> None:
    """本机 GUI 不是泄露面：sensitive 模式 `/api/lexicon` 照常回全量。"""
    _add(client)
    client.post("/api/session/mode", headers=AUTH, json={"mode": "sensitive", "remember": False})
    data = client.get("/api/lexicon", headers=AUTH).json()
    assert data["count"] == 1
    assert data["cards"][0]["meaning"] == "硬邦邦的；勃起得很厉害"
    assert data["sensitive"] is True


def test_requires_token(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("KIKUSUB_LEXICON_PATH", str(tmp_path / "lexicon.json"))
    app = create_app(ServerConfig(token=TOKEN, output_dir=tmp_path))
    anon = TestClient(app)
    assert anon.get("/api/lexicon").status_code == 401
    assert anon.post("/api/lexicon/match", json={"texts": []}).status_code == 401


# --------------------------------------------------------------------------- AI 补全
#
# 2026-12-09 加：带汉字的词条（`気持ちよくしてあげる`）没法用规则表算读音，所以给
# 收录面板一枚「AI 补全」按钮。这一组守三件事：
#
# 1. **只回建议、不落盘**：接口不许悄悄写进 `lexicon.json`（词库是用户的知识）；
# 2. **sensitive 只许本机回环**：云端地址在发请求前就被拒，且模型客户端零调用；
# 3. **失败有码**：没配模型 / AI 关闭 / 模型乱答分别有不同的 `code`。


def _patch_chat(monkeypatch: pytest.MonkeyPatch, reply: dict | None = None) -> list[dict]:
    """替掉 `ai_client.chat_json`，返回调用记录（用来断言「一次都没发」）。"""
    from core import ai_client

    calls: list[dict] = []

    def fake(cfg, system, user, **kwargs):  # noqa: ANN001 - 与 chat_json 同签名
        calls.append({"cfg": cfg, "system": system, "user": user, **kwargs})
        if reply is not None:
            return reply
        return {
            "reading": "きもちよくしてあげる",
            "romaji": "kimochiyokushiteageru",
            "meaning": "让你舒服",
        }

    monkeypatch.setattr(ai_client, "chat_json", fake)
    return calls


def _enable_ai(client: TestClient, tmp_path: Path, **overrides) -> None:
    """把设置切成「AI 开着 + 本机 LM Studio」。"""
    from core import settings as settings_store

    path = tmp_path / "settings.json"
    data = settings_store.load_settings(path)
    data.update(
        {
            "ai_enabled": True,
            "ai_base_url": "http://127.0.0.1:1234/v1",
            "ai_model": "local-model",
            "ai_arbitrate_base_url": "",
            "ai_arbitrate_model": "",
        }
    )
    data.update(overrides)
    settings_store.save_settings(data, path)


def test_autofill_returns_suggestion_without_saving(
    client: TestClient, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    _enable_ai(client, tmp_path)
    calls = _patch_chat(monkeypatch)
    res = client.post(
        "/api/lexicon/autofill",
        headers=AUTH,
        json={"term": "気持ちよくしてあげる", "kind": "chunk"},
    )
    assert res.status_code == 200, res.text
    data = res.json()
    assert data["ok"] is True
    assert data["reading"] == "きもちよくしてあげる"
    assert data["romaji"] == "kimochiyokushiteageru"
    assert data["meaning"] == "让你舒服"
    assert data["saved"] is False
    assert len(calls) == 1
    # 只回建议：词库还是空的
    assert client.get("/api/lexicon", headers=AUTH).json()["count"] == 0


def test_autofill_sensitive_blocks_cloud_before_request(
    client: TestClient, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """sensitive + 云端地址：422 `remote_blocked`，模型客户端零调用。"""
    _enable_ai(client, tmp_path, ai_base_url="https://api.example.com/v1")
    calls = _patch_chat(monkeypatch)
    client.post("/api/session/mode", headers=AUTH, json={"mode": "sensitive", "remember": False})
    res = client.post(
        "/api/lexicon/autofill",
        headers={**AUTH, "X-AI-Key": "sk-should-never-be-used"},
        json={"term": "ギンギン"},
    )
    assert res.status_code == 422, res.text
    detail = res.json()["detail"]
    assert detail["code"] == "remote_blocked"
    assert "本机" in detail["message"] or "回环" in detail["message"]
    assert calls == [], "敏感模式下不许发出任何请求"


def test_autofill_sensitive_allows_loopback(
    client: TestClient, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    _enable_ai(client, tmp_path)
    calls = _patch_chat(monkeypatch)
    client.post("/api/session/mode", headers=AUTH, json={"mode": "sensitive", "remember": False})
    res = client.post("/api/lexicon/autofill", headers=AUTH, json={"term": "気持ちよくしてあげる"})
    assert res.status_code == 200, res.text
    assert res.json()["sensitive"] is True
    assert calls[0]["cfg"].base_url.startswith("http://127.0.0.1")


def test_autofill_standard_mode_allows_cloud_with_key(
    client: TestClient, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    _enable_ai(client, tmp_path, ai_base_url="https://api.example.com/v1")
    calls = _patch_chat(monkeypatch)
    res = client.post(
        "/api/lexicon/autofill",
        headers={**AUTH, "X-AI-Key": "sk-test"},
        json={"term": "ギンギン"},
    )
    assert res.status_code == 200, res.text
    assert calls[0]["cfg"].api_key == "sk-test"


def test_autofill_disabled_ai_has_code(client: TestClient, tmp_path: Path) -> None:
    from core import settings as settings_store

    path = tmp_path / "settings.json"
    data = settings_store.load_settings(path)
    data["ai_enabled"] = False
    settings_store.save_settings(data, path)
    res = client.post("/api/lexicon/autofill", headers=AUTH, json={"term": "ギンギン"})
    assert res.status_code == 422
    assert res.json()["detail"]["code"] == "ai_disabled"


def test_autofill_unconfigured_has_code(client: TestClient, tmp_path: Path, monkeypatch) -> None:
    _enable_ai(client, tmp_path, ai_base_url="", ai_model="")
    _patch_chat(monkeypatch)
    res = client.post("/api/lexicon/autofill", headers=AUTH, json={"term": "ギンギン"})
    assert res.status_code == 422
    assert res.json()["detail"]["code"] == "not_configured"


def test_autofill_empty_term_is_422(client: TestClient) -> None:
    res = client.post("/api/lexicon/autofill", headers=AUTH, json={"term": ""})
    assert res.status_code == 422


def test_autofill_requires_token(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("KIKUSUB_LEXICON_PATH", str(tmp_path / "lexicon.json"))
    app = create_app(ServerConfig(token=TOKEN, output_dir=tmp_path))
    anon = TestClient(app)
    assert anon.post("/api/lexicon/autofill", json={"term": "x"}).status_code == 401


# --------------------------------------------------------------------------- 编辑保例句


def test_edit_by_id_keeps_examples_and_wrong_forms(client: TestClient) -> None:
    """按 `id` upsert（编辑）必须保住原有例句、错误形态与命中计数。

    这是「设置页点开一张卡改释义」的真实路径：前端把整张卡回传，服务端合并。
    """
    card = _add(client)
    edited = {
        **card,
        "meaning": "改过的释义",
        "wrong_forms": [*card["wrong_forms"], "きんきんぎん"],
        "examples": [*card["examples"], {"jp": "またギンギン", "zh": "又硬了", "source": "media 00:09"}],
    }
    res = client.post("/api/lexicon/cards", headers=AUTH, json={"card": edited})
    assert res.status_code == 200, res.text
    saved = res.json()["card"]
    assert saved["id"] == card["id"]
    assert saved["meaning"] == "改过的释义"
    assert len(saved["examples"]) == 2
    assert saved["examples"][0]["source"] == "DASS-657 01:23:41"
    assert "きんきんぎん" in saved["wrong_forms"]
    assert saved["created_at"] == card["created_at"]


def test_edit_can_remove_an_example(client: TestClient) -> None:
    """编辑模式下允许删例句：回传的 `examples` 就是最终值。"""
    card = _add(client)
    res = client.post(
        "/api/lexicon/cards",
        headers=AUTH,
        json={"card": {**card, "examples": []}},
    )
    assert res.json()["card"]["examples"] == []


def test_new_card_without_example_is_allowed(client: TestClient) -> None:
    """设置页「新建词条」允许自由录入、不绑字幕：没有例句也能存。"""
    res = client.post(
        "/api/lexicon/cards",
        headers=AUTH,
        json={"card": {"term": "ぐちゅぐちゅ", "kind": "mishearing"}},
    )
    assert res.status_code == 200, res.text
    card = res.json()["card"]
    assert card["examples"] == []
    assert card["reading"] == "ぐちゅぐちゅ"
    assert card["romaji"] == "guchuguchu", "纯假名词条应自动补罗马音"


def test_import_default_mode_is_merge(client: TestClient) -> None:
    """界面默认并入：贴几行新词不该把整份词库冲掉（实测事故的回归）。"""
    _add(client)
    res = client.post(
        "/api/lexicon/import",
        headers=AUTH,
        json={"text": "コスコス\tkosukosu\t蹭蹭\n"},
    )
    assert res.status_code == 200, res.text
    assert res.json()["mode"] == "merge"
    terms = {card["term"] for card in client.get("/api/lexicon", headers=AUTH).json()["cards"]}
    assert terms == {"ギンギン", "コスコス"}


def test_import_replace_mode_is_explicit(client: TestClient) -> None:
    _add(client)
    res = client.post(
        "/api/lexicon/import",
        headers=AUTH,
        json={"text": "コスコス\tkosukosu\t蹭蹭\n", "mode": "replace"},
    )
    assert res.status_code == 200, res.text
    assert res.json()["mode"] == "replace"
    terms = [card["term"] for card in client.get("/api/lexicon", headers=AUTH).json()["cards"]]
    assert terms == ["コスコス"]


def test_import_unknown_mode_is_422(client: TestClient) -> None:
    res = client.post(
        "/api/lexicon/import",
        headers=AUTH,
        json={"text": "x\ty\n", "mode": "append"},
    )
    assert res.status_code == 422


# --------------------------------------------------------------------------- 2026-12-11 新增


def test_export_markdown_is_obsidian_ready(client: TestClient, tmp_path: Path) -> None:
    _add(client)
    target = tmp_path / "cards.md"
    res = client.get(
        "/api/lexicon/export", headers=AUTH, params={"format": "md", "out": str(target)}
    )
    assert res.status_code == 200, res.text
    body = target.read_text(encoding="utf-8")
    assert "# 个人词库（1 条）" in body
    assert "| 日语 | 罗马音 | 中文释义 | 出处 |" in body
    assert "| ギンギン | gingin | 硬邦邦的；勃起得很厉害 | DASS-657 01:23:41 |" in body


def test_term_romaji_endpoint_is_stateless(client: TestClient, tmp_path: Path) -> None:
    res = client.post("/api/lexicon/romaji", headers=AUTH, json={"term": "耳元で"})
    assert res.status_code == 200, res.text
    body = res.json()
    assert body["term"] == "耳元で"
    assert body["source"] in {"macos_tokenizer", "kana_fallback", "none"}
    if body["source"] == "macos_tokenizer":
        assert body["romaji"] == "mimimoto de"
    # 不写盘
    assert client.get("/api/lexicon", headers=AUTH).json()["count"] == 0


def test_backfill_romaji_fills_empty_only(client: TestClient) -> None:
    """历史空罗马音一键补齐；有值的一条不许被覆盖。"""
    from core import ja_romaji

    _add(client, term="人工", romaji="manual")
    # 直接改盘（模拟 12 月 9 日之前的旧数据：`romaji` 空着）。走 upsert 会被
    # `_fill_romaji` 当场补齐，就测不到 backfill 了。
    path = lexicon.default_path()
    payload = json.loads(path.read_text(encoding="utf-8"))
    payload["cards"].append(
        {"id": "lex_old", "term": "興奮", "romaji": "", "created_at": 1.0, "updated_at": 1.0}
    )
    path.write_text(json.dumps(payload, ensure_ascii=False), encoding="utf-8")
    res = client.post("/api/lexicon/backfill-romaji", headers=AUTH)
    assert res.status_code == 200, res.text
    body = res.json()
    stored = {card["term"]: card for card in client.get("/api/lexicon", headers=AUTH).json()["cards"]}
    assert stored["人工"]["romaji"] == "manual"
    if ja_romaji.tokenizer_available():
        assert body["updated"] == 1
        assert stored["興奮"]["romaji"] == "koufun"


def test_get_lexicon_carries_stats(client: TestClient) -> None:
    _add(client)
    body = client.get("/api/lexicon", headers=AUTH).json()
    stats = body["stats"]
    assert stats["total"] == 1
    assert stats["with_meaning"] == 1
    assert stats["sources_count"] == 1


# --------------------------------------------------------------------------- P0/P2/P3 新接口


def _make_client(tmp_path, monkeypatch):
    monkeypatch.setenv("KIKUSUB_LEXICON_PATH", str(tmp_path / "lexicon.json"))
    lexicon._HIT_DELTAS.clear()
    config = ServerConfig(token=TOKEN, output_dir=tmp_path, settings_path=tmp_path / "settings.json")
    return TestClient(create_app(config))


def test_merge_and_undo_migrate_children(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    client = _make_client(tmp_path, monkeypatch)
    keep = _add(client, term="まだ", examples=[{"jp": "まだ", "source": "A 00:01:00"}])
    drop = _add(client, term="还未", examples=[{"jp": "まだまだ", "source": "B 00:02:00"}])
    child = _add(client, term="まだね", parent_id=drop["id"])
    res = client.post(
        "/api/lexicon/merge",
        headers=AUTH,
        json={"keep_id": keep["id"], "drop_id": drop["id"]},
    )
    assert res.status_code == 200, res.text
    data = res.json()
    assert data["card"]["encounters"] == 2
    assert len(data["card"]["examples"]) == 2
    assert child["id"] in [row["id"] for row in client.get("/api/lexicon", headers=AUTH).json()["cards"]]
    kid = next(row for row in client.get("/api/lexicon", headers=AUTH).json()["cards"] if row["id"] == child["id"])
    assert kid["parent_id"] == keep["id"]
    undone = client.post("/api/lexicon/undo", headers=AUTH)
    assert undone.status_code == 200 and undone.json()["ok"]
    cards = client.get("/api/lexicon", headers=AUTH).json()["cards"]
    assert len(cards) == 3
    redone = client.post("/api/lexicon/redo", headers=AUTH)
    assert redone.json()["ok"]


def test_batch_delete_tag_and_migrate_bracket_tags(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    client = _make_client(tmp_path, monkeypatch)
    a = _add(client, term="【拟态词】くっぽり", meaning="【拟态词】硬邦邦的")
    b = _add(client, term="くっぽりと", meaning="【拟态词】硬邦邦地")
    res = client.post("/api/lexicon/migrate-bracket-tags", headers=AUTH)
    assert res.status_code == 200 and res.json()["count"] == 2
    cards = client.get("/api/lexicon", headers=AUTH).json()["cards"]
    assert all("拟态词" in card["tags"] for card in cards)
    assert all("【" not in card["meaning"] for card in cards)
    # 幂等
    assert client.post("/api/lexicon/migrate-bracket-tags", headers=AUTH).json()["count"] == 0
    tagged = client.post(
        "/api/lexicon/batch-tag",
        headers=AUTH,
        json={"ids": [a["id"], b["id"]], "add_tags": ["复习"], "remove_tags": []},
    )
    assert tagged.json()["count"] == 2
    deleted = client.post("/api/lexicon/batch-delete", headers=AUTH, json={"ids": [a["id"]]})
    assert deleted.json()["deleted"] == [a["id"]]
    assert client.post("/api/lexicon/undo", headers=AUTH).json()["ok"]


def test_family_routes(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    client = _make_client(tmp_path, monkeypatch)
    parent = _add(client, term="我慢できない")
    child = _add(client, term="もう我慢できない")
    suggestions = client.post("/api/lexicon/family-suggestions", headers=AUTH).json()
    assert suggestions["count"] >= 1
    ignored = client.post(
        "/api/lexicon/family-ignore",
        headers=AUTH,
        json={"left_id": parent["id"], "right_id": child["id"]},
    )
    assert ignored.json()["ok"]
    assert client.post("/api/lexicon/family-suggestions", headers=AUTH).json()["count"] == 0
    linked = client.post(
        "/api/lexicon/family-link",
        headers=AUTH,
        json={"action": "parent", "a_id": child["id"], "b_id": parent["id"]},
    )
    assert linked.status_code == 200 and linked.json()["ok"]
    cycle = client.post(
        "/api/lexicon/family-link",
        headers=AUTH,
        json={"action": "parent", "a_id": parent["id"], "b_id": child["id"]},
    )
    assert cycle.status_code == 422
    related = client.post(
        "/api/lexicon/family-link",
        headers=AUTH,
        json={"action": "related", "a_id": parent["id"], "b_id": child["id"], "note": "从句引申"},
    )
    assert related.status_code == 200
    cards_after = {c["id"]: c for c in related.json()["cards"]}
    assert cards_after[parent["id"]]["relation_notes"][child["id"]] == "从句引申"
    assert cards_after[child["id"]]["relation_notes"][parent["id"]] == "从句引申"
    # 一步 ⌘Z 撤回带备注的关联
    undone = client.post("/api/lexicon/undo", headers=AUTH)
    assert undone.status_code == 200 and undone.json()["ok"]
    cards_undone = {c["id"]: c for c in client.get("/api/lexicon", headers=AUTH).json()["cards"]}
    assert child["id"] not in cards_undone[parent["id"]].get("related_ids", [])
    assert child["id"] not in cards_undone[parent["id"]].get("relation_notes", {})
    # 重新写入后用 note="" 清空备注（保留关联），再 unrelate 全清
    client.post(
        "/api/lexicon/family-link",
        headers=AUTH,
        json={"action": "related", "a_id": parent["id"], "b_id": child["id"], "note": "临时说明"},
    )
    cleared = client.post(
        "/api/lexicon/family-link",
        headers=AUTH,
        json={"action": "related", "a_id": parent["id"], "b_id": child["id"], "note": ""},
    )
    assert cleared.status_code == 200
    cards_cleared = {c["id"]: c for c in cleared.json()["cards"]}
    assert child["id"] in cards_cleared[parent["id"]]["related_ids"]
    assert child["id"] not in cards_cleared[parent["id"]].get("relation_notes", {})
    unrel = client.post(
        "/api/lexicon/family-link",
        headers=AUTH,
        json={"action": "unrelate", "a_id": parent["id"], "b_id": child["id"]},
    )
    assert unrel.status_code == 200
    cards_unrel = {c["id"]: c for c in unrel.json()["cards"]}
    assert child["id"] not in cards_unrel[parent["id"]].get("related_ids", [])
    # note 超 80 字返回 422
    too_long = client.post(
        "/api/lexicon/family-link",
        headers=AUTH,
        json={"action": "related", "a_id": parent["id"], "b_id": child["id"], "note": "字" * 81},
    )
    assert too_long.status_code == 422
    tree = client.get("/api/lexicon/family-tree", headers=AUTH).json()
    assert tree["roots"]


def test_review_queue_grade_restore(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    client = _make_client(tmp_path, monkeypatch)
    due = _add(client, term="まだ", next_review_at=1)
    future = _add(client, term="未来", next_review_at=9_999_999_999)
    queue = client.post("/api/lexicon/review/queue", headers=AUTH, json={"scope": "due", "limit": 20})
    ids = [row["id"] for row in queue.json()["items"]]
    assert due["id"] in ids and future["id"] not in ids
    graded = client.post(
        "/api/lexicon/review/grade",
        headers=AUTH,
        json={"card_id": due["id"], "grade": 3},
    )
    assert graded.status_code == 200
    card = graded.json()["card"]
    assert card["review_count"] == 1
    restored = client.post(
        "/api/lexicon/review/restore",
        headers=AUTH,
        json={"card_id": due["id"], "previous_state": {"mastery": 0, "review_count": 0}},
    )
    assert restored.json()["card"]["review_count"] == 0
    assert client.post("/api/lexicon/undo", headers=AUTH).json()["ok"]


def test_tag_rename_merge_delete_routes_are_atomic_and_undoable(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    client = _make_client(tmp_path, monkeypatch)
    a = _add(client, term="くっぽり", tags=["拟态词", "口语"])
    b = _add(client, term="くっぽりと", tags=["拟声拟态", "拟态词"])
    c = _add(client, term="まだ", tags=["语法"])
    # 重命名 / 合并：目标已存在 → 自动合并去重，单步可撤回
    res = client.post(
        "/api/lexicon/tags/rename",
        headers=AUTH,
        json={"old_tag": "拟态词", "new_tag": "拟声拟态"},
    )
    assert res.status_code == 200, res.text
    body = res.json()
    assert body["ok"] is True and body["count"] == 2
    cards = {row["id"]: row for row in client.get("/api/lexicon", headers=AUTH).json()["cards"]}
    assert cards[a["id"]]["tags"] == ["拟声拟态", "口语"]
    assert cards[b["id"]]["tags"] == ["拟声拟态"]
    assert cards[c["id"]]["tags"] == ["语法"]
    assert client.post("/api/lexicon/undo", headers=AUTH).json()["ok"]
    restored = {row["id"]: row for row in client.get("/api/lexicon", headers=AUTH).json()["cards"]}
    assert restored[a["id"]]["tags"] == ["拟态词", "口语"]
    # 全局删除：单次落盘，一步撤回
    deleted = client.post("/api/lexicon/tags/delete", headers=AUTH, json={"tag": "拟态词"})
    assert deleted.status_code == 200 and deleted.json()["count"] == 2
    after = {row["id"]: row for row in client.get("/api/lexicon", headers=AUTH).json()["cards"]}
    assert all("拟态词" not in row["tags"] for row in after.values())
    assert client.post("/api/lexicon/undo", headers=AUTH).json()["ok"]
    again = {row["id"]: row for row in client.get("/api/lexicon", headers=AUTH).json()["cards"]}
    assert "拟态词" in again[a["id"]]["tags"]


def test_family_ignore_all_route(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    client = _make_client(tmp_path, monkeypatch)
    _add(client, term="我慢できない")
    _add(client, term="もう我慢できない")
    _add(client, term="まだ")
    _add(client, term="まだまだ")
    before = client.post("/api/lexicon/family-suggestions", headers=AUTH).json()
    assert before["count"] >= 2
    res = client.post("/api/lexicon/family-ignore-all", headers=AUTH)
    assert res.status_code == 200 and res.json()["ignored"] == before["count"]
    after = client.post("/api/lexicon/family-suggestions", headers=AUTH).json()
    assert after["count"] == 0
    assert client.post("/api/lexicon/undo", headers=AUTH).json()["ok"]
    assert client.post("/api/lexicon/family-suggestions", headers=AUTH).json()["count"] == before["count"]


def test_edit_card_term_conflict_returns_409(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    client = _make_client(tmp_path, monkeypatch)
    card_a = _add(client, term="食べる", meaning="吃")
    card_b = _add(client, term="飲む", meaning="喝")
    res = client.post(
        "/api/lexicon/cards",
        headers=AUTH,
        json={"card": {"id": card_b["id"], "term": "食べる", "meaning": "改了"}},
    )
    assert res.status_code == 409, res.text
    detail = res.json()["detail"]
    assert detail["code"] == "term_conflict"
    assert detail["conflict_id"] == card_a["id"]
    assert detail["conflict_term"] == "食べる"
    cards = client.get("/api/lexicon", headers=AUTH).json()["cards"]
    assert len(cards) == 2
    assert {c["term"] for c in cards} == {"食べる", "飲む"}


def test_import_cards_route_forwards_added_ids(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    client = _make_client(tmp_path, monkeypatch)
    _add(client, term="既存", meaning="旧")
    res = client.post(
        "/api/lexicon/import",
        headers=AUTH,
        json={
            "mode": "merge",
            "payload": {
                "cards": [
                    {"term": "既存", "meaning": "新"},
                    {"term": "手応え", "meaning": "手感"},
                    {"term": "手応え", "meaning": "重复"},
                ]
            },
        },
    )
    assert res.status_code == 200, res.text
    body = res.json()
    assert body["imported"] == 1
    assert len(body["added"]) == 1
    assert body["added"][0]["term"] == "手応え"
    assert body["added"][0]["id"]


def test_family_link_batch_dry_run_undo_and_atomic_rollback(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    client = _make_client(tmp_path, monkeypatch)
    p = _add(client, term="耳元で", romaji="mimimoto de")
    c1 = _add(client, term="耳元で囁く", romaji="mimimoto de sasayaku")
    c2 = _add(client, term="耳元で話す", romaji="mimimoto de hanasu")
    r1 = _add(client, term="囁く", romaji="sasayaku")

    # dry_run 不落盘不入历史
    dry = client.post(
        "/api/lexicon/family-link/batch",
        headers=AUTH,
        json={
            "dry_run": True,
            "ops": [
                {"action": "parent", "child_id": c1["id"], "parent_id": p["id"]},
                {"action": "related", "a_id": c1["id"], "b_id": r1["id"], "note": "搭配原形"},
            ],
        },
    )
    assert dry.status_code == 200, dry.text
    assert dry.json()["dry_run"] is True and dry.json()["applied"] == 2
    assert "cards" not in dry.json()
    assert client.get(f"/api/lexicon/cards/{c1['id']}", headers=AUTH).json()["card"]["parent_id"] == ""

    # 实写单步原子进撤销栈
    res = client.post(
        "/api/lexicon/family-link/batch",
        headers=AUTH,
        json={
            "label": "整理耳元词族",
            "ops": [
                {"action": "batch", "parent_id": p["id"], "child_ids": [c1["id"], c2["id"]]},
                {"action": "related", "a_id": c1["id"], "b_id": r1["id"], "note": "搭配原形"},
            ],
        },
    )
    assert res.status_code == 200, res.text
    assert res.json()["applied"] == 2
    assert "cards" not in res.json()

    detail = client.get(f"/api/lexicon/cards/{c1['id']}", headers=AUTH).json()
    assert detail["relations"]["parent"]["id"] == p["id"]
    assert detail["relations"]["related"][0]["id"] == r1["id"]
    assert detail["relations"]["related"][0]["note"] == "搭配原形"

    # 任一条失败整批回滚（all-or-nothing）
    bad = client.post(
        "/api/lexicon/family-link/batch",
        headers=AUTH,
        json={
            "ops": [
                {"action": "related", "a_id": c2["id"], "b_id": r1["id"], "note": "不该落盘"},
                {"action": "parent", "child_id": p["id"], "parent_id": c1["id"]},
            ]
        },
    )
    assert bad.status_code == 422
    assert "第 2 条操作失败" in bad.json()["detail"]
    c2_after = client.get(f"/api/lexicon/cards/{c2['id']}", headers=AUTH).json()
    assert c2_after["card"]["related_ids"] == []

    # 单步撤销同时撤回 parent 与 related
    assert client.post("/api/lexicon/undo", headers=AUTH).json()["ok"] is True
    c1_undone = client.get(f"/api/lexicon/cards/{c1['id']}", headers=AUTH).json()
    assert c1_undone["card"]["parent_id"] == ""
    assert c1_undone["card"]["related_ids"] == []


def test_audit_and_get_card_routes_and_sensitive_redaction(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    client = _make_client(tmp_path, monkeypatch)
    c1 = _add(client, term="我慢", romaji="gaman", meaning="【动词】忍耐", tags=["日常"])
    _add(client, term="我慢する", romaji="gaman suru", meaning="忍耐", tags=["动词"])

    audit = client.get("/api/lexicon/audit", headers=AUTH).json()
    assert audit["ok"] is True
    assert audit["redacted"] is False
    assert audit["summary"]["total"] == 2
    assert audit["summary"]["bracket_tag_cards"] == 1
    assert audit["integrity"]["healthy"] is True
    assert audit["tags"] and audit["top_sources"]

    fast = client.get(
        "/api/lexicon/audit?near_form_limit=0&include_suggestions=false", headers=AUTH
    ).json()
    assert fast["issues"]["near_form_count"] == 0
    assert fast["issues"]["family_suggestion_count"] == 0

    assert client.get("/api/lexicon/cards/lex_missing", headers=AUTH).status_code == 404
    card_res = client.get(f"/api/lexicon/cards/{c1['id']}", headers=AUTH).json()
    assert card_res["ok"] is True and card_res["card"]["id"] == c1["id"]

    # 切到敏感模式：audit 剥离明文 tags / top_sources / near_forms
    client.post("/api/session/mode", headers=AUTH, json={"mode": "sensitive"})
    sens = client.get("/api/lexicon/audit", headers=AUTH).json()
    assert sens["sensitive"] is True and sens["redacted"] is True
    assert sens["tags"] == [] and sens["tag_count"] == 2
    assert sens["top_sources"] == []
    assert sens["issues"]["near_forms"] == []
