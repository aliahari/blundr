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


def set_line(headers: dict[str, str], color: str, sans: list[str],
             course_name: str = "Test course") -> int:
    """Make the user's moves along a line (SAN from the start) course moves, as a
    course teaching them would: each row with `course_name`'s course (made if
    missing, with this line as its spine) and an opening card (new). A different move already at a position is
    replaced (its cards go); positions the repertoire no longer reaches are
    removed. Returns the course id."""
    import chess

    from app.services.repertoire_service import reachable

    uid = user_id(headers)
    con = sqlite3.connect(str(_TEST_DB))
    try:
        now = datetime.utcnow().isoformat(" ")
        row = con.execute("SELECT id FROM opening_courses WHERE user_id = ? AND color = ?"
                          " AND name = ?", (uid, color, course_name)).fetchone()
        if row is None:
            # The course's spine is this first line, entered at its end
            spine_board = chess.Board()
            for san in sans:
                spine_board.push_san(san)
            spine = " ".join(m.uci() for m in spine_board.move_stack)
            course_id = con.execute(
                "INSERT INTO opening_courses (user_id, color, name, eco, spine_uci, entry_ply,"
                " depth, created_at, drill_clean) VALUES (?, ?, ?, 'A00', ?, ?, 20, ?, 0)",
                (uid, color, course_name, spine, len(sans), now)).lastrowid
        else:
            course_id = row[0]

        def drop(move_id):
            cards = [c for (c,) in con.execute(
                "SELECT id FROM review_cards WHERE repertoire_move_id = ?", (move_id,))]
            for c in cards:
                con.execute("DELETE FROM review_logs WHERE card_id = ?", (c,))
                con.execute("DELETE FROM review_cards WHERE id = ?", (c,))

        board = chess.Board()
        user_turn = chess.WHITE if color == "white" else chess.BLACK
        for san in sans:
            move = board.parse_san(san)
            if board.turn == user_turn:
                key = board.epd()
                existing = con.execute(
                    "SELECT id, move_uci FROM repertoire_moves WHERE user_id = ? AND color = ?"
                    " AND position_key = ?", (uid, color, key)).fetchone()
                if existing is not None and existing[1] == move.uci():
                    con.execute("UPDATE repertoire_moves SET course_id = COALESCE(course_id, ?),"
                                " source = 'course' WHERE id = ?", (course_id, existing[0]))
                else:
                    if existing is not None:
                        drop(existing[0])
                        con.execute("DELETE FROM repertoire_moves WHERE id = ?", (existing[0],))
                    move_id = con.execute(
                        "INSERT INTO repertoire_moves (user_id, color, position_key, move_uci,"
                        " move_san, source, course_id, created_at)"
                        " VALUES (?, ?, ?, ?, ?, 'course', ?, ?)",
                        (uid, color, key, move.uci(), san, course_id, now)).lastrowid
                    con.execute(
                        "INSERT INTO review_cards (user_id, kind, repertoire_move_id, card_type,"
                        " step, ease, interval_days, repetitions, lapses, due_at, created_at)"
                        " VALUES (?, 'opening', ?, 'play', 0, 2.5, 0, 0, 0, ?, ?)",
                        (uid, move_id, now, now))
            board.push(move)

        rows = con.execute("SELECT id, position_key, move_uci FROM repertoire_moves"
                           " WHERE user_id = ? AND color = ? AND course_id IS NOT NULL",
                           (uid, color)).fetchall()
        parents = reachable(color, {k: u for _, k, u in rows})
        for move_id, key, _ in rows:
            if key in parents:
                con.execute("UPDATE repertoire_moves SET parent_key = ? WHERE id = ?",
                            (parents[key], move_id))
            else:
                drop(move_id)
                con.execute("DELETE FROM repertoire_moves WHERE id = ?", (move_id,))
        con.commit()
    finally:
        con.close()
    return course_id


def key_after(*sans):
    """The position key after these moves (SAN from the start)."""
    import chess

    b = chess.Board()
    for s in sans:
        b.push_san(s)
    return b.epd()


def mv(uci, games):
    from app.services.explorer_service import ExplorerMove

    return ExplorerMove(uci=uci, san=uci, games=games, white=games // 2, draws=0,
                        black=games - games // 2)


class FakeExplorer:
    """Stands in for explorer_service.explorer_moves: `data` maps key -> moves."""

    def __init__(self, data, delay=0.0):
        self.data, self.delay, self.calls = data, delay, []

    async def __call__(self, db, http, *, user_id, token, key, band, timeout=None):
        import asyncio

        if token is None:
            return self.data.get(key) if key in self.data and self.delay == 0 else None
        self.calls.append(key)
        if self.delay:
            if timeout is not None and timeout < self.delay:  # as the real one: give up in time
                await asyncio.sleep(max(0.0, timeout))
                return None
            await asyncio.sleep(self.delay)
        return self.data.get(key)


class FakeBook:
    """Stands in for the masters book: `moves` maps key -> MasterMoves."""
    available = True

    def __init__(self, moves):
        self._moves = moves

    def moves(self, keys):
        return {k: self._moves[k] for k in keys if k in self._moves}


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
