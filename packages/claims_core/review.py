"""Human review actions: confirm facts, edit the draft, approve the note.

Every action runs in one transaction with its outbox events and carries a client-generated
`action_id`. A repeat of a successful action_id by the same principal returns the stored response, so
double-clicks and client retries are no-ops; reusing an action_id for a different request is a 409.
Rejected attempts (409) aren't stored, so the same action can be retried once the conflict is resolved.

Approval is bound to `draft_sha256` + `claim_version`: the API recomputes the hash of the stored draft,
compares both with what the reviewer saw and with the live legacy claim version, and only then emits
`review.approved` with a stable `operation_id`. Editing the draft voids a live approval while the
write-back is still pending.
"""
from __future__ import annotations

import hashlib
import json
import uuid
from typing import Any, Callable

from sqlalchemy.engine import Connection

from claims_adapters import factory

from . import authz, cards, clock, events, workflow
from .db import as_json, audit, execute, fetch_all, fetch_one, tx
from .models import Claim
from .outbox import emit_new
from .ports import Principal

Response = tuple[int, dict[str, Any]]


def operation_id_for(review_id: str, draft_sha256: str, claim_version: int) -> str:
    return "op-" + hashlib.sha256(f"{review_id}|{draft_sha256}|{claim_version}".encode()).hexdigest()[:24]


def conflict(code: str, **detail: Any) -> Response:
    return 409, {"error": code, **detail}


def _idempotent(principal: Principal, action: str, claim_id: str, action_id: str, request: dict[str, Any],
                apply: Callable[[Connection, Claim], Response]) -> Response:
    request_sha = hashlib.sha256(json.dumps([action, claim_id, request], sort_keys=True, default=str).encode()).hexdigest()
    with tx() as conn:
        execute(conn, "select pg_advisory_xact_lock(hashtextextended(:k, 0))", k=f"action:{principal.subject}:{action_id}")
        prior = fetch_one(conn, "select * from action_ids where principal = :p and action_id = :a",
                          p=principal.subject, a=action_id)
        if prior:
            if prior["request_sha256"] != request_sha:
                return conflict("action_id_reused", action_id=action_id)
            return prior["status_code"], {**prior["response"], "replayed": True}
        claim = factory.legacy().get_claim(claim_id)
        authz.require_claim_access(conn, principal, claim)
        status, body = apply(conn, claim)
        if status >= 300:
            return status, body
        execute(conn, """insert into action_ids (action_id, principal, action, claim_id, request_sha256, status_code, response)
                         values (:a, :p, :act, :c, :sha, :s, cast(:r as jsonb))""",
                a=action_id, p=principal.subject, act=action, c=claim_id, sha=request_sha, s=status, r=as_json(body))
        return status, body


def require_card_action(claim: Claim, principal: Principal, action: str, audience: str = "workbench") -> None:
    """The resolved card must offer `action` to this audience and, if it lists roles for it, to this role.
    Card checks narrow authz; they never widen it (approval still needs authz.can_approve)."""
    describe = getattr(cards, "describe", None)
    resolved = workflow.resolved_card(claim, workflow.card_workflow(claim).id) if describe else None
    if resolved is None:
        return
    desc = describe(resolved, audience)
    if action not in desc["actions"]:
        raise authz.Forbidden(f"{action} is not offered by card {desc['card_id']} to {audience}")
    roles = desc.get("action_roles", {}).get(action)
    if roles and principal.role not in roles:
        raise authz.Forbidden(f"role {principal.role} may not {action}")


def _current_review(conn: Connection, claim_id: str, review_id: str) -> dict[str, Any] | None:
    return fetch_one(conn, "select * from reviews where review_id = :r and claim_id = :c for update", r=review_id, c=claim_id)


# --- facts ---------------------------------------------------------------------------------------

def confirm_fact(principal: Principal, claim_id: str, fact_id: str, *, action_id: str, decision: str = "confirm",
                 value: Any = None) -> Response:
    """decision: confirm (as proposed), edit (with `value`), or reject."""
    authz.require_role(principal, authz.Role.ADJUSTER, authz.Role.SUPERVISOR)
    if decision not in ("confirm", "edit", "reject"):
        return 422, {"error": "unknown_decision"}

    action = "review.edit_fact" if decision == "edit" else "review.confirm_fact"

    def apply(conn: Connection, claim: Claim) -> Response:
        require_card_action(claim, principal, action)
        fact = fetch_one(conn, "select * from facts where fact_id = :f and claim_id = :c for update", f=fact_id, c=claim_id)
        if not fact or fact["name"].startswith("flag:"):
            return 404, {"error": "fact_not_found"}
        if fact["superseded_at"] is not None or fact["status"] == "rejected":
            return conflict("fact_not_current", fact_id=fact_id)
        new_id, status = fact_id, {"confirm": "verified", "edit": "edited", "reject": "rejected"}[decision]
        if decision == "edit" and value != fact["value"]:
            execute(conn, "update facts set superseded_at = now() where fact_id = :f", f=fact_id)
            new_id = f"fact-{uuid.uuid4().hex[:12]}"
            execute(conn, """insert into facts (fact_id, claim_id, document_id, name, value, page, quote, confidence,
                                 source, status, verified_by, verified_at)
                             values (:id, :c, :d, :n, cast(:v as jsonb), :p, :q, 1.0, 'adjuster', 'edited', :by, now())""",
                    id=new_id, c=claim_id, d=fact["document_id"], n=fact["name"], v=json.dumps(value), p=fact["page"],
                    q=fact["quote"], by=principal.subject)
        else:
            status = "verified" if decision == "edit" else status
            execute(conn, "update facts set status = :s, verified_by = :by, verified_at = now() where fact_id = :f",
                    s=status, by=principal.subject, f=fact_id)
        run = workflow.active_run(conn, claim_id)
        emit_new(conn, events.REVIEW_FACT_CONFIRMED, subject_ref=f"claim/{claim_id}",
                 correlation_id=run["correlation_id"] if run else f"review-{claim_id}-v{claim.claim_version}",
                 claim_id=claim_id, claim_version=claim.claim_version, fact_id=new_id, status=status,
                 run_id=run["run_id"] if run else None)
        audit(conn, actor=principal.subject, action=f"fact.{decision}", claim_id=claim_id, fact_id=fact_id,
              new_fact_id=new_id, name=fact["name"])
        return 200, {"fact_id": new_id, "replaces": fact_id if new_id != fact_id else None, "status": status}

    return _idempotent(principal, action, claim_id, action_id,
                       {"fact_id": fact_id, "decision": decision, "value": value}, apply)


# --- draft ---------------------------------------------------------------------------------------

def edit_draft(principal: Principal, claim_id: str, *, action_id: str, review_id: str, base_draft_sha256: str,
               draft: str) -> Response:
    authz.require_role(principal, authz.Role.ADJUSTER)

    def apply(conn: Connection, claim: Claim) -> Response:
        review = _current_review(conn, claim_id, review_id)
        if not review or review["status"] not in ("prepared", "approved"):
            return conflict("review_not_current", review_id=review_id)
        if review["draft_sha256"] != base_draft_sha256:
            return conflict("draft_changed", draft_sha256=review["draft_sha256"])
        if not draft.strip():
            return 422, {"error": "empty_draft"}
        if review["status"] == "approved" and not workflow.void_live_approval(
                conn, review, reason="draft_edited", actor=principal.subject, reopen=False):
            return conflict("writeback_in_progress", review_id=review_id)
        new_sha = workflow.sha256_text(draft)
        execute(conn, """update reviews set draft = :d, draft_sha256 = :s, status = 'prepared', edited_by = :by,
                         edited_at = now(), updated_at = now() where review_id = :r""",
                d=draft.strip(), s=new_sha, by=principal.subject, r=review_id)
        audit(conn, actor=principal.subject, action="review.draft_edited", claim_id=claim_id, review_id=review_id,
              from_sha256=review["draft_sha256"], draft_sha256=new_sha)
        run = workflow.get_run(conn, review["run_id"]) if review["run_id"] else None
        if run and run["status"] in workflow.ACTIVE:
            workflow.open_note_approval(conn, run, fetch_one(conn, "select * from reviews where review_id = :r", r=review_id))
        return 200, {"review_id": review_id, "draft_sha256": new_sha, "claim_version": review["claim_version"]}

    return _idempotent(principal, "review.edit_draft", claim_id, action_id,
                       {"review_id": review_id, "base": base_draft_sha256, "draft": draft}, apply)


# --- approval ------------------------------------------------------------------------------------

def approve(principal: Principal, claim_id: str, *, action_id: str, review_id: str, draft_sha256: str,
            claim_version: int) -> Response:
    def apply(conn: Connection, claim: Claim) -> Response:
        require_card_action(claim, principal, "review.approve_note")
        if not authz.can_approve(conn, principal, claim):
            raise authz.Forbidden(f"{principal.subject} may not approve {claim_id}")
        review = _current_review(conn, claim_id, review_id)
        if not review or review["status"] != "prepared":
            return conflict("review_not_current", review_id=review_id, status=review and review["status"])
        if workflow.sha256_text(review["draft"]) != review["draft_sha256"] or draft_sha256 != review["draft_sha256"]:
            return conflict("draft_changed", draft_sha256=review["draft_sha256"])
        if claim_version != review["claim_version"] or claim.claim_version != review["claim_version"]:
            return conflict("claim_version_changed", review_claim_version=review["claim_version"],
                            live_claim_version=claim.claim_version)
        run = workflow.get_run(conn, review["run_id"]) if review["run_id"] else None
        if not run or run["status"] != "waiting_human" or run["review_id"] != review_id:
            return conflict("run_not_awaiting_approval", run_status=run and run["status"])
        open_cps = {cp["kind"]: cp for cp in workflow.open_checkpoints(conn, run["run_id"])}
        if "fact_review" in open_cps:
            return conflict("facts_unconfirmed", fact_ids=open_cps["fact_review"]["payload_ref"].get("fact_ids", []))
        if "escalation" in open_cps:
            return conflict("escalated")

        approval_id = f"apr-{uuid.uuid4().hex[:16]}"
        operation_id = operation_id_for(review_id, draft_sha256, claim_version)
        execute(conn, """insert into approvals (approval_id, review_id, claim_id, approved_by, draft_sha256, claim_version,
                             run_id, operation_id, action_id)
                         values (:a, :r, :c, :by, :s, :v, :run, :op, :act)""",
                a=approval_id, r=review_id, c=claim_id, by=principal.subject, s=draft_sha256, v=claim_version,
                run=run["run_id"], op=operation_id, act=action_id)
        execute(conn, "update reviews set status = 'approved', updated_at = now() where review_id = :r", r=review_id)
        if "note_approval" in open_cps:
            workflow.close_checkpoint(conn, open_cps["note_approval"], status="resolved", resolved_by=principal.subject,
                                      resolution="approved")
        emit_new(conn, events.REVIEW_APPROVED, subject_ref=f"claim/{claim_id}", correlation_id=run["correlation_id"],
                 claim_id=claim_id, claim_version=claim_version, review_id=review_id, draft_sha256=draft_sha256,
                 operation_id=operation_id, approval_id=approval_id, run_id=run["run_id"])
        audit(conn, actor=principal.subject, action="review.approved", claim_id=claim_id, review_id=review_id,
              approval_id=approval_id, operation_id=operation_id, draft_sha256=draft_sha256, claim_version=claim_version)
        return 200, {"approval_id": approval_id, "operation_id": operation_id, "review_id": review_id,
                     "draft_sha256": draft_sha256, "claim_version": claim_version, "status": "approved"}

    return _idempotent(principal, "review.approve_note", claim_id, action_id,
                       {"review_id": review_id, "draft_sha256": draft_sha256, "claim_version": claim_version}, apply)


# --- evidence requests ---------------------------------------------------------------------------

def request_evidence(principal: Principal, claim_id: str, *, action_id: str, need: str) -> Response:
    """Record that the reviewer asked for an open item (a blocker or a missing fact) as a dated follow-up.
    `need` must be one of the current obligation's blockers or needs, so the widget can't invent requests."""
    authz.require_role(principal, authz.Role.ADJUSTER, authz.Role.SUPERVISOR)

    def apply(conn: Connection, claim: Claim) -> Response:
        require_card_action(claim, principal, "review.request_evidence")
        obligation = fetch_one(conn, """select blockers, needs from obligations
                                        where claim_id = :c and superseded_at is null""", c=claim_id)
        open_items = set((obligation or {}).get("blockers") or []) | set((obligation or {}).get("needs") or [])
        if need not in open_items:
            return conflict("not_an_open_item", need=need)
        due = clock.add_days(clock.today(), 1)
        followup_id = f"fu-{uuid.uuid4().hex[:12]}"
        execute(conn, """insert into followups (followup_id, claim_id, due, reason, created_by)
                         values (:id, :c, :due, :reason, :by)""",
                id=followup_id, c=claim_id, due=due, reason=f"evidence:{need}", by=principal.subject)
        run = workflow.active_run(conn, claim_id)
        emit_new(conn, events.REVIEW_EVIDENCE_REQUESTED, subject_ref=f"claim/{claim_id}",
                 correlation_id=run["correlation_id"] if run else f"review-{claim_id}-v{claim.claim_version}",
                 claim_id=claim_id, claim_version=claim.claim_version, need=need, followup_id=followup_id,
                 run_id=run["run_id"] if run else None)
        audit(conn, actor=principal.subject, action="review.evidence_requested", claim_id=claim_id, need=need,
              followup_id=followup_id)
        return 200, {"followup_id": followup_id, "need": need, "due": due.isoformat()}

    return _idempotent(principal, "review.request_evidence", claim_id, action_id, {"need": need}, apply)


def void_for_reassignment(conn: Connection, claim_id: str, *, actor: str) -> int:
    """Called when a claim changes owner: approvals that haven't started writing back are voided."""
    voided = 0
    for review in fetch_all(conn, "select * from reviews where claim_id = :c and status = 'approved'", c=claim_id):
        if workflow.void_live_approval(conn, review, reason="reassigned", actor=actor):
            voided += 1
    return voided


# --- read model ----------------------------------------------------------------------------------

def claim_detail(conn: Connection, principal: Principal, claim: Claim) -> dict[str, Any]:
    authz.require_claim_access(conn, principal, claim)
    c = claim.claim_id
    run = workflow.active_run(conn, c) or fetch_one(
        conn, "select * from review_run where claim_id = :c order by created_at desc limit 1", c=c)
    review = fetch_one(conn, """select review_id, run_id, status, claim_version, draft, draft_sha256, flags, ai_mode,
                                       obligation_id, edited_by, edited_at, prepared_at
                                from reviews where claim_id = :c and status in ('prepared', 'approved', 'written', 'writeback_failed')
                                order by prepared_at desc limit 1""", c=c)
    approval = fetch_one(conn, """select approval_id, approved_by, approved_at, draft_sha256, claim_version, operation_id
                                  from approvals where review_id = :r and voided_at is null""",
                         r=review["review_id"]) if review else None
    writeback = fetch_one(conn, """select operation_id, status, attempts, legacy_receipt, reconciled, last_error,
                                          next_attempt_at, confirmed_at
                                   from writeback_operations where review_id = :r order by created_at desc limit 1""",
                          r=review["review_id"]) if review else None
    return {
        "claim": claim.model_dump(mode="json"),
        "can_approve": authz.can_approve(conn, principal, claim),
        "run": run and {k: run[k] for k in ("run_id", "status", "current_step", "claim_version", "card_id", "card_sha",
                                             "mapper", "rule_pack_version", "budget_used", "error")},
        "steps": fetch_all(conn, """select step_id, attempt, status, model_tier, cache_hit, reused_from, finished_at
                                    from run_step where run_id = :r order by started_at, attempt""",
                           r=run["run_id"]) if run else [],
        "checkpoints": fetch_all(conn, """select checkpoint_id, kind, status, required_role, due_at, payload_ref,
                                                 resolved_by, resolution
                                          from checkpoint where run_id = :r order by created_at""",
                                 r=run["run_id"]) if run else [],
        "documents": fetch_all(conn, """select document_id, doc_type, status, pages, claim_version from documents
                                        where claim_id = :c order by document_id""", c=c),
        "facts": fetch_all(conn, """select fact_id, name, value, document_id, page, quote, status, source, confidence,
                                           verified_by from facts
                                    where claim_id = :c and superseded_at is null and status <> 'rejected'
                                    order by created_at""", c=c),
        "obligation": fetch_one(conn, """select obligation_id, rule_id, rule_version, branch, first_payment_due, needs,
                                                blockers, labels, provisional, mapper, claim_version, result
                                         from obligations where claim_id = :c and superseded_at is null""", c=c),
        "review": review,
        "approval": approval,
        "writeback": writeback,
    }
