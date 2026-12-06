"""Phase 3 F3: Woodpecker sets, cycles and attempts (specs/features/03-tactics/woodpecker.md).

Rows are written straight into the test database, with the tactics API tests' fork position
and lines (tests/test_tactics_api.py).
"""
import asyncio
import json
import sqlite3

import chess
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

from app.models.db_models import Tactic
from app.services.tactic_payload import tactic_payload
from tests.conftest import client
from tests.helpers import make_user, user_id
from tests.test_blundr_features import _TEST_DB_PATH

PAST = "2026-01-01 00:00:00"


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
SPOT_LINE = {"winner": "opponent", "plies": [
    {"uci": "h4f2", "san": "Qxf2+", "accepted": ["h4f2"]},
    {"uci": "e1f2", "san": "Kxf2", "accepted": None},
]}
LOSER_ONLY_LINE = {"winner": "user", "plies": [
    {"uci": "b5c7", "san": "Nc7+", "accepted": None},
]}
BAD_LINE = {"winner": "user", "plies": [
    {"uci": "a1a8", "san": "Ra8", "accepted": ["a1a8"]},
]}


def _con():
    return sqlite3.connect(str(_TEST_DB_PATH))


def _game(uid: int, lichess_id: str, played_at: str = "2026-11-20 10:00:00") -> int:
    con = _con()
    try:
        cur = con.execute(
            "INSERT INTO analyzed_games (user_id, lichess_game_id, lichess_username, user_color,"
            " white_name, black_name, result, played_at, analyzed_at)"
            " VALUES (?, ?, 'me', 'white', 'me', 'rival', '1-0', ?, ?)",
            (uid, lichess_id, played_at, PAST),
        )
        con.commit()
        return cur.lastrowid
    finally:
        con.close()


def _tactic(uid: int, game_id: int, outcome: str = "missed", *, line=None, ply: int = 7) -> int:
    if line is None:
        line = FIND_LINE if outcome != "allowed" else SPOT_LINE
    con = _con()
    try:
        cur = con.execute(
            "INSERT INTO tactics (user_id, game_id, ply, outcome, fen_before, played_uci,"
            " played_san, best_uci, best_san, eval_best_cp, eval_played_cp, line, avoid_moves,"
            " themes, explanation, detector_version, created_at)"
            " VALUES (?, ?, ?, ?, ?, 'e2e3', 'e3', 'b5c7', 'Nc7+', 400, 30, ?, NULL, '[\"fork\"]',"
            " 'Nc7+ forks king and rook', 1, ?)",
            (uid, game_id, ply, outcome, FEN, json.dumps(line), PAST),
        )
        con.commit()
        return cur.lastrowid
    finally:
        con.close()


def _run(coro_fn):
    """Run coro_fn(db) on its own engine (the app's is bound to the TestClient's loop)."""
    async def go():
        engine = create_async_engine(f"sqlite+aiosqlite:///{_TEST_DB_PATH}")
        try:
            async with async_sessionmaker(engine, expire_on_commit=False)() as db:
                return await coro_fn(db)
        finally:
            await engine.dispose()
    return asyncio.run(go())


def test_tactic_payload_without_cards():
    uid = user_id(make_user("wp_payload"))
    tid = _tactic(uid, _game(uid, "wp_payload_1"))

    async def go(db):
        return await tactic_payload(db, await db.get(Tactic, tid), "find")

    practice = _run(go)
    assert practice.start_fen == FEN
    trainee = [m for m in practice.moves if m.by == "trainee"]
    assert len(trainee) == 2
    assert all(m.card_id is None and m.graded is False for m in trainee)


# --- Sets, cycles and attempts (task 4) --------------------------------------


def _user(name: str, tz: str = "UTC") -> tuple[dict, int]:
    headers = make_user(name)
    uid = user_id(headers)
    con = _con()
    try:
        con.execute("UPDATE users SET timezone = ? WHERE id = ?", (tz, uid))
        con.commit()
    finally:
        con.close()
    return headers, uid


def _tactics(uid: int, n: int, *, month: str = "2026-11", prefix: str = "g",
             outcome: str = "missed") -> list[int]:
    """n qualifying tactics, one per game, game i played on day i+1 of the month."""
    return [
        _tactic(uid, _game(uid, f"{prefix}{uid}_{i}", f"{month}-{i % 28 + 1:02d} {i // 28:02d}:00:00"),
                outcome)
        for i in range(n)
    ]


def _make(headers, **body):
    return client.post("/api/woodpecker/sets", json=body, headers=headers)


def _drill_cycle(headers, set_id: int, *, correct=lambda i: True, seconds: float = 5.0):
    """Solve every position of the current cycle; returns (item ids served, last response)."""
    served, last = [], None
    for i in range(200):
        nxt = client.get(f"/api/woodpecker/sets/{set_id}/next", headers=headers).json()
        if nxt is None:
            break
        served.append(nxt["item_id"])
        assert nxt["practice"]["teach"] is None  # no teaching card in a drill (teach-first.md)
        last = client.post(f"/api/woodpecker/sets/{set_id}/attempts", json={
            "item_id": nxt["item_id"], "cycle": nxt["cycle"], "correct": correct(i),
            "seconds": seconds,
        }, headers=headers)
        assert last.status_code == 200, last.text
    return served, last


def test_sources_months_in_user_timezone():
    headers, uid = _user("wp_tz", "America/New_York")
    _tactic(uid, _game(uid, "wp_tz_1", "2026-12-01 03:00:00"))
    _tactic(uid, _game(uid, "wp_tz_2", "2026-12-02 12:00:00"))
    body = client.get("/api/woodpecker/sources", headers=headers).json()
    assert body["months"] == [{"month": "2026-12", "count": 1}, {"month": "2026-11", "count": 1}]
    assert body["recent"] == 2


def test_found_and_lineless_tactics_dont_qualify():
    headers, uid = _user("wp_found")
    _tactic(uid, _game(uid, "wp_found_1"), "found")
    _tactic(uid, _game(uid, "wp_found_2"), "missed", line=LOSER_ONLY_LINE)
    body = client.get("/api/woodpecker/sources", headers=headers).json()
    assert body == {"months": [], "recent": 0}


def test_create_month_set_takes_all_when_fewer_than_size():
    headers, uid = _user("wp_month")
    _tactics(uid, 30)
    _tactics(uid, 3, month="2026-10", prefix="oct")
    r = _make(headers, source="month", month="2026-11", size=50)
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["positions"] == 30
    assert body["name"] == "November 2026 · 30 positions"
    assert body["status"] == "active" and body["cycle"] == 1
    assert body["target_seconds"] is None


def test_create_recent_takes_most_recent():
    headers, uid = _user("wp_recent")
    ids = _tactics(uid, 30)
    r = _make(headers, source="recent", size=25)
    assert r.status_code == 200, r.text
    assert r.json()["positions"] == 25
    assert r.json()["name"] == "25 most recent"
    con = _con()
    try:
        got = {row[0] for row in con.execute(
            "SELECT tactic_id FROM woodpecker_set_items WHERE set_id = ?", (r.json()["id"],))}
    finally:
        con.close()
    # Game i is played later for larger i (days 1..28, then hour 1 of days 1..2)
    newest = sorted(ids, key=lambda t: (ids.index(t) % 28 + 1, ids.index(t) // 28))[-25:]
    assert got == set(newest)


def test_too_few_is_400():
    headers, uid = _user("wp_few")
    _tactics(uid, 8)
    r = _make(headers, source="recent", size=25)
    assert r.status_code == 400
    assert "8" in r.json()["detail"]


def test_bad_size_is_422():
    headers, uid = _user("wp_size")
    assert _make(headers, source="recent", size=30).status_code == 422


def test_second_active_set_is_409():
    headers, uid = _user("wp_twice")
    _tactics(uid, 12)
    first = _make(headers, source="recent", size=25)
    assert first.status_code == 200
    assert _make(headers, source="recent", size=25).status_code == 409
    stopped = client.post(f"/api/woodpecker/sets/{first.json()['id']}/stop", headers=headers)
    assert stopped.json()["status"] == "stopped"
    assert stopped.json()["finished_at"] is not None
    assert _make(headers, source="recent", size=25).status_code == 200
    sets = client.get("/api/woodpecker/sets", headers=headers).json()
    assert [s["status"] for s in sets] == ["active", "stopped"]


def test_card_type_from_outcome():
    headers, uid = _user("wp_types")
    _tactics(uid, 6, outcome="missed")
    _tactics(uid, 6, outcome="allowed", prefix="al")
    sid = _make(headers, source="recent", size=25).json()["id"]
    con = _con()
    try:
        rows = con.execute(
            "SELECT t.outcome, i.card_type FROM woodpecker_set_items i"
            " JOIN tactics t ON t.id = i.tactic_id WHERE i.set_id = ?", (sid,)).fetchall()
    finally:
        con.close()
    assert {(o, c) for o, c in rows} == {("missed", "find"), ("allowed", "spot")}
    seen = set()
    for _ in range(12):
        nxt = client.get(f"/api/woodpecker/sets/{sid}/next", headers=headers).json()
        practice = nxt["practice"]
        seen.add(practice["card_type"])
        if practice["card_type"] == "spot":
            assert practice["trainee_color"] == "black"
            board = chess.Board(FEN)
            board.push_uci("e2e3")
            assert practice["start_fen"] == board.fen()
        else:
            assert practice["trainee_color"] == "white"
            assert practice["start_fen"] == FEN
        assert all(m["card_id"] is None for m in practice["moves"])
        client.post(f"/api/woodpecker/sets/{sid}/attempts", json={
            "item_id": nxt["item_id"], "cycle": 1, "correct": True, "seconds": 5}, headers=headers)
    assert seen == {"find", "spot"}


def _sm2_snapshot():
    con = _con()
    try:
        return (
            con.execute("SELECT COUNT(*), MAX(due_at), SUM(repetitions) FROM review_cards").fetchone(),
            con.execute("SELECT COUNT(*) FROM review_logs").fetchone(),
        )
    finally:
        con.close()


def test_making_and_drilling_never_touches_sm2():
    headers, uid = _user("wp_sm2")
    tids = _tactics(uid, 12)
    con = _con()
    try:
        for tid in tids[:3]:
            con.execute(
                "INSERT INTO review_cards (user_id, kind, tactic_id, card_type, step, ease,"
                " interval_days, repetitions, lapses, due_at)"
                " VALUES (?, 'tactic', ?, 'find', 0, 2.5, 0, 0, 0, '2026-01-01 00:00:00')",
                (uid, tid))
        con.commit()
    finally:
        con.close()
    before = _sm2_snapshot()
    sid = _make(headers, source="recent", size=25).json()["id"]
    _drill_cycle(headers, sid, correct=lambda i: i % 2 == 0)
    assert _sm2_snapshot() == before


def test_cycle_runs_every_position_once():
    headers, uid = _user("wp_cycle")
    _tactics(uid, 12)
    sid = _make(headers, source="recent", size=25).json()["id"]
    served, last = _drill_cycle(headers, sid, seconds=7)
    assert len(served) == 12 and len(set(served)) == 12
    assert client.get(f"/api/woodpecker/sets/{sid}/next", headers=headers).json() is None
    body = last.json()
    assert body["cycle_end"]["cycle"] == 1
    assert body["cycle_end"]["positions"] == 12
    assert body["cycle_end"]["total_seconds"] == 84
    assert len(body["cycle_end"]["slowest"]) == 5
    assert body["cycle_end"]["slowest"][0]["san"] == "Nc7+"
    assert body["set"]["cycle_complete"] is True
    detail = client.get(f"/api/woodpecker/sets/{sid}", headers=headers).json()
    assert [c["cycle"] for c in detail["cycles"]] == [1]


def test_attempt_is_idempotent():
    headers, uid = _user("wp_idem")
    _tactics(uid, 10)
    sid = _make(headers, source="recent", size=25).json()["id"]
    served = []
    ends = 0
    for _ in range(10):
        nxt = client.get(f"/api/woodpecker/sets/{sid}/next", headers=headers).json()
        served.append(nxt["item_id"])
        body = {"item_id": nxt["item_id"], "cycle": 1, "correct": True, "seconds": 3}
        for _ in range(2):
            r = client.post(f"/api/woodpecker/sets/{sid}/attempts", json=body, headers=headers)
            assert r.status_code == 200
            ends += r.json()["cycle_end"] is not None
    assert ends == 1
    con = _con()
    try:
        n = con.execute("SELECT COUNT(*) FROM woodpecker_attempts WHERE set_id = ?", (sid,)).fetchone()[0]
    finally:
        con.close()
    assert n == 10


def test_old_cycle_attempt_is_409():
    headers, uid = _user("wp_old")
    _tactics(uid, 10)
    sid = _make(headers, source="recent", size=25).json()["id"]
    served, _ = _drill_cycle(headers, sid, correct=lambda i: False)
    assert client.post(f"/api/woodpecker/sets/{sid}/next-cycle", headers=headers).status_code == 200
    r = client.post(f"/api/woodpecker/sets/{sid}/attempts", json={
        "item_id": served[0], "cycle": 1, "correct": True, "seconds": 3}, headers=headers)
    assert r.status_code == 409


def test_next_cycle_needs_complete_cycle():
    headers, uid = _user("wp_next")
    _tactics(uid, 12)
    sid = _make(headers, source="recent", size=25).json()["id"]
    assert client.post(f"/api/woodpecker/sets/{sid}/next-cycle", headers=headers).status_code == 409
    first, _ = _drill_cycle(headers, sid, correct=lambda i: False)
    r = client.post(f"/api/woodpecker/sets/{sid}/next-cycle", headers=headers)
    assert r.status_code == 200 and r.json()["cycle"] == 2
    assert r.json()["done_in_cycle"] == 0 and r.json()["cycle_complete"] is False
    second, _ = _drill_cycle(headers, sid, correct=lambda i: False)
    assert sorted(first) == sorted(second)
    assert first != second
    detail = client.get(f"/api/woodpecker/sets/{sid}", headers=headers).json()
    assert [c["cycle"] for c in detail["cycles"]] == [1, 2]


def test_done_rule():
    headers, uid = _user("wp_done")
    _tactics(uid, 12)
    sid = _make(headers, source="recent", size=25).json()["id"]
    _, last = _drill_cycle(headers, sid, correct=lambda i: i != 0, seconds=8)
    assert last.json()["set"]["status"] == "done"
    assert last.json()["set"]["finished_at"] is not None
    assert client.post(f"/api/woodpecker/sets/{sid}/next-cycle", headers=headers).status_code == 409

    sid = _make(headers, source="recent", size=25).json()["id"]
    _, last = _drill_cycle(headers, sid, correct=lambda i: i > 1, seconds=8)
    assert last.json()["set"]["status"] == "active"
    r = client.post(f"/api/woodpecker/sets/{sid}/next-cycle", headers=headers).json()
    assert r["target_seconds"] == 48
    assert r["last_cycle"]["cycle"] == 1


def test_unreplayable_item_is_skipped():
    headers, uid = _user("wp_skip")
    _tactics(uid, 11)
    bad = _tactic(uid, _game(uid, "wp_skip_bad", "2026-11-30 23:00:00"), line=BAD_LINE)
    sid = _make(headers, source="recent", size=25).json()["id"]
    con = _con()
    try:
        bad_item = con.execute("SELECT id FROM woodpecker_set_items WHERE tactic_id = ?",
                               (bad,)).fetchone()[0]
    finally:
        con.close()
    served, last = _drill_cycle(headers, sid)
    assert bad_item not in served
    assert len(served) == 11
    assert last.json()["cycle_end"]["positions"] == 11
    assert last.json()["set"]["positions"] == 11
    con = _con()
    try:
        assert con.execute("SELECT skip FROM woodpecker_set_items WHERE id = ?",
                           (bad_item,)).fetchone()[0] == 1
    finally:
        con.close()


def test_other_users_set_is_404():
    headers, uid = _user("wp_owner")
    _tactics(uid, 10)
    sid = _make(headers, source="recent", size=25).json()["id"]
    other, _ = _user("wp_other")
    assert client.get(f"/api/woodpecker/sets/{sid}", headers=other).status_code == 404
    assert client.get(f"/api/woodpecker/sets/{sid}/next", headers=other).status_code == 404
    assert client.post(f"/api/woodpecker/sets/{sid}/stop", headers=other).status_code == 404


def test_woodpecker_board_has_no_review_history():
    headers, uid = _user("wp_history")
    _tactics(uid, 12)
    sid = _make(headers, source="recent", size=25).json()["id"]
    nxt = client.get(f"/api/woodpecker/sets/{sid}/next", headers=headers).json()
    assert nxt["practice"]["history"] is None
