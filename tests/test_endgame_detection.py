"""Phase 4 F1, task 4: detecting a missed endgame in one game (specs/features/04-endgames,
D3, D4). Real Stockfish; the tablebase is off (`tb=None`) or a fake, never the network.

The three games in `fixtures/endgame_games.json` come from the owner's games (moves and stored
evals only): `qualifying` reaches an endgame near level (+0.1) as White and is mated,
`expected` reaches a won endgame (+4.3) and wins, `no_endgame` ends before an endgame.
"""

import json
import shutil
from datetime import datetime
from pathlib import Path

import chess
import chess.engine
import pytest
import pytest_asyncio
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

from app.config import settings
from app.models.db_models import AnalyzedGame, Base, Endgame, User
from app.services import analysis_service
from app.services.endgame_outcome import RANK
from app.services.endgame_service import ENDGAME_DETECTOR_VERSION, check_game, classify
from app.services.tablebase import TbMove, TbResult

pytestmark = [
    pytest.mark.asyncio,
    pytest.mark.skipif(shutil.which(settings.STOCKFISH_PATH) is None, reason="Stockfish not on PATH"),
]

GAMES = json.loads((Path(__file__).parent / "fixtures" / "endgame_games.json").read_text())


@pytest_asyncio.fixture
async def db(tmp_path):
    engine = create_async_engine(f"sqlite+aiosqlite:///{tmp_path / 'endgames.db'}")
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)
    sessions = async_sessionmaker(engine, expire_on_commit=False)
    async with sessions() as session:
        yield session
    await engine.dispose()


@pytest_asyncio.fixture
async def stockfish():
    engine = await analysis_service._open_engine()
    yield engine
    await engine.quit()


class _NoEngine:
    """Fails the test if the detector asks the engine anything."""

    async def analyse(self, *args, **kwargs):
        raise AssertionError("the engine was called")


class _FakeTablebase:
    def __init__(self, result: TbResult | None):
        self.result = result
        self.calls = 0

    async def probe(self, db, board):
        self.calls += 1
        return self.result


async def _game(db, key: str, **overrides) -> AnalyzedGame:
    data = {**GAMES[key], **overrides}
    name = f"eg_{data['lichess_game_id']}"
    user = User(username=name, lichess_username=name)
    db.add(user)
    await db.flush()
    game = AnalyzedGame(
        user_id=user.id, lichess_game_id=data["lichess_game_id"], lichess_username=user.username,
        user_color=data["user_color"], white_name="w", black_name="b", result=data["result"],
        played_at=datetime(2026, 11, 1), positions=json.dumps(data["positions"]),
        termination=data["termination"],
    )
    db.add(game)
    await db.flush()
    return game


async def _rows(db) -> int:
    return await db.scalar(select(func.count()).select_from(Endgame))


def _fen_before(positions: list[dict], ply: int) -> str:
    board = chess.Board()
    for pos in positions[: ply - 1]:
        board.push_uci(pos["uci"])
    return board.fen()


async def test_qualifying_game_makes_one_row(db, stockfish):
    game = await _game(db, "qualifying")
    row = await check_game(db, stockfish, None, game)
    await db.commit()

    assert row is not None
    assert await _rows(db) == 1
    assert row.game_id == game.id and row.user_id == game.user_id
    assert row.ply == GAMES["qualifying"]["mistake_ply"]
    assert row.target in ("win", "draw")
    assert row.actual == "loss"
    assert RANK[row.actual] < RANK[row.target]
    assert row.fen_start == _fen_before(GAMES["qualifying"]["positions"], row.ply)
    board = chess.Board(row.fen_start)
    assert board.turn == chess.WHITE  # the user's colour
    assert row.played_uci == GAMES["qualifying"]["positions"][row.ply - 1]["uci"]
    assert chess.Move.from_uci(row.best_uci) in board.legal_moves
    assert row.best_uci != row.played_uci
    assert row.ending_type
    line = json.loads(row.line)
    assert isinstance(line, list) and len(line) <= 10
    assert row.detector_version == ENDGAME_DETECTOR_VERSION
    assert game.endgames_version == ENDGAME_DETECTOR_VERSION == 1


async def test_expected_result_no_row(db):
    game = await _game(db, "expected")
    assert await check_game(db, _NoEngine(), None, game) is None
    assert await _rows(db) == 0
    assert game.endgames_version == ENDGAME_DETECTOR_VERSION


async def test_no_endgame_no_row(db):
    game = await _game(db, "no_endgame")
    assert await check_game(db, _NoEngine(), None, game) is None
    assert await _rows(db) == 0
    assert game.endgames_version == ENDGAME_DETECTOR_VERSION


async def test_clock_loss_no_row(db):
    for termination in ("outoftime", "timeout"):
        game = await _game(db, "qualifying", termination=termination,
                           lichess_game_id=f"clock{termination[:3]}")
        assert await check_game(db, _NoEngine(), None, game) is None
        assert game.endgames_version == ENDGAME_DETECTOR_VERSION
    assert await _rows(db) == 0


async def test_termination_null_skipped(db):
    game = await _game(db, "qualifying", termination=None)
    assert await check_game(db, _NoEngine(), None, game) is None
    assert game.endgames_version is None
    assert await _rows(db) == 0


async def test_rerun_updates_in_place(db, stockfish):
    game = await _game(db, "qualifying")
    first = await check_game(db, stockfish, None, game)
    await db.commit()
    assert first is not None
    first_id = first.id

    game.endgames_version = None
    again = await check_game(db, stockfish, None, game)
    await db.commit()
    assert again is not None and again.id == first_id
    assert await _rows(db) == 1

    # Now a win: no longer qualifies (the screen stops it), so the row goes
    game.result = "1-0"
    game.endgames_version = None
    assert await check_game(db, _NoEngine(), None, game) is None
    await db.commit()
    assert await _rows(db) == 0
    assert game.endgames_version == ENDGAME_DETECTOR_VERSION


async def test_tablebase_wins_over_engine(db, stockfish):
    # White has a lone king against king and queen: the engine says lost, so a
    # (fake) tablebase answer of "draw" is visibly the one that decides
    board = chess.Board("8/8/8/8/3k4/8/1q6/4K3 w - - 0 1")
    result, cp, tb_cat, best = await classify(stockfish, None, db, board, chess.WHITE)
    assert result == "loss" and cp is not None and tb_cat is None

    fake = _FakeTablebase(TbResult("draw", [TbMove("e1f1", "draw"), TbMove("e1d1", "loss")]))
    result, cp, tb_cat, best = await classify(stockfish, fake, db, board, chess.WHITE)
    assert (result, cp, tb_cat, best) == ("draw", None, "draw", "e1f1")
    assert fake.calls == 1

    # From the other side: the category is the side to move's, flipped for the user
    fake = _FakeTablebase(TbResult("loss", [TbMove("e1f1", "win")]))
    result, _cp, tb_cat, _best = await classify(stockfish, fake, db, board, chess.BLACK)
    assert (result, tb_cat) == ("win", "win")

    # Tablebase unavailable or unknown: the engine decides
    for answer in (None, TbResult("unknown", [])):
        fake = _FakeTablebase(answer)
        result, cp, tb_cat, best = await classify(stockfish, fake, db, board, chess.WHITE)
        assert result == "loss" and cp is not None and tb_cat is None and best is not None


class _ScriptedEngine:
    """Answers by position: White's cp and the PV's first move, keyed by FEN."""

    def __init__(self, script: dict[str, tuple[int, str]]):
        self.script = script

    async def analyse(self, board, limit, **kwargs):
        cp, first = self.script[board.fen()]
        return {"score": chess.engine.PovScore(chess.engine.Cp(cp), chess.WHITE),
                "pv": [chess.Move.from_uci(first)]}


def _scripted(best_at_30: str | None = None) -> _ScriptedEngine:
    """The qualifying game (White) scored as: level up to the position before ply 31,
    -2 (the gap) after it, lost from ply 32. Every PV starts with the move played next,
    except the position before ply 31 when `best_at_30` is given."""
    positions = GAMES["qualifying"]["positions"]
    board = chess.Board()
    script = {}
    for k in range(len(positions) + 1):
        cp = 0 if k <= 30 else -200 if k == 31 else -500
        nxt = positions[k]["uci"] if k < len(positions) else "a1a1"
        script[board.fen()] = (cp, best_at_30 if k == 30 and best_at_30 else nxt)
        if k < len(positions):
            board.push_uci(positions[k]["uci"])
    return _ScriptedEngine(script)


async def test_best_equals_played_not_an_item(db):
    game = await _game(db, "qualifying")
    # Control: with another best move before ply 31, Bg3 is the mistake
    row = await check_game(db, _scripted(best_at_30="d6e5"), None, game)
    assert row is not None and row.ply == 31 and row.best_uci == "d6e5"

    # Bg3 was the engine's own pick: not a mistake, and nothing later is one either
    game.endgames_version = None
    assert await check_game(db, _scripted(), None, game) is None
    assert await _rows(db) == 0
    assert game.endgames_version == ENDGAME_DETECTOR_VERSION


async def test_explanation_cleared_only_when_the_item_changes(db):
    game = await _game(db, "qualifying")
    row = await check_game(db, _scripted(best_at_30="d6e5"), None, game)
    row.explanation, row.explanation_model, row.explanation_version = '{"x": 1}', "m", 1

    game.endgames_version = None
    same = await check_game(db, _scripted(best_at_30="d6e5"), None, game)
    assert same.id == row.id and same.explanation == '{"x": 1}'

    game.endgames_version = None
    changed = await check_game(db, _scripted(best_at_30="d6f4"), None, game)
    assert changed.id == row.id and changed.best_uci == "d6f4"
    assert (changed.explanation, changed.explanation_model, changed.explanation_version) == (None, None, None)
