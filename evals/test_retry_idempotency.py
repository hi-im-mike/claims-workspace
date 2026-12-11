"""Retries and idempotency through the real broker and workers.

- A redelivered message (same event_id) has no second effect in any consumer.
- Rewinding the legacy change feed (new event_ids for old changes) re-processes the document but
  converges to the same review: no second prepared review, same obligation.
- Transient legacy read faults are retried; the outcome is unchanged and nothing dead-letters.
- Write-back under a timeout-after-commit produces exactly one legacy note (needs review-writeback).
"""
from __future__ import annotations

import time
from pathlib import Path

import pytest

from evals.harness import replay
from evals.harness.capabilities import requires

HERE = Path(__file__).parent
CLAIM = "FL-10428"


@replay.checker("dead_letters")
def _dead_letters(stack, case, state, expected: int) -> list[str]:
    depths = stack.dead_letters()
    return [] if sum(depths.values()) == expected else [f"expected {expected} dead letters, got {depths}"]


FAULT_CASES = replay.load_cases(HERE / "cases" / "retry_faults.yaml")


def _snapshot(stack) -> dict:
    state = stack.claim_state(CLAIM)
    return {
        "outbox_max": stack.query_one("select coalesce(max(id), 0) as id from outbox")["id"],
        "inbox": stack.query_one("select count(*) as n from inbox")["n"],
        "fact_ids": sorted(f["fact_id"] for f in state["facts"]),
        "review_id": state["review"]["review_id"],
        "obligation_id": state["obligation"]["obligation_id"],
        "prepared": stack.query("select review_id from reviews where claim_id = :c and status = 'prepared'", c=CLAIM),
    }


def _drain(stack, seconds: float = 4.0) -> None:
    """Wait for broker queues to empty, then long enough for an in-flight duplicate to be acked."""
    import pika

    from claims_core.bus import connect

    deadline = time.monotonic() + 60
    connection = connect(retries=3)
    try:
        channel = connection.channel()
        while time.monotonic() < deadline:
            ready = 0
            for consumer in stack.consumers:
                try:
                    ready += channel.queue_declare(consumer, passive=True).method.message_count
                except pika.exceptions.ChannelClosedByBroker:
                    channel = connection.channel()
            if not ready:
                break
            time.sleep(0.5)
    finally:
        connection.close()
    time.sleep(seconds)


@pytest.fixture()
def continuous(stack, capabilities):
    capabilities.ensure("card:workers_comp.first_payment", "demo_admin")
    stack.reset()
    stack.scenario("continuous")
    return stack


REDELIVER = [
    pytest.param("review.fact.proposed", id="orchestrator"),
    pytest.param("document.indexed", id="extractor"),
    pytest.param("legacy.document.added", id="indexer"),
]


@pytest.mark.parametrize("event_type", REDELIVER)
def test_redelivered_event_has_no_second_effect(continuous, event_type):
    from claims_core.bus import connect, publish

    stack = continuous
    before = _snapshot(stack)
    redeliver = [e for e in stack.events(claim_id=CLAIM, event_type=event_type)]
    assert redeliver, f"no {event_type} for {CLAIM} to redeliver"
    connection = connect(retries=3)
    try:
        channel = connection.channel()
        for event in redeliver:
            for _ in range(2):
                publish(channel, event["envelope"])
    finally:
        connection.close()
    _drain(stack)
    assert _snapshot(stack) == before
    stuck = stack.query("select document_id, status from documents where status <> 'indexed'")
    assert not stuck, stuck


def test_change_feed_rewind_converges_to_the_same_review(stack, capabilities):
    capabilities.ensure("card:workers_comp.first_payment", "demo_admin")
    stack.reset()
    cursor = stack.query_one("select cursor from change_feed_cursor where source = 'legacy'")["cursor"]
    document = stack.scenario("continuous")
    before = _snapshot(stack)
    obligation_before = stack.claim_state(CLAIM)["obligation"]
    prepared_events = len(stack.events(claim_id=CLAIM, event_type="review.prepared"))

    _rewind(stack, cursor)
    def added() -> int:
        return len([e for e in stack.events(claim_id=CLAIM, event_type="legacy.document.added")
                    if e["envelope"]["payload"]["document_id"] == document["FILE_ID"]])

    deadline = time.monotonic() + 60
    while added() < 2 and time.monotonic() < deadline:
        time.sleep(0.5)
    assert added() == 2, "rewound change feed did not re-emit the document"
    stack.settle()

    after = _snapshot(stack)
    state = stack.claim_state(CLAIM)
    assert after["review_id"] == before["review_id"]
    assert len(after["prepared"]) == 1
    keys = ("rule_id", "rule_version", "branch", "first_payment_due", "needs", "blockers", "labels", "result")
    assert {k: state["obligation"][k] for k in keys} == {k: obligation_before[k] for k in keys}
    assert len(stack.events(claim_id=CLAIM, event_type="review.prepared")) == prepared_events


def _rewind(stack, cursor) -> None:
    from claims_core.db import execute, tx

    with tx() as conn:
        execute(conn, "update change_feed_cursor set cursor = :c where source = 'legacy'", c=cursor)


@pytest.mark.parametrize("case", FAULT_CASES, ids=[c.id for c in FAULT_CASES])
def test_transient_legacy_faults(case, stack, capabilities):
    capabilities.ensure("card:workers_comp.first_payment", "demo_admin")
    outcome = replay.run(stack, case, capabilities.has)
    assert not outcome.failures, "\n".join(outcome.failures)
    assert stack.legacy.get("/admin/state").json()["faults"] == [], "an injected fault was never exercised"


@requires("review_api", "writeback", "identity")
def test_writeback_timeout_after_commit_writes_exactly_one_note(stack, capabilities):
    """The legacy note commits, then the call times out: reconciliation finds it, so no second note."""
    capabilities.ensure("card:workers_comp.first_payment", "demo_admin")
    stack.reset()
    stack.scenario("continuous")
    stack.fault("timeout_after_commit")
    operation_id = replay.approve(stack, CLAIM)["operation_id"]

    deadline, writeback = time.monotonic() + 120, None
    while time.monotonic() < deadline:
        writeback = stack.claim_state(CLAIM)["writeback"]
        if writeback and writeback["status"] in ("appended", "failed", "cancelled"):
            break
        time.sleep(1)
    assert writeback and writeback["status"] == "appended", writeback
    assert writeback["reconciled"] is True and writeback["attempts"] >= 2, writeback
    notes = stack.legacy.get("/api/v2/notes/search", params={"claim": CLAIM, "ext_ref": operation_id}).json()["data"]
    assert len(notes) == 1, notes
    assert stack.legacy.get("/admin/state").json()["faults"] == [], "timeout_after_commit was never exercised"
    stack.settle()
    assert sum(stack.dead_letters().values()) == 0
