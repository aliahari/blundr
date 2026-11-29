"""
An opening course's walk (specs/features/02-openings/opening-course.md).

Pure: the builder's walk from the course's entry point, with the spine's user
moves fixed, its rarity floor relative to the entry point, and gaps on the
spine handed out first, so the first variation follows the named line.
"""
from collections.abc import Mapping

import chess

from app.services.repertoire_builder import MAX_PLY, Gap, Walk, walk

COURSE_FLOOR = 0.01


def _on_spine(line: list[str], spine: list[str]) -> bool:
    """The line lies on the spine or continues it: one is a prefix of the other."""
    n = min(len(line), len(spine))
    return line[:n] == spine[:n]


def course_walk(
    color: str,
    spine: list[str],
    entry_ply: int,
    repertoire: Mapping[str, str],
    replies: Mapping[str, list[tuple[str, int]]],
    depth: int,
) -> Walk:
    """The repertoire with the spine's user moves replacing a different
    repertoire move at spine positions (a position without one stays a gap:
    a move is learned only once it is in the repertoire), walked from the position after `spine[:entry_ply]`;
    the spine's user moves before that, while not in the repertoire, are
    gaps (likelihood 1) ahead of all others. The
    spine's opponent replies are always followed, below the floor or without
    data, so the first variation reaches the spine's end."""
    user_turn = chess.WHITE if color == "white" else chess.BLACK
    moves = dict(repertoire)
    spine_replies: dict[str, str] = {}
    before_entry: list[Gap] = []  # the walk starts at the entry point: these it never sees
    board = chess.Board()
    for ply, move in enumerate(spine):
        key = board.epd()
        if board.turn != user_turn:
            spine_replies[key] = move
        else:
            if ply < entry_ply and repertoire.get(key) != move:
                before_entry.append(Gap(key, spine[:ply], 1.0, None, None, 0))
            if key in moves:
                moves[key] = move  # override a different repertoire move; an empty one stays a gap
        board.push_uci(move)
    # Deep enough for the user's move at `depth` and for the whole spine
    max_ply = max(MAX_PLY, 2 * depth + 2, len(spine))
    result = walk(color, moves, replies, depth, floor=COURSE_FLOOR, start=spine[:entry_ply],
                  forced=spine_replies, max_ply=max_ply)
    # Stable: the walk's own order (shallowest, likeliest, own games) within each group
    result.gaps.sort(key=lambda g: not _on_spine(g.line, spine))
    # The spine's own moves before the entry point come first, in line order
    result.gaps[:0] = before_entry
    return result


def next_target(result: Walk, line: list[str]) -> list[str] | None:
    """The line to the next gap: the first one below `line`, else the first overall."""
    if not result.gaps:
        return None
    n = len(line)
    for gap in result.gaps:
        if gap.line[:n] == line:
            return gap.line
    return result.gaps[0].line


def variation_counts(result: Walk) -> tuple[int, int]:
    """(done, total) variations: in-scope user-turn lines (gaps and prepared
    lines) that no other such line extends. Done are the prepared ones."""
    lines = [(tuple(g.line), False) for g in result.gaps]
    lines += [(tuple(line), True) for line, _ in result.prepared_lines]
    prefixes = {line[:i] for line, _ in lines for i in range(len(line))}
    leaves = [prepared for line, prepared in lines if line not in prefixes]
    return sum(leaves), len(leaves)
