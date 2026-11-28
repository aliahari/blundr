"""
The step-by-step builder's walk (specs/features/02-openings/repertoire-builder.md).

Pure: no database, no network. From the start position it follows the
user's repertoire move at their turn and every opponent reply likely enough
at the opponent's turn, most likely first. A position's likelihood is the
product of the opponent replies' shares along the line (the user's own moves
count as 1). A position at the user's turn, in scope, without a repertoire
move is a gap.

Positions are keyed by board.epd(), so a transposition is one position,
visited once, at the likelihood of the likeliest line into it.
"""
import heapq
import itertools
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field

import chess

MAX_PLY = 30
EXPLORER_MIN_GAMES = 20
# In scope: reached in at least 1 in 100 games at the user's level, with the
# user's move at move `depth` or earlier (repertoire-builder.md, "Revisions")
FLOOR = 0.01
DEPTHS = (4, 6, 8, 10, 12)
DEFAULT_DEPTH = 6
_EPS = 1e-12


@dataclass
class Gap:
    key: str
    line: list[str]  # uci moves from the start
    likelihood: float
    last_reply: str | None  # the opponent's move into it
    last_share: float | None  # that move's share of the games before it
    my_games: int


@dataclass
class Walk:
    gaps: list[Gap] = field(default_factory=list)
    prepared: int = 0  # in-scope positions at the user's turn with a repertoire move
    missing: set[str] = field(default_factory=set)  # opponent positions with no reply data
    thin: set[str] = field(default_factory=set)  # opponent positions with too few games
    prepared_lines: list[tuple[list[str], float]] = field(default_factory=list)  # (line, likelihood)
    likelihood: dict[str, float] = field(default_factory=dict)  # every visited position
    replies: dict[str, list[tuple[str, int]]] = field(default_factory=dict)  # the data it used


def walk(
    color: str,
    repertoire: Mapping[str, str],
    replies: Mapping[str, list[tuple[str, int]]],
    depth: int,
    *,
    floor: float = FLOOR,
    my_games: Mapping[str, int] | None = None,
    max_ply: int = MAX_PLY,
    min_games: int = EXPLORER_MIN_GAMES,
    start: Sequence[str] = (),
    forced: Mapping[str, str] | None = None,
) -> Walk:
    """Walk the repertoire: every position up to the user's move at move
    `depth` that comes up in at least `floor` of games. With `start` (uci
    moves from the initial position), the walk begins at the position after
    it with likelihood 1; gap and prepared lines still start from the initial
    position. `forced` maps opponent positions to a reply that is always
    followed, whatever the floor or the data (a course's spine): at its real
    share when the data has it, else at the position's own likelihood."""
    forced = forced or {}
    my_games = my_games or {}
    user_turn = chess.WHITE if color == "white" else chess.BLACK
    result = Walk()
    order = itertools.count()
    origin = chess.Board()
    for move in start:
        origin.push_uci(move)
    # (-likelihood, tiebreak, board, line, last_reply, last_share)
    heap = [(-1.0, next(order), origin, list(start), None, None)]
    seen: set[str] = set()

    while heap:
        neg, _, board, line, last_reply, last_share = heapq.heappop(heap)
        key = board.epd()
        if key in seen:
            continue
        seen.add(key)
        likelihood = -neg
        result.likelihood[key] = likelihood
        if board.is_game_over() or len(line) >= max_ply:
            continue

        if board.turn == user_turn:
            if board.fullmove_number > depth:
                continue  # past the depth: out of scope
            chosen = repertoire.get(key)
            if chosen is None:
                result.gaps.append(Gap(key, line, likelihood, last_reply, last_share,
                                       my_games.get(key, 0)))
                continue
            try:
                move = chess.Move.from_uci(chosen)
            except ValueError:
                continue
            if move not in board.legal_moves:
                continue
            result.prepared += 1
            result.prepared_lines.append((line, likelihood))
            child = board.copy(stack=False)
            child.push(move)
            heapq.heappush(heap, (neg, next(order), child, line + [chosen], None, None))
            continue

        # The user's next turn after this reply: past the depth, nothing to fetch
        if board.fullmove_number + (1 if board.turn == chess.BLACK else 0) > depth:
            continue
        here = replies.get(key)
        must = forced.get(key)
        total = sum(games for _, games in here) if here else 0
        if here is None:
            result.missing.add(key)
            here = []
        elif total < min_games:
            result.thin.add(key)
        candidates = here if total >= min_games else []
        if must is not None and must not in {reply for reply, _ in candidates}:
            games = next((g for reply, g in here if reply == must), None)
            candidates = [*candidates, (must, games)]
        for reply, games in candidates:
            share = games / total if games is not None and total else None
            child_likelihood = likelihood * share if share is not None else likelihood
            if child_likelihood + _EPS < floor and reply != must:
                continue
            try:
                move = chess.Move.from_uci(reply)
            except ValueError:
                continue
            if move not in board.legal_moves:
                continue
            child = board.copy(stack=False)
            child.push(move)
            heapq.heappush(heap, (-child_likelihood, next(order), child, line + [reply],
                                  reply, share))

    # Breadth first: the shallowest gaps, then the likeliest, then the user's own games
    result.gaps.sort(key=lambda g: (len(g.line), -g.likelihood, -g.my_games))
    return result


def completion(result: Walk, prefix: list[str]) -> float | None:
    """How much of what the user will meet on or below `prefix`, at their goal,
    they have prepared: in-scope positions at their turn, each weighted by how
    often it comes up (so a main line counts for more than a sideline). None
    when nothing is in scope there."""
    n = len(prefix)
    prepared = sum(lk for line, lk in result.prepared_lines if line[:n] == prefix)
    open_ = sum(g.likelihood for g in result.gaps if g.line[:n] == prefix)
    total = prepared + open_
    return prepared / total if total else None
