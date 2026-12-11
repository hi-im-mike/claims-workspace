"""One nightly load: legacy export + workbench event log -> bronze -> silver -> gold -> events.

A load for a given `source_through` is idempotent: rerunning it replaces that day's bronze partition,
rebuilds silver and gold, and re-emits the same event ids (the outbox ignores duplicates).
"""
from __future__ import annotations

import csv
import hashlib
import io
import json
import logging
from datetime import date, datetime, time, timedelta
from functools import lru_cache
from typing import Any

import httpx
from sqlalchemy import create_engine, text
from sqlalchemy.engine import Connection, Engine

from claims_core import clock
from claims_core import db as workbench_db
from claims_core import events as ev
from claims_core.config import get_settings
from claims_core.logging import log
from claims_core.outbox import emit

from . import schema, transform

logger = logging.getLogger("warehouse-etl")

SILVER_TABLE = {"claims": "claims", "files": "documents", "notes": "notes", "payments": "payments", "audits": "audits"}
KEY_COLUMN = {"claims": "CLM_NO", "files": "FILE_ID", "notes": "NOTE_ID", "payments": "PMT_ID", "audits": "AUD_ID"}


class ExtractError(RuntimeError):
    pass


@lru_cache
def engine() -> Engine:
    return create_engine(get_settings().warehouse_database_url, pool_pre_ping=True, pool_size=3, max_overflow=2)


def ensure_schema() -> None:
    with engine().begin() as conn:
        schema.bootstrap(conn, get_settings().warehouse_reader_password)


def source_through(as_of: date | None = None) -> date:
    return (as_of or clock.today()) - timedelta(days=get_settings().etl_lag_days)


def run_id_for(through: date) -> str:
    return f"etl-{through.isoformat()}"


def extract_legacy(through: date) -> dict[str, list[dict[str, str]]]:
    base = get_settings().legacy_base_url
    out: dict[str, list[dict[str, str]]] = {}
    with httpx.Client(timeout=30) as client:
        for table in transform.LEGACY_TABLES:
            response = client.get(f"{base}/api/v2/export/{table}", params={"through": through.isoformat()})
            response.raise_for_status()
            reader = csv.DictReader(io.StringIO(response.text))
            if not reader.fieldnames or KEY_COLUMN[table] not in reader.fieldnames:
                raise ExtractError(f"export {table} returned no CSV header")
            out[table] = list(reader)
    return out


def extract_events(through: date) -> list[dict[str, Any]]:
    """Workbench outbox rows whose business time falls on or before the end of `through` (Eastern)."""
    cutoff = datetime.combine(through + timedelta(days=1), time.min, tzinfo=clock.EASTERN)
    with workbench_db.engine().connect() as conn:
        rows = workbench_db.fetch_all(
            conn,
            "select id, envelope from outbox where (envelope->>'occurred_at')::timestamptz < :cutoff order by id",
            cutoff=cutoff,
        )
    return [transform.event_row(r["id"], r["envelope"]) for r in rows]


def _sha(row: dict[str, Any]) -> str:
    return hashlib.sha256(json.dumps(row, sort_keys=True).encode()).hexdigest()


def _insert(conn: Connection, table: str, rows: list[dict[str, Any]]) -> None:
    if rows:
        cols = list(rows[0])
        conn.execute(text(f"insert into {table} ({', '.join(cols)}) values ({', '.join(':' + c for c in cols)})"), rows)


def load(through: date, legacy: dict[str, list[dict[str, str]]], event_rows: list[dict[str, Any]], run_id: str) -> dict[str, Any]:
    events = [{"event_type": e["event_type"], "occurred_at": e["occurred_at"], "payload": e["envelope"].get("payload", {})}
              for e in event_rows]
    silver: dict[str, list[dict]] = {}
    rejects: list[dict] = []
    for table, rows in legacy.items():
        records, bad = transform.silver_records(table, rows, through)
        silver[SILVER_TABLE[table]] = records
        rejects += [{"run_id": run_id, "table_name": table, "row_num": i, "error": err} for i, err in bad]
    obligations = transform.latest_obligations(events, through)
    facts = transform.claim_facts(silver, obligations, events, through)
    kpi_rows = [r | {"run_id": run_id} for r in transform.kpis(facts, silver, events, through)]
    card = transform.scorecard(kpi_rows, through)
    rows_loaded = sum(len(v) for v in legacy.values())

    with engine().begin() as conn:
        conn.execute(text("delete from bronze.legacy_rows where source_through = :t"), {"t": through})
        _insert(conn, "bronze.legacy_rows", [
            {"run_id": run_id, "source_through": through, "table_name": table, "row_num": i,
             "row_sha256": _sha(row), "row": json.dumps(row)}
            for table, rows in legacy.items() for i, row in enumerate(rows)
        ])
        for e in event_rows:
            conn.execute(text("""
                insert into bronze.events (event_id, outbox_id, event_type, subject_ref, occurred_at, envelope)
                values (:event_id, :outbox_id, :event_type, :subject_ref, :occurred_at, cast(:envelope as jsonb))
                on conflict (event_id) do nothing
            """), e | {"envelope": json.dumps(e["envelope"], default=str)})

        for name in (*SILVER_TABLE.values(), "obligations"):
            conn.execute(text(f"truncate silver.{name}"))
            _insert(conn, f"silver.{name}", obligations if name == "obligations" else silver[name])
        conn.execute(text("delete from silver.rejects where run_id = :r"), {"r": run_id})
        _insert(conn, "silver.rejects", rejects)

        conn.execute(text("truncate gold.claim_facts"))
        _insert(conn, "gold.claim_facts", facts)
        conn.execute(text("delete from gold.kpi_daily where period_end = :t"), {"t": through})
        _insert(conn, "gold.kpi_daily", kpi_rows)
        conn.execute(text("""
            insert into gold.scorecard_snapshots (period_end, run_id, due, on_time, on_time_rate, claims_open, kpis)
            values (:period_end, :run_id, :due, :on_time, :on_time_rate, :claims_open, cast(:kpis as jsonb))
            on conflict (period_end) do update set run_id = excluded.run_id, due = excluded.due,
                on_time = excluded.on_time, on_time_rate = excluded.on_time_rate,
                claims_open = excluded.claims_open, kpis = excluded.kpis, published_at = now()
        """), card | {"run_id": run_id, "kpis": json.dumps(card["kpis"])})

        conn.execute(text("""
            insert into etl.runs (run_id, source_through, status, rows_loaded, rejects, loaded_at)
            values (:r, :t, 'loaded', :n, :x, now())
            on conflict (run_id) do update set status = 'loaded', rows_loaded = excluded.rows_loaded,
                rejects = excluded.rejects, loaded_at = now(), published_at = null, error = null
        """), {"r": run_id, "t": through, "n": rows_loaded, "x": len(rejects)})
    return {"run_id": run_id, "source_through": through, "rows_loaded": rows_loaded, "rejects": len(rejects),
            "events": len(event_rows), "claims": len(facts), "scorecard": card}


def publish(run_id: str, through: date, rows_loaded: int, card: dict[str, Any]) -> None:
    """Announce the refresh on the workbench event log. Deterministic ids make this safe to repeat."""
    subject = f"warehouse/{through.isoformat()}"
    refresh = ev.EventEnvelope(event_id=f"evt-fabric-refresh-{through.isoformat()}", event_type=ev.FABRIC_REFRESH_COMPLETED,
                               subject_ref=subject, correlation_id=run_id,
                               payload={"run_id": run_id, "source_through": through.isoformat(), "rows_loaded": rows_loaded})
    snapshot = ev.EventEnvelope(event_id=f"evt-scorecard-{through.isoformat()}", event_type=ev.SCORECARD_SNAPSHOT_PUBLISHED,
                                subject_ref=subject, correlation_id=run_id,
                                payload={"run_id": run_id, "period_end": through.isoformat(),
                                         "on_time": card["on_time"], "due": card["due"]})
    with workbench_db.tx() as conn:
        emit(conn, refresh)
        emit(conn, snapshot)
    with engine().begin() as conn:
        conn.execute(text("update etl.runs set status = 'published', published_at = now() where run_id = :r"), {"r": run_id})


def run(through: date) -> dict[str, Any]:
    run_id = run_id_for(through)
    ensure_schema()
    try:
        result = load(through, extract_legacy(through), extract_events(through), run_id)
    except Exception as exc:
        with engine().begin() as conn:
            conn.execute(text("""
                insert into etl.runs (run_id, source_through, status, error) values (:r, :t, 'failed', :e)
                on conflict (run_id) do update set status = 'failed', error = excluded.error
            """), {"r": run_id, "t": through, "e": f"{type(exc).__name__}: {exc}"[:500]})
        raise
    publish(run_id, through, result["rows_loaded"], result["scorecard"])
    log(logger, "warehouse load published", run_id=run_id, source_through=through.isoformat(),
        rows_loaded=result["rows_loaded"], rejects=result["rejects"], claims=result["claims"],
        due=result["scorecard"]["due"], on_time=result["scorecard"]["on_time"])
    return result


def republish_pending() -> int:
    """Finish runs whose warehouse load committed but whose events never reached the workbench outbox."""
    with engine().connect() as conn:
        rows = [dict(r._mapping) for r in conn.execute(text("""
            select r.run_id, r.source_through, r.rows_loaded, s.due, s.on_time
            from etl.runs r join gold.scorecard_snapshots s on s.period_end = r.source_through
            where r.status = 'loaded' order by r.source_through"""))]
    for r in rows:
        publish(r["run_id"], r["source_through"], r["rows_loaded"], r)
    return len(rows)


def is_published(through: date) -> bool:
    with engine().connect() as conn:
        return conn.execute(text("select 1 from etl.runs where run_id = :r and status = 'published'"),
                            {"r": run_id_for(through)}).first() is not None
