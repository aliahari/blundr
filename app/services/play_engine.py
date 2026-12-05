"""
The engine the player plays endgames against (specs/features/04-endgames/design.md, D9).

One Stockfish process, started on the first search (not at startup), one search
at a time. A caller that can't get the engine within BUSY_WAIT_SECONDS gets
EngineBusy (the route answers 503 "engine busy"). A process that dies or errors
is restarted and the search tried once more. Not shared with analysis or
engine_lines. Shared as `app.state.play_engine`.
"""
from __future__ import annotations

import asyncio
import logging

import chess
import chess.engine

from ..config import settings
from .analysis_service import MATE_SCORE, _open_engine, _quit_engine, _reopen_engine

logger = logging.getLogger(__name__)

BUSY_WAIT_SECONDS = 5.0


class EngineBusy(Exception):
    """Another search held the play engine for longer than BUSY_WAIT_SECONDS."""


class PlayEngine:
    def __init__(self) -> None:
        self._engine: chess.engine.Protocol | None = None
        self._lock: asyncio.Lock | None = None
        self._loop: asyncio.AbstractEventLoop | None = None

    def _get_lock(self) -> asyncio.Lock:
        # The lock and the process belong to the event loop that made them
        # (one in production; test runners may use several).
        loop = asyncio.get_running_loop()
        if self._lock is None or self._loop is not loop:
            self._lock = asyncio.Lock()
            self._loop = loop
            self._engine = None
        return self._lock

    async def search(self, board: chess.Board) -> tuple[int | None, str | None]:
        """
        The engine's eval (cp from the side to move, mate as ±MATE_SCORE) and
        best move (UCI) at ENDGAME_PLAY_DEPTH, capped at ENDGAME_PLAY_MS.
        (None, None) when the game is over.
        """
        if board.is_game_over():
            return None, None
        lock = self._get_lock()
        try:
            await asyncio.wait_for(lock.acquire(), BUSY_WAIT_SECONDS)
        except TimeoutError:
            raise EngineBusy() from None
        try:
            try:
                if self._engine is None:
                    self._engine = await _open_engine()
                info = await self._analyse(board)
            except chess.engine.EngineError:
                logger.warning("Play engine failed; restarting it", exc_info=True)
                if self._engine is None:
                    self._engine = await _open_engine()
                else:
                    self._engine = await _reopen_engine(self._engine)
                info = await self._analyse(board)
        finally:
            lock.release()

        pv = info.get("pv") or []
        score = info["score"].pov(board.turn)
        if score.is_mate():
            cp = MATE_SCORE if score.mate() > 0 else -MATE_SCORE
        else:
            cp = score.score()
        return cp, (pv[0].uci() if pv else None)

    async def _analyse(self, board: chess.Board) -> chess.engine.InfoDict:
        limit = chess.engine.Limit(
            depth=settings.ENDGAME_PLAY_DEPTH, time=settings.ENDGAME_PLAY_MS / 1000
        )
        return await self._engine.analyse(board, limit)

    async def close(self) -> None:
        """Quit the process, if one was started."""
        engine, self._engine = self._engine, None
        if engine is not None:
            await _quit_engine(engine)
