"""个人词库全库体检纯函数（core/lexicon_audit.py）单测。"""

from __future__ import annotations

from core import lexicon, lexicon_audit, lexicon_ops


def _card(id: str, term: str, **extra) -> lexicon.Card:
    return lexicon.Card(id=id, term=term, **extra)


def test_audit_empty_store_is_healthy() -> None:
    report = lexicon_audit.audit_lexicon([])
    assert report["summary"]["total"] == 0
    assert report["summary"]["missing_meaning"] == 0
    assert report["integrity"]["healthy"] is True
    assert report["issues"]["near_form_count"] == 0
    assert report["issues"]["family_suggestion_count"] == 0


def test_audit_detects_content_issues_and_ignores_kanji_empty_reading() -> None:
    cards = [
        _card(
            "c1",
            "我慢",
            romaji="gaman",
            reading="",  # 汉字词条刻意留空 reading，绝不应报异常
            meaning="【名词】忍耐",
            examples=[{"jp": "我慢する", "zh": "忍耐", "source": "EP-01 00:01:02", "audio_clip": "lex_00000001_000001.ogg"}],
        ),
        _card(
            "c2",
            "まだ",
            romaji="",
            meaning="",
            examples=[{"jp": "まだだ", "zh": "还没", "audio": "lex_legacy_ignored.ogg"}],
            tags=[],
        ),
        _card("c3", "もう", romaji="mou", meaning="已经", examples=[], tags=["副词"]),
    ]
    report = lexicon_audit.audit_lexicon(cards)
    assert report["summary"]["missing_meaning"] == 1
    assert report["issues"]["missing_meaning_ids"] == ["c2"]
    assert report["summary"]["missing_romaji"] == 1
    assert report["issues"]["missing_romaji_ids"] == ["c2"]
    assert report["summary"]["missing_examples"] == 1
    assert report["issues"]["missing_examples_ids"] == ["c3"]
    # 仅 audio_clip 计入原声；旧键 audio 不再误认
    assert report["summary"]["missing_audio_clip"] == 2
    assert report["summary"]["bracket_tag_cards"] == 1
    assert report["issues"]["bracket_tag_ids"] == ["c1"]
    assert report["integrity"]["healthy"] is True

    # 与 migrate_bracket_tags 1:1 对齐
    changed = lexicon_ops.migrate_bracket_tags(cards)
    assert changed == ["c1"]
    after = lexicon_audit.audit_lexicon(cards)
    assert after["summary"]["bracket_tag_cards"] == 0


def test_audit_detects_integrity_issues_and_maxed_related() -> None:
    cards = [
        _card(
            "a",
            "A",
            romaji="a",
            meaning="a",
            parent_id="ghost_parent",
            related_ids=["b", "ghost_rel", "a"],
            relation_notes={"b": "note-a", "orphan": "lost"},
        ),
        _card(
            "b",
            "B",
            romaji="b",
            meaning="b",
            related_ids=["a"],
            relation_notes={"a": "note-b"},
        ),
        _card(
            "c",
            "C",
            romaji="c",
            meaning="c",
            related_ids=["a"],  # 单边指向 a，但 a 不含 c
        ),
    ]
    report = lexicon_audit.audit_lexicon(cards, near_form_limit=0, include_suggestions=False)
    integ = report["integrity"]
    assert integ["healthy"] is False
    assert integ["dangling_parent"] == [{"card_id": "a", "missing_parent_id": "ghost_parent"}]
    assert {"card_id": "a", "missing_id": "ghost_rel"} in integ["dangling_related"]
    assert {"card_id": "a", "missing_id": "a"} in integ["dangling_related"]
    assert integ["asymmetric_related"] == [{"from_id": "c", "to_id": "a"}]
    assert integ["orphan_relation_notes"] == [{"card_id": "a", "orphan_key": "orphan"}]
    assert integ["asymmetric_relation_notes"] == [{"a_id": "a", "b_id": "b"}]


def test_audit_flags_maxed_related_and_fast_mode_skips_o_n2() -> None:
    cards = [_card(f"c{i}", f"詞{i}", romaji=f"w{i}", meaning="m") for i in range(13)]
    cards[0].related_ids = [f"c{i}" for i in range(1, 13)]
    for i in range(1, 13):
        cards[i].related_ids = ["c0"]

    fast = lexicon_audit.audit_lexicon(
        cards,
        audio_stats={"clips": 2, "total_bytes": 1024, "referenced": 1, "orphans": 1},
        near_form_limit=0,
        include_suggestions=False,
    )
    assert fast["summary"]["maxed_related"] == 1
    assert fast["issues"]["maxed_related_ids"] == ["c0"]
    assert fast["issues"]["near_form_count"] == 0
    assert fast["issues"]["family_suggestion_count"] == 0
    assert fast["audio"]["orphans"] == 1
