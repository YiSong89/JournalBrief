"""Schedule date arithmetic used by --schedule."""

from datetime import datetime
from zoneinfo import ZoneInfo

from journalbrief import _next_run_at


def _dt(text):
    return datetime.fromisoformat(text).replace(tzinfo=ZoneInfo("UTC"))


def test_next_run_later_today():
    now = _dt("2026-12-04T06:15:00")
    assert _next_run_at(now, "08:00", "daily") == _dt("2026-12-04T08:00:00")


def test_next_run_rolls_to_tomorrow_when_past():
    now = _dt("2026-12-04T09:30:00")
    assert _next_run_at(now, "08:00", "daily") == _dt("2026-12-05T08:00:00")


def test_weekdays_skips_saturday():
    # 2026-12-04 is a Friday; 08:00 has passed, so the next weekday is Monday.
    now = _dt("2026-12-04T09:30:00")
    assert _next_run_at(now, "08:00", "weekdays") == _dt("2026-12-07T08:00:00")


def test_weekdays_skips_weekend_to_monday():
    # Saturday morning -> Monday 08:00.
    now = _dt("2026-12-05T07:00:00")
    assert _next_run_at(now, "08:00", "weekdays") == _dt("2026-12-07T08:00:00")


def test_exact_time_rolls_forward():
    now = _dt("2026-12-04T08:00:00")
    assert _next_run_at(now, "08:00", "daily") == _dt("2026-12-05T08:00:00")
