"""Deleting a course: its moves, cards and history go; other courses' moves stay reachable."""
import sqlite3

from tests.conftest import _TEST_DB, client
from tests.helpers import make_user, user_id
from tests.test_course_membership import _course_ids
from tests.test_course_steps import _course, _learn_spine, _play, engine, explorer  # noqa: F401

SICILIAN_CLOSED = ["e2e4", "c7c5", "b1c3"]


def _count(sql, h):
    con = sqlite3.connect(str(_TEST_DB))
    try:
        return con.execute(sql, (user_id(h),)).fetchone()[0]
    finally:
        con.close()


def test_delete_course_removes_its_moves_and_cards(explorer):  # noqa: F811
    h = make_user("del_course", lichess_token="lio_del1")
    cid = _course(h)
    _learn_spine(h, cid)
    assert _count("SELECT count(*) FROM review_cards WHERE user_id = ?", h) == 2

    r = client.delete(f"/api/courses/{cid}", headers=h)
    assert r.status_code == 204, r.text

    assert client.get("/api/courses?color=white", headers=h).json() == []
    assert _course_ids(h) == []
    assert _count("SELECT count(*) FROM review_cards WHERE user_id = ?", h) == 0
    # Started again from scratch: a new course with nothing learned
    again = _course(h)
    assert _course_ids(h) == []
    assert client.get(f"/api/courses/{again}/summary", headers=h).status_code == 200


def test_delete_keeps_moves_another_course_needs(explorer):  # noqa: F811
    h = make_user("del_shared", lichess_token="lio_del2")
    vienna = _course(h)
    _learn_spine(h, vienna)  # 1.e4 is the Vienna's (the older course)
    sicilian = _course(h, SICILIAN_CLOSED)
    assert _play(h, sicilian, ["e2e4", "c7c5"], "b1c3").status_code == 200

    assert client.delete(f"/api/courses/{vienna}", headers=h).status_code == 204
    # 1.e4 now belongs to the Sicilian, which still reaches its 2.Nc3
    assert _course_ids(h) == [("e2e4", sicilian), ("b1c3", sicilian)]


def test_delete_other_users_course_is_404(explorer):  # noqa: F811
    owner = make_user("del_owner", lichess_token="lio_del3")
    other = make_user("del_other", lichess_token="lio_del4")
    cid = _course(owner)
    assert client.delete(f"/api/courses/{cid}", headers=other).status_code == 404
    assert client.delete("/api/courses/999999", headers=owner).status_code == 404
