"""Write-back: review.approved -> append_claim_note on legacy, with a stable operation_id.

The consumer records a `writeback_operations` row per approval (idempotent on operation_id). A sweeper
claims due operations one at a time (`for update skip locked`) and, on every attempt, first reconciles
by searching legacy for a note carrying the operation_id: the legacy system doesn't dedupe on EXT_REF,
so a blind retry after a timeout would write the note twice.

Outcomes per attempt:
- note found by reconcile, or receipt returned -> appended, `legacy.note.appended` (reconciled flag set)
- timeout or transport error after the request may have left -> unconfirmed, `legacy.note.unconfirmed`,
  retried after WRITEBACK_RECONCILE_GRACE_SECONDS with backoff (reconcile first)
- circuit open -> deferred without an attempt on legacy
- approval voided, draft changed or live claim_version moved on -> cancelled, never written
- vendor business error or MAX_ATTEMPTS exhausted -> failed, run escalated to a supervisor checkpoint
"""
from __future__ import annotations

import logging
import random
import threading
import time
from typing import Any

from sqlalchemy.engine import Connection

from claims_adapters import factory
from claims_adapters.resilience import CircuitOpen
from claims_core import events, workflow
from claims_core.bus import IdempotentConsumer
from claims_core.config import get_settings
from claims_core.db import audit, execute, fetch_one, tx
from claims_core.events import EventEnvelope
from claims_core.logging import log
from claims_core.outbox import emit_new
from claims_core.ports import LegacyError, LegacyUnavailable, LegacyWriteUnconfirmed

logger = logging.getLogger("writeback")
MAX_ATTEMPTS = 6
STALE_CLAIM_SECONDS = 60


def enqueue(conn: Connection, payload: dict[str, Any]) -> None:
    execute(conn, """insert into writeback_operations (operation_id, review_id, approval_id, claim_id, claim_version,
                         draft_sha256, run_id)
                     values (:op, :r, :a, :c, :v, :s, :run) on conflict (operation_id) do nothing""",
            op=payload["operation_id"], r=payload["review_id"], a=payload["approval_id"], c=payload["claim_id"],
            v=payload["claim_version"], s=payload["draft_sha256"], run=payload.get("run_id"))


def claim_next() -> dict[str, Any] | None:
    with tx() as conn:
        return fetch_one(conn, f"""
            update writeback_operations set status = 'in_flight', claimed_at = now(), attempts = attempts + 1,
                   updated_at = now()
            where operation_id = (
                select operation_id from writeback_operations
                where (status in ('pending', 'unconfirmed') and next_attempt_at <= now())
                   or (status = 'in_flight' and claimed_at < now() - interval '{STALE_CLAIM_SECONDS} seconds')
                order by next_attempt_at limit 1 for update skip locked)
            returning *""")


def _backoff(attempts: int) -> float:
    grace = get_settings().writeback_reconcile_grace_seconds
    return min(grace * 2 ** max(attempts - 1, 0), 120.0) * random.uniform(0.8, 1.2)


def _defer(op: dict[str, Any], *, status: str, error: str, announce: bool = False) -> None:
    with tx() as conn:
        execute(conn, f"""update writeback_operations set status = :s, last_error = :e, updated_at = now(),
                              next_attempt_at = now() + interval '{_backoff(op['attempts']):.1f} seconds'
                          where operation_id = :o""", s=status, e=error, o=op["operation_id"])
        if announce:
            emit_new(conn, events.LEGACY_NOTE_UNCONFIRMED, subject_ref=f"claim/{op['claim_id']}",
                     correlation_id=_correlation(conn, op), claim_id=op["claim_id"], claim_version=op["claim_version"],
                     review_id=op["review_id"], operation_id=op["operation_id"], attempt=op["attempts"],
                     run_id=op["run_id"])
            audit(conn, actor="svc:writeback", action="legacy.note.unconfirmed", claim_id=op["claim_id"],
                  operation_id=op["operation_id"], attempt=op["attempts"], error=error)


def _correlation(conn: Connection, op: dict[str, Any]) -> str:
    run = workflow.get_run(conn, op["run_id"]) if op["run_id"] else None
    return run["correlation_id"] if run else f"review-{op['claim_id']}-v{op['claim_version']}"


def _confirm(op: dict[str, Any], *, receipt: str, reconciled: bool) -> None:
    with tx() as conn:
        execute(conn, """update writeback_operations set status = 'appended', legacy_receipt = :rc, reconciled = :rec,
                             confirmed_at = now(), last_error = null, updated_at = now() where operation_id = :o""",
                rc=receipt, rec=reconciled, o=op["operation_id"])
        execute(conn, "update reviews set status = 'written', updated_at = now() where review_id = :r", r=op["review_id"])
        emit_new(conn, events.LEGACY_NOTE_APPENDED, subject_ref=f"claim/{op['claim_id']}",
                 correlation_id=_correlation(conn, op), claim_id=op["claim_id"], claim_version=op["claim_version"],
                 review_id=op["review_id"], operation_id=op["operation_id"], legacy_receipt=receipt,
                 reconciled=reconciled, attempt=op["attempts"], run_id=op["run_id"])
        audit(conn, actor="svc:writeback", action="legacy.note.appended", claim_id=op["claim_id"],
              operation_id=op["operation_id"], legacy_receipt=receipt, reconciled=reconciled, attempts=op["attempts"])
    log(logger, "note appended", operation_id=op["operation_id"], reconciled=reconciled, attempts=op["attempts"])


def _cancel(op: dict[str, Any], *, reason: str) -> None:
    with tx() as conn:
        execute(conn, """update writeback_operations set status = 'cancelled', last_error = :e, updated_at = now()
                         where operation_id = :o""", e=reason, o=op["operation_id"])
        execute(conn, """update approvals set voided_at = coalesce(voided_at, now()), void_reason = coalesce(void_reason, :e)
                         where approval_id = :a""", e=reason, a=op["approval_id"])
        execute(conn, "update reviews set status = 'superseded', updated_at = now() where review_id = :r and status = 'approved'",
                r=op["review_id"])
        audit(conn, actor="svc:writeback", action="writeback.cancelled", claim_id=op["claim_id"],
              operation_id=op["operation_id"], reason=reason)
    log(logger, "write-back cancelled", operation_id=op["operation_id"], reason=reason)


def _fail(op: dict[str, Any], *, reason: str) -> None:
    with tx() as conn:
        execute(conn, """update writeback_operations set status = 'failed', last_error = :e, updated_at = now()
                         where operation_id = :o""", e=reason, o=op["operation_id"])
        execute(conn, "update reviews set status = 'writeback_failed', updated_at = now() where review_id = :r",
                r=op["review_id"])
        if op["run_id"]:
            workflow.fail_run(conn, op["run_id"], reason=f"writeback: {reason}", claim_id=op["claim_id"])
    log(logger, "write-back failed", operation_id=op["operation_id"], reason=reason)


def attempt(op: dict[str, Any]) -> str:
    legacy = factory.legacy()
    try:
        note = legacy.find_note_by_operation_id(op["claim_id"], op["operation_id"])
    except (LegacyError, CircuitOpen) as exc:
        _defer(op, status="unconfirmed" if op["attempts"] > 1 else "pending", error=f"reconcile: {type(exc).__name__}")
        return "deferred"
    if note:
        _confirm(op, receipt=f"note:{note.note_id}", reconciled=True)
        return "reconciled"

    with tx() as conn:
        approval = fetch_one(conn, "select * from approvals where approval_id = :a", a=op["approval_id"])
        review = fetch_one(conn, "select * from reviews where review_id = :r", r=op["review_id"])
    if not approval or approval["voided_at"] is not None or review["status"] != "approved":
        _cancel(op, reason="approval_voided")
        return "cancelled"
    if workflow.sha256_text(review["draft"]) != op["draft_sha256"]:
        _cancel(op, reason="draft_changed")
        return "cancelled"
    try:
        live = legacy.get_claim(op["claim_id"])
    except (LegacyError, CircuitOpen) as exc:
        _defer(op, status="unconfirmed" if op["attempts"] > 1 else "pending", error=type(exc).__name__)
        return "deferred"
    if live.claim_version != op["claim_version"]:
        _cancel(op, reason=f"claim_version_changed:{live.claim_version}")
        return "cancelled"
    if op["attempts"] > MAX_ATTEMPTS:
        _fail(op, reason="max_attempts")
        return "failed"

    try:
        receipt = legacy.append_claim_note(operation_id=op["operation_id"], claim_id=op["claim_id"],
                                           claim_version=op["claim_version"], text=review["draft"],
                                           actor=f"svc:writeback/{approval['approved_by']}")
    except LegacyWriteUnconfirmed:
        _defer(op, status="unconfirmed", error="write_unconfirmed", announce=True)
        return "unconfirmed"
    except CircuitOpen:
        _defer(op, status="pending" if op["attempts"] == 1 else "unconfirmed", error="circuit_open")
        return "deferred"
    except LegacyUnavailable as exc:
        _defer(op, status="unconfirmed", error=f"unavailable: {exc}", announce=True)
        return "unconfirmed"
    except LegacyError as exc:
        _fail(op, reason=f"legacy_error: {exc}")
        return "failed"
    _confirm(op, receipt=receipt.legacy_receipt, reconciled=False)
    return "appended"


def process_due(limit: int = 20) -> list[str]:
    outcomes = []
    for _ in range(limit):
        op = claim_next()
        if not op:
            break
        try:
            outcomes.append(attempt(op))
        except Exception as exc:
            logger.exception("write-back attempt crashed", extra={"fields": {"operation_id": op["operation_id"]}})
            _defer(op, status="unconfirmed", error=f"crash: {type(exc).__name__}")
            outcomes.append("deferred")
    return outcomes


class ApprovalConsumer(IdempotentConsumer):
    name = "worker-writeback"
    event_types = [events.REVIEW_APPROVED]

    def handle(self, conn: Connection, event: EventEnvelope) -> None:
        enqueue(conn, event.payload)

    def after_commit(self, event: EventEnvelope) -> None:
        process_due()


def sweep_forever() -> None:
    interval = get_settings().worker_poll_seconds
    while True:
        try:
            process_due()
        except Exception:
            logger.exception("write-back sweep failed")
        time.sleep(interval)


def main() -> None:
    threading.Thread(target=sweep_forever, name="writeback-sweeper", daemon=True).start()
    ApprovalConsumer().run()
