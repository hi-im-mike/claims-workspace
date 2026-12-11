"""Domain models. Adapters translate foreign shapes into these; nothing vendor-specific crosses."""
from __future__ import annotations

from datetime import date, datetime
from decimal import Decimal
from typing import Literal

from pydantic import BaseModel, Field

PRODUCT_LINES = [
    "workers_comp", "property", "builders_risk", "home_warranty", "flood", "bail_bonds",
    "financial_services",
]


class Jurisdiction(BaseModel):
    state: str | None = None
    county: str | None = None
    city: str | None = None


class Claim(BaseModel):
    claim_id: str
    product_line: str
    client_id: str
    claimant: str
    jurisdiction: Jurisdiction
    loss_date: date | None = None
    notice_date: date | None = None
    status: str
    adjuster: str
    team: str
    claim_version: int
    description: str = ""


class Document(BaseModel):
    document_id: str
    claim_id: str
    doc_type: str
    filename: str
    received_at: datetime | None = None
    claim_version: int
    content_type: str = "application/pdf"


class ClaimSnapshot(BaseModel):
    claim: Claim
    documents: list[Document]
    as_of_version: int


class Note(BaseModel):
    note_id: str
    claim_id: str
    created_at: datetime | None = None
    author: str
    text: str
    operation_id: str | None = None


class Payment(BaseModel):
    payment_id: str
    claim_id: str
    paid_on: date | None = None
    amount: Decimal
    payment_type: str
    status: str


class Audit(BaseModel):
    audit_id: str
    claim_id: str | None
    at: datetime | None = None
    actor: str
    action: str
    detail: str = ""


class Change(BaseModel):
    cursor: str
    kind: Literal["claim.created", "document.added", "claim.updated", "note.appended"]
    claim_id: str
    claim_version: int
    document_id: str | None = None


class NoteReceipt(BaseModel):
    operation_id: str
    legacy_receipt: str
    note_id: str


class Attachment(BaseModel):
    filename: str
    content_type: str
    path: str
    size: int


class IntakeItem(BaseModel):
    source: str
    external_id: str
    received_at: datetime
    sender: str
    subject: str
    body: str
    attachments: list[Attachment] = Field(default_factory=list)
    thread_ref: str | None = None


class Citation(BaseModel):
    document_id: str
    page: int
    quote: str


class Fact(BaseModel):
    name: str
    value: str | bool | int | None
    citation: Citation | None = None
    confidence: float = 1.0
    source: Literal["model", "legacy", "adjuster"] = "model"


class Obligation(BaseModel):
    claim_id: str
    workflow: str
    rule_id: str
    rule_version: str
    branch: str | None
    first_payment_due: date | None
    needs: list[str] = Field(default_factory=list)
    blockers: list[str] = Field(default_factory=list)
    labels: list[str] = Field(default_factory=list)
    inputs_sha256: str
