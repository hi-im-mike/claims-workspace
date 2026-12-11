from datetime import date

import pytest

from claims_core import mappers
from claims_core.models import Claim, Document, Jurisdiction

CLAIM = Claim(claim_id="FL-10428", product_line="workers_comp", client_id="client-sunbelt", claimant="Elena Rivera",
              jurisdiction=Jurisdiction(state="FL", county="Hillsborough", city="Tampa"), loss_date=date(2026, 6, 1),
              notice_date=date(2026, 6, 1), status="accepted", adjuster="Jordan Lee", team="Southeast", claim_version=7)


def fact(name, value, status="proposed", source="model", **kw):
    return {"fact_id": f"f-{name}", "name": name, "value": value, "status": status, "source": source,
            "document_id": "DOC-10428-002", "page": 1, "quote": "q", **kw}


CONTINUOUS = [fact("disability_start_date", "2026-06-01"), fact("disability_continuous", True),
              fact("disability_verified_through", "2026-06-09")]


@pytest.fixture(scope="module")
def mapper():
    m = mappers.load("workers_comp", "first_payment")
    assert m is not None
    return m


def test_elena_continuous_maps_to_rule_inputs(mapper):
    out = mappers.apply(mapper, CLAIM, [], CONTINUOUS)
    assert out["inputs"] == {
        "notice_date": "2026-06-01", "injury_date": "2026-06-01", "disability_start_date": "2026-06-01",
        "disability_continuous": True, "disability_verified_through": "2026-06-09", "employer_payroll_on_file": False}
    assert out["missing"] == [] and out["mapper"] == "workers_comp.first_payment@1"


def test_proposed_facts_make_the_obligation_provisional(mapper):
    assert mappers.apply(mapper, CLAIM, [], CONTINUOUS)["provisional"] is True
    confirmed = [{**f, "status": "verified"} for f in CONTINUOUS]
    assert mappers.apply(mapper, CLAIM, [], confirmed)["provisional"] is False


def test_missing_evidence_is_listed(mapper):
    out = mappers.apply(mapper, CLAIM, [], [])
    assert set(out["missing"]) == {"disability_start_date", "disability_verified_through"}
    assert out["provisional"] is False


def test_payroll_document_counts(mapper):
    docs = [Document(document_id="DOC-10428-003", claim_id="FL-10428", doc_type="payroll", filename="p.pdf", claim_version=8)]
    out = mappers.apply(mapper, CLAIM, docs, CONTINUOUS)
    assert out["inputs"]["employer_payroll_on_file"] is True
    assert out["provenance"]["employer_payroll_on_file"] == [{"source": "document_type", "type": "payroll"}]


def test_legacy_wins_and_disagreement_is_flagged(mapper):
    out = mappers.apply(mapper, CLAIM, [], CONTINUOUS + [fact("notice_date", "2026-06-03")])
    assert out["inputs"]["notice_date"] == "2026-06-01"
    assert out["conflicts"][0]["field"] == "notice_date" and out["conflicts"][0]["document"] == "2026-06-03"


def test_lint_rejects_unknown_expressions():
    bad = mappers.Mapper(id="x", version=1, rule_pack="x", inputs={"a": {"from": "database", "field": "x"}})
    with pytest.raises(mappers.MapperError, match="unknown source"):
        mappers.lint(bad)
    bad = mappers.Mapper(id="x", version=1, rule_pack="x", inputs={"a": {"eval": "os.system('x')"}})
    with pytest.raises(mappers.MapperError, match="unknown keys"):
        mappers.lint(bad)
