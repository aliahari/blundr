"""
Judging an endgame run, one request per player move (specs/features/04-endgames/design.md D9).

The server keeps no run state: every request carries all the moves since the item's
`fen_start` (the player's last included), replayed here. After the player's move the position
is classified (D1: the tablebase at ≤ 7 pieces, else one play-engine search, the same search
that picks the reply). The run fails only in a definite class below the target (the gap never
fails mid-run, and neither does the engine's own best move: the position was already worse and
no move is to blame); after ENDGAME_SECURE_MOVES player moves a convert card is secured only
when still clearly winning (the gap fails it, with no slip), a hold card unless lost; else the opponent replies, and a reply that ends the game is
judged like the player's move.

Games end on checkmate, stalemate, insufficient material, the automatic 75-move / fivefold
rules and a threefold repetition within the run's moves (R7.3: a drawn end, so it secures a hold
and fails a convert). The 50-move claim isn't taken.
"""
from __future__ import annotations

import chess
from sqlalchemy.ext.asyncio import AsyncSession

from ..config import settings
from ..models.db_models import Endgame
from ..models.schemas import EndgameMoveOut, SlipOut
from .endgame_outcome import RANK, Result, expected_from_cp, expected_from_tb, flip_tb
from .tablebase import MAX_PIECES


def _replay(fen: str, moves: list[str]) -> chess.Board:
    """The run's board; ValueError on an empty run, a bad or illegal move, or a run that
    doesn't end on the player's move."""
    if not moves:
        raise ValueError("no moves")
    if (len(moves) + 1) // 2 > settings.ENDGAME_SECURE_MOVES:  # before any replaying
        raise ValueError("the run is over")
    board = chess.Board(fen)
    for uci in moves:
        move = chess.Move.from_uci(uci)  # ValueError on garbage
        if move not in board.legal_moves:
            raise ValueError(f"illegal move {uci}")
        board.push(move)
    if len(moves) % 2 == 0:
        raise ValueError("the run must end on the player's move")
    return board


def _game_over(board: chess.Board) -> bool:
    """The run's game has ended: an automatic end or a threefold repetition (R7.3)."""
    return board.is_game_over(claim_draw=False) or board.is_repetition(3)


def _game_result(board: chess.Board, user: chess.Color) -> Result:
    outcome = board.outcome(claim_draw=False)
    if outcome is None or outcome.winner is None:  # None: the threefold
        return "draw"
    return "win" if outcome.winner == user else "loss"


async def _tb_verdict(db, tb, board: chess.Board):
    """The tablebase's answer when it knows the position (≤ 7 pieces, not `unknown`), else None."""
    if len(board.piece_map()) > MAX_PIECES:
        return None
    result = await tb.probe(db, board)
    if result is None or expected_from_tb(result.category) == "engine":
        return None
    return result


async def _classify(db, tb, engine, board: chess.Board) -> tuple[Result | None, str | None]:
    """(expected result from the user's side, best move for the side to move). The opponent
    is to move: the tablebase's category and the engine's cp are from their side."""
    verdict = await _tb_verdict(db, tb, board)
    if verdict is not None and verdict.moves:
        return expected_from_tb(flip_tb(verdict.category)), verdict.moves[0].uci
    cp, best = await engine.search(board)
    if verdict is not None:  # the tablebase knew the class but listed no move
        return expected_from_tb(flip_tb(verdict.category)), best
    return (expected_from_cp(-cp) if cp is not None else None), best


async def _best_move(db, tb, engine, board: chess.Board) -> str | None:
    """The best move for the side to move: the tablebase's first, else the engine's."""
    verdict = await _tb_verdict(db, tb, board)
    if verdict is not None and verdict.moves:
        return verdict.moves[0].uci
    _cp, best = await engine.search(board)
    return best


async def step(
    db: AsyncSession | None, eg: Endgame, moves: list[str], tb, engine
) -> EndgameMoveOut:
    """Judge the player's last move of a run (D9) and play the reply. `tb` has
    `probe(db, board)` (Tablebase), `engine` has `search(board)` (PlayEngine; may raise
    EngineBusy). ValueError on moves that can't be replayed."""
    board = _replay(eg.fen_start, moves)
    user = not board.turn  # the player just moved
    target = eg.target
    player_moves = (len(moves) + 1) // 2

    async def slip() -> SlipOut | None:
        """Where the run slipped: the player's last move, unless it was the best one at its
        position (tablebase first, else the engine): then the position was already worse and
        no move is to blame (the way detection never blames a best move). May raise
        EngineBusy: without the best move a slip can't be told from a lost position."""
        before = chess.Board(eg.fen_start)
        for uci in moves[:-1]:
            before.push_uci(uci)
        better = await _best_move(db, tb, engine, before)
        if better == moves[-1]:
            return None
        return SlipOut(ply=len(moves), played_uci=moves[-1], better_uci=better)

    async def failed(reply_uci: str | None = None) -> EndgameMoveOut:
        return EndgameMoveOut(status="failed", reply_uci=reply_uci, slipped=await slip())

    if _game_over(board):
        if RANK[_game_result(board, user)] >= RANK[target]:
            return EndgameMoveOut(status="secured")
        return await failed()

    result, reply = await _classify(db, tb, engine, board)
    below = result is not None and RANK[result] < RANK[target]
    if below:
        found = await slip()
        if found is not None:
            return EndgameMoveOut(status="failed", slipped=found)
        # The best move at its position: the position was already lost. Play on (the limit
        # below decides), the opponent's reply is still to come.
    if player_moves >= settings.ENDGAME_SECURE_MOVES:
        # A definite worse class that blamed a move failed above; one that didn't (the last
        # move was the best) fails here with no slip. The gap fails a convert card (still
        # winning but not clearly, owner) and never a hold card (owner, 2026-12-05).
        if below or (result is None and target == "win"):
            return EndgameMoveOut(status="failed")
        return EndgameMoveOut(status="secured")

    if reply is None:  # the tablebase listed no move and the engine gave none
        raise RuntimeError("no reply for a position that isn't over")
    board.push_uci(reply)
    if _game_over(board):
        if RANK[_game_result(board, user)] >= RANK[target]:
            return EndgameMoveOut(status="secured", reply_uci=reply)
        return await failed(reply)
    return EndgameMoveOut(status="playing", reply_uci=reply)
