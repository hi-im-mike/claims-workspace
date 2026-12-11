# ADR-0001 — Record architecture decisions as ADRs in a committed `.fde/` workspace

**Engagement:** Claims Workbench — Florida first-payment pilot
**Author:** FDE
**Date:** 2026-12-10
**Status:** accepted
**Deciders:** repo owner, 2026-12-10
**Consulted:** —
**Source revision:** claims-workspace@11ac6d3
**Confidence:** Confirmed. Code already cites `.fde/` paths (`services/rules/contract/README.md`, `packages/claims_adapters/legacy/csv_http.py`).

## Decision
Engagement artifacts and ADRs live in `.fde/` at the repo root, are committed, and are reviewed in PRs like code.

## Question
Where do decisions and engagement artifacts live, and are they part of the repository?

## Context
The engagement is short (8 weeks) and has to leave the client able to continue without the FDE. Several agents and branches build milestones in parallel and need one place to read decisions from. Code comments already point at `.fde/adr/0002-*` and `.fde/traces/legacy-sim.md`.

## Options

### A — Committed `.fde/` in the repo **← recommended**
Follows the vendored FDE workspace conventions (`.cursor/skills/_shared/workspace-conventions.md`).
**Cost:** Low. **Reversibility:** Cheap. **Trade-off:** Artifacts are visible to everyone with repo access, so they must never hold claim data or secrets.

### B — Ignored `.fde/` or a sibling `../claims-workspace-fde/`
**Rejected because:** code already cites `.fde/` paths, and parallel branches couldn't see each other's decisions.

### C — Decisions only in PR descriptions and chat
**Rejected because:** PR text isn't versioned with the code it describes, and the handover would depend on a forge search.

## Consequences
**Accepted:** ADRs are numbered and never deleted; reversals supersede. `.fde/adr/README.md` is the index. Plan-level decisions made outside the repo (orchestration design, section 12) are copied in as ADRs 0003–0019.
**Follow-on work:** Keep the index current (`claims-fde-workspace` skill).
**Revisit if:** The client asks for engagement notes to live outside their repository.
