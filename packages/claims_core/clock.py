"""Demo clock.

All business logic reads time through here so a replay of June 9, 2026 behaves the same on any day.
The clock is anchored to DEMO_AS_OF and can be moved by the legacy simulator's admin endpoint; the
shared value lives in the workbench database so every service agrees.
"""
from __future__ import annotations

from datetime import date, datetime, time, timedelta, timezone
from zoneinfo import ZoneInfo

from .config import get_settings

EASTERN = ZoneInfo("America/New_York")
_override: date | None = None


def set_as_of(value: date | None) -> None:
    global _override
    _override = value


def today() -> date:
    if _override is not None:
        return _override
    return _db_as_of() or get_settings().demo_as_of


def now() -> datetime:
    wall = datetime.now(EASTERN).timetz()
    return datetime.combine(today(), time(wall.hour, wall.minute, wall.second), tzinfo=EASTERN)


def utcnow() -> datetime:
    return now().astimezone(timezone.utc)


def days_between(a: date, b: date) -> int:
    return (b - a).days


def add_days(d: date, n: int) -> date:
    return d + timedelta(days=n)


_cache: tuple[float, date | None] = (0.0, None)


def _db_as_of() -> date | None:
    global _cache
    import time as _time

    if _time.monotonic() - _cache[0] < 2.0:
        return _cache[1]
    value: date | None = None
    try:
        from sqlalchemy import text

        from .db import engine

        with engine().connect() as conn:
            row = conn.execute(text("select as_of from demo_clock where id = 1")).first()
            value = row[0] if row else None
    except Exception:
        value = None
    _cache = (_time.monotonic(), value)
    return value
