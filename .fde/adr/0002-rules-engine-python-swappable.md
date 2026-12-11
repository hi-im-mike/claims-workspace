# ADR-0002 — Build the rules engine in Python behind a language-neutral HTTP contract

**Engagement:** Claims Workbench — Florida first-payment pilot
**Author:** FDE
**Date:** 2026-12-10
**Status:** accepted
**Deciders:** repo owner; recorded retroactively from the rules-engine commit (53620cc)
**Consulted:** —
**Source revision:** claims-workspace@11ac6d3
**Confidence:** Confirmed from `services/rules/contract/README.md`, `services/rules/pyproject.toml` and the contract fixtures. Written after the build, so the alternatives below are reconstructed rather than evaluated beforehand.

## Decision
The rules engine is a separate Python (FastAPI) service whose only interface is the HTTP contract in `services/rules/contract/`; any implementation that passes the contract fixtures can replace it.

## Question
How should deterministic, versioned, jurisdiction-layered deadline rules be implemented so they can be audited now and replaced later?

## Context
Deadlines must come from versioned rules, never a model (`docs/claims-workbench.md`). Rules layer product line → state → county → city and chain (FL-440.20 depends on FL-440.12 day counts). The platform is Python. A faster or more strongly typed engine (for example Rust/Axum) may be wanted later, and compliance will want to review rule semantics independently of the workbench code.

## Options

### A — Own service in Python with an explicit contract **← recommended**
`openapi.json`, JSON Schemas for packs and requests/responses, replay fixtures, invalid-pack fixtures, canonical-JSON `pack.sha256`.
**Cost:** Moderate (contract and fixtures up front). **Reversibility:** Cheap; swap by replaying fixtures side by side, then changing `RULES_BASE_URL`. **Trade-off:** One more container and an HTTP hop on every evaluation.

### B — A library inside the platform package
**Rejected because:** rules would share a release train and dependency set with the workbench, and a non-Python replacement would need a rewrite of every caller.

### C — Off-the-shelf rules engine (Drools, a DMN engine, json-logic only)
**Rejected because:** layering with `extend`/`replace` per key and named statutory calculators aren't native; we'd write them as extensions anyway and add a JVM or vendor dependency. (`jsonlogic.py` is used inside the engine for conditions, grafted from this option.)

### D — Do nothing (rules in prompts or in code paths per state)
**Rejected because:** violates "rules decide deadlines" and can't be versioned, published or replayed.

## Consequences
**Accepted:** Published `(product_line, pack_version)` is immutable; rollback is a new version. The contract README is the authority on semantics; changes to `/packs/publish` update fixtures in the same PR.
**Follow-on work:** Two-person publish replaces the single `X-Role: compliance` header (ADR-0008, rules-authoring milestone).
**Revisit if:** Evaluation latency or throughput becomes a bottleneck, or compliance requires a certified engine.
