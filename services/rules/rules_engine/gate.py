"""Deterministic publish gate for a candidate rule pack. No AI and no network.

Checks, in order: change-set paths, schema lint, layering conflicts, chain cycles and dead branches,
mapper coverage, fixture replay, branch coverage, and an impact diff against the pack in effect today.
Errors block publish. Warnings are shown to reviewers. Every result is reproducible from the inputs.
"""
from __future__ import annotations

import inspect
import json
import re
from datetime import date
from pathlib import Path
from typing import TYPE_CHECKING, Any, Iterable

import yaml
from pydantic import BaseModel, Field, ValidationError

from . import calculators
from .compare import compare
from .engine import PackError, evaluate, select, validate_pack
from .jsonlogic import LogicError
from .model import Branch, Citation, EvaluateRequest, Pack, Rule, Scope

if TYPE_CHECKING:
    from .store import Store

GATE_VERSION = "1"
FIXTURES_DIR = Path(__file__).resolve().parent.parent / "contract" / "fixtures"
PACK_PATH = re.compile(r"^product-lines/(?P<pl>[a-z0-9_]+)/rules/[a-z0-9_.-]+\.ya?ml$")
MAPPER_PATH = re.compile(r"^product-lines/(?P<pl>[a-z0-9_]+)/workflows/(?P<wf>[a-z0-9_]+)/mapper\.ya?ml$")
FIXTURE_PATH = re.compile(r"^services/rules/contract/fixtures/(?P<name>[a-z0-9_.-]+\.json)$")
OPERATORS = {"var", "missing", "==", "!=", "<", "<=", ">", ">=", "and", "or", "!", "!!", "if", "in", "+", "-",
             "rule_outcome", "date", "days_between", "date_add"}
CONTEXT_VARS = {"as_of", "jurisdiction"}
MAPPER_KEYS = {"from", "field", "name", "type", "const", "first_of", "any_of", "max_date", "min_date", "fn", "args",
               "default", "required"}
COMPARED = ("outcome", "rule_id", "rule_version", "needs", "blockers", "labels")
OTHER = "~other"
# A malformed draft can make a calculator raise; the gate reports it instead of crashing.
EVAL_ERRORS = (LogicError, TypeError, ValueError, KeyError)


class Fixture(BaseModel):
    name: str
    request: EvaluateRequest
    expected: dict[str, Any] = {}
    expect_error: str | None = None


class ChangeInput(BaseModel):
    product_line: str
    files: dict[str, str]
    acknowledged_overrides: list[str] = Field(default_factory=list)


class _Report:
    def __init__(self) -> None:
        self.findings: list[dict[str, Any]] = []

    def add(self, check: str, severity: str, message: str, **detail: Any) -> None:
        self.findings.append({"check": check, "severity": severity, "message": message, **detail})

    def errors(self, check: str | None = None) -> list[dict[str, Any]]:
        return [f for f in self.findings if f["severity"] == "error" and (check is None or f["check"] == check)]


def load_repo_fixtures(root: Path = FIXTURES_DIR) -> dict[str, list[dict[str, Any]]]:
    return {p.name: json.loads(p.read_text()) for p in sorted(root.glob("*.json"))}


def _fields(model: type[BaseModel]) -> set[str]:
    return {f.alias or name for name, f in model.model_fields.items()}


def _lint_keys(raw: dict[str, Any], report: _Report) -> None:
    def unknown(obj: Any, model: type[BaseModel], where: str) -> None:
        if isinstance(obj, dict):
            extra = set(obj) - _fields(model)
            if extra:
                report.add("schema", "error", f"{where}: unknown keys {sorted(extra)}")

    unknown(raw, Pack, "pack")
    for i, rule in enumerate(raw.get("rules") or []):
        where = f"rules[{i}] {rule.get('id', '?') if isinstance(rule, dict) else '?'}"
        unknown(rule, Rule, where)
        if not isinstance(rule, dict):
            continue
        unknown(rule.get("scope"), Scope, f"{where}.scope")
        unknown(rule.get("citation"), Citation, f"{where}.citation")
        for branch in ("then", "else"):
            unknown(rule.get(branch), Branch, f"{where}.{branch}")


def _walk_logic(logic: Any, where: str, report: _Report) -> None:
    if isinstance(logic, list):
        for item in logic:
            _walk_logic(item, where, report)
    elif isinstance(logic, dict) and len(logic) == 1:
        op, args = next(iter(logic.items()))
        if op not in OPERATORS:
            report.add("schema", "error", f"{where}: unsupported operator {op!r}")
        _walk_logic(args, where, report)


def _lint_rule(rule: Rule, report: _Report) -> None:
    _walk_logic(rule.when, f"rule {rule.id} when", report)
    for label, branch in (("then", rule.then), ("else", rule.else_)):
        if not branch.calc:
            if branch.outcome_from:
                report.add("schema", "error", f"rule {rule.id} {label}: outcome_from without calc")
            continue
        fn = calculators.REGISTRY.get(branch.calc.get("name"))
        if fn is None:
            continue
        params = inspect.signature(fn).parameters
        args = branch.calc.get("args") or {}
        extra = set(args) - set(params)
        if extra:
            report.add("schema", "error", f"rule {rule.id} {label}: calculator {fn.__name__} has no args {sorted(extra)}")
        required = {n for n, p in params.items() if p.default is inspect.Parameter.empty and n != "as_of"}
        missing = required - set(args)
        if missing:
            report.add("schema", "error", f"rule {rule.id} {label}: calculator {fn.__name__} needs args {sorted(missing)}")
        for value in args.values():
            _walk_logic(value, f"rule {rule.id} {label}.calc", report)


def _rule_body(rule: Rule) -> str:
    return json.dumps(rule.model_dump(mode="json", by_alias=True), sort_keys=True)


def _id(ref: str) -> str:
    return ref.rsplit("@", 1)[0]


def _jurisdictions(pack: Pack) -> list[dict[str, str | None]]:
    out: dict[tuple, dict[str, str | None]] = {(OTHER, OTHER, OTHER): {"state": OTHER, "county": OTHER, "city": OTHER}}
    for rule in pack.rules:
        s = rule.scope
        state, county, city = s.state or OTHER, s.county or OTHER, s.city or OTHER
        for j in ((state, OTHER, OTHER), (state, county, OTHER), (state, county, city)):
            out.setdefault(tuple(x.lower() for x in j), {"state": j[0], "county": j[1], "city": j[2]})
    return list(out.values())


def _workflows(pack: Pack) -> list[str]:
    concrete = sorted({r.workflow for r in pack.rules if r.workflow != "*"})
    return concrete or ["*"]


def _layering(pack: Pack) -> tuple[set[tuple[str, str]], list[dict[str, Any]]]:
    """Shadow pairs (overridden id, by id) and primary conflicts across every jurisdiction the pack names."""
    shadows: set[tuple[str, str]] = set()
    conflicts: list[dict[str, Any]] = []
    for workflow in _workflows(pack):
        for j in _jurisdictions(pack):
            request = EvaluateRequest(product_line=pack.product_line, jurisdiction=j, workflow=workflow,
                                      facts={}, as_of=pack.effective_from)
            applicable, excluded = select(pack, request)
            shadows |= {(_id(e["rule"]), _id(e["by"])) for e in excluded}
            primary_keys = sorted({r.key for r in applicable if r.primary})
            if len(primary_keys) > 1:
                conflicts.append({"workflow": workflow, "jurisdiction": j, "keys": primary_keys})
    return shadows, conflicts


def _check_layering(candidate: Pack, base: Pack | None, acknowledged: set[str], report: _Report) -> None:
    seen: dict[tuple, str] = {}
    for rule in candidate.rules:
        s = rule.scope
        slot = (rule.key, rule.workflow, (s.state or "").lower(), (s.county or "").lower(), (s.city or "").lower())
        if slot in seen:
            report.add("layering", "error", f"rules {seen[slot]} and {rule.id} share key {rule.key!r} at the same scope;"
                       " the engine would pick one arbitrarily", rule=rule.id)
        seen[slot] = rule.id
        if rule.mode == "extend" and rule.scope.specificity > 0 and not any(
                r.key == rule.key and r.scope.specificity < rule.scope.specificity for r in candidate.rules):
            report.add("layering", "warning", f"rule {rule.id} extends but no less specific rule exists for {rule.key!r}",
                       rule=rule.id)
    shadows, conflicts = _layering(candidate)
    base_shadows = _layering(base)[0] if base else set()
    for parent, child in sorted(shadows - base_shadows):
        if parent in acknowledged or child in acknowledged:
            report.add("layering", "warning", f"{child} now overrides {parent} (acknowledged in the change set)",
                       rule=child, overrides=parent)
        else:
            report.add("layering", "error", f"{child} newly overrides {parent}; if intended, list it in"
                       " acknowledged_overrides, otherwise use mode: extend", rule=child, overrides=parent)
    for c in conflicts:
        report.add("layering", "error", f"more than one primary key applies in {c['jurisdiction']} ({c['workflow']}):"
                   f" {c['keys']}", jurisdiction=c["jurisdiction"])


def _literal_when(rule: Rule) -> bool | None:
    return rule.when if isinstance(rule.when, bool) else None


def _outcome_refs(logic: Any) -> Iterable[tuple[str, str]]:
    if isinstance(logic, list):
        for item in logic:
            yield from _outcome_refs(item)
    elif isinstance(logic, dict):
        for op, args in logic.items():
            if op == "rule_outcome" and isinstance(args, list) and len(args) == 2:
                yield str(args[0]), str(args[1])
            else:
                yield from _outcome_refs(args)


def _branches(rule: Rule) -> list[tuple[str, Branch]]:
    literal = _literal_when(rule)
    if literal is True:
        return [("then", rule.then)]
    if literal is False:
        return [("else", rule.else_)]
    return [("then", rule.then), ("else", rule.else_)]


def _check_chains(candidate: Pack, report: _Report) -> None:
    possible: dict[str, set[str] | None] = {}
    for rule in candidate.rules:
        outs = possible.setdefault(rule.key, set())
        if (rule.inputs or {}).get("required") and outs is not None:
            outs.add("insufficient_inputs")
        for _, branch in _branches(rule):
            if outs is None:
                break
            if branch.outcome_from and branch.calc:
                found = calculators.possible_outcomes(branch.calc.get("name", ""), branch.outcome_from,
                                                      branch.calc.get("args") or {})
                if found is None:
                    possible[rule.key] = outs = None
                    break
                outs |= found
            elif branch.outcome is not None:
                outs.add(branch.outcome)
    for rule in candidate.rules:
        literal = _literal_when(rule)
        if literal is not None and ("else_" if literal else "then") in rule.model_fields_set:
            report.add("chain", "warning", f"rule {rule.id}: `when` is always {literal}, so its"
                       f" {'else' if literal else 'then'} branch can never run", rule=rule.id)
        for key, expected in _outcome_refs(rule.when):
            outs = possible.get(key)
            if outs is not None and expected not in outs:
                report.add("chain", "error", f"rule {rule.id} waits for {key} = {expected!r}, which no rule for"
                           f" {key!r} can produce (possible: {sorted(outs)}); that branch is dead", rule=rule.id)


def _vars(logic: Any) -> set[str]:
    found: set[str] = set()
    if isinstance(logic, list):
        for item in logic:
            found |= _vars(item)
    elif isinstance(logic, dict):
        for op, args in logic.items():
            if op == "var":
                path = args[0] if isinstance(args, list) else args
                if isinstance(path, str) and path:
                    found.add(path.split(".")[0])
            else:
                found |= _vars(args)
    return found


def _rule_vars(rule: Rule) -> set[str]:
    names = _vars(rule.when) | set((rule.inputs or {}).get("required", []))
    for _, branch in (("then", rule.then), ("else", rule.else_)):
        if branch.calc:
            names |= _vars(branch.calc.get("args") or {})
    return names - CONTEXT_VARS


def _check_mapper_exprs(expr: Any, where: str, report: _Report) -> None:
    if not isinstance(expr, dict):
        report.add("mapper", "error", f"{where}: expression must be a mapping")
        return
    extra = set(expr) - MAPPER_KEYS
    if extra:
        report.add("mapper", "error", f"{where}: keys outside the closed expression set {sorted(extra)}")
    if "from" in expr and expr["from"] not in ("legacy", "fact", "document_type"):
        report.add("mapper", "error", f"{where}: unknown source {expr['from']!r}")
    if "fn" in expr:
        report.add("mapper", "warning", f"{where}: uses the Python escape hatch {expr['fn']!r}; needs engineer review",
                   label="needs_engineer_review")
    for key in ("first_of", "any_of", "max_date", "min_date"):
        for i, sub in enumerate(expr.get(key, []) or []):
            _check_mapper_exprs(sub, f"{where}.{key}[{i}]", report)


def _check_mappers(change: ChangeInput, candidate: Pack, touched: set[str], packs_dir: Path | None,
                   report: _Report) -> dict[str, str]:
    mappers: dict[str, tuple[str, str]] = {}
    if packs_dir:
        for path in sorted((packs_dir / candidate.product_line / "workflows").glob("*/mapper.yaml")):
            mappers[path.parent.name] = ("repository", path.read_text())
    for path, text in change.files.items():
        if m := MAPPER_PATH.match(path):
            mappers[m["wf"]] = ("change set", text)
    checked: dict[str, str] = {}
    for workflow, (origin, text) in sorted(mappers.items()):
        where = f"mapper {workflow} ({origin})"
        try:
            data = yaml.safe_load(text)
        except yaml.YAMLError as exc:
            report.add("mapper", "error", f"{where}: invalid YAML: {exc}")
            continue
        if not isinstance(data, dict) or not {"id", "version", "rule_pack", "inputs"} <= set(data):
            report.add("mapper", "error", f"{where}: needs id, version, rule_pack and inputs")
            continue
        if data["rule_pack"] != candidate.product_line:
            report.add("mapper", "error", f"{where}: rule_pack {data['rule_pack']!r} is not {candidate.product_line!r}")
        for name, expr in (data.get("inputs") or {}).items():
            _check_mapper_exprs(expr, f"{where} inputs.{name}", report)
        produced = set(data.get("inputs") or {})
        for rule in candidate.rules:
            if rule.workflow not in ("*", workflow):
                continue
            missing = _rule_vars(rule) - produced
            if missing:
                severity = "error" if rule.id in touched or origin == "change set" else "warning"
                report.add("mapper", severity, f"{where} does not produce {sorted(missing)} used by rule {rule.id}",
                           rule=rule.id)
        checked[workflow] = origin
    return checked


def _route(candidate: Pack, published: list[Pack], on: date) -> Pack | None:
    world = [p for p in published if p.pack_version != candidate.pack_version] + [candidate]
    effective = [p for p in world if p.effective(on)]
    return sorted(effective, key=lambda p: (p.effective_from, p.pack_version))[-1] if effective else None


def _first_outcomes(response: dict[str, Any]) -> dict[str, Any]:
    first: dict[str, Any] = {}
    for o in response["outcomes"]:
        first.setdefault(o["key"], o["outcome"])
    return first


def _deadlines(result: dict[str, Any]) -> dict[str, Any]:
    return {k: v for k, v in result.items() if k in COMPARED or k.endswith(("_due", "_deadline"))}


def _other_lines(items: Any, product_line: str) -> list[str]:
    if not isinstance(items, list):
        return []
    return sorted(json.dumps(fx, sort_keys=True) for fx in items
                  if isinstance(fx, dict) and fx.get("request", {}).get("product_line") != product_line)


def run_gate(change: ChangeInput, store: "Store", *, repo_fixtures: dict[str, list[dict[str, Any]]] | None = None,
             impact_days: int = 30) -> dict[str, Any]:
    report = _Report()
    pl = change.product_line
    pack_files = []
    for path in change.files:
        if (m := PACK_PATH.match(path)) or (m := MAPPER_PATH.match(path)):
            if m["pl"] != pl:
                report.add("paths", "error", f"{path} belongs to product line {m['pl']!r}, not {pl!r}")
            if PACK_PATH.match(path):
                pack_files.append(path)
        elif not FIXTURE_PATH.match(path):
            report.add("paths", "error", f"{path} is outside what a rules change set may touch"
                       " (rule packs, mappers and rules contract fixtures)")
    result: dict[str, Any] = {"gate_version": GATE_VERSION, "product_line": pl}
    if len(pack_files) != 1:
        report.add("paths", "error", f"a change set carries exactly one rule pack file; found {len(pack_files)}")
        return _finish(result, report)

    pack_path = pack_files[0]
    try:
        raw = yaml.safe_load(change.files[pack_path])
    except yaml.YAMLError as exc:
        report.add("schema", "error", f"{pack_path}: invalid YAML: {exc}")
        return _finish(result, report)
    if not isinstance(raw, dict):
        report.add("schema", "error", f"{pack_path}: a pack is a mapping")
        return _finish(result, report)
    _lint_keys(raw, report)
    try:
        candidate = Pack.model_validate(raw)
    except ValidationError as exc:
        report.add("schema", "error", f"{pack_path}: {exc.error_count()} schema errors: {exc.errors()[0]['msg']}"
                   f" at {'.'.join(str(x) for x in exc.errors()[0]['loc'])}")
        return _finish(result, report)
    try:
        validate_pack(candidate)
    except PackError as exc:
        check = "chain" if "cycle" in str(exc) or "unknown rule keys" in str(exc) else "schema"
        report.add(check, "error", str(exc))
    for rule in candidate.rules:
        _lint_rule(rule, report)
    if candidate.product_line != pl:
        report.add("schema", "error", f"pack product_line {candidate.product_line!r} is not {pl!r}")
    if candidate.effective_to and candidate.effective_to < candidate.effective_from:
        report.add("schema", "error", "effective_to is before effective_from")

    published = store.published_packs(pl)
    existing = store.get(pl, candidate.pack_version)
    if existing:
        same = existing["sha256"] == candidate.sha256
        report.add("schema", "error", f"pack_version {candidate.pack_version} is already published"
                   + (" with identical content; nothing to publish" if same else " with different content; bump the version"))
    base = store.current(pl)
    base_rules = {r.id: r for r in base.rules} if base else {}
    known_versions = {r.ref: _rule_body(r) for p in published for r in p.rules}
    touched = {r.id for r in candidate.rules if r.id not in base_rules or _rule_body(r) != _rule_body(base_rules[r.id])}
    removed = sorted(set(base_rules) - {r.id for r in candidate.rules})
    for rule in candidate.rules:
        if rule.ref in known_versions and known_versions[rule.ref] != _rule_body(rule):
            report.add("schema", "error", f"rule {rule.ref} changed but kept its version; published rule versions are"
                       " immutable, so bump `version`", rule=rule.id)
        if rule.ref not in known_versions and rule.scope.specificity > 0 and rule.citation is None:
            report.add("schema", "error", f"rule {rule.id} is jurisdiction-specific and needs a citation", rule=rule.id)
    result.update({
        "candidate": {"pack_version": candidate.pack_version, "sha256": candidate.sha256,
                      "effective_from": candidate.effective_from.isoformat(),
                      "effective_to": candidate.effective_to.isoformat() if candidate.effective_to else None},
        "base": {"pack_version": base.pack_version, "sha256": base.sha256} if base else None,
        "touched_rules": sorted(touched), "removed_rules": removed,
    })
    if report.errors("chain") or any("unknown calculator" in f["message"] for f in report.errors("schema")):
        return _finish(result, report)

    _check_layering(candidate, base, set(change.acknowledged_overrides), report)
    _check_chains(candidate, report)
    result["mappers"] = _check_mappers(change, candidate, touched, store.packs_dir, report)

    corpus = dict(repo_fixtures if repo_fixtures is not None else load_repo_fixtures())
    for path, text in change.files.items():
        if m := FIXTURE_PATH.match(path):
            try:
                overlay = json.loads(text)
            except json.JSONDecodeError as exc:
                report.add("replay", "error", f"{path}: invalid JSON: {exc}")
                continue
            if _other_lines(corpus.get(m["name"], []), pl) != _other_lines(overlay, pl):
                report.add("paths", "error", f"{path} changes fixtures of another product line")
            corpus[m["name"]] = overlay
    fixtures: list[tuple[str, Fixture]] = []
    for name, items in sorted(corpus.items()):
        for item in items if isinstance(items, list) else []:
            try:
                fx = Fixture.model_validate(item)
            except ValidationError as exc:
                report.add("replay", "error", f"{name}: invalid fixture {item.get('name', '?')}: {exc.errors()[0]['msg']}")
                continue
            if fx.request.product_line == pl:
                fixtures.append((name, fx))

    replay = []
    for name, fx in fixtures:
        pack = _route(candidate, published, fx.request.as_of)
        if pack is None:
            replay.append({"file": name, "name": fx.name, "passed": False, "diffs": [{"error": "no_active_pack"}]})
            report.add("replay", "error", f"fixture {fx.name}: no pack in effect on {fx.request.as_of}")
            continue
        try:
            diffs = compare(fx.expected, evaluate(pack, fx.request))
        except EVAL_ERRORS as exc:
            diffs = [{"error": f"{type(exc).__name__}: {exc}"}]
        replay.append({"file": name, "name": fx.name, "pack_version": pack.pack_version, "passed": not diffs,
                       "diffs": diffs})
        if diffs:
            report.add("replay", "error", f"fixture {fx.name} ({name}) fails on {pack.pack_version}", fixture=fx.name,
                       diffs=diffs)
    result["replay"] = {"fixtures": len(replay), "passed": sum(r["passed"] for r in replay), "results": replay}

    result["coverage"] = _coverage(candidate, [fx for _, fx in fixtures], touched, report)
    result["impact"] = _impact(candidate, store, [fx.request for _, fx in fixtures], impact_days)
    return _finish(result, report)


def _coverage(candidate: Pack, fixtures: list[Fixture], touched: set[str], report: _Report) -> dict[str, Any]:
    hit: dict[str, set[str]] = {r.ref: set() for r in candidate.rules}
    edges: dict[tuple[str, str, str], bool] = {
        (r.ref, k, v): False for r in candidate.rules for k, v in _outcome_refs(r.when)}
    for fx in fixtures:
        try:
            response = evaluate(candidate, fx.request.model_copy(update={"product_line": candidate.product_line}))
        except EVAL_ERRORS:
            continue
        first = _first_outcomes(response)
        for entry in response["trace"]:
            if entry.get("status") == "insufficient_inputs":
                hit[entry["rule"]].add("insufficient_inputs")
            elif entry.get("status") == "evaluated":
                hit[entry["rule"]].add("then" if entry.get("condition") else "else")
                for (ref, key, value) in edges:
                    if ref == entry["rule"] and first.get(key) == value:
                        edges[(ref, key, value)] = True
    rules: dict[str, Any] = {}
    for rule in candidate.rules:
        required = [label for label, _ in _branches(rule)]
        missing = [b for b in required if b not in hit[rule.ref]]
        rules[rule.ref] = {"required": required, "hit": sorted(hit[rule.ref]), "missing": missing}
        for branch in missing:
            severity = "error" if rule.id in touched else "warning"
            report.add("coverage", severity, f"no fixture exercises the {branch} branch of {rule.ref}", rule=rule.id,
                       branch=branch)
    for (ref, key, value), covered in edges.items():
        if not covered:
            severity = "error" if _id(ref) in touched else "warning"
            report.add("coverage", severity, f"chain {ref} <- {key} = {value!r} has no fixture", rule=_id(ref),
                       chain={"key": key, "outcome": value})
    total = sum(len(r["required"]) for r in rules.values())
    covered_count = sum(len(r["required"]) - len(r["missing"]) for r in rules.values())
    return {"branches": total, "covered": covered_count, "rules": rules,
            "chains": [{"rule": ref, "key": k, "outcome": v, "covered": c} for (ref, k, v), c in edges.items()]}


def _impact(candidate: Pack, store: "Store", fixture_requests: list[EvaluateRequest], days: int) -> dict[str, Any]:
    samples = [("log", r) for r in store.recent_evaluations(candidate.product_line, days)]
    samples += [("fixture", r) for r in fixture_requests]
    changes: list[dict[str, Any]] = []
    by_field: dict[str, int] = {}
    compared = 0
    for source, request in samples:
        before_pack = store.active(candidate.product_line, request.as_of)
        if before_pack is None:
            continue
        try:
            before = evaluate(before_pack, request)
            after = evaluate(candidate, request)
        except EVAL_ERRORS:
            continue
        compared += 1
        b, a = _deadlines(before["result"]), _deadlines(after["result"])
        diffs = {k: {"before": b.get(k), "after": a.get(k)} for k in sorted(set(b) | set(a)) if b.get(k) != a.get(k)}
        if diffs:
            for k in diffs:
                by_field[k] = by_field.get(k, 0) + 1
            changes.append({"source": source, "sample": before["inputs_sha256"][:12], "as_of": request.as_of.isoformat(),
                            "jurisdiction": {k: v for k, v in request.jurisdiction.model_dump().items() if k != "city"},
                            "before_pack": before_pack.pack_version, "changes": diffs})
    return {"window_days": days, "samples": compared, "from_log": sum(1 for s, _ in samples if s == "log"),
            "changed": len(changes), "by_field": by_field, "changes": changes[:200]}


def _finish(result: dict[str, Any], report: _Report) -> dict[str, Any]:
    checks = ("paths", "schema", "layering", "chain", "mapper", "replay", "coverage")
    result["checks"] = {c: {"passed": not report.errors(c),
                            "errors": len(report.errors(c)),
                            "warnings": sum(1 for f in report.findings if f["check"] == c and f["severity"] == "warning")}
                        for c in checks}
    result["findings"] = report.findings
    result["passed"] = not report.errors()
    return result


def summary_for_agent(report: dict[str, Any]) -> dict[str, Any]:
    """What the authoring agent may see: findings and fixture results, but only counts from logged evaluations."""
    impact = report.get("impact") or {}
    return {**{k: v for k, v in report.items() if k != "impact"},
            "impact": {**{k: v for k, v in impact.items() if k != "changes"},
                       "fixture_changes": [c for c in impact.get("changes", []) if c["source"] == "fixture"]}}
