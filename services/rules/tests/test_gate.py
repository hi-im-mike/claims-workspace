"""The publish gate passes a good draft and catches each kind of deliberately broken one."""
import json
from datetime import date

import pytest
import yaml

from rules_engine.gate import ChangeInput, run_gate, summary_for_agent
from rules_engine.model import EvaluateRequest
from rules_engine.store import Store, deidentify

from .conftest import FIXTURES
from .drafts import PACKS, authored, fl_fixture, property_change, rule


@pytest.fixture()
def store():
    s = Store(PACKS)
    s.bootstrap()
    return s


def gate(store, change, **kw):
    return run_gate(ChangeInput(**change, **kw), store)


def errors(report, check=None):
    return [f for f in report["findings"] if f["severity"] == "error" and check in (None, f["check"])]


def test_good_draft_passes_every_check(store):
    report = gate(store, property_change())
    assert report["passed"], errors(report)
    assert report["touched_rules"] == ["PROP-INSPECT-FL"]
    assert report["base"]["pack_version"] == "2026.06.1"
    assert all(c["passed"] for c in report["checks"].values())
    fixtures = {r["name"]: r["pack_version"] for r in report["replay"]["results"]}
    assert fixtures["property_fl_orange_10_day_window"] == "2026.07.0"
    assert fixtures["property_other_florida_county_uses_state_rule"] == "2026.06.1"


def test_impact_diff_reports_changed_deadlines_from_the_log(store):
    request = EvaluateRequest(product_line="property", workflow="inspection", as_of=date(2026, 6, 9),
                              jurisdiction={"state": "FL", "county": "Orange", "city": "Orlando"},
                              facts={"notice_date": "2026-06-03", "loss_cause": "wind", "claimant_name": "X"})
    store.record_evaluation(request, store.active("property", date(2026, 6, 9)), "h")
    report = gate(store, property_change())
    impact = report["impact"]
    logged = [c for c in impact["changes"] if c["source"] == "log"]
    assert impact["from_log"] == 1 and len(logged) == 1
    assert logged[0]["changes"]["inspection_due"] == {"before": "2026-06-17", "after": "2026-06-13"}
    assert "city" not in logged[0]["jurisdiction"]
    agent_view = summary_for_agent(report)
    assert agent_view["impact"]["changed"] == impact["changed"]
    assert all(c["source"] == "fixture" for c in agent_view["impact"]["fixture_changes"])
    assert "changes" not in agent_view["impact"]


def test_evaluation_log_drops_identifying_and_free_text_facts():
    request = EvaluateRequest(product_line="p", workflow="w", as_of=date(2026, 6, 9), jurisdiction={},
                              facts={"notice_date": "2026-06-01", "claimant_name": "Elena", "claim_id": "FL-1",
                                     "description": "x" * 200, "amount": 12.5})
    assert deidentify(request).facts == {"notice_date": "2026-06-01", "amount": 12.5}


def _schema_typo(p):
    rule(p, "PROP-INSPECT-FL")["scop"] = rule(p, "PROP-INSPECT-FL").pop("scope")


def _bad_calc_arg(p):
    rule(p, "PROP-INSPECT-FL")["then"]["calc"]["args"]["dayz"] = 3


def _cycle(p):
    p["rules"] += [{"id": "X-A", "key": "a", "version": "v1", "workflow": "inspection", "depends_on": ["b"]},
                   {"id": "X-B", "key": "b", "version": "v1", "workflow": "inspection", "depends_on": ["a"]}]


def _dead_branch(p):
    p["rules"].append({"id": "PROP-FOLLOWUP", "key": "followup", "version": "v1", "workflow": "inspection",
                       "when": {"rule_outcome": ["inspection_deadline", "overdue"]},
                       "then": {"outcome": "escalate"}, "else": {"outcome": "none"}})


def _unbumped_version(p):
    rule(p, "PROP-INSPECT-DEFAULT")["then"]["calc"]["args"]["days"] = 16


def _primary_conflict(p):
    p["rules"].append({"id": "PROP-SECOND-PRIMARY", "key": "other", "version": "v1", "workflow": "inspection",
                       "primary": True, "then": {"outcome": "x"}})


def _uncited_state_rule(p):
    rule(p, "PROP-INSPECT-FL").pop("citation")


@pytest.mark.parametrize("mutate,check,needle", [
    (_schema_typo, "schema", "unknown keys ['scop']"),
    (_bad_calc_arg, "schema", "has no args ['dayz']"),
    (_cycle, "chain", "cycle"),
    (_dead_branch, "chain", "dead"),
    (_unbumped_version, "schema", "kept its version"),
    (_primary_conflict, "layering", "more than one primary key"),
    (_uncited_state_rule, "schema", "needs a citation"),
], ids=["schema-typo", "calc-arg", "cycle", "dead-branch", "unbumped-version", "primary-conflict", "no-citation"])
def test_gate_catches_broken_drafts(store, mutate, check, needle):
    report = gate(store, property_change(mutate))
    assert not report["passed"]
    assert any(needle in f["message"] for f in errors(report, check)), report["findings"]


def test_gate_catches_wrong_fixture_expectation(store):
    report = gate(store, property_change(fixtures=[fl_fixture(due="2026-07-16")]))
    assert not report["passed"]
    assert errors(report, "replay")[0]["diffs"][0]["path"] == "result.inspection_due"


def test_gate_requires_a_fixture_for_every_touched_branch(store):
    def touch_miami_dade(p):
        r = rule(p, "PROP-INSPECT-MIAMI-DADE")
        r["version"] = "v2"
        r["citation"] = {"label": "Illustrative county ordinance (fictional)"}
    report = gate(store, property_change(touch_miami_dade))
    missing = errors(report, "coverage")
    assert any(f["rule"] == "PROP-INSPECT-MIAMI-DADE" and f["branch"] == "else" for f in missing), missing


def test_gate_flags_untouched_gaps_as_warnings_only(store):
    report = gate(store, property_change())
    warnings = [f for f in report["findings"] if f["check"] == "coverage"]
    assert warnings and all(f["severity"] == "warning" for f in warnings)


def hw_change(mode: str, acknowledged: list[str] | None = None):
    pack = authored("home_warranty")
    pack.update(pack_version="2026.07.0", effective_from="2026-06-01")
    pack["rules"].insert(0, {
        "id": "HW-DISPATCH-GA-FULTON", "key": "dispatch_sla", "version": "v1", "workflow": "dispatch",
        "title": "Fulton County closures extend the dispatch window", "scope": {"state": "GA", "county": "Fulton"},
        "mode": mode, "primary": True,
        "citation": {"label": "Illustrative Fulton County holiday calendar 2026 (fictional)"},
        "then": {"outcome_from": "branch", "calc": {"name": "days_after", "args": {
            "base": {"var": "notice_date"}, "days": 2, "business_days": True, "state": {"var": "jurisdiction.state"},
            "holidays": ["2026-06-10", "2026-06-11"], "label": "dispatch_due"}}}})
    fixtures = [{"name": f"hw_fulton_{system}", "request": {
        "product_line": "home_warranty", "workflow": "dispatch", "as_of": "2026-06-09",
        "jurisdiction": {"state": "GA", "county": "Fulton", "city": "Atlanta"},
        "facts": {"notice_date": "2026-06-09", "system": system}},
        "expected": {"result": {"rule_id": "HW-DISPATCH-GA-FULTON", "dispatch_due": "2026-06-15"}}}
        for system in ("hvac", "plumbing")]
    return {"product_line": "home_warranty", "acknowledged_overrides": acknowledged or [], "files": {
        "product-lines/home_warranty/rules/dispatch.yaml": yaml.safe_dump(pack, sort_keys=False),
        "services/rules/contract/fixtures/home_warranty_ga_fulton.json": json.dumps(fixtures)}}


def test_county_holiday_calendar_as_extend_passes(store):
    report = gate(store, hw_change("extend"))
    assert report["passed"], errors(report)


def test_unintended_shadowing_is_caught_and_can_be_acknowledged(store):
    report = gate(store, hw_change("replace"))
    shadow = errors(report, "layering")
    assert {f["overrides"] for f in shadow} == {"HW-DISPATCH-GA-HVAC", "HW-DISPATCH-SLA"}
    acknowledged = gate(store, hw_change("replace", ["HW-DISPATCH-GA-FULTON"]))
    assert not errors(acknowledged, "layering")


def test_paths_outside_rules_are_rejected(store):
    report = gate(store, property_change(extra_files={"services/workers/orchestrator.py": "print('x')"}))
    assert any("outside" in f["message"] for f in errors(report, "paths"))


def test_mapper_must_produce_inputs_the_pack_reads(store):
    mapper = (PACKS / "workers_comp/workflows/first_payment/mapper.yaml").read_text()
    broken = yaml.safe_load(mapper)
    broken["inputs"].pop("disability_continuous")
    pack = (PACKS / "workers_comp/rules/fl-first-payment.yaml").read_text().replace('"2026.06.1"', '"2026.06.2"')
    report = gate(store, {"product_line": "workers_comp", "files": {
        "product-lines/workers_comp/rules/fl-first-payment.yaml": pack,
        "product-lines/workers_comp/workflows/first_payment/mapper.yaml": yaml.safe_dump(broken)}})
    assert any("disability_continuous" in f["message"] for f in errors(report, "mapper"))


def test_already_published_version_is_rejected(store):
    text = (PACKS / "flood/rules/proof-of-loss.yaml").read_text()
    report = gate(store, {"product_line": "flood", "files": {"product-lines/flood/rules/proof-of-loss.yaml": text}})
    assert any("already published" in f["message"] for f in errors(report, "schema"))


def test_gate_is_deterministic(store):
    a, b = gate(store, property_change()), gate(store, property_change())
    assert a == b


def test_fixture_files_of_other_product_lines_are_protected(store):
    shared = json.loads((FIXTURES / "layering_and_chaining.json").read_text())
    kept = [fx for fx in shared if fx["request"]["product_line"] == "property"]
    report = gate(store, property_change(extra_files={
        "services/rules/contract/fixtures/layering_and_chaining.json": json.dumps(kept)}))
    assert any("another product line" in f["message"] for f in errors(report, "paths"))


def test_gate_reports_invalid_inputs_schema(store):
    def bad_inputs(p):
        rule(p, "PROP-INSPECT-FL")["inputs"] = {"type": "not-a-type"}
    report = gate(store, property_change(bad_inputs))
    assert any("invalid inputs schema" in f["message"] for f in errors(report, "schema"))
