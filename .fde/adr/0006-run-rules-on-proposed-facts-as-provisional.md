# ADR-0006 — Run rules on proposed facts and label the obligation provisional

**Engagement:** Claims Workbench — Florida first-payment pilot
**Author:** FDE
**Date:** 2026-12-10
**Status:** accepted
**Deciders:** repo owner, 2026-12-10 (orchestration design, section 12, resolved decision 4)
**Consulted:** —
**Source revision:** claims-workspace@11ac6d3
**Confidence:** Confirmed; provisional obligations are already produced (`migrations/versions/0002_review_context.py`, `claims_core/workflow.py`). Re-running on confirmation needs `review.fact.confirmed` handling (review-writeback milestone).

## Decision
Rules run on proposed facts before an adjuster reviews them; the resulting obligation is labeled provisional and recomputed when facts are confirmed.

## Question
Should the deadline be computed before the adjuster has confirmed the facts?

## Context
Same-day freshness is the product's point: the adjuster should open a claim and already see the likely due date and blockers. But a fact the adjuster hasn't confirmed can be wrong.

## Options

### A — Compute on proposed facts, label provisional, re-run on confirm **← recommended**
**Cost:** Low. **Reversibility:** Cheap. **Trade-off:** Two computations per claim; UI must make "provisional" unmistakable.

### B — Compute only after confirmation
**Rejected because:** the queue can't be sorted by urgency until someone has opened each claim, which defeats the point.

### C — Compute on proposed facts without labeling
**Rejected because:** presents a model-dependent date as if it were decided.

## Consequences
**Accepted:** Every obligation stays provisional until fact confirmation exists. The card view must show it.
**Follow-on work:** `review.fact.confirmed` → re-run mapper and rules (review-writeback); provisional label in the card (UI).
**Revisit if:** Adjusters treat provisional dates as final in shadow mode.
