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
from ..models.db_models import TrainingRun, User, utcnow
from ..models.schemas import RING_AREAS, RingOut, TrainingRunRequest
from .deps import get_current_user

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
