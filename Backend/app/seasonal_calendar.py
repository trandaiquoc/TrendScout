"""Calendar dates used for planning; dates do not imply market demand."""

from datetime import date, timedelta

SUPER_BOWL_DATES = {
    2026: {"date": date(2026, 2, 8), "status": "OFFICIAL", "source_url": "https://www.nfl.com/news/mercedes-benz-stadium-in-atlanta-to-host-super-bowl-lxii-in-2028"},
    2027: {"date": date(2027, 2, 14), "status": "OFFICIAL", "source_url": "https://operations.nfl.com/calendar-events/nfl-important-dates/"},
}


def _easter_sunday(year: int) -> date:
    """Gregorian computus."""
    a = year % 19
    b, c = divmod(year, 100)
    d, e = divmod(b, 4)
    f = (b + 8) // 25
    g = (b - f + 1) // 3
    h = (19 * a + b - d - g + 15) % 30
    i, k = divmod(c, 4)
    ell = (32 + 2 * e + 2 * i - h - k) % 7
    m = (a + 11 * h + 22 * ell) // 451
    month = (h + ell - 7 * m + 114) // 31
    day = (h + ell - 7 * m + 114) % 31 + 1
    return date(year, month, day)


def _nth_weekday(year: int, month: int, weekday: int, occurrence: int) -> date:
    first = date(year, month, 1)
    return first + timedelta(days=(weekday - first.weekday()) % 7 + 7 * (occurrence - 1))


def events_for_year(year: int) -> list[dict]:
    thanksgiving = _nth_weekday(year, 11, 3, 4)
    events = [
        {"id": "new-year", "name_key": "calendar.event.new-year", "date": date(year, 1, 1), "type": "DAY"},
        {"id": "valentines-day", "name_key": "calendar.event.valentines", "date": date(year, 2, 14), "type": "DAY"},
        {"id": "super-bowl", "name_key": "calendar.event.super-bowl", **SUPER_BOWL_DATES.get(year, {"date": None, "status": "UNANNOUNCED", "source_url": None}), "type": "DAY"},
        {"id": "easter", "name_key": "calendar.event.easter", "date": _easter_sunday(year), "type": "DAY"},
        {"id": "mothers-day", "name_key": "calendar.event.mothers-day", "date": _nth_weekday(year, 5, 6, 2), "type": "DAY"},
        {"id": "fathers-day", "name_key": "calendar.event.fathers-day", "date": _nth_weekday(year, 6, 6, 3), "type": "DAY"},
        {"id": "independence-day", "name_key": "calendar.event.independence", "date": date(year, 7, 4), "type": "DAY"},
        {"id": "back-to-school", "name_key": "calendar.event.back-to-school", "date": date(year, 8, 1), "end_date": date(year, 9, 15), "type": "WINDOW", "date_note_key": "calendar.school-window-note"},
        {"id": "halloween", "name_key": "calendar.event.halloween", "date": date(year, 10, 31), "type": "DAY"},
        {"id": "thanksgiving", "name_key": "calendar.event.thanksgiving", "date": thanksgiving, "type": "DAY"},
        {"id": "black-friday", "name_key": "calendar.event.black-friday", "date": thanksgiving + timedelta(days=1), "type": "DAY"},
        {"id": "cyber-monday", "name_key": "calendar.event.cyber-monday", "date": thanksgiving + timedelta(days=4), "type": "DAY"},
        {"id": "christmas", "name_key": "calendar.event.christmas", "date": date(year, 12, 25), "type": "DAY"},
    ]
    return sorted(events, key=lambda item: (item["date"] or date.max, item["id"]))
