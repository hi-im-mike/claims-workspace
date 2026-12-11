# ADR-0016 — Use one combined review card backed by separate fact-confirmed and approved events

**Engagement:** Claims Workbench — Florida first-payment pilot
**Author:** FDE
**Date:** 2026-12-10
**Status:** proposed
**Deciders:** pending — repo owner (orchestration design, section 12, deferred decision 4)
**Consulted:** adjusters, in discovery
**Source revision:** claims-workspace@11ac6d3
**Confidence:** Recommendation only; worth checking with adjusters in weeks 1–2.

## Decision
*Recommended:* one card widget covers fact confirmation and note approval, but each emits its own event (`review.fact.confirmed`, `review.approved`), and "Approve note" is disabled with "Confirm facts first" until facts are confirmed.

## Question
Are fact review and note approval two screens or one?

## Options

### A — One combined card, separate events **← recommended**
**Trade-off:** A busier fullscreen view.
### B — Two separate screens
**Rejected because (provisionally):** the adjuster loses context between confirming facts and approving the note that cites them.

## Consequences
**If accepted:** Confirming or editing a fact re-runs mapper and rules (ADR-0006) and voids any prior approval.
**Revisit if:** Supervisors need to confirm facts that adjusters then approve.
