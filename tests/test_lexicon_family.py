"""词族发现与关系操作（core/lexicon_family.py）。"""

from __future__ import annotations

import pytest

from core import lexicon, lexicon_family


def _card(id: str, term: str, **extra) -> lexicon.Card:
    return lexicon.Card(id=id, term=term, **extra)


def test_containment_detects_real_samples() -> None:
    cards = [
        _card("a", "我慢できない"),
        _card("b", "もう我慢できない"),
        _card("c", "耳元で"),
        _card("d", "耳元で囁く"),
        _card("e", "快楽"),
        _card("f", "快楽を感じる"),
    ]
    result = lexicon_family.discover_family_suggestions(cards)
    pairs = {(row["parent_id"], row["child_id"], row["kind"]) for row in result["pairs"]}
    assert ("a", "b", "containment") in pairs
    assert ("c", "d", "containment") in pairs
    assert ("e", "f", "containment") in pairs


def test_stem_detects_reduplication() -> None:
    cards = [_card("a", "まだ"), _card("b", "まだまだ")]
    rows = lexicon_family.discover_family_suggestions(cards)["pairs"]
    assert any({row["parent_id"], row["child_id"]} == {"a", "b"} for row in rows)


def test_near_duplicate_prefers_merge() -> None:
    cards = [_card("a", "すごい"), _card("b", "すごーい")]
    rows = lexicon_family.discover_family_suggestions(cards)["pairs"]
    assert rows and rows[0]["action"] in {"merge", "link"}


def test_existing_relations_and_ignored_pairs_are_filtered() -> None:
    cards = [_card("a", "まだ", parent_id="b"), _card("b", "まだまだ")]
    assert lexicon_family.discover_family_suggestions(cards)["count"] == 0
    cards = [_card("a", "まだ"), _card("b", "まだまだ")]
    key = lexicon_family.pair_key("a", "b")
    assert lexicon_family.discover_family_suggestions(cards, [key])["count"] == 0


def test_link_parent_rejects_self_and_cycle() -> None:
    cards = [_card("a", "A"), _card("b", "B")]
    with pytest.raises(lexicon_family.FamilyError):
        lexicon_family.link_parent(cards, "a", "a")
    lexicon_family.link_parent(cards, "a", "b")
    with pytest.raises(lexicon_family.FamilyError):
        lexicon_family.link_parent(cards, "b", "a")
    lexicon_family.link_parent(cards, "a", "")
    assert cards[0].parent_id == ""


def test_link_related_is_bidirectional_and_removable() -> None:
    cards = [_card("a", "A"), _card("b", "B")]
    lexicon_family.link_related(cards, "a", "b")
    assert cards[0].related_ids == ["b"] and cards[1].related_ids == ["a"]
    lexicon_family.link_related(cards, "a", "b", remove=True)
    assert cards[0].related_ids == [] and cards[1].related_ids == []


def test_link_related_notes_lifecycle_and_limit() -> None:
    cards = [lexicon.Card(id=f"c{i}", term=f"T{i}") for i in range(15)]
    # 写入自由关系备注（双向同步并返回 note）
    res = lexicon_family.link_related(cards, "c0", "c1", note="  后面接です表说明  ")
    assert res["linked"] is True and res["note"] == "后面接です表说明"
    assert cards[0].relation_notes == {"c1": "后面接です表说明"}
    assert cards[1].relation_notes == {"c0": "后面接です表说明"}
    # note=None 不改已有备注
    res_keep = lexicon_family.link_related(cards, "c0", "c1", note=None)
    assert "note" not in res_keep
    assert cards[0].relation_notes == {"c1": "后面接です表说明"}
    # 再次传入新文本更新备注
    lexicon_family.link_related(cards, "c1", "c0", note="改写后的关系")
    assert cards[0].relation_notes == {"c1": "改写后的关系"}
    assert cards[1].relation_notes == {"c0": "改写后的关系"}
    # 满 12 条上限校验：新增第 13 条抛 FamilyError，但更新已有配对备注仍成功
    for i in range(2, 13):
        lexicon_family.link_related(cards, "c0", f"c{i}")
    assert len(cards[0].related_ids) == 12
    with pytest.raises(lexicon_family.FamilyError):
        lexicon_family.link_related(cards, "c0", "c13")
    lexicon_family.link_related(cards, "c0", "c1", note="满员仍可改备注")
    assert cards[0].relation_notes["c1"] == "满员仍可改备注"
    # note="" 清空备注但保留关联
    lexicon_family.link_related(cards, "c0", "c1", note="")
    assert "c1" in cards[0].related_ids
    assert "c1" not in cards[0].relation_notes and "c0" not in cards[1].relation_notes
    # remove=True 双边清关联与备注
    lexicon_family.link_related(cards, "c0", "c2", note="待删除")
    lexicon_family.link_related(cards, "c0", "c2", remove=True)
    assert "c2" not in cards[0].related_ids and "c0" not in cards[2].related_ids
    assert "c2" not in cards[0].relation_notes and "c0" not in cards[2].relation_notes


def test_normalize_relation_notes_filters_and_caps() -> None:
    assert lexicon_family.normalize_relation_notes(None) == {}
    assert lexicon_family.normalize_relation_notes(["bad"]) == {}
    raw: dict = {"": "empty-key", "k_empty": "   ", 123: "bad-key", "k_int": 99}
    raw["  " + "a" * 80] = "  " + "x" * 100
    for i in range(15):
        raw[f"r{i}"] = f"note-{i}"
    norm = lexicon_family.normalize_relation_notes(raw)
    assert len(norm) == 12
    assert "a" * 64 in norm and len(norm["a" * 64]) == 80
    assert "" not in norm and "k_empty" not in norm and "k_int" not in norm


def test_batch_group_skips_parent_and_illegal() -> None:
    cards = [_card("p", "P"), _card("c1", "C1"), _card("c2", "C2")]
    result = lexicon_family.batch_group_family(cards, "p", ["p", "c1", "ghost"])
    assert result["changed"] == ["c1"]
    assert set(result["skipped"]) == {"p", "ghost"}


def test_ignore_pair_idempotent() -> None:
    ignored: list[str] = []
    assert lexicon_family.ignore_pair(ignored, "b", "a") is True
    assert lexicon_family.ignore_pair(ignored, "a", "b") is False
    assert ignored == ["a|b"]


def test_particle_tail_noise_is_not_suggested() -> None:
    """只多粘一个助词 / 助动词尾巴不算词族（より ← よりも、最初 ← 最初は）。"""
    cards = [
        _card("a", "より"),
        _card("b", "よりも"),
        _card("c", "最初"),
        _card("d", "最初は"),
    ]
    rows = lexicon_family.discover_family_suggestions(cards)["pairs"]
    assert rows == []


def test_real_containment_survives_noise_filter() -> None:
    cards = [
        _card("a", "我慢できない"),
        _card("b", "もう我慢できない"),
        _card("c", "耳元で"),
        _card("d", "耳元で囁く"),
    ]
    rows = lexicon_family.discover_family_suggestions(cards)["pairs"]
    keys = {(row["parent_id"], row["child_id"]) for row in rows}
    assert ("a", "b") in keys and ("c", "d") in keys
    # 2 字子串 containment 被降权（分数 < 1），不会因为巧合子串顶到最高分
    assert all(row["score"] <= 1.0 for row in rows)


def test_short_kana_and_auxiliary_tail_noise_filtered() -> None:
    """虚词/接续词短假名误配与纯助动词尾巴不再出现在建议中，高置信度同根派生仍命中。"""
    noise_cards = [
        _card("n1", "それじゃ"),
        _card("n2", "それとも"),
        _card("n3", "どうしたん"),
        _card("n4", "どういうこと"),
        _card("n5", "されて"),
        _card("n6", "犯されて"),
    ]
    noise_rows = lexicon_family.discover_family_suggestions(noise_cards)["pairs"]
    noise_pairs = {(row["parent_id"], row["child_id"]) for row in noise_rows}
    assert ("n1", "n2") not in noise_pairs
    assert ("n3", "n4") not in noise_pairs
    assert ("n5", "n6") not in noise_pairs

    good_cards = [
        _card("g1", "我慢できない"),
        _card("g2", "我慢できなくなる"),
        _card("g3", "頑張ります"),
        _card("g4", "頑張ってください！"),
    ]
    good_rows = lexicon_family.discover_family_suggestions(good_cards)["pairs"]
    good_pairs = {frozenset((row["parent_id"], row["child_id"])) for row in good_rows}
    assert frozenset(("g1", "g2")) in good_pairs
    assert frozenset(("g3", "g4")) in good_pairs


def test_family_tree_includes_notes_and_child_related() -> None:
    cards = [
        _card("p", "耳元で", romaji="mimimoto de"),
        _card("c", "耳元で囁く", romaji="mimimoto de sasayaku", parent_id="p"),
        _card("x", "囁く", romaji="sasayaku"),
    ]
    lexicon_family.link_related(cards, "p", "x", note="母词核心动词")
    lexicon_family.link_related(cards, "c", "x", note="搭配原形")
    tree = lexicon_family.family_tree(cards)
    root_p = next(r for r in tree["roots"] if r["id"] == "p")
    assert root_p["related"] == [
        {"id": "x", "term": "囁く", "romaji": "sasayaku", "note": "母词核心动词"}
    ]
    assert root_p["children"][0]["related"] == [
        {"id": "x", "term": "囁く", "romaji": "sasayaku", "note": "搭配原形"}
    ]


def test_apply_family_batch_all_actions_and_rollback_error() -> None:
    cards = [
        _card("p", "耳元で"),
        _card("c1", "耳元で囁く"),
        _card("c2", "耳元で息をする"),
        _card("c3", "耳元で話す"),
        _card("r1", "囁く"),
    ]
    res = lexicon_family.apply_family_batch(
        cards,
        [
            {"action": "parent", "child_id": "c1", "parent_id": "p"},
            {"action": "batch", "parent_id": "p", "child_ids": ["c2", "c3", "p"]},
            {"action": "related", "a_id": "c1", "b_id": "r1", "note": "语块→动词"},
            {"action": "related", "a_id": "c1", "b_id": "r1", "note": None},
            {"action": "unparent", "child_id": "c3"},
            {"action": "unrelate", "a_id": "c1", "b_id": "r1"},
        ],
    )
    assert res["applied"] == 6
    assert res["counts"] == {"parent": 1, "unparent": 1, "related": 2, "unrelate": 1, "batch": 1}
    assert cards[1].parent_id == "p"
    assert cards[2].parent_id == "p"
    assert cards[3].parent_id == ""
    assert cards[1].related_ids == []

    # 保留备注 vs 清空备注
    lexicon_family.apply_family_batch(
        cards,
        [
            {"action": "related", "a_id": "c1", "b_id": "r1", "note": "初稿"},
            {"action": "related", "a_id": "c1", "b_id": "r1"},
        ],
    )
    assert cards[1].relation_notes["r1"] == "初稿"
    lexicon_family.apply_family_batch(
        cards,
        [{"action": "related", "a_id": "c1", "b_id": "r1", "note": ""}],
    )
    assert "r1" not in cards[1].relation_notes

    # 任一条失败抛 FamilyError 且带 1-based 索引
    with pytest.raises(lexicon_family.FamilyError, match="第 2 条操作失败（parent）"):
        lexicon_family.apply_family_batch(
            cards,
            [
                {"action": "related", "a_id": "c1", "b_id": "r1", "note": "会被事务回滚"},
                {"action": "parent", "child_id": "p", "parent_id": "c1"},
            ],
        )
