"""
Missed endgames from the user's games (specs/features/04-endgames/design.md D8).
"""
import json
import logging

import chess
from fastapi import APIRouter, Depends, HTTPException, Request
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from ..db import get_db
from ..models.db_models import AnalyzedGame, Endgame, User
from ..models.schemas import (
    EndgameExplanationOut,
    EndgameItemOut,
    EndgameMoveIn,
    EndgameMoveOut,
    EndgameReveal,
)
from ..services.endgame_explanations import REFUSED
from ..services.endgame_outcome import ENDING_LABELS
from ..services.endgame_run import step
from ..services.endgame_service import in_tactics
from ..services.play_engine import EngineBusy
from .deps import get_current_user

logger = logging.getLogger(__name__)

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


@router.post("/{endgame_id}/move", response_model=EndgameMoveOut)
async def play_move(
    endgame_id: int,
    body: EndgameMoveIn,
    request: Request,
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> EndgameMoveOut:
    """Judge the player's last move of a run and reply (D9). Stateless: `moves` is every
    move since the item's start position."""
    eg = await db.get(Endgame, endgame_id)
    if eg is None or eg.user_id != user.id:
        raise HTTPException(status_code=404, detail="Endgame not found")
    if not body.moves:
        raise HTTPException(status_code=400, detail="No moves")
    try:
        return await step(db, eg, body.moves, request.app.state.tablebase,
                          request.app.state.play_engine)
    except EngineBusy:
        raise HTTPException(status_code=503, detail="engine busy") from None
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from None


def _explanation(eg: Endgame) -> EndgameExplanationOut | None:
    """The stored explanation, or None when not written, refused or unreadable."""
    if eg.explanation is None or eg.explanation_model == REFUSED:
        return None
    try:
        return EndgameExplanationOut.model_validate(json.loads(eg.explanation))
    except ValueError:
        logger.warning(f"Endgame {eg.id}: unreadable explanation")
        return None


def _line_san(eg: Endgame) -> list[str]:
    """best_uci then the stored line, as SAN from fen_start; stops at the first move that
    can't be played (logged)."""
    sans = []
    try:
        board = chess.Board(eg.fen_start)
        for uci in [eg.best_uci, *json.loads(eg.line or "[]")]:
            move = chess.Move.from_uci(uci)
            if move not in board.legal_moves:
                raise ValueError(f"illegal {uci}")
            sans.append(board.san(move))
            board.push(move)
    except ValueError as exc:
        logger.warning(f"Endgame {eg.id}: line can't be replayed: {exc!r}")
    return sans


@router.get("/{endgame_id}/reveal", response_model=EndgameReveal)
async def reveal(
    endgame_id: int,
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> EndgameReveal:
    """Shown after the graded run (D10): the ending type, Claude's explanation and the
    better line."""
    eg = await db.get(Endgame, endgame_id)
    if eg is None or eg.user_id != user.id:
        raise HTTPException(status_code=404, detail="Endgame not found")
    return EndgameReveal(
        ending_type=eg.ending_type,
        ending_label=ENDING_LABELS.get(eg.ending_type, ENDING_LABELS["other"]),
        explanation=_explanation(eg), played_san=eg.played_san, best_san=eg.best_san,
        line_san=_line_san(eg),
    )
