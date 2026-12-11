---
name: claims-fde-workspace
description: How the Claims Workbench repo uses the vendored FDE skills and its committed .fde/ workspace (charter, access register, system map, ADRs, traces). Use before reading or writing anything under .fde/, when adding or superseding an ADR, when code cites a .fde/ path, or when choosing which FDE skill fits a milestone.
---

# Claims Workbench FDE workspace

The vendored FDE skills (see `.cursor/skills/README.md`) all resolve a workspace first. In this repo that is settled:

- **Location:** `.fde/` at the repo root. Don't set `FDE_WORKSPACE` and don't create a sibling `../claims-workspace-fde/`.
- **Committed:** yes. Artifacts go through PR review like code (ADR-0001).
- **Charter:** `.fde/00-engagement.md`. Read it before running any FDE skill; don't re-run `fde-orient` unless the engagement changes shape.

Follow `.cursor/skills/_shared/workspace-conventions.md` for the layout and the artifact header. Use `claims-workspace@<short SHA>` as the source revision.

## What's there

| Path | What | Update when |
| --- | --- | --- |
| `00-engagement.md` | Charter: ask, scope, constraints, open questions | Scope, sponsor or definition of done changes |
| `00b-access.md` | Access register (legacy vendor API, Gmail, Entra, Foundry, replay set) | An access request moves state |
| `01-environment.md` | How to build, run and test, including workarounds | A workaround is found or removed |
| `02-system-map.md` | Services, flow, persistence, evidence | A service, queue or table is added |
| `05-delivery-plan.md` | Milestones, dependencies, waves | A milestone merges or changes order |
| `adr/` | Decisions, numbered, never deleted | See below |
| `traces/` | Business-operation traces (`legacy-sim.md`, ...) | Code cites a new trace |

Operator docs that aren't engagement artifacts live in `docs/`: `docs/runbook.md` and `docs/integrations/`.

## ADRs

- Next number = highest in `.fde/adr/` + 1. Zero-padded, kebab-case slug, `solution-design` template.
- Code already cites `.fde/adr/0002-rules-engine-python-swappable.md` and `.fde/traces/legacy-sim.md`. Never renumber or rename a cited file; grep for `.fde/` before moving anything.
- A reversed decision gets a new ADR with `Status: accepted` that says what it supersedes, and the old one changes only its status line to `superseded by ADR-NNNN`.
- Deferred decisions are ADRs with `Status: proposed` and a recommendation. When the user decides, flip the status, fill in Deciders, and add the date. Don't write a second ADR for the same question.
- Keep `.fde/adr/README.md` (the index) in sync.

## Which FDE skill for which milestone

| Milestone | Start with |
| --- | --- |
| Review and write-back | `blast-radius`, `characterization-tests`, `safe-change`, then `agent-action-safety` for the approval and write path |
| Identity and authorization | `security-compliance-check`, `contract-design` for the `current_principal` contract |
| Intake (Gmail, Graph, Slack, Salesforce) | `integration-adapter`, `contract-design`, `test-data-strategy` (no real mail in fixtures) |
| Product lines | `requirements-to-spec` per line, `solution-design` for card schema changes |
| Warehouse | `data-archaeology`, `data-pipeline-work`, `db-change-management` |
| Evals | `ai-evaluation`, `verification-plan` |
| Rules authoring | `contract-design` (rules contract), `agent-action-safety` (authoring scope), `change-control-navigation` (two-person publish) |
| Tracing | `observability-gap` |
| Pilot go-live | `release-readiness`, `deploy-runbook`, `post-deploy-watch`, `handover-pack` |

## Never in `.fde/`

Real claim, claimant or employee data; secrets or connection strings (name the env var instead); tenant IDs, client IDs or mailbox addresses from a real tenant. The Elena claim and the demo cast in `docs/proposal-facts.md` are fictional; say so when you quote them.
