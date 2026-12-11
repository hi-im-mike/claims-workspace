# ADR-0012 — Target WCAG 2.2 AA with automated axe checks and a manual screen-reader pass

**Engagement:** Claims Workbench — Florida first-payment pilot
**Author:** FDE
**Date:** 2026-12-10
**Status:** accepted
**Deciders:** repo owner, 2026-12-10 (orchestration design, section 12, resolved decision 10)
**Consulted:** —
**Source revision:** claims-workspace@11ac6d3
**Confidence:** Decision confirmed; widget tests are not built yet (evals milestone).

## Decision
Card widgets and the workbench UI target WCAG 2.2 AA, enforced by automated axe checks in CI widget tests plus a manual screen-reader pass per card release.

## Question
What accessibility bar do widgets and the workbench meet, and how is it checked?

## Context
The Teams widget guide covers only labels, keyboard-reachable scroll areas and not relying on color. The demo (`web/index.html`) already restores focus after re-render and uses ARIA roles.

## Options

### A — WCAG 2.2 AA, axe in CI, manual screen-reader pass per release **← recommended**
**Cost:** Moderate. **Reversibility:** Cheap. **Trade-off:** Manual pass adds release time.

### B — Teams guide minimum only
**Rejected because:** too thin for a primary work tool used all day.

### C — Automated checks only
**Rejected because:** axe misses focus order, announcements and reading order.

## Consequences
**Accepted:** Light and dark contrast, visible focus, 24 px minimum targets, real buttons with outcome labels, focus survives live re-render, one polite status region.
**Follow-on work:** Playwright + axe container (evals); `card-tokens.css` contrast values (UI).
**Revisit if:** The client has its own accessibility standard.
