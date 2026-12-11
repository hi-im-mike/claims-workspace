# ADR-0022 — The card stream tails the outbox; card views are projected on read

**Engagement:** Claims Workbench — Florida first-payment pilot
**Author:** FDE
**Date:** 2026-12-11
**Status:** accepted
**Deciders:** repo owner, 2026-12-11
**Consulted:** —
**Source revision:** claims-workspace@b84e994
**Confidence:** Built and tested in the UI milestone (`services/workbench_api/routes/cards.py`, `claims_core/card_view.py`, `evals/test_card_view.py`). Load beyond the pilot's handful of open cards per user is untested.

## Decision
The SSE card stream (`GET /api/cards/{run_id}/stream`, and `GET /api/cards/stream?run_id=…` for a page with several cards) polls the outbox for the claim's subject once a second instead of binding a RabbitMQ queue per connection, as plan section 6.5 sketched. The card view model is computed on read from the review tables instead of being stored in a `card_view` table (plan section 4). `view_version` is the newest outbox id for the claim's subject.

## Question
How does the card stream learn that a card's view changed, and where does `view_version` come from?

## Context
Every state change that matters to a card (facts, obligation, review, checkpoint, approval, write-back, evidence request) commits an outbox event in the same transaction (ADR-0003). The outbox is the ordered event log the relay feeds RabbitMQ from, and it has an index on `subject_ref`. Events carry references only, so the stream has to re-read Postgres on every relevant event either way. A stored projection would need every writer (orchestrator, review API, write-back worker) to update it.

## Options

### A — Tail the outbox per subject, project on read **← recommended**
**Cost:** Low; no migration, no new writer duties. **Reversibility:** Cheap; the endpoint and the `view-patched` contract don't change if the trigger moves to RabbitMQ. **Trade-off:** One indexed query per open stream per second; a view is rebuilt (one legacy read and about ten queries) only when the claim's outbox moves.

### B — A RabbitMQ queue per SSE connection, stored `card_view` projection
**Rejected because:** exclusive queues per browser tab, a projection table every writer must keep in sync, and a version counter to maintain, for the same re-read of Postgres.

### C — Rebuild the view on a timer
**Rejected because:** rebuilds views that didn't change and has no natural version for `Last-Event-ID`.

## Consequences
**Accepted:** Outbox ids come from one sequence, so they work as SSE ids and as `view_version`; the widget ignores lower versions. The stream also compares the subject's event count, so a transaction that commits out of id order still triggers a push (at the same version, which the widget accepts). The multi-card stream always resends current views on reconnect instead of trusting `Last-Event-ID`, so a page never misses a card.
**Revisit if:** open cards per API instance reach the hundreds, or the outbox is pruned aggressively enough that a subject can lose its newest row.
