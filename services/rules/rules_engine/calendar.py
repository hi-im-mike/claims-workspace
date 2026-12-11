"""Jurisdiction calendars. Calendar-day rules ignore this; business-day rules use it."""
from __future__ import annotations

from datetime import date, timedelta

HOLIDAYS: dict[str, set[date]] = {
    "US": {
        date(2026, 1, 1), date(2026, 1, 19), date(2026, 2, 16), date(2026, 5, 25), date(2026, 6, 19),
        date(2026, 7, 3), date(2026, 9, 7), date(2026, 10, 12), date(2026, 11, 11), date(2026, 11, 26),
        date(2026, 12, 25),
    },
    "FL": {date(2026, 11, 27)},
}


def holidays(state: str | None) -> set[date]:
    return HOLIDAYS["US"] | HOLIDAYS.get((state or "").upper(), set())


def is_business_day(d: date, state: str | None = None, extra: set[date] | None = None) -> bool:
    return d.weekday() < 5 and d not in holidays(state) and d not in (extra or set())


def add_business_days(start: date, n: int, state: str | None = None, extra: set[date] | None = None) -> date:
    d = start
    step = 1 if n >= 0 else -1
    remaining = abs(n)
    while remaining:
        d += timedelta(days=step)
        if is_business_day(d, state, extra):
            remaining -= 1
    return d


def next_business_day(d: date, state: str | None = None) -> date:
    while not is_business_day(d, state):
        d += timedelta(days=1)
    return d
