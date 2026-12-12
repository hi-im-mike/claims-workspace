"""The harness itself: a worker that attaches a few seconds after the first probe is still found."""
from types import SimpleNamespace

import pika
import pytest

from evals.harness import stack as stack_module
from evals.harness.stack import Stack


class FakeBroker:
    """Queues appear (with one consumer) at the given fake-clock second; None means never."""

    def __init__(self, clock, appears_at):
        self.clock, self.appears_at = clock, appears_at

    def channel(self):
        return self

    def queue_declare(self, name, passive):
        at = self.appears_at[name]
        if at is None or self.clock["now"] < at:
            raise pika.exceptions.ChannelClosedByBroker(404, f"NOT_FOUND - no queue '{name}'")
        return SimpleNamespace(method=SimpleNamespace(consumer_count=1))

    def close(self):
        pass


@pytest.fixture()
def broker(monkeypatch):
    import claims_core.bus

    clock = {"now": 0.0}
    monkeypatch.setattr(stack_module.time, "monotonic", lambda: clock["now"])
    monkeypatch.setattr(stack_module.time, "sleep", lambda s: clock.__setitem__("now", clock["now"] + s))

    def make(appears_at):
        fake = FakeBroker(clock, appears_at)
        monkeypatch.setattr(claims_core.bus, "connect", lambda retries=10: fake)
        return fake

    return clock, make


BINDINGS = {"worker-indexer": ["document.added"], "worker-writeback": ["review.approved"]}


def test_worker_attaching_after_the_first_probe_is_found(broker):
    clock, make = broker
    make({"worker-indexer": 0, "worker-writeback": 2})  # writeback still retrying its broker connection
    assert Stack().attached(BINDINGS) == BINDINGS
    assert clock["now"] < stack_module.ABSENT_QUEUE_GRACE_SECONDS


def test_worker_that_never_starts_is_left_out_after_the_grace_period(broker):
    clock, make = broker
    make({"worker-indexer": 0, "worker-writeback": None})
    assert Stack().attached(BINDINGS) == {"worker-indexer": ["document.added"]}
    assert stack_module.ABSENT_QUEUE_GRACE_SECONDS < clock["now"] < 60
