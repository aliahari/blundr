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
