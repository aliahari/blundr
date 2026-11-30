"""Tactic themes: which known pattern a tactic is, in words (design.md D4, requirements R2).

Pure: ``tag(board, line, winner)`` reads the engine line with python-chess and returns every
theme whose rule fires, in ``THEMES`` order, each with a one-line explanation. Every rule is
written from the theme's chess definition (its docstring) and ships only if it reaches 0.90
precision against Lichess's labels on ``tests/fixtures/lichess_puzzles_sample.csv``; a rule that
doesn't is listed in ``DISABLED_THEMES`` and never returned.

Adding a theme = writing one ``_rule(line) -> str | None`` function and registering it in
``_RULES``. ``hanging_piece`` is special: it fires only when no other theme does.
"""

from collections.abc import Callable
from dataclasses import dataclass
from functools import cached_property

import chess

# Explanation priority: the first theme in this order explains the tactic. Mates say the most
# about the position, then the pieces' geometry (double check, discovery, fork, skewer, pin),
# then the plans that win material more slowly; a plain hanging piece is the fallback.
THEMES: tuple[str, ...] = (
    "back_rank_mate",
    "mate",
    "double_check",
    "discovered_attack",
    "fork",
    "skewer",
    "pin",
    "removing_defender",
    "trapped_piece",
    "promotion",
    "hanging_piece",
    # Added to the plan later (Task 5b); no rule yet, so never returned.
    "deflection",
    "attraction",
    "clearance",
    "interference",
    "intermezzo",
    "x_ray_attack",
    "quiet_move",
)

# Themes whose rule exists but fails the precision gate (none so far).
DISABLED_THEMES: frozenset[str] = frozenset()

MAX_MATE_MOVES = 5
HANGING_MAX_PLIES = 3  # the capture, the reply, at most one more winner move

PIECE_VALUES = {
    chess.PAWN: 1,
    chess.KNIGHT: 3,
    chess.BISHOP: 3,
    chess.ROOK: 5,
    chess.QUEEN: 9,
    chess.KING: 0,
}


@dataclass(frozen=True)
class ThemeHit:
    theme: str
    explanation: str


def material_balance(board: chess.Board, color: chess.Color) -> int:
    """``color``'s material minus the other side's (P1 N3 B3 R5 Q9)."""
    total = 0
    for piece_type, value in PIECE_VALUES.items():
        total += value * len(board.pieces(piece_type, color))
        total -= value * len(board.pieces(piece_type, not color))
    return total


def _name(piece_type: chess.PieceType) -> str:
    return chess.piece_name(piece_type)


_COUNTS = {2: "both", 3: "three", 4: "four"}


def _pieces_phrase(types: list[chess.PieceType]) -> str:
    """[KING, QUEEN, ROOK] -> "the king, the queen and the rook"; [BISHOP, BISHOP] -> "both
    bishops". ``types`` in the order to name them."""
    parts = []
    for t in dict.fromkeys(types):  # unique, order kept
        n = types.count(t)
        parts.append(f"the {_name(t)}" if n == 1 else f"{_COUNTS.get(n, n)} {_name(t)}s")
    return parts[0] if len(parts) == 1 else ", ".join(parts[:-1]) + " and " + parts[-1]


class _Line:
    """The line with the position before each ply, computed once and shared by the rules."""

    def __init__(self, board: chess.Board, moves: list[chess.Move], winner: chess.Color):
        self.winner = winner
        self.loser = not winner
        self.moves: list[chess.Move] = []
        self.boards: list[chess.Board] = [board.copy(stack=False)]
        self.sans: list[str] = []
        b = self.boards[0]
        for move in moves:
            if not b.is_legal(move):
                break  # play only the legal prefix
            self.sans.append(b.san(move).rstrip("+#"))
            b = b.copy(stack=False)
            b.push(move)
            self.moves.append(move)
            self.boards.append(b)

    @property
    def final(self) -> chess.Board:
        return self.boards[-1]

    def winner_plies(self) -> range:
        """Indexes of the winner's moves (the line starts with one and alternates)."""
        return range(0, len(self.moves), 2)

    @cached_property
    def mate_in(self) -> int | None:
        """Winner moves to checkmate, when the line ends with the loser mated."""
        if self.moves and self.final.is_checkmate() and self.final.turn == self.loser:
            return (len(self.moves) + 1) // 2
        return None

    def captures(self, ply: int) -> chess.PieceType | None:
        """The piece type the move at ``ply`` captures, if any."""
        board, move = self.boards[ply], self.moves[ply]
        if board.is_en_passant(move):
            return chess.PAWN
        return board.piece_type_at(move.to_square)


def _guarded_by_pinned(board: chess.Board, color: chess.Color, square: chess.Square) -> bool:
    """Whether ``color`` (to move) could reach ``square`` but for a pin: a pinned piece attacks
    it and cannot legally move there, and no other legal move of ``color`` reaches it."""
    if board.turn != color:
        return False
    if any(m.to_square == square for m in board.legal_moves):
        return False
    return any(
        board.is_pinned(color, a) and board.piece_type_at(a) != chess.KING
        for a in board.attackers(color, square)
    )


def _mate_explanation(line: _Line, in_one: str, longer: str) -> str:
    """ "Qg2 mates" / "Qf1 forces mate in 2"."""
    n = line.mate_in
    return f"{line.sans[0]} {in_one}" if n == 1 else f"{line.sans[0]} forces {longer} in {n}"


def _is_back_rank_mate(line: _Line) -> bool:
    board = line.final
    king = board.king(line.loser)
    if king is None:
        return False
    home = 0 if line.loser == chess.WHITE else 7
    if chess.square_rank(king) != home:
        return False
    checkers = board.checkers()
    if not checkers:
        return False
    for sq in checkers:
        if board.piece_type_at(sq) != chess.ROOK:
            return False
        if chess.square_rank(sq) != home or chess.square_distance(sq, king) < 2:
            return False
    for sq in checkers:
        for guard in (sq, *chess.SquareSet(chess.between(sq, king))):
            if _guarded_by_pinned(board, line.loser, guard):
                return False  # a pinned piece would take the checker or block: a pin
    step = 1 if line.loser == chess.WHITE else -1
    file = chess.square_file(king)
    for f in (file - 1, file, file + 1):
        if not 0 <= f <= 7:
            continue
        piece = board.piece_at(chess.square(f, home + step))
        if piece is None or piece.color != line.loser:
            return False
    return True


def _back_rank_mate(line: _Line) -> str | None:
    """Back-rank mate: the line ends, within 5 winner moves, in checkmate by a rook checking
    along the loser's home rank from at least two squares away, with the king on that rank and
    every square in front of it occupied by the king's own pieces. Not when a pinned piece
    would otherwise take the checker or block the check (the pin is what mates).

    Queen mates on the back rank are left to ``mate``: Lichess labels them back-rank mates
    only about half the time on the sample, so tagging them would cost precision."""
    if line.mate_in is None or line.mate_in > MAX_MATE_MOVES or not _is_back_rank_mate(line):
        return None
    return _mate_explanation(line, "mates on the back rank", "a back-rank mate")


def _mate(line: _Line) -> str | None:
    """Mate: the line ends in checkmate within 5 winner moves (and it isn't a back-rank mate)."""
    if line.mate_in is None or line.mate_in > MAX_MATE_MOVES or _is_back_rank_mate(line):
        return None
    return _mate_explanation(line, "mates", "mate")


def _fork(line: _Line) -> str | None:
    """Fork: a winner move after which the moved piece attacks two or more enemy pieces, each
    the king (check) or a piece worth at least a minor that it really threatens (worth more
    than the forker, or undefended), and the forking piece later takes one of them. Not a fork
    when nothing can take the forking piece only because its attacker is pinned (a pin),
    or when it lands between two targets and cuts one's defence of the other (interference)."""
    for ply in line.winner_plies():
        move = line.moves[ply]
        after = line.boards[ply + 1]
        forker = after.piece_type_at(move.to_square)
        if forker is None or forker == chess.KING:
            continue
        if any(sq != move.to_square for sq in after.checkers()):
            continue  # a discovered or double check, not a fork
        targets: dict[chess.Square, chess.PieceType] = {}
        for sq in after.attacks(move.to_square):
            piece = after.piece_at(sq)
            if piece is None or piece.color != line.loser:
                continue
            if piece.piece_type == chess.KING:
                targets[sq] = chess.KING
            elif PIECE_VALUES[piece.piece_type] >= 3 and (
                PIECE_VALUES[piece.piece_type] > PIECE_VALUES[forker]
                or not after.is_attacked_by(line.loser, sq)
            ):
                targets[sq] = piece.piece_type
        if len(targets) < 2 or not _wins_one(line, ply, targets):
            continue
        if _relies_on_pin(line, ply) or _cuts_defence(line, ply, targets):
            continue
        order = sorted(targets.values(), key=lambda t: (t != chess.KING, -PIECE_VALUES[t]))
        return f"{line.sans[ply]} forks {_pieces_phrase(order)}"
    return None


def _relies_on_pin(line: _Line, ply: int) -> bool:
    """Whether the piece the winner moved at ``ply`` is safe on its square only because the
    enemy piece that would take it is pinned: the tactic is the pin."""
    return _guarded_by_pinned(line.boards[ply + 1], line.loser, line.moves[ply].to_square)


def _cuts_defence(line: _Line, ply: int, targets: dict[chess.Square, chess.PieceType]) -> bool:
    """Whether the forking move lands between two targets, one of which defended the other
    along that line before: the tactic is interference."""
    before, square = line.boards[ply], line.moves[ply].to_square
    for a in targets:
        for b in targets:
            if a != b and square in chess.SquareSet(chess.between(a, b)):
                if b in before.attacks(a):
                    return True
    return False


def _wins_one(line: _Line, ply: int, targets: dict[chess.Square, chess.PieceType]) -> bool:
    """Whether the forking piece later captures one of the (non-king) targets, following both
    as they move; false once the forking piece is taken."""
    forker = line.moves[ply].to_square
    where = {sq for sq, t in targets.items() if t != chess.KING}
    for later in range(ply + 1, len(line.moves)):
        move = line.moves[later]
        if later % 2 == 1:  # the loser's move: a target may run, the forker may be taken
            if move.to_square == forker:
                return False
            if move.from_square in where:
                where.discard(move.from_square)
                where.add(move.to_square)
        elif move.from_square == forker:
            if move.to_square in where:
                return True
            forker = move.to_square
    return False


def _promotion(line: _Line) -> str | None:
    """Promotion: a winner move in the line promotes a pawn."""
    for ply in line.winner_plies():
        promo = line.moves[ply].promotion
        if promo:
            return f"{line.sans[ply]} promotes to a {_name(promo)}"
    return None


def _hanging_piece(line: _Line) -> str | None:
    """Hanging piece: the first winner move is a piece (not a pawn: a pawn wins any piece it
    takes, defended or not) capturing an enemy piece worth more than a pawn that the loser
    cannot recapture, without giving check; and that capture is the whole tactic: the line
    ends within one more winner move and wins exactly the captured piece. Not when the only
    recapture would be by a piece that is pinned (that is a pin). Fires only when no other theme
    applies."""
    if not line.moves or len(line.moves) > HANGING_MAX_PLIES:
        return None
    captured = line.captures(0)
    if captured is None or captured == chess.PAWN:
        return None
    board, move, after = line.boards[0], line.moves[0], line.boards[1]
    if board.piece_type_at(move.from_square) == chess.PAWN or after.is_check():
        return None
    if any(m.to_square == move.to_square for m in after.legal_moves):
        return None
    if _relies_on_pin(line, 0):
        return None  # the recapturer is pinned: the tactic is the pin
    gain = material_balance(line.final, line.winner) - material_balance(board, line.winner)
    if gain != PIECE_VALUES[captured]:
        return None
    return f"{line.sans[0]} takes the undefended {_name(captured)}"


# theme -> rule. hanging_piece is not here: it is the fallback (see ``tag``).
_RULES: dict[str, Callable[[_Line], str | None]] = {
    "back_rank_mate": _back_rank_mate,
    "mate": _mate,
    "fork": _fork,
    "promotion": _promotion,
}


def tag(board: chess.Board, line: list[chess.Move], winner: chess.Color) -> list[ThemeHit]:
    """Every theme the line shows, in ``THEMES`` order; the first one explains the tactic.

    ``board`` is the position before ``line[0]``, the winner's first move; the loser's replies
    alternate with the winner's moves. Disabled themes are never returned.
    """
    ln = _Line(board, line, winner)
    if ln.final.is_stalemate():
        return []  # a line that ends in stalemate is no tactic
    hits = []
    for theme in THEMES:
        rule = _RULES.get(theme)
        if rule is None or theme in DISABLED_THEMES:
            continue
        explanation = rule(ln)
        if explanation is not None:
            hits.append(ThemeHit(theme, explanation))
    if not hits and "hanging_piece" not in DISABLED_THEMES:
        explanation = _hanging_piece(ln)
        if explanation is not None:
            hits.append(ThemeHit("hanging_piece", explanation))
    return hits
