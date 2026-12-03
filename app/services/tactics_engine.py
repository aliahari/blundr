"""Tactics: the engine's deeper check of a candidate (specs/features/03-tactics/design.md, D3).

``check_candidate()`` takes one ``Candidate`` from ``tactics_service.find_candidates()`` and
asks Stockfish (depth ``TACTICS_DEPTH``) whether there is a tactic behind it:

- **Tactic line.** From the position the user faced with the best move (missed / found), or
  from the position after the played move (allowed, the opponent to move), the line follows the
  engine's principal variation until the material settles with the winner ahead (see
  ``_settled``), at most ``TACTICS_MAX_PLIES`` plies, or the game ends. A line may end on a
  loser ply (auto-played in the UI); everything below reads the whole line.
- **Is it a tactic?** The winner's material (P1 N3 B3 R5 Q9) at the end of the line minus at
  the start is ≥ 2, or the line ends with the loser mated; never when it ends in stalemate.
- **Accepted moves per winner step** (R3.3): of the ``multipv=3`` moves at that step, those
  within ``TACTICS_ACCEPT_CP`` of the best (from the mover's side), or still mating when the
  best mates. All 3 qualify → re-run with ``multipv=5``; all 5 qualify → the step isn't forcing
  and the line is cut before it (never when the best move mates).
- **Avoid moves** (allowed only): ``multipv=5`` at the position the user faced, moves within
  ``TACTICS_ACCEPT_CP`` of the best, never the move the user played.
- A ``found`` candidate gives a finding only when the search accepts the move the user played.
  With no tactic either way, a gap ≥ ``TACTICS_NO_THEME_GAP_CP`` gives one ``allowed`` finding
  with no theme whose line is the opponent's best reply alone.

Cost per candidate: each winner step is one ``multipv=3`` search (two when it re-runs at 5), a
loser ply needs a ``multipv=1`` search only when the principal variation runs out, and an
``allowed`` finding adds one ``multipv=5`` search for the avoid moves. A gap candidate checks
both directions, so typically 3–8 depth-18 searches; at most about 2 × 6 × 2 + 1 = 25.

Themes come from ``tactic_themes.tag()``, given a board that keeps the game's move stack so the
intermezzo rule can see the loser's previous move.
"""

from dataclasses import dataclass
from typing import Literal

import chess
import chess.engine

from app.config import settings
from app.services.tactic_themes import PIECE_VALUES, material_balance, tag
from app.services.tactics_service import MATE_CP, Candidate

# Material (pawns) the winner must net over the line. Every candidate already costs or wins
# >= TACTICS_GAP_CP by the engine's eval, so the material only has to show the gain is concrete:
# a pawn fork answered by taking the pawn nets a piece for two pawns (+1) and is a tactic.
TACTIC_MIN_GAIN = 1


@dataclass
class LinePly:
    uci: str
    san: str
    accepted: list[str] | None  # moves accepted on the winner's plies; None on the loser's


@dataclass
class TacticFinding:
    outcome: Literal["missed", "allowed", "found"]
    winner: Literal["user", "opponent"]
    start_fen: str  # missed/found: the position the user faced; allowed: after the played move
    plies: list[LinePly]
    themes: list[str]
    explanation: str
    avoid_moves: list[str] | None  # allowed only: good moves the user could have played


@dataclass
class _Line:
    start: chess.Board  # with the game's move stack
    moves: list[chess.Move]
    accepted: list[list[str] | None]
    winner: chess.Color

    @property
    def final(self) -> chess.Board:
        board = self.start.copy()
        for move in self.moves:
            board.push(move)
        return board

    def gain(self) -> int:
        return material_balance(self.final, self.winner) - material_balance(self.start, self.winner)

    def mate_in(self) -> int | None:
        """Winner moves to mate, when the line ends with the loser checkmated."""
        final = self.final
        if self.moves and final.is_checkmate() and final.turn != self.winner:
            return (len(self.moves) + 1) // 2
        return None

    def is_tactic(self) -> bool:
        """Mates, or nets the winner >= TACTIC_MIN_GAIN; never a line ending in stalemate."""
        if not self.moves or self.final.is_stalemate():
            return False
        return self.mate_in() is not None or self.gain() >= TACTIC_MIN_GAIN

    def plies(self) -> list[LinePly]:
        board = self.start.copy()
        out = []
        for move, accepted in zip(self.moves, self.accepted, strict=True):
            out.append(LinePly(move.uci(), board.san(move), accepted))
            board.push(move)
        return out


def _limit() -> chess.engine.Limit:
    return chess.engine.Limit(depth=settings.TACTICS_DEPTH)


async def _analyse(engine, board: chess.Board, multipv: int) -> list[dict]:
    infos = await engine.analyse(board, _limit(), multipv=multipv)
    if isinstance(infos, dict):
        infos = [infos]
    return [i for i in infos if i.get("pv") and "score" in i]


def _qualifying(infos: list[dict], mover: chess.Color) -> list[str]:
    """The moves as good as the best: within TACTICS_ACCEPT_CP of it, or still mating when the
    best mates (scores from the mover's side), in the engine's order."""
    if not infos:
        return []
    best = infos[0]["score"].pov(mover)
    if best.is_mate() and best.mate() > 0:
        keep = [i for i in infos if (s := i["score"].pov(mover)).is_mate() and s.mate() > 0]
    else:
        best_cp = best.score(mate_score=MATE_CP)
        keep = [
            i
            for i in infos
            if best_cp - i["score"].pov(mover).score(mate_score=MATE_CP)
            <= settings.TACTICS_ACCEPT_CP
        ]
    return [i["pv"][0].uci() for i in keep]


def _mates(infos: list[dict], mover: chess.Color) -> bool:
    return bool(infos) and (s := infos[0]["score"].pov(mover)).is_mate() and s.mate() > 0


async def _step(engine, board: chess.Board) -> tuple[list[dict], list[str] | None]:
    """The searches at one winner step: its infos and the accepted moves, or None when the step
    isn't forcing (5 of 5 moves qualify). A step whose best move mates is never cut: every move
    the searches show still mating is accepted."""
    mover = board.turn
    infos = await _analyse(engine, board, 3)
    accepted = _qualifying(infos, mover)
    if len(infos) == 3 and len(accepted) == 3:
        infos = await _analyse(engine, board, 5)
        accepted = _qualifying(infos, mover)
        if len(infos) == 5 and len(accepted) == 5 and not _mates(infos, mover):
            return infos, None
    return infos, accepted


def _en_prise(board: chess.Board) -> bool:
    """Whether a piece of either side (pawns and kings aside) is attacked by a cheaper enemy
    piece, or attacked and undefended."""
    for square, piece in board.piece_map().items():
        if piece.piece_type in (chess.PAWN, chess.KING):
            continue
        attackers = board.attackers(not piece.color, square)
        if not attackers:
            continue
        if not board.attackers(piece.color, square):
            return True
        value = PIECE_VALUES[piece.piece_type]
        if any(PIECE_VALUES[board.piece_type_at(a)] < value for a in attackers):
            return True
    return False


def _settled(
    before: chess.Board,
    move: chess.Move,
    after: chess.Board,
    start_balance: int,
    winner: chess.Color,
) -> bool:
    """The material has settled after ``move``: it was no capture, check or promotion, no piece
    is en prise, and the winner is ahead of where the line started. While the winner's gain is
    still <= 0 (a quiet setup move, a pin, a threat, a sacrifice not yet paid back) the line goes
    on; the non-forcing cut, the game's end and TACTICS_MAX_PLIES bound it."""
    if before.is_capture(move) or move.promotion or after.is_check():
        return False
    if _en_prise(after):
        return False
    return material_balance(after, winner) > start_balance


async def _build_line(
    engine, start: chess.Board, winner: chess.Color, first: str | None
) -> tuple[_Line, list[dict]]:
    """Follow the engine's line from ``start`` (the winner to move). ``first``, when given, is
    the winner's first move: it is used when the step accepts it; if the deeper search rates it
    worse than TACTICS_ACCEPT_CP below its best move, the line follows the search's best move
    instead (callers that need ``first`` check ``line.moves[0]``). The line may end on a loser
    ply (the UI auto-plays those); gain, mate and themes are read from the whole line. Returns
    the line and the first step's infos."""
    board = start.copy()
    start_balance = material_balance(start, winner)
    moves: list[chess.Move] = []
    accepted: list[list[str] | None] = []
    pv: list[chess.Move] = []  # the rest of the current principal variation
    first_infos: list[dict] = []

    while len(moves) < settings.TACTICS_MAX_PLIES and not board.is_game_over():
        if board.turn == winner:
            infos, ok = await _step(engine, board)
            if not moves:
                first_infos = infos
            if ok is None or not infos:
                break  # not forcing: cut the line before this step
            chosen = infos[0]
            if not moves and first is not None and first in ok:
                chosen = next(i for i in infos if i["pv"][0].uci() == first)
            pv = list(chosen["pv"])
            move = pv.pop(0)
            accepted.append(ok)
        else:
            if not pv:
                infos = await _analyse(engine, board, 1)
                if not infos:
                    break
                pv = list(infos[0]["pv"])
            move = pv.pop(0)
            accepted.append(None)
        before = board.copy(stack=False)
        board.push(move)
        moves.append(move)
        if _settled(before, move, board, start_balance, winner):
            break

    return _Line(start.copy(), moves, accepted, winner), first_infos


def _gap(best: int, played: int) -> int:
    if abs(best) == MATE_CP and best == played:
        return 0
    return best - played


def _material_phrase(gain: int) -> str:
    return {1: "a pawn", 2: "two pawns", 3: "a piece", 5: "a rook", 9: "a queen"}.get(
        gain, f"material worth {gain} pawns")


def _fallback(line: _Line, outcome: str, gap: int) -> str:
    """D4's explanation when no theme fired: "Best was Nf7, winning a rook" / "…mating in 3";
    for an allowed tactic, what the opponent's reply wins."""
    san = line.plies()[0].san.rstrip("+#")
    mate = line.mate_in()
    gain = line.gain()
    if mate is not None:
        what = "mating in 1" if mate == 1 else f"mating in {mate}"
    elif gain >= TACTIC_MIN_GAIN:
        what = f"winning {_material_phrase(gain)}"
    else:
        what = None
    if outcome == "allowed":
        if what is not None:
            return f"Your move allowed {san}, {what}"
        if gap >= MATE_CP:
            return f"Your move allowed {san}, with a winning attack"
        return f"Your move allowed {san}, costing about {gap / 100:.1f} pawns"
    return f"Best was {san}, {what}" if what else f"Best was {san}"


def _finding(
    line: _Line, outcome: str, user_color: chess.Color, gap: int, avoid: list[str] | None
) -> TacticFinding:
    hits = tag(line.start, line.moves, line.winner) if line.is_tactic() else []
    return TacticFinding(
        outcome=outcome,
        winner="user" if line.winner == user_color else "opponent",
        start_fen=line.start.fen(),
        plies=line.plies(),
        themes=[h.theme for h in hits],
        explanation=hits[0].explanation if hits else _fallback(line, outcome, gap),
        avoid_moves=avoid,
    )


async def _avoid_moves(engine, board_before: chess.Board, played_uci: str) -> list[str]:
    infos = await _analyse(engine, board_before, 5)
    return [m for m in _qualifying(infos, board_before.turn) if m != played_uci]


async def check_candidate(
    engine,
    board_before: chess.Board,
    played_uci: str,
    best_uci: str,
    cand: Candidate,
    user_color: chess.Color,
) -> list[TacticFinding]:
    """The tactic findings behind one candidate (D3).

    ``board_before`` is the position the user faced, with the game's move stack. A ``found``
    candidate checks the played move's line (the user's tactic). A ``gap`` candidate checks both
    directions: the best move's line (``missed``, the user's tactic) and the opponent's best line
    after the played move (``allowed``). With no tactic either way, a gap of at least
    TACTICS_NO_THEME_GAP_CP still gives one ``allowed`` finding with no theme.
    """
    findings: list[TacticFinding] = []
    gap = _gap(cand.eval_best_cp, cand.eval_played_cp)

    if cand.kind == "found":
        line, _ = await _build_line(engine, board_before, user_color, played_uci)
        if line.moves and line.moves[0].uci() == played_uci and line.is_tactic():
            findings.append(_finding(line, "found", user_color, gap, None))
        return findings

    missed, _ = await _build_line(engine, board_before, user_color, best_uci)
    if missed.is_tactic():
        findings.append(_finding(missed, "missed", user_color, gap, None))

    after = board_before.copy()
    after.push(chess.Move.from_uci(played_uci))
    if after.is_game_over():
        return findings
    allowed, first_infos = await _build_line(engine, after, not user_color, None)
    if allowed.is_tactic():
        avoid = await _avoid_moves(engine, board_before, played_uci)
        findings.append(_finding(allowed, "allowed", user_color, gap, avoid))
    elif not findings and gap >= settings.TACTICS_NO_THEME_GAP_CP and first_infos:
        # A positional drop is trained as "spot the one good move": the opponent's best reply
        # alone, with the moves as good as it.
        best = first_infos[0]["pv"][0]
        allowed = _Line(
            after.copy(), [best], [_qualifying(first_infos, after.turn)], not user_color
        )
        if allowed.moves:
            avoid = await _avoid_moves(engine, board_before, played_uci)
            findings.append(_finding(allowed, "allowed", user_color, gap, avoid))
    return findings
