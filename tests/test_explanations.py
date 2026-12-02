"""
Phase 2, task 7: opening explanations written by Claude, through the
Message Batches API (design D4; R4.1, R4.2, R4.6).

No real API calls: the Claude adapter is a fake, the engine is a stub, and
the database is a temp file swapped in for explanation_service.async_session.
"""
import json
import random
from types import SimpleNamespace

import chess
import pytest
import pytest_asyncio
from sqlalchemy import select
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine
from sqlalchemy.pool import NullPool

from app.db import Base
from app.models.db_models import (
    ExplanationBatch,
    OpeningCourse,
    OpeningExplanation,
    OpeningName,
    RepertoireMove,
    TheoryMove,
    User,
)
from app.services import explanation_service
from app.services.explanation_service import (
    OUTPUT_SCHEMA,
    PROMPT_VERSION,
    ExplanationInput,
    _pending,
    build_params,
    custom_id_for,
    parse_explanation,
    run_explanation_cycle,
)

START = chess.Board().epd()


def _key(*sans):
    board = chess.Board()
    for san in sans:
        board.push_san(san)
    return board.epd()


def _message(payload=None, stop_reason="end_turn", text=None):
    """A stand-in for an SDK Message: content blocks plus stop_reason."""
    body = text if text is not None else json.dumps(payload)
    return SimpleNamespace(
        stop_reason=stop_reason,
        content=[SimpleNamespace(type="thinking", thinking=""), SimpleNamespace(type="text", text=body)],
    )


GOOD = {"their_move": "", "why_this_move": "It frees the bishop.", "plan": "Fight for the centre."}
V1 = {"plan": "Old plan.", "why_this_move": "Old why.", "pawn_structure": "Old pawns."}


class FakeClaude:
    """The adapter explanation_service talks to; records every call."""

    def __init__(self):
        self.batches: dict[str, dict] = {}   # batch id -> {"requests": [...], "status": str}
        self.results: dict[str, list] = {}   # batch id -> [(custom_id, type, message)]
        self.direct_calls: list[dict] = []
        self.direct_reply = _message(GOOD)

    async def create_batch(self, requests):
        batch_id = f"msgbatch_{len(self.batches) + 1}"
        self.batches[batch_id] = {"requests": list(requests), "status": "in_progress"}
        return batch_id

    async def batch_status(self, batch_id):
        return self.batches[batch_id]["status"]

    async def batch_results(self, batch_id):
        return list(self.results.get(batch_id, []))

    async def create_with_fallback(self, params):
        self.direct_calls.append(params)
        return self.direct_reply

    def finish(self, batch_id, outcome=lambda cid: ("succeeded", _message(GOOD))):
        """End a batch; outcome(custom_id) -> (result type, message or None). Shuffled order."""
        reqs = self.batches[batch_id]["requests"]
        out = [(r["custom_id"], *outcome(r["custom_id"])) for r in reqs]
        random.Random(7).shuffle(out)
        self.results[batch_id] = out
        self.batches[batch_id]["status"] = "ended"


class StubEngine:
    """Answers analyse() with a fixed eval and a PV starting from a legal move."""

    async def analyse(self, board, limit):
        import chess.engine
        move = next(iter(board.legal_moves))
        return {"score": chess.engine.PovScore(chess.engine.Cp(35), board.turn), "pv": [move]}

    async def quit(self):
        pass


@pytest_asyncio.fixture
async def db(tmp_path, monkeypatch):
    engine = create_async_engine(f"sqlite+aiosqlite:///{tmp_path / 'expl.db'}", poolclass=NullPool)
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)
    factory = async_sessionmaker(engine, expire_on_commit=False)
    monkeypatch.setattr(explanation_service, "async_session", factory)
    async with factory() as s:
        s.add_all([
            OpeningName(position_key=_key("e4", "e5"), eco="C20", name="King's Pawn Game"),
            TheoryMove(position_key=START, move_uci="e2e4", line_name="King's Pawn Game"),
            TheoryMove(position_key=_key("e4", "e5"), move_uci="g1f3", line_name="King's Knight Opening"),
        ])
        await s.commit()
    yield factory
    await engine.dispose()


async def _accept(factory, username, rows, source="course"):
    """rows: (position_key, uci, san, parent_key) for a White repertoire, taught by a
    course (trained) unless `source` says otherwise."""
    async with factory() as s:
        user = User(username=username)
        s.add(user)
        await s.flush()
        course_id = None
        if source == "course":
            course = OpeningCourse(user_id=user.id, color="white", name="Test", eco="A00",
                                   spine_uci="", entry_ply=0, depth=6)
            s.add(course)
            await s.flush()
            course_id = course.id
        for key, uci, san, parent in rows:
            s.add(RepertoireMove(user_id=user.id, color="white", position_key=key,
                                 move_uci=uci, move_san=san, parent_key=parent, source=source,
                                 course_id=course_id))
        await s.commit()


LINE = [
    (START, "e2e4", "e4", None),
    (_key("e4", "e5"), "g1f3", "Nf3", START),
]


async def _explanations(factory):
    async with factory() as s:
        return (await s.scalars(select(OpeningExplanation).order_by(OpeningExplanation.id))).all()


async def _batches(factory):
    async with factory() as s:
        return (await s.scalars(select(ExplanationBatch).order_by(ExplanationBatch.id))).all()


class TestRequest:

    def test_params_shape_and_grounding(self):
        item = ExplanationInput(
            position_key=_key("e4", "e5"), move_uci="g1f3", move_san="Nf3", color="white",
            line_san=["e4", "e5"], fen=chess.Board(_key("e4", "e5") + " 0 1").fen(),
            opening=("C20", "King's Pawn Game"), theory_line="King's Knight Opening",
            eval_before_cp=30, eval_after_cp=28, best_san="Nf3", pv_san=["Nf3", "Nc6", "Bb5"],
            opponent_replies=[("Nc6", 5), ("d6", 1)],
        )
        params = build_params(item, "claude-opus-5-5")

        assert params["model"] == "claude-opus-5-5"
        assert params["output_config"]["effort"] == "medium"
        schema = params["output_config"]["format"]["schema"]
        assert params["output_config"]["format"]["type"] == "json_schema"
        assert set(schema["required"]) == {"their_move", "why_this_move", "plan"}
        assert "thinking" not in params and "fallbacks" not in params
        assert isinstance(params["system"], str) and "club player" in params["system"]
        user_text = params["messages"][0]["content"]
        for expected in ["1. e4 e5", "Nf3", "King's Pawn Game", "King's Knight Opening",
                         "+0.30", "Nc6 (5 games)", item.fen]:
            assert expected in user_text, expected

    def test_custom_id_is_stable_and_api_safe(self):
        import re
        cid = custom_id_for(START, "e2e4")
        assert cid == custom_id_for(START, "e2e4")
        assert cid != custom_id_for(START, "d2d4")
        assert re.fullmatch(r"[a-zA-Z0-9_-]{1,64}", cid)


class TestParse:

    def test_valid_result(self):
        assert parse_explanation(_message(GOOD)) == {**GOOD, "their_move": None}

    @pytest.mark.parametrize("message", [
        _message(GOOD, stop_reason="refusal"),
        _message(text="not json"),
        _message({"plan": "x"}),                                     # missing fields
        _message({**GOOD, "plan": ""}),                              # empty plan
        _message({**GOOD, "why_this_move": 3}),                      # wrong type
    ])
    def test_unusable_results(self, message):
        assert parse_explanation(message) is None


class TestCycle:

    @pytest.mark.asyncio
    async def test_submits_one_request_per_position_and_move_and_stores_results(self, db):
        await _accept(db, "alice", LINE)
        await _accept(db, "bob", LINE)            # same positions: no extra requests
        claude = FakeClaude()

        await run_explanation_cycle(claude, StubEngine())

        (batch_id,) = claude.batches
        requests = claude.batches[batch_id]["requests"]
        assert len(requests) == 2
        assert {r["custom_id"] for r in requests} == {
            custom_id_for(START, "e2e4"), custom_id_for(_key("e4", "e5"), "g1f3"),
        }
        assert (await _batches(db))[0].status != "ended"

        # Nothing new while the batch is open.
        await run_explanation_cycle(claude, StubEngine())
        assert len(claude.batches) == 1

        claude.finish(batch_id)
        await run_explanation_cycle(claude, StubEngine())

        stored = await _explanations(db)
        assert {(e.position_key, e.move_uci) for e in stored} == {(START, "e2e4"), (_key("e4", "e5"), "g1f3")}
        assert all(e.source == "claude" and e.model == "claude-opus-5-5"
                   and e.prompt_version == PROMPT_VERSION for e in stored)
        assert json.loads(stored[0].body)["plan"] == GOOD["plan"]
        assert (await _batches(db))[0].status == "ended"
        assert len(claude.batches) == 1           # nothing left to explain

    @pytest.mark.asyncio
    async def test_errored_and_expired_items_are_resubmitted(self, db):
        await _accept(db, "carol", LINE)
        claude = FakeClaude()
        await run_explanation_cycle(claude, StubEngine())
        first = next(iter(claude.batches))
        failed = custom_id_for(START, "e2e4")
        claude.finish(first, lambda cid: ("errored", None) if cid == failed else ("succeeded", _message(GOOD)))

        await run_explanation_cycle(claude, StubEngine())

        assert len(await _explanations(db)) == 1
        second = [b for b in claude.batches if b != first]
        assert [r["custom_id"] for r in claude.batches[second[0]]["requests"]] == [failed]

    @pytest.mark.asyncio
    async def test_refusal_gets_one_direct_retry(self, db):
        await _accept(db, "dave", LINE[:1])
        claude = FakeClaude()
        await run_explanation_cycle(claude, StubEngine())
        batch = next(iter(claude.batches))
        claude.finish(batch, lambda cid: ("succeeded", _message(GOOD, stop_reason="refusal")))

        await run_explanation_cycle(claude, StubEngine())

        assert len(claude.direct_calls) == 1
        assert len(await _explanations(db)) == 1  # the retry succeeded

    @pytest.mark.asyncio
    async def test_refused_twice_stores_nothing(self, db):
        await _accept(db, "erin", LINE[:1])
        claude = FakeClaude()
        claude.direct_reply = _message(GOOD, stop_reason="refusal")
        await run_explanation_cycle(claude, StubEngine())
        batch = next(iter(claude.batches))
        claude.finish(batch, lambda cid: ("succeeded", _message(GOOD, stop_reason="refusal")))

        await run_explanation_cycle(claude, StubEngine())

        # No explanation, but a marker so the position isn't requested again
        # (and paid for) on every later batch. The owner can still write one.
        stored = await _explanations(db)
        assert [(e.source, e.position_key) for e in stored] == [("refused", START)]
        await run_explanation_cycle(claude, StubEngine())
        assert len(claude.batches) == 1

    @pytest.mark.asyncio
    async def test_owner_text_means_no_request(self, db):
        await _accept(db, "fred", LINE[:1])
        async with db() as s:
            s.add(OpeningExplanation(position_key=START, move_uci="e2e4", source="owner",
                                     body=json.dumps(GOOD)))
            await s.commit()
        claude = FakeClaude()

        await run_explanation_cycle(claude, StubEngine())

        assert claude.batches == {}

    @pytest.mark.asyncio
    async def test_open_batch_is_collected_after_a_restart(self, db):
        await _accept(db, "gina", LINE[:1])
        claude = FakeClaude()
        await run_explanation_cycle(claude, StubEngine())
        batch = next(iter(claude.batches))
        claude.finish(batch)

        # A new process: same database and same Claude account, fresh adapter state.
        restarted = FakeClaude()
        restarted.batches, restarted.results = claude.batches, claude.results
        await run_explanation_cycle(restarted, StubEngine())

        assert len(await _explanations(db)) == 1

    @pytest.mark.asyncio
    async def test_without_a_client_nothing_happens(self, db):
        await _accept(db, "hank", LINE)
        assert await run_explanation_cycle(None, StubEngine()) == {"skipped": "no API key"}
        assert await _batches(db) == []


# --- prompt v2: their move, your move, the plan (opening-course-plan.md, Task 8) ---

def _item(line_san, color, move_san="Bc4", uci="f1c4"):
    board = chess.Board()
    for san in line_san:
        board.push_san(san)
    return ExplanationInput(
        position_key=board.epd(), move_uci=uci, move_san=move_san, color=color,
        line_san=line_san, fen=board.fen(), opening=None, theory_line=None,
    )


def test_prompt_v4_fields():
    # v3 (owner, 2026-11-29): their_move says why the opponent played it and what
    # they aim for, as it's shown on the opponent's turn; v4: why this move
    # rather than the alternatives
    assert PROMPT_VERSION == 4
    assert "what they aim for next" in explanation_service.SYSTEM_PROMPT
    assert "chosen over the main" in explanation_service.SYSTEM_PROMPT
    assert set(OUTPUT_SCHEMA["required"]) == {"their_move", "why_this_move", "plan"}
    assert set(OUTPUT_SCHEMA["properties"]) == {"their_move", "why_this_move", "plan"}
    assert "pawn_structure" not in explanation_service.SYSTEM_PROMPT


def test_build_params_names_last_move():
    text = build_params(_item(["e4", "e5", "Nf3", "Nf6"], "white"), "m")["messages"][0]["content"]
    assert "The opponent just played: 2...Nf6" in text
    text = build_params(_item(["e4"], "black", "c5", "c7c5"), "m")["messages"][0]["content"]
    assert "The opponent just played: 1. e4" in text
    text = build_params(_item([], "white", "e4", "e2e4"), "m")["messages"][0]["content"]
    assert "No opponent move yet." in text


def test_parse_v2_empty_their_move():
    parsed = parse_explanation(_message({"their_move": "  ", "why_this_move": " Why. ", "plan": "Plan."}))
    assert parsed == {"their_move": None, "why_this_move": "Why.", "plan": "Plan."}
    parsed = parse_explanation(_message({"their_move": "It hits e4.", "why_this_move": "Why.", "plan": "Plan."}))
    assert parsed["their_move"] == "It hits e4."


def test_parse_v2_needs_plan():
    assert parse_explanation(_message({"their_move": "x", "why_this_move": "Why.", "plan": ""})) is None
    assert parse_explanation(_message({"their_move": "x", "why_this_move": "Why."})) is None


async def _add_explanation(factory, key, uci, source, body, version):
    async with factory() as s:
        row = OpeningExplanation(position_key=key, move_uci=uci, source=source, body=json.dumps(body),
                                 model="claude-opus-5-5" if source == "claude" else None,
                                 prompt_version=version, report_count=3)
        s.add(row)
        await s.commit()
        return row.id


async def _pending_pairs(factory):
    async with factory() as s:
        return {(k, u) for k, u, _ in await _pending(s)}


@pytest.mark.asyncio
async def test_v1_rows_queued_for_rewrite(db):
    await _accept(db, "v1_queue", LINE)
    await _add_explanation(db, START, "e2e4", "claude", V1, 1)
    await _add_explanation(db, _key("e4", "e5"), "g1f3", "claude", GOOD, PROMPT_VERSION)
    assert await _pending_pairs(db) == {(START, "e2e4")}


@pytest.mark.asyncio
async def test_v2_rows_queued_for_rewrite(db):
    await _accept(db, "v2_queue", LINE)
    await _add_explanation(db, START, "e2e4", "claude", GOOD, 2)
    await _add_explanation(db, _key("e4", "e5"), "g1f3", "claude", GOOD, PROMPT_VERSION)
    assert await _pending_pairs(db) == {(START, "e2e4")}


@pytest.mark.asyncio
async def test_owner_rows_not_rewritten(db):
    await _accept(db, "v1_owner", LINE[:1])
    await _add_explanation(db, START, "e2e4", "claude", V1, 1)
    await _add_explanation(db, START, "e2e4", "owner", V1, None)
    assert await _pending_pairs(db) == set()


@pytest.mark.asyncio
async def test_v1_served_until_replaced(db):
    from app.db import get_db
    from app.main import app
    from app.routes.deps import get_current_user
    from tests.conftest import client

    await _accept(db, "v1_served", LINE[:1])
    row_id = await _add_explanation(db, START, "e2e4", "claude", V1, None)

    async def _db():
        async with db() as s:
            yield s

    app.dependency_overrides[get_db] = _db
    app.dependency_overrides[get_current_user] = lambda: User(id=1, username="v1_served")
    try:
        def served():
            resp = client.get("/api/openings/explanations",
                              params={"position_key": START, "move_uci": "e2e4"})
            assert resp.status_code == 200
            return resp.json()

        before = served()
        assert before["id"] == row_id
        assert before["plan"] == V1["plan"] and before["pawn_structure"] == V1["pawn_structure"]
        assert before["their_move"] is None

        claude = FakeClaude()
        new = {"their_move": "", "why_this_move": "New why.", "plan": "New plan."}
        await run_explanation_cycle(claude, StubEngine())
        (batch_id,) = claude.batches
        assert served()["plan"] == V1["plan"]          # still v1 while the batch runs
        claude.finish(batch_id, lambda cid: ("succeeded", _message(new)))
        await run_explanation_cycle(claude, StubEngine())

        after = served()
        assert after["id"] == row_id
        assert after["plan"] == "New plan." and after["why_this_move"] == "New why."
        assert after["pawn_structure"] is None
    finally:
        app.dependency_overrides.pop(get_db, None)
        app.dependency_overrides.pop(get_current_user, None)

    (stored,) = await _explanations(db)
    assert stored.prompt_version == PROMPT_VERSION and stored.report_count == 3
    assert await _pending_pairs(db) == set()


# --- v4: the alternatives; course requests; the batch's own prompt version -----

def test_build_params_lists_alternatives():
    item = _item(["e4", "e5", "Nc3", "Nf6"], "white", "f4", "f2f4")
    item.alternatives = [("Nf3", 20, None), ("Bc4", None, "Vienna Game: Stanley Variation")]
    text = build_params(item, "m")["messages"][0]["content"]
    assert ("Other moves here: Nf3 (Stockfish +0.20); "
            "Bc4 (theory: Vienna Game: Stanley Variation)") in text
    assert "Other moves" not in build_params(_item([], "white", "e4", "e2e4"), "m")[
        "messages"][0]["content"]


@pytest.mark.asyncio
async def test_alternatives_from_engine_then_theory(db, monkeypatch):
    from app.services.engine_lines import EngineMove

    key = _key("e4", "e5", "Nc3", "Nf6")

    async def cached(_db, k):
        assert k == key
        return [EngineMove("f2f4", "f4", 30), EngineMove("g1f3", "Nf3", 10)]
    monkeypatch.setattr(explanation_service, "cached_engine_lines", cached)
    theory = {(key, "f1c4"): "Stanley", (key, "f2f4"): "Vienna Gambit", ("other", "a2a3"): "x"}
    async with db() as s:
        alts = await explanation_service.alternatives(s, key, "f2f4", theory)
    assert alts == [("Nf3", 10, None), ("Bc4", None, "Stanley")]


@pytest.mark.asyncio
async def test_course_requests_queued_and_explained(db):
    async with db() as s:
        added = await explanation_service.request_explanations(
            s, "white", [([], "e2e4"), (["e2e4", "e7e5"], "b1c3"), ([], "e2e4")])
        assert added == 2
        # Already queued: nothing more
        assert await explanation_service.request_explanations(s, "white", [([], "e2e4")]) == 0
        assert {(k, u) for k, u, _ in await _pending(s)} == {
            (START, "e2e4"), (_key("e4", "e5"), "b1c3")}
    claude = FakeClaude()
    await run_explanation_cycle(claude, StubEngine())
    (batch_id,) = claude.batches
    text = claude.batches[batch_id]["requests"][1]["params"]["messages"][0]["content"]
    assert "1. e4 e5" in text and "plays: Nc3" in text
    claude.finish(batch_id)
    await run_explanation_cycle(claude, StubEngine())
    assert {(e.position_key, e.move_uci) for e in await _explanations(db)} == {
        (START, "e2e4"), (_key("e4", "e5"), "b1c3")}
    async with db() as s:
        assert await _pending(s) == []
        # Explained: not queued again (say, after "go deeper")
        assert await explanation_service.request_explanations(
            s, "white", [(["e2e4", "e7e5"], "b1c3")]) == 0


@pytest.mark.asyncio
async def test_batch_results_stamped_with_their_prompt_version(db):
    """A batch sent with an older prompt (in flight across a version bump):
    its results are stored as that version, so they're rewritten again."""
    await _accept(db, "dora", LINE)
    claude = FakeClaude()
    await run_explanation_cycle(claude, StubEngine())
    (batch_id,) = claude.batches
    (batch,) = await _batches(db)
    assert batch.prompt_version == PROMPT_VERSION
    async with db() as s:
        row = await s.get(type(batch), batch.id)
        row.prompt_version = None  # sent before batches recorded it: v3
        await s.commit()
    claude.finish(batch_id)
    await run_explanation_cycle(claude, StubEngine())
    stored = await _explanations(db)
    assert stored and all(e.prompt_version == 3 for e in stored)
    assert len(claude.batches) == 2  # rewritten with the current prompt


@pytest.mark.asyncio
async def test_hidden_moves_not_explained(db):
    # Moves no course taught (old builder, games) aren't trained: nothing to explain
    await _accept(db, "hidden_moves", LINE, source="manual")
    assert await _pending_pairs(db) == set()
    await _accept(db, "course_moves", LINE)
    assert await _pending_pairs(db) == {(k, u) for k, u, _, _ in LINE}
