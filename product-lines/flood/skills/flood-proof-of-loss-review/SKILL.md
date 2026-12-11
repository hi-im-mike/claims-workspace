---
name: flood-proof-of-loss-review
version: 1
description: Flood claim review and proof-of-loss window. Use when a first notice, adjuster report or proof of loss arrives on a flood claim.
task: draft_note
tier: medium
tools: [get_claim, list_documents, search_claim_evidence, get_obligations]
output_schema: _shared/schemas/draft_note.output.json
---

# Flood proof-of-loss review

The rules engine sets the proof-of-loss deadline from the date of loss. Its rule is labeled
`compliance_to_confirm` until compliance verifies the current program guidance.

## Evidence that matters
- **Date of loss**: the date flood water entered the building. The legacy record wins; report any
  document that states a different date.
- **Cause**: flood or rising water. Wind-driven rain or a burst pipe is not a flood loss; flag it
  for the adjuster instead of recording it as flood.

## Outcomes you will see
- A `proof_of_loss_due` date: say the date and the rule id, and that compliance is to confirm.

## Note style
Two to three sentences: the date of loss, the proof-of-loss deadline and rule id, and "compliance to confirm".
