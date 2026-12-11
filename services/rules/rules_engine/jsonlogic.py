"""A small JSONLogic interpreter with custom operators.

Supported: var, missing, ==, !=, <, <=, >, >=, and, or, !, !!, if, in, +, -, plus
`rule_outcome` (chaining: ["<rule key>", "<expected outcome>"]) and date helpers
`date` (parse ISO), `days_between` ([a, b] -> b - a in days), `date_add` ([d, n]).
"""
from __future__ import annotations

from datetime import date, timedelta
from typing import Any, Callable

Outcomes = dict[str, Any]


class LogicError(ValueError):
    pass


def to_date(value: Any) -> date | None:
    if value is None or isinstance(value, date):
        return value
    try:
        return date.fromisoformat(str(value)[:10])
    except ValueError as exc:
        raise LogicError(f"not a date: {value!r}") from exc


def _var(data: dict, path: Any, default: Any = None) -> Any:
    if path in (None, ""):
        return data
    cur: Any = data
    for part in str(path).split("."):
        if isinstance(cur, dict) and part in cur:
            cur = cur[part]
        else:
            return default
    return cur


def _cmp(a: Any, b: Any) -> tuple[Any, Any]:
    if isinstance(a, date) or isinstance(b, date):
        return to_date(a), to_date(b)
    return a, b


def evaluate(logic: Any, data: dict, outcomes: Outcomes | None = None) -> Any:
    outcomes = outcomes or {}
    if isinstance(logic, list):
        return [evaluate(item, data, outcomes) for item in logic]
    if not isinstance(logic, dict) or len(logic) != 1:
        return logic
    op, raw_args = next(iter(logic.items()))
    args = raw_args if isinstance(raw_args, list) else [raw_args]

    if op == "and":
        result: Any = True
        for arg in args:
            result = evaluate(arg, data, outcomes)
            if not result:
                return result
        return result
    if op == "or":
        result = False
        for arg in args:
            result = evaluate(arg, data, outcomes)
            if result:
                return result
        return result
    if op == "if":
        for i in range(0, len(args) - 1, 2):
            if evaluate(args[i], data, outcomes):
                return evaluate(args[i + 1], data, outcomes)
        return evaluate(args[-1], data, outcomes) if len(args) % 2 else None

    values = [evaluate(arg, data, outcomes) for arg in args]
    if op == "var":
        return _var(data, values[0], values[1] if len(values) > 1 else None)
    if op == "missing":
        return [k for k in values if _var(data, k) in (None, "")]
    if op == "rule_outcome":
        if len(values) != 2:
            raise LogicError("rule_outcome takes [key, expected]")
        return outcomes.get(values[0]) == values[1]
    if op in BINARY:
        a, b = _cmp(values[0], values[1])
        if a is None or b is None:
            return False if op not in ("==", "!=") else BINARY[op](a, b)
        return BINARY[op](a, b)
    if op == "!":
        return not values[0]
    if op == "!!":
        return bool(values[0])
    if op == "in":
        return values[0] in (values[1] or [])
    if op == "+":
        return sum(values)
    if op == "-":
        return values[0] - values[1] if len(values) > 1 else -values[0]
    if op == "date":
        return to_date(values[0])
    if op == "days_between":
        a, b = to_date(values[0]), to_date(values[1])
        return None if a is None or b is None else (b - a).days
    if op == "date_add":
        d = to_date(values[0])
        return None if d is None else d + timedelta(days=int(values[1]))
    raise LogicError(f"unsupported operator {op!r}")


BINARY: dict[str, Callable[[Any, Any], bool]] = {
    "==": lambda a, b: a == b,
    "!=": lambda a, b: a != b,
    "<": lambda a, b: a < b,
    "<=": lambda a, b: a <= b,
    ">": lambda a, b: a > b,
    ">=": lambda a, b: a >= b,
}


def rule_refs(logic: Any) -> set[str]:
    """Every rule key referenced by rule_outcome inside a condition."""
    refs: set[str] = set()
    if isinstance(logic, list):
        for item in logic:
            refs |= rule_refs(item)
    elif isinstance(logic, dict):
        for op, args in logic.items():
            if op == "rule_outcome" and isinstance(args, list) and args:
                refs.add(str(args[0]))
            else:
                refs |= rule_refs(args)
    return refs
