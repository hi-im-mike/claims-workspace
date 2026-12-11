# ADR-0011 — Host the review card fullscreen in the claim panel and inline in queue previews

**Engagement:** Claims Workbench — Florida first-payment pilot
**Author:** FDE
**Date:** 2026-12-10
**Status:** accepted
**Deciders:** repo owner, 2026-12-10 (orchestration design, section 12, resolved decision 9)
**Consulted:** —
**Source revision:** claims-workspace@11ac6d3
**Confidence:** Decision confirmed; UI not built yet.

## Decision
The workbench claim panel runs the card widget in `fullscreen` mode (Overview/Evidence/Activity tabs allowed there), and queue previews use `inline`.

## Question
How does the workbench host card widgets, given the Teams guidance is written for inline chat?

## Context
In the workbench, review is the adjuster's main task, not a chat side note. Teams defines exactly two display modes; adding a third would mean a third code path.

## Options

### A — Fullscreen in the claim panel, inline in queue previews **← recommended**
**Cost:** Low. **Reversibility:** Cheap. **Trade-off:** Fullscreen tabs deviate from Teams inline guidance (documented as a workbench deviation).

### B — Inline everywhere
**Rejected because:** evidence review and fact confirmation need vertical space and more than 4–5 fields.

### C — A workbench-only layout mode
**Rejected because:** a third rendering path the Teams host would never exercise.

## Consequences
**Accepted:** Inline stays glanceable and tab-free with at most two primary actions.
**Follow-on work:** `card-host.js` widget-level loading and handshake-timeout states (UI).
**Revisit if:** Adjusters want to work from queue previews without opening claims.
