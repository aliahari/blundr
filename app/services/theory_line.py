"""Where a line leaves the book (specs/features/app-structure/course-review-learn.md, C5)."""
from collections.abc import Mapping

import chess
from sqlalchemy.ext.asyncio import AsyncSession

from app.services.masters_service import MasterMove, MastersBook, is_theory


def _keys(line: list[str]) -> list[str]:
    """The position key before each move of `line` (uci from the start)."""
    board = chess.Board()
    keys = []
    for uci in line:
        keys.append(board.epd())
        board.push_uci(uci)
    return keys


def out_of_theory_at(
    line: list[str],
    dataset: Mapping[tuple[str, str], str],
    masters: Mapping[str, list[MasterMove]],
    masters_available: bool,
) -> int | None:
    """The 0-based index of the first move of `line`, either side's, that
    isn't theory at its position; None when every move is."""
    for i, (key, uci) in enumerate(zip(_keys(line), line, strict=True)):
        if not is_theory(key, uci, masters.get(key), dataset, masters_available):
            return i
    return None


async def load_out_of_theory_at(
    db: AsyncSession, book: MastersBook | None, line: list[str],
) -> int | None:
    """`out_of_theory_at` with the dataset and master moves loaded."""
    if not line:
        return None
    from app.routes.repertoire import _load_book, _master_moves  # an import loop otherwise

    dataset, _ = await _load_book(db)
    masters = await _master_moves(book, set(_keys(line)))
    return out_of_theory_at(line, dataset, masters, book is not None)
