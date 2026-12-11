"""legacy.document.added -> OCR, chunk, embed, store with claim and client scope -> document.indexed."""
from __future__ import annotations

import logging
import re

from sqlalchemy.engine import Connection

from claims_adapters import factory
from claims_core import events
from claims_core.bus import IdempotentConsumer
from claims_core.db import execute
from claims_core.events import EventEnvelope
from claims_core.logging import log
from claims_core.outbox import emit_new
from claims_core.search import vector_literal

logger = logging.getLogger("indexer")
MAX_CHARS = 700


def chunk(text: str) -> list[str]:
    paragraphs = [p.strip() for p in re.split(r"\n\s*\n", text) if p.strip()]
    chunks, current = [], ""
    for para in paragraphs or [text.strip()]:
        if current and len(current) + len(para) + 1 > MAX_CHARS:
            chunks.append(current)
            current = ""
        current = f"{current}\n{para}".strip()
    if current:
        chunks.append(current)
    return chunks or [""]


class Indexer(IdempotentConsumer):
    name = "worker-indexer"
    event_types = [events.LEGACY_DOCUMENT_ADDED]

    def process(self, event: EventEnvelope) -> bool:
        # Dedupe before OCR and embeddings: a redelivered event must not redo the work or touch document status.
        if self.already_processed(event):
            return False
        document_id, claim_id = event.payload["document_id"], event.payload["claim_id"]
        legacy = factory.legacy()
        claim = legacy.get_claim(claim_id)
        doc = next(d for d in legacy.list_documents(claim_id) if d.document_id == document_id)
        pages = factory.ocr().extract(legacy.get_document(document_id), doc.content_type)
        pieces = [(p.page, i, text) for p in pages for i, text in enumerate(chunk(p.text))]
        vectors = factory.embeddings().embed([t for _, _, t in pieces])
        self.indexed = (claim, doc, pages, pieces, vectors)
        return super().process(event)

    def handle(self, conn: Connection, event: EventEnvelope) -> None:
        claim, doc, pages, pieces, vectors = self.indexed
        execute(conn, """insert into documents (document_id, claim_id, client_id, doc_type, filename, claim_version, status)
                         values (:d, :c, :cl, :t, :f, :v, 'indexing')
                         on conflict (document_id) do update set status = 'indexing'""",
                d=doc.document_id, c=claim.claim_id, cl=claim.client_id, t=doc.doc_type, f=doc.filename,
                v=doc.claim_version)
        execute(conn, "delete from document_chunks where document_id = :d", d=doc.document_id)
        for (page, idx, text), vec in zip(pieces, vectors):
            execute(conn, """insert into document_chunks (document_id, claim_id, client_id, page, chunk_index, content, embedding)
                             values (:d, :c, :cl, :p, :i, :t, cast(:e as vector))""",
                    d=doc.document_id, c=claim.claim_id, cl=claim.client_id, p=page, i=idx, t=text, e=vector_literal(vec))
        execute(conn, "update documents set status = 'indexed', pages = :n, indexed_at = now() where document_id = :d",
                n=len(pages), d=doc.document_id)
        emit_new(conn, events.DOCUMENT_INDEXED, subject_ref=f"claim/{claim.claim_id}",
                 correlation_id=event.correlation_id, claim_id=claim.claim_id, document_id=doc.document_id,
                 claim_version=doc.claim_version, pages=len(pages), chunks=len(pieces))
        log(logger, "document indexed", document_id=doc.document_id, pages=len(pages), chunks=len(pieces))


def main() -> None:
    Indexer().run()
