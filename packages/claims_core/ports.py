"""Ports: the seams of the strangler fig.

Every integration touchpoint is one of these interfaces. Business logic depends only on them;
adapters in claims_adapters implement them and are selected by configuration.
"""
from __future__ import annotations

from abc import ABC, abstractmethod
from datetime import date
from typing import Any

from pydantic import BaseModel

from .models import (
    Audit, Change, Claim, ClaimSnapshot, Document, IntakeItem, Note, NoteReceipt, Payment,
)


class LegacyError(Exception):
    """The legacy system rejected or failed a request."""


class LegacyUnavailable(LegacyError):
    """The legacy system is down or the circuit breaker is open."""


class LegacyWriteUnconfirmed(LegacyError):
    """A write timed out after it may have committed. Reconcile by operation_id; never blind-retry."""

    def __init__(self, operation_id: str):
        super().__init__(f"write {operation_id} unconfirmed")
        self.operation_id = operation_id


class LegacyClaimsPort(ABC):
    @abstractmethod
    def list_assigned(self, adjuster: str | None = None) -> list[Claim]: ...

    @abstractmethod
    def get_claim(self, claim_id: str) -> Claim: ...

    @abstractmethod
    def get_snapshot(self, claim_id: str, version: int | None = None) -> ClaimSnapshot: ...

    @abstractmethod
    def list_documents(self, claim_id: str) -> list[Document]: ...

    @abstractmethod
    def get_document(self, document_id: str) -> bytes: ...

    @abstractmethod
    def changes_since(self, cursor: str | None) -> tuple[list[Change], str | None]: ...

    @abstractmethod
    def list_notes(self, claim_id: str) -> list[Note]: ...

    @abstractmethod
    def list_payments(self, claim_id: str) -> list[Payment]: ...

    @abstractmethod
    def list_audits(self, claim_id: str) -> list[Audit]: ...

    @abstractmethod
    def append_claim_note(
        self, *, operation_id: str, claim_id: str, claim_version: int, text: str, actor: str
    ) -> NoteReceipt: ...

    @abstractmethod
    def find_note_by_operation_id(self, claim_id: str, operation_id: str) -> Note | None: ...


class IntakeSourcePort(ABC):
    name: str

    @abstractmethod
    def poll(self, cursor: str | None) -> tuple[list[IntakeItem], str | None]: ...


class ChatMessage(BaseModel):
    role: str
    content: str


Tier = str  # "small" | "medium" | "large"; the gateway maps tiers to Foundry deployments


class ChatModelPort(ABC):
    @abstractmethod
    def complete(
        self, messages: list[ChatMessage], *, task: str, tier: Tier = "medium",
        json_schema: dict[str, Any] | None = None, context: dict[str, Any] | None = None,
    ) -> str:
        """Return the model's text (JSON text when json_schema is given).

        `task` names the workflow step so offline stubs and traces can tell calls apart. Callers ask
        for a tier, never a model.
        """


class EmbeddingPort(ABC):
    dim: int

    @abstractmethod
    def embed(self, texts: list[str]) -> list[list[float]]: ...


class OcrPage(BaseModel):
    page: int
    text: str


class OcrPort(ABC):
    @abstractmethod
    def extract(self, data: bytes, content_type: str) -> list[OcrPage]: ...


class Principal(BaseModel):
    subject: str
    name: str
    role: str
    client_ids: list[str]
    team: str | None = None
    product_lines: list[str] = []
    jurisdictions: list[str] = []
    grants: list[str] = []


class IdentityPort(ABC):
    @abstractmethod
    def authenticate(self, token: str) -> Principal: ...


class RulesPort(ABC):
    @abstractmethod
    def evaluate(
        self, *, product_line: str, jurisdiction: dict[str, str | None], workflow: str,
        facts: dict[str, Any], as_of: date,
    ) -> dict[str, Any]: ...

    @abstractmethod
    def replay(self, fixtures: list[dict[str, Any]]) -> dict[str, Any]: ...


class ReportingSinkPort(ABC):
    @abstractmethod
    def load(self, table: str, rows: list[dict[str, Any]], *, source_through: date) -> int: ...
