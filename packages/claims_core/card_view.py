"""Card view model: the versioned JSON a card widget renders (plan 6.4, view.schema.json).

`build` reads the run, review, facts, obligation, approvals and write-back for one claim and projects them
for one audience. It always re-checks claim access first, so the stream and every tools/call see a live
reassignment or an expired grant.

The projection is computed on read rather than stored, so it can't drift from the tables it summarizes.
`view_version` is the newest outbox id for the claim's subject: every state change that matters to the card
commits an outbox event in the same transaction, the ids come from one sequence, and the card stream can use
them as SSE ids for `Last-Event-ID` resume.

`project` is pure (dicts in, dict out) so the state mapping is unit-tested without a database.
"""
from __future__ import annotations

from datetime import date, datetime, timezone
from typing import Any

from sqlalchemy.engine import Connection

from . import authz, cards, workflow
from .config import get_settings
from .db import fetch_all, fetch_one
from .models import Claim
from .ports import Principal

AUDIENCES = ("workbench", "teams")

ACTION_LABELS = {
    "card.get_view": "Refresh",
    "card.expand": "Open review",
    "card.open_in_workbench": "Open in workbench",
    "card.open_document": "Preview page",
    "review.confirm_fact": "Confirm facts",
    "review.edit_fact": "Correct a fact",
    "review.edit_draft": "Save note",
    "review.request_evidence": "Request evidence",
    "review.approve_note": "Approve note",
}
NEED_LABELS = {"employer_payroll_pending": "Request payroll", "employer_payroll": "Request payroll"}
FLAG_MESSAGES = {
    "embedded_instructions": "A document contains instruction-like text. It was treated as evidence only and nothing in it was acted on.",
    "conflicting_evidence": "Documents disagree on a fact. Check the citations before confirming.",
}
STEP_LABELS = {
    "await_documents": "Waiting for documents", "extract_facts": "Extracting facts", "map_facts": "Mapping facts",
    "calculate_obligation": "Calculating the deadline", "draft_note": "Drafting the note",
}


def view_version(conn: Connection, claim_id: str) -> int:
    row = fetch_one(conn, "select coalesce(max(id), 0) as v from outbox where subject_ref = :s", s=f"claim/{claim_id}")
    return int(row["v"]) if row else 0


def latest_run(conn: Connection, claim_id: str) -> dict[str, Any] | None:
    return workflow.active_run(conn, claim_id) or fetch_one(
        conn, "select * from review_run where claim_id = :c order by created_at desc limit 1", c=claim_id)


def _iso(value: Any) -> Any:
    return value.isoformat() if isinstance(value, (date, datetime)) else value


def _need_label(code: str) -> str:
    if code in NEED_LABELS:
        return NEED_LABELS[code]
    if "_through_" in code:
        return "Request " + code.split("_through_")[0].replace("_", " ") + " evidence"
    return "Request " + code.replace("_pending", "").replace("_", " ")


def gather(conn: Connection, claim: Claim, run: dict[str, Any] | None) -> dict[str, Any]:
    """Everything `project` needs for one claim, read in one connection."""
    c = claim.claim_id
    review = fetch_one(conn, """select review_id, run_id, status, claim_version, draft, draft_sha256, flags
                                from reviews where claim_id = :c
                                  and status in ('prepared', 'approved', 'written', 'writeback_failed')
                                order by prepared_at desc limit 1""", c=c)
    approvals = fetch_all(conn, """select approval_id, approved_by, approved_at, voided_at, void_reason, claim_version
                                   from approvals where review_id = :r order by approved_at desc""",
                          r=review["review_id"]) if review else []
    writeback = fetch_one(conn, """select operation_id, status, legacy_receipt, reconciled, last_error, confirmed_at
                                   from writeback_operations where review_id = :r order by created_at desc limit 1""",
                          r=review["review_id"]) if review else None
    return {
        "run": run,
        "checkpoints": workflow.open_checkpoints(conn, run["run_id"]) if run else [],
        "facts": [f for f in workflow.current_facts(conn, c) if not f["name"].startswith("flag:") and f["status"] != "flag"],
        "flags": workflow.flags_for(conn, c),
        "obligation": fetch_one(conn, """select rule_id, rule_version, branch, first_payment_due, needs, blockers, labels,
                                                provisional from obligations where claim_id = :c and superseded_at is null""", c=c),
        "review": review,
        "approval": next((a for a in approvals if a["voided_at"] is None), None),
        "voided": next((a for a in approvals if a["voided_at"] is not None), None),
        "writeback": writeback,
        "pending_documents": fetch_one(conn, """select count(*) as n from documents
                                                 where claim_id = :c and status not in ('indexed', 'failed')""", c=c)["n"],
        "followups": fetch_all(conn, """select reason, due, created_at from followups where claim_id = :c
                                        and reason like 'evidence:%' order by created_at desc""", c=c),
        "view_version": view_version(conn, c),
    }


def _voided(data: dict[str, Any]) -> bool:
    """The current draft had an approval that was voided and hasn't been approved again."""
    review = data["review"]
    return bool(review and review["status"] == "prepared" and data["voided"] and not data["approval"])


def _status(claim: Claim, data: dict[str, Any]) -> dict[str, Any]:
    run, review, wb = data["run"], data["review"], data["writeback"]
    open_kinds = {cp["kind"]: cp for cp in data["checkpoints"]}
    label = f"{claim.claim_id} v{(review or {}).get('claim_version', claim.claim_version)}"
    if run is None:
        return {"state": "empty", "tone": "default", "message": "No review has started for this claim yet"}
    if wb and wb["status"] == "appended" or review and review["status"] == "written":
        receipt = (wb or {}).get("legacy_receipt")
        return {"state": "success", "tone": "good",
                "message": f"Written to legacy for {label}" + (f", receipt {receipt}" if receipt else "")}
    if review and review["status"] == "writeback_failed" or wb and wb["status"] == "failed":
        return {"state": "error", "tone": "attention", "recovery_action": "card.get_view",
                "message": "Write-back failed. Operations has been alerted; the note was not added to the claim."}
    if wb and wb["status"] in ("unconfirmed", "in_flight") and data["approval"]:
        return {"state": "success", "tone": "warning",
                "message": f"Note approved for {label}. Confirming the legacy write by operation ID."}
    if data["approval"] and review and review["status"] == "approved":
        return {"state": "success", "tone": "good", "message": f"Note approved for {label}, sent for write-back"}
    if _voided(data):
        why = {"draft_edited": "the note was edited", "reassigned": "the claim was reassigned",
               "redrafted": "a new draft replaced it"}.get(data["voided"]["void_reason"] or "", "the claim changed")
        return {"state": "ready", "tone": "warning", "message": f"Approval voided because {why}. Review and approve again."}
    if run["status"] == "failed":
        return {"state": "error", "tone": "attention", "recovery_action": "card.get_view",
                "message": "The review run stopped with an error. It restarts on the next claim update."}
    if "escalation" in open_kinds:
        return {"state": "ready", "tone": "warning", "message": "Escalated to a supervisor before this review can continue"}
    if run["status"] in ("pending", "running", "waiting_event") and not review:
        if data["pending_documents"]:
            n = data["pending_documents"]
            return {"state": "empty", "tone": "default",
                    "message": f"Waiting for OCR on {n} new document{'s' if n != 1 else ''}"}
        step = STEP_LABELS.get(run["current_step"] or "", "Preparing the review")
        return {"state": "empty", "tone": "default", "message": f"{step}. The card updates when it's ready."}
    if run["status"] == "waiting_event" and run["current_step"] == "await_documents":
        n = data["pending_documents"]
        return {"state": "ready", "tone": "default",
                "message": f"Waiting for OCR on {n} new document{'s' if n != 1 else ''}" if n else "Waiting for new documents"}
    if "fact_review" in open_kinds:
        n = len(open_kinds["fact_review"]["payload_ref"].get("fact_ids", []))
        return {"state": "ready", "tone": "warning",
                "message": f"Confirm {n} proposed fact{'s' if n != 1 else ''} before approving the note"}
    if not data["facts"] and not review:
        return {"state": "empty", "tone": "default", "message": "No facts proposed yet"}
    return {"state": "ready"}


def _approve_action(principal_can_approve: bool, data: dict[str, Any], claim: Claim) -> dict[str, Any]:
    review, run = data["review"], data["run"]
    open_kinds = {cp["kind"] for cp in data["checkpoints"]}
    action: dict[str, Any] = {"key": "review.approve_note", "label": ACTION_LABELS["review.approve_note"], "enabled": False}
    if not review:
        action["reason"] = "No draft note yet"
    elif review["status"] == "written":
        action["reason"] = "Already written to the claim"
    elif review["status"] == "approved":
        action["reason"] = "Already approved"
    elif review["status"] != "prepared":
        action["reason"] = "This draft can't be approved"
    elif not principal_can_approve:
        action["reason"] = "Only the assigned adjuster can approve"
    elif "fact_review" in open_kinds:
        action["reason"] = "Confirm facts first"
    elif "escalation" in open_kinds:
        action["reason"] = "Waiting for a supervisor"
    elif review["claim_version"] != claim.claim_version:
        action["reason"] = "The claim changed; the review is updating"
    elif not run or run["status"] != "waiting_human" or "note_approval" not in open_kinds:
        action["reason"] = "The review is still updating"
    else:
        action["enabled"] = True
    if review:
        action["args"] = {"review_id": review["review_id"], "draft_sha256": review["draft_sha256"],
                          "claim_version": review["claim_version"]}
        action["confirm_summary"] = (f"Append this note to claim {claim.claim_id} at claim version {review['claim_version']}. "
                                     "Approval binds this exact text; any later edit voids it.")
    return action


def _actions(desc: dict[str, Any], data: dict[str, Any], claim: Claim, *, role: str, can_approve: bool,
             audience: str, full: bool) -> list[dict[str, Any]]:
    roles = desc.get("action_roles") or {}
    review, ob = data["review"], data["obligation"] or {}
    proposed = [f for f in data["facts"] if f["status"] == "proposed" and f["source"] != "adjuster"]
    requested = {fu["reason"].split(":", 1)[1]: fu for fu in data["followups"]}
    out: list[dict[str, Any]] = []
    for key in desc["actions"]:
        label = ACTION_LABELS.get(key, key)
        if key == "card.expand" and audience != "workbench":
            continue
        if key == "card.open_in_workbench" and audience == "workbench":
            continue
        if key in ("card.open_document",) and not full:
            continue
        if key == "review.approve_note":
            a = _approve_action(can_approve, data, claim)
        elif key == "review.confirm_fact":
            a = {"key": key, "label": label, "enabled": bool(proposed), "args": {"fact_ids": [f["fact_id"] for f in proposed]}}
            if not proposed:
                a["reason"] = "All facts are confirmed" if data["facts"] else "No facts proposed yet"
        elif key == "review.edit_fact":
            a = {"key": key, "label": label, "enabled": bool(data["facts"])}
            if not data["facts"]:
                a["reason"] = "No facts proposed yet"
        elif key == "review.edit_draft":
            editable = bool(review and review["status"] in ("prepared", "approved"))
            a = {"key": key, "label": label, "enabled": editable}
            if review:
                a["args"] = {"review_id": review["review_id"], "base_draft_sha256": review["draft_sha256"]}
            if not editable:
                a["reason"] = "No draft to edit" if not review else "The note is already being written"
        elif key == "review.request_evidence":
            items = list(ob.get("blockers") or []) + list(ob.get("needs") or [])
            todo = [i for i in items if i not in requested]
            if todo:
                a = {"key": key, "label": _need_label(todo[0]), "enabled": True, "args": {"need": todo[0]}}
            else:
                a = {"key": key, "label": _need_label(items[0]) if items else label, "enabled": False,
                     "reason": (f"Requested, follow-up due {requested[items[0]]['due'].strftime('%b %-d')}"
                                if items else "Nothing outstanding to request")}
        else:
            a = {"key": key, "label": label, "enabled": True}
        allowed = roles.get(key)
        if a["enabled"] and allowed and role not in allowed:
            a["enabled"] = False
            a["reason"] = "Your role can view this card but not act on it"
        out.append(a)
    return out


def project(claim: Claim, data: dict[str, Any], desc: dict[str, Any], *, title: str, fact_labels: dict[str, str],
            audience: str, role: str, can_approve: bool, open_link: str | None = None,
            now: datetime | None = None) -> dict[str, Any]:
    full = desc.get("view") != "summary"
    ob = data["obligation"]
    review = data["review"]
    facts = []
    for f in data["facts"]:
        status = "verified" if f["status"] == "verified" else "edited" if f["status"] == "edited" else \
            "rejected" if f["status"] == "rejected" else "verified" if f["source"] == "adjuster" else "proposed"
        item: dict[str, Any] = {"fact_id": f["fact_id"], "name": f["name"], "label": fact_labels.get(f["name"]) or f["name"].replace("_", " ").capitalize(),
                                "value": _iso(f["value"]), "status": status}
        if full and f.get("document_id"):
            item["citation"] = {k: v for k, v in (("document_id", f["document_id"]), ("page", f.get("page")),
                                                  ("quote", f.get("quote"))) if v is not None}
        facts.append(item)
    view: dict[str, Any] = {
        "view_version": data["view_version"],
        "audience": audience,
        "updated_at": (now or datetime.now(timezone.utc)).isoformat(),
        "card": {"card_id": desc["card_id"], "card_sha": desc["card_sha"], "title": title,
                 "params": desc.get("params") or {}, "primary_actions": desc.get("primary_actions") or {},
                 "confirm": desc.get("confirm") or []},
        "claim": {"claim_id": claim.claim_id, "claim_version": claim.claim_version,
                  "label": f"{claim.claimant} · {claim.claim_id}" if full else claim.claim_id},
        "status": _status(claim, data),
        "facts": facts,
        "flags": [{"name": fl["name"].removeprefix("flag:"),
                   "message": FLAG_MESSAGES.get(fl["name"].removeprefix("flag:"), "A document was flagged for review.")}
                  for fl in data["flags"]],
        "actions": _actions(desc, data, claim, role=role, can_approve=can_approve, audience=audience, full=full),
    }
    if ob:
        view["obligation"] = {
            "label": (desc.get("params") or {}).get("obligation_label", "Due"),
            "due": _iso(ob["first_payment_due"]), "outcome": ob.get("branch"), "rule_id": ob.get("rule_id"),
            "rule_version": ob.get("rule_version"), "provisional": bool(ob.get("provisional")),
            "blockers": list(ob.get("blockers") or []), "needs": list(ob.get("needs") or []),
            "labels": list(ob.get("labels") or []),
        }
    if review:
        status = "voided" if _voided(data) else \
            {"prepared": "prepared", "approved": "approved", "written": "written"}.get(review["status"], "approved")
        view["draft"] = {"draft_sha256": review["draft_sha256"], "claim_version": review["claim_version"], "status": status}
        if full:
            view["draft"]["text"] = review["draft"]
    if open_link:
        view["open_link"] = open_link
    return view


def describe_for(claim: Claim, run: dict[str, Any], audience: str) -> tuple[Any, dict[str, Any]]:
    resolved = workflow.resolved_card(claim, run["workflow_id"])
    if resolved is None:
        raise KeyError(f"no resolved card for {claim.product_line}.{run['workflow_id']}")
    return resolved, cards.describe(resolved, audience)


def build(conn: Connection, principal: Principal, claim: Claim, run: dict[str, Any] | None, *,
          audience: str = "workbench") -> dict[str, Any]:
    if audience not in AUDIENCES:
        raise authz.Forbidden(f"unknown audience {audience}")
    authz.require_claim_access(conn, principal, claim)
    run = run or latest_run(conn, claim.claim_id)
    if run is None:
        raise KeyError(f"{claim.claim_id} has no review run")
    resolved, desc = describe_for(claim, run, audience)
    data = gather(conn, claim, run)
    title = (desc.get("params") or {}).get("title") or resolved.card.name
    labels = {f.name: f.label for f in resolved.card.facts if f.label}
    link = f"{get_settings().workbench_public_url.rstrip('/')}/#/claims/{claim.claim_id}"
    return project(claim, data, desc, title=title, fact_labels=labels, audience=audience, role=principal.role,
                   can_approve=authz.can_approve(conn, principal, claim), open_link=link)
