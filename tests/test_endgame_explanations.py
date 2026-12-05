"""
Phase 4 F1, task 6: Claude explains each missed endgame through the Batches
API, as a second batch kind in the explanation worker (design D7).

No real API calls: FakeClaude from test_explanations stands in for the
adapter, and the database is a temp file swapped in for both modules'
async_session.
"""
import json
from datetime import datetime

import pytest
import pytest_asyncio
from sqlalchemy import select
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine
from sqlalchemy.pool import NullPool

from app.db import Base
from app.models.db_models import AnalyzedGame, Endgame, ExplanationBatch, User
from app.services import endgame_explanations, explanation_service
from app.services.endgame_explanations import (
    ENDGAME_PROMPT_VERSION,
    build_endgame_params,
    parse_endgame_explanation,
    run_endgame_cycle,
)
from app.services.explanation_service import run_explanation_cycle
from tests.test_explanations import LINE, FakeClaude, StubEngine, _accept, _message

# White: Ke4, Pe2; Black: Ke6. White to move.
FEN = "8/8/4k3/8/4K3/8/4P3/8 w - - 0 45"
GOOD_EG = {"what_went_wrong": "The king stepped back.", "the_idea": "Take the opposition."}


@pytest_asyncio.fixture
async def db(tmp_path, monkeypatch):
    engine = create_async_engine(f"sqlite+aiosqlite:///{tmp_path / 'eg.db'}", poolclass=NullPool)
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)
    factory = async_sessionmaker(engine, expire_on_commit=False)
    monkeypatch.setattr(explanation_service, "async_session", factory)
    monkeypatch.setattr(endgame_explanations, "async_session", factory)
    yield factory
    await engine.dispose()


_games = 0


async def _endgame(factory, **overrides) -> int:
    global _games
    _games += 1
    async with factory() as s:
        user = User(username=f"eg{_games}", lichess_username=f"eg{_games}")
        s.add(user)
        await s.flush()
        game = AnalyzedGame(
            user_id=user.id, lichess_game_id=f"g{_games}", lichess_username=user.username,
            user_color="white", white_name=user.username, black_name="opp", result="1/2-1/2",
            played_at=datetime(2026, 11, 1),
        )
        s.add(game)
        await s.flush()
        values = {
            "ply": 89, "fen_start": FEN, "target": "win", "actual": "draw",
            "played_uci": "e2e3", "played_san": "e3", "best_uci": "e4f4", "best_san": "Kf4",
            "line": json.dumps(["e6f6", "e2e4"]), "eval_before_cp": None, "eval_after_cp": None,
            "tb_before": "win", "tb_after": "draw", "ending_type": "pawn", "detector_version": 1,
        } | overrides
        row = Endgame(user_id=user.id, game_id=game.id, **values)
        s.add(row)
        await s.commit()
        return row.id


def _cid(eg_id: int, ply: int = 89, best: str = "e4f4") -> str:
    return f"eg-{eg_id}-{ply}-{best}"


async def _rows(factory) -> dict[int, Endgame]:
    async with factory() as s:
        return {r.id: r for r in (await s.scalars(select(Endgame))).all()}


async def _batches(factory):
    async with factory() as s:
        return (await s.scalars(select(ExplanationBatch).order_by(ExplanationBatch.id))).all()


@pytest.mark.asyncio
async def test_pending_endgames_submitted(db):
    a, b = await _endgame(db), await _endgame(db)
    claude = FakeClaude()

    summary = await run_endgame_cycle(claude)

    (batch_id,) = claude.batches
    assert {r["custom_id"] for r in claude.batches[batch_id]["requests"]} == {_cid(a), _cid(b)}
    assert summary["submitted"] == 2
    (batch,) = await _batches(db)
    assert batch.kind == "endgame" and batch.batch_id == batch_id
    assert batch.prompt_version == ENDGAME_PROMPT_VERSION

    # Nothing new while that batch is open
    await run_endgame_cycle(claude)
    assert len(claude.batches) == 1


@pytest.mark.asyncio
async def test_results_stored(db):
    good, refused = await _endgame(db), await _endgame(db)
    claude = FakeClaude()
    await run_endgame_cycle(claude)
    (batch_id,) = claude.batches
    claude.finish(batch_id, lambda cid: (
        ("succeeded", _message(GOOD_EG)) if cid == _cid(good)
        else ("succeeded", _message(stop_reason="refusal", text=""))
    ))
    claude.direct_reply = _message(stop_reason="refusal", text="")

    summary = await run_endgame_cycle(claude)

    rows = await _rows(db)
    assert json.loads(rows[good].explanation) == GOOD_EG
    assert rows[good].explanation_model == "claude-opus-5-5"
    assert rows[good].explanation_version == 1
    assert len(claude.direct_calls) == 1  # the refusal, retried once
    assert rows[refused].explanation is None
    assert rows[refused].explanation_model == "refused"  # marker, as openings
    assert rows[refused].explanation_version == ENDGAME_PROMPT_VERSION
    assert summary["stored"] == 1 and summary["retried"] == 1
    assert (await _batches(db))[0].status == "ended"

    # Refused twice: not asked (and paid for) again at this prompt version
    await run_endgame_cycle(claude)
    assert len(claude.batches) == 1


@pytest.mark.asyncio
async def test_changed_row_not_stored_and_resubmitted(db):
    eg = await _endgame(db)
    claude = FakeClaude()
    await run_endgame_cycle(claude)
    (batch_id,) = claude.batches
    # The detector re-points the row (another move) while the batch is open
    async with db() as s:
        row = await s.get(Endgame, eg)
        row.ply, row.best_uci, row.best_san = 87, "e4d4", "Kd4"
        row.explanation = row.explanation_model = row.explanation_version = None
        await s.commit()
    claude.finish(batch_id, lambda cid: ("succeeded", _message(GOOD_EG)))

    summary = await run_endgame_cycle(claude)

    assert (await _rows(db))[eg].explanation is None
    assert summary["stored"] == 0 and not claude.direct_calls
    (second,) = [b for b in claude.batches if b != batch_id]
    assert [r["custom_id"] for r in claude.batches[second]["requests"]] == [_cid(eg, 87, "e4d4")]


async def _repoint(factory, eg_id: int) -> None:
    """The detector (a version bump) re-points the row to another move, in its own session."""
    async with factory() as s:
        row = await s.get(Endgame, eg_id)
        row.ply, row.best_uci, row.best_san = 87, "e4d4", "Kd4"
        row.explanation = row.explanation_model = row.explanation_version = None
        await s.commit()


@pytest.mark.asyncio
async def test_row_changed_while_results_fetched_not_stored(db):
    eg = await _endgame(db)
    claude = FakeClaude()
    await run_endgame_cycle(claude)
    (batch_id,) = claude.batches
    claude.finish(batch_id, lambda cid: ("succeeded", _message(GOOD_EG)))
    fetch = claude.batch_results

    async def results_then_change(batch_id):
        # The cycle has loaded the pending rows; the row changes before anything is stored
        out = await fetch(batch_id)
        await _repoint(db, eg)
        return out

    claude.batch_results = results_then_change

    summary = await run_endgame_cycle(claude)

    row = (await _rows(db))[eg]
    assert row.explanation is None and row.explanation_model is None
    assert (row.ply, row.best_uci) == (87, "e4d4")
    assert summary["stored"] == 0


@pytest.mark.asyncio
async def test_row_changed_during_retry_not_stored(db):
    eg = await _endgame(db)
    claude = FakeClaude()
    await run_endgame_cycle(claude)
    (batch_id,) = claude.batches
    claude.finish(batch_id, lambda cid: ("succeeded", _message(text="not json")))

    async def retry_then_change(params):
        claude.direct_calls.append(params)
        await _repoint(db, eg)
        return _message(GOOD_EG)

    claude.create_with_fallback = retry_then_change

    summary = await run_endgame_cycle(claude)

    row = (await _rows(db))[eg]
    assert row.explanation is None and row.explanation_model is None
    assert len(claude.direct_calls) == 1 and summary["stored"] == 0


@pytest.mark.asyncio
async def test_row_deleted_while_results_fetched_skipped(db):
    eg = await _endgame(db)
    claude = FakeClaude()
    await run_endgame_cycle(claude)
    (batch_id,) = claude.batches
    claude.finish(batch_id, lambda cid: ("succeeded", _message(GOOD_EG)))
    fetch = claude.batch_results

    async def results_then_delete(batch_id):
        out = await fetch(batch_id)
        async with db() as s:
            await s.delete(await s.get(Endgame, eg))
            await s.commit()
        return out

    claude.batch_results = results_then_delete

    summary = await run_endgame_cycle(claude)

    assert eg not in await _rows(db)
    assert summary["stored"] == 0
    assert (await _batches(db))[0].status == "ended"


@pytest.mark.asyncio
async def test_retry_success_stored(db):
    eg = await _endgame(db)
    claude = FakeClaude()
    await run_endgame_cycle(claude)
    (batch_id,) = claude.batches
    claude.finish(batch_id, lambda cid: ("succeeded", _message(text="not json")))
    claude.direct_reply = _message(GOOD_EG)

    await run_endgame_cycle(claude)

    row = (await _rows(db))[eg]
    assert json.loads(row.explanation) == GOOD_EG
    assert row.explanation_version == ENDGAME_PROMPT_VERSION


@pytest.mark.asyncio
async def test_old_version_rewritten(db):
    old = await _endgame(db, explanation=json.dumps(GOOD_EG), explanation_model="m",
                         explanation_version=0)
    await _endgame(db, explanation=json.dumps(GOOD_EG), explanation_model="m",
                   explanation_version=ENDGAME_PROMPT_VERSION)
    claude = FakeClaude()

    await run_endgame_cycle(claude)

    (batch_id,) = claude.batches
    assert [r["custom_id"] for r in claude.batches[batch_id]["requests"]] == [_cid(old)]


@pytest.mark.asyncio
async def test_opening_cycle_ignores_endgame_batches(db):
    await _endgame(db)
    await _accept(db, "alice", LINE)
    claude = FakeClaude()

    # An open endgame batch doesn't hold back the opening batch...
    await run_endgame_cycle(claude)
    await run_explanation_cycle(claude, StubEngine())
    assert len(claude.batches) == 2
    kinds = {b.batch_id: b.kind for b in await _batches(db)}
    assert sorted(kinds.values()) == ["endgame", "opening"]

    # ...and an open opening batch doesn't hold back the endgame one.
    eg_batch = next(b for b, k in kinds.items() if k == "endgame")
    claude.finish(eg_batch, lambda cid: ("succeeded", _message(GOOD_EG)))
    await _endgame(db)
    await run_endgame_cycle(claude)
    assert len(claude.batches) == 3
    statuses = {b.batch_id: b.status for b in await _batches(db)}
    opening_batch = next(b for b, k in kinds.items() if k == "opening")
    assert statuses[opening_batch] != "ended"  # never touched by the endgame cycle

    # The opening cycle doesn't collect endgame batches either
    await run_explanation_cycle(claude, StubEngine())
    statuses = {b.batch_id: b.status for b in await _batches(db)}
    new_eg = [b for b in claude.batches if b not in kinds]
    assert statuses[new_eg[0]] == "in_progress"


def test_prompt_fields():
    eg = Endgame(id=1, ply=89, fen_start=FEN, target="win", actual="draw", played_uci="e2e3",
                 played_san="e3", best_uci="e4f4", best_san="Kf4",
                 line=json.dumps(["e6f6", "e2e4"]), eval_before_cp=None, eval_after_cp=None,
                 tb_before="win", tb_after="draw", ending_type="pawn")
    params = build_endgame_params(eg, "claude-test")

    assert params["model"] == "claude-test"
    user = params["messages"][0]["content"]
    assert FEN in user
    assert "King and pawn" in user
    assert "The player played: 45. e3" in user
    assert "45. Kf4 Kf6 46. e4" in user  # the better move and its line, in SAN
    assert "Expected result before the move: a win." in user
    assert "The game really ended in a draw for the player." in user
    schema = params["output_config"]["format"]["schema"]
    assert set(schema["required"]) == {"what_went_wrong", "the_idea"}
    system = params["system"]
    assert "what_went_wrong" in system and "the_idea" in system
    assert "50 words" in system
    assert "opposition" in system
    assert "don't quote engine numbers" in system


def test_prompt_with_engine_evals():
    eg = Endgame(id=1, ply=89, fen_start=FEN, target="win", actual="draw", played_uci="e2e3",
                 played_san="e3", best_uci="e4f4", best_san="Kf4", line="[]",
                 eval_before_cp=420, eval_after_cp=10, tb_before=None, tb_after=None,
                 ending_type="pawn")
    user = build_endgame_params(eg, "m")["messages"][0]["content"]
    assert "+4.20" in user and "+0.10" in user
    assert "45. Kf4" in user


@pytest.mark.parametrize("message,ok", [
    (_message(GOOD_EG), True),
    (_message({"what_went_wrong": "x", "the_idea": " "}), False),
    (_message({"what_went_wrong": "x"}), False),
    (_message(text="nope"), False),
    (_message(GOOD_EG, stop_reason="refusal"), False),
])
def test_parse(message, ok):
    parsed = parse_endgame_explanation(message)
    assert (parsed == GOOD_EG) if ok else parsed is None


@pytest.mark.asyncio
async def test_no_key_skips(db):
    await _endgame(db)
    assert await run_endgame_cycle(None) == {"skipped": "no API key"}
