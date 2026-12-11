"""Transactional outbox.

Producers call `emit(conn, event)` inside the same transaction as their state change. The
outbox-relay publishes unsent rows to RabbitMQ. The outbox doubles as the ordered event log that the
SSE stream and the warehouse ETL read.
"""
from __future__ import annotations

from typing import Any

from sqlalchemy.engine import Connection

from .db import as_json, execute, fetch_all
from .events import EventEnvelope, new_event


def emit(conn: Connection, event: EventEnvelope) -> EventEnvelope:
    execute(
        conn,
        """
        insert into outbox (event_id, event_type, subject_ref, correlation_id, envelope)
        values (:event_id, :event_type, :subject_ref, :correlation_id, cast(:envelope as jsonb))
        on conflict (event_id) do nothing
        """,
        event_id=event.event_id, event_type=event.event_type, subject_ref=event.subject_ref,
        correlation_id=event.correlation_id, envelope=event.model_dump_json(),
    )
    return event


def emit_new(conn: Connection, event_type: str, *, subject_ref: str, correlation_id: str, **payload: Any) -> EventEnvelope:
    return emit(conn, new_event(event_type, subject_ref=subject_ref, correlation_id=correlation_id, **payload))


def claim_unpublished(conn: Connection, limit: int = 100) -> list[dict[str, Any]]:
    return fetch_all(
        conn,
        """
        select id, event_id, event_type, envelope from outbox
        where published_at is null order by id limit :limit for update skip locked
        """,
        limit=limit,
    )


def mark_published(conn: Connection, ids: list[int]) -> None:
    if ids:
        execute(conn, "update outbox set published_at = now() where id = any(:ids)", ids=ids)


def events_after(conn: Connection, after_id: int, limit: int = 200) -> list[dict[str, Any]]:
    return fetch_all(
        conn,
        "select id, envelope from outbox where id > :after order by id limit :limit",
        after=after_id, limit=limit,
    )


__all__ = ["emit", "emit_new", "claim_unpublished", "mark_published", "events_after", "as_json"]
