# ADR-0019 — Ship our own `card-tokens.css` with Fluent 2 token names, inlined into each widget

**Engagement:** Claims Workbench — Florida first-payment pilot
**Author:** FDE
**Date:** 2026-12-10
**Status:** proposed
**Deciders:** pending — repo owner (orchestration design, section 12, deferred decision 7)
**Consulted:** —
**Source revision:** claims-workspace@11ac6d3
**Confidence:** Recommendation only.

## Decision
*Recommended:* define CSS variables named after Fluent 2 tokens (`--colorNeutralForeground1`, ...) with light and dark values in our own `card-tokens.css`, inlined at publish so every widget stays single-file.

## Question
Where do widget colors, type and spacing come from?

## Options

### A — Own `card-tokens.css`, Fluent token names, inlined **← recommended**
**Trade-off:** We maintain the values.
### B — Load Fluent web components or tokens from a CDN
**Rejected because (provisionally):** needs `resourceDomains`, opening the CSP and adding a runtime dependency.
### C — Keep the demo's hardcoded palette (`web/walkthrough.css`)
**Rejected because (provisionally):** no dark theme, which Teams requires.

## Consequences
**If accepted:** The demo palette becomes accent values; the workbench UI moves to the same variables.
**Revisit if:** Microsoft publishes an inlinable, CSP-safe Fluent tokens file.
