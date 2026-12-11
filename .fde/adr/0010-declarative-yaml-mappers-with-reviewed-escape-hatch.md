# ADR-0010 — Write mappers as declarative YAML with a reviewed Python escape hatch

**Engagement:** Claims Workbench — Florida first-payment pilot
**Author:** FDE
**Date:** 2026-12-10
**Status:** accepted
**Deciders:** repo owner, 2026-12-10 (orchestration design, section 12, resolved decision 8)
**Consulted:** —
**Source revision:** claims-workspace@11ac6d3
**Confidence:** Confirmed; `packages/claims_core/mappers.py` implements the closed expression set and the WC first-payment mapper uses it.

## Decision
Mappers are declarative YAML using a small closed expression set (field paths, date arithmetic, min/max, enums, verified-through predicates); a registered Python function with typed inputs and outputs is allowed only with engineer review.

## Question
What format do fact-to-rule-input mappers use?

## Context
Mappers must be easy to lint, diff and draft with AI help (ADR-0004), and safe to run. A few mappings will need logic the expression set can't express.

## Options

### A — Declarative YAML + reviewed escape hatch **← recommended**
**Cost:** Low. **Reversibility:** Cheap. **Trade-off:** The expression set must be extended deliberately.

### B — Python per card
**Rejected because:** harder for compliance to read, harder to lint, and AI drafts would be arbitrary code.

### C — A general expression language (for example full JSONLogic or CEL)
**Rejected because:** more power than needed; harder to guarantee pure, bounded evaluation.

## Consequences
**Accepted:** Mappers are pure, versioned and pinned on the run with `rule_pack_version`. Golden fixtures (the Elena variants) are required per mapper.
**Follow-on work:** Mappers for the other six lines (product lines).
**Revisit if:** Escape-hatch functions become common, which would mean the expression set is missing something.
