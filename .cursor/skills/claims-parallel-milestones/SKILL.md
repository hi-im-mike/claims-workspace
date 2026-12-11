---
name: claims-parallel-milestones
description: Conventions for Claims Workbench milestone branches built in parallel on cursor/claims-docker-stack-586b, so they merge without conflicts. Covers pre-assigned Alembic revision IDs, append-only events and config, the router tuple in app.py, compose service blocks, and file ownership. Use when starting a milestone branch, adding a migration, event, setting, route or compose service, or resolving a merge conflict between milestones.
---

# Parallel milestone conventions

The base branch is `cursor/claims-docker-stack-586b`. Each milestone stacks on it. ADR-0020 records why.

## Before you start

1. Branch from the current tip of the base branch, not an older SHA.
2. Check `.fde/05-delivery-plan.md` for what your milestone owns and depends on.
3. If you need a file another milestone owns, code against its contract and leave a note in your PR instead of editing it.

## Shared files

| File | Rule |
| --- | --- |
| `migrations/versions/` | Use your pre-assigned revision ID: `0003` review-writeback, `0004` identity, `0005` intake, `0006` product-lines, `0007` rules-authoring. Each sets `down_revision = "0002"`. The integrator adds one merge revision. `claims_core/migrate.py` already upgrades to `heads`. Warehouse uses its own database and has no workbench migration. |
| `packages/claims_core/events.py` | Add constants, `CATALOG` entries and `REFERENCE_KEYS` entries only. Never rename or remove. Add the event to `docs/events.md` in the same PR. |
| `packages/claims_core/config.py`, `.env.example` | Append one block per milestone, with a `# --- <milestone> ---` comment in `.env.example`. Every new setting has an offline-safe default. |
| `services/workbench_api/app.py` | Only add a router import and an entry in the router tuple. |
| `services/workbench_api/deps.py` | Identity owns it. Everyone else imports `current_principal() -> claims_core.ports.Principal`. |
| `packages/claims_core/authz.py` | Identity owns policy. Others add callers. |
| `packages/claims_core/workflow.py`, `services/workers/orchestrator.py` | Review-writeback owns them. |
| `packages/claims_core/cards.py`, `product-lines/**/card.yaml` | Product-lines owns them. |
| `docker-compose.yml` | Edit only your own service blocks. Don't reorder or reformat others. |
| `web/` | UI owns it. |
| `services/rules/` | Rules-authoring owns it. A `/packs/publish` contract change updates `contract/` fixtures and the contract README in the same PR. |
| `.fde/adr/` | Take the next free number when you open the PR. If two branches collide, the later one to merge renumbers (unless the number is already cited in code). |

## Bringing up a partial stack

Compose names services whose code may not exist on your branch yet (`worker-writeback`, `intake`, `etl`, `shadow-scoring`, `evals`). Start only what exists:

```bash
docker compose up -d --build postgres rabbitmq mailpit legacy-sim migrate rules api relay \
  change-feed worker-indexer worker-extractor worker-orchestrator
```

See `docs/runbook.md` for health checks. For Docker and RabbitMQ operations, use `claims-stack-docker` and `claims-rabbitmq-ops` from the agent-tooling branch if they're installed.

## Merge conflicts

- Lists in `events.py`, `config.py`, `.env.example` and the router tuple: keep both sides' entries.
- Two migrations that both claim the same revision ID: the one that broke the convention renumbers.
- Anything else in a file you don't own: stop and ask the owner rather than choosing a side.
