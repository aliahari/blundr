"""The Lichess tablebase client and its cache (Phase 4 F1, D5). No network."""
import json
from datetime import datetime, timedelta

import chess
import httpx
import pytest
import pytest_asyncio
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

from app.db import Base
from app.models.db_models import TablebaseCache
from app.services import tablebase
from app.services.tablebase import Tablebase, TbMove, TbResult, tb_key

BASE = "https://tablebase.test"
# KPK, white to move: 3 pieces, no castling rights
KPK = chess.Board("8/8/8/8/8/4k3/4P3/4K3 w - - 0 1")


@pytest_asyncio.fixture
async def db(tmp_path):
    engine = create_async_engine(f"sqlite+aiosqlite:///{tmp_path / 'tb.db'}")
    async with engine.connect() as conn:
        await conn.exec_driver_sql("PRAGMA journal_mode=WAL")  # as the app's database
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)
    factory = async_sessionmaker(engine, expire_on_commit=False)
    async with factory() as session:
        yield session
    await engine.dispose()


@pytest.fixture(autouse=True)
def clean_backoff():
    tablebase._reset()
    yield
    tablebase._reset()


BODY = {
    "category": "win",
    "dtz": 1,
    "moves": [
        {"uci": "e1d2", "san": "Kd2", "category": "loss"},
        {"uci": "e1f2", "san": "Kf2", "category": "loss"},
        {"uci": "e2e4", "san": "e4", "category": "draw"},
    ],
}


class Fake:
    def __init__(self, status=200, body=BODY, raise_exc=None, text=None):
        self.status = status
        self.body = body
        self.raise_exc = raise_exc
        self.text = text
        self.requests: list[httpx.Request] = []

    def handler(self, request: httpx.Request) -> httpx.Response:
        self.requests.append(request)
        if self.raise_exc is not None:
            raise self.raise_exc
        if self.text is not None:
            return httpx.Response(self.status, text=self.text)
        if self.status != 200:
            return httpx.Response(self.status)
        return httpx.Response(200, json=self.body)

    def client(self) -> httpx.AsyncClient:
        return httpx.AsyncClient(transport=httpx.MockTransport(self.handler))


def test_tb_key_drops_move_counters():
    assert tb_key(KPK) == "8/8/8/8/8/4k3/4P3/4K3 w - -"


@pytest.mark.asyncio
async def test_probe_returns_category_and_moves(db):
    fake = Fake()
    async with fake.client() as http:
        result = await Tablebase(http, BASE).probe(db, KPK)
    assert result == TbResult("win", [TbMove("e1d2", "loss"), TbMove("e1f2", "loss"),
                                      TbMove("e2e4", "draw")])
    req = fake.requests[0]
    assert req.url.host == "tablebase.test" and req.url.path == "/standard"
    assert req.url.params["fen"] == KPK.fen()


@pytest.mark.asyncio
async def test_probe_cached(db):
    fake = Fake()
    async with fake.client() as http:
        tb = Tablebase(http, BASE)
        first = await tb.probe(db, KPK)
        # Same position, different move counters: same cache row
        again = KPK.copy()
        again.halfmove_clock, again.fullmove_number = 7, 40
        second = await tb.probe(db, again)
    assert len(fake.requests) == 1
    assert first == second
    row = await db.get(TablebaseCache, tb_key(KPK))
    assert row is not None and json.loads(row.body)["category"] == "win"
    assert row.fetched_at is not None


@pytest.mark.asyncio
async def test_probe_skips_big_or_castling(db):
    fake = Fake()
    big = chess.Board("4k3/pppp4/8/8/8/8/PPP5/4K3 w - - 0 1")  # 9 pieces
    assert len(big.piece_map()) == 9
    eight = chess.Board("4k3/ppp5/8/8/8/8/PPP5/4K3 w - - 0 1")
    assert len(eight.piece_map()) == 8
    castling = chess.Board("4k3/8/8/8/8/8/8/R3K3 w Q - 0 1")
    async with fake.client() as http:
        tb = Tablebase(http, BASE)
        assert await tb.probe(db, big) is None
        assert await tb.probe(db, eight) is None
        assert await tb.probe(db, castling) is None
    assert fake.requests == []


@pytest.mark.asyncio
async def test_probe_429_backs_off(db, monkeypatch):
    now = [datetime(2026, 12, 5, 12, 0, 0)]
    monkeypatch.setattr(tablebase, "_now", lambda: now[0])
    fake = Fake(status=429)
    async with fake.client() as http:
        tb = Tablebase(http, BASE)
        assert await tb.probe(db, KPK) is None
        now[0] += timedelta(seconds=30)
        fake.status = 200
        assert await tb.probe(db, KPK) is None
        assert len(fake.requests) == 1
        now[0] += timedelta(seconds=31)
        assert await tb.probe(db, KPK) == TbResult("win", [TbMove("e1d2", "loss"),
                                                          TbMove("e1f2", "loss"),
                                                          TbMove("e2e4", "draw")])
        assert len(fake.requests) == 2


@pytest.mark.asyncio
@pytest.mark.parametrize("fake", [
    Fake(status=500),
    Fake(raise_exc=httpx.ReadTimeout("slow")),
    Fake(raise_exc=httpx.ConnectError("down")),
    Fake(text="not json"),
    Fake(body={"moves": []}),  # no category
    Fake(body={"category": "win", "moves": [{"san": "Kd2"}]}),  # a move without uci
], ids=["500", "timeout", "connect", "bad-json", "no-category", "bad-move"])
async def test_probe_error_returns_none(db, fake):
    async with fake.client() as http:
        assert await Tablebase(http, BASE).probe(db, KPK) is None
    assert len(fake.requests) == 1
    assert await db.get(TablebaseCache, tb_key(KPK)) is None


@pytest.mark.asyncio
async def test_failed_cache_write_still_answers(db, monkeypatch):
    async def broken(*args, **kwargs):
        raise tablebase.SQLAlchemyError("disk full")
    monkeypatch.setattr(tablebase, "_save", broken)
    fake = Fake()
    async with fake.client() as http:
        result = await Tablebase(http, BASE).probe(db, KPK)
    assert result is not None and result.category == "win"


def test_app_has_a_shared_tablebase_with_the_blundr_user_agent():
    from app.main import app
    from app.services.lichess_client import USER_AGENT
    from tests.conftest import client  # noqa: F401  (the one shared TestClient started the app)

    tb = app.state.tablebase
    assert isinstance(tb, Tablebase)
    assert tb.client.headers["User-Agent"] == USER_AGENT
    # conftest points the setting away from the live tablebase; the default is Lichess's
    from app.config import Settings, settings
    assert tb.base_url == settings.TABLEBASE_URL == "http://127.0.0.1:9"
    assert Settings.model_fields["TABLEBASE_URL"].default == "https://tablebase.lichess.ovh"
