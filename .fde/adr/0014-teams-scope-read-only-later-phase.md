# ADR-0014 — Put Teams in a later phase as a read-only summary with a deep link

**Engagement:** Claims Workbench — Florida first-payment pilot
**Author:** FDE
**Date:** 2026-12-10
**Status:** proposed
**Deciders:** pending — repo owner and compliance (orchestration design, section 12, deferred decision 2)
**Consulted:** compliance not yet named
**Source revision:** claims-workspace@11ac6d3
**Confidence:** Recommendation only, pending compliance's view on HTML widget content not being exportable through Teams export APIs.

## Decision
*Recommended:* Teams is out of the pilot. In a later phase, a bot sends the `summary` audience view (status, due date, blockers, deep link; no excerpts), read-only, with "Open in workbench".

## Question
How far does the pilot go into Teams?

## Context
Teams docs say not to authorize on `activity.from`, so approvals there can't be bound to a verified user. Microsoft notes HTML widget content can't currently be exported, which is a records concern for claim-related content.

## Options

### A — Later phase, read-only summary plus deep link **← recommended**
### B — Teams in the pilot, read-only
**Rejected because (provisionally):** adds a bot, an adapter and a compliance review to an 8-week pilot for little adjuster value.
### C — Approvals in Teams via a validated token
**Rejected because (provisionally):** approval binding requires a verified user identity that the invoke doesn't reliably carry.

## Consequences
**If accepted:** The `teams` audience stays `enabled: false` in cards until the phase starts.
**Revisit if:** Compliance accepts non-exportable widget content, or Teams carries verified user identity on widget tool calls.
