"""
Test helpers: create users straight in the test database and sign them in
with a minted JWT, instead of going through a sign-in route.
"""
import sqlite3
from datetime import datetime

from app.services.auth_service import create_access_token
from app.services.lichess_auth import encrypt_token
from tests.conftest import _TEST_DB, client


def make_user(
    username: str, *, lichess_username: str | None = None, is_owner: bool = False,
    lichess_token: str | None = None, token_expires_at: datetime | None = None,
) -> dict[str, str]:
    """Insert a user and return auth headers for them. A lichess_token is
    stored encrypted, by default with a far-future expiry."""
    con = sqlite3.connect(str(_TEST_DB))
    try:
        cur = con.execute(
            "INSERT INTO users (username, lichess_username, sync_game_types,"
            " sync_days_back, max_new_per_day, created_at, is_owner)"
            " VALUES (?, ?, '[\"rapid\", \"blitz\"]', 7, 10, ?, ?)",
            (username, lichess_username or f"{username}_li", datetime.utcnow().isoformat(" "), int(is_owner)),
        )
        user_id = cur.lastrowid
        if lichess_token is not None:
            expires = token_expires_at or datetime(2099, 1, 1)
            con.execute(
                "UPDATE users SET lichess_token_enc = ?, lichess_token_expires_at = ? WHERE id = ?",
                (encrypt_token(lichess_token), expires.isoformat(" "), user_id),
            )
        con.commit()
    finally:
        con.close()
    return {"Authorization": f"Bearer {create_access_token(user_id)}"}


def user_id(headers: dict[str, str]) -> int:
    return client.get("/api/auth/me", headers=headers).json()["id"]


def set_line(headers: dict[str, str], color: str, sans: list[str]) -> dict:
    """Pick each of the user's moves along a line (SAN from the start), as the
    builder does one position at a time. Returns the last response body."""
    import chess

    board = chess.Board()
    user_turn = chess.WHITE if color == "white" else chess.BLACK
    body: dict = {}
    for san in sans:
        move = board.parse_san(san)
        if board.turn == user_turn:
            resp = client.put(f"/api/repertoire/{color}/position", headers=headers,
                              json={"position_key": board.epd(), "move_uci": move.uci()})
            assert resp.status_code == 200, resp.text
            body = resp.json()
        board.push(move)
    return body


def wait_until(check, timeout: float = 5.0):
    """Poll `check()` until it returns something truthy (background work, such
    as the deviation recheck after a pick, finishes on the app's own loop)."""
    import time

    deadline = time.monotonic() + timeout
    while True:
        result = check()
        if result or time.monotonic() > deadline:
            return result
        time.sleep(0.05)


def insert_tactic(cur, uid: int, game_id: int, ply: int, winner_steps: int = 1,
                  outcome: str = "allowed") -> int:
    """Insert a bare tactic row through a sqlite3 cursor, with a line of `winner_steps`
    trainee moves (placeholder moves: enough for the review queue, not for a payload)."""
    import json

    plies = []
    for i in range(winner_steps):
        if i:
            plies.append({"uci": "a7a6", "san": "a6", "accepted": None})
        plies.append({"uci": "e2e4", "san": "e4", "accepted": ["e2e4"]})
    cur.execute(
        "INSERT INTO tactics (user_id, game_id, ply, outcome, fen_before, played_uci, played_san,"
        " best_uci, best_san, eval_best_cp, eval_played_cp, line, avoid_moves, themes,"
        " explanation, detector_version, created_at)"
        " VALUES (?, ?, ?, ?, 'fen', 'e2e4', 'e4', 'd2d4', 'd4', 300, 0, ?, '[\"d2d4\"]', '[]',"
        " 'x', 1, '2026-01-01')",
        (uid, game_id, ply, outcome, json.dumps({"winner": "user", "plies": plies})),
    )
    return cur.lastrowid
