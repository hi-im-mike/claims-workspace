---
name: financial-services-acknowledgment-review
version: 1
description: Credit protection and debt cancellation claim acknowledgment. Use when a claim form or account statement arrives on a financial services claim.
task: draft_note
tier: medium
tools: [get_claim, list_documents, search_claim_evidence, get_obligations]
output_schema: _shared/schemas/draft_note.output.json
---

# Financial services acknowledgment

The rules engine sets the acknowledgment deadline from the notice date, and flags balances above the
second-review threshold. You report the evidence and draft the acknowledgment note.

## Evidence that matters
- **Protected balance**: the outstanding balance on the account statement, as a number. Never add
  fees or interest the statement does not show.
- **Unemployed since**: the first day of involuntary unemployment from the employer letter or claim form.
- Account numbers stay out of the note.

## Outcomes you will see
- An `acknowledgment_due` date: say the date and the rule id.
- `second_review_required`: say a second reviewer is needed for the balance.
- `balance` in needs: say the account statement was requested.

## Note style
Two to three sentences: what arrived, the acknowledgment deadline and rule id, and any second review.
