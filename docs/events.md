# Event catalog

The single naming source for the proposal page and the demo (`proposal-data.js`, `walkthrough.js`, inline steps in `demo.html`).

## Conventions

- **Events** are facts that already happened: `<area>.<thing>.<past-tense verb>`.
- **Commands** ask for something to happen: `snake_case` verbs, such as `append_claim_note`. They are never listed as events.
- Queue messages carry **references** (claim ID, document ID, and version). Excerpts, prompts, draft text, and features stay in restricted stores.

## Envelope

Every durable event carries these fields:

```json
{
  "event_id": "evt-…",
  "event_type": "obligation.calculated",
  "schema_version": 1,
  "occurred_at": "2026-06-09T08:44:00-04:00",
  "correlation_id": "review-FL-10428-v7",
  "tenant_id": "demo-client",
  "subject_ref": "claim/FL-10428"
}
```

## Catalog

Walkthrough times are Eastern, June 2026.

| # | Event | Producer → consumers | When | Walkthrough stage |
| --- | --- | --- | --- | --- |
| 1 | `legacy.claim.created` | Legacy adapter → workbench, document discovery | Jun 1 · 09:12. First report accepted (`claim_version: 1`). | Legacy intake |
| 2 | `legacy.document.added` | Legacy adapter (change feed or poll) → indexing queue | Jun 9 · 08:39. Clinic note appears in the live manifest (`claim_version: 7`). | Legacy intake (second beat) or its own stage |
| 3 | `document.indexed` | OCR and indexing worker → claim search, readiness checks | Jun 9 · 08:41 | OCR & indexing |
| 4 | `review.fact.proposed` | Evidence extraction worker → adjuster review | Jun 9 · 08:43. Candidate facts with page citations. | Evidence extraction |
| 5 | `obligation.calculated` | Rules engine → adjuster queue, supervisor exceptions | Jun 9 · 08:44. Due Jun 15, blocker `employer_payroll_pending`, rule `FL-440.20(2)(a)-v1`. | Florida rules |
| 6 | `review.prepared` | Review orchestrator → adjuster workbench, supervisor queue | Jun 9 · 08:45 | Human review |
| 7 | `review.approved` | Workbench API → write-back outbox | Jun 9 · on approval. Binds `draft_sha256` + `claim_version`. Any edit after this voids the approval. | Human review → write-back |
| — | *command* `append_claim_note` | Write-back adapter, using a scoped app identity and a stable `operation_id` | after `review.approved` | Legacy write-back |
| 8 | `legacy.note.appended` | Write-back adapter → claim activity, restricted audit | When the legacy receipt returns. Carries `operation_id` and `legacy_receipt`. | Legacy write-back |
| 8a | `legacy.note.unconfirmed` | Write-back adapter → reconciliation job | A timeout after a possible commit. Reconcile by `operation_id` before any retry. | Legacy write-back (eval) |
| 9 | `fabric.refresh.completed` | Reporting pipeline → BI refresh, shadow features | Jun 9 · 02:00, `source_through: 2026-06-08` | Fabric refresh |
| 10 | `risk_score.shadow.computed` | Shadow scoring job (MLflow) → restricted model QA | Example run. Target: supervisor escalation within 30 days. Evaluation only. | Risk scoring |
| 11 | `scorecard.snapshot.published` | Aggregate reporting job → department scorecard | Period ending Jun 8. 192 of 200 on time (96%). | Leadership analytics |
| 12 | `review.evidence.requested` | Workbench API (card action `review.request_evidence`) → claim activity, card stream | The adjuster asks for an open item, such as employer payroll. Records a follow-up; carries `need` and `followup_id`. | Human review |

## Renames from the ChatGPT export

| Was | Now | Why |
| --- | --- | --- |
| `legacy.claim.created` with `claim_version: 7` on Jun 1 | `legacy.claim.created` v1 (Jun 1) + `legacy.document.added` v7 (Jun 9) | Version 7 can't exist at creation. The Jun 9 arrival is what proves same-day freshness. |
| `legacy.claim.updated · version 7` (inline `steps`) | `legacy.document.added` | Matches the catalog |
| `workbench.review.ready` | `review.prepared` | Past tense, same area as `review.approved` |
| `legacy.note`, `legacy.note.awaiting_approval` | `review.approved`, `legacy.note.appended`, `legacy.note.unconfirmed` | One event per fact. "Awaiting approval" is a state, not an event. |
| `fabric.refresh` | `fabric.refresh.completed` | Past tense |
| `ml.risk_score.shadow` | `risk_score.shadow.computed` | Past tense. "Shadow" stays visible. |
| `scorecard.snapshot.available` | `scorecard.snapshot.published` | Past tense, says who acted |

## Delayed-onset eval (rules)

| Fixture | Inputs | Expected |
| --- | --- | --- |
| Continuous | notice Jun 1, off work Jun 1 → Jun 9 verified | `first_payment_due: 2026-06-15`, branch `immediate_continuous` |
| Delayed, as of Jun 9 | notice Jun 1, off work from Jun 5, verified through Jun 9 | branch `delayed`, `first_payment_due: null`, `needs: disability_through_2026-06-12` |
| Delayed, as of Jun 12+ | same, verified through Jun 12 | `first_payment_due: 2026-06-18`. Label it "compliance to confirm." |
