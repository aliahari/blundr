"""Phase 4 F2, task 4: the endgame review payload (`GET /reviews/endgame`) and the reveal shown
after the graded run (`GET /endgames/{id}/reveal`), specs/features/04-endgames/design.md D10.
Runs on the shared test database and client."""

import json

from tests.conftest import client
from tests.test_endgame_cards import _backfill_shared
from tests.test_endgame_stats import _con
from tests.test_endgame_stats import _game as _api_game
from tests.test_tactics_api import _user

# A rook ending, White (the user) to move; the user played Kf1, Rh5+ was better.
FEN = "8/8/8/4k3/8/8/4P3/4K2R w - - 0 1"


def _endgame(uid: int, game_id: int, *, target: str = "win", explanation: str | None = None,
             model: str | None = None) -> int:
    con = _con()
    try:
        cur = con.execute(
            "INSERT INTO endgames (user_id, game_id, ply, fen_start, target, actual, played_uci,"
            " played_san, best_uci, best_san, line, ending_type, explanation, explanation_model,"
            " detector_version, created_at)"
            " VALUES (?, ?, 41, ?, ?, 'draw', 'e1f1', 'Kf1', 'h1h5', 'Rh5+', ?, 'rook', ?, ?, 1,"
            " '2026-12-01 00:00:00')",
            (uid, game_id, FEN, target, json.dumps(["e5e4", "e2e3"]), explanation, model),
        )
        con.commit()
        return cur.lastrowid
    finally:
        con.close()


def _next(h, **params):
    r = client.get("/api/reviews/endgame", headers=h, params=params)
    assert r.status_code == 200, r.text
    return r.json()


def _reveal(h, endgame_id: int):
    return client.get(f"/api/endgames/{endgame_id}/reveal", headers=h)


def test_payload_hides_type_and_explanation():
    h, uid = _user("egr_payload")
    explained = json.dumps({"what_went_wrong": "Kf1 walked away.", "the_idea": "Check first."})
    eid = _endgame(uid, _api_game(uid, "2026-11-01 10:00:00", eval_cp=500),
                   explanation=explained)
    _endgame(uid, _api_game(uid, "2026-11-02 10:00:00", eval_cp=500), target="draw")
    _backfill_shared()

    payload = _next(h)
    assert "ending_type" not in payload and "ending_label" not in payload
    assert "explanation" not in payload
    assert payload["endgame_id"] == eid  # older new card first
    assert payload["fen_start"] == FEN
    assert payload["target"] == "win"
    assert payload["player_color"] == "white"
    assert payload["opponent"] == "rival"
    assert payload["played_at"].startswith("2026-11-01T10:00:00")
    assert payload["due_count"] == 2
    assert isinstance(payload["card_id"], int)


def test_nothing_due_is_null():
    h, uid = _user("egr_none", max_new=1)
    assert _next(h) is None
    _endgame(uid, _api_game(uid, "2026-11-01 10:00:00", eval_cp=500))
    _endgame(uid, _api_game(uid, "2026-11-02 10:00:00", eval_cp=500))
    _backfill_shared()

    first = _next(h)
    assert first["due_count"] == 1  # one new item a day
    r = client.post(f"/api/reviews/{first['card_id']}", headers=h, json={"correct": True})
    assert r.status_code == 200, r.text
    assert _next(h) is None  # today's slot is used
    assert _next(h, extra_new=1)["endgame_id"] != first["endgame_id"]


def test_reveal_label_and_explanation():
    h, uid = _user("egr_reveal")
    explained = {"what_went_wrong": "Kf1 walked away.", "the_idea": "Check first."}
    eid = _endgame(uid, _api_game(uid, "2026-11-01 10:00:00", eval_cp=500),
                   explanation=json.dumps(explained), model="claude")
    r = _reveal(h, eid)
    assert r.status_code == 200, r.text
    assert r.json() == {
        "ending_type": "rook", "ending_label": "Rook", "explanation": explained,
        "played_san": "Kf1", "best_san": "Rh5+", "line_san": ["Rh5+", "Ke4", "e3"],
    }


def test_reveal_without_explanation():
    h, uid = _user("egr_unexplained")
    eid = _endgame(uid, _api_game(uid, "2026-11-01 10:00:00", eval_cp=500))
    r = _reveal(h, eid)
    assert r.status_code == 200, r.text
    assert r.json()["explanation"] is None
    refused = _endgame(uid, _api_game(uid, "2026-11-02 10:00:00", eval_cp=500), model="refused")
    assert _reveal(h, refused).json()["explanation"] is None
    broken = _endgame(uid, _api_game(uid, "2026-11-03 10:00:00", eval_cp=500),
                      explanation="not json")
    assert _reveal(h, broken).json()["explanation"] is None


def test_reveal_other_users_endgame_404():
    _, uid = _user("egr_owner")
    eid = _endgame(uid, _api_game(uid, "2026-11-01 10:00:00", eval_cp=500))
    other, _ = _user("egr_other")
    assert _reveal(other, eid).status_code == 404
    assert _reveal(other, 999_999).status_code == 404
