# ADR-0004 — Map facts to rule inputs with deterministic per-card code; AI only drafts rules offline

**Engagement:** Claims Workbench — Florida first-payment pilot
**Author:** FDE
**Date:** 2026-12-10
**Status:** accepted
**Deciders:** repo owner, 2026-12-10 (orchestration design, section 12, resolved decision 2)
**Consulted:** —
**Source revision:** claims-workspace@11ac6d3
**Confidence:** Confirmed. Runtime mappers exist (`packages/claims_core/mappers.py`, `product-lines/workers_comp/workflows/first_payment/mapper.yaml`). The offline authoring assistant is not built (rules-authoring milestone).

## Decision
At runtime, each card's deterministic mapper turns cited facts into rule inputs; AI may help author and configure rule packs and mappers offline, with human review and versioned publish, but never at decision time.

## Question
Who turns extracted facts into rule-engine inputs, and what role may AI play in the rules?

## Context
"AI finds and cites evidence. Versioned rules calculate the deadline. The adjuster decides." Rule upkeep per state is the real long-term cost (`docs/claims-workbench.md`, "Cost"), so help with authoring is valuable.

## Options

### A — Deterministic mapper per card; AI drafts offline **← recommended**
Mapper output is the pack's rule-input schema plus `missing[]` (drives evidence requests). The rules-authoring agent (tier-large) produces draft change sets with fixtures; a deterministic gate validates; humans approve.
**Cost:** Moderate. **Reversibility:** Cheap. **Trade-off:** Every new card needs a mapper and fixtures.

### B — The model fills rule inputs directly
**Rejected because:** a model would effectively pick branches (continuous vs delayed disability) that change the deadline; not auditable or replayable.

### C — No AI in rule authoring
**Rejected because:** gives up the biggest upkeep saving; the gate and two-person approval already contain the risk.

## Consequences
**Accepted:** The runtime never calls the authoring agent and only loads published versions. The authoring agent has its own MCP scope with no live claim access and no publish tool.
**Follow-on work:** Rules-authoring milestone (gate, scope, two-person publish).
**Revisit if:** Never for runtime. Authoring scope may widen if the gate proves reliable.
