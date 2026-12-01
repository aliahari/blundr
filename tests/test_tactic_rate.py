"""
Tactical mistakes per 100 of the user's moves, per week (app-structure W2,
navigation-home.md), and the overview/timeline fields that replaced blunders.

The counting is tested as a pure function on hand-made games; endpoint tests
check the wiring (auth, filters, skipping games without move data, which
outcomes count).
"""
import json
import pathlib
import sqlite3
from datetime import UTC, date, datetime, timedelta

import chess
import pytest

from app.services import progress_service
from app.services.progress_service import GameMoves, rate_by_week
from tests.conftest import client
from tests.helpers import insert_tactic, make_user

_TEST_DB_PATH = pathlib.Path(__file__).parent / "test_blundr.db"

# 12 plies of a normal opening: white plays the odd plies, black the even.
SANS = ["e4", "e5", "Nf3", "Nc6", "Bb5", "a6", "Ba4", "Nf6", "O-O", "Be7", "Re1", "b5"]


def _positions(sans=SANS):
    board = chess.Board()
    out = []
    for san in sans:
        move = board.parse_san(san)
        out.append({"san": san, "uci": move.uci(), "eval_cp": 0, "best_uci": None})
        board.push(move)
    return out


MON_A = date(2026, 11, 2)  # a Monday
MON_B = MON_A + timedelta(days=7)


def _game(day, color="white", plies=(), sans=SANS):
    return GameMoves(
        played_at=datetime(day.year, day.month, day.day, 18, 0),
        user_color=color,
        positions=_positions(sans),
        plies=set(plies),
    )


class TestRateByWeek:

    def test_counts_per_week_both_colors(self):
        games = [
            _game(MON_A, "white", plies=[3]),              # 6 user moves, 1 mistake
            _game(MON_A + timedelta(days=6), "black", plies=[4, 10]),  # Sunday, same week
            _game(MON_B + timedelta(days=2), "white"),        # next week, clean
        ]
        out = rate_by_week(games, first_week=MON_A, weeks=3, phase=None)

        assert [p["week"] for p in out] == ["2026-11-02", "2026-11-09", "2026-11-16"]
        assert out[0] == {"week": "2026-11-02", "games": 2, "user_moves": 12, "tactics": 3,
                          "rate": 25.0}
        assert out[1] == {"week": "2026-11-09", "games": 1, "user_moves": 6, "tactics": 0,
                          "rate": 0.0}
        # A week with no games: zeros and no rate, so the chart leaves a gap.
        assert out[2] == {"week": "2026-11-16", "games": 0, "user_moves": 0, "tactics": 0,
                          "rate": None}

    def test_games_outside_the_window_are_ignored(self):
        games = [_game(MON_A - timedelta(days=1)), _game(MON_A + timedelta(days=14))]
        out = rate_by_week(games, first_week=MON_A, weeks=2, phase=None)
        assert [p["games"] for p in out] == [0, 0]

    def test_phase_filter_counts_only_moves_from_that_phase(self, monkeypatch):
        # Fake phases (game_phase has its own tests), keyed by the ply count
        # of the position a move is played from: 0-3 "opening", 4-7
        # "middlegame", 8+ "endgame".
        def fake_phase(board, ply):
            return "opening" if ply < 4 else "middlegame" if ply < 8 else "endgame"
        monkeypatch.setattr(progress_service, "game_phase", fake_phase)

        games = [_game(MON_A, "white", plies=[1, 5, 7, 11])]

        def week(phase):
            (point,) = rate_by_week(games, first_week=MON_A, weeks=1, phase=phase)
            return point["user_moves"], point["tactics"], point["games"]

        # White moves on plies 1,3 (opening), 5,7 (middlegame), 9,11 (endgame).
        assert week("opening") == (2, 1, 1)
        assert week("middlegame") == (2, 2, 1)
        assert week("endgame") == (2, 1, 1)
        assert week(None) == (6, 4, 1)

    def test_ply_beyond_the_stored_moves_is_not_counted(self):
        games = [_game(MON_A, "white", plies=[3, 41])]  # 41 isn't in positions
        (point,) = rate_by_week(games, first_week=MON_A, weeks=1, phase=None)
        assert point["tactics"] == 1


# --- Endpoints ---

def _now() -> datetime:
    # Played now (UTC), so it always lands in the current week, even on a Monday.
    return datetime.now(UTC).replace(tzinfo=None)


def _add_game(cur, uid, gid, *, sans=SANS, speed="blitz", with_moves=True, played=None):
    played = played or _now()
    positions = _positions(sans) if with_moves else None
    cur.execute(
        "INSERT INTO analyzed_games (user_id, lichess_game_id, lichess_username,"
        " user_color, white_name, black_name, result, played_at, analyzed_at,"
        " positions, user_moves, speed, initial_eval_cp)"
        " VALUES (?, ?, 'someone', 'white', 'W', 'B', '1-0', ?, ?, ?, ?, ?, 0)",
        (uid, gid, played.isoformat(sep=" "), played.isoformat(sep=" "),
         json.dumps(positions) if positions is not None else None,
         (len(sans) + 1) // 2 if with_moves else None, speed),
    )
    return cur.lastrowid


def _user(name):
    h = make_user(name)
    uid = client.get("/api/auth/me", headers=h).json()["id"]
    return h, uid


# 80 plies, so White (the user) has 40 moves: the knights shuffle out and back.
SHUFFLE = ["Nf3", "Nf6", "Ng1", "Ng8"] * 20


def test_tactic_rate_counts_missed_and_allowed():
    h, uid = _user("tacrate_counts")
    con = sqlite3.connect(str(_TEST_DB_PATH))
    cur = con.cursor()
    game = _add_game(cur, uid, "tacrate_40", sans=SHUFFLE)
    insert_tactic(cur, uid, game, 5, outcome="missed")
    insert_tactic(cur, uid, game, 9, outcome="allowed")
    insert_tactic(cur, uid, game, 13, outcome="found")  # the user played it: not a mistake
    con.commit()
    con.close()

    this_week = client.get("/api/stats/tactic-rate?weeks=4", headers=h).json()[-1]
    assert (this_week["games"], this_week["user_moves"]) == (1, 40)
    assert this_week["tactics"] == 2
    assert this_week["rate"] == 5.0


def test_same_ply_counts_once():
    h, uid = _user("tacrate_sameply")
    con = sqlite3.connect(str(_TEST_DB_PATH))
    cur = con.cursor()
    game = _add_game(cur, uid, "tacrate_same")
    insert_tactic(cur, uid, game, 3, outcome="missed")
    insert_tactic(cur, uid, game, 3, outcome="allowed")
    con.commit()
    con.close()

    this_week = client.get("/api/stats/tactic-rate?weeks=1", headers=h).json()[-1]
    assert this_week["tactics"] == 1


def test_tactic_rate_filters_and_skips_games_without_move_data():
    h, uid = _user("tacrate_filters")
    con = sqlite3.connect(str(_TEST_DB_PATH))
    cur = con.cursor()
    blitz = _add_game(cur, uid, "tacrate_blitz", speed="blitz")
    insert_tactic(cur, uid, blitz, 3, outcome="missed")
    _add_game(cur, uid, "tacrate_rapid", speed="rapid")
    old = _add_game(cur, uid, "tacrate_old", with_moves=False)  # no move data: skipped
    for ply in (1, 3, 5):
        insert_tactic(cur, uid, old, ply, outcome="missed")
    con.commit()
    con.close()

    out = client.get("/api/stats/tactic-rate?weeks=4", headers=h).json()
    assert len(out) == 4
    this_week = out[-1]
    assert (this_week["games"], this_week["user_moves"], this_week["tactics"]) == (2, 12, 1)

    blitz_pt = client.get("/api/stats/tactic-rate?weeks=4&speed=blitz", headers=h).json()[-1]
    assert (blitz_pt["games"], blitz_pt["tactics"], blitz_pt["rate"]) == (1, 1, pytest.approx(16.67))

    # A 12-ply game is all opening under the real game_phase.
    opening = client.get("/api/stats/tactic-rate?weeks=4&phase=opening", headers=h).json()[-1]
    endgame = client.get("/api/stats/tactic-rate?weeks=4&phase=endgame", headers=h).json()[-1]
    assert opening["user_moves"] == 12
    assert (endgame["user_moves"], endgame["rate"]) == (0, None)

    assert client.get("/api/stats/tactic-rate?phase=lunch", headers=h).status_code == 422


def test_overview_tactic_fields():
    h, uid = _user("tacrate_overview")
    con = sqlite3.connect(str(_TEST_DB_PATH))
    cur = con.cursor()
    game = _add_game(cur, uid, "tacrate_ov")
    insert_tactic(cur, uid, game, 1, outcome="missed")
    insert_tactic(cur, uid, game, 3, outcome="missed")
    allowed = insert_tactic(cur, uid, game, 5, outcome="allowed")
    insert_tactic(cur, uid, game, 7, outcome="found")
    # The allowed tactic's cards all have 3 right answers in a row: mastered.
    for card_type in ("spot", "avoid"):
        cur.execute(
            "INSERT INTO review_cards (user_id, kind, tactic_id, card_type, step, ease,"
            " interval_days, repetitions, lapses, due_at, last_reviewed_at)"
            " VALUES (?, 'tactic', ?, ?, 0, 2.5, 15, 3, 0, '2099-01-01', '2026-01-01')",
            (uid, allowed, card_type),
        )
    con.commit()
    con.close()

    body = client.get("/api/stats/overview", headers=h).json()
    assert body["games_analyzed"] == 1
    assert body["tactics_missed"] == 2
    assert body["tactics_allowed"] == 1
    assert body["tactics_mastered"] == 1
    assert "total_blunders" not in body and "blunders_mastered" not in body


def test_timeline_tactics():
    h, uid = _user("tacrate_timeline")
    con = sqlite3.connect(str(_TEST_DB_PATH))
    cur = con.cursor()
    today = _now()
    yesterday = today - timedelta(days=1)
    g1 = _add_game(cur, uid, "tacrate_tl1", played=today)
    insert_tactic(cur, uid, g1, 1, outcome="missed")
    insert_tactic(cur, uid, g1, 1, outcome="allowed")  # same ply: one mistake
    insert_tactic(cur, uid, g1, 3, outcome="allowed")
    insert_tactic(cur, uid, g1, 5, outcome="found")
    g2 = _add_game(cur, uid, "tacrate_tl2", played=yesterday)
    insert_tactic(cur, uid, g2, 3, outcome="missed")
    con.commit()
    con.close()

    body = client.get("/api/stats/timeline?days=7", headers=h).json()
    by_day = {p["date"]: p for p in body}
    assert by_day[today.date().isoformat()]["tactics"] == 2
    assert by_day[yesterday.date().isoformat()]["tactics"] == 1
    assert all("blunders" not in p for p in body)


def test_blunder_rate_gone():
    h, _ = _user("tacrate_gone")
    assert client.get("/api/stats/blunder-rate", headers=h).status_code == 404
