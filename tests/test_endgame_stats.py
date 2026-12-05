"""Phase 4 F1, task 7: monthly endgame conversion (`GET /stats/endgames`) and the user's
missed endgames (`GET /endgames`) (specs/features/04-endgames/design.md D8).

Games reuse the moves of `fixtures/endgame_games.json`'s `expected` game (reaches ≤ 6 pieces),
with every stored eval set to one value, so the first endgame position's expected result is
whatever the test picks. No engine, no tablebase: the stats read stored evals only.
"""

import itertools
import json
from datetime import UTC, datetime
from pathlib import Path

from tests.conftest import client
from tests.test_tactics_api import _con, _set, _user

MOVES = json.loads(
    (Path(__file__).parent / "fixtures" / "endgame_games.json").read_text()
)["expected"]["positions"]
_ids = itertools.count(1)


def _positions(eval_cp: int | None) -> str:
    return json.dumps([{**p, "eval_cp": eval_cp} for p in MOVES])


def _game(uid: int, played_at: str, *, eval_cp: int | None, result: str = "1-0",
          termination: str | None = "resign", positions: bool = True) -> int:
    con = _con()
    try:
        cur = con.execute(
            "INSERT INTO analyzed_games (user_id, lichess_game_id, lichess_username, user_color,"
            " white_name, black_name, result, played_at, analyzed_at, positions, termination)"
            " VALUES (?, ?, 'me', 'white', 'me', 'rival', ?, ?, ?, ?, ?)",
            (uid, f"egs{next(_ids)}", result, played_at, played_at,
             _positions(eval_cp) if positions else None, termination),
        )
        con.commit()
        return cur.lastrowid
    finally:
        con.close()


def _endgame(uid: int, game_id: int, *, ending_type="rook", target="win", actual="draw",
             explanation: str | None = None) -> int:
    con = _con()
    try:
        cur = con.execute(
            "INSERT INTO endgames (user_id, game_id, ply, fen_start, target, actual, played_uci,"
            " played_san, best_uci, best_san, line, ending_type, explanation, detector_version,"
            " created_at)"
            " VALUES (?, ?, 41, '8/8/8/8/8/8/8/8 w - - 0 1', ?, ?, 'a1a2', 'Ra2', 'a1a8', 'Ra8',"
            " '[]', ?, ?, 1, '2026-12-01 00:00:00')",
            (uid, game_id, target, actual, ending_type, explanation),
        )
        con.commit()
        return cur.lastrowid
    finally:
        con.close()


def _months_ago(n: int) -> str:
    now = datetime.now(UTC)
    index = now.year * 12 + now.month - 1 - n
    return f"{index // 12:04d}-{index % 12 + 1:02d}-15 12:00:00"


def _stats(h) -> list[dict]:
    r = client.get("/api/stats/endgames", headers=h)
    assert r.status_code == 200, r.text
    return r.json()


EMPTY = {"win_games": 0, "won": 0, "win_rate": None, "draw_games": 0, "held": 0,
         "held_rate": None, "clock_losses": 0}


def test_win_rate_and_held_rate():
    h, uid = _user("egs_rates")
    at = _months_ago(0)
    _game(uid, at, eval_cp=500, result="1-0")
    _game(uid, at, eval_cp=500, result="1-0")
    _game(uid, at, eval_cp=500, result="1/2-1/2")
    _game(uid, at, eval_cp=0, result="1/2-1/2")
    _game(uid, at, eval_cp=200, result="0-1")  # the gap: not counted
    _game(uid, at, eval_cp=-500, result="0-1")  # expected loss: not counted
    _game(uid, at, eval_cp=None, result="0-1")  # no stored eval: not counted
    _game(uid, at, eval_cp=500, result="0-1", positions=False)  # no moves: not counted
    stats = _stats(h)
    assert len(stats) == 12
    assert stats[-1] == {"month": at[:7], "win_games": 3, "won": 2, "win_rate": 66.7,
                         "draw_games": 1, "held": 1, "held_rate": None, "clock_losses": 0}
    assert all({k: v for k, v in m.items() if k != "month"} == EMPTY for m in stats[:-1])


def test_held_counts_draws_and_wins():
    h, uid = _user("egs_held")
    at = _months_ago(1)
    _game(uid, at, eval_cp=0, result="1/2-1/2")
    _game(uid, at, eval_cp=50, result="1-0")
    _game(uid, at, eval_cp=-50, result="0-1")
    month = _stats(h)[-2]
    assert (month["draw_games"], month["held"], month["held_rate"]) == (3, 2, 66.7)


def test_clock_loss_counts_only_as_clock_loss():
    h, uid = _user("egs_clock")
    at = _months_ago(0)
    _game(uid, at, eval_cp=500, result="0-1", termination="outoftime")
    _game(uid, at, eval_cp=500, result="1-0", termination="outoftime")  # won on time anyway
    _game(uid, at, eval_cp=0, result="0-1", termination="timeout")
    month = _stats(h)[-1]
    assert month["clock_losses"] == 2
    assert (month["win_games"], month["won"]) == (1, 1)
    assert month["draw_games"] == 0


def test_month_boundary_in_user_timezone():
    h, uid = _user("egs_tz")
    now = datetime.now(UTC)
    last = datetime.fromordinal(datetime(now.year, now.month, 1).toordinal() - 1)
    _game(uid, f"{last:%Y-%m-%d} 23:30:00", eval_cp=500, result="1-0")
    _set("UPDATE users SET timezone = 'UTC' WHERE id = ?", (uid,))
    assert [m["win_games"] for m in _stats(h)[-2:]] == [1, 0]
    _set("UPDATE users SET timezone = 'Europe/Zurich' WHERE id = ?", (uid,))
    assert [m["win_games"] for m in _stats(h)[-2:]] == [0, 1]


def test_old_games_left_out():
    h, uid = _user("egs_old")
    _game(uid, _months_ago(13), eval_cp=500, result="1-0")
    assert all(m["win_games"] == 0 for m in _stats(h))


def test_endgame_list_own_rows_newest_first():
    h, uid = _user("egs_list")
    _, other = _user("egs_list_other")
    older = _endgame(uid, _game(uid, "2026-10-01 10:00:00", eval_cp=500), ending_type="pawn",
                     target="draw", actual="loss")
    newer = _endgame(uid, _game(uid, "2026-11-01 10:00:00", eval_cp=500))
    _endgame(other, _game(other, "2026-11-15 10:00:00", eval_cp=500))
    r = client.get("/api/endgames", headers=h)
    assert r.status_code == 200, r.text
    assert r.json() == [
        {"id": newer, "played_at": "2026-11-01T10:00:00", "ending_type": "rook",
         "ending_label": "Rook", "target": "win", "actual": "draw", "explained": False,
         "in_tactics": False},
        {"id": older, "played_at": "2026-10-01T10:00:00", "ending_type": "pawn",
         "ending_label": "King and pawn", "target": "draw", "actual": "loss",
         "explained": False, "in_tactics": False},
    ]
    _set("UPDATE endgames SET explanation = ? WHERE id = ?",
         (json.dumps({"what_went_wrong": "x", "the_idea": "y"}), newer))
    assert [e["explained"] for e in client.get("/api/endgames", headers=h).json()] == [
        True, False]


def test_endpoints_need_auth():
    assert client.get("/api/endgames").status_code == 401
    assert client.get("/api/stats/endgames").status_code == 401
