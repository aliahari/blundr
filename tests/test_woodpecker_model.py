"""Phase 3 F3, task 1: Woodpecker tables, the one-active-set index, settings
(specs/features/03-tactics/woodpecker.md)."""
import sqlite3

import pytest

from app.config import settings
from tests.conftest import client  # noqa: F401  (the app made the tables)
from tests.helpers import make_user, user_id
from tests.test_blundr_features import _TEST_DB_PATH


def _con():
    return sqlite3.connect(str(_TEST_DB_PATH))


def _columns(table: str) -> set[str]:
    con = _con()
    try:
        return {row[1] for row in con.execute(f"PRAGMA table_info({table})")}
    finally:
        con.close()


def _set(con, uid: int, status: str) -> int:
    cur = con.execute(
        "INSERT INTO woodpecker_sets (user_id, name, source, source_month, size, status, cycle,"
        " created_at) VALUES (?, 'x', 'recent', NULL, 50, ?, 1, '2026-12-01 00:00:00')",
        (uid, status),
    )
    return cur.lastrowid


def test_tables_exist():
    assert {"id", "user_id", "name", "source", "source_month", "size", "status", "cycle",
            "created_at", "finished_at"} <= _columns("woodpecker_sets")
    assert {"id", "set_id", "kind", "tactic_id", "card_type", "position",
            "skip"} <= _columns("woodpecker_set_items")
    assert {"id", "user_id", "set_id", "item_id", "cycle", "correct", "seconds",
            "attempted_at"} <= _columns("woodpecker_attempts")


def test_one_active_set_per_user_index():
    a = user_id(make_user("wp_model_a"))
    b = user_id(make_user("wp_model_b"))
    con = _con()
    try:
        _set(con, a, "active")
        _set(con, a, "done")
        _set(con, b, "active")
        with pytest.raises(sqlite3.IntegrityError):
            _set(con, a, "active")
    finally:
        con.rollback()
        con.close()


def test_attempt_unique_per_cycle():
    uid = user_id(make_user("wp_model_c"))
    con = _con()
    try:
        sid = _set(con, uid, "stopped")
        item = con.execute(
            "INSERT INTO woodpecker_set_items (set_id, kind, tactic_id, card_type, position, skip)"
            " VALUES (?, 'tactic', NULL, 'find', 0, 0)", (sid,),
        ).lastrowid

        def attempt(cycle: int):
            con.execute(
                "INSERT INTO woodpecker_attempts (user_id, set_id, item_id, cycle, correct,"
                " seconds, attempted_at) VALUES (?, ?, ?, ?, 1, 5.0, '2026-12-01 00:00:00')",
                (uid, sid, item, cycle),
            )

        attempt(1)
        attempt(2)
        with pytest.raises(sqlite3.IntegrityError):
            attempt(1)
    finally:
        con.rollback()
        con.close()


def test_settings_defaults():
    assert settings.WOODPECKER_DONE_SECONDS == 10.0
    assert settings.WOODPECKER_DONE_ACCURACY == 0.9
