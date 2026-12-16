"""
Placeholders in the dataset, resolved on the day of the run.

    {date.tomorrow}        -> "2026-12-17"      dates are Europe/Istanbul calendar days
    {fx.loyal_1.name}      -> a demo customer picked by fixtures.py

Seed dates move with the day the demo was created, so neither expected dates
nor customer names are written into the dataset. Everything here is pure (no
database), so it is unit-tested with a fixed `today`.
"""
from __future__ import annotations

import re
from datetime import date, timedelta
from typing import Any

WEEKDAY_KEYS = ("mon", "tue", "wed", "thu", "fri", "sat", "sun")
WEEKDAYS_TR = ("pazartesi", "salı", "çarşamba", "perşembe", "cuma", "cumartesi", "pazar")
MONTHS_TR = ("Ocak", "Şubat", "Mart", "Nisan", "Mayıs", "Haziran", "Temmuz", "Ağustos", "Eylül",
             "Ekim", "Kasım", "Aralık")

PLACEHOLDER = re.compile(r"\{((?:date|fx)\.[a-z0-9_.]+)\}")

# Every fixture key fixtures.py must provide, with its fields. The dataset may only use these.
CUSTOMER_FIXTURES = ("loyal_1", "loyal_2", "loyal_3", "regular_1", "regular_2", "regular_3")
APPOINTMENT_FIXTURES = ("cancel_1", "cancel_2", "cancel_3", "cancel_4", "cancel_5", "move_1", "move_2", "move_3")
APPOINTMENT_FIELDS = ("name", "date", "time", "rel", "rel_cap", "date_tr", "next_day", "plus_week", "later_time")
FIXTURE_KEYS = (
    tuple(f"fx.{k}.name" for k in CUSTOMER_FIXTURES)
    + tuple(f"fx.{k}.{f}" for k in APPOINTMENT_FIXTURES for f in APPOINTMENT_FIELDS)
    + ("fx.ascii_1.name_lower", "fx.ambig_first.value", "fx.unknown.name")
    + ("fx.slot.fri", "fx.slot.tue", "fx.slot.day_after")  # a free 'HH:MM' that day (fallback 15:00)
)
SLOT_FIXTURES = {"fri": "date.wd.fri", "tue": "date.wd.tue", "day_after": "date.day_after"}


def date_tr(d: date) -> str:
    """2026-12-18 -> '18 Aralık'"""
    return f"{d.day} {MONTHS_TR[d.month - 1]}"


def relative_phrase(d: date, today: date) -> str:
    """How a person names the day of an appointment: 'yarınki', 'cuma günkü', '28 Aralık tarihli'."""
    offset = (d - today).days
    if offset == 1:
        return "yarınki"
    if 2 <= offset <= 6:
        return f"{WEEKDAYS_TR[d.weekday()]} günkü"
    return f"{date_tr(d)} tarihli"


def date_values(today: date) -> dict[str, date]:
    """All {date.*} placeholders for `today` (an Europe/Istanbul calendar day)."""
    month_start = today.replace(day=1)
    last_month_end = month_start - timedelta(days=1)
    monday = today - timedelta(days=today.weekday())
    values = {
        "date.today": today,
        "date.tomorrow": today + timedelta(days=1),
        "date.day_after": today + timedelta(days=2),
        "date.yesterday": today - timedelta(days=1),
        "date.month_start": month_start,
        "date.last_month_start": last_month_end.replace(day=1),
        "date.last_month_end": last_month_end,
        "date.week7_start": today - timedelta(days=6),       # "son 7 gün" (tool period 'week')
        "date.calweek_start": monday,                         # "bu hafta" = Monday..Sunday
        "date.calweek_end": monday + timedelta(days=6),
        "date.quarter_start": today - timedelta(days=89),     # "son 90 gün / son 3 ay" (tool period 'quarter')
        "date.year_start": today.replace(month=1, day=1),
    }
    for i, key in enumerate(WEEKDAY_KEYS):
        # "cuma": the next such day after today (a Friday asked on a Friday means next week)
        ahead = (i - today.weekday()) % 7 or 7
        values[f"date.wd.{key}"] = today + timedelta(days=ahead)
        # "haftaya cuma": that day of next week
        values[f"date.nextweek.{key}"] = monday + timedelta(days=7 + i)
    return values


def appointment_fields(name: str, day: date, start: str, today: date) -> dict[str, str]:
    """Fields of an appointment fixture; `start` is 'HH:MM'."""
    hour, minute = (int(x) for x in start.split(":"))
    later = min(hour + 2, 18)
    rel = relative_phrase(day, today)
    return {
        "name": name,
        "date": day.isoformat(),
        "time": f"{hour:02d}:{minute:02d}",
        "rel": rel,
        "rel_cap": rel[:1].upper() + rel[1:],
        "date_tr": date_tr(day),
        "next_day": (day + timedelta(days=1)).isoformat(),
        "plus_week": (day + timedelta(days=7)).isoformat(),
        "later_time": f"{later:02d}:{minute:02d}",
    }


def resolve(obj: Any, values: dict[str, Any]) -> Any:
    """
    Replaces placeholders in strings, recursively through lists and dicts.
    A string that is exactly one placeholder becomes the value itself (a date
    becomes its ISO text). Unknown placeholders raise KeyError.
    """
    if isinstance(obj, str):
        whole = PLACEHOLDER.fullmatch(obj)
        if whole:
            return _text(values[whole.group(1)])
        return PLACEHOLDER.sub(lambda m: _text(values[m.group(1)]), obj)
    if isinstance(obj, list):
        return [resolve(x, values) for x in obj]
    if isinstance(obj, dict):
        return {k: resolve(v, values) for k, v in obj.items()}
    return obj


def placeholders_in(obj: Any) -> set[str]:
    """Every placeholder name used anywhere in obj."""
    if isinstance(obj, str):
        return set(PLACEHOLDER.findall(obj))
    if isinstance(obj, list):
        return set().union(*(placeholders_in(x) for x in obj)) if obj else set()
    if isinstance(obj, dict):
        return set().union(*(placeholders_in(v) for v in obj.values())) if obj else set()
    return set()


def _text(value: Any) -> str:
    return value.isoformat() if isinstance(value, date) else str(value)
