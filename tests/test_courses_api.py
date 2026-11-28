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
    assert body[0]["total"] >= 1 and body[0]["done"] <= body[0]["total"]
