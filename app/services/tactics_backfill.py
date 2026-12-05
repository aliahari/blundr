"""
Find the tactics in games analyzed before Phase 3 (specs/features/03-tactics, D5).

Started at the end of a sync, after the move backfill, as its own per-user background task
(``start_tactics_backfill``, tracked in ``app.state.tactics_jobs``, at most one per user). It
is not part of the sync: on a first deploy it can run for hours, and a sync started meanwhile
must still fetch new games. Every game of the user not yet checked
with the current DETECTOR_VERSION goes through ``tactics_service.process_game`` (which also
moves the game's old blunder cards onto its tactics, D6), oldest first, committed game by
game so an interruption keeps what was done. A game whose moves have no evaluations (analyzed
before Phase 1, moves fetched from Lichess later) is first re-analysed with the normal
``analyze_game`` path; only its ``positions`` and ``initial_eval_cp`` change, its blunders stay.
A game with no moves at all (``positions`` NULL) only has its blunder cards moved onto fallback
tactics, without an engine (``migrate_game_without_moves``), before the engine work starts.
Games are spread over ANALYSIS_CONCURRENCY Stockfish processes, as in the analysis job.

The same job checks games for missed endgames (specs/features/04-endgames, D3): a game is
picked when its tactics version or its endgames version is behind, and each step runs only
when its own version is. A game whose termination isn't known yet is left out of the endgame
step until the move backfill fills it.
"""
import asyncio
import json
import logging
from dataclasses import dataclass, field

import chess
import chess.engine
from sqlalchemy import and_, or_, select

from ..config import settings
from ..db import async_session
from ..models.db_models import AnalyzedGame
from ..models.game import LichessGame, Player
from . import analysis_service
from .analysis_service import analyze_game
from .endgame_service import ENDGAME_DETECTOR_VERSION, check_game
from .tablebase import Tablebase
from .tactics_service import DETECTOR_VERSION, migrate_game_without_moves, process_game

logger = logging.getLogger(__name__)

# The shared tablebase client (app.state.tablebase), set once in main.py's lifespan; None
# (tests, or before startup) means the engine alone decides.
_tablebase: Tablebase | None = None


def set_tablebase(tb: Tablebase | None) -> None:
    global _tablebase
    _tablebase = tb


def _behind(version: int | None, current: int) -> bool:
    return version is None or version < current


def _endgames_due(game: AnalyzedGame) -> bool:
    return (game.termination is not None
            and _behind(game.endgames_version, ENDGAME_DETECTOR_VERSION))


@dataclass
class TacticsJob:
    """In-memory progress of one user's tactics backfill."""
    total: int = 0
    done: int = 0
    task: asyncio.Task | None = field(default=None, repr=False)

    @property
    def running(self) -> bool:
        return self.task is not None and not self.task.done()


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
        if game is None or not game.positions:
            return False
        tactics_due = _behind(game.tactics_version, DETECTOR_VERSION)
        endgames_due = _endgames_due(game)
        if not (tactics_due or endgames_due):
            return False
        positions = json.loads(game.positions)
        if positions and all(p.get("eval_cp") is None for p in positions):
            color = chess.WHITE if game.user_color == "white" else chess.BLACK
            analysis = await analyze_game(engine, _replayable(game, positions), color)
            game.positions = json.dumps(analysis.positions)
            game.initial_eval_cp = analysis.initial_eval_cp
        if tactics_due:
            await process_game(db, engine, game)
        # Committed before the endgame step: Tablebase.probe() writes its cache in a session
        # of its own, which would wait on this session's SQLite write lock.
        await db.commit()
        if endgames_due:
            await check_game(db, engine, _tablebase, game)
            await db.commit()
    return True


async def tactics_backfill(job: TacticsJob, user_id: int) -> int:
    """Check every one of the user's games that needs it; returns how many were processed.
    Progress goes to job.total / job.done. Opens no engine when no game with moves is pending. A game
    whose check breaks the engine stays pending; the worker restarts its engine and goes on."""
    async with async_session() as db:
        rows = (await db.execute(
            select(AnalyzedGame.id, AnalyzedGame.positions.is_(None))
            .where(
                AnalyzedGame.user_id == user_id,
                or_(
                    AnalyzedGame.tactics_version.is_(None),
                    AnalyzedGame.tactics_version < DETECTOR_VERSION,
                    # The endgame step needs the moves and how the game ended
                    and_(
                        AnalyzedGame.positions.is_not(None),
                        AnalyzedGame.termination.is_not(None),
                        or_(AnalyzedGame.endgames_version.is_(None),
                            AnalyzedGame.endgames_version < ENDGAME_DETECTOR_VERSION),
                    ),
                ),
            )
            .order_by(AnalyzedGame.played_at, AnalyzedGame.id)
        )).all()
    no_moves = [game_id for game_id, missing in rows if missing]
    pending = [game_id for game_id, missing in rows if not missing]

    job.total = len(rows)
    job.done = 0
    processed = 0

    # Games without moves: their blunder cards only, no engine.
    for game_id in no_moves:
        try:
            async with async_session() as db:
                game = await db.get(AnalyzedGame, game_id)
                if game is not None and game.positions is None:
                    await migrate_game_without_moves(db, game)
                    await db.commit()
                    processed += 1
        except Exception:
            logger.exception(f"Tactics backfill failed for game {game_id}, continuing")
        finally:
            job.done += 1

    if not pending:
        return processed

    queue: asyncio.Queue = asyncio.Queue()
    for game_id in pending:
        queue.put_nowait(game_id)

    async def worker() -> None:
        nonlocal processed
        engine = await analysis_service._open_engine()
        try:
            while True:
                try:
                    game_id = queue.get_nowait()
                except asyncio.QueueEmpty:
                    return
                engine_ok = True
                try:
                    if await _process_one(engine, game_id):
                        processed += 1
                except chess.engine.EngineError:
                    # Left unchecked (rolled back): it's tried again on the next run.
                    logger.exception(f"Engine failed on game {game_id}; restarting it")
                    engine_ok = False
                except Exception:
                    logger.exception(f"Tactics backfill failed for game {game_id}, continuing")
                finally:
                    job.done += 1
                if not engine_ok:
                    engine = await analysis_service._reopen_engine(engine)
        finally:
            await analysis_service._quit_engine(engine)

    n_workers = max(1, min(settings.ANALYSIS_CONCURRENCY, len(pending)))
    await asyncio.gather(*(worker() for _ in range(n_workers)))
    logger.info(f"Tactics/endgames backfill for user {user_id}: {processed} of {len(rows)} games")
    return processed


def start_tactics_backfill(jobs: dict, user_id: int) -> TacticsJob:
    """Start the user's tactics backfill in the background, unless one is already running
    (then that one is returned and nothing starts)."""
    existing = jobs.get(user_id)
    if existing is not None and existing.running:
        return existing
    job = TacticsJob()

    async def _run() -> None:
        try:
            await tactics_backfill(job, user_id)
        except asyncio.CancelledError:
            raise
        except Exception:
            logger.exception(f"Tactics backfill failed for user {user_id}; will retry next sync")

    job.task = asyncio.create_task(_run())
    jobs[user_id] = job
    return job
