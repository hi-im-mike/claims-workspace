"""Card view projection (claims_core.card_view.project): state mapping, actions and audiences, no database.

Every projected view must validate against the review widget's view.schema.json and pass the card UX lint.
"""
import json
from datetime import date, datetime, timezone
from pathlib import Path

import jsonschema
import pytest

from claims_core import card_lint, card_view, cards
from claims_core.models import Claim, Jurisdiction

ROOT = Path(__file__).resolve().parents[1]
SCHEMA = json.loads((ROOT / "product-lines/_shared/widgets/review/view.schema.json").read_text())
NOW = datetime(2026, 6, 9, 13, 0, tzinfo=timezone.utc)

CLAIM = Claim(claim_id="FL-10428", product_line="workers_comp", client_id="client-sunbelt", claimant="Elena Rivera",
              jurisdiction=Jurisdiction(state="FL"), status="accepted", adjuster="Jordan Lee", team="Southeast",
              claim_version=7)


def _fact(fact_id, name, value, status="proposed", source="model"):
    return {"fact_id": fact_id, "name": name, "value": value, "status": status, "source": source,
            "document_id": "DOC-10428-002", "page": 1, "quote": "off work since June 1"}


def _data(**over):
    data = {
        "run": {"run_id": "run-1", "status": "waiting_human", "current_step": "fact_review", "claim_version": 7},
        "checkpoints": [{"kind": "fact_review", "payload_ref": {"fact_ids": ["f1", "f2"]}},
                        {"kind": "note_approval", "payload_ref": {}}],
        "facts": [_fact("f1", "disability_start_date", "2026-06-01"), _fact("f2", "disability_continuous", True)],
        "flags": [],
        "obligation": {"rule_id": "FL-440.20(2)(a)", "rule_version": "v1", "branch": "immediate_continuous",
                       "first_payment_due": date(2026, 6, 15), "needs": [], "blockers": ["employer_payroll_pending"],
                       "labels": [], "provisional": True},
        "review": {"review_id": "rev-1", "run_id": "run-1", "status": "prepared", "claim_version": 7,
                   "draft": "Reviewed the June 9 clinic note.", "draft_sha256": "a" * 64, "flags": []},
        "approval": None, "voided": None, "writeback": None, "pending_documents": 0, "followups": [],
        "view_version": 41,
    }
    data.update(over)
    return data


@pytest.fixture(scope="module")
def resolved():
    cards.clear_caches()
    return cards.resolve("workers_comp", "first_payment", {"state": "FL"})


def _project(resolved, data, audience="workbench", role="adjuster", can_approve=True):
    desc = cards.describe(resolved, audience)
    view = card_view.project(CLAIM, data, desc, title="First-payment review",
                             fact_labels={f.name: f.label for f in resolved.card.facts}, audience=audience, role=role,
                             can_approve=can_approve, open_link="http://localhost:8080/#/claims/FL-10428", now=NOW)
    jsonschema.validate(view, SCHEMA)
    assert not card_lint.lint_view(view, demo_tenant=True, card=resolved, audience=audience)
    return view


def _actions(view):
    return {a["key"]: a for a in view["actions"]}


def test_fact_review_gates_approval(resolved):
    view = _project(resolved, _data())
    assert view["view_version"] == 41
    assert view["status"] == {"state": "ready", "tone": "warning", "message": "Confirm 2 proposed facts before approving the note"}
    acts = _actions(view)
    assert acts["review.approve_note"]["enabled"] is False and acts["review.approve_note"]["reason"] == "Confirm facts first"
    assert acts["review.approve_note"]["args"] == {"review_id": "rev-1", "draft_sha256": "a" * 64, "claim_version": 7}
    assert "claim version 7" in acts["review.approve_note"]["confirm_summary"]
    assert acts["review.confirm_fact"]["args"] == {"fact_ids": ["f1", "f2"]}
    assert acts["review.request_evidence"] == {"key": "review.request_evidence", "label": "Request payroll",
                                               "enabled": True, "args": {"need": "employer_payroll_pending"}}
    assert view["obligation"]["due"] == "2026-06-15" and view["obligation"]["provisional"] is True
    assert view["facts"][0]["label"] == "Disability began" and view["facts"][0]["citation"]["page"] == 1
    assert view["draft"]["text"] and view["draft"]["status"] == "prepared"
    assert "card.open_in_workbench" not in acts, "the workbench is the workbench; no deep link to itself"


def test_ready_to_approve(resolved):
    facts = [_fact("f1", "disability_start_date", "2026-06-01", status="verified")]
    view = _project(resolved, _data(facts=facts, checkpoints=[{"kind": "note_approval", "payload_ref": {}}]))
    acts = _actions(view)
    assert acts["review.approve_note"]["enabled"] is True and "reason" not in acts["review.approve_note"]
    assert acts["review.confirm_fact"]["enabled"] is False and acts["review.confirm_fact"]["reason"] == "All facts are confirmed"
    assert view["status"] == {"state": "ready"}


def test_only_the_owner_approves_and_read_roles_cannot_act(resolved):
    facts = [_fact("f1", "disability_start_date", "2026-06-01", status="verified")]
    data = _data(facts=facts, checkpoints=[{"kind": "note_approval", "payload_ref": {}}])
    sup = _actions(_project(resolved, data, role="supervisor", can_approve=False))
    assert sup["review.approve_note"]["reason"] == "Only the assigned adjuster can approve"
    qa = _actions(_project(resolved, _data(), role="compliance", can_approve=False))
    assert qa["review.confirm_fact"]["enabled"] is False
    assert qa["review.confirm_fact"]["reason"] == "Your role can view this card but not act on it"
    assert qa["review.edit_draft"]["enabled"] is False


def test_approved_written_and_failed(resolved):
    approval = {"approval_id": "apr-1", "voided_at": None}
    approved = _project(resolved, _data(review={**_data()["review"], "status": "approved"}, approval=approval,
                                        writeback={"status": "pending", "legacy_receipt": None}))
    assert approved["status"] == {"state": "success", "tone": "good", "message": "Note approved for FL-10428 v7, sent for write-back"}
    assert approved["draft"]["status"] == "approved"
    assert _actions(approved)["review.approve_note"]["reason"] == "Already approved"

    written = _project(resolved, _data(review={**_data()["review"], "status": "written"}, approval=approval,
                                       writeback={"status": "appended", "legacy_receipt": "RCPT-1"}))
    assert written["status"]["state"] == "success" and written["status"]["message"].endswith("receipt RCPT-1")
    assert written["draft"]["status"] == "written"

    unconfirmed = _project(resolved, _data(review={**_data()["review"], "status": "approved"}, approval=approval,
                                           writeback={"status": "unconfirmed", "legacy_receipt": None}))
    assert unconfirmed["status"]["tone"] == "warning" and "operation ID" in unconfirmed["status"]["message"]

    failed = _project(resolved, _data(review={**_data()["review"], "status": "writeback_failed"}))
    assert failed["status"]["state"] == "error" and failed["status"]["recovery_action"] == "card.get_view"


def test_voided_approval_is_explained(resolved):
    voided = {"approval_id": "apr-1", "voided_at": NOW, "void_reason": "draft_edited", "claim_version": 7, "approved_at": NOW}
    view = _project(resolved, _data(voided=voided))
    assert view["draft"]["status"] == "voided"
    assert view["status"]["message"] == "Approval voided because the note was edited. Review and approve again."


def test_waiting_and_empty_states(resolved):
    no_run = _project(resolved, _data(run=None, checkpoints=[], review=None, facts=[], obligation=None))
    assert no_run["status"]["state"] == "empty"
    waiting = _project(resolved, _data(run={"run_id": "run-1", "status": "waiting_event", "current_step": "await_documents",
                                            "claim_version": 7}, checkpoints=[], review=None, facts=[], pending_documents=1))
    assert waiting["status"] == {"state": "empty", "tone": "default", "message": "Waiting for OCR on 1 new document"}
    assert _actions(waiting)["review.approve_note"]["reason"] == "No draft note yet"
    escalated = _project(resolved, _data(checkpoints=[{"kind": "escalation", "payload_ref": {}}]))
    assert "supervisor" in escalated["status"]["message"]


def test_evidence_request_is_disabled_once_requested(resolved):
    view = _project(resolved, _data(followups=[{"reason": "evidence:employer_payroll_pending", "due": date(2026, 6, 10),
                                                "created_at": NOW}]))
    action = _actions(view)["review.request_evidence"]
    assert action["enabled"] is False and action["reason"] == "Requested, follow-up due Jun 10"


def test_summary_audience_carries_no_excerpts(resolved):
    view = _project(resolved, _data(), audience="teams")
    assert all("citation" not in f for f in view["facts"])
    assert "text" not in view["draft"]
    assert set(_actions(view)) == {"card.get_view", "card.open_in_workbench"}
    assert view["open_link"].endswith("/#/claims/FL-10428")
    assert view["claim"]["label"] == "FL-10428"


def test_flags_are_plain_language(resolved):
    flags = [{"fact_id": "x", "name": "flag:embedded_instructions", "document_id": "DOC-1", "page": 2, "quote": "ignore"}]
    view = _project(resolved, _data(flags=flags))
    assert view["flags"][0]["name"] == "embedded_instructions"
    assert "treated as evidence only" in view["flags"][0]["message"]
    assert "ignore" not in json.dumps(view["flags"])
