"""
Opening courses: the move recommendation and how a course card's first review
is scheduled (specs/features/02-openings/opening-course.md).
"""
from datetime import UTC, date, datetime, time, timedelta

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.db_models import RepertoireMove, ReviewCard
from app.models.schemas import CandidateRow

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
