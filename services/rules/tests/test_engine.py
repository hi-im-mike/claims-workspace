from datetime import date
from pathlib import Path

import pytest
import yaml

from rules_engine import calculators
from rules_engine.engine import PackError, evaluate, select, validate_pack
from rules_engine.jsonlogic import evaluate as logic
from rules_engine.model import EvaluateRequest, Pack
from rules_engine.store import Store, load_yaml_packs

from .conftest import FIXTURES


def pack_for(product_line: str) -> Pack:
    import os
    return next(p for p in load_yaml_packs(Path(os.environ["RULES_PACKS_DIR"])) if p.product_line == product_line)


def req(product_line, workflow, facts, as_of="2026-06-09", **jurisdiction):
    return EvaluateRequest(product_line=product_line, workflow=workflow, facts=facts,
                           as_of=date.fromisoformat(as_of), jurisdiction=jurisdiction)


def test_all_authored_packs_validate():
    import os
    packs = load_yaml_packs(Path(os.environ["RULES_PACKS_DIR"]))
    assert {p.product_line for p in packs} >= {
        "workers_comp", "property", "builders_risk", "home_warranty", "flood", "bail_bonds", "financial_services"}
    for pack in packs:
        validate_pack(pack)


def test_cycle_is_rejected():
    pack = Pack.model_validate(yaml.safe_load((FIXTURES / "packs" / "invalid_cycle.yaml").read_text()))
    with pytest.raises(PackError, match="cycle"):
        validate_pack(pack)


def test_unknown_reference_is_rejected():
    pack = Pack.model_validate(yaml.safe_load((FIXTURES / "packs" / "invalid_unknown_ref.yaml").read_text()))
    with pytest.raises(PackError, match="unknown rule keys"):
        validate_pack(pack)


def test_unknown_calculator_is_rejected():
    pack = Pack.model_validate({"product_line": "x", "pack_version": "1", "effective_from": "2026-01-01", "rules": [
        {"id": "A", "key": "a", "version": "v1", "then": {"calc": {"name": "nope"}}}]})
    with pytest.raises(PackError, match="unknown calculator"):
        validate_pack(pack)


def test_city_beats_county_beats_state():
    pack = pack_for("property")
    miami, excluded = select(pack, req("property", "inspection", {}, state="FL", county="Miami-Dade", city="Miami"))
    assert [r.id for r in miami] == ["PROP-INSPECT-MIAMI"]
    assert {e["rule"] for e in excluded} == {"PROP-INSPECT-MIAMI-DADE@v1", "PROP-INSPECT-FL@v1", "PROP-INSPECT-DEFAULT@v1"}
    hialeah, _ = select(pack, req("property", "inspection", {}, state="FL", county="Miami-Dade", city="Hialeah"))
    assert [r.id for r in hialeah] == ["PROP-INSPECT-MIAMI-DADE", "PROP-INSPECT-FL"]


def test_scope_matching_is_case_insensitive():
    pack = pack_for("property")
    rules, _ = select(pack, req("property", "inspection", {}, state="fl", county="miami-dade", city="MIAMI"))
    assert [r.id for r in rules] == ["PROP-INSPECT-MIAMI"]


def test_chain_r1_yes_and_r3_no():
    pack = pack_for("builders_risk")
    base = {"site_secured": True, "loss_date": "2026-05-28"}
    ok = evaluate(pack, req("builders_risk", "coverage_review",
                            {**base, "police_report_number": "R-1", "last_activity_date": "2026-05-20"}, state="FL"))
    assert ok["result"]["outcome"] == "proceed_to_adjustment"
    vacant = evaluate(pack, req("builders_risk", "coverage_review",
                                {**base, "police_report_number": "R-1", "last_activity_date": "2026-01-02"}, state="FL"))
    assert vacant["result"]["outcome"] == "refer_to_coverage_review"


def test_trace_explains_every_rule():
    pack = pack_for("workers_comp")
    out = evaluate(pack, req("workers_comp", "first_payment", {
        "notice_date": "2026-06-01", "injury_date": "2026-06-01", "disability_start_date": "2026-06-01",
        "disability_continuous": True, "disability_verified_through": "2026-06-09"}, state="FL"))
    traced = {t["rule"]: t for t in out["trace"]}
    assert traced["WC-FIRST-PAYMENT-MANUAL@v1"]["status"] == "overridden"
    assert traced["FL-440.20(2)(a)@v1"]["calc"]["name"] == "fl_first_payment_due"
    assert out["result"]["first_payment_due"] == "2026-06-15"


def test_effective_dates_choose_pack():
    store = Store(Path("/nonexistent"))
    old = pack_for("flood").model_copy(update={"pack_version": "2025.01", "effective_from": date(2025, 1, 1),
                                               "effective_to": date(2025, 12, 31)})
    new = pack_for("flood")
    store.publish(old, published_by="t")
    store.publish(new, published_by="t")
    assert store.active("flood", date(2025, 6, 1)).pack_version == "2025.01"
    assert store.active("flood", date(2026, 6, 1)).pack_version == new.pack_version


def test_sha256_is_stable_and_content_addressed():
    a, b = pack_for("flood"), pack_for("flood")
    assert a.sha256 == b.sha256
    changed = a.model_copy(update={"description": "edited"})
    assert changed.sha256 != a.sha256


def test_jsonlogic_dates_and_missing():
    assert logic({"days_between": ["2026-06-01", "2026-06-09"]}, {}) == 8
    assert logic({"missing": ["a", "b"]}, {"a": 1}) == ["b"]
    assert logic({"rule_outcome": ["r1", "yes"]}, {}, {"r1": "yes"}) is True


@pytest.mark.parametrize("start,through,as_of,due", [
    ("2026-06-01", "2026-06-08", "2026-06-09", "2026-06-15"),
    ("2026-06-01", "2026-06-07", "2026-06-09", None),
    ("2026-06-05", "2026-06-12", "2026-06-12", "2026-06-18"),
])
def test_fl_calculator_boundaries(start, through, as_of, due):
    out = calculators.fl_first_payment_due(notice_date="2026-06-01", injury_date="2026-06-01",
                                           disability_start_date=start, disability_continuous=True,
                                           disability_verified_through=through, as_of=as_of)
    assert out["first_payment_due"] == due
