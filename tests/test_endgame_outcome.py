"""Expected results, ending types and the mistake rule (specs/features/04-endgames/design.md D1, D3, D6)."""

import chess
import pytest

from app.services.endgame_outcome import (
    CLOCK_ENDINGS,
    ENDING_LABELS,
    RANK,
    ending_type,
    expected_from_cp,
    expected_from_tb,
    find_mistake,
    flip_tb,
    user_result,
)


@pytest.mark.parametrize(
    "cp,expected",
    [
        (300, "win"),
        (299, None),
        (100, "draw"),
        (-100, "draw"),
        (-101, None),
        (-300, "loss"),
        (10000, "win"),
        (-10000, "loss"),
    ],
)
def test_expected_from_cp(cp, expected):
    assert expected_from_cp(cp) == expected


@pytest.mark.parametrize(
    "category,expected",
    [
        ("win", "win"),
        ("syzygy-win", "win"),
        ("syzygy-loss", "loss"),
        ("cursed-win", "draw"),
        ("draw", "draw"),
        ("blessed-loss", "draw"),
        ("loss", "loss"),
        ("maybe-win", None),
        ("maybe-loss", None),
        ("unknown", "engine"),
    ],
)
def test_expected_from_tb(category, expected):
    assert expected_from_tb(category) == expected


def test_flip_tb():
    assert flip_tb("cursed-win") == "blessed-loss"
    assert flip_tb("blessed-loss") == "cursed-win"
    assert flip_tb("win") == "loss"
    assert flip_tb("loss") == "win"
    assert flip_tb("maybe-win") == "maybe-loss"
    assert flip_tb("maybe-loss") == "maybe-win"
    assert flip_tb("syzygy-win") == "syzygy-loss"
    assert flip_tb("syzygy-loss") == "syzygy-win"
    assert flip_tb("draw") == "draw"
    assert flip_tb("unknown") == "unknown"


def test_rank_order():
    assert RANK["loss"] < RANK["draw"] < RANK["win"]


def test_user_result():
    assert user_result("1-0", "black") == "loss"
    assert user_result("1-0", "white") == "win"
    assert user_result("0-1", "black") == "win"
    assert user_result("1/2-1/2", "white") == "draw"


def test_clock_endings():
    assert CLOCK_ENDINGS == frozenset({"outoftime", "timeout"})


@pytest.mark.parametrize(
    "fen,expected",
    [
        ("8/8/4k3/8/3P4/8/4K3/8 w - - 0 1", "pawn"),
        ("8/8/4k3/r7/3P4/8/4K2R/8 w - - 0 1", "rook"),
        ("8/8/4kn2/8/3P4/8/4KB2/8 w - - 0 1", "minor"),
        ("8/8/4kq2/8/8/8/4KQ2/8 w - - 0 1", "queen"),
        ("8/8/4kr2/8/8/8/4KQ2/8 w - - 0 1", "other"),
        ("8/8/4kr2/8/8/8/4KRB1/8 w - - 0 1", "rook_minor"),
    ],
)
def test_ending_type(fen, expected):
    assert ending_type(chess.Board(fen)) == expected


def test_ending_labels():
    assert ENDING_LABELS == {
        "pawn": "King and pawn",
        "rook": "Rook",
        "minor": "Minor piece",
        "queen": "Queen",
        "rook_minor": "Rook and minor",
        "other": "Mixed",
    }


def _steps(user_moves):
    """User moves as (before, after), with an opponent ply between each carrying the result."""
    steps = []
    ply = 0
    for i, (before, after) in enumerate(user_moves):
        if i:
            prev_after = user_moves[i - 1][1]
            steps.append((ply, False, prev_after, before))
            ply += 1
        steps.append((ply, True, before, after))
        ply += 1
    return steps


def _user_index(steps, n):
    """Index into steps of the n-th (0-based) user move."""
    return [i for i, s in enumerate(steps) if s[1]][n]


def test_mistake_win_to_draw():
    steps = _steps([("win", "win"), ("win", "draw")])
    assert find_mistake(steps) == (_user_index(steps, 1), "win")


def test_mistake_slide_is_first_step():
    steps = _steps([("win", None), (None, "draw")])
    assert find_mistake(steps) == (_user_index(steps, 0), "win")


def test_mistake_recovery_then_loss():
    steps = _steps([("win", None), (None, "win"), ("win", "draw")])
    assert find_mistake(steps) == (_user_index(steps, 2), "win")


def test_mistake_never_settles_lower():
    steps = _steps([("win", None), (None, None)])
    assert find_mistake(steps) is None


def test_mistake_draw_target():
    steps = _steps([("draw", "loss")])
    assert find_mistake(steps) == (_user_index(steps, 0), "draw")
    steps = _steps([(None, None), (None, "draw"), ("draw", "loss")])
    assert find_mistake(steps) == (_user_index(steps, 2), "draw")


def test_mistake_best_result_reached_later():
    steps = _steps([("draw", "draw"), ("draw", "win"), ("win", "draw")])
    assert find_mistake(steps) == (_user_index(steps, 2), "win")


def test_mistake_none_when_kept():
    steps = _steps([("win", "win"), ("win", "win")])
    assert find_mistake(steps) is None
    assert find_mistake([]) is None


def test_mistake_target_is_best_over_window():
    # The opponent's blunder turns a lost position won; the user later lets the win go.
    steps = [(0, True, "draw", "loss"), (1, False, "loss", "win"), (2, True, "win", "draw")]
    assert find_mistake(steps) == (2, "win")


def test_mistake_not_blamed_for_opponent_drop():
    # The result drops on the opponent's ply: the user's next move isn't the mistake.
    steps = [(0, True, "win", "win"), (1, False, "win", "draw"), (2, True, "draw", "draw")]
    assert find_mistake(steps) is None


def test_mistake_carried_before_through_gap():
    steps = [(0, True, "win", "win"), (1, False, "win", None), (2, True, None, "loss")]
    assert find_mistake(steps) == (2, "win")
