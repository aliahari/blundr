"""
Opening courses: the move recommendation, how a course card's first review
is scheduled, and what a course step shows
(specs/features/02-openings/opening-course.md).
"""
from collections.abc import Awaitable, Callable, Mapping
from datetime import UTC, date, datetime, time, timedelta

import chess
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.db_models import OpeningCourse, RepertoireMove, ReviewCard
from app.models.schemas import CandidateRow, CourseStep
from app.services.course_walk import next_target, variation_counts
from app.services.explanation_service import explanation_response, preferred_explanation
from app.services.repertoire_builder import Walk

RECOMMEND_WINDOW_CP = 50  # candidates lie this close to the engine's best
MIN_LEVEL_GAMES = 50  # fewer games at the user's level say nothing about a move
FIRST_REVIEWS_PER_DAY = 15


def recommend(candidates: list[CandidateRow]) -> str | None:
    """The move to suggest at the user's turn, or None without engine moves.

    Among the engine's moves within 50 cp of its best: the best `level_score`
    (moves with 50+ games at the user's level only), else the most-played
    master move, else the engine's best.
    """
    engine = sorted((c for c in candidates if c.engine_rank is not None),
                    key=lambda c: c.engine_rank)
    if not engine:
        return None
    rated = [c.eval_cp for c in engine if c.eval_cp is not None]
    if rated:
        best = max(rated)
        engine = [c for c in engine
                  if c.eval_cp is not None and best - c.eval_cp <= RECOMMEND_WINDOW_CP]
    else:
        engine = engine[:1]

    level = [c for c in engine if c.level_games >= MIN_LEVEL_GAMES and c.level_score is not None]
    if level:
        return max(level, key=lambda c: (c.level_score, -c.engine_rank)).uci
    masters = [c for c in engine if c.master_games > 0]
    if masters:
        return max(masters, key=lambda c: (c.master_games, -c.engine_rank)).uci
    return engine[0].uci


def _day_start(day: date) -> datetime:
    """Midnight UTC, naive: how the database stores datetimes."""
    return datetime.combine(day, time.min)


async def first_due_day(user_id: int, db: AsyncSession) -> date:
    """The first day from tomorrow on with fewer than 15 of the user's course
    cards falling due, so first reviews spread out."""
    tomorrow = datetime.now(UTC).date() + timedelta(days=1)
    rows = (await db.execute(
        select(func.date(ReviewCard.due_at), func.count())
        .join(RepertoireMove, RepertoireMove.id == ReviewCard.repertoire_move_id)
        .where(ReviewCard.user_id == user_id, ReviewCard.kind == "opening",
               RepertoireMove.source == "course", ReviewCard.due_at >= _day_start(tomorrow))
        .group_by(func.date(ReviewCard.due_at))
    )).all()
    counts = dict(rows)
    day = tomorrow
    while counts.get(day.isoformat(), 0) >= FIRST_REVIEWS_PER_DAY:
        day += timedelta(days=1)
    return day


def introduce(card: ReviewCard, due: date) -> None:
    """Count the course's first showing of a move as the card's introduction:
    seen (so it uses no new-card quota and isn't shown as new), first review on `due`."""
    card.last_reviewed_at = datetime.now(UTC).replace(tzinfo=None)
    card.due_at = _day_start(due)


async def _introduced(db: AsyncSession, course: OpeningCourse, key: str, uci: str) -> bool:
    """`uci` is the course's user's repertoire move at `key` and its card has
    been introduced (seen)."""
    return await db.scalar(
        select(ReviewCard.id)
        .join(RepertoireMove, RepertoireMove.id == ReviewCard.repertoire_move_id)
        .where(RepertoireMove.user_id == course.user_id, RepertoireMove.color == course.color,
               RepertoireMove.position_key == key, RepertoireMove.move_uci == uci,
               ReviewCard.last_reviewed_at.is_not(None))
        .limit(1)
    ) is not None


# (board, position key, the move to include) -> the choices at the user's turn
CandidatesAt = Callable[[chess.Board, str, str | None], Awaitable[list[CandidateRow]]]


def _pct(x: float) -> int:
    return round(x * 100)


def why_line(row: CandidateRow | None, fallback: str) -> str:
    """The number-based reason for a move, e.g. "Engine's top move. Scores 58%
    at your level, played in 41% of games."; `fallback` without numbers."""
    parts = []
    if row is not None:
        if row.engine_rank == 1:
            parts.append("Engine's top move.")
        elif row.engine_rank is not None:
            parts.append(f"Engine's choice #{row.engine_rank}.")
        score = row.level_score
        share = row.level_share if row.level_games else None
        if score is not None and share is not None:
            parts.append(f"Scores {_pct(score)}% at your level, played in {_pct(share)}% of games.")
        elif score is not None:
            parts.append(f"Scores {_pct(score)}% at your level.")
        elif share is not None:
            parts.append(f"Played in {_pct(share)}% of games at your level.")
        elif row.master_games:
            parts.append(f"Played in {row.master_games} master games.")
    return " ".join(parts) or fallback


def _reply_share(result: Walk, key: str, uci: str) -> float | None:
    here = result.replies.get(key) or []
    total = sum(games for _, games in here)
    games = next((g for reply, g in here if reply == uci), None)
    return round(games / total, 3) if games is not None and total else None


class EngineBusy(Exception):
    """No move to suggest yet: no engine lines and no data. Retry shortly."""


def _most_played(candidates: list[CandidateRow]) -> tuple[str, str]:
    """Without engine lines: the most-played master move, else the most-played
    move at the user's level, with the reason; EngineBusy without either."""
    masters = [c for c in candidates if c.master_games > 0]
    if masters:
        return max(masters, key=lambda c: c.master_games).uci, "Most played by masters here."
    level = [c for c in candidates if c.level_games > 0]
    if level:
        return max(level, key=lambda c: c.level_games).uci, "Most played at your level."
    raise EngineBusy


def course_move(
    course: OpeningCourse, line: list[str], repertoire: Mapping[str, str], key: str,
) -> tuple[str | None, str]:
    """The user's move a course plays at `line` (position `key`) before any
    recommendation, with its fallback reason: the spine's move on the spine,
    else the repertoire move, else (None, ...) for recommend() to choose."""
    spine = course.spine_uci.split()
    n = len(line)
    if n < len(spine) and spine[:n] == line:
        return spine[n], "The move of this line."
    if key in repertoire:
        return repertoire[key], "Your repertoire move."
    return None, "Blundr's pick here."


async def course_step(
    db: AsyncSession,
    *,
    course: OpeningCourse,
    line: list[str],
    result: Walk,
    repertoire: Mapping[str, str],
    candidates_at: CandidatesAt,
) -> CourseStep:
    """The step at `line` (legal uci moves from the start) of the course,
    given its walk. Sets `course.finished_at` when the walk has no gaps left,
    and clears it when it has gaps again. Raises EngineBusy when the user's
    move can't be chosen yet (no candidates at all)."""
    spine = course.spine_uci.split()
    board = chess.Board()
    for uci in line:
        board.push_uci(uci)
    key, n = board.epd(), len(line)
    if not result.gaps:
        if course.finished_at is None:
            course.finished_at = datetime.now(UTC).replace(tzinfo=None)
    else:
        course.finished_at = None  # more data or a swap opened new variations
    done, total = variation_counts(result)
    on_spine = n < len(spine) and spine[:n] == line

    def step(kind: str, **fields) -> CourseStep:
        return CourseStep(kind=kind, fen=board.fen(), done=done, total=total,
                          finished=course.finished_at is not None, **fields)

    # The end of a variation: no gap at or below `line`
    if not any(gap.line[:n] == line for gap in result.gaps):
        return step("end")

    if (n % 2 == 0) != (course.color == "white"):
        uci = next_target(result, line)[n]
        return step("theirs", move_uci=uci, move_san=board.san(chess.Move.from_uci(uci)),
                    on_spine=on_spine, share=_reply_share(result, key, uci))

    chosen = repertoire.get(key)
    uci, fallback = course_move(course, line, repertoire, key)
    candidates = await candidates_at(board, key, uci)
    reason = ""
    if uci is None:
        uci = recommend(candidates)
        if uci is None:  # no engine lines (busy): the data's most-played move
            uci, reason = _most_played(candidates)
    row = next((c for c in candidates if c.uci == uci), None)
    explanation = await preferred_explanation(db, key, uci)
    return step(
        "yours", move_uci=uci, move_san=board.san(chess.Move.from_uci(uci)),
        known=chosen == uci and await _introduced(db, course, key, uci), on_spine=on_spine,
        explanation=explanation_response(explanation) if explanation else None,
        why=f"{reason} {why_line(row, '')}".strip() if reason else why_line(row, fallback),
        options=[] if on_spine else candidates,
    )
