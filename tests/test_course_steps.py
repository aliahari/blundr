"""Stepping through a course: step, play, swap, go deeper (opening-course.md, task 6)."""
import sqlite3
from datetime import UTC, datetime, timedelta

import chess
import pytest

from app.main import app
from app.routes import repertoire as repertoire_routes
from app.services import explorer_service
from app.services.engine_lines import EngineMove
from app.services.explorer_service import ExplorerMove
from app.services.masters_service import MasterMove
from tests.conftest import _TEST_DB, client
from tests.helpers import make_user, user_id
from tests.test_repertoire_builder_api import FakeExplorer, _Book, key_after, mv

VIENNA = ["e2e4", "e7e5", "b1c3"]
AFTER_NC3 = key_after("e4", "e5", "Nc3")
AFTER_NF6 = key_after("e4", "e5", "Nc3", "Nf6")
ENGINE = {
    key_after(): [EngineMove("e2e4", "e4", 30), EngineMove("d2d4", "d4", 25)],
    AFTER_NF6: [EngineMove("f2f4", "f4", 30), EngineMove("g1f3", "Nf3", 20),
                EngineMove("d2d3", "d3", -100)],
}


@pytest.fixture
def explorer(monkeypatch):
    fake = FakeExplorer({AFTER_NC3: [mv("g8f6", 60), mv("b8c6", 40)]})
    monkeypatch.setattr(explorer_service, "explorer_moves", fake)
    return fake


@pytest.fixture(autouse=True)
def engine(monkeypatch):
    async def fake(db, key, **kwargs):
        return list(ENGINE.get(key, []))
    monkeypatch.setattr(repertoire_routes, "get_engine_lines", fake)


def _course(h, spine=VIENNA, color="white"):
    r = client.post("/api/courses", json={"color": color, "spine_uci": spine}, headers=h)
    assert r.status_code == 200, r.text
    return r.json()["id"]


def _step(h, cid, line=()):
    return client.get(f"/api/courses/{cid}/step", params={"line": ",".join(line)}, headers=h)


def _play(h, cid, line, move, replace=False):
    return client.post(f"/api/courses/{cid}/play", headers=h,
                       json={"line": list(line), "move_uci": move, "replace": replace})


def _rows(h):
    con = sqlite3.connect(str(_TEST_DB))
    try:
        return con.execute(
            "SELECT position_key, move_uci, source FROM repertoire_moves WHERE user_id = ?"
            " ORDER BY id", (user_id(h),),
        ).fetchall()
    finally:
        con.close()


def _finished_at(cid):
    con = sqlite3.connect(str(_TEST_DB))
    try:
        return con.execute("SELECT finished_at FROM opening_courses WHERE id = ?",
                           (cid,)).fetchone()[0]
    finally:
        con.close()


def test_step_yours_on_spine(explorer):
    h = make_user("cs_spine", lichess_token="lio_cs1")
    cid = _course(h)
    r = _step(h, cid)
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["kind"] == "yours"
    assert body["move_uci"] == "e2e4" and body["move_san"] == "e4"
    assert body["on_spine"] is True and body["known"] is False
    assert body["options"] == []
    assert body["why"].startswith("Engine's top move.")
    assert body["fen"] == chess.Board().fen()
    assert body["explanation"] is None
    assert body["total"] == 2 and body["done"] == 0 and body["finished"] is False


def test_step_theirs_follows_likeliest_gap(explorer):
    h = make_user("cs_theirs", lichess_token="lio_cs2")
    cid = _course(h)
    body = _step(h, cid, VIENNA).json()
    assert body["kind"] == "theirs"
    assert body["move_uci"] == "g8f6" and body["move_san"] == "Nf6"
    assert body["share"] == pytest.approx(0.6)
    # Before the entry point the opponent plays the spine; no reply data there
    body = _step(h, cid, ["e2e4"]).json()
    assert body["kind"] == "theirs" and body["move_uci"] == "e7e5"
    assert body["on_spine"] is True and body["share"] is None


def test_step_recommends_off_spine(explorer):
    # Nf3 is within 50 cp of f4 and scores better at the user's level
    explorer.data[AFTER_NF6] = [
        ExplorerMove(uci="f2f4", san="f4", games=200, white=60, draws=20, black=120),
        ExplorerMove(uci="g1f3", san="Nf3", games=100, white=60, draws=10, black=30),
    ]
    h = make_user("cs_recommend", lichess_token="lio_cs3")
    cid = _course(h)
    body = _step(h, cid, VIENNA + ["g8f6"]).json()
    assert body["kind"] == "yours"
    assert body["move_uci"] == "g1f3"
    assert body["on_spine"] is False and body["known"] is False
    assert "g1f3" in [o["uci"] for o in body["options"]]
    assert "f2f4" in [o["uci"] for o in body["options"]]
    assert body["why"] == "Engine's choice #2. Scores 65% at your level, played in 33% of games."


def test_step_end_of_variation(explorer):
    h = make_user("cs_end", lichess_token="lio_cs4")
    cid = _course(h)
    body = _step(h, cid, ["d2d4"]).json()  # nothing of the course below 1.d4
    assert body["kind"] == "end" and body["move_uci"] is None
    assert body["finished"] is False
    assert _finished_at(cid) is None


def _learn_spine(h, cid):
    assert _play(h, cid, [], "e2e4").status_code == 200
    assert _play(h, cid, ["e2e4", "e7e5"], "b1c3").status_code == 200


def test_fresh_course_with_thin_data_starts_at_spine(explorer):
    explorer.data[AFTER_NC3] = [mv("g8f6", 5)]  # too few games: nothing past the entry
    h = make_user("cs_thin", lichess_token="lio_cs12")
    cid = _course(h)
    body = _step(h, cid).json()
    assert body["kind"] == "yours" and body["move_uci"] == "e2e4"
    assert body["finished"] is False
    assert (body["done"], body["total"]) == (0, 1)
    assert _finished_at(cid) is None


def test_step_without_gaps_finishes(explorer):
    explorer.data[AFTER_NC3] = [mv("g8f6", 5)]  # too few games: nothing in scope
    h = make_user("cs_finish", lichess_token="lio_cs5")
    cid = _course(h)
    _learn_spine(h, cid)
    body = _step(h, cid).json()
    assert body["kind"] == "end" and body["finished"] is True
    assert _finished_at(cid) is not None


def test_step_bad_line_and_other_users_course(explorer):
    h = make_user("cs_bad", lichess_token="lio_cs6")
    cid = _course(h)
    assert _step(h, cid, ["e2e5"]).status_code == 400
    assert _step(h, cid, ["zz"]).status_code == 400
    other = make_user("cs_other", lichess_token="lio_cs7")
    assert _step(other, cid).status_code == 404
    assert _play(other, cid, [], "e2e4").status_code == 404
    assert client.post(f"/api/courses/{cid}/deeper", headers=other).status_code == 404


def test_play_adds_course_move_with_introduced_card(explorer):
    h = make_user("cs_play", lichess_token="lio_cs8")
    cid = _course(h)
    r = _play(h, cid, [], "e2e4")
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["kind"] == "theirs" and body["move_uci"] == "e7e5"
    assert _rows(h) == [(key_after(), "e2e4", "course")]
    con = sqlite3.connect(str(_TEST_DB))
    try:
        last, due = con.execute(
            "SELECT last_reviewed_at, due_at FROM review_cards WHERE user_id = ?"
            " AND kind = 'opening'", (user_id(h),),
        ).fetchone()
    finally:
        con.close()
    tomorrow = datetime.now(UTC).date() + timedelta(days=1)
    assert last is not None
    assert datetime.fromisoformat(due) == datetime.combine(tomorrow, datetime.min.time())
    # The same move again writes nothing; the step now knows it
    assert _play(h, cid, [], "e2e4").status_code == 200
    assert len(_rows(h)) == 1
    assert _step(h, cid).json()["known"] is True


def test_play_introduces_a_move_replaced_at_course_start(explorer):
    from tests.helpers import set_line

    h = make_user("cs_replaced", lichess_token="lio_cs_rp")
    set_line(h, "white", ["e4", "e5", "Nf3"])
    r = client.post("/api/courses", json={"color": "white", "spine_uci": VIENNA, "replace": True},
                    headers=h)
    assert r.status_code == 200, r.text
    cid = r.json()["id"]
    line = ["e2e4", "e7e5"]
    # 2.Nc3 is the repertoire move now, but the user hasn't been shown it yet
    body = _step(h, cid, line).json()
    assert body["kind"] == "yours" and body["move_uci"] == "b1c3"
    assert body["known"] is False

    def card():
        con = sqlite3.connect(str(_TEST_DB))
        try:
            return con.execute(
                "SELECT rc.last_reviewed_at, rc.due_at FROM review_cards rc"
                " JOIN repertoire_moves rm ON rm.id = rc.repertoire_move_id"
                " WHERE rc.user_id = ? AND rm.move_uci = 'b1c3'", (user_id(h),)).fetchone()
        finally:
            con.close()
    assert card()[0] is None
    assert _play(h, cid, line, "b1c3").status_code == 200
    last, due = card()
    tomorrow = datetime.now(UTC).date() + timedelta(days=1)
    assert last is not None
    assert datetime.fromisoformat(due) == datetime.combine(tomorrow, datetime.min.time())
    assert _step(h, cid, line).json()["known"] is True


def test_play_swap_needs_replace(explorer):
    h = make_user("cs_swap", lichess_token="lio_cs9")
    cid = _course(h)
    assert _play(h, cid, [], "e2e4").status_code == 200
    assert _play(h, cid, ["e2e4", "e7e5"], "b1c3").status_code == 200
    line = VIENNA + ["g8f6"]
    assert _play(h, cid, line, "f2f4").status_code == 200
    before = _rows(h)
    r = _play(h, cid, line, "g1f3")
    assert r.status_code == 409
    assert r.json()["detail"] == {"conflicts": [{
        "position_key": AFTER_NF6, "yours_san": "f4", "course_san": "Nf3", "removed_below": 0,
        "ply": 4,
    }]}
    assert _rows(h) == before
    r = _play(h, cid, line, "g1f3", replace=True)
    assert r.status_code == 200, r.text
    assert r.json()["fen"].startswith("rnbqkb1r/pppp1ppp/5n2/4p3/4P3/2N2N2/")
    assert (AFTER_NF6, "g1f3", "course") in _rows(h)
    assert (AFTER_NF6, "f2f4", "course") not in _rows(h)


def test_play_off_spine_rejected(explorer):
    h = make_user("cs_offspine", lichess_token="lio_cs10")
    cid = _course(h)
    _play(h, cid, [], "e2e4")
    assert _play(h, cid, ["e2e4", "e7e5"], "g1f3").status_code == 400  # the course plays 2.Nc3
    assert _play(h, cid, ["e2e4"], "e7e5").status_code == 400  # the opponent's move
    assert _play(h, cid, [], "e2e5").status_code == 400  # illegal
    assert _play(h, cid, ["zz"], "e2e4").status_code == 400  # not a line
    # Off the spine, a position the repertoire doesn't reach yet
    assert _play(h, cid, VIENNA + ["g8f6"], "f2f4").status_code == 400
    assert _rows(h) == [(key_after(), "e2e4", "course")]


def test_deeper_extends_and_unfinishes(explorer):
    explorer.data[AFTER_NC3] = [mv("g8f6", 5)]
    h = make_user("cs_deeper", lichess_token="lio_cs11")
    cid = _course(h)
    _learn_spine(h, cid)
    assert _step(h, cid).json()["finished"] is True
    r = client.post(f"/api/courses/{cid}/deeper", headers=h)
    assert r.status_code == 200, r.text
    assert r.json()["depth"] == 8 and r.json()["finished"] is False
    assert _finished_at(cid) is None
    for depth in (10, 12, 14, 16, 18, 20):
        assert client.post(f"/api/courses/{cid}/deeper", headers=h).json()["depth"] == depth
    r = client.post(f"/api/courses/{cid}/deeper", headers=h)
    assert r.status_code == 400


def test_step_without_explorer_uses_masters(explorer, monkeypatch):
    explorer.data.clear()
    monkeypatch.setattr(app.state, "masters_book", _Book({AFTER_NC3: [
        MasterMove("g8f6", 70, 30, 20, 20), MasterMove("b8c6", 30, 10, 10, 10)]}))
    h = make_user("cs_masters")  # no Lichess token
    cid = _course(h)
    r = _step(h, cid, VIENNA)
    assert r.status_code == 200, r.text
    assert r.json()["kind"] == "theirs" and r.json()["move_uci"] == "g8f6"
    assert r.json()["share"] == pytest.approx(0.7)


def _no_engine(monkeypatch):
    async def busy(db, key, **kwargs):
        return None
    monkeypatch.setattr(repertoire_routes, "get_engine_lines", busy)


def test_step_engine_busy_without_data_is_503(explorer, monkeypatch):
    _no_engine(monkeypatch)
    h = make_user("cs_busy", lichess_token="lio_cs13")
    cid = _course(h)
    r = _step(h, cid, VIENNA + ["g8f6"])
    assert r.status_code == 503
    assert r.json()["detail"] == "engine busy"


def test_step_engine_busy_uses_master_move(explorer, monkeypatch):
    _no_engine(monkeypatch)
    monkeypatch.setattr(app.state, "masters_book", _Book({
        AFTER_NC3: [MasterMove("g8f6", 70, 30, 20, 20), MasterMove("b8c6", 30, 10, 10, 10)],
        AFTER_NF6: [MasterMove("f2f4", 300, 120, 80, 100), MasterMove("g1f3", 900, 400, 300, 200)],
    }))
    h = make_user("cs_busy_masters", lichess_token="lio_cs14")
    cid = _course(h)
    body = _step(h, cid, VIENNA + ["g8f6"]).json()
    assert body["kind"] == "yours" and body["move_uci"] == "g1f3"
    assert body["why"] == "Most played by masters here. Played in 900 master games."


def test_step_engine_busy_uses_level_move(explorer, monkeypatch):
    _no_engine(monkeypatch)
    explorer.data[AFTER_NF6] = [mv("f2f4", 200), mv("g1f3", 100)]
    h = make_user("cs_busy_level", lichess_token="lio_cs15")
    cid = _course(h)
    body = _step(h, cid, VIENNA + ["g8f6"]).json()
    assert body["kind"] == "yours" and body["move_uci"] == "f2f4"
    assert body["why"].startswith("Most played at your level.")


def test_finished_cleared_when_gaps_reappear(explorer):
    explorer.data[AFTER_NC3] = [mv("g8f6", 5)]
    h = make_user("cs_reopen", lichess_token="lio_cs16")
    cid = _course(h)
    _learn_spine(h, cid)
    assert _step(h, cid).json()["finished"] is True
    explorer.data[AFTER_NC3] = [mv("g8f6", 60), mv("b8c6", 40)]  # more data arrives
    body = _step(h, cid).json()
    assert body["finished"] is False
    assert _finished_at(cid) is None


def test_step_and_play_schedule_the_course_prefetch(explorer, monkeypatch):
    from app.services import builder_prefetch
    calls = []
    monkeypatch.setattr(builder_prefetch, "schedule_course_prefetch",
                        lambda app, uid, cid, line: calls.append((uid, cid, line)))
    h = make_user("cs_prefetch", lichess_token="lio_cs_pf")
    cid = _course(h)
    uid = user_id(h)
    assert _step(h, cid, []).json()["kind"] == "yours"
    assert calls == [(uid, cid, [])]
    calls.clear()
    # An opponent's step: the client plays it out and asks again at once, so no job
    assert _step(h, cid, ["e2e4"]).json()["kind"] == "theirs"
    assert calls == []
    assert _play(h, cid, [], "e2e4").status_code == 200
    assert calls == [(uid, cid, ["e2e4"])]
    calls.clear()
    assert _play(h, cid, ["e2e4", "e7e5"], "b1c3").status_code == 200
    assert calls == [(uid, cid, ["e2e4", "e7e5", "b1c3"])]
