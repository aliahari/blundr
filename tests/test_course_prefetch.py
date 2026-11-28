"""Preparing a course ahead of the user, and explanations without waiting for a
batch (opening-course.md, "Getting explanations in time", "Speed: preparing
ahead"; task 7). No real API calls: Claude is the fake from test_explanations."""
import json
from types import SimpleNamespace

import chess
import pytest
import pytest_asyncio
from sqlalchemy import select
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

from app.config import settings
from app.db import Base
from app.models.db_models import OpeningCourse, OpeningExplanation, User
from app.routes import repertoire as repertoire_routes
from app.services import builder_prefetch, explanation_service, explorer_service
from app.services.engine_lines import EngineMove
from app.services.explanation_service import PROMPT_VERSION, explain_now
from app.services.explorer_service import ExplorerMove
from tests.test_explanations import GOOD, FakeClaude, _key

START = chess.Board().epd()


@pytest_asyncio.fixture
async def factory(tmp_path):
    engine = create_async_engine(f"sqlite+aiosqlite:///{tmp_path / 'course_prefetch.db'}")
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)
    yield async_sessionmaker(engine, expire_on_commit=False)
    await engine.dispose()


@pytest.fixture(autouse=True)
def fresh_day_count(monkeypatch):
    monkeypatch.setattr(explanation_service, "_direct_calls", {})


async def _explanations(factory):
    async with factory() as s:
        return (await s.scalars(select(OpeningExplanation))).all()


@pytest.mark.asyncio
async def test_explain_now_stores(factory):
    claude = FakeClaude()
    async with factory() as db:
        assert await explain_now(db, claude, "white", ["e2e4", "e7e5"], "g1f3") is True
    assert len(claude.direct_calls) == 1
    text = claude.direct_calls[0]["messages"][0]["content"]
    assert "1. e4 e5" in text and "Nf3" in text
    (row,) = await _explanations(factory)
    assert (row.position_key, row.move_uci) == (_key("e4", "e5"), "g1f3")
    assert row.source == "claude" and row.model == settings.EXPLANATION_MODEL
    assert row.prompt_version == PROMPT_VERSION
    assert json.loads(row.body)["plan"] == GOOD["plan"]


@pytest.mark.asyncio
async def test_explain_now_skips_existing(factory):
    claude = FakeClaude()
    async with factory() as db:
        assert await explain_now(db, claude, "white", [], "e2e4") is True
        assert await explain_now(db, claude, "white", [], "e2e4") is False
        assert await explain_now(db, None, "white", [], "d2d4") is False
    assert len(claude.direct_calls) == 1
    assert len(await _explanations(factory)) == 1


@pytest.mark.asyncio
async def test_cap_reached_no_call(factory, monkeypatch):
    monkeypatch.setattr(settings, "COURSE_EXPLANATIONS_PER_DAY", 1)
    claude = FakeClaude()
    async with factory() as db:
        assert await explain_now(db, claude, "white", [], "e2e4") is True
        assert await explain_now(db, claude, "white", [], "d2d4") is False
    assert len(claude.direct_calls) == 1


@pytest.mark.asyncio
async def test_api_error_stores_nothing(factory):
    class Failing(FakeClaude):
        async def create_with_fallback(self, params):
            self.direct_calls.append(params)
            raise RuntimeError("overloaded")
    claude = Failing()
    async with factory() as db:
        assert await explain_now(db, claude, "white", [], "e2e4") is False
    assert await _explanations(factory) == []


class EveryPosition:
    """The explorer answering every position: one reply, the first legal move."""

    def __init__(self):
        self.calls = []

    async def __call__(self, db, http, *, user_id, token, key, band, timeout=None):
        self.calls.append(key)
        board = chess.Board(key + " 0 1")
        move = next(iter(board.legal_moves), None)
        if move is None:
            return []
        return [ExplorerMove(uci=move.uci(), san=board.san(move), games=500,
                             white=200, draws=100, black=200)]


@pytest.mark.asyncio
async def test_prefetch_window_limits(factory, monkeypatch):
    explorer = EveryPosition()
    monkeypatch.setattr(explorer_service, "explorer_moves", explorer)
    engine_keys = []

    async def engine(db, key, **kwargs):
        engine_keys.append((key, kwargs.get("wait")))
        board = chess.Board(key + " 0 1")
        move = next(iter(board.legal_moves), None)
        return [EngineMove(move.uci(), board.san(move), 20)] if move else []
    monkeypatch.setattr(repertoire_routes, "get_engine_lines", engine)
    monkeypatch.setattr(builder_prefetch, "get_engine_lines", engine)

    async with factory() as s:
        user = User(username="course_prefetch")
        s.add(user)
        await s.flush()
        # A short spine, deep enough for many recommended moves after it
        course = OpeningCourse(user_id=user.id, color="white", name="King's Pawn", eco="C20",
                               spine_uci="e2e4 e7e5", entry_ply=2, depth=12)
        s.add(course)
        await s.commit()
        uid, cid = user.id, course.id

    claude = FakeClaude()
    app = SimpleNamespace(state=SimpleNamespace(builder_jobs={}, oauth_http=None,
                                                masters_book=None))
    await builder_prefetch._run_course(app, uid, cid, [], factory, claude)

    assert 1 <= len(claude.direct_calls) <= 4
    assert len(claude.direct_calls) == 4  # 1.e4 and three recommended moves after it
    assert all(wait == 0 for _, wait in engine_keys)
    stored = await _explanations(factory)
    assert len(stored) == 4 and stored[0].position_key == START

    # Run again: everything is explained already, so no further calls
    await builder_prefetch._run_course(app, uid, cid, [], factory, claude)
    assert len(claude.direct_calls) == 4


@pytest.mark.asyncio
async def test_schedule_course_prefetch_off_when_disabled(monkeypatch):
    monkeypatch.setattr(settings, "BUILDER_PREFETCH", False)
    app = SimpleNamespace(state=SimpleNamespace(builder_jobs={}))
    assert builder_prefetch.schedule_course_prefetch(app, 1, 2, []) is None
    assert app.state.builder_jobs == {}
