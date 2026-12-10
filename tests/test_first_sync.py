"""
A new user's first sync (specs/features/redesign/design.md, "Onboarding"): it looks a
year back instead of sync_days_back, and its tactics don't wait for the sync to end.
"""
import sqlite3
import time
from datetime import date, datetime, timedelta

import pytest

from app.config import settings
from app.main import app
from app.routes.games import get_game_service
from app.services import analysis_service
from app.utils.exceptions import NoGamesFoundError
from tests.conftest import _TEST_DB, client
from tests.helpers import make_user, user_id


class _Lichess:
    EXPORT_BATCH_SIZE = 300

    def __init__(self):
        self.since: list[date] = []

    async def get_user_games(self, **kwargs):
        self.since.append(kwargs["since"])
        raise NoGamesFoundError(kwargs["username"], kwargs["since"], kwargs["until"])


class _GameService:
    def __init__(self, lichess):
        self.lichess_client = lichess


def _synced_since(headers) -> date:
    lichess = _Lichess()
    app.dependency_overrides[get_game_service] = lambda: _GameService(lichess)
    try:
        assert client.post("/api/analysis/sync?force=true", headers=headers).status_code == 202
    finally:
        app.dependency_overrides.pop(get_game_service, None)
    return lichess.since[0]


def _wait_for_sync(headers) -> None:
    """Until the sync's background task (the move backfill) has ended: while it runs, another
    sync reports it instead of fetching (slow CI runners lose that race)."""
    for _ in range(200):
        if not client.get("/api/analysis/status", headers=headers).json()["sync_running"]:
            return
        time.sleep(0.05)
    raise AssertionError("the first sync never finished")


def test_first_sync_looks_a_year_back():
    h = make_user("firstsync_new")
    assert _synced_since(h) == date.today() - timedelta(days=365)


def test_later_sync_uses_days_back():
    h = make_user("firstsync_later")
    con = sqlite3.connect(str(_TEST_DB))
    con.execute("UPDATE users SET last_synced_at = ?, sync_days_back = 14 WHERE id = ?",
                ((datetime.utcnow() - timedelta(days=2)).isoformat(" "), user_id(h)))
    con.commit()
    con.close()
    assert _synced_since(h) == date.today() - timedelta(days=14)


@pytest.mark.asyncio
async def test_each_game_is_checked_for_tactics_before_the_next_is_analysed(monkeypatch):
    """What puts a first sync's tactics on screen within minutes."""
    from app.models.game import LichessGame, Player

    events: list[str] = []

    class _Engine:
        async def quit(self):
            pass

    async def open_engine():
        return _Engine()

    async def analyze_game(engine, game, color):
        events.append(f"analyse {game.id}")
        return analysis_service.GameAnalysis([], [], 0, 0)

    async def find_tactics(engine, game_id):
        events.append("tactics")
        return True

    async def no_repertoire(*args):
        pass

    monkeypatch.setattr(settings, "ANALYSIS_CONCURRENCY", 1)
    monkeypatch.setattr(analysis_service, "_open_engine", open_engine)
    monkeypatch.setattr(analysis_service, "analyze_game", analyze_game)
    monkeypatch.setattr(analysis_service, "_find_tactics", find_tactics)
    monkeypatch.setattr(analysis_service, "_check_against_repertoire", no_repertoire)

    games = [
        LichessGame(id=f"fs{i}", created_at=datetime(2026, 12, 5 - i),
                    white=Player(id="me", name="me", color="white"),
                    black=Player(id="them", name="them", color="black"), moves=["e4"])
        for i in range(2)
    ]
    job = analysis_service.AnalysisJob(games_total=2)
    await analysis_service.run_analysis_job(job, user_id=987654, lichess_username="me",
                                            games=games)
    assert events == ["analyse fs0", "tactics", "analyse fs1", "tactics"]


def test_a_first_sync_that_found_nothing_is_still_to_come():
    """Nothing in the year (the wrong time controls picked, say): the next sync, after the
    user changes them, must look a year back too, not be skipped or look a week back."""
    h = make_user("firstsync_empty")
    _synced_since(h)
    _wait_for_sync(h)
    assert _synced_since(h) == date.today() - timedelta(days=365)
