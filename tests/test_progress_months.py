"""Month helpers in progress_service (specs/features/03-tactics/progress-stats.md D2)."""
from datetime import UTC, datetime

from app.services.progress_service import last_months, local_date, month_of


def test_month_of_across_a_timezone_month_boundary():
    at = datetime(2026, 11, 30, 23, 30)
    assert month_of(at, "Europe/Zurich") == "2026-12"
    assert month_of(at, "UTC") == "2026-11"


def test_invalid_or_missing_timezone_falls_back_to_utc():
    at = datetime(2026, 11, 30, 23, 30)
    assert month_of(at, "Not/AZone") == "2026-11"
    assert month_of(at, "") == "2026-11"
    assert local_date(at, None).isoformat() == "2026-11-30"


def test_last_months_cross_a_year():
    assert last_months(datetime(2027, 1, 15, 12), "UTC", 3) == ["2026-11", "2026-12", "2027-01"]
    assert last_months(datetime(2027, 1, 15, 12, tzinfo=UTC), "UTC", 1) == ["2027-01"]


def test_last_months_in_the_users_timezone():
    # Already January in Zurich
    assert last_months(datetime(2026, 12, 31, 23, 30), "Europe/Zurich", 2) == [
        "2026-12", "2027-01"]
    assert len(last_months(datetime(2026, 6, 1), "UTC", 12)) == 12
