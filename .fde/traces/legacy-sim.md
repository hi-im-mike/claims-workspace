# Trace — legacy claims system (simulated vendor API)

**Engagement:** Claims Workbench — Florida first-payment pilot
**Author:** FDE
**Date:** 2026-12-10
**Status:** draft
**Source revision:** claims-workspace@11ac6d3
**Confidence:** `[confirmed]` for the simulator and adapter at this revision (`services/legacy_sim/app.py`, `packages/claims_adapters/legacy/csv_http.py`, `mapping.py`, `resilience.py`). The real vendor's behavior is `[unverified]`; the simulator encodes habits common to legacy claims APIs, not a specific product.

Cited by `packages/claims_adapters/legacy/csv_http.py`. The adapter is the only code that knows vendor field names; `mapping.py` translates them to domain models and nothing past it sees `CLM_NO` or `NOTE_TXT`.

## Surface

| Operation | Vendor endpoint | Adapter method |
|---|---|---|
| Claims for an adjuster | `GET /api/v2/claims` | `list_assigned` |
| One claim / snapshot | `GET /api/v2/claims/{id}` | `get_claim`, `get_snapshot` |
| Documents | `GET /api/v2/claims/{id}/documents`, `GET /api/v2/documents/{file_id}/content` | `list_documents`, `get_document` |
| Notes, payments, audits | `GET /api/v2/claims/{id}/{notes,payments,audits}` | `list_notes`, `list_payments`, `list_audits` |
| Change feed | `GET /api/v2/changes?since=<seq>` | `changes_since` |
| Note lookup by external ref | `GET /api/v2/notes/search?claim=&ext_ref=` | `find_note_by_operation_id`, `count_notes_by_operation_id` |
| Append note | `POST /api/v2/claims/{id}/notes` with `EXT_REF`, `VER_NO`, `NOTE_TXT`, `USR_ID` | `append_claim_note` |
| Nightly extract | `GET /api/v2/export/{table}?through=<date>` (CSV) | warehouse milestone |

`/admin/*` (scenarios, faults, clock, reset, state) is demo control, not vendor surface.

## Vendor habits the adapter must survive

| Habit | Simulator behavior | Adapter posture |
|---|---|---|
| Business errors with HTTP 200 | `{"status":"ERROR","error":{"code":"E404"…}}` | Reads the envelope; `E404` → `LegacyNotFound`, `E5xx` → `LegacyUnavailable` (retryable), others → `LegacyError` |
| Malformed payloads | Fault `malformed` returns truncated JSON | `LegacyError("malformed payload")` without echoing the body |
| Slow responses | Fault `slow` sleeps 8 s | Every call has a timeout (`LEGACY_TIMEOUT_SECONDS`, default 3) |
| Mixed date formats, numbers as strings | Several formats per field | `mapping.parse_datetime` / date parsers with an explicit format list |
| **No duplicate check on writes** | A retried POST with the same `EXT_REF` creates a second note | Writes are **never** retried in the adapter |
| **Timeout after commit** | Fault `timeout_after_commit` commits the note, then sleeps 15 s | Timeout or transport error → `LegacyWriteUnconfirmed(operation_id)`; the caller reconciles via `notes/search?ext_ref=` before any retry |

Reads use `retry_read` (exponential backoff with full jitter, idempotent reads only) behind a circuit breaker (5 failures in 30 s opens it for 20 s).

## Write-back sequence (target, once the write-back milestone lands)

1. `review.approved` (binds `draft_sha256` + `claim_version`) → outbox.
2. Writer derives a stable `operation_id` and records it in `writeback_operations` before calling the vendor.
3. `append_claim_note` → receipt (`RCPT_NO`, `NOTE_ID`) → `legacy.note.appended`.
4. On `LegacyWriteUnconfirmed` → `legacy.note.unconfirmed` → reconciler calls `count_notes_by_operation_id`: 1 means it committed (record the receipt), 0 means safe to retry once, more than 1 is a duplicate incident.

## Questions for the real vendor
- Is there an external-reference field on notes, and can we search by it? Without it, reconciliation by `operation_id` isn't possible and the pilot falls back to draft plus deep link.
- Does the change feed have a durable sequence, and how far back can it replay?
- Rate limits, maintenance windows, and whether a service identity can write notes attributed to the approving adjuster.
