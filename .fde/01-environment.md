# Environment

**Engagement:** Claims Workbench — Florida first-payment pilot
**Author:** FDE
**Date:** 2026-12-10
**Status:** draft
**Source revision:** claims-workspace@11ac6d3
**Confidence:** Commands are taken from the `Makefile`, `docker-compose.yml` and `tests/conftest.py` at this revision. The iptables workaround was observed on one cloud VM, not on a developer laptop.

The operator runbook is `docs/runbook.md`. This file records only how the environment behaves and the workarounds.

## Prerequisites
- Docker Engine with Compose v2. Nothing else is needed for the offline stack.
- Python 3.12 only if you run tests outside containers.

## Run
- Whole stack: `make up` (builds `claims-platform:local` and `claims-rules:local`).
- Until the remaining milestones land, several compose services have no code yet. Bring up the subset in `docs/runbook.md` ("Start").
- Everything defaults to offline: `AI_PROVIDER=offline`, `IDENTITY_PROVIDER=dev`, `INTAKE_SOURCES=mailpit`, `LEGACY_ADAPTER=csv`. Copy `.env.example` to `.env` only when you need to change something.

## Test
- `make unit` runs `pytest -q tests` in the `api` container and the rules engine's tests in the `rules` container.
- `tests/conftest.py` skips DB-backed tests when Postgres isn't reachable, so a green run outside Docker can hide skipped tests. Check the skip count.
- `make evals` needs the `evals/` directory from the evals milestone.

## Workarounds
| Symptom | Cause | Workaround | Repo change? |
|---|---|---|---|
| Containers can't reach each other (API can't reach `legacy-sim`, migrate hangs) on a cloud VM | A leftover legacy-iptables `FORWARD DROP` policy | `sudo iptables-legacy -I FORWARD -i br-+ -j ACCEPT` and `sudo iptables-legacy -I FORWARD -o br-+ -j ACCEPT` | No, host quirk |
| `embedding size mismatch` after switching to Foundry | `EMBEDDING_DIM` must match the deployment and is baked into the schema at first migrate | Set it before the first `migrate`; otherwise recreate the `workbench-data` volume (destructive, needs approval) | No |
| OCR misreads dates in generated documents | Tesseract 5.x and proportional fonts | Fixtures render in Courier (commit d7dcd37) | Already done |
