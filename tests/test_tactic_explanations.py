"""
Tactics polish, E2: Claude explains each missed / allowed tactic through the Batches API,
as a third batch kind in the explanation worker (specs/features/03-tactics/tactics-polish.md).

No real API calls: FakeClaude from test_explanations stands in for the adapter, and the
database is a temp file swapped in for the module's async_session.
"""
import json
from datetime import datetime

import pytest
import pytest_asyncio
from sqlalchemy import select
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine
from sqlalchemy.pool import NullPool

from app.db import Base
from app.models.db_models import AnalyzedGame, ExplanationBatch, Tactic, User
from app.services import explanation_service, tactic_explanations
from app.services.tactic_explanations import (
    MAX_PER_BATCH,
    TACTIC_PROMPT_VERSION,
    build_tactic_params,
    parse_tactic_explanation,
    run_tactic_cycle,
)
from tests.test_explanations import FakeClaude, _message
from tests.test_tactics_api import FEN, FIND_LINE, SPOT_LINE

GOOD_TC = {"best_move": "Nc7+ forks king and rook.", "your_move": "e3 let the fork go."}


@pytest_asyncio.fixture
async def db(tmp_path, monkeypatch):
    engine = create_async_engine(f"sqlite+aiosqlite:///{tmp_path / 'tc.db'}", poolclass=NullPool)
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)
    factory = async_sessionmaker(engine, expire_on_commit=False)
    monkeypatch.setattr(explanation_service, "async_session", factory)
    monkeypatch.setattr(tactic_explanations, "async_session", factory)
    yield factory
    await engine.dispose()


_games = 0


def _row(**overrides) -> Tactic:
    values = {
        "ply": 7, "outcome": "missed", "fen_before": FEN, "played_uci": "e2e3",
        "played_san": "e3", "best_uci": "b5c7", "best_san": "Nc7+", "eval_best_cp": 400,
        "eval_played_cp": 30, "line": json.dumps(FIND_LINE), "themes": json.dumps(["fork"]),
        "explanation": "Nc7+ forks king and rook", "detector_version": 2,
    } | overrides
    return Tactic(**values)


async def _tactic(factory, **overrides) -> int:
    global _games
    _games += 1
    async with factory() as s:
        user = User(username=f"tc{_games}", lichess_username=f"tc{_games}")
        s.add(user)
        await s.flush()
        game = AnalyzedGame(
            user_id=user.id, lichess_game_id=f"g{_games}", lichess_username=user.username,
            user_color="white", white_name=user.username, black_name="opp", result="0-1",
            played_at=datetime(2026, 11, 1),
        )
        s.add(game)
        await s.flush()
        row = _row(**overrides)
        row.user_id, row.game_id = user.id, game.id
        s.add(row)
        await s.commit()
        return row.id


def _cid(tactic_id: int, version: int = 2) -> str:
    return f"tc-{tactic_id}-{version}"


async def _rows(factory) -> dict[int, Tactic]:
    async with factory() as s:
        return {r.id: r for r in (await s.scalars(select(Tactic))).all()}


async def _batches(factory):
    async with factory() as s:
        return (await s.scalars(select(ExplanationBatch).order_by(ExplanationBatch.id))).all()


def _sent(claude, batch_id) -> list[str]:
    return [r["custom_id"] for r in claude.batches[batch_id]["requests"]]


@pytest.mark.asyncio
async def test_pending_selection(db):
    missed = await _tactic(db)
    allowed = await _tactic(db, outcome="allowed", line=json.dumps(SPOT_LINE))
    await _tactic(db, outcome="found")
    old_prompt = await _tactic(db, ai_best_move="b", ai_your_move="y", ai_model="m",
                               ai_version=TACTIC_PROMPT_VERSION - 1, ai_detector_version=2)
    moved = await _tactic(db, ai_best_move="b", ai_your_move="y", ai_model="m",
                          ai_version=TACTIC_PROMPT_VERSION, ai_detector_version=1)
    await _tactic(db, ai_best_move="b", ai_your_move="y", ai_model="m",
                  ai_version=TACTIC_PROMPT_VERSION, ai_detector_version=2)  # current
    await _tactic(db, ai_model="refused", ai_version=TACTIC_PROMPT_VERSION,
                  ai_detector_version=2)  # refused at the current versions
    claude = FakeClaude()

    summary = await run_tactic_cycle(claude)

    (batch_id,) = claude.batches
    assert _sent(claude, batch_id) == [_cid(i) for i in (missed, allowed, old_prompt, moved)]
    assert summary["submitted"] == 4
    (batch,) = await _batches(db)
    assert batch.kind == "tactic" and batch.prompt_version == TACTIC_PROMPT_VERSION

    # Nothing new while that batch is open
    await run_tactic_cycle(claude)
    assert len(claude.batches) == 1


@pytest.mark.asyncio
async def test_at_most_max_per_batch(db, monkeypatch):
    monkeypatch.setattr(tactic_explanations, "MAX_PER_BATCH", 2)
    ids = [await _tactic(db) for _ in range(3)]
    claude = FakeClaude()
    await run_tactic_cycle(claude)
    (batch_id,) = claude.batches
    assert _sent(claude, batch_id) == [_cid(i) for i in ids[:2]]
    assert MAX_PER_BATCH == 500


@pytest.mark.asyncio
async def test_round_trip_stores_both_parts(db):
    tid = await _tactic(db)
    claude = FakeClaude()
    await run_tactic_cycle(claude)
    (batch_id,) = claude.batches
    claude.finish(batch_id, lambda cid: ("succeeded", _message(GOOD_TC)))

    summary = await run_tactic_cycle(claude)

    row = (await _rows(db))[tid]
    assert (row.ai_best_move, row.ai_your_move) == (GOOD_TC["best_move"], GOOD_TC["your_move"])
    assert row.ai_model == "claude-opus-5-5"
    assert (row.ai_version, row.ai_detector_version) == (TACTIC_PROMPT_VERSION, 2)
    assert summary["stored"] == 1
    assert (await _batches(db))[0].status == "ended"
    await run_tactic_cycle(claude)
    assert len(claude.batches) == 1  # explained: not sent again


@pytest.mark.asyncio
async def test_result_for_a_changed_detector_version_dropped(db):
    tid = await _tactic(db)
    claude = FakeClaude()
    await run_tactic_cycle(claude)
    (batch_id,) = claude.batches
    async with db() as s:  # the detector rewrites the row while the batch is open
        row = await s.get(Tactic, tid)
        row.detector_version, row.best_san = 3, "Nxa8"
        await s.commit()
    claude.finish(batch_id, lambda cid: ("succeeded", _message(GOOD_TC)))

    summary = await run_tactic_cycle(claude)

    row = (await _rows(db))[tid]
    assert row.ai_best_move is None and row.ai_model is None
    assert summary["stored"] == 0 and not claude.direct_calls
    (second,) = [b for b in claude.batches if b != batch_id]
    assert _sent(claude, second) == [_cid(tid, 3)]


@pytest.mark.asyncio
async def test_refusal_retry_then_marker(db):
    refused, retried = await _tactic(db), await _tactic(db)
    claude = FakeClaude()
    await run_tactic_cycle(claude)
    (batch_id,) = claude.batches
    claude.finish(batch_id, lambda cid: ("succeeded", _message(stop_reason="refusal", text="")))
    replies = iter([_message(stop_reason="refusal", text=""), _message(GOOD_TC)])

    async def direct(params):
        claude.direct_calls.append(params)
        return next(replies)

    claude.create_with_fallback = direct

    summary = await run_tactic_cycle(claude)

    assert summary["retried"] == 2 and summary["stored"] == 1
    rows = await _rows(db)
    marked = [r for r in rows.values() if r.ai_model == "refused"]
    stored = [r for r in rows.values() if r.ai_best_move]
    assert len(marked) == 1 and len(stored) == 1
    assert {marked[0].id, stored[0].id} == {refused, retried}
    assert marked[0].ai_best_move is None and marked[0].ai_your_move is None
    assert (marked[0].ai_version, marked[0].ai_detector_version) == (TACTIC_PROMPT_VERSION, 2)
    assert stored[0].ai_version == TACTIC_PROMPT_VERSION

    # Refused twice: not asked (and paid for) again at these versions
    await run_tactic_cycle(claude)
    assert len(claude.batches) == 1


@pytest.mark.asyncio
async def test_no_key_skips(db):
    await _tactic(db)
    assert await run_tactic_cycle(None) == {"skipped": "no API key"}


def test_params_for_a_missed_tactic():
    params = build_tactic_params(_row(id=1), None, "claude-test")
    assert params["model"] == "claude-test"
    user = params["messages"][0]["content"]
    assert FEN in user
    assert "The player has the white pieces." in user
    assert "The player played: 4. e3" in user
    assert "The player could have won with: 4. Nc7+ Kd8 5. Nxa8" in user
    assert "Themes: Fork" in user
    assert "+4.00" in user and "+0.30" in user
    schema = params["output_config"]["format"]["schema"]
    assert set(schema["required"]) == {"best_move", "your_move"}
    system = params["system"]
    assert "best_move" in system and "your_move" in system
    assert "40 words" in system
    assert "don't quote engine numbers" in system
    assert "+4.00" not in system


def test_params_for_an_allowed_tactic():
    row = _row(id=1, outcome="allowed", line=json.dumps(SPOT_LINE), themes="[]",
               best_san="Qd3")
    user = build_tactic_params(row, None, "m")["messages"][0]["content"]
    assert "The player played: 4. e3" in user
    assert "After the player's move the opponent can win with: 4...Qxf2+ 5. Kxf2" in user
    assert "Themes: no clear theme" in user
    assert "A safer move for the player was Qd3." in user
    assert "Stockfish" not in user


@pytest.mark.parametrize("message,ok", [
    (_message(GOOD_TC), True),
    (_message({"best_move": "x", "your_move": " "}), False),
    (_message({"best_move": "x"}), False),
    (_message(text="nope"), False),
    (_message(GOOD_TC, stop_reason="refusal"), False),
])
def test_parse(message, ok):
    parsed = parse_tactic_explanation(message)
    assert (parsed == GOOD_TC) if ok else parsed is None
