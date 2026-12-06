"""Onboarding runs once and is remembered on the server (specs/features/redesign/design.md)."""
import sqlite3

from tests.conftest import _TEST_DB, client
from tests.helpers import make_user


def _onboarded_at(headers) -> str | None:
    uid = client.get("/api/auth/me", headers=headers).json()["id"]
    con = sqlite3.connect(str(_TEST_DB))
    try:
        return con.execute("SELECT onboarded_at FROM users WHERE id = ?", (uid,)).fetchone()[0]
    finally:
        con.close()


def test_new_user_not_onboarded():
    h = make_user("onboard_new")
    assert client.get("/api/auth/me", headers=h).json()["onboarded"] is False


def test_done_marks_onboarded():
    h = make_user("onboard_done")
    assert client.post("/api/onboarding/done", headers=h).status_code == 204
    assert client.get("/api/auth/me", headers=h).json()["onboarded"] is True
    first = _onboarded_at(h)
    assert client.post("/api/onboarding/done", headers=h).status_code == 204
    assert _onboarded_at(h) == first


def test_done_needs_sign_in():
    assert client.post("/api/onboarding/done").status_code in (401, 403)
