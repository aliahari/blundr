"""
Woodpecker drills (specs/features/03-tactics/woodpecker.md): fixed sets of tactics from the
user's games, solved cycle after cycle against the clock. Never touches SM-2.
"""
import json

from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from ..db import get_db
from ..models.db_models import Tactic, User, WoodpeckerItem, WoodpeckerSet
from ..models.schemas import (
    AttemptOut,
    AttemptRequest,
    CreateSetRequest,
    CycleOut,
    MonthCount,
    SetDetailOut,
    SetOut,
    SlowPosition,
    WoodpeckerPosition,
    WoodpeckerSourcesOut,
)
from ..services import woodpecker_service as wp
from .deps import get_current_user

router = APIRouter(prefix="/woodpecker", tags=["woodpecker"])


async def _own_set(db: AsyncSession, user: User, set_id: int) -> WoodpeckerSet:
    wset = await db.get(WoodpeckerSet, set_id)
    if wset is None or wset.user_id != user.id:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Set not found")
    return wset


def _first_trainee_san(line_json: str) -> str:
    try:
        plies = json.loads(line_json).get("plies", [])
        return next((p["san"] for p in plies if p.get("accepted") is not None), "")
    except (ValueError, TypeError, AttributeError, KeyError):
        return ""


async def _cycle_out(db: AsyncSession, cycle: int, stats: wp.CycleStats,
                     seconds_by_item: dict[int, float]) -> CycleOut:
    slowest = []
    for item_id in stats.slowest:
        item = await db.get(WoodpeckerItem, item_id)
        tactic = await db.get(Tactic, item.tactic_id) if item and item.tactic_id else None
        slowest.append(SlowPosition(
            item_id=item_id, seconds=seconds_by_item.get(item_id, 0.0),
            san=_first_trainee_san(tactic.line) if tactic else "",
            themes=json.loads(tactic.themes) if tactic else [],
        ))
    return CycleOut(
        cycle=cycle, positions=stats.positions, correct=stats.correct,
        accuracy=stats.accuracy, total_seconds=stats.total_seconds,
        avg_seconds=stats.avg_seconds, slowest=slowest,
    )


async def _cycles_out(db: AsyncSession, wset: WoodpeckerSet) -> list[CycleOut]:
    attempts = await wp._attempts(db, wset)
    out = []
    for cycle, stats in await wp.cycles(db, wset):
        seconds = {a.item_id: a.seconds for a in attempts if a.cycle == cycle}
        out.append(await _cycle_out(db, cycle, stats, seconds))
    return out


async def _set_out(db: AsyncSession, wset: WoodpeckerSet,
                   cycles: list[CycleOut] | None = None) -> SetOut:
    if cycles is None:
        cycles = await _cycles_out(db, wset)
    done_in_cycle, cycle_seconds = await wp.current_progress(db, wset)
    previous = next((c for c in cycles if c.cycle == wset.cycle - 1), None)
    return SetOut(
        id=wset.id, name=wset.name, source=wset.source, source_month=wset.source_month,
        size=wset.size, positions=await wp.positions(db, wset), status=wset.status,
        cycle=wset.cycle, done_in_cycle=done_in_cycle, cycle_seconds=cycle_seconds,
        cycle_complete=await wp.cycle_complete(db, wset),
        last_cycle=cycles[-1] if cycles else None,
        target_seconds=previous.total_seconds / 2 if previous else None,
        created_at=wset.created_at, finished_at=wset.finished_at,
    )


@router.get("/sources", response_model=WoodpeckerSourcesOut)
async def sources(user: User = Depends(get_current_user),
                  db: AsyncSession = Depends(get_db)) -> WoodpeckerSourcesOut:
    """Months with qualifying tactics (in the user's timezone, newest first) and the total."""
    months = await wp.available_months(db, user)
    return WoodpeckerSourcesOut(
        months=[MonthCount(month=m, count=n) for m, n in months],
        recent=sum(n for _, n in months),
    )


@router.get("/sets", response_model=list[SetOut])
async def list_sets(user: User = Depends(get_current_user),
                    db: AsyncSession = Depends(get_db)) -> list[SetOut]:
    """The user's sets: the active one first, then newest first."""
    sets = (await db.scalars(
        select(WoodpeckerSet).where(WoodpeckerSet.user_id == user.id)
        .order_by(WoodpeckerSet.created_at.desc(), WoodpeckerSet.id.desc())
    )).all()
    sets = sorted(sets, key=lambda s: s.status != "active")  # stable: keeps newest first
    return [await _set_out(db, s) for s in sets]


@router.post("/sets", response_model=SetOut)
async def create_set(request: CreateSetRequest, user: User = Depends(get_current_user),
                     db: AsyncSession = Depends(get_db)) -> SetOut:
    if request.source == "month" and not request.month:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_ENTITY, "Pick a month")
    try:
        wset = await wp.create_set(db, user, request.source, request.month, request.size)
    except wp.ActiveSetExists as exc:
        raise HTTPException(status.HTTP_409_CONFLICT,
                            "Finish or stop your current set first") from exc
    except wp.TooFewPositions as exc:
        raise HTTPException(
            status.HTTP_400_BAD_REQUEST,
            f"Only {exc.count} positions there; a set needs at least {wp.MIN_POSITIONS}."
            " Sync more games first.",
        ) from exc
    return await _set_out(db, wset, [])


@router.get("/sets/{set_id}", response_model=SetDetailOut)
async def get_set(set_id: int, user: User = Depends(get_current_user),
                  db: AsyncSession = Depends(get_db)) -> SetDetailOut:
    wset = await _own_set(db, user, set_id)
    cycles = await _cycles_out(db, wset)
    base = await _set_out(db, wset, cycles)
    return SetDetailOut(**base.model_dump(), cycles=cycles)


@router.get("/sets/{set_id}/next", response_model=WoodpeckerPosition | None)
async def next_position(set_id: int, user: User = Depends(get_current_user),
                        db: AsyncSession = Depends(get_db)) -> WoodpeckerPosition | None:
    """The cycle's next position; null when the cycle is complete or the set isn't active."""
    wset = await _own_set(db, user, set_id)
    found = await wp.next_position(db, wset)
    if found is None:
        return None
    item, practice = found
    done_in_cycle, _ = await wp.current_progress(db, wset)
    return WoodpeckerPosition(
        item_id=item.id, set_id=wset.id, cycle=wset.cycle, index=done_in_cycle,
        positions=await wp.positions(db, wset), practice=practice,
    )


@router.post("/sets/{set_id}/attempts", response_model=AttemptOut)
async def post_attempt(set_id: int, request: AttemptRequest,
                       user: User = Depends(get_current_user),
                       db: AsyncSession = Depends(get_db)) -> AttemptOut:
    """Record a solve. A repeat for the same position and cycle is ignored; the attempt
    that completes the cycle gets the cycle's summary, once."""
    wset = await _own_set(db, user, set_id)
    try:
        stats = await wp.record_attempt(db, user, wset, request.item_id, request.cycle,
                                        request.correct, request.seconds)
    except wp.CycleMismatch as exc:
        raise HTTPException(status.HTTP_409_CONFLICT, "Not this set's current cycle") from exc
    except KeyError as exc:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Position not in this set") from exc
    cycles = await _cycles_out(db, wset)
    cycle_end = next((c for c in cycles if c.cycle == request.cycle), None) if stats else None
    return AttemptOut(cycle_end=cycle_end, set=await _set_out(db, wset, cycles))


@router.post("/sets/{set_id}/next-cycle", response_model=SetOut)
async def next_cycle(set_id: int, user: User = Depends(get_current_user),
                     db: AsyncSession = Depends(get_db)) -> SetOut:
    wset = await _own_set(db, user, set_id)
    try:
        await wp.start_next_cycle(db, wset)
    except wp.CycleMismatch as exc:
        raise HTTPException(status.HTTP_409_CONFLICT,
                            "The cycle isn't complete or the set is finished") from exc
    return await _set_out(db, wset)


@router.post("/sets/{set_id}/stop", response_model=SetOut)
async def stop(set_id: int, user: User = Depends(get_current_user),
               db: AsyncSession = Depends(get_db)) -> SetOut:
    wset = await _own_set(db, user, set_id)
    await wp.stop_set(db, wset)
    return await _set_out(db, wset)
