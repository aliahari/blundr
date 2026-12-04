"""Rebuilding each card's FSRS state from its ReviewLog (specs/features/fsrs/fsrs.md,
"Migration: replay each card's history"): due dates and the SM-2 columns stay."""
from datetime import datetime, timedelta

import pytest
from sqlalchemy.ext.asyncio import create_async_engine

from app import db as app_db
from app.models.db_models import ReviewCard
from app.services.srs_service import DEFAULT_EASE, apply_answer, replay

T0 = datetime(2026, 11, 1, 8, 0)
FSRS_COLUMNS = ("stability", "difficulty", "fsrs_state", "fsrs_step")


def test_replay_matches_live_answers():
    card = ReviewCard(id=1, user_id=1, blunder_id=1, ease=DEFAULT_EASE, interval_days=0.0,
                      repetitions=0, lapses=0, due_at=T0)
    grades = [("good", T0), ("good", T0 + timedelta(days=3)),
              ("again", T0 + timedelta(days=15)), ("good", T0 + timedelta(days=15, minutes=10))]
    for grade, at in grades:
        apply_answer(card, grade == "good", now=at)

    replayed = replay(grades)
    assert replayed.stability == pytest.approx(card.stability)
    assert replayed.difficulty == pytest.approx(card.difficulty)
    assert int(replayed.state) == card.fsrs_state
    assert replayed.step == card.fsrs_step


def test_replay_easy():
    assert replay([("easy", T0)]).stability > replay([("good", T0)]).stability


def test_replay_skips_unknown_grades():
    assert replay([("hard?", T0), ("good", T0)]).stability == replay([("good", T0)]).stability


@pytest.fixture
def temp_engine(tmp_path, monkeypatch):
    """An engine on a fresh temp DB file, installed as app.db.engine."""
    engine = create_async_engine(f"sqlite+aiosqlite:///{tmp_path / 'fsrs.db'}")
    monkeypatch.setattr(app_db, "engine", engine)
    yield engine


def _ts(moment: datetime) -> str:
    return moment.strftime("%Y-%m-%d %H:%M:%S.%f")


async def _seed(engine) -> None:
    """Card 1: three logs. Card 2: new. Card 3: introduced (last_reviewed_at, no logs)."""
    await app_db.create_tables()
    async with engine.begin() as conn:
        await conn.exec_driver_sql(
            "INSERT INTO users (id, username, auth_provider, provider_user_id,"
            " sync_game_types, sync_days_back, max_new_per_day, created_at, is_owner)"
            " VALUES (9, 'Dana', 'lichess', 'dana', '[]', 7, 10, '2026-11-01', 0)")
        for card_id, reps, interval, due, last in (
            (1, 2, 6.0, T0 + timedelta(days=12), T0 + timedelta(days=6)),
            (2, 0, 0.0, T0, None),
            (3, 0, 0.0, T0 + timedelta(days=2), T0),
        ):
            await conn.exec_driver_sql(
                "INSERT INTO review_cards (id, user_id, kind, card_type, step, ease,"
                " interval_days, repetitions, lapses, due_at, last_reviewed_at, created_at)"
                " VALUES (?, 9, 'tactic', 'find', 0, 2.5, ?, ?, 1, ?, ?, '2026-11-01')",
                (card_id, interval, reps, _ts(due), _ts(last) if last else None))
        # Inserted out of order: the replay sorts by reviewed_at, then id
        for log_id, grade, at in ((3, "good", T0 + timedelta(days=6)),
                                  (1, "again", T0),
                                  (2, "good", T0 + timedelta(minutes=10))):
            await conn.exec_driver_sql(
                "INSERT INTO review_logs (id, user_id, card_id, grade, reviewed_at)"
                " VALUES (?, 9, 1, ?, ?)", (log_id, grade, _ts(at)))


async def _cards(engine) -> dict[int, dict]:
    async with engine.connect() as conn:
        rows = (await conn.exec_driver_sql(
            "SELECT * FROM review_cards ORDER BY id")).mappings().all()
    return {row["id"]: dict(row) for row in rows}


@pytest.mark.asyncio
async def test_backfill_sets_state_keeps_due(temp_engine):
    await _seed(temp_engine)
    before = await _cards(temp_engine)
    await app_db.create_tables()
    after = (await _cards(temp_engine))[1]

    expected = replay([("again", T0), ("good", T0 + timedelta(minutes=10)),
                       ("good", T0 + timedelta(days=6))])
    assert after["stability"] == pytest.approx(expected.stability)
    assert after["difficulty"] == pytest.approx(expected.difficulty)
    assert after["fsrs_state"] == int(expected.state)
    assert after["fsrs_step"] == expected.step
    for column, value in before[1].items():
        if column not in FSRS_COLUMNS:
            assert after[column] == value, column


@pytest.mark.asyncio
async def test_backfill_skips_cards_without_logs(temp_engine):
    await _seed(temp_engine)
    await app_db.create_tables()
    cards = await _cards(temp_engine)
    for card_id in (2, 3):
        assert all(cards[card_id][column] is None for column in FSRS_COLUMNS), card_id


@pytest.mark.asyncio
async def test_backfill_idempotent(temp_engine):
    await _seed(temp_engine)
    await app_db.create_tables()
    first = await _cards(temp_engine)
    await app_db.create_tables()
    assert await _cards(temp_engine) == first

    # A card that already has FSRS state is never replayed, even with new logs
    async with temp_engine.begin() as conn:
        await conn.exec_driver_sql("UPDATE review_cards SET stability = 99.0 WHERE id = 1")
        await conn.exec_driver_sql(
            "INSERT INTO review_logs (user_id, card_id, grade, reviewed_at)"
            " VALUES (9, 1, 'again', ?)", (_ts(T0 + timedelta(days=20)),))
    await app_db.create_tables()
    assert (await _cards(temp_engine))[1]["stability"] == 99.0
