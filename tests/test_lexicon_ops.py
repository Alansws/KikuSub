"""个人词库的纯逻辑层（`core/lexicon_ops.py`）。

这一层是 2026-12-13 从 `core/lexicon.py` 抽出来的（红线 11），抽出来的动机是
「遇见合并 / 统计口径 / 搜索打分 / 词族」四块都要继续长，而 `lexicon.py` 顶在
预算上。抽的时候行为不变，只有三处是这一轮**有意改**的，都在下面钉住：

1. 来源统计按**影片名**聚合（用户实测 3 部片被报成 48 部）；
2. 同 term 再收录是**遇见**（例句去重追加、释义合并），不再整字段覆盖；
3. 删母卡时**解绑**衍生卡，绝不级联删除。
"""

from __future__ import annotations

import pytest

from core import lexicon, lexicon_ops


# --------------------------------------------------------------------------- 影片名


@pytest.mark.parametrize(
    "raw,expected",
    [
        ("TRACK1 开始执行强制舔耳之刑 00:10:17", "TRACK1 开始执行强制舔耳之刑"),
        ("GVH-710_restored 01:02:03", "GVH-710_restored"),
        ("DMOW-132 1:02:03", "DMOW-132"),
        ("DMOW-132 02:03", "DMOW-132"),
        ("DMOW-132", "DMOW-132"),
        ("dmow-132.mp4 00:01:00", "dmow-132"),
        ("1.命乞い色仕掛けと搾精フェラチオ.mp3 #107", "1.命乞い色仕掛けと搾精フェラチオ"),
        ("TRACK1.wav #8 00:02:49", "TRACK1"),
        ("TRACK1 00:02:49 #8", "TRACK1"),
        ("#107", "#107"),
        ("", ""),
    ],
)
def test_film_name_strips_time_code_and_extension(raw, expected):
    assert lexicon_ops.film_name(raw) == expected


def test_stats_count_films_not_time_codes():
    """用户真实数据：3 部片曾因时间码被报成 48 部。"""
    cards = [
        lexicon.Card(term="a", examples=[{"jp": "x", "source": "TRACK1 00:10:17"}]),
        lexicon.Card(term="b", examples=[{"jp": "y", "source": "TRACK1 00:08:47"}]),
        lexicon.Card(term="c", examples=[{"jp": "z", "source": "GVH-710 00:00:10"}]),
    ]
    stats = lexicon_ops.lexicon_stats(cards)
    assert stats["sources_count"] == 2
    assert stats["top_sources"][0] == {"source": "TRACK1", "count": 2}


def test_stats_counts_each_film_once_per_card():
    """一张卡在同一部片里出现 3 次，来源片数不该被撑成 3。"""
    card = lexicon.Card(
        term="a",
        examples=[
            {"jp": "x", "source": "TRACK1 00:01:00"},
            {"jp": "y", "source": "TRACK1 00:02:00"},
            {"jp": "z", "source": "TRACK1 00:03:00"},
        ],
    )
    assert lexicon_ops.lexicon_stats([card])["sources_count"] == 1


def test_stats_reports_encounters():
    cards = [
        lexicon.Card(term="a", encounters=1),
        lexicon.Card(term="b", encounters=3),
        lexicon.Card(term="c", encounters=2),
    ]
    stats = lexicon_ops.lexicon_stats(cards)
    assert stats["encounters_total"] == 6
    assert stats["repeated"] == 2


# --------------------------------------------------------------------------- 遇见合并


def test_merge_examples_appends_and_dedupes():
    existing = [{"jp": "ゆっくり", "zh": "慢慢地", "source": "TRACK1 00:01:00"}]
    incoming = [{"jp": "ゆっくり", "zh": "慢慢来", "source": "TRACK1 00:05:00"}]
    merged = lexicon_ops.merge_examples(existing, incoming)
    assert [row["source"] for row in merged] == ["TRACK1 00:05:00", "TRACK1 00:01:00"]


def test_merge_examples_drops_exact_repeats_only():
    existing = [{"jp": "ゆっくり", "zh": "慢慢地", "source": "TRACK1 00:01:00"}]
    merged = lexicon_ops.merge_examples(existing, list(existing))
    assert len(merged) == 1


def test_merge_examples_caps_at_twenty():
    existing = [
        {"jp": f"句{i}", "source": f"TRACK1 00:0{i}:00"} for i in range(20)
    ]
    merged = lexicon_ops.merge_examples(existing, [{"jp": "新句", "source": "TRACK2 00:00:01"}])
    assert len(merged) == 20
    assert merged[0]["jp"] == "新句"
    assert merged[0]["jp"] == "新句"


def test_merge_meaning_never_overwrites():
    assert lexicon_ops.merge_meaning("", "新的") == "新的"
    assert lexicon_ops.merge_meaning("旧的", "") == "旧的"
    assert lexicon_ops.merge_meaning("旧的", "新的") == "旧的；新的"
    # 已经包含对方就不重复拼接（反复保存不会长成长龙）
    assert lexicon_ops.merge_meaning("旧的；新的", "新的") == "旧的；新的"


def test_merge_note_appends_on_new_line():
    assert lexicon_ops.merge_note("母卡备注", "补一句") == "母卡备注\n补一句"
    assert lexicon_ops.merge_note("母卡备注\n补一句", "补一句") == "母卡备注\n补一句"


def test_plan_encounter_only_touches_mentioned_fields():
    card = lexicon.Card(term="ゆっくり", meaning="慢慢地", note="备注", examples=[])
    plan = lexicon_ops.plan_encounter(card, {"term": "ゆっくり"}, now=100.0)
    assert plan["encounters"] == 2
    assert plan["last_seen_at"] == 100.0
    assert plan["meaning"] == "慢慢地"
    assert plan["note"] == "备注"
    assert plan["added_examples"] == 0


# --------------------------------------------------------------------------- 搜索 / 匹配


def _cards() -> list[lexicon.Card]:
    return [
        lexicon.Card(id="a", term="ギンギン", romaji="gingin", meaning="硬邦邦的"),
        lexicon.Card(id="b", term="ゆっくり", romaji="yukkuri", meaning="慢慢地"),
        lexicon.Card(id="c", term="手まんこ", romaji="te manko", meaning=""),
    ]


def test_search_rank_prefers_exact_term():
    ranked = lexicon_ops.rank_cards(_cards(), "ギンギン", limit=10)
    assert ranked["items"][0].id == "a"
    assert ranked["total"] == 1


def test_search_romaji_ignores_space_and_hyphen():
    assert lexicon_ops.rank_cards(_cards(), "temanko", limit=10)["total"] == 1
    assert lexicon_ops.rank_cards(_cards(), "te-man-ko", limit=10)["total"] == 1


def test_search_empty_query_returns_recent_window():
    ranked = lexicon_ops.rank_cards(_cards(), "", limit=2)
    assert ranked["total"] == 3
    assert len(ranked["items"]) == 2


def test_match_reports_total_and_truncates():
    cards = [
        lexicon.Card(id=f"c{i}", term=f"そうそう{i}", wrong_forms=[f"x{i}y"]) for i in range(5)
    ]
    result = lexicon_ops.rank_matches(cards, ["そうそう0", "x1y", "x2y"], limit=2)
    assert len(result["rows"]) == 2
    assert result["total"] == 3


def test_match_ascii_word_boundary():
    cards = [lexicon.Card(id="a", term="ギンギン", wrong_forms=["kingking"])]
    assert lexicon_ops.rank_matches(cards, ["askingking"])["total"] == 0
    assert lexicon_ops.rank_matches(cards, ["kingking!"])["total"] == 1


# --------------------------------------------------------------------------- 词族


def test_family_index_groups_children_by_parent():
    cards = [
        lexicon.Card(id="parent", term="耳舐め", updated_at=1.0),
        lexicon.Card(id="c1", term="耳元で囁く", parent_id="parent", updated_at=2.0),
        lexicon.Card(id="c2", term="耳に息を吹きかける", parent_id="parent", updated_at=3.0),
    ]
    index = lexicon_ops.family_index(cards)
    assert index["parent"] == ["c2", "c1"]


def test_family_root_walks_up_and_survives_cycles():
    cards = {
        "a": lexicon.Card(id="a", term="A", parent_id="b"),
        "b": lexicon.Card(id="b", term="B", parent_id="a"),
    }
    # 环不会死循环：走满上限就停，返回当前节点
    assert lexicon_ops.family_root_of(cards, "a") in {"a", "b"}


def test_detach_children_keeps_them_as_standalone_cards():
    kids = [
        lexicon.Card(id="c1", term="x", parent_id="parent"),
        lexicon.Card(id="c2", term="y", parent_id="other"),
    ]
    assert lexicon_ops.detach_children(kids, "parent") == 1
    assert kids[0].parent_id == ""
    assert kids[1].parent_id == "other"


def test_near_form_candidates_marks_prefix_derivations():
    cards = [
        lexicon.Card(id="a", term="くっぽり"),
        lexicon.Card(id="b", term="くっぽりと"),
        lexicon.Card(id="c", term="我慢"),
        lexicon.Card(id="d", term="完全に違う言葉"),
    ]
    rows = lexicon_ops.near_form_candidates(cards)
    pair = next(row for row in rows if {row["left_id"], row["right_id"]} == {"a", "b"})
    assert pair["prefix"] is True
    # `くっぽり`(4) 对 `くっぽりと`(5) 的字符级相似度就是 0.80：前缀关系另有一条
    # 「长出 ≤2 字」的放宽判据，不然这对用户点名的近形词会被门槛挡在外面。
    assert pair["similarity"] >= 0.79
    assert not any({row["left_id"], row["right_id"]} == {"c", "d"} for row in rows)


# --------------------------------------------------------------------------- 落盘链路


@pytest.fixture()
def store(tmp_path, monkeypatch):
    path = tmp_path / "lexicon.json"
    monkeypatch.setenv("KIKUSUB_LEXICON_PATH", str(path))
    lexicon._HIT_DELTAS.clear()
    return path


def test_second_capture_keeps_old_example_and_bumps_encounters(store):
    """用户实测的原始 Bug：`ゆっくり` 隔 2 分钟再收录，老例句被整段覆盖。"""
    lexicon.upsert_card(
        {"term": "ゆっくり", "meaning": "慢慢地", "examples": [{"jp": "もっとゆっくり", "source": "T1 00:01:00"}]}
    )
    saved = lexicon.upsert_card(
        {"term": "ゆっくり", "examples": [{"jp": "ゆっくり話して", "source": "T1 00:09:11"}]}
    )
    assert saved["action"] == "encountered"
    assert saved["encounters"] == 2
    assert saved["added_examples"] == 1
    card = lexicon.load_cards()[0]
    assert len(card.examples) == 2, "老例句必须还在"
    assert {row["jp"] for row in card.examples} == {"もっとゆっくり", "ゆっくり話して"}
    assert card.meaning == "慢慢地"


def test_edit_mode_does_not_bump_encounters(store):
    first = lexicon.upsert_card({"term": "ゆっくり", "meaning": "慢慢地"})
    saved = lexicon.upsert_card({"id": first["id"], "term": "ゆっくり", "meaning": "缓慢地"})
    assert saved["action"] == "updated"
    assert saved["encounters"] == 1
    assert saved["meaning"] == "缓慢地"
    assert lexicon.load_cards()[0].encounters == 1


def test_editing_term_refreshes_stale_reading(store):
    """#038：`ドキドキする` 改词后残留 `reading='どきどきすること'`。"""
    first = lexicon.upsert_card({"term": "ドキドキする"})
    assert first["reading"] == "どきどきする"
    saved = lexicon.upsert_card({"id": first["id"], "term": "ギンギン"})
    assert saved["reading"] == "ぎんぎん"
    assert saved["romaji"] == "gingin"


def test_editing_term_keeps_user_written_romaji(store):
    first = lexicon.upsert_card({"term": "身体", "romaji": "karada（不读shintai）"})
    saved = lexicon.upsert_card({"id": first["id"], "term": "身体検査"})
    assert saved["romaji"] == "karada（不读shintai）"


def test_old_payload_without_new_fields_never_lost(store):
    """老 `lexicon.json` 没有 encounters / last_seen_at：读进来也要合理。"""
    import json

    store.write_text(
        json.dumps(
            {
                "version": 1,
                "cards": [
                    {
                        "id": "lex_old",
                        "term": "ゆっくり",
                        "romaji": "yukkuri",
                        "examples": [
                            {"jp": "a", "source": "T1 00:01:00"},
                            {"jp": "b", "source": "T1 00:02:00"},
                        ],
                        "updated_at": 1000.0,
                    }
                ],
                "fillers": {"extra": [], "muted": []},
            }
        ),
        encoding="utf-8",
    )
    card = lexicon.load_cards()[0]
    assert card.encounters == 2, "老卡按例句条数回填"
    assert card.last_seen_at == 1000.0, "缺失时回落 updated_at"
    assert card.parent_id == ""
    assert card.mastery == 0


def test_delete_parent_unbinds_children(store):
    """删母卡绝不级联删子卡（子卡是用户手写的笔记）。"""
    parent = lexicon.upsert_card({"term": "耳舐め"})
    lexicon.upsert_card({"term": "耳元で囁く", "parent_id": parent["id"]})
    lexicon.delete_card(parent["id"])
    cards = lexicon.load_cards()
    assert len(cards) == 1
    assert cards[0].term == "耳元で囁く"
    assert cards[0].parent_id == ""


# --------------------------------------------------------------------------- P0 合并 / 撤销


def test_merge_cards_adds_encounters_and_migrates_children():
    from core import lexicon

    cards = [
        lexicon.Card(
            id="keep", term="まだ", meaning="还", tags=["a"],
            examples=[{"jp": "まだ", "source": "A 00:01:00"}], encounters=2,
        ),
        lexicon.Card(
            id="drop", term="还未", meaning="还未", tags=["b"],
            examples=[{"jp": "まだまだ", "source": "B 00:02:00"}], encounters=3,
        ),
        lexicon.Card(id="child", term="まだね", parent_id="drop"),
        lexicon.Card(id="rel", term="まだか", related_ids=["drop"]),
    ]
    keep, updated = lexicon_ops.merge_cards_in_place(cards, "keep", "drop")
    assert keep.encounters == 5
    assert len(keep.examples) == 2
    assert keep.tags == ["a", "b"]
    assert len(updated) == 3
    assert next(c for c in updated if c.id == "child").parent_id == "keep"
    assert next(c for c in updated if c.id == "rel").related_ids == ["keep"]


def test_merge_cards_rejects_self():
    with pytest.raises(ValueError):
        lexicon_ops.merge_cards_in_place([], "a", "a")


def test_batch_delete_detaches_children():
    from core import lexicon

    cards = [lexicon.Card(id="p", term="P"), lexicon.Card(id="c", term="C", parent_id="p")]
    removed = lexicon_ops.batch_delete_cards(cards, ["p"])
    assert removed == ["p"]
    assert cards[0].parent_id == ""


def test_undo_redo_stack_is_path_isolated(store):
    lexicon.upsert_card({"term": "まだ", "meaning": "还"})
    core = lexicon.upsert_card({"term": "まだ", "meaning": "还"})
    lexicon.upsert_card({"id": core["id"], "term": "まだ", "meaning": "已经"})
    state = lexicon.history_state()
    assert state["can_undo"] is True
    first = lexicon.undo_change()
    assert first["ok"] is True
    assert lexicon.load_cards()[0].meaning == "还"
    redo = lexicon.redo_change()
    assert redo["ok"] is True
    assert lexicon.load_cards()[0].meaning == "已经"


def test_undo_stack_caps_at_50(store):
    for index in range(55):
        lexicon.upsert_card({"term": f"語{index}"})
    from core import lexicon_history

    assert lexicon_history.state(store)["can_undo"] is True
    count = 0
    while lexicon.undo_change()["ok"]:
        count += 1
    assert count == 50


def test_rename_tag_merges_into_existing_and_dedupes():
    from core import lexicon

    cards = [
        lexicon.Card(id="a", term="A", tags=["拟态词", "口语"]),
        lexicon.Card(id="b", term="B", tags=["拟声拟态", "拟态词"]),
        lexicon.Card(id="c", term="C", tags=["语法"]),
    ]
    changed = lexicon_ops.rename_tag_in_place(cards, "拟态词", "拟声拟态")
    assert changed == ["a", "b"]
    assert cards[0].tags == ["拟声拟态", "口语"]
    assert cards[1].tags == ["拟声拟态"]
    assert cards[2].tags == ["语法"]
    assert lexicon_ops.rename_tag_in_place(cards, "不存在", "X") == []


def test_delete_tag_removes_from_all_cards():
    from core import lexicon

    cards = [
        lexicon.Card(id="a", term="A", tags=["旧", "留"]),
        lexicon.Card(id="b", term="B", tags=["旧"]),
    ]
    changed = lexicon_ops.delete_tag_in_place(cards, "旧")
    assert changed == ["a", "b"]
    assert cards[0].tags == ["留"]
    assert cards[1].tags == []
    assert lexicon_ops.delete_tag_in_place(cards, "旧") == []


def test_plan_encounter_meaning_modes():
    from core import lexicon

    card = lexicon.Card(id="a", term="情けなく", meaning="没出息的；丢人的")
    # keep：忽略新释义
    kept = lexicon_ops.plan_encounter(card, {"meaning": "可怜的"}, now=10.0, meaning_mode="keep")
    assert kept["meaning"] == "没出息的；丢人的"
    # replace：覆盖旧释义（空串则保留旧释义以免误清空）
    replaced = lexicon_ops.plan_encounter(card, {"meaning": "可怜地；丢人地"}, now=10.0, meaning_mode="replace")
    assert replaced["meaning"] == "可怜地；丢人地"
    empty_replace = lexicon_ops.plan_encounter(card, {"meaning": "  "}, now=10.0, meaning_mode="replace")
    assert empty_replace["meaning"] == "没出息的；丢人的"
    # append（及默认）：拆义项去重拼接
    appended = lexicon_ops.plan_encounter(card, {"meaning": "丢人的; 羞耻的"}, now=10.0, meaning_mode="append")
    assert appended["meaning"] == "没出息的；丢人的；羞耻的"
    defaulted = lexicon_ops.plan_encounter(card, {"meaning": "丢人的；羞耻的"}, now=10.0)
    assert defaulted["meaning"] == "没出息的；丢人的；羞耻的"


def test_merge_cards_preserves_next_review_at_updates_timestamp_and_keeps_long_related_ids():
    from core import lexicon

    long_rel_a = "card_" + "a" * 43  # 48 chars
    long_rel_b = "card_" + "b" * 43  # 48 chars
    keep = lexicon.Card(
        id="keep_1",
        term="食べる",
        next_review_at=0.0,
        updated_at=100.0,
        related_ids=[long_rel_a],
    )
    drop = lexicon.Card(
        id="drop_1",
        term="たべる",
        next_review_at=1700000000.0,
        updated_at=200.0,
        related_ids=[long_rel_b, "keep_1"],
    )
    merged, remaining = lexicon_ops.merge_cards_in_place([keep, drop], "keep_1", "drop_1")
    assert len(remaining) == 1
    assert merged.next_review_at == 1700000000.0
    assert merged.updated_at > 200.0
    assert merged.related_ids == [long_rel_a, long_rel_b]
    assert all(len(rid) == 48 for rid in merged.related_ids)


def test_detach_children_clears_dangling_related_and_notes_without_changing_return():
    from core import lexicon

    cards = [
        lexicon.Card(id="c1", term="x", parent_id="parent", related_ids=["parent"], relation_notes={"parent": "来源"}),
        lexicon.Card(id="c2", term="y", parent_id="other", related_ids=["parent", "c3"], relation_notes={"parent": "旧备注", "c3": "保留"}),
    ]
    assert lexicon_ops.detach_children(cards, "parent") == 1
    assert cards[0].parent_id == "" and cards[0].related_ids == [] and cards[0].relation_notes == {}
    assert cards[1].parent_id == "other" and cards[1].related_ids == ["c3"] and cards[1].relation_notes == {"c3": "保留"}


def test_merge_cards_migrates_relation_notes_and_truncates_symmetrically():
    from core import lexicon

    # keep 已满 11 条，drop 有 2 条（o12 将被截断到第 13 条）
    keep_rels = [f"k{i}" for i in range(11)]
    keep = lexicon.Card(
        id="keep",
        term="A",
        related_ids=keep_rels,
        relation_notes={"k0": "keep优先"},
    )
    drop = lexicon.Card(
        id="drop",
        term="B",
        related_ids=["k0", "k11", "k12", "keep"],
        relation_notes={"k0": "drop次要", "k11": "迁入keep", "k12": "应截断"},
    )
    k0 = lexicon.Card(id="k0", term="K0", related_ids=["keep", "drop"], relation_notes={"keep": "keep优先", "drop": "drop次要"})
    k11 = lexicon.Card(id="k11", term="K11", related_ids=["drop"], relation_notes={"drop": "迁入keep"})
    k12 = lexicon.Card(id="k12", term="K12", related_ids=["drop"], relation_notes={"drop": "应截断"})

    merged, remaining = lexicon_ops.merge_cards_in_place([keep, drop, k0, k11, k12], "keep", "drop")
    by_id = {c.id: c for c in remaining}
    assert len(merged.related_ids) == 12
    assert "k11" in merged.related_ids and "k12" not in merged.related_ids
    assert merged.relation_notes == {"k0": "keep优先", "k11": "迁入keep"}
    # 第三张卡同步检查：k0 保留 keep 备注，k11 迁到 keep，k12 被截断不能留单边指向
    assert by_id["k0"].related_ids == ["keep"] and by_id["k0"].relation_notes == {"keep": "keep优先"}
    assert by_id["k11"].related_ids == ["keep"] and by_id["k11"].relation_notes == {"keep": "迁入keep"}
    assert by_id["k12"].related_ids == [] and by_id["k12"].relation_notes == {}


def test_card_relation_notes_backward_compat_and_partial_upsert():
    from core import lexicon

    old_card = lexicon.Card.from_mapping({"id": "old1", "term": "旧词"})
    assert old_card.relation_notes == {}
    assert "relation_notes" in old_card.to_dict()

    index = lexicon._CardIndex([])
    lexicon._apply_upsert(index, {"id": "a", "term": "なんで", "relation_notes": {"b": "原关系"}})
    # 局部更新不带 relation_notes 时保留旧值
    lexicon._apply_upsert(index, {"id": "a", "term": "なんで", "meaning": "为什么"})
    assert index.cards[0].relation_notes == {"b": "原关系"}
    # 显式传入 relation_notes 时覆盖
    lexicon._apply_upsert(index, {"id": "a", "term": "なんで", "relation_notes": {"b": "新关系"}})
    assert index.cards[0].relation_notes == {"b": "新关系"}
