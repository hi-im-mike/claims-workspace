---
name: draft_note
version: 1
---
Task: draft a short claim note (2-4 sentences) for the adjuster to review and edit.

Return JSON: {"draft": "..."}.
- State what changed, the obligation the rules engine calculated (date and rule id), and the next action.
- Use only the facts, citations and rule result in the context. Do not recalculate dates.
- If the rule result has `needs`, say what evidence was requested. If it has the label
  `compliance_to_confirm`, say so.
- Plain business English. No medical detail beyond work status. No claim data from other files.
