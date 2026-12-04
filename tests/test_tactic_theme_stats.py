"""GET /stats/tactic-themes: every theme's totals and monthly miss rate
(specs/features/03-tactics/progress-stats.md D2, D3)."""
import itertools
from datetime import UTC, datetime

from app.services.progress_service import last_months
from tests.conftest import client
from tests.test_tactics_api import _game, _set, _tactic, _user

_ply = itertools.count(1, 2)


def _themes(h, **params):
    r = client.get("/api/stats/tactic-themes", headers=h, params=params)
    assert r.status_code == 200, r.text
    return r.json()


def _game_at(uid: int, lichess_id: str, played_at: str) -> int:
    game = _game(uid, lichess_id)
    _set("UPDATE analyzed_games SET played_at = ? WHERE id = ?", (played_at, game))
    return game


def _months_ago(n: int) -> str:
    """Mid-month, n months before the current one (UTC), as a naive timestamp."""
    now = datetime.now(UTC)
    index = now.year * 12 + now.month - 1 - n
    return f"{index // 12:04d}-{index % 12 + 1:02d}-15 12:00:00"


def _strip(themes):
    return [{k: v for k, v in t.items() if k != "by_month"} for t in themes]


def test_min_three_moments():
    h, uid = _user("tts_min")
    game = _game(uid, "ttsmin")
    for outcome in ("missed", "missed", "found"):
        _tactic(uid, game, outcome, ply=next(_ply), themes=["fork"])
    for _ in range(2):
        _tactic(uid, game, "allowed", ply=next(_ply), themes=["pin"])
    assert _strip(_themes(h)["themes"]) == [
        {"theme": "fork", "missed": 2, "allowed": 0, "found": 1, "miss_rate": 0.67},
    ]


def test_order_multi_theme_and_no_clear_theme_last():
    h, uid = _user("tts_order")
    game = _game(uid, "ttsorder")
    for _ in range(3):
        _tactic(uid, game, "allowed", ply=next(_ply), themes=["hanging_piece", "fork"])
    _tactic(uid, game, "missed", ply=next(_ply), themes=["hanging_piece"])
    for _ in range(4):
        _tactic(uid, game, "missed", ply=next(_ply), themes=[])
    assert _strip(_themes(h)["themes"]) == [
        {"theme": "hanging_piece", "missed": 1, "allowed": 3, "found": 0, "miss_rate": 1.0},
        {"theme": "fork", "missed": 0, "allowed": 3, "found": 0, "miss_rate": None},
        {"theme": None, "missed": 4, "allowed": 0, "found": 0, "miss_rate": 1.0},
    ]


def test_empty_user():
    h, _ = _user("tts_empty")
    body = _themes(h)
    assert body["themes"] == []
    assert len(body["months"]) == 12


def test_by_month_aligned_and_noise_is_null():
    h, uid = _user("tts_months")
    this_month = _game_at(uid, "ttsm0", _months_ago(0))
    two_ago = _game_at(uid, "ttsm2", _months_ago(2))
    # This month: 1 missed + 1 found -> 0.5; two months ago: only 1 missed -> null
    _tactic(uid, this_month, "missed", ply=next(_ply), themes=["fork"])
    _tactic(uid, this_month, "found", ply=next(_ply), themes=["fork"])
    _tactic(uid, two_ago, "missed", ply=next(_ply), themes=["fork"])
    body = _themes(h, months=4)
    assert body["months"] == last_months(datetime.now(UTC), "UTC", 4)
    fork = body["themes"][0]
    assert [m["month"] for m in fork["by_month"]] == body["months"]
    by = {m["month"]: m for m in fork["by_month"]}
    assert by[body["months"][-1]] == {"month": body["months"][-1], "missed": 1, "allowed": 0,
                                      "found": 1, "miss_rate": 0.5}
    assert by[body["months"][-3]]["missed"] == 1
    assert by[body["months"][-3]]["miss_rate"] is None
    assert by[body["months"][-2]] == {"month": body["months"][-2], "missed": 0, "allowed": 0,
                                      "found": 0, "miss_rate": None}


def test_old_tactics_count_in_totals_only():
    h, uid = _user("tts_old")
    old = _game_at(uid, "ttsold", _months_ago(13))
    for _ in range(3):
        _tactic(uid, old, "missed", ply=next(_ply), themes=["skewer"])
    skewer = _themes(h)["themes"][0]
    assert skewer["missed"] == 3
    assert all(m["missed"] == 0 for m in skewer["by_month"])


def test_month_boundary_moves_with_timezone():
    h, uid = _user("tts_tz2")
    # 23:00 UTC on the last day of the previous month: already this month in Zurich
    now = datetime.now(UTC)
    last = datetime.fromordinal(datetime(now.year, now.month, 1).toordinal() - 1)
    game = _game_at(uid, "ttstz2", f"{last:%Y-%m-%d} 23:00:00")
    for _ in range(3):
        _tactic(uid, game, "missed", ply=next(_ply), themes=["pin"])
    _set("UPDATE users SET timezone = 'UTC' WHERE id = ?", (uid,))
    utc = _themes(h, months=2)["themes"][0]["by_month"]
    assert [m["missed"] for m in utc] == [3, 0]
    _set("UPDATE users SET timezone = 'Europe/Zurich' WHERE id = ?", (uid,))
    zurich = _themes(h, months=2)["themes"][0]["by_month"]
    assert [m["missed"] for m in zurich] == [0, 3]


def test_other_users_excluded():
    h, _ = _user("tts_me")
    _, other = _user("tts_other")
    game = _game(other, "ttsother")
    for _ in range(3):
        _tactic(other, game, "missed", ply=next(_ply), themes=["fork"])
    assert _themes(h)["themes"] == []


def test_needs_a_token():
    assert client.get("/api/stats/tactic-themes").status_code == 401


def test_months_bounds():
    h, _ = _user("tts_bounds")
    assert client.get("/api/stats/tactic-themes", headers=h, params={"months": 0}).status_code == 422
    assert client.get("/api/stats/tactic-themes", headers=h, params={"months": 37}).status_code == 422


def test_old_endpoint_is_gone():
    h, _ = _user("tts_gone")
    assert client.get("/api/tactics/themes", headers=h).status_code == 404
