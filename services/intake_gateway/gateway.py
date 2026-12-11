"""Poll every enabled intake source, store new items, classify them and emit routing events.

Per source and poll, the new items, their `intake.item.received` events and the advanced cursor are
written in one transaction, so a crash re-reads the same window and the unique (source, external_id)
key absorbs the repeat. Classification runs per item under a row lock (`skip locked`, so replicas
don't collide) and commits the routing decision with its `intake.item.classified` event. When the
legacy system is unreachable the item stays `received` and is retried; after MAX_ATTEMPTS failures
it goes to triage.
"""
from __future__ import annotations

import hashlib
import logging
import time
from typing import Any

from claims_adapters import factory
from claims_adapters.intake import registry
from claims_core import events
from claims_core.config import get_settings
from claims_core.db import as_json, engine, execute, fetch_one, tx
from claims_core.logging import log
from claims_core.models import IntakeItem
from claims_core.outbox import emit_new
from claims_core.ports import IntakeSourcePort

from .classify import Classification, classify

logger = logging.getLogger("intake")
MAX_ATTEMPTS = 5


def intake_id_for(source: str, external_id: str) -> str:
    return "int-" + hashlib.sha256(f"{source}\x1f{external_id}".encode()).hexdigest()[:20]


def ingest(source: str, items: list[IntakeItem], cursor: str | None) -> list[str]:
    created = []
    with tx() as conn:
        for item in items:
            intake_id = intake_id_for(source, item.external_id)
            inserted = execute(
                conn,
                """insert into intake_items (intake_id, source, external_id, received_at, sender, subject, body,
                                             attachments, thread_ref)
                   values (:i, :s, :e, :r, :f, :subj, :b, cast(:a as jsonb), :t)
                   on conflict (source, external_id) do nothing""",
                i=intake_id, s=source, e=item.external_id, r=item.received_at, f=item.sender, subj=item.subject,
                b=item.body, a=as_json([a.model_dump() for a in item.attachments]), t=item.thread_ref,
            )
            if inserted:
                emit_new(conn, events.INTAKE_ITEM_RECEIVED, subject_ref=f"intake/{intake_id}",
                         correlation_id=intake_id, intake_id=intake_id, source=source,
                         attachment_count=len(item.attachments))
                created.append(intake_id)
        execute(
            conn,
            """insert into intake_cursors (source, cursor, updated_at) values (:s, :c, now())
               on conflict (source) do update set cursor = excluded.cursor, updated_at = now()""",
            s=source, c=cursor,
        )
    return created


def poll_source(source: IntakeSourcePort) -> list[str]:
    with engine().connect() as conn:
        row = fetch_one(conn, "select cursor from intake_cursors where source = :s", s=source.name)
    items, cursor = source.poll(row["cursor"] if row else None)
    created = ingest(source.name, items, cursor)
    if items:
        log(logger, "intake polled", source=source.name, fetched=len(items), new=len(created))
    return created


def record_route(conn: Any, intake_id: str, source: str, result: Classification, *, by: str) -> None:
    execute(
        conn,
        """update intake_items set status = :st, product_line = :pl, matched_claim_id = :m, routed_to = :rt,
                  classification = cast(:c as jsonb), classified_at = now(), classified_by = :by, last_error = null
           where intake_id = :i""",
        st=result.status, pl=result.product_line, m=result.matched_claim_id, rt=result.routed_to,
        c=as_json(result.detail()), by=by, i=intake_id,
    )
    subject = f"claim/{result.matched_claim_id}" if result.matched_claim_id else f"intake/{intake_id}"
    emit_new(conn, events.INTAKE_ITEM_CLASSIFIED, subject_ref=subject, correlation_id=intake_id,
             intake_id=intake_id, source=source, status=result.status, product_line=result.product_line,
             matched_claim_id=result.matched_claim_id, classification=result.method,
             confidence=result.confidence, routed_to=result.routed_to)


def classify_next(sources: list[str]) -> str | None:
    """Classify the oldest unclassified item from `sources`. Returns its intake_id, or None when none is left."""
    settings = get_settings()
    deferred = None
    with tx() as conn:
        row = fetch_one(
            conn,
            """select intake_id, source, subject, body, attachments, attempts from intake_items
               where status = 'received' and source = any(:sources)
               order by received_at, intake_id limit 1 for update skip locked""",
            sources=sources,
        )
        if row is None:
            return None
        try:
            result = classify(row, legacy=factory.legacy(), chat=factory.chat_model(),
                              min_confidence=settings.intake_min_confidence)
        except Exception as exc:
            attempts = row["attempts"] + 1
            execute(conn, "update intake_items set attempts = :a, last_error = :e where intake_id = :i",
                    a=attempts, e=type(exc).__name__, i=row["intake_id"])
            if attempts < MAX_ATTEMPTS:
                deferred = exc
            else:
                result = Classification(status="triage", method="none", routed_to="triage",
                                        reason=f"classification failed: {type(exc).__name__}")
        if deferred is None:
            record_route(conn, row["intake_id"], row["source"], result, by="intake-gateway")
    if deferred is not None:
        log(logger, "intake classification deferred", intake_id=row["intake_id"], error=type(deferred).__name__)
        raise RetryLater(row["intake_id"]) from deferred
    log(logger, "intake classified", intake_id=row["intake_id"], status=result.status, method=result.method,
        product_line=result.product_line, matched_claim_id=result.matched_claim_id)
    return row["intake_id"]


class RetryLater(Exception):
    """The item could not be classified now; it stays queued."""


def classify_pending(sources: list[str], limit: int = 50) -> int:
    done = 0
    for _ in range(limit):
        try:
            if classify_next(sources) is None:
                break
        except RetryLater:
            break
        done += 1
    return done


def build_sources() -> list[IntakeSourcePort]:
    settings = get_settings()
    sources = []
    for name in settings.enabled_intake_sources:
        try:
            sources.append(registry.build(name, settings))
        except Exception as exc:
            logger.error("intake source disabled", extra={"fields": {"source": name, "error": str(exc)}})
    return sources


def run_once(sources: list[IntakeSourcePort]) -> dict[str, int]:
    stats = {"new": 0, "classified": 0, "errors": 0}
    for source in sources:
        try:
            stats["new"] += len(poll_source(source))
        except Exception as exc:
            stats["errors"] += 1
            log(logger, "intake poll failed", source=source.name, error=type(exc).__name__)
    stats["classified"] = classify_pending([s.name for s in sources])
    return stats


def main() -> None:
    settings = get_settings()
    sources = build_sources()
    log(logger, "intake gateway started", sources=[s.name for s in sources])
    while True:
        run_once(sources)
        time.sleep(settings.intake_poll_seconds)
