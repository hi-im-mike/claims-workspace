# ADR-0008 — Require two-person approval to publish a rule pack

**Engagement:** Claims Workbench — Florida first-payment pilot
**Author:** FDE
**Date:** 2026-12-10
**Status:** accepted
**Deciders:** repo owner, 2026-12-10 (orchestration design, section 12, resolved decision 6: "for now")
**Consulted:** compliance not yet named
**Source revision:** claims-workspace@11ac6d3
**Confidence:** Decision confirmed. Today `/packs/publish` accepts a single `X-Role: compliance` header (`services/rules/rules_engine/app.py`).

## Decision
Publishing a rule pack version needs two people: the author and a compliance approver, who must be different identities.

## Question
Who may publish a rule version that will decide statutory deadlines?

## Context
A wrong rule silently moves every affected deadline. AI may draft rule changes (ADR-0004), so a human author and an independent human approver are both needed.

## Options

### A — Two-person (author + compliance approver) **← recommended**
**Cost:** Moderate; identity-backed approvals in the rules service. **Reversibility:** Cheap to relax later. **Trade-off:** Slower urgent fixes.

### B — Single compliance approver (current header)
**Rejected because:** no separation of duties; the header isn't tied to a verified identity.

### C — Automated publish when the gate passes
**Rejected because:** the gate checks consistency and coverage, not legal correctness.

## Consequences
**Accepted:** Urgent statutory changes still go through two people; plan an on-call compliance approver.
**Follow-on work:** Rules-authoring milestone replaces the header with verified, distinct approvers and emits `rule_pack.published`.
**Revisit if:** Compliance proposes a different control, or volume of rule changes makes two-person review a bottleneck.
