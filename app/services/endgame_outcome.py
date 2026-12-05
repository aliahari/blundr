"""Expected results, ending types and the mistake rule (specs/features/04-endgames/design.md).

Pure: no I/O, no engine. D1 (expected result of a position), D3 step 5 (which user move let the
result go), D6 (ending type).
"""

from typing import Literal

import chess

from app.config import settings

Result = Literal["win", "draw", "loss"]
RANK: dict[str, int] = {"loss": 0, "draw": 1, "win": 2}

# Games lost on the clock are never items (D3 step 3).
CLOCK_ENDINGS = frozenset({"outoftime", "timeout"})

ENDING_LABELS: dict[str, str] = {
    "pawn": "King and pawn",
    "rook": "Rook",
    "minor": "Minor piece",
    "queen": "Queen",
    "rook_minor": "Rook and minor",
    "other": "Mixed",
}

# Tablebase categories (side to move) → expected result. "engine" = ask the engine instead.
_TB_RESULTS: dict[str, Result | None | Literal["engine"]] = {
    "win": "win",
    "cursed-win": "draw",  # the 50-move rule decides it
    "draw": "draw",
    "blessed-loss": "draw",
    "loss": "loss",
    "maybe-win": None,  # the 50-move counter makes it uncertain: the gap
    "maybe-loss": None,
    "unknown": "engine",
}

_TB_FLIP = {
    "win": "loss",
    "loss": "win",
    "cursed-win": "blessed-loss",
    "blessed-loss": "cursed-win",
    "maybe-win": "maybe-loss",
    "maybe-loss": "maybe-win",
}


def expected_from_cp(cp_user: int) -> Result | None:
    """Expected result from the user's eval in centipawns (mates as ±10000); None in the gap."""
    if cp_user >= settings.ENDGAME_WIN_CP:
        return "win"
    if cp_user <= -settings.ENDGAME_WIN_CP:
        return "loss"
    if abs(cp_user) <= settings.ENDGAME_DRAW_CP:
        return "draw"
    return None


def expected_from_tb(category: str) -> Result | None | Literal["engine"]:
    """Expected result from a tablebase category; "engine" when the tablebase doesn't know."""
    return _TB_RESULTS.get(category, "engine")


def flip_tb(category: str) -> str:
    """The same tablebase category seen from the other side."""
    return _TB_FLIP.get(category, category)


def user_result(result: str, user_color: str) -> Result:
    """The game's result ("1-0", "0-1", "1/2-1/2") from the user's side."""
    if result == "1-0":
        return "win" if user_color == "white" else "loss"
    if result == "0-1":
        return "win" if user_color == "black" else "loss"
    return "draw"


def ending_type(board: chess.Board) -> str:
    """D6: the ending's type from both sides' non-king, non-pawn pieces together."""
    types = {
        piece.piece_type
        for piece in board.piece_map().values()
        if piece.piece_type not in (chess.KING, chess.PAWN)
    }
    minors = {chess.BISHOP, chess.KNIGHT}
    if not types:
        return "pawn"
    if types == {chess.ROOK}:
        return "rook"
    if types <= minors:
        return "minor"
    if types == {chess.QUEEN}:
        return "queen"
    if chess.ROOK in types and types <= minors | {chess.ROOK}:
        return "rook_minor"
    return "other"


# (ply, is_user_move, before, after): one per ply of the window, in order.
Step = tuple[int, bool, Result | None, Result | None]


def find_mistake(steps: list[Step]) -> int | None:
    """D3 step 5: the index in `steps` of the user move that let the best known result go.

    The target is the best result known before a user move (carried through gaps). A candidate is
    a user move after which the position is no longer in the target class (gap or lower); it is
    the mistake if the next known result is lower than the target, and dropped if the result
    comes back to the target (or better) first. Doesn't look at the game's result: the caller does.
    """
    carried: Result | None = None
    target: Result | None = None
    candidate: int | None = None

    def settle(value: Result | None) -> bool:
        """Feed a known result to a pending candidate; True when it confirms the mistake."""
        nonlocal candidate
        if value is None or candidate is None or target is None:
            return False
        if RANK[value] < RANK[target]:
            return True
        candidate = None  # back to the target: look for the next such move
        return False

    for i, (_ply, is_user, before, after) in enumerate(steps):
        if before is not None:
            carried = before
        if settle(before):
            return candidate
        if is_user and carried is not None:
            if target is None or RANK[carried] > RANK[target]:
                target = carried
            if candidate is None and (after is None or RANK[after] < RANK[target]):
                candidate = i
        if after is not None:
            carried = after
        if settle(after):
            return candidate
    return None
