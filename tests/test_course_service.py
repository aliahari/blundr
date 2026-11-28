"""Opening courses: the recommendation and first-review scheduling (task 3)."""
import asyncio
import sqlite3
from datetime import UTC, datetime, timedelta

from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

from app.models.db_models import ReviewCard
from app.models.schemas import CandidateRow
from app.services.course_service import first_due_day, introduce, recommend
from tests.conftest import client
from tests.helpers import make_user, set_line, user_id
from tests.test_blundr_features import _TEST_DB_PATH


def cand(uci, rank=None, cp=None, level_score=None, level_games=0, master_games=0):
    return CandidateRow(
        uci=uci, san=uci, engine_rank=rank, eval_cp=cp, master_games=master_games,
        master_share=None, master_score=None, games=0, share=None, score=None, theory=False,
        level_score=level_score, level_games=level_games,
    )


def test_recommend_best_level_score_within_50cp():
    rows = [
        cand("a", 1, 30, level_score=0.52, level_games=500),
        cand("b", 2, 10, level_score=0.60, level_games=80),
        cand("c", 3, -40, level_score=0.9, level_games=300),
    ]
    assert recommend(rows) == "b"


def test_recommend_ignores_thin_level_data():
    rows = [
        cand("a", 1, 30, level_score=0.7, level_games=49, master_games=10),
        cand("b", 2, 20, level_score=0.2, level_games=10, master_games=900),
    ]
    assert recommend(rows) == "b"


def test_recommend_engine_best_fallback():
    rows = [cand("a", 1, 30), cand("b", 2, 25)]
    assert recommend(rows) == "a"
    assert recommend([]) is None


def _run(coro_fn):
    async def go():
        engine = create_async_engine(f"sqlite+aiosqlite:///{_TEST_DB_PATH}")
        try:
            async with async_sessionmaker(engine, expire_on_commit=False)() as db:
                return await coro_fn(db)
        finally:
            await engine.dispose()
    return asyncio.run(go())


def _course_cards(h, sans):
    """Set a line, mark its moves as course moves; the user id and card ids in line order."""
    set_line(h, "white", sans)
    uid = user_id(h)
    con = sqlite3.connect(str(_TEST_DB_PATH))
    try:
        con.execute("UPDATE repertoire_moves SET source = 'course' WHERE user_id = ?", (uid,))
        con.commit()
        return uid, [r[0] for r in con.execute(
            "SELECT id FROM review_cards WHERE user_id = ? ORDER BY id", (uid,))]
    finally:
        con.close()


def test_first_due_day_spreads():
    h = make_user("cs_spread")
    uid, ids = _course_cards(h, ["e4", "e5", "Nf3", "Nc6", "Bc4"])
    tomorrow = datetime.now(UTC).date() + timedelta(days=1)
    assert _run(lambda db: first_due_day(uid, db)) == tomorrow

    due = f"{tomorrow} 00:00:00.000000"
    con = sqlite3.connect(str(_TEST_DB_PATH))
    try:
        # 15 course cards due tomorrow: the user's own, plus fillers
        con.execute("UPDATE review_cards SET due_at = ? WHERE user_id = ?", (due, uid))
        for i in range(15 - len(ids)):
            con.execute(
                "INSERT INTO repertoire_moves (user_id, color, position_key, move_uci, move_san,"
                " source, created_at) VALUES (?, 'black', ?, 'e7e5', 'e5', 'course', ?)",
                (uid, f"filler{i}", datetime.utcnow().isoformat(" ")))
            rm = con.execute("SELECT last_insert_rowid()").fetchone()[0]
            con.execute(
                "INSERT INTO review_cards (user_id, kind, card_type, step, ease, interval_days,"
                " repetitions, lapses, due_at, repertoire_move_id) VALUES"
                " (?, 'opening', 'play', 0, 2.5, 0, 0, 0, ?, ?)", (uid, due, rm))
        con.commit()
    finally:
        con.close()
    assert _run(lambda db: first_due_day(uid, db)) == tomorrow + timedelta(days=1)


def test_introduced_card_not_new_in_line():
    h = make_user("cs_intro")
    uid, ids = _course_cards(h, ["e4", "e5", "Nf3"])
    today = datetime.now(UTC).date()

    async def intro(db):
        for card_id in ids:
            introduce(await db.get(ReviewCard, card_id), today)
        await db.commit()
    _run(intro)

    con = sqlite3.connect(str(_TEST_DB_PATH))
    try:
        assert con.execute("SELECT count(*) FROM review_logs WHERE user_id = ?",
                           (uid,)).fetchone()[0] == 0
        reps = {r[0] for r in con.execute(
            "SELECT repetitions FROM review_cards WHERE user_id = ?", (uid,))}
    finally:
        con.close()
    assert reps == {0}

    body = client.get("/api/reviews/line", headers=h).json()
    mine = [m for m in body["moves"] if m["by"] == "user"]
    assert [m["san"] for m in mine] == ["e4", "Nf3"]
    assert all(m["graded"] and m["new"] is False for m in mine)
