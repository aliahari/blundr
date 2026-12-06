"""GET /training/plan (specs/features/redesign/design.md, "Where the counts come from"):
what is left to train today per area, in ring units."""
import uuid

from tests.conftest import client
from tests.helpers import make_user, set_line
from tests.test_endgame_cards import _backfill_shared
from tests.test_endgame_stats import _endgame
from tests.test_endgame_stats import _game as _eg_game
from tests.test_tactics_api import PAST, _card, _con, _game, _tactic, _user


def _plan(headers) -> dict[str, dict]:
    resp = client.get("/api/training/plan", headers=headers)
    assert resp.status_code == 200, resp.text
    return {a["area"]: a for a in resp.json()}


def _three_tactics(uid: int) -> None:
    gid = _game(uid, f"plan{uuid.uuid4().hex[:8]}")
    line = {"winner": "user", "plies": [{"uci": "b5c7", "san": "Nc7+", "accepted": ["b5c7"]}]}
    for i in range(3):
        tid = _tactic(uid, gid, "allowed", ply=7 + 10 * i, line=line)
        _card(uid, tid, "spot", reviewed=True)
        if i == 0:
            _card(uid, tid, "avoid", reviewed=True)  # two cards, still one item


def _goal(headers, goal: int) -> None:
    r = client.put("/api/settings", headers=headers, json={"goal_tactics": goal})
    assert r.status_code == 200, r.text


def test_plan_new_user():
    resp = client.get("/api/training/plan", headers=make_user("plan_new"))
    assert resp.json() == [
        {"area": "openings", "done": 0, "goal": 5, "due": 0, "todo": 0},
        {"area": "tactics", "done": 0, "goal": 10, "due": 0, "todo": 0},
        {"area": "endgames", "done": 0, "goal": 3, "due": 0, "todo": 0},
    ]


def test_plan_counts_due_tactics():
    h, uid = _user("plan_tactics")
    _three_tactics(uid)
    assert _plan(h)["tactics"] == {"area": "tactics", "done": 0, "goal": 10, "due": 3, "todo": 3}


def test_plan_todo_capped_by_goal():
    h, uid = _user("plan_capped")
    _three_tactics(uid)
    _goal(h, 2)
    assert _plan(h)["tactics"]["todo"] == 2


def test_plan_done_past_goal():
    h, uid = _user("plan_past")
    _three_tactics(uid)
    _goal(h, 2)
    for _ in range(3):
        client.post("/api/training/runs", headers=h,
                    json={"area": "tactics", "ref": "1", "run_id": str(uuid.uuid4())})
    assert _plan(h)["tactics"] == {"area": "tactics", "done": 3, "goal": 2, "due": 3, "todo": 0}


def test_plan_counts_due_variations():
    h = make_user("plan_openings")
    set_line(h, "white", ["e4", "e5", "Nf3"])
    set_line(h, "white", ["e4", "c5", "Nc3"])
    con = _con()
    try:
        con.execute("UPDATE review_cards SET last_reviewed_at = ?, due_at = ?"
                    " WHERE user_id = (SELECT MAX(id) FROM users)", (PAST, PAST))
        con.commit()
    finally:
        con.close()
    assert _plan(h)["openings"]["due"] == 2


def test_plan_counts_due_endgames():
    h, uid = _user("plan_endgames")
    _endgame(uid, _eg_game(uid, "2026-11-01 10:00:00", eval_cp=500))
    _backfill_shared()
    assert _plan(h)["endgames"]["due"] == 1
