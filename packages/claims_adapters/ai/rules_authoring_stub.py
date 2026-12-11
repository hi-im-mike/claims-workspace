"""Offline stand-in for the tier-large rules-authoring model (task `draft_rule_change`).

It handles two seeded kinds of request so the studio and its evals run with no credentials: an amended
day count ("from 14 to 10 days") and a county holiday calendar. Anything else comes back as
`needs_engineer`. Like the real model it computes fixture expectations itself; the gate's replay, not
the stub, decides whether they are right. Source text is treated as evidence: only dates and numbers
are read from it.
"""
from __future__ import annotations

import copy
import re
from datetime import date, datetime, timedelta
from typing import Any

ISO = re.compile(r"\b(20\d{2}-\d{2}-\d{2})\b")
MONTH_DATE = re.compile(r"\b(January|February|March|April|May|June|July|August|September|October|November|December)"
                        r"\s+(\d{1,2}),\s*(20\d{2})")
STATES = {"florida": "FL", "georgia": "GA", "texas": "TX", "louisiana": "LA", "alabama": "AL", "california": "CA"}


def _iso_dates(text: str) -> list[date]:
    found = [date.fromisoformat(d) for d in ISO.findall(text)]
    found += [datetime.strptime(f"{m} {d} {y}", "%B %d %Y").date() for m, d, y in MONTH_DATE.findall(text)]
    return found


def _effective(ctx: dict[str, Any], text: str, sources: str) -> date:
    explicit = ctx["request"].get("effective_from")
    if explicit:
        return date.fromisoformat(str(explicit))
    for blob in (text, sources):
        m = re.search(r"effective(?: on| from)?\s+(20\d{2}-\d{2}-\d{2}|[A-Z][a-z]+ \d{1,2}, 20\d{2})", blob, re.I)
        if m:
            return _iso_dates(m.group(1))[0]
    return date.fromisoformat(str(ctx["pack"]["compact"]["effective_from"]))


def _version_key(v: str) -> tuple:
    return tuple(int(p) if p.isdigit() else 0 for p in re.split(r"[.\-]", v))


def _next_pack_version(ctx: dict[str, Any], eff: date) -> str:
    published = ctx.get("published_versions") or [ctx["pack"]["pack_version"]]
    top = max(published, key=_version_key)
    year, month, n = eff.year, eff.month, 0
    while True:
        candidate = f"{year}.{month:02d}.{n}"
        if candidate not in published and _version_key(candidate) > _version_key(top):
            return candidate
        if _version_key(f"{year}.{month:02d}.999") <= _version_key(top):
            year, month = _version_key(top)[:2]
        n += 1


def _bump(version: str) -> str:
    m = re.fullmatch(r"v(\d+)", version)
    return f"v{int(m.group(1)) + 1}" if m else f"{version}.1"


def _state(text: str) -> str | None:
    for name, code in STATES.items():
        if name in text.lower():
            return code
    m = re.search(r"\b(FL|GA|TX|LA|AL|CA)\b", text)
    return m.group(1) if m else None


def _add_business_days(start: date, n: int, closed: set[date]) -> date:
    d, left = start, n
    while left:
        d += timedelta(days=1)
        if d.weekday() < 5 and d not in closed:
            left -= 1
    return d


def _citation(sources: list[dict[str, Any]]) -> dict[str, Any] | None:
    return {"label": sources[0]["title"], "url": sources[0]["url"]} if sources else None


def _fixture(rule: dict[str, Any], product_line: str, name: str, as_of: date, base_var: str, base: date,
             label: str, due: date, extra_facts: dict[str, Any] | None = None) -> dict[str, Any]:
    scope = rule.get("scope") or {}
    request = {"product_line": product_line, "workflow": rule.get("workflow", "*"), "as_of": as_of.isoformat(),
               "jurisdiction": {"state": scope.get("state") or "ZZ", "county": scope.get("county") or "Other County",
                                "city": scope.get("city") or "Other City"},
               "facts": {base_var: base.isoformat(), **(extra_facts or {})}}
    ref = f"{rule['id']}@{rule['version']}"
    if rule.get("primary"):
        expected = {"result": {"rule_id": rule["id"], "rule_version": rule["version"], label: due.isoformat()},
                    "rule_versions_include": [ref]}
    else:
        expected = {"outcomes_by_rule": {rule["id"]: {"outcome": "scheduled"}}, "rule_versions_include": [ref]}
    return {"name": name, "request": request, "expected": expected}


def _days_after(rule: dict[str, Any]) -> dict[str, Any] | None:
    calc = (rule.get("then") or {}).get("calc") or {}
    return calc.get("args") if calc.get("name") == "days_after" else None


def _slug(text: str) -> str:
    return re.sub(r"[^a-z0-9]+", "_", text.lower()).strip("_")


def _amended_day_count(ctx, pack, text, sources, eff) -> dict[str, Any] | None:
    m = re.search(r"from (\d+) to (\d+)(?: calendar| business)? days", text, re.I)
    if not m:
        return None
    old, new = int(m.group(1)), int(m.group(2))
    state = _state(text)
    candidates = [r for r in pack["rules"] if (_days_after(r) or {}).get("days") == old
                  and (r.get("scope") or {}).get("state") == state and not (r.get("scope") or {}).get("county")]
    if len(candidates) != 1:
        return None
    rule = candidates[0]
    args = _days_after(rule)
    previous = rule["version"]
    rule["version"] = _bump(previous)
    args["days"] = new
    if citation := _citation(sources):
        rule["citation"] = citation
    base_var = args["base"]["var"]
    due = (_add_business_days(eff, new, set()) if args.get("business_days") else eff + timedelta(days=new))
    fixture = _fixture(rule, pack["product_line"], f"{_slug(rule['id'])}_{new}_day_window_from_{eff:%Y_%m_%d}",
                       eff, base_var, eff, args.get("label", "due"), due)
    return {"title": f"{rule['id']}: {old} -> {new} days from {eff.isoformat()}",
            "changelog": [f"{rule['id']} {previous} -> {rule['version']}: {args.get('label', 'due')} moves from {old} to"
                          f" {new} {'business' if args.get('business_days') else 'calendar'} days after {base_var},"
                          f" effective {eff.isoformat()}."],
            "touched": rule, "fixtures": {f"{pack['product_line']}_{_slug(rule['id'])}_{eff:%Y_%m}.json": [fixture]}}


def _county_holidays(ctx, pack, text, sources, eff) -> dict[str, Any] | None:
    m = re.search(r"([A-Z][A-Za-z.\-]+(?: [A-Z][A-Za-z.\-]+)?) County", text)
    if not m or "holiday" not in text.lower():
        return None
    county, state = m.group(1), _state(text)
    closed = sorted({d for d in _iso_dates(text + " " + " ".join(s["text"] for s in sources)) if d != eff})
    parents = [r for r in pack["rules"] if (_days_after(r) or {}).get("business_days")
               and not (r.get("scope") or {}).get("county") and (r.get("scope") or {}).get("state") in (None, state)]
    if not state or not closed or not parents:
        return None
    parent = max(parents, key=lambda r: 1 if (r.get("scope") or {}).get("state") else 0)
    rule = {"id": f"{parent['id']}-{state}-{_slug(county).upper().replace('_', '-')}", "key": parent["key"],
            "version": "v1", "title": f"{county} County closures extend: {parent.get('title', parent['key'])}",
            "workflow": parent.get("workflow", "*"), "scope": {"state": state, "county": county}, "mode": "extend",
            "primary": bool(parent.get("primary")), "citation": _citation(sources), "then": copy.deepcopy(parent["then"])}
    if rule["citation"] is None:
        rule.pop("citation")
    # Inherited labels would merge ahead of the parent's and change the result of every existing fixture here.
    rule["then"]["labels"] = []
    args = rule["then"]["calc"]["args"]
    args["holidays"] = [d.isoformat() for d in closed]
    pack["rules"].insert(0, rule)
    base_var = args["base"]["var"]
    days = int(args["days"])
    on_holiday = closed[0] - timedelta(days=1)
    control = closed[0] - timedelta(days=7)
    fixtures = [
        _fixture(rule, pack["product_line"], f"{_slug(rule['id'])}_skips_county_closures", max(eff, on_holiday),
                 base_var, on_holiday, args.get("label", "due"), _add_business_days(on_holiday, days, set(closed))),
        _fixture(rule, pack["product_line"], f"{_slug(rule['id'])}_ordinary_week", max(eff, control), base_var,
                 control, args.get("label", "due"), _add_business_days(control, days, set(closed))),
    ]
    return {"title": f"{county} County, {state} local holiday calendar for {parent['key']}",
            "changelog": [f"New county rule {rule['id']} (extends {parent['id']}): {args.get('label', 'due')} skips"
                          f" {', '.join(args['holidays'])} in {county} County, {state}."],
            "touched": rule, "fixtures": {f"{pack['product_line']}_{_slug(state + '_' + county)}_holidays.json": fixtures}}


def draft_rule_change(ctx: dict[str, Any]) -> dict[str, Any]:
    text = ctx["request"].get("text", "")
    sources = ctx.get("sources") or []
    source_text = " ".join(s["text"] for s in sources)
    gaps = list(ctx.get("coverage_gaps") or [])
    pack = copy.deepcopy(ctx["pack"]["compact"])
    eff = _effective(ctx, text, source_text)
    change = _amended_day_count(ctx, pack, text, sources, eff) or _county_holidays(ctx, pack, text, sources, eff)
    if change is None:
        return {"status": "needs_engineer", "title": f"Needs a rules engineer: {text[:80]}", "changelog": [],
                "pack": None, "fixtures": {}, "acknowledged_overrides": [], "citations": [],
                "gaps": gaps + ["The offline assistant drafts amended day counts and county holiday calendars only;"
                                " this request needs a rules engineer."],
                "explanation": "No supported change pattern matched the request."}
    pack["pack_version"] = _next_pack_version(ctx, eff)
    pack["effective_from"] = eff.isoformat()
    pack.pop("effective_to", None)
    touched = change["touched"]
    citations = [{"rule_id": touched["id"], **touched["citation"]}] if touched.get("citation") else []
    if not citations:
        gaps.append(f"{touched['id']} has no citation; attach the statute or bulletin before review.")
    for item in (ctx.get("previous_gate") or {}).get("findings", []):
        if item["severity"] == "error":
            gaps.append(f"Gate error the assistant could not resolve: {item['message']}")
    return {"status": "drafted", "title": change["title"], "changelog": change["changelog"], "pack": pack,
            "fixtures": change["fixtures"], "acknowledged_overrides": [], "citations": citations, "gaps": gaps,
            "explanation": "Drafted from the request and the cited sources; fixture expectations computed independently"
                           " of the engine."}
