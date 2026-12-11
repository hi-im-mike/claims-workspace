# ADR-0013 — Deliver live card updates by host-page SSE forwarded over the bridge

**Engagement:** Claims Workbench — Florida first-payment pilot
**Author:** FDE
**Date:** 2026-12-10
**Status:** proposed
**Deciders:** pending — repo owner (orchestration design, section 12, deferred decision 1)
**Consulted:** —
**Source revision:** claims-workspace@11ac6d3
**Confidence:** Recommendation only. The API already has an SSE event stream (`services/workbench_api/routes/events.py`); per-card streams are not built.

## Decision
*Recommended:* the host page opens `GET /api/cards/{run_id}/stream` and forwards view patches to the widget as `x-claims/notifications/view-patched`; hosts without the extension (Teams) pull `card.get_view`.

## Question
How do card widgets get live updates?

## Context
Widgets run in an opaque-origin sandbox with empty `connectDomains` and hold no tokens (ADR-0005). Events carry references only, so the stream re-reads the `card_view` projection on each relevant event.

## Options

### A — Host-page SSE forwarded over the bridge, pull fallback in Teams **← recommended**
**Reversibility:** Cheap. **Trade-off:** A workbench-only protocol extension.

### B — Widget opens its own SSE with a short-lived ticket
**Rejected because (provisionally):** needs a CORS-allowed `connectDomains` origin and a ticket flow, and puts network access inside the sandbox.

### C — Polling everywhere
**Rejected because (provisionally):** same-day freshness and load; still the fallback path.

## Consequences
**If accepted:** `Last-Event-ID = view_version` resume, 15 s heartbeats, full `card.get_view` on gaps; the widget ignores stale versions.
**Revisit if:** Teams adds a push channel for widgets.
