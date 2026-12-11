# ADR-0020 — Build milestones in parallel with pre-assigned migration IDs joined by a merge revision

**Engagement:** Claims Workbench — Florida first-payment pilot
**Author:** FDE
**Date:** 2026-12-10
**Status:** accepted
**Deciders:** repo owner, 2026-12-10 (milestone split for the parallel build)
**Consulted:** milestone owners
**Source revision:** claims-workspace@11ac6d3
**Confidence:** Confirmed; `claims_core/migrate.py` upgrades to `heads` since commit 57fc210.

## Decision
Remaining milestones are built on parallel branches stacked on `cursor/claims-docker-stack-586b`, each with a pre-assigned Alembic revision (`0003` review-writeback, `0004` identity, `0005` intake, `0006` product-lines, `0007` rules-authoring) whose `down_revision` is `0002`; the integrator adds one merge revision, and migrate upgrades to `heads`.

## Question
How do several branches add schema changes and touch shared files without serial merges or conflicts?

## Context
Eight or more milestones are independent of each other at the schema level but share a few files (`events.py`, `config.py`, `.env.example`, `app.py`, `docker-compose.yml`). Serializing them would waste the parallelism.

## Options

### A — Pre-assigned IDs off `0002`, merge revision, append-only shared files **← recommended**
**Cost:** Low. **Reversibility:** Cheap. **Trade-off:** One extra merge revision; the integrator must resolve list-style conflicts.

### B — Serial migrations, each branch rebases and renumbers
**Rejected because:** every merge forces every other branch to renumber and re-test.

### C — One shared "schema" branch that everyone depends on
**Rejected because:** becomes a bottleneck and couples unrelated milestones.

## Consequences
**Accepted:** The shared-file conventions in `.cursor/skills/claims-parallel-milestones/SKILL.md` are binding. Warehouse uses its own database and needs no workbench migration.
**Follow-on work:** The merge revision once two or more milestone migrations land.
**Revisit if:** Two milestones need to alter the same table in conflicting ways.
