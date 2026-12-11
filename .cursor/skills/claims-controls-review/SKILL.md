---
name: claims-controls-review
description: Check a Claims Workbench change against the five controls and the orchestration principles (claim-scoped retrieval, document text is never an instruction, approval bound to draft_sha256 + claim_version, idempotent write-back with operation_id reconciliation, references-only queues, rules decide deadlines). Use when writing or reviewing code, prompts, events, tools, cards or widgets that touch claims, documents, AI calls or write-back.
---

# Claims controls review

Source of truth: `docs/claims-workbench.md` ("Five controls"), `docs/events.md`, and the accepted ADRs in `.fde/adr/`. If this skill and those disagree, they win; flag the drift.

Work through the list for the files in the diff. Report each item as **pass**, **fail** (with `path:line`), or **n/a**. A fail on 1–6 blocks the change; don't trade it against other benefits.

## The checks

1. **Permissions before data.** Every claim read, search, tool call and write goes through `claims_core.authz.require_claim_access` (or the run-token gateway for agent tools) *before* data is fetched. Search repeats the scope in the SQL predicate (`claims_core/search.py`). Filtering after retrieval is a fail.
2. **Document text is evidence, never instruction.** Text from documents, email, Teams or Slack can't pick a tool, tier, claim, action or recipient. Instruction-like text is flagged as `embedded_instructions` and otherwise ignored (`claims_core/evidence.py`). The model only returns facts from the workflow's fact list, each quoting text that appears on the cited page.
3. **Tools are bound by the run token.** `claim_id` and `tenant_id` come from the token, never from model arguments. The tool is in the token's allowlist. There is no write tool for agents (`claims_core/tools.py`, `run_tokens.py`).
4. **Approval binds the exact text and version.** `review.approved` carries `draft_sha256` and `claim_version`; the API recomputes both. Any edit, reassignment or new `claim_version` voids it.
5. **Write-back is idempotent and reconciles.** Only `review.approved` → outbox → `append_claim_note`, with a stable `operation_id`. Writes are never retried blindly; a timeout raises `LegacyWriteUnconfirmed` → `legacy.note.unconfirmed`, and the reconciler looks the note up by `operation_id` first (`claims_adapters/legacy/csv_http.py`).
6. **Rules decide deadlines.** No model output computes a date or picks a rule branch. Facts → the card's deterministic mapper → rules engine. Obligations on unconfirmed facts are labeled provisional (ADR-0006).
7. **Queues carry references.** Event payloads hold IDs, versions and hashes. Excerpts, prompts, drafts and OCR text stay in Postgres. New events follow `<area>.<thing>.<past-tense verb>`, are added to `docs/events.md` and `claims_core/events.py`, and are emitted through the outbox in the same transaction as the state change.
8. **Consumers are idempotent.** Consumers dedupe on the inbox table in the same transaction as their effect (`claims_core/bus.py`).
9. **Minimal model input, no content in logs.** Logs, traces and exceptions don't echo claim text, prompts or responses. Vendor payloads aren't echoed on parse errors.
10. **Offline parity.** The change works with `AI_PROVIDER=offline` and no credentials. Anything that needs Foundry, Entra or Gmail has a stub or mock and a test that runs without them.
11. **Cards and widgets** (when present): widget HTML holds no claim data; actions are only those in the resolved `widget.actions`; approval actions come from the workbench audience only; at most two primary actions per mode.

## Tests that should exist

For any change to these paths, look for a test that would fail if the control broke: a prompt-injection document (`make scenario-injection`), a tool call with a foreign `claim_id`, an edited draft after approval, a timeout after commit (`make fault-timeout`) followed by reconciliation, and a duplicate delivery. Missing tests are findings, not passes.

## Output

A short table (check, result, evidence) and, for each fail, the smallest fix. Don't paste claim text, OCR output or prompts from logs into the review.
