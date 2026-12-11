# System map

**Engagement:** Claims Workbench — Florida first-payment pilot
**Author:** FDE
**Date:** 2026-12-10
**Status:** draft
**Source revision:** claims-workspace@11ac6d3
**Confidence:** `[confirmed]` from module docstrings, `docker-compose.yml`, the migrations and `services/workers/__main__.py` at this revision. Services that compose names but that have no code yet are marked *planned*. Runtime behavior beyond the tests in `tests/` is `[inferred]`.

## Flow (Florida first payment)

```
legacy-sim ──/api/v2/changes──> change-feed ──outbox──> relay ──> RabbitMQ (topic exchange claims.events)
                                                                     │
  legacy.document.added ──> worker-indexer (OCR, chunk, embed, claim+client scope) ──> document.indexed
  document.indexed ──────> worker-extractor (grounded, cited facts) ─────────────────> review.fact.proposed
  new claim / new facts ─> worker-orchestrator ─> mapper ─> rules (HTTP) ─> obligation.calculated ─> review.prepared
  review.approved ───────> worker-writeback (planned) ─> append_claim_note (operation_id) ─> legacy.note.appended | .unconfirmed
```

Every producer writes its state change and its event in one transaction (`claims_core/outbox.py`); every consumer dedupes on the inbox table in the same transaction as its effect (`claims_core/bus.py`). Each consumer has a durable queue and a `<consumer>.dlq`.

## Services

| Service | Entry point | What it does |
|---|---|---|
| `legacy-sim` | `services/legacy_sim/app.py` | Vendor-style legacy API over CSV, with quirks and fault injection (`traces/legacy-sim.md`) |
| `rules` | `services/rules/rules_engine/app.py` (own image) | Jurisdiction-layered rule packs, chaining, versioned publish; HTTP contract in `services/rules/contract/` (ADR-0002) |
| `migrate` | `claims_core/migrate.py` | Alembic upgrade to `heads`, seeds the demo clock (ADR-0020) |
| `api` | `services/workbench_api/app.py` | Health, system status, event stream, demo admin, agent tools as JSON and MCP over SSE at `/mcp` |
| `relay` | `services/workers/relay.py` | Publishes committed outbox rows with publisher confirms |
| `change-feed` | `services/workers/change_feed.py` | Legacy changes → events; cursor and events commit together |
| `worker-indexer` | `services/workers/indexer.py` | OCR (Tesseract), chunking, embeddings, claim- and client-scoped storage |
| `worker-extractor` | `services/workers/extractor.py` | Facts only from the workflow's fact list, each quoting the cited page (`claims_core/evidence.py`) |
| `worker-orchestrator` | `services/workers/orchestrator.py` | Facts → card mapper → rules → provisional obligation → review |
| `web` | `web/` via nginx | Workbench UI (`index.html`, `app.js`, `card-host.js`): sign-in, queue with inline cards, claim panel with the fullscreen card, intake, scorecard; the proposal and demo at `demo.html` |
| `widgets` | `services/workbench_api/widget_origin.py` | Dedicated widget origin: serves card templates with per-card CSP and `frame-ancestors` (plan 6.4) |
| `worker-writeback`, `intake`, `etl`, `shadow-scoring`, `evals` | — | *planned*; see `05-delivery-plan.md` |

## Persistence

- **Workbench Postgres + pgvector** (`postgres`, volume `workbench-data`): `outbox`, `inbox`, `documents`, `document_chunks` (vector dimension from `EMBEDDING_DIM`), `facts`, `obligations`, `reviews`, `approvals`, `writeback_operations`, `assignments`, `followups`, `access_grants`, `intake_items`, `intake_cursors`, `rule_packs`, `audit.entries`, `demo_clock`, `change_feed_cursor` (`migrations/versions/0001_*`, `0002_*`).
- **Warehouse Postgres** (`warehouse`): reserved for the warehouse milestone.
- **Legacy CSVs** (`legacy-data` volume, seeded from `data/legacy-seed/`).
- **Rule packs and cards** in git under `product-lines/` (ADR-0007).

## Boundaries and seams

| Seam | Port | Implementations | Chosen by |
|---|---|---|---|
| Legacy | `LegacyClaimsPort` | `csv_http`, `fake` | `LEGACY_ADAPTER` |
| Chat model | `ChatModelPort` | Foundry (tiers), offline stub | `AI_PROVIDER` + `FOUNDRY_ENDPOINT` |
| Embeddings | `EmbeddingPort` | Foundry, offline | same |
| Identity | `IdentityPort` | `dev`, `entra` (*planned*) | `IDENTITY_PROVIDER` |
| Intake | `IntakeSourcePort` | `registry` (*planned*) | `INTAKE_SOURCES` |
| Rules | `RulesPort` | HTTP | `RULES_BASE_URL` |

All selection happens in `packages/claims_adapters/factory.py`.

## Agent tools

Read-only, claim-bound by a per-step run token (`claims_core/run_tokens.py`, `tools.py`), exposed as JSON at `/api/tools` and as MCP at `/mcp/sse`. There is no write tool.

## Gaps and risks
- `[confirmed]` `/api/admin/*` is unauthenticated demo control, gated only by `DEMO_ADMIN=1`. It must be off outside demos.
- `[confirmed]` No approval, fact confirmation or write-back yet, so every obligation is provisional.
- `[unverified]` The Foundry adapter has only been tested against a mocked HTTP endpoint.
- `[confirmed]` `factory.py` imports `claims_adapters/identity/*` and `claims_adapters/intake/registry.py`, which don't exist yet; calling `identity()` or `intake_sources()` fails until those milestones land.
