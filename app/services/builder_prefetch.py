"""
Getting ahead of the user in a course (specs/features/02-openings/opening-course.md):
while they choose a move, fetch the explorer data and engine lines the next
steps need, so each step opens straight away. (The step-by-step builder's gap
prefetch went with the builder: specs/features/app-structure/course-openings.md.)

One job per user: a newer one (after another step) cancels the old. Explorer requests still go one at a time per user
(explorer_service), and the engine only runs when it's free (wait=0), so game
analysis keeps priority.
"""
import asyncio
import logging

import chess
from sqlalchemy import select

from ..config import settings
from ..db import async_session
from ..models.db_models import TRAINED, OpeningCourse, RepertoireMove, User
from . import builder_service, course_service, explanation_service
from .course_walk import course_walk, next_target, variation_counts
from .engine_lines import get_engine_lines
from .explanation_service import ClaudeClient

logger = logging.getLogger(__name__)

PREFETCH_BUDGET_S = 30.0
LEVEL_BUDGET_S = 10.0
FOCUS_REPLIES = 6  # opponent replies prepared at the opponent's turn


async def _prepare_replies(db, http, user: User, board: chess.Board, level) -> None:
    """At the opponent's turn: the positions after their likeliest replies
    (`level`, the user's level data here)."""
    for m in (level or [])[:FOCUS_REPLIES]:
        board.push(chess.Move.from_uci(m.uci))
        await builder_service.level_moves(db, http, user, board.epd(), budget_s=LEVEL_BUDGET_S)
        await get_engine_lines(db, board.epd(), wait=0)
        board.pop()


# --- opening courses (specs/features/02-openings/opening-course.md, "Speed: preparing ahead") ---

COURSE_USER_MOVES = 4  # the user moves prepared (and explained) ahead in a course


async def _run_course(app, user_id: int, course_id: int, line: list[str], session_factory,
                      claude: ClaudeClient | None) -> None:
    """Go ahead of the user from `line` along the variation they play next
    (next_target's path), as their steps would: at the opponent's turn, the
    replies' explorer data and engine lines; at theirs, the move the step
    would choose (with its explorer data and engine lines), explained now if
    it has no explanation, and assumed learned for the steps after it.
    Stops after COURSE_USER_MOVES user moves, or at the variation's end."""
    from ..routes.courses import course_candidates_at  # the step's own choices; routes import us

    try:
        async with session_factory() as db:
            user = await db.get(User, user_id)
            course = await db.get(OpeningCourse, course_id)
            if user is None or course is None or course.user_id != user_id:
                return
            color, spine = course.color, course.spine_uci.split()
            rows = (await db.execute(select(RepertoireMove).where(
                RepertoireMove.user_id == user_id, RepertoireMove.color == color, TRAINED,
            ))).scalars().all()
            assumed = {r.position_key: r.move_uci for r in rows}
            book = getattr(app.state, "masters_book", None)
            masters = book if book is not None and book.available else None
            http = app.state.oauth_http
            candidates_at = course_candidates_at(
                db, http, masters, user, color, level_budget=lambda: LEVEL_BUDGET_S, engine_wait=0)

            async def walk_with(repertoire: dict[str, str]):
                result, _ = await builder_service.next_gaps(
                    db, http=http, masters=masters, user=user, color=color, depth=course.depth,
                    repertoire=repertoire, my_games={}, budget_s=PREFETCH_BUDGET_S,
                    make_walk=lambda replies: course_walk(color, spine, course.entry_ply,
                                                          repertoire, replies, course.depth),
                )
                return result

            result = await walk_with(assumed)
            line = list(line)
            board = chess.Board()
            for uci in line:
                board.push_uci(uci)
            user_moves = 0
            while user_moves < COURSE_USER_MOVES:
                n, key = len(line), board.epd()
                if not any(gap.line[:n] == line for gap in result.gaps):
                    return  # the variation's end
                if (n % 2 == 0) != (color == "white"):
                    level = await builder_service.level_moves(db, http, user, key,
                                                              budget_s=LEVEL_BUDGET_S)
                    await _prepare_replies(db, http, user, board, level)
                    uci = next_target(result, line)[n]
                else:
                    uci, _ = course_service.course_move(course, line, assumed, key)
                    candidates = await candidates_at(board, key, uci)
                    if uci is None:
                        uci = course_service.recommend(candidates)
                        if uci is None:
                            return  # no engine lines yet: nothing to prepare beyond
                    user_moves += 1
                    await explanation_service.explain_now(db, claude, color, line, uci)
                    if assumed.get(key) != uci:
                        assumed = {**assumed, key: uci}
                        result = await walk_with(assumed)
                line.append(uci)
                board.push_uci(uci)
    except asyncio.CancelledError:
        raise
    except Exception:
        logger.exception(f"Course prefetch failed for user {user_id} (course {course_id})")


def schedule_course_prefetch(app, user_id: int, course_id: int, line: list[str], *,
                             session_factory=async_session) -> asyncio.Task | None:
    """Prepare a course ahead of the user from `line` (uci from the start), in
    the user's one prefetch slot, replacing any older job. Off (None) when
    BUILDER_PREFETCH is (as in tests)."""
    if not settings.BUILDER_PREFETCH:
        return None
    return _replace_job(app, user_id, _run_course(
        app, user_id, course_id, list(line), session_factory,
        explanation_service.claude_client()))


COURSE_EXPLAIN_ROUNDS = 40  # walk rounds (about one per move of depth, plus retries)
COURSE_EXPLAIN_MAX = 300  # moves queued per run, at most


async def _run_course_explanations(app, user_id: int, course_id: int, session_factory) -> int:
    """
    Queue explanations for every move the course will teach, for the batch
    worker (half price): walk all its variations, taking at each user turn
    the move the step would choose and assuming it learned, so the variations
    below it open up. Moves already explained or queued are skipped, so after
    "go deeper" only the new ones are added. The engine only runs when it's
    free; a position it can't answer yet is tried again in the next round.
    Returns how many moves were queued.
    """
    from ..routes.courses import course_candidates_at  # the step's own choices; routes import us

    try:
        async with session_factory() as db:
            user = await db.get(User, user_id)
            course = await db.get(OpeningCourse, course_id)
            if user is None or course is None or course.user_id != user_id:
                return 0
            color, spine = course.color, course.spine_uci.split()
            rows = (await db.execute(select(RepertoireMove).where(
                RepertoireMove.user_id == user_id, RepertoireMove.color == color, TRAINED,
            ))).scalars().all()
            repertoire = {r.position_key: r.move_uci for r in rows}
            assumed = dict(repertoire)
            book = getattr(app.state, "masters_book", None)
            masters = book if book is not None and book.available else None
            http = app.state.oauth_http
            candidates_at = course_candidates_at(
                db, http, masters, user, color, level_budget=lambda: LEVEL_BUDGET_S, engine_wait=0)

            wanted: list[tuple[list[str], str]] = []
            result = None
            for _ in range(COURSE_EXPLAIN_ROUNDS):
                result, _ = await builder_service.next_gaps(
                    db, http=http, masters=masters, user=user, color=color, depth=course.depth,
                    repertoire=assumed, my_games={}, budget_s=PREFETCH_BUDGET_S,
                    make_walk=lambda replies, a=assumed: course_walk(
                        color, spine, course.entry_ply, a, replies, course.depth),
                )
                progressed = False
                for gap in result.gaps:
                    board = chess.Board()
                    for uci in gap.line:
                        board.push_uci(uci)
                    key = board.epd()
                    uci, _ = course_service.course_move(course, gap.line, assumed, key)
                    if uci is None:
                        uci = course_service.recommend(await candidates_at(board, key, None))
                        if uci is None:
                            continue  # no engine lines yet: next round
                    assumed = {**assumed, key: uci}
                    wanted.append((list(gap.line), uci))
                    progressed = True
                if not progressed or len(wanted) >= COURSE_EXPLAIN_MAX:
                    break
            added = await explanation_service.request_explanations(
                db, color, wanted[:COURSE_EXPLAIN_MAX])
            if result is not None:  # the course's whole size (course-variations.md D1)
                fresh = await db.get(OpeningCourse, course_id, populate_existing=True)
                if fresh is not None:  # still there (it may have been deleted meanwhile)
                    fresh.planned_variations = variation_counts(result)[1]
                    fresh.planned_complete = int(not result.missing and not result.gaps)
                    await db.commit()
        if added:
            kick = getattr(app.state, "explanation_kick", None)
            if kick is not None:
                kick.set()
            logger.info(f"Course {course_id}: {added} explanations queued")
        return added
    except asyncio.CancelledError:
        raise
    except Exception:
        logger.exception(f"Course explanations failed for user {user_id} (course {course_id})")
        return 0


def schedule_course_explanations(app, user_id: int, course_id: int, *,
                                 session_factory=async_session) -> asyncio.Task | None:
    """Queue the whole course's explanations in the background, in a slot of
    its own (the step-by-step prefetch replaces its job on every step), one
    job per user. Off (None) when BUILDER_PREFETCH is (as in tests)."""
    if not settings.BUILDER_PREFETCH:
        return None
    jobs = getattr(app.state, "course_explain_jobs", None)
    if jobs is None:
        jobs = {}
        app.state.course_explain_jobs = jobs
    old = jobs.get(user_id)
    if old is not None and not old.done():
        old.cancel()
    task = asyncio.create_task(_run_course_explanations(app, user_id, course_id,
                                                        session_factory))
    jobs[user_id] = task
    return task


def _jobs(app) -> dict[int, asyncio.Task]:
    """user_id -> prefetch task, on app.state (main.py creates it)."""
    jobs = getattr(app.state, "builder_jobs", None)
    if jobs is None:
        jobs = {}
        app.state.builder_jobs = jobs
    return jobs


def cancel_prefetch(app, user_id: int) -> None:
    """Stop this user's background job, so a step in the foreground has the
    explorer to itself."""
    old = _jobs(app).get(user_id)
    if old is not None and not old.done():
        old.cancel()


def _replace_job(app, user_id: int, coro) -> asyncio.Task:
    """Run `coro` as this user's prefetch job, cancelling the one before."""
    jobs = _jobs(app)
    old = jobs.get(user_id)
    if old is not None and not old.done():
        old.cancel()
    task = asyncio.create_task(coro)
    jobs[user_id] = task
    return task
