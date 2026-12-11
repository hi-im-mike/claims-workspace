"""Read-only agent tools, grouped like the MCP servers they belong to.

Every call is bound to one claim by a run token. The gateway checks the tool is in the token's
allowlist, then enforces claim access with a service principal scoped to that single claim. There is
no write tool: write-back only happens through review.approved -> outbox -> append_claim_note.
"""
from __future__ import annotations

from typing import Any, Callable

from sqlalchemy.engine import Connection

from claims_adapters import factory

from .authz import Forbidden, require_claim_access
from .db import engine, fetch_all
from .models import Claim
from .ports import Principal
from .run_tokens import RunToken, require_active
from .search import search_claim


def _principal(token: RunToken) -> Principal:
    return Principal(subject=f"svc:run:{token.run_id}:{token.step_id}", name=token.acting_identity,
                     role="service", client_ids=[token.client_id], grants=[token.claim_id])


def get_claim(conn: Connection, principal: Principal, claim: Claim, **_: Any) -> dict[str, Any]:
    return {"claim_id": claim.claim_id, "product_line": claim.product_line, "status": claim.status,
            "jurisdiction": claim.jurisdiction.model_dump(), "loss_date": claim.loss_date, "notice_date": claim.notice_date,
            "claim_version": claim.claim_version, "description": claim.description}


def list_documents(conn: Connection, principal: Principal, claim: Claim, **_: Any) -> list[dict[str, Any]]:
    indexed = {r["document_id"]: r for r in fetch_all(conn, "select document_id, status, pages from documents where claim_id = :c",
                                                      c=claim.claim_id)}
    return [{"document_id": d.document_id, "doc_type": d.doc_type, "received_at": d.received_at,
             "claim_version": d.claim_version, "index_status": indexed.get(d.document_id, {}).get("status", "pending"),
             "pages": indexed.get(d.document_id, {}).get("pages")}
            for d in factory.legacy().list_documents(claim.claim_id)]


def search_claim_evidence(conn: Connection, principal: Principal, claim: Claim, query: str = "", k: int = 5,
                          **_: Any) -> list[dict[str, Any]]:
    hits = search_claim(conn, principal, claim, query, k=min(int(k), 10))
    return [{"document_id": h["document_id"], "page": h["page"], "excerpt": h["content"][:600],
             "score": round(0.5 * float(h["text_score"]) + 0.5 * float(h["vector_score"]), 4)} for h in hits]


def get_obligations(conn: Connection, principal: Principal, claim: Claim, **_: Any) -> list[dict[str, Any]]:
    return fetch_all(conn, """
        select obligation_id, workflow, rule_id, rule_version, branch, first_payment_due, needs, blockers, labels,
               provisional, claim_version, created_at
        from obligations where claim_id = :c and superseded_at is null
    """, c=claim.claim_id)


TOOLS: dict[str, tuple[str, str, Callable[..., Any]]] = {
    "get_claim": ("legacy-read", "Live claim header for the bound claim.", get_claim),
    "list_documents": ("legacy-read", "Documents on the bound claim with index status.", list_documents),
    "search_claim_evidence": ("claim-search", "Hybrid full-text + vector search within the bound claim. Args: query, k.",
                              search_claim_evidence),
    "get_obligations": ("rules", "Current obligations calculated by the rules engine for the bound claim.", get_obligations),
}


def call(name: str, token: RunToken, args: dict[str, Any] | None = None) -> Any:
    if name not in TOOLS:
        raise Forbidden(f"unknown tool {name}")
    if name not in token.allowed_tools:
        raise Forbidden(f"tool {name} not allowed for step {token.step_id}")
    args = {k: v for k, v in (args or {}).items() if k not in ("claim_id", "client_id", "tenant_id")}
    principal = _principal(token)
    claim = factory.legacy().get_claim(token.claim_id)
    with engine().connect() as conn:
        require_active(conn, token)
        require_claim_access(conn, principal, claim)
        return TOOLS[name][2](conn, principal, claim, **args)
