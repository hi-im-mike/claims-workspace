# Delivery plan

**Engagement:** Claims Workbench — Florida first-payment pilot
**Author:** FDE
**Date:** 2026-12-10
**Status:** draft
**Source revision:** claims-workspace@11ac6d3
**Confidence:** Milestone boundaries and file ownership are agreed for the parallel build. Order beyond wave 1 depends on what merges first.

All milestone branches stack on `cursor/claims-docker-stack-586b`. Shared-file rules are in `.cursor/skills/claims-parallel-milestones/SKILL.md` and ADR-0020.

## Milestones

| Milestone | Owns | Depends on | Blocks |
|---|---|---|---|
| Review and write-back | Migration `0003`; state-machine refactor of `workflow.py`; `orchestrator.py`; `workers/writeback.py`; `claims_core/review.py`; claim and review routes | Base; `deps.current_principal` (soft) | UI, most evals |
| Identity and authorization | `claims_adapters/identity/{dev,entra}.py`; `workbench_api/deps.py`; `routes/auth.py`; `authz.py`; migration `0004` if needed | Base | UI login, authz evals, intake authz |
| Intake | `services/intake_gateway/`; `claims_adapters/intake/*`; `routes/intake.py`; migration `0005` if needed | Base | UI intake list, intake evals |
| Product lines | Card restructure and overlays; card schema and lint; `cards.py`; mappers and runtime skills for the other six lines; migration `0006` if needed | Base; widget runtime from UI for real widgets | UI card host, evals for other lines |
| Warehouse | `services/warehouse_etl/`; `docker/analytics.Dockerfile`; shadow scoring; `routes/analytics.py` | Base | UI scorecard |
| Rules authoring | `services/rules/` publish gate and two-person publish; rules-authoring MCP scope; migration `0007` if needed | Base | — |
| Evals | `evals/`; compose `evals` profile; Playwright + axe | Everything for full coverage; harness can start now | Release |
| UI | `web/`; WC `widget.html`; `routes/cards.py` | Review-writeback, identity, product lines | — |
| Tracing | `claims_core/telemetry.py` plus hooks | All of the above | — |
| Skills and docs | `.cursor/skills/` (vendored FDE + `claims-*`), `.fde/`, `docs/runbook.md`, `docs/integrations/` | Base | — |

Agent tooling (MCP servers and the `claims-stack-docker`, `claims-rabbitmq-ops`, `foundry-model-tiers` skills) is on its own branch, `cursor/agent-tooling-mcp-d239`.

## Waves

1. **Now, in parallel:** review-writeback, identity, intake, warehouse, product lines, rules authoring, evals harness, skills and docs.
2. **After review-writeback, identity and product lines merge:** UI, then full evals (card view, Playwright, approval and reconciliation).
3. **Last:** tracing.

## Pilot timeline (from `docs/fde-engagement.md`)

| Weeks | Focus | Exit |
|---|---|---|
| 1–2 | Discovery | Live read and write access proven against the real legacy system; replay set approved; baseline handling time and error rates |
| 3–5 | Florida shadow pilot | Cited evidence, versioned rule, missing-data handling and access tests pass; no writes |
| 6–8 | Controlled write-back | One approved note action written and reconciled, or draft plus deep link; handoff and go/no-go |
