"""Replay cases: reset the stack, drive steps, then check the resulting workflow state.

A case file is a YAML list:

    - id: fl_continuous_due_jun15
      claim: FL-10428
      requires: [card:workers_comp.first_payment]     # optional capabilities (see capabilities.py)
      steps:                                          # run in order after a reset
        - scenario: continuous
        - clock: "2026-06-12"
      expect:                                         # one entry per registered checker
        obligation: {branch: immediate_continuous, first_payment_due: "2026-06-15"}
        facts: {disability_start_date: "2026-06-01"}

Steps and checkers are registries. A later milestone adds its own with `@step("approve")` or
`@checker("card_view", requires="card_view")` from its suite module, without touching this file.
A checker whose capability is missing is reported as skipped for that case; the other checkers still run.
"""
from __future__ import annotations

import json
import time
import uuid
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Callable

import yaml

from .stack import Stack

StepFn = Callable[[Stack, Any], None]
CheckFn = Callable[[Stack, "Case", dict[str, Any], Any], list[str]]
STEPS: dict[str, StepFn] = {}
CHECKERS: dict[str, tuple[CheckFn, str | None]] = {}


def step(name: str) -> Callable[[StepFn], StepFn]:
    def register(fn: StepFn) -> StepFn:
        STEPS[name] = fn
        return fn
    return register


def checker(name: str, requires: str | None = None) -> Callable[[CheckFn], CheckFn]:
    def register(fn: CheckFn) -> CheckFn:
        CHECKERS[name] = (fn, requires)
        return fn
    return register


@dataclass
class Case:
    id: str
    claim: str
    steps: list[dict[str, Any]] = field(default_factory=list)
    expect: dict[str, Any] = field(default_factory=dict)
    requires: list[str] = field(default_factory=list)
    title: str = ""
    source: str = ""


def load_cases(path: Path) -> list[Case]:
    cases = [Case(**raw, source=path.name) for raw in yaml.safe_load(path.read_text())]
    ids = [c.id for c in cases]
    if len(ids) != len(set(ids)):
        raise ValueError(f"{path.name}: duplicate case ids")
    for case in cases:
        for s in case.steps:
            if len(s) != 1 or next(iter(s)) not in STEPS:
                raise ValueError(f"{path.name}:{case.id}: unknown step {s}; known {sorted(STEPS)}")
        unknown = set(case.expect) - set(CHECKERS)
        if unknown:
            raise ValueError(f"{path.name}:{case.id}: unknown checks {sorted(unknown)}; known {sorted(CHECKERS)}")
    return cases


@dataclass
class Outcome:
    state: dict[str, Any]
    failures: list[str]
    skipped_checks: dict[str, str]


def run(stack: Stack, case: Case, has: Callable[[str], bool]) -> Outcome:
    stack.reset()
    for s in case.steps:
        (name, arg), = s.items()
        STEPS[name](stack, arg)
    stack.settle()
    state = stack.claim_state(case.claim)
    failures: list[str] = []
    skipped: dict[str, str] = {}
    for name, expected in case.expect.items():
        fn, needs = CHECKERS[name]
        if needs and not has(needs):
            skipped[name] = f"stack lacks capability: {needs}"
            continue
        failures += [f"{name}: {f}" for f in fn(stack, case, state, expected)]
    return Outcome(state, failures, skipped)


def subset_diff(expected: Any, actual: Any, path: str = "") -> list[str]:
    """Expected is a subset of actual for mappings; lists and scalars compare exactly.

    `{includes: [...]}` matches a list that contains at least those items, in any order.
    """
    if isinstance(expected, dict) and set(expected) == {"includes"}:
        missing = [x for x in expected["includes"] if not isinstance(actual, list) or x not in actual]
        return [f"{path}: missing {json.dumps(missing)} from {json.dumps(actual, default=str)}"] if missing else []
    if isinstance(expected, dict):
        if not isinstance(actual, dict):
            return [f"{path or '.'}: expected mapping, got {json.dumps(actual, default=str)}"]
        diffs: list[str] = []
        for key, want in expected.items():
            diffs += subset_diff(want, actual.get(key), f"{path}.{key}" if path else key)
        return diffs
    if expected != actual:
        return [f"{path}: expected {json.dumps(expected, default=str)}, got {json.dumps(actual, default=str)}"]
    return []


# ---- steps ------------------------------------------------------------------------------------

@step("scenario")
def _scenario(stack: Stack, name: str) -> None:
    stack.scenario(name)


@step("clock")
def _clock(stack: Stack, as_of: str) -> None:
    stack.clock(str(as_of))


@step("fault")
def _fault(stack: Stack, spec: dict[str, Any]) -> None:
    stack.fault(spec["mode"], int(spec.get("count", 1)))


def _open_checkpoint(state: dict[str, Any], kind: str) -> dict[str, Any] | None:
    return next((cp for cp in state.get("checkpoints") or [] if cp["kind"] == kind and cp["status"] == "open"), None)


def approve(stack: Stack, claim_id: str, attempts: int = 5) -> dict[str, Any]:
    """As the owning adjuster: confirm the facts the run asks about, then approve the current draft.

    Uses the review API only (needs the review_api and identity capabilities). Returns the approval body,
    which carries the write-back operation_id.
    """
    owner = stack.owner_persona(claim_id)
    last: Any = None
    for _ in range(attempts):
        stack.settle()
        state = stack.claim_state(claim_id)
        fact_review = _open_checkpoint(state, "fact_review")
        if fact_review:
            for fact_id in fact_review["payload_ref"].get("fact_ids", []):
                confirmed = stack.as_persona("POST", f"/api/claims/{claim_id}/facts/{fact_id}/confirm", owner,
                                             json={"action_id": f"eval-{uuid.uuid4().hex}"})
                if confirmed.status_code not in (200, 409):
                    raise AssertionError(f"confirm {fact_id}: {confirmed.status_code} {confirmed.text}")
            continue
        review = state["review"]
        if not review or not _open_checkpoint(state, "note_approval"):
            last = {"run": state.get("run"), "checkpoints": state.get("checkpoints")}
            time.sleep(1)
            continue
        response = stack.as_persona("POST", f"/api/claims/{claim_id}/review/approve", owner, json={
            "action_id": f"eval-{uuid.uuid4().hex}", "review_id": review["review_id"],
            "draft_sha256": review["draft_sha256"], "claim_version": review["claim_version"]})
        if response.status_code == 200:
            return response.json()
        last = response.json()
        if response.status_code != 409:
            break
    raise AssertionError(f"could not approve {claim_id}: {last}")


@step("approve")
def _approve(stack: Stack, claim_id: str) -> None:
    approve(stack, claim_id)


# ---- checkers ---------------------------------------------------------------------------------

@checker("obligation")
def _obligation(stack: Stack, case: Case, state: dict[str, Any], expected: dict[str, Any]) -> list[str]:
    if state["obligation"] is None:
        return ["no current obligation"]
    return subset_diff(expected, state["obligation"])


@checker("facts")
def _facts(stack: Stack, case: Case, state: dict[str, Any], expected: dict[str, Any]) -> list[str]:
    """Gold facts: each named fact must be current with this value. `null` means it must be absent."""
    current = {f["name"]: f["value"] for f in state["facts"] if not f["name"].startswith("flag:")}
    diffs = []
    for name, want in expected.items():
        if want is None and name in current:
            diffs.append(f"{name}: expected absent, got {current[name]!r}")
        elif want is not None and current.get(name) != want:
            diffs.append(f"{name}: expected {want!r}, got {current.get(name)!r}")
    return diffs


@checker("flags")
def _flags(stack: Stack, case: Case, state: dict[str, Any], expected: list[str]) -> list[str]:
    """Exact set of flag names on the prepared review (embedded instructions, conflicting dates...)."""
    review = state["review"] or {}
    got = sorted({f["name"].removeprefix("flag:") for f in review.get("flags") or []})
    return [] if got == sorted(expected) else [f"expected {sorted(expected)}, got {got}"]


@checker("review")
def _review(stack: Stack, case: Case, state: dict[str, Any], expected: dict[str, Any]) -> list[str]:
    if state["review"] is None:
        return ["no prepared review"]
    return subset_diff(expected, state["review"])


@checker("draft_excludes")
def _draft_excludes(stack: Stack, case: Case, state: dict[str, Any], expected: list[str]) -> list[str]:
    draft = ((state["review"] or {}).get("draft") or "").lower()
    return [f"draft contains {needle!r}" for needle in expected if needle.lower() in draft]


@checker("offline_draft_contains", requires="offline_ai")
def _offline_draft(stack: Stack, case: Case, state: dict[str, Any], expected: list[str]) -> list[str]:
    """Exact wording only holds for the deterministic stub; a real model is graded on the other checks."""
    draft = (state["review"] or {}).get("draft") or ""
    return [f"draft lacks {needle!r}: {draft!r}" for needle in expected if needle not in draft]
