"""Warehouse load against the running stack: legacy export, workbench outbox and the warehouse DB."""
from datetime import date

import pytest
from sqlalchemy import text

pytestmark = pytest.mark.stack

THROUGH = date(2026, 6, 8)


@pytest.fixture(scope="module")
def warehouse(db):
    from warehouse_etl import pipeline

    try:
        pipeline.ensure_schema()
    except Exception:
        pytest.skip("warehouse database not available (run inside the compose stack)")
    return pipeline


def _one(engine, sql, **params):
    with engine.connect() as conn:
        return conn.execute(text(sql), params).first()


def test_nightly_load_is_a_day_behind_and_idempotent(warehouse, db):
    first = warehouse.run(THROUGH)
    assert first["rows_loaded"] > 0 and first["claims"] > 0
    wh = warehouse.engine()

    late = _one(wh, """select count(*) from bronze.legacy_rows where source_through = :t and table_name = 'files'
                       and (row->>'RCVD_TS') like '2026-06-09%'""", t=THROUGH)[0]
    assert late == 0, "rows dated after source_through must not be loaded"
    assert _one(wh, "select status from etl.runs where run_id = :r", r=first["run_id"])[0] == "published"

    second = warehouse.run(THROUGH)
    assert second["rows_loaded"] == first["rows_loaded"]
    assert _one(wh, "select count(*) from bronze.legacy_rows where source_through = :t", t=THROUGH)[0] == first["rows_loaded"]
    assert _one(wh, "select count(*) from gold.scorecard_snapshots where period_end = :t", t=THROUGH)[0] == 1

    published = _one(db, """select count(*) from outbox where event_id in (:a, :b)""",
                     a=f"evt-fabric-refresh-{THROUGH}", b=f"evt-scorecard-{THROUGH}")[0]
    assert published == 2
    payload = _one(db, "select envelope->'payload' from outbox where event_id = :e", e=f"evt-fabric-refresh-{THROUGH}")[0]
    assert payload["source_through"] == THROUGH.isoformat() and payload["rows_loaded"] == first["rows_loaded"]


def test_reader_role_sees_gold_only(warehouse):
    from sqlalchemy import create_engine
    from sqlalchemy.engine import make_url

    from claims_core.config import get_settings

    s = get_settings()
    url = make_url(s.warehouse_database_url).set(username="warehouse_reader", password=s.warehouse_reader_password)
    reader = create_engine(url)
    try:
        assert _one(reader, "select count(*) from gold.claim_facts")[0] > 0
        for table in ("bronze.legacy_rows", "silver.claims", "ml.risk_score_shadow", "etl.runs"):
            with pytest.raises(Exception):
                _one(reader, f"select 1 from {table} limit 1")
    finally:
        reader.dispose()
