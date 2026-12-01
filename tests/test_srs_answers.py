"""Right/wrong answers (no grade buttons): a right answer is SM-2 "good" with
the ease unchanged; a wrong one starts the card over, ease included."""
import sqlite3
from datetime import datetime, timedelta

import pytest

from app.models.db_models import ReviewCard
from app.services.srs_service import DEFAULT_EASE, apply_answer
from tests import test_blundr_features as _features
from tests.conftest import client
from tests.test_blundr_features import _TEST_DB_PATH

_seed = _features.TestMixedKindQueue()._seed
NOW = datetime(2026, 1, 1, 12, 0)


def _new_card() -> ReviewCard:
    return ReviewCard(user_id=1, blunder_id=1, ease=DEFAULT_EASE, interval_days=0.0,
                      repetitions=0, lapses=0, due_at=NOW)


def test_correct_ladder():
    card = _new_card()
    intervals = []
    for _ in range(4):
        apply_answer(card, True, now=NOW)
        intervals.append(card.interval_days)
    assert intervals == [1.0, 6.0, 15.0, 37.5]
    assert card.ease == pytest.approx(2.5)
    assert card.repetitions == 4
    assert card.due_at == NOW + timedelta(days=37.5)
    assert card.last_reviewed_at == NOW


def test_wrong_resets():
    card = ReviewCard(user_id=1, blunder_id=1, ease=2.18, interval_days=15.0,
                      repetitions=3, lapses=1, due_at=NOW)
    apply_answer(card, False, now=NOW)
    assert card.repetitions == 0
    assert card.interval_days == 0.0
    assert card.ease == pytest.approx(2.5)
    assert card.lapses == 2
    assert card.due_at == NOW + timedelta(minutes=10)
    assert card.last_reviewed_at == NOW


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
