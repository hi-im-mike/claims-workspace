"""Warehouse schema. The warehouse is its own Postgres, so it bootstraps idempotently instead of using
the workbench migrations.

bronze  raw legacy export rows and workbench events, append-only per load
silver  typed, current-state tables rebuilt from the latest load (no free text)
gold    claim facts, daily KPIs, scorecard snapshots (what Metabase reads)
ml      shadow risk scores, restricted to model QA (not granted to the reader role)
etl     run bookkeeping
"""
from __future__ import annotations

from sqlalchemy import text
from sqlalchemy.engine import Connection

DDL = """
create schema if not exists etl;
create schema if not exists bronze;
create schema if not exists silver;
create schema if not exists gold;
create schema if not exists ml;

create table if not exists etl.runs (
    run_id text primary key,
    source_through date not null,
    status text not null,
    rows_loaded int not null default 0,
    rejects int not null default 0,
    started_at timestamptz not null default now(),
    loaded_at timestamptz,
    published_at timestamptz,
    error text
);
create index if not exists runs_through on etl.runs (source_through, status);

create table if not exists bronze.legacy_rows (
    run_id text not null,
    source_through date not null,
    table_name text not null,
    row_num int not null,
    row_sha256 text not null,
    row jsonb not null,
    loaded_at timestamptz not null default now(),
    primary key (run_id, table_name, row_num)
);
create index if not exists legacy_rows_through on bronze.legacy_rows (source_through, table_name);

create table if not exists bronze.events (
    event_id text primary key,
    outbox_id bigint not null,
    event_type text not null,
    subject_ref text not null,
    occurred_at timestamptz not null,
    envelope jsonb not null,
    loaded_at timestamptz not null default now()
);
create index if not exists events_type on bronze.events (event_type, occurred_at);

create table if not exists silver.claims (
    claim_id text primary key,
    product_line text not null,
    client_id text not null,
    state text, county text, city text,
    loss_date date, notice_date date,
    status text not null,
    adjuster text, team text,
    claim_version int not null,
    updated_at timestamp,
    source_through date not null
);
create table if not exists silver.documents (
    document_id text primary key, claim_id text not null, doc_type text not null,
    received_at timestamp, claim_version int not null, source_through date not null
);
create table if not exists silver.notes (
    note_id text primary key, claim_id text not null, created_at timestamp, author text,
    operation_id text, note_length int not null, source_through date not null
);
create table if not exists silver.payments (
    payment_id text primary key, claim_id text not null, paid_on date, amount numeric(14, 2) not null,
    payment_type text not null, status text not null, source_through date not null
);
create table if not exists silver.audits (
    audit_id text primary key, claim_id text, at timestamp, actor text, action text not null,
    source_through date not null
);
create table if not exists silver.obligations (
    claim_id text primary key, obligation_id text not null, rule_id text, rule_version text, branch text,
    first_payment_due date, blockers int not null default 0, provisional boolean,
    calculated_at timestamptz not null, source_through date not null
);
create table if not exists silver.rejects (
    run_id text not null, table_name text not null, row_num int not null, error text not null,
    primary key (run_id, table_name, row_num)
);

create table if not exists gold.claim_facts (
    claim_id text primary key,
    product_line text not null, client_id text not null, state text, team text, adjuster text, status text not null,
    notice_date date, age_days int,
    documents int not null, notes int not null, payments_paid int not null, paid_amount numeric(14, 2) not null,
    first_comp_payment_on date, days_notice_to_first_payment int,
    first_payment_due date, on_time boolean, blockers int not null, provisional boolean,
    reviews_prepared int not null, reviews_approved int not null,
    source_through date not null
);
create table if not exists gold.kpi_daily (
    period_end date not null,
    metric text not null,
    dimension text not null,
    dim_value text not null,
    value numeric not null,
    run_id text not null,
    primary key (period_end, metric, dimension, dim_value)
);
create table if not exists gold.scorecard_snapshots (
    period_end date primary key,
    run_id text not null,
    due int not null,
    on_time int not null,
    on_time_rate numeric,
    claims_open int not null,
    kpis jsonb not null,
    published_at timestamptz not null default now()
);
create table if not exists ml.risk_score_shadow (
    run_id text not null,
    claim_id text not null,
    source_through date not null,
    model_version text not null,
    score numeric not null,
    score_band text not null,
    scored_at timestamptz not null default now(),
    primary key (run_id, claim_id)
);
"""

READER_ROLE = "warehouse_reader"


def bootstrap(conn: Connection, reader_password: str) -> None:
    conn.execute(text("select pg_advisory_xact_lock(4242)"))
    conn.execute(text(DDL))
    exists = conn.execute(text("select 1 from pg_roles where rolname = :r"), {"r": READER_ROLE}).first()
    verb = "alter" if exists else "create"
    pw = reader_password.replace("'", "''")
    conn.execute(text(f"{verb} role {READER_ROLE} login password '{pw}'"))
    conn.execute(text(f"""
        grant usage on schema gold to {READER_ROLE};
        grant select on all tables in schema gold to {READER_ROLE};
        alter default privileges in schema gold grant select on tables to {READER_ROLE};
        revoke all on schema bronze, silver, ml, etl from {READER_ROLE};
    """))
