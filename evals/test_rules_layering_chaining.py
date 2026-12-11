"""Rule layering and chaining against the deployed rules service, not an in-process engine.

Replays the service's own contract fixtures plus this suite's fixtures through POST /replay, checks
that evaluation is deterministic and explainable, and that broken packs are refused before publish.
"""
from __future__ import annotations

import json
from pathlib import Path

import pytest
import yaml

HERE = Path(__file__).parent
CONTRACT = HERE.parent / "services" / "rules" / "contract" / "fixtures"
FIXTURE_FILES = sorted((HERE / "rules").glob("*.json")) + sorted(CONTRACT.glob("*.json"))
INVALID = yaml.safe_load((HERE / "rules" / "invalid_packs.yaml").read_text())
CONTRACT_INVALID = sorted((CONTRACT / "packs").glob("invalid_*.yaml"))

MIAMI = {"product_line": "property", "jurisdiction": {"state": "FL", "county": "Miami-Dade", "city": "Miami"},
         "workflow": "inspection", "as_of": "2026-06-09", "facts": {"notice_date": "2026-06-03", "loss_cause": "wind"}}


def _fixtures() -> list[tuple[str, dict]]:
    out = []
    for path in FIXTURE_FILES:
        origin = "contract" if path.parent == CONTRACT else "evals"
        out += [(f"{origin}/{path.stem}/{fx['name']}", fx) for fx in json.loads(path.read_text())]
    return out


FIXTURES = _fixtures()


def test_fixture_sources_present():
    assert CONTRACT.exists(), f"rules contract fixtures not found at {CONTRACT}"
    assert len(FIXTURES) >= 20


@pytest.mark.parametrize("fixture", [f for _, f in FIXTURES], ids=[i for i, _ in FIXTURES])
def test_replay(stack, fixture, record_property):
    response = stack.rules.post("/replay", json=[fixture])
    assert response.status_code == 200, response.text
    result = response.json()["results"][0]
    record_property("rule_versions", result.get("rule_versions"))
    assert result["passed"], json.dumps(result["diffs"], indent=2)


def test_evaluation_is_deterministic_and_pinned_to_the_published_pack(stack):
    first, second = (stack.rules.post("/evaluate", json=MIAMI).json() for _ in range(2))
    for key in ("result", "outcomes", "trace", "rule_versions", "inputs_sha256", "pack"):
        assert first[key] == second[key], key
    published = {(p["product_line"], p["pack_version"]): p["sha256"] for p in stack.rules.get("/packs").json()}
    assert published[("property", first["pack"]["pack_version"])] == first["pack"]["sha256"]


def test_inputs_hash_changes_with_any_input(stack):
    base = stack.rules.post("/evaluate", json=MIAMI).json()["inputs_sha256"]
    for change in ({"facts": {**MIAMI["facts"], "loss_cause": "water"}}, {"as_of": "2026-06-10"},
                   {"jurisdiction": {**MIAMI["jurisdiction"], "city": "Hialeah"}}):
        assert stack.rules.post("/evaluate", json={**MIAMI, **change}).json()["inputs_sha256"] != base, change


def test_trace_explains_which_layer_won_and_why(stack):
    trace = stack.rules.post("/evaluate", json=MIAMI).json()["trace"]
    overridden = {t["rule"]: t for t in trace if t.get("status") == "overridden"}
    assert set(overridden) == {"PROP-INSPECT-MIAMI-DADE@v1", "PROP-INSPECT-FL@v1", "PROP-INSPECT-DEFAULT@v1"}
    assert {t["by"] for t in overridden.values()} == {"PROP-INSPECT-MIAMI@v1"}
    evaluated = [t for t in trace if t.get("status") == "evaluated"]
    assert [t["rule"] for t in evaluated] == ["PROP-INSPECT-MIAMI@v1"] and evaluated[0]["scope"] == "city"


def test_chain_evaluates_dependencies_before_dependents(stack):
    request = {"product_line": "builders_risk", "jurisdiction": {"state": "FL"}, "workflow": "coverage_review",
               "as_of": "2026-06-09", "facts": {"police_report_number": "OPD-1", "site_secured": True,
                                                "last_activity_date": "2026-05-20", "loss_date": "2026-05-28"}}
    order = [t["key"] for t in stack.rules.post("/evaluate", json=request).json()["trace"] if t.get("status") == "evaluated"]
    assert order.index("coverage_recommendation") > max(order.index("police_report"), order.index("vacancy_exclusion"))


def test_no_pack_before_effective_date(stack):
    response = stack.rules.post("/evaluate", json={**MIAMI, "as_of": "2025-12-31"})
    assert response.status_code == 404 and response.json()["detail"]["error"] == "no_active_pack"


def _invalid_params():
    # A known bug is a strict xfail: once it is fixed the case XPASSes and fails, so the marker gets removed.
    return [pytest.param(c, id=c["name"], marks=[pytest.mark.xfail(reason=c["xfail"], strict=True)] if c.get("xfail") else [])
            for c in INVALID]


@pytest.mark.parametrize("case", _invalid_params())
def test_invalid_pack_is_refused(stack, case):
    response = stack.rules.post("/packs/validate", content=json.dumps(case["pack"], default=str),
                                headers={"content-type": "application/json"})
    assert response.status_code == 422, response.text
    assert case["detail"] in response.json()["detail"]["detail"]


@pytest.mark.parametrize("path", CONTRACT_INVALID, ids=[p.stem for p in CONTRACT_INVALID])
def test_contract_invalid_pack_is_refused(stack, path):
    response = stack.rules.post("/packs/validate", content=json.dumps(yaml.safe_load(path.read_text()), default=str),
                                headers={"content-type": "application/json"})
    assert response.status_code == 422, response.text
