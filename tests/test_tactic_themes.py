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
# An enabled theme must fire at least this often on the sample, so its precision means
# something (one lucky hit would pass at 1.0); below it the theme goes in DISABLED_THEMES.
MIN_SUPPORT = 15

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
    "deflection",
    "attraction",
    "clearance",
    "interference",
    "intermezzo",
    "x_ray_attack",
    "quiet_move",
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


PAWN_FORK_FEN = "rn3rk1/pp3ppp/2p1p3/q1b5/4P1b1/2P1BN2/PP2BPPP/R2Q1RK1 w - - 0 12"


def test_pawn_fork_answered_by_taking_the_pawn_is_a_fork():
    # b4 hits the queen and the bishop; Bxb4 cxb4 Qxb4 gives back two pawns for the piece.
    hits = _themes(PAWN_FORK_FEN, ["b2b4", "c5b4", "c3b4", "a5b4"])
    assert hits[0] == ThemeHit("fork", "b4 forks the queen and the bishop")


def test_forker_taken_by_a_cheaper_target_is_only_an_exchange():
    # Qxd1+ hits the king and the rook on d7, Rxd1 takes the queen and Rxd1 takes back:
    # the rook is worth less than the queen, so this is a trade (an x-ray), not a fork.
    board = chess.Board("3r4/p2b1ppk/1p2p2p/8/1Q1R4/4P3/PP2qPPP/3R2K1 w - - 4 22")
    board.push_uci("d4d7")
    line = [chess.Move.from_uci(u) for u in ["e2d1", "d7d1", "d8d1", "b4e1", "d1e1"]]
    assert "fork" not in [h.theme for h in tag(board, line, chess.BLACK)]


def test_pin_explanation():
    # Re1 pins the knight to the king; f4 attacks it and fxe5 wins it.
    hits = _themes("4k3/7p/8/4n3/8/8/5P2/K2R4 w - - 0 1", ["d1e1", "h7h6", "f2f4", "h6h5", "f4e5"])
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
    assert hits[0] == ThemeHit(
        "double_check", "Nf6 gives double check with the knight and the rook"
    )


def test_trapped_piece_explanation():
    # The a2 bishop has nowhere to go: Kb2 attacks it and takes it.
    hits = _themes("8/8/4k3/8/8/1P6/b1P5/2K5 w - - 0 1", ["c1b2", "e6e5", "b2a2"])
    assert hits[0] == ThemeHit("trapped_piece", "Kb2 wins the trapped bishop")


def test_removing_defender_explanation():
    # Bxf6 removes the knight that defended the d5 bishop; Qxd5 takes it.
    hits = _themes("6k1/6p1/5n2/3b2B1/8/8/8/3Q2K1 w - - 0 1", ["g5f6", "g7f6", "d1d5"])
    assert hits[0] == ThemeHit("removing_defender", "Bxf6 removes the defender of the bishop")


def _theme_keys(fen: str, ucis: list[str]) -> list[str]:
    return [h.theme for h in _themes(fen, ucis)]


def test_discovered_attack_that_loses_material_is_not_tagged():
    # Ng5 uncovers Rh4 on the a4 knight, but Rxa4 bxa4 gives the rook for the knight.
    keys = _theme_keys("k7/8/8/1p6/n3N2R/8/8/7K w - - 0 1", ["e4g5", "a8b8", "h4a4", "b5a4"])
    assert "discovered_attack" not in keys


def test_discovered_check_that_wins_nothing_is_not_tagged():
    keys = _theme_keys("4k3/8/8/8/4N3/8/8/4R2K w - - 0 1", ["e4c3", "e8d7"])
    assert "discovered_attack" not in keys


def test_castling_is_not_a_discovered_attack():
    # O-O puts the rook on f1; Rxb1 later takes the knight, but nothing was uncovered.
    keys = _theme_keys("4k3/8/8/8/8/8/8/1n2K2R w K - 0 1", ["e1g1", "e8d7", "f1b1"])
    assert "discovered_attack" not in keys


def test_skewer_that_loses_material_is_not_tagged():
    # Be3 skewers queen and rook, but Qxd1 and Kxa7 leave White three down.
    keys = _theme_keys("k7/r7/8/8/3q4/8/7K/3R2B1 w - - 0 1", ["g1e3", "d4d1", "e3a7", "a8a7"])
    assert "skewer" not in keys


def test_pin_to_a_rook_is_not_tagged():
    # Bb5 pins the knight to the e8 rook (not the king); d5 and dxc6 win it.
    keys = _theme_keys(
        "4r2k/8/2n5/8/3P4/8/8/5BK1 w - - 0 1", ["f1b5", "h8g8", "d4d5", "g8h8", "d5c6"]
    )
    assert "pin" not in keys


def test_capture_with_check_is_not_removing_the_defender():
    # Bxc6+ takes the knight that defended the d4 queen, but with check: an in-between move.
    keys = _theme_keys("4k3/1p6/2n5/8/3q4/8/6B1/3Q3K w - - 0 1", ["g2c6", "b7c6", "d1d4"])
    assert "removing_defender" not in keys


def test_x_ray_attack_explanation():
    # Qxe8+ Rxe8 Rxe8#: the e1 rook backed up the queen through the black rook on e4.
    hits = _themes("4r1k1/5ppp/8/1Q6/4r3/8/5PPP/4R1K1 w - - 0 1", ["b5e8", "e4e8", "e1e8"])
    assert ThemeHit("x_ray_attack", "Qxe8: the rook x-rays e8 through the rook") in hits


def test_attraction_explanation():
    # Bxf7+ Kxf7 draws the king to f7, where Ng5+ forks it with the queen.
    hits = _themes(
        "6k1/5p2/8/8/2B1q3/5N2/8/6K1 w - - 0 1", ["c4f7", "g8f7", "f3g5", "f7f6", "g5e4"]
    )
    assert ThemeHit("attraction", "Bxf7 lures the king to f7") in hits


def test_deflection_explanation():
    # Rf8+ Rxf8 pulls the d8 rook off the queen's defence; Qxd7 takes it.
    hits = _themes("3r3k/3q2pp/4Q3/8/8/8/6PP/5RK1 w - - 0 1", ["f1f8", "d8f8", "e6d7"])
    assert ThemeHit("deflection", "Rf8 deflects the rook from the queen") in hits


def test_clearance_explanation():
    # Rg8+ Rxg8 empties g6 so the queen reaches h7 through it: Qh7#.
    hits = _themes("5r1k/p7/6R1/6N1/8/3Q4/8/2K5 w - - 0 1", ["g6g8", "f8g8", "d3h7"])
    assert ThemeHit("clearance", "Rg8 clears g6 for the queen") in hits


def test_interference_explanation():
    # Qh8+ forces the king to e7, between the e8 rook and the e5 rook it defended.
    hits = _themes("4rk2/8/8/4r2Q/2B5/8/8/6K1 w - - 0 1", ["h5h8", "f8e7", "h8e5"])
    assert hits[0] == ThemeHit(
        "interference", "Qh8 forces the king to block the rook's defence of the rook"
    )


def test_interference_by_the_winner_piece():
    # Nd7 lands between the a7 rook and the e7 bishop it defended; Qxe7 takes it.
    hits = _themes("7k/r3b1pp/8/4N3/8/8/6PP/4Q1K1 w - - 0 1", ["e5d7", "h7h6", "e1e7"])
    assert ThemeHit("interference", "Nd7 cuts the rook off from the bishop") in hits


def test_attraction_needs_a_sacrifice():
    # Rxf7 Kxf7 trades rook for rook before Qd5+ wins the a8 rook: a trade, not a lure.
    keys = _theme_keys(
        "r5k1/5r2/8/8/8/8/6PP/3Q1RK1 w - - 0 1", ["f1f7", "g8f7", "d1d5", "f7e7", "d5a8"]
    )
    assert "attraction" not in keys


def test_deflection_needs_a_sacrifice():
    # Rxf8+ Rxf8 is a rook trade; the d8 rook leaves the queen, but nothing was offered.
    keys = _theme_keys("3r1r1k/3q2pp/4Q3/8/8/8/6PP/5RK1 w - - 0 1", ["f1f8", "d8f8", "e6d7"])
    assert "deflection" not in keys


def test_battery_is_not_clearance():
    # Rg8+ Bxg8 Qg7#: the queen follows the rook up the g-file, a battery.
    keys = _theme_keys("7k/7b/4N1R1/8/8/8/8/2K3Q1 w - - 0 1", ["g6g8", "h7g8", "g1g7"])
    assert "mate" in keys
    assert "clearance" not in keys


def test_discovered_check_is_not_clearance():
    # Nc5+ uncovers check from the e1 rook; Qf5+ then goes through e4: a discovered attack.
    keys = _theme_keys(
        "4k3/3q4/8/8/4N3/8/8/1Q2R1K1 w - - 0 1", ["e4c5", "e8f8", "b1f5", "f8g8", "c5d7"]
    )
    assert "clearance" not in keys


def test_plain_recapture_is_not_an_x_ray():
    # Nxd4 exd4 Qxd4: the queen takes back, but nothing stood between it and d4.
    keys = _theme_keys("6k1/8/8/4p3/3n4/5N2/8/3Q2K1 w - - 0 1", ["f3d4", "e5d4", "d1d4"])
    assert "x_ray_attack" not in keys


def _themes_after(fen: str, previous: str, ucis: list[str]) -> list[ThemeHit]:
    """Themes of ``ucis`` played after the loser's ``previous`` move (kept on the board's stack)."""
    board = chess.Board(fen)
    board.push_uci(previous)
    return tag(board, [chess.Move.from_uci(u) for u in ucis], board.turn)


def test_intermezzo_explanation():
    # After ...Nxd4, Nxf6+ comes first; Qxd4 takes the knight back afterwards.
    hits = _themes_after(
        "6k1/5ppp/2n2b2/3N4/3P4/8/8/3Q2K1 b - - 0 1", "c6d4", ["d5f6", "g7f6", "d1d4"]
    )
    assert ThemeHit("intermezzo", "Nxf6 comes first; Qxd4 takes back after") in hits


def test_intermezzo_needs_the_previous_move():
    # The same line on a board without the move stack: the capture it answers is unknown.
    board = chess.Board("6k1/5ppp/5b2/3N4/3n4/8/8/3Q2K1 w - - 0 2")
    hits = tag(board, [chess.Move.from_uci(u) for u in ["d5f6", "g7f6", "d1d4"]], chess.WHITE)
    assert "intermezzo" not in [h.theme for h in hits]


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
    correct = sum(1 for labels in hits if theme in labels)
    precision = correct / len(hits) if hits else 0.0
    recall = correct / labelled if labelled else 0.0
    print(f"{theme}: {len(hits)} hits, precision {precision:.3f} ({correct}/{len(hits)}), "
          f"recall {recall:.3f}")
    assert len(hits) >= MIN_SUPPORT, (
        f"{theme} fires {len(hits)} times on the sample (< {MIN_SUPPORT}): disable it")
    assert precision >= PRECISION_BAR
