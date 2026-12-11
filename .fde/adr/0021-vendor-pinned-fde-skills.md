# ADR-0021 — Vendor pinned FDE skills into `.cursor/skills/` with attribution

**Engagement:** Claims Workbench — Florida first-payment pilot
**Author:** FDE
**Date:** 2026-12-10
**Status:** accepted
**Deciders:** repo owner, 2026-12-10
**Consulted:** —
**Source revision:** claims-workspace@11ac6d3
**Confidence:** Confirmed: copies are byte-identical to upstream at the pinned commit. Upstream hasn't runtime-tested Cursor as a host.

## Decision
Copy five packs (`fde-core`, `fde-ai`, `fde-data`, `fde-platform`, `fde-operate`) from rpraharaj/forward-deployed-engineer at commit `cfcd4be9e1c27777e05c9c7a3016eb7793ab64e4` into `.cursor/skills/` using the upstream installer, keep them unmodified, and record attribution and the MIT license in `.cursor/skills/README.md` and `LICENSE-fde-skills.txt`.

## Question
How do agents working in this repo get the FDE procedures, and how do we keep them stable?

## Context
Several agents work on this repo in parallel and in cloud environments; anything not in the repo isn't reliably available to them. Upstream is young and changing fast (multiple commits a day), so following `main` would change agent behavior without review.

## Options

### A — Vendor a pinned snapshot of the needed packs **← recommended**
**Cost:** Low; about 860 KB of Markdown. **Reversibility:** Cheap. **Trade-off:** Manual refreshes; we must not edit vendored folders.

### B — Git submodule
**Rejected because:** Cursor discovers skills at `.cursor/skills/<name>/SKILL.md`; the upstream layout (`<pack>/skills/<name>`) would need symlinks, and cloud checkouts often skip submodules.

### C — Each developer installs locally
**Rejected because:** cloud agents and parallel workers wouldn't have them; behavior would differ per machine.

### D — Vendor all seven packs
**Rejected because:** `fde-migration` and `fde-product` don't fit this engagement and would add noise to skill selection.

## Consequences
**Accepted:** Repo-specific guidance goes in `claims-*` skills, never in vendored files. Refreshes follow `.cursor/skills/README.md` and are reviewed like dependency bumps.
**Revisit if:** Upstream publishes a Cursor plugin with pinned versions.
