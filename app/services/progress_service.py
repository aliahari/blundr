"""
Progress measures computed from stored game data.

- The tactical-mistake rate: plies where the user missed or allowed a
  tactic, per 100 of the user's own moves, per week, optionally limited to
  one game phase (specs/features/01-foundations D4,
  specs/features/app-structure/navigation-home.md). Only games with stored
  move data (AnalyzedGame.positions) count.
- How often the user leaves their repertoire, per week
  (specs/features/02-openings/progress-measure.md): computed on read
  against the current repertoire, so it never goes stale. Only games with
  stored move data count.
"""
from collections.abc import Mapping
from dataclasses import dataclass, field
from datetime import UTC, date, datetime, timedelta
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

import chess

from .game_phase import Phase, game_phase
from .repertoire_service import follow_repertoire


@dataclass
class GameMoves:
    """What the rate needs from one analyzed game."""
    played_at: datetime
    user_color: str  # "white" | "black"
    positions: list[dict]  # AnalyzedGame.positions, decoded
    plies: set[int] = field(default_factory=set)  # the user's plies to count (1-based)


def _zone(tz_name: str | None) -> ZoneInfo:
    """The user's timezone; UTC when unset or unknown."""
    try:
        return ZoneInfo(tz_name or "UTC")
    except (ZoneInfoNotFoundError, ValueError):
        return ZoneInfo("UTC")


def local_date(at: datetime, tz_name: str | None) -> date:
    """The calendar day of a naive-UTC time in the user's timezone."""
    return at.replace(tzinfo=UTC).astimezone(_zone(tz_name)).date()


def month_of(played_at: datetime, tz_name: str | None) -> str:
    """A naive-UTC time's calendar month ("YYYY-MM") in the user's timezone."""
    return local_date(played_at, tz_name).strftime("%Y-%m")


def last_months(now_utc: datetime, tz_name: str | None, n: int) -> list[str]:
    """The `n` calendar months ending with the current one in the user's timezone,
    oldest first. `now_utc` may be naive (UTC) or aware."""
    if now_utc.tzinfo is not None:
        now_utc = now_utc.astimezone(UTC).replace(tzinfo=None)
    today = local_date(now_utc, tz_name)
    index = today.year * 12 + today.month - 1
    return [f"{i // 12:04d}-{i % 12 + 1:02d}" for i in range(index - n + 1, index + 1)]


def week_start(day: date) -> date:
    """The Monday of `day`'s ISO week."""
    return day - timedelta(days=day.weekday())


def _count_game(game: GameMoves, phase: Phase | None) -> tuple[int, int]:
    """(user moves, counted plies among them) in one game, limited to `phase` if given."""
    user_is_white = game.user_color == "white"
    board = chess.Board()
    moves = hits = 0
    for ply, entry in enumerate(game.positions, start=1):
        if (board.turn == chess.WHITE) == user_is_white:
            # A move belongs to the phase of the position it was played from.
            if phase is None or game_phase(board, ply - 1) == phase:
                moves += 1
                if ply in game.plies:
                    hits += 1
        try:
            board.push_uci(entry["uci"])
        except ValueError:
            break  # stored data shouldn't be corrupt; stop rather than guess
    return moves, hits


def rate_by_week(
    games: list[GameMoves],
    *,
    first_week: date,
    weeks: int,
    phase: Phase | None,
) -> list[dict]:
    """
    One point per week, oldest first, starting at the Monday `first_week`:
    {week, games, user_moves, tactics, rate}, where `tactics` counts each
    game's `plies` and `rate` is per 100 user moves. `games` is how many games the
    week is based on, so a week with two games isn't read as a trend. Weeks
    without moves get rate None (a gap in the chart, not a zero).
    """
    totals = {
        (first_week + timedelta(weeks=i)): {"games": 0, "user_moves": 0, "tactics": 0}
        for i in range(weeks)
    }
    for game in games:
        bucket = totals.get(week_start(game.played_at.date()))
        if bucket is None:
            continue
        moves, hits = _count_game(game, phase)
        bucket["games"] += 1
        bucket["user_moves"] += moves
        bucket["tactics"] += hits

    return [
        {
            "week": monday.isoformat(),
            **t,
            "rate": round(100 * t["tactics"] / t["user_moves"], 2) if t["user_moves"] else None,
        }
        for monday, t in totals.items()
    ]


def left_repertoire(
    positions: list[dict], color: str, repertoire: Mapping[str, str]
) -> tuple[bool, bool]:
    """
    (counted, left) for one game against one colour's current repertoire
    (specs/features/02-openings/progress-measure.md). A game counts when at
    least one of the user's moves was played from a prepared position; it
    left when the user then played another move there. Opponent exits
    aren't the user leaving: such a game counts only if the user had
    already played a prepared move.
    """
    deviation, followed = follow_repertoire(positions, color, repertoire)
    if deviation is not None and deviation.side == "user":
        return True, True
    # The user's moves are the odd plies as White, the even ones as Black:
    # among the first `followed` plies there's one from ply 1 (White) or 2 (Black).
    first_user_ply = 1 if color == "white" else 2
    return followed >= first_user_ply, False


@dataclass
class RepertoireGame:
    """What the repertoire measure needs from one game, already classified."""
    played_at: datetime
    counted: bool  # reached a prepared position on the user's turn
    left: bool     # the user then played another move


def left_by_week(
    games: list[RepertoireGame], *, first_week: date, weeks: int
) -> list[dict]:
    """
    One point per week, oldest first, starting at the Monday `first_week`:
    {week, games, left, left_pct}. `games` is the week's counted games,
    `left` how many of them the user left the repertoire in. Uncounted games
    are ignored; a week without counted games gets left_pct None (a gap in
    the chart, not a zero).
    """
    totals = {
        (first_week + timedelta(weeks=i)): {"games": 0, "left": 0}
        for i in range(weeks)
    }
    for game in games:
        if not game.counted:
            continue
        bucket = totals.get(week_start(game.played_at.date()))
        if bucket is None:
            continue
        bucket["games"] += 1
        bucket["left"] += game.left

    return [
        {
            "week": monday.isoformat(),
            "games": t["games"],
            "left": t["left"],
            "left_pct": round(100 * t["left"] / t["games"], 1) if t["games"] else None,
        }
        for monday, t in totals.items()
    ]
