"""Phase 3, task 1: the tactics table and tactic cards (specs/features/03-tactics, D1)."""
from datetime import datetime

import pytest
import pytest_asyncio
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

from app.models.db_models import AnalyzedGame, Base, Tactic, User, new_review_card


@pytest_asyncio.fixture
async def factory(tmp_path):
    engine = create_async_engine(f"sqlite+aiosqlite:///{tmp_path / 'tactics.db'}")
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)
    yield async_sessionmaker(engine, expire_on_commit=False)
    await engine.dispose()


async def _game(s) -> AnalyzedGame:
    user = User(username="tac")
    s.add(user)
    await s.flush()
    game = AnalyzedGame(
        user_id=user.id, lichess_game_id="abc", lichess_username="tac", user_color="white",
        white_name="tac", black_name="opp", result="1-0", played_at=datetime(2026, 11, 1),
    )
    s.add(game)
    await s.flush()
    return game


def _tactic(game: AnalyzedGame, outcome: str = "missed", ply: int = 21) -> Tactic:
    return Tactic(
        user_id=game.user_id, game_id=game.id, ply=ply, outcome=outcome,
        fen_before="8/8/8/8/8/8/8/K6k w - - 0 1", played_uci="a1a2", played_san="Ka2",
        best_uci="a1b1", best_san="Kb1", eval_best_cp=400, eval_played_cp=0,
        line="{}", themes="[]", explanation="", detector_version=1,
    )


@pytest.mark.asyncio
async def test_new_tactic_card(factory):
    async with factory() as s:
        game = await _game(s)
        t = _tactic(game)
        s.add(t)
        await s.flush()
        card = new_review_card(
            user_id=game.user_id, kind="tactic", card_type="find", step=2, tactic_id=t.id
        )
        s.add(card)
        await s.commit()
        assert card.id is not None
        assert card.item_key == ("tactic", t.id)
        assert t.avoid_moves is None and t.blunder_id is None
        await s.refresh(t, ["cards"])
        assert [c.id for c in t.cards] == [card.id]


@pytest.mark.asyncio
async def test_tactic_unique_per_outcome(factory):
    async with factory() as s:
        game = await _game(s)
        s.add(_tactic(game, "missed"))
        s.add(_tactic(game, "allowed"))  # the other outcome on the same move is fine
        await s.commit()
        s.add(_tactic(game, "missed"))
        with pytest.raises(IntegrityError):
            await s.commit()


@pytest.mark.asyncio
async def test_tactic_card_unique_per_type_and_step(factory):
    async with factory() as s:
        game = await _game(s)
        t = _tactic(game)
        s.add(t)
        await s.flush()
        for _ in range(2):
            s.add(new_review_card(
                user_id=game.user_id, kind="tactic", card_type="find", step=0, tactic_id=t.id
            ))
        with pytest.raises(IntegrityError):
            await s.commit()


def test_analyzed_game_has_tactics_version():
    assert "tactics_version" in AnalyzedGame.__table__.columns
    assert AnalyzedGame.__table__.columns["tactics_version"].nullable
