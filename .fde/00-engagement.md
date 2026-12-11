# Engagement charter — Claims Workbench, Florida first-payment pilot

**Engagement:** Claims Workbench — Florida first-payment pilot
**Author:** FDE
**Date:** 2026-12-10
**Status:** draft
**Source revision:** claims-workspace@11ac6d3
**Confidence:** The scope, controls and pilot shape are confirmed from `docs/claims-workbench.md` and `docs/fde-engagement.md`. The client's legacy system, compliance owner and sponsor are not named yet, so everything about live access is `[unverified]`.

## Workspace
- **Location:** `.fde/` in the repo root
- **Committed to VCS:** yes (ADR-0001)
- **Decided by:** repo owner, 2026-12-10
- **Packs needed:** `fde-core` + `fde-ai` + `fde-platform` + `fde-data` + `fde-operate`, vendored in `.cursor/skills/` (ADR-0021)

## The ask
**As stated:** "A 2-month engagement, up to 20 hours a week, aimed at one Florida workflow from the Claims Workbench proposal. … one queue, one rule, one write action." (`docs/fde-engagement.md`)
**Requested by:** the client's claims organization (not named in the repo)
**Sponsor:** `[unverified]` — the claims leader who owns adjuster throughput and Florida compliance

## The real problem
Adjusters miss or nearly miss Florida's first-payment deadline (Fla. Stat. § 440.20(2)(a), § 440.12(1)) because the evidence arrives as documents in a legacy system, and the clock depends on reading them correctly the same day. The workbench should find and cite that evidence, let versioned rules compute the deadline, and leave the decision with the adjuster. It must not become a system that decides payments.

## Definition of done
From `docs/claims-workbench.md` ("What I'd ship first") and the 8-week plan:
- Shadow pilot on one Florida queue: cited evidence, the versioned first-payment rule, missing-data handling, and access tests all pass, with no writes.
- Controlled write-back of one action, `append_claim_note`, approved by an adjuster and reconciled by `operation_id`. Fallback if the vendor can't give a reliable write and receipt: an editable draft plus a deep link.
- Payment stays in the legacy system.
- A written handoff and a go/no-go recommendation for the next states.

## Archetype
**AI workflow / agent delivery** with a large **integration** component (legacy vendor API, intake channels, Entra, Foundry). The `fde-ai` path governs the AI steps; `fde-platform` governs the legacy and intake adapters.

## Constraints
| Constraint | Detail | Source |
|---|---|---|
| Time | 8 weeks at up to 20 h/week | `docs/fde-engagement.md` |
| Compliance regime | Florida workers' comp statutory clocks; claim and medical data | `docs/claims-workbench.md` |
| Controls | Five controls; non-negotiable | `docs/claims-workbench.md`, `.cursor/skills/claims-controls-review` |
| Deployment | Same workflow on Azure hybrid or on-prem; full offline mode with no credentials | `docs/claims-workbench.md`, `.env.example` |
| Data | Only fictional claims until a compliance-approved Florida replay set exists | `docs/proposal-facts.md` |

## Stakeholders
| Name | Role | Interest | Consulted or informed |
|---|---|---|---|
| (unnamed) | Claims sponsor | Throughput, on-time first payments | Consulted |
| (unnamed) | Compliance approver | Rule correctness, two-person rule publish, records | Consulted |
| (unnamed) | Adjusters on the pilot queue | Fewer clicks, trustworthy citations | Consulted in discovery |
| (unnamed) | Legacy system vendor | Read, change-feed and note-write support | Consulted |
| (unnamed) | IT / Entra admin | App registrations, consent, role assignments | Informed, then consulted for access |

## History
Proposal and clickable demo (`web/`, `docs/claims-workbench.md`). A local docker stack on `cursor/claims-docker-stack-586b` implements the legacy simulator, rules engine, ingestion workers, grounded extraction, mappers, provisional obligations and read-only agent tools. Remaining milestones are in `05-delivery-plan.md`.

## Open questions
| # | Question | Who can answer | Blocking? |
|---|---|---|---|
| 1 | Which legacy system, and does it support reads, a change feed and an idempotent note write with a receipt? | Client IT / vendor | Yes, for write-back |
| 2 | Who approves the Florida replay set and the rule packs? | Sponsor | Yes, for the shadow pilot |
| 3 | Data residency for documents and inference: Azure region, Data Zone, or on-prem only? | Compliance | Yes, for Foundry |
| 4 | Which intake channel carries claim mail today: Gmail, an Exchange shared mailbox, or both? | Client IT | No (Mailpit covers dev) |
| 5 | Should workbench sign-in and Foundry service calls use separate Entra app registrations? | IT / security | No (see `docs/integrations/entra.md`) |
| 6 | The seven deferred design decisions (ADR-0013 to ADR-0019) | Repo owner, compliance for 0014 and 0018 | Some; see each ADR |

## Assumptions
- `[inferred]` One Florida queue is small enough to finish shadow mode inside weeks 3–5.
- `[inferred]` The vendor exposes something equivalent to the simulator's `EXT_REF` lookup, so reconciliation by `operation_id` is possible. If not, write-back falls back to draft plus deep link.
- `[confirmed]` The stack runs end to end offline (`AI_PROVIDER=offline`, `IDENTITY_PROVIDER=dev`, `INTAKE_SOURCES=mailpit`).

## Planned sequence
1. `access-and-onboarding` — legacy vendor API, Entra, Foundry and the replay set have the longest lead times (`00b-access.md`).
2. `agent-action-safety` — before the write-back milestone merges.
3. `ai-evaluation` — turn the Elena replays into release gates with the evals milestone.
4. `release-readiness` — before shadow mode starts on the real queue.

## Log
| Date | Change |
|---|---|
| 2026-12-10 | Charter created; workspace seeded with the access register, environment, system map, delivery plan, legacy trace and ADRs 0001–0021 |
