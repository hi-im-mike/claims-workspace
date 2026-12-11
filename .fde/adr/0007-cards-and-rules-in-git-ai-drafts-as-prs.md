# ADR-0007 — Keep cards, widgets, rule packs and mappers in git; AI drafts arrive as PRs

**Engagement:** Claims Workbench — Florida first-payment pilot
**Author:** FDE
**Date:** 2026-12-10
**Status:** accepted
**Deciders:** repo owner, 2026-12-10 (orchestration design, section 12, resolved decision 5)
**Consulted:** —
**Source revision:** claims-workspace@11ac6d3
**Confidence:** Confirmed; `product-lines/` already holds cards, packs, mappers and runtime skills.

## Decision
Cards, widgets, rule packs and mappers are files in git under `product-lines/`; AI-drafted changes arrive as pull requests, and publish happens on merge plus approval.

## Question
Where are configuration artifacts stored and how do changes get reviewed?

## Context
These artifacts decide what the agent can do and what deadline is shown. They need diffs, history, review and rollback. The team already reviews code in PRs.

## Options

### A — Git + PRs **← recommended**
**Cost:** Low. **Reversibility:** Cheap. **Trade-off:** Non-engineers (compliance) need a PR-reading habit or a studio UI over the PR.

### B — Database-backed admin UI
**Rejected because:** needs its own versioning, review and audit; diffs are harder to read; drift from fixtures is likely.

### C — Mixed (rules in DB, cards in git)
**Rejected because:** splits one change across two review paths.

## Consequences
**Accepted:** Rule publish is triggered by merge plus approval, producing an immutable `rule_pack_version`. The rules engine's store records published versions.
**Follow-on work:** Publish job on merge (rules-authoring milestone).
**Revisit if:** Compliance can't work in PRs even with a studio UI.
