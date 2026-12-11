# ADR-0003 — Orchestrate review runs with a plain-Python state machine on the bus

**Engagement:** Claims Workbench — Florida first-payment pilot
**Author:** FDE
**Date:** 2026-12-10
**Status:** accepted
**Deciders:** repo owner, 2026-12-10 (orchestration design, section 12, resolved decision 1)
**Consulted:** —
**Source revision:** claims-workspace@11ac6d3
**Confidence:** Decision confirmed. The state machine itself is not built yet (review-writeback milestone); today `services/workers/orchestrator.py` runs a linear pipeline.

## Decision
The outer review workflow is a plain-Python state machine driven by RabbitMQ events through the inbox and outbox, with run state in Postgres; each LLM step implements `AgentStep.run(step_ctx) -> StepResult` with a bounded tool loop.

## Question
What runs and persists the per-claim review workflow?

## Context
The platform already has a transactional outbox, idempotent inbox consumers and Postgres (`claims_core/outbox.py`, `bus.py`). The same workflow must run on Azure, on-prem and fully offline. Approvals must bind to our own events (`draft_sha256`, `claim_version`).

## Options

### A — Plain Python state machine with an `AgentStep` seam **← recommended**
Tables `review_run`, `run_step`, `checkpoint`, `model_call_cache`; one active run per `(claim_id, workflow_id)`; statuses `pending → running → waiting_human | waiting_event → completed | superseded | failed`.
**Cost:** Moderate; we write the run model. **Reversibility:** Moderate; the seam lets a framework implement single steps later. **Trade-off:** No framework tooling for graphs or replays; we build tracing and evals ourselves.

### B — LangGraph
**Rejected because:** a second state and checkpoint model next to the outbox and inbox, plus dependency churn.

### C — Microsoft Agent Framework
**Rejected because:** young Python API; its workflow runtime duplicates bus-driven state. Kept as a candidate for inner steps.

### D — Foundry Agent Service
**Rejected because:** threads and state live in Azure, there's no on-prem or offline equivalent, it adds a second state store for claim text, and approvals are hard to bind to our events.

## Consequences
**Accepted:** Runs wait on rows and events without holding workers. A new `claim_version` supersedes the run; unchanged steps are reused via `step_key`.
**Follow-on work:** Migration `0003` and the orchestrator refactor (review-writeback milestone).
**Revisit if:** Inner steps need multi-agent planning that a hand-rolled loop can't express cleanly.
