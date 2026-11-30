"""
Tactics routes: the user's weak themes (specs/features/03-tactics, R4, D7).
The tactic review itself is `GET /reviews/tactic` (routes/reviews.py).
"""
import json
from collections import Counter

from fastapi import APIRouter, Depends
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from ..db import get_db
from ..models.db_models import Tactic, User
from ..models.schemas import ThemeStat
from .deps import get_current_user

router = APIRouter(prefix="/tactics", tags=["tactics"])

# A theme is listed once it came up this often (R4.2: patterns, not single mistakes)
MIN_MOMENTS = 3


def _theme_stat(theme: str | None, counts: Counter) -> ThemeStat:
    missed, allowed, found = counts["missed"], counts["allowed"], counts["found"]
    return ThemeStat(
        theme=theme, missed=missed, allowed=allowed, found=found,
        miss_rate=round(missed / (missed + found), 2) if missed + found else None,
    )


@router.get("/themes", response_model=list[ThemeStat])
async def weak_themes(
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> list[ThemeStat]:
    """
    Per theme, how often the user missed, allowed and found it, and the miss rate
    (missed / (missed + found)). Only themes with 3+ moments, most missed + allowed
    first; a tactic with several themes counts toward each. The "no clear theme"
    row (theme None) comes last, under the same 3-moment rule.
    """
    rows = (await db.execute(
        select(Tactic.themes, Tactic.outcome).where(Tactic.user_id == user.id)
    )).all()
    by_theme: dict[str | None, Counter] = {}
    for themes_json, outcome in rows:
        for theme in json.loads(themes_json) or [None]:
            by_theme.setdefault(theme, Counter())[outcome] += 1

    def enough(counts: Counter) -> bool:
        return counts.total() >= MIN_MOMENTS

    named = sorted(
        (_theme_stat(t, c) for t, c in by_theme.items() if t is not None and enough(c)),
        key=lambda s: (-(s.missed + s.allowed), s.theme),
    )
    unthemed = by_theme.get(None)
    if unthemed is not None and enough(unthemed):
        named.append(_theme_stat(None, unthemed))
    return named
