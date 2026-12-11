"""Write-back attempts against the in-memory legacy fake (needs the workbench database).

Operations are created already claimed (`in_flight`) and deferrals are pushed an hour out, so the live
write-back worker in the stack never picks these rows up.
"""
import uuid
from datetime import date

import pytest

from claims_adapters import factory
from claims_adapters.legacy.fake import FakeLegacy
from claims_core import review, workflow
from claims_core.db import execute, fetch_all, fetch_one, tx
from claims_core.models import Claim, Jurisdiction


@pytest.fixture()
def fake(db, monkeypatch):
    from workers import writeback

    legacy = FakeLegacy()
    monkeypatch.setattr(factory, "legacy", lambda: legacy)
    monkeypatch.setattr(writeback, "_backoff", lambda attempts: 3600.0)
    yield legacy
    with tx() as conn:
        execute(conn, """update writeback_operations set status = 'cancelled', last_error = 'test teardown'
                         where claim_id = any(:ids) and status in ('pending', 'in_flight', 'unconfirmed')""",
                ids=list(legacy.claims))


def _claim(fake: FakeLegacy) -> Claim:
    claim = Claim(claim_id=f"T-{uuid.uuid4().hex[:8]}", product_line="workers_comp", client_id="client-test",
                  claimant="Test Claimant", jurisdiction=Jurisdiction(state="FL"), loss_date=date(2026, 6, 1),
                  status="accepted", adjuster="Jordan Lee", team="Southeast", claim_version=7)
    fake.add_claim(claim)
    return claim


def _approved_op(claim: Claim, *, op_status: str = "in_flight", attempts: int = 1) -> dict:
    draft = "First payment due 2026-06-15 under FL-440.20(2)(a)."
    sha = workflow.sha256_text(draft)
    review_id, approval_id = f"rev-{uuid.uuid4().hex[:8]}", f"apr-{uuid.uuid4().hex[:8]}"
    op_id = review.operation_id_for(review_id, sha, claim.claim_version)
    with tx() as conn:
        execute(conn, """insert into reviews (review_id, claim_id, product_line, workflow, claim_version, draft, draft_sha256, status)
                         values (:r, :c, 'workers_comp', 'first_payment', :v, :d, :s, 'approved')""",
                r=review_id, c=claim.claim_id, v=claim.claim_version, d=draft, s=sha)
        execute(conn, """insert into approvals (approval_id, review_id, claim_id, approved_by, draft_sha256, claim_version, operation_id)
                         values (:a, :r, :c, 'jlee', :s, :v, :op)""",
                a=approval_id, r=review_id, c=claim.claim_id, s=sha, v=claim.claim_version, op=op_id)
        execute(conn, """insert into writeback_operations (operation_id, review_id, approval_id, claim_id, claim_version,
                             draft_sha256, status, attempts, claimed_at, next_attempt_at)
                         values (:op, :r, :a, :c, :v, :s, :st, :n, now(), now() + interval '1 hour')""",
                op=op_id, r=review_id, a=approval_id, c=claim.claim_id, v=claim.claim_version, s=sha, st=op_status, n=attempts)
    return _op(op_id)


def _op(op_id: str) -> dict:
    with tx() as conn:
        return fetch_one(conn, "select * from writeback_operations where operation_id = :o", o=op_id)


def _reclaim(op_id: str) -> dict:
    with tx() as conn:
        execute(conn, """update writeback_operations set status = 'in_flight', attempts = attempts + 1, claimed_at = now()
                         where operation_id = :o""", o=op_id)
    return _op(op_id)


def _events(op_id: str) -> list[str]:
    with tx() as conn:
        return [r["event_type"] for r in fetch_all(
            conn, "select event_type from outbox where envelope->'payload'->>'operation_id' = :o order by id", o=op_id)]


def test_timeout_after_commit_is_reconciled_without_a_second_note(fake):
    from workers.writeback import attempt

    claim = _claim(fake)
    op = _approved_op(claim)
    fake.faults.append("timeout_after_commit")
    assert attempt(op) == "unconfirmed"
    assert _op(op["operation_id"])["status"] == "unconfirmed"

    assert attempt(_reclaim(op["operation_id"])) == "reconciled"
    done = _op(op["operation_id"])
    assert done["status"] == "appended" and done["reconciled"] is True
    assert fake.count_notes_by_operation_id(claim.claim_id, op["operation_id"]) == 1
    assert _events(op["operation_id"]) == ["legacy.note.unconfirmed", "legacy.note.appended"]


def test_write_that_never_landed_is_retried_after_reconcile(fake):
    from workers.writeback import attempt

    claim = _claim(fake)
    op = _approved_op(claim)
    fake.faults.append("unavailable_write")
    assert attempt(op) == "unconfirmed"
    assert attempt(_reclaim(op["operation_id"])) == "appended"
    done = _op(op["operation_id"])
    assert done["reconciled"] is False and done["legacy_receipt"].startswith("RCPT-")
    assert fake.count_notes_by_operation_id(claim.claim_id, op["operation_id"]) == 1
    with tx() as conn:
        assert fetch_one(conn, "select status from reviews where review_id = :r", r=op["review_id"])["status"] == "written"


def test_new_claim_version_cancels_write_back(fake):
    from workers.writeback import attempt

    claim = _claim(fake)
    op = _approved_op(claim)
    fake.add_document(claim.claim_id, "PAYROLL", "payroll.pdf", b"%PDF")
    assert attempt(op) == "cancelled"
    assert fake.count_notes_by_operation_id(claim.claim_id, op["operation_id"]) == 0
    with tx() as conn:
        approval = fetch_one(conn, "select * from approvals where approval_id = :a", a=op["approval_id"])
    assert approval["voided_at"] is not None and approval["void_reason"].startswith("claim_version_changed")


def test_voided_approval_is_never_written(fake):
    from workers.writeback import attempt

    claim = _claim(fake)
    op = _approved_op(claim)
    with tx() as conn:
        execute(conn, "update approvals set voided_at = now(), void_reason = 'test' where approval_id = :a", a=op["approval_id"])
    assert attempt(op) == "cancelled"
    assert fake.count_notes_by_operation_id(claim.claim_id, op["operation_id"]) == 0


def test_exhausted_attempts_fail_instead_of_writing(fake):
    from workers.writeback import MAX_ATTEMPTS, attempt

    claim = _claim(fake)
    op = _approved_op(claim, attempts=MAX_ATTEMPTS + 1)
    assert attempt(op) == "failed"
    assert fake.count_notes_by_operation_id(claim.claim_id, op["operation_id"]) == 0


def test_reassignment_voids_pending_approvals_but_not_in_flight_writes(fake):
    claim = _claim(fake)
    pending = _approved_op(claim, op_status="pending")
    with tx() as conn:
        assert review.void_for_reassignment(conn, claim.claim_id, actor="test") == 1
    assert _op(pending["operation_id"])["status"] == "cancelled"

    other = _claim(fake)
    in_flight = _approved_op(other)
    with tx() as conn:
        assert review.void_for_reassignment(conn, other.claim_id, actor="test") == 0
    assert _op(in_flight["operation_id"])["status"] == "in_flight"


def test_mapper_missing_inputs_become_needs():
    result = workflow.with_missing_needs({"needs": ["disability_through_2026-06-12"], "blockers": []},
                                         ["balance", "disability_through_2026-06-12"])
    assert result["needs"] == ["disability_through_2026-06-12", "balance"]
    assert workflow.with_missing_needs({"needs": []}, [])["needs"] == []


def test_card_workflow_passes_jurisdiction_when_supported(monkeypatch):
    from claims_core import cards

    seen = {}

    def get_workflow(product_line, workflow_id=None, jurisdiction=None):
        seen["jurisdiction"] = jurisdiction
        return "wf"

    monkeypatch.setattr(cards, "get_workflow", get_workflow)
    claim = Claim(claim_id="T-1", product_line="workers_comp", client_id="c", claimant="x",
                  jurisdiction=Jurisdiction(state="FL", county="Hillsborough"), status="open", adjuster="a",
                  team="t", claim_version=1)
    assert workflow.card_workflow(claim) == "wf"
    assert seen["jurisdiction"] == {"state": "FL", "county": "Hillsborough", "city": None}
