"""Repertoire moves know their course (course-openings.md, task 1)."""
import sqlite3
from datetime import datetime

import chess
import pytest
from sqlalchemy.ext.asyncio import create_async_engine

from app import db as app_db
from app.db import Base
from app.services.repertoire_service import CourseRef, course_of, course_ref
from tests.conftest import _TEST_DB
from tests.helpers import make_user, user_id
from tests.test_course_steps import VIENNA, _course, _play, engine, explorer  # noqa: F401
from tests.test_migrations import _describe


def keys(*sans):
    """The positions along a line: the start, then after each move."""
    board = chess.Board()
    out = [board.epd()]
    for san in sans:
        board.push_san(san)
        out.append(board.epd())
    return out


ITALIAN = course_ref(1, datetime(2026, 11, 1), ["e2e4", "e7e5", "g1f3", "b8c6", "f1c4"], 5)
VIENNA_REF = course_ref(2, datetime(2026, 11, 2), VIENNA, 3)


def test_course_of_entry_on_line():
    # A move deep in the Italian: the Italian's entry position is on its line
    line = keys("e4", "e5", "Nf3", "Nc6", "Bc4", "Bc5")
    assert course_of(line, [ITALIAN, VIENNA_REF]) == 1
    line = keys("e4", "e5", "Nc3", "Nf6")
    assert course_of(line, [ITALIAN, VIENNA_REF]) == 2


def test_course_of_spine_prefix():
    # 2.Nf3, played before the Italian's entry: its spine has it
    line = keys("e4", "e5")
    assert line[-1] in ITALIAN.spine_keys
    elsewhere = CourseRef(2, datetime(2026, 10, 1), keys("d4")[-1], frozenset())
    assert course_of(line, [elsewhere, ITALIAN]) == 1


def test_course_of_tie_oldest():
    # 1.e4 is on both spines: the oldest course has it
    line = keys()
    assert course_of(line, [VIENNA_REF, ITALIAN]) == 1
    newer_italian = CourseRef(3, datetime(2026, 12, 1), ITALIAN.entry_key, ITALIAN.spine_keys)
    assert course_of(keys("e4", "e5", "Nf3", "Nc6", "Bc4", "Bc5"),
                     [newer_italian, ITALIAN]) == 1


def test_course_of_none():
    assert course_of(keys("d4", "d5"), [ITALIAN, VIENNA_REF]) is None
    assert course_of(keys("e4"), []) is None
    assert course_of([], [ITALIAN]) is None


def _course_ids(h):
    con = sqlite3.connect(str(_TEST_DB))
    try:
        return con.execute(
            "SELECT move_uci, course_id FROM repertoire_moves WHERE user_id = ? ORDER BY id",
            (user_id(h),),
        ).fetchall()
    finally:
        con.close()


def test_new_course_move_has_course_id(explorer):  # noqa: F811
    h = make_user("cm_play", lichess_token="lio_cm1")
    cid = _course(h)
    assert _play(h, cid, [], "e2e4").status_code == 200
    assert _play(h, cid, ["e2e4", "e7e5"], "b1c3").status_code == 200
    assert _course_ids(h) == [("e2e4", cid), ("b1c3", cid)]


# --- the backfill, on a database from before course_id ------------------------

OLD_REPERTOIRE_MOVES_DDL = """
CREATE TABLE repertoire_moves (
    id INTEGER NOT NULL,
    user_id INTEGER NOT NULL,
    color VARCHAR(5) NOT NULL,
    position_key VARCHAR(100) NOT NULL,
    move_uci VARCHAR(8) NOT NULL,
    move_san VARCHAR(12) NOT NULL,
    parent_key VARCHAR(100),
    source VARCHAR(10) NOT NULL,
    created_at DATETIME NOT NULL,
    PRIMARY KEY (id),
    UNIQUE (user_id, color, position_key),
    FOREIGN KEY(user_id) REFERENCES users (id)
)
"""


@pytest.fixture
def temp_engine(tmp_path, monkeypatch):
    temp = create_async_engine(f"sqlite+aiosqlite:///{tmp_path / 'membership.db'}")
    monkeypatch.setattr(app_db, "engine", temp)
    yield temp


def _move_rows(sans, color, source, start_id):
    """(id, color, key, uci, san, parent_key, source) for the user's moves along a line."""
    board = chess.Board()
    user_turn = chess.WHITE if color == "white" else chess.BLACK
    rows, parent, i = [], None, start_id
    for san in sans:
        move = board.parse_san(san)
        if board.turn == user_turn:
            rows.append((i, color, board.epd(), move.uci(), san, parent, source))
            parent = board.epd()
            i += 1
        board.push(move)
    return rows


@pytest.mark.asyncio
async def test_backfill_course_ids(temp_engine, tmp_path):
    async with temp_engine.begin() as conn:
        tables = [t for name, t in Base.metadata.tables.items() if name != "repertoire_moves"]
        await conn.run_sync(lambda c: Base.metadata.create_all(c, tables=tables))
        await conn.exec_driver_sql(OLD_REPERTOIRE_MOVES_DDL)
        await conn.exec_driver_sql(
            "CREATE INDEX ix_repertoire_moves_user_id ON repertoire_moves (user_id)")
        await conn.exec_driver_sql(
            "INSERT INTO users (id, username, auth_provider, provider_user_id,"
            " sync_game_types, sync_days_back, max_new_per_day, created_at, is_owner)"
            " VALUES (5, 'Kim', 'lichess', 'kim', '[]', 7, 10, '2026-11-01', 0)")
        # The Italian (White, older) and the Caro-Kann (Black)
        for cid, color, name, spine, entry, created in (
            (11, "white", "Italian Game", "e2e4 e7e5 g1f3 b8c6 f1c4", 5, "2026-11-01"),
            (12, "black", "Caro-Kann Defense", "e2e4 c7c6", 2, "2026-11-02"),
        ):
            await conn.exec_driver_sql(
                "INSERT INTO opening_courses (id, user_id, color, name, eco, spine_uci,"
                " entry_ply, depth, created_at, drill_clean)"
                f" VALUES ({cid}, 5, '{color}', '{name}', 'C50', '{spine}', {entry}, 8,"
                f" '{created}', 0)")
        rows = (
            # ids 1-4: e4, Nf3, Bc4, c3
            _move_rows(["e4", "e5", "Nf3", "Nc6", "Bc4", "Bc5", "c3"], "white", "course", 1)
            # ids 11-12: 2.Nc3 and 3.Nf3 against the Sicilian, under 1.e4: no course's line
            + _move_rows(["e4", "c5", "Nc3", "Nc6", "Nf3"], "white", "course", 10)[1:]
            # id 21: a builder move
            + _move_rows(["e4", "e6", "d4"], "white", "manual", 20)[1:]
            # ids 30-31: the Caro-Kann's c6 (on its spine) and d5 (past its entry)
            + _move_rows(["e4", "c6", "d4", "d5"], "black", "course", 30)
            # ids 40-41: moves accepted from games
            + _move_rows(["d4", "Nf6", "c4", "e6"], "black", "games", 40)
        )
        for row in rows:
            await conn.exec_driver_sql(
                "INSERT INTO repertoire_moves (id, user_id, color, position_key, move_uci,"
                " move_san, parent_key, source, created_at)"
                " VALUES (?, 5, ?, ?, ?, ?, ?, ?, '2026-11-03')", row)

    await app_db.create_tables()

    async def course_ids():
        async with temp_engine.connect() as conn:
            return dict((await conn.exec_driver_sql(
                "SELECT id, course_id FROM repertoire_moves ORDER BY id")).fetchall())

    got = await course_ids()
    # The Italian's moves, 1.e4 included (on its spine); the Sicilian branch reaches
    # no course's entry; Black's moves go to the Caro-Kann only (the Italian's spine
    # passes 1.e4's position too, but it's White's); builder and games moves stay null
    assert got == {1: 11, 2: 11, 3: 11, 4: 11, 11: None, 12: None, 21: None,
                   30: 12, 31: 12, 40: None, 41: None}

    await app_db.create_tables()  # again: nothing changes
    assert await course_ids() == got

    # The migrated table matches a fresh one
    fresh = create_async_engine(f"sqlite+aiosqlite:///{tmp_path / 'fresh.db'}")
    async with fresh.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)
    try:
        assert (await _describe(temp_engine, "repertoire_moves")
                == await _describe(fresh, "repertoire_moves"))
    finally:
        await fresh.dispose()


def test_course_move_takes_over_a_hidden_row(explorer):  # noqa: F811
    # The old builder saved 1.d4 at the start: hidden, so the course's 1.e4 replaces it
    from tests.test_repertoire_api import _hidden_line
    h = make_user("cm_hidden", lichess_token="lio_cm2")
    _hidden_line(h, "white", ["d4"])
    cid = _course(h)
    assert _play(h, cid, [], "e2e4").status_code == 200
    assert _course_ids(h) == [("e2e4", cid)]


# --- a course's moves are reached through its own moves -----------------------
# Before course_id, a course taught builder moves it found in the repertoire;
# the backfill only claimed "course" rows, so such a move was hidden while the
# course moves below it stayed trained, cut off from the start
# (1.e4 d5 2.exd5 Nf6, 2026-12-04).

def _rows(color, lines):
    """{key: uci} and {key: course_id} for (sans, course_id) lines of user moves."""
    moves, courses = {}, {}
    for sans, course_ids in lines:
        for (_, _, key, uci, _, _, _), cid in zip(_move_rows(sans, color, "x", 0), course_ids,
                                                 strict=True):
            moves[key], courses[key] = uci, cid
    return moves, courses


SCANDI = ["e4", "d5", "exd5", "Nf6", "d4", "Nxd5"]


def test_hidden_ancestors_of_course_moves():
    from app.services.repertoire_service import hidden_ancestors
    # d5 and Nf6 hidden (builder), Nxd5 the course's; 1.d4 Nf6 hidden, nothing below
    moves, courses = _rows("black", [(SCANDI, [None, None, 2]), (["d4", "Nf6"], [None])])
    adopt = hidden_ancestors("black", moves, courses)
    assert adopt == {keys("e4")[1]: 2, keys("e4", "d5", "exd5")[3]: 2}


def test_hidden_ancestors_oldest_course_first():
    from app.services.repertoire_service import hidden_ancestors
    moves, courses = _rows("black", [
        (["e4", "d5", "exd5", "Qxd5"], [None, 7]),
        (["e4", "d5", "Nc3", "d4"], [None, 3]),
    ])
    assert hidden_ancestors("black", moves, courses) == {keys("e4")[1]: 3}


def test_cut_off_course_moves():
    from app.services.repertoire_service import cut_off
    moves, courses = _rows("black", [(SCANDI, [2, None, 2])])
    assert cut_off("black", moves, courses) == [keys(*SCANDI[:5])[5]]
    courses[keys("e4", "d5", "exd5")[3]] = 2
    assert cut_off("black", moves, courses) == []


@pytest.mark.asyncio
async def test_migration_adopts_hidden_ancestors(temp_engine):
    async with temp_engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)
        await conn.exec_driver_sql(
            "INSERT INTO users (id, username, auth_provider, provider_user_id,"
            " sync_game_types, sync_days_back, max_new_per_day, created_at, is_owner)"
            " VALUES (5, 'Kim', 'lichess', 'kim', '[]', 7, 10, '2026-11-01', 0)")
        await conn.exec_driver_sql(
            "INSERT INTO opening_courses (id, user_id, color, name, eco, spine_uci,"
            " entry_ply, depth, created_at, drill_clean)"
            " VALUES (2, 5, 'black', 'Scandinavian Defense', 'B01', 'e2e4 d7d5', 2, 10,"
            " '2026-11-29', 0)")
        # ids 1-3: d5, Nf6 (builder), Nxd5 (the course's); id 10: 1.d4 Nf6 (builder)
        rows = (_move_rows(SCANDI, "black", "manual", 1)
                + _move_rows(["d4", "Nf6"], "black", "manual", 10))
        for row in rows:
            await conn.exec_driver_sql(
                "INSERT INTO repertoire_moves (id, user_id, color, position_key, move_uci,"
                " move_san, parent_key, source, created_at, course_id)"
                " VALUES (?, 5, ?, ?, ?, ?, ?, ?, '2026-11-28', NULL)", row)
        await conn.exec_driver_sql(
            "UPDATE repertoire_moves SET source = 'course', course_id = 2 WHERE id = 3")

    await app_db.create_tables()

    async def course_ids():
        async with temp_engine.connect() as conn:
            return dict((await conn.exec_driver_sql(
                "SELECT id, course_id FROM repertoire_moves ORDER BY id")).fetchall())

    assert await course_ids() == {1: 2, 2: 2, 3: 2, 10: None}
    await app_db.create_tables()  # again: nothing changes
    assert await course_ids() == {1: 2, 2: 2, 3: 2, 10: None}
