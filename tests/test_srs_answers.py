"""Right/wrong answers (no grade buttons), scheduled by FSRS
(specs/features/fsrs/fsrs.md): right is Good, wrong is Again. Fuzzing is off
in tests (conftest), so intervals are exact."""
import sqlite3
from datetime import datetime, timedelta

import pytest

from app.models.db_models import ReviewCard
from app.services.srs_service import DEFAULT_EASE, apply_answer, make_scheduler
from tests import test_blundr_features as _features
from tests.conftest import client
from tests.test_blundr_features import _TEST_DB_PATH

_seed = _features.TestMixedKindQueue()._seed
NOW = datetime(2026, 1, 1, 12, 0)


def _new_card() -> ReviewCard:
    return ReviewCard(user_id=1, blunder_id=1, ease=DEFAULT_EASE, interval_days=0.0,
                      repetitions=0, lapses=0, due_at=NOW)


def _review_card(stability: float, difficulty: float, last: datetime) -> ReviewCard:
    """A card FSRS has already graduated to Review, last answered at `last`."""
    return ReviewCard(user_id=1, blunder_id=1, ease=DEFAULT_EASE, interval_days=10.0,
                      repetitions=2, lapses=0, due_at=last + timedelta(days=10),
                      last_reviewed_at=last, stability=stability, difficulty=difficulty,
                      fsrs_state=2, fsrs_step=None)


def test_new_card_right():
    card = _new_card()
    apply_answer(card, True, now=NOW)
    assert card.fsrs_state == 2
    assert card.stability is not None
    assert 1.0 <= card.interval_days <= 4.0
    assert abs((card.due_at - NOW).total_seconds() / 86400 - card.interval_days) <= 0.1
    assert card.repetitions == 1
    assert card.lapses == 0
    assert card.last_reviewed_at == NOW


def test_new_card_wrong():
    card = _new_card()
    apply_answer(card, False, now=NOW)
    assert card.due_at == NOW + timedelta(minutes=10)
    assert card.repetitions == 0
    assert card.lapses == 1
    assert card.interval_days == 0.0


def test_right_on_time_grows():
    card = _new_card()
    now = NOW
    intervals = []
    for _ in range(5):
        apply_answer(card, True, now=now)
        intervals.append(card.interval_days)
        now = card.due_at
    assert all(b > a for a, b in zip(intervals, intervals[1:], strict=False)), intervals
    assert intervals[-1] > 30


def test_lapse_keeps_some_memory():
    card = _review_card(40.0, 5.0, NOW - timedelta(days=40))
    apply_answer(card, False, now=NOW)
    assert card.due_at == NOW + timedelta(minutes=10)
    assert card.fsrs_state == 3
    apply_answer(card, True, now=NOW + timedelta(minutes=10))
    assert 1.0 < card.interval_days < 40


def test_overdue_right_counts_more():
    t0 = NOW
    early = _review_card(10.0, 5.0, t0)
    late = _review_card(10.0, 5.0, t0)
    apply_answer(early, True, now=t0 + timedelta(days=10))
    apply_answer(late, True, now=t0 + timedelta(days=30))
    assert late.interval_days > early.interval_days


def test_introduced_card_is_new():
    # A course card "introduced" without a review: last_reviewed_at set, no FSRS state
    fresh = _new_card()
    apply_answer(fresh, True, now=NOW)
    introduced = _new_card()
    introduced.last_reviewed_at = NOW - timedelta(days=3)
    apply_answer(introduced, True, now=NOW)
    assert introduced.interval_days == fresh.interval_days


def test_retention_changes_interval():
    low = _review_card(10.0, 5.0, NOW - timedelta(days=10))
    high = _review_card(10.0, 5.0, NOW - timedelta(days=10))
    apply_answer(low, True, now=NOW, scheduler=make_scheduler(0.8))
    apply_answer(high, True, now=NOW, scheduler=make_scheduler(0.95))
    assert low.interval_days > high.interval_days


def test_max_interval():
    card = _review_card(5000.0, 5.0, NOW - timedelta(days=365))
    card.due_at = NOW
    apply_answer(card, True, now=NOW)
    assert card.interval_days <= 365


def test_ease_untouched():
    card = _new_card()
    card.ease = 1.7
    apply_answer(card, True, now=NOW)
    apply_answer(card, False, now=NOW + timedelta(days=3))
    assert card.ease == pytest.approx(1.7)


def _grades(card_id: int) -> list[str]:
    con = sqlite3.connect(str(_TEST_DB_PATH))
    try:
        return [g for (g,) in con.execute(
            "SELECT grade FROM review_logs WHERE card_id = ? ORDER BY id", (card_id,))]
    finally:
        con.close()


def test_answer_endpoint_logs():
    h, ids = _seed("answer_logs", max_new=10)
    wrong_id, right_id = ids["A"][0], ids["X"][0]

    r = client.post(f"/api/reviews/{wrong_id}", headers=h, json={"correct": False})
    assert r.status_code == 200
    assert r.json()["repetitions"] == 0 and r.json()["lapses"] == 1
    assert _grades(wrong_id) == ["again"]

    r = client.post(f"/api/reviews/{right_id}", headers=h, json={"correct": True})
    assert r.status_code == 200
    assert r.json()["repetitions"] == 1
    assert _grades(right_id) == ["good"]


def test_old_grade_body_rejected():
    h, ids = _seed("answer_old_body", max_new=10)
    r = client.post(f"/api/reviews/{ids['A'][0]}", headers=h, json={"grade": "easy"})
    assert r.status_code == 422
    assert _grades(ids["A"][0]) == []
