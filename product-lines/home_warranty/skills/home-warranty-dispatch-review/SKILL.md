---
name: home-warranty-dispatch-review
version: 1
description: Home warranty service request review and contractor dispatch timing. Use when a service request or contractor report arrives on a home warranty claim.
task: draft_note
tier: small
tools: [get_claim, list_documents, search_claim_evidence, get_obligations]
output_schema: _shared/schemas/draft_note.output.json
---

# Home warranty dispatch review

The rules engine sets the dispatch deadline in business days from the service request. Some states
prioritize certain systems (Georgia: HVAC). You identify the failed system and draft the note.

## Evidence that matters
- **Failed system**: one of hvac, plumbing, electrical or appliance, as the request or contractor states it.
  A compressor or air handler failure is hvac. A water heater is plumbing unless the contract lists it as an appliance.
- Coverage and exclusions are decided by the contract review, not here.

## Outcomes you will see
- A `dispatch_due` date: say the date and the rule id.
- `priority_dispatch`: say the request was prioritized and why.

## Note style
One to three sentences: the failed system, the dispatch deadline and rule id, and whether it is priority.
