"""Opening courses: the recommendation and first-review scheduling (task 3)."""
import asyncio
import sqlite3
from datetime import UTC, datetime, timedelta

from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

from app.models.db_models import ReviewCard
from app.models.schemas import CandidateRow
from app.services.analysis_service import MATE_SCORE
from app.services.course_service import (
    MoveOption,
    allowed_moves,
    also_good,
    first_due_day,
    introduce,
    recommend,
)
from tests.conftest import client
from tests.helpers import make_user, set_line, user_id
from tests.test_blundr_features import _TEST_DB_PATH


def cand(uci, rank=None, cp=None, level_score=None, level_games=0, master_games=0, theory=False):
    return CandidateRow(
        uci=uci, san=uci, engine_rank=rank, eval_cp=cp, master_games=master_games,
        master_share=None, master_score=None, games=0, share=None, score=None, theory=theory,
        level_score=level_score, level_games=level_games,
    )


def test_recommend_engine_top_move_by_default():
    # The Vienna case: d4 +78, Qe2 +55, Qe2 a little better at the user's level
    rows = [cand("d2d4", 1, 78, 0.52, 400), cand("d1e2", 2, 55, 0.55, 400), cand("f1c4", 3, 3)]
    assert recommend(rows) == "d2d4"


def test_recommend_switches_on_a_clear_level_gap():
    rows = [cand("d2d4", 1, 78, 0.50, 400), cand("d1e2", 2, 55, 0.55, 400)]
    assert recommend(rows) == "d1e2"


def test_recommend_needs_200_games_on_both_sides_to_switch():
    rows = [cand("d2d4", 1, 78, 0.40, 400), cand("d1e2", 2, 55, 0.60, 199)]
    assert recommend(rows) == "d2d4"
    rows = [cand("d2d4", 1, 78, 0.40, 150), cand("d1e2", 2, 55, 0.60, 400)]
    assert recommend(rows) == "d2d4"


def test_recommend_prefers_theory_within_50cp():
    rows = [cand("a", 1, 100), cand("b", 2, 60, theory=True)]   # 40 cp behind, theory
    assert recommend(rows) == "b"
    rows = [cand("a", 1, 100), cand("b", 2, 50, theory=True)]   # exactly 50 cp behind
    assert recommend(rows) == "b"


def test_recommend_keeps_engine_best_over_theory_further_behind():
    # Vienna, 2...Nc6 3.Nge2 Nf6: d4 +21 over theory g3 -55 (76 cp behind)
    rows = [cand("d2d4", 1, 21), cand("g2g3", 2, -55, theory=True)]
    assert recommend(rows) == "d2d4"
    # Still allowed: an also-good move, not a mistake
    assert also_good(rows, "d2d4") == ["g2g3"]


def test_allowed_moves_windows():
    rows = [cand("a", 1, 100), cand("b", 2, 51), cand("c", 3, 49), cand("d", 4, 20, theory=True)]
    assert [c.uci for c in allowed_moves(rows)] == ["a", "b", "d"]


def test_also_good_excludes_the_course_move():
    rows = [cand("d2d4", 1, 78), cand("d1e2", 2, 55), cand("f1c4", 3, 3)]
    assert also_good(rows, "d1e2") == ["d2d4"]


def test_also_good_when_course_move_is_outside_the_window():
    rows = [cand("g1f3", 1, 60), cand("f2f4", 2, -80)]   # f4: the spine's gambit move
    assert also_good(rows, "f2f4") == ["g1f3"]


def test_mate_score_leaves_one_allowed_move():
    rows = [cand("a", 1, MATE_SCORE), cand("b", 2, 300, theory=True)]
    assert [c.uci for c in allowed_moves(rows)] == ["a"]


def test_no_engine_lines_no_alternatives():
    assert also_good([cand("a", None, None, theory=True)], "a") == []


def test_move_option_works_with_the_rules():
    rows = [MoveOption("a", 1, 40, False), MoveOption("b", 2, 0, True), MoveOption("c", 3, -70, False)]
    assert also_good(rows, "b") == ["a"]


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


def test_course_card_first_review_uses_no_new_quota():
    h = make_user("cs_quota")
    client.put("/api/settings", headers=h, json={"max_new_per_day": 1})
    uid, ids = _course_cards(h, ["e4"])
    today = datetime.now(UTC).date()

    async def intro(db):
        introduce(await db.get(ReviewCard, ids[0]), today)  # due now
        await db.commit()
    _run(intro)

    assert client.get("/api/reviews/stats", headers=h).json()["new_remaining_today"] == 1
    r = client.post(f"/api/reviews/{ids[0]}", headers=h, json={"correct": True})
    assert r.status_code == 200, r.text
    # The course card's first real review is not a new item started today
    assert client.get("/api/reviews/stats", headers=h).json()["new_remaining_today"] == 1
    # ...so a new non-course opening card still gets today's slot
    set_line(h, "black", ["e4", "e5"])
    body = client.get("/api/reviews/line", headers=h).json()
    assert body is not None and body["color"] == "black"
    assert [m["san"] for m in body["moves"] if m["by"] == "user"] == ["e5"]


def test_shown_total_takes_the_larger():
    from types import SimpleNamespace

    from app.services.course_service import shown_total

    def course(planned, complete):
        return SimpleNamespace(planned_variations=planned, planned_complete=complete)

    assert shown_total(course(5, 0), 7) == (7, False)
    assert shown_total(course(None, 0), 3) == (3, False)
    assert shown_total(course(9, 1), 4) == (9, True)
