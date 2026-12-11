# Warehouse ETL, shadow scoring and Metabase

The warehouse stands in for the Fabric copy: its own Postgres (`warehouse` service, `warehouse-data`
volume, host port 5433), loaded nightly and about a day behind. Live work never reads it.

## Nightly load

`python -m warehouse_etl` (compose service `etl`) checks every `ETL_POLL_SECONDS`. Once the demo
clock passes `ETL_RUN_HOUR` (02:00 Eastern), it loads `source_through = today - ETL_LAG_DAYS`, once per
day. On Jun 9 that means activity through Jun 8, so the Jun 9 clinic note isn't in it yet.

| Layer | Source | Contents |
| --- | --- | --- |
| `bronze.legacy_rows` | `GET /api/v2/export/{table}?through=` on the legacy system | Raw vendor rows per load, replaced per `source_through` |
| `bronze.events` | Workbench `outbox` (the event log), `occurred_at` before the end of `source_through` | Envelopes with references only |
| `silver.*` | Bronze, parsed with the legacy adapter's mapping | Typed current state. No claimant names, loss descriptions or note text. Unparseable rows go to `silver.rejects`. |
| `gold.claim_facts` | Silver | One row per claim: first compensation payment, first payment due (latest `obligation.calculated`), on time, review counts |
| `gold.kpi_daily` | Gold facts | KPIs per `period_end`, overall (`dimension = 'all'`) and per team |
| `gold.scorecard_snapshots` | KPIs | First payment on time (`due`, `on_time`), open claims |
| `ml.risk_score_shadow` | Shadow scoring | Claim-level scores, restricted to model QA |

When a load finishes, `fabric.refresh.completed` (`source_through`, `rows_loaded`) and
`scorecard.snapshot.published` (`period_end`, `on_time`, `due`) go to the workbench outbox. Event ids
are derived from the date, so rerunning a day is safe. A load whose events didn't reach the outbox is
re-published on the next tick.

An unpaid obligation counts as late once its due date is on or before `source_through`. Before
that it's neither on time nor late.

```bash
make etl                                   # load now, through today - lag
docker compose run --rm etl python -m warehouse_etl --through 2026-06-08
make clock AS_OF=2026-06-16                # the scheduler then loads through Jun 15 on its own
make scorecard                             # GET /api/analytics/scorecard as a department head
```

`/api/analytics/scorecard`, `/api/analytics/kpis/{metric}` and `/api/analytics/refreshes` return
aggregates only. Department heads, compliance and platform see every team. Supervisors see their own
team. Adjusters get 403 and requests without a session get 401. The caller comes from
`workbench_api.deps.current_principal` (session cookie or bearer token), like every other route.

## Analytics profile

```bash
make analytics        # mlflow (:5000), shadow-scoring, metabase (:3000)
make shadow-score     # score the latest published load now
make metabase-setup   # first-run Metabase: admin user, warehouse connection, starter questions
```

**Shadow scoring** runs after each published load. It trains a scaled logistic regression on
`gold.claim_facts` and logs params, metrics and the model to MLflow. The model is registered as
`claims-escalation-shadow`. Scores go to `ml.risk_score_shadow`, and `risk_score.shadow.computed`
carries `run_id`, `model_version`, `source_through` and `rows_loaded`. The proposal's target is
supervisor escalation within 30 days. That history doesn't exist yet, so the label is a proxy: in
review, a blocked obligation, or a missed first payment. Treat the scores as a pipeline check, not a
model. They never reach the adjuster queue.

**Metabase** connects as `warehouse_reader`, a login role created by the ETL bootstrap. It can read
the `gold` schema only: no `bronze`, `silver`, `ml` or `etl`, so no raw vendor rows or claim-level scores.
`make metabase-setup` creates the admin user (`METABASE_ADMIN_EMAIL` / `METABASE_ADMIN_PASSWORD`),
the "Claims warehouse" database and three questions: department scorecard, KPIs by team, and open
claims by product line. To add the connection by hand instead, use host `warehouse`, port 5432,
database `warehouse`, user `warehouse_reader`, password `WAREHOUSE_READER_PASSWORD`. Metabase's
own sample database and its example questions stay alongside.
