"""Selection, jurisdiction layering, chaining and evaluation."""
from __future__ import annotations

import hashlib
import inspect
import json
from datetime import datetime, timezone
from graphlib import CycleError, TopologicalSorter
from typing import Any

from jsonschema import Draft202012Validator
from jsonschema.exceptions import SchemaError

from . import calculators
from .jsonlogic import LogicError, evaluate as logic, rule_refs
from .model import Branch, EvaluateRequest, Pack, Rule


class PackError(ValueError):
    pass


def dependencies(rule: Rule) -> set[str]:
    return set(rule.depends_on) | rule_refs(rule.when)


def validate_pack(pack: Pack) -> None:
    """Reject unknown rule references, unknown calculators, bad input schemas and cycles."""
    keys = {r.key for r in pack.rules}
    ids = [r.ref for r in pack.rules]
    if len(ids) != len(set(ids)):
        raise PackError("duplicate rule id@version in pack")
    graph: dict[str, set[str]] = {k: set() for k in keys}
    for rule in pack.rules:
        unknown = dependencies(rule) - keys
        if unknown:
            raise PackError(f"rule {rule.id} references unknown rule keys: {sorted(unknown)}")
        graph[rule.key] |= dependencies(rule)
        for branch in (rule.then, rule.else_):
            if branch.calc and branch.calc.get("name") not in calculators.REGISTRY:
                raise PackError(f"rule {rule.id} uses unknown calculator {branch.calc.get('name')!r}")
        if rule.inputs:
            try:
                Draft202012Validator.check_schema(rule.inputs)
            except SchemaError as exc:
                raise PackError(f"rule {rule.id} has an invalid inputs schema: {exc.message}") from exc
    try:
        tuple(TopologicalSorter(graph).static_order())
    except CycleError as exc:
        raise PackError(f"rule dependency cycle: {' -> '.join(exc.args[1])}") from exc


def select(pack: Pack, request: EvaluateRequest) -> tuple[list[Rule], list[dict[str, Any]]]:
    """Apply workflow + scope filters, then layering. Returns (applicable rules, trace of excluded)."""
    excluded: list[dict[str, Any]] = []
    by_key: dict[str, list[Rule]] = {}
    for rule in pack.rules:
        if rule.workflow not in ("*", request.workflow):
            continue
        if not rule.scope.matches(request.jurisdiction):
            continue
        by_key.setdefault(rule.key, []).append(rule)

    applicable: list[Rule] = []
    for key, rules in by_key.items():
        rules.sort(key=lambda r: r.scope.specificity, reverse=True)
        chosen = [rules[0]]
        for candidate in rules[1:]:
            if chosen[-1].mode == "extend":
                chosen.append(candidate)
            else:
                excluded.append({"rule": candidate.ref, "key": key, "scope": candidate.scope.level,
                                 "status": "overridden", "by": chosen[-1].ref})
        applicable.extend(chosen)
    return applicable, excluded


def _context(request: EvaluateRequest) -> dict[str, Any]:
    return {**request.facts, "as_of": request.as_of.isoformat(), "jurisdiction": request.jurisdiction.model_dump()}


def _run_branch(branch: Branch, rule: Rule, data: dict[str, Any], outcomes: dict[str, Any], as_of: str) -> dict[str, Any]:
    result: dict[str, Any] = {"values": dict(branch.values), "needs": list(branch.needs),
                              "blockers": list(branch.blockers), "labels": list(branch.labels)}
    outcome = branch.outcome
    if branch.calc:
        fn = calculators.REGISTRY[branch.calc["name"]]
        args = {k: logic(v, data, outcomes) for k, v in (branch.calc.get("args") or {}).items()}
        if "as_of" in inspect.signature(fn).parameters and "as_of" not in args:
            args["as_of"] = as_of
        calc = fn(**args)
        result["calc"] = {"name": branch.calc["name"], "args": args, "result": calc}
        for reserved in ("needs", "labels", "blockers"):
            result[reserved] += [x for x in calc.get(reserved, []) if x not in result[reserved]]
        result["values"].update({k: v for k, v in calc.items() if k not in ("needs", "labels", "blockers")})
        if branch.outcome_from:
            outcome = calc.get(branch.outcome_from)
    result["outcome"] = outcome
    return result


def evaluate(pack: Pack, request: EvaluateRequest) -> dict[str, Any]:
    as_of = request.as_of.isoformat()
    applicable, trace = select(pack, request)
    selected_keys = {r.key for r in applicable}
    graph = {r.key: dependencies(r) & selected_keys for r in applicable}
    order = list(TopologicalSorter(graph).static_order())
    by_key: dict[str, list[Rule]] = {}
    for rule in applicable:
        by_key.setdefault(rule.key, []).append(rule)

    outcomes: dict[str, Any] = {}
    results: list[dict[str, Any]] = []
    for key in order:
        for rule in by_key.get(key, []):
            entry: dict[str, Any] = {"rule": rule.ref, "key": key, "scope": rule.scope.level, "mode": rule.mode}
            unresolved = [d for d in dependencies(rule) if d not in selected_keys]
            missing = _missing_inputs(rule, request.facts)
            if missing:
                branch_result = {"outcome": "insufficient_inputs", "values": {}, "needs": missing, "blockers": [], "labels": []}
                entry["status"] = "insufficient_inputs"
            else:
                data = _context(request)
                try:
                    condition = bool(logic(rule.when, data, outcomes))
                except LogicError as exc:
                    condition = False
                    entry["error"] = str(exc)
                entry["condition"] = condition
                if unresolved:
                    entry["unresolved_dependencies"] = unresolved
                branch_result = _run_branch(rule.then if condition else rule.else_, rule, data, outcomes, as_of)
                entry["status"] = "evaluated"
            entry.update({k: branch_result.get(k) for k in ("outcome", "values", "needs", "blockers", "labels")})
            if "calc" in branch_result:
                entry["calc"] = branch_result["calc"]
            trace.append(entry)
            if key not in outcomes:
                outcomes[key] = branch_result["outcome"]
            results.append({
                "rule_id": rule.id, "rule_version": rule.version, "key": key, "title": rule.title,
                "scope": rule.scope.level, "primary": rule.primary, "outcome": branch_result["outcome"],
                "values": branch_result["values"], "needs": branch_result["needs"],
                "blockers": branch_result["blockers"], "labels": branch_result["labels"],
                "citation": rule.citation.model_dump() if rule.citation else None,
            })

    summary: dict[str, Any] = {"needs": [], "blockers": [], "labels": []}
    primary = next((r for r in results if r["primary"]), results[0] if results else None)
    if primary:
        summary.update({"rule_id": primary["rule_id"], "rule_version": primary["rule_version"],
                        "outcome": primary["outcome"], **primary["values"]})
    for r in results:
        for k in ("needs", "blockers", "labels"):
            summary[k] += [x for x in r[k] if x not in summary[k]]

    return {
        "product_line": request.product_line,
        "workflow": request.workflow,
        "jurisdiction": request.jurisdiction.model_dump(),
        "as_of": as_of,
        "pack": {"product_line": pack.product_line, "pack_version": pack.pack_version, "sha256": pack.sha256},
        "result": summary,
        "outcomes": results,
        "trace": trace,
        "rule_versions": [r.ref for r in applicable],
        "inputs_sha256": inputs_sha256(request),
        "evaluated_at": datetime.now(timezone.utc).isoformat(),
    }


def _missing_inputs(rule: Rule, facts: dict[str, Any]) -> list[str]:
    required = (rule.inputs or {}).get("required", [])
    return [name for name in required if facts.get(name) in (None, "")]


def inputs_sha256(request: EvaluateRequest) -> str:
    canonical = json.dumps(request.model_dump(mode="json"), sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(canonical.encode()).hexdigest()
