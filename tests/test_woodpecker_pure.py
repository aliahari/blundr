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
    respace,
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


# --- Respacing (specs/features/03-tactics/tactics-polish.md, S3) -------------------

def _moments(n: int, close_pairs: int) -> dict[int, tuple[int, int, int]]:
    """n items; the first `close_pairs` pairs are one game moment each (a find and a spot
    of one tactic, or two tactics of one game 1 ply apart), the rest from other games."""
    m = {}
    for i in range(1, n + 1):
        pair = (i - 1) // 2
        if pair < close_pairs:
            m[i] = (100 + pair, pair, 20) if i % 2 else (200 + pair, pair, 21)
        else:
            m[i] = (300 + i, 1000 + i, 20)
    m[2] = (100, 0, 20)  # the first pair: the same tactic (find and spot)
    return m


def _close_neighbours(order, moments):
    a = [moments[i] for i in order]
    return [(x, y) for x, y in zip(a, a[1:], strict=False)
            if x[0] == y[0] or (x[1] == y[1] and abs(x[2] - y[2]) <= 2)]


def test_cycle_order_never_puts_a_game_moment_next_to_itself():
    for n in (4, 6, 12, 25):
        moments = _moments(n, 2)
        for set_id in range(1, 15):
            for cycle in range(1, 6):
                order = cycle_order(list(moments), set_id, cycle, moments)
                assert sorted(order) == sorted(moments)
                assert _close_neighbours(order, moments) == [], (n, set_id, cycle, order)


def test_respace_with_only_close_items_keeps_every_item():
    moments = {i: (1, 5, 20 + i % 2) for i in range(1, 7)}  # all one moment
    for cycle in range(1, 6):
        order = cycle_order(list(moments), 3, cycle, moments)
        assert sorted(order) == list(range(1, 7))


def test_respace_is_deterministic_and_leaves_a_spaced_order_alone():
    moments = _moments(12, 3)
    assert cycle_order(list(moments), 9, 2, moments) == cycle_order(
        list(reversed(list(moments))), 9, 2, dict(moments))
    spaced = [1, 3, 2, 4]  # 1-2 and 3-4 are close pairs, already apart
    assert respace(spaced, _moments(4, 2)) == spaced


def test_respace_moves_a_close_pair_at_the_end_back():
    moments = _moments(4, 1)  # 1, 2 close; 3, 4 elsewhere
    order = respace([3, 4, 1, 2], moments)
    assert sorted(order) == [1, 2, 3, 4]
    assert _close_neighbours(order, moments) == []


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
