"""
An opening course's walk (specs/features/02-openings/opening-course.md).

Pure: the builder's walk from the course's entry point, with the spine's user
moves fixed, its rarity floor relative to the entry point, and gaps on the
spine handed out first, so the first variation follows the named line.
"""
from collections.abc import Mapping

import chess

from app.services.repertoire_builder import Walk, walk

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
    """The repertoire with the spine's user moves overriding it at spine
    positions, walked from the position after `spine[:entry_ply]`. The
    spine's opponent replies are always followed, below the floor or without
    data, so the first variation reaches the spine's end."""
    user_turn = chess.WHITE if color == "white" else chess.BLACK
    moves = dict(repertoire)
    spine_replies: dict[str, str] = {}
    board = chess.Board()
    for move in spine:
        (moves if board.turn == user_turn else spine_replies)[board.epd()] = move
        board.push_uci(move)
    result = walk(color, moves, replies, depth, floor=COURSE_FLOOR, start=spine[:entry_ply],
                  forced=spine_replies)
    # Stable: the walk's own order (shallowest, likeliest, own games) within each group
    result.gaps.sort(key=lambda g: not _on_spine(g.line, spine))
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
