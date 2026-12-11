"""Claim-scoped hybrid search. Authorization is checked first and repeated in the SQL predicate."""
from __future__ import annotations

from typing import Any

from sqlalchemy.engine import Connection

from claims_adapters import factory

from .authz import require_claim_access
from .db import fetch_all
from .models import Claim
from .ports import Principal


def vector_literal(vec: list[float]) -> str:
    return "[" + ",".join(f"{v:.6f}" for v in vec) + "]"


def search_claim(conn: Connection, principal: Principal, claim: Claim, query: str, k: int = 5) -> list[dict[str, Any]]:
    require_claim_access(conn, principal, claim)
    embedding = vector_literal(factory.embeddings().embed([query])[0])
    return fetch_all(conn, """
        with q as (select plainto_tsquery('english', :q) as tsq, cast(:e as vector) as emb)
        select c.document_id, c.page, c.chunk_index, c.content,
               ts_rank(c.tsv, q.tsq) as text_score,
               1 - (c.embedding <=> q.emb) as vector_score
        from document_chunks c, q
        where c.claim_id = :claim and c.client_id = :client
        order by 0.5 * ts_rank(c.tsv, q.tsq) + 0.5 * (1 - (c.embedding <=> q.emb)) desc
        limit :k
    """, q=query, e=embedding, claim=claim.claim_id, client=claim.client_id, k=k)
