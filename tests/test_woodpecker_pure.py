"""Phase 3 F3, task 2: Woodpecker's pure helpers (specs/features/03-tactics/woodpecker.md)."""
import json

import pytest

from app.services.woodpecker_service import (
    CycleStats,
    card_type_for,
    cycle_order,
    cycle_summary,
    has_trainee_step,
    is_done,
    set_name,
)


def test_cycle_order_is_a_permutation_and_stable():
    ids = [5, 3, 9, 1, 7]
    a = cycle_order(ids, 4, 1)
    assert a == cycle_order(list(reversed(ids)), 4, 1)
    assert sorted(a) == sorted(ids)


def test_cycle_order_differs_between_cycles():
    ids = list(range(1, 13))
    assert cycle_order(ids, 7, 1) != cycle_order(ids, 7, 2)


def test_cycle_summary():
    s = cycle_summary([(1, True, 4), (2, False, 20), (3, True, 6)])
    assert s.positions == 3
    assert s.correct == 2
    assert s.accuracy == pytest.approx(2 / 3)
    assert s.total_seconds == 30
    assert s.avg_seconds == 10
    assert s.slowest == [2, 3, 1]


def test_cycle_summary_empty():
    s = cycle_summary([])
    assert s == CycleStats(0, 0, 0.0, 0.0, 0.0, [])


def _stats(right: int, n: int, avg: float) -> CycleStats:
    return CycleStats(n, right, right / n, avg * n, avg, [])


def test_is_done_thresholds():
    assert is_done(_stats(11, 12, 8.0))
    assert not is_done(_stats(10, 12, 8.0))
    assert not is_done(_stats(12, 12, 10.0))
    assert not is_done(cycle_summary([]))
    assert is_done(_stats(10, 12, 8.0), accuracy=0.8)


def test_set_name():
    assert set_name("month", "2026-11", 50, 50) == "November 2026 · 50 positions"
    assert set_name("month", "2026-11", 50, 30) == "November 2026 · 30 positions"
    assert set_name("recent", None, 50, 50) == "50 most recent"
    assert set_name("recent", None, 50, 12) == "12 most recent"


def test_has_trainee_step():
    find = {"winner": "user", "plies": [
        {"uci": "b5c7", "san": "Nc7+", "accepted": ["b5c7"]},
        {"uci": "e8d8", "san": "Kd8", "accepted": None},
    ]}
    loser_only = {"winner": "user", "plies": [{"uci": "e8d8", "san": "Kd8", "accepted": None}]}
    assert has_trainee_step(json.dumps(find))
    assert not has_trainee_step(json.dumps(loser_only))
    assert not has_trainee_step("{")
    assert not has_trainee_step(json.dumps({"winner": "user", "plies": []}))


def test_card_type_for():
    assert card_type_for("missed") == "find"
    assert card_type_for("allowed") == "spot"
    with pytest.raises(ValueError):
        card_type_for("found")
