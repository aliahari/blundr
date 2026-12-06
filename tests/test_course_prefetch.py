"""Preparing a course ahead of the user, and explanations without waiting for a
batch (opening-course.md, "Getting explanations in time", "Speed: preparing
ahead"; task 7). No real API calls: Claude is the fake from test_explanations."""
import asyncio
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
from tests.test_explanations import GOOD, FakeClaude, _key, _message

START = chess.Board().epd()


@pytest_asyncio.fixture
async def factory(tmp_path, monkeypatch):
    engine = create_async_engine(f"sqlite+aiosqlite:///{tmp_path / 'course_prefetch.db'}")
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)
    factory = async_sessionmaker(engine, expire_on_commit=False)
    monkeypatch.setattr(explanation_service, "async_session", factory)  # the detached store's
    yield factory
    for task in list(explanation_service._direct_tasks):
        task.cancel()
    await asyncio.gather(*explanation_service._direct_tasks, return_exceptions=True)
    await engine.dispose()


@pytest.fixture(autouse=True)
def fresh_day_count(monkeypatch):
    monkeypatch.setattr(explanation_service, "_direct_calls", {})
    monkeypatch.setattr(explanation_service, "_in_flight", set())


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


@pytest.mark.asyncio
async def test_refused_answer_is_not_paid_for_again(factory):
    claude = FakeClaude()
    claude.direct_reply = _message(GOOD, stop_reason="refusal")
    async with factory() as db:
        assert await explain_now(db, claude, "white", [], "e2e4") is False
    assert [(e.source, e.move_uci) for e in await _explanations(factory)] == [("refused", "e2e4")]
    async with factory() as db:
        assert await explain_now(db, claude, "white", [], "e2e4") is False
    assert len(claude.direct_calls) == 1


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


def _fake_data(monkeypatch):
    """Every position answered: one reply at the user's level, one engine move."""
    monkeypatch.setattr(explorer_service, "explorer_moves", EveryPosition())
    engine_keys = []

    async def engine(db, key, **kwargs):
        engine_keys.append((key, kwargs.get("wait")))
        board = chess.Board(key + " 0 1")
        move = next(iter(board.legal_moves), None)
        return [EngineMove(move.uci(), board.san(move), 20)] if move else []
    monkeypatch.setattr(repertoire_routes, "get_engine_lines", engine)
    monkeypatch.setattr(builder_prefetch, "get_engine_lines", engine)
    return engine_keys


async def _course(factory):
    async with factory() as s:
        user = User(username="course_prefetch")
        s.add(user)
        await s.flush()
        # A short spine, deep enough for many recommended moves after it
        course = OpeningCourse(user_id=user.id, color="white", name="King's Pawn", eco="C20",
                               spine_uci="e2e4 e7e5", entry_ply=2, depth=12)
        s.add(course)
        await s.commit()
        return user.id, course.id


def _app():
    return SimpleNamespace(state=SimpleNamespace(builder_jobs={}, oauth_http=None,
                                                 masters_book=None))


@pytest.mark.asyncio
async def test_prefetch_window_limits(factory, monkeypatch):
    engine_keys = _fake_data(monkeypatch)
    uid, cid = await _course(factory)

    claude = FakeClaude()
    app = _app()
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
async def test_cancelled_job_keeps_the_paid_call(factory, monkeypatch):
    """A newer job replacing one mid-call: the call finishes and is stored,
    and the newer job doesn't pay for the same move again."""
    _fake_data(monkeypatch)
    monkeypatch.setattr(builder_prefetch, "COURSE_USER_MOVES", 1)
    uid, cid = await _course(factory)
    release = asyncio.Event()

    class Blocking(FakeClaude):
        async def create_with_fallback(self, params):
            self.direct_calls.append(params)
            await release.wait()
            return self.direct_reply
    claude = Blocking()
    app = _app()

    first = asyncio.create_task(builder_prefetch._run_course(app, uid, cid, [], factory, claude))
    while not claude.direct_calls:
        await asyncio.sleep(0.01)
    first.cancel()
    with pytest.raises(asyncio.CancelledError):
        await first
    # 1.e4 is in flight: the newer job doesn't wait on (or pay for) it again
    await asyncio.wait_for(builder_prefetch._run_course(app, uid, cid, [], factory, claude), 5)
    release.set()
    await asyncio.wait_for(asyncio.gather(*explanation_service._direct_tasks), 5)

    assert len(claude.direct_calls) == 1
    (row,) = await _explanations(factory)
    assert (row.position_key, row.move_uci) == (START, "e2e4")
    assert explanation_service._in_flight == set()


@pytest.mark.asyncio
async def test_schedule_course_prefetch_off_when_disabled(monkeypatch):
    monkeypatch.setattr(settings, "BUILDER_PREFETCH", False)
    app = SimpleNamespace(state=SimpleNamespace(builder_jobs={}))
    assert builder_prefetch.schedule_course_prefetch(app, 1, 2, []) is None
    assert app.state.builder_jobs == {}


@pytest.mark.asyncio
async def test_course_explanations_queue_the_whole_course(factory, monkeypatch):
    """Every move the course teaches is queued for the batch, once; going
    deeper adds only the new ones."""
    from app.models.db_models import ExplanationRequest

    _fake_data(monkeypatch)

    async def two_replies(db, http, *, user_id, token, key, band, timeout=None):
        board = chess.Board(key + " 0 1")
        return [ExplorerMove(uci=m.uci(), san=board.san(m), games=500, white=200, draws=100,
                             black=200) for m in list(board.legal_moves)[:2]]
    monkeypatch.setattr(explorer_service, "explorer_moves", two_replies)
    uid, cid = await _course(factory)
    async with factory() as s:
        course = await s.get(OpeningCourse, cid)
        course.depth = 4
        await s.commit()
    app = _app()
    added = await builder_prefetch._run_course_explanations(app, uid, cid, factory)
    async with factory() as s:
        rows = (await s.scalars(select(ExplanationRequest))).all()
    assert added == len(rows) > 4  # past the four moves the step prefetch covers
    assert rows[0].position_key == START and rows[0].move_uci == "e2e4"
    assert all(r.color == "white" for r in rows)

    # Again: all queued already
    assert await builder_prefetch._run_course_explanations(app, uid, cid, factory) == 0
    # Deeper: only the new moves
    async with factory() as s:
        course = await s.get(OpeningCourse, cid)
        course.depth = 6
        await s.commit()
    more = await builder_prefetch._run_course_explanations(app, uid, cid, factory)
    async with factory() as s:
        total = len((await s.scalars(select(ExplanationRequest))).all())
    assert more > 0 and total == len(rows) + more


@pytest.mark.asyncio
async def test_schedule_course_explanations_off_when_disabled(monkeypatch):
    monkeypatch.setattr(settings, "BUILDER_PREFETCH", False)
    assert builder_prefetch.schedule_course_explanations(_app(), 1, 1) is None


@pytest.mark.asyncio
async def test_finish_direct_calls_waits_then_cancels(monkeypatch):
    # Shutdown lets a paid call that's nearly done finish, and cancels one still running
    done = asyncio.Event()

    async def quick():
        await asyncio.sleep(0.01)
        done.set()

    slow_started = asyncio.Event()

    async def slow():
        slow_started.set()
        await asyncio.sleep(60)

    tasks: set[asyncio.Task] = set()
    monkeypatch.setattr(explanation_service, "_direct_tasks", tasks)
    for coro in (quick(), slow()):
        task = asyncio.create_task(coro)
        tasks.add(task)
        task.add_done_callback(tasks.discard)
    await slow_started.wait()

    cancelled = await explanation_service.finish_direct_calls(timeout_s=0.2)
    assert done.is_set()
    assert cancelled == 1
    await asyncio.sleep(0)
    assert tasks == set()


@pytest.mark.asyncio
async def test_finish_direct_calls_nothing_running(monkeypatch):
    monkeypatch.setattr(explanation_service, "_direct_tasks", set())
    assert await explanation_service.finish_direct_calls(timeout_s=0.1) == 0


async def _two_replies_setup(factory, monkeypatch):
    _fake_data(monkeypatch)

    async def two_replies(db, http, *, user_id, token, key, band, timeout=None):
        board = chess.Board(key + " 0 1")
        return [ExplorerMove(uci=m.uci(), san=board.san(m), games=500, white=200, draws=100,
                             black=200) for m in list(board.legal_moves)[:2]]
    monkeypatch.setattr(explorer_service, "explorer_moves", two_replies)
    uid, cid = await _course(factory)
    async with factory() as s:
        course = await s.get(OpeningCourse, cid)
        course.depth = 4
        await s.commit()
    return uid, cid


async def _plan(factory, cid):
    async with factory() as s:
        course = await s.get(OpeningCourse, cid)
        return course.planned_variations, course.planned_complete


@pytest.mark.asyncio
async def test_course_explanations_store_the_plan(factory, monkeypatch):
    uid, cid = await _two_replies_setup(factory, monkeypatch)
    await builder_prefetch._run_course_explanations(_app(), uid, cid, factory)
    planned, complete = await _plan(factory, cid)
    assert planned is not None and planned > 1
    assert complete == 1


@pytest.mark.asyncio
async def test_plan_incomplete_when_capped(factory, monkeypatch):
    uid, cid = await _two_replies_setup(factory, monkeypatch)
    monkeypatch.setattr(builder_prefetch, "COURSE_EXPLAIN_MAX", 2)
    await builder_prefetch._run_course_explanations(_app(), uid, cid, factory)
    planned, complete = await _plan(factory, cid)
    assert planned is not None and complete == 0


@pytest.mark.asyncio
async def test_cancelled_job_writes_no_plan(factory, monkeypatch):
    uid, cid = await _two_replies_setup(factory, monkeypatch)

    async def cancelled(*args, **kwargs):
        raise asyncio.CancelledError

    monkeypatch.setattr(explanation_service, "request_explanations", cancelled)
    with pytest.raises(asyncio.CancelledError):
        await builder_prefetch._run_course_explanations(_app(), uid, cid, factory)
    assert await _plan(factory, cid) == (None, 0)
