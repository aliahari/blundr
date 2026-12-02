"""A course page's Review: its due variations apart from new ones (course-openings.md, task 4)."""
import sqlite3

from tests.conftest import _TEST_DB, client
from tests.helpers import FakeExplorer, make_user, set_line, user_id

ITALIAN = ["e4", "e5", "Nf3", "Nc6", "Bc4", "Bc5", "c3"]
TWO_KNIGHTS = ["e4", "e5", "Nf3", "Nc6", "Bc4", "Nf6", "d3"]
SCOTCH_PETROV = ["e4", "e5", "Nf3", "Nf6", "Nxe5"]  # a third leaf, another course's line


def _schedule(h, san, *, due: bool):
    """The card of the user's move `san`: seen, and due yesterday or in a week."""
    con = sqlite3.connect(str(_TEST_DB))
    try:
        con.execute(
            "UPDATE review_cards SET last_reviewed_at = '2026-10-01', repetitions = 1,"
            " interval_days = 1, due_at = ? WHERE repertoire_move_id IN (SELECT id FROM"
            " repertoire_moves WHERE user_id = ? AND move_san = ?)",
            ("2026-10-02" if due else "2099-01-01", user_id(h), san))
        con.commit()
    finally:
        con.close()


def _seen_all(h):
    con = sqlite3.connect(str(_TEST_DB))
    try:
        con.execute("UPDATE review_cards SET last_reviewed_at = '2026-10-01', repetitions = 1,"
                    " interval_days = 1, due_at = '2099-01-01' WHERE user_id = ?", (user_id(h),))
        con.commit()
    finally:
        con.close()


def _no_explorer(monkeypatch):
    from app.services import explorer_service
    monkeypatch.setattr(explorer_service, "explorer_moves", FakeExplorer({}))


def test_line_restricted_to_course():
    h = make_user("cr_two")
    italian = set_line(h, "white", ITALIAN, course_name="Italian")
    petrov = set_line(h, "white", SCOTCH_PETROV, course_name="Petrov")
    _seen_all(h)
    _schedule(h, "c3", due=True)    # the Italian's
    _schedule(h, "Nxe5", due=True)  # the other course's
    line = client.get("/api/reviews/line", headers=h, params={"course_id": italian}).json()
    assert [m["san"] for m in line["moves"]] == ITALIAN
    graded = [m["san"] for m in line["moves"] if m["graded"]]
    assert graded == ["c3"]
    # 1.e4 and 2.Nf3 belong to the Italian (made first) but lead to both: still only
    # the Petrov's own line and its due move under its id
    line = client.get("/api/reviews/line", headers=h, params={"course_id": petrov}).json()
    assert [m["san"] for m in line["moves"]] == SCOTCH_PETROV
    assert [m["san"] for m in line["moves"] if m["graded"]] == ["Nxe5"]
    # Answered: nothing left in the Italian
    card = next(m["card_id"] for m in client.get(
        "/api/reviews/line", headers=h, params={"course_id": italian}).json()["moves"]
        if m["graded"])
    assert client.post(f"/api/reviews/{card}", headers=h, json={"correct": True}).status_code == 200
    assert client.get("/api/reviews/line", headers=h, params={"course_id": italian}).json() is None


def test_line_unknown_course_404():
    h = make_user("cr_mine")
    other = make_user("cr_theirs")
    theirs = set_line(other, "white", ITALIAN)
    r = client.get("/api/reviews/line", headers=h, params={"course_id": theirs})
    assert r.status_code == 404
    assert client.get("/api/reviews/line", headers=h, params={"course_id": 999999}).status_code == 404
    assert client.get(f"/api/courses/{theirs}/summary", headers=h).status_code == 404


def test_course_summary_counts(monkeypatch):
    _no_explorer(monkeypatch)
    h = make_user("cr_summary")
    cid = set_line(h, "white", ITALIAN)
    set_line(h, "white", TWO_KNIGHTS)
    set_line(h, "white", SCOTCH_PETROV)
    _seen_all(h)
    _schedule(h, "d3", due=True)  # only the Two Knights' leaf
    con = sqlite3.connect(str(_TEST_DB))
    try:
        con.execute("UPDATE review_cards SET interval_days = 15 WHERE repertoire_move_id IN"
                    " (SELECT id FROM repertoire_moves WHERE user_id = ? AND move_san = 'e4')",
                    (user_id(h),))
        con.commit()
    finally:
        con.close()
    body = client.get(f"/api/courses/{cid}/summary", headers=h).json()
    assert body["due_variations"] == 1
    assert body["learned_moves"] == 6  # e4 Nf3 Bc4 c3 d3 Nxe5
    assert body["mastered_moves"] == 1
    assert body["new_variations"] >= 0
    courses = client.get("/api/courses", headers=h, params={"color": "white"}).json()
    assert [(c["id"], c["due"]) for c in courses] == [(cid, 1)]

    _schedule(h, "d3", due=False)
    assert client.get(f"/api/courses/{cid}/summary", headers=h).json()["due_variations"] == 0
