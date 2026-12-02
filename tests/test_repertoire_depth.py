"""
How often the user leaves their repertoire, per week
(specs/features/02-openings/progress-measure.md).

Each game is classified by left_repertoire() on top of follow_repertoire(),
the weekly figures come from a pure function, and the endpoint replays
games against the current repertoire on every request.
"""
import sqlite3
from datetime import date, datetime, timedelta

import chess

from app.services.progress_service import RepertoireGame, left_by_week, left_repertoire
from app.services.repertoire_service import follow_repertoire
from tests.conftest import client
from tests.helpers import set_line
from tests.test_blundr_features import _TEST_DB_PATH
from tests.test_deviations import BLACK, WHITE, _key, _positions
from tests.test_repertoire_api import RUY, _user_with_games

START = chess.Board().epd()
MON_A = date(2026, 11, 2)  # a Monday
MON_B = MON_A + timedelta(days=7)


def _game(day, counted, left):
    return RepertoireGame(played_at=datetime(day.year, day.month, day.day, 18),
                          counted=counted, left=left)


def _played_today(h):
    """Move all the user's games to today, so they fall in this week."""
    uid = client.get("/api/auth/me", headers=h).json()["id"]
    today = datetime.utcnow().strftime("%Y-%m-%d 12:00:00")
    con = sqlite3.connect(str(_TEST_DB_PATH))
    try:
        con.execute("UPDATE analyzed_games SET played_at = ? WHERE user_id = ?", (today, uid))
        con.commit()
    finally:
        con.close()


def _depth(h, weeks=2):
    resp = client.get(f"/api/stats/repertoire-depth?weeks={weeks}", headers=h)
    assert resp.status_code == 200, resp.text
    return resp.json()


class TestPliesFollowed:

    def test_left_by_the_user(self):
        dev, plies = follow_repertoire(_positions(["e4", "e5", "Bc4", "Nc6"]), "white", WHITE)
        assert (dev.ply, plies) == (3, 2)

    def test_left_by_the_opponent(self):
        dev, plies = follow_repertoire(_positions(["e4", "c5", "Nf3"]), "white", WHITE)
        assert (dev.ply, plies) == (2, 1)

    def test_never_left_counts_up_to_where_the_repertoire_ends(self):
        # The repertoire ends after 2.Nf3 (ply 3): the game followed it for 3 plies.
        assert follow_repertoire(_positions(["e4", "e5", "Nf3", "Nc6", "Bb5"]), "white", WHITE) == (None, 3)
        # Black: 1.e4 c5 2.Nf3 d6, then the repertoire has no more.
        assert follow_repertoire(_positions(["e4", "c5", "Nf3", "d6", "d4"]), "black", BLACK) == (None, 4)

    def test_a_game_that_ends_inside_the_repertoire(self):
        assert follow_repertoire(_positions(["e4", "e5"]), "white", WHITE) == (None, 2)
        assert follow_repertoire([], "white", WHITE) == (None, 0)


class TestLeftRepertoire:

    def test_user_deviation_counts_and_left(self):
        assert left_repertoire(_positions(["e4", "e5", "Bc4"]), "white", WHITE) == (True, True)

    def test_followed_then_out_of_book_counts_not_left(self):
        # The repertoire ends at 2.Nf3; 3.Bb5 is past the prepared part.
        positions = _positions(["e4", "e5", "Nf3", "Nc6", "Bb5"])
        assert left_repertoire(positions, "white", WHITE) == (True, False)

    def test_opponent_exit_after_prepared_move_counts(self):
        assert left_repertoire(_positions(["e4", "c5"]), "white", WHITE) == (True, False)

    def test_opponent_exit_before_prepared_not_counted(self):
        # Black prepared only against 1.e4; the opponent opened 1.d4.
        assert left_repertoire(_positions(["d4"]), "black", {_key("e4"): "e7e5"}) == (False, False)
        assert left_repertoire(_positions(["d4", "d5"]), "black", BLACK) == (False, False)

    def test_illegal_move_stops_cleanly(self):
        positions = _positions(["e4"]) + [{"san": "??", "uci": "e2e4", "eval_cp": None, "best_uci": None}]
        assert left_repertoire(positions, "white", WHITE) == (True, False)
        assert left_repertoire([{"uci": "garbage"}], "white", WHITE) == (False, False)

    def test_black_user_deviation(self):
        assert left_repertoire(_positions(["e4", "e5"]), "black", BLACK) == (True, True)

    def test_no_repertoire(self):
        assert left_repertoire(_positions(["e4", "e5"]), "white", {}) == (False, False)


class TestLeftByWeek:

    def test_left_by_week(self):
        games = [
            _game(MON_A, counted=True, left=True),
            _game(MON_A + timedelta(days=6), counted=True, left=False),  # Sunday, same week
            _game(MON_A + timedelta(days=2), counted=False, left=False),
            _game(MON_B + timedelta(days=1), counted=True, left=True),
        ]
        out = left_by_week(games, first_week=MON_A, weeks=3)
        assert out == [
            {"week": "2026-11-02", "games": 2, "left": 1, "left_pct": 50.0},
            {"week": "2026-11-09", "games": 1, "left": 1, "left_pct": 100.0},
            {"week": "2026-11-16", "games": 0, "left": 0, "left_pct": None},
        ]

    def test_week_without_counted_games_is_gap(self):
        games = [_game(MON_A, counted=False, left=False)] * 3
        out = left_by_week(games, first_week=MON_A, weeks=1)
        assert out == [{"week": "2026-11-02", "games": 0, "left": 0, "left_pct": None}]

    def test_games_outside_the_window_are_ignored(self):
        games = [_game(MON_A - timedelta(days=1), counted=True, left=True)]
        out = left_by_week(games, first_week=MON_A, weeks=1)
        assert out == [{"week": "2026-11-02", "games": 0, "left": 0, "left_pct": None}]


class TestDepthEndpoint:

    def test_endpoint_follows_current_repertoire(self):
        h = _user_with_games("lr_current", [(["e4", "e5", "Bc4", "Nc6"], "white", "1-0")])
        _played_today(h)
        assert _depth(h)[-1]["games"] == 0  # no repertoire yet

        set_line(h, "white", ["e4", "e5", "Nf3"])
        week = _depth(h)[-1]
        assert (week["games"], week["left"], week["left_pct"]) == (1, 1, 100.0)

        set_line(h, "white", ["e4", "e5", "Bc4"])  # the move played becomes the repertoire's
        week = _depth(h)[-1]
        assert (week["games"], week["left"], week["left_pct"]) == (1, 0, 0.0)

    def test_opponent_exits_are_not_shown(self):
        h = _user_with_games("lr_mixed", [(RUY, "white", "1-0")] * 2 + [
            (["e4", "c5", "Nf3"], "white", "1-0"),  # the opponent leaves after 1.e4: counted, not left
            (["d4", "d5"], "white", "1-0"),          # the user leaves on move 1
        ])
        _played_today(h)
        set_line(h, "white", RUY)
        week = _depth(h)[-1]
        assert (week["games"], week["left"], week["left_pct"]) == (4, 1, 25.0)
        assert set(week) == {"week", "games", "left", "left_pct"}

    def test_endpoint_skips_colour_without_repertoire(self):
        h = _user_with_games("lr_colour", [(["e4", "e5", "Nf3"], "black", "0-1")] * 3)
        _played_today(h)
        set_line(h, "white", ["e4", "e5", "Nf3"])
        assert [p["games"] for p in _depth(h)] == [0, 0]

    def test_endpoint_requires_auth(self):
        assert client.get("/api/stats/repertoire-depth").status_code == 401


def test_left_repertoire_course_only():
    # A builder line is hidden: games leaving it aren't counted
    from tests.test_repertoire_api import _hidden_line
    h = _user_with_games("lr_course_only", [(["d4", "d5", "Nf3"], "white", "1-0")])
    _played_today(h)
    _hidden_line(h, "white", ["d4", "d5", "c4"])
    assert _depth(h)[-1]["games"] == 0
    set_line(h, "white", ["d4", "d5", "c4"])
    week = _depth(h)[-1]
    assert (week["games"], week["left"]) == (1, 1)
