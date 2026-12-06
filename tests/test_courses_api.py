"""Choosing an opening: search, suggestions and the course list (opening-course.md)."""
from tests.conftest import client
from tests.test_repertoire_api import _user_with_games

VIENNA = ["e4", "e5", "Nc3"]
QGD = ["d4", "d5"]


def test_search_requires_auth():
    assert client.get("/api/courses/search", params={"q": "vienna"}).status_code == 401


def test_search_vienna():
    h = _user_with_games("course_search", [])
    body = client.get("/api/courses/search", params={"q": "vienna"}, headers=h).json()
    assert 0 < len(body) <= 20
    assert body[0]["family"] == "Vienna Game"


def test_suggested_counts_families():
    h = _user_with_games("course_suggest", [(VIENNA, "white", "1-0")] * 3 + [(QGD, "white", "0-1")])
    body = client.get("/api/courses/suggested", params={"color": "white"}, headers=h).json()
    assert body[0]["family"] == "Vienna Game"
    assert body[0]["games"] == 3
    assert body[0]["line"]["name"] == "Vienna Game"
    assert len(body) <= 5


def test_suggested_skips_families_with_a_course():
    import sqlite3

    from app.services.opening_catalog import load_catalog
    from tests.conftest import _TEST_DB

    h = _user_with_games("course_suggest_started", [(VIENNA, "white", "1-0")] * 3 + [(QGD, "white", "0-1")])
    uid = client.get("/api/auth/me", headers=h).json()["id"]
    line = next(line for line in load_catalog() if line.name.startswith("Vienna Game:"))
    con = sqlite3.connect(str(_TEST_DB))
    try:
        con.execute(
            "INSERT INTO opening_courses (user_id, color, name, eco, spine_uci, entry_ply, depth,"
            " created_at) VALUES (?, 'white', ?, ?, ?, 2, 6, '2026-12-01 00:00:00')",
            (uid, line.name, line.eco, " ".join(line.ucis)),
        )
        con.commit()
    finally:
        con.close()
    white = client.get("/api/courses/suggested", params={"color": "white"}, headers=h).json()
    assert "Vienna Game" not in [s["family"] for s in white]
    assert white  # the other family is still suggested


def test_course_list_starts_empty():
    h = _user_with_games("course_list", [])
    assert client.get("/api/courses", params={"color": "white"}, headers=h).json() == []


def test_course_list_most_recent_first_with_counts():
    import sqlite3

    from app.services.opening_catalog import load_catalog
    from tests.conftest import _TEST_DB

    h = _user_with_games("course_list2", [])
    uid = client.get("/api/auth/me", headers=h).json()["id"]
    vienna = next(line for line in load_catalog() if line.name == "Vienna Game")
    con = sqlite3.connect(str(_TEST_DB))
    try:
        for i, name in enumerate(["Older", "Newer"]):
            con.execute(
                "INSERT INTO opening_courses (user_id, color, name, eco, spine_uci, entry_ply, depth,"
                " created_at) VALUES (?, 'white', ?, ?, ?, 2, 6, ?)",
                (uid, name, vienna.eco, " ".join(vienna.ucis[:2 + i]), f"2026-11-0{i + 1} 00:00:00"),
            )
        con.commit()
    finally:
        con.close()
    body = client.get("/api/courses", params={"color": "white"}, headers=h).json()
    assert [c["name"] for c in body] == ["Newer", "Older"]
    assert body[0]["finished"] is False and body[0]["depth"] == 6
    assert body[0]["total"] >= 1 and body[0]["done"] == 0


# --- starting a course --------------------------------------------------------

def _line(name):
    from app.services.opening_catalog import load_catalog

    return next(line for line in load_catalog() if line.name == name)


def _key(sans):
    import chess

    board = chess.Board()
    for san in sans:
        board.push_san(san)
    return board.epd()


def _ruy_repertoire(h):
    """1.e4 e5 2.Nf3 Nc6 3.Bb5 a6 4.Ba4, taught by another course: two moves below 2.Nf3."""
    from tests.helpers import set_line

    set_line(h, "white", ["e4", "e5", "Nf3", "Nc6", "Bb5", "a6", "Ba4"], course_name="Ruy")


def _repertoire_rows(h):
    import sqlite3

    from tests.conftest import _TEST_DB

    uid = client.get("/api/auth/me", headers=h).json()["id"]
    con = sqlite3.connect(str(_TEST_DB))
    try:
        return con.execute(
            "SELECT position_key, move_uci, source FROM repertoire_moves"
            " WHERE user_id = ? AND color = 'white' ORDER BY id", (uid,),
        ).fetchall()
    finally:
        con.close()


def _course_rows(h):
    import sqlite3

    from tests.conftest import _TEST_DB

    uid = client.get("/api/auth/me", headers=h).json()["id"]
    con = sqlite3.connect(str(_TEST_DB))
    try:
        return con.execute("SELECT id FROM opening_courses WHERE user_id = ?", (uid,)).fetchall()
    finally:
        con.close()


def test_create_course_conflict_changes_nothing():
    h = _user_with_games("course_conflict", [])
    _ruy_repertoire(h)
    before = _repertoire_rows(h)
    vienna = _line("Vienna Game")
    r = client.post("/api/courses", json={"color": "white", "spine_uci": vienna.ucis}, headers=h)
    assert r.status_code == 409
    assert r.json()["detail"] == {"conflicts": [{
        "position_key": _key(["e4", "e5"]), "yours_san": "Nf3", "course_san": "Nc3",
        "removed_below": 2, "ply": 2,
    }]}
    assert _repertoire_rows(h) == before
    assert len(_course_rows(h)) == 1  # the Ruy's only


def test_create_course_replace():
    h = _user_with_games("course_replace", [])
    _ruy_repertoire(h)
    vienna = _line("Vienna Game")
    r = client.post("/api/courses", json={"color": "white", "spine_uci": vienna.ucis,
                                           "replace": True}, headers=h)
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["name"] == "Vienna Game" and body["color"] == "white"
    rows = _repertoire_rows(h)
    assert (_key(["e4", "e5"]), "b1c3", "course") in rows
    assert all(uci != "g1f3" for _, uci, _ in rows)
    assert _key(["e4", "e5", "Nf3", "Nc6"]) not in [k for k, _, _ in rows]
    assert len(rows) == 2  # 1.e4 and 2.Nc3
    assert len(_course_rows(h)) == 2  # the Ruy's and the Vienna
    # The replaced move's card isn't introduced yet: the course shows it first
    import sqlite3

    from tests.conftest import _TEST_DB

    con = sqlite3.connect(str(_TEST_DB))
    try:
        (last,) = con.execute(
            "SELECT rc.last_reviewed_at FROM review_cards rc"
            " JOIN repertoire_moves rm ON rm.id = rc.repertoire_move_id"
            " WHERE rm.position_key = ? AND rm.move_uci = 'b1c3' AND rm.source = 'course'"
            " AND rc.user_id = ?",
            (_key(["e4", "e5"]), client.get("/api/auth/me", headers=h).json()["id"]),
        ).fetchone()
    finally:
        con.close()
    assert last is None


def test_create_course_bad_spine():
    h = _user_with_games("course_bad", [])
    for spine in (["e2e4", "e7e5", "a1a8"], ["e2e4", "zz"], ["e2e4", "e7e5", "h2h3", "h7h6"]):
        r = client.post("/api/courses", json={"color": "white", "spine_uci": spine}, headers=h)
        assert r.status_code == 400, spine


def test_create_course_twice_resumes():
    h = _user_with_games("course_twice", [])
    vienna = _line("Vienna Game")
    first = client.post("/api/courses", json={"color": "white", "spine_uci": vienna.ucis},
                        headers=h)
    assert first.status_code == 200, first.text
    assert _repertoire_rows(h) == []  # nothing written until the moves are played
    second = client.post("/api/courses", json={"color": "white", "spine_uci": vienna.ucis},
                         headers=h)
    assert second.status_code == 200
    assert second.json()["id"] == first.json()["id"]
    assert len(_course_rows(h)) == 1


def test_course_depth_at_least_spine():
    from app.services.opening_catalog import load_catalog

    h = _user_with_games("course_depth", [])
    long = next(line for line in load_catalog() if len(line.ucis) == 27)  # 14 moves
    r = client.post("/api/courses", json={"color": "white", "spine_uci": long.ucis}, headers=h)
    assert r.status_code == 200, r.text
    assert r.json()["depth"] == 14
    short = _line("Vienna Game")  # 2 moves: the colour's depth (6)
    r = client.post("/api/courses", json={"color": "white", "spine_uci": short.ucis}, headers=h)
    assert r.json()["depth"] == 6


def test_create_course_race_resumes(monkeypatch):
    """A second first POST that loses the race on the unique row resumes the winner's course."""
    from app.routes import courses

    h = _user_with_games("course_race", [])
    vienna = _line("Vienna Game")
    first = client.post("/api/courses", json={"color": "white", "spine_uci": vienna.ucis},
                        headers=h).json()
    real = courses._find_course
    calls = []

    async def miss_once(*args):
        calls.append(1)
        return None if len(calls) == 1 else await real(*args)

    monkeypatch.setattr(courses, "_find_course", miss_once)
    r = client.post("/api/courses", json={"color": "white", "spine_uci": vienna.ucis}, headers=h)
    assert r.status_code == 200, r.text
    assert r.json()["id"] == first["id"]
    assert len(_course_rows(h)) == 1


def test_course_out_has_entry_fen():
    import chess

    line = _line("Vienna Game")
    h = _user_with_games("course_entry_fen", [])
    r = client.post("/api/courses", json={"color": "white", "spine_uci": line.ucis}, headers=h)
    assert r.status_code == 200, r.text
    course = client.get("/api/courses", params={"color": "white"}, headers=h).json()[0]
    board = chess.Board()
    for uci in line.ucis[:3]:  # the Vienna's entry point is after 2.Nc3
        board.push_uci(uci)
    assert course["entry_fen"] == board.fen()
