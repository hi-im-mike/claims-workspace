"""Server-side authorization.

Every claim read, search, tool call and write passes through `require_claim_access`. Scope is
role + client + team + current assignment (workbench overlay first, then the legacy adjuster).
"""
from __future__ import annotations

from enum import StrEnum

from sqlalchemy.engine import Connection

from .db import fetch_one
from .models import Claim
from .ports import Principal


class Role(StrEnum):
    ADJUSTER = "adjuster"
    SUPERVISOR = "supervisor"
    DEPARTMENT_HEAD = "department_head"
    COMPLIANCE = "compliance"
    PLATFORM = "platform"
    SERVICE = "service"


class Forbidden(Exception):
    pass


def current_owner(conn: Connection, claim: Claim) -> str:
    row = fetch_one(conn, "select adjuster from assignments where claim_id = :c", c=claim.claim_id)
    return row["adjuster"] if row else claim.adjuster


def has_grant(conn: Connection, principal: Principal, claim_id: str) -> bool:
    return bool(fetch_one(
        conn,
        "select 1 from access_grants where principal = :p and claim_id = :c and expires_at > now()",
        p=principal.subject, c=claim_id,
    ))


def can_access_claim(conn: Connection, principal: Principal, claim: Claim) -> bool:
    if claim.client_id not in principal.client_ids and "*" not in principal.client_ids:
        return False
    if principal.product_lines and claim.product_line not in principal.product_lines:
        return False
    role = principal.role
    if role == Role.ADJUSTER:
        return current_owner(conn, claim) == principal.name
    if role == Role.SUPERVISOR:
        return principal.team is not None and claim.team == principal.team
    if role in (Role.DEPARTMENT_HEAD, Role.COMPLIANCE):
        return has_grant(conn, principal, claim.claim_id) or role == Role.COMPLIANCE
    if role == Role.SERVICE:
        return "*" in principal.grants or claim.claim_id in principal.grants
    return False


def require_claim_access(conn: Connection, principal: Principal, claim: Claim) -> None:
    if not can_access_claim(conn, principal, claim):
        raise Forbidden(f"{principal.subject} may not access {claim.claim_id}")


def require_role(principal: Principal, *roles: str) -> None:
    if principal.role not in roles:
        raise Forbidden(f"role {principal.role} not permitted")


def can_approve(conn: Connection, principal: Principal, claim: Claim) -> bool:
    return principal.role == Role.ADJUSTER and can_access_claim(conn, principal, claim)


SERVICE_PRINCIPAL = Principal(
    subject="svc:workflow", name="workflow-service", role=Role.SERVICE, client_ids=["*"], grants=["*"],
)


def service_principal_for(claim: Claim) -> Principal:
    """A per-claim service identity for agent reads: one claim, one client, nothing else."""
    return Principal(
        subject=f"svc:agent:{claim.claim_id}", name="agent", role=Role.SERVICE,
        client_ids=[claim.client_id], grants=[claim.claim_id],
    )
