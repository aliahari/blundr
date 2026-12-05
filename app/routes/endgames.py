"""
Missed endgames from the user's games (specs/features/04-endgames/design.md D8).
"""
from fastapi import APIRouter, Depends
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from ..db import get_db
from ..models.db_models import AnalyzedGame, Endgame, User
from ..models.schemas import EndgameItemOut
from ..services.endgame_outcome import ENDING_LABELS
from ..services.endgame_service import in_tactics
from .deps import get_current_user

router = APIRouter(prefix="/endgames", tags=["endgames"])


@router.get("", response_model=list[EndgameItemOut])
async def list_endgames(
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> list[EndgameItemOut]:
    """The user's missed endgames, newest game first."""
    rows = (await db.execute(
        select(Endgame, AnalyzedGame.played_at,
               in_tactics(Endgame.game_id, Endgame.ply).label("in_tactics"))
        .join(AnalyzedGame, AnalyzedGame.id == Endgame.game_id)
        .where(Endgame.user_id == user.id)
        .order_by(AnalyzedGame.played_at.desc(), Endgame.id.desc())
    )).all()
    return [
        EndgameItemOut(
            id=row.id, played_at=played_at, ending_type=row.ending_type,
            ending_label=ENDING_LABELS.get(row.ending_type, ENDING_LABELS["other"]),
            target=row.target, actual=row.actual, explained=row.explanation is not None,
            in_tactics=bool(dup),
        )
        for row, played_at, dup in rows
    ]
