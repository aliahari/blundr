"""
Opening courses: the move recommendation, how a course card's first review
is scheduled, and what a course step shows
(specs/features/02-openings/opening-course.md).
"""
from collections.abc import Awaitable, Callable, Mapping, Sequence
from dataclasses import dataclass
from datetime import UTC, date, datetime, time, timedelta

import chess
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.config import settings
from app.models.db_models import TRAINED, OpeningCourse, OpeningName, RepertoireMove, ReviewCard
from app.models.schemas import CandidateRow, CourseStep, Drill, OpeningLabel
from app.services.course_walk import next_target, variation_counts
from app.services.explanation_service import (
    explanation_response,
    preferred_explanation,
    their_move_at,
)
from app.services.repertoire_builder import Walk

FIRST_REVIEWS_PER_DAY = 15
DRILL_CLEAN_RUNS = 2  # clean runs in a row before the next variation


@dataclass(frozen=True)
class MoveOption:
    """A move at the user's turn, as the move rules see it (a `CandidateRow`
    has the same attributes)."""
    uci: str
    engine_rank: int | None
    eval_cp: int | None
    theory: bool
    level_score: float | None = None
    level_games: int = 0


def allowed_moves(candidates: Sequence) -> list:
    """The engine moves a course accepts (spec C1 step 1): within
    COURSE_WINDOW_CP of the engine's best, or COURSE_THEORY_WINDOW_CP for a
    theory move; by engine rank. [] without rated engine moves."""
    rated = [c for c in candidates if c.engine_rank is not None and c.eval_cp is not None]
    if not rated:
        return []
    best = max(c.eval_cp for c in rated)
    window, theory_window = settings.COURSE_WINDOW_CP, settings.COURSE_THEORY_WINDOW_CP
    return sorted(
        (c for c in rated if best - c.eval_cp <= (theory_window if c.theory else window)),
        key=lambda c: c.engine_rank,
    )


def recommend(candidates: Sequence) -> str | None:
    """The move to suggest at the user's turn, or None without engine moves
    (spec C1): the engine's highest-ranked theory move within
    COURSE_WINDOW_CP of its best, else its highest-ranked move; another allowed move replaces it only
    when both have COURSE_LEVEL_MIN_GAMES games at the user's level and it
    scores COURSE_LEVEL_GAP more there (the best such move). Engine moves
    without evals: the engine's first."""
    engine = sorted((c for c in candidates if c.engine_rank is not None),
                    key=lambda c: c.engine_rank)
    if not engine:
        return None
    allowed = allowed_moves(engine)
    if not allowed:
        return engine[0].uci
    # Theory is preferred only within the normal window: the wider theory
    # window lets it in (also good) without trading a clearly better move for it
    best = max(c.eval_cp for c in allowed)
    pick = next((c for c in allowed
                 if c.theory and best - c.eval_cp <= settings.COURSE_WINDOW_CP), allowed[0])

    min_games, gap = settings.COURSE_LEVEL_MIN_GAMES, settings.COURSE_LEVEL_GAP

    def rated(c) -> bool:
        return c.level_score is not None and c.level_games >= min_games

    if rated(pick):
        better = [c for c in allowed if c is not pick and rated(c)
                  and c.level_score - pick.level_score >= gap - 1e-9]
        if better:
            pick = max(better, key=lambda c: (c.level_score, -c.engine_rank))
    return pick.uci


def also_good(candidates: Sequence, course_uci: str) -> list[str]:
    """The sound alternatives to the course move (spec C2): the allowed moves
    other than it."""
    return [c.uci for c in allowed_moves(candidates) if c.uci != course_uci]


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
               TRAINED, ReviewCard.last_reviewed_at.is_not(None))
        .limit(1)
    ) is not None


def drilled_line(course: OpeningCourse) -> list[str] | None:
    """The variation being drilled, or None (no drill, or one pending until
    the variation's end is reached)."""
    return course.drill_uci.split() if course.drill_uci else None


def shown_total(course: OpeningCourse, live_total: int) -> tuple[int, bool]:
    """The variation total to show and whether it is the whole course: the
    larger of the live count and the job's planned one (course-variations.md D2)."""
    return max(live_total, course.planned_variations or 0), bool(course.planned_complete)


def drill_out(course: OpeningCourse) -> Drill | None:
    line = drilled_line(course)
    if line is None:
        return None
    return Drill(line=line, clean_runs=course.drill_clean, needed=DRILL_CLEAN_RUNS)


def start_drill_pending(course: OpeningCourse) -> None:
    """A new move was learned: the current variation is drilled once its end
    is reached. A swap on a drilled line changes the line, so its drill starts over."""
    course.drill_uci, course.drill_clean = "", 0


def record_drill_run(course: OpeningCourse, clean: bool) -> None:
    """Count a run of the drill: a clean one adds to the streak, a wrong move
    resets it; enough clean runs in a row end the drill."""
    course.drill_clean = course.drill_clean + 1 if clean else 0
    if course.drill_clean >= DRILL_CLEAN_RUNS:
        course.drill_uci, course.drill_clean = None, 0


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


async def _reply_their_move(
    course: OpeningCourse, board: chess.Board, line: list[str], uci: str,
    repertoire: Mapping[str, str], db: AsyncSession,
) -> str | None:
    """Why the opponent plays `uci` at `line`: from an explanation of the
    position it reaches, the user's own reply there first."""
    after = board.copy()
    after.push_uci(uci)
    key = after.epd()
    mine, _ = course_move(course, [*line, uci], repertoire, key)
    return await their_move_at(db, key, mine)


async def _yours_their_move(db: AsyncSession, key: str, uci: str, explanation, n: int) -> str | None:
    """Why the opponent played the move just before the user's turn at `key`."""
    if n == 0:
        return None
    if explanation is not None and explanation.their_move:
        return explanation.their_move
    return await their_move_at(db, key, uci)


async def opening_at(db: AsyncSession, line: list[str]) -> OpeningLabel | None:
    """The deepest named opening along `line` (uci from the start), or None."""
    board = chess.Board()
    keys = [board.epd()]
    for uci in line:
        board.push_uci(uci)
        keys.append(board.epd())
    rows = {k: (eco, name) for k, eco, name in (await db.execute(
        select(OpeningName.position_key, OpeningName.eco, OpeningName.name)
        .where(OpeningName.position_key.in_(keys))
    )).all()}
    named = next((rows[k] for k in reversed(keys) if k in rows), None)
    return OpeningLabel(eco=named[0], name=named[1]) if named else None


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
    given its walk. Sets `course.finished_at` when the walk has no gaps left
    (and no drill is pending), and clears it otherwise. Raises EngineBusy when
    the user's move can't be chosen yet (no candidates at all).

    The drill: a pending one starts when a variation's end is reached; while
    one runs, the step follows the drilled line (from the start, for a line
    off it), every move of the user's `known`, with no options."""
    spine = course.spine_uci.split()
    drilled = drilled_line(course)
    if drilled is not None and drilled[:len(line)] != line:
        line = []  # off the drilled line: the drill starts over
    board = chess.Board()
    for uci in line:
        board.push_uci(uci)
    key, n = board.epd(), len(line)
    opening = await opening_at(db, line)

    # The end of a variation: no gap at or below `line`
    at_end = not any(gap.line[:n] == line for gap in result.gaps)
    if drilled is None and course.drill_uci == "" and at_end:
        course.drill_uci, course.drill_clean = " ".join(line) or None, 0
        drilled = drilled_line(course)

    if not result.gaps and course.drill_uci is None:
        if course.finished_at is None:
            course.finished_at = datetime.now(UTC).replace(tzinfo=None)
    else:
        course.finished_at = None  # more data, a swap or a drill left to do
    done, live_total = variation_counts(result)
    total, complete = shown_total(course, live_total)
    on_spine = n < len(spine) and spine[:n] == line

    def step(kind: str, **fields) -> CourseStep:
        return CourseStep(kind=kind, fen=board.fen(), done=done, total=total,
                          complete=complete, finished=course.finished_at is not None, drill=drill_out(course),
                          opening=opening, **fields)

    if drilled is not None:
        if n == len(drilled):
            return step("end")
        uci = drilled[n]
        san = board.san(chess.Move.from_uci(uci))
        if (n % 2 == 0) != (course.color == "white"):
            return step("theirs", move_uci=uci, move_san=san, on_spine=on_spine,
                        share=_reply_share(result, key, uci),
                        their_move=await _reply_their_move(course, board, line, uci,
                                                           repertoire, db))
        candidates = await candidates_at(board, key, uci)
        row = next((c for c in candidates if c.uci == uci), None)
        explanation = await preferred_explanation(db, key, uci)
        shown = explanation_response(explanation) if explanation else None
        _, fallback = course_move(course, line, repertoire, key)
        return step(
            "yours", move_uci=uci, move_san=san, known=True, on_spine=on_spine,
            explanation=shown, why=why_line(row, fallback), also_good=also_good(candidates, uci),
            their_move=await _yours_their_move(db, key, uci, shown, n),
        )

    if at_end:
        return step("end")

    if (n % 2 == 0) != (course.color == "white"):
        uci = next_target(result, line)[n]
        return step("theirs", move_uci=uci, move_san=board.san(chess.Move.from_uci(uci)),
                    on_spine=on_spine, share=_reply_share(result, key, uci),
                    their_move=await _reply_their_move(course, board, line, uci, repertoire, db))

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
    shown = explanation_response(explanation) if explanation else None
    return step(
        "yours", move_uci=uci, move_san=board.san(chess.Move.from_uci(uci)),
        known=chosen == uci and await _introduced(db, course, key, uci), on_spine=on_spine,
        explanation=shown, their_move=await _yours_their_move(db, key, uci, shown, n),
        why=f"{reason} {why_line(row, '')}".strip() if reason else why_line(row, fallback),
        options=[] if on_spine else candidates, also_good=also_good(candidates, uci),
    )
