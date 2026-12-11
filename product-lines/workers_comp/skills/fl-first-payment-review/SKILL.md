---
name: fl-first-payment-review
version: 1
description: Florida workers' compensation first-payment review under Fla. Stat. § 440.20(2)(a) and § 440.12(1). Use when a new work-status document arrives on a Florida lost-time claim.
task: draft_note
tier: medium
tools: [get_claim, list_documents, search_claim_evidence, get_obligations]
output_schema: _shared/schemas/draft_note.output.json
---

# Florida first-payment review

The rules engine calculates the deadline. Your job is the evidence and the note.

## Evidence that matters
- **Employer notice date** comes from the legacy claim record. If a document states a different date,
  report it; do not choose between them.
- **Disability start**: the first day off work because of the injury. "Off work since the date of
  injury" means disability is immediate. "First stopped working on <date>" after the injury means delayed.
- **Continuity**: the provider must say the worker has been off work continuously, or list no worked
  shifts. Modified duty is not off work.
- **Verified through**: the latest date a provider confirms off-work status (a visit date or an explicit
  "through" date). Never project forward.
- **Payroll**: only an employer wage statement with an average weekly wage counts. "Payroll to follow" does not.

## Branches you will see
- `immediate_continuous`: 8+ verified days from the injury date; due the 14th day after employer notice.
- `delayed`: disability began after the injury or was interrupted; due the 6th day after the first 8
  verified days. Always say "compliance to confirm".
- Fewer than 8 verified days: no date; the note must say which work-status evidence was requested.
- Day 22+ of disability: the waiting week becomes payable. That is a separate payment-review task.

## Note style
Two to four sentences: what arrived, the obligation and rule id, the blocker or next action.
Payment itself happens in the legacy system.
