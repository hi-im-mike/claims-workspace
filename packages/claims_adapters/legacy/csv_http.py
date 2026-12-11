"""Adapter for the CSV-backed legacy simulator's vendor-style HTTP API.

Posture (see .fde/traces/legacy-sim.md): every call has a timeout; reads retry with jittered
backoff; writes are never retried here; a timed-out write raises LegacyWriteUnconfirmed so the caller
reconciles by operation_id; HTTP 200 bodies are checked for vendor errors; malformed payloads raise
without echoing the payload.
"""
from __future__ import annotations

from typing import Any

import httpx

from claims_core.models import Audit, Change, Claim, ClaimSnapshot, Document, Note, NoteReceipt, Payment
from claims_core.ports import LegacyClaimsPort, LegacyError, LegacyUnavailable, LegacyWriteUnconfirmed

from ..resilience import CircuitBreaker, CircuitOpen, retry_read
from . import mapping


class LegacyNotFound(LegacyError):
    pass


class CsvLegacyAdapter(LegacyClaimsPort):
    def __init__(self, base_url: str, timeout: float = 3.0, client: httpx.Client | None = None):
        self.client = client or httpx.Client(base_url=base_url, timeout=timeout)
        self.breaker = CircuitBreaker()

    def _unwrap(self, response: httpx.Response) -> Any:
        if response.status_code >= 500:
            raise LegacyUnavailable(f"legacy returned HTTP {response.status_code}")
        response.raise_for_status()
        try:
            body = response.json()
        except ValueError as exc:
            raise LegacyError("legacy returned a malformed payload") from exc
        if not isinstance(body, dict) or "status" not in body:
            raise LegacyError("legacy payload missing status envelope")
        if body["status"] != "OK":
            code = (body.get("error") or {}).get("code", "UNKNOWN")
            if code == "E404":
                raise LegacyNotFound(code)
            if code.startswith("E5"):
                raise LegacyUnavailable(code)
            raise LegacyError(code)
        return body.get("data")

    def _get(self, path: str, **params: Any) -> Any:
        def call() -> Any:
            self.breaker.before()
            try:
                result = self._unwrap(self.client.get(path, params=params or None))
            except (httpx.TransportError, LegacyUnavailable, LegacyError) as exc:
                if not isinstance(exc, LegacyNotFound):
                    self.breaker.failure()
                raise
            self.breaker.success()
            return result

        try:
            return retry_read(call, retry_on=(httpx.TransportError, LegacyUnavailable, LegacyError))
        except CircuitOpen as exc:
            raise LegacyUnavailable("circuit open") from exc
        except httpx.TransportError as exc:
            raise LegacyUnavailable(type(exc).__name__) from exc

    def list_assigned(self, adjuster: str | None = None) -> list[Claim]:
        rows = self._get("/api/v2/claims", **({"adjuster": adjuster} if adjuster else {}))
        return [mapping.to_claim(r) for r in rows]

    def get_claim(self, claim_id: str) -> Claim:
        return mapping.to_claim(self._get(f"/api/v2/claims/{claim_id}"))

    def get_snapshot(self, claim_id: str, version: int | None = None) -> ClaimSnapshot:
        claim = self.get_claim(claim_id)
        params = {"as_of_version": version} if version else {}
        docs = [mapping.to_document(r) for r in self._get(f"/api/v2/claims/{claim_id}/documents", **params)]
        return ClaimSnapshot(claim=claim, documents=docs, as_of_version=version or claim.claim_version)

    def list_documents(self, claim_id: str) -> list[Document]:
        return [mapping.to_document(r) for r in self._get(f"/api/v2/claims/{claim_id}/documents")]

    def get_document(self, document_id: str) -> bytes:
        def call() -> bytes:
            response = self.client.get(f"/api/v2/documents/{document_id}/content")
            if response.headers.get("content-type", "").startswith("application/json"):
                self._unwrap(response)
            response.raise_for_status()
            return response.content

        return retry_read(call, retry_on=(httpx.TransportError,))

    def changes_since(self, cursor: str | None) -> tuple[list[Change], str | None]:
        data = self._get("/api/v2/changes", since=int(cursor or 0))
        return [mapping.to_change(r) for r in data["changes"]], str(data["next"])

    def list_notes(self, claim_id: str) -> list[Note]:
        return [mapping.to_note(r) for r in self._get(f"/api/v2/claims/{claim_id}/notes")]

    def list_payments(self, claim_id: str) -> list[Payment]:
        return [mapping.to_payment(r) for r in self._get(f"/api/v2/claims/{claim_id}/payments")]

    def list_audits(self, claim_id: str) -> list[Audit]:
        return [mapping.to_audit(r) for r in self._get(f"/api/v2/claims/{claim_id}/audits")]

    def append_claim_note(self, *, operation_id: str, claim_id: str, claim_version: int, text: str, actor: str) -> NoteReceipt:
        self.breaker.before()
        try:
            response = self.client.post(
                f"/api/v2/claims/{claim_id}/notes",
                json={"EXT_REF": operation_id, "VER_NO": str(claim_version), "NOTE_TXT": text, "USR_ID": actor},
            )
        except httpx.TimeoutException as exc:
            raise LegacyWriteUnconfirmed(operation_id) from exc
        except httpx.TransportError as exc:
            self.breaker.failure()
            # The request may not have left; still unknown, so the caller must reconcile.
            raise LegacyWriteUnconfirmed(operation_id) from exc
        data = self._unwrap(response)
        self.breaker.success()
        return NoteReceipt(operation_id=operation_id, legacy_receipt=mapping.required(data, "RCPT_NO"),
                           note_id=mapping.required(data, "NOTE_ID"))

    def find_note_by_operation_id(self, claim_id: str, operation_id: str) -> Note | None:
        rows = self._get("/api/v2/notes/search", claim=claim_id, ext_ref=operation_id)
        notes = [mapping.to_note(r) for r in rows]
        return notes[0] if notes else None

    def count_notes_by_operation_id(self, claim_id: str, operation_id: str) -> int:
        return len(self._get("/api/v2/notes/search", claim=claim_id, ext_ref=operation_id))
