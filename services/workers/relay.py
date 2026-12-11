"""Outbox relay: publish committed outbox rows to RabbitMQ with publisher confirms."""
from __future__ import annotations

import logging
import time

import pika

from claims_core import bus
from claims_core.config import get_settings
from claims_core.db import tx
from claims_core.logging import log
from claims_core.outbox import claim_unpublished, mark_published

logger = logging.getLogger("relay")


def relay_once(channel) -> int:
    with tx() as conn:
        rows = claim_unpublished(conn)
        sent = []
        for row in rows:
            bus.publish(channel, row["envelope"])
            sent.append(row["id"])
        mark_published(conn, sent)
    for row in rows:
        log(logger, "published", event_type=row["event_type"], event_id=row["event_id"])
    return len(rows)


def main() -> None:
    poll = get_settings().worker_poll_seconds / 4
    while True:
        try:
            connection = bus.connect()
            channel = connection.channel()
            channel.confirm_delivery()
            bus.declare_exchange(channel)
            while True:
                if relay_once(channel) == 0:
                    connection.sleep(poll)
        except (pika.exceptions.AMQPError, ConnectionError) as exc:
            log(logger, "relay reconnecting", error=type(exc).__name__)
            time.sleep(2)
