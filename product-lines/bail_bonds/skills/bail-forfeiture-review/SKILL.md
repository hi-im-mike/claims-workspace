---
name: bail-forfeiture-review
version: 1
description: Bail bond forfeiture review and the surrender or payment cure window. Use when a forfeiture notice or surrender record arrives on a bail bond claim.
task: draft_note
tier: medium
tools: [get_claim, list_documents, search_claim_evidence, get_obligations]
output_schema: _shared/schemas/draft_note.output.json
---

# Bail forfeiture review

The rules engine sets the cure deadline from the forfeiture notice date and the court's state. The
Florida rule is labeled `compliance_to_confirm`.

## Evidence that matters
- **Forfeiture notice date**: the date on the court's notice. The legacy notice date wins; report a
  different date on the notice side by side.
- **Court case number**: copy it exactly.
- **Surrender**: only a custody or surrender record counts. A promise to appear does not.

## Outcomes you will see
- A `cure_deadline` date: say the date and the rule id, and "compliance to confirm" when labeled.

## Note style
Two to three sentences: the notice, the cure deadline and rule id, and the surrender status.
