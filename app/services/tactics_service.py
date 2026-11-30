"""Tactics: finding the moments in a game worth a closer look.

Pure functions over the per-ply data stored on ``AnalyzedGame.positions``
(specs/features/03-tactics/design.md, D2).
"""

from dataclasses import dataclass
from typing import Literal

from app.config import settings

MATE_CP = 10000
_MATE_THRESHOLD = 9000
_CLAMP_CP = 1000
_FOUND_MAX_GAP_CP = 50


@dataclass(frozen=True)
class Candidate:
    ply: int  # the user's move, 1-based
    kind: Literal["gap", "found"]
    eval_best_cp: int  # clamped E(p-1)
    eval_played_cp: int  # clamped E(p)


def clamp_cp(cp: int) -> int:
    """Clamp to ±1000 cp; a mate score (|cp| >= 9000) is kept as ±10000."""
    if abs(cp) >= _MATE_THRESHOLD:
        return MATE_CP if cp > 0 else -MATE_CP
    return max(-_CLAMP_CP, min(_CLAMP_CP, cp))


def _diff(a: int, b: int) -> int:
    """a - b on clamped values; two mate scores of the same sign are equal."""
    if abs(a) == MATE_CP and a == b:
        return 0
    return a - b


def _target(uci: str | None) -> str | None:
    return uci[2:4] if uci and len(uci) >= 4 else None


def find_candidates(
    positions: list[dict], user_color: str, initial_eval_cp: int | None
) -> list[Candidate]:
    """Plies where the user's move cost >= TACTICS_GAP_CP vs best play ("gap"), or
    where the opponent just handed over >= TACTICS_GAP_CP and the user took it ("found").
    """
    evals: list[int | None] = [None if initial_eval_cp is None else clamp_cp(initial_eval_cp)]
    for pos in positions:
        cp = pos.get("eval_cp")
        evals.append(None if cp is None else clamp_cp(cp))

    first_user_ply = 1 if user_color == "white" else 2
    gap_min = settings.TACTICS_GAP_CP
    out: list[Candidate] = []
    prev_miss_target: str | None = None  # best_uci target of the user's previous move, if a miss

    for p in range(first_user_ply, len(positions) + 1, 2):
        before, after = evals[p - 1], evals[p]
        miss_target: str | None = None
        if before is not None and after is not None:
            gap = _diff(before, after)
            if before > settings.TACTICS_LOST_FLOOR_CP:
                if gap >= gap_min:
                    miss_target = _target(positions[p - 1].get("best_uci"))
                    repeat = miss_target is not None and miss_target == prev_miss_target
                    if not repeat:
                        out.append(Candidate(p, "gap", before, after))
                elif gap < _FOUND_MAX_GAP_CP and p >= 2:
                    handed = evals[p - 2]
                    if handed is not None and _diff(before, handed) >= gap_min:
                        out.append(Candidate(p, "found", before, after))
        prev_miss_target = miss_target
    return out
