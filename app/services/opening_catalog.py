"""
The named lines of the Lichess chess-openings dataset, with their moves in
memory (specs/features/02-openings/opening-course.md, "Choosing an opening").

Course search and course creation use it: `search()` finds lines by name,
`entry_ply()` says where a line first becomes recognisable as its family.
"""
from collections.abc import Mapping
from dataclasses import dataclass

import chess

from .opening_book import _sans, read_rows


@dataclass
class NamedLine:
    eco: str
    name: str
    family: str
    ucis: list[str]
    sans: list[str]


_catalog: list[NamedLine] | None = None


def family(name: str) -> str:
    """The text before the first ':' ('Vienna Game: Vienna Gambit' -> 'Vienna Game')."""
    return name.split(":", 1)[0].strip()


def load_catalog() -> list[NamedLine]:
    """Every dataset line that replays, cached after the first call."""
    global _catalog
    if _catalog is not None:
        return _catalog
    lines: list[NamedLine] = []
    for eco, name, pgn in read_rows():
        sans = _sans(pgn)
        board = chess.Board()
        ucis: list[str] = []
        try:
            for san in sans:
                ucis.append(board.push_san(san).uci())
        except ValueError:
            continue  # opening_book logs the unplayable lines
        lines.append(NamedLine(eco, name, family(name), ucis, sans))
    _catalog = lines
    return lines


def search(query: str, limit: int = 20) -> list[NamedLine]:
    """Lines whose name has every word of the query; family-only names first, then shortest."""
    words = query.lower().split()
    if not words:
        return []
    found = [
        line for line in load_catalog()
        if all(word in line.name.lower() for word in words)
    ]
    found.sort(key=lambda line: (line.name != line.family, len(line.ucis)))
    return found[:limit]


def entry_ply(line: NamedLine, names: Mapping[str, tuple[str, str]]) -> int:
    """
    The number of plies after which the position first has a name in the
    line's family; the whole line if none does. `names` is position key ->
    (eco, name), as built by opening_book.build_book.
    """
    board = chess.Board()
    for ply, uci in enumerate(line.ucis, start=1):
        board.push_uci(uci)
        named = names.get(board.epd())
        if named is not None and family(named[1]) == line.family:
            return ply
    return len(line.ucis)
