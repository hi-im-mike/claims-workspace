# ADR-0017 — Use Langfuse locally and Azure Monitor in Azure for traces

**Engagement:** Claims Workbench — Florida first-payment pilot
**Author:** FDE
**Date:** 2026-12-10
**Status:** proposed
**Deciders:** pending — repo owner (orchestration design, section 12, deferred decision 5)
**Consulted:** —
**Source revision:** claims-workspace@11ac6d3
**Confidence:** Recommendation only. Until decided, the tracing milestone ships an optional OTLP exporter and no trace backend container.

## Decision
*Recommended:* OpenTelemetry GenAI spans export to Langfuse in compose and to Azure Monitor in Azure, with content capture off by default.

## Question
Which trace backend do developers and the pilot use?

## Options

### A — Langfuse locally, Azure Monitor in Azure **← recommended**
**Trade-off:** Two backends to understand.
### B — Jaeger locally
**Rejected because (provisionally):** no LLM-specific views (tokens, prompts by reference, evals).
### C — Azure Monitor only
**Rejected because (provisionally):** no offline or on-prem story.

## Consequences
**If accepted:** A `langfuse` service under a compose profile; spans never carry claim text (ADR-0018 governs bodies).
**Revisit if:** The client mandates a specific observability platform.
