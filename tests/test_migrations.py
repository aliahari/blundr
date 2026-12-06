"""
Migration tests for db.create_tables().

These run against their own temporary SQLite file, never the shared
tests/test_blundr.db, so the shared TestClient in conftest.py is untouched.
`app.db.engine` is swapped for an engine on the temp file for the duration
of each test — create_tables() looks the module-level name up at call time.
"""
from datetime import datetime

import pytest
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

from app import db as app_db
from app.db import Base
from app.models.db_models import AnalyzedGame, Blunder, ReviewLog, User

# review_cards exactly as production has it before Phase 1 (spec:
# specs/features/01-foundations/design.md, D1). Copied DDL, not the ORM
# model, because the model is what the migration changes.
OLD_REVIEW_CARDS_DDL = [
    """
    CREATE TABLE review_cards (
        id INTEGER NOT NULL,
        user_id INTEGER NOT NULL,
        blunder_id INTEGER NOT NULL,
        card_type VARCHAR(10) NOT NULL,
        ease FLOAT NOT NULL,
        interval_days FLOAT NOT NULL,
        repetitions INTEGER NOT NULL,
        lapses INTEGER NOT NULL,
        due_at DATETIME NOT NULL,
        last_reviewed_at DATETIME,
        PRIMARY KEY (id),
        UNIQUE (blunder_id, card_type),
        FOREIGN KEY(user_id) REFERENCES users (id),
        FOREIGN KEY(blunder_id) REFERENCES blunders (id)
    )
    """,
    "CREATE INDEX ix_review_cards_due_at ON review_cards (due_at)",
    "CREATE INDEX ix_review_cards_user_id ON review_cards (user_id)",
]

# Columns that exist both before and after the migration and must survive
# it byte-for-byte.
PRESERVED_COLUMNS = (
    "id, user_id, blunder_id, card_type, ease, interval_days, "
    "repetitions, lapses, due_at, last_reviewed_at"
)


async def _build_old_schema_db(engine) -> dict:
    """
    Create a pre-Phase-1 database: every table from the current metadata
    except review_cards, which gets the old DDL. Seed it with two users'
    worth of games, blunders, cards (one blunder with no punish card) and
    review logs. Returns the seeded ids for assertions.
    """
    other_tables = [t for name, t in Base.metadata.tables.items() if name != "review_cards"]
    async with engine.begin() as conn:
        await conn.run_sync(lambda c: Base.metadata.create_all(c, tables=other_tables))
        for stmt in OLD_REVIEW_CARDS_DDL:
            await conn.exec_driver_sql(stmt)

    session_factory = async_sessionmaker(engine, expire_on_commit=False)
    async with session_factory() as s:
        users = [
            User(username="alice"),
            User(username="bob"),
        ]
        s.add_all(users)
        await s.flush()

        blunders = []
        for i, user in enumerate(users):
            game = AnalyzedGame(
                user_id=user.id,
                lichess_game_id=f"game{i}",
                lichess_username=user.username,
                user_color="white",
                white_name=user.username,
                black_name="opponent",
                result="0-1",
                played_at=datetime(2026, 10, 1 + i, 12, 0),
            )
            s.add(game)
            await s.flush()
            for ply in (12, 25):
                b = Blunder(
                    user_id=user.id,
                    game_id=game.id,
                    ply=ply,
                    fen_before="8/8/8/8/8/8/8/K6k w - - 0 1",
                    move_played_uci="a1a2",
                    move_played_san="Ka2",
                    best_move_uci="a1b1",
                    best_move_san="Kb1",
                    eval_before_cp=100,
                    eval_after_cp=-400,
                    win_prob_drop=40.0,
                    # Distinct per blunder so the created_at backfill is
                    # checked against the right row, not just any blunder.
                    created_at=datetime(2026, 10, 1 + i, 13, ply),
                )
                s.add(b)
                blunders.append(b)
        await s.flush()
        await s.commit()

    # Cards via raw SQL — the ORM model no longer matches this table.
    # The last blunder gets only an avoid card (its blunder ended the game).
    card_rows = []
    for n, b in enumerate(blunders):
        types = ["avoid"] if n == len(blunders) - 1 else ["avoid", "punish"]
        for card_type in types:
            reviewed = n % 2 == 0
            card_rows.append((
                b.user_id, b.id, card_type,
                2.36 if reviewed else 2.5,
                6.0 if reviewed else 0.0,
                2 if reviewed else 0,
                1 if reviewed else 0,
                f"2026-11-{10 + n:02d} 08:30:00.000000",
                f"2026-11-0{1 + n} 08:30:00.000000" if reviewed else None,
            ))
    async with engine.begin() as conn:
        for row in card_rows:
            await conn.exec_driver_sql(
                "INSERT INTO review_cards (user_id, blunder_id, card_type, ease, "
                "interval_days, repetitions, lapses, due_at, last_reviewed_at) "
                "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
                row,
            )
        result = await conn.exec_driver_sql(
            "SELECT id, user_id FROM review_cards WHERE last_reviewed_at IS NOT NULL"
        )
        reviewed_cards = result.fetchall()

    async with session_factory() as s:
        for card_id, user_id in reviewed_cards:
            s.add(ReviewLog(user_id=user_id, card_id=card_id, grade="good"))
            s.add(ReviewLog(user_id=user_id, card_id=card_id, grade="again"))
        await s.commit()

    return {"blunder_ids": [b.id for b in blunders], "card_count": len(card_rows)}


async def _snapshot(engine) -> dict:
    """Everything the migration must leave unchanged, read with raw SQL."""
    async with engine.connect() as conn:
        cards = (await conn.exec_driver_sql(
            f"SELECT {PRESERVED_COLUMNS} FROM review_cards ORDER BY id"
        )).fetchall()
        logs = (await conn.exec_driver_sql(
            "SELECT id, user_id, card_id, grade, reviewed_at FROM review_logs ORDER BY id"
        )).fetchall()
    return {"cards": cards, "logs": logs}


async def _full_card_rows(engine) -> list:
    async with engine.connect() as conn:
        return (await conn.exec_driver_sql(
            "SELECT * FROM review_cards ORDER BY id"
        )).fetchall()


@pytest.fixture
def temp_engine(tmp_path, monkeypatch):
    """An engine on a fresh temp DB file, installed as app.db.engine."""
    engine = create_async_engine(f"sqlite+aiosqlite:///{tmp_path / 'migrate.db'}")
    monkeypatch.setattr(app_db, "engine", engine)
    yield engine


class TestReviewCardsRebuild:
    """Phase 1, task 1: the review_cards rebuild keeps every card and log (R1.2, R1.3)."""

    @pytest.mark.asyncio
    async def test_cards_and_logs_survive_unchanged(self, temp_engine):
        seeded = await _build_old_schema_db(temp_engine)
        before = await _snapshot(temp_engine)
        assert len(before["cards"]) == seeded["card_count"]

        await app_db.create_tables()

        after = await _snapshot(temp_engine)
        assert after["cards"] == before["cards"]
        assert after["logs"] == before["logs"]

    @pytest.mark.asyncio
    async def test_new_columns_are_backfilled(self, temp_engine):
        await _build_old_schema_db(temp_engine)

        await app_db.create_tables()

        async with temp_engine.connect() as conn:
            rows = (await conn.exec_driver_sql(
                "SELECT rc.kind, rc.step, rc.created_at, b.created_at "
                "FROM review_cards rc JOIN blunders b ON b.id = rc.blunder_id"
            )).fetchall()
            total = await conn.exec_driver_sql("SELECT COUNT(*) FROM review_cards")
            total = total.scalar()
        assert len(rows) == total  # every card still joins to its blunder
        for kind, step, card_created, blunder_created in rows:
            assert kind == "blunder"
            assert step == 0
            assert card_created == blunder_created

    @pytest.mark.asyncio
    async def test_logs_still_join_to_their_cards(self, temp_engine):
        await _build_old_schema_db(temp_engine)

        await app_db.create_tables()

        async with temp_engine.connect() as conn:
            orphans = (await conn.exec_driver_sql(
                "SELECT COUNT(*) FROM review_logs rl "
                "LEFT JOIN review_cards rc ON rc.id = rl.card_id WHERE rc.id IS NULL"
            )).scalar()
            fk_problems = (await conn.exec_driver_sql("PRAGMA foreign_key_check")).fetchall()
        assert orphans == 0
        assert fk_problems == []

    @pytest.mark.asyncio
    async def test_schema_after_rebuild(self, temp_engine):
        """blunder_id is nullable, indexes are back, and the unique key includes step."""
        seeded = await _build_old_schema_db(temp_engine)

        await app_db.create_tables()

        async with temp_engine.connect() as conn:
            columns = {
                row[1]: row for row in
                (await conn.exec_driver_sql("PRAGMA table_info(review_cards)")).fetchall()
            }
            indexes = {
                row[1] for row in
                (await conn.exec_driver_sql("PRAGMA index_list(review_cards)")).fetchall()
            }
        assert columns["blunder_id"][3] == 0  # notnull flag off
        assert {"kind", "step", "created_at"} <= columns.keys()
        assert {"ix_review_cards_user_id", "ix_review_cards_due_at"} <= indexes

        # Unique key is now (blunder_id, card_type, step): a second step of
        # the same card is allowed, a duplicate step is not.
        blunder_id = seeded["blunder_ids"][0]
        insert = (
            "INSERT INTO review_cards (user_id, kind, blunder_id, card_type, step, ease, "
            "interval_days, repetitions, lapses, due_at, created_at) "
            "VALUES (1, 'blunder', ?, 'avoid', ?, 2.5, 0, 0, 0, "
            "'2026-11-23 00:00:00.000000', '2026-11-23 00:00:00.000000')"
        )
        async with temp_engine.begin() as conn:
            await conn.exec_driver_sql(insert, (blunder_id, 1))
        with pytest.raises(Exception, match="UNIQUE"):
            async with temp_engine.begin() as conn:
                await conn.exec_driver_sql(insert, (blunder_id, 1))

    @pytest.mark.asyncio
    async def test_running_twice_changes_nothing(self, temp_engine):
        await _build_old_schema_db(temp_engine)

        await app_db.create_tables()
        once = await _full_card_rows(temp_engine)
        await app_db.create_tables()
        twice = await _full_card_rows(temp_engine)

        assert twice == once

    @pytest.mark.asyncio
    async def test_migrated_schema_matches_a_fresh_one(self, temp_engine, tmp_path):
        """A rebuilt table must look exactly like one create_all makes from the model."""
        await _build_old_schema_db(temp_engine)
        await app_db.create_tables()

        fresh = create_async_engine(f"sqlite+aiosqlite:///{tmp_path / 'fresh.db'}")
        async with fresh.begin() as conn:
            await conn.run_sync(Base.metadata.create_all)

        async def describe(engine):
            async with engine.connect() as conn:
                cols = (await conn.exec_driver_sql("PRAGMA table_info(review_cards)")).fetchall()
                idx = (await conn.exec_driver_sql("PRAGMA index_list(review_cards)")).fetchall()
                fks = (await conn.exec_driver_sql("PRAGMA foreign_key_list(review_cards)")).fetchall()
            # index_list's seq column depends on creation order; compare the rest
            return cols, sorted(row[1:] for row in idx), sorted(fks)

        assert await describe(temp_engine) == await describe(fresh)
        await fresh.dispose()


class TestAnalyzedGameMoveDataColumns:
    """Phase 1, task 6: move-data columns are added to existing databases (R3.4)."""

    @pytest.mark.asyncio
    async def test_columns_added_and_old_games_left_empty(self, temp_engine):
        await _build_old_schema_db(temp_engine)
        # The harness builds analyzed_games from the current model; take the
        # new columns back off to get the pre-task-6 table.
        async with temp_engine.begin() as conn:
            for col in ("positions", "user_moves", "speed", "initial_eval_cp"):
                await conn.exec_driver_sql(f"ALTER TABLE analyzed_games DROP COLUMN {col}")

        await app_db.create_tables()
        await app_db.create_tables()  # and again: must be a no-op

        async with temp_engine.connect() as conn:
            cols = {
                row[1] for row in
                (await conn.exec_driver_sql("PRAGMA table_info(analyzed_games)")).fetchall()
            }
            rows = (await conn.exec_driver_sql(
                "SELECT positions, user_moves, speed, initial_eval_cp FROM analyzed_games"
            )).fetchall()
        assert {"positions", "user_moves", "speed", "initial_eval_cp"} <= cols
        assert rows and all(row == (None, None, None, None) for row in rows)


# The three tables Phase 2 alters, exactly as production has them after
# Phase 1 (compiled from the models on main at b4711d9). The new Phase 2
# tables don't exist yet in that schema.
PHASE1_ALTERED_DDL = [
    """
    CREATE TABLE users (
        id INTEGER NOT NULL,
        username VARCHAR(50) NOT NULL,
        password_hash VARCHAR(128) NOT NULL,
        email VARCHAR(255),
        lichess_username VARCHAR(50),
        display_name VARCHAR(100),
        avatar_url VARCHAR(500),
        sync_game_types VARCHAR(200) NOT NULL,
        sync_days_back INTEGER NOT NULL,
        max_new_per_day INTEGER NOT NULL,
        last_synced_at DATETIME,
        created_at DATETIME NOT NULL,
        PRIMARY KEY (id)
    )
    """,
    "CREATE UNIQUE INDEX ix_users_email ON users (email)",
    "CREATE UNIQUE INDEX ix_users_username ON users (username)",
    """
    CREATE TABLE analyzed_games (
        id INTEGER NOT NULL,
        user_id INTEGER NOT NULL,
        lichess_game_id VARCHAR(16) NOT NULL,
        lichess_username VARCHAR(50) NOT NULL,
        user_color VARCHAR(5) NOT NULL,
        white_name VARCHAR(50) NOT NULL,
        black_name VARCHAR(50) NOT NULL,
        result VARCHAR(8) NOT NULL,
        played_at DATETIME NOT NULL,
        analyzed_at DATETIME NOT NULL,
        positions TEXT,
        user_moves INTEGER,
        speed VARCHAR(16),
        initial_eval_cp INTEGER,
        PRIMARY KEY (id),
        UNIQUE (user_id, lichess_game_id),
        FOREIGN KEY(user_id) REFERENCES users (id)
    )
    """,
    "CREATE INDEX ix_analyzed_games_lichess_game_id ON analyzed_games (lichess_game_id)",
    "CREATE INDEX ix_analyzed_games_user_id ON analyzed_games (user_id)",
    """
    CREATE TABLE review_cards (
        id INTEGER NOT NULL,
        user_id INTEGER NOT NULL,
        kind VARCHAR(20) DEFAULT 'blunder' NOT NULL,
        blunder_id INTEGER,
        card_type VARCHAR(20) NOT NULL,
        step INTEGER DEFAULT '0' NOT NULL,
        ease FLOAT NOT NULL,
        interval_days FLOAT NOT NULL,
        repetitions INTEGER NOT NULL,
        lapses INTEGER NOT NULL,
        due_at DATETIME NOT NULL,
        last_reviewed_at DATETIME,
        created_at DATETIME DEFAULT CURRENT_TIMESTAMP NOT NULL,
        PRIMARY KEY (id),
        UNIQUE (blunder_id, card_type, step),
        FOREIGN KEY(user_id) REFERENCES users (id),
        FOREIGN KEY(blunder_id) REFERENCES blunders (id)
    )
    """,
    "CREATE INDEX ix_review_cards_due_at ON review_cards (due_at)",
    "CREATE INDEX ix_review_cards_user_id ON review_cards (user_id)",
]

PHASE2_NEW_TABLES = {
    "repertoire_moves", "opening_explanations", "explanation_reports",
    "repertoire_deviations", "opening_names", "theory_moves",
    "explanation_batches", "explorer_cache",
}
PHASE2_ALTERED = ("users", "analyzed_games", "review_cards")


async def _build_phase1_schema_db(engine) -> None:
    """A database as it is after Phase 1: no Phase 2 tables or columns."""
    keep = [
        t for name, t in Base.metadata.tables.items()
        if name not in PHASE2_NEW_TABLES and name not in PHASE2_ALTERED
    ]
    async with engine.begin() as conn:
        for stmt in PHASE1_ALTERED_DDL:
            await conn.exec_driver_sql(stmt)
        await conn.run_sync(lambda c: Base.metadata.create_all(c, tables=keep))
        await conn.exec_driver_sql(
            "INSERT INTO users (username, password_hash, sync_game_types, sync_days_back,"
            " max_new_per_day, created_at) VALUES ('old', 'x', '[]', 7, 10, '2026-01-01')"
        )


async def _describe(engine, table: str):
    """Columns, explicitly created indexes (with their columns), and foreign keys."""
    async with engine.connect() as conn:
        cols = (await conn.exec_driver_sql(f"PRAGMA table_info({table})")).fetchall()
        index_rows = (await conn.exec_driver_sql(f"PRAGMA index_list({table})")).fetchall()
        indexes = {}
        for _, name, unique, origin, _partial in index_rows:
            if origin != "c":
                continue  # inline UNIQUE constraints: compared via the DDL, not by name
            index_cols = (await conn.exec_driver_sql(f"PRAGMA index_info({name})")).fetchall()
            indexes[name] = (unique, [c[2] for c in index_cols])
        fks = (await conn.exec_driver_sql(f"PRAGMA foreign_key_list({table})")).fetchall()
    return cols, indexes, sorted(fk[2:] for fk in fks)


class TestPhase2Schema:
    """Phase 2, task 3: the Phase 2 tables and columns reach existing databases."""

    @pytest.mark.asyncio
    async def test_new_tables_and_columns_added(self, temp_engine):
        await _build_phase1_schema_db(temp_engine)

        await app_db.create_tables()

        async with temp_engine.connect() as conn:
            tables = {
                r[0] for r in (await conn.exec_driver_sql(
                    "SELECT name FROM sqlite_master WHERE type = 'table'"
                )).fetchall()
            }
            owner = (await conn.exec_driver_sql("SELECT is_owner FROM users")).scalar()
        assert PHASE2_NEW_TABLES <= tables
        cols = {t: {c[1] for c in (await _describe(temp_engine, t))[0]} for t in PHASE2_ALTERED}
        assert {"repertoire_move_id", "repertoire_deviation_id"} <= cols["review_cards"]
        assert {"repertoire_exit_ply", "repertoire_checked_at", "repertoire_plies"} <= cols["analyzed_games"]
        assert "is_owner" in cols["users"]
        # The old password account is then removed by the Lichess sign-in migration
        assert owner is None

    @pytest.mark.asyncio
    async def test_migrated_tables_match_fresh_ones(self, temp_engine, tmp_path):
        await _build_phase1_schema_db(temp_engine)
        await app_db.create_tables()

        fresh = create_async_engine(f"sqlite+aiosqlite:///{tmp_path / 'fresh2.db'}")
        async with fresh.begin() as conn:
            await conn.run_sync(Base.metadata.create_all)
        try:
            for table in PHASE2_ALTERED:
                assert await _describe(temp_engine, table) == await _describe(fresh, table), table
        finally:
            await fresh.dispose()

    @pytest.mark.asyncio
    async def test_running_twice_changes_nothing(self, temp_engine):
        await _build_phase1_schema_db(temp_engine)

        async def schema():
            async with temp_engine.connect() as conn:
                return (await conn.exec_driver_sql(
                    "SELECT type, name, sql FROM sqlite_master ORDER BY type, name"
                )).fetchall()

        await app_db.create_tables()
        once = await schema()
        await app_db.create_tables()
        assert await schema() == once

    @pytest.mark.asyncio
    async def test_opening_cards_unique_per_position_and_step(self, temp_engine):
        await _build_phase1_schema_db(temp_engine)
        await app_db.create_tables()

        insert = (
            "INSERT INTO review_cards (user_id, kind, repertoire_move_id, card_type, step, ease,"
            " interval_days, repetitions, lapses, due_at)"
            " VALUES (1, 'opening', 5, 'play', 0, 2.5, 0, 0, 0, '2026-11-23')"
        )
        async with temp_engine.begin() as conn:
            await conn.exec_driver_sql(insert)
        with pytest.raises(Exception, match="UNIQUE"):
            async with temp_engine.begin() as conn:
                await conn.exec_driver_sql(insert)


# --- Sign in with Lichess: removing password accounts ----------------------

# users and password_reset_tokens as production has them before Lichess
# sign-in (copied DDL: the ORM models are what the migration changes).
OLD_USERS_DDL = [
    """
    CREATE TABLE users (
        id INTEGER NOT NULL,
        username VARCHAR(50) NOT NULL,
        password_hash VARCHAR(128) NOT NULL,
        email VARCHAR(255),
        lichess_username VARCHAR(50),
        display_name VARCHAR(100),
        avatar_url VARCHAR(500),
        sync_game_types VARCHAR(200) NOT NULL,
        sync_days_back INTEGER NOT NULL,
        max_new_per_day INTEGER NOT NULL,
        last_synced_at DATETIME,
        created_at DATETIME NOT NULL,
        is_owner BOOLEAN DEFAULT '0' NOT NULL,
        PRIMARY KEY (id)
    )
    """,
    "CREATE UNIQUE INDEX ix_users_email ON users (email)",
    "CREATE UNIQUE INDEX ix_users_username ON users (username)",
    """
    CREATE TABLE password_reset_tokens (
        id INTEGER NOT NULL,
        user_id INTEGER NOT NULL,
        token VARCHAR(64) NOT NULL,
        expires_at DATETIME NOT NULL,
        used_at DATETIME,
        created_at DATETIME NOT NULL,
        PRIMARY KEY (id),
        FOREIGN KEY(user_id) REFERENCES users (id)
    )
    """,
]

SHARED_TABLES = ("engine_lines", "opening_explanations", "explorer_cache")


async def _build_password_accounts_db(engine) -> None:
    from app.models.db_models import (
        EngineLine,
        ExplanationReport,
        ExplorerCache,
        OpeningExplanation,
        RepertoireDeviation,
        RepertoireMove,
        new_review_card,
    )
    skip = {"users", "password_reset_tokens"}
    other = [t for name, t in Base.metadata.tables.items() if name not in skip]
    async with engine.begin() as conn:
        for stmt in OLD_USERS_DDL:
            await conn.exec_driver_sql(stmt)
        await conn.run_sync(lambda c: Base.metadata.create_all(c, tables=other))
        for uid, name in ((1, "alice"), (2, "bob")):
            await conn.exec_driver_sql(
                "INSERT INTO users (id, username, password_hash, email, sync_game_types,"
                " sync_days_back, max_new_per_day, created_at, is_owner)"
                f" VALUES ({uid}, '{name}', 'x', '{name}@example.com', '[]', 7, 10,"
                " '2026-10-01 00:00:00', 0)")
            await conn.exec_driver_sql(
                "INSERT INTO password_reset_tokens (user_id, token, expires_at, created_at)"
                f" VALUES ({uid}, 'tok{uid}', '2026-12-01 00:00:00', '2026-11-01 00:00:00')")

    session_factory = async_sessionmaker(engine, expire_on_commit=False)
    async with session_factory() as s:
        expl = OpeningExplanation(position_key="k", move_uci="e2e4", source="claude", body="{}",
                                  report_count=2)
        s.add_all([expl, EngineLine(position_key="k", depth=20, body="[]"),
                   ExplorerCache(position_key="k", rating_band="b", body="{}")])
        await s.flush()
        for uid in (1, 2):
            game = AnalyzedGame(
                user_id=uid, lichess_game_id=f"g{uid}", lichess_username="x", user_color="white",
                white_name="x", black_name="y", result="1-0", played_at=datetime(2026, 10, 1))
            s.add(game)
            await s.flush()
            blunder = Blunder(
                user_id=uid, game_id=game.id, ply=12, fen_before="8/8/8/8/8/8/8/K6k w - - 0 1",
                move_played_uci="a1a2", move_played_san="Ka2", best_move_uci="a1b1",
                best_move_san="Kb1", eval_before_cp=100, eval_after_cp=-400, win_prob_drop=40.0)
            move = RepertoireMove(user_id=uid, color="white", position_key=f"p{uid}",
                                  move_uci="e2e4", move_san="e4", source="manual")
            s.add_all([blunder, move])
            await s.flush()
            card = new_review_card(user_id=uid, kind="blunder", card_type="avoid",
                                   blunder_id=blunder.id)
            s.add(card)
            await s.flush()
            s.add_all([
                ReviewLog(user_id=uid, card_id=card.id, grade="good"),
                RepertoireDeviation(user_id=uid, game_id=game.id, ply=3, side="user",
                                    position_key="p", played_uci="d2d4"),
                ExplanationReport(explanation_id=expl.id, user_id=uid, note="hm"),
            ])
        await s.commit()


async def _tables(engine) -> set[str]:
    async with engine.connect() as conn:
        rows = await conn.exec_driver_sql("SELECT name FROM sqlite_master WHERE type='table'")
        return {r[0] for r in rows.fetchall()}


async def _count(engine, table: str) -> int:
    async with engine.connect() as conn:
        return (await conn.exec_driver_sql(f"SELECT COUNT(*) FROM {table}")).scalar()


class TestLichessAccountsMigration:

    @pytest.mark.asyncio
    async def test_lichess_migration_wipes_accounts_keeps_shared(self, temp_engine):
        await _build_password_accounts_db(temp_engine)
        await app_db.create_tables()

        assert "password_reset_tokens" not in await _tables(temp_engine)
        async with temp_engine.connect() as conn:
            user_cols = {r[1] for r in (await conn.exec_driver_sql(
                "PRAGMA table_info(users)")).fetchall()}
            referencing = []
            for (name,) in (await conn.exec_driver_sql(
                    "SELECT name FROM sqlite_master WHERE type='table'")).fetchall():
                fks = (await conn.exec_driver_sql(f"PRAGMA foreign_key_list({name})")).fetchall()
                if any(fk[2] == "users" for fk in fks):
                    referencing.append(name)
        assert "password_hash" not in user_cols and "email" not in user_cols
        assert "provider_user_id" in user_cols
        assert await _count(temp_engine, "users") == 0
        for table in referencing + ["blunders", "review_cards", "review_logs",
                                    "repertoire_moves", "repertoire_deviations",
                                    "explanation_reports", "analyzed_games"]:
            assert await _count(temp_engine, table) == 0, table
        for table in SHARED_TABLES:
            assert await _count(temp_engine, table) == 1, table
        async with temp_engine.connect() as conn:
            counts = (await conn.exec_driver_sql(
                "SELECT report_count FROM opening_explanations")).fetchall()
        assert counts == [(0,)]  # its reports went with the accounts

    @pytest.mark.asyncio
    async def test_lichess_migration_is_a_no_op_when_done(self, temp_engine):
        await _build_password_accounts_db(temp_engine)
        await app_db.create_tables()
        async with temp_engine.begin() as conn:
            await conn.exec_driver_sql(
                "INSERT INTO users (id, username, auth_provider, provider_user_id,"
                " sync_game_types, sync_days_back, max_new_per_day, created_at, is_owner)"
                " VALUES (7, 'Carol', 'lichess', 'carol', '[]', 7, 10, '2026-11-27', 0)")
            await conn.exec_driver_sql(
                "INSERT INTO analyzed_games (user_id, lichess_game_id, lichess_username,"
                " user_color, white_name, black_name, result, played_at, analyzed_at)"
                " VALUES (7, 'gc', 'Carol', 'white', 'Carol', 'x', '1-0', '2026-11-01',"
                " '2026-11-01')")
        await app_db.create_tables()
        await app_db.create_tables()
        assert await _count(temp_engine, "users") == 1
        assert await _count(temp_engine, "analyzed_games") == 1


@pytest.mark.asyncio
async def test_database_runs_in_wal_mode(temp_engine):
    # Several sessions run at once (a builder step, its Lichess lookup, the
    # background job): in WAL mode a reader never blocks another session's save
    await app_db.create_tables()
    async with temp_engine.connect() as conn:
        mode = (await conn.exec_driver_sql("PRAGMA journal_mode")).scalar()
    assert mode == "wal"


@pytest.mark.asyncio
async def test_course_drill_columns_added(temp_engine, tmp_path):
    # opening_courses shipped without the drill columns (#42): they're added in place
    await app_db.create_tables()
    async with temp_engine.begin() as conn:
        await conn.exec_driver_sql(
            "INSERT INTO users (id, username, auth_provider, provider_user_id,"
            " sync_game_types, sync_days_back, max_new_per_day, created_at, is_owner)"
            " VALUES (9, 'Dana', 'lichess', 'dana', '[]', 7, 10, '2026-11-28', 0)")
        await conn.exec_driver_sql(
            "INSERT INTO opening_courses (user_id, color, name, eco, spine_uci, entry_ply,"
            " depth, created_at) VALUES (9, 'white', 'Vienna Game', 'C25', 'e2e4 e7e5 b1c3',"
            " 3, 6, '2026-11-28')")
        await conn.exec_driver_sql("ALTER TABLE opening_courses DROP COLUMN drill_uci")
        await conn.exec_driver_sql("ALTER TABLE opening_courses DROP COLUMN drill_clean")
        # dropped too, so the columns are re-added in the model's order
        await conn.exec_driver_sql("ALTER TABLE opening_courses DROP COLUMN planned_variations")
        await conn.exec_driver_sql("ALTER TABLE opening_courses DROP COLUMN planned_complete")
    await app_db.create_tables()
    async with temp_engine.connect() as conn:
        row = (await conn.exec_driver_sql(
            "SELECT drill_uci, drill_clean FROM opening_courses")).one()
    assert tuple(row) == (None, 0)

    fresh = create_async_engine(f"sqlite+aiosqlite:///{tmp_path / 'fresh3.db'}")
    async with fresh.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)
    try:
        assert (await _describe(temp_engine, "opening_courses")
                == await _describe(fresh, "opening_courses"))
    finally:
        await fresh.dispose()


@pytest.mark.asyncio
async def test_batch_prompt_version_column_added(temp_engine, tmp_path):
    await app_db.create_tables()
    async with temp_engine.begin() as conn:
        await conn.exec_driver_sql(
            "INSERT INTO explanation_batches (batch_id, model, status, created_at)"
            " VALUES ('b1', 'm', 'in_progress', '2026-11-29')")
        await conn.exec_driver_sql("ALTER TABLE explanation_batches DROP COLUMN prompt_version")
        await conn.exec_driver_sql("ALTER TABLE explanation_batches DROP COLUMN kind")
    await app_db.create_tables()
    async with temp_engine.connect() as conn:
        version, kind = (await conn.exec_driver_sql(
            "SELECT prompt_version, kind FROM explanation_batches")).one()
    assert version is None  # sent before batches recorded it: read as v3
    assert kind == "opening"  # every batch before endgames was an opening one

    fresh = create_async_engine(f"sqlite+aiosqlite:///{tmp_path / 'fresh4.db'}")
    async with fresh.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)
    try:
        assert (await _describe(temp_engine, "explanation_batches")
                == await _describe(fresh, "explanation_batches"))
    finally:
        await fresh.dispose()


@pytest.mark.asyncio
async def test_migration_adds_tactic_columns(temp_engine, tmp_path):
    """Phase 3: tactic_id, tactics_version and ux_review_cards_tactic reach old databases."""
    seeded = await _build_old_schema_db(temp_engine)
    # The harness builds the other tables from the current model; take the
    # Phase 3 additions back off (review_cards already has the old DDL).
    async with temp_engine.begin() as conn:
        await conn.exec_driver_sql("DROP TABLE tactics")
        await conn.exec_driver_sql("ALTER TABLE analyzed_games DROP COLUMN tactics_version")
        # Phase 4 (termination) came later still
        await conn.exec_driver_sql("ALTER TABLE analyzed_games DROP COLUMN termination")
        await conn.exec_driver_sql("ALTER TABLE analyzed_games DROP COLUMN endgames_version")
        counts_before = (
            (await conn.exec_driver_sql("SELECT COUNT(*) FROM review_cards")).scalar(),
            (await conn.exec_driver_sql("SELECT COUNT(*) FROM analyzed_games")).scalar(),
        )
    assert counts_before[0] == seeded["card_count"]

    await app_db.create_tables()
    await app_db.create_tables()  # idempotent

    async with temp_engine.connect() as conn:
        card_cols = {r[1] for r in (await conn.exec_driver_sql(
            "PRAGMA table_info(review_cards)")).fetchall()}
        game_cols = {r[1] for r in (await conn.exec_driver_sql(
            "PRAGMA table_info(analyzed_games)")).fetchall()}
        indexes = {r[1] for r in (await conn.exec_driver_sql(
            "PRAGMA index_list(review_cards)")).fetchall()}
        counts_after = (
            (await conn.exec_driver_sql("SELECT COUNT(*) FROM review_cards")).scalar(),
            (await conn.exec_driver_sql("SELECT COUNT(*) FROM analyzed_games")).scalar(),
        )
        tactics = (await conn.exec_driver_sql("SELECT COUNT(*) FROM tactics")).scalar()
        versions = (await conn.exec_driver_sql(
            "SELECT tactics_version FROM analyzed_games")).fetchall()
    assert "tactic_id" in card_cols and "tactics_version" in game_cols
    assert "termination" in game_cols and "endgames_version" in game_cols
    assert "ux_review_cards_tactic" in indexes
    assert counts_after == counts_before
    assert tactics == 0
    assert all(v == (None,) for v in versions)

    fresh = create_async_engine(f"sqlite+aiosqlite:///{tmp_path / 'fresh5.db'}")
    async with fresh.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)
    try:
        for table in ("review_cards", "analyzed_games", "tactics"):
            assert await _describe(temp_engine, table) == await _describe(fresh, table), table
    finally:
        await fresh.dispose()


# review_cards as it is after Phase 2 (kind, step and the repertoire columns,
# no tactic_id yet): the shape production has when Phase 3 deploys.
PHASE2_REVIEW_CARDS_DDL = [
    """
    CREATE TABLE review_cards (
        id INTEGER NOT NULL,
        user_id INTEGER NOT NULL,
        kind VARCHAR(20) DEFAULT 'blunder' NOT NULL,
        blunder_id INTEGER,
        card_type VARCHAR(20) NOT NULL,
        step INTEGER DEFAULT '0' NOT NULL,
        ease FLOAT NOT NULL,
        interval_days FLOAT NOT NULL,
        repetitions INTEGER NOT NULL,
        lapses INTEGER NOT NULL,
        due_at DATETIME NOT NULL,
        last_reviewed_at DATETIME,
        created_at DATETIME DEFAULT CURRENT_TIMESTAMP NOT NULL,
        repertoire_move_id INTEGER,
        repertoire_deviation_id INTEGER,
        PRIMARY KEY (id),
        UNIQUE (blunder_id, card_type, step),
        FOREIGN KEY(user_id) REFERENCES users (id),
        FOREIGN KEY(blunder_id) REFERENCES blunders (id),
        FOREIGN KEY(repertoire_move_id) REFERENCES repertoire_moves (id),
        FOREIGN KEY(repertoire_deviation_id) REFERENCES repertoire_deviations (id)
    )
    """,
    "CREATE UNIQUE INDEX ux_review_cards_repertoire_deviation"
    " ON review_cards (repertoire_deviation_id, card_type, step)",
    "CREATE UNIQUE INDEX ux_review_cards_repertoire_move"
    " ON review_cards (repertoire_move_id, card_type, step)",
    "CREATE INDEX ix_review_cards_due_at ON review_cards (due_at)",
    "CREATE INDEX ix_review_cards_user_id ON review_cards (user_id)",
]


@pytest.mark.asyncio
async def test_phase2_database_gets_tactic_columns(temp_engine, tmp_path):
    """A post-Phase-2 database (review_cards with kind/step/repertoire columns but no
    tactic_id, analyzed_games without tactics_version) gets both columns and
    ux_review_cards_tactic, every existing row unchanged."""
    keep = [t for name, t in Base.metadata.tables.items() if name not in ("review_cards", "tactics")]
    async with temp_engine.begin() as conn:
        await conn.run_sync(lambda c: Base.metadata.create_all(c, tables=keep))
        await conn.exec_driver_sql("ALTER TABLE analyzed_games DROP COLUMN tactics_version")
        # Phase 4 (termination) came later still
        await conn.exec_driver_sql("ALTER TABLE analyzed_games DROP COLUMN termination")
        await conn.exec_driver_sql("ALTER TABLE analyzed_games DROP COLUMN endgames_version")
        for stmt in PHASE2_REVIEW_CARDS_DDL:
            await conn.exec_driver_sql(stmt)
        await conn.exec_driver_sql(
            "INSERT INTO users (id, username, auth_provider, provider_user_id, sync_game_types,"
            " sync_days_back, max_new_per_day, created_at, is_owner)"
            " VALUES (1, 'Ana', 'lichess', 'ana', '[]', 7, 10, '2026-11-01', 0)")
        await conn.exec_driver_sql(
            "INSERT INTO analyzed_games (id, user_id, lichess_game_id, lichess_username,"
            " user_color, white_name, black_name, result, played_at, analyzed_at, positions)"
            " VALUES (1, 1, 'abc', 'ana', 'white', 'Ana', 'Bo', '1-0', '2026-11-01',"
            " '2026-11-01', '[]')")
        await conn.exec_driver_sql(
            "INSERT INTO blunders (id, user_id, game_id, ply, fen_before, move_played_uci,"
            " move_played_san, best_move_uci, best_move_san, eval_before_cp, eval_after_cp,"
            " win_prob_drop, created_at) VALUES (1, 1, 1, 7, 'fen', 'e2e3', 'e3', 'b5c7',"
            " 'Nc7+', 450, -300, 40.0, '2026-11-01')")
        for card in (
            "(1, 1, 'blunder', 1, NULL, 'avoid', 0, 2.2, 6.0, 2, 1, '2026-12-05', '2026-11-29', '2026-11-02')",
            "(2, 1, 'blunder', 1, NULL, 'punish', 0, 2.6, 1.0, 1, 0, '2026-12-01', '2026-11-30', '2026-11-02')",
            "(3, 1, 'opening', NULL, 4, 'play', 0, 2.5, 0.0, 0, 0, '2026-11-30', NULL, '2026-11-03')",
        ):
            await conn.exec_driver_sql(
                "INSERT INTO review_cards (id, user_id, kind, blunder_id, repertoire_move_id,"
                " card_type, step, ease, interval_days, repetitions, lapses, due_at,"
                " last_reviewed_at, created_at) VALUES " + card)
        await conn.exec_driver_sql(
            "INSERT INTO review_logs (user_id, card_id, grade, reviewed_at)"
            " VALUES (1, 1, 'good', '2026-11-23'), (1, 1, 'good', '2026-11-29')")

    async def rows():
        async with temp_engine.connect() as conn:
            return [
                (await conn.exec_driver_sql(f"SELECT {cols} FROM {table} ORDER BY id")).fetchall()
                for table, cols in (
                    ("review_cards", "id, user_id, kind, blunder_id, repertoire_move_id,"
                     " repertoire_deviation_id, card_type, step, ease, interval_days,"
                     " repetitions, lapses, due_at, last_reviewed_at, created_at"),
                    ("review_logs", "*"),
                    ("analyzed_games", "id, user_id, lichess_game_id, positions"),
                    ("blunders", "*"),
                )
            ]

    before = await rows()
    await app_db.create_tables()
    await app_db.create_tables()  # idempotent
    assert await rows() == before

    async with temp_engine.connect() as conn:
        tactic_ids = (await conn.exec_driver_sql(
            "SELECT tactic_id FROM review_cards")).fetchall()
        versions = (await conn.exec_driver_sql(
            "SELECT tactics_version FROM analyzed_games")).fetchall()
    assert tactic_ids == [(None,)] * 3 and versions == [(None,)]
    _, indexes, _ = await _describe(temp_engine, "review_cards")
    assert indexes["ux_review_cards_tactic"] == (1, ["tactic_id", "card_type", "step"])

    fresh = create_async_engine(f"sqlite+aiosqlite:///{tmp_path / 'fresh6.db'}")
    async with fresh.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)
    try:
        for table in ("review_cards", "analyzed_games", "tactics"):
            assert await _describe(temp_engine, table) == await _describe(fresh, table), table
    finally:
        await fresh.dispose()


@pytest.mark.asyncio
async def test_migration_adds_goal_columns(temp_engine, tmp_path):
    """Daily rings: goal_tactics, goal_openings, goal_endgames and timezone reach old databases."""
    await app_db.create_tables()
    async with temp_engine.begin() as conn:
        await conn.exec_driver_sql(
            "INSERT INTO users (id, username, auth_provider, provider_user_id,"
            " sync_game_types, sync_days_back, max_new_per_day, created_at, is_owner)"
            " VALUES (9, 'Dana', 'lichess', 'dana', '[]', 7, 10, '2026-12-01', 0)")
        # onboarded_at too, so the columns are re-added in the model's order
        for column in ("goal_tactics", "goal_openings", "goal_endgames", "timezone",
                       "onboarded_at"):
            await conn.exec_driver_sql(f"ALTER TABLE users DROP COLUMN {column}")
        await conn.exec_driver_sql("DROP TABLE training_runs")
    await app_db.create_tables()
    async with temp_engine.connect() as conn:
        row = (await conn.exec_driver_sql(
            "SELECT goal_tactics, goal_openings, goal_endgames, timezone FROM users")).one()
    assert tuple(row) == (10, 5, 3, "UTC")

    fresh = create_async_engine(f"sqlite+aiosqlite:///{tmp_path / 'fresh_rings.db'}")
    async with fresh.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)
    try:
        for table in ("users", "training_runs"):
            assert await _describe(temp_engine, table) == await _describe(fresh, table), table
    finally:
        await fresh.dispose()


async def _review_cards_before_endgames(engine) -> None:
    """Replace review_cards (empty) with its shape before Endgames F2: no endgame_id or its
    index. SQLite can't drop a column a foreign key names, so the table is made anew."""
    from sqlalchemy.dialects import sqlite
    from sqlalchemy.schema import CreateIndex, CreateTable

    table = Base.metadata.tables["review_cards"]
    dialect = sqlite.dialect()
    ddl = str(CreateTable(table).compile(dialect=dialect))
    ddl = ddl.replace("\tendgame_id INTEGER, \n", "").replace(
        ", \n\tFOREIGN KEY(endgame_id) REFERENCES endgames (id)", "")
    assert "endgame_id" not in ddl
    async with engine.begin() as conn:
        await conn.exec_driver_sql("DROP TABLE review_cards")
        await conn.exec_driver_sql(ddl)
        for index in table.indexes:
            if index.name != "ux_review_cards_endgame":
                await conn.exec_driver_sql(str(CreateIndex(index).compile(dialect=dialect)))


@pytest.mark.asyncio
async def test_review_cards_gain_fsrs_columns(temp_engine, tmp_path):
    """FSRS (specs/features/fsrs/fsrs.md): the four state columns reach old databases, NULL."""
    await app_db.create_tables()
    await _review_cards_before_endgames(temp_engine)  # FSRS came before endgame_id
    async with temp_engine.begin() as conn:
        await conn.exec_driver_sql(
            "INSERT INTO users (id, username, auth_provider, provider_user_id,"
            " sync_game_types, sync_days_back, max_new_per_day, created_at, is_owner)"
            " VALUES (9, 'Dana', 'lichess', 'dana', '[]', 7, 10, '2026-12-04', 0)")
        await conn.exec_driver_sql(
            "INSERT INTO review_cards (id, user_id, kind, card_type, step, ease, interval_days,"
            " repetitions, lapses, due_at, last_reviewed_at, created_at)"
            " VALUES (5, 9, 'tactic', 'find', 0, 2.5, 15.0, 3, 1,"
            " '2026-12-10 08:00:00.000000', '2026-11-25 08:00:00.000000', '2026-11-01')")
        for column in ("stability", "difficulty", "fsrs_state", "fsrs_step"):
            await conn.exec_driver_sql(f"ALTER TABLE review_cards DROP COLUMN {column}")
    async with temp_engine.connect() as conn:
        before = (await conn.exec_driver_sql("SELECT * FROM review_cards")).mappings().one()
    await app_db.create_tables()
    async with temp_engine.connect() as conn:
        after = (await conn.exec_driver_sql("SELECT * FROM review_cards")).mappings().one()
    for column in ("stability", "difficulty", "fsrs_state", "fsrs_step"):
        assert after[column] is None
    assert {k: after[k] for k in before} == dict(before)

    fresh = create_async_engine(f"sqlite+aiosqlite:///{tmp_path / 'fresh_fsrs.db'}")
    async with fresh.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)
    try:
        assert (await _describe(temp_engine, "review_cards")
                == await _describe(fresh, "review_cards"))
    finally:
        await fresh.dispose()


@pytest.mark.asyncio
async def test_review_cards_gain_endgame_column_and_cards(temp_engine, tmp_path):
    """Endgames F2 (specs/features/04-endgames, D4, D10): endgame_id and
    ux_review_cards_endgame reach old databases, and every missed endgame gets its card."""
    await app_db.create_tables()
    async with temp_engine.begin() as conn:
        await conn.exec_driver_sql(
            "INSERT INTO users (id, username, auth_provider, provider_user_id,"
            " sync_game_types, sync_days_back, max_new_per_day, created_at, is_owner)"
            " VALUES (9, 'Dana', 'lichess', 'dana', '[]', 7, 10, '2026-12-05', 0)")
        await conn.exec_driver_sql(
            "INSERT INTO analyzed_games (id, user_id, lichess_game_id, lichess_username,"
            " user_color, white_name, black_name, result, played_at, analyzed_at)"
            " VALUES (1, 9, 'eg1', 'dana', 'white', 'Dana', 'Bo', '0-1', '2026-12-01',"
            " '2026-12-01')")
        await conn.exec_driver_sql(
            "INSERT INTO endgames (id, user_id, game_id, ply, fen_start, target, actual,"
            " played_uci, played_san, best_uci, best_san, line, ending_type, detector_version,"
            " created_at) VALUES (4, 9, 1, 41, 'fen', 'draw', 'loss', 'a1a2', 'Ra2', 'a1a8',"
            " 'Ra8', '[]', 'rook', 1, '2026-12-01')")
    await _review_cards_before_endgames(temp_engine)
    await app_db.create_tables()
    await app_db.create_tables()  # idempotent: still one card
    async with temp_engine.connect() as conn:
        cards = (await conn.exec_driver_sql(
            "SELECT user_id, kind, endgame_id, card_type, step, stability FROM review_cards"
        )).fetchall()
    assert cards == [(9, "endgame", 4, "hold", 0, None)]
    _, indexes, _ = await _describe(temp_engine, "review_cards")
    assert indexes["ux_review_cards_endgame"] == (1, ["endgame_id", "card_type", "step"])

    fresh = create_async_engine(f"sqlite+aiosqlite:///{tmp_path / 'fresh_endgame.db'}")
    async with fresh.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)
    try:
        assert (await _describe(temp_engine, "review_cards")
                == await _describe(fresh, "review_cards"))
    finally:
        await fresh.dispose()


@pytest.mark.asyncio
async def test_migration_adds_tactic_explanation_columns(temp_engine, tmp_path):
    """Claude's tactic explanations (tactics-polish.md, E): five columns reach an existing
    tactics table, its rows kept with the new columns NULL."""
    await app_db.create_tables()
    columns = ("ai_best_move", "ai_your_move", "ai_model", "ai_version", "ai_detector_version")
    async with temp_engine.begin() as conn:
        await conn.exec_driver_sql(
            "INSERT INTO tactics (id, user_id, game_id, ply, outcome, fen_before, played_uci,"
            " played_san, best_uci, best_san, eval_best_cp, eval_played_cp, line, themes,"
            " explanation, detector_version, created_at)"
            " VALUES (1, 1, 1, 7, 'missed', 'fen', 'e2e3', 'e3', 'b5c7', 'Nc7+', 400, 30,"
            " '{}', '[]', 'x', 2, '2026-12-01')")
        # taught_at comes after them in the model: drop it too so the order is rebuilt
        for column in (*columns, "taught_at"):
            await conn.exec_driver_sql(f"ALTER TABLE tactics DROP COLUMN {column}")
    await app_db.create_tables()
    async with temp_engine.connect() as conn:
        row = (await conn.exec_driver_sql(
            f"SELECT id, {', '.join(columns)} FROM tactics")).one()
    assert tuple(row) == (1, None, None, None, None, None)

    fresh = create_async_engine(f"sqlite+aiosqlite:///{tmp_path / 'fresh_tactic_ai.db'}")
    async with fresh.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)
    try:
        assert await _describe(temp_engine, "tactics") == await _describe(fresh, "tactics")
    finally:
        await fresh.dispose()


@pytest.mark.asyncio
async def test_migration_adds_tactic_taught_at(temp_engine, tmp_path):
    """teach-first.md: `tactics.taught_at` reaches an existing table, rows kept with NULL."""
    await app_db.create_tables()
    async with temp_engine.begin() as conn:
        await conn.exec_driver_sql(
            "INSERT INTO tactics (id, user_id, game_id, ply, outcome, fen_before, played_uci,"
            " played_san, best_uci, best_san, eval_best_cp, eval_played_cp, line, themes,"
            " explanation, detector_version, created_at)"
            " VALUES (1, 1, 1, 7, 'missed', 'fen', 'e2e3', 'e3', 'b5c7', 'Nc7+', 400, 30,"
            " '{}', '[]', 'x', 2, '2026-12-01')")
        await conn.exec_driver_sql("ALTER TABLE tactics DROP COLUMN taught_at")
    await app_db.create_tables()
    async with temp_engine.connect() as conn:
        row = (await conn.exec_driver_sql("SELECT id, taught_at FROM tactics")).one()
    assert tuple(row) == (1, None)

    fresh = create_async_engine(f"sqlite+aiosqlite:///{tmp_path / 'fresh_taught.db'}")
    async with fresh.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)
    try:
        assert await _describe(temp_engine, "tactics") == await _describe(fresh, "tactics")
    finally:
        await fresh.dispose()


@pytest.mark.asyncio
async def test_course_plan_columns_added(temp_engine):
    # opening_courses shipped without the plan columns: added in place, rows kept
    await app_db.create_tables()
    async with temp_engine.begin() as conn:
        await conn.exec_driver_sql(
            "INSERT INTO users (id, username, auth_provider, provider_user_id,"
            " sync_game_types, sync_days_back, max_new_per_day, created_at, is_owner)"
            " VALUES (9, 'Dana', 'lichess', 'dana', '[]', 7, 10, '2026-11-28', 0)")
        await conn.exec_driver_sql(
            "INSERT INTO opening_courses (user_id, color, name, eco, spine_uci, entry_ply,"
            " depth, created_at) VALUES (9, 'white', 'Vienna Game', 'C25', 'e2e4 e7e5 b1c3',"
            " 3, 6, '2026-11-28')")
        await conn.exec_driver_sql("ALTER TABLE opening_courses DROP COLUMN planned_variations")
        await conn.exec_driver_sql("ALTER TABLE opening_courses DROP COLUMN planned_complete")
    await app_db.create_tables()
    async with temp_engine.connect() as conn:
        row = (await conn.exec_driver_sql(
            "SELECT name, planned_variations, planned_complete FROM opening_courses")).one()
    assert tuple(row) == ("Vienna Game", None, 0)


@pytest.mark.asyncio
async def test_migration_marks_existing_users_onboarded(temp_engine):
    await app_db.create_tables()
    async with temp_engine.begin() as conn:
        await conn.exec_driver_sql(
            "INSERT INTO users (id, username, auth_provider, provider_user_id,"
            " sync_game_types, sync_days_back, max_new_per_day, created_at, is_owner)"
            " VALUES (9, 'Dana', 'lichess', 'dana', '[]', 7, 10, '2026-11-28', 0)")
        await conn.exec_driver_sql("ALTER TABLE users DROP COLUMN onboarded_at")

    async def onboarded() -> dict:
        async with temp_engine.connect() as conn:
            rows = await conn.exec_driver_sql("SELECT username, onboarded_at FROM users")
            return dict(rows.fetchall())

    await app_db.create_tables()
    first = await onboarded()
    assert first["Dana"] is not None

    # A user who signs up after the migration stays not onboarded on the next start
    async with temp_engine.begin() as conn:
        await conn.exec_driver_sql(
            "INSERT INTO users (id, username, sync_game_types, sync_days_back,"
            " max_new_per_day, created_at) VALUES (10, 'New', '[]', 7, 10, '2026-12-06')")
    await app_db.create_tables()
    assert await onboarded() == {**first, "New": None}
