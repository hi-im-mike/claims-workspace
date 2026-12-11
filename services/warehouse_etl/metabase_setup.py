"""First-run Metabase setup: admin user, the warehouse connection (read-only gold role) and starter questions.

    docker compose run --rm etl python -m warehouse_etl.metabase_setup

Safe to rerun: an already set-up Metabase is left alone except for missing questions.
"""
from __future__ import annotations

import sys
import time

import httpx
from sqlalchemy.engine import make_url

from claims_core.config import get_settings

from .schema import READER_ROLE

QUESTIONS = {
    "Department scorecard (first payment on time)": """
        select period_end, due, on_time, on_time_rate, claims_open from gold.scorecard_snapshots order by period_end desc""",
    "KPIs by team, latest period": """
        select metric, dim_value as team, value from gold.kpi_daily
        where dimension = 'team' and period_end = (select max(period_end) from gold.kpi_daily) order by metric, team""",
    "Open claims by product line": """
        select product_line, count(*) as open_claims from gold.claim_facts
        where status not in ('closed', 'denied') group by product_line order by open_claims desc""",
}


def wait(client: httpx.Client, timeout: float = 300) -> None:
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        try:
            if client.get("/api/health").json().get("status") == "ok":
                return
        except (httpx.HTTPError, ValueError):
            pass
        time.sleep(3)
    sys.exit("metabase did not become healthy")


def main() -> None:
    s = get_settings()
    wh = make_url(s.warehouse_database_url)
    with httpx.Client(base_url=s.metabase_url, timeout=60) as client:
        wait(client)
        props = client.get("/api/session/properties").json()
        if props.get("setup-token") and not props.get("has-user-setup"):
            r = client.post("/api/setup", json={
                "token": props["setup-token"],
                "user": {"email": s.metabase_admin_email, "password": s.metabase_admin_password,
                         "first_name": "Warehouse", "last_name": "Admin", "site_name": "Claims Warehouse"},
                "prefs": {"site_name": "Claims Warehouse", "allow_tracking": False},
            })
            r.raise_for_status()
        session = client.post("/api/session", json={"username": s.metabase_admin_email,
                                                    "password": s.metabase_admin_password})
        session.raise_for_status()
        client.headers["X-Metabase-Session"] = session.json()["id"]

        databases = client.get("/api/database").json()
        databases = databases.get("data", databases) if isinstance(databases, dict) else databases
        db = next((d for d in databases if d["name"] == "Claims warehouse"), None)
        if db is None:
            r = client.post("/api/database", json={
                "engine": "postgres", "name": "Claims warehouse",
                "details": {"host": wh.host, "port": wh.port or 5432, "dbname": wh.database,
                            "user": READER_ROLE, "password": s.warehouse_reader_password, "schema-filters-type": "all"},
            })
            r.raise_for_status()
            db = r.json()

        existing = {c["name"] for c in client.get("/api/card").json()}
        for name, sql in QUESTIONS.items():
            if name in existing:
                continue
            client.post("/api/card", json={
                "name": name, "display": "table", "visualization_settings": {},
                "dataset_query": {"type": "native", "database": db["id"], "native": {"query": sql.strip()}},
            }).raise_for_status()
        print(f"metabase ready at {s.metabase_url}: database id {db['id']}, {len(QUESTIONS)} questions", flush=True)


if __name__ == "__main__":
    main()
