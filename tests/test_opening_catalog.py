import chess
import pytest

from app.services import opening_catalog
from app.services.opening_book import build_book, read_rows


@pytest.fixture(scope="module")
def names():
    return build_book(read_rows())[0]


def _line(name):
    return next(line for line in opening_catalog.load_catalog() if line.name == name)


def test_family():
    assert opening_catalog.family("Vienna Game: Vienna Gambit") == "Vienna Game"
    assert opening_catalog.family("Vienna Game") == "Vienna Game"


def test_search_vienna():
    results = opening_catalog.search("vienna gambit")
    assert results
    for line in results:
        assert "vienna" in line.name.lower() and "gambit" in line.name.lower()


def test_ucis_replay():
    for line in opening_catalog.load_catalog():
        board = chess.Board()
        for uci in line.ucis:
            move = chess.Move.from_uci(uci)
            assert move in board.legal_moves, line.name
            board.push(move)


def test_entry_ply_vienna(names):
    assert opening_catalog.entry_ply(_line("Vienna Game: Vienna Gambit"), names) == 3


def test_entry_ply_najdorf(names):
    assert opening_catalog.entry_ply(_line("Sicilian Defense: Najdorf Variation"), names) == 2
