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
from tests.helpers import FakeBook as _Book
from tests.helpers import FakeExplorer, key_after, make_user, mv, user_id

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
    # Nf3 is within 50 cp of f4 and scores clearly better at the user's level (200+ games each)
    explorer.data[AFTER_NF6] = [
        ExplorerMove(uci="f2f4", san="f4", games=200, white=60, draws=20, black=120),
        ExplorerMove(uci="g1f3", san="Nf3", games=200, white=120, draws=20, black=60),
    ]
    h = make_user("cs_recommend", lichess_token="lio_cs3")
    cid = _course(h)
    body = _step(h, cid, VIENNA + ["g8f6"]).json()
    assert body["kind"] == "yours"
    assert body["move_uci"] == "g1f3"
    assert body["on_spine"] is False and body["known"] is False
    assert "g1f3" in [o["uci"] for o in body["options"]]
    assert "f2f4" in [o["uci"] for o in body["options"]]
    assert body["why"] == "Engine's choice #2. Scores 65% at your level, played in 50% of games."


def test_step_options_include_own_game_moves(explorer):
    # 3.Bc4 comes from neither the engine nor the explorer: only from the user's own games
    import json

    from tests.test_repertoire_api import _positions
    h = make_user("cs_own_moves", lichess_token="lio_cs_own")
    con = sqlite3.connect(str(_TEST_DB))
    try:
        for i in range(2):
            con.execute(
                "INSERT INTO analyzed_games (user_id, lichess_game_id, lichess_username, user_color,"
                " white_name, black_name, result, played_at, analyzed_at, positions, user_moves)"
                " VALUES (?, ?, 'x', 'white', 'W', 'B', '1-0', '2026-10-01', '2026-10-01', ?, 0)",
                (user_id(h), f"csown{i:03d}", json.dumps(_positions(["e4", "e5", "Nc3", "Nf6", "Bc4"]))),
            )
        con.commit()
    finally:
        con.close()
    cid = _course(h)
    body = _step(h, cid, VIENNA + ["g8f6"]).json()
    assert body["kind"] == "yours" and body["on_spine"] is False
    own = {o["uci"]: o for o in body["options"]}
    assert "f1c4" in own
    assert own["f1c4"]["games"] == 2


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


def _replay_twice(h, cid, line):
    """The drill's two clean runs of a variation just learned."""
    for _ in range(2):
        r = client.post(f"/api/courses/{cid}/drill", headers=h,
                        json={"line": list(line), "clean": True})
        assert r.status_code == 200, r.text
    return r.json()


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
    assert body["drill"]["line"] == VIENNA and body["finished"] is False  # replay it first
    body = _replay_twice(h, cid, VIENNA)
    assert body["drill"] is None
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
    _replay_twice(h, cid, VIENNA)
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
    _replay_twice(h, cid, VIENNA)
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


# --- the drill: two clean runs before the next variation ----------------------

LINE1 = VIENNA + ["g8f6", "f2f4"]  # the first variation, f4 being the engine's pick


def _learn_first_variation(h, cid):
    _learn_spine(h, cid)
    r = _play(h, cid, VIENNA + ["g8f6"], "f2f4")
    assert r.status_code == 200, r.text
    return r.json()


def _drill(h, cid, line, clean):
    return client.post(f"/api/courses/{cid}/drill", headers=h,
                       json={"line": list(line), "clean": clean})


def test_new_move_starts_drill_at_end(explorer):
    h = make_user("cs_drill_start", lichess_token="lio_cd1")
    cid = _course(h)
    # Before the variation's end, no drill yet
    assert _play(h, cid, [], "e2e4").json()["drill"] is None
    body = _learn_first_variation(h, cid)
    assert body["kind"] == "end"
    assert body["drill"] == {"line": LINE1, "clean_runs": 0, "needed": 2}
    assert body["finished"] is False


def test_known_variation_no_drill(explorer):
    from tests.helpers import set_line

    h = make_user("cs_drill_known", lichess_token="lio_cd2")
    set_line(h, "white", ["e4", "e5", "Nc3", "Nf6", "f4"])
    con = sqlite3.connect(str(_TEST_DB))
    try:  # seen before (say, in line practice): known to the course
        con.execute("UPDATE review_cards SET last_reviewed_at = '2026-11-01' WHERE user_id = ?",
                    (user_id(h),))
        con.commit()
    finally:
        con.close()
    cid = _course(h)
    assert _step(h, cid).json()["known"] is True
    body = _learn_first_variation(h, cid)
    assert body["kind"] == "end" and body["drill"] is None


def test_drill_blocks_next_variation(explorer):
    h = make_user("cs_drill_block", lichess_token="lio_cd3")
    cid = _course(h)
    _learn_first_variation(h, cid)
    body = _step(h, cid).json()  # from the start: the drill, not the 3...Nc6 variation
    assert body["kind"] == "yours" and body["move_uci"] == "e2e4"
    assert body["known"] is True and body["options"] == []
    assert body["drill"]["line"] == LINE1
    body = _step(h, cid, VIENNA).json()
    assert body["kind"] == "theirs" and body["move_uci"] == "g8f6"
    # Off the drilled line, the drill starts over
    body = _step(h, cid, VIENNA + ["b8c6"]).json()
    assert body["kind"] == "yours" and body["move_uci"] == "e2e4"
    assert body["fen"] == chess.Board().fen()
    assert _step(h, cid, LINE1).json()["kind"] == "end"
    # Nor can a move off it be learned meanwhile
    assert _play(h, cid, VIENNA + ["b8c6"], "f2f4").status_code == 400


def test_drill_needs_two_clean_in_a_row(explorer):
    h = make_user("cs_drill_runs", lichess_token="lio_cd4")
    cid = _course(h)
    _learn_first_variation(h, cid)
    assert _drill(h, cid, LINE1, True).json()["drill"]["clean_runs"] == 1
    assert _drill(h, cid, LINE1, False).json()["drill"]["clean_runs"] == 0
    body = _drill(h, cid, LINE1, True).json()
    assert body["drill"]["clean_runs"] == 1
    assert body["kind"] == "yours" and body["move_uci"] == "e2e4"
    body = _drill(h, cid, LINE1, True).json()
    assert body["drill"] is None
    assert body["kind"] == "yours" and body["move_uci"] == "e2e4"
    # The next variation: 3...Nc6, not the drilled 3...Nf6
    body = _step(h, cid, VIENNA).json()
    assert body["kind"] == "theirs" and body["move_uci"] == "b8c6"
    assert (body["done"], body["total"]) == (1, 2)
    con = sqlite3.connect(str(_TEST_DB))
    try:
        logs = con.execute("SELECT count(*) FROM review_logs rl JOIN review_cards rc"
                           " ON rc.id = rl.card_id WHERE rc.user_id = ?",
                           (user_id(h),)).fetchone()[0]
    finally:
        con.close()
    assert logs == 0  # drill runs grade no cards


def test_drill_run_wrong_line(explorer):
    h = make_user("cs_drill_wrong", lichess_token="lio_cd5")
    cid = _course(h)
    assert _drill(h, cid, LINE1, True).status_code == 400  # no drill yet
    _learn_first_variation(h, cid)
    assert _drill(h, cid, VIENNA + ["g8f6", "g1f3"], True).status_code == 400
    assert _drill(h, cid, VIENNA, True).status_code == 400
    assert _step(h, cid).json()["drill"]["clean_runs"] == 0


def test_course_out_carries_drill(explorer):
    h = make_user("cs_drill_resume", lichess_token="lio_cd6")
    cid = _course(h)
    _learn_first_variation(h, cid)
    _drill(h, cid, LINE1, True)
    # Picking the same opening again resumes it, in its drill
    r = client.post("/api/courses", json={"color": "white", "spine_uci": VIENNA}, headers=h)
    assert r.json()["drill"] == {"line": LINE1, "clean_runs": 1, "needed": 2}
    listed = client.get("/api/courses", params={"color": "white"}, headers=h).json()
    assert listed[0]["drill"]["line"] == LINE1


def test_swap_on_drilled_line_restarts_drill(explorer):
    h = make_user("cs_drill_swap", lichess_token="lio_cd7")
    cid = _course(h)
    _learn_first_variation(h, cid)
    _drill(h, cid, LINE1, True)
    body = _play(h, cid, VIENNA + ["g8f6"], "g1f3", replace=True).json()
    assert body["kind"] == "end"
    assert body["drill"] == {"line": VIENNA + ["g8f6", "g1f3"], "clean_runs": 0, "needed": 2}


# --- why the opponent played their move, on their turn ------------------------

def _explain(key, uci, body, source="claude"):
    import json

    con = sqlite3.connect(str(_TEST_DB))
    try:
        con.execute(
            "INSERT INTO opening_explanations (position_key, move_uci, source, body, model,"
            " prompt_version, report_count, created_at, updated_at)"
            " VALUES (?, ?, ?, ?, 'm', 3, 0, '2026-11-29', '2026-11-29')",
            (key, uci, source, json.dumps(body)))
        con.commit()
    finally:
        con.close()


def _unexplain(key):
    con = sqlite3.connect(str(_TEST_DB))
    try:
        con.execute("DELETE FROM opening_explanations WHERE position_key = ?", (key,))
        con.commit()
    finally:
        con.close()


def test_their_move_shown_on_their_turn(explorer):
    _explain(AFTER_NF6, "g1f3", {"their_move": "Nf6 hits e4.", "why_this_move": "w",
                                 "plan": "p"})
    try:
        h = make_user("cs_theirs_why", lichess_token="lio_tw1")
        cid = _course(h)
        # The reply 3...Nf6 about to play: from an explanation of the position it reaches
        body = _step(h, cid, VIENNA).json()
        assert body["kind"] == "theirs" and body["their_move"] == "Nf6 hits e4."
        # Then the user's turn keeps it (f4 is the pick, with no explanation of its own)
        body = _step(h, cid, VIENNA + ["g8f6"]).json()
        assert body["kind"] == "yours" and body["move_uci"] == "f2f4"
        assert body["explanation"] is None and body["their_move"] == "Nf6 hits e4."
        # The user's own move's explanation comes first
        _explain(AFTER_NF6, "f2f4", {"their_move": "Nf6 develops.", "why_this_move": "w",
                                     "plan": "p"})
        assert _step(h, cid, VIENNA).json()["their_move"] == "Nf6 hits e4."  # f4 not chosen yet
        _play(h, cid, [], "e2e4")
        _play(h, cid, ["e2e4", "e7e5"], "b1c3")
        _play(h, cid, VIENNA + ["g8f6"], "f2f4")
        body = client.post(f"/api/courses/{cid}/drill", headers=h,
                           json={"line": VIENNA + ["g8f6", "f2f4"], "clean": True}).json()
        assert body["their_move"] is None  # the first move: no opponent move yet
        assert _step(h, cid, VIENNA).json()["their_move"] == "Nf6 develops."
        assert _step(h, cid, VIENNA + ["g8f6"]).json()["their_move"] == "Nf6 develops."
    finally:
        _unexplain(AFTER_NF6)


def test_their_move_none_without_explanations(explorer):
    h = make_user("cs_theirs_none", lichess_token="lio_tw2")
    cid = _course(h)
    assert _step(h, cid, VIENNA).json()["their_move"] is None
    assert _step(h, cid).json()["their_move"] is None


def test_step_names_the_variation(explorer):
    h = make_user("cs_opening_name", lichess_token="lio_on1")
    cid = _course(h)
    assert _step(h, cid).json()["opening"] is None  # the starting position
    body = _step(h, cid, VIENNA).json()
    assert body["opening"] == {"eco": "C25", "name": "Vienna Game"}
    # Past the last named position, the deepest name along the line stays
    deeper = _step(h, cid, VIENNA + ["g8f6"]).json()["opening"]
    assert deeper is not None and deeper["name"].startswith("Vienna Game")


def test_step_yours_lists_also_good_and_theory_marker(explorer):
    # Off the spine at 3...Nf6: f4 picked, Nf3 10 cp behind is also good, d3 isn't
    h = make_user("cs_also_good", lichess_token="lio_cs_ag")
    cid = _course(h)
    body = _step(h, cid, VIENNA + ["g8f6"]).json()
    assert body["kind"] == "yours" and body["move_uci"] == "f2f4"
    assert body["also_good"] == ["g1f3"]
    assert body["out_of_theory_at"] is None  # 1.e4 e5 2.Nc3 Nf6: all theory
    # 2...h6 isn't theory: the line leaves the book at ply 3
    r = _step(h, cid, VIENNA + ["h7h6"])
    assert r.status_code == 200, r.text
    assert r.json()["out_of_theory_at"] == 3


def _set_plan(cid, planned, complete):
    con = sqlite3.connect(str(_TEST_DB))
    try:
        con.execute("UPDATE opening_courses SET planned_variations = ?, planned_complete = ?"
                    " WHERE id = ?", (planned, complete, cid))
        con.commit()
    finally:
        con.close()


def _plan(cid):
    con = sqlite3.connect(str(_TEST_DB))
    try:
        return con.execute("SELECT planned_variations, planned_complete FROM opening_courses"
                           " WHERE id = ?", (cid,)).fetchone()
    finally:
        con.close()


def test_deeper_resets_plan(explorer):
    h = make_user("cs_plan_deeper", lichess_token="lio_cs20")
    cid = _course(h)
    _set_plan(cid, 9, 1)
    assert client.post(f"/api/courses/{cid}/deeper", headers=h).status_code == 200
    assert _plan(cid) == (None, 0)


def test_course_out_uses_plan(explorer):
    h = make_user("cs_plan_out", lichess_token="lio_cs21")
    cid = _course(h)
    _set_plan(cid, 50, 1)
    (listed,) = client.get("/api/courses", params={"color": "white"}, headers=h).json()
    assert listed["total"] == 50 and listed["complete"] is True
    step = _step(h, cid).json()
    assert step["total"] == 50 and step["complete"] is True
    _set_plan(cid, 50, 0)
    assert _step(h, cid).json()["complete"] is False
