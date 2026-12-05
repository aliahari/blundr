"""Daily rings (specs/features/app-structure/daily-rings.md): finished training
runs counted since the user's local midnight, against goals they set."""
import sqlite3
import uuid
from datetime import UTC, datetime

from app.routes import training as training_routes
from tests.conftest import _TEST_DB, client
from tests.helpers import make_user, user_id


def _rows(uid: int) -> list[tuple]:
    con = sqlite3.connect(str(_TEST_DB))
    try:
        return con.execute(
            "SELECT area, ref, run_id FROM training_runs WHERE user_id = ?", (uid,)).fetchall()
    finally:
        con.close()


def _today(headers) -> dict[str, dict]:
    resp = client.get("/api/training/today", headers=headers)
    assert resp.status_code == 200, resp.text
    return {ring["area"]: ring for ring in resp.json()}


def test_post_run_idempotent():
    headers = make_user("ring_idem")
    run = {"area": "tactics", "ref": "42", "run_id": str(uuid.uuid4())}
    assert client.post("/api/training/runs", headers=headers, json=run).status_code == 204
    assert client.post("/api/training/runs", headers=headers, json=run).status_code == 204
    assert _rows(user_id(headers)) == [("tactics", "42", run["run_id"])]
    assert _today(headers)["tactics"]["done"] == 1


def test_post_run_rejects_unknown_area():
    headers = make_user("ring_area")
    resp = client.post("/api/training/runs", headers=headers,
                       json={"area": "strategy", "ref": "1", "run_id": str(uuid.uuid4())})
    assert resp.status_code == 422


def test_endgames_run_counts_against_goal():
    # Phase 4 F2 (specs/features/04-endgames, R9): a graded endgame run fills the Endgames ring.
    headers = make_user("ring_endgames")
    run = {"area": "endgames", "ref": "12", "run_id": str(uuid.uuid4())}
    assert client.post("/api/training/runs", headers=headers, json=run).status_code == 204
    assert _today(headers)["endgames"] == {"area": "endgames", "done": 1, "goal": 3}


def test_run_id_of_another_user_is_not_theirs():
    # A run id is unique per user: another user's identical id still counts for them.
    a, b = make_user("ring_a"), make_user("ring_b")
    run = {"area": "openings", "ref": "7", "run_id": str(uuid.uuid4())}
    client.post("/api/training/runs", headers=a, json=run)
    client.post("/api/training/runs", headers=b, json=run)
    assert _today(a)["openings"]["done"] == 1
    assert _today(b)["openings"]["done"] == 1


def test_today_counts_local_day(monkeypatch):
    headers = make_user("ring_ny")
    uid = user_id(headers)
    assert client.put("/api/settings", headers=headers,
                      json={"timezone": "America/New_York"}).status_code == 200
    con = sqlite3.connect(str(_TEST_DB))
    try:
        for i, at in enumerate(("2026-12-02 03:00:00.000000", "2026-12-02 06:00:00.000000")):
            con.execute(
                "INSERT INTO training_runs (user_id, area, ref, run_id, finished_at)"
                " VALUES (?, 'tactics', '1', ?, ?)", (uid, f"ny-{i}", at))
        con.commit()
    finally:
        con.close()
    monkeypatch.setattr(training_routes, "utcnow",
                        lambda: datetime(2026, 12, 2, 12, 0, tzinfo=UTC))
    # 03:00 UTC is 22:00 on Dec 1 in New York; 06:00 UTC is 01:00 on Dec 2.
    assert _today(headers)["tactics"]["done"] == 1


def test_today_defaults():
    headers = make_user("ring_new")
    resp = client.get("/api/training/today", headers=headers)
    assert resp.json() == [
        {"area": "openings", "done": 0, "goal": 5},
        {"area": "tactics", "done": 0, "goal": 10},
        {"area": "endgames", "done": 0, "goal": 3},
    ]


def test_goals_in_settings():
    headers = make_user("ring_goals")
    settings = client.get("/api/settings", headers=headers).json()
    assert (settings["goal_tactics"], settings["goal_openings"], settings["timezone"]) == (10, 5, "UTC")
    resp = client.put("/api/settings", headers=headers, json={"goal_tactics": 15, "goal_openings": 3})
    assert resp.status_code == 200
    rings = _today(headers)
    assert rings["tactics"]["goal"] == 15
    assert rings["openings"]["goal"] == 3
    assert client.put("/api/settings", headers=headers, json={"goal_tactics": 0}).status_code == 422
    assert client.put("/api/settings", headers=headers, json={"goal_openings": 101}).status_code == 422


def test_endgames_goal_in_settings():
    headers = make_user("ring_goal_endgames")
    assert client.get("/api/settings", headers=headers).json()["goal_endgames"] == 3
    resp = client.put("/api/settings", headers=headers, json={"goal_endgames": 7})
    assert resp.status_code == 200
    assert resp.json()["goal_endgames"] == 7
    assert _today(headers)["endgames"]["goal"] == 7
    assert client.put("/api/settings", headers=headers, json={"goal_endgames": 0}).status_code == 422
    assert client.put("/api/settings", headers=headers, json={"goal_endgames": 101}).status_code == 422


def test_timezone_validated():
    headers = make_user("ring_tz")
    assert client.put("/api/settings", headers=headers, json={"timezone": "Mars/Base"}).status_code == 422
    resp = client.put("/api/settings", headers=headers, json={"timezone": "Europe/Zurich"})
    assert resp.status_code == 200
    assert resp.json()["timezone"] == "Europe/Zurich"
