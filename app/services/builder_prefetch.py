"""
Getting ahead of the user (specs/features/02-openings/repertoire-builder.md):
while they choose a move, fetch the explorer data and engine lines the next
few gaps need, so each step opens straight away.

One job per user: a newer one (after another pick, or a depth change)
cancels the old. Explorer requests still go one at a time per user
(explorer_service), and the engine only runs when it's free (wait=0), so game
analysis keeps priority.
"""
import asyncio
import logging

import chess
from sqlalchemy import select

from ..config import settings
from ..db import async_session
from ..models.db_models import OpeningCourse, RepertoireMove, User
from . import builder_service, course_service, explanation_service
from .course_walk import course_walk, next_target
from .engine_lines import get_engine_lines
from .explanation_service import ClaudeClient

logger = logging.getLogger(__name__)

PREFETCH_GAPS = 4
PREFETCH_BUDGET_S = 30.0
LEVEL_BUDGET_S = 10.0
LIKELY_PICKS = 2  # the top moves at the user's level in the position on screen
FOCUS_REPLIES = 6  # opponent replies prepared at the position on screen


async def _run(app, user_id: int, color: str, depth: int, session_factory,
               focus: list[str] | None = None) -> None:
    try:
        async with session_factory() as db:
            user = await db.get(User, user_id)
            if user is None:
                return
            rows = (await db.execute(select(RepertoireMove).where(
                RepertoireMove.user_id == user_id, RepertoireMove.color == color,
            ))).scalars().all()
            repertoire = {r.position_key: r.move_uci for r in rows}
            book = getattr(app.state, "masters_book", None)
            masters = book if book is not None and book.available else None
            http = app.state.oauth_http
            if focus is not None:
                await _prepare_around(db, http, user, color, focus)
            result, _ = await builder_service.next_gaps(
                db, http=http, masters=masters, user=user, color=color, depth=depth,
                repertoire=repertoire, my_games={}, budget_s=PREFETCH_BUDGET_S,
            )
            levels = {}
            for gap in result.gaps[:PREFETCH_GAPS]:
                levels[gap.key] = await builder_service.level_moves(
                    db, http, user, gap.key, budget_s=LEVEL_BUDGET_S)
                await get_engine_lines(db, gap.key, wait=0)
            if result.gaps:
                await _follow_likely_picks(db, http, user, result.gaps[0].key,
                                           levels.get(result.gaps[0].key))
    except asyncio.CancelledError:
        raise
    except Exception:
        logger.exception(f"Builder prefetch failed for user {user_id} ({color})")


async def _follow_likely_picks(db, http, user: User, key: str, level) -> None:
    """The user is about to pick in `key`: fetch the replies after the moves
    players at their level choose most there, and what players do after the
    likeliest reply to the top one, so the step after the pick is cached too."""
    picks = [m.uci for m in (level or [])[:LIKELY_PICKS]]
    board = chess.Board(key + " 0 1")
    for i, uci in enumerate(picks):
        board.push(chess.Move.from_uci(uci))
        replies = await builder_service.level_moves(db, http, user, board.epd(),
                                                    budget_s=LEVEL_BUDGET_S)
        if i == 0 and replies:
            board.push(chess.Move.from_uci(replies[0].uci))
            await builder_service.level_moves(db, http, user, board.epd(), budget_s=LEVEL_BUDGET_S)
            await get_engine_lines(db, board.epd(), wait=0)
            board.pop()
        board.pop()


async def _prepare_around(db, http, user: User, color: str, focus: list[str]) -> None:
    """The position on screen first: at the opponent's turn, the positions after
    each likely reply (the user clicks one next); at the user's turn, the
    positions after their likeliest picks."""
    board = chess.Board()
    for uci in focus:
        board.push(chess.Move.from_uci(uci))
    key = board.epd()
    level = await builder_service.level_moves(db, http, user, key, budget_s=LEVEL_BUDGET_S)
    if (board.turn == chess.WHITE) == (color == "white"):
        await _follow_likely_picks(db, http, user, key, level)
        return
    await _prepare_replies(db, http, user, board, level)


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
                RepertoireMove.user_id == user_id, RepertoireMove.color == color,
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
                RepertoireMove.user_id == user_id, RepertoireMove.color == color,
            ))).scalars().all()
            repertoire = {r.position_key: r.move_uci for r in rows}
            assumed = dict(repertoire)
            book = getattr(app.state, "masters_book", None)
            masters = book if book is not None and book.available else None
            http = app.state.oauth_http
            candidates_at = course_candidates_at(
                db, http, masters, user, color, level_budget=lambda: LEVEL_BUDGET_S, engine_wait=0)

            wanted: list[tuple[list[str], str]] = []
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


def schedule_prefetch(app, user_id: int, color: str, depth: int, *,
                      focus: list[str] | None = None,
                      session_factory=async_session) -> asyncio.Task:
    """Start preparing for this user, replacing any older job: around the
    position on screen (`focus`, uci from the start), then the next gaps."""
    return _replace_job(app, user_id, _run(app, user_id, color, depth, session_factory, focus))


def _replace_job(app, user_id: int, coro) -> asyncio.Task:
    """Run `coro` as this user's prefetch job, cancelling the one before."""
    jobs = _jobs(app)
    old = jobs.get(user_id)
    if old is not None and not old.done():
        old.cancel()
    task = asyncio.create_task(coro)
    jobs[user_id] = task
    return task
