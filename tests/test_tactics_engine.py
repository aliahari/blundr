"""Engine deep check of tactic candidates (design.md D3), against real Stockfish.

Positions are small hand-built ones whose engine lines were checked at TACTICS_DEPTH; the
candidates' evals are the engine's own (depth 18, clamped), except where a test needs a
specific gap.
"""

import asyncio

import chess
import chess.engine
import pytest

from app.config import settings
from app.services import tactics_engine
from app.services.tactics_engine import check_candidate
from app.services.tactics_service import Candidate

pytestmark = pytest.mark.skipif(
    __import__("shutil").which(settings.STOCKFISH_PATH) is None, reason="Stockfish not on PATH"
)


def _run(board: chess.Board, played: str, best: str, cand: Candidate):
    async def go():
        _, engine = await chess.engine.popen_uci(settings.STOCKFISH_PATH)
        try:
            await engine.configure({"Threads": 1, "Hash": 64})  # one thread: deterministic
            return await check_candidate(engine, board, played, best, cand, board.turn)
        finally:
            await engine.quit()

    return asyncio.run(go())


# White to move: Nc7+ forks the king and the a8 rook. The board carries Black's last move
# (...Kd8-e8) on its move stack, as a replayed game would.
FORK_BEFORE = "r2k4/pp3ppp/8/1N6/8/8/PPP2PPP/4K3 b - - 0 1"


def _fork_board() -> chess.Board:
    board = chess.Board(FORK_BEFORE)
    board.push_uci("d8e8")
    return board


def test_missed_fork_at_plus_three(monkeypatch):
    seen_stacks = []
    real_tag = tactics_engine.tag

    def spy(board, line, winner):
        seen_stacks.append([m.uci() for m in board.move_stack])
        return real_tag(board, line, winner)

    monkeypatch.setattr(tactics_engine, "tag", spy)
    board = _fork_board()
    findings = _run(board, "h2h3", "b5c7", Candidate(1, "gap", 387, -306))

    assert len(findings) == 1
    f = findings[0]
    assert (f.outcome, f.winner) == ("missed", "user")
    assert "fork" in f.themes
    assert f.explanation == "Nc7 forks the king and the rook"
    assert f.start_fen == board.fen()
    assert f.plies[0].uci == "b5c7"
    assert f.plies[0].accepted == ["b5c7"]
    assert f.plies[1].accepted is None  # the loser's reply is auto-played
    assert f.plies[2].uci == "c7a8"  # the winner's capture, then the loser's (auto-played) reply
    assert len(f.plies) == 4 and f.plies[3].accepted is None
    assert f.avoid_moves is None
    assert seen_stacks == [["d8e8"]]  # tag() saw the game's previous move


def test_allowed_hanging_knight():
    # Nd5?? puts the knight where the c6 bishop takes it for free.
    board = chess.Board("4k3/pp3ppp/2b5/8/8/2N5/PPP2PPP/4K3 w - - 0 1")
    findings = _run(board, "c3d5", "g2g3", Candidate(1, "gap", 182, -383))

    assert len(findings) == 1
    f = findings[0]
    assert (f.outcome, f.winner) == ("allowed", "opponent")
    assert f.themes == ["hanging_piece"]
    assert f.start_fen == "4k3/pp3ppp/2b5/3N4/8/8/PPP2PPP/4K3 b - - 1 1"
    assert f.plies[0].uci == "c6d5"
    assert len(f.plies) == 2 and f.plies[1].accepted is None  # the user's reply stays in the line
    assert f.explanation == "Bxd5 takes the undefended knight"
    assert "g2g3" in f.avoid_moves  # the engine's best
    assert "c3d5" not in f.avoid_moves


def test_two_winning_moves_both_accepted():
    # The d5 queen hangs to the knight and to the pawn; either capture wins it.
    board = chess.Board("4k3/ppp2ppp/8/3q4/4P3/2N5/PPP2PPP/4K3 w - - 0 1")
    findings = _run(board, "h2h3", "e4d5", Candidate(1, "gap", 500, -716))

    assert len(findings) == 1
    f = findings[0]
    assert f.outcome == "missed"
    assert set(f.plies[0].accepted) == {"e4d5", "c3d5"}
    assert f.plies[0].uci == "e4d5"  # the line follows the game analysis's best move
    # A pawn taking a free piece isn't "hanging_piece": no theme, D4's fallback wording.
    assert f.themes == []
    assert f.explanation == "Best was exd5, winning a queen"


# K+P v K: only Kd3 wins; Kf2 lets Black take the opposition. No material changes hands
# within the line either way.
KP = "8/8/8/3k4/8/8/3PK3/8 w - - 0 1"


def test_positional_drop_no_theme():
    board = chess.Board(KP)
    findings = _run(board, "e2f2", "e2d3", Candidate(1, "gap", 497, 31))

    assert len(findings) == 1
    f = findings[0]
    assert (f.outcome, f.winner) == ("allowed", "opponent")
    assert f.themes == []
    assert f.start_fen == "8/8/8/3k4/8/8/3P1K2/8 b - - 1 1"
    assert len(f.plies) == 1 and f.plies[0].accepted  # the opponent's best reply alone
    assert f.explanation.startswith(f"Your move allowed {f.plies[0].san}, costing about 4.7")
    assert f.avoid_moves == ["e2d3"]

    # The same position with a gap below TACTICS_NO_THEME_GAP_CP: dropped.
    assert _run(board, "e2f2", "e2d3", Candidate(1, "gap", 281, 31)) == []


def test_line_ending_in_mate():
    # Re8+ Rxe8 Rxe8#: a back-rank mate in 2.
    board = chess.Board("1r4k1/5ppp/8/8/8/8/4RPPP/4R1K1 w - - 0 1")
    findings = _run(board, "h2h3", "e2e8", Candidate(1, "gap", 10000, 565))

    assert len(findings) == 1
    f = findings[0]
    assert f.outcome == "missed"
    assert [p.uci for p in f.plies] == ["e2e8", "b8e8", "e1e8"]
    final = chess.Board(f.start_fen)
    for p in f.plies:
        final.push_uci(p.uci)
    assert final.is_checkmate()
    assert {"mate", "back_rank_mate"} & set(f.themes)
    assert f.plies[0].accepted == ["e2e8"]


def test_found_tactic_counted():
    # The user played the fork: one "found" finding, no allowed check.
    board = _fork_board()
    findings = _run(board, "b5c7", "b5c7", Candidate(1, "found", 387, 380))

    assert [(f.outcome, f.winner) for f in findings] == [("found", "user")]
    assert "fork" in findings[0].themes


def test_en_prise_and_settled():
    # The knight on d5 is attacked by the bishop and undefended.
    board = chess.Board("4k3/pp3ppp/2b5/3N4/8/8/PPP2PPP/4K3 b - - 1 1")
    assert tactics_engine._en_prise(board)
    quiet = chess.Board("4k3/pp3ppp/8/8/8/8/PPP2PPP/4K3 w - - 0 1")
    assert not tactics_engine._en_prise(quiet)


def test_many_mating_moves_not_cut():
    # Five moves mate (three in one); a mating step is never cut as non-forcing.
    board = chess.Board("7k/8/6K1/8/8/8/8/QQ6 w - - 0 1")
    findings = _run(board, "g6f6", "a1g7", Candidate(1, "gap", 10000, 0))

    missed = [f for f in findings if f.outcome == "missed"]
    assert len(missed) == 1
    f = missed[0]
    assert len(f.plies[0].accepted) == 5
    assert f.plies[0].uci in f.plies[0].accepted
    final = chess.Board(f.start_fen)
    for p in f.plies:
        final.push_uci(p.uci)
    assert final.is_checkmate()


def test_line_with_promotion():
    board = chess.Board("8/4P3/8/8/8/8/k7/4K3 w - - 0 1")
    findings = _run(board, "e1f1", "e7e8q", Candidate(1, "gap", 10000, 9000))

    missed = [f for f in findings if f.outcome == "missed"]
    assert len(missed) == 1
    f = missed[0]
    assert (f.plies[0].uci, f.plies[0].san) == ("e7e8q", "e8=Q")
    replay = chess.Board(f.start_fen)
    for p in f.plies:
        assert replay.san(chess.Move.from_uci(p.uci)) == p.san
        replay.push_uci(p.uci)
    assert len(replay.pieces(chess.QUEEN, chess.WHITE)) == 1


# --- stub engines: lines the real engine would not produce ---


def _info(move: chess.Move, cp: int, board: chess.Board, pv_rest=()) -> dict:
    return {"pv": [move, *pv_rest], "score": chess.engine.PovScore(chess.engine.Cp(cp), board.turn)}


class _StubEngine:
    """Scripted ``best`` lines by FEN prefix; every other position: all legal moves equal."""

    def __init__(self, scripted: dict[str, tuple[list[str], int]]):
        self.scripted = scripted

    async def analyse(self, board, limit, multipv=1):
        legal = list(board.legal_moves)
        for prefix, (pv, cp) in self.scripted.items():
            if board.fen().startswith(prefix):
                moves = [chess.Move.from_uci(u) for u in pv]
                rest = [m for m in legal if m != moves[0]][: multipv - 1]
                return [_info(moves[0], cp, board, moves[1:])] + [
                    _info(m, cp - 400, board) for m in rest
                ]
        return [_info(m, 0, board) for m in legal[:multipv]]


def _run_stub(engine, board, played, best, cand):
    return asyncio.run(check_candidate(engine, board, played, best, cand, board.turn))


def test_even_exchange_then_quiet_is_no_tactic():
    # Bxc6 dxc6 is an even trade; the next white step isn't forcing (5 of 5 equal), so the
    # line is cut after Black's recapture, which stays in the line: no material won.
    board = chess.Board("r1bqkbnr/pppp1ppp/2n5/1B2p3/4P3/5N2/PPPP1PPP/RNBQK2R w KQkq - 4 4")
    engine = _StubEngine({"r1bqkbnr/pppp1ppp/2n5/1B2p3": (["b5c6", "d7c6"], 50)})
    assert _run_stub(engine, board, "h2h3", "b5c6", Candidate(1, "gap", 250, 0)) == []


def test_line_ending_in_stalemate_is_no_tactic():
    # Rxb7 wins the rook but leaves Black stalemated.
    board = chess.Board("k7/1r6/2K5/8/8/8/8/1R6 w - - 0 1")
    engine = _StubEngine({"k7/1r6/2K5/8/8/8/8/1R6 w": (["b1b7"], 500)})
    line, _ = asyncio.run(tactics_engine._build_line(engine, board, chess.WHITE, "b1b7"))
    assert [m.uci() for m in line.moves] == ["b1b7"]
    assert line.final.is_stalemate() and line.gain() == 5
    assert not line.is_tactic()
    assert _run_stub(engine, board, "b1b2", "b1b7", Candidate(1, "gap", 250, 0)) == []


def test_found_needs_the_played_move_accepted():
    # The search prefers Nc7+ by 400 cp: a "found" candidate for Nd6+ reports nothing rather
    # than a move the user didn't play.
    board = _fork_board()
    engine = _StubEngine(
        {
            "r3k3/pp3ppp/8/1N6": (["b5c7", "e8d8", "c7a8"], 500),
            "r2k4/ppN2ppp": (["c7a8"], 500),
        }
    )
    assert _run_stub(engine, board, "b5d6", "b5d6", Candidate(1, "found", 300, 290)) == []
    found = _run_stub(engine, board, "b5c7", "b5c7", Candidate(1, "found", 300, 290))
    assert [f.outcome for f in found] == ["found"]


def test_pawn_fork_winning_a_piece_for_two_pawns():
    # b4 forks queen and bishop; the best defence Bxb4 cxb4 Qxb4 nets White only +1 in
    # material, but the engine rates it about +4: a missed fork, not "no clear theme".
    board = chess.Board("rn3rk1/pp3ppp/2p1p3/q1b5/4P1b1/2P1BN2/PP2BPPP/R2Q1RK1 w - - 0 12")
    findings = _run(board, "f3d4", "b2b4", Candidate(23, "gap", 431, 50))

    missed = [f for f in findings if f.outcome == "missed"]
    assert len(missed) == 1
    f = missed[0]
    assert f.themes[0] == "fork"
    assert f.explanation == "b4 forks the queen and the bishop"
    assert f.plies[0].uci == "b2b4"
