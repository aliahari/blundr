"""
Woodpecker drills (specs/features/03-tactics/woodpecker.md): a fixed set of
tactics from the user's games, solved cycle after cycle against the clock.

Attempts live in their own table and never touch SM-2 (review_cards /
review_logs). The pure helpers come first; the DB functions follow.
"""
import json
import logging
import random
from dataclasses import dataclass, field
from datetime import UTC, date, datetime

from sqlalchemy import func, select
from sqlalchemy.dialects.sqlite import insert
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from ..config import settings
from ..models.db_models import (
    AnalyzedGame,
    Tactic,
    User,
    WoodpeckerAttempt,
    WoodpeckerItem,
    WoodpeckerSet,
)
from ..models.schemas import TacticPractice
from .progress_service import month_of
from .tactic_payload import Moment, same_moment, tactic_payload

logger = logging.getLogger(__name__)


@dataclass(frozen=True)
class CycleStats:
    positions: int
    correct: int
    accuracy: float  # 0..1, 0.0 when positions == 0
    total_seconds: float
    avg_seconds: float
    slowest: list[int] = field(default_factory=list)  # up to 5 item ids, slowest first


def cycle_order(item_ids: list[int], set_id: int, cycle: int,
                moments: dict[int, Moment] | None = None) -> list[int]:
    """The cycle's shuffled order: fixed by (set, cycle), different each cycle. With
    `moments` (item id -> its tactic's moment), respaced so no two neighbours are from
    the same game moment where that can be done (tactics-polish.md, S3)."""
    order = sorted(item_ids)
    random.Random(f"{set_id}:{cycle}").shuffle(order)
    return respace(order, moments) if moments else order


def respace(order: list[int], moments: dict[int, Moment]) -> list[int]:
    """`order` with close neighbours (same_moment) moved apart, deterministically: walking
    the list, an item close to the one before it swaps with the nearest later item that
    fits between its new neighbours; when none does, the item moves back to the first
    earlier gap it fits (if taking it out leaves no new close pair); else it stays."""
    out = list(order)

    def close(a: int, b: int) -> bool:
        return a in moments and b in moments and same_moment(moments[a], moments[b])

    def fits(item: int, left: int | None, right: int | None) -> bool:
        return not (left is not None and close(item, left)) and not (
            right is not None and close(item, right))

    i = 1
    while i < len(out):
        if not close(out[i - 1], out[i]):
            i += 1
            continue
        swapped = False
        for j in range(i + 1, len(out)):
            right = out[i] if j == i + 1 else out[i + 1]
            if fits(out[j], out[i - 1], right):
                out[i], out[j] = out[j], out[i]
                swapped = True
                break
        if not swapped:
            item = out[i]
            after = out[i + 1] if i + 1 < len(out) else None
            if after is None or not close(out[i - 1], after):
                for k in range(i):  # the gap before out[k]
                    if fits(item, out[k - 1] if k > 0 else None, out[k]):
                        out.pop(i)
                        out.insert(k, item)
                        break
        i += 1
    return out


def cycle_summary(attempts: list[tuple[int, bool, float]]) -> CycleStats:
    """(item_id, correct, seconds) per attempt → the cycle's stats."""
    n = len(attempts)
    if n == 0:
        return CycleStats(0, 0, 0.0, 0.0, 0.0, [])
    correct = sum(1 for _, ok, _ in attempts if ok)
    total = float(sum(s for _, _, s in attempts))
    slowest = [i for i, _, _ in sorted(attempts, key=lambda a: -a[2])[:5]]
    return CycleStats(n, correct, correct / n, total, total / n, slowest)


def is_done(stats: CycleStats, *, accuracy: float | None = None,
            seconds: float | None = None) -> bool:
    """A cycle that finishes the set: right first time often enough, fast enough."""
    if stats.positions == 0:
        return False
    min_accuracy = settings.WOODPECKER_DONE_ACCURACY if accuracy is None else accuracy
    max_seconds = settings.WOODPECKER_DONE_SECONDS if seconds is None else seconds
    return stats.accuracy >= min_accuracy and stats.avg_seconds < max_seconds


def set_name(source: str, month: str | None, size: int, count: int) -> str:
    """"November 2026 · 50 positions" / "50 most recent" (count = the set's real size)."""
    if source == "month" and month:
        year, mon = (int(p) for p in month.split("-"))
        return f"{date(year, mon, 1):%B %Y} · {count} positions"
    return f"{count} most recent"


def has_trainee_step(line_json: str) -> bool:
    """Whether a tactic's line has a ply for the trainee to play."""
    try:
        line = json.loads(line_json)
        return any(p.get("accepted") is not None for p in line.get("plies", []))
    except (ValueError, TypeError, AttributeError):
        return False


def card_type_for(outcome: str) -> str:
    """One position per tactic: missed → find, allowed → spot."""
    if outcome == "missed":
        return "find"
    if outcome == "allowed":
        return "spot"
    raise ValueError(f"no Woodpecker position for a {outcome!r} tactic")


# --- Database ----------------------------------------------------------------

MIN_POSITIONS = 10
SIZES = (25, 50, 100)


class ActiveSetExists(Exception):
    """The user already has an active set (one at a time)."""


class TooFewPositions(Exception):
    def __init__(self, count: int):
        super().__init__(f"only {count} positions")
        self.count = count


class CycleMismatch(Exception):
    """An attempt or a new cycle that doesn't fit the set's current cycle."""


def _naive_utc() -> datetime:
    return datetime.now(UTC).replace(tzinfo=None)


async def qualifying(db: AsyncSession, user: User) -> list[tuple[Tactic, AnalyzedGame]]:
    """The user's missed and allowed tactics with a trainee step, newest game first."""
    rows = (await db.execute(
        select(Tactic, AnalyzedGame)
        .join(AnalyzedGame, AnalyzedGame.id == Tactic.game_id)
        .where(Tactic.user_id == user.id, Tactic.outcome.in_(("missed", "allowed")))
        .order_by(AnalyzedGame.played_at.desc(), Tactic.ply.desc(), Tactic.id.desc())
    )).all()
    return [(t, g) for t, g in rows if has_trainee_step(t.line)]


async def available_months(db: AsyncSession, user: User) -> list[tuple[str, int]]:
    """Months with qualifying tactics and their counts, newest first."""
    counts: dict[str, int] = {}
    for _, game in await qualifying(db, user):
        month = month_of(game.played_at, user.timezone)
        counts[month] = counts.get(month, 0) + 1
    return sorted(counts.items(), reverse=True)


async def active_set(db: AsyncSession, user: User) -> WoodpeckerSet | None:
    return await db.scalar(select(WoodpeckerSet).where(
        WoodpeckerSet.user_id == user.id, WoodpeckerSet.status == "active"))


async def create_set(db: AsyncSession, user: User, source: str, month: str | None,
                     size: int) -> WoodpeckerSet:
    """Make a set: the most recent qualifying tactics of the source, at most `size`.
    Raises ActiveSetExists or TooFewPositions. Commits."""
    if size not in SIZES:
        raise ValueError(f"size must be one of {SIZES}")
    if source == "month" and not month:
        raise ValueError("a month set needs a month")
    if await active_set(db, user) is not None:
        raise ActiveSetExists()
    pool = await qualifying(db, user)
    if source == "month":
        pool = [(t, g) for t, g in pool if month_of(g.played_at, user.timezone) == month]
    if len(pool) < MIN_POSITIONS:
        raise TooFewPositions(len(pool))
    chosen = pool[:size]
    wset = WoodpeckerSet(
        user_id=user.id, name=set_name(source, month, size, len(chosen)), source=source,
        source_month=month if source == "month" else None, size=size, status="active", cycle=1,
    )
    db.add(wset)
    try:
        await db.flush()
    except IntegrityError as exc:  # another request made an active set meanwhile
        await db.rollback()
        raise ActiveSetExists() from exc
    for position, (tactic, _) in enumerate(chosen):
        db.add(WoodpeckerItem(
            set_id=wset.id, kind="tactic", tactic_id=tactic.id,
            card_type=card_type_for(tactic.outcome), position=position,
        ))
    await db.commit()
    return wset


async def _live_items(db: AsyncSession, wset: WoodpeckerSet) -> list[WoodpeckerItem]:
    return list((await db.scalars(select(WoodpeckerItem).where(
        WoodpeckerItem.set_id == wset.id, WoodpeckerItem.skip.is_(False),
    ).order_by(WoodpeckerItem.position))).all())


async def _attempts(db: AsyncSession, wset: WoodpeckerSet,
                    cycle: int | None = None) -> list[WoodpeckerAttempt]:
    """Attempts on the set's live (non-skipped) items, of one cycle or all."""
    stmt = (select(WoodpeckerAttempt)
            .join(WoodpeckerItem, WoodpeckerItem.id == WoodpeckerAttempt.item_id)
            .where(WoodpeckerAttempt.set_id == wset.id, WoodpeckerItem.skip.is_(False))
            .order_by(WoodpeckerAttempt.id))
    if cycle is not None:
        stmt = stmt.where(WoodpeckerAttempt.cycle == cycle)
    return list((await db.scalars(stmt)).all())


async def positions(db: AsyncSession, wset: WoodpeckerSet) -> int:
    return await db.scalar(select(func.count()).select_from(WoodpeckerItem).where(
        WoodpeckerItem.set_id == wset.id, WoodpeckerItem.skip.is_(False))) or 0


async def cycle_complete(db: AsyncSession, wset: WoodpeckerSet) -> bool:
    """Every live item has an attempt in the current cycle."""
    items = await _live_items(db, wset)
    done = {a.item_id for a in await _attempts(db, wset, wset.cycle)}
    return bool(items) and all(i.id in done for i in items)


async def _moments(db: AsyncSession, items: dict[int, WoodpeckerItem]) -> dict[int, Moment]:
    """Item id -> its tactic's (tactic id, game id, ply), for respacing the cycle order."""
    tactic_ids = {i.tactic_id for i in items.values() if i.tactic_id is not None}
    if not tactic_ids:
        return {}
    rows = {t_id: (t_id, game_id, ply) for t_id, game_id, ply in (await db.execute(
        select(Tactic.id, Tactic.game_id, Tactic.ply).where(Tactic.id.in_(tactic_ids))
    )).all()}
    return {i.id: rows[i.tactic_id] for i in items.values() if i.tactic_id in rows}


async def next_item(db: AsyncSession, wset: WoodpeckerSet) -> WoodpeckerItem | None:
    """The first live item in the cycle's order without an attempt this cycle; None when
    the cycle is complete or the set isn't active."""
    if wset.status != "active":
        return None
    items = {i.id: i for i in await _live_items(db, wset)}
    done = {a.item_id for a in await _attempts(db, wset, wset.cycle)}
    for item_id in cycle_order(list(items), wset.id, wset.cycle, await _moments(db, items)):
        if item_id not in done:
            return items[item_id]
    return None


async def _finish_cycle(db: AsyncSession, wset: WoodpeckerSet) -> CycleStats:
    """The current cycle's stats; marks the set done when they meet the done rule."""
    stats = cycle_summary([(a.item_id, a.correct, a.seconds)
                           for a in await _attempts(db, wset, wset.cycle)])
    if is_done(stats):
        wset.status = "done"
        wset.finished_at = _naive_utc()
    return stats


async def next_position(
    db: AsyncSession, wset: WoodpeckerSet,
) -> tuple[WoodpeckerItem, TacticPractice] | None:
    """The next item with its board. An item whose tactic can't be replayed is marked
    skipped (and logged) and the next one is tried; skipping the last open item of a cycle
    finishes the cycle. Commits when it skips."""
    while (item := await next_item(db, wset)) is not None:
        tactic = await db.get(Tactic, item.tactic_id) if item.tactic_id else None
        try:
            if tactic is None:
                raise KeyError(f"tactic {item.tactic_id} is gone")
            return item, await tactic_payload(db, tactic, item.card_type)
        except (ValueError, AssertionError, KeyError) as exc:
            logger.warning(f"Woodpecker item {item.id} can't be replayed, skipped: {exc!r}")
            item.skip = True
            await db.flush()
            if await cycle_complete(db, wset):
                await _finish_cycle(db, wset)
            await db.commit()
    return None


async def record_attempt(db: AsyncSession, user: User, wset: WoodpeckerSet, item_id: int,
                         cycle: int, correct: bool, seconds: float) -> CycleStats | None:
    """Record one attempt (a repeat of the same item and cycle is ignored). Returns the
    cycle's stats when this attempt completed the cycle, else None. Raises CycleMismatch
    when the set isn't active or `cycle` isn't its current one, KeyError for an item not in
    the set. Commits."""
    if cycle != wset.cycle:
        raise CycleMismatch()
    item = await db.get(WoodpeckerItem, item_id)
    if item is None or item.set_id != wset.id:
        raise KeyError(item_id)
    if wset.status != "active":
        # A retry of the attempt that finished the set is still a no-op, not an error
        repeat = await db.scalar(select(WoodpeckerAttempt.id).where(
            WoodpeckerAttempt.item_id == item_id, WoodpeckerAttempt.cycle == cycle))
        if repeat is None:
            raise CycleMismatch()
        return None
    result = await db.execute(
        insert(WoodpeckerAttempt)
        .values(user_id=user.id, set_id=wset.id, item_id=item_id, cycle=cycle,
                correct=correct, seconds=seconds, attempted_at=_naive_utc())
        .on_conflict_do_nothing(index_elements=["item_id", "cycle"])
    )
    stats = None
    if result.rowcount == 1 and await cycle_complete(db, wset):
        stats = await _finish_cycle(db, wset)
    await db.commit()
    return stats


async def start_next_cycle(db: AsyncSession, wset: WoodpeckerSet) -> None:
    """Move to the next cycle. Raises CycleMismatch unless the set is active and its current
    cycle complete. Commits."""
    if wset.status != "active" or not await cycle_complete(db, wset):
        raise CycleMismatch()
    wset.cycle += 1
    await db.commit()


async def stop_set(db: AsyncSession, wset: WoodpeckerSet) -> None:
    """Stop a set; its history stays. Stopping a finished set changes nothing. Commits."""
    if wset.status == "active":
        wset.status = "stopped"
        wset.finished_at = _naive_utc()
        await db.commit()


async def cycles(db: AsyncSession, wset: WoodpeckerSet) -> list[tuple[int, CycleStats]]:
    """Complete cycles, oldest first: every earlier one, and the current one once complete."""
    by_cycle: dict[int, list[tuple[int, bool, float]]] = {}
    for a in await _attempts(db, wset):
        by_cycle.setdefault(a.cycle, []).append((a.item_id, a.correct, a.seconds))
    complete = await cycle_complete(db, wset)
    return [
        (c, cycle_summary(by_cycle[c])) for c in sorted(by_cycle)
        if c < wset.cycle or (c == wset.cycle and complete)
    ]


async def current_progress(db: AsyncSession, wset: WoodpeckerSet) -> tuple[int, float]:
    """(positions attempted, solving seconds so far) in the current cycle."""
    attempts = await _attempts(db, wset, wset.cycle)
    return len(attempts), float(sum(a.seconds for a in attempts))
