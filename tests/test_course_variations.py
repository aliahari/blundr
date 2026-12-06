"""Per-variation stats of a course (specs/features/02-openings/course-variations.md)."""
import json
import sqlite3
from datetime import datetime

import chess

from app.services.course_variations import (
    GameResult,
    build_lines,
    replay,
    variation_stats,
)
from tests.conftest import _TEST_DB, client
from tests.helpers import key_after, make_user, set_line, user_id

START = chess.Board().epd()
K = key_after
MAIN = ["e4", "e5", "Nf3", "Nc6", "Bb5"]
SIDE = ["e4", "e5", "Nf3", "d6", "d4"]


def _ucis(sans):
    board = chess.Board()
    out = []
    for san in sans:
        out.append(board.parse_san(san).uci())
        board.push_san(san)
    return out


def _positions(sans):
    return [{"san": s, "uci": u, "eval_cp": None, "best_uci": None}
            for s, u in zip(sans, _ucis(sans), strict=True)]


REPERTOIRE = {
    START: "e2e4",
    K("e4", "e5"): "g1f3",
    K("e4", "e5", "Nf3", "Nc6"): "f1b5",
    K("e4", "e5", "Nf3", "d6"): "d2d4",
}
CHAINS = [[START, K("e4", "e5"), K("e4", "e5", "Nf3", "Nc6")],
          [START, K("e4", "e5"), K("e4", "e5", "Nf3", "d6")]]
SPINE = _ucis(["e4", "e5", "Nf3"])


def _lines(chains=CHAINS, entry_ply=3):
    return build_lines("white", REPERTOIRE, chains, entry_ply, SPINE)


def _game(gid, sans, day=1, repertoire=REPERTOIRE, color="white"):
    positions = _positions(sans)
    reached, deviation = replay(positions, color, repertoire)
    return GameResult(gid, f"g{gid}", datetime(2026, 11, day), reached, deviation, positions)


def test_build_lines_two_variations():
    a, b = _lines()
    assert a.line == _ucis(MAIN) and b.line == _ucis(SIDE)
    # Both share the spine; the split is the opponent's reply, so the branch is after it
    assert a.branch_ply == b.branch_ply == 4 and a.end_ply == 5


def test_single_variation_branch_after_entry():
    (only,) = _lines(CHAINS[:1])
    assert only.branch_ply == 3


def test_line_through_other_course_rows():
    # The first rows belong to another course: the chain still starts at the start
    (only,) = _lines(CHAINS[:1])
    assert only.line[:2] == ["e2e4", "e7e5"]


def test_black_line_starts_with_whites_move():
    rep = {K("e4"): "e7e5", K("e4", "e5", "Nf3"): "b8c6"}
    (line,) = build_lines("black", rep, [[K("e4"), K("e4", "e5", "Nf3")]], 2,
                          _ucis(["e4", "e5"]))
    assert line.line == _ucis(["e4", "e5", "Nf3", "Nc6"])


def test_game_meets_and_completes():
    lines = _lines()
    header, (a, b) = variation_stats(lines, [_game(1, MAIN)], K("e4", "e5", "Nf3"))
    assert (a.met, a.completed) == (1, 1) and (b.met, b.completed) == (0, 0)
    assert header.games == 1 and header.early_exits == 0


def test_transposition_meets_variation():
    sans = ["Nf3", "Nc6", "e4", "e5", "Bb5"]  # same position by another move order
    # the repertoire has no move for 1.Nf3, so the game stops there: build the reached set
    # from the positions directly, as a game that followed a wider repertoire would
    board = chess.Board()
    reached = {board.epd()}
    for san in sans:
        board.push_san(san)
        reached.add(board.epd())
    game = GameResult(1, "g1", datetime(2026, 11, 1), reached, None, [])
    _, (a, b) = variation_stats(_lines(), [game], K("e4", "e5", "Nf3"))
    assert a.met == 1 and b.met == 0


def test_user_exit_recorded_with_latest():
    lines = _lines()
    early = _game(1, ["e4", "e5", "Nf3", "Nc6", "Bc4"], day=3)
    late = _game(2, ["e4", "e5", "Nf3", "Nc6", "Bc4"], day=9)
    _, (a, b) = variation_stats(lines, [late, early], K("e4", "e5", "Nf3"))
    assert a.exits == 2 and a.met == 2 and a.completed == 0
    assert a.last_exit.game_id == 2 and a.last_exit.expected_uci == "f1b5"
    assert a.last_exit.played_uci == "f1c4" and a.last_exit.ply == 5
    assert b.exits == 0 and b.last_exit is None


def test_exit_before_split_goes_to_header():
    # Entered after 1.e4: the user leaves at move 2, between the entry and the reply that splits
    game = _game(1, ["e4", "e5", "Bc4"])
    header, (a, b) = variation_stats(_lines(entry_ply=1), [game], K("e4"))
    assert header.early_exits == 1 and header.last_early_exit.game_id == 1
    assert a.exits == b.exits == 0


def test_exit_before_the_course_is_not_this_courses():
    game = _game(1, ["d4", "d5"])  # never reached the course's entry
    header, _ = variation_stats(_lines(), [game], K("e4", "e5", "Nf3"))
    assert header.games == 0 and header.early_exits == 0


def test_opponent_exit_not_counted():
    game = _game(1, ["e4", "e5", "Nf3", "Nf6", "Nxe5"])  # 2...Nf6 is in neither variation
    header, (a, b) = variation_stats(_lines(), [game], K("e4", "e5", "Nf3"))
    assert game.deviation.side == "opponent"
    assert header.early_exits == 0 and a.exits == b.exits == 0
    assert header.games == 1


def test_illegal_stored_move_stops_cleanly():
    positions = _positions(["e4", "e5", "Nf3"]) + [{"uci": "a1a8"}]
    reached, deviation = replay(positions, "white", REPERTOIRE)
    assert deviation is None and K("e4", "e5", "Nf3") in reached
    assert replay([{"nope": 1}], "white", REPERTOIRE)[1] is None


# --- the endpoint ---------------------------------------------------------------

def _add_game(h, gid, sans, played_at, color="white"):
    con = sqlite3.connect(str(_TEST_DB))
    try:
        con.execute(
            "INSERT INTO analyzed_games (user_id, lichess_game_id, lichess_username, user_color,"
            " white_name, black_name, result, played_at, analyzed_at, positions, user_moves)"
            " VALUES (?, ?, 'x', ?, 'W', 'B', '1-0', ?, '2026-10-01', ?, 0)",
            (user_id(h), gid, color, played_at, json.dumps(_positions(sans))))
        con.commit()
    finally:
        con.close()


def _course_with_two_variations(name):
    h = make_user(name)
    cid = set_line(h, "white", ["e4", "e5", "Nf3"])
    set_line(h, "white", MAIN)
    set_line(h, "white", SIDE)
    return h, cid


def test_variations_endpoint():
    h, cid = _course_with_two_variations("cv_api")
    _add_game(h, "cvgame01", MAIN, "2026-10-01 10:00:00")
    # played long before the rows were created: "before you learned it"
    _add_game(h, "cvgame02", ["e4", "e5", "Nf3", "Nc6", "Bc4"], "2020-01-01 10:00:00")
    con = sqlite3.connect(str(_TEST_DB))
    try:  # the Bb5 card has been reviewed and is due
        con.execute("UPDATE review_cards SET last_reviewed_at = '2026-10-01'"
                    " WHERE repertoire_move_id IN (SELECT id FROM repertoire_moves"
                    " WHERE user_id = ? AND move_uci = 'f1b5')", (user_id(h),))
        con.commit()
    finally:
        con.close()
    r = client.get(f"/api/courses/{cid}/variations", headers=h)
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["games"] == 2 and body["early_exits"] == 0
    main, side = body["variations"]
    assert main["moves"] == ["e4", "e5", "Nf3", "Nc6", "Bb5"] and main["branch_ply"] == 4
    assert (main["met"], main["completed"], main["exits"]) == (2, 1, 1)
    assert side["met"] == 0 and side["last_exit"] is None
    assert main["due"] is True and side["due"] is False
    exit_ = main["last_exit"]
    assert exit_["lichess_url"] == "https://lichess.org/cvgame02#5"
    assert (exit_["played_san"], exit_["expected_san"]) == ("Bc4", "Bb5")
    assert exit_["before_learned"] is True


def test_variations_other_users_course_404():
    h, cid = _course_with_two_variations("cv_owner")
    other = make_user("cv_other")
    assert client.get(f"/api/courses/{cid}/variations", headers=other).status_code == 404


def test_variations_no_games():
    h, cid = _course_with_two_variations("cv_nogames")
    body = client.get(f"/api/courses/{cid}/variations", headers=h).json()
    assert body["games"] == 0 and len(body["variations"]) == 2
    assert all(v["met"] == 0 and v["last_exit"] is None for v in body["variations"])
