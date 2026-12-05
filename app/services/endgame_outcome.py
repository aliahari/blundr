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
    "syzygy-win": "win",
    "syzygy-loss": "loss",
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
    "syzygy-win": "syzygy-loss",
    "syzygy-loss": "syzygy-win",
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


def find_mistake(steps: list[Step]) -> tuple[int, Result] | None:
    """D3 step 5: (index in `steps` of the user move that let the target go, the target).

    The target is the best result known (carried through gaps) before any user move in the
    window; M0 is the first user move where it is reached. From M0 on, a candidate is a user move
    made while the carried result is still the target (the user isn't blamed for a drop on the
    opponent's ply) after which the position is no longer in the target class (gap or lower). It
    is the mistake if the next known result is lower than the target, and dropped if the result
    comes back to the target (or better) first. Doesn't look at the game's result: the caller does.
    """
    # Pass 1: the target and M0.
    carried: Result | None = None
    befores: list[Result | None] = []  # carried result before each step
    for _ply, _is_user, before, after in steps:
        if before is not None:
            carried = before
        befores.append(carried)
        if after is not None:
            carried = after
    user_befores = [
        (i, b) for i, (step, b) in enumerate(zip(steps, befores, strict=True)) if step[1] and b is not None
    ]
    if not user_befores:
        return None
    target: Result = max((b for _i, b in user_befores), key=RANK.__getitem__)
    m0 = next(i for i, b in user_befores if b == target)

    # Pass 2: candidates against the fixed target.
    candidate: int | None = None

    def settle(value: Result | None) -> bool:
        """Feed a known result to a pending candidate; True when it confirms the mistake."""
        nonlocal candidate
        if value is None or candidate is None:
            return False
        if RANK[value] < RANK[target]:
            return True
        candidate = None  # back to the target: look for the next such move
        return False

    for i in range(m0, len(steps)):
        _ply, is_user, before, after = steps[i]
        # A step's `before` is normally the previous step's `after`, but not always (the caller
        # may re-evaluate a position, or a gap may end on either side), so both feed `settle`.
        if settle(before):
            return candidate, target
        carried_before = befores[i]
        if (
            is_user
            and candidate is None
            and carried_before is not None
            and RANK[carried_before] >= RANK[target]
            and (after is None or RANK[after] < RANK[target])
        ):
            candidate = i
        if settle(after):
            return candidate, target
    return None
