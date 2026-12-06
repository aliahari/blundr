"""
Daily rings (specs/features/app-structure/daily-rings.md): training items
finished today, per area, against the user's goals.
"""
from datetime import UTC, datetime, timedelta
from zoneinfo import ZoneInfo

from fastapi import APIRouter, Depends, Response, status
from sqlalchemy import func, select
from sqlalchemy.dialects.sqlite import insert
from sqlalchemy.ext.asyncio import AsyncSession

from ..db import get_db
from ..models.db_models import OpeningCourse, TrainingRun, User, utcnow
from ..models.schemas import RING_AREAS, PlanArea, RingOut, TrainingRunRequest
from .courses import _accepted_rows, _due_variations
from .deps import get_current_user
from .reviews import ENDGAME_DUE_MAX, _due_card_list

# The most tactic cards read to count the due items
TACTIC_DUE_MAX = 1000

router = APIRouter(prefix="/training", tags=["training"])


def day_start_utc(now: datetime, tz_name: str) -> datetime:
    """The user's last local midnight, as a naive UTC datetime (how the
    database stores times)."""
    local = now.astimezone(ZoneInfo(tz_name))
    midnight = local.replace(hour=0, minute=0, second=0, microsecond=0)
    # Some zones skip midnight on DST days; the wall-clock replace above can then
    # land after `now` in absolute terms, so step back a day if it did.
    if midnight > local:
        midnight -= timedelta(days=1)
    return midnight.astimezone(UTC).replace(tzinfo=None)


@router.post("/runs", status_code=status.HTTP_204_NO_CONTENT)
async def post_run(
    request: TrainingRunRequest,
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> Response:
    """Record a finished run; a repeated run_id (a retry) is ignored."""
    await db.execute(
        insert(TrainingRun)
        .values(user_id=user.id, area=request.area, ref=request.ref, run_id=request.run_id,
                finished_at=utcnow().replace(tzinfo=None))
        .on_conflict_do_nothing(index_elements=["user_id", "run_id"])
    )
    await db.commit()
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@router.get("/today", response_model=list[RingOut])
async def today(
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> list[RingOut]:
    """Runs finished since the user's local midnight, per area in RING_AREAS."""
    return await _rings(db, user)


async def _rings(db: AsyncSession, user: User) -> list[RingOut]:
    since = day_start_utc(utcnow(), user.timezone)
    rows = await db.execute(
        select(TrainingRun.area, func.count())
        .where(TrainingRun.user_id == user.id, TrainingRun.finished_at >= since)
        .group_by(TrainingRun.area)
    )
    done = dict(rows.all())
    goals = {"openings": user.goal_openings, "tactics": user.goal_tactics,
             "endgames": user.goal_endgames}
    return [RingOut(area=area, done=done.get(area, 0), goal=goals[area]) for area in RING_AREAS]


async def _due_by_area(db: AsyncSession, user: User) -> dict[str, int]:
    """Items due now, in what one training run is: opening variations, tactics, endgames."""
    openings, rows_by_color = 0, {}
    for course in await db.scalars(
        select(OpeningCourse).where(OpeningCourse.user_id == user.id)
    ):
        if course.color not in rows_by_color:
            rows_by_color[course.color] = await _accepted_rows(db, user.id, course.color)
        openings += _due_variations(course.id, course.color, rows_by_color[course.color])
    tactics = await _due_card_list(db, user, TACTIC_DUE_MAX, ["tactic"], 0)
    endgames = await _due_card_list(db, user, ENDGAME_DUE_MAX, ["endgame"], 0)
    return {
        "openings": openings,
        "tactics": len({c.tactic_id for c in tactics}),
        "endgames": len({c.endgame_id for c in endgames}),
    }


@router.get("/plan", response_model=list[PlanArea])
async def plan(
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> list[PlanArea]:
    """Today's rings plus what is due and what is left of each goal."""
    due = await _due_by_area(db, user)
    return [
        PlanArea(**ring.model_dump(), due=due[ring.area],
                 todo=min(max(ring.goal - ring.done, 0), due[ring.area]))
        for ring in await _rings(db, user)
    ]
