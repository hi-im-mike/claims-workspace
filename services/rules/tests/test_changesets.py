"""Two-person approval, signed immutable publish, rule_pack.published, effective dates and rollback."""
from datetime import date

import pytest

from rules_engine import changesets as cs_api
from rules_engine import signing
from rules_engine.actors import InvalidAssertion, mint, verify
from rules_engine.changesets import ChangeSetError, RollbackRequest, SubmitRequest
from rules_engine.model import EvaluateRequest
from rules_engine.store import Store

from .drafts import PACKS, fl_fixture, property_change

AUTHOR = ("pnguyen", "Pat Nguyen", "platform")
COMPLIANCE = ("qharper", "Quinn Harper", "compliance")
ADJUSTER = ("jlee", "Jordan Lee", "adjuster")


def actor(who, action, cs=None):
    subject, name, role = who
    return verify(mint(subject=subject, name=name, role=role, action=action,
                       changeset_id=cs and cs["changeset_id"], changeset_sha256=cs and cs["sha256"]), action)


@pytest.fixture()
def store():
    s = Store(PACKS)
    s.bootstrap()
    return s


def submitted(store, who=AUTHOR):
    body = SubmitRequest(**property_change(), title="FL inspection window 14 -> 10 days", source="ai_draft",
                         ai={"generated": True, "tier": "large", "provider": "offline"})
    return cs_api.submit(store, body, actor(who, "submit"))


def approve_both(store, cs):
    cs_api.review(store, cs["changeset_id"], actor(AUTHOR, "approve", cs), "approve")
    return cs_api.review(store, cs["changeset_id"], actor(COMPLIANCE, "approve", cs), "approve")


def inspection_due(store, as_of):
    request = EvaluateRequest(product_line="property", workflow="inspection", as_of=as_of,
                              jurisdiction={"state": "FL", "county": "Orange"}, facts={"notice_date": "2026-07-02"})
    from rules_engine.engine import evaluate
    pack = store.active("property", as_of)
    return pack.pack_version, evaluate(pack, request)["result"]["inspection_due"]


def test_full_flow_publishes_a_signed_version_with_an_event(store):
    cs = submitted(store)
    assert cs["status"] == "awaiting_approval" and cs["gate"]["passed"]
    with pytest.raises(ChangeSetError, match="author's sign-off"):
        cs_api.publish(store, cs["changeset_id"], actor(COMPLIANCE, "publish", cs))
    cs = approve_both(store, cs)
    assert cs["status"] == "approved" and [a["kind"] for a in cs["approvals"]] == ["author", "compliance"]

    record = cs_api.publish(store, cs["changeset_id"], actor(COMPLIANCE, "publish", cs))
    assert signing.verify(record)
    assert record["effective_from"] == "2026-07-01" and record["changeset_id"] == cs["changeset_id"]
    assert {a["subject"] for a in record["approvals"]} == {"pnguyen", "qharper"}
    event = store.emitted[-1]
    assert event["event_type"] == "rule_pack.published"
    assert event["payload"] == {"product_line": "property", "pack_version": "2026.07.0", "sha256": record["sha256"],
                                "effective_from": "2026-07-01", "effective_to": None,
                                "changeset_id": cs["changeset_id"]}
    assert inspection_due(store, date(2026, 6, 30)) == ("2026.06.1", "2026-07-16")
    assert inspection_due(store, date(2026, 7, 2)) == ("2026.07.0", "2026-07-12")
    assert store.get_changeset(cs["changeset_id"])["status"] == "published"


def test_tampered_record_fails_verification(store):
    cs = approve_both(store, submitted(store))
    record = cs_api.publish(store, cs["changeset_id"], actor(COMPLIANCE, "publish", cs))
    assert not signing.verify({**record, "effective_from": "2026-06-01"})


def test_one_person_cannot_supply_both_approvals(store):
    cs = submitted(store, who=COMPLIANCE)
    cs_api.review(store, cs["changeset_id"], actor(COMPLIANCE, "approve", cs), "approve")
    cs = cs_api.review(store, cs["changeset_id"], actor(COMPLIANCE, "approve", cs), "approve")
    assert cs["status"] == "awaiting_approval" and len(cs["approvals"]) == 1


def test_non_compliance_reviewer_is_refused(store):
    cs = submitted(store)
    with pytest.raises(ChangeSetError) as exc:
        cs_api.review(store, cs["changeset_id"], actor(ADJUSTER, "approve", cs), "approve")
    assert exc.value.status == 403


def test_adjusters_cannot_submit(store):
    with pytest.raises(ChangeSetError) as exc:
        submitted(store, who=ADJUSTER)
    assert exc.value.status == 403


def test_approval_binds_the_content_hash(store):
    cs = submitted(store)
    stale = {**cs, "sha256": "0" * 64}
    with pytest.raises(ChangeSetError) as exc:
        cs_api.review(store, cs["changeset_id"], actor(COMPLIANCE, "approve", stale), "approve")
    assert exc.value.error == "stale_approval"


def test_gate_failure_blocks_review(store):
    body = SubmitRequest(**property_change(fixtures=[fl_fixture(due="2026-07-16")]), title="wrong expectation")
    cs = cs_api.submit(store, body, actor(AUTHOR, "submit"))
    assert cs["status"] == "gate_failed"
    with pytest.raises(ChangeSetError, match="gate_failed"):
        cs_api.review(store, cs["changeset_id"], actor(COMPLIANCE, "approve", cs), "approve")


def test_rejection_is_final(store):
    cs = submitted(store)
    cs = cs_api.review(store, cs["changeset_id"], actor(COMPLIANCE, "reject", cs), "reject", "cite the bulletin")
    assert cs["status"] == "rejected" and cs["rejections"][0]["comment"] == "cite the bulletin"


def test_publish_regates_against_what_is_published_now(store):
    first, second = submitted(store), submitted(store)
    first, second = approve_both(store, first), approve_both(store, second)
    cs_api.publish(store, first["changeset_id"], actor(COMPLIANCE, "publish", first))
    with pytest.raises(ChangeSetError) as exc:
        cs_api.publish(store, second["changeset_id"], actor(COMPLIANCE, "publish", second))
    assert exc.value.error == "gate_failed"


def test_rollback_publishes_a_new_version_and_never_mutates(store):
    cs = approve_both(store, submitted(store))
    cs_api.publish(store, cs["changeset_id"], actor(COMPLIANCE, "publish", cs))
    before = dict(store.get("property", "2026.07.0")["record"])

    rb = cs_api.rollback(store, "property", RollbackRequest(to_version="2026.06.1", pack_version="2026.08.0",
                                                            effective_from=date(2026, 8, 1)), actor(AUTHOR, "rollback"))
    assert rb["source"] == "rollback" and rb["status"] == "awaiting_approval", rb["gate"]["findings"]
    rb = approve_both(store, rb)
    record = cs_api.publish(store, rb["changeset_id"], actor(COMPLIANCE, "publish", rb))
    assert record["pack_version"] == "2026.08.0"
    assert store.get("property", "2026.08.0")["pack"].rules == store.get("property", "2026.06.1")["pack"].rules
    assert store.get("property", "2026.07.0")["record"] == before
    assert inspection_due(store, date(2026, 7, 15))[0] == "2026.07.0"
    assert inspection_due(store, date(2026, 8, 2)) == ("2026.08.0", "2026-07-16")


def test_assertions_are_single_use_and_action_bound():
    token = mint(subject="qharper", name="Quinn Harper", role="compliance", action="approve")
    verify(token, "approve")
    with pytest.raises(InvalidAssertion, match="already used"):
        verify(token, "approve")
    with pytest.raises(InvalidAssertion, match="not 'publish'"):
        verify(mint(subject="qharper", name="Q", role="compliance", action="approve"), "publish")
    with pytest.raises(InvalidAssertion):
        verify(mint(subject="qharper", name="Q", role="compliance", action="approve", secret="wrong"), "approve")
