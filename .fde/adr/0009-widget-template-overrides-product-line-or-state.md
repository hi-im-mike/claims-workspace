# ADR-0009 — Allow widget template overrides only at product-line or state level

**Engagement:** Claims Workbench — Florida first-payment pilot
**Author:** FDE
**Date:** 2026-12-10
**Status:** accepted
**Deciders:** repo owner, 2026-12-10 (orchestration design, section 12, resolved decision 7)
**Consulted:** —
**Source revision:** claims-workspace@11ac6d3
**Confidence:** Decision confirmed; overlays aren't implemented yet (product-lines milestone).

## Decision
`widget.template` may be overridden only at the product-line or state layer; `widget.params` may be set at any layer (product line, state, county, city).

## Question
At which layers may a card replace its widget template?

## Context
Cards layer product line → state → county → city. County and city differences are usually labels or local notes (for example a holiday calendar), not different UIs. Each template is a separate thing to test in two themes, five widths and with axe.

## Options

### A — Template at product line or state; params anywhere **← recommended**
**Cost:** Low. **Reversibility:** Cheap to widen. **Trade-off:** A genuinely different county UI needs a params-driven variant.

### B — Template overridable at every layer
**Rejected because:** template sprawl multiplies widget tests and audits.

### C — One template per product line only
**Rejected because:** some states have materially different review tasks.

## Consequences
**Accepted:** The card schema check rejects template overrides below state. `tools` and `widget.actions` can only narrow; `security_policy` can only narrow.
**Follow-on work:** Overlay resolution and lint (product lines).
**Revisit if:** A county needs a different task, not just different labels.
