"""RabbitMQ topology, publishing and idempotent consumers.

Topology: topic exchange `claims.events` (routing key = event_type), one durable queue per consumer,
and a `<consumer>.dlq` queue for messages that keep failing. Consumers dedupe on the inbox table
inside the same transaction as their state change, so a redelivered message has no second effect.
"""
from __future__ import annotations

import json
import logging
import time
from abc import ABC, abstractmethod
from typing import Any

import pika
from pika.adapters.blocking_connection import BlockingChannel
from sqlalchemy.engine import Connection

from .config import get_settings
from .db import execute, fetch_one, tx
from .events import EventEnvelope
from .logging import log

EXCHANGE = "claims.events"
MAX_ATTEMPTS = 5
logger = logging.getLogger("bus")


def connect(retries: int = 60) -> pika.BlockingConnection:
    params = pika.URLParameters(get_settings().rabbitmq_url)
    params.heartbeat = 30
    for attempt in range(retries):
        try:
            return pika.BlockingConnection(params)
        except pika.exceptions.AMQPConnectionError:
            time.sleep(min(2 + attempt, 5))
    raise RuntimeError("rabbitmq unreachable")


def declare_exchange(channel: BlockingChannel) -> None:
    channel.exchange_declare(exchange=EXCHANGE, exchange_type="topic", durable=True)


def declare_consumer_queue(channel: BlockingChannel, consumer: str, event_types: list[str]) -> str:
    declare_exchange(channel)
    channel.queue_declare(queue=f"{consumer}.dlq", durable=True)
    channel.queue_declare(queue=consumer, durable=True)
    for event_type in event_types:
        channel.queue_bind(queue=consumer, exchange=EXCHANGE, routing_key=event_type)
    return consumer


def publish(channel: BlockingChannel, envelope: dict[str, Any] | str) -> None:
    body = envelope if isinstance(envelope, str) else json.dumps(envelope, default=str)
    event_type = json.loads(body)["event_type"]
    channel.basic_publish(
        exchange=EXCHANGE,
        routing_key=event_type,
        body=body.encode(),
        properties=pika.BasicProperties(content_type="application/json", delivery_mode=2),
        mandatory=False,
    )


class IdempotentConsumer(ABC):
    """Subclass, set `name` and `event_types`, implement `handle`. Call `run()`."""

    name: str
    event_types: list[str]
    prefetch: int = 1

    @abstractmethod
    def handle(self, conn: Connection, event: EventEnvelope) -> None:
        """Apply the event. Runs inside the transaction that records the inbox row."""

    def process(self, event: EventEnvelope) -> bool:
        """Returns False when the event was already processed by this consumer."""
        with tx() as conn:
            inserted = execute(
                conn,
                "insert into inbox (consumer, event_id) values (:c, :e) on conflict do nothing",
                c=self.name, e=event.event_id,
            )
            if not inserted:
                return False
            self.handle(conn, event)
        self.after_commit(event)
        return True

    def already_processed(self, event: EventEnvelope) -> bool:
        """Cheap pre-check so consumers can skip expensive work before process() repeats the dedupe atomically."""
        with tx() as conn:
            return fetch_one(conn, "select 1 from inbox where consumer = :c and event_id = :e",
                             c=self.name, e=event.event_id) is not None

    def after_commit(self, event: EventEnvelope) -> None:
        """Hook for side effects that must happen only after the state change commits."""

    def run(self) -> None:
        while True:
            try:
                self._consume()
            except (pika.exceptions.AMQPError, ConnectionError) as exc:
                log(logger, "consumer connection lost, reconnecting", consumer=self.name, error=type(exc).__name__)
                time.sleep(3)

    def _consume(self) -> None:
        connection = connect()
        channel = connection.channel()
        declare_consumer_queue(channel, self.name, self.event_types)
        channel.basic_qos(prefetch_count=self.prefetch)

        def on_message(ch: BlockingChannel, method: Any, props: pika.BasicProperties, body: bytes) -> None:
            attempts = int((props.headers or {}).get("x-attempts", 0))
            try:
                event = EventEnvelope.model_validate_json(body)
                fresh = self.process(event)
                log(logger, "event handled" if fresh else "duplicate skipped", consumer=self.name,
                    event_type=event.event_type, event_id=event.event_id)
            except Exception as exc:
                logger.exception("handler failed", extra={"fields": {"consumer": self.name, "attempts": attempts}})
                target = self.name if attempts + 1 < MAX_ATTEMPTS else f"{self.name}.dlq"
                if target == self.name:
                    time.sleep(min(2 ** attempts, 15))
                ch.basic_publish(
                    exchange="", routing_key=target, body=body,
                    properties=pika.BasicProperties(
                        content_type="application/json", delivery_mode=2,
                        headers={"x-attempts": attempts + 1, "x-error": type(exc).__name__},
                    ),
                )
            ch.basic_ack(delivery_tag=method.delivery_tag)

        channel.basic_consume(queue=self.name, on_message_callback=on_message)
        log(logger, "consumer started", consumer=self.name, bindings=self.event_types)
        channel.start_consuming()
