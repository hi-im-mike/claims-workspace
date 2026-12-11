"""Event envelope and catalog. Names follow docs/events.md."""
from __future__ import annotations

import uuid
from datetime import datetime
from typing import Any

from pydantic import BaseModel, Field

from . import clock
from .config import get_settings

LEGACY_CLAIM_CREATED = "legacy.claim.created"
LEGACY_DOCUMENT_ADDED = "legacy.document.added"
DOCUMENT_INDEXED = "document.indexed"
REVIEW_FACT_PROPOSED = "review.fact.proposed"
OBLIGATION_CALCULATED = "obligation.calculated"
REVIEW_PREPARED = "review.prepared"
REVIEW_APPROVED = "review.approved"
LEGACY_NOTE_APPENDED = "legacy.note.appended"
LEGACY_NOTE_UNCONFIRMED = "legacy.note.unconfirmed"
FABRIC_REFRESH_COMPLETED = "fabric.refresh.completed"
RISK_SCORE_SHADOW_COMPUTED = "risk_score.shadow.computed"
SCORECARD_SNAPSHOT_PUBLISHED = "scorecard.snapshot.published"
INTAKE_ITEM_RECEIVED = "intake.item.received"
INTAKE_ITEM_CLASSIFIED = "intake.item.classified"
REVIEW_FACT_CONFIRMED = "review.fact.confirmed"
CHECKPOINT_OPENED = "checkpoint.opened"
CHECKPOINT_RESOLVED = "checkpoint.resolved"
RULE_PACK_PUBLISHED = "rule_pack.published"
CLAIM_REASSIGNED = "claim.reassigned"
CLAIM_ACCESS_GRANTED = "claim.access.granted"
REVIEW_EVIDENCE_REQUESTED = "review.evidence.requested"

CATALOG = [
    LEGACY_CLAIM_CREATED, LEGACY_DOCUMENT_ADDED, DOCUMENT_INDEXED, REVIEW_FACT_PROPOSED,
    OBLIGATION_CALCULATED, REVIEW_PREPARED, REVIEW_APPROVED, LEGACY_NOTE_APPENDED,
    LEGACY_NOTE_UNCONFIRMED, FABRIC_REFRESH_COMPLETED, RISK_SCORE_SHADOW_COMPUTED,
    SCORECARD_SNAPSHOT_PUBLISHED, INTAKE_ITEM_RECEIVED, INTAKE_ITEM_CLASSIFIED, REVIEW_FACT_CONFIRMED,
    CHECKPOINT_OPENED, CHECKPOINT_RESOLVED, RULE_PACK_PUBLISHED,
    CLAIM_REASSIGNED, CLAIM_ACCESS_GRANTED,
    REVIEW_EVIDENCE_REQUESTED,
]

APPEND_CLAIM_NOTE = "append_claim_note"

# Payload keys allowed on the wire. Queues carry references, never claim text.
REFERENCE_KEYS = {
    "claim_id", "claim_version", "document_id", "document_version", "page", "pages", "review_id",
    "fact_ids", "obligation_id", "rule_id", "rule_version", "first_payment_due", "branch",
    "blockers", "needs", "draft_sha256", "operation_id", "legacy_receipt", "reconciled",
    "source_through", "run_id", "model_version", "period_end", "on_time", "due", "intake_id",
    "source", "product_line", "matched_claim_id", "classification", "attempt", "labels",
    "legacy_cursor", "rows_loaded", "chunks", "status", "score_band", "provisional", "mapper",
    "tier", "escalated", "checkpoint_id", "kind", "run_id", "pack_version", "sha256", "fact_id",
    # review-writeback
    "approval_id", "reason", "resolution", "step_id",
    # intake
    "confidence", "attachment_count", "routed_to",
    # rules authoring
    "effective_from", "effective_to", "changeset_id",
    # workbench UI
    "followup_id", "need",
}


class EventEnvelope(BaseModel):
    event_id: str = Field(default_factory=lambda: f"evt-{uuid.uuid4().hex[:20]}")
    event_type: str
    schema_version: int = 1
    occurred_at: datetime = Field(default_factory=clock.now)
    correlation_id: str
    tenant_id: str = Field(default_factory=lambda: get_settings().tenant_id)
    subject_ref: str
    payload: dict[str, Any] = Field(default_factory=dict)

    def model_post_init(self, __context: Any) -> None:
        unknown = set(self.payload) - REFERENCE_KEYS
        if unknown:
            raise ValueError(f"payload keys not allowed on the wire: {sorted(unknown)}")


def new_event(event_type: str, *, subject_ref: str, correlation_id: str, **payload: Any) -> EventEnvelope:
    return EventEnvelope(
        event_type=event_type,
        subject_ref=subject_ref,
        correlation_id=correlation_id,
        payload=payload,
    )
