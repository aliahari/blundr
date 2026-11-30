"""Theme rules (specs/features/03-tactics/design.md D4, requirements R2).

Hand-built positions check each rule and its explanation; the precision gate runs every rule on
the committed Lichess puzzle sample and asserts ≥ 0.90 precision against Lichess's own labels.
"""

import csv
from functools import lru_cache
from pathlib import Path

import chess
import pytest

from app.services.tactic_themes import (
    DISABLED_THEMES,
    THEMES,
    ThemeHit,
    material_balance,
    tag,
)

SAMPLE = Path(__file__).parent / "fixtures" / "lichess_puzzles_sample.csv"
PRECISION_BAR = 0.90

# Lichess theme name -> our theme key. Only the themes we tag; the rest are ignored.
LICHESS_TO_KEY = {
    "hangingPiece": "hanging_piece",
    "fork": "fork",
    "pin": "pin",
    "skewer": "skewer",
    "discoveredAttack": "discovered_attack",
    "discoveredCheck": "discovered_attack",  # R2.1: discovered attack incl. discovered check
    "doubleCheck": "double_check",
    "backRankMate": "back_rank_mate",
    "mateIn1": "mate",
    "mateIn2": "mate",
    "mateIn3": "mate",
    "mateIn4": "mate",
    "mateIn5": "mate",
    "promotion": "promotion",
    "trappedPiece": "trapped_piece",
    "capturingDefender": "removing_defender",
    "deflection": "deflection",
    "attraction": "attraction",
    "clearance": "clearance",
    "interference": "interference",
    "intermezzo": "intermezzo",
    "xRayAttack": "x_ray_attack",
    "quietMove": "quiet_move",
}

# The themes with a rule (Task 5b adds the seven motifs).
IMPLEMENTED = (
    "hanging_piece",
    "fork",
    "mate",
    "back_rank_mate",
    "promotion",
    "pin",
    "skewer",
    "discovered_attack",
    "double_check",
    "trapped_piece",
    "removing_defender",
)


def _themes(fen: str, ucis: list[str], winner: chess.Color = chess.WHITE) -> list[ThemeHit]:
    return tag(chess.Board(fen), [chess.Move.from_uci(u) for u in ucis], winner)


# --- hand-built positions -------------------------------------------------------------------


def test_theme_keys():
    assert set(THEMES) == set(LICHESS_TO_KEY.values())
    assert len(THEMES) == 18
    assert DISABLED_THEMES <= set(THEMES)


def test_material_balance():
    assert material_balance(chess.Board(), chess.WHITE) == 0
    board = chess.Board("4k3/8/8/3n4/8/8/8/3QK3 w - - 0 1")
    assert material_balance(board, chess.WHITE) == 6
    assert material_balance(board, chess.BLACK) == -6


def test_fork_explanation():
    hits = _themes("3q3k/6pp/8/6N1/8/8/6PP/6K1 w - - 0 1", ["g5f7", "h8g8", "f7d8"])
    assert hits[0] == ThemeHit("fork", "Nf7 forks the king and the queen")


def test_fork_of_two_like_pieces_explanation():
    # Nd5 hits both rooks; the c7 one is taken.
    hits = _themes("4k3/2r1r3/8/8/8/2N5/8/K7 w - - 0 1", ["c3d5", "e7e6", "d5c7"])
    assert hits[0] == ThemeHit("fork", "Nd5 forks both rooks")


def test_back_rank_mate_in_two_explanation():
    hits = _themes("3r2k1/5ppp/8/8/8/8/4RPPP/4R1K1 w - - 0 1", ["e2e8", "d8e8", "e1e8"])
    assert hits[0] == ThemeHit("back_rank_mate", "Re8 forces a back-rank mate in 2")


def test_fork_that_relies_on_a_pin_is_not_a_fork():
    # Ne5+ hits king and rook, but e5 is safe only because Rf2 pins the f6 bishop.
    hits = _themes("8/5k2/5b2/8/2N3r1/1K6/5R2/8 w - - 0 1", ["c4e5", "f7e7", "e5g4"])
    assert "fork" not in [h.theme for h in hits]


def test_fork_that_cuts_a_defence_is_not_a_fork():
    # Rc5 lands between the queen and the bishop it defended: interference.
    hits = _themes("6k1/2q5/8/1R6/1P6/2b5/8/6K1 w - - 0 1", ["b5c5", "c7d6", "c5c3"])
    assert "fork" not in [h.theme for h in hits]


def test_back_rank_mate_through_a_pin_is_not_back_rank():
    # Re8 mates only because Bd5 pins the f7 rook, which would otherwise block on f8.
    hits = _themes("6k1/5rpp/8/3B4/8/8/5PPP/4R1K1 w - - 0 1", ["e1e8"])
    assert [h.theme for h in hits] == ["mate"]


def test_hanging_piece_explanation():
    hits = _themes("4k3/8/8/3n4/8/8/8/3QK3 w - - 0 1", ["d1d5"])
    assert hits == [ThemeHit("hanging_piece", "Qxd5 takes the undefended knight")]


def test_hanging_piece_excludes_fork():
    # Nxd6+ takes a loose bishop and forks the king and the rook.
    hits = _themes("4k3/1r6/3b4/8/2N5/8/8/4K3 w - - 0 1", ["c4d6", "e8d7", "d6b7"])
    assert [h.theme for h in hits] == ["fork"]


def test_no_hanging_piece_when_a_pawn_recaptures():
    # Qxd5 takes a knight the e6 pawn defends: not hanging.
    hits = _themes("4k3/8/4p3/3n4/8/8/8/3QK3 w - - 0 1", ["d1d5"])
    assert hits == []


def test_mate_explanation():
    hits = _themes("8/8/8/8/8/6Q1/5K2/7k w - - 0 1", ["g3g2"])
    assert hits == [ThemeHit("mate", "Qg2 mates")]


def test_mate_in_two_explanation():
    # Qf1+ Kh2 Qg2#: two winner moves, off the back rank.
    hits = _themes("8/8/8/8/8/5K2/4Q3/7k w - - 0 1", ["e2f1", "h1h2", "f1g2"])
    assert hits[0] == ThemeHit("mate", "Qf1 forces mate in 2")


def test_back_rank_mate_explanation():
    hits = _themes("6k1/5ppp/8/8/8/8/8/R5K1 w - - 0 1", ["a1a8"])
    assert hits[0] == ThemeHit("back_rank_mate", "Ra8 mates on the back rank")
    assert "mate" not in [h.theme for h in hits]


def test_back_rank_mate_for_black():
    hits = _themes("r5k1/8/8/8/8/8/5PPP/6K1 b - - 0 1", ["a8a1"], winner=chess.BLACK)
    assert hits[0] == ThemeHit("back_rank_mate", "Ra1 mates on the back rank")


def test_promotion_line():
    hits = _themes("8/4P1k1/8/8/8/8/8/K7 w - - 0 1", ["e7e8q"])
    assert hits == [ThemeHit("promotion", "e8=Q promotes to a queen")]


def test_line_ending_in_stalemate_has_no_theme():
    # Qxb6 takes a loose rook but stalemates.
    assert _themes("k7/8/1r6/8/8/8/8/1Q2K3 w - - 0 1", ["b1b6"]) == []


def test_castling_in_line():
    # O-O-O brings the rook to d1 for Rd8#: castling is played through, and named in SAN.
    hits = _themes("6k1/p4ppp/8/8/8/8/8/R3K3 w Q - 0 1", ["e1c1", "a7a6", "d1d8"])
    assert hits == [ThemeHit("back_rank_mate", "O-O-O forces a back-rank mate in 2")]


def test_en_passant_capture_is_not_a_hanging_piece():
    # exd6 e.p. takes a pawn: played through, not a hanging piece.
    hits = _themes("4k3/8/8/3pP3/8/8/8/4K3 w - d6 0 1", ["e5d6", "e8d7"])
    assert hits == []


def test_fork_whose_forker_is_taken_is_not_a_fork():
    # Nc7+ hits king and rook, but Rxc7 takes the knight before it wins anything.
    hits = _themes("r3k3/8/8/1N6/8/8/2r5/4K3 w - - 0 1", ["b5c7", "c2c7", "e1d1"])
    assert "fork" not in [h.theme for h in hits]


def test_pin_explanation():
    # Re1 pins the knight to the king; f4 attacks it and fxe5 wins it.
    hits = _themes(
        "4k3/7p/8/4n3/8/8/5P2/K2R4 w - - 0 1", ["d1e1", "h7h6", "f2f4", "h6h5", "f4e5"]
    )
    assert hits[0] == ThemeHit("pin", "Re1 pins the knight to the king")


def test_pin_by_a_pinned_recapturer():
    # Ne5+ hits king and rook; e5 is safe only because Rf2 pins the f6 bishop: a pin, not a fork.
    hits = _themes("8/5k2/5b2/8/2N3r1/1K6/5R2/8 w - - 0 1", ["c4e5", "f7e7", "e5g4"])
    assert [h.theme for h in hits] == ["pin"]
    assert hits[0].explanation == "Ne5 exploits the pinned bishop"


def test_skewer_explanation():
    # Rh7+ drives the king off the seventh rank and takes the rook behind it.
    hits = _themes("8/1r2k3/8/8/8/8/8/2K4R w - - 0 1", ["h1h7", "e7d6", "h7b7"])
    assert hits[0] == ThemeHit("skewer", "Rh7 skewers the king and the rook")


def test_discovered_check_explanation():
    # Nc6 uncovers check from the e1 rook and takes the queen next.
    hits = _themes("3qk3/8/8/4N3/8/8/8/4R2K w - - 0 1", ["e5c6", "e8f7", "c6d8"])
    assert hits[0] == ThemeHit("discovered_attack", "Nc6 uncovers check from the rook")


def test_double_check_explanation():
    hits = _themes("4k3/8/8/8/4N3/8/8/4R2K w - - 0 1", ["e4f6", "e8f7"])
    assert hits[0] == ThemeHit("double_check", "Nf6 gives double check with the knight and the rook")


def test_trapped_piece_explanation():
    # The a2 bishop has nowhere to go: Kb2 attacks it and takes it.
    hits = _themes("8/8/4k3/8/8/1P6/b1P5/2K5 w - - 0 1", ["c1b2", "e6e5", "b2a2"])
    assert hits[0] == ThemeHit("trapped_piece", "Kb2 wins the trapped bishop")


def test_removing_defender_explanation():
    # Bxf6 removes the knight that defended the d5 bishop; Qxd5 takes it.
    hits = _themes("6k1/6p1/5n2/3b2B1/8/8/8/3Q2K1 w - - 0 1", ["g5f6", "g7f6", "d1d5"])
    assert hits[0] == ThemeHit("removing_defender", "Bxf6 removes the defender of the bishop")


def test_quiet_move_has_no_theme():
    assert _themes(chess.STARTING_FEN, ["e2e4"]) == []


def test_disabled_themes_never_returned(monkeypatch):
    import app.services.tactic_themes as tt

    monkeypatch.setattr(tt, "DISABLED_THEMES", frozenset({"promotion"}))
    assert _themes("8/4P1k1/8/8/8/8/8/K7 w - - 0 1", ["e7e8q"]) == []


# --- precision gate on the Lichess sample ----------------------------------------------------


@lru_cache(maxsize=1)
def _sample_results() -> tuple[tuple[frozenset[str], frozenset[str]], ...]:
    """(labels, tagged) per sample row. Board = FEN after Moves[0]; the solver is to move."""
    rows = []
    with SAMPLE.open() as f:
        lines = (ln for ln in f if not ln.startswith("#"))
        for row in csv.DictReader(lines):
            board = chess.Board(row["FEN"])
            moves = [chess.Move.from_uci(u) for u in row["Moves"].split()]
            board.push(moves[0])
            labels = frozenset(
                LICHESS_TO_KEY[t] for t in row["Themes"].split() if t in LICHESS_TO_KEY
            )
            tagged = frozenset(h.theme for h in tag(board, moves[1:], board.turn))
            rows.append((labels, tagged))
    return tuple(rows)


@pytest.mark.parametrize("theme", IMPLEMENTED)
def test_precision(theme):
    rows = _sample_results()
    hits = [labels for labels, tagged in rows if theme in tagged]
    labelled = sum(1 for labels, _ in rows if theme in labels)
    if theme in DISABLED_THEMES:
        assert hits == []
        return
    assert hits, f"{theme} never fires on the sample"
    correct = sum(1 for labels in hits if theme in labels)
    precision = correct / len(hits)
    recall = correct / labelled if labelled else 0.0
    print(f"{theme}: precision {precision:.3f} ({correct}/{len(hits)}), recall {recall:.3f}")
    assert precision >= PRECISION_BAR
