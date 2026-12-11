"""Deterministic fact-to-rule-input mappers, one per card.

A mapper is declarative YAML using a closed expression set, so it can be linted, diffed and drafted
with AI help, but it runs as plain code. Expressions:

    {from: legacy, field: <claim field>}           live claim record (system of record)
    {from: fact, name: <fact name>}                current fact (proposed, verified or adjuster-edited)
    {from: document_type, type: <doc type>}        true if the claim has a document of that type
    {const: <value>}
    {first_of: [expr, ...]}                        first non-null
    {any_of: [expr, ...]}                          true if any is truthy
    {max_date: [expr, ...]} / {min_date: [...]}
    {fn: <registered name>, args: {...}}           reviewed Python escape hatch (FUNCTIONS registry)

Each input may set `default` and `required`. The result carries the inputs, `missing`, per-input
provenance, legacy-vs-document conflicts, and `provisional` (true when any input rests on a fact no
human has confirmed yet).
"""
from __future__ import annotations

from datetime import date
from pathlib import Path
from typing import Any, Callable

import yaml
from pydantic import BaseModel, Field

from .config import get_settings
from .models import Claim, Document

FUNCTIONS: dict[str, Callable[..., Any]] = {}
CONFIRMED = ("verified", "edited")


class MapperError(ValueError):
    pass


class Conflict(BaseModel):
    legacy: str
    fact: str


class Mapper(BaseModel):
    id: str
    version: int
    rule_pack: str
    inputs: dict[str, dict[str, Any]]
    conflicts: list[Conflict] = Field(default_factory=list)


def mapper_path(product_line: str, workflow: str) -> Path:
    return Path(get_settings().product_lines_dir) / product_line / "workflows" / workflow / "mapper.yaml"


def load(product_line: str, workflow: str) -> Mapper | None:
    path = mapper_path(product_line, workflow)
    if not path.exists():
        return None
    mapper = Mapper.model_validate(yaml.safe_load(path.read_text()))
    lint(mapper)
    return mapper


KNOWN = {"from", "field", "name", "type", "const", "first_of", "any_of", "max_date", "min_date", "fn", "args",
         "default", "required"}


def lint(mapper: Mapper) -> None:
    def check(expr: Any, where: str) -> None:
        if not isinstance(expr, dict):
            raise MapperError(f"{where}: expression must be a mapping")
        unknown = set(expr) - KNOWN
        if unknown:
            raise MapperError(f"{where}: unknown keys {sorted(unknown)}")
        if "from" in expr and expr["from"] not in ("legacy", "fact", "document_type"):
            raise MapperError(f"{where}: unknown source {expr['from']!r}")
        if "fn" in expr and expr["fn"] not in FUNCTIONS:
            raise MapperError(f"{where}: unregistered function {expr['fn']!r}")
        for key in ("first_of", "any_of", "max_date", "min_date"):
            for i, sub in enumerate(expr.get(key, [])):
                check(sub, f"{where}.{key}[{i}]")

    for name, expr in mapper.inputs.items():
        check(expr, f"inputs.{name}")


class _Ctx:
    def __init__(self, claim: Claim, documents: list[Document], facts: list[dict[str, Any]]):
        self.claim = claim
        self.doc_types = {d.doc_type for d in documents}
        self.facts = {f["name"]: f for f in facts if not f["name"].startswith("flag:")}


def _legacy(claim: Claim, field: str) -> Any:
    value = getattr(claim, field, None)
    if value is None and field in ("state", "county", "city"):
        value = getattr(claim.jurisdiction, field)
    return value.isoformat() if isinstance(value, date) else value


def _eval(expr: dict[str, Any], ctx: _Ctx, used: list[dict[str, Any]]) -> Any:
    if "const" in expr:
        return expr["const"]
    source = expr.get("from")
    if source == "legacy":
        value = _legacy(ctx.claim, expr["field"])
        if value is not None:
            used.append({"source": "legacy", "field": expr["field"]})
        return value
    if source == "fact":
        fact = ctx.facts.get(expr["name"])
        if fact is None:
            return None
        used.append({"source": "fact", "name": expr["name"], "fact_id": fact.get("fact_id"),
                     "status": fact.get("status", "proposed"), "fact_source": fact.get("source", "model")})
        return fact["value"]
    if source == "document_type":
        present = expr["type"] in ctx.doc_types
        if present:
            used.append({"source": "document_type", "type": expr["type"]})
        return present
    if "first_of" in expr:
        for sub in expr["first_of"]:
            trial: list[dict[str, Any]] = []
            value = _eval(sub, ctx, trial)
            if value not in (None, ""):
                used.extend(trial)
                return value
        return None
    if "any_of" in expr:
        for sub in expr["any_of"]:
            trial = []
            if _eval(sub, ctx, trial):
                used.extend(trial)
                return True
        return False
    for key, pick in (("max_date", max), ("min_date", min)):
        if key in expr:
            values = [v for v in (_eval(sub, ctx, used) for sub in expr[key]) if v]
            return pick(values, key=lambda v: date.fromisoformat(str(v)[:10])) if values else None
    if "fn" in expr:
        return FUNCTIONS[expr["fn"]](ctx=ctx, **(expr.get("args") or {}))
    raise MapperError(f"cannot evaluate {expr}")


def apply(mapper: Mapper, claim: Claim, documents: list[Document], facts: list[dict[str, Any]]) -> dict[str, Any]:
    ctx = _Ctx(claim, documents, facts)
    inputs: dict[str, Any] = {}
    provenance: dict[str, list[dict[str, Any]]] = {}
    missing: list[str] = []
    for name, expr in mapper.inputs.items():
        used: list[dict[str, Any]] = []
        value = _eval(expr, ctx, used)
        if value is None and "default" in expr:
            value = expr["default"]
            used.append({"source": "default"})
        if value is None and expr.get("required"):
            missing.append(name)
        inputs[name] = value
        provenance[name] = used
    conflicts = []
    for c in mapper.conflicts:
        legacy_value, fact = _legacy(claim, c.legacy), ctx.facts.get(c.fact)
        if legacy_value is not None and fact and fact["value"] != legacy_value and fact.get("source") != "adjuster":
            conflicts.append({"name": "flag:conflicting_dates", "field": c.fact, "legacy": legacy_value,
                              "document": fact["value"], "document_id": fact.get("document_id"),
                              "page": fact.get("page"), "quote": fact.get("quote")})
    provisional = any(u["source"] == "fact" and u["status"] not in CONFIRMED and u["fact_source"] != "adjuster"
                      for used in provenance.values() for u in used)
    return {"mapper": f"{mapper.id}@{mapper.version}", "inputs": inputs, "missing": missing,
            "provenance": provenance, "conflicts": conflicts, "provisional": provisional}


def fallback(claim: Claim, documents: list[Document], facts: list[dict[str, Any]]) -> dict[str, Any]:
    """Cards without a mapper yet: legacy dates plus every current fact by name. Always provisional."""
    inputs: dict[str, Any] = {"notice_date": _legacy(claim, "notice_date"), "loss_date": _legacy(claim, "loss_date")}
    for fact in facts:
        if not fact["name"].startswith("flag:"):
            inputs.setdefault(fact["name"], fact["value"])
    return {"mapper": "fallback@0", "inputs": inputs, "missing": [], "provenance": {}, "conflicts": [],
            "provisional": any(f.get("status") not in CONFIRMED for f in facts if not f["name"].startswith("flag:"))}
