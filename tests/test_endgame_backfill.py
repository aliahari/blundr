"""Phase 4 F1, task 5: the endgame check runs inside the tactics backfill job
(specs/features/04-endgames/design.md, D3). A game is picked when its tactics version or its
endgames version is behind; each step runs only when its own version is.

No Stockfish: engines are stubs, `process_game` / `check_game` recorders (the real
`check_game` returns before any engine work when the termination is unknown).
"""
import json
from datetime import datetime

import chess
import pytest
import pytest_asyncio
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

from app.models.db_models import AnalyzedGame, Base, User
from app.services import analysis_service, tactics_backfill
from app.services.endgame_service import ENDGAME_DETECTOR_VERSION
from app.services.tactics_backfill import TacticsJob
from app.services.tactics_service import DETECTOR_VERSION

pytestmark = pytest.mark.asyncio


@pytest_asyncio.fixture
async def factory(tmp_path, monkeypatch):
    engine = create_async_engine(f"sqlite+aiosqlite:///{tmp_path / 'endgame_backfill.db'}")
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)
    sessions = async_sessionmaker(engine, expire_on_commit=False)
    monkeypatch.setattr(analysis_service, "async_session", sessions)
    monkeypatch.setattr(tactics_backfill, "async_session", sessions)
    yield sessions
    await engine.dispose()


class _StubEngine:
    async def quit(self):
        pass


@pytest.fixture
def engines(monkeypatch):
    opened = []

    async def open_stub():
        opened.append(_StubEngine())
        return opened[-1]
    monkeypatch.setattr(analysis_service, "_open_engine", open_stub)
    return opened


@pytest.fixture
def calls(monkeypatch):
    """Records process_game / check_game; each sets its version as the real one would."""
    log: list[tuple[str, int]] = []

    async def process(db, engine, game):
        log.append(("tactics", game.id))
        game.tactics_version = DETECTOR_VERSION

    async def check(db, engine, tb, game):
        log.append(("endgames", game.id))
        game.endgames_version = ENDGAME_DETECTOR_VERSION
        return None
    monkeypatch.setattr(tactics_backfill, "process_game", process)
    monkeypatch.setattr(tactics_backfill, "check_game", check)
    return log


def _positions(sans: list[str]) -> str:
    board = chess.Board()
    out = []
    for san in sans:
        move = board.push_san(san)
        out.append({"san": san, "uci": move.uci(), "eval_cp": 30, "best_uci": move.uci()})
    return json.dumps(out)


async def _game(factory, tactics: int | None, endgames: int | None,
                termination: str | None = "mate") -> tuple[int, int]:
    async with factory() as s:
        user = User(username="eg", lichess_username="eg")
        s.add(user)
        await s.flush()
        game = AnalyzedGame(
            user_id=user.id, lichess_game_id="g1", lichess_username="eg", user_color="white",
            white_name="eg", black_name="opp", result="1-0", played_at=datetime(2026, 11, 1),
            positions=_positions(["e4", "e5", "Nf3"]), user_moves=2, initial_eval_cp=20,
            termination=termination, tactics_version=tactics, endgames_version=endgames,
        )
        s.add(game)
        await s.commit()
        return user.id, game.id


async def _versions(factory, game_id: int) -> tuple:
    async with factory() as s:
        game = await s.get(AnalyzedGame, game_id)
        return game.tactics_version, game.endgames_version


async def test_game_with_current_tactics_gets_endgame_check(factory, engines, calls):
    user_id, game_id = await _game(factory, DETECTOR_VERSION, None)
    job = TacticsJob()
    assert await tactics_backfill.tactics_backfill(job, user_id) == 1
    assert calls == [("endgames", game_id)]
    assert (job.total, job.done) == (1, 1)
    assert await _versions(factory, game_id) == (DETECTOR_VERSION, ENDGAME_DETECTOR_VERSION)


async def test_endgames_behind_gets_endgame_check(factory, engines, calls):
    user_id, game_id = await _game(factory, DETECTOR_VERSION, ENDGAME_DETECTOR_VERSION - 1)
    assert await tactics_backfill.tactics_backfill(TacticsJob(), user_id) == 1
    assert calls == [("endgames", game_id)]


async def test_both_current_untouched(factory, engines, calls):
    user_id, game_id = await _game(factory, DETECTOR_VERSION, ENDGAME_DETECTOR_VERSION)
    job = TacticsJob()
    assert await tactics_backfill.tactics_backfill(job, user_id) == 0
    assert calls == []
    assert job.total == 0
    assert engines == []  # nothing pending: no engine opened


async def test_tactics_behind_only(factory, engines, calls):
    user_id, game_id = await _game(factory, None, ENDGAME_DETECTOR_VERSION)
    assert await tactics_backfill.tactics_backfill(TacticsJob(), user_id) == 1
    assert calls == [("tactics", game_id)]
    assert await _versions(factory, game_id) == (DETECTOR_VERSION, ENDGAME_DETECTOR_VERSION)


async def test_both_behind_both_steps(factory, engines, calls):
    user_id, game_id = await _game(factory, None, None)
    assert await tactics_backfill.tactics_backfill(TacticsJob(), user_id) == 1
    assert calls == [("tactics", game_id), ("endgames", game_id)]


async def test_null_termination_stays_pending(factory, engines, monkeypatch):
    # The real check_game: a game whose termination isn't known yet keeps endgames_version NULL.
    tactics_calls = []

    async def process(db, engine, game):
        tactics_calls.append(game.id)
        game.tactics_version = DETECTOR_VERSION
    monkeypatch.setattr(tactics_backfill, "process_game", process)
    user_id, game_id = await _game(factory, None, None, termination=None)

    assert await tactics_backfill.tactics_backfill(TacticsJob(), user_id) == 1
    assert tactics_calls == [game_id]
    assert await _versions(factory, game_id) == (DETECTOR_VERSION, None)

    # Still unknown: not picked (no engine opened for it)
    job = TacticsJob()
    assert await tactics_backfill.tactics_backfill(job, user_id) == 0
    assert job.total == 0

    # Once the move backfill fills the termination, the next run picks it for the endgame step
    async with factory() as s:
        (await s.get(AnalyzedGame, game_id)).termination = "mate"
        await s.commit()
    checked = []

    async def check(db, engine, tb, game):
        checked.append(game.id)
        game.endgames_version = ENDGAME_DETECTOR_VERSION
    monkeypatch.setattr(tactics_backfill, "check_game", check)
    job = TacticsJob()
    assert await tactics_backfill.tactics_backfill(job, user_id) == 1
    assert (job.total, checked, tactics_calls) == (1, [game_id], [game_id])
    assert await _versions(factory, game_id) == (DETECTOR_VERSION, ENDGAME_DETECTOR_VERSION)


async def test_tablebase_passed_to_check_game(factory, engines, monkeypatch):
    seen = []

    async def check(db, engine, tb, game):
        seen.append(tb)
        game.endgames_version = ENDGAME_DETECTOR_VERSION
    monkeypatch.setattr(tactics_backfill, "check_game", check)
    sentinel = object()
    monkeypatch.setattr(tactics_backfill, "_tablebase", sentinel)
    user_id, _ = await _game(factory, DETECTOR_VERSION, None)
    await tactics_backfill.tactics_backfill(TacticsJob(), user_id)
    assert seen == [sentinel]


async def test_missing_evals_filled_before_endgame_check(factory, engines, calls, monkeypatch):
    # Tactics current, endgames NULL, no evals: analyze_game fills them before check_game runs.
    user_id, game_id = await _game(factory, DETECTOR_VERSION, None)
    async with factory() as s:
        game = await s.get(AnalyzedGame, game_id)
        game.positions = json.dumps([{**p, "eval_cp": None, "best_uci": None}
                                     for p in json.loads(game.positions)])
        game.initial_eval_cp = None
        await s.commit()

    filled = [{**p, "eval_cp": 40} for p in json.loads(_positions(["e4", "e5", "Nf3"]))]

    class _Analysis:
        positions = filled
        initial_eval_cp = 15

    async def fake_analyze(engine, lichess_game, color):
        calls.append(("analyze", game_id))
        return _Analysis()
    monkeypatch.setattr(tactics_backfill, "analyze_game", fake_analyze)

    seen = []
    real_check = tactics_backfill.check_game

    async def check(db, engine, tb, game):
        seen.append((json.loads(game.positions)[0]["eval_cp"], game.initial_eval_cp))
        return await real_check(db, engine, tb, game)
    monkeypatch.setattr(tactics_backfill, "check_game", check)

    assert await tactics_backfill.tactics_backfill(TacticsJob(), user_id) == 1
    assert calls == [("analyze", game_id), ("endgames", game_id)]
    assert seen == [(40, 15)]
    async with factory() as s:
        game = await s.get(AnalyzedGame, game_id)
        assert all(p["eval_cp"] == 40 for p in json.loads(game.positions))
        assert game.initial_eval_cp == 15


async def test_game_without_moves_not_picked_for_endgames(factory, engines, calls):
    user_id, game_id = await _game(factory, DETECTOR_VERSION, None)
    async with factory() as s:
        (await s.get(AnalyzedGame, game_id)).positions = None
        await s.commit()
    job = TacticsJob()
    assert await tactics_backfill.tactics_backfill(job, user_id) == 0
    assert (job.total, calls, engines) == (0, [], [])
