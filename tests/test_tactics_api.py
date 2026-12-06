"""Phase 3, task 8: the tactic review endpoint
(specs/features/03-tactics/design.md D1, D6, D7; requirements R3, R4, R5).

Rows are written straight into the test database. The position is the fork game's: after
1.Nc3 c5 2.Nb5 e6 3.h3 Qh4, White (the user) played 4.e3 instead of 4.Nc7+ Kd8 5.Nxa8.
"""
import json
import sqlite3

import chess

from tests.conftest import client
from tests.helpers import make_user, user_id
from tests.test_blundr_features import _TEST_DB_PATH

PAST = "2026-01-01 00:00:00"
FUTURE = "2099-01-01 00:00:00"


def _fen_after(*sans: str) -> str:
    board = chess.Board()
    for san in sans:
        board.push_san(san)
    return board.fen()


FEN = _fen_after("Nc3", "c5", "Nb5", "e6", "h3", "Qh4")
FIND_LINE = {"winner": "user", "plies": [
    {"uci": "b5c7", "san": "Nc7+", "accepted": ["b5c7"]},
    {"uci": "e8d8", "san": "Kd8", "accepted": None},
    {"uci": "c7a8", "san": "Nxa8", "accepted": ["c7a8"]},
]}
# After 4.e3 (the user's move), Black's line; it ends on a loser ply
SPOT_LINE = {"winner": "opponent", "plies": [
    {"uci": "h4f2", "san": "Qxf2+", "accepted": ["h4f2"]},
    {"uci": "e1f2", "san": "Kxf2", "accepted": None},
]}


def _con():
    return sqlite3.connect(str(_TEST_DB_PATH))


def _game(uid: int, lichess_id: str, opponent: str = "rival") -> int:
    con = _con()
    try:
        cur = con.execute(
            "INSERT INTO analyzed_games (user_id, lichess_game_id, lichess_username, user_color,"
            " white_name, black_name, result, played_at, analyzed_at)"
            " VALUES (?, ?, 'me', 'white', 'me', ?, '1-0', '2026-11-20 10:00:00', ?)",
            (uid, lichess_id, opponent, PAST),
        )
        con.commit()
        return cur.lastrowid
    finally:
        con.close()


def _tactic(uid: int, game_id: int, outcome: str, *, ply: int = 7, line=None, themes=(),
            avoid_moves=None) -> int:
    con = _con()
    try:
        cur = con.execute(
            "INSERT INTO tactics (user_id, game_id, ply, outcome, fen_before, played_uci,"
            " played_san, best_uci, best_san, eval_best_cp, eval_played_cp, line, avoid_moves,"
            " themes, explanation, detector_version, created_at)"
            " VALUES (?, ?, ?, ?, ?, 'e2e3', 'e3', 'b5c7', 'Nc7+', 400, 30, ?, ?, ?,"
            " 'Nc7+ forks king and rook', 1, ?)",
            (uid, game_id, ply, outcome, FEN, json.dumps(line or {"winner": "user", "plies": []}),
             None if avoid_moves is None else json.dumps(avoid_moves), json.dumps(list(themes)),
             PAST),
        )
        con.commit()
        return cur.lastrowid
    finally:
        con.close()


def _card(uid: int, tactic_id: int, card_type: str, step: int = 0, *, due: str = PAST,
          reviewed: bool = False) -> int:
    con = _con()
    try:
        cur = con.execute(
            "INSERT INTO review_cards (user_id, kind, tactic_id, card_type, step, ease,"
            " interval_days, repetitions, lapses, due_at, last_reviewed_at)"
            " VALUES (?, 'tactic', ?, ?, ?, 2.5, ?, ?, 0, ?, ?)",
            (uid, tactic_id, card_type, step, 1.0 if reviewed else 0.0, int(reviewed), due,
             PAST if reviewed else None),
        )
        con.commit()
        return cur.lastrowid
    finally:
        con.close()


def _user(name: str, max_new: int = 10):
    h = make_user(name)
    client.put("/api/settings", headers=h, json={"max_new_per_day": max_new})
    return h, user_id(h)


def _tactic_review(h, **params):
    r = client.get("/api/reviews/tactic", headers=h, params=params)
    assert r.status_code == 200, r.text
    return r.json()


def test_tactic_line_payload():
    h, uid = _user("tac_line")
    game = _game(uid, "tacline1", opponent="bob")
    tid = _tactic(uid, game, "missed", line=FIND_LINE, themes=["fork"])
    c0 = _card(uid, tid, "find", 0, due=FUTURE, reviewed=True)
    c1 = _card(uid, tid, "find", 1, reviewed=True)
    body = _tactic_review(h)
    assert body["tactic_id"] == tid
    assert body["card_type"] == "find"
    assert body["trainee_color"] == "white"
    assert body["start_fen"] == FEN
    moves = body["moves"]
    assert [m["san"] for m in moves] == ["Nc7+", "Kd8", "Nxa8"]
    assert [m["by"] for m in moves] == ["trainee", "other", "trainee"]
    assert [m["graded"] for m in moves] == [False, False, True]
    assert [m["card_id"] for m in moves] == [c0, None, c1]
    assert [m["accepted"] for m in moves] == [["b5c7"], None, ["c7a8"]]
    assert moves[0]["fen_before"] == FEN
    assert moves[2]["fen_before"] == _fen_after("Nc3", "c5", "Nb5", "e6", "h3", "Qh4", "Nc7+",
                                                "Kd8")
    assert body["themes"] == ["fork"]
    assert body["explanation"] == "Nc7+ forks king and rook"
    assert body["played_san"] == "e3"
    assert body["lichess_game_id"] == "tacline1"
    assert body["move_number"] == 4
    assert body["opponent"] == "bob"
    assert body["played_at"].startswith("2026-11-20")


def test_spot_payload_starts_after_the_users_move_and_may_end_on_a_loser_ply():
    h, uid = _user("tac_spot")
    game = _game(uid, "tacspot1")
    tid = _tactic(uid, game, "allowed", line=SPOT_LINE, avoid_moves=["b5c7"])
    spot = _card(uid, tid, "spot", 0)
    _card(uid, tid, "avoid", 0, due=FUTURE, reviewed=True)
    body = _tactic_review(h)
    assert body["card_type"] == "spot"
    assert body["trainee_color"] == "black"
    assert body["start_fen"] == _fen_after("Nc3", "c5", "Nb5", "e6", "h3", "Qh4", "e3")
    assert [(m["san"], m["by"], m["card_id"], m["graded"]) for m in body["moves"]] == [
        ("Qxf2+", "trainee", spot, True), ("Kxf2", "other", None, False)]


def test_avoid_payload():
    h, uid = _user("tac_avoid")
    game = _game(uid, "tacavoid")
    tid = _tactic(uid, game, "allowed", line=SPOT_LINE, avoid_moves=["b5c7", "d2d4"])
    _card(uid, tid, "spot", 0, due=FUTURE, reviewed=True)
    avoid = _card(uid, tid, "avoid", 0, reviewed=True)
    body = _tactic_review(h)
    assert body["card_type"] == "avoid"
    assert body["trainee_color"] == "white"
    assert body["start_fen"] == FEN
    assert len(body["moves"]) == 1
    move = body["moves"][0]
    assert (move["uci"], move["san"], move["by"]) == ("b5c7", "Nc7+", "trainee")
    assert (move["card_id"], move["graded"]) == (avoid, True)
    assert move["accepted"] == ["b5c7", "d2d4"]
    assert move["fen_before"] == FEN
    assert body["played_san"] == "e3"


def test_avoid_only_tactic_with_an_empty_line_is_served():
    h, uid = _user("tac_avoid_only")
    game = _game(uid, "tacavo2")
    tid = _tactic(uid, game, "allowed", line={"winner": "opponent", "plies": []},
                  avoid_moves=["b5c7"])
    avoid = _card(uid, tid, "avoid", 0)
    body = _tactic_review(h)
    assert body["card_type"] == "avoid"
    assert [m["card_id"] for m in body["moves"]] == [avoid]


def test_steps_past_the_end_of_the_line_are_never_served_or_counted():
    h, uid = _user("tac_stale")
    game = _game(uid, "tacstale")
    # The line was re-tagged down to one winner step: the step-1 card is left over
    tid = _tactic(uid, game, "missed", line={"winner": "user", "plies": FIND_LINE["plies"][:2]})
    _card(uid, tid, "find", 0, due=FUTURE, reviewed=True)
    _card(uid, tid, "find", 1, reviewed=True)
    assert _tactic_review(h) is None
    stats = client.get("/api/reviews/stats", headers=h, params={"kind": "tactic"}).json()
    assert stats["due_now"] == 0
    assert stats["total_cards"] == 1
    due = client.get("/api/reviews/due", headers=h).json()
    assert due == []


def test_no_due_returns_null():
    h, uid = _user("tac_none")
    game = _game(uid, "tacnone")
    tid = _tactic(uid, game, "missed", line=FIND_LINE)
    _card(uid, tid, "find", 0, due=FUTURE, reviewed=True)
    _card(uid, tid, "find", 1, due=FUTURE, reviewed=True)
    assert _tactic_review(h) is None


def test_blunder_cards_not_served():
    h, uid = _user("tac_blunder")
    game = _game(uid, "tacblun")
    con = _con()
    try:
        cur = con.execute(
            "INSERT INTO blunders (user_id, game_id, ply, fen_before, move_played_uci,"
            " move_played_san, best_move_uci, best_move_san, eval_before_cp, eval_after_cp,"
            " win_prob_drop, created_at)"
            " VALUES (?, ?, 7, ?, 'e2e3', 'e3', 'b5c7', 'Nc7+', 300, 0, 30.0, ?)",
            (uid, game, FEN, PAST),
        )
        con.execute(
            "INSERT INTO review_cards (user_id, kind, blunder_id, card_type, step, ease,"
            " interval_days, repetitions, lapses, due_at, last_reviewed_at)"
            " VALUES (?, 'blunder', ?, 'punish', 0, 2.5, 1, 1, 0, ?, ?)",
            (uid, cur.lastrowid, PAST, PAST),
        )
        con.commit()
    finally:
        con.close()
    assert client.get("/api/reviews/due", headers=h).json() == []
    assert client.get("/api/reviews/due", headers=h, params={"kind": "blunder"}).json() == []
    assert _tactic_review(h) is None
    stats = client.get("/api/reviews/stats", headers=h).json()
    assert (stats["due_now"], stats["total_cards"]) == (0, 0)
    assert client.get("/api/stats/overview", headers=h).json()["due_now"] == 0


def test_new_limit_counts_items():
    h, uid = _user("tac_limit", max_new=1)
    game = _game(uid, "taclimit")
    first = _tactic(uid, game, "missed", ply=7, line=FIND_LINE)
    _card(uid, first, "find", 0)
    _card(uid, first, "find", 1)
    second = _tactic(uid, game, "missed", ply=9, line=FIND_LINE)
    _card(uid, second, "find", 0)
    _card(uid, second, "find", 1)

    body = _tactic_review(h)
    assert body["tactic_id"] == first
    # Both of the item's steps are graded: one item, one slot
    assert [m["graded"] for m in body["moves"]] == [True, False, True]
    stats = client.get("/api/reviews/stats", headers=h, params={"kind": "tactic"}).json()
    assert stats["due_now"] == 2
    for move in body["moves"]:
        if move["graded"]:
            r = client.post(f"/api/reviews/{move['card_id']}", headers=h, json={"correct": True})
            assert r.status_code == 200, r.text
            assert r.json()["kind"] == "tactic"

    assert _tactic_review(h) is None
    assert _tactic_review(h, extra_new=1)["tactic_id"] == second


def test_overview_counts_tactic_items_mastered():
    h, uid = _user("tac_mastered")
    game = _game(uid, "tacmast")
    tid = _tactic(uid, game, "allowed", line=SPOT_LINE, avoid_moves=["b5c7"])
    con = _con()
    try:
        for card_type in ("spot", "avoid"):
            con.execute(
                "INSERT INTO review_cards (user_id, kind, tactic_id, card_type, step, ease,"
                " interval_days, repetitions, lapses, due_at, last_reviewed_at)"
                " VALUES (?, 'tactic', ?, ?, 0, 2.5, 30, 5, 0, ?, ?)",
                (uid, tid, card_type, FUTURE, PAST),
            )
        con.commit()
    finally:
        con.close()
    assert client.get("/api/stats/overview", headers=h).json()["tactics_mastered"] == 1


def _set(sql: str, params=()):
    con = _con()
    try:
        con.execute(sql, params)
        con.commit()
    finally:
        con.close()


def test_a_tactic_that_cant_be_replayed_is_skipped():
    h, uid = _user("tac_bad")
    game = _game(uid, "tacbad")
    bad_line = {"winner": "user", "plies": [{"uci": "a1a8", "san": "Ra8", "accepted": ["a1a8"]}]}
    bad = _tactic(uid, game, "missed", ply=7, line=bad_line)
    _card(uid, bad, "find", 0, due="2025-01-01 00:00:00", reviewed=True)  # most urgent
    bad_fen = _tactic(uid, game, "allowed", ply=9, line=SPOT_LINE, avoid_moves=["b5c7"])
    _set("UPDATE tactics SET fen_before = 'not a fen' WHERE id = ?", (bad_fen,))
    _card(uid, bad_fen, "avoid", 0, due="2025-06-01 00:00:00", reviewed=True)
    good = _tactic(uid, game, "missed", ply=11, line=FIND_LINE)
    _card(uid, good, "find", 0, reviewed=True)
    assert _tactic_review(h)["tactic_id"] == good


def test_only_unreplayable_tactics_return_null():
    h, uid = _user("tac_bad_only")
    game = _game(uid, "tacbado")
    for ply in range(1, 12, 2):
        tid = _tactic(uid, game, "missed", ply=ply,
                      line={"winner": "user", "plies": [{"uci": "a1a8", "san": "Ra8",
                                                         "accepted": ["a1a8"]}]})
        _card(uid, tid, "find", 0, reviewed=True)
    assert _tactic_review(h) is None


def _blunder_card(uid: int, game_id: int, *, reviewed_today: bool = False) -> int:
    con = _con()
    try:
        cur = con.execute(
            "INSERT INTO blunders (user_id, game_id, ply, fen_before, move_played_uci,"
            " move_played_san, best_move_uci, best_move_san, eval_before_cp, eval_after_cp,"
            " win_prob_drop, created_at)"
            " VALUES (?, ?, 7, ?, 'e2e3', 'e3', 'b5c7', 'Nc7+', 300, 0, 30.0, ?)",
            (uid, game_id, FEN, PAST),
        )
        cur = con.execute(
            "INSERT INTO review_cards (user_id, kind, blunder_id, card_type, step, ease,"
            " interval_days, repetitions, lapses, due_at)"
            " VALUES (?, 'blunder', ?, 'avoid', 0, 2.5, 0, 0, 0, ?)",
            (uid, cur.lastrowid, PAST),
        )
        card_id = cur.lastrowid
        if reviewed_today:
            con.execute("INSERT INTO review_logs (user_id, card_id, grade, reviewed_at)"
                        " VALUES (?, ?, 'good', datetime('now'))", (uid, card_id))
        con.commit()
        return card_id
    finally:
        con.close()


def test_blunder_cards_dont_use_a_new_slot():
    h, uid = _user("tac_blunder_slot", max_new=1)
    game = _game(uid, "tacbslot")
    _blunder_card(uid, game)                       # older, never reviewed
    _blunder_card(uid, game, reviewed_today=True)  # started today
    tid = _tactic(uid, game, "missed", line=FIND_LINE)
    _card(uid, tid, "find", 0)
    _card(uid, tid, "find", 1)
    for params in ({}, {"kind": "tactic"}):
        stats = client.get("/api/reviews/stats", headers=h, params=params).json()
        assert (stats["new_remaining_today"], stats["due_now"]) == (1, 2)
    assert client.get("/api/stats/overview", headers=h).json()["due_now"] == 2
    assert _tactic_review(h)["tactic_id"] == tid


def test_overview_new_due_ignores_stale_steps():
    h, uid = _user("tac_stale_overview")
    game = _game(uid, "tacstov")
    tid = _tactic(uid, game, "missed", line={"winner": "user", "plies": FIND_LINE["plies"][:1]})
    _card(uid, tid, "find", 0)
    _card(uid, tid, "find", 1)  # past the end of the line
    assert client.get("/api/stats/overview", headers=h).json()["due_now"] == 1
    assert client.get("/api/reviews/stats", headers=h).json()["due_now"] == 1


def test_timeline_mastered_counts_only_served_cards():
    h, uid = _user("tac_timeline")
    game = _game(uid, "tactime")
    tid = _tactic(uid, game, "missed", line={"winner": "user", "plies": FIND_LINE["plies"][:1]})
    live = _card(uid, tid, "find", 0, due=FUTURE, reviewed=True)
    stale = _card(uid, tid, "find", 1, due=FUTURE, reviewed=True)  # past the line's end
    blunder = _blunder_card(uid, game)
    con = _con()
    try:
        # The live card and the blunder card mastered (3 passes); the stale card failed
        for card_id, grade in ((live, "good"), (blunder, "good"), (stale, "again")):
            for hours in (1, 2, 3):
                con.execute("INSERT INTO review_logs (user_id, card_id, grade, reviewed_at)"
                            " VALUES (?, ?, ?, datetime('now', ?))",
                            (uid, card_id, grade, f"-{hours} hours"))
        con.commit()
    finally:
        con.close()
    timeline = client.get("/api/stats/timeline", headers=h, params={"days": 7}).json()
    assert timeline[-1]["mastered_pct"] == 100.0


def _log(uid: int, card_id: int, grade: str, at: str):
    _set("INSERT INTO review_logs (user_id, card_id, grade, reviewed_at) VALUES (?, ?, ?, ?)",
         (uid, card_id, grade, at))


def test_history_of_a_never_reviewed_tactic():
    h, uid = _user("tac_hist_new")
    tid = _tactic(uid, _game(uid, "tachist0"), "missed", line=FIND_LINE)
    _card(uid, tid, "find", 0)
    body = _tactic_review(h)
    assert body["tactic_id"] == tid
    assert body["history"] == {"times": 0, "answers": 0, "right": 0, "last_wrong_at": None,
                               "days": []}


def test_history_counts_every_card_of_the_tactic_only():
    h, uid = _user("tac_hist")
    game = _game(uid, "tachist1")
    tid = _tactic(uid, game, "missed", line=FIND_LINE)
    c0 = _card(uid, tid, "find", 0, reviewed=True)
    c1 = _card(uid, tid, "find", 1, due=FUTURE, reviewed=True)
    other = _tactic(uid, game, "missed", ply=9, line=FIND_LINE)
    c_other = _card(uid, other, "find", 0, due=FUTURE, reviewed=True)
    _log(uid, c0, "again", "2026-11-01 09:00:00")
    _log(uid, c1, "good", "2026-11-01 09:00:30")  # same day: one time
    _log(uid, c0, "easy", "2026-11-10 09:00:00")  # legacy grade, right
    _log(uid, c1, "again", "2026-11-12 18:00:00")
    _log(uid, c_other, "again", "2026-11-20 09:00:00")  # another tactic: not counted
    body = _tactic_review(h)
    assert body["tactic_id"] == tid
    assert body["history"] == {"times": 3, "answers": 4, "right": 2,
                               "last_wrong_at": "2026-11-12T18:00:00", "days": [
                                   {"date": "2026-11-01", "right": 1, "wrong": 1},
                                   {"date": "2026-11-10", "right": 1, "wrong": 0},
                                   {"date": "2026-11-12", "right": 0, "wrong": 1}]}


def test_history_days_in_the_users_timezone():
    h, uid = _user("tac_hist_tz")
    tid = _tactic(uid, _game(uid, "tachist2"), "missed", line=FIND_LINE)
    c0 = _card(uid, tid, "find", 0, reviewed=True)
    # 22:30 and 23:30 UTC on Nov 1: one day in UTC, two in Zurich (00:30 Nov 2)
    _log(uid, c0, "good", "2026-11-01 22:30:00")
    _log(uid, c0, "good", "2026-11-01 23:30:00")
    assert _tactic_review(h)["history"]["times"] == 1
    _set("UPDATE users SET timezone = 'Europe/Zurich' WHERE id = ?", (uid,))
    history = _tactic_review(h)["history"]
    assert history["times"] == 2
    assert history["days"] == [{"date": "2026-11-01", "right": 1, "wrong": 0},
                               {"date": "2026-11-02", "right": 1, "wrong": 0}]


def test_history_days_two_days_three_answers_and_only_the_last_20():
    h, uid = _user("tac_hist_days")
    tid = _tactic(uid, _game(uid, "tachist3"), "missed", line=FIND_LINE)
    c0 = _card(uid, tid, "find", 0, reviewed=True)
    _log(uid, c0, "good", "2026-11-03 09:00:00")
    _log(uid, c0, "again", "2026-11-03 09:01:00")
    _log(uid, c0, "good", "2026-11-05 09:00:00")
    assert _tactic_review(h)["history"]["days"] == [
        {"date": "2026-11-03", "right": 1, "wrong": 1},
        {"date": "2026-11-05", "right": 1, "wrong": 0}]
    for day in range(1, 26):
        _log(uid, c0, "good", f"2026-10-{day:02d} 09:00:00")
    days = _tactic_review(h)["history"]["days"]
    assert len(days) == 20
    assert days[-1]["date"] == "2026-11-05"



# --- Spacing: never two puzzles from the same game moment back to back --------
# (specs/features/03-tactics/tactics-polish.md, S)

def _spacing_setup(name: str, *, other_game: bool = True):
    h, uid = _user(name)
    game = _game(uid, f"{name}1")
    t20 = _tactic(uid, game, "missed", ply=20, line=FIND_LINE)
    t21 = _tactic(uid, game, "allowed", ply=21, line=SPOT_LINE)
    _card(uid, t20, "find", 0, due="2026-01-01 00:00:00", reviewed=True)
    _card(uid, t21, "spot", 0, due="2026-01-02 00:00:00", reviewed=True)
    other = None
    if other_game:
        other = _tactic(uid, _game(uid, f"{name}2"), "missed", ply=20, line=FIND_LINE)
        _card(uid, other, "find", 0, due="2026-01-03 00:00:00", reviewed=True)
    return h, uid, t20, t21, other


def test_spacing_skips_the_same_game_moment():
    h, _, t20, _, other = _spacing_setup("tac_space_a")
    assert _tactic_review(h, after=t20)["tactic_id"] == other


def test_spacing_serves_a_close_tactic_when_nothing_else_is_due():
    h, _, t20, _, _ = _spacing_setup("tac_space_b", other_game=False)
    assert _tactic_review(h, after=t20)["tactic_id"] == t20


def test_spacing_without_after_is_unchanged():
    h, _, t20, _, _ = _spacing_setup("tac_space_c")
    assert _tactic_review(h)["tactic_id"] == t20


def test_spacing_ignores_another_users_tactic():
    h, _, t20, _, _ = _spacing_setup("tac_space_d")
    _, _, foreign, _, _ = _spacing_setup("tac_space_d_other", other_game=False)
    assert _tactic_review(h, after=foreign)["tactic_id"] == t20
    assert _tactic_review(h, after=999999)["tactic_id"] == t20


# --- Claude's explanation in the payload (tactics-polish.md, E) -------------------

def _explain(tid: int, best, yours, ai_detector_version=1):
    _set("UPDATE tactics SET ai_best_move = ?, ai_your_move = ?, ai_model = 'm', ai_version = 1,"
         " ai_detector_version = ? WHERE id = ?", (best, yours, ai_detector_version, tid))


def test_ai_explanation_shown_when_written_for_this_detector_version():
    h, uid = _user("tac_ai_shown")
    tid = _tactic(uid, _game(uid, "tacai1"), "missed", line=FIND_LINE)
    _card(uid, tid, "find", 0)
    assert _tactic_review(h)["ai_explanation"] is None
    _explain(tid, "Nc7+ forks king and rook.", "e3 let the knight's fork go.")
    assert _tactic_review(h)["ai_explanation"] == {
        "best_move": "Nc7+ forks king and rook.", "your_move": "e3 let the knight's fork go."}


def test_ai_explanation_hidden_when_the_detector_moved_or_a_part_is_missing():
    h, uid = _user("tac_ai_hidden")
    tid = _tactic(uid, _game(uid, "tacai2"), "missed", line=FIND_LINE)
    _card(uid, tid, "find", 0)
    _explain(tid, "Best.", "Yours.", ai_detector_version=0)
    assert _tactic_review(h)["ai_explanation"] is None
    _explain(tid, "Best.", None)
    assert _tactic_review(h)["ai_explanation"] is None


# --- teach first (specs/features/03-tactics/teach-first.md) ------------------------------


def test_a_fresh_missed_tactic_is_served_with_teach():
    h, uid = _user("teach_missed")
    tid = _tactic(uid, _game(uid, "teachm1"), "missed", line=FIND_LINE)
    _card(uid, tid, "find", 0)
    _card(uid, tid, "find", 1)
    body = _tactic_review(h)
    teach = body["teach"]
    assert teach["outcome"] == "missed"
    assert teach["fen"] == FEN
    assert (teach["played_uci"], teach["played_san"]) == ("e2e3", "e3")
    assert (teach["better_uci"], teach["better_san"]) == ("b5c7", "Nc7+")
    assert [m["san"] for m in teach["line"]] == ["Nc7+", "Kd8", "Nxa8"]
    assert body["played_uci"] == "e2e3"


def test_an_allowed_teach_line_starts_with_the_game_move():
    h, uid = _user("teach_allowed")
    tid = _tactic(uid, _game(uid, "teacha1"), "allowed", line=SPOT_LINE, avoid_moves=["b5c7"])
    _card(uid, tid, "avoid", 0)
    _card(uid, tid, "spot", 0)
    body = _tactic_review(h)
    assert body["teach"]["outcome"] == "allowed"
    assert [m["uci"] for m in body["teach"]["line"]] == ["e2e3", "h4f2", "e1f2"]
    assert body["teach"]["better_uci"] == "b5c7"


def test_an_answered_tactic_has_no_teach():
    h, uid = _user("teach_answered")
    tid = _tactic(uid, _game(uid, "teachn1"), "missed", line=FIND_LINE)
    _card(uid, tid, "find", 0, due=FUTURE, reviewed=True)
    _card(uid, tid, "find", 1)
    body = _tactic_review(h)
    assert body["teach"] is None
    assert body["played_uci"] == "e2e3"


def _taught(h, tid: int):
    return client.post(f"/api/reviews/tactic/{tid}/taught", headers=h)


def _row(sql: str, params=()):
    con = _con()
    try:
        return con.execute(sql, params).fetchall()
    finally:
        con.close()


def test_taught_introduces_the_cards_for_tomorrow():
    h, uid = _user("taught_basic")
    tid = _tactic(uid, _game(uid, "taught1"), "missed", line=FIND_LINE)
    _card(uid, tid, "find", 0)
    _card(uid, tid, "find", 1)
    r = _taught(h, tid)
    assert r.status_code == 200, r.text
    assert _tactic_review(h) is None  # not served again today
    rows = _row("SELECT last_reviewed_at, due_at FROM review_cards WHERE tactic_id = ?", (tid,))
    assert all(seen is not None and due > _row("SELECT datetime('now')")[0][0] for seen, due in rows)
    assert all(due.split(" ")[1].startswith("00:00:00") for _, due in rows), rows
    assert _row("SELECT count(*) FROM review_logs WHERE user_id = ?", (uid,))[0][0] == 0
    # Tomorrow it is due, and no longer taught
    _set("UPDATE review_cards SET due_at = ? WHERE tactic_id = ?", (PAST, tid))
    body = _tactic_review(h)
    assert body["tactic_id"] == tid and body["teach"] is None


def test_taught_is_idempotent_and_404_for_others():
    h, uid = _user("taught_idem")
    tid = _tactic(uid, _game(uid, "taught2"), "missed", line=FIND_LINE)
    _card(uid, tid, "find", 0)
    assert _taught(h, tid).status_code == 200
    first = _row("SELECT taught_at FROM tactics WHERE id = ?", (tid,))[0][0]
    assert first is not None
    assert _taught(h, tid).status_code == 200
    assert _row("SELECT taught_at FROM tactics WHERE id = ?", (tid,))[0][0] == first
    other, _ = _user("taught_other")
    assert _taught(other, tid).status_code == 404
    assert _taught(h, 999999).status_code == 404


def test_teaching_uses_one_new_slot_and_the_first_quiz_none():
    h, uid = _user("taught_quota", max_new=1)
    game = _game(uid, "taught3")
    first = _tactic(uid, game, "missed", ply=7, line=FIND_LINE)
    _card(uid, first, "find", 0)
    _card(uid, first, "find", 1)
    second = _tactic(uid, game, "missed", ply=15, line=FIND_LINE)
    _card(uid, second, "find", 0)
    _card(uid, second, "find", 1)
    assert _tactic_review(h)["tactic_id"] == first
    _taught(h, first)
    assert _tactic_review(h) is None  # the one slot is used
    assert _tactic_review(h, extra_new=1)["tactic_id"] == second

    # Next day: the taught tactic is due, and answering it is not a second new item
    _set("UPDATE tactics SET taught_at = datetime('now', '-1 day') WHERE id = ?", (first,))
    _set("UPDATE review_cards SET due_at = ? WHERE tactic_id = ?", (PAST, first))
    body = _tactic_review(h)
    assert body["tactic_id"] == first and body["teach"] is None
    for move in body["moves"]:
        if move["graded"]:
            r = client.post(f"/api/reviews/{move['card_id']}", headers=h, json={"correct": True})
            assert r.status_code == 200, r.text
    assert _tactic_review(h)["tactic_id"] == second  # still one new slot today
