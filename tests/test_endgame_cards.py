"""Phase 4 F2, task 1: one `endgame` review card per missed endgame (specs/features/04-endgames,
R6, R6.1, D4, D10), skipped when a themed tactic already drills the same move.

The service tests run on their own temporary database with a scripted engine over F1's
`qualifying` game (no Stockfish): the user's move 31 is the mistake. The API tests use the
shared test database and client.
"""

import json
from datetime import datetime

import chess
import chess.engine
import pytest
import pytest_asyncio
from sqlalchemy import create_engine, func, select
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

from app.db import _backfill_endgame_cards
from app.models.db_models import (
    AnalyzedGame,
    Base,
    Endgame,
    ReviewCard,
    ReviewLog,
    Tactic,
    User,
)
from app.services.endgame_service import check_game
from tests.conftest import client
from tests.test_blundr_features import _TEST_DB_PATH
from tests.test_endgame_detection import GAMES
from tests.test_endgame_stats import _endgame as _api_endgame
from tests.test_endgame_stats import _game as _api_game
from tests.test_tactics_api import _tactic as _api_tactic
from tests.test_tactics_api import _user

MISTAKE = GAMES["qualifying"]["mistake_ply"]  # 31


# --- service level: a temporary database --------------------------------------------------


@pytest_asyncio.fixture
async def env(tmp_path):
    engine = create_async_engine(f"sqlite+aiosqlite:///{tmp_path / 'endgame_cards.db'}")
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)
    sessions = async_sessionmaker(engine, expire_on_commit=False)
    async with sessions() as session:
        yield engine, session
    await engine.dispose()


class _ScriptedEngine:
    """Answers by position: White's cp and the PV's first move, keyed by FEN."""

    def __init__(self, script: dict[str, tuple[int, str]]):
        self.script = script

    async def analyse(self, board, limit, **kwargs):
        cp, first = self.script[board.fen()]
        return {"score": chess.engine.PovScore(chess.engine.Cp(cp), chess.WHITE),
                "pv": [chess.Move.from_uci(first)]}


def _scripted(before_cp: int = 0) -> _ScriptedEngine:
    """The qualifying game (White, lost) scored `before_cp` up to the position before ply 31
    (0: a draw, 500: a win), -2 after it, lost from ply 32; d6e5 was best before ply 31."""
    positions = GAMES["qualifying"]["positions"]
    board = chess.Board()
    script = {}
    for k in range(len(positions) + 1):
        cp = before_cp if k <= 30 else -200 if k == 31 else -500
        nxt = positions[k]["uci"] if k < len(positions) else "a1a1"
        script[board.fen()] = (cp, "d6e5" if k == 30 else nxt)
        if k < len(positions):
            board.push_uci(positions[k]["uci"])
    return _ScriptedEngine(script)


_n = iter(range(1, 10_000))


async def _game(db) -> AnalyzedGame:
    data = GAMES["qualifying"]
    name = f"egc{next(_n)}"
    user = User(username=name, lichess_username=name)
    db.add(user)
    await db.flush()
    game = AnalyzedGame(
        user_id=user.id, lichess_game_id=name, lichess_username=name,
        user_color=data["user_color"], white_name="w", black_name="b", result=data["result"],
        played_at=datetime(2026, 11, 1), positions=json.dumps(data["positions"]),
        termination=data["termination"],
    )
    db.add(game)
    await db.flush()
    return game


async def _tactic(db, game: AnalyzedGame, ply: int, outcome: str, themes: list[str]) -> Tactic:
    tactic = Tactic(
        user_id=game.user_id, game_id=game.id, ply=ply, outcome=outcome, fen_before="fen",
        played_uci="a1a2", played_san="Ra2", best_uci="a1a8", best_san="Ra8",
        eval_best_cp=400, eval_played_cp=0, line="{}", themes=json.dumps(themes),
        explanation="", detector_version=1,
    )
    db.add(tactic)
    await db.flush()
    return tactic


async def _endgame_row(db, game: AnalyzedGame, ply: int = 52, target: str = "win") -> Endgame:
    row = Endgame(
        user_id=game.user_id, game_id=game.id, ply=ply, fen_start="8/8/8/8/8/8/8/8 w - - 0 1",
        target=target, actual="loss", played_uci="a1a2", played_san="Ra2", best_uci="a1a8",
        best_san="Ra8", line="[]", ending_type="rook", detector_version=1,
    )
    db.add(row)
    await db.flush()
    return row


async def _cards(db, endgame_id: int | None = None) -> list[ReviewCard]:
    stmt = select(ReviewCard).where(ReviewCard.kind == "endgame")
    if endgame_id is not None:
        stmt = stmt.where(ReviewCard.endgame_id == endgame_id)
    stmt = stmt.order_by(ReviewCard.id).execution_options(populate_existing=True)
    return list((await db.scalars(stmt)).all())


async def _backfill(engine) -> None:
    async with engine.begin() as conn:
        await conn.run_sync(_backfill_endgame_cards)


@pytest.mark.asyncio
async def test_new_endgame_gets_card(env):
    _, db = env
    game = await _game(db)
    row = await check_game(db, _scripted(0), None, game)
    await db.commit()
    assert row is not None and row.ply == MISTAKE and row.target == "draw"
    cards = await _cards(db)
    assert len(cards) == 1
    card = cards[0]
    assert (card.kind, card.card_type, card.step) == ("endgame", "hold", 0)
    assert card.endgame_id == row.id and card.user_id == game.user_id
    assert card.stability is None and card.last_reviewed_at is None

    win_game = await _game(db)
    win = await check_game(db, _scripted(500), None, win_game)
    await db.commit()
    assert win.target == "win"
    assert [c.card_type for c in await _cards(db, win.id)] == ["convert"]


@pytest.mark.asyncio
async def test_backfill_cards_idempotent(env):
    engine, db = env
    first = await _endgame_row(db, await _game(db), target="win")
    second = await _endgame_row(db, await _game(db), target="draw")
    await db.commit()
    assert await _cards(db) == []

    await _backfill(engine)
    cards = await _cards(db)
    assert {(c.endgame_id, c.card_type, c.step) for c in cards} == {
        (first.id, "convert", 0), (second.id, "hold", 0)}
    assert {c.endgame_id: c.user_id for c in cards} == {
        first.id: first.user_id, second.id: second.user_id}

    await _backfill(engine)
    assert len(await _cards(db)) == 2


@pytest.mark.asyncio
async def test_rerun_keeps_card(env):
    _, db = env
    game = await _game(db)
    row = await check_game(db, _scripted(0), None, game)
    await db.commit()
    (card,) = await _cards(db)
    card.stability, card.difficulty, card.fsrs_state, card.fsrs_step = 3.2, 5.1, 2, None
    db.add(ReviewLog(user_id=game.user_id, card_id=card.id, grade="good"))
    await db.commit()
    card_id = card.id

    game.endgames_version = None
    again = await check_game(db, _scripted(0), None, game)
    await db.commit()
    assert again.id == row.id
    (kept,) = await _cards(db)
    assert kept.id == card_id
    assert (kept.stability, kept.difficulty, kept.fsrs_state, kept.card_type) == (
        3.2, 5.1, 2, "hold")

    # The target changes on a re-detection: the card's type follows, in place
    game.endgames_version = None
    await check_game(db, _scripted(500), None, game)
    await db.commit()
    (changed,) = await _cards(db)
    assert (changed.id, changed.card_type, changed.stability) == (card_id, "convert", 3.2)

    # No longer qualifies (a win): the row, its card and the card's history go
    game.result = "1-0"
    game.endgames_version = None
    assert await check_game(db, _scripted(500), None, game) is None
    await db.commit()
    assert await db.scalar(select(func.count()).select_from(Endgame)) == 0
    assert await _cards(db) == []
    assert await db.scalar(
        select(func.count()).select_from(ReviewLog).where(ReviewLog.card_id == card_id)) == 0


@pytest.mark.asyncio
async def test_tactic_duplicate_gets_no_card(env):
    engine, db = env
    # From the detector: a themed missed tactic on the mistake's move
    game = await _game(db)
    await _tactic(db, game, MISTAKE, "missed", ["hanging_piece"])
    row = await check_game(db, _scripted(0), None, game)
    await db.commit()
    assert row is not None
    assert await _cards(db, row.id) == []

    # From the backfill: the same, at ply 52
    dup_game = await _game(db)
    dup = await _endgame_row(db, dup_game, ply=52)
    await _tactic(db, dup_game, 52, "missed", ["hanging_piece"])
    # Not duplicates: an untagged "allowed" tactic there, a "found" one, a themed one elsewhere
    cases = []
    for outcome, themes, ply in (("allowed", [], 52), ("found", ["fork"], 52),
                                 ("missed", ["fork"], 50)):
        g = await _game(db)
        await _tactic(db, g, ply, outcome, themes)
        cases.append(await _endgame_row(db, g, ply=52))
    await db.commit()

    await _backfill(engine)
    assert await _cards(db, row.id) == []
    assert await _cards(db, dup.id) == []
    for case in cases:
        assert len(await _cards(db, case.id)) == 1, case.id

    # The detector agrees on a non-duplicate: an untagged allowed tactic doesn't stop the card
    other = await _game(db)
    await _tactic(db, other, MISTAKE, "allowed", [])
    made = await check_game(db, _scripted(0), None, other)
    await db.commit()
    assert len(await _cards(db, made.id)) == 1


@pytest.mark.asyncio
async def test_later_tactic_keeps_card(env):
    engine, db = env
    game = await _game(db)
    row = await check_game(db, _scripted(0), None, game)
    await db.commit()
    (card,) = await _cards(db, row.id)

    await _tactic(db, game, MISTAKE, "missed", ["pin"])
    game.endgames_version = None
    await check_game(db, _scripted(0), None, game)
    await db.commit()
    await _backfill(engine)
    assert [c.id for c in await _cards(db, row.id)] == [card.id]


# --- API level: the shared test database --------------------------------------------------


def _backfill_shared() -> None:
    engine = create_engine(f"sqlite:///{_TEST_DB_PATH}")
    try:
        with engine.begin() as conn:
            _backfill_endgame_cards(conn)
    finally:
        engine.dispose()


def _due(h, **params) -> list[dict]:
    r = client.get("/api/reviews/due", headers=h, params=params)
    assert r.status_code == 200, r.text
    return r.json()


def test_due_queue_serves_endgame():
    h, uid = _user("egc_due", max_new=1)
    _api_endgame(uid, _api_game(uid, "2026-11-01 10:00:00", eval_cp=500), target="win")
    _api_endgame(uid, _api_game(uid, "2026-11-02 10:00:00", eval_cp=500), target="draw")
    _backfill_shared()

    due = _due(h, kind="endgame")
    assert len(due) == 1  # one new item a day
    assert (due[0]["kind"], due[0]["card_type"], due[0]["step"]) == ("endgame", "convert", 0)
    r = client.post(f"/api/reviews/{due[0]['card_id']}", headers=h, json={"correct": True})
    assert r.status_code == 200, r.text
    assert _due(h, kind="endgame") == []  # today's slot is used
    more = _due(h, kind="endgame", extra_new=1)
    assert [c["card_type"] for c in more] == ["hold"]


def test_answer_schedules_with_fsrs():
    h, uid = _user("egc_fsrs")
    _api_endgame(uid, _api_game(uid, "2026-11-01 10:00:00", eval_cp=500))
    _backfill_shared()
    (card,) = _due(h, kind="endgame")
    r = client.post(f"/api/reviews/{card['card_id']}", headers=h, json={"correct": True})
    assert r.status_code == 200, r.text

    import sqlite3
    con = sqlite3.connect(str(_TEST_DB_PATH))
    try:
        stability = con.execute("SELECT stability FROM review_cards WHERE id = ?",
                                (card["card_id"],)).fetchone()[0]
        grades = [g for (g,) in con.execute(
            "SELECT grade FROM review_logs WHERE card_id = ?", (card["card_id"],))]
    finally:
        con.close()
    assert stability is not None
    assert grades == ["good"]


def test_list_marks_in_tactics():
    h, uid = _user("egc_list")
    dup_game = _api_game(uid, "2026-11-02 10:00:00", eval_cp=500)
    dup = _api_endgame(uid, dup_game)  # ply 41
    _api_tactic(uid, dup_game, "missed", ply=41, themes=["back_rank_mate"])
    plain_game = _api_game(uid, "2026-11-01 10:00:00", eval_cp=500)
    plain = _api_endgame(uid, plain_game)
    _api_tactic(uid, plain_game, "allowed", ply=41, themes=[])
    r = client.get("/api/endgames", headers=h)
    assert r.status_code == 200, r.text
    assert {e["id"]: e["in_tactics"] for e in r.json()} == {dup: True, plain: False}
    _backfill_shared()
    assert len(_due(h, kind="endgame")) == 1  # the duplicate has no card
