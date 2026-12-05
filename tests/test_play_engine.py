"""The play engine for endgame runs (specs/features/04-endgames/design.md, D9)."""
import chess
import pytest

from app.services import play_engine
from app.services.play_engine import EngineBusy, PlayEngine

# White to move: Ra8# (back-rank mate).
MATE_IN_ONE = "6k1/5ppp/8/8/8/8/8/R5K1 w - - 0 1"


@pytest.mark.asyncio
async def test_search_finds_mate_in_one():
    engine = PlayEngine()
    try:
        cp, best = await engine.search(chess.Board(MATE_IN_ONE))
    finally:
        await engine.close()
    assert best == "a1a8"
    assert cp == 10000


@pytest.mark.asyncio
async def test_search_game_over_returns_none():
    engine = PlayEngine()
    board = chess.Board(MATE_IN_ONE)
    board.push_uci("a1a8")
    try:
        assert await engine.search(board) == (None, None)
    finally:
        await engine.close()
    assert engine._engine is None  # nothing to search, no process started


@pytest.mark.asyncio
async def test_busy_after_wait(monkeypatch):
    monkeypatch.setattr(play_engine, "BUSY_WAIT_SECONDS", 0.1)
    engine = PlayEngine()
    try:
        async with engine._get_lock():
            with pytest.raises(EngineBusy):
                await engine.search(chess.Board(MATE_IN_ONE))
    finally:
        await engine.close()


@pytest.mark.asyncio
async def test_restarts_after_crash():
    engine = PlayEngine()
    try:
        await engine.search(chess.Board())
        # Kill the Stockfish process out from under it.
        engine._engine.transport.kill()
        cp, best = await engine.search(chess.Board(MATE_IN_ONE))
        assert best == "a1a8"
        assert cp == 10000
    finally:
        await engine.close()
