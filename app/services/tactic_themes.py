"""Tactic themes: which known pattern a tactic is, in words (design.md D4, requirements R2).

Pure: ``tag(board, line, winner)`` reads the engine line with python-chess and returns every
theme whose rule fires, in ``THEMES`` order, each with a one-line explanation. Every rule is
written from the theme's chess definition (its docstring) and ships only if it reaches 0.90
precision against Lichess's labels on ``tests/fixtures/lichess_puzzles_sample.csv``; a rule that
doesn't is listed in ``DISABLED_THEMES`` and never returned.

Adding a theme = writing one ``_rule(line) -> str | None`` function and registering it in
``_RULES``. ``hanging_piece`` is special: it fires only when no other theme does.

``intermezzo`` needs the loser's move before the line: pass a ``board`` that has it on its move
stack (a board built by replaying the game). Without it the theme never fires.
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
    # The motifs (Task 5b) come last, so a concrete pattern above explains the tactic first.
    "deflection",
    "attraction",
    "clearance",
    "interference",
    "intermezzo",
    "x_ray_attack",
    "quiet_move",
)

# Themes whose rule exists but fails the precision gate, so they are never returned.
# quiet_move: best precision 0.84 on the sample (0.83 held out); a "no immediate threat" test
# from the board alone can't tell a quiet move from a slow one.
DISABLED_THEMES: frozenset[str] = frozenset({"quiet_move"})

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

    def __init__(
        self,
        board: chess.Board,
        moves: list[chess.Move],
        winner: chess.Color,
        previous: tuple[chess.Board, chess.Move] | None = None,
    ):
        # The loser's move just before the line and the position it was played from, if known.
        self.previous = previous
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
    """Whether the fork wins one of the (non-king) targets, following both as they move: the
    forking piece later captures one, or a target worth more than the forking piece takes it
    and is taken back on that square (a pawn fork answered by Bxb4 cxb4), with the line ending
    ahead. False once anything else takes the forking piece."""
    forker: chess.Square | None = line.moves[ply].to_square
    forker_value = PIECE_VALUES[line.boards[ply + 1].piece_type_at(forker)]
    where = {sq for sq, t in targets.items() if t != chess.KING}
    taker: chess.Square | None = None  # a target that took the forking piece stands here
    for later in range(ply + 1, len(line.moves)):
        move = line.moves[later]
        if later % 2 == 1:  # the loser's move: a target may run, the forker may be taken
            if forker is not None and move.to_square == forker:
                taker_type = line.boards[later].piece_type_at(move.from_square)
                if move.from_square not in where or PIECE_VALUES[taker_type] <= forker_value:
                    return False  # taken by another piece, or only an exchange
                taker, forker = move.to_square, None
                continue
            if taker is not None and move.from_square == taker:
                return False  # the target that took the forker got away
            if move.from_square in where:
                where.discard(move.from_square)
                where.add(move.to_square)
        elif taker is not None:
            if move.to_square == taker:
                return _gain(line) > 0
        elif move.from_square == forker:
            if move.to_square in where:
                return True
            forker = move.to_square
    return False


_SLIDERS = (chess.BISHOP, chess.ROOK, chess.QUEEN)


def _behind(board: chess.Board, slider: chess.Square, front: chess.Square) -> chess.Square | None:
    """The first occupied square past ``front`` on the line from ``slider`` through it."""
    if not chess.ray(slider, front):
        return None
    df = chess.square_file(front) - chess.square_file(slider)
    dr = chess.square_rank(front) - chess.square_rank(slider)
    step_f, step_r = (df > 0) - (df < 0), (dr > 0) - (dr < 0)
    f, r = chess.square_file(front) + step_f, chess.square_rank(front) + step_r
    while 0 <= f <= 7 and 0 <= r <= 7:
        sq = chess.square(f, r)
        if board.piece_at(sq) is not None:
            return sq
        f, r = f + step_f, r + step_r
    return None


def _gain(line: _Line) -> int:
    """Material the winner is up at the end of the line compared with its start."""
    return material_balance(line.final, line.winner) - material_balance(line.boards[0], line.winner)


def _double_check(line: _Line) -> str | None:
    """Double check: a winner move after which two pieces give check at once (the moved piece
    and the one it uncovers), so the king must move."""
    for ply in line.winner_plies():
        after = line.boards[ply + 1]
        checkers = list(after.checkers())
        if len(checkers) >= 2:
            moved = line.moves[ply].to_square
            checkers.sort(key=lambda sq: sq != moved)
            types = [after.piece_type_at(sq) for sq in checkers]
            return f"{line.sans[ply]} gives double check with {_pieces_phrase(types)}"
    return None


def _discovered_attack(line: _Line) -> str | None:
    """Discovered attack: a winner piece moves off a line and uncovers an attack by the slider
    behind it, on the king (discovered check) or on a piece worth at least a minor, and the
    line cashes in: after a discovered check the winner ends up ahead in material or mates;
    after a discovered attack the uncovered slider takes the piece it attacks and the winner
    ends up ahead in material. Castling uncovers nothing."""
    for ply in line.winner_plies():
        before, move, after = line.boards[ply], line.moves[ply], line.boards[ply + 1]
        if len(after.checkers()) > 1:
            continue  # a double check
        if before.is_castling(move):
            continue  # the rook lands on its square; nothing is uncovered
        for slider in chess.SquareSet(after.occupied_co[line.winner]):
            slider_type = after.piece_type_at(slider)
            if slider == move.to_square or slider_type not in _SLIDERS:
                continue
            for target in after.attacks(slider):
                piece = after.piece_at(target)
                if piece is None or piece.color != line.loser:
                    continue
                if move.from_square not in chess.SquareSet(chess.between(slider, target)):
                    continue
                if target in before.attacks(slider):
                    continue
                if piece.piece_type == chess.KING:
                    if line.mate_in is not None or _gain(line) >= 2:
                        return f"{line.sans[ply]} uncovers check from the {_name(slider_type)}"
                elif (
                    PIECE_VALUES[piece.piece_type] >= 3
                    and _slider_takes(line, ply, slider, target)
                    and _gain(line) > 0
                ):
                    return (
                        f"{line.sans[ply]} uncovers the {_name(slider_type)}'s attack on the "
                        f"{_name(piece.piece_type)}"
                    )
    return None


def _slider_takes(line: _Line, ply: int, slider: chess.Square, target: chess.Square) -> bool:
    """Whether the winner piece on ``slider`` later captures on ``target`` (before moving)."""
    for later in range(ply + 2, len(line.moves), 2):
        move = line.moves[later]
        if move.from_square == slider:
            return move.to_square == target and line.boards[later].piece_at(target) is not None
    return False


def _pins(board: chess.Board, color: chess.Color) -> list[tuple[chess.Square, chess.Square]]:
    """(slider, pinned) for every ``color`` slider pinning an enemy piece to its king."""
    found = []
    for slider in chess.SquareSet(board.occupied_co[color]):
        if board.piece_type_at(slider) not in _SLIDERS:
            continue
        for front in board.attacks(slider):
            piece = board.piece_at(front)
            if piece is None or piece.color == color or piece.piece_type == chess.KING:
                continue
            back = _behind(board, slider, front)
            if back is not None and board.piece_at(back) == chess.Piece(chess.KING, not color):
                found.append((slider, front))
    return found


def _pin(line: _Line) -> str | None:
    """Pin: a loser piece cannot move off the line between a winner slider and its own king,
    and the line exploits it. Either a winner slider moves to pin a piece worth at least a
    minor, and the winner later takes that piece where it stands and keeps it (it isn't taken
    back); or a winner piece goes to a square where only a pinned piece could take it.
    Pins to a piece other than the king are not tagged (Lichess rarely calls them pins)."""
    if _gain(line) <= 0:
        return None
    for ply in line.winner_plies():
        if _skewer_at(line, ply) is not None:
            continue  # the move skewers: the more valuable piece is in front
        move, after = line.moves[ply], line.boards[ply + 1]
        for slider, pinned in _pins(after, line.winner):
            pinned_type = after.piece_type_at(pinned)
            if slider != move.to_square or PIECE_VALUES[pinned_type] < 3:
                continue
            if _taken_where_it_stands(line, ply, pinned):
                return f"{line.sans[ply]} pins the {_name(pinned_type)} to the king"
        if _relies_on_pin(line, ply):
            pinned_types = [
                after.piece_type_at(a)
                for a in after.attackers(line.loser, move.to_square)
                if after.is_pinned(line.loser, a)
            ]
            return f"{line.sans[ply]} exploits the pinned {_name(pinned_types[0])}"
    return None


def _taken_where_it_stands(line: _Line, ply: int, square: chess.Square) -> bool:
    """Whether the winner later captures the loser piece on ``square`` without it moving, and
    keeps it: the loser doesn't take back on that square."""
    for later in range(ply + 1, len(line.moves)):
        move = line.moves[later]
        if later % 2 == 1:
            if move.from_square == square:
                return False
        elif move.to_square == square:
            return not _recaptured(line, later)
    return False


def _recaptured(line: _Line, ply: int) -> bool:
    """Whether the loser's reply to the winner move at ``ply`` captures on its square."""
    return ply + 1 < len(line.moves) and line.moves[ply + 1].to_square == line.moves[ply].to_square


def _wins_exchange(line: _Line, ply: int) -> bool:
    """Whether the winner's capture at ``ply`` keeps what it took: the loser cannot take the
    capturing piece back, or it took something worth more."""
    after = line.boards[ply + 1]
    square = line.moves[ply].to_square
    if not any(m.to_square == square for m in after.legal_moves):
        return True
    taken = line.captures(ply)
    return taken is not None and PIECE_VALUES[taken] > PIECE_VALUES[after.piece_type_at(square)]


def _skewer(line: _Line) -> str | None:
    """Skewer: a winner slider moves to attack the king, or a valuable piece, with a less
    valuable loser piece (worth at least a minor) behind it on the same line; the front piece
    steps aside and the slider takes the one behind and keeps it (it can't be taken back, or it
    was worth more than the slider), and the winner ends up ahead in material."""
    if _gain(line) <= 0:
        return None
    for ply in line.winner_plies():
        explanation = _skewer_at(line, ply)
        if explanation is not None:
            return explanation
    return None


def _skewer_at(line: _Line, ply: int) -> str | None:
    """The skewer the winner move at ``ply`` makes, if any (see ``_skewer``)."""
    if ply + 2 >= len(line.moves):
        return None
    move, after = line.moves[ply], line.boards[ply + 1]
    if after.piece_type_at(move.to_square) not in _SLIDERS:
        return None
    reply, take = line.moves[ply + 1], line.moves[ply + 2]
    if take.from_square != move.to_square or not _wins_exchange(line, ply + 2):
        return None
    for front in after.attacks(move.to_square):
        piece = after.piece_at(front)
        if piece is None or piece.color != line.loser or reply.from_square != front:
            continue
        back = _behind(after, move.to_square, front)
        behind = after.piece_at(back) if back is not None else None
        if behind is None or behind.color != line.loser or take.to_square != back:
            continue
        if PIECE_VALUES[behind.piece_type] < 3 or (
            piece.piece_type != chess.KING
            and PIECE_VALUES[piece.piece_type] <= PIECE_VALUES[behind.piece_type]
        ):
            continue
        return (
            f"{line.sans[ply]} skewers the {_name(piece.piece_type)} and the "
            f"{_name(behind.piece_type)}"
        )
    return None


def _lost_on(board: chess.Board, square: chess.Square, value: int, winner: chess.Color) -> bool:
    """Whether a loser piece worth ``value`` on ``square`` would be lost there: attacked and
    either undefended or attacked by something cheaper."""
    attackers = board.attackers(winner, square)
    if not attackers:
        return False
    if not board.attackers(not winner, square):
        return True
    return min(PIECE_VALUES[board.piece_type_at(a)] or 100 for a in attackers) < value


def _trapped(board: chess.Board, square: chess.Square, winner: chess.Color) -> bool:
    """Whether the loser piece on ``square`` (loser to move) is attacked, lost where it stands,
    and every move it has lands it somewhere it is lost too."""
    value = PIECE_VALUES[board.piece_type_at(square)]
    if not _lost_on(board, square, value, winner) or board.is_pinned(not winner, square):
        return False
    for move in board.generate_pseudo_legal_moves(chess.BB_SQUARES[square]):
        taken = board.piece_type_at(move.to_square)
        if taken is not None and PIECE_VALUES[taken] >= value:
            return False
        board.push(move)
        lost = _lost_on(board, move.to_square, value, winner)
        board.pop()
        if not lost:
            return False
    return True


def _trapped_piece(line: _Line) -> str | None:
    """Trapped piece: after a winner move a loser piece worth at least a minor is attacked and
    has no safe square (where it stands and wherever it can go, it is lost), and the winner
    takes it later in the line."""
    for ply in line.winner_plies():
        after = line.boards[ply + 1].copy(stack=False)
        if after.is_check():
            continue  # the check, not the trap, is what wins
        for square in chess.SquareSet(after.occupied_co[line.loser]):
            piece_type = after.piece_type_at(square)
            if PIECE_VALUES[piece_type] < 3 or not _trapped(after, square, line.winner):
                continue
            if _taken_later(line, ply, square):
                return f"{line.sans[ply]} wins the trapped {_name(piece_type)}"
    return None


def _taken_later(line: _Line, ply: int, square: chess.Square) -> bool:
    """Whether the loser piece on ``square`` after ``ply`` is captured by the winner later,
    following it as it moves."""
    for later in range(ply + 1, len(line.moves)):
        move = line.moves[later]
        if later % 2 == 1:
            if move.from_square == square:
                square = move.to_square
        elif move.to_square == square:
            return True
    return False


def _removing_defender(line: _Line) -> str | None:
    """Removing the defender: a winner move captures, without check, a loser piece that
    defended another loser piece worth at least a minor which the winner attacks; with its
    defender gone (the target is no longer defended), the winner takes that piece on its next
    move and comes out ahead in material. A capture with check is not it: the check forces the
    reply, which makes it an in-between move."""
    for ply in line.winner_plies():
        if ply + 2 >= len(line.moves):
            break
        before, move = line.boards[ply], line.moves[ply]
        defender = before.piece_type_at(move.to_square)
        if defender is None or defender == chess.KING:
            continue
        take = line.moves[ply + 2]
        target = take.to_square
        guarded = before.piece_at(target)
        if guarded is None or guarded.color != line.loser or target == move.to_square:
            continue
        if PIECE_VALUES[guarded.piece_type] < 3 or line.boards[ply + 2].piece_at(target) != guarded:
            continue
        if target not in before.attacks(move.to_square):
            continue  # it didn't defend the target
        if line.boards[ply + 1].is_check():
            continue  # a capture with check forces the reply: an in-between move
        if not before.is_attacked_by(line.winner, target):
            continue
        if line.boards[ply + 2].attackers(line.loser, target):
            continue  # still defended
        if _gain(line) <= 0:
            continue
        return f"{line.sans[ply]} removes the defender of the {_name(guarded.piece_type)}"
    return None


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


def _won(line: _Line) -> bool:
    """Whether the line mates or ends with the winner ahead in material."""
    return line.mate_in is not None or _gain(line) > 0


def _sacrifice(line: _Line, ply: int) -> bool:
    """Whether the winner piece moved at ``ply`` is worth more than what it took there: taking
    it back loses the winner material (an offer, not a trade)."""
    offered = line.boards[ply + 1].piece_type_at(line.moves[ply].to_square)
    taken = line.captures(ply)
    return PIECE_VALUES[offered] > (PIECE_VALUES[taken] if taken else 0)


def _x_ray_attack(line: _Line) -> str | None:
    """X-ray attack: a winner slider attacks a square through an enemy piece. The winner moves a
    piece to a square, a loser piece standing between that square and a winner slider behind
    it takes there, and the slider, now with a clear line, takes back on the same square; the
    line mates or ends ahead in material."""
    for ply in line.winner_plies():
        if ply + 2 >= len(line.moves):
            break
        square = line.moves[ply].to_square
        reply, take = line.moves[ply + 1], line.moves[ply + 2]
        if reply.to_square != square or take.to_square != square:
            continue
        slider = line.boards[ply + 2].piece_type_at(take.from_square)
        if slider not in _SLIDERS:
            continue
        if reply.from_square not in chess.SquareSet(chess.between(take.from_square, square)):
            continue
        if not _won(line):
            return None
        through = line.boards[ply + 1].piece_type_at(reply.from_square)
        return (
            f"{line.sans[ply]}: the {_name(slider)} x-rays {chess.square_name(square)} "
            f"through the {_name(through)}"
        )
    return None


def _attraction(line: _Line) -> str | None:
    """Attraction: a winner piece is offered on a square for more than it takes there (a
    sacrifice, not a trade), the loser's king takes it, and the winner's next move checks the
    king on that square (the sacrifice drew it in); the line mates or ends ahead in material.
    Lures of other pieces are not tagged (Lichess calls them attraction too rarely for the
    gate)."""
    for ply in line.winner_plies():
        if ply + 2 >= len(line.moves):
            break
        square = line.moves[ply].to_square
        reply = line.moves[ply + 1]
        if (
            reply.to_square != square
            or line.boards[ply + 1].piece_type_at(reply.from_square) != chess.KING
        ):
            continue
        if not _sacrifice(line, ply) or not line.boards[ply + 3].is_check():
            continue
        if not _won(line):
            return None
        return f"{line.sans[ply]} lures the king to {chess.square_name(square)}"
    return None


def _deflection(line: _Line) -> str | None:
    """Deflection: a loser piece is forced off its duty of guarding a square, and the winner
    uses that square at once. Forced means it takes a winner piece offered for more than it won
    (a sacrifice), or it is the king answering a check. Before its move it attacked the square;
    from where it went it no longer does; the winner's next move lands there, capturing (or,
    after a sacrifice, mating), and the piece there can't be taken back. After a king move the
    winner must capture. A mate where the taking piece now blocks its own king's flight square
    is not it (the sacrifice drew it in: a smothered mate). The line mates or ends ahead."""
    for ply in line.winner_plies():
        if ply + 2 >= len(line.moves):
            break
        move, reply, use = line.moves[ply], line.moves[ply + 1], line.moves[ply + 2]
        before = line.boards[ply + 1]  # the loser to move
        guard = before.piece_type_at(reply.from_square)
        sacrifice = reply.to_square == move.to_square
        if sacrifice:
            if not _sacrifice(line, ply):
                continue
        elif guard != chess.KING or not before.is_check():
            continue
        target = use.to_square
        if target in (reply.to_square, reply.from_square):
            continue
        if target not in before.attacks(reply.from_square):
            continue
        if target in line.boards[ply + 2].attacks(reply.to_square):
            continue  # it still guards the square from where it went
        after = line.boards[ply + 3]
        captured = line.captures(ply + 2)
        mates = after.is_checkmate()
        if captured is None and not (mates and sacrifice):
            continue
        if not mates and after.attackers(line.loser, target):
            continue
        if mates and sacrifice:
            king = after.king(line.loser)
            if king is not None and chess.square_distance(king, reply.to_square) <= 1:
                continue
        if not _won(line):
            return None
        what = f"the {_name(captured)}" if captured else chess.square_name(target)
        return f"{line.sans[ply]} deflects the {_name(guard)} from {what}"
    return None


def _clearance(line: _Line) -> str | None:
    """Clearance: the line's first move takes a winner piece (not a pawn) off a square so that
    another winner piece, a rook, bishop or queen, uses that square or the line through it on
    the very next winner move, to check (or mate) or to attack a loser piece it wins where it
    stands, not to capture. Not when the
    first move uncovers check (a discovered attack), when the king takes the cleared piece (an
    attraction), when the castling rook moves, or when the follower just comes after the first
    piece along the same line (a battery). The line mates or ends ahead in material."""
    if len(line.moves) < 3:
        return None
    before, move, after = line.boards[0], line.moves[0], line.boards[1]
    cleared = move.from_square
    if before.is_castling(move) or before.piece_type_at(cleared) == chess.PAWN:
        return None
    if any(sq != move.to_square for sq in after.checkers()):
        return None  # a discovered check
    reply, follow = line.moves[1], line.moves[2]
    if reply.to_square == move.to_square and after.piece_type_at(reply.from_square) == chess.KING:
        return None  # the king took the piece: attraction
    board = line.boards[2]
    follower = board.piece_type_at(follow.from_square)
    if follow.from_square == move.to_square or follower not in _SLIDERS:
        return None
    if board.piece_at(cleared) is not None and follow.to_square != cleared:
        return None  # the square was filled again
    path = chess.SquareSet(chess.between(follow.from_square, follow.to_square))
    if follow.to_square != cleared and cleared not in path:
        return None
    if line.captures(2) is not None:
        return None  # taking through the cleared line is a discovered attack
    if move.to_square in path or move.to_square == follow.to_square:
        return None
    if chess.ray(follow.from_square, follow.to_square) & chess.BB_SQUARES[move.to_square]:
        return None  # the follower moves along the first piece's line: a battery
    if not line.boards[3].is_check() and not _new_threat(line, 2):
        return None
    if not _won(line):
        return None
    return f"{line.sans[0]} clears {chess.square_name(cleared)} for the {_name(follower)}"


def _new_threat(line: _Line, ply: int) -> bool:
    """Whether the winner piece moved at ``ply`` attacks, from its new square, a loser piece it
    didn't attack before and that would be lost where it stands."""
    before, move, after = line.boards[ply], line.moves[ply], line.boards[ply + 1]
    old = before.attacks(move.from_square)
    for sq in after.attacks(move.to_square):
        piece = after.piece_at(sq)
        if piece is None or piece.color != line.loser or sq in old:
            continue
        if piece.piece_type == chess.KING or _lost_on(
            after, sq, PIECE_VALUES[piece.piece_type], line.winner
        ):
            return True
    return False


def _interference(line: _Line) -> str | None:
    """Interference: a piece comes between a loser slider and the loser piece it defends, cutting
    the defence, and the winner takes that piece on its next move and keeps it. The blocking
    piece is the winner's (it moved there) or the loser's (moved there in answer to a check).
    The slider itself stays where it was; the line mates or ends ahead in material."""
    for ply in line.winner_plies():
        if ply + 2 >= len(line.moves):
            break
        move, reply, take = line.moves[ply], line.moves[ply + 1], line.moves[ply + 2]
        start, before_take = line.boards[ply], line.boards[ply + 2]
        target = take.to_square
        piece = start.piece_at(target)
        if piece is None or piece.color != line.loser or before_take.piece_at(target) != piece:
            continue
        if line.boards[ply + 3].attackers(line.loser, target):
            continue  # it can be taken back
        for defender in start.attackers(line.loser, target):
            slider = start.piece_at(defender)
            if slider.piece_type not in _SLIDERS or before_take.piece_at(defender) != slider:
                continue
            if target in before_take.attacks(defender):
                continue
            between = chess.SquareSet(chess.between(defender, target))
            if move.to_square in between:
                blocker = None
            elif reply.to_square in between and line.boards[ply + 1].is_check():
                blocker = before_take.piece_type_at(reply.to_square)
            else:
                continue
            if not _won(line):
                return None
            if blocker is None:
                return (
                    f"{line.sans[ply]} cuts the {_name(slider.piece_type)} off from the "
                    f"{_name(piece.piece_type)}"
                )
            return (
                f"{line.sans[ply]} forces the {_name(blocker)} to block the "
                f"{_name(slider.piece_type)}'s defence of the {_name(piece.piece_type)}"
            )
    return None


def _intermezzo(line: _Line) -> str | None:
    """Intermezzo (in-between move): the loser has just captured, and the winner could take
    back at once but first plays a check or a capture elsewhere; after the reply, the piece that
    could have taken back does so on the next move (the capturer still standing there), and
    the line mates or ends ahead in material. Needs the loser's previous move."""
    if line.previous is None or len(line.moves) < 3:
        return None
    prev_board, prev_move = line.previous
    square = prev_move.to_square
    if not prev_board.is_capture(prev_move):
        return None
    start, first, after = line.boards[0], line.moves[0], line.boards[1]
    if first.to_square == square:
        return None  # took back at once
    if not (after.is_check() or line.captures(0) is not None):
        return None
    take = line.moves[2]
    if take.to_square != square or line.boards[2].piece_at(square) != start.piece_at(square):
        return None
    if take.from_square not in start.attackers(line.winner, square):
        return None  # not the recapture that was there before the in-between move
    if not _won(line):
        return None
    return f"{line.sans[0]} comes first; {line.sans[2]} takes back after"


def _threatened(board: chess.Board, winner: chess.Color) -> set[chess.Square]:
    """Squares of the loser pieces (the king included) that ``winner`` attacks."""
    return {
        sq
        for sq in chess.SquareSet(board.occupied_co[not winner])
        if board.is_attacked_by(winner, sq)
    }


def _lost_pieces(board: chess.Board, winner: chess.Color) -> set[chess.Square]:
    """Squares of the loser pieces (not the king) that ``winner`` would win where they stand."""
    return {
        sq
        for sq in chess.SquareSet(board.occupied_co[not winner])
        if board.piece_type_at(sq) != chess.KING
        and _lost_on(board, sq, PIECE_VALUES[board.piece_type_at(sq)], winner)
    }


def _threatens_mate(board: chess.Board) -> bool:
    """Whether the side that just moved could mate in one if it moved again."""
    passed = board.copy(stack=False)
    passed.push(chess.Move.null())
    for move in list(passed.legal_moves):
        passed.push(move)
        mate = passed.is_checkmate()
        passed.pop()
        if mate:
            return True
    return False


def _quiet_move(line: _Line) -> str | None:
    """Quiet move: the line's first move neither checks, captures nor promotes, and threatens
    nothing at once (it attacks no new loser piece, leaves none newly lost, threatens no mate in
    one, and isn't the king or a pawn reaching the sixth rank), yet prepares a win the loser
    can't stop: a line of at least five plies that mates or ends ahead in material.
    Disabled: below the precision gate (see ``DISABLED_THEMES``)."""
    if len(line.moves) < 5:
        return None
    before, move, after = line.boards[0], line.moves[0], line.boards[1]
    if before.is_capture(move) or after.is_check() or move.promotion:
        return None
    if before.is_castling(move):
        return None
    moved = before.piece_type_at(move.from_square)
    rank = chess.square_rank(move.to_square)
    if moved == chess.KING or (
        moved == chess.PAWN and (rank if line.winner == chess.WHITE else 7 - rank) >= 5
    ):
        return None
    if _threatened(after, line.winner) - _threatened(before, line.winner):
        return None
    if _lost_pieces(after, line.winner) - _lost_pieces(before, line.winner):
        return None
    if _threatens_mate(after) or not _won(line):
        return None
    return f"{line.sans[0]} is a quiet move that prepares the win"


# theme -> rule. hanging_piece is not here: it is the fallback (see ``tag``).
_RULES: dict[str, Callable[[_Line], str | None]] = {
    "back_rank_mate": _back_rank_mate,
    "mate": _mate,
    "double_check": _double_check,
    "discovered_attack": _discovered_attack,
    "fork": _fork,
    "skewer": _skewer,
    "pin": _pin,
    "removing_defender": _removing_defender,
    "trapped_piece": _trapped_piece,
    "promotion": _promotion,
    "deflection": _deflection,
    "attraction": _attraction,
    "clearance": _clearance,
    "interference": _interference,
    "intermezzo": _intermezzo,
    "x_ray_attack": _x_ray_attack,
    "quiet_move": _quiet_move,
}


def tag(board: chess.Board, line: list[chess.Move], winner: chess.Color) -> list[ThemeHit]:
    """Every theme the line shows, in ``THEMES`` order; the first one explains the tactic.

    ``board`` is the position before ``line[0]``, the winner's first move; the loser's replies
    alternate with the winner's moves. Disabled themes are never returned. When ``board`` has
    the loser's previous move on its move stack, ``intermezzo`` can use it.
    """
    previous = None
    if board.move_stack:
        prev_board = board.copy()
        prev_move = prev_board.pop()
        previous = (prev_board, prev_move)
    ln = _Line(board, line, winner, previous)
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
