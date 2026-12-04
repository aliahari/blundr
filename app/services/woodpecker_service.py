"""
Woodpecker drills (specs/features/03-tactics/woodpecker.md): a fixed set of
tactics from the user's games, solved cycle after cycle against the clock.

Attempts live in their own table and never touch SM-2 (review_cards /
review_logs). The pure helpers come first; the DB functions follow.
"""
import json
import random
from dataclasses import dataclass, field
from datetime import date

from ..config import settings


@dataclass(frozen=True)
class CycleStats:
    positions: int
    correct: int
    accuracy: float  # 0..1, 0.0 when positions == 0
    total_seconds: float
    avg_seconds: float
    slowest: list[int] = field(default_factory=list)  # up to 5 item ids, slowest first


def cycle_order(item_ids: list[int], set_id: int, cycle: int) -> list[int]:
    """The cycle's shuffled order: fixed by (set, cycle), different each cycle."""
    order = sorted(item_ids)
    random.Random(f"{set_id}:{cycle}").shuffle(order)
    return order


def cycle_summary(attempts: list[tuple[int, bool, float]]) -> CycleStats:
    """(item_id, correct, seconds) per attempt → the cycle's stats."""
    n = len(attempts)
    if n == 0:
        return CycleStats(0, 0, 0.0, 0.0, 0.0, [])
    correct = sum(1 for _, ok, _ in attempts if ok)
    total = float(sum(s for _, _, s in attempts))
    slowest = [i for i, _, _ in sorted(attempts, key=lambda a: -a[2])[:5]]
    return CycleStats(n, correct, correct / n, total, total / n, slowest)


def is_done(stats: CycleStats, *, accuracy: float | None = None,
            seconds: float | None = None) -> bool:
    """A cycle that finishes the set: right first time often enough, fast enough."""
    if stats.positions == 0:
        return False
    min_accuracy = settings.WOODPECKER_DONE_ACCURACY if accuracy is None else accuracy
    max_seconds = settings.WOODPECKER_DONE_SECONDS if seconds is None else seconds
    return stats.accuracy >= min_accuracy and stats.avg_seconds < max_seconds


def set_name(source: str, month: str | None, size: int, count: int) -> str:
    """"November 2026 · 50 positions" / "50 most recent" (count = the set's real size)."""
    if source == "month" and month:
        year, mon = (int(p) for p in month.split("-"))
        return f"{date(year, mon, 1):%B %Y} · {count} positions"
    return f"{count} most recent"


def has_trainee_step(line_json: str) -> bool:
    """Whether a tactic's line has a ply for the trainee to play."""
    try:
        line = json.loads(line_json)
        return any(p.get("accepted") is not None for p in line.get("plies", []))
    except (ValueError, TypeError, AttributeError):
        return False


def card_type_for(outcome: str) -> str:
    """One position per tactic: missed → find, allowed → spot."""
    if outcome == "missed":
        return "find"
    if outcome == "allowed":
        return "spot"
    raise ValueError(f"no Woodpecker position for a {outcome!r} tactic")
