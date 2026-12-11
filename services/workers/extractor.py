"""document.indexed -> grounded candidate facts with page citations -> review.fact.proposed."""
from __future__ import annotations

import logging

from sqlalchemy.engine import Connection

from claims_adapters import factory
from claims_core import cards, events, evidence
from claims_core.bus import IdempotentConsumer
from claims_core.db import fetch_all
from claims_core.events import EventEnvelope
from claims_core.logging import log
from claims_core.outbox import emit_new
from claims_core.workflow import save_extraction

logger = logging.getLogger("extractor")


class Extractor(IdempotentConsumer):
    name = "worker-extractor"
    event_types = [events.DOCUMENT_INDEXED]

    def handle(self, conn: Connection, event: EventEnvelope) -> None:
        claim = factory.legacy().get_claim(event.payload["claim_id"])
        document_id = event.payload["document_id"]
        try:
            wf_ctx = cards.workflow_context(claim.product_line)
        except KeyError:
            return
        rows = fetch_all(conn, """select page, string_agg(content, E'\n' order by chunk_index) as text
                                  from document_chunks where document_id = :d group by page order by page""", d=document_id)
        pages = [{"document_id": document_id, "page": r["page"], "text": r["text"]} for r in rows]
        result = evidence.extract(pages, wf_ctx)
        fact_ids = save_extraction(conn, claim, document_id, result)
        emit_new(conn, events.REVIEW_FACT_PROPOSED, subject_ref=f"claim/{claim.claim_id}",
                 correlation_id=event.correlation_id, claim_id=claim.claim_id, document_id=document_id,
                 claim_version=event.payload.get("claim_version"), fact_ids=fact_ids,
                 pages=sorted({f["page"] for f in result["facts"]}))
        log(logger, "facts proposed", document_id=document_id, accepted=len(result["facts"]),
            rejected=len(result["rejected"]), flags=len(result["flags"]))


def main() -> None:
    Extractor().run()
