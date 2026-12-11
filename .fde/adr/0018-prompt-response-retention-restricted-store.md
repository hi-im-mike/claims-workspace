# ADR-0018 — Retain prompts and responses in a restricted encrypted store with a 90-day TTL

**Engagement:** Claims Workbench — Florida first-payment pilot
**Author:** FDE
**Date:** 2026-12-10
**Status:** proposed
**Deciders:** pending — repo owner and compliance (orchestration design, section 12, deferred decision 6)
**Consulted:** compliance not yet named
**Source revision:** claims-workspace@11ac6d3
**Confidence:** Recommendation only; the retention period is a compliance decision.

## Decision
*Recommended:* prompts and model responses are kept in a restricted, encrypted store with a 90-day TTL, referenced (not embedded) from traces and `run_step`.

## Question
Do we keep model inputs and outputs, and where?

## Context
Control 5: model input is minimized and the audit store is restricted. Debugging extraction errors and answering "why did the draft say this" needs the actual prompt and response.

## Options

### A — Restricted encrypted store, TTL **← recommended**
### B — Keep nothing
**Rejected because (provisionally):** extraction errors and disputes become impossible to investigate.
### C — Keep them in traces
**Rejected because (provisionally):** trace backends are broadly readable and not designed for claim data.

## Consequences
**If accepted:** `model_call_cache` and audit entries point to stored bodies by reference; access is logged.
**Revisit if:** Compliance sets a different period or forbids retention.
