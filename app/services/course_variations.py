"""Per-variation stats for a course (specs/features/02-openings/course-variations.md).

Pure: variation lines are built from the repertoire, then every game of the
colour is replayed once against it. Nothing here touches the database, the
engine or Lichess.
"""
from collections.abc import Mapping
from dataclasses import dataclass
from datetime import datetime

import chess

from app.services.repertoire_service import Deviation, follow_repertoire


@dataclass
class VariationLine:
    leaf_key: str      # the position of the variation's last user move
    line: list[str]    # uci from the start through that move
    branch_ply: int    # plies before the branch point (D6)
    end_ply: int       # len(line)


@dataclass
class GameResult:
    game_id: int
    lichess_id: str
    played_at: datetime
    reached: set[str]
    deviation: Deviation | None
    positions: list[dict]


@dataclass
class Exit:
    game_id: int
    lichess_id: str
    played_at: datetime
    ply: int
    played_uci: str
    expected_uci: str
    position_key: str


@dataclass
class VariationStats:
    leaf_key: str
    met: int = 0
    completed: int = 0
    exits: int = 0
    last_exit: Exit | None = None


@dataclass
class CourseHeader:
    games: int = 0
    early_exits: int = 0
    last_early_exit: Exit | None = None


def _move_to(board: chess.Board, key: str) -> chess.Move | None:
    """The one legal move from `board` that leads to the position `key`."""
    for move in board.legal_moves:
        board.push(move)
        hit = board.epd() == key
        board.pop()
        if hit:
            return move
    return None


def _line_for(chain: list[str], repertoire: Mapping[str, str]) -> list[str] | None:
    """The full uci line through the user positions `chain` (from the start),
    ending with the last user move; None when the chain doesn't replay."""
    board = chess.Board()
    line: list[str] = []
    for i, key in enumerate(chain):
        if board.epd() != key:  # a Black repertoire starts after White's first move
            move = _move_to(board, key) if i == 0 else None
            if move is None:
                return None
            board.push(move)
            line.append(move.uci())
        try:
            mine = chess.Move.from_uci(repertoire[key])
        except (KeyError, ValueError):
            return None
        if mine not in board.legal_moves:
            return None
        board.push(mine)
        line.append(mine.uci())
        if i + 1 < len(chain):
            reply = _move_to(board, chain[i + 1])
            if reply is None:
                return None
            board.push(reply)
            line.append(reply.uci())
    return line


def line_keys(line: list[str]) -> list[str]:
    """The position keys after 0 … len(line) plies."""
    board = chess.Board()
    keys = [board.epd()]
    for uci in line:
        board.push(chess.Move.from_uci(uci))
        keys.append(board.epd())
    return keys


def build_lines(
    color: str,
    repertoire: Mapping[str, str],
    chains: list[list[str]],
    entry_ply: int,
    spine: list[str],
) -> list[VariationLine]:
    """
    One VariationLine per chain (a variation's user positions from the start,
    through the repertoire's rows of every course), in the course's tree order
    (D10). The branch point (D6) is the shallowest position at or after the
    entry point that no other variation's line passes through.
    """
    built: list[tuple[str, list[str], list[str]]] = []
    for chain in chains:
        line = _line_for(chain, repertoire)
        if line:
            built.append((chain[-1], line, line_keys(line)))
    out = []
    for i, (leaf_key, line, keys) in enumerate(built):
        others = {k for j, (_, _, ks) in enumerate(built) if j != i for k in ks}
        branch = len(line)
        for ply in range(min(entry_ply, len(line)), len(line) + 1):
            if keys[ply] not in others:
                branch = ply
                break
        out.append(VariationLine(leaf_key, line, branch, len(line)))

    def order(v: VariationLine):
        return [(0 if i < len(spine) and uci == spine[i] else 1, uci)
                for i, uci in enumerate(v.line)]

    return sorted(out, key=order)


def replay(
    positions: list[dict], color: str, repertoire: Mapping[str, str]
) -> tuple[set[str], Deviation | None]:
    """The positions a game reached while it followed the repertoire (before ply
    1 … up to where it stopped), and where it left it (None if it never did)."""
    deviation, followed = follow_repertoire(positions, color, repertoire)
    board = chess.Board()
    reached = {board.epd()}
    for entry in positions[:followed]:
        try:
            board.push_uci(entry["uci"])
        except (KeyError, TypeError, ValueError):
            break
        reached.add(board.epd())
    return reached, deviation


def _exit(game: GameResult) -> Exit:
    d = game.deviation
    assert d is not None and d.expected_uci is not None
    return Exit(game.game_id, game.lichess_id, game.played_at, d.ply, d.played_uci,
                d.expected_uci, d.position_key)


def _later(old: Exit | None, new: Exit) -> Exit:
    if old is None or (new.played_at, new.game_id) > (old.played_at, old.game_id):
        return new
    return old


def variation_stats(
    lines: list[VariationLine], games: list[GameResult], entry_key: str
) -> tuple[CourseHeader, list[VariationStats]]:
    """
    How the games met each variation (D7): met = its branch point was reached,
    completed = the position after its last user move was, left = the user
    left the repertoire on a position of the variation from its branch point on.
    The header counts the games that reached the entry position, and the user
    exits on the course's positions, in those games, that met no variation (they
    belong to no row).
    """
    keyed = [line_keys(v.line) for v in lines]
    stats = [VariationStats(v.leaf_key) for v in lines]
    after_branch = [set(keys[v.branch_ply:]) for v, keys in zip(lines, keyed, strict=True)]
    course_keys = {k for keys in keyed for k in keys}
    header = CourseHeader()
    for game in games:
        if entry_key in game.reached:
            header.games += 1
        user_exit = game.deviation is not None and game.deviation.side == "user"
        met_any = False
        for v, keys, st, on_line in zip(lines, keyed, stats, after_branch, strict=True):
            if keys[v.branch_ply] not in game.reached:
                continue
            met_any = True
            st.met += 1
            if keys[v.end_ply] in game.reached:
                st.completed += 1
            if user_exit and game.deviation.position_key in on_line:
                st.exits += 1
                st.last_exit = _later(st.last_exit, _exit(game))
        if (user_exit and not met_any and entry_key in game.reached
                and game.deviation.position_key in course_keys):
            header.early_exits += 1
            header.last_early_exit = _later(header.last_early_exit, _exit(game))
    return header, stats
