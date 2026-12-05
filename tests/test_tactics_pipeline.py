"""Phase 3, task 7: the tactics pipeline, its backfill and the blunder-card migration
(specs/features/03-tactics/design.md D1, D5, D6; requirements R5).

Each test runs on its own temporary SQLite file. Games are built by hand: the fork game below
(1.Nc3 c5 2.Nb5 e6 3.h3 Qh4 4.e3?, missing 4.Nc7+ forking the king and the a8 rook) with
made-up evals that put the gap on White's 4th move (ply 7). Tests that need exact findings
replace ``tactics_engine.check_candidate`` with a fake; the ones marked ``needs_stockfish`` go
through the real engine.
"""

import asyncio
import json
import shutil
from datetime import datetime

import chess
import pytest
import pytest_asyncio
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

from app.config import settings
from app.models.db_models import (
    AnalyzedGame,
    Base,
    Blunder,
    ReviewCard,
    ReviewLog,
    Tactic,
    User,
    new_review_card,
)
from app.models.game import LichessGame, Player
from app.services import analysis_service, tactics_backfill, tactics_engine, tactics_service
from app.services.analysis_service import AnalysisJob
from app.services.tactics_backfill import TacticsJob, start_tactics_backfill
from app.services.tactics_engine import LinePly, TacticFinding
from app.services.tactics_service import DETECTOR_VERSION, process_game

needs_stockfish = pytest.mark.skipif(
    shutil.which(settings.STOCKFISH_PATH) is None, reason="Stockfish not on PATH"
)

FORK_SANS = ["Nc3", "c5", "Nb5", "e6", "h3", "Qh4", "e3"]
FORK_PLY = 7


def _positions(sans: list[str], evals: dict[int, int] | None = None, best: dict | None = None,
               null_evals: bool = False) -> list[dict]:
    """positions entries for a SAN game: eval 30 after every move unless given (by ply)."""
    board = chess.Board()
    out = []
    for ply, san in enumerate(sans, start=1):
        move = board.push_san(san)
        out.append({
            "san": san,
            "uci": move.uci(),
            "eval_cp": None if null_evals else (evals or {}).get(ply, 30),
            "best_uci": None if null_evals else (best or {}).get(ply, move.uci()),
        })
    return out


def _fork_positions() -> list[dict]:
    # +4.5 after 3...Qh4 (Nc7+ is on), 0 after 4.e3: a 450 cp gap at ply 7.
    return _positions(FORK_SANS, evals={6: 450, 7: 0}, best={7: "b5c7"})


def _fen_before(sans: list[str], ply: int) -> str:
    board = chess.Board()
    for san in sans[: ply - 1]:
        board.push_san(san)
    return board.fen()


@pytest_asyncio.fixture
async def factory(tmp_path, monkeypatch):
    engine = create_async_engine(f"sqlite+aiosqlite:///{tmp_path / 'pipeline.db'}")
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)
    sessions = async_sessionmaker(engine, expire_on_commit=False)
    monkeypatch.setattr(analysis_service, "async_session", sessions)
    monkeypatch.setattr(tactics_backfill, "async_session", sessions)
    yield sessions
    await engine.dispose()


async def _user(s, name: str = "tac") -> User:
    user = User(username=name, lichess_username=name)
    s.add(user)
    await s.flush()
    return user


async def _game(s, user: User, positions: list[dict] | None, lichess_id: str = "g1",
                played_at: datetime = datetime(2026, 11, 1), initial: int | None = 20) -> AnalyzedGame:
    game = AnalyzedGame(
        user_id=user.id, lichess_game_id=lichess_id, lichess_username=user.username,
        user_color="white", white_name=user.username, black_name="opp", result="1-0",
        played_at=played_at,
        positions=None if positions is None else json.dumps(positions),
        user_moves=None if positions is None else (len(positions) + 1) // 2,
        initial_eval_cp=initial,
    )
    s.add(game)
    await s.flush()
    return game


async def _fork_blunder(s, game: AnalyzedGame, punish: bool = True) -> tuple[Blunder, ReviewCard, ReviewCard | None]:
    """The fork game's 4.e3 as an old Blunder, with a reviewed avoid card (2 logs) and a punish
    card (1 log)."""
    blunder = Blunder(
        user_id=game.user_id, game_id=game.id, ply=FORK_PLY,
        fen_before=_fen_before(FORK_SANS, FORK_PLY),
        move_played_uci="e2e3", move_played_san="e3", best_move_uci="b5c7", best_move_san="Nc7+",
        refutation_uci="h4h5" if punish else None, refutation_san="Qh5" if punish else None,
        refutation_line=json.dumps([
            {"move_uci": "h4h5", "move_san": "Qh5", "eval_cp": 0},
            {"move_uci": "g1f3", "move_san": "Nf3", "eval_cp": 0},
            {"move_uci": "h5g6", "move_san": "Qg6", "eval_cp": 0},
        ]) if punish else None,
        eval_before_cp=450, eval_after_cp=-1500, win_prob_drop=40.0,
    )
    s.add(blunder)
    await s.flush()
    avoid = new_review_card(user_id=game.user_id, kind="blunder", card_type="avoid",
                            blunder_id=blunder.id)
    avoid.ease, avoid.interval_days, avoid.repetitions, avoid.lapses = 2.2, 6.0, 2, 1
    avoid.due_at = datetime(2026, 12, 5, 9, 30)
    avoid.last_reviewed_at = datetime(2026, 11, 29, 9, 30)
    avoid.created_at = datetime(2026, 11, 2)
    s.add(avoid)
    punish_card = None
    if punish:
        punish_card = new_review_card(user_id=game.user_id, kind="blunder", card_type="punish",
                                      blunder_id=blunder.id)
        punish_card.ease, punish_card.interval_days, punish_card.repetitions = 2.6, 1.0, 1
        punish_card.due_at = datetime(2026, 12, 1, 8, 0)
        punish_card.last_reviewed_at = datetime(2026, 11, 30, 8, 0)
        punish_card.created_at = datetime(2026, 11, 2)
        s.add(punish_card)
    await s.flush()
    for when, grade in ((datetime(2026, 11, 23), "good"), (datetime(2026, 11, 29), "good")):
        s.add(ReviewLog(user_id=game.user_id, card_id=avoid.id, grade=grade, reviewed_at=when))
    if punish_card is not None:
        s.add(ReviewLog(user_id=game.user_id, card_id=punish_card.id, grade="easy",
                        reviewed_at=datetime(2026, 11, 30)))
    await s.flush()
    return blunder, avoid, punish_card


def _missed() -> TacticFinding:
    return TacticFinding(
        outcome="missed", winner="user", start_fen=_fen_before(FORK_SANS, FORK_PLY),
        plies=[LinePly("b5c7", "Nc7+", ["b5c7"]), LinePly("e8d8", "Kd8", None),
               LinePly("c7a8", "Nxa8", ["c7a8"]), LinePly("b8c6", "Nc6", None)],
        themes=["fork"], explanation="Nc7 forks the king and the rook", avoid_moves=None,
    )


def _allowed() -> TacticFinding:
    return TacticFinding(
        outcome="allowed", winner="opponent", start_fen="(after e3)",
        plies=[LinePly("h4h5", "Qh5", ["h4h5"]), LinePly("g1f3", "Nf3", None),
               LinePly("h5b5", "Qxb5", ["h5b5"])],
        themes=["hanging_piece"], explanation="Qh5 wins the knight", avoid_moves=["b5c7"],
    )


@pytest.fixture
def fake_check(monkeypatch):
    """Replace the engine check: returns whatever `findings` holds, records each call."""
    state = {"findings": [], "calls": []}

    async def check(engine, board_before, played_uci, best_uci, cand, user_color):
        state["calls"].append((cand.ply, [m.uci() for m in board_before.move_stack], played_uci,
                               best_uci))
        return list(state["findings"])

    monkeypatch.setattr(tactics_engine, "check_candidate", check)
    return state


async def _cards(s, **where) -> list[ReviewCard]:
    q = select(ReviewCard).order_by(ReviewCard.id)
    for col, value in where.items():
        q = q.where(getattr(ReviewCard, col) == value)
    return list((await s.scalars(q)).all())


async def _logs(s, card_id: int) -> list[tuple]:
    rows = await s.execute(
        select(ReviewLog.id, ReviewLog.grade, ReviewLog.reviewed_at)
        .where(ReviewLog.card_id == card_id).order_by(ReviewLog.id))
    return [tuple(r) for r in rows]


def _sm2(card: ReviewCard) -> tuple:
    return (card.ease, card.interval_days, card.repetitions, card.lapses, card.due_at,
            card.last_reviewed_at, card.created_at, card.user_id)


async def _open_engine_once():
    return await analysis_service._open_engine()


# --- process_game -------------------------------------------------------------


@needs_stockfish
@pytest.mark.asyncio
async def test_process_game_creates_cards(factory):
    async with factory() as s:
        game = await _game(s, await _user(s), _fork_positions())
        engine = await _open_engine_once()
        try:
            written = await process_game(s, engine, game)
        finally:
            await engine.quit()
        await s.commit()

        tactics = (await s.scalars(select(Tactic))).all()
        assert written == 1
        assert [(t.ply, t.outcome) for t in tactics] == [(FORK_PLY, "missed")]
        t = tactics[0]
        assert "fork" in json.loads(t.themes)
        assert (t.best_uci, t.best_san, t.played_uci, t.played_san) == ("b5c7", "Nc7+", "e2e3", "e3")
        assert t.fen_before == _fen_before(FORK_SANS, FORK_PLY)
        assert (t.eval_best_cp, t.eval_played_cp) == (450, 0)
        assert t.detector_version == DETECTOR_VERSION and t.blunder_id is None
        line = json.loads(t.line)
        assert line["winner"] == "user"
        winner_steps = sum(1 for p in line["plies"] if p["accepted"] is not None)
        assert winner_steps >= 2
        cards = await _cards(s)
        assert [(c.kind, c.card_type, c.step, c.tactic_id) for c in cards] == [
            ("tactic", "find", step, t.id) for step in range(winner_steps)
        ]
        assert game.tactics_version == DETECTOR_VERSION


@pytest.mark.asyncio
async def test_process_game_passes_the_game_board(factory, fake_check):
    async with factory() as s:
        game = await _game(s, await _user(s), _fork_positions())
        await process_game(s, None, game)
    # The board the user faced, with the game's moves on its stack (the intermezzo rule)
    assert fake_check["calls"] == [
        (FORK_PLY, [p["uci"] for p in _fork_positions()[: FORK_PLY - 1]], "e2e3", "b5c7")
    ]


@pytest.mark.asyncio
async def test_process_game_idempotent(factory, fake_check):
    fake_check["findings"] = [_missed(), _allowed()]
    async with factory() as s:
        game = await _game(s, await _user(s), _fork_positions())
        assert await process_game(s, None, game) == 2
        await s.commit()

        async def snapshot():
            tactics = [(t.id, t.ply, t.outcome) for t in (await s.scalars(select(Tactic))).all()]
            cards = [(c.id, c.tactic_id, c.card_type, c.step) for c in await _cards(s)]
            return tactics, cards

        first = await snapshot()
        # missed: find 0, 1; allowed: spot 0, 1 (no avoid: the same move was missed)
        assert sorted((c[2], c[3]) for c in first[1]) == [
            ("find", 0), ("find", 1), ("spot", 0), ("spot", 1)]

        assert await process_game(s, None, game) == 0  # already at DETECTOR_VERSION
        await s.commit()
        assert await snapshot() == first

        # A re-tag (older version) updates the rows in place and adds no cards
        game.tactics_version = None
        fake_check["findings"] = [
            TacticFinding(**{**_missed().__dict__, "themes": ["fork", "trapped_piece"],
                             "explanation": "new words"}),
            _allowed(),
        ]
        assert await process_game(s, None, game) == 2
        await s.commit()
        assert await snapshot() == first
        missed = await s.scalar(select(Tactic).where(Tactic.outcome == "missed"))
        assert json.loads(missed.themes) == ["fork", "trapped_piece"]
        assert missed.explanation == "new words"


@pytest.mark.asyncio
async def test_found_gets_no_cards(factory, fake_check):
    found = TacticFinding(**{**_missed().__dict__, "outcome": "found"})
    fake_check["findings"] = [found]
    async with factory() as s:
        game = await _game(s, await _user(s), _fork_positions())
        assert await process_game(s, None, game) == 1
        assert [t.outcome for t in (await s.scalars(select(Tactic))).all()] == ["found"]
        assert await _cards(s) == []


@pytest.mark.asyncio
async def test_retag_keeps_rows_no_longer_found(factory, fake_check):
    fake_check["findings"] = [_missed()]
    async with factory() as s:
        game = await _game(s, await _user(s), _fork_positions())
        await process_game(s, None, game)
        await s.commit()
        game.tactics_version = None
        fake_check["findings"] = []
        assert await process_game(s, None, game) == 0
        await s.commit()
        assert [t.outcome for t in (await s.scalars(select(Tactic))).all()] == ["missed"]
        assert len(await _cards(s, kind="tactic")) == 2
        assert game.tactics_version == DETECTOR_VERSION


# --- migration of blunder cards (D6) ---------------------------------------------


@pytest.mark.asyncio
async def test_migrates_avoid_card(factory, fake_check):
    fake_check["findings"] = [_missed()]
    async with factory() as s:
        game = await _game(s, await _user(s), _fork_positions())
        blunder, avoid, _ = await _fork_blunder(s, game)
        await s.commit()
        avoid_id, before, logs_before = avoid.id, _sm2(avoid), await _logs(s, avoid.id)

    async with factory() as s:
        game = await s.get(AnalyzedGame, game.id)
        await process_game(s, None, game)
        await s.commit()

    async with factory() as s:
        card = await s.get(ReviewCard, avoid_id)
        missed = await s.scalar(select(Tactic).where(Tactic.outcome == "missed"))
        assert (card.kind, card.card_type, card.step) == ("tactic", "find", 0)
        assert card.tactic_id == missed.id and card.blunder_id is None
        assert _sm2(card) == before
        assert (card.ease, card.interval_days) == (2.2, 6.0)
        assert await _logs(s, avoid_id) == logs_before and len(logs_before) == 2
        assert missed.blunder_id == blunder.id
        # One card per slot: the migrated one is step 0, step 1 is new
        finds = await _cards(s, tactic_id=missed.id)
        assert [(c.id, c.card_type, c.step) for c in finds][0] == (avoid_id, "find", 0)
        assert [(c.card_type, c.step) for c in finds] == [("find", 0), ("find", 1)]


@pytest.mark.asyncio
async def test_missed_punish_card_retired(factory, fake_check):
    fake_check["findings"] = [_missed()]
    async with factory() as s:
        game = await _game(s, await _user(s), _fork_positions())
        blunder, _, punish = await _fork_blunder(s, game)
        await s.commit()
        punish_id, before, logs_before = punish.id, _sm2(punish), await _logs(s, punish.id)
        await process_game(s, None, game)
        await s.commit()

    async with factory() as s:
        card = await s.get(ReviewCard, punish_id)
        assert (card.kind, card.card_type, card.step, card.blunder_id, card.tactic_id) == (
            "blunder", "punish", 0, blunder.id, None)
        assert _sm2(card) == before
        assert await _logs(s, punish_id) == logs_before and len(logs_before) == 1


@pytest.mark.asyncio
async def test_missed_and_allowed_on_one_move(factory, fake_check):
    fake_check["findings"] = [_missed(), _allowed()]
    async with factory() as s:
        game = await _game(s, await _user(s), _fork_positions())
        blunder, avoid, punish = await _fork_blunder(s, game)
        await s.commit()
        avoid_sm2, punish_sm2 = _sm2(avoid), _sm2(punish)
        await process_game(s, None, game)
        await s.commit()

    async with factory() as s:
        missed = await s.scalar(select(Tactic).where(Tactic.outcome == "missed"))
        allowed = await s.scalar(select(Tactic).where(Tactic.outcome == "allowed"))
        a = await s.get(ReviewCard, avoid.id)
        p = await s.get(ReviewCard, punish.id)
        assert (a.kind, a.tactic_id, a.card_type, a.step, a.blunder_id) == (
            "tactic", missed.id, "find", 0, None)
        assert (p.kind, p.tactic_id, p.card_type, p.step, p.blunder_id) == (
            "tactic", allowed.id, "spot", 0, None)
        assert (_sm2(a), _sm2(p)) == (avoid_sm2, punish_sm2)
        assert missed.blunder_id == allowed.blunder_id == blunder.id
        # 2 find + 2 spot, no avoid (the find card drills that position), no duplicate slot
        slots = [(c.tactic_id, c.card_type, c.step) for c in await _cards(s, kind="tactic")]
        assert len(slots) == len(set(slots)) == 4
        assert "avoid" not in {card_type for _, card_type, _ in slots}
        assert await s.scalar(select(func.count()).select_from(ReviewLog)) == 3


@pytest.mark.asyncio
async def test_allowed_only(factory, fake_check):
    fake_check["findings"] = [_allowed()]
    async with factory() as s:
        game = await _game(s, await _user(s), _fork_positions())
        _, avoid, punish = await _fork_blunder(s, game)
        await s.commit()
        await process_game(s, None, game)
        await s.commit()

    async with factory() as s:
        allowed = await s.scalar(select(Tactic).where(Tactic.outcome == "allowed"))
        a = await s.get(ReviewCard, avoid.id)
        p = await s.get(ReviewCard, punish.id)
        assert (a.tactic_id, a.card_type, a.step) == (allowed.id, "avoid", 0)
        assert (p.tactic_id, p.card_type, p.step) == (allowed.id, "spot", 0)
        # The allowed row's best move is the game's best before the move
        assert (allowed.best_uci, allowed.best_san) == ("b5c7", "Nc7+")


@pytest.mark.asyncio
async def test_blunder_without_tactic_kept(factory, fake_check):
    fake_check["findings"] = []  # the new rules flag nothing at the blunder's ply
    async with factory() as s:
        game = await _game(s, await _user(s), _fork_positions())
        blunder, avoid, punish = await _fork_blunder(s, game)
        await s.commit()
        avoid_sm2, punish_sm2 = _sm2(avoid), _sm2(punish)
        assert await process_game(s, None, game) == 0
        await s.commit()

    async with factory() as s:
        tactics = (await s.scalars(select(Tactic))).all()
        assert len(tactics) == 1
        t = tactics[0]
        assert (t.outcome, json.loads(t.themes), t.blunder_id, t.ply) == (
            "allowed", [], blunder.id, FORK_PLY)
        assert json.loads(t.avoid_moves) == ["b5c7"]
        assert t.explanation == "Best was Nc7+"
        assert (t.eval_best_cp, t.eval_played_cp) == (450, -1000)  # clamped
        line = json.loads(t.line)
        assert line == {"winner": "opponent", "plies": [
            {"uci": "h4h5", "san": "Qh5", "accepted": ["h4h5"]},
            {"uci": "g1f3", "san": "Nf3", "accepted": None},
            {"uci": "h5g6", "san": "Qg6", "accepted": ["h5g6"]},
        ]}
        a = await s.get(ReviewCard, avoid.id)
        p = await s.get(ReviewCard, punish.id)
        assert (a.kind, a.tactic_id, a.card_type, a.step, a.blunder_id) == (
            "tactic", t.id, "avoid", 0, None)
        assert (p.kind, p.tactic_id, p.card_type, p.step, p.blunder_id) == (
            "tactic", t.id, "spot", 0, None)
        assert (_sm2(a), _sm2(p)) == (avoid_sm2, punish_sm2)
        assert await _cards(s, kind="blunder") == []


@pytest.mark.asyncio
async def test_blunder_that_ended_the_game(factory, fake_check):
    # No refutation (the move ended the game): only an avoid card, an empty line.
    async with factory() as s:
        game = await _game(s, await _user(s), _fork_positions())
        _, avoid, _ = await _fork_blunder(s, game, punish=False)
        await s.commit()
        await process_game(s, None, game)
        await s.commit()
        t = await s.scalar(select(Tactic))
        assert json.loads(t.line) == {"winner": "opponent", "plies": []}
        assert [(c.id, c.card_type, c.step) for c in await _cards(s)] == [(avoid.id, "avoid", 0)]


@pytest.mark.asyncio
async def test_taken_slot_without_history_gives_way(factory, fake_check):
    # A previous partial run left a fresh find 0 card: the reviewed blunder card takes the slot.
    fake_check["findings"] = [_missed()]
    async with factory() as s:
        game = await _game(s, await _user(s), _fork_positions())
        _, avoid, _ = await _fork_blunder(s, game)
        await process_game(s, None, game)
        await s.commit()
        missed = await s.scalar(select(Tactic).where(Tactic.outcome == "missed"))
        # Undo the migration by hand, as if it never ran, and leave a fresh card in the slot
        card = await s.get(ReviewCard, avoid.id)
        card.kind, card.tactic_id, card.blunder_id = "blunder", None, missed.blunder_id
        card.card_type = "avoid"
        await s.flush()
        s.add(new_review_card(user_id=game.user_id, kind="tactic", card_type="find", step=0,
                              tactic_id=missed.id))
        game.tactics_version = None
        await s.commit()

        await process_game(s, None, game)
        await s.commit()
        slot = await _cards(s, tactic_id=missed.id, card_type="find", step=0)
        assert [c.id for c in slot] == [avoid.id]
        assert slot[0].repetitions == 2


@pytest.mark.asyncio
async def test_taken_slot_with_history_is_kept(factory, fake_check):
    fake_check["findings"] = [_missed()]
    async with factory() as s:
        game = await _game(s, await _user(s), _fork_positions())
        await process_game(s, None, game)  # creates find 0, 1 before the blunder is known
        missed = await s.scalar(select(Tactic).where(Tactic.outcome == "missed"))
        taken = (await _cards(s, tactic_id=missed.id, step=0))[0]
        taken.last_reviewed_at = datetime(2026, 11, 28)
        s.add(ReviewLog(user_id=game.user_id, card_id=taken.id, grade="good"))
        _, avoid, _ = await _fork_blunder(s, game)
        game.tactics_version = None
        await s.commit()

        await process_game(s, None, game)
        await s.commit()
        slot = await _cards(s, tactic_id=missed.id, card_type="find", step=0)
        assert [c.id for c in slot] == [taken.id]
        old = await s.get(ReviewCard, avoid.id)
        assert (old.kind, old.card_type, old.tactic_id) == ("blunder", "avoid", None)
        assert len(await _logs(s, avoid.id)) == 2


# --- the analysis job (no new blunder cards) ------------------------------------


@needs_stockfish
@pytest.mark.asyncio
async def test_new_analysis_no_blunder_cards(factory):
    async with factory() as s:
        user = await _user(s, "tester")
        await s.commit()
    game = LichessGame(
        id="foolsmate", created_at=datetime(2026, 11, 1, 12, 0),
        white=Player(id="tester", name="Tester", color="white"),
        black=Player(id="opp", name="Opp", color="black"),
        moves=["f3", "e5", "g4", "Qh4#"], speed="blitz",
    )
    job = AnalysisJob(games_total=1)
    await analysis_service.run_analysis_job(job, user_id=user.id, lichess_username="tester",
                                            games=[game])
    assert job.state == "done"

    async with factory() as s:
        row = await s.scalar(select(AnalyzedGame))
        blunders = (await s.scalars(select(Blunder))).all()
        assert [b.ply for b in blunders] == [3]  # Blunder rows still written (blunder rate)
        assert await _cards(s, kind="blunder") == []
        assert row.tactics_version == DETECTOR_VERSION
        tactics = (await s.scalars(select(Tactic))).all()
        assert any(t.ply == 3 and t.outcome == "allowed" for t in tactics)


# --- the backfill -------------------------------------------------------------------


@needs_stockfish
@pytest.mark.asyncio
async def test_backfill_resumes(factory, monkeypatch):
    monkeypatch.setattr(settings, "ANALYSIS_CONCURRENCY", 1)
    async with factory() as s:
        user = await _user(s)
        # Oldest first: a pre-Phase-1 game with null evals (re-analysed first), then two
        # games with quiet evals (no candidates), the second with an old reviewed blunder.
        old = await _game(s, user, _positions(["e4", "e5", "Nf3"], null_evals=True), "old",
                          datetime(2026, 1, 1), initial=None)
        quiet = [
            await _game(s, user, _positions(["d4", "d5", "c4", "e6"]), "q0", datetime(2026, 2, 1)),
            await _game(s, user, _positions(FORK_SANS), "q1", datetime(2026, 2, 2)),
        ]
        blunder, avoid, punish = await _fork_blunder(s, quiet[1])
        cards_before = {c.id: _sm2(c) for c in (avoid, punish)}
        logs_before = {c.id: await _logs(s, c.id) for c in (avoid, punish)}
        gone = await _game(s, user, None, "gone", datetime(2026, 3, 1))  # Lichess lost it
        done = await _game(s, user, _positions(["e4"]), "done", datetime(2026, 4, 1))
        done.tactics_version = DETECTOR_VERSION
        await s.commit()
        game_ids = [old.id] + [g.id for g in quiet]

    opened, quits = [], []
    real_open = analysis_service._open_engine

    async def counting_open():
        engine = await real_open()
        opened.append(engine)
        real_quit = engine.quit

        async def quit_():
            quits.append(engine)
            await real_quit()
        engine.quit = quit_
        return engine
    monkeypatch.setattr(analysis_service, "_open_engine", counting_open)

    real_process = tactics_service.process_game
    first_done = asyncio.Event()

    async def stalling(db, engine, game):
        if first_done.is_set():
            await asyncio.sleep(3600)  # interrupted here
        result = await real_process(db, engine, game)
        first_done.set()
        return result

    monkeypatch.setattr(tactics_backfill, "process_game", stalling)
    job = TacticsJob()
    task = asyncio.create_task(tactics_backfill.tactics_backfill(job, user.id))
    await asyncio.wait_for(first_done.wait(), 60)
    await asyncio.sleep(0.2)  # the first game commits
    task.cancel()
    with pytest.raises(asyncio.CancelledError):
        await task
    assert job.total == 4  # the game without moves counts too (handled first, no engine)
    assert len(opened) == len(quits) == 1  # the engine was shut down on cancel

    async with factory() as s:
        versions = {g.id: g.tactics_version for g in (await s.scalars(select(AnalyzedGame))).all()}
    assert versions[old.id] == versions[gone.id] == DETECTOR_VERSION
    assert [versions[g] for g in game_ids[1:]] == [None, None]

    monkeypatch.setattr(tactics_backfill, "process_game", real_process)
    async with factory() as s:  # not migrated yet: its game is still pending
        assert (await s.get(ReviewCard, avoid.id)).kind == "blunder"
    job = TacticsJob()
    assert await tactics_backfill.tactics_backfill(job, user.id) == 2
    assert (job.total, job.done) == (2, 2)
    assert len(opened) == len(quits) == 2
    assert await tactics_backfill.tactics_backfill(TacticsJob(), user.id) == 0
    assert len(opened) == 2  # nothing to do: no engine opened

    async with factory() as s:
        games = {g.id: g for g in (await s.scalars(select(AnalyzedGame))).all()}
        assert all(games[g].tactics_version == DETECTOR_VERSION for g in game_ids)
        assert games[gone.id].tactics_version == DETECTOR_VERSION  # nothing to move, checked
        # The re-analysed game got evals and its starting eval, nothing else changed
        positions = json.loads(games[old.id].positions)
        assert [p["san"] for p in positions] == ["e4", "e5", "Nf3"]
        assert all(p["eval_cp"] is not None for p in positions)
        assert games[old.id].initial_eval_cp is not None
        assert games[old.id].user_moves == 2
        tactics = [tuple(r) for r in await s.execute(select(Tactic.game_id, Tactic.ply, Tactic.outcome))]
        assert len(tactics) == len(set(tactics))
        # The old blunder's cards now train a no-theme allowed tactic, history intact
        kept = await s.scalar(select(Tactic).where(Tactic.blunder_id == blunder.id))
        assert (kept.game_id, kept.ply, kept.outcome) == (quiet[1].id, FORK_PLY, "allowed")
        for card_id, card_type in ((avoid.id, "avoid"), (punish.id, "spot")):
            card = await s.get(ReviewCard, card_id)
            assert (card.kind, card.tactic_id, card.card_type, card.step, card.blunder_id) == (
                "tactic", kept.id, card_type, 0, None)
            assert _sm2(card) == cards_before[card_id]
            assert await _logs(s, card_id) == logs_before[card_id]


@pytest.mark.asyncio
async def test_game_without_moves_still_migrates_its_blunder_cards(factory, monkeypatch):
    # positions NULL (Lichess lost the game): no engine, every blunder with cards becomes the
    # no-theme fallback tactic, its cards keep their SM-2 state and logs (R5).
    async def no_engine():
        raise AssertionError("no engine for a game without moves")
    monkeypatch.setattr(analysis_service, "_open_engine", no_engine)
    async with factory() as s:
        user = await _user(s)
        game = await _game(s, user, None, initial=None)
        blunder, avoid, punish = await _fork_blunder(s, game)
        await s.commit()
        before = {c.id: (_sm2(c), await _logs(s, c.id)) for c in (avoid, punish)}

    job = TacticsJob()
    assert await tactics_backfill.tactics_backfill(job, user.id) == 1
    assert (job.total, job.done) == (1, 1)

    async with factory() as s:
        t = await s.scalar(select(Tactic))
        assert (t.game_id, t.ply, t.outcome, t.blunder_id, json.loads(t.themes)) == (
            game.id, FORK_PLY, "allowed", blunder.id, [])
        assert t.explanation == "Best was Nc7+"
        for card_id, card_type in ((avoid.id, "avoid"), (punish.id, "spot")):
            card = await s.get(ReviewCard, card_id)
            assert (card.kind, card.tactic_id, card.card_type, card.step, card.blunder_id) == (
                "tactic", t.id, card_type, 0, None)
            assert (_sm2(card), await _logs(s, card_id)) == before[card_id]
        assert await _cards(s, kind="blunder") == []
        # The fallback line has two winner steps: spot 1 is a new card
        assert [(c.card_type, c.step) for c in await _cards(s, tactic_id=t.id)] == [
            ("avoid", 0), ("spot", 0), ("spot", 1)]
        assert (await s.get(AnalyzedGame, game.id)).tactics_version == DETECTOR_VERSION
    # Checked: not picked again
    assert await tactics_backfill.tactics_backfill(TacticsJob(), user.id) == 0


@pytest.mark.asyncio
async def test_moves_arriving_later_clear_the_tactics_mark(factory, monkeypatch):
    from app.services import backfill_service
    from tests.test_move_backfill import _FakeLichess, _lichess_game

    monkeypatch.setattr(backfill_service, "async_session", factory)
    async with factory() as s:
        user = await _user(s)
        game = await _game(s, user, None, lichess_id="late0001", initial=None)
        game.tactics_version = DETECTOR_VERSION  # checked without moves
        await s.commit()
    fake = _FakeLichess({"late0001": _lichess_game("late0001", ["e4", "e5", "Nf3"])})
    assert await backfill_service.backfill_moves(AnalysisJob(), user.id, fake) == 1
    async with factory() as s:
        row = await s.get(AnalyzedGame, game.id)
        assert row.positions is not None and row.tactics_version is None


# --- failures, engine restarts, one job per user (fix round 1) ----------------------


class _StubEngine:
    """Stands in for Stockfish where no search is expected: records quit()."""

    def __init__(self, log: list):
        self.log = log

    async def quit(self):
        self.log.append(self)


@pytest.fixture
def stub_engines(monkeypatch):
    opened, quits = [], []

    async def open_stub():
        engine = _StubEngine(quits)
        opened.append(engine)
        return engine
    monkeypatch.setattr(analysis_service, "_open_engine", open_stub)
    return opened, quits


def _raising_check(monkeypatch, error: Exception, times: int = 1):
    calls = []

    async def check(engine, board_before, played_uci, best_uci, cand, user_color):
        calls.append(engine)
        if len(calls) <= times:
            raise error
        return [_missed()]
    monkeypatch.setattr(tactics_engine, "check_candidate", check)
    return calls


@pytest.mark.parametrize("error, engine_ok", [
    (chess.engine.EngineTerminatedError("engine died"), False),
    (RuntimeError("rule bug"), True),
])
@pytest.mark.asyncio
async def test_failing_check_leaves_blunder_cards(factory, monkeypatch, error, engine_ok):
    _raising_check(monkeypatch, error)
    async with factory() as s:
        game = await _game(s, await _user(s), _fork_positions())
        blunder, avoid, punish = await _fork_blunder(s, game)
        await s.commit()
        before = {c.id: (c.kind, c.blunder_id, c.card_type, c.tactic_id, _sm2(c))
                  for c in (avoid, punish)}
        logs = {c.id: await _logs(s, c.id) for c in (avoid, punish)}

    assert await analysis_service._find_tactics(None, game.id) is engine_ok

    async with factory() as s:
        for card_id, state in before.items():
            c = await s.get(ReviewCard, card_id)
            assert (c.kind, c.blunder_id, c.card_type, c.tactic_id, _sm2(c)) == state
            assert await _logs(s, card_id) == logs[card_id]
        assert (await s.get(AnalyzedGame, game.id)).tactics_version is None
        assert (await s.scalars(select(Tactic))).all() == []


@pytest.mark.asyncio
async def test_backfill_restarts_a_dead_engine(factory, monkeypatch, stub_engines):
    monkeypatch.setattr(settings, "ANALYSIS_CONCURRENCY", 1)
    calls = _raising_check(monkeypatch, chess.engine.EngineTerminatedError("engine died"))
    async with factory() as s:
        user = await _user(s)
        first = await _game(s, user, _fork_positions(), "a", datetime(2026, 1, 1))
        second = await _game(s, user, _fork_positions(), "b", datetime(2026, 1, 2))
        await s.commit()

    job = TacticsJob()
    assert await tactics_backfill.tactics_backfill(job, user.id) == 1
    opened, quits = stub_engines
    assert (job.total, job.done) == (2, 2)
    assert len(opened) == 2 and quits == opened  # the dead one quit, the new one used, quit
    assert calls == opened  # the second game ran on the fresh engine
    async with factory() as s:
        assert (await s.get(AnalyzedGame, first.id)).tactics_version is None  # still pending
        assert (await s.get(AnalyzedGame, second.id)).tactics_version == DETECTOR_VERSION


@pytest.mark.asyncio
async def test_analysis_job_restarts_engine_after_tactics_failure(factory, monkeypatch):
    monkeypatch.setattr(settings, "ANALYSIS_CONCURRENCY", 1)
    opened, quits = [], []

    class _Engine(_StubEngine):
        async def analyse(self, board, limit):
            pv = [next(iter(board.legal_moves))]
            return {"score": chess.engine.PovScore(chess.engine.Cp(0), chess.WHITE), "pv": pv}

    async def open_stub():
        engine = _Engine(quits)
        opened.append(engine)
        return engine
    monkeypatch.setattr(analysis_service, "_open_engine", open_stub)

    tactics_calls = []

    async def process(db, engine, game):
        tactics_calls.append(engine)
        if len(tactics_calls) == 1:
            raise chess.engine.EngineTerminatedError("engine died")
        game.tactics_version = DETECTOR_VERSION
        return 0
    monkeypatch.setattr(analysis_service, "process_game", process)

    async with factory() as s:
        user = await _user(s, "tester")
        await s.commit()
    games = [LichessGame(
        id=f"g{i}", created_at=datetime(2026, 11, 1, 12, i),
        white=Player(id="tester", name="Tester", color="white"),
        black=Player(id="opp", name="Opp", color="black"), moves=["e4", "e5", "Nf3"],
    ) for i in range(2)]
    job = AnalysisJob(games_total=2)
    await analysis_service.run_analysis_job(job, user.id, "tester", games)

    assert job.state == "done" and job.games_done == 2
    assert len(opened) == 2 and quits == opened
    assert tactics_calls == opened
    async with factory() as s:
        versions = dict((await s.execute(
            select(AnalyzedGame.lichess_game_id, AnalyzedGame.tactics_version))).all())
    assert versions == {"g0": None, "g1": DETECTOR_VERSION}


@pytest.mark.asyncio
async def test_one_tactics_job_per_user(monkeypatch):
    release = asyncio.Event()
    runs = []

    async def stalling(job, user_id):
        runs.append(user_id)
        await release.wait()
        return 0
    monkeypatch.setattr(tactics_backfill, "tactics_backfill", stalling)

    jobs: dict = {}
    job = start_tactics_backfill(jobs, 7)
    await asyncio.sleep(0)
    assert start_tactics_backfill(jobs, 7) is job  # running: a no-op
    other = start_tactics_backfill(jobs, 8)  # another user's is its own
    await asyncio.sleep(0)
    assert other is not job and runs == [7, 8]
    assert job.running

    release.set()
    await asyncio.gather(job.task, other.task)
    assert not job.running
    again = start_tactics_backfill(jobs, 7)  # finished: a new run starts
    assert again is not job and jobs[7] is again
    await again.task
    assert runs == [7, 8, 7]


class _PendingTask:
    """A task that never finishes, for the route tests (they run in the client's loop)."""

    def done(self):
        return False


def test_sync_not_blocked_by_tactics_backfill():
    import time

    from app.main import app
    from app.routes.games import get_game_service
    from tests.conftest import client
    from tests.helpers import make_user
    from tests.test_move_backfill import _FakeGameService, _SyncLichess

    h = make_user("tacsyncuser")
    uid = client.get("/api/auth/me", headers=h).json()["id"]
    running = TacticsJob(total=10, done=3, task=_PendingTask())
    app.state.analysis_jobs[uid] = AnalysisJob(state="done")
    app.state.tactics_jobs[uid] = running
    app.dependency_overrides[get_game_service] = lambda: _FakeGameService(_SyncLichess({}))
    try:
        status = client.get("/api/analysis/status", headers=h).json()
        assert (status["tactics_total"], status["tactics_done"], status["tactics_running"]) == (
            10, 3, True)

        resp = client.post("/api/analysis/sync?force=true", headers=h)
        assert resp.status_code == 202
        body = resp.json()
        assert body["state"] == "done" and body["last_synced_at"]  # a real sync ran
        sync = app.state.analysis_jobs[uid]
        for _ in range(100):
            if sync.task is not None and sync.task.done():
                break
            time.sleep(0.02)
        assert sync.task.done()
        assert app.state.tactics_jobs[uid] is running  # no second tactics job
    finally:
        app.dependency_overrides.pop(get_game_service, None)
        app.state.tactics_jobs.pop(uid, None)
        app.state.analysis_jobs.pop(uid, None)


def test_start_refused_while_a_sync_tail_runs():
    from app.main import app
    from tests.conftest import client
    from tests.helpers import make_user

    h = make_user("tacstartuser")
    uid = client.get("/api/auth/me", headers=h).json()["id"]
    # The analysis is done but the sync's move backfill still runs
    app.state.analysis_jobs[uid] = AnalysisJob(state="done", task=_PendingTask())
    try:
        resp = client.post("/api/analysis/start", headers=h, json={
            "lichess_username": "x", "start_date": "2026-11-01", "end_date": "2026-11-30"})
        assert resp.status_code == 409
    finally:
        app.state.analysis_jobs.pop(uid, None)


def test_skipped_sync_starts_the_tactics_backfill(monkeypatch):
    """After a restart the last sync is recent, so the sync is skipped: the tactics backfill
    must start anyway (once: a second skipped sync while it runs starts nothing)."""
    import sqlite3
    import threading
    import time
    from datetime import UTC, timedelta

    from app.main import app
    from tests.conftest import _TEST_DB, client
    from tests.helpers import make_user

    release = threading.Event()
    runs = []

    async def stalling(job, user_id):
        runs.append(user_id)
        job.total = 5
        while not release.is_set():
            await asyncio.sleep(0.01)
        return 0
    monkeypatch.setattr(tactics_backfill, "tactics_backfill", stalling)

    h = make_user("tacskipuser")
    uid = client.get("/api/auth/me", headers=h).json()["id"]
    recent = datetime.now(UTC).replace(tzinfo=None) - timedelta(hours=2)
    con = sqlite3.connect(str(_TEST_DB))
    con.execute("UPDATE users SET last_synced_at = ? WHERE id = ?", (recent.isoformat(" "), uid))
    con.commit()
    con.close()
    try:
        body = client.post("/api/analysis/sync", headers=h).json()
        assert body["state"] == "skipped" and body["tactics_running"] is True
        job = app.state.tactics_jobs[uid]
        for _ in range(100):
            if runs:
                break
            time.sleep(0.01)
        assert runs == [uid]

        body = client.post("/api/analysis/sync", headers=h).json()
        assert body["state"] == "skipped" and body["tactics_running"] is True
        assert body["tactics_total"] == 5
        assert app.state.tactics_jobs[uid] is job and runs == [uid]  # no second job
    finally:
        release.set()
        for _ in range(100):
            if not app.state.tactics_jobs[uid].running:
                break
            time.sleep(0.01)
        app.state.tactics_jobs.pop(uid, None)


def test_status_reports_a_running_sync():
    from app.main import app
    from tests.conftest import client
    from tests.helpers import make_user

    h = make_user("tacsyncflag")
    uid = client.get("/api/auth/me", headers=h).json()["id"]
    try:
        assert client.get("/api/analysis/status", headers=h).json()["sync_running"] is False
        # Analysis done, the sync's move backfill still running
        app.state.analysis_jobs[uid] = AnalysisJob(state="done", task=_PendingTask())
        status = client.get("/api/analysis/status", headers=h).json()
        assert (status["state"], status["sync_running"]) == ("done", True)
        app.state.analysis_jobs[uid] = AnalysisJob(state="running")
        assert client.get("/api/analysis/status", headers=h).json()["sync_running"] is True
        app.state.analysis_jobs[uid] = AnalysisJob(state="done")
        assert client.get("/api/analysis/status", headers=h).json()["sync_running"] is False
    finally:
        app.state.analysis_jobs.pop(uid, None)


async def _old_avoid_card(s, tactic: Tactic) -> ReviewCard:
    """An avoid card as made before 2026-12-05, with one answer in its history."""
    card = new_review_card(user_id=tactic.user_id, kind="tactic", card_type="avoid", step=0,
                           tactic_id=tactic.id)
    s.add(card)
    await s.flush()
    s.add(ReviewLog(user_id=tactic.user_id, card_id=card.id, grade="good"))
    await s.flush()
    return card


@pytest.mark.asyncio
async def test_duplicate_avoid_cards_are_deleted(factory, fake_check):
    """An avoid card whose move was also missed goes with its history, at startup
    (delete_duplicate_avoid_cards over every game) and on a re-tag (process_game); an
    avoid card of a move that was only allowed stays."""
    async with factory() as s:
        user = await _user(s)
        both = await _game(s, user, _fork_positions(), lichess_id="both")
        only = await _game(s, user, _fork_positions(), lichess_id="only")
        fake_check["findings"] = [_missed(), _allowed()]
        await process_game(s, None, both)
        fake_check["findings"] = [_allowed()]
        await process_game(s, None, only)
        allowed_both = await s.scalar(select(Tactic).where(
            Tactic.game_id == both.id, Tactic.outcome == "allowed"))
        dupe = await _old_avoid_card(s, allowed_both)
        kept = await s.scalar(select(ReviewCard).join(Tactic).where(
            Tactic.game_id == only.id, ReviewCard.card_type == "avoid"))
        await s.commit()
        dupe_id, kept_id = dupe.id, kept.id

    async with factory() as s:
        deleted = await s.run_sync(
            lambda ss: tactics_service.delete_duplicate_avoid_cards(ss.connection()))
        await s.commit()
        assert deleted == 1
        assert await s.get(ReviewCard, dupe_id) is None
        assert await s.get(ReviewCard, kept_id) is not None
        assert await s.scalar(select(func.count()).select_from(ReviewLog).where(
            ReviewLog.card_id == dupe_id)) == 0
        # Again: nothing left to delete
        assert await s.run_sync(
            lambda ss: tactics_service.delete_duplicate_avoid_cards(ss.connection())) == 0

        # A re-tag that finds the move missed too deletes the avoid card it had
        allowed_only = await s.scalar(select(Tactic).where(Tactic.game_id == only.id))
        game = await s.get(AnalyzedGame, only.id)
        game.tactics_version = None
        fake_check["findings"] = [_missed(), _allowed()]
        await process_game(s, None, game)
        await s.commit()
        assert await s.scalar(select(func.count()).select_from(ReviewCard).where(
            ReviewCard.id == kept_id)) == 0
        assert [c.card_type for c in await _cards(s, tactic_id=allowed_only.id)] == ["spot", "spot"]
