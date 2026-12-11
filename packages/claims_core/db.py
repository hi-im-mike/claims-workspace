"""Workbench database access. Plain SQL through SQLAlchemy; schema lives in migrations/."""
from __future__ import annotations

import json
from contextlib import contextmanager
from functools import lru_cache
from typing import Any, Iterator

from sqlalchemy import create_engine, text
from sqlalchemy.engine import Connection, Engine

from .config import get_settings


@lru_cache
def engine() -> Engine:
    return create_engine(get_settings().database_url, pool_pre_ping=True, pool_size=5, max_overflow=5)


@contextmanager
def tx() -> Iterator[Connection]:
    """One transaction. State changes and their outbox rows must share it."""
    with engine().begin() as conn:
        yield conn


def fetch_all(conn: Connection, sql: str, **params: Any) -> list[dict[str, Any]]:
    return [dict(r._mapping) for r in conn.execute(text(sql), params)]


def fetch_one(conn: Connection, sql: str, **params: Any) -> dict[str, Any] | None:
    row = conn.execute(text(sql), params).first()
    return dict(row._mapping) if row else None


def execute(conn: Connection, sql: str, **params: Any) -> int:
    return conn.execute(text(sql), params).rowcount


def as_json(value: Any) -> str:
    return json.dumps(value, default=str)


def audit(conn: Connection, *, actor: str, action: str, claim_id: str | None = None, **detail: Any) -> None:
    execute(
        conn,
        "insert into audit.entries (actor, action, claim_id, detail) values (:actor, :action, :claim_id, cast(:detail as jsonb))",
        actor=actor, action=action, claim_id=claim_id, detail=as_json(detail),
    )
