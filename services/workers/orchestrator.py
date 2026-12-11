"""New claims and new facts -> rules -> obligation.calculated -> review.prepared."""
from __future__ import annotations

from sqlalchemy.engine import Connection

from claims_core import events
from claims_core.bus import IdempotentConsumer
from claims_core.events import EventEnvelope
from claims_core.workflow import prepare_review


class Orchestrator(IdempotentConsumer):
    name = "worker-orchestrator"
    event_types = [events.LEGACY_CLAIM_CREATED, events.REVIEW_FACT_PROPOSED]

    def handle(self, conn: Connection, event: EventEnvelope) -> None:
        prepare_review(conn, event.payload["claim_id"], reason=event.event_type)


def main() -> None:
    Orchestrator().run()
