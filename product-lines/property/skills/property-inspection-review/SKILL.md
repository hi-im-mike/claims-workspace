---
name: property-inspection-review
version: 1
description: Property first-notice review and inspection scheduling. Use when a first notice of loss or inspection document arrives on a property claim.
task: draft_note
tier: medium
tools: [get_claim, list_documents, search_claim_evidence, get_obligations]
output_schema: _shared/schemas/draft_note.output.json
---

# Property inspection review

The rules engine sets the inspection deadline from the notice date and the property's jurisdiction.
Your job is the evidence and the note.

## Evidence that matters
- **Date of loss** comes from the legacy claim record. If the first notice states a different date,
  report both; do not choose.
- **Cause of loss**: name the peril the document states (wind, water, fire, theft, hail, flood). Wind
  with water intrusion is a wind loss. Do not infer a cause the document does not state.
- Mitigation already dispatched is context, not a fact the rules use.

## Outcomes you will see
- An `inspection_due` date: say the date and the rule id.
- `documentation_required` with `wind_mitigation_report` (Miami-Dade, wind losses): say the report was requested.
- `building_permit_history` in needs (City of Miami): say permit history was requested.
- Rules labeled `illustrative` are sample rules; do not describe them as statutory.

## Note style
Two to four sentences: what arrived, the inspection deadline and rule id, and what was requested.
