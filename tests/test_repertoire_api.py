"""
Phase 2, task 6: the repertoire endpoints (R3.1-R3.3, R5.1, R5.3).

Runs through the shared TestClient. Games are seeded straight into the test
database with their stored moves; the opening book is loaded at app startup,
so theory marks and names come from the real dataset.
"""
import json
import sqlite3

import chess
import pytest

from tests.conftest import client
from tests.helpers import make_user, set_line
from tests.test_blundr_features import _TEST_DB_PATH

START = chess.Board().epd()


def _key(*sans):
    board = chess.Board()
    for san in sans:
        board.push_san(san)
    return board.epd()


def _positions(sans):
    board = chess.Board()
    out = []
    for san in sans:
        move = board.parse_san(san)
        out.append({"san": san, "uci": move.uci(), "eval_cp": None, "best_uci": None})
        board.push(move)
    return out


def _user_with_games(name, games):
    """games: list of (sans, colour, result). Returns auth headers."""
    h = make_user(name)
    uid = client.get("/api/auth/me", headers=h).json()["id"]
    con = sqlite3.connect(str(_TEST_DB_PATH))
    try:
        for i, (sans, color, result) in enumerate(games):
            con.execute(
                "INSERT INTO analyzed_games (user_id, lichess_game_id, lichess_username, user_color,"
                " white_name, black_name, result, played_at, analyzed_at, positions, user_moves)"
                " VALUES (?, ?, 'x', ?, 'W', 'B', ?, '2026-10-01', '2026-10-01', ?, 0)",
                (uid, f"{name[:8]}{i:04d}", color, result, json.dumps(_positions(sans))),
            )
        con.commit()
    finally:
        con.close()  # even on error, or the shared test DB stays locked
    return h


def _cards(h):
    """The user's opening cards, oldest first, as (card id, position key)."""
    uid = client.get("/api/auth/me", headers=h).json()["id"]
    con = sqlite3.connect(str(_TEST_DB_PATH))
    rows = con.execute(
        "SELECT rc.id, rm.position_key FROM review_cards rc"
        " JOIN repertoire_moves rm ON rm.id = rc.repertoire_move_id"
        " WHERE rc.user_id = ? AND rc.kind = 'opening' ORDER BY rc.id",
        (uid,),
    ).fetchall()
    con.close()
    return rows


RUY = ["e4", "e5", "Nf3", "Nc6", "Bb5", "a6"]


class TestValidation:

    def test_colour_is_validated_and_auth_required(self):
        h = _user_with_games("rep_val", [])
        assert client.get("/api/repertoire/green/graph", headers=h).status_code == 422
        assert client.get("/api/repertoire/white/graph").status_code == 401


def _hidden_line(h, color, sans, source="manual"):
    """Moves along a line saved by the old builder ("manual") or from games: no
    course, so hidden. Each with a card that's due."""
    uid = client.get("/api/auth/me", headers=h).json()["id"]
    con = sqlite3.connect(str(_TEST_DB_PATH))
    try:
        board = chess.Board()
        user_turn = chess.WHITE if color == "white" else chess.BLACK
        for san in sans:
            move = board.parse_san(san)
            if board.turn == user_turn:
                move_id = con.execute(
                    "INSERT INTO repertoire_moves (user_id, color, position_key, move_uci,"
                    " move_san, source, created_at) VALUES (?, ?, ?, ?, ?, ?, '2026-10-01')",
                    (uid, color, board.epd(), move.uci(), san, source)).lastrowid
                con.execute(
                    "INSERT INTO review_cards (user_id, kind, repertoire_move_id, card_type,"
                    " step, ease, interval_days, repetitions, lapses, due_at, last_reviewed_at,"
                    " created_at) VALUES (?, 'opening', ?, 'play', 0, 2.5, 1, 1, 0,"
                    " '2026-10-02', '2026-10-01', '2026-10-01')", (uid, move_id))
            board.push(move)
        con.commit()
    finally:
        con.close()


def _make_due(h):
    """Every opening card of the user: seen once, due yesterday."""
    uid = client.get("/api/auth/me", headers=h).json()["id"]
    con = sqlite3.connect(str(_TEST_DB_PATH))
    try:
        con.execute("UPDATE review_cards SET last_reviewed_at = '2026-10-01',"
                    " due_at = '2026-10-02', repetitions = 1, interval_days = 1"
                    " WHERE user_id = ? AND kind = 'opening'", (uid,))
        con.commit()
    finally:
        con.close()


class TestBuilderGone:

    @pytest.mark.parametrize("method, path", [
        ("GET", "/api/repertoire/white/next"),
        ("GET", "/api/repertoire/white/explore"),
        ("PUT", "/api/repertoire/white/position"),
        ("DELETE", "/api/repertoire/white/position"),
        ("PUT", "/api/repertoire/white/depth"),
    ])
    def test_builder_routes_gone(self, method, path):
        h = _user_with_games("rep_gone_" + method + path.rsplit("/", 1)[1], [])
        r = client.request(method, path, headers=h, json={"position_key": START,
                                                          "move_uci": "e2e4", "depth": 8})
        assert r.status_code in (404, 405)


class TestCourseOnly:
    """Only moves a course taught are trained (course-openings.md)."""

    def test_non_course_cards_not_served(self):
        h = _user_with_games("rep_hidden", [])
        _hidden_line(h, "white", ["d4", "d5", "c4"])
        assert client.get("/api/reviews/line", headers=h).json() is None
        assert client.get("/api/reviews/due", headers=h, params={"kind": "opening"}).json() == []
        set_line(h, "white", RUY)
        _make_due(h)
        line = client.get("/api/reviews/line", headers=h).json()
        assert [m["san"] for m in line["moves"]][:3] == ["e4", "e5", "Nf3"]
        due = client.get("/api/reviews/due", headers=h, params={"kind": "opening"}).json()
        assert len(due) == 3  # RUY's three moves, not the hidden d4 line's two

    def test_summary_course_only(self):
        h = _user_with_games("rep_sum", [])
        _hidden_line(h, "white", ["d4", "d5", "c4"])
        set_line(h, "white", RUY)
        body = client.get("/api/repertoire/white/summary", headers=h).json()
        assert body["saved"] == 3 and body["cards"] == 3

    def test_graph_course_only(self):
        h = _user_with_games("rep_graph", [(RUY, "white", "1-0")] * 3
                             + [(["d4", "d5", "c4"], "white", "1-0")] * 3)
        _hidden_line(h, "white", ["d4", "d5", "c4"], source="games")
        body = client.get("/api/repertoire/white/graph", headers=h).json()
        assert body["empty_repertoire"] is True
        assert "gaps" not in body and "thin" not in body
        assert not any(e["repertoire"] for e in body["edges"])
        set_line(h, "white", RUY)
        body = client.get("/api/repertoire/white/graph", headers=h).json()
        assert {e["san"] for e in body["edges"] if e["repertoire"]} == {"e4", "Nf3", "Bb5"}

    def test_black_course_line(self):
        h = _user_with_games("rep_blk", [])
        set_line(h, "black", ["e4", "c5", "Nf3", "d6"])
        body = client.get("/api/repertoire/white/summary", headers=h).json()
        assert body["saved"] == 0
        assert client.get("/api/repertoire/black/summary", headers=h).json()["saved"] == 2

    def test_deviations_list_starts_empty(self):
        h = _user_with_games("rep_dev", [])
        assert client.get("/api/repertoire/deviations", headers=h).json() == []
