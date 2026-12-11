"""Intake queue: list, read and manually route intake items.

Visibility: an item matched to a claim is visible to whoever may access that claim. Unmatched items
(routed to a product line or waiting in triage) carry no client scope yet, so only supervisors and
platform staff see them, narrowed by the principal's product lines. Attachment paths stay server-side.
"""
from __future__ import annotations

from functools import lru_cache
from typing import Any

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, model_validator

from claims_adapters import factory
from claims_core.authz import Forbidden, Role, can_access_claim, require_claim_access, require_role
from claims_core.cards import load_cards
from claims_core.config import get_settings
from claims_core.db import engine, fetch_all, fetch_one, tx
from claims_core.ports import LegacyError, LegacyUnavailable, Principal
from intake_gateway.classify import Classification
from intake_gateway.gateway import record_route

from ..deps import current_principal

router = APIRouter(prefix="/api/intake", tags=["intake"])
TRIAGE_ROLES = (Role.SUPERVISOR, Role.PLATFORM)
STATUSES = ("received", "matched", "routed", "triage")
COLUMNS = """intake_id, source, external_id, received_at, sender, subject, status, product_line,
             matched_claim_id, routed_to, classification, classified_at, classified_by, attempts, attachments"""


def _visible(conn: Any, principal: Principal, row: dict[str, Any], claim_of) -> bool:
    if row["matched_claim_id"]:
        claim = claim_of(row["matched_claim_id"])
        return claim is not None and can_access_claim(conn, principal, claim)
    if principal.role not in TRIAGE_ROLES:
        return False
    return not principal.product_lines or row["product_line"] is None or row["product_line"] in principal.product_lines


def _claim_lookup():
    legacy = factory.legacy()

    @lru_cache(maxsize=256)
    def claim_of(claim_id: str):
        try:
            return legacy.get_claim(claim_id)
        except LegacyUnavailable:
            raise
        except LegacyError:
            return None
    return claim_of


def _public(row: dict[str, Any], *, body: str | None = None) -> dict[str, Any]:
    out = {k: v for k, v in row.items() if k not in ("attachments", "body")}
    out["attachments"] = [{k: a.get(k) for k in ("filename", "content_type", "size")} for a in row["attachments"] or []]
    if body is not None:
        out["body"] = body
    return out


@router.get("")
def list_items(status: str | None = None, source: str | None = None, limit: int = 50,
               principal: Principal = Depends(current_principal)) -> list[dict]:
    if status is not None and status not in STATUSES:
        raise HTTPException(422, f"status must be one of {', '.join(STATUSES)}")
    claim_of = _claim_lookup()
    with engine().connect() as conn:
        rows = fetch_all(
            conn,
            f"""select {COLUMNS} from intake_items
                where (cast(:st as text) is null or status = :st) and (cast(:so as text) is null or source = :so)
                order by received_at desc limit :n""",
            st=status, so=source, n=max(1, min(limit, 200)) * 4,
        )
        visible = [r for r in rows if _visible(conn, principal, r, claim_of)]
    return [_public(r) for r in visible[: max(1, min(limit, 200))]]


@router.get("/sources")
def sources(principal: Principal = Depends(current_principal)) -> list[dict]:
    require_role(principal, *TRIAGE_ROLES)
    enabled = get_settings().enabled_intake_sources
    with engine().connect() as conn:
        cursors = {r["source"]: r for r in fetch_all(conn, "select source, updated_at from intake_cursors")}
        counts = {(r["source"], r["status"]): r["n"] for r in fetch_all(
            conn, "select source, status, count(*) as n from intake_items group by source, status")}
    return [{"source": name, "last_polled_at": (cursors.get(name) or {}).get("updated_at"),
             "counts": {st: counts.get((name, st), 0) for st in STATUSES}} for name in enabled]


@router.get("/{intake_id}")
def get_item(intake_id: str, principal: Principal = Depends(current_principal)) -> dict:
    with engine().connect() as conn:
        row = fetch_one(conn, f"select {COLUMNS}, body, thread_ref from intake_items where intake_id = :i", i=intake_id)
        if row is None or not _visible(conn, principal, row, _claim_lookup()):
            raise HTTPException(404, "intake item not found")
    return _public(row, body=row["body"])


class RouteRequest(BaseModel):
    claim_id: str | None = None
    product_line: str | None = None

    @model_validator(mode="after")
    def one_target(self) -> "RouteRequest":
        if bool(self.claim_id) == bool(self.product_line):
            raise ValueError("give exactly one of claim_id or product_line")
        return self


@router.post("/{intake_id}/route")
def route_item(intake_id: str, body: RouteRequest, principal: Principal = Depends(current_principal)) -> dict:
    """Human resolution of the triage queue (or a correction of an automatic route)."""
    require_role(principal, *TRIAGE_ROLES)
    if body.claim_id:
        claim = _claim_lookup()(body.claim_id)
        if claim is None:
            raise HTTPException(404, "claim not found")
        result = Classification(status="matched", method="manual", routed_to=f"claim/{claim.claim_id}",
                                product_line=claim.product_line, matched_claim_id=claim.claim_id, confidence=1.0,
                                reason=f"routed by {principal.subject}")
    else:
        if body.product_line not in load_cards():
            raise HTTPException(422, "unknown product line")
        if principal.product_lines and body.product_line not in principal.product_lines:
            raise Forbidden(f"{principal.subject} may not route to {body.product_line}")
        claim = None
        result = Classification(status="routed", method="manual", routed_to=f"product_line/{body.product_line}",
                                product_line=body.product_line, confidence=1.0, reason=f"routed by {principal.subject}")
    with tx() as conn:
        row = fetch_one(conn, f"select {COLUMNS} from intake_items where intake_id = :i for update", i=intake_id)
        if row is None or not _visible(conn, principal, row, _claim_lookup()):
            raise HTTPException(404, "intake item not found")
        if claim is not None:
            require_claim_access(conn, principal, claim)
        record_route(conn, intake_id, row["source"], result, by=principal.subject)
        row = fetch_one(conn, f"select {COLUMNS} from intake_items where intake_id = :i", i=intake_id)
    return _public(row)
