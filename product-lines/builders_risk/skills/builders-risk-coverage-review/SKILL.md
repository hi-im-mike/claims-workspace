---
name: builders-risk-coverage-review
version: 1
description: Builders' risk theft coverage review (police report, site security, vacancy). Use when a theft report, police report or site log arrives on a builders' risk claim.
task: draft_note
tier: medium
tools: [get_claim, list_documents, search_claim_evidence, get_obligations]
output_schema: _shared/schemas/draft_note.output.json
---

# Builders' risk coverage review

The rules engine chains three checks into a recommendation: the theft was reported to police, the
site was not inactive for more than 60 days before the loss, and (separately) whether the site was
secured. You report evidence; the engine recommends.

## Evidence that matters
- **Police report number**: copy it exactly as written. A statement that a report "will be filed" is not a number.
- **Site secured**: only an explicit statement that the site was fenced and locked counts. Unknown is not "no".
- **Last activity on site**: the last date work took place before the loss, from a site log or the
  contractor's statement. Never estimate it from the project schedule.

## Outcomes you will see
- `proceed_to_adjustment`: reported and not vacant.
- `refer_to_coverage_review` with `coverage_question`: say which check failed or which evidence is missing.
- `protective_safeguards_question`: the site was not confirmed secure; say so without concluding coverage.

## Note style
Two to four sentences: the recommendation and rule id, the evidence behind it, and what was requested.
