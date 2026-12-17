"""自适应 SRS（core/lexicon_srs.py）。"""

from __future__ import annotations

from core import lexicon_srs


def _card(**extra):
    return {"id": "c1", "term": "まだ", "mastery": 0, **extra}


def test_grade_one_resets_and_flows_back_now() -> None:
    now = 1_700_000_000.0
    state = lexicon_srs.grade_card(_card(mastery=3, stability_days=7), 1, now=now)
    assert state["mastery"] == 0
    assert 0 < state["stability_days"] < 7.0
    assert state["lapses"] == 1
    assert state["next_review_at"] == now
    assert state["srs_version"] == 2
    assert lexicon_srs.preview_intervals(_card(), now=now)[1] == "本轮重测"


def test_grade_two_does_not_downgrade_mastery_one() -> None:
    state = lexicon_srs.grade_card(_card(mastery=1, stability_days=1.0), 2, now=0)
    assert state["mastery"] == 1
    assert state["stability_days"] >= 1.0


def test_grade_three_and_four_increase() -> None:
    now = 1_700_000_000.0
    two = lexicon_srs.grade_card(_card(mastery=0, stability_days=0), 2, now=now)
    three = lexicon_srs.grade_card(_card(mastery=0, stability_days=0), 3, now=now)
    four = lexicon_srs.grade_card(_card(mastery=0, stability_days=0), 4, now=now)
    assert three["mastery"] == 1
    assert four["mastery"] == 3
    assert four["stability_days"] > three["stability_days"] > two["stability_days"] > 0
    assert four["next_review_at"] > three["next_review_at"] >= two["next_review_at"] > now


def test_migrate_legacy_card_linear_difficulty_mapping() -> None:
    low = lexicon_srs.migrate_legacy_card(_card(difficulty=0.0))
    mid = lexicon_srs.migrate_legacy_card(_card(difficulty=0.3))
    high = lexicon_srs.migrate_legacy_card(_card(difficulty=1.0))
    assert low["difficulty"] == 1.0
    assert mid["difficulty"] == 3.7
    assert high["difficulty"] == 10.0
    assert mid["srs_version"] == 2
    # 已迁移卡片不二次缩放
    again = lexicon_srs.migrate_legacy_card(mid)
    assert again["difficulty"] == 3.7


def test_fsrs_exact_values_match_ts_fsrs() -> None:
    now = 1_700_000_000.0
    three = lexicon_srs.grade_card(_card(mastery=0, stability_days=0), 3, now=now)
    four = lexicon_srs.grade_card(_card(mastery=0, stability_days=0), 4, now=now)
    assert three["stability_days"] == 2.3065
    assert three["difficulty"] == 2.1181
    assert four["stability_days"] == 8.2956
    assert four["difficulty"] == 1.0
    migrated = lexicon_srs.grade_card(
        _card(mastery=2, stability_days=3.0, difficulty=0.3, last_review_at=now - 3 * 86400, review_count=1),
        3,
        now=now,
    )
    assert migrated["stability_days"] == 12.8255
    assert migrated["difficulty"] == 3.6915


def test_old_card_maps_mastery_to_stability() -> None:
    state = lexicon_srs.ensure_srs(_card(mastery=2))
    assert state["stability_days"] == 3.0


def test_due_queue_excludes_future_cards() -> None:
    now = 10_000.0
    cards = [
        lexicon_srs_placeholder(id="due", next_review_at=now - 10),
        lexicon_srs_placeholder(id="future", next_review_at=now + 100),
        lexicon_srs_placeholder(id="new", next_review_at=0),
    ]
    ids = lexicon_srs.build_due_queue(cards, scope="due", now=now)
    assert "future" not in ids
    assert set(ids) == {"due", "new"}


def lexicon_srs_placeholder(**extra):
    class C:
        pass
    c = C()
    c.id = extra.get("id")
    c.term = "x"
    c.mastery = 0
    c.encounters = 1
    c.lapses = 0
    c.review_count = 0
    c.last_review_at = 0.0
    c.created_at = 0.0
    c.next_review_at = extra.get("next_review_at", 0)
    c.examples = []
    c.tags = []
    c.parent_id = ""
    return c


def test_apply_review_and_restore() -> None:
    cards = [lexicon_srs_placeholder(id="c1")]
    result = lexicon_srs.apply_review(cards, "c1", 3, now=100.0)
    assert result["card"].mastery == 1
    lexicon_srs.restore_state(result["card"], result["previous_state"])
    assert result["card"].mastery == 0
    assert result["card"].review_count == 0
