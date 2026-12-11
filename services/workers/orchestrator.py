"""Review orchestrator: advances the per-claim run state machine (claims_core.workflow) on bus events.

Triggers advance the run; write-back events only move it between waiting_event and completed.
Failures roll back the whole step transaction (inbox row included), so the bus redelivers with backoff
and parks the message on the DLQ after MAX_ATTEMPTS.
"""
from __future__ import annotations

import logging

from sqlalchemy.engine import Connection

from claims_core import events, review, workflow
from claims_core.bus import IdempotentConsumer
from claims_core.events import EventEnvelope
from claims_core.logging import log

logger = logging.getLogger("orchestrator")

# Published by identity-authz when a supervisor reassigns a claim.
CLAIM_REASSIGNED = getattr(events, "CLAIM_REASSIGNED", "claim.reassigned")
TRIGGERS = (events.LEGACY_CLAIM_CREATED, events.LEGACY_DOCUMENT_ADDED, events.REVIEW_FACT_PROPOSED,
            events.REVIEW_FACT_CONFIRMED)


class Orchestrator(IdempotentConsumer):
    name = "worker-orchestrator"
    event_types = [*TRIGGERS, events.REVIEW_APPROVED, events.LEGACY_NOTE_UNCONFIRMED, events.LEGACY_NOTE_APPENDED,
                   CLAIM_REASSIGNED]

    def handle(self, conn: Connection, event: EventEnvelope) -> None:
        payload = event.payload
        if event.event_type in TRIGGERS:
            run = workflow.advance(conn, payload["claim_id"], trigger=event.event_type)
            if run:
                log(logger, "run advanced", claim_id=payload["claim_id"], run_id=run["run_id"],
                    status=run["status"], step=run["current_step"], trigger=event.event_type)
        elif event.event_type == events.REVIEW_APPROVED:
            workflow.on_approved(conn, payload.get("run_id"))
        elif event.event_type == events.LEGACY_NOTE_UNCONFIRMED:
            workflow.on_note_unconfirmed(conn, payload.get("run_id"))
        elif event.event_type == events.LEGACY_NOTE_APPENDED:
            workflow.on_note_appended(conn, payload.get("run_id"))
        elif event.event_type == CLAIM_REASSIGNED:
            voided = review.void_for_reassignment(conn, payload["claim_id"], actor="svc:workflow")
            log(logger, "approvals voided on reassignment", claim_id=payload["claim_id"], voided=voided)


def main() -> None:
    Orchestrator().run()
