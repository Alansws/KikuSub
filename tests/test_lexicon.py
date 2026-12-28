"""跨影片个人词库（`core/lexicon.py`）的回归。

覆盖执行方案 §2.3 的三条落盘硬要求（RLock / 0600 / hits 只在内存累加）、§2.6 提示词块的
sensitive 字段过滤，以及 §2.7 `search` 与 `match` 两个口径的关键差异。
"""

from __future__ import annotations

import json
import os
import stat
from pathlib import Path

import pytest

from core import lexicon


@pytest.fixture()
def store(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    path = tmp_path / "lexicon.json"
    monkeypatch.setenv("KIKUSUB_LEXICON_PATH", str(path))
    lexicon._HIT_DELTAS.clear()
    return path


def _sample() -> dict:
    return {
        "term": "ギンギン",
        "romaji": "gingin",
        "meaning": "硬邦邦的；勃起得很厉害",
        "preferred_zh": "涨得好硬",
        "wrong_forms": ["kingking", "キンキン", "きんきん"],
        "kind": "mishearing",
        "tags": ["拟声", "NSFW"],
        "examples": [
            {
                "jp": "変態ちんぽ　ギンギンしてる",
                "zh": "变态鸡巴 涨得好硬",
                "source": "DASS-657 01:23:41",
            }
        ],
        "note": "Whisper 常把浊音听成清音，或整串听成英文",
    }


# --------------------------------------------------------------------------- schema


def test_upsert_roundtrip_and_fields(store: Path) -> None:
    card = lexicon.upsert_card(_sample())
    assert card["term"] == "ギンギン"
    assert card["reading"] == "ぎんぎん"  # 罗马音自动补
    assert card["kind"] == "mishearing"
    assert card["examples"][0]["source"] == "DASS-657 01:23:41"
    assert card["id"].startswith("lex_")
    stored = lexicon.load_cards()[0]
    assert stored.term == "ギンギン"
    assert stored.examples == [lexicon.Card.from_mapping(card).examples[0]]


def test_romaji_fills_kana_only_when_empty(store: Path) -> None:
    """已填的假名绝不被自动补覆盖。"""
    card = lexicon.upsert_card({"term": "ギンギン", "romaji": "gingin", "reading": "手で書いた"})
    assert card["reading"] == "手で書いた"


def test_upsert_by_term_keeps_single_card(store: Path) -> None:
    """同一 term（含假名折叠等价）只留一张，且保留原 id。

    2026-12-13 起「没带 id 的同 term 写入」= **再次遇见**：释义非破坏性合并
    （`旧；新`），不再整字段覆盖。编辑口径另有 `test_edit_does_not_bump_encounters`。
    """
    first = lexicon.upsert_card(_sample())
    second = lexicon.upsert_card({"term": "ぎんぎん", "meaning": "第二次写入"})
    assert second["id"] == first["id"]
    assert len(lexicon.load_cards()) == 1
    assert lexicon.load_cards()[0].meaning == "硬邦邦的；勃起得很厉害；第二次写入"


def test_upsert_keeps_hits(store: Path) -> None:
    """编辑一张卡不该把它累积的命中次数清零。"""
    lexicon.upsert_card({"term": "ギンギン"})
    lexicon.match_cards(["ギンギン"])
    lexicon.upsert_card({"term": "ギンギン", "meaning": "改一下释义"})
    assert lexicon.load_cards()[0].hits == 1


def test_kind_falls_back_to_chunk(store: Path) -> None:
    """2026-12-11 起 `kind` 是静默兼容字段，默认 `chunk`（不再有「错听」分类）。"""
    assert lexicon.upsert_card({"term": "x", "kind": "胡说"})["kind"] == "chunk"


def test_limits_are_enforced(store: Path) -> None:
    card = lexicon.upsert_card(
        {
            "term": "あ" * 200,
            "meaning": "い" * 500,
            "wrong_forms": [f"w{i}" for i in range(40)],
            "tags": [f"t{i}" for i in range(40)],
            "examples": [{"jp": f"e{i}"} for i in range(20)],
        }
    )
    assert len(card["term"]) == lexicon.MAX_TERM
    assert len(card["meaning"]) == lexicon.MAX_MEANING
    assert len(card["wrong_forms"]) <= lexicon.MAX_WRONG_FORMS
    assert len(card["tags"]) <= lexicon.MAX_TAGS
    assert len(card["examples"]) <= lexicon.MAX_EXAMPLES


def test_eviction_prefers_unused_cards() -> None:
    cards = [
        lexicon.Card(id=f"c{i}", term=f"t{i}", hits=0 if i < 10 else 1, updated_at=float(i))
        for i in range(20)
    ]
    kept = lexicon._evict(cards, 15)
    assert len(kept) == 15
    assert sum(1 for card in kept if card.hits > 0) == 10
    assert all(f"c{i}" not in {card.id for card in kept} for i in range(5))


# --------------------------------------------------------------------------- 落盘安全


def test_file_is_private_0600(store: Path) -> None:
    """0600：词条含 NSFW 内容，同机其它用户不能读。"""
    lexicon.upsert_card(_sample())
    mode = stat.S_IMODE(os.stat(store).st_mode)
    assert mode == 0o600


def test_bad_file_falls_back(store: Path) -> None:
    """JSON 损坏 → 空库 + warning，绝不抛给界面（§7.1 的守卫）."""
    store.write_text("{这不是 JSON", encoding="utf-8")
    assert lexicon.load_cards() == []
    assert lexicon.load_fillers() == {"extra": [], "muted": []}
    # 损坏后仍能正常写入
    assert lexicon.upsert_card({"term": "新しい"})["term"] == "新しい"


def test_non_object_file_falls_back(store: Path) -> None:
    store.write_text("[1, 2, 3]", encoding="utf-8")
    assert lexicon.load_cards() == []


def test_both_sections_survive_each_other(store: Path) -> None:
    """cards 与 fillers 在同一文件：写卡片不许冲掉词表，反之亦然。"""
    lexicon.set_fillers(extra=["うぅ"], muted=["ん"])
    lexicon.upsert_card(_sample())
    assert lexicon.load_fillers() == {"extra": ["うぅ"], "muted": ["ん"]}
    lexicon.set_fillers(extra=["うぅ", "あぁ"])
    assert len(lexicon.load_cards()) == 1


def test_fillers_are_plain_string_arrays(store: Path) -> None:
    """两个数组都是纯字符串、无 tier 字段（与 CLI 严格一致，§2.7）。"""
    lexicon.update_fillers(add_extra="うぅ")
    lexicon.update_fillers(add_muted="ん")
    payload = json.loads(store.read_text(encoding="utf-8"))
    assert payload["fillers"] == {"extra": ["うぅ"], "muted": ["ん"]}
    lexicon.update_fillers(remove_muted="ん")
    assert lexicon.load_fillers()["muted"] == []


def test_hits_are_memory_only_until_next_write(store: Path) -> None:
    """hits 只在内存累加：match 不写盘，下一次真实写入才合并（§2.3 第 3 条）。"""
    lexicon.upsert_card({"term": "ギンギン"})
    before = store.stat().st_mtime_ns
    lexicon.match_cards(["ギンギン"])
    lexicon.match_cards(["ギンギン"])
    assert store.stat().st_mtime_ns == before
    assert json.loads(store.read_text(encoding="utf-8"))["cards"][0]["hits"] == 0
    lexicon.upsert_card({"term": "別のカード"})
    hits = {c["term"]: c["hits"] for c in json.loads(store.read_text(encoding="utf-8"))["cards"]}
    assert hits["ギンギン"] == 2


# --------------------------------------------------------------------------- 搜索


def test_kana_fold_search(store: Path) -> None:
    """`キンキン` 能搜到 `きんきん` 的卡（错写形态也要折叠）."""
    lexicon.upsert_card(_sample())
    for query in ("キンキン", "きんきん", "キンキン".lower()):
        assert len(lexicon.search_cards(query)["items"]) == 1


def test_romaji_index(store: Path) -> None:
    """`gingin` 能搜到 `ギンギン`（罗马音是独立字段，不只是排版）."""
    lexicon.upsert_card(_sample())
    assert lexicon.search_cards("gingin")["items"][0]["term"] == "ギンギン"


def test_search_meaning_and_examples(store: Path) -> None:
    lexicon.upsert_card(_sample())
    assert lexicon.search_cards("硬邦邦")["total"] == 1
    assert lexicon.search_cards("涨得好硬")["total"] == 1
    assert lexicon.search_cards("ギンギンしてる")["total"] == 1


def test_search_ranking(store: Path) -> None:
    """term 精确 > wrong_forms > reading / romaji > 释义。"""
    lexicon.upsert_card({"term": "ギンギン", "meaning": "硬邦邦"})
    lexicon.upsert_card({"term": "全然違う", "meaning": "ギンギン"})
    terms = [card["term"] for card in lexicon.search_cards("ギンギン")["items"]]
    assert terms[0] == "ギンギン"
    assert "全然違う" in terms


def test_search_empty_returns_recent(store: Path) -> None:
    lexicon.upsert_card({"term": "古い"})
    lexicon.upsert_card({"term": "新しい"})
    assert lexicon.search_cards("")["items"][0]["term"] == "新しい"


def test_search_empty_query_still_filters(store: Path) -> None:
    """空查询 + 标签 / kind 过滤不许静默失效。"""
    lexicon.upsert_card({"term": "A", "tags": ["拟声"], "kind": "mishearing"})
    lexicon.upsert_card({"term": "B", "tags": ["黑话"], "kind": "mishearing"})
    assert [c["term"] for c in lexicon.search_cards("", tags=["拟声"])["items"]] == ["A"]
    assert lexicon.search_cards("", kind="chunk")["total"] == 0
    lexicon.upsert_card({"term": "C", "kind": "chunk"})
    assert [c["term"] for c in lexicon.search_cards("", kind="chunk")["items"]] == ["C"]


def test_search_query_is_nfkc_normalized(store: Path) -> None:
    lexicon.upsert_card({"term": "ｷﾞﾝｷﾞﾝ"})
    assert lexicon.search_cards(" ギンギン ")["total"] == 1


# --------------------------------------------------------------------------- 匹配（给提示词 / Agent）


def test_match_only_uses_term_and_wrong_forms(store: Path) -> None:
    """`match` 不认释义 / 例句——宁缺勿滥，注入错一条就是污染（§2.7）."""
    lexicon.upsert_card(_sample())
    assert lexicon.match_cards(["ギンギンしてる"])["total"] == 1
    assert lexicon.match_cards(["kingking"])["total"] == 1
    assert lexicon.match_cards(["硬邦邦的"])["total"] == 0
    assert lexicon.match_cards(["変態ちんぽ　ギンギンしてる"])["total"] == 1


def test_match_min_length_gate(store: Path) -> None:
    """折叠假名并去空白后 < 2 的词条不参与 match（单假名会满屏命中）."""
    lexicon.upsert_card({"term": "ん", "wrong_forms": ["あ"]})
    assert lexicon.match_cards(["ん、あ"])["total"] == 0
    assert lexicon.search_cards("ん")["total"] >= 1  # search 不受这条限制


def test_match_ascii_word_boundary(store: Path) -> None:
    """ASCII 错写必须左右是非字母边界：`kingking` 不许命中 `askingking` 中段."""
    lexicon.upsert_card({"term": "ギンギン", "wrong_forms": ["kingking"]})
    assert lexicon.match_cards(["askingking"])["total"] == 0
    assert lexicon.match_cards(["kingking"])["total"] == 1
    assert lexicon.match_cards(["KingKing!"])["total"] == 1
    assert lexicon.match_cards(["a kingking b"])["total"] == 1


def test_match_prefers_wrong_forms_and_counts(store: Path) -> None:
    """返回 `matched`（实际命中的错写）与 `count`（本批次出现几次）."""
    lexicon.upsert_card({"term": "ギンギン", "wrong_forms": ["kingking"]})
    result = lexicon.match_cards(["kingking", "kingking", "そう"])
    item = result["items"][0]
    assert item["matched"] == "kingking"
    assert item["count"] == 2


def test_match_truncation_order(store: Path) -> None:
    """截断排序固定：wrong_forms 命中 > term 命中 → 长度降序 → 频次降序 → hits → term."""
    lexicon.upsert_card({"term": "そうそう", "wrong_forms": []})
    lexicon.upsert_card({"term": "あああ", "wrong_forms": ["そうそう"]})
    items = lexicon.match_cards(["そうそう、そうそう"])["items"]
    assert items[0]["term"] == "あああ"  # wrong_forms 命中优先
    assert items[0]["matched"] == "そうそう"


def test_match_limit_default_is_30(store: Path) -> None:
    assert lexicon.MAX_PROMPT_HITS == 30
    lexicon.upsert_cards([{"term": f"そうそう{i}", "wrong_forms": [f"x{i}y"]} for i in range(40)])
    result = lexicon.match_cards(["そうそう"] + [f"x{i}y" for i in range(40)])
    assert result["count"] == 30
    assert result["total"] == 40


# --------------------------------------------------------------------------- 导入 / 导出


def test_parse_bulk_text_tab_separated(store: Path) -> None:
    cards = lexicon.parse_bulk_text("# 注释\nギンギン\tgingin\t硬邦邦的\nダメ\t\t\n")
    assert [card.term for card in cards] == ["ギンギン", "ダメ"]
    assert cards[0].meaning == "硬邦邦的"
    assert cards[0].romaji == "gingin"


def test_import_payload_counts_new_cards(store: Path) -> None:
    result = lexicon.import_payload("ギンギン\tkingking\nギンギン\tkingking\n")
    assert result["imported"] == 1
    assert result["skipped"] == 0
    assert result["mode"] == "replace"
    assert len(result["added"]) == 1
    assert result["added"][0]["term"] == "ギンギン"
    assert result["added"][0]["id"]
    assert lexicon.import_payload("ギンギン\tkingking\n")["imported"] == 0


def test_import_payload_keeps_fillers(store: Path) -> None:
    lexicon.set_fillers(extra=["うぅ"])
    lexicon.import_payload([_sample()])
    assert lexicon.load_fillers()["extra"] == ["うぅ"]


def test_import_payload_skips_garbage(store: Path) -> None:
    result = lexicon.import_payload([{"term": ""}, {"nope": 1}, _sample()])
    assert result["skipped"] == 2
    assert len(lexicon.load_cards()) == 1


# --------------------------------------------------------------------------- 批量路径


def test_bulk_upsert_is_linear(store: Path) -> None:
    """5000 张必须走批量路径：单条循环是 O(n²)（每次重写整份 JSON）."""
    import time

    start = time.perf_counter()
    lexicon.upsert_cards([{"term": f"語彙{i}", "wrong_forms": [f"w{i}"]} for i in range(2000)])
    elapsed = time.perf_counter() - start
    assert len(lexicon.load_cards()) == 2000
    assert elapsed < 5.0, f"批量写入太慢：{elapsed:.2f}s"


def test_bulk_upsert_respects_cap(store: Path) -> None:
    lexicon.upsert_cards([{"term": f"語{i}"} for i in range(lexicon.MAX_CARDS + 50)])
    assert len(lexicon.load_cards()) == lexicon.MAX_CARDS


# --------------------------------------------------------------------------- 并发


def test_concurrent_card_and_filler_writes_do_not_clobber(store: Path) -> None:
    """不同线程同时写卡与写词表：整段「读 → 改 → 写」持锁，谁都不许覆盖谁（§2.3 第 1 条）."""
    import threading

    errors: list[BaseException] = []

    def add_cards(start: int) -> None:
        try:
            for index in range(start, start + 25):
                lexicon.upsert_card({"term": f"カード{index}"})
        except BaseException as exc:  # noqa: BLE001 - 线程里的异常要带回主线程
            errors.append(exc)

    def add_fillers() -> None:
        try:
            for index in range(10):
                lexicon.update_fillers(add_extra=f"うぅ{index}")
        except BaseException as exc:  # noqa: BLE001
            errors.append(exc)

    threads = [
        threading.Thread(target=add_cards, args=(0,)),
        threading.Thread(target=add_cards, args=(100,)),
        threading.Thread(target=add_fillers),
    ]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join()

    assert not errors, errors
    assert len(lexicon.load_cards()) == 50
    assert len(lexicon.load_fillers()["extra"]) == 10


# --------------------------------------------------------------------------- 导入两档


def test_import_merge_keeps_existing_cards(store: Path) -> None:
    """`merge` 必须保住原有词条——这是「贴几行新词」不该删库的唯一保证。

    2026-12-09 实测事故：设置页只有一个「导入」按钮，默认口径是整表替换，
    用户贴一行新词点一下，整份词库就只剩那一行（而且那行还解析失败，于是空了）。
    """
    lexicon.upsert_card(_sample())
    lexicon.upsert_card({"term": "別のカード", "meaning": "原有释义"})
    result = lexicon.import_payload("コスコス\tkosukosu\t蹭蹭\n", mode="merge")
    assert result["imported"] == 1
    assert result["mode"] == "merge"
    terms = {card.term for card in lexicon.load_cards()}
    assert terms == {"ギンギン", "別のカード", "コスコス"}


def test_import_merge_updates_same_term_in_place(store: Path) -> None:
    """并入同一词条时是更新（保留 id），不是再插一张；释义非破坏性合并。"""
    first = lexicon.upsert_card(_sample())
    lexicon.import_payload("ギンギン\tkingking\t新的释义\n", mode="merge")
    cards = lexicon.load_cards()
    assert len(cards) == 1
    assert cards[0].id == first["id"]
    assert cards[0].meaning == "硬邦邦的；勃起得很厉害；新的释义"


def test_import_replace_still_replaces(store: Path) -> None:
    """恢复备份的语义保留：显式 `replace` 才是整表替换。"""
    lexicon.upsert_card(_sample())
    lexicon.import_payload([{"term": "だけ"}], mode="replace")
    assert [card.term for card in lexicon.load_cards()] == ["だけ"]


def test_import_rejects_unknown_mode(store: Path) -> None:
    with pytest.raises(ValueError):
        lexicon.import_payload([{"term": "x"}], mode="append")


def test_write_rolls_a_private_backup_of_previous_non_empty_store(store: Path):
    """每次真实写盘前把上一份非空词库滚到 `.bak`（0600）：防意外空写 / 损坏。"""
    lexicon.upsert_card(_sample())
    backup = store.with_name("lexicon.json.bak")
    assert not backup.exists()  # 第一次写：还没有「上一份」
    first = store.read_text(encoding="utf-8")

    lexicon.upsert_card({"term": "コスコス", "meaning": "摩擦声"})
    assert backup.exists()
    assert backup.read_text(encoding="utf-8") == first
    assert stat.S_IMODE(backup.stat().st_mode) == 0o600

    # 空库覆盖：备份保留「最后一次有内容」的那份，而不是被空写成空文件
    lexicon.replace_all([])
    assert json.loads(backup.read_text(encoding="utf-8"))["cards"]
    assert count_cards(store) == 0


def count_cards(path: Path) -> int:
    return len(json.loads(path.read_text(encoding="utf-8"))["cards"])


# --------------------------------------------------------------------------- 2026-12-11 重构


def test_kanji_term_gets_romaji_on_save(store: Path):
    """带汉字的词条也要自动补罗马音（macOS 系统分词器；非 macOS 只转假名片段）。"""
    pytest.importorskip("core.ja_romaji")
    from core import ja_romaji

    card = lexicon.upsert_card({"term": "興奮"})
    if not ja_romaji.tokenizer_available():
        pytest.skip("需要 macOS CoreFoundation 分词器")
    assert card["romaji"] == "koufun"


def test_user_romaji_is_never_overwritten(store: Path):
    """用户手改过的罗马音是权威：自动补全只填空字段。"""
    card = lexicon.upsert_card({"term": "興奮", "romaji": "my-own-reading"})
    assert card["romaji"] == "my-own-reading"
    card = lexicon.upsert_card({"id": card["id"], "term": "興奮"})
    assert card["romaji"] == "my-own-reading"


def test_lexicon_stats_counts_meaning_and_freshness(store: Path):
    lexicon.upsert_card({"term": "一", "meaning": "壹"})
    lexicon.upsert_card({"term": "二"})
    cards = lexicon.load_cards()
    stats = lexicon.lexicon_stats(cards)
    assert stats["total"] == 2
    assert stats["with_meaning"] == 1
    assert stats["missing_meaning"] == 1
    assert stats["added_7d"] == 2  # 刚写入 created_at ≈ 现在


def test_lexicon_stats_collects_sources():
    cards = [
        lexicon.Card(term="a", examples=[{"jp": "x", "source": "DMOW-132 00:01:00"}]),
        lexicon.Card(term="b", examples=[{"jp": "y", "source": "DMOW-132 00:01:00"}]),
        lexicon.Card(term="c", examples=[{"jp": "z", "source": "GVH-710 00:00:10"}]),
    ]
    stats = lexicon.lexicon_stats(cards)
    assert stats["sources_count"] == 2
    # 2026-12-13：来源按**影片名**聚合（剥掉尾部时间码）。旧口径把
    # `DMOW-132 00:01:00` 与 `DMOW-132 00:08:47` 算成两部片，实测把 3 部片报成 48 部。
    assert stats["top_sources"][0] == {"source": "DMOW-132", "count": 2}


def test_search_sort_romaji_asc_and_missing_meaning(store: Path):
    lexicon.upsert_card({"term": "ベータ", "romaji": "beeta", "meaning": "乙"})
    lexicon.upsert_card({"term": "アルファ", "romaji": "arufa", "meaning": "甲"})
    lexicon.upsert_card({"term": "ガンマ", "meaning": "丙"})
    rows = lexicon.search_cards("", limit=10, sort="romaji_asc")["items"]
    assert [row["term"] for row in rows][:2] == ["アルファ", "ベータ"]
    assert rows[-1]["term"] == "ガンマ"  # 没罗马音的排最后
    missing = lexicon.search_cards("", limit=10, sort="missing_meaning_first")["items"]
    assert missing[0]["term"] == "ガンマ"  # 待补释义的排最前
    assert all(row["meaning"] for row in missing[1:])


def test_search_romaji_ignores_spaces_and_hyphens(store: Path):
    lexicon.upsert_card({"term": "耳元で", "romaji": "mimimoto de"})
    assert lexicon.search_cards("mimimoto")["total"] == 1
    assert lexicon.search_cards("mimimotode")["total"] == 1
    assert lexicon.search_cards("MIMIMOTO-DE")["total"] == 1


def test_upsert_card_respects_meaning_mode_without_persisting_it(store: Path):
    lexicon.upsert_card({"term": "情けなく", "meaning": "没出息的；丢人的"})
    kept = lexicon.upsert_card({"term": "情けなく", "meaning": "可怜的", "meaning_mode": "keep"})
    assert kept["action"] == "encountered"
    assert kept["meaning"] == "没出息的；丢人的"
    assert "meaning_mode" not in kept

    appended = lexicon.upsert_card({"term": "情けなく", "meaning": "丢人的；羞耻的"})
    assert appended["meaning"] == "没出息的；丢人的；羞耻的"

    replaced = lexicon.upsert_card({"term": "情けなく", "meaning": "可怜地", "meaning_mode": "replace"})
    assert replaced["meaning"] == "可怜地"
    assert lexicon.load_cards()[0].meaning == "可怜地"


def test_edit_term_conflict_raises_without_polluting(store: Path):
    import pytest

    a = lexicon.upsert_card({"term": "ギンギン", "meaning": "硬"})
    b = lexicon.upsert_card({"term": "飲む", "meaning": "喝"})
    with pytest.raises(lexicon.TermConflictError) as exc_info:
        lexicon.upsert_card({"id": b["id"], "term": "ぎんぎん", "meaning": "改了"})
    assert exc_info.value.conflict_id == a["id"]
    assert exc_info.value.conflict_term == "ギンギン"
    assert exc_info.value.incoming_id == b["id"]
    cards = {c.id: c for c in lexicon.load_cards()}
    assert cards[a["id"]].term == "ギンギン"
    assert cards[a["id"]].meaning == "硬"
    assert cards[b["id"]].term == "飲む"
    assert cards[b["id"]].meaning == "喝"


def test_batch_upsert_cards_cleans_stale_index_after_rename(store: Path):
    a = lexicon.upsert_card({"term": "甲", "meaning": "old"})
    total = lexicon.upsert_cards([
        {"id": a["id"], "term": "丙", "meaning": "renamed"},
        {"term": "甲", "meaning": "new"},
    ])
    assert total == 2
    cards = lexicon.load_cards()
    by_term = {c.term: c for c in cards}
    assert set(by_term) == {"丙", "甲"}
    assert by_term["丙"].id == a["id"]
    assert by_term["甲"].id != a["id"]


def test_batch_upsert_cards_atomic_on_term_conflict(store: Path):
    import pytest

    lexicon.upsert_card({"term": "甲", "meaning": "one"})
    b = lexicon.upsert_card({"term": "乙", "meaning": "two"})
    with pytest.raises(lexicon.TermConflictError):
        lexicon.upsert_cards([
            {"term": "丙", "meaning": "three"},
            {"id": b["id"], "term": "甲", "meaning": "conflict"},
        ])
    terms = [c.term for c in lexicon.load_cards()]
    assert set(terms) == {"甲", "乙"}


def test_normalize_cards_dedupes_different_ids_with_same_term():
    cards = lexicon.normalize_cards([
        {"id": "id_1", "term": "ギンギン", "meaning": "first"},
        {"id": "id_2", "term": "ギンギン", "meaning": "second"},
    ])
    assert len(cards) == 1
    assert cards[0].meaning == "second"


def test_import_payload_returns_deduped_added_ids_in_merge_and_replace(store: Path):
    lexicon.upsert_card({"term": "既存", "meaning": "已有"})

    merged = lexicon.import_payload(
        [
            {"term": "既存", "meaning": "更新"},
            {"term": "新詞A", "meaning": "甲"},
            {"term": "新詞A", "meaning": "甲2"},
            {"term": "新詞B", "meaning": "乙"},
            {"term": "", "meaning": "空词"},
        ],
        mode="merge",
    )
    assert merged["imported"] == 2
    assert merged["skipped"] == 1
    assert merged["mode"] == "merge"
    assert len(merged["added"]) == merged["imported"]
    assert [row["term"] for row in merged["added"]] == ["新詞A", "新詞B"]
    assert all(row["id"] for row in merged["added"])

    replaced = lexicon.import_payload(
        [
            {"term": "新詞A", "meaning": "保留"},
            {"term": "新詞C", "meaning": "丙"},
        ],
        mode="replace",
    )
    assert replaced["imported"] == 1
    assert replaced["mode"] == "replace"
    assert len(replaced["added"]) == replaced["imported"]
    assert replaced["added"][0]["term"] == "新詞C"
    assert replaced["added"][0]["id"]


def test_read_payload_falls_back_to_bak_only_when_primary_corrupted(store: Path) -> None:
    lexicon.upsert_card({"term": "甲", "meaning": "一"})
    lexicon.upsert_card({"term": "乙", "meaning": "二"})
    bak = store.with_name(f"{store.name}.bak")
    assert bak.is_file()

    # 主文件损坏 → 回退 .bak（上一次非空备份）
    store.write_text("{broken json", encoding="utf-8")
    terms = [c.term for c in lexicon.load_cards(store)]
    assert terms == ["甲"]

    # 主文件被删除（用户重置）→ 不得从 .bak 复活
    store.unlink()
    assert lexicon.load_cards(store) == []


def test_evict_detaches_children_and_relations() -> None:
    parent = lexicon.Card(id="p1", term="母", updated_at=1.0, hits=0)
    child = lexicon.Card(
        id="c1",
        term="子",
        updated_at=2.0,
        hits=1,
        parent_id="p1",
        related_ids=["p1"],
        relation_notes={"p1": "母卡"},
    )
    kept = lexicon._evict([parent, child], 1)
    assert [c.id for c in kept] == ["c1"]
    assert kept[0].parent_id == ""
    assert kept[0].related_ids == []
    assert kept[0].relation_notes == {}


def test_write_payload_prunes_orphan_ignored_pairs(store: Path) -> None:
    a = lexicon.upsert_card({"term": "甲"})
    b = lexicon.upsert_card({"term": "乙"})
    c = lexicon.upsert_card({"term": "丙"})
    raw = json.loads(store.read_text(encoding="utf-8"))
    raw["ignored_pairs"] = [f"{a['id']}|{b['id']}", f"{b['id']}|{c['id']}", f"{a['id']}|{a['id']}", "bad_entry"]
    store.write_text(json.dumps(raw, ensure_ascii=False), encoding="utf-8")

    lexicon.delete_card(c["id"], store)
    after = json.loads(store.read_text(encoding="utf-8"))
    assert after["ignored_pairs"] == [f"{a['id']}|{b['id']}"]


def test_non_default_path_does_not_touch_global_hit_deltas_or_real_audio(
    store: Path, tmp_path: Path, monkeypatch
) -> None:
    from core import lexicon_audio

    audio_root = tmp_path / "real_audio"
    audio_root.mkdir()
    monkeypatch.setenv(lexicon_audio.AUDIO_DIR_ENV, str(audio_root))
    clip = audio_root / "lex_aaaaaaaa_bbbbbb.ogg"
    clip.write_bytes(b"OggS" + b"\x00" * 64)

    default_card = lexicon.upsert_card({
        "term": "ギンギン",
        "examples": [{"jp": "x", "audio_clip": clip.name}],
    })
    lexicon._HIT_DELTAS.clear()
    lexicon._HIT_DELTAS[default_card["id"]] = 5

    other_path = tmp_path / "other_lexicon.json"
    lexicon.upsert_card({"term": "テスト"}, path=other_path)
    lexicon.match_cards(["テスト"], path=other_path)
    other_card = lexicon.load_cards(other_path)[0]
    lexicon.delete_card(other_card.id, path=other_path)

    # 非默认路径读写不得清空/污染默认库 _HIT_DELTAS，也不得把真实切片标为孤儿
    assert lexicon._HIT_DELTAS == {default_card["id"]: 5}
    assert not (audio_root / ".orphans.json").exists()
    assert clip.is_file()
    lexicon._HIT_DELTAS.clear()
