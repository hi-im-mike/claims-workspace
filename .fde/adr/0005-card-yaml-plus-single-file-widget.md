# ADR-0005 — Define cards as YAML plus a single-file HTML/JS widget on the MCP Apps bridge

**Engagement:** Claims Workbench — Florida first-payment pilot
**Author:** FDE
**Date:** 2026-12-10
**Status:** accepted
**Deciders:** repo owner, 2026-12-10 (orchestration design, section 12, resolved decision 3)
**Consulted:** —
**Source revision:** claims-workspace@11ac6d3
**Confidence:** Decision confirmed. Today's `product-lines/workers_comp/card.yaml` predates the widget block; the product-lines and UI milestones implement the format.

## Decision
A card is a `card.yaml` definition (workflow, tools, skills, tiers, mapper and rule-pack refs, checkpoints, budget, widget block) plus one static `widget.html` that speaks the MCP Apps protocol over `postMessage`, so the same widget runs sandboxed in the workbench and can later be sent into Teams.

## Question
What is a card, and how is its UI built so it works in the workbench and in Teams?

## Context
Teams HTML widgets require one HTML file with inline CSS and JS and no frameworks; the existing demo (`web/index.html`) is already vanilla HTML/JS. Widgets must never hold claim data or tokens.

## Options

### A — YAML definition + single-file widget, MCP Apps bridge **← recommended**
Widgets are served from a dedicated origin into `<iframe sandbox="allow-scripts">` with a per-card CSP; data and actions go through the host; Teams UX guidelines apply, with documented workbench deviations.
**Cost:** Moderate (runtime, host, tokens). **Reversibility:** Moderate. **Trade-off:** No component framework; we maintain `card-runtime.js` and `card-tokens.css`.

### B — React components in the workbench SPA
**Rejected because:** not sendable to Teams as an HTML widget, and couples card releases to UI releases.

### C — Adaptive Cards only
**Rejected because:** too limited for fact confirmation and evidence review in fullscreen.

## Consequences
**Accepted:** The widget can only request actions the YAML lists and the host authorizes. `card_sha` includes `widget_sha` and is pinned on the run.
**Follow-on work:** Card schema and lint (product lines), widget runtime and card host (UI), widget tests (evals).
**Revisit if:** Teams drops or changes the HTML widget protocol.
