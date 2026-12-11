import uuid

from claims_core import events
from claims_core.bus import IdempotentConsumer
from claims_core.db import fetch_all, fetch_one, tx
from claims_core.outbox import claim_unpublished, emit_new, mark_published


class Counter(IdempotentConsumer):
    event_types = [events.DOCUMENT_INDEXED]

    def __init__(self):
        self.name = f"test-{uuid.uuid4().hex[:8]}"
        self.calls = 0

    def handle(self, conn, event):
        self.calls += 1


class Exploding(Counter):
    def handle(self, conn, event):
        raise RuntimeError("boom")


def _event():
    return events.new_event(events.DOCUMENT_INDEXED, subject_ref="claim/T-1", correlation_id="t", claim_id="T-1")


def test_redelivered_event_is_applied_once(db):
    consumer, event = Counter(), _event()
    assert consumer.process(event) is True
    assert consumer.process(event) is False
    assert consumer.calls == 1


def test_failed_handler_leaves_no_inbox_row(db):
    consumer, event = Exploding(), _event()
    try:
        consumer.process(event)
    except RuntimeError:
        pass
    with tx() as conn:
        assert fetch_one(conn, "select 1 from inbox where consumer = :c", c=consumer.name) is None


def test_outbox_rolls_back_with_state_change(db):
    marker = f"T-{uuid.uuid4().hex[:6]}"
    try:
        with tx() as conn:
            emit_new(conn, events.DOCUMENT_INDEXED, subject_ref=f"claim/{marker}", correlation_id="t", claim_id=marker)
            raise RuntimeError("state change failed")
    except RuntimeError:
        pass
    with tx() as conn:
        assert not fetch_all(conn, "select 1 from outbox where subject_ref = :s", s=f"claim/{marker}")


def test_relay_marks_rows_published(db):
    marker = f"T-{uuid.uuid4().hex[:6]}"
    with tx() as conn:
        emit_new(conn, events.DOCUMENT_INDEXED, subject_ref=f"claim/{marker}", correlation_id="t", claim_id=marker)
    with tx() as conn:
        rows = [r for r in claim_unpublished(conn, limit=1000) if r["envelope"]["subject_ref"] == f"claim/{marker}"]
        mark_published(conn, [r["id"] for r in rows])
    with tx() as conn:
        row = fetch_one(conn, "select published_at from outbox where subject_ref = :s", s=f"claim/{marker}")
        assert row["published_at"] is not None
