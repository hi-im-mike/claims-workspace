"""Poll the legacy change feed and turn new claims and documents into events.

The cursor and the emitted events are committed together, so a crash never skips or doubles a change.
"""
from __future__ import annotations

import logging
import time

from claims_adapters import factory
from claims_core import events
from claims_core.config import get_settings
from claims_core.db import execute, fetch_one, tx
from claims_core.logging import log
from claims_core.outbox import emit_new
from claims_core.ports import LegacyError

logger = logging.getLogger("change-feed")
SOURCE = "legacy"


class CursorMoved(RuntimeError):
    pass


def poll_once() -> int:
    legacy = factory.legacy()
    with tx() as conn:
        row = fetch_one(conn, "select cursor from change_feed_cursor where source = :s for update", s=SOURCE)
        cursor = row["cursor"] if row else None
    changes, next_cursor = legacy.changes_since(cursor)
    emitted = 0
    with tx() as conn:
        for change in changes:
            subject = f"claim/{change.claim_id}"
            if change.kind == "claim.created":
                claim = legacy.get_claim(change.claim_id)
                emit_new(conn, events.LEGACY_CLAIM_CREATED, subject_ref=subject,
                         correlation_id=f"claim-{change.claim_id}", claim_id=change.claim_id,
                         claim_version=change.claim_version, product_line=claim.product_line,
                         legacy_cursor=change.cursor)
                emitted += 1
            elif change.kind == "document.added" and change.document_id:
                emit_new(conn, events.LEGACY_DOCUMENT_ADDED, subject_ref=subject,
                         correlation_id=f"doc-{change.document_id}", claim_id=change.claim_id,
                         claim_version=change.claim_version, document_id=change.document_id,
                         legacy_cursor=change.cursor)
                emitted += 1
        if row is None:
            moved = execute(conn, """insert into change_feed_cursor (source, cursor, updated_at) values (:s, :c, now())
                                     on conflict (source) do nothing""", s=SOURCE, c=next_cursor)
        else:
            moved = execute(conn, """update change_feed_cursor set cursor = :c, updated_at = now()
                                     where source = :s and cursor is not distinct from :old""",
                            s=SOURCE, c=next_cursor, old=cursor)
        if not moved:
            # The cursor changed while legacy was being read (a demo reset truncates it): drop this batch.
            raise CursorMoved(cursor)
    if emitted:
        log(logger, "changes emitted", count=emitted, cursor=next_cursor)
    return emitted


def main() -> None:
    interval = get_settings().worker_poll_seconds
    while True:
        try:
            poll_once()
        except LegacyError as exc:
            log(logger, "legacy unavailable; will retry", error=type(exc).__name__)
        except CursorMoved:
            log(logger, "cursor moved during poll; rereading")
            continue
        except Exception:
            logger.exception("change feed poll failed")
        time.sleep(interval)
