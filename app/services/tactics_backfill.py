"""
Find the tactics in games analyzed before Phase 3 (specs/features/03-tactics, D5).

Runs at the tail of a sync, after the move backfill: every game of the user not yet checked
with the current DETECTOR_VERSION goes through ``tactics_service.process_game`` (which also
moves the game's old blunder cards onto its tactics, D6), oldest first, committed game by
game so an interruption keeps what was done. A game whose moves have no evaluations (analyzed
before Phase 1, moves fetched from Lichess later) is first re-analysed with the normal
``analyze_game`` path; only its ``positions`` and ``initial_eval_cp`` change, its blunders stay.
Games are spread over ANALYSIS_CONCURRENCY Stockfish processes, as in the analysis job.
"""
import asyncio
import json
import logging

import chess
from sqlalchemy import or_, select

from ..config import settings
from ..db import async_session
from ..models.db_models import AnalyzedGame
from ..models.game import LichessGame, Player
from . import analysis_service
from .analysis_service import AnalysisJob, analyze_game
from .tactics_service import DETECTOR_VERSION, process_game

logger = logging.getLogger(__name__)


def _replayable(game: AnalyzedGame, positions: list[dict]) -> LichessGame:
    """The stored game as analyze_game reads it (its id and SAN moves)."""
    white = Player(id=game.white_name.lower(), name=game.white_name, color="white")
    black = Player(id=game.black_name.lower(), name=game.black_name, color="black")
    return LichessGame(
        id=game.lichess_game_id, created_at=game.played_at, white=white, black=black,
        moves=[p["san"] for p in positions],
    )


async def _process_one(engine, game_id: int) -> bool:
    """Check one game; False when there was nothing to do."""
    async with async_session() as db:
        game = await db.get(AnalyzedGame, game_id)
        if game is None or not game.positions or game.tactics_version == DETECTOR_VERSION:
            return False
        positions = json.loads(game.positions)
        if positions and all(p.get("eval_cp") is None for p in positions):
            color = chess.WHITE if game.user_color == "white" else chess.BLACK
            analysis = await analyze_game(engine, _replayable(game, positions), color)
            game.positions = json.dumps(analysis.positions)
            game.initial_eval_cp = analysis.initial_eval_cp
        await process_game(db, engine, game)
        await db.commit()
    return True


async def tactics_backfill(job: AnalysisJob, user_id: int) -> int:
    """Check every one of the user's games that needs it; returns how many were processed.
    Progress goes to job.tactics_total / job.tactics_done. Opens no engine when nothing is
    pending."""
    async with async_session() as db:
        pending = (await db.scalars(
            select(AnalyzedGame.id)
            .where(
                AnalyzedGame.user_id == user_id,
                AnalyzedGame.positions.is_not(None),
                or_(AnalyzedGame.tactics_version.is_(None),
                    AnalyzedGame.tactics_version < DETECTOR_VERSION),
            )
            .order_by(AnalyzedGame.played_at, AnalyzedGame.id)
        )).all()

    job.tactics_total = len(pending)
    job.tactics_done = 0
    if not pending:
        return 0

    queue: asyncio.Queue = asyncio.Queue()
    for game_id in pending:
        queue.put_nowait(game_id)
    processed = 0

    async def worker() -> None:
        nonlocal processed
        engine = await analysis_service._open_engine()
        try:
            while True:
                try:
                    game_id = queue.get_nowait()
                except asyncio.QueueEmpty:
                    return
                try:
                    if await _process_one(engine, game_id):
                        processed += 1
                except Exception:
                    # Left unchecked: it's tried again on the next sync.
                    logger.exception(f"Tactics backfill failed for game {game_id}, continuing")
                finally:
                    job.tactics_done += 1
        finally:
            await engine.quit()

    n_workers = max(1, min(settings.ANALYSIS_CONCURRENCY, len(pending)))
    await asyncio.gather(*(worker() for _ in range(n_workers)))
    logger.info(f"Tactics backfill for user {user_id}: {processed} of {len(pending)} games")
    return processed
