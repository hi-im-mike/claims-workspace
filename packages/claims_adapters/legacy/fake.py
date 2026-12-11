"""In-memory legacy system for tests. Same port, same bad habits on demand."""
from __future__ import annotations

import itertools
from datetime import date, datetime

from claims_core.models import (
    Audit, Change, Claim, ClaimSnapshot, Document, Jurisdiction, Note, NoteReceipt, Payment,
)
from claims_core.ports import LegacyClaimsPort, LegacyError, LegacyUnavailable, LegacyWriteUnconfirmed


class FakeLegacy(LegacyClaimsPort):
    def __init__(self) -> None:
        self.claims: dict[str, Claim] = {}
        self.documents: dict[str, Document] = {}
        self.content: dict[str, bytes] = {}
        self.notes: list[Note] = []
        self.payments: list[Payment] = []
        self.audits: list[Audit] = []
        self.changes: list[Change] = []
        self.faults: list[str] = []
        self._ids = itertools.count(1)

    @classmethod
    def with_demo_claims(cls) -> "FakeLegacy":
        fake = cls()
        fake.add_claim(Claim(
            claim_id="FL-10428", product_line="workers_comp", client_id="client-sunbelt", claimant="Elena Rivera",
            jurisdiction=Jurisdiction(state="FL", county="Hillsborough", city="Tampa"),
            loss_date=date(2026, 6, 1), notice_date=date(2026, 6, 1), status="accepted",
            adjuster="Jordan Lee", team="Southeast", claim_version=6,
        ))
        fake.add_claim(Claim(
            claim_id="GA-10441", product_line="workers_comp", client_id="client-harbor", claimant="Taylor Brooks",
            jurisdiction=Jurisdiction(state="GA", county="Chatham", city="Savannah"),
            loss_date=date(2026, 6, 5), notice_date=date(2026, 6, 5), status="in_review",
            adjuster="Avery Chen", team="Southeast", claim_version=2,
        ))
        return fake

    def _fault(self, *modes: str) -> str | None:
        for mode in modes:
            if mode in self.faults:
                self.faults.remove(mode)
                return mode
        return None

    def _read_guard(self) -> None:
        fault = self._fault("unavailable", "malformed")
        if fault == "unavailable":
            raise LegacyUnavailable("fake unavailable")
        if fault == "malformed":
            raise LegacyError("legacy returned a malformed payload")

    def add_claim(self, claim: Claim) -> None:
        self.claims[claim.claim_id] = claim
        self.changes.append(Change(cursor=str(len(self.changes) + 1), kind="claim.created",
                                   claim_id=claim.claim_id, claim_version=claim.claim_version))

    def add_document(self, claim_id: str, doc_type: str, filename: str, content: bytes) -> Document:
        claim = self.claims[claim_id]
        claim.claim_version += 1
        doc = Document(document_id=f"DOC-{claim_id[-5:]}-{next(self._ids):03d}", claim_id=claim_id,
                       doc_type=doc_type, filename=filename, received_at=datetime(2026, 6, 9, 8, 39),
                       claim_version=claim.claim_version)
        self.documents[doc.document_id] = doc
        self.content[doc.document_id] = content
        self.changes.append(Change(cursor=str(len(self.changes) + 1), kind="document.added", claim_id=claim_id,
                                   claim_version=claim.claim_version, document_id=doc.document_id))
        return doc

    def list_assigned(self, adjuster: str | None = None) -> list[Claim]:
        self._read_guard()
        return [c for c in self.claims.values() if adjuster is None or c.adjuster == adjuster]

    def get_claim(self, claim_id: str) -> Claim:
        self._read_guard()
        if claim_id not in self.claims:
            raise LegacyError("E404")
        return self.claims[claim_id].model_copy()

    def get_snapshot(self, claim_id: str, version: int | None = None) -> ClaimSnapshot:
        claim = self.get_claim(claim_id)
        docs = [d for d in self.documents.values() if d.claim_id == claim_id and (version is None or d.claim_version <= version)]
        return ClaimSnapshot(claim=claim, documents=docs, as_of_version=version or claim.claim_version)

    def list_documents(self, claim_id: str) -> list[Document]:
        self._read_guard()
        return [d for d in self.documents.values() if d.claim_id == claim_id]

    def get_document(self, document_id: str) -> bytes:
        self._read_guard()
        return self.content[document_id]

    def changes_since(self, cursor: str | None) -> tuple[list[Change], str | None]:
        self._read_guard()
        start = int(cursor or 0)
        batch = self.changes[start:]
        return batch, str(start + len(batch))

    def list_notes(self, claim_id: str) -> list[Note]:
        return [n for n in self.notes if n.claim_id == claim_id]

    def list_payments(self, claim_id: str) -> list[Payment]:
        return [p for p in self.payments if p.claim_id == claim_id]

    def list_audits(self, claim_id: str) -> list[Audit]:
        return [a for a in self.audits if a.claim_id == claim_id]

    def append_claim_note(self, *, operation_id: str, claim_id: str, claim_version: int, text: str, actor: str) -> NoteReceipt:
        if self._fault("unavailable_write"):
            raise LegacyWriteUnconfirmed(operation_id)
        claim = self.claims[claim_id]
        note = Note(note_id=f"N-{next(self._ids):06d}", claim_id=claim_id, created_at=datetime(2026, 6, 9, 9, 0),
                    author=actor, text=text, operation_id=operation_id)
        self.notes.append(note)
        claim.claim_version += 1
        if self._fault("timeout_after_commit"):
            raise LegacyWriteUnconfirmed(operation_id)
        return NoteReceipt(operation_id=operation_id, legacy_receipt=f"RCPT-{note.note_id[2:]}", note_id=note.note_id)

    def find_note_by_operation_id(self, claim_id: str, operation_id: str) -> Note | None:
        return next((n for n in self.notes if n.claim_id == claim_id and n.operation_id == operation_id), None)

    def count_notes_by_operation_id(self, claim_id: str, operation_id: str) -> int:
        return sum(1 for n in self.notes if n.claim_id == claim_id and n.operation_id == operation_id)
