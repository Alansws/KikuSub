"""自适应 SRS（core/lexicon_srs.py）。"""

from __future__ import annotations

from core import lexicon_srs


def _card(**extra):
    return {"id": "c1", "term": "まだ", "mastery": 0, **extra}


def test_grade_one_resets_and_flows_back_now() -> None:
    now = 1_700_000_000.0
    state = lexicon_srs.grade_card(_card(mastery=3, stability_days=7), 1, now=now)
    assert state["mastery"] == 0
    assert state["stability_days"] == 0.0
    assert state["lapses"] == 1
    assert state["next_review_at"] == now
    assert lexicon_srs.preview_intervals(_card(), now=now)[1] == "本轮重测"


def test_grade_two_does_not_downgrade_mastery_one() -> None:
    state = lexicon_srs.grade_card(_card(mastery=1, stability_days=1.0), 2, now=0)
    assert state["mastery"] == 1
    assert state["stability_days"] >= 1.0


def test_grade_three_and_four_increase() -> None:
    now = 1_700_000_000.0
    three = lexicon_srs.grade_card(_card(mastery=0, stability_days=0), 3, now=now)
    four = lexicon_srs.grade_card(_card(mastery=0, stability_days=0), 4, now=now)
    assert three["mastery"] == 1
    assert four["mastery"] == 1
    assert four["next_review_at"] > three["next_review_at"] > now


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
