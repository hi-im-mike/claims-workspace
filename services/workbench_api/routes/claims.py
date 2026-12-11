"""Authorized claim and review API: queue, claim detail, fact confirmation, draft edits, approval.

Every route resolves the signed-in principal and checks claim access before reading data. Mutations
carry a client-generated `action_id` (see claims_core.review for dedupe and approval binding).
"""
from __future__ import annotations

from typing import Any, Literal

from fastapi import APIRouter, Depends
from fastapi.responses import JSONResponse
from pydantic import BaseModel, Field

from claims_adapters import factory
from claims_core import authz, review
from claims_core.db import engine, fetch_all
from claims_core.ports import Principal

from ..deps import current_principal

router = APIRouter(prefix="/api/claims", tags=["claims"])


def _reply(result: review.Response) -> JSONResponse:
    status, body = result
    return JSONResponse(body, status_code=status)


@router.get("")
def queue(principal: Principal = Depends(current_principal)) -> list[dict[str, Any]]:
    claims = factory.legacy().list_assigned()
    with engine().connect() as conn:
        visible = [c for c in claims if authz.can_access_claim(conn, principal, c)]
        ids = [c.claim_id for c in visible]
        runs = {r["claim_id"]: r for r in fetch_all(conn, """
            select distinct on (claim_id) claim_id, run_id, status, current_step, claim_version
            from review_run where claim_id = any(:ids) order by claim_id, created_at desc""", ids=ids)}
        due = {r["claim_id"]: r for r in fetch_all(conn, """
            select claim_id, first_payment_due, provisional, blockers from obligations
            where claim_id = any(:ids) and superseded_at is null""", ids=ids)}
    return [{"claim_id": c.claim_id, "claimant": c.claimant, "product_line": c.product_line, "status": c.status,
             "adjuster": c.adjuster, "claim_version": c.claim_version, "run": runs.get(c.claim_id),
             "obligation": due.get(c.claim_id)} for c in visible]


@router.get("/{claim_id}")
def detail(claim_id: str, principal: Principal = Depends(current_principal)) -> dict[str, Any]:
    claim = factory.legacy().get_claim(claim_id)
    with engine().connect() as conn:
        return review.claim_detail(conn, principal, claim)


class FactDecision(BaseModel):
    action_id: str = Field(min_length=8, max_length=80)
    decision: Literal["confirm", "edit", "reject"] = "confirm"
    value: Any = None


@router.post("/{claim_id}/facts/{fact_id}/confirm")
def confirm_fact(claim_id: str, fact_id: str, body: FactDecision,
                 principal: Principal = Depends(current_principal)) -> JSONResponse:
    return _reply(review.confirm_fact(principal, claim_id, fact_id, action_id=body.action_id,
                                      decision=body.decision, value=body.value))


class DraftEdit(BaseModel):
    action_id: str = Field(min_length=8, max_length=80)
    review_id: str
    base_draft_sha256: str
    draft: str = Field(max_length=4000)


@router.put("/{claim_id}/review/draft")
def edit_draft(claim_id: str, body: DraftEdit, principal: Principal = Depends(current_principal)) -> JSONResponse:
    return _reply(review.edit_draft(principal, claim_id, action_id=body.action_id, review_id=body.review_id,
                                    base_draft_sha256=body.base_draft_sha256, draft=body.draft))


class Approval(BaseModel):
    action_id: str = Field(min_length=8, max_length=80)
    review_id: str
    draft_sha256: str
    claim_version: int


@router.post("/{claim_id}/review/approve")
def approve(claim_id: str, body: Approval, principal: Principal = Depends(current_principal)) -> JSONResponse:
    return _reply(review.approve(principal, claim_id, action_id=body.action_id, review_id=body.review_id,
                                 draft_sha256=body.draft_sha256, claim_version=body.claim_version))


@router.get("/{claim_id}/runs")
def runs(claim_id: str, principal: Principal = Depends(current_principal)) -> list[dict[str, Any]]:
    claim = factory.legacy().get_claim(claim_id)
    with engine().connect() as conn:
        authz.require_claim_access(conn, principal, claim)
        return fetch_all(conn, """select run_id, status, current_step, claim_version, card_sha, mapper, rule_pack_version,
                                         budget_used, superseded_by, error, created_at, updated_at
                                  from review_run where claim_id = :c order by created_at desc""", c=claim_id)

