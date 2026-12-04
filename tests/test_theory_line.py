"""out_of_theory_at: where a line leaves the book (course-review-learn C5)."""
import chess

from app.services.masters_service import THEORY_MIN_MASTER_GAMES, MasterMove
from app.services.theory_line import out_of_theory_at

VIENNA = ["e2e4", "e7e5", "b1c3", "g8f6", "f2f4", "e5f4"]


def _dataset(line):
    board, out = chess.Board(), {}
    for uci in line:
        out[(board.epd(), uci)] = "Vienna"
        board.push_uci(uci)
    return out


def test_all_theory_is_none():
    assert out_of_theory_at(VIENNA, _dataset(VIENNA), {}, False) is None


def test_first_non_theory_ply_index():
    assert out_of_theory_at(VIENNA, _dataset(VIENNA[:5]), {}, False) == 5


def test_empty_line_is_none():
    assert out_of_theory_at([], {}, {}, False) is None


def test_masters_count_when_available():
    board = chess.Board()
    for uci in VIENNA[:5]:
        board.push_uci(uci)
    key = board.epd()
    masters = {key: [MasterMove(uci="e5f4", games=THEORY_MIN_MASTER_GAMES, white=3, draws=3,
                                black=THEORY_MIN_MASTER_GAMES - 6)]}
    dataset = _dataset(VIENNA[:5])
    assert out_of_theory_at(VIENNA, dataset, masters, True) is None
    assert out_of_theory_at(VIENNA, dataset, masters, False) == 5
