from __future__ import annotations

from datetime import UTC, date, datetime, timedelta, tzinfo
from itertools import accumulate, pairwise

from origenerator.gallery.moments import moment_of

BREAK_BETWEEN_SECTIONS = timedelta(hours=2)

_WEEKDAYS = ("Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun")
_MONTHS = ("Jan", "Feb", "Mar", "Apr", "May", "Jun",
           "Jul", "Aug", "Sep", "Oct", "Nov", "Dec")


def section_headings(rows, *, zone: tzinfo | None = None,
                     today: date | None = None) -> list[str | None]:
    stamps = [row.get("created_at") for row in rows]
    if not all(stamps):
        return [None] * len(rows)
    if today is None:
        today = datetime.now(UTC).astimezone(zone).date()
    made = [moment_of(stamp) for stamp in stamps]
    placed = list(accumulate(reversed(made), max))[::-1]
    starts = [index for index in range(len(placed))
              if index == 0 or placed[index - 1] - placed[index] >= BREAK_BETWEEN_SECTIONS]
    headings: list[str | None] = [None] * len(placed)
    for start, end in pairwise([*starts, len(placed)]):
        headings[start] = _heading(oldest=placed[end - 1].astimezone(zone),
                                   newest=placed[start].astimezone(zone), today=today)
    return headings


def new_work_opens_a_section(rows, *, now: datetime | None = None) -> bool:
    stamps = [row.get("created_at") for row in rows]
    if not stamps or not all(stamps):
        return False
    newest = max(moment_of(stamp) for stamp in stamps)
    return (now or datetime.now(UTC)) - newest >= BREAK_BETWEEN_SECTIONS


def _heading(*, oldest: datetime, newest: datetime, today: date) -> str:
    begun = f"{_day(oldest, today)}, {_clock(oldest)}"
    if newest.date() != oldest.date():
        return f"{begun} \u2013 {_day(newest, today)}, {_clock(newest)}"
    if _clock(newest) == _clock(oldest):
        return begun
    return f"{begun} \u2013 {_clock(newest)}"


def _day(moment: datetime, today: date) -> str:
    day = f"{_WEEKDAYS[moment.weekday()]} {_MONTHS[moment.month - 1]} {moment.day}"
    return day if moment.year == today.year else f"{day} {moment.year}"


_HALF_A_DAY = 12


def _clock(moment: datetime) -> str:
    return f"{moment.hour % _HALF_A_DAY or _HALF_A_DAY}:{moment.minute:02d} {'AM' if moment.hour < _HALF_A_DAY else 'PM'}"
