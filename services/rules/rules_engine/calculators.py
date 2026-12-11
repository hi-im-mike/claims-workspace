"""Registered calculators: pure functions referenced by name from rule packs.

A calculator returns a dict. Reserved keys: `branch`, `needs`, `labels`, `blockers`; everything
else is a value surfaced on the outcome.
"""
from __future__ import annotations

from datetime import date, timedelta
from typing import Any, Callable

from . import calendar
from .jsonlogic import to_date

REGISTRY: dict[str, Callable[..., dict[str, Any]]] = {}


def calculator(fn: Callable[..., dict[str, Any]]) -> Callable[..., dict[str, Any]]:
    REGISTRY[fn.__name__] = fn
    return fn


def _iso(d: date | None) -> str | None:
    return d.isoformat() if d else None


@calculator
def fl_first_payment_due(*, notice_date: Any, injury_date: Any = None, disability_start_date: Any,
                         disability_continuous: Any = True, disability_verified_through: Any, as_of: Any) -> dict[str, Any]:
    """Fla. Stat. § 440.20(2)(a).

    Immediate and continuous disability of 8+ calendar days: due no later than the 14th day after the
    employer receives notice. Delayed or nonconsecutive: due on the 6th day after the first 8 calendar
    days of disability. Fewer than 8 verified days: no date yet; ask for the evidence that would verify them.
    """
    notice, injury, start = to_date(notice_date), to_date(injury_date), to_date(disability_start_date)
    verified = to_date(disability_verified_through)
    today = to_date(as_of)
    if verified and today and verified > today:
        verified = today
    if not start:
        return {"branch": "insufficient_evidence", "first_payment_due": None, "needs": ["disability_start_date"]}
    if not verified or verified < start:
        return {"branch": "insufficient_evidence", "first_payment_due": None,
                "needs": [f"disability_through_{_iso(start + timedelta(days=7))}"]}

    immediate = (start == injury) if injury else (notice is not None and start <= notice)
    continuous = bool(disability_continuous)
    eighth_day = start + timedelta(days=7)
    days_verified = (verified - start).days + 1

    if immediate and continuous:
        if days_verified < 8:
            return {"branch": "immediate_pending", "first_payment_due": None, "days_verified": days_verified,
                    "needs": [f"disability_through_{_iso(eighth_day)}"]}
        if not notice:
            return {"branch": "immediate_continuous", "first_payment_due": None, "needs": ["notice_date"]}
        return {"branch": "immediate_continuous", "first_payment_due": _iso(notice + timedelta(days=14)),
                "days_verified": days_verified}

    if days_verified < 8:
        return {"branch": "delayed", "first_payment_due": None, "days_verified": days_verified,
                "needs": [f"disability_through_{_iso(eighth_day)}"], "labels": ["compliance_to_confirm"]}
    return {"branch": "delayed", "first_payment_due": _iso(eighth_day + timedelta(days=6)),
            "days_verified": days_verified, "labels": ["compliance_to_confirm"]}


@calculator
def waiting_week_payable(*, disability_start_date: Any, disability_verified_through: Any, as_of: Any) -> dict[str, Any]:
    """Fla. Stat. § 440.12(1): the first 7 days are payable only once disability exceeds 21 days."""
    start, verified, today = to_date(disability_start_date), to_date(disability_verified_through), to_date(as_of)
    if not start:
        return {"branch": "insufficient_evidence", "waiting_week_payable": None, "needs": ["disability_start_date"]}
    if verified and today and verified > today:
        verified = today
    days = (verified - start).days + 1 if verified else 0
    review_on = start + timedelta(days=21)
    if days > 21:
        return {"branch": "payable", "waiting_week_payable": True, "task": "waiting_week_payment_review",
                "review_on": _iso(review_on)}
    return {"branch": "not_yet", "waiting_week_payable": False, "review_on": _iso(review_on), "days_verified": days}


@calculator
def days_after(*, base: Any, days: int, business_days: bool = False, state: str | None = None, label: str = "due",
               holidays: list[Any] | None = None) -> dict[str, Any]:
    """`holidays` adds local closures (for example a county calendar) on top of the state calendar."""
    start = to_date(base)
    if not start:
        return {"branch": "insufficient_evidence", label: None, "needs": ["base_date"]}
    extra = {to_date(h) for h in holidays or []}
    due = (calendar.add_business_days(start, int(days), state, extra) if business_days
           else start + timedelta(days=int(days)))
    return {"branch": "scheduled", label: _iso(due)}


@calculator
def threshold(*, value: Any, limit: Any, above: str = "above", below: str = "within") -> dict[str, Any]:
    if value is None:
        return {"branch": "insufficient_evidence", "needs": ["value"]}
    return {"branch": above if float(value) > float(limit) else below}


# Every value each calculator can return under a result key, so the gate can find chained conditions
# that wait for an outcome no rule can produce. `threshold` takes its outcome names from its args.
OUTCOMES: dict[str, dict[str, set[str]]] = {
    "fl_first_payment_due": {"branch": {"insufficient_evidence", "immediate_pending", "immediate_continuous", "delayed"}},
    "waiting_week_payable": {"branch": {"insufficient_evidence", "payable", "not_yet"}},
    "days_after": {"branch": {"insufficient_evidence", "scheduled"}},
    "threshold": {"branch": {"insufficient_evidence"}},
}


def possible_outcomes(name: str, result_key: str, args: dict[str, Any]) -> set[str] | None:
    """None means the gate can't know (an unregistered key), so it doesn't flag dead branches on it."""
    known = OUTCOMES.get(name, {}).get(result_key)
    if known is None:
        return None
    if name == "threshold" and result_key == "branch":
        return known | {str(args.get("above", "above")), str(args.get("below", "within"))}
    return set(known)
