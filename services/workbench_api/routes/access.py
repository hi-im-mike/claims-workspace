"""Claim access: the signed-in user's queue, access checks, reassignment and time-boxed grants.

Claim detail and review routes belong to the review milestone; they call `claims_core.authz` the same way.
"""
from __future__ import annotations

from fastapi import APIRouter, Depends
from pydantic import BaseModel

from claims_adapters import factory
from claims_core import authz
from claims_core.db import engine, tx
from claims_core.ports import Principal

from ..deps import current_principal

router = APIRouter(prefix="/api/access", tags=["access"])


def _header(claim, reason: str, owner: str) -> dict:
    return {"claim_id": claim.claim_id, "product_line": claim.product_line, "client_id": claim.client_id,
            "jurisdiction": claim.jurisdiction.state, "status": claim.status, "team": claim.team,
            "owner": owner, "claim_version": claim.claim_version, "access": reason}


@router.get("/claims")
def my_claims(principal: Principal = Depends(current_principal)) -> list[dict]:
    if principal.role == authz.Role.PLATFORM:
        return []
    candidates = factory.legacy().list_assigned()
    with engine().connect() as conn:
        return [_header(c, reason, authz.current_owner(conn, c)) for c, reason in authz.visible_claims(conn, principal, candidates)]


@router.get("/claims/{claim_id}")
def check_claim(claim_id: str, principal: Principal = Depends(current_principal)) -> dict:
    claim = factory.legacy().get_claim(claim_id)
    with tx() as conn:
        reason = authz.require_claim_access(conn, principal, claim)
        authz.record_sensitive_read(conn, principal, claim, reason)
        return {**_header(claim, reason, authz.current_owner(conn, claim)),
                "can_approve": authz.can_approve(conn, principal, claim),
                "can_reassign": authz.can_reassign(principal, claim)}


class Reassign(BaseModel):
    adjuster: str
    reason: str = ""


@router.post("/claims/{claim_id}/assignment")
def reassign(claim_id: str, body: Reassign, principal: Principal = Depends(current_principal)) -> dict:
    claim = factory.legacy().get_claim(claim_id)
    with tx() as conn:
        return authz.reassign(conn, principal, claim, body.adjuster, body.reason)


class Grant(BaseModel):
    reason: str
    grantee: str | None = None
    minutes: int | None = None


@router.post("/claims/{claim_id}/grants")
def grant(claim_id: str, body: Grant, principal: Principal = Depends(current_principal)) -> dict:
    claim = factory.legacy().get_claim(claim_id)
    with tx() as conn:
        return authz.grant_access(conn, principal, claim, grantee=body.grantee, minutes=body.minutes, reason=body.reason)


@router.delete("/claims/{claim_id}/grants/{grant_id}")
def revoke(claim_id: str, grant_id: str, principal: Principal = Depends(current_principal)) -> dict:
    claim = factory.legacy().get_claim(claim_id)
    with tx() as conn:
        authz.revoke_grant(conn, principal, grant_id, claim)
    return {"revoked": grant_id}
