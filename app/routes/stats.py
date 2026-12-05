"""
Dashboard statistics routes.
"""
import json
import logging
from collections import Counter
from datetime import UTC, date, datetime, timedelta

from fastapi import APIRouter, Depends, Query
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from ..db import get_db
from ..models.db_models import (
    TRAINED,
    AnalyzedGame,
    RepertoireMove,
    ReviewCard,
    ReviewLog,
    Tactic,
    User,
)
from ..models.schemas import (
    EndgameMonthOut,
    RepertoireDepthPoint,
    StatsOverviewResponse,
    TacticRatePoint,
    TacticThemesOut,
    ThemeMonth,
    ThemeStat,
    ThemeTrend,
    TimelinePoint,
)
from ..services.endgame_service import conversion_by_month
from ..services.progress_service import (
    GameMoves,
    RepertoireGame,
    last_months,
    left_by_week,
    left_repertoire,
    month_of,
    rate_by_week,
    week_start,
)
from ..services.srs_service import MASTERED_REPETITIONS, mastered_percentage_by_day
from .deps import get_current_user
from .reviews import (
    _fresh_cards_stmt,
    _fresh_item_keys,
    _items_started_today,
    _served_filter,
    _source_id_expr,
)

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/stats", tags=["stats"])


def _utcnow_naive() -> datetime:
    return datetime.now(UTC).replace(tzinfo=None)


# A tactical mistake: the user missed a tactic or allowed one ("found" ones they played).
MISTAKE_OUTCOMES = ("missed", "allowed")


@router.get("/overview", response_model=StatsOverviewResponse)
async def stats_overview(
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> StatsOverviewResponse:
    """Headline numbers for the dashboard."""
    games_analyzed = await db.scalar(
        select(func.count(AnalyzedGame.id)).where(AnalyzedGame.user_id == user.id)
    )
    tactic_counts = dict((await db.execute(
        select(Tactic.outcome, func.count(Tactic.id))
        .where(Tactic.user_id == user.id, Tactic.outcome.in_(MISTAKE_OUTCOMES))
        .group_by(Tactic.outcome)
    )).all())
    # An item counts as mastered only once ALL of its cards (a tactic has
    # one per step of its line, plus avoid when allowed) hit the mastery
    # threshold. Only tactics count.
    source_id = _source_id_expr()
    mastered = await db.scalar(
        select(func.count()).select_from(
            select(ReviewCard.kind, source_id)
            .where(ReviewCard.user_id == user.id, *_served_filter(["tactic"]))
            .group_by(ReviewCard.kind, source_id)
            .having(func.min(ReviewCard.repetitions) >= MASTERED_REPETITIONS)
            .subquery()
        )
    )
    # Same "actionable now" semantics as /reviews/stats — reuse the same
    # helpers so the dashboard tile and the Learn badge can't drift apart.
    now = _utcnow_naive()
    seen_due = await db.scalar(
        select(func.count(ReviewCard.id)).where(
            ReviewCard.user_id == user.id,
            ReviewCard.due_at <= now,
            ReviewCard.last_reviewed_at.is_not(None),
            *_served_filter(None),
        )
    )
    started_today = await _items_started_today(db, user.id)
    new_remaining = max(0, user.max_new_per_day - started_today)
    item_keys = await _fresh_item_keys(db, user.id, now, new_remaining)
    new_due = 0
    if item_keys:
        new_due = await db.scalar(
            select(func.count()).select_from(_fresh_cards_stmt(user.id, now, item_keys).subquery())
        ) or 0
    due_now = (seen_due or 0) + new_due
    reviews_done = await db.scalar(
        select(func.count(ReviewLog.id)).where(ReviewLog.user_id == user.id)
    )
    return StatsOverviewResponse(
        games_analyzed=games_analyzed or 0,
        tactics_missed=tactic_counts.get("missed", 0),
        tactics_allowed=tactic_counts.get("allowed", 0),
        tactics_mastered=mastered or 0,
        due_now=due_now or 0,
        reviews_done=reviews_done or 0,
    )


@router.get("/timeline", response_model=list[TimelinePoint])
async def stats_timeline(
    days: int = Query(30, ge=7, le=90, description="How many days back to include"),
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> list[TimelinePoint]:
    """
    Per-day analyzed-game and tactical-mistake counts (by the date the game
    was played; a ply with both a missed and an allowed tactic counts once),
    zero-filled so charts get a continuous series.
    """
    start = date.today() - timedelta(days=days - 1)
    start_dt = datetime(start.year, start.month, start.day)

    game_day = func.date(AnalyzedGame.played_at)
    game_rows = (await db.execute(
        select(game_day, func.count(AnalyzedGame.id))
        .where(AnalyzedGame.user_id == user.id, AnalyzedGame.played_at >= start_dt)
        .group_by(game_day)
    )).all()

    mistake_plies = (
        select(game_day.label("day"), Tactic.game_id, Tactic.ply)
        .join(AnalyzedGame, Tactic.game_id == AnalyzedGame.id)
        .where(
            Tactic.user_id == user.id,
            Tactic.outcome.in_(MISTAKE_OUTCOMES),
            AnalyzedGame.played_at >= start_dt,
        )
        .distinct()
        .subquery()
    )
    tactic_rows = (await db.execute(
        select(mistake_plies.c.day, func.count()).group_by(mistake_plies.c.day)
    )).all()

    games_by_day = {str(d): n for d, n in game_rows}
    tactics_by_day = {str(d): n for d, n in tactic_rows}

    # Reviews per day (within the window)
    log_day = func.date(ReviewLog.reviewed_at)
    review_rows = (await db.execute(
        select(log_day, func.count(ReviewLog.id))
        .where(ReviewLog.user_id == user.id, ReviewLog.reviewed_at >= start_dt)
        .group_by(log_day)
    )).all()
    reviews_by_day = {str(d): n for d, n in review_rows}

    # Mastered % per day, replayed from the FULL review history (state on
    # day 1 of the window depends on everything before it). Only cards that
    # are still served count (no retired cards, no tactic steps past a line's
    # end); the replay ignores the other cards' logs.
    card_rows = (await db.execute(
        select(ReviewCard.id, ReviewCard.created_at)
        .where(ReviewCard.user_id == user.id, *_served_filter(None))
    )).all()
    card_created = {cid: created.date() for cid, created in card_rows}

    all_logs = (await db.execute(
        select(ReviewLog.card_id, ReviewLog.grade, ReviewLog.reviewed_at)
        .where(ReviewLog.user_id == user.id)
    )).all()

    day_list = [start + timedelta(days=i) for i in range(days)]
    mastered_pcts = mastered_percentage_by_day(
        card_created, [tuple(row) for row in all_logs], day_list
    )

    points = []
    for i, day in enumerate(day_list):
        d = day.isoformat()
        points.append(TimelinePoint(
            date=d,
            games=games_by_day.get(d, 0),
            tactics=tactics_by_day.get(d, 0),
            reviews=reviews_by_day.get(d, 0),
            mastered_pct=mastered_pcts[i],
        ))
    return points


# A theme is listed once it came up this often (R4.2: patterns, not single mistakes)
MIN_MOMENTS = 3
# A month's miss rate needs this many moments (missed + found); fewer is noise, shown as a gap
MIN_MONTH_MOMENTS = 2


def _miss_rate(counts: Counter, minimum: int = 1) -> float | None:
    moments = counts["missed"] + counts["found"]
    return round(counts["missed"] / moments, 2) if moments >= minimum else None


def _theme_stat(theme: str | None, counts: Counter) -> ThemeStat:
    return ThemeStat(theme=theme, missed=counts["missed"], allowed=counts["allowed"],
                     found=counts["found"], miss_rate=_miss_rate(counts))


@router.get("/tactic-themes", response_model=TacticThemesOut)
async def tactic_themes(
    months: int = Query(12, ge=1, le=36, description="How many months back, including this one"),
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> TacticThemesOut:
    """
    Per theme, how often the user missed, allowed and found it (all time) and the miss
    rate (missed / (missed + found)), plus the same per calendar month (user's timezone)
    over the last `months` months (specs/features/03-tactics/progress-stats.md D2, D3).
    Only themes with 3+ moments, most missed + allowed first; a tactic with several themes
    counts toward each. The "no clear theme" row (theme None) comes last, same rule. A
    month's miss rate is None under 2 moments.
    """
    month_keys = last_months(_utcnow_naive(), user.timezone, months)
    in_window = set(month_keys)
    rows = (await db.execute(
        select(Tactic.themes, Tactic.outcome, AnalyzedGame.played_at)
        .join(AnalyzedGame, AnalyzedGame.id == Tactic.game_id)
        .where(Tactic.user_id == user.id)
    )).all()
    totals: dict[str | None, Counter] = {}
    monthly: dict[str | None, dict[str, Counter]] = {}
    for themes_json, outcome, played_at in rows:
        month = month_of(played_at, user.timezone)
        for theme in json.loads(themes_json) or [None]:
            totals.setdefault(theme, Counter())[outcome] += 1
            if month in in_window:
                monthly.setdefault(theme, {}).setdefault(month, Counter())[outcome] += 1

    def trend(theme: str | None) -> ThemeTrend:
        by_month = monthly.get(theme, {})
        return ThemeTrend(
            **_theme_stat(theme, totals[theme]).model_dump(),
            by_month=[
                ThemeMonth(month=m, missed=c["missed"], allowed=c["allowed"], found=c["found"],
                           miss_rate=_miss_rate(c, MIN_MONTH_MOMENTS))
                for m in month_keys for c in [by_month.get(m, Counter())]
            ],
        )

    def enough(counts: Counter) -> bool:
        return counts.total() >= MIN_MOMENTS

    named = sorted(
        (t for t, c in totals.items() if t is not None and enough(c)),
        key=lambda t: (-(totals[t]["missed"] + totals[t]["allowed"]), t),
    )
    themes = [trend(t) for t in named]
    if None in totals and enough(totals[None]):
        themes.append(trend(None))
    return TacticThemesOut(months=month_keys, themes=themes)


@router.get("/tactic-rate", response_model=list[TacticRatePoint])
async def tactic_rate(
    weeks: int = Query(12, ge=1, le=52, description="How many weeks back, including this one"),
    phase: str = Query("all", pattern="^(all|opening|middlegame|endgame)$"),
    speed: str | None = Query(None, description="Only games of this Lichess speed, e.g. blitz"),
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> list[TacticRatePoint]:
    """
    Tactical mistakes (plies where the user missed or allowed a tactic,
    once each) per 100 of the user's own moves, per week (Monday-based, by
    the date the game was played), optionally limited to one game phase and
    one speed. Only games with stored move data count.
    """
    first_week = week_start(_utcnow_naive().date()) - timedelta(weeks=weeks - 1)
    start_dt = datetime(first_week.year, first_week.month, first_week.day)

    query = select(AnalyzedGame).where(
        AnalyzedGame.user_id == user.id,
        AnalyzedGame.played_at >= start_dt,
        AnalyzedGame.positions.is_not(None),
    )
    if speed:
        query = query.where(AnalyzedGame.speed == speed)
    rows = (await db.scalars(query)).all()

    plies_by_game: dict[int, set[int]] = {row.id: set() for row in rows}
    if rows:
        tactic_rows = (await db.execute(
            select(Tactic.game_id, Tactic.ply).where(
                Tactic.game_id.in_(plies_by_game), Tactic.outcome.in_(MISTAKE_OUTCOMES)
            )
        )).all()
        for game_id, ply in tactic_rows:
            plies_by_game[game_id].add(ply)

    games = [
        GameMoves(
            played_at=row.played_at,
            user_color=row.user_color,
            positions=json.loads(row.positions),
            plies=plies_by_game[row.id],
        )
        for row in rows
    ]
    points = rate_by_week(
        games, first_week=first_week, weeks=weeks, phase=None if phase == "all" else phase
    )
    return [TacticRatePoint(**p) for p in points]


@router.get("/repertoire-depth", response_model=list[RepertoireDepthPoint])
async def repertoire_depth(
    weeks: int = Query(12, ge=1, le=52, description="How many weeks back, including this one"),
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> list[RepertoireDepthPoint]:
    """
    How often the user leaves their opening repertoire, per week
    (Monday-based, by the date the game was played): among games that
    reached a prepared position on the user's turn, the share where the
    user then played another move (progress-measure.md). Replayed against
    the current repertoire on every request; nothing is stored.
    """
    repertoires: dict[str, dict[str, str]] = {"white": {}, "black": {}}
    for color, key, uci in (await db.execute(
        select(RepertoireMove.color, RepertoireMove.position_key, RepertoireMove.move_uci)
        .where(RepertoireMove.user_id == user.id, TRAINED)
    )).all():
        repertoires[color][key] = uci
    colors = [color for color, moves in repertoires.items() if moves]

    first_week = week_start(_utcnow_naive().date()) - timedelta(weeks=weeks - 1)
    games: list[RepertoireGame] = []
    if colors:
        start_dt = datetime(first_week.year, first_week.month, first_week.day)
        rows = (await db.execute(
            select(AnalyzedGame.played_at, AnalyzedGame.user_color, AnalyzedGame.positions)
            .where(
                AnalyzedGame.user_id == user.id,
                AnalyzedGame.played_at >= start_dt,
                AnalyzedGame.positions.is_not(None),
                AnalyzedGame.user_color.in_(colors),
            )
        )).all()
        for played_at, color, positions in rows:
            counted, left = left_repertoire(json.loads(positions), color, repertoires[color])
            games.append(RepertoireGame(played_at=played_at, counted=counted, left=left))
    points = left_by_week(games, first_week=first_week, weeks=weeks)
    return [RepertoireDepthPoint(**p) for p in points]


@router.get("/endgames", response_model=list[EndgameMonthOut])
async def endgame_conversion(
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> list[EndgameMonthOut]:
    """
    Endgame conversion over the last 12 calendar months (user's timezone), oldest first
    (specs/features/04-endgames/design.md D8): endgames reached expecting a win and how many
    were won, expecting a draw and how many were held, and games that went worse on the clock.
    Rates are % with one decimal, None under 2 games.
    """
    rows = await conversion_by_month(db, user, _utcnow_naive())
    return [EndgameMonthOut(**row) for row in rows]
