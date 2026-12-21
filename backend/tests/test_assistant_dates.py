"""
One clock for "today" and deterministic Turkish day-name resolution (no LLM).
"""
import pathlib
import re
from datetime import UTC, date, datetime
from unittest.mock import patch

import pytest

from app.ai.agents import dates
from app.ai.agents.tools.common import resolve_period
from app.core import clock
from app.core.config import settings

MONDAY = date(2026, 12, 21)
FRIDAY = date(2026, 12, 25)
SUNDAY = date(2026, 12, 27)


# ---------------------------------------------------------------- clock

def test_today_follows_app_timezone_not_utc(monkeypatch):
    monkeypatch.setattr(settings, "APP_TIMEZONE", "Europe/Istanbul")
    utc_evening = datetime(2026, 12, 21, 22, 30, tzinfo=UTC)  # 01:30 on the 22nd in Istanbul
    with patch("app.core.clock.datetime") as fake:
        fake.now.side_effect = lambda tz=None: utc_evening.astimezone(tz)
        assert clock.today() == date(2026, 12, 22)
        assert clock.now_naive() == datetime(2026, 12, 22, 1, 30)


def test_no_date_today_left_in_app_code():
    root = pathlib.Path(__file__).resolve().parents[1] / "app"
    offenders = [str(p.relative_to(root)) for p in root.rglob("*.py")
                 if p.name != "clock.py" and re.search(r"\bdate\.today\(\)|datetime\.today\(\)", p.read_text(encoding="utf-8"))]
    assert offenders == []


# ---------------------------------------------------------------- day names

@pytest.mark.parametrize("name, today, expected", [
    ("cuma", MONDAY, date(2026, 12, 25)),
    ("Cuma", FRIDAY, date(2027, 1, 1)),          # asked on a Friday: next week's
    ("pazartesi", MONDAY, date(2026, 12, 28)),
    ("salı", MONDAY, date(2026, 12, 22)),
    ("SALI", MONDAY, date(2026, 12, 22)),
    ("carsamba", MONDAY, date(2026, 12, 23)),     # without Turkish letters
    ("Perşembe", SUNDAY, date(2026, 12, 31)),
    ("pazar", date(2026, 12, 26), date(2026, 12, 27)),
    ("cumartesi", date(2026, 12, 31), date(2027, 1, 2)),  # across the year
])
def test_next_weekday(name, today, expected):
    assert dates.next_weekday(name, today) == expected


@pytest.mark.parametrize("name, today, expected", [
    ("cuma", MONDAY, date(2027, 1, 1)),
    ("pazartesi", SUNDAY, date(2026, 12, 28)),
    ("pazar", MONDAY, date(2027, 1, 3)),
])
def test_next_week_day(name, today, expected):
    assert dates.next_week_day(name, today) == expected


def test_unknown_day_name():
    with pytest.raises(ValueError):
        dates.next_weekday("yarın", MONDAY)


@pytest.mark.parametrize("today", [MONDAY, FRIDAY, SUNDAY])
def test_calendar_week_is_monday_to_sunday(today):
    start, end = dates.calendar_week(today)
    assert start.weekday() == 0 and end.weekday() == 6 and start <= today <= end
    assert (dates.calendar_week(today, 1)[0] - start).days == 7
    assert (start - dates.calendar_week(today, -1)[0]).days == 7


def test_date_table_lists_every_day_of_the_next_14_days_with_its_turkish_name():
    note = dates.date_table_note(MONDAY)
    for i in range(15):
        d = date.fromordinal(MONDAY.toordinal() + i)
        assert f"{dates.WEEKDAYS_TR[d.weekday()]} {d.isoformat()}" in note
    assert "Pazartesi 2026-12-21 (bugün)" in note and "Salı 2026-12-22 (yarın)" in note
    assert "Pazar 2026-12-20 (dün)" in note
    assert "cuma = 2026-12-25 (haftaya cuma = 2027-01-01)" in note
    assert "pazartesi = 2026-12-28" in note
    assert "2026-12-21 - 2026-12-27" in note  # this calendar week


def test_system_message_carries_the_table():
    from app.ai.agents.base import current_date_note

    note = current_date_note(datetime(2026, 12, 25, 10, 0))
    assert "2026-12-25" in note and "cuma = 2027-01-01" in note and "this_week" in note


# ---------------------------------------------------------------- periods

def test_this_week_is_the_calendar_week_and_week_stays_last_7_days():
    assert resolve_period("this_week", today=date(2026, 12, 23)) == (date(2026, 12, 21), date(2026, 12, 27), "Bu hafta")
    assert resolve_period("week", today=date(2026, 12, 23)) == (date(2026, 12, 17), date(2026, 12, 23), "Son 7 gün")
    assert resolve_period("this_week", today=SUNDAY)[0] == MONDAY


def test_resolve_period_default_today_comes_from_the_clock():
    with patch("app.ai.agents.tools.common.local_today", return_value=FRIDAY):
        assert resolve_period("today") == (FRIDAY, FRIDAY, "Bugün")
