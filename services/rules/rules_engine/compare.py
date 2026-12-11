"""Fixture expectations: `expected` is a subset of an /evaluate response."""
from __future__ import annotations

from typing import Any


def compare(expected: dict[str, Any], actual: dict[str, Any]) -> list[dict[str, Any]]:
    """Expected is a subset of the response. `result` keys compare directly; `outcomes` by rule key."""
    diffs = []
    for key, want in (expected.get("result") or {}).items():
        got = actual["result"].get(key)
        if got != want:
            diffs.append({"path": f"result.{key}", "expected": want, "actual": got})
    by_key = {o["key"]: o for o in actual["outcomes"]}
    for rule_key, want in (expected.get("outcomes") or {}).items():
        got = by_key.get(rule_key)
        if want is None:
            if got is not None:
                diffs.append({"path": f"outcomes.{rule_key}", "expected": None, "actual": got["outcome"]})
            continue
        if got is None:
            diffs.append({"path": f"outcomes.{rule_key}", "expected": want, "actual": None})
            continue
        for field, value in (want if isinstance(want, dict) else {"outcome": want}).items():
            if got.get(field) != value:
                diffs.append({"path": f"outcomes.{rule_key}.{field}", "expected": value, "actual": got.get(field)})
    by_rule = {o["rule_id"]: o for o in actual["outcomes"]}
    for rule_id, want in (expected.get("outcomes_by_rule") or {}).items():
        got = by_rule.get(rule_id)
        if got is None:
            diffs.append({"path": f"outcomes_by_rule.{rule_id}", "expected": want, "actual": None})
            continue
        for field, value in (want if isinstance(want, dict) else {"outcome": want}).items():
            if got.get(field) != value:
                diffs.append({"path": f"outcomes_by_rule.{rule_id}.{field}", "expected": value, "actual": got.get(field)})
    for rule_ref in expected.get("rule_versions_include", []):
        if rule_ref not in actual["rule_versions"]:
            diffs.append({"path": "rule_versions", "expected": rule_ref, "actual": actual["rule_versions"]})
    for rule_ref in expected.get("rule_versions_exclude", []):
        if rule_ref in actual["rule_versions"]:
            diffs.append({"path": "rule_versions", "expected_absent": rule_ref})
    return diffs
