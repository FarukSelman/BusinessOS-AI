"""
Relative dates for the assistant, computed in code (never by the LLM).

The system prompt gets a small lookup table built here: the past week and the
next 14 days with their Turkish day names, plus the calendar-week bounds. The
model only has to look a day name up, not count days.

Why a table and not a date tool: the model's errors were day arithmetic
("pazartesi" -> wrong date). A table removes the arithmetic without an extra
tool round trip: no extra LLM call, only ~450 prompt tokens that are the
same all day (so they fall in the prompt cache), and it works in every agent
without changing their tool lists or the tools the model must pick.

Conventions (one place, unit-tested):
- "bugün", "yarın", "öbür gün", "dün"
- a bare day name ("cuma") = the next such day AFTER today; today itself is "bugün"
- "haftaya cuma" / "gelecek hafta cuma" = that day of next calendar week
- "bu hafta" = this calendar week, Monday..Sunday; "son 7 gün" = today and the 6 days before
"""
import re
from datetime import date, timedelta

WEEKDAYS_TR = ("Pazartesi", "Salı", "Çarşamba", "Perşembe", "Cuma", "Cumartesi", "Pazar")
_NAMES = {n.lower(): i for i, n in enumerate(WEEKDAYS_TR)}
_NAMES.update({"pazartesi": 0, "sali": 1, "carsamba": 2, "persembe": 3, "cumartesi": 5})

AHEAD_DAYS = 14
BACK_DAYS = 7


def weekday_index(name: str) -> int:
    key = (name or "").strip().replace("İ", "i").replace("I", "ı").lower()
    if key not in _NAMES:
        raise ValueError(f"Bilinmeyen gün adı: {name}")
    return _NAMES[key]


def next_weekday(name: str, today: date) -> date:
    """'cuma' -> the next Friday after today (a Friday asked on a Friday is next week's)."""
    ahead = (weekday_index(name) - today.weekday()) % 7 or 7
    return today + timedelta(days=ahead)


def calendar_week(today: date, offset: int = 0) -> tuple[date, date]:
    """Monday..Sunday of this week (offset 0), next week (1) or last week (-1)."""
    monday = today - timedelta(days=today.weekday()) + timedelta(weeks=offset)
    return monday, monday + timedelta(days=6)


def next_week_day(name: str, today: date) -> date:
    """'haftaya cuma' -> that day of next calendar week."""
    monday, _ = calendar_week(today, 1)
    return monday + timedelta(days=weekday_index(name))


def _label(d: date, today: date) -> str:
    offset = (d - today).days
    special = {0: "bugün", 1: "yarın", 2: "öbür gün", -1: "dün"}.get(offset)
    return f"{WEEKDAYS_TR[d.weekday()]} {d.isoformat()}" + (f" ({special})" if special else "")


def date_table_note(today: date) -> str:
    """Lookup table for the system prompt."""
    week_start, week_end = calendar_week(today)
    next_start, next_end = calendar_week(today, 1)
    last_start, last_end = calendar_week(today, -1)
    past = [today - timedelta(days=i) for i in range(BACK_DAYS, 0, -1)]
    ahead = [today + timedelta(days=i) for i in range(0, AHEAD_DAYS + 1)]
    names = ", ".join(
        f"{n.lower()} = {next_weekday(n, today).isoformat()} (haftaya {n.lower()} = {next_week_day(n, today).isoformat()})"
        for n in WEEKDAYS_TR
    )
    return (
        "Tarih tablosu (kodla hesaplandı; tarihleri buradan oku, kendin hesaplama):\n"
        f"Gün adı -> tarih: {names}. Yalnızca gün adı söylenirse bugünden sonraki ilk o gün alınır "
        "(bugün için \"bugün\" denir); \"haftaya\" / \"gelecek hafta\" + gün adı gelecek takvim haftasının o günüdür.\n"
        "Son günler: " + ", ".join(_label(d, today) for d in past) + "\n"
        "Önümüzdeki 14 gün: " + ", ".join(_label(d, today) for d in ahead) + "\n"
        f"Bu hafta (takvim haftası, Pazartesi-Pazar): {week_start.isoformat()} - {week_end.isoformat()} "
        "(araçlarda period=this_week; \"son 7 gün\" ayrıdır: period=week). "
        f"Gelecek hafta: {next_start.isoformat()} - {next_end.isoformat()}. "
        f"Geçen hafta: {last_start.isoformat()} - {last_end.isoformat()}."
    )


# ---------------------------------------------------------------- clock times in the user's words

_HHMM = re.compile(r"(?<![\d:.])(\d{1,2})[:.](\d{2})(?![\d:.])")
_SAAT = re.compile(r"\bsaat\s*(\d{1,2})(?:[:.](\d{2}))?(?!\d)")
_SUFFIX = re.compile(r"(?<![\d:.])(\d{1,2})\s*['’]?\s*(?:te|ta|de|da|ye|ya|e|a)\b")


def requested_clock_times(text: str) -> set[str]:
    """
    Clock times the user named: '14:00', '14.30', 'saat 3', "16'da". A bare
    hour 1-11 also counts as its afternoon reading (people say "3'te" for 15:00).
    Dates like 21.12.2026 are not times.
    """
    t = (text or "").replace("İ", "i").replace("I", "ı").lower()
    t = re.sub(r"\b\d{1,2}[./]\d{1,2}[./]\d{2,4}\b", " ", t)  # dd.mm.yyyy
    found: set[str] = set()
    for pattern in (_HHMM, _SAAT, _SUFFIX):
        for m in pattern.finditer(t):
            hour = int(m.group(1))
            minute = m.group(2) if m.lastindex and m.lastindex >= 2 and m.group(2) else "00"
            if hour > 23 or int(minute) > 59:
                continue
            found.add(f"{hour:02d}:{minute}")
            if 1 <= hour <= 11:
                found.add(f"{hour + 12:02d}:{minute}")
    return found
